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

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8100/api/v1";

async function fetchJson<T>(path: string, timeoutMs = 4000): Promise<ApiEnvelope<T>> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: controller.signal,
    });
    const contentType = response.headers.get("content-type") ?? "";
    if (!contentType.includes("application/json")) {
      throw new Error(`HTTP ${response.status} 非 JSON 响应`);
    }
    return (await response.json()) as ApiEnvelope<T>;
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchReadyz(): Promise<{
  ok: boolean;
  reachable: boolean;
  data: ReadyzData | null;
  error?: string;
}> {
  try {
    const envelope = await fetchJson<ReadyzData>("/readyz");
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
    const envelope = await fetchJson<StandardsMeta>("/meta/standards");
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
