# DeepSeek Harness 接入指南（FinBox MCP Server）

本方案通过独立的本地 MCP 服务 [apps/mcp](file:///c:/Users/admin/projects/finbox/apps/mcp) 将 FinBox 的核心财税接口安全暴露给 **DeepSeek Harness（`@deepseek-ai/dsh`）** 及其他兼容 MCP 的智能体。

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

无需手动克隆源码，直接用 `npx` 启动本地 Web UI：

```powershell
npx @deepseek-ai/dsh@latest web
```

> 注：`@deepseek-ai/dsh` 当前仅发布了预发行版（如 `0.3.0-rc.4`），npm 11 不带版本标签直接跑 `npx @deepseek-ai/dsh` 会报错 `ETARGET`，务必带上 `@latest`（或指定 `@0.3.0-rc.4`）。

1. 启动后浏览器打开 `http://127.0.0.1:3080`；
2. 进入 **Settings → Models**，填入你的 **DeepSeek API Key**（也可填其他 OpenAI 兼容模型地址）并保存。

## 3. 配置鉴权环境变量与 MCP 挂载

### 3.1 设置 FinBox 登录环境变量（推荐，勿写入 Git）

在当前 PowerShell 会话设置（或写入 Windows 用户环境变量）：

```powershell
$env:FINBOX_API_URL = "http://127.0.0.1:8100"
$env:FINBOX_EMAIL = "你的 FinBox 登录邮箱"
$env:FINBOX_PASSWORD = "你的 FinBox 登录密码"
# 多账套场景可选：
# $env:FINBOX_DEFAULT_BOOK_ID = "账套 UUID"
```

### 3.2 挂载到 DeepSeek Harness（0.3.0-rc.4 桌面版，无需额外装插件）

DeepSeek Harness `0.3.0-rc.4` 已内置 `@deepseek-ai/dsh-mcp-manager`，直接编辑本机桌面版补丁文件：

`C:\Users\admin\.dsh\profiles\desktop\cordis.patch.yml`

将 [cordis.patch.example.yml](file:///c:/Users/admin/projects/finbox/apps/mcp/examples/cordis.patch.example.yml) 中的 `- id: mcp-manager` 段追加到该文件**末尾**（保持顶层 YAML 数组缩进）：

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
        toolLoading: eager
        toolCallTimeoutMs: 45000
```

> 提示：如果不希望配置 Windows 用户环境变量，也可直接把 `FINBOX_EMAIL` / `FINBOX_PASSWORD` 写成带引号的字符串（该文件在 `.dsh` 用户目录，不会进入本仓库 Git）。修改保存后**完全退出并重启 DeepSeek Harness 桌面版**即可生效。
>
> 如使用其他兼容客户端（如 `dsh-mcp-mgr` 插件 / Cursor / Claude 等），请参考 [mcp.example.json](file:///c:/Users/admin/projects/finbox/apps/mcp/examples/mcp.example.json)。

## 4. 已开放的工具与安全边界

- **只读查询**：`get_workspace_info`、`list_accounts`、`list_aux_items`、`get_dashboard_overview`、`get_trial_balance`、`get_financial_statements`、`list_vouchers`、`list_invoices`、`list_bank_accounts`、`list_bank_transactions`、`get_tax_calendar`
- **受控写入与测算**：
  - `create_voucher_draft`：仅保存 **草稿凭证（DRAFT）**，调用前校验末级科目与借贷 `Decimal` 平衡；
  - `upload_local_invoices`：扫描本地 `.xml` / `.ofd` / `.pdf`（单批最多 50 张，单文件 20MB 上限）并上传解析防重；
  - `calculate_tax_preview`：调用后端增值税/企税引擎试算并保存申报底稿；
  - `run_tax_health_scan`：查看历史体检报告或发起 8 项风险扫描（需 PRO 及以上套餐）。
- **内置提示词模板**：`finbox_opc_assistant`（一人公司/小微财税助手准则）。
- **硬性禁用操作**：不开放审核、过账、结账、反结账、红字冲销、删除账套/科目等不可逆接口；所有金额均由后端 `Decimal` 引擎计算。

## 5. 一人公司实战对话示例

1. 「帮我查看当前公司账套信息，并总结本月的货币资金、营业收入、净利润和待办提醒。」
2. 「把我桌面 `12月发票` 文件夹里的数电票全部上传到 FinBox，汇总解析成功、重复拦截和抬头预警的票据。」
3. 「我 2026-12-20 用个人微信垫付了 500 元刻章费，先查一下适用的末级科目，然后帮我生成一张草稿凭证（挂股东往来）。」
4. 「帮我试算 2026-Q4 的增值税和企业所得税预缴，告诉我离单季 30 万免税线还差多少。」
5. 「跑一下 2026-12 的财务报表勾稽校验和征期日历，告诉我下个月 15 号前要完成哪些申报。」
