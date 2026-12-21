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

## 4. 四大核心底座

1. **不可变复式记账总账引擎**：`vouchers` 与 `voucher_lines` 通过数据库 CHECK 约束守住借贷必平、单边发生额与非负铁律；过账在同一事务内增量维护 `period_account_balances`（以 `aux_hash` 区分科目总余额与辅助核算维度余额）。
2. **公式驱动报表引擎**：报表行次与取数公式外置在 `packages/tax-rules/report_templates_default.json`，不硬编码科目号，同时支持双准则与企业自定义末级科目。
3. **版本化财税规则引擎**：`tax_policy_versions` 表按 `policy_code + version + effective_from/to` 存贮政策 JSONB 参数，确保税收政策变更后历史申报仍可准确复现。
4. **安全与可审计设计**：
   - 枚举字段采用 `VARCHAR(32)` + 显式数据库 `CHECK` 约束，避免后续商业化演进时的 `ALTER TYPE` 锁表风险。
   - `audit_logs` 为只追加审计日志，记录每次关键财务变更的前后快照、操作者与来源 IP。
   - 扩展适配器预留：`OCR/AI` 识票与第三方开票/税务直连平台（如乐企服务商）通过抽象接口解耦，后续有资质直接插拔。
