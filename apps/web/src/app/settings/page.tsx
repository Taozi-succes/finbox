"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { KeyRound, Plus, ShieldCheck } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import {
  ApiError,
  apiRequest,
  type AuditLogPage,
  type LicenseStatusSummary,
  type MemberItem,
  type MemberRole,
  type PlanCatalogItem,
  type TenantDetail,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMoneyStr } from "@/lib/money";

const ROLE_OPTIONS: { value: MemberRole; label: string }[] = [
  { value: "OWNER", label: "拥有者 (OWNER)" },
  { value: "ADMIN", label: "管理员 (ADMIN)" },
  { value: "CHIEF_ACCOUNTANT", label: "主管会计 (CHIEF_ACCOUNTANT)" },
  { value: "ACCOUNTANT", label: "记账会计 (ACCOUNTANT)" },
  { value: "CASHIER", label: "出纳 (CASHIER)" },
  { value: "VIEWER", label: "只读老板 (VIEWER)" },
];

type SettingsTab = "books" | "members" | "plan" | "audit";

export default function SettingsPage() {
  const { books, role, refreshSession } = useAuth();
  const canManageMembers = role === "OWNER" || role === "ADMIN";
  const canViewAudit =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";

  const [tab, setTab] = useState<SettingsTab>("books");
  const [tenantDetail, setTenantDetail] = useState<TenantDetail | null>(null);
  const [plans, setPlans] = useState<PlanCatalogItem[]>([]);
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [auditPage, setAuditPage] = useState<AuditLogPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [subBusy, setSubBusy] = useState(false);
  const [licenseInput, setLicenseInput] = useState("");
  const [licenseBusy, setLicenseBusy] = useState(false);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingMember, setEditingMember] = useState<MemberItem | null>(null);
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [memberRole, setMemberRole] = useState<MemberRole>("ACCOUNTANT");
  const [memberActive, setMemberActive] = useState(true);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const loadTenant = useCallback(async () => {
    try {
      const [detail, mems, planList] = await Promise.all([
        apiRequest<TenantDetail>("/tenants/current"),
        apiRequest<MemberItem[]>("/tenants/members"),
        apiRequest<PlanCatalogItem[]>("/tenants/plans"),
      ]);
      setTenantDetail(detail);
      setMembers(mems);
      setPlans(planList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载租户信息失败");
    }
  }, []);

  const handleChangePlan = async (plan: PlanCatalogItem["plan"], renewDays?: number) => {
    setSubBusy(true);
    setError(null);
    setToast(null);
    try {
      const updated = await apiRequest<TenantDetail>("/tenants/subscription", {
        method: "PUT",
        body: { plan, renew_days: renewDays ?? null },
      });
      setTenantDetail(updated);
      await refreshSession();
      setToast(`已更新为 ${plan} 套餐${renewDays ? `（已延期 ${renewDays} 天）` : ""}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "变更订阅套餐失败");
    } finally {
      setSubBusy(false);
    }
  };

  const handleActivateLicense = async () => {
    if (!licenseInput.trim()) return;
    setLicenseBusy(true);
    setError(null);
    setToast(null);
    try {
      const status = await apiRequest<LicenseStatusSummary>("/tenants/license/activate", {
        method: "POST",
        body: { license_key: licenseInput.trim() },
      });
      setLicenseInput("");
      await Promise.all([loadTenant(), refreshSession()]);
      setToast(`离线 License 已激活（${status.licensee_name ?? status.license_id}）`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "激活离线 License 失败");
    } finally {
      setLicenseBusy(false);
    }
  };

  const loadAudit = useCallback(async () => {
    if (!canViewAudit) return;
    try {
      const data = await apiRequest<AuditLogPage>("/audit-logs?limit=50&offset=0");
      setAuditPage(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载审计日志失败");
    }
  }, [canViewAudit]);

  useEffect(() => {
    void loadTenant();
  }, [loadTenant]);

  useEffect(() => {
    if (tab === "audit") void loadAudit();
  }, [tab, loadAudit]);

  const openAddMember = () => {
    setEditingMember(null);
    setEmail("");
    setFullName("");
    setPassword("");
    setMemberRole("ACCOUNTANT");
    setMemberActive(true);
    setFormError(null);
    setDrawerOpen(true);
  };

  const openEditMember = (m: MemberItem) => {
    setEditingMember(m);
    setEmail(m.email);
    setFullName(m.full_name);
    setPassword("");
    setMemberRole(m.role as MemberRole);
    setMemberActive(m.is_active);
    setFormError(null);
    setDrawerOpen(true);
  };

  const handleSaveMember = async () => {
    setSaving(true);
    setFormError(null);
    try {
      if (editingMember) {
        await apiRequest(`/tenants/members/${editingMember.id}`, {
          method: "PATCH",
          body: { role: memberRole, is_active: memberActive },
        });
      } else {
        await apiRequest("/tenants/members", {
          method: "POST",
          body: {
            email: email.trim(),
            role: memberRole,
            full_name: fullName.trim() || undefined,
            password: password || undefined,
          },
        });
      }
      setDrawerOpen(false);
      await loadTenant();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "保存成员失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <AppShell>
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-xl font-semibold text-slate-900">租户与设置</h1>
            <p className="mt-0.5 text-xs text-slate-500">
              管理企业账套、团队 RBAC 权限、商业化套餐配额与不可变操作审计日志。
            </p>
          </div>
          {tab === "books" && (
            <Link
              href="/setup"
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-700"
            >
              <Plus className="h-3.5 w-3.5" />
              新建企业账套
            </Link>
          )}
          {tab === "members" && canManageMembers && (
            <button
              type="button"
              onClick={openAddMember}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-700"
            >
              <Plus className="h-3.5 w-3.5" />
              添加成员
            </button>
          )}
        </div>

        <div className="flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-1.5">
          {[
            { k: "books" as const, l: "企业账套" },
            { k: "members" as const, l: "成员与角色 (RBAC)" },
            { k: "plan" as const, l: "套餐配额与功能开关" },
            ...(canViewAudit ? [{ k: "audit" as const, l: "操作审计日志" }] : []),
          ].map((t) => (
            <button
              key={t.k}
              type="button"
              onClick={() => setTab(t.k)}
              className={`rounded-lg px-4 py-1.5 text-xs font-medium transition ${
                tab === t.k ? "bg-emerald-600 text-white" : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              {t.l}
            </button>
          ))}
        </div>

        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}
        {toast && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs text-emerald-800">
            {toast}
          </div>
        )}

        {tab === "books" && (
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                  <th className="px-4 py-2.5 font-medium">企业名称</th>
                  <th className="px-4 py-2.5 font-medium">统一社会信用代码</th>
                  <th className="px-4 py-2.5 font-medium">会计准则</th>
                  <th className="px-4 py-2.5 font-medium">纳税人身份</th>
                  <th className="px-4 py-2.5 font-medium">当前期间</th>
                  <th className="px-4 py-2.5 font-medium">期初状态</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {books.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                      暂无企业账套
                    </td>
                  </tr>
                ) : (
                  books.map((b) => (
                    <tr key={b.id} className="hover:bg-slate-50">
                      <td className="px-4 py-2.5 font-medium text-slate-900">{b.name}</td>
                      <td className="num px-4 py-2.5 font-mono text-slate-600">{b.credit_code}</td>
                      <td className="px-4 py-2.5 text-slate-600">
                        {b.accounting_standard === "SMALL_ENTERPRISE"
                          ? "小企业会计准则"
                          : "企业会计准则"}
                      </td>
                      <td className="px-4 py-2.5 text-slate-600">
                        {b.taxpayer_type === "SMALL_SCALE" ? "小规模纳税人" : "一般纳税人"}（
                        {b.vat_filing_frequency === "QUARTERLY" ? "季报" : "月报"}）
                      </td>
                      <td className="num px-4 py-2.5 font-mono text-slate-600">
                        {b.current_period}
                      </td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            b.opening_balanced
                              ? "bg-emerald-50 text-emerald-700"
                              : "bg-amber-50 text-amber-700"
                          }`}
                        >
                          {b.opening_balanced ? "已平衡" : "待平衡"}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}

        {tab === "members" && (
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                  <th className="px-4 py-2.5 font-medium">姓名</th>
                  <th className="px-4 py-2.5 font-medium">邮箱</th>
                  <th className="px-4 py-2.5 font-medium">角色</th>
                  <th className="px-4 py-2.5 font-medium">状态</th>
                  <th className="px-4 py-2.5 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {members.map((m) => (
                  <tr key={m.id} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5 font-medium text-slate-900">{m.full_name}</td>
                    <td className="px-4 py-2.5 text-slate-600">{m.email}</td>
                    <td className="px-4 py-2.5 font-mono text-teal-700">{m.role}</td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          m.is_active
                            ? "bg-emerald-50 text-emerald-700"
                            : "bg-slate-100 text-slate-500"
                        }`}
                      >
                        {m.is_active ? "活跃" : "停用"}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      {canManageMembers && (
                        <button
                          type="button"
                          onClick={() => openEditMember(m)}
                          className="text-teal-700 hover:underline"
                        >
                          调整权限
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {tab === "plan" && tenantDetail && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="text-xs text-slate-500">当前订阅套餐</div>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-xl font-semibold text-emerald-700">
                    {tenantDetail.plan}
                  </span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                    {tenantDetail.deployment_mode}
                  </span>
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-400">
                  {tenantDetail.subscription_expired
                    ? "已到期（只读模式）"
                    : tenantDetail.days_until_expiry !== null
                      ? `剩余 ${tenantDetail.days_until_expiry} 天`
                      : "长期有效"}
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="text-xs text-slate-500">活跃账套配额</div>
                <div className="num mt-1 text-xl font-semibold text-slate-900">
                  {tenantDetail.books_used} / {tenantDetail.max_books}
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-emerald-500"
                    style={{
                      width: `${Math.min(100, Math.round((tenantDetail.books_used / Math.max(tenantDetail.max_books, 1)) * 100))}%`,
                    }}
                  />
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="text-xs text-slate-500">活跃成员配额</div>
                <div className="num mt-1 text-xl font-semibold text-slate-900">
                  {tenantDetail.members_used} / {tenantDetail.max_members}
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-teal-500"
                    style={{
                      width: `${Math.min(100, Math.round((tenantDetail.members_used / Math.max(tenantDetail.max_members, 1)) * 100))}%`,
                    }}
                  />
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="text-xs text-slate-500">附件与原件存储</div>
                <div
                  data-testid="storage-quota-usage"
                  className="num mt-1 text-xl font-semibold text-slate-900"
                >
                  {tenantDetail.storage_used_mb} / {tenantDetail.storage_quota_mb} MB
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-sky-500"
                    style={{
                      width: `${Math.min(
                        100,
                        Math.round(
                          (tenantDetail.storage_used_bytes /
                            Math.max(tenantDetail.storage_quota_mb * 1024 * 1024, 1)) *
                            100,
                        ),
                      )}%`,
                    }}
                  />
                </div>
              </div>
            </div>

            {/* 商业化套餐变更与续费 */}
            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-semibold text-slate-900">订阅套餐对比与升级续费</div>
                {canManageMembers && (
                  <button
                    type="button"
                    disabled={subBusy}
                    onClick={() =>
                      void handleChangePlan(tenantDetail.plan as PlanCatalogItem["plan"], 365)
                    }
                    className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-800 hover:bg-emerald-100 disabled:opacity-50"
                  >
                    当前套餐续费 1 年
                  </button>
                )}
              </div>
              <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-5">
                {plans.map((p) => {
                  const isCurrent = p.plan === tenantDetail.plan;
                  return (
                    <div
                      key={p.plan}
                      className={`flex flex-col justify-between rounded-xl border p-4 text-xs ${
                        isCurrent
                          ? "border-emerald-400 bg-emerald-50/40"
                          : "border-slate-200 bg-white"
                      }`}
                    >
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-slate-900">{p.display_name}</span>
                          <span className="font-mono text-[10px] text-slate-400">{p.plan}</span>
                        </div>
                        <div className="num font-mono text-base font-bold text-slate-900">
                          {p.plan === "ON_PREMISE"
                            ? "按年授权"
                            : `¥${formatMoneyStr(p.monthly_price_cny)}/月`}
                        </div>
                        <p className="text-[11px] text-slate-500">{p.description}</p>
                        <div className="num pt-1 text-[11px] text-slate-600">
                          账套 {p.default_max_books} · 成员 {p.default_max_members} · 存储{" "}
                          {p.default_storage_quota_mb} MB
                        </div>
                      </div>
                      {canManageMembers && (
                        <button
                          type="button"
                          disabled={subBusy || isCurrent}
                          onClick={() => void handleChangePlan(p.plan, 365)}
                          className={`mt-3 w-full rounded-lg px-3 py-1.5 font-medium transition ${
                            isCurrent
                              ? "bg-emerald-600 text-white opacity-80"
                              : "border border-slate-200 bg-white text-slate-800 hover:border-emerald-400 hover:text-emerald-700"
                          }`}
                        >
                          {isCurrent ? "当前套餐" : `切换至 ${p.plan}`}
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* 已开通功能特性 */}
            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                <span>已开通功能特性（FeatureGuard）</span>
              </div>
              <div className="flex flex-wrap gap-2">
                {tenantDetail.features.map((f) => (
                  <span
                    key={f}
                    className="rounded-full bg-emerald-50 px-3 py-1 font-mono text-xs text-emerald-700 ring-1 ring-emerald-600/20"
                  >
                    {f}
                  </span>
                ))}
              </div>
            </div>

            {/* 私有化离线 Ed25519 License 管理 */}
            {tenantDetail.license_status && (
              <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                    <KeyRound className="h-4 w-4 text-indigo-600" />
                    <span>私有化离线签名 License（Ed25519）</span>
                  </div>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                      tenantDetail.license_status.status === "VALID"
                        ? "bg-emerald-50 text-emerald-700"
                        : tenantDetail.license_status.status === "EXPIRED"
                          ? "bg-rose-50 text-rose-700"
                          : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {tenantDetail.license_status.status}
                  </span>
                </div>
                <div className="grid gap-3 rounded-lg bg-slate-50 p-3.5 sm:grid-cols-2 lg:grid-cols-4">
                  <div>
                    <div className="text-[11px] text-slate-500">本机硬件指纹</div>
                    <div className="num mt-0.5 font-mono font-semibold text-slate-900">
                      {tenantDetail.license_status.machine_fingerprint}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500">验签公钥配置</div>
                    <div className="mt-0.5 font-medium text-slate-800">
                      {tenantDetail.license_status.public_key_configured ? "已配置" : "未配置"}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500">授权主体</div>
                    <div className="mt-0.5 font-medium text-slate-800">
                      {tenantDetail.license_status.licensee_name ?? "-"}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500">授权有效期</div>
                    <div className="num mt-0.5 font-mono text-slate-800">
                      {tenantDetail.license_status.expires_at
                        ? `${tenantDetail.license_status.expires_at.slice(0, 10)}（剩 ${tenantDetail.license_status.days_remaining ?? 0} 天）`
                        : "-"}
                    </div>
                  </div>
                </div>
                <p className="mt-2 text-[11px] text-slate-500">
                  {tenantDetail.license_status.message}
                </p>
                {canManageMembers && (
                  <div className="mt-3 space-y-2">
                    <textarea
                      rows={3}
                      value={licenseInput}
                      onChange={(e) => setLicenseInput(e.target.value)}
                      placeholder="粘贴 FINBOX-LIC-V1.xxxx.yyyy 离线签名授权令牌…"
                      className="w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-[11px]"
                    />
                    <button
                      type="button"
                      disabled={licenseBusy || !licenseInput.trim()}
                      onClick={() => void handleActivateLicense()}
                      className="rounded-lg bg-indigo-600 px-4 py-1.5 font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                    >
                      {licenseBusy ? "验签激活中…" : "激活 License"}
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {tab === "audit" && (
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                  <th className="px-4 py-2.5 font-medium">时间</th>
                  <th className="px-4 py-2.5 font-medium">动作</th>
                  <th className="px-4 py-2.5 font-medium">对象类型</th>
                  <th className="px-4 py-2.5 font-medium">来源 IP</th>
                  <th className="px-4 py-2.5 font-medium">请求 ID</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {!auditPage || auditPage.items.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                      暂无审计记录
                    </td>
                  </tr>
                ) : (
                  auditPage.items.map((log) => (
                    <tr key={log.id} className="hover:bg-slate-50">
                      <td className="num px-4 py-2 font-mono text-slate-600">
                        {new Date(log.created_at).toLocaleString("zh-CN", { hour12: false })}
                      </td>
                      <td className="px-4 py-2 font-mono font-medium text-slate-900">
                        {log.action}
                      </td>
                      <td className="px-4 py-2 text-slate-600">{log.entity_type}</td>
                      <td className="num px-4 py-2 font-mono text-slate-500">
                        {log.ip_address ?? "-"}
                      </td>
                      <td className="num px-4 py-2 font-mono text-slate-400">
                        {log.request_id ? log.request_id.slice(0, 12) : "-"}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <Drawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        title={editingMember ? `调整成员权限：${editingMember.full_name}` : "添加租户成员"}
        footer={
          <>
            <button
              type="button"
              onClick={() => setDrawerOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-1.5 text-xs text-slate-700 hover:bg-slate-100"
            >
              取消
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleSaveMember()}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
            >
              {saving ? "保存中…" : "确认保存"}
            </button>
          </>
        }
      >
        <div className="space-y-4">
          {formError && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {formError}
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">成员邮箱</label>
            <input
              type="email"
              disabled={Boolean(editingMember)}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm disabled:bg-slate-100"
            />
          </div>
          {!editingMember && (
            <>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  姓名（新用户必填）
                </label>
                <input
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  初始密码（新用户必填，至少 8 位）
                </label>
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            </>
          )}
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">分配角色</label>
            <select
              value={memberRole}
              onChange={(e) => setMemberRole(e.target.value as MemberRole)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              {ROLE_OPTIONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </div>
          {editingMember && (
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={memberActive}
                onChange={(e) => setMemberActive(e.target.checked)}
              />
              保持活跃状态
            </label>
          )}
        </div>
      </Drawer>
    </AppShell>
  );
}
