export interface ApiEnvelope<T> {
  code: string;
  message: string;
  data: T | null;
  request_id: string;
}

export interface ComponentStatus {
  status: "up" | "down";
  latency_ms: number;
  error?: string;
}

export interface ReadyzData {
  service: string;
  version: string;
  deployment_mode: "SAAS" | "ON_PREMISE";
  components: {
    postgres: ComponentStatus;
    redis: ComponentStatus;
    storage: ComponentStatus;
  };
}

export interface AccountingStandardSummary {
  code: "SMALL_ENTERPRISE" | "ENTERPRISE";
  name: string;
  version: string;
  description: string;
  total_accounts: number;
  leaf_accounts: number;
  max_level: number;
}

export interface TaxPolicySummary {
  policy_code: string;
  version: number;
  name: string;
  effective_from: string;
  effective_to: string | null;
  is_active: boolean;
}

export interface ReportTemplateSummary {
  standard: "SMALL_ENTERPRISE" | "ENTERPRISE";
  report_type: string;
  name: string;
  line_count: number;
}

export interface StandardsMeta {
  accounting_standards: AccountingStandardSummary[];
  tax_policies: TaxPolicySummary[];
  report_templates: ReportTemplateSummary[];
}

export interface UserSummary {
  id: string;
  email: string;
  phone: string | null;
  full_name: string;
  is_active: boolean;
  last_login_at: string | null;
}

export interface TenantSummary {
  id: string;
  name: string;
  code: string;
  plan: string;
  status: string;
  max_books: number;
  max_members: number;
  storage_quota_mb: number;
  features: string[];
  expires_at?: string | null;
  subscription_expired?: boolean;
}

export interface MembershipSummary {
  tenant_id: string;
  tenant_name: string;
  tenant_code: string;
  plan: string;
  role: string;
}

export interface AuthTokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: UserSummary;
  active_tenant: TenantSummary;
  active_role: string;
  memberships: MembershipSummary[];
}

export interface MeResponse {
  user: UserSummary;
  active_tenant: TenantSummary;
  active_role: string;
  memberships: MembershipSummary[];
}

export interface PlanCatalogItem {
  plan: "FREE" | "STARTER" | "PRO" | "ENTERPRISE" | "ON_PREMISE";
  display_name: string;
  default_max_books: number;
  default_max_members: number;
  default_storage_quota_mb: number;
  monthly_price_cny: string;
  description: string;
  features: string[];
}

export interface LicenseStatusSummary {
  deployment_mode: string;
  machine_fingerprint: string;
  public_key_configured: boolean;
  status: "VALID" | "EXPIRED" | "INVALID" | "NOT_CONFIGURED";
  license_id: string | null;
  licensee_name: string | null;
  plan: string | null;
  max_books: number | null;
  max_members: number | null;
  storage_quota_mb: number | null;
  features: string[];
  issued_at: string | null;
  expires_at: string | null;
  days_remaining: number | null;
  hardware_fingerprint: string;
  message: string;
}

export interface TenantDetail {
  id: string;
  name: string;
  code: string;
  plan: string;
  status: string;
  books_used: number;
  max_books: number;
  members_used: number;
  max_members: number;
  storage_used_bytes: number;
  storage_used_mb: string;
  storage_quota_mb: number;
  features: string[];
  expires_at: string | null;
  subscription_expired: boolean;
  days_until_expiry: number | null;
  deployment_mode: string;
  license_status: LicenseStatusSummary | null;
  created_at: string;
}

export interface MemberItem {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  phone: string | null;
  role: string;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface DeleteAccountResponse {
  deleted: boolean;
  purged_tenants: string[];
}

export interface DeleteBookResponse {
  deleted: boolean;
  book_id: string;
  book_name: string;
}

export interface RemoveMemberResponse {
  removed: boolean;
  member_id: string;
}

export type AccountingStandard = "SMALL_ENTERPRISE" | "ENTERPRISE";
export type TaxpayerType = "SMALL_SCALE" | "GENERAL";
export type VatFrequency = "MONTHLY" | "QUARTERLY";
export type AuxType = "CUSTOMER" | "SUPPLIER" | "DEPARTMENT" | "PROJECT" | "EMPLOYEE";
export type MemberRole =
  | "OWNER"
  | "ADMIN"
  | "CHIEF_ACCOUNTANT"
  | "ACCOUNTANT"
  | "CASHIER"
  | "VIEWER";

export interface BookItem {
  id: string;
  tenant_id: string;
  name: string;
  credit_code: string;
  accounting_standard: AccountingStandard;
  taxpayer_type: TaxpayerType;
  vat_filing_frequency: VatFrequency;
  start_period: string;
  current_period: string;
  base_currency: string;
  region_code: string;
  status: "ACTIVE" | "ARCHIVED";
  opening_balanced: boolean;
  opening_locked: boolean;
  created_at: string;
  updated_at: string;
}

export interface BookCreatedResponse extends BookItem {
  seeded_accounts_count: number;
  seeded_leaf_accounts_count: number;
  seeded_tax_policies_count: number;
  initial_period: string;
}

export interface AccountItem {
  id: string;
  code: string;
  name: string;
  parent_id: string | null;
  level: number;
  category: "ASSET" | "LIABILITY" | "EQUITY" | "COST" | "PROFIT_LOSS";
  normal_balance: "DEBIT" | "CREDIT";
  is_leaf: boolean;
  aux_types: AuxType[];
  cash_flow_flag: "CASH" | "NON_CASH";
  is_active: boolean;
  is_system: boolean;
}

export interface AuxItem {
  id: string;
  aux_type: AuxType;
  code: string;
  name: string;
  tax_no: string | null;
  contact_info: Record<string, unknown>;
  is_active: boolean;
  created_at: string;
}

export interface OpeningBalanceRow {
  account_id: string;
  code: string;
  name: string;
  category: "ASSET" | "LIABILITY" | "EQUITY" | "COST" | "PROFIT_LOSS";
  normal_balance: "DEBIT" | "CREDIT";
  level: number;
  opening_debit: string;
  opening_credit: string;
  ytd_debit: string;
  ytd_credit: string;
}

export interface TrialBalanceSummary {
  start_period: string;
  total_opening_debit: string;
  total_opening_credit: string;
  opening_diff: string;
  is_opening_balanced: boolean;
  assets_net: string;
  liabilities_net: string;
  equity_net: string;
  cost_net: string;
  pnl_net: string;
  equation_diff: string;
  is_equation_balanced: boolean;
  opening_locked: boolean;
  status: "BALANCED" | "UNBALANCED";
}

export interface OpeningBalancesResponse {
  book_id: string;
  start_period: string;
  rows: OpeningBalanceRow[];
  trial_balance: TrialBalanceSummary;
}

export interface AuditLogItem {
  id: string;
  tenant_id: string | null;
  book_id: string | null;
  actor_user_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string;
  before_data: Record<string, unknown> | null;
  after_data: Record<string, unknown> | null;
  ip_address: string | null;
  request_id: string | null;
  created_at: string;
}

export interface AuditLogPage {
  total: number;
  limit: number;
  offset: number;
  items: AuditLogItem[];
}

export type VoucherStatus = "DRAFT" | "APPROVED" | "POSTED";
export type VoucherSourceType =
  | "MANUAL"
  | "INVOICE"
  | "BANKING"
  | "PAYROLL"
  | "ASSET"
  | "TAX"
  | "CLOSING"
  | "OPENING"
  | "REVERSAL";
export type LockModule =
  | "ALL"
  | "LEDGER"
  | "INVOICE"
  | "BANKING"
  | "PAYROLL"
  | "ASSET"
  | "TAX";

export interface VoucherAuxDisplay {
  aux_type: AuxType;
  id: string;
  code: string;
  name: string;
}

export interface VoucherLineItem {
  id: string;
  line_no: number;
  account_id: string;
  account_code: string;
  account_name: string;
  summary: string;
  debit_amount: string;
  credit_amount: string;
  quantity: string | null;
  unit_price: string | null;
  aux_items: Record<string, string>;
  aux_display: VoucherAuxDisplay[];
}

export interface VoucherAttachmentItem {
  id: string;
  voucher_id: string;
  file_name: string;
  content_type: string;
  file_size: number;
  sha256: string;
  uploaded_by: string | null;
  created_at: string;
}

export interface VoucherSummaryItem {
  id: string;
  period: string;
  voucher_word: string;
  voucher_no: number;
  voucher_no_display: string;
  voucher_date: string;
  summary: string;
  attachment_count: number;
  status: VoucherStatus;
  is_reversed: boolean;
  reversal_of_id: string | null;
  source_type: VoucherSourceType;
  total_debit: string;
  total_credit: string;
  line_count: number;
  created_by_name: string | null;
  approved_by_name: string | null;
  posted_by_name: string | null;
  created_at: string;
  posted_at: string | null;
}

export interface VoucherDetail extends VoucherSummaryItem {
  source_id: string | null;
  total_debit_upper: string;
  created_by: string | null;
  approved_by: string | null;
  approved_at: string | null;
  posted_by: string | null;
  updated_at: string;
  lines: VoucherLineItem[];
  attachments: VoucherAttachmentItem[];
}

export interface VoucherListPage {
  total: number;
  limit: number;
  offset: number;
  sum_debit: string;
  sum_credit: string;
  items: VoucherSummaryItem[];
}

export interface BatchItemResult {
  item_id: string;
  label: string | null;
  success: boolean;
  error_code: string | null;
  message: string | null;
}

export interface BatchActionResult {
  action: string;
  total: number;
  succeeded: number;
  failed: number;
  results: BatchItemResult[];
}

export interface RenumberResult {
  period: string;
  voucher_word: string;
  total_vouchers: number;
  renumbered_count: number;
  mappings: { voucher_id: string; old_no: number; new_no: number }[];
}

export interface SummarySuggestion {
  text: string;
  source: "HISTORY" | "PRESET";
  count: number;
}

export interface FiscalPeriodItem {
  id: string;
  period: string;
  year: number;
  month: number;
  status: "OPEN" | "CLOSED" | "LOCKED";
  closed_at: string | null;
  closed_by: string | null;
  total_vouchers: number;
  draft_count: number;
  approved_count: number;
  posted_count: number;
  is_current: boolean;
}

export interface PeriodBalanceRow {
  account_id: string;
  code: string;
  name: string;
  category: string;
  normal_balance: string;
  aux_hash: string;
  aux_snapshot: Record<string, { id?: string; code?: string; name?: string }>;
  opening_debit: string;
  opening_credit: string;
  period_debit: string;
  period_credit: string;
  ending_debit: string;
  ending_credit: string;
  ytd_debit: string;
  ytd_credit: string;
}

export interface PeriodBalancesResponse {
  period: string;
  total_opening_debit: string;
  total_opening_credit: string;
  total_period_debit: string;
  total_period_credit: string;
  total_ending_debit: string;
  total_ending_credit: string;
  is_opening_balanced: boolean;
  is_period_balanced: boolean;
  is_ending_balanced: boolean;
  rows: PeriodBalanceRow[];
}

export interface ClosingCheckItem {
  code: string;
  label: string;
  severity: "BLOCKER" | "WARNING";
  passed: boolean;
  message: string;
}

export interface PnlTransferPreview {
  is_year_end: boolean;
  revenue_total: string;
  expense_total: string;
  net_profit: string;
  pnl_account_count: number;
  prior_year_adj_amount: string;
  year_end_profit_to_transfer: string;
  appropriation_to_transfer: string;
  profit_account_code: string;
  profit_account_name: string;
  retained_account_code: string;
  retained_account_name: string;
}

export interface ClosingPreviewResponse {
  period: string;
  next_period: string;
  period_status: string;
  can_close: boolean;
  checks: ClosingCheckItem[];
  pnl_preview: PnlTransferPreview;
}

export interface ClosePeriodResult {
  closed_period: string;
  next_period: string;
  closing_voucher_ids: string[];
  closing_voucher_nos: string[];
  net_profit: string;
  year_end_transferred: string;
  carried_forward_rows: number;
  trial_balance_ending_debit: string;
  trial_balance_ending_credit: string;
}

export interface ReopenPeriodResult {
  reopened_period: string;
  removed_next_period: string;
  removed_closing_voucher_count: number;
}

export interface TransactionLockItem {
  id: string;
  module: LockModule;
  lock_date: string;
  lock_period: string;
  reason: string;
  is_active: boolean;
  locked_by: string | null;
  locked_by_name: string | null;
  locked_at: string;
  unlocked_by: string | null;
  unlocked_by_name: string | null;
  unlocked_at: string | null;
  unlock_reason: string | null;
}

export type BalanceDirection = "借" | "贷" | "平";
export type ReportPeriodType = "MONTH" | "QUARTER" | "YTD";

export interface ChronologicalLedgerRow {
  voucher_id: string;
  line_id: string;
  period: string;
  voucher_date: string;
  voucher_word: string;
  voucher_no: number;
  voucher_no_display: string;
  line_no: number;
  status: VoucherStatus;
  source_type: VoucherSourceType;
  account_id: string;
  account_code: string;
  account_name: string;
  summary: string;
  aux_display: VoucherAuxDisplay[];
  debit_amount: string;
  credit_amount: string;
}

export interface ChronologicalLedgerResponse {
  period_from: string;
  period_to: string;
  include_unposted: boolean;
  total: number;
  limit: number;
  offset: number;
  sum_debit: string;
  sum_credit: string;
  items: ChronologicalLedgerRow[];
}

export interface TrialBalanceLedgerRow {
  account_id: string;
  code: string;
  name: string;
  parent_id: string | null;
  level: number;
  category: string;
  normal_balance: string;
  is_leaf: boolean;
  opening_debit: string;
  opening_credit: string;
  period_debit: string;
  period_credit: string;
  ending_debit: string;
  ending_credit: string;
  ytd_debit: string;
  ytd_credit: string;
}

export interface TrialBalanceLedgerResponse {
  period_from: string;
  period_to: string;
  total_opening_debit: string;
  total_opening_credit: string;
  total_period_debit: string;
  total_period_credit: string;
  total_ending_debit: string;
  total_ending_credit: string;
  total_ytd_debit: string;
  total_ytd_credit: string;
  is_opening_balanced: boolean;
  is_period_balanced: boolean;
  is_ending_balanced: boolean;
  rows: TrialBalanceLedgerRow[];
}

export interface GeneralLedgerRow {
  row_type: "OPENING" | "PERIOD_SUBTOTAL" | "YTD_SUBTOTAL";
  period: string;
  label: string;
  debit_amount: string;
  credit_amount: string;
  direction: BalanceDirection;
  balance: string;
}

export interface GeneralLedgerAccountBlock {
  account_id: string;
  code: string;
  name: string;
  category: string;
  normal_balance: string;
  rows: GeneralLedgerRow[];
}

export interface GeneralLedgerResponse {
  period_from: string;
  period_to: string;
  accounts: GeneralLedgerAccountBlock[];
}

export interface SubsidiaryLedgerRow {
  row_type: "OPENING" | "ENTRY" | "PERIOD_SUBTOTAL" | "YTD_SUBTOTAL";
  period: string;
  voucher_id: string | null;
  voucher_date: string | null;
  voucher_no_display: string | null;
  source_type: string | null;
  account_code: string | null;
  account_name: string | null;
  summary: string;
  aux_display: VoucherAuxDisplay[];
  debit_amount: string;
  credit_amount: string;
  direction: BalanceDirection;
  balance: string;
}

export interface SubsidiaryLedgerResponse {
  account_id: string | null;
  account_code: string;
  account_name: string;
  normal_balance: string;
  is_leaf: boolean;
  period_from: string;
  period_to: string;
  aux_type: string | null;
  aux_item_id: string | null;
  aux_item_name: string | null;
  opening_direction: BalanceDirection;
  opening_balance: string;
  total_debit: string;
  total_credit: string;
  ending_direction: BalanceDirection;
  ending_balance: string;
  rows: SubsidiaryLedgerRow[];
}

export interface MultiColumnMeta {
  code: string;
  name: string;
  account_id: string;
}

export interface MultiColumnParentOption {
  id: string;
  code: string;
  name: string;
  normal_balance: string;
}

export interface MultiColumnLedgerRow {
  row_type: "OPENING" | "ENTRY" | "PERIOD_SUBTOTAL" | "YTD_SUBTOTAL";
  period: string;
  voucher_id: string | null;
  voucher_date: string | null;
  voucher_no_display: string | null;
  summary: string;
  debit_amount: string;
  credit_amount: string;
  direction: BalanceDirection;
  balance: string;
  column_amounts: Record<string, string>;
}

export interface MultiColumnLedgerResponse {
  account_id: string;
  account_code: string;
  account_name: string;
  normal_balance: string;
  period_from: string;
  period_to: string;
  columns: MultiColumnMeta[];
  available_parents: MultiColumnParentOption[];
  rows: MultiColumnLedgerRow[];
}

export interface AuxBalanceLedgerRow {
  aux_type: AuxType;
  aux_item_id: string;
  aux_code: string;
  aux_name: string;
  account_id: string;
  account_code: string;
  account_name: string;
  normal_balance: string;
  opening_debit: string;
  opening_credit: string;
  period_debit: string;
  period_credit: string;
  ending_debit: string;
  ending_credit: string;
  ytd_debit: string;
  ytd_credit: string;
}

export interface AuxBalanceLedgerResponse {
  aux_type: AuxType;
  period_from: string;
  period_to: string;
  total_opening_debit: string;
  total_opening_credit: string;
  total_period_debit: string;
  total_period_credit: string;
  total_ending_debit: string;
  total_ending_credit: string;
  rows: AuxBalanceLedgerRow[];
}

export interface BalanceSheetLine {
  line_no: number;
  section: string;
  label: string;
  formula: string;
  account_codes: string[];
  ending_amount: string;
  beginning_amount: string;
  is_subtotal: boolean;
  is_total: boolean;
}

export interface BalanceSheetResponse {
  standard: AccountingStandard;
  report_name: string;
  period: string;
  year_start_period: string;
  assets_lines: BalanceSheetLine[];
  liabilities_equity_lines: BalanceSheetLine[];
  assets_ending_total: string;
  liabilities_equity_ending_total: string;
  assets_beginning_total: string;
  liabilities_equity_beginning_total: string;
  ending_diff: string;
  beginning_diff: string;
  is_ending_balanced: boolean;
  is_beginning_balanced: boolean;
  unclosed_pnl_ending: string;
}

export interface StatementPeriodLine {
  line_no: number;
  section: string;
  label: string;
  formula: string;
  account_codes: string[];
  cf_buckets: string[];
  current_amount: string;
  ytd_amount: string;
  is_subtotal: boolean;
  is_total: boolean;
}

export interface IncomeStatementResponse {
  standard: AccountingStandard;
  report_name: string;
  period: string;
  period_type: ReportPeriodType;
  current_period_label: string;
  lines: StatementPeriodLine[];
  current_net_profit: string;
  ytd_net_profit: string;
}

export interface CashFlowStatementResponse {
  standard: AccountingStandard;
  report_name: string;
  period: string;
  period_type: ReportPeriodType;
  current_period_label: string;
  lines: StatementPeriodLine[];
  current_net_increase: string;
  ytd_net_increase: string;
  current_cash_begin: string;
  current_cash_end: string;
  ytd_cash_begin: string;
  ytd_cash_end: string;
  bs_monetary_funds_ending: string;
  cash_tie_diff: string;
  is_cash_tied: boolean;
}

export interface CashFlowDrilldownItem {
  voucher_id: string;
  voucher_line_id: string;
  period: string;
  voucher_date: string;
  voucher_no_display: string;
  summary: string;
  account_code: string;
  account_name: string;
  bucket: string;
  debit_amount: string;
  credit_amount: string;
  cash_impact: string;
}

export interface CashFlowDrilldownResponse {
  period: string;
  period_type: ReportPeriodType;
  line_no: number;
  label: string;
  buckets: string[];
  total_amount: string;
  items: CashFlowDrilldownItem[];
}

export interface ReconciliationCheckItem {
  code: string;
  label: string;
  lhs_label: string;
  lhs_amount: string;
  rhs_label: string;
  rhs_amount: string;
  diff: string;
  passed: boolean;
  message: string;
}

export interface ReportReconciliationResponse {
  period: string;
  all_passed: boolean;
  checks: ReconciliationCheckItem[];
}

export type InvoiceDirection = "INPUT" | "OUTPUT";
export type InvoiceType = "VAT_SPECIAL" | "VAT_NORMAL" | "DIGITAL_SPECIAL" | "DIGITAL_NORMAL";
export type InvoiceFileFormat = "XML" | "PDF" | "OFD" | "MANUAL";
export type InvoiceTitleCheckStatus = "PASS" | "WARN" | "MISMATCH";
export type InvoiceStatus = "PENDING" | "VOUCHERED" | "VOIDED";

export interface InvoiceItemLine {
  id: string;
  line_no: number;
  goods_name: string;
  specification: string;
  unit: string;
  quantity: string | null;
  unit_price: string | null;
  amount: string;
  tax_rate: string | null;
  tax_amount: string;
}

export interface InvoiceSummaryItem {
  id: string;
  direction: InvoiceDirection;
  invoice_type: InvoiceType;
  invoice_no: string;
  invoice_code: string;
  issue_date: string;
  period: string;
  buyer_name: string;
  buyer_tax_no: string;
  seller_name: string;
  seller_tax_no: string;
  amount_excl_tax: string;
  tax_rate: string | null;
  tax_amount: string;
  total_amount: string;
  is_red_letter: boolean;
  title_check_status: InvoiceTitleCheckStatus;
  title_check_message: string;
  file_format: InvoiceFileFormat;
  file_name: string | null;
  file_size: number;
  file_sha256: string | null;
  status: InvoiceStatus;
  suggested_account_code: string | null;
  suggested_account_reason: string;
  suggested_confidence: string | null;
  aux_type: string | null;
  aux_item_id: string | null;
  voucher_id: string | null;
  voucher_no_display: string | null;
  voucher_status: string | null;
  created_at: string;
}

export interface InvoiceDetail extends InvoiceSummaryItem {
  remark: string;
  parsed_payload: Record<string, unknown>;
  items: InvoiceItemLine[];
  updated_at: string;
}

export interface InvoiceListPage {
  total: number;
  limit: number;
  offset: number;
  sum_amount_excl_tax: string;
  sum_tax_amount: string;
  sum_total_amount: string;
  pending_count: number;
  vouchered_count: number;
  mismatch_count: number;
  items: InvoiceSummaryItem[];
}

export interface InvoiceUploadItemResult {
  file_name: string;
  success: boolean;
  invoice_id: string | null;
  invoice_no: string | null;
  direction: string | null;
  title_check_status: string | null;
  error_code: string | null;
  message: string | null;
}

export interface InvoiceBatchUploadResponse {
  total: number;
  succeeded: number;
  failed: number;
  results: InvoiceUploadItemResult[];
}

export interface AdapterStatusInfo {
  ocr: { name: string; configured: boolean; description: string };
  ai_recommender: { name: string; configured: boolean; description: string };
}

export type BankTxnDirection = "IN" | "OUT";
export type BankTxnStatus =
  | "IMPORTED"
  | "CLASSIFIED"
  | "MATCHED"
  | "INTERNAL_TRANSFER"
  | "VOUCHERED"
  | "IGNORED";

export interface BankAccountItem {
  id: string;
  bank_name: string;
  account_name: string;
  account_no: string;
  account_id: string;
  account_code: string;
  account_name_ledger: string;
  opening_bank_balance: string;
  currency: string;
  is_active: boolean;
  txn_count: number;
  created_at: string;
}

export interface BankRuleItem {
  id: string;
  name: string;
  priority: number;
  direction: "IN" | "OUT" | "BOTH";
  match_field: "COUNTERPARTY" | "SUMMARY" | "BOTH";
  match_keyword: string;
  target_account_code: string;
  aux_type: string | null;
  aux_item_id: string | null;
  is_internal_transfer: boolean;
  summary_template: string;
  is_active: boolean;
  created_at: string;
}

export interface BankTxnItem {
  id: string;
  bank_account_id: string;
  bank_account_name: string;
  txn_date: string;
  period: string;
  direction: BankTxnDirection;
  amount: string;
  balance_after: string | null;
  counterparty_name: string;
  counterparty_account: string;
  summary: string;
  bank_serial_no: string;
  source_file_name: string | null;
  status: BankTxnStatus;
  rule_id: string | null;
  rule_name: string | null;
  target_account_code: string | null;
  matched_invoice_id: string | null;
  matched_invoice_no: string | null;
  matched_aux_type: string | null;
  matched_aux_item_id: string | null;
  transfer_pair_id: string | null;
  voucher_id: string | null;
  voucher_no_display: string | null;
  voucher_status: string | null;
  match_note: string;
  is_reconciled: boolean;
  reconciled_period: string | null;
  created_at: string;
}

export interface BankTxnListPage {
  total: number;
  limit: number;
  offset: number;
  sum_in: string;
  sum_out: string;
  status_counts: Record<string, number>;
  items: BankTxnItem[];
}

export interface BankImportResponse {
  bank_account_id: string;
  file_name: string;
  bank_preset: string;
  total_rows: number;
  imported_count: number;
  duplicate_count: number;
  failed_count: number;
  detected_columns: Record<string, string>;
  errors: { row_no?: number; message?: string }[];
}

export interface BankStepSummaryResponse {
  step: string;
  processed: number;
  updated: number;
  details: Record<string, number>;
}

export interface ReconciliationUnmatchedItem {
  item_id: string;
  txn_date: string;
  counterparty_or_summary: string;
  reference_no: string;
  amount: string;
  status: string;
}

export interface BankReconciliationResponse {
  bank_account_id: string;
  bank_name: string;
  account_name: string;
  account_no: string;
  ledger_account_code: string;
  ledger_account_name: string;
  period: string;
  book_ending_balance: string;
  bank_ending_balance: string;
  bank_in_not_book_items: ReconciliationUnmatchedItem[];
  bank_out_not_book_items: ReconciliationUnmatchedItem[];
  book_in_not_bank_items: ReconciliationUnmatchedItem[];
  book_out_not_bank_items: ReconciliationUnmatchedItem[];
  bank_in_not_book_total: string;
  bank_out_not_book_total: string;
  book_in_not_bank_total: string;
  book_out_not_bank_total: string;
  adjusted_book_balance: string;
  adjusted_bank_balance: string;
  diff: string;
  opening_diff: string;
  is_balanced: boolean;
}

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8100/api/v1";

const ACCESS_TOKEN_KEY = "finbox.access_token";
const REFRESH_TOKEN_KEY = "finbox.refresh_token";
const TENANT_ID_KEY = "finbox.tenant_id";

export function getStoredTokens() {
  if (typeof window === "undefined") {
    return { accessToken: null, refreshToken: null, tenantId: null };
  }
  return {
    accessToken: window.localStorage.getItem(ACCESS_TOKEN_KEY),
    refreshToken: window.localStorage.getItem(REFRESH_TOKEN_KEY),
    tenantId: window.localStorage.getItem(TENANT_ID_KEY),
  };
}

export function setStoredTokens(
  accessToken: string,
  refreshToken: string,
  tenantId?: string | null,
) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(ACCESS_TOKEN_KEY, accessToken);
  window.localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
  if (tenantId) {
    window.localStorage.setItem(TENANT_ID_KEY, tenantId);
  }
}

export function clearStoredTokens() {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(ACCESS_TOKEN_KEY);
  window.localStorage.removeItem(REFRESH_TOKEN_KEY);
  window.localStorage.removeItem(TENANT_ID_KEY);
}

export function createIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

async function fetchEnvelope<T>(
  path: string,
  init: RequestInit = {},
  timeoutMs = 8000,
): Promise<{ status: number; envelope: ApiEnvelope<T> }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init.headers ?? {}),
      },
      cache: "no-store",
      signal: controller.signal,
    });
    const contentType = response.headers.get("content-type") ?? "";
    if (!contentType.includes("application/json")) {
      throw new ApiError(
        `HTTP ${response.status} 非 JSON 响应`,
        response.status,
        "NON_JSON_RESPONSE",
      );
    }
    const envelope = (await response.json()) as ApiEnvelope<T>;
    return { status: response.status, envelope };
  } finally {
    clearTimeout(timer);
  }
}

let refreshInFlight: Promise<boolean> | null = null;

async function tryRefreshSession(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = (async () => {
    const { refreshToken, tenantId } = getStoredTokens();
    if (!refreshToken) return false;
    try {
      const { status, envelope } = await fetchEnvelope<AuthTokenResponse>("/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          refresh_token: refreshToken,
          tenant_id: tenantId || undefined,
        }),
      });
      if (status >= 200 && status < 300 && envelope.data) {
        setStoredTokens(
          envelope.data.access_token,
          envelope.data.refresh_token,
          envelope.data.active_tenant.id,
        );
        return true;
      }
      clearStoredTokens();
      return false;
    } catch {
      return false;
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
}

export async function apiRequest<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    auth?: boolean;
    idempotencyKey?: string;
    tenantId?: string;
    _retried?: boolean;
  } = {},
): Promise<T> {
  const {
    method = "GET",
    body,
    auth = true,
    idempotencyKey,
    tenantId,
    _retried = false,
  } = options;
  const headers: Record<string, string> = {};
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (auth) {
    const stored = getStoredTokens();
    if (stored.accessToken) {
      headers.Authorization = `Bearer ${stored.accessToken}`;
    }
    const activeTid = tenantId ?? stored.tenantId;
    if (activeTid) {
      headers["X-Tenant-ID"] = activeTid;
    }
  }
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }

  const { status, envelope } = await fetchEnvelope<T>(path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (status === 401 && auth && !_retried) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return apiRequest<T>(path, { ...options, _retried: true });
    }
  }

  if (status < 200 || status >= 300 || envelope.code !== "OK" || envelope.data === null) {
    throw new ApiError(envelope.message || `请求失败 (${status})`, status, envelope.code);
  }
  return envelope.data;
}

export async function apiUploadFile<T>(
  path: string,
  formData: FormData,
  _retried = false,
): Promise<T> {
  const headers: Record<string, string> = {};
  const stored = getStoredTokens();
  if (stored.accessToken) {
    headers.Authorization = `Bearer ${stored.accessToken}`;
  }
  if (stored.tenantId) {
    headers["X-Tenant-ID"] = stored.tenantId;
  }

  const { status, envelope } = await fetchEnvelope<T>(
    path,
    {
      method: "POST",
      headers,
      body: formData,
    },
    30000,
  );
  if (status === 401 && !_retried) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return apiUploadFile<T>(path, formData, true);
    }
  }
  if (status < 200 || status >= 300 || envelope.code !== "OK" || envelope.data === null) {
    throw new ApiError(envelope.message || `上传失败 (${status})`, status, envelope.code);
  }
  return envelope.data;
}

export async function apiFetchBlob(
  path: string,
  options: { method?: string; body?: unknown; _retried?: boolean } = {},
): Promise<{ blob: Blob; contentType: string }> {
  const { method = "GET", body, _retried = false } = options;
  const headers: Record<string, string> = {};
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const stored = getStoredTokens();
  if (stored.accessToken) {
    headers.Authorization = `Bearer ${stored.accessToken}`;
  }
  if (stored.tenantId) {
    headers["X-Tenant-ID"] = stored.tenantId;
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      cache: "no-store",
      signal: controller.signal,
    });
    if (response.status === 401 && !_retried) {
      const refreshed = await tryRefreshSession();
      if (refreshed) {
        return apiFetchBlob(path, { ...options, _retried: true });
      }
    }
    if (!response.ok) {
      let msg = `请求失败 (${response.status})`;
      let code = "HTTP_ERROR";
      try {
        const errBody = (await response.json()) as ApiEnvelope<unknown>;
        if (errBody.message) msg = errBody.message;
        if (errBody.code) code = errBody.code;
      } catch {
        // 非 JSON 错误体保留默认提示
      }
      throw new ApiError(msg, response.status, code);
    }
    const contentType = response.headers.get("content-type") ?? "application/octet-stream";
    return { blob: await response.blob(), contentType };
  } finally {
    clearTimeout(timer);
  }
}

export interface FixedAssetSummaryItem {
  id: string;
  asset_code: string;
  name: string;
  category: string;
  specification: string;
  location: string;
  department_aux_id: string | null;
  department_name: string | null;
  purchase_date: string;
  start_depreciation_period: string;
  depreciation_method: string;
  original_value: string;
  salvage_rate: string;
  salvage_value: string;
  useful_life_months: number;
  accumulated_depreciation: string;
  impairment_reserve: string;
  net_value: string;
  depreciated_months: number;
  remaining_months: number;
  asset_account_code: string;
  accumulated_dep_account_code: string;
  expense_account_code: string;
  status: string;
  disposal_date: string | null;
  disposal_period: string | null;
  disposal_voucher_id: string | null;
  disposal_voucher_no: string | null;
  remark: string;
  created_at: string;
}

export interface AssetChangeItem {
  id: string;
  change_date: string;
  period: string;
  change_type: string;
  before_data: Record<string, unknown>;
  after_data: Record<string, unknown>;
  reason: string;
  voucher_id: string | null;
  voucher_no: string | null;
  created_at: string;
}

export interface DepreciationRecordItem {
  id: string;
  asset_id: string;
  asset_code: string;
  asset_name: string;
  period: string;
  depreciation_method: string;
  opening_original_value: string;
  opening_accumulated_depreciation: string;
  depreciation_amount: string;
  ending_accumulated_depreciation: string;
  ending_net_value: string;
  expense_account_code: string;
  department_aux_id: string | null;
  department_name: string | null;
  voucher_id: string | null;
  voucher_no: string | null;
  created_at: string;
}

export interface FixedAssetDetail extends FixedAssetSummaryItem {
  initial_accumulated_depreciation: string;
  disposal_income: string;
  disposal_expense: string;
  changes: AssetChangeItem[];
  depreciation_records: DepreciationRecordItem[];
}

export interface AssetOverview {
  total_count: number;
  active_count: number;
  paused_count: number;
  fully_depreciated_count: number;
  disposed_count: number;
  total_original_value: string;
  total_accumulated_depreciation: string;
  total_net_value: string;
}

export interface AssetListResponse {
  overview: AssetOverview;
  items: FixedAssetSummaryItem[];
}

export interface DepreciationPreviewItem {
  asset_id: string;
  asset_code: string;
  name: string;
  category: string;
  department_name: string | null;
  depreciation_method: string;
  original_value: string;
  opening_accumulated_depreciation: string;
  planned_depreciation: string;
  ending_net_value: string;
  expense_account_code: string;
  already_depreciated: boolean;
  voucher_id: string | null;
  voucher_no: string | null;
}

export interface DepreciationPreviewResponse {
  period: string;
  eligible_count: number;
  already_depreciated_count: number;
  planned_total: string;
  posted_total: string;
  items: DepreciationPreviewItem[];
}

export interface DepreciationRunResponse {
  period: string;
  processed_count: number;
  skipped_count: number;
  total_depreciation: string;
  voucher_id: string | null;
  voucher_no: string | null;
  records: DepreciationRecordItem[];
}

export interface AssetVoucherSourceSummary {
  source_kind: "DEPRECIATION" | "DISPOSAL";
  title: string;
  period: string;
  subtitle: string;
  amount: string;
  asset_id: string | null;
}

export interface EmployeeItem {
  id: string;
  emp_code: string;
  name: string;
  id_type: string;
  id_number: string;
  phone: string;
  bank_name: string;
  bank_account_no: string;
  department_aux_id: string | null;
  department_name: string | null;
  employee_aux_id: string | null;
  expense_account_code: string;
  hire_date: string;
  leave_date: string | null;
  status: string;
  base_salary: string;
  post_allowance: string;
  social_security_base: string;
  housing_fund_base: string;
  pension_emp_rate: string;
  medical_emp_rate: string;
  unemployment_emp_rate: string;
  housing_fund_emp_rate: string;
  pension_co_rate: string;
  medical_co_rate: string;
  unemployment_co_rate: string;
  injury_co_rate: string;
  housing_fund_co_rate: string;
  ded_child_edu: string;
  ded_continuing_edu: string;
  ded_housing_loan: string;
  ded_housing_rent: string;
  ded_elderly_care: string;
  ded_infant_care: string;
  ded_other: string;
  monthly_special_additional_total: string;
  remark: string;
  created_at: string;
}

export interface PayrollItemLine {
  id: string;
  employee_id: string;
  emp_code: string;
  employee_name: string;
  id_number: string;
  department_name: string | null;
  period: string;
  tax_year: number;
  base_salary: string;
  post_allowance: string;
  bonus: string;
  overtime_pay: string;
  other_allowance: string;
  absence_deduction: string;
  gross_pay: string;
  emp_pension: string;
  emp_medical: string;
  emp_unemployment: string;
  emp_housing_fund: string;
  personal_social_security: string;
  personal_housing_fund: string;
  co_pension: string;
  co_medical: string;
  co_unemployment: string;
  co_injury: string;
  co_housing_fund: string;
  company_social_security: string;
  company_housing_fund: string;
  ded_child_edu: string;
  ded_continuing_edu: string;
  ded_housing_loan: string;
  ded_housing_rent: string;
  ded_elderly_care: string;
  ded_infant_care: string;
  ded_other: string;
  special_additional_deduction: string;
  ytd_months: number;
  ytd_gross_pay: string;
  ytd_basic_deduction: string;
  ytd_special_deduction: string;
  ytd_special_additional_deduction: string;
  ytd_other_deduction: string;
  ytd_taxable_income: string;
  tax_bracket_level: number;
  tax_rate: string;
  quick_deduction: string;
  ytd_tax_payable: string;
  ytd_tax_already_withheld: string;
  current_iit: string;
  net_pay: string;
  remark: string;
}

export interface PayrollRunSummary {
  id: string;
  period: string;
  tax_year: number;
  tax_month: number;
  pay_date: string;
  status: string;
  employee_count: number;
  total_gross_pay: string;
  total_personal_social_security: string;
  total_personal_housing_fund: string;
  total_company_social_security: string;
  total_company_housing_fund: string;
  total_special_additional_deduction: string;
  total_iit: string;
  total_net_pay: string;
  accrual_voucher_id: string | null;
  accrual_voucher_no: string | null;
  payment_voucher_id: string | null;
  payment_voucher_no: string | null;
  remark: string;
  created_at: string;
}

export interface PayrollRunDetail extends PayrollRunSummary {
  items: PayrollItemLine[];
}

export interface EmployeeYtdMonthRow {
  period: string;
  gross_pay: string;
  special_deduction: string;
  special_additional_deduction: string;
  ytd_months: number;
  ytd_gross_pay: string;
  ytd_basic_deduction: string;
  ytd_special_deduction: string;
  ytd_special_additional_deduction: string;
  ytd_taxable_income: string;
  tax_bracket_level: number;
  tax_rate: string;
  quick_deduction: string;
  ytd_tax_payable: string;
  ytd_tax_already_withheld: string;
  current_iit: string;
  net_pay: string;
}

export interface EmployeeYtdLedger {
  employee_id: string;
  emp_code: string;
  name: string;
  tax_year: number;
  months: EmployeeYtdMonthRow[];
}

export interface BookTaxProfile {
  id: string;
  book_id: string;
  city_tier: "URBAN" | "COUNTY" | "OTHER";
  use_preferential_vat_rate: boolean;
  surtax_reduction_eligible: boolean;
  cit_rate_mode: "SMALL_LOW_PROFIT" | "HIGH_TECH" | "STANDARD";
  cit_filing_frequency: "QUARTERLY" | "MONTHLY";
  employee_count_override: number | null;
  total_assets_override: string | null;
  industry_vat_burden_min: string;
  industry_vat_burden_max: string;
  large_balance_threshold: string;
  default_bank_account_code: string;
  remark: string;
  updated_at: string;
}

export interface TaxDeclarationRow {
  row_no: string;
  item: string;
  column_label: string;
  amount: string;
  hint: string;
}

export interface TaxFilingSummary {
  id: string;
  tax_type: "VAT_SURTAX" | "CIT_PREPAY";
  period_key: string;
  period_start: string;
  period_end: string;
  tax_year: number;
  filing_frequency: "MONTHLY" | "QUARTERLY";
  status: "DRAFT" | "CONFIRMED" | "FILED";
  due_date: string;
  taxable_base: string;
  exempt_amount: string;
  tax_payable: string;
  surtax_payable: string;
  tax_reduction: string;
  credit_carryforward: string;
  total_tax_due: string;
  accrual_voucher_id: string | null;
  accrual_voucher_no: string | null;
  payment_voucher_id: string | null;
  payment_voucher_no: string | null;
  filed_receipt_no: string;
  remark: string;
  created_at: string;
  updated_at: string;
}

export interface TaxFilingDetail extends TaxFilingSummary {
  policy_snapshot: Record<string, unknown>;
  input_overrides: Record<string, unknown>;
  calc_breakdown: Record<string, unknown> & {
    declaration_rows?: TaxDeclarationRow[];
    disqualify_reasons?: string[];
    small_low_profit_eligible?: boolean;
    applied_mode?: string;
    vat_exempt_saved?: string;
    exemption_applied?: boolean;
    edu_exempt_applied?: boolean;
    prior_credit_carryforward?: string;
    surtaxes?: Record<
      string,
      { rate: string; base: string; gross: string; reduction: string; payable: string; exempt?: boolean }
    >;
  };
  confirmed_at: string | null;
  filed_at: string | null;
}

export interface CitAdjustmentItem {
  id: string;
  tax_year: number;
  period_key: string;
  category: "ADD_BACK" | "DEDUCTION" | "LOSS_CARRYFORWARD";
  item_code: string;
  item_name: string;
  book_amount: string;
  tax_allowed_amount: string;
  adjustment_amount: string;
  legal_basis: string;
  remark: string;
  created_at: string;
}

export interface StampDutyEntryItem {
  id: string;
  tax_kind: "STAMP_DUTY" | "PROPERTY_TAX" | "LAND_USE_TAX" | "VEHICLE_VESSEL_TAX";
  tax_item_code: string;
  tax_item_name: string;
  contract_no: string;
  counterparty_name: string;
  sign_date: string;
  period: string;
  taxable_amount: string;
  tax_rate: string;
  gross_tax: string;
  reduction_rate: string;
  reduction_amount: string;
  net_tax: string;
  voucher_id: string | null;
  voucher_no: string | null;
  remark: string;
  created_at: string;
}

export interface StampDutyListResponse {
  total_taxable_amount: string;
  total_gross_tax: string;
  total_reduction_amount: string;
  total_net_tax: string;
  items: StampDutyEntryItem[];
}

export interface TaxCalendarItem {
  tax_type: string;
  tax_label: string;
  period_key: string;
  due_date: string;
  days_remaining: number;
  status: string;
  filing_id: string | null;
  total_tax_due: string;
}

export interface TaxCalendarResponse {
  year: number;
  as_of: string;
  upcoming_count: number;
  overdue_count: number;
  items: TaxCalendarItem[];
}

export interface TaxHealthFinding {
  check_code: string;
  title: string;
  severity: "PASS" | "WARN" | "HIGH";
  current_value: string;
  threshold: string;
  detail: string;
  suggestion: string;
}

export interface TaxHealthScanSummary {
  id: string;
  period: string;
  score: number;
  risk_level: "LOW" | "MEDIUM" | "HIGH";
  total_checks: number;
  passed_count: number;
  warn_count: number;
  high_risk_count: number;
  created_at: string;
}

export interface TaxHealthScanDetail extends TaxHealthScanSummary {
  metrics: Record<string, unknown>;
  findings: TaxHealthFinding[];
}

export interface TaxAdapterStatus {
  direct_filing: {
    name: string;
    configured: boolean;
    mode: string;
    description: string;
  };
  supported_platforms: string[];
}

export interface TaxVoucherSourceSummary {
  source_kind: "TAX_FILING" | "STAMP_DUTY";
  source_id: string;
  title: string;
  subtitle: string;
  period_key: string;
}

export interface DashboardKpis {
  cash_balance: string;
  month_revenue: string;
  month_cost: string;
  month_net_profit: string;
  ytd_revenue: string;
  ytd_cost: string;
  ytd_net_profit: string;
  ytd_gross_margin_pct: string;
  ar_total: string;
  ap_total: string;
  ytd_total_tax: string;
}

export interface PnlTrendPoint {
  period: string;
  revenue: string;
  cost: string;
  expenses: string;
  net_profit: string;
}

export interface CashFlowTrendPoint {
  period: string;
  inflow: string;
  outflow: string;
  net_flow: string;
  ending_cash: string;
}

export interface AgingBucketItem {
  bucket: string;
  label: string;
  amount: string;
  ratio_pct: string;
}

export interface AgingCounterpartyRow {
  counterparty_id: string;
  counterparty_name: string;
  total: string;
  days_0_30: string;
  days_31_60: string;
  days_61_90: string;
  days_90_plus: string;
}

export interface AgingSummary {
  account_code: string;
  title: string;
  as_of_date: string;
  total_balance: string;
  advance_balance: string;
  overdue_90_plus: string;
  buckets: AgingBucketItem[];
  top_counterparties: AgingCounterpartyRow[];
}

export interface TaxHealthSnapshot {
  scan_id: string;
  period: string;
  score: number;
  risk_level: string;
  high_risk_count: number;
  warn_count: number;
}

export interface DashboardTaxSummary {
  tax_year: number;
  vat_payable_ytd: string;
  surtax_payable_ytd: string;
  cit_payable_ytd: string;
  stamp_duty_ytd: string;
  iit_withheld_ytd: string;
  total_tax_ytd: string;
  total_reduction_ytd: string;
  latest_health_scan: TaxHealthSnapshot | null;
}

export interface DashboardTodoItem {
  code: string;
  severity: "INFO" | "WARN" | "HIGH";
  title: string;
  count: number;
  detail: string;
  href: string;
}

export interface DashboardSubscriptionSummary {
  plan: string;
  status: string;
  expires_at: string | null;
  subscription_expired: boolean;
  days_until_expiry: number | null;
  books_used: number;
  max_books: number;
  members_used: number;
  max_members: number;
  storage_used_mb: string;
  storage_quota_mb: number;
}

export interface DashboardOverviewResponse {
  book_id: string;
  book_name: string;
  period: string;
  months: number;
  kpis: DashboardKpis;
  pnl_trend: PnlTrendPoint[];
  cashflow_trend: CashFlowTrendPoint[];
  ar_aging: AgingSummary;
  ap_aging: AgingSummary;
  tax_summary: DashboardTaxSummary;
  todos: DashboardTodoItem[];
  subscription: DashboardSubscriptionSummary;
}

export interface OwnerTransactionItem {
  id: string;
  tx_type:
    | "ADVANCE_EXPENSE"
    | "REIMBURSEMENT"
    | "OWNER_LOAN_IN"
    | "OWNER_LOAN_OUT"
    | "OWNER_REPAY_IN";
  tx_date: string;
  period: string;
  counterparty_name: string;
  expense_account_code: string | null;
  expense_account_name: string | null;
  bank_account_code: string;
  amount: string;
  payment_channel:
    | "PERSONAL_WECHAT"
    | "PERSONAL_ALIPAY"
    | "PERSONAL_CARD"
    | "CORPORATE_BANK"
    | "CASH";
  has_invoice: boolean;
  invoice_no: string;
  summary: string;
  status: "DRAFT" | "VOUCHERED";
  voucher_id: string | null;
  voucher_no_display: string | null;
  created_at: string;
}

export interface OwnerSummaryMetrics {
  company_owes_owner: string;
  owner_owes_company: string;
  net_balance: string;
  total_advances: string;
  total_reimbursements: string;
  total_loans_in: string;
  total_loans_out: string;
  total_repays_in: string;
  unvouchered_count: number;
  missing_invoice_count: number;
  year_end_dividend_risk: boolean;
  risk_message: string;
  ledger_2241_credit_balance: string;
  ledger_1221_debit_balance: string;
}

export interface OwnerLedgerResponse {
  summary: OwnerSummaryMetrics;
  items: OwnerTransactionItem[];
}

export interface ETaxCopyRow {
  row_no: string;
  label: string;
  value: string;
  hint: string;
}

export interface TaxFilingGuideItem {
  item_code: string;
  title: string;
  portal_name: string;
  period_key: string;
  due_date: string;
  days_remaining: number;
  is_required: boolean;
  recommended_zero_filing: boolean;
  estimated_tax_due: string;
  is_completed: boolean;
  is_zero_filing: boolean;
  receipt_no: string;
  note: string;
  completed_at: string | null;
  step_guide: string;
  copy_rows: ETaxCopyRow[];
}

export interface TaxFilingGuideResponse {
  period: string;
  quarter_key: string;
  due_date: string;
  days_remaining: number;
  taxpayer_type: string;
  accounting_standard: string;
  completed_count: number;
  total_required_count: number;
  all_zero_recommended: boolean;
  estimated_total_tax: string;
  items: TaxFilingGuideItem[];
}

export type OwnerCapitalMethod = "MONETARY" | "INTANGIBLE" | "EQUIPMENT" | "OTHER";

export interface OwnerCapitalProfileItem {
  subscribed_capital: string;
  established_date: string | null;
  paid_in_deadline: string | null;
  shareholder_name: string;
  note: string;
}

export interface OwnerCapitalSummaryMetrics {
  subscribed_capital: string;
  paid_in_total: string;
  remaining_capital: string;
  completion_ratio_pct: string;
  days_to_deadline: number | null;
  is_overdue: boolean;
  equity_account_code: string;
  ledger_equity_credit_balance: string;
  contribution_count: number;
  unvouchered_count: number;
}

export interface OwnerCapitalContributionItem {
  id: string;
  contribution_date: string;
  period: string;
  shareholder_name: string;
  method: OwnerCapitalMethod;
  amount: string;
  bank_account_code: string;
  bank_receipt_no: string;
  summary: string;
  status: "DRAFT" | "VOUCHERED";
  voucher_id: string | null;
  voucher_no_display: string | null;
  stamp_duty_entry_id: string | null;
  created_at: string;
}

export interface OwnerCapitalResponse {
  profile: OwnerCapitalProfileItem;
  summary: OwnerCapitalSummaryMetrics;
  contributions: OwnerCapitalContributionItem[];
}

export interface OwnerCompensationPlanItem {
  plan_code: string;
  plan_label: string;
  monthly_salary: string;
  annual_salary: string;
  annual_bonus: string;
  company_taxable_profit: string;
  cit_tax: string;
  distributable_dividend: string;
  dividend_iit: string;
  salary_iit: string;
  bonus_iit: string;
  total_tax: string;
  net_to_owner: string;
  effective_tax_rate_pct: string;
  saved_vs_all_dividend: string;
  is_recommended: boolean;
}

export interface OwnerCompensationSimResponse {
  pre_tax_profit_before_salary: string;
  deduction_total: string;
  cit_small_low_profit_eligible: boolean;
  recommended_plan_code: string;
  recommendation_summary: string;
  plans: OwnerCompensationPlanItem[];
}

export interface MonthEndStepItem {
  step_no: number;
  code: string;
  title: string;
  status: "DONE" | "ACTION_NEEDED" | "WARNING";
  metric_text: string;
  action_label: string;
  action_href: string;
}

export interface MonthEndChecklistResponse {
  period: string;
  completed_steps: number;
  total_steps: number;
  ready_to_close: boolean;
  steps: MonthEndStepItem[];
}

export type ContractDirection = "SALES" | "PURCHASE";
export type ContractStatus = "DRAFT" | "ACTIVE" | "COMPLETED" | "TERMINATED";
export type ContractStampDutyItemCode =
  | "SALES_PURCHASE"
  | "TECH_CONTRACT"
  | "PROCESSING"
  | "LEASE_CONTRACT"
  | "LOAN_CONTRACT"
  | "NONE";
export type ContractPaymentChannel =
  | "CORPORATE_BANK"
  | "PERSONAL_WECHAT"
  | "PERSONAL_ALIPAY"
  | "CASH"
  | "OTHER";

export interface ContractMilestoneItem {
  id: string;
  stage_no: number;
  name: string;
  ratio_pct: string | null;
  planned_amount: string;
  due_date: string | null;
  trigger_condition: string;
  paid_amount: string;
  remaining_amount: string;
  status: "PENDING" | "PARTIAL" | "PAID" | "OVERDUE";
}

export interface ContractInvoiceLinkItem {
  id: string;
  invoice_id: string;
  invoice_no: string;
  issue_date: string;
  direction: string;
  counterparty_name: string;
  invoice_total_amount: string;
  is_red_letter: boolean;
  allocated_amount: string;
  note: string;
  created_at: string;
}

export interface ContractPaymentLinkItem {
  id: string;
  milestone_id: string | null;
  milestone_name: string | null;
  bank_transaction_id: string | null;
  bank_summary: string | null;
  bank_counterparty_name: string | null;
  payment_date: string;
  amount: string;
  channel: ContractPaymentChannel;
  note: string;
  created_at: string;
}

export interface ContractSummaryMetrics {
  sales_total: string;
  sales_invoiced: string;
  sales_uninvoiced: string;
  sales_paid: string;
  sales_unpaid: string;
  sales_ar_balance: string;
  sales_overdue: string;
  purchase_total: string;
  purchase_unpaid: string;
  purchase_ap_balance: string;
  active_count: number;
  stamp_duty_linked_count: number;
  small_scale_quarter_key: string | null;
  small_scale_quarter_invoiced_excl_tax: string | null;
  small_scale_quarter_remaining_exempt: string | null;
  small_scale_active_sales_uninvoiced_excl_tax: string | null;
  small_scale_exceed_warning: boolean;
}

export interface ContractListItem {
  id: string;
  contract_no: string;
  title: string;
  direction: ContractDirection;
  status: ContractStatus;
  counterparty_name: string;
  counterparty_tax_no: string;
  sign_date: string;
  start_date: string | null;
  end_date: string | null;
  total_amount: string;
  tax_rate: string | null;
  amount_excl_tax: string;
  tax_amount: string;
  invoiced_amount: string;
  uninvoiced_amount: string;
  paid_amount: string;
  unpaid_amount: string;
  ar_ap_balance: string;
  overdue_amount: string;
  stamp_duty_item_code: ContractStampDutyItemCode | null;
  stamp_duty_entry_id: string | null;
  file_name: string | null;
  file_format: string | null;
  has_file: boolean;
  milestone_count: number;
  invoice_count: number;
  payment_count: number;
  created_at: string;
}

export interface ContractListResponse {
  summary: ContractSummaryMetrics;
  items: ContractListItem[];
}

export interface ContractDetailResponse extends ContractListItem {
  aux_item_id: string | null;
  file_size: number;
  ai_extracted_summary: Record<string, unknown>;
  remark: string;
  milestones: ContractMilestoneItem[];
  invoice_links: ContractInvoiceLinkItem[];
  payment_links: ContractPaymentLinkItem[];
}

export interface CandidateInvoiceItem {
  invoice_id: string;
  invoice_no: string;
  issue_date: string;
  direction: string;
  counterparty_name: string;
  total_amount: string;
  allocated_amount: string;
  remaining_amount: string;
  is_red_letter: boolean;
  counterparty_match: boolean;
}

export interface CandidateBankTxnItem {
  bank_transaction_id: string;
  txn_date: string;
  direction: string;
  counterparty_name: string;
  summary: string;
  amount: string;
  allocated_amount: string;
  remaining_amount: string;
  counterparty_match: boolean;
}

export interface ContractCandidatesResponse {
  invoices: CandidateInvoiceItem[];
  bank_transactions: CandidateBankTxnItem[];
}

export interface ExtractedMilestoneItem {
  stage_no: number;
  name: string;
  ratio_pct: string | null;
  planned_amount: string;
  due_date: string | null;
  trigger_condition: string;
}

export interface ContractExtractResponse {
  engine: "LLM" | "RULES" | "EMPTY";
  file_name: string;
  file_format: string;
  title: string;
  contract_no: string;
  direction: ContractDirection;
  counterparty_name: string;
  counterparty_tax_no: string;
  sign_date: string | null;
  start_date: string | null;
  end_date: string | null;
  total_amount: string | null;
  tax_rate: string | null;
  amount_excl_tax: string | null;
  tax_amount: string | null;
  tax_included_explicitly: boolean;
  stamp_duty_item_code: ContractStampDutyItemCode;
  milestones: ExtractedMilestoneItem[];
  risk_notes: string[];
  excerpt: string;
  warning_message: string | null;
}

export async function fetchReadyz(): Promise<{
  ok: boolean;
  reachable: boolean;
  data: ReadyzData | null;
  error?: string;
}> {
  try {
    const { envelope } = await fetchEnvelope<ReadyzData>("/readyz", {}, 4000);
    const reachable = envelope.data !== null;
    const isOk = envelope.code === "OK" && reachable;
    return {
      ok: isOk,
      reachable,
      data: envelope.data,
      error: isOk ? undefined : envelope.message,
    };
  } catch (err) {
    return {
      ok: false,
      reachable: false,
      data: null,
      error: err instanceof Error ? err.message : "无法连接后端服务",
    };
  }
}

export async function fetchStandardsMeta(): Promise<{
  ok: boolean;
  data: StandardsMeta | null;
  error?: string;
}> {
  try {
    const { envelope } = await fetchEnvelope<StandardsMeta>("/meta/standards", {}, 4000);
    return {
      ok: envelope.code === "OK" && envelope.data !== null,
      data: envelope.data,
      error: envelope.code === "OK" ? undefined : envelope.message,
    };
  } catch (err) {
    return {
      ok: false,
      data: null,
      error: err instanceof Error ? err.message : "无法加载财税准则元数据",
    };
  }
}
