# FinBox 系统架构设计

## 1. 交付形态：一套代码，双形态交付

| 交付形态 | 适用场景 | 差异点 |
| :--- | :--- | :--- |
| **云端多租户 SaaS**（`DEPLOYMENT_MODE=SAAS`） | 自用企业、中小企业订阅、代账机构 | 公网 HTTPS 部署，多租户强隔离，启用套餐配额与云 OSS |
| **Docker 私有化部署**（`DEPLOYMENT_MODE=ON_PREMISE`） | 财务数据高敏企业、大型集团内网 | 同一套镜像 `docker compose up -d` 交付，配合离线 License 与 SeaweedFS (S3 兼容, Apache-2.0) |

## 2. 总体架构：模块化单体（Modular Monolith）

首期不盲目拆分微服务，避免分布式事务破坏复式记账原子性及增加私有化交付复杂度。后端采用 **FastAPI + SQLAlchemy 2.0 Async** 模块化单体，按业务领域严格划分包边界：

- `core/`：配置、精度工具、数据库、统一响应与异常、日志上下文、健康检查
- `models/`：核心关系型数据模型与数据库级财务约束
- `seeds/`：双准则科目表、税收政策、报表模板校验与加载器
- `modules/auth`：认证、令牌、会话（Phase 2）
- `modules/tenant`：租户、成员、RBAC、账套与辅助核算（Phase 2）
- `modules/ledger`：凭证、过账、余额引擎与期末结转（Phase 3）
- `modules/report`：账簿穿透与公式驱动报表引擎（Phase 4）
- `modules/invoice`：数电票 XML/PDF/OFD 解析与台账（Phase 5）
- `modules/banking`：银行流水导入与智能对账（Phase 5）
- `modules/asset`：固定资产折旧引擎（Phase 6）
- `modules/payroll`：薪酬社保与个税累计预扣引擎（Phase 6）
- `modules/tax`：全税种计算、版本化规则与税务风控（Phase 7）
- `modules/dashboard`：经营分析驾驶舱与商业化配额（Phase 8）

## 3. 三级数据隔离模型

```text
Tenant（租户/购买主体）
  └── Book（独立企业账套：统一社会信用代码、会计准则、纳税身份、记账本位币）
        └── FiscalPeriod（会计期间 YYYY-MM：OPEN -> CLOSED -> LOCKED）
```

所有账套级业务表强制包含 `tenant_id` 与 `book_id` 复合索引及外键。在 Phase 2 接入认证后，统一通过请求级上下文注入租户与账套范围，杜绝跨客户串账风险。

## 4. 六大核心工程底座

1. **全局 ORM 租户/账套隔离作用域（`TenantBookScope`）**：通过 SQLAlchemy 2.0 `do_orm_execute` 全局事件拦截器 + `ContextVar`，自动为所有带 `TenantBookMixin` 的模型（及 `Book`/`TenantMember`）注入 `tenant_id` 与 `book_id` 条件，从底层杜绝手写查询漏传条件造成的跨客户串账。
2. **写操作强幂等底座（`Idempotency-Key`）**：通过 `idempotency_keys` 持久化表与 `execute_idempotent` 辅助层，支持建账、凭证录入/过账、期初保存、批量导票等核心写接口防重放与请求体指纹冲突检测。
3. **商业化特性门控与配额（`FeatureGuard`）**：统一在 `core/features.py` 维护套餐能力矩阵（`FREE / STARTER / PRO / ENTERPRISE / ON_PREMISE`），以 `require_feature`、账套/成员配额守卫及前端门控组件驱动商业售卖，无需散落 `if plan == ...`。
4. **不可变复式记账总账与独立锁账（`TransactionsLocking`）**：`vouchers` 与 `voucher_lines` 通过数据库 CHECK 约束守住借贷必平、单边发生额与非负铁律；过账在同一事务内增量维护 `period_account_balances`；后续结合期间结账与按税期/模块锁账防止已申报期间被反改。
5. **公式驱动报表与版本化财税规则引擎**：报表行次与取数公式外置在 `packages/tax-rules/report_templates_default.json`；`tax_policy_versions` 表按 `policy_code + version + effective_from/to` 存贮政策 JSONB 参数，确保税收政策变更后历史申报仍可准确复现。
6. **银行流水 5 步状态机与统一批量/打印框架**：
   - Phase 5 银行流水按 **导入 → 规则自动归类 → 智能匹配发票/往来 → 内部互转排除 → 期末银行余额调节表** 推进。
   - Phase 3/4 统一异步批量动作（带逐条失败报告）与标准化 HTML → PDF 凭证/报表打印。
   - 枚举字段采用 `VARCHAR(32)` + 显式数据库 `CHECK` 约束；`audit_logs` 为只追加审计日志；预留 `OCR/AI` 识票与第三方开票/税务直连平台适配器。

## 5. UI/UX 设计与交互规范

详见 [UI_UX_SPEC.md](UI_UX_SPEC.md)（全浅色双栏工作台、居中审计纸张报表、**严禁多余冗余 UI 描述字段的零废话文案铁律**、右侧抽屉穿透、`Ctrl+K` 万能搜索、`+ 快捷新建`、多账套切换与收藏夹、3 步冷启动向导及吸底合计条）。
