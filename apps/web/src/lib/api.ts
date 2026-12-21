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
  storage_quota_mb: number;
  features: string[];
  expires_at: string | null;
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
