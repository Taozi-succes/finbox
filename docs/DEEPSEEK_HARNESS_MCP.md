# DeepSeek Harness 接入指南（FinBox MCP Server）

本方案通过独立的本地 MCP 服务 [apps/mcp](file:///c:/Users/admin/projects/finbox/apps/mcp) 将 FinBox 的核心财税接口按 **L0–L3 分级授权**安全暴露给 **DeepSeek Harness（`@deepseek-ai/dsh`）** 及其他兼容 MCP 的智能体。

## 1. 环境准备（Windows）

- **Node.js**：要求 `>= 22.19`（当前开发机已安装 `v24.19.0`，可直接运行）
- **FinBox 后端**：确保本地 `http://127.0.0.1:8100/api/v1/readyz` 正常响应
- **FinBox MCP 虚拟环境**：仓库 `apps/mcp/.venv` 已配置并安装 `finbox-mcp.exe`；若在新电脑部署，执行：

```powershell
Set-Location C:\Users\admin\projects\finbox\apps\mcp
C:\Users\admin\projects\finbox\apps\api\.venv\Scripts\python.exe -m venv .venv
.\.venv\Scripts\pip.exe install -e ".[dev]"
```

## 2. 安装并启动 DeepSeek Harness

- 桌面版：通过 `winget install DeepSeek.DeepSeekHarnessDesktop` 安装并启动；
- Web 版：无需克隆源码，直接执行：

```powershell
npx @deepseek-ai/dsh@latest web
```

> 注：`@deepseek-ai/dsh` 当前仅发布了预发行版（如 `0.3.0-rc.4`），npm 11 不带版本标签直接跑 `npx @deepseek-ai/dsh` 会报错 `ETARGET`，务必带上 `@latest`。

启动后进入 **Settings → Models**，填入你的 **DeepSeek API Key**（或其他 OpenAI 兼容模型地址）并保存。

## 3. 配置鉴权环境变量与 MCP 挂载

### 3.1 环境变量说明（勿写入 Git）

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `FINBOX_API_URL` | `http://127.0.0.1:8100` | FinBox 后端 API 地址 |
| `FINBOX_EMAIL` / `FINBOX_PASSWORD` | 空 | FinBox 登录账号密码（与 `FINBOX_ACCESS_TOKEN` 二选一） |
| `FINBOX_DEFAULT_BOOK_ID` | 空 | 多账套工作区下的默认账套 UUID |
| `FINBOX_MCP_ALLOW_POST` | `false` | **L2 不可逆单笔过账总开关**。默认关闭（仅暴露 38 个 L0/L1 工具）；改为 `"true"` 后才额外挂载 `approve_and_post_voucher` |

### 3.2 挂载到 DeepSeek Harness（0.3.0-rc.4 桌面版）

DeepSeek Harness `0.3.0-rc.4` 已内置 `@deepseek-ai/dsh-mcp-manager`，编辑本机桌面版补丁文件：

`C:\Users\admin\.dsh\profiles\desktop\cordis.patch.yml`

参考 [cordis.patch.example.yml](file:///c:/Users/admin/projects/finbox/apps/mcp/examples/cordis.patch.example.yml) 追加 `- id: mcp-manager` 段：

```yaml
- id: mcp-manager
  name: "@deepseek-ai/dsh-mcp-manager"
  config:
    servers:
      finbox:
        enabled: true
        transport: stdio
        command: "C:/Users/admin/projects/finbox/apps/mcp/.venv/Scripts/finbox-mcp.exe"
        args: []
        env:
          FINBOX_API_URL: "http://127.0.0.1:8100"
          FINBOX_EMAIL: !!js process.env.FINBOX_EMAIL
          FINBOX_PASSWORD: !!js process.env.FINBOX_PASSWORD
          FINBOX_MCP_ALLOW_POST: "false"
        toolLoading: eager
        toolCallTimeoutMs: 45000
```

修改保存后**完全退出并重启 DeepSeek Harness 桌面版**即可重新加载工具与 Prompts。其他兼容客户端请参考 [mcp.example.json](file:///c:/Users/admin/projects/finbox/apps/mcp/examples/mcp.example.json)。

## 4. L0–L3 分级授权矩阵（默认 38 工具 + 1 可选 L2）

所有工具均附带标准 MCP `ToolAnnotations`（`readOnlyHint` / `destructiveHint` / `idempotentHint`），所有写操作自动携带 `Idempotency-Key` 幂等防重，所有金额与税额均严格校验 `Decimal`（拒绝 `float` / `bool`）。

| 级别 | 工具数量 | 工具清单 | 安全机制 |
| --- | --- | --- | --- |
| **L0 只读查询** | 23 个 | `get_workspace_info`、`list_accounts`、`list_aux_items`、`get_dashboard_overview`、`get_trial_balance`、`get_financial_statements`、`list_vouchers`、`get_voucher_detail`、`get_closing_preview`、`get_month_end_checklist`、`list_invoices`、`list_bank_accounts`、`list_bank_rules`、`list_bank_transactions`、`get_bank_reconciliation`、`get_tax_calendar`、`get_owner_ledger`、`get_owner_capital`、`get_tax_filing_guide`、`simulate_owner_compensation`、`list_contracts`、`get_contract_detail`、`extract_local_contract` | `readOnlyHint=true`，无副作用，可完全自动执行 |
| **L1 草稿/可逆写入** | 15 个 | `create_voucher_draft`、`create_owner_transaction_draft`、`create_aux_item`、`create_bank_account`、`create_bank_rule`、`upload_local_bank_statement`、`classify_bank_transaction`、`run_bank_pipeline`、`generate_invoice_vouchers_draft`、`generate_bank_vouchers_draft`、`upload_local_invoices`、`update_tax_checklist`、`calculate_tax_preview`、`run_tax_health_scan`、`create_contract_draft` | 凭证/往来/票据/流水生单**强制写死 `auto_post=false`**，禁止绕过抬头预警（`allow_title_mismatch=false`），全部停留在草稿态 |
| **L2 不可逆写入** | 0 个（开启开关后 1 个） | `approve_and_post_voucher`（仅 `FINBOX_MCP_ALLOW_POST=true` 时挂载） | `destructiveHint=true` + **双闸门**：未传精确 `confirm_voucher_no`、`confirm_total_debit` 与 `confirm_user_approved=true` 时仅返回预览摘要，绝不过账 |
| **L3 高危操作** | 0 个 | 彻底删除账套、注销账号、改成员权限、红字冲销、期末结转、反结账 | **永远禁止暴露给 MCP**，仅允许网页端人工二次确认 |

> **如何安全开启 L2 单笔过账？** 如确需对话过账，在 `cordis.patch.yml` 的 `env` 中将 `FINBOX_MCP_ALLOW_POST` 改为 `"true"` 并重启桌面端，同时建议在客户端将 `approve_and_post_voucher` 设为每次调用弹窗人工审批。

## 5. 内置财税 Prompts 与可移植 Skill

MCP Server 内置 **5 个工作流 Prompts**：

- `finbox_opc_assistant`：一人公司/小微财税助手系统指令（含 L0–L3 准则与税务临界值提醒）
- `monthly_close_check`：月底 5 分钟一键对账体检
- `pre_filing_audit`：报税前 5 分钟自检与电子税局栏次照抄表核对
- `record_owner_expense`：一句话记股东垫付/往来草稿
- `import_and_reconcile_bank`：网银对账单导入、规则归类、草稿入账与余额调节表闭环

同时提供标准可移植 Skill 文件 [apps/mcp/skills/finbox-opc-cfo/SKILL.md](file:///c:/Users/admin/projects/finbox/apps/mcp/skills/finbox-opc-cfo/SKILL.md)，包含 6 套标准作业剧本，可直接复制或加载到 DeepSeek Harness / 其他智能体中。

## 6. 一人公司实战对话示例

1. 「我 2026-12-20 用个人微信垫付了 380 元刻章费，有发票（号 26120009），帮我登记股东往来并生成草稿凭证。」
2. 「把我桌面 `12月发票` 文件夹里的数电票全部上传到 FinBox，汇总识别结果，仅对抬头正常的票据生成草稿凭证。」
3. 「帮我跑一下 2026-12 的月底对账体检，列出未入账流水、待补票垫付、草稿凭证和结转前置条件。」
4. 「查一下 2026-Q4 的报税清单和电子税局栏次照抄表，告诉我要不要零申报。」
5. 「个税我已经在扣缴端零申报完了，回执编号 `IIT-202612-001`，帮我勾选报税清单归档。」
6. 「把我桌面 `2026-12对账单.xlsx` 导入 FinBox 并跑完自动归类、发票匹配和互转检测，汇总待确认流水和期末银行余额调节表。」
