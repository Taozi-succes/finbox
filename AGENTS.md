# FinBox 开发硬性约束（AGENTS.md）

所有开发者与 AI 代理在本仓库进行代码修改与界面迭代时，必须遵守以下规则：

1. **UI 零冗余描述铁律**（详见 [docs/UI_UX_SPEC.md](docs/UI_UX_SPEC.md)）
   - 严禁在登录页、页面顶部、区块标题、表单卡片、底部脚注中编写多余的自我解释型副标题、宣传口号、功能卖点列表或操作教学长句；页面标题保持 2–4 字克制产品名词，禁止“驾驶舱 / 解析中心 / 工作台 / 六大 / 三大 / 五维”等冗长头衔。
   - 标题下方如无必要一律留空；确需展示副信息时，仅保留具体业务实体或客观参数（如企业名称、统一社会信用代码、会计期间、基准日、会计准则名称）。
   - 空状态仅使用极简短语（如“暂无损益数据”“暂无待处理事项”）；表单通过简洁字段名与示例 `placeholder` 表达。
   - 禁止在业务页面堆砌工程内部状态、阶段路线图或冗长免责声明（运维探活收敛至 `/settings?tab=system`）。

2. **UI 组件优先与公共封装**
   - 优先使用 `apps/web/src/components/ui/` 中的 Radix / 统一原语（`Button`、`Badge`、`Input`/`PasswordInput`、`NativeSelect`、`Dialog`、`Popover`、`DropdownMenu`、`Tooltip`、`Alert`、`SegmentedControl`、`SectionHeader`、`PeriodInput`、`DatePicker`、`PrintPreviewDialog`、`FilterBar`、`SearchInput`、`RowActionMenu`）与共享组件（`PageHeader`、`EmptyState`、`NoBookEmptyState`、`StatStrip`、`TableSkeleton`、`useToast`）。
   - 禁止在页面中反复手写同类按钮、弹层、分段切换器、带眼睛密码框或金额符号拼接样板（金额统一调用 `formatRmb` / `formatCents`）；跨页复用的交互模式必须抽象为公共组件。

3. **零浮点财务精度**
   - 后端金额统一使用 `Decimal` 与 PostgreSQL `NUMERIC(18,2)`（单价/税率 `NUMERIC(18,6)`），严禁使用 `float` 参与财务计算。
   - 前端金额合计、差额与占比统一使用 `BigInt`（分单位），严禁浮点运算。

4. **三级隔离与不可变总账**
   - 所有账套级查询/写入严格走 `TenantBookScope`（`tenant_id` + `book_id`），写操作支持 `Idempotency-Key`。
   - 已过账凭证不可直接修改或删除，仅允许红字冲销；所有财务约束由领域层与数据库 CHECK 共同保障。

5. **环境与提交规范**
   - 当前环境为 Windows PowerShell 5.1：禁止使用 `&&` 或 `||` 拼接命令，使用 `;` 并检查 `$LASTEXITCODE`。
   - 代码变更完成后按影响面运行 `ruff` / `pytest` / `npm run typecheck` / `npm run build` / `npm run test:e2e` 验证。
   - 未经用户明确要求，禁止自动执行 `git commit` 或 `git push`。
