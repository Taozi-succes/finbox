"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Activity,
  Archive,
  CheckCircle2,
  Database,
  Edit3,
  HardDrive,
  KeyRound,
  Plus,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  UserMinus,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ConfirmDialog, type ConfirmDialogPayload } from "@/components/ConfirmDialog";
import { Drawer } from "@/components/Drawer";
import { useToast } from "@/components/ToastProvider";
import { PageHeader } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import {
  ApiError,
  apiRequest,
  fetchReadyz,
  fetchStandardsMeta,
  type AuditLogPage,
  type BookItem,
  type DeleteAccountResponse,
  type DeleteBookResponse,
  type LicenseStatusSummary,
  type MemberItem,
  type MemberRole,
  type PlanCatalogItem,
  type ReadyzData,
  type StandardsMeta,
  type TenantDetail,
  type UserSummary,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatRmb } from "@/lib/money";

const ROLE_OPTIONS: { value: MemberRole; label: string }[] = [
  { value: "OWNER", label: "拥有者 (OWNER)" },
  { value: "ADMIN", label: "管理员 (ADMIN)" },
  { value: "CHIEF_ACCOUNTANT", label: "主管会计 (CHIEF_ACCOUNTANT)" },
  { value: "ACCOUNTANT", label: "记账会计 (ACCOUNTANT)" },
  { value: "CASHIER", label: "出纳 (CASHIER)" },
  { value: "VIEWER", label: "只读老板 (VIEWER)" },
];

type SettingsTab = "books" | "members" | "plan" | "account" | "audit" | "system";

const VALID_TABS: SettingsTab[] = ["books", "members", "plan", "account", "audit", "system"];

function StatusPill({ status }: { status: "up" | "down" | "degraded" | "loading" }) {
  if (status === "up") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[#edf7f1] px-2 py-0.5 text-[11px] font-medium text-[#16794d] ring-1 ring-[#168a5a]/20">
        <CheckCircle2 className="h-3 w-3" />
        在线
      </span>
    );
  }
  if (status === "degraded") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700 ring-1 ring-amber-600/20">
        <Activity className="h-3 w-3" />
        降级
      </span>
    );
  }
  if (status === "down") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 ring-1 ring-rose-600/20">
        <XCircle className="h-3 w-3" />
        未连接
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700 ring-1 ring-amber-600/20">
      <Activity className="h-3 w-3 animate-pulse" />
      探测中
    </span>
  );
}

export default function SettingsPage() {
  const router = useRouter();
  const toastApi = useToast();
  const { user, books, role, refreshBooks, refreshSession, clearSession } = useAuth();
  const canManageTenant = role === "OWNER" || role === "ADMIN";
  const canViewAudit =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";

  const [tab, setTab] = useState<SettingsTab>("books");
  const [tenantDetail, setTenantDetail] = useState<TenantDetail | null>(null);
  const [plans, setPlans] = useState<PlanCatalogItem[]>([]);
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [auditPage, setAuditPage] = useState<AuditLogPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [subBusy, setSubBusy] = useState(false);
  const [licenseInput, setLicenseInput] = useState("");
  const [licenseBusy, setLicenseBusy] = useState(false);

  // 成员编辑抽屉与移除确认
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingMember, setEditingMember] = useState<MemberItem | null>(null);
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [memberRole, setMemberRole] = useState<MemberRole>("ACCOUNTANT");
  const [memberActive, setMemberActive] = useState(true);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [removingMember, setRemovingMember] = useState<MemberItem | null>(null);
  const [removeBusy, setRemoveBusy] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);

  // 账套编辑与永久删除
  const [editingBook, setEditingBook] = useState<BookItem | null>(null);
  const [bookName, setBookName] = useState("");
  const [bookRegion, setBookRegion] = useState("");
  const [bookVatFreq, setBookVatFreq] = useState<"MONTHLY" | "QUARTERLY">("QUARTERLY");
  const [bookSaving, setBookSaving] = useState(false);
  const [bookFormError, setBookFormError] = useState<string | null>(null);
  const [deletingBook, setDeletingBook] = useState<BookItem | null>(null);
  const [deleteBookBusy, setDeleteBookBusy] = useState(false);
  const [deleteBookError, setDeleteBookError] = useState<string | null>(null);

  // 个人账号与安全
  const [profileName, setProfileName] = useState("");
  const [profilePhone, setProfilePhone] = useState("");
  const [profileSaving, setProfileSaving] = useState(false);
  const [curPwd, setCurPwd] = useState("");
  const [newPwd, setNewPwd] = useState("");
  const [confirmNewPwd, setConfirmNewPwd] = useState("");
  const [pwdSaving, setPwdSaving] = useState(false);
  const [deleteAcctOpen, setDeleteAcctOpen] = useState(false);
  const [deleteAcctBusy, setDeleteAcctBusy] = useState(false);
  const [deleteAcctError, setDeleteAcctError] = useState<string | null>(null);
  const [destroySolo, setDestroySolo] = useState(true);

  // 系统运行状态
  const [sysLoading, setSysLoading] = useState(false);
  const [readyz, setReadyz] = useState<ReadyzData | null>(null);
  const [readyzReachable, setReadyzReachable] = useState(false);
  const [readyzError, setReadyzError] = useState<string | undefined>();
  const [meta, setMeta] = useState<StandardsMeta | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    const t = sp.get("tab") as SettingsTab | null;
    if (t && VALID_TABS.includes(t)) {
      setTab(t);
    }
  }, []);

  useEffect(() => {
    if (user) {
      setProfileName(user.full_name);
      setProfilePhone(user.phone ?? "");
    }
  }, [user]);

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

  const loadAudit = useCallback(async () => {
    if (!canViewAudit) return;
    try {
      const data = await apiRequest<AuditLogPage>("/audit-logs?limit=50&offset=0");
      setAuditPage(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载审计日志失败");
    }
  }, [canViewAudit]);

  const loadSystemStatus = useCallback(async () => {
    setSysLoading(true);
    const [readyRes, metaRes] = await Promise.all([fetchReadyz(), fetchStandardsMeta()]);
    setReadyz(readyRes.data);
    setReadyzReachable(readyRes.reachable);
    setReadyzError(readyRes.ok ? undefined : readyRes.error ?? "服务未就绪");
    setMeta(metaRes.data);
    setSysLoading(false);
  }, []);

  useEffect(() => {
    void loadTenant();
  }, [loadTenant]);

  useEffect(() => {
    if (tab === "audit") void loadAudit();
    if (tab === "system") void loadSystemStatus();
  }, [tab, loadAudit, loadSystemStatus]);

  const handleChangePlan = async (plan: PlanCatalogItem["plan"], renewDays?: number) => {
    setSubBusy(true);
    setError(null);
    try {
      const updated = await apiRequest<TenantDetail>("/tenants/subscription", {
        method: "PUT",
        body: { plan, renew_days: renewDays ?? null },
      });
      setTenantDetail(updated);
      await refreshSession();
      const msg = `已更新为 ${plan} 套餐${renewDays ? `（已延期 ${renewDays} 天）` : ""}`;
      toastApi.success(msg);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "变更订阅套餐失败";
      setError(msg);
      toastApi.error(msg);
    } finally {
      setSubBusy(false);
    }
  };

  const handleActivateLicense = async () => {
    if (!licenseInput.trim()) return;
    setLicenseBusy(true);
    setError(null);
    try {
      const status = await apiRequest<LicenseStatusSummary>("/tenants/license/activate", {
        method: "POST",
        body: { license_key: licenseInput.trim() },
      });
      setLicenseInput("");
      await Promise.all([loadTenant(), refreshSession()]);
      const msg = `离线 License 已激活（${status.licensee_name ?? status.license_id}）`;
      toastApi.success(msg);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "激活离线 License 失败";
      setError(msg);
      toastApi.error(msg);
    } finally {
      setLicenseBusy(false);
    }
  };

  // ---------- 账套管理 ----------
  const openEditBook = (b: BookItem) => {
    setEditingBook(b);
    setBookName(b.name);
    setBookRegion(b.region_code);
    setBookVatFreq(b.vat_filing_frequency);
    setBookFormError(null);
  };

  const handleSaveBook = async () => {
    if (!editingBook) return;
    setBookSaving(true);
    setBookFormError(null);
    try {
      await apiRequest<BookItem>(`/books/${editingBook.id}`, {
        method: "PATCH",
        body: {
          name: bookName.trim(),
          region_code: bookRegion.trim() || "310000",
          vat_filing_frequency: bookVatFreq,
        },
      });
      setEditingBook(null);
      await Promise.all([refreshBooks(), loadTenant()]);
      toastApi.success("账套基础信息已更新");
    } catch (err) {
      setBookFormError(err instanceof ApiError ? err.message : "更新账套失败");
    } finally {
      setBookSaving(false);
    }
  };

  const handleToggleArchiveBook = async (b: BookItem) => {
    const nextStatus = b.status === "ARCHIVED" ? "ACTIVE" : "ARCHIVED";
    setError(null);
    try {
      await apiRequest<BookItem>(`/books/${b.id}`, {
        method: "PATCH",
        body: { status: nextStatus },
      });
      await Promise.all([refreshBooks(), loadTenant()]);
      const msg = nextStatus === "ARCHIVED" ? `账套「${b.name}」已归档并释放配额` : `账套「${b.name}」已恢复为活跃`;
      toastApi.success(msg);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "切换账套状态失败";
      setError(msg);
      toastApi.error(msg);
    }
  };

  const handleConfirmDeleteBook = async (payload: ConfirmDialogPayload) => {
    if (!deletingBook) return;
    setDeleteBookBusy(true);
    setDeleteBookError(null);
    try {
      const res = await apiRequest<DeleteBookResponse>(`/books/${deletingBook.id}/delete`, {
        method: "POST",
        body: { confirm_name: payload.keyword, password: payload.password },
      });
      setDeletingBook(null);
      await Promise.all([refreshBooks(), loadTenant()]);
      const msg = `账套「${res.book_name}」及其全部账务数据已彻底删除`;
      toastApi.success(msg);
    } catch (err) {
      setDeleteBookError(err instanceof ApiError ? err.message : "删除账套失败");
    } finally {
      setDeleteBookBusy(false);
    }
  };

  // ---------- 成员管理 ----------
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
        toastApi.success("成员权限已更新");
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
        toastApi.success("成员已添加至工作区");
      }
      setDrawerOpen(false);
      await loadTenant();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "保存成员失败");
    } finally {
      setSaving(false);
    }
  };

  const handleToggleMemberActive = async (m: MemberItem) => {
    try {
      await apiRequest(`/tenants/members/${m.id}`, {
        method: "PATCH",
        body: { is_active: !m.is_active },
      });
      await loadTenant();
      toastApi.success(m.is_active ? `已停用成员 ${m.full_name}` : `已恢复成员 ${m.full_name}`);
    } catch (err) {
      toastApi.error(err instanceof ApiError ? err.message : "变更成员状态失败");
    }
  };

  const handleConfirmRemoveMember = async () => {
    if (!removingMember) return;
    setRemoveBusy(true);
    setRemoveError(null);
    try {
      await apiRequest(`/tenants/members/${removingMember.id}`, {
        method: "DELETE",
      });
      const removedName = removingMember.full_name;
      setRemovingMember(null);
      await loadTenant();
      toastApi.success(`已将 ${removedName} 移出工作区`);
    } catch (err) {
      setRemoveError(err instanceof ApiError ? err.message : "移除成员失败");
    } finally {
      setRemoveBusy(false);
    }
  };

  // ---------- 个人账号与安全 ----------
  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setProfileSaving(true);
    setError(null);
    try {
      await apiRequest<UserSummary>("/auth/profile", {
        method: "PATCH",
        body: { full_name: profileName.trim(), phone: profilePhone.trim() || null },
      });
      await refreshSession();
      toastApi.success("个人资料已更新");
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "更新个人资料失败";
      setError(msg);
      toastApi.error(msg);
    } finally {
      setProfileSaving(false);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (newPwd.length < 8) {
      setError("新密码至少需要 8 位字符");
      return;
    }
    if (newPwd !== confirmNewPwd) {
      setError("两次输入的新密码不一致");
      return;
    }
    setPwdSaving(true);
    try {
      await apiRequest<{ changed: boolean }>("/auth/change-password", {
        method: "POST",
        body: { current_password: curPwd, new_password: newPwd },
      });
      setCurPwd("");
      setNewPwd("");
      setConfirmNewPwd("");
      toastApi.success("登录密码已修改，历史刷新令牌已吊销");
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "修改密码失败";
      setError(msg);
      toastApi.error(msg);
    } finally {
      setPwdSaving(false);
    }
  };

  const handleConfirmDeleteAccount = async (payload: ConfirmDialogPayload) => {
    setDeleteAcctBusy(true);
    setDeleteAcctError(null);
    try {
      await apiRequest<DeleteAccountResponse>("/auth/delete-account", {
        method: "POST",
        body: {
          password: payload.password,
          confirm_email: payload.keyword,
          destroy_solo_tenants: payload.checked,
        },
      });
      setDeleteAcctOpen(false);
      toastApi.success("账号已安全注销");
      clearSession();
      router.replace("/login");
    } catch (err) {
      setDeleteAcctError(err instanceof ApiError ? err.message : "注销账号失败");
    } finally {
      setDeleteAcctBusy(false);
    }
  };

  const pgStatus = sysLoading ? "loading" : readyz?.components.postgres.status ?? "down";
  const redisStatus = sysLoading ? "loading" : readyz?.components.redis.status ?? "down";
  const storageStatus = sysLoading ? "loading" : readyz?.components.storage.status ?? "down";
  const apiStatus = sysLoading
    ? "loading"
    : readyz && !readyzError
      ? "up"
      : readyzReachable
        ? "degraded"
        : "down";

  const storagePct = tenantDetail
    ? Math.min(
        100,
        Math.round(
          (tenantDetail.storage_used_bytes /
            Math.max(tenantDetail.storage_quota_mb * 1024 * 1024, 1)) *
            100,
        ),
      )
    : 0;

  return (
    <AppShell>
      <div className="space-y-4">
        <PageHeader
          title="设置"
          actions={
            <>
              {tab === "books" && (
                <Link
                  href="/setup"
                  className={buttonVariants({ variant: "primary", size: "md" })}
                >
                  <Plus className="h-3.5 w-3.5" />
                  新建企业账套
                </Link>
              )}
              {tab === "members" && canManageTenant && (
                <Button variant="primary" onClick={openAddMember}>
                  <Plus className="h-3.5 w-3.5" />
                  添加成员
                </Button>
              )}
              {tab === "system" && (
                <Button
                  variant="outline"
                  disabled={sysLoading}
                  onClick={() => void loadSystemStatus()}
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${sysLoading ? "animate-spin" : ""}`} />
                  重新探测
                </Button>
              )}
            </>
          }
        />

        <div className="border-y border-[#eceef4] py-2.5">
          <SegmentedControl
            value={tab}
            options={[
              { value: "books", label: "企业账套" },
              { value: "members", label: "成员与角色 (RBAC)" },
              { value: "plan", label: "套餐配额与功能开关" },
              { value: "account", label: "账号与安全" },
              ...(canViewAudit ? [{ value: "audit" as const, label: "操作审计日志" }] : []),
              { value: "system", label: "系统状态" },
            ]}
            onChange={(next) => {
              setTab(next);
              setError(null);
            }}
          />
        </div>

        {error && <Alert tone="danger">{error}</Alert>}

        {/* 1. 企业账套管理 */}
        {tab === "books" && (
          <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
            <table className="fin-table text-left">
              <thead>
                <tr>
                  <th>企业名称</th>
                  <th>统一社会信用代码</th>
                  <th>会计准则</th>
                  <th>纳税人身份</th>
                  <th>当前期间</th>
                  <th>状态 / 期初</th>
                  {canManageTenant && <th className="text-right">操作</th>}
                </tr>
              </thead>
              <tbody>
                {books.length === 0 ? (
                  <tr>
                    <td
                      colSpan={canManageTenant ? 7 : 6}
                      className="px-4 py-12 text-center text-slate-400"
                    >
                      暂无企业账套，点击右上角「新建企业账套」开始建账。
                    </td>
                  </tr>
                ) : (
                  books.map((b) => {
                    const archived = b.status === "ARCHIVED";
                    return (
                      <tr key={b.id} className={archived ? "opacity-70" : ""}>
                        <td className="font-medium text-slate-900">{b.name}</td>
                        <td className="num font-mono text-slate-600">{b.credit_code}</td>
                        <td className="text-slate-600">
                          {b.accounting_standard === "SMALL_ENTERPRISE"
                            ? "小企业会计准则"
                            : "企业会计准则"}
                        </td>
                        <td className="text-slate-600">
                          {b.taxpayer_type === "SMALL_SCALE" ? "小规模纳税人" : "一般纳税人"}（
                          {b.vat_filing_frequency === "QUARTERLY" ? "季报" : "月报"}）
                        </td>
                        <td className="num font-mono text-slate-600">{b.current_period}</td>
                        <td>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                archived
                                  ? "bg-slate-100 text-slate-600"
                                  : "bg-[#edf7f1] text-[#16794d] ring-1 ring-[#168a5a]/15"
                              }`}
                            >
                              {archived ? "已归档" : "活跃"}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                b.opening_balanced
                                  ? "bg-[#eef0f7] text-[#3c436b]"
                                  : "bg-amber-50 text-amber-700"
                              }`}
                            >
                              {b.opening_balanced ? "期初已平衡" : "待平衡"}
                            </span>
                          </div>
                        </td>
                        {canManageTenant && (
                          <td className="text-right">
                            <div className="inline-flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => openEditBook(b)}
                                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-900"
                              >
                                <Edit3 className="h-3 w-3" />
                                编辑
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleToggleArchiveBook(b)}
                                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium text-amber-700 transition hover:bg-amber-50"
                              >
                                {archived ? (
                                  <>
                                    <RotateCcw className="h-3 w-3" />
                                    恢复
                                  </>
                                ) : (
                                  <>
                                    <Archive className="h-3 w-3" />
                                    归档
                                  </>
                                )}
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setDeleteBookError(null);
                                  setDeletingBook(b);
                                }}
                                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium text-rose-600 transition hover:bg-rose-50"
                              >
                                <Trash2 className="h-3 w-3" />
                                删除
                              </button>
                            </div>
                          </td>
                        )}
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* 2. 成员与角色 (RBAC) */}
        {tab === "members" && (
          <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
            <table className="fin-table text-left">
              <thead>
                <tr>
                  <th>姓名</th>
                  <th>邮箱</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th className="text-right">操作</th>
                </tr>
              </thead>
              <tbody>
                {members.map((m) => {
                  const isSelf = user?.id === m.user_id;
                  const canOperate = canManageTenant && (role === "OWNER" || m.role !== "OWNER");
                  return (
                    <tr key={m.id}>
                      <td className="font-medium text-slate-900">
                        {m.full_name}
                        {isSelf && (
                          <span className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-normal text-slate-500">
                            当前账号
                          </span>
                        )}
                      </td>
                      <td className="text-slate-600">{m.email}</td>
                      <td className="font-mono text-[#3c436b]">{m.role}</td>
                      <td>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            m.is_active
                              ? "bg-[#edf7f1] text-[#16794d]"
                              : "bg-slate-100 text-slate-500"
                          }`}
                        >
                          {m.is_active ? "活跃" : "停用"}
                        </span>
                      </td>
                      <td className="text-right">
                        {canOperate && (
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => openEditMember(m)}
                              className="rounded-md px-2 py-1 text-[11px] font-medium text-[#3c436b] hover:bg-[#eef0f7]"
                            >
                              调整权限
                            </button>
                            {!isSelf && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => void handleToggleMemberActive(m)}
                                  className="rounded-md px-2 py-1 text-[11px] font-medium text-amber-700 hover:bg-amber-50"
                                >
                                  {m.is_active ? "停用" : "启用"}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setRemoveError(null);
                                    setRemovingMember(m);
                                  }}
                                  className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium text-rose-600 hover:bg-rose-50"
                                >
                                  <UserMinus className="h-3 w-3" />
                                  移出
                                </button>
                              </>
                            )}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* 3. 套餐配额与离线 License */}
        {tab === "plan" && tenantDetail && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                <div className="text-xs text-slate-500">当前订阅套餐</div>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-xl font-semibold text-[#16794d]">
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
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                <div className="text-xs text-slate-500">活跃账套配额</div>
                <div className="num mt-1 text-xl font-semibold text-slate-900">
                  {tenantDetail.books_used} / {tenantDetail.max_books}
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-[#168a5a] transition-all"
                    style={{
                      width: `${Math.min(100, Math.round((tenantDetail.books_used / Math.max(tenantDetail.max_books, 1)) * 100))}%`,
                    }}
                  />
                </div>
              </div>
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                <div className="text-xs text-slate-500">活跃成员配额</div>
                <div className="num mt-1 text-xl font-semibold text-slate-900">
                  {tenantDetail.members_used} / {tenantDetail.max_members}
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-[#55588b] transition-all"
                    style={{
                      width: `${Math.min(100, Math.round((tenantDetail.members_used / Math.max(tenantDetail.max_members, 1)) * 100))}%`,
                    }}
                  />
                </div>
              </div>
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                <div className="text-xs text-slate-500">附件与原件存储</div>
                <div
                  data-testid="storage-quota-usage"
                  className="num mt-1 text-xl font-semibold text-slate-900"
                >
                  {tenantDetail.storage_used_mb} / {tenantDetail.storage_quota_mb} MB
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className={`h-full rounded-full transition-all ${
                      storagePct >= 95
                        ? "bg-rose-500"
                        : storagePct >= 80
                          ? "bg-amber-500"
                          : "bg-sky-500"
                    }`}
                    style={{ width: `${storagePct}%` }}
                  />
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-[#e3e7f1] bg-white p-5">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-semibold text-slate-900">订阅套餐对比与升级续费</div>
                {canManageTenant && (
                  <button
                    type="button"
                    disabled={subBusy}
                    onClick={() =>
                      void handleChangePlan(tenantDetail.plan as PlanCatalogItem["plan"], 365)
                    }
                    className="rounded-lg border border-[#cce6d8] bg-[#edf7f1] px-3 py-1.5 text-xs font-medium text-[#16794d] hover:bg-[#e1f1e8] disabled:opacity-50"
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
                      className={`flex flex-col justify-between rounded-xl border p-4 text-xs transition ${
                        isCurrent
                          ? "border-[#168a5a]/60 bg-[#edf7f1]/40 ring-1 ring-[#168a5a]/20"
                          : "border-slate-200 bg-white hover:border-slate-300"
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
                            : `${formatRmb(p.monthly_price_cny)}/月`}
                        </div>
                        <p className="text-[11px] leading-relaxed text-slate-500">{p.description}</p>
                        <div className="num pt-1 text-[11px] text-slate-600">
                          账套 {p.default_max_books} · 成员 {p.default_max_members} · 存储{" "}
                          {p.default_storage_quota_mb} MB
                        </div>
                      </div>
                      {canManageTenant && (
                        <button
                          type="button"
                          disabled={subBusy || isCurrent}
                          onClick={() => void handleChangePlan(p.plan, 365)}
                          className={`mt-3 w-full rounded-lg px-3 py-1.5 font-medium transition ${
                            isCurrent
                              ? "bg-[#168a5a] text-white opacity-85"
                              : "border border-slate-200 bg-white text-slate-800 hover:border-[#168a5a]/60 hover:text-[#16794d]"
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

            <div className="rounded-xl border border-[#e3e7f1] bg-white p-5">
              <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
                <ShieldCheck className="h-4 w-4 text-[#168a5a]" />
                <span>已开通功能特性</span>
              </div>
              <div className="flex flex-wrap gap-2">
                {tenantDetail.features.map((f) => (
                  <span
                    key={f}
                    className="rounded-full bg-[#edf7f1] px-3 py-1 font-mono text-xs text-[#16794d] ring-1 ring-[#168a5a]/20"
                  >
                    {f}
                  </span>
                ))}
              </div>
            </div>

            {tenantDetail.license_status && (
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-5 text-xs">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                    <KeyRound className="h-4 w-4 text-indigo-600" />
                    <span>私有化离线签名 License（Ed25519）</span>
                  </div>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                      tenantDetail.license_status.status === "VALID"
                        ? "bg-[#edf7f1] text-[#16794d]"
                        : tenantDetail.license_status.status === "EXPIRED"
                          ? "bg-rose-50 text-rose-700"
                          : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {tenantDetail.license_status.status}
                  </span>
                </div>
                <div className="grid gap-3 rounded-xl bg-slate-50 p-3.5 sm:grid-cols-2 lg:grid-cols-4">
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
                {canManageTenant && (
                  <div className="mt-3 space-y-2">
                    <textarea
                      rows={3}
                      value={licenseInput}
                      onChange={(e) => setLicenseInput(e.target.value)}
                      placeholder="粘贴 FINBOX-LIC-V1.xxxx.yyyy 离线签名授权令牌…"
                      className="w-full rounded-xl border border-slate-200 px-3 py-2 font-mono text-[11px]"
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

        {/* 4. 个人账号与安全 */}
        {tab === "account" && user && (
          <div className="grid gap-4 lg:grid-cols-2">
            <form
              onSubmit={(e) => void handleSaveProfile(e)}
              className="space-y-4 rounded-xl border border-[#e3e7f1] bg-white p-5"
            >
              <div>
                <h2 className="text-sm font-semibold text-slate-900">个人基本资料</h2>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  登录邮箱：{user.email}
                </p>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">显示姓名</label>
                <input
                  value={profileName}
                  onChange={(e) => setProfileName(e.target.value)}
                  required
                  maxLength={64}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-[#168a5a] focus:outline-none focus:ring-2 focus:ring-[#168a5a]/15"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  手机号（选填）
                </label>
                <input
                  value={profilePhone}
                  onChange={(e) => setProfilePhone(e.target.value)}
                  placeholder="用于联系与找回核对"
                  maxLength={32}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-[#168a5a] focus:outline-none focus:ring-2 focus:ring-[#168a5a]/15"
                />
              </div>
              <button
                type="submit"
                disabled={profileSaving}
                className="rounded-lg bg-[#168a5a] px-4 py-2 text-xs font-medium text-white hover:bg-[#12744b] disabled:opacity-50"
              >
                {profileSaving ? "保存中…" : "保存资料"}
              </button>
            </form>

            <form
              onSubmit={(e) => void handleChangePassword(e)}
              className="space-y-4 rounded-xl border border-[#e3e7f1] bg-white p-5"
            >
              <div>
                <h2 className="text-sm font-semibold text-[#1e2433]">修改登录密码</h2>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">当前密码</label>
                <input
                  type="password"
                  value={curPwd}
                  onChange={(e) => setCurPwd(e.target.value)}
                  required
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-[#168a5a] focus:outline-none focus:ring-2 focus:ring-[#168a5a]/15"
                />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    新密码（至少 8 位）
                  </label>
                  <input
                    type="password"
                    value={newPwd}
                    onChange={(e) => setNewPwd(e.target.value)}
                    required
                    minLength={8}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-[#168a5a] focus:outline-none focus:ring-2 focus:ring-[#168a5a]/15"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">确认新密码</label>
                  <input
                    type="password"
                    value={confirmNewPwd}
                    onChange={(e) => setConfirmNewPwd(e.target.value)}
                    required
                    minLength={8}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-[#168a5a] focus:outline-none focus:ring-2 focus:ring-[#168a5a]/15"
                  />
                </div>
              </div>
              <button
                type="submit"
                disabled={pwdSaving}
                className="rounded-lg bg-[#3c436b] px-4 py-2 text-xs font-medium text-white hover:bg-[#2f3557] disabled:opacity-50"
              >
                {pwdSaving ? "提交中…" : "更新密码"}
              </button>
            </form>

            {/* 危险操作区：注销本人账号 */}
            <div className="rounded-2xl border border-rose-200 bg-rose-50/40 p-5 lg:col-span-2">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="max-w-2xl">
                  <div className="flex items-center gap-2 text-sm font-semibold text-rose-800">
                    <ShieldAlert className="h-4 w-4" />
                    危险操作区 · 注销我的账号
                  </div>
                  <p className="mt-1.5 text-xs leading-relaxed text-rose-900/80">
                    若您是某团队工作区的唯一拥有者（OWNER）且仍有其他成员，需先移交拥有者权限后再注销；
                    若您是工作区唯一成员，可在确认弹窗中勾选一并彻底销毁该工作区及全部账套数据。
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setDeleteAcctError(null);
                    setDestroySolo(true);
                    setDeleteAcctOpen(true);
                  }}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-rose-700"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  注销我的账号
                </button>
              </div>
            </div>
          </div>
        )}

        {/* 5. 审计日志 */}
        {tab === "audit" && (
          <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
            <table className="fin-table text-left">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>动作</th>
                  <th>对象类型</th>
                  <th>来源 IP</th>
                  <th>请求 ID</th>
                </tr>
              </thead>
              <tbody>
                {!auditPage || auditPage.items.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-10 text-center text-slate-400">
                      暂无审计记录
                    </td>
                  </tr>
                ) : (
                  auditPage.items.map((log) => (
                    <tr key={log.id}>
                      <td className="num font-mono text-slate-600">
                        {new Date(log.created_at).toLocaleString("zh-CN", { hour12: false })}
                      </td>
                      <td>
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-medium text-slate-800">
                          {log.action}
                        </span>
                      </td>
                      <td className="text-slate-600">{log.entity_type}</td>
                      <td className="num font-mono text-slate-500">{log.ip_address ?? "-"}</td>
                      <td className="num font-mono text-slate-400">
                        {log.request_id ? log.request_id.slice(0, 12) : "-"}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* 6. 系统运行状态（从驾驶舱首页迁移至此） */}
        {tab === "system" && (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                    <Server className="h-3.5 w-3.5 text-teal-600" />
                    FastAPI 后端
                  </span>
                  <StatusPill status={apiStatus} />
                </div>
                <div className="num mt-2 text-base font-semibold text-slate-900">
                  v{readyz?.version ?? "0.1.0"} · {readyz?.deployment_mode ?? "SAAS"}
                </div>
              </div>
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                    <Database className="h-3.5 w-3.5 text-[#168a5a]" />
                    PostgreSQL 17
                  </span>
                  <StatusPill status={pgStatus} />
                </div>
                <div className="num mt-2 text-base font-semibold text-slate-900">
                  {readyz?.components.postgres.latency_ms !== undefined
                    ? `${readyz.components.postgres.latency_ms} ms`
                    : "--"}
                </div>
              </div>
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                    <Activity className="h-3.5 w-3.5 text-sky-600" />
                    Redis 7
                  </span>
                  <StatusPill status={redisStatus} />
                </div>
                <div className="num mt-2 text-base font-semibold text-slate-900">
                  {readyz?.components.redis.latency_ms !== undefined
                    ? `${readyz.components.redis.latency_ms} ms`
                    : "--"}
                </div>
              </div>
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                    <HardDrive className="h-3.5 w-3.5 text-slate-600" />
                    SeaweedFS (S3)
                  </span>
                  <StatusPill status={storageStatus} />
                </div>
                <div className="num mt-2 text-base font-semibold text-slate-900">
                  {readyz?.components.storage.latency_ms !== undefined
                    ? `${readyz.components.storage.latency_ms} ms`
                    : "--"}
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-[#e3e7f1] bg-white p-5">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">已加载财税标准与政策种子</h2>
              <div className="grid gap-3 md:grid-cols-2">
                {(meta?.accounting_standards ?? []).map((std) => (
                  <div
                    key={std.code}
                    className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 text-xs"
                  >
                    <div className="font-semibold text-slate-900">{std.name}</div>
                    <div className="num mt-1 flex items-center gap-3 text-slate-600">
                      <span>总科目 {std.total_accounts}</span>
                      <span>末级科目 {std.leaf_accounts}</span>
                      <span>{std.max_level} 级树</span>
                    </div>
                  </div>
                ))}
              </div>
              {meta && (
                <div className="mt-3 rounded-xl bg-slate-50 px-3.5 py-2.5 text-xs text-slate-600">
                  已预置 <span className="num font-semibold">{meta.tax_policies.length}</span>{" "}
                  项版本化中国税收政策 ·{" "}
                  <span className="num font-semibold">{meta.report_templates.length}</span>{" "}
                  套电子税局口径财务报表模板
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* 添加/调整成员抽屉 */}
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
              className="rounded-lg bg-[#168a5a] px-4 py-1.5 text-xs font-medium text-white hover:bg-[#12744b] disabled:opacity-60"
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

      {/* 编辑账套抽屉 */}
      <Drawer
        open={Boolean(editingBook)}
        onClose={() => setEditingBook(null)}
        title={`编辑企业账套：${editingBook?.name ?? ""}`}
        footer={
          <>
            <button
              type="button"
              onClick={() => setEditingBook(null)}
              className="rounded-lg border border-slate-200 px-4 py-1.5 text-xs text-slate-700 hover:bg-slate-100"
            >
              取消
            </button>
            <button
              type="button"
              disabled={bookSaving}
              onClick={() => void handleSaveBook()}
              className="rounded-lg bg-[#168a5a] px-4 py-1.5 text-xs font-medium text-white hover:bg-[#12744b] disabled:opacity-60"
            >
              {bookSaving ? "保存中…" : "保存修改"}
            </button>
          </>
        }
      >
        <div className="space-y-4">
          {bookFormError && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {bookFormError}
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">企业名称</label>
            <input
              value={bookName}
              onChange={(e) => setBookName(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">行政区划代码</label>
            <input
              value={bookRegion}
              onChange={(e) => setBookRegion(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">增值税申报频率</label>
            <select
              value={bookVatFreq}
              onChange={(e) => setBookVatFreq(e.target.value as "MONTHLY" | "QUARTERLY")}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="QUARTERLY">按季申报</option>
              <option value="MONTHLY">按月申报</option>
            </select>
          </div>
        </div>
      </Drawer>

      {/* 永久删除账套确认弹窗 */}
      <ConfirmDialog
        open={Boolean(deletingBook)}
        tone="danger"
        title={`彻底删除账套「${deletingBook?.name ?? ""}」`}
        description="此操作不可恢复！将永久清除该账套下的全部凭证、账簿余额、数电票、银行流水、固定资产、薪酬工资表、报税记录与存储附件。正式经营账套建议优先使用「归档」。"
        confirmLabel="确认永久删除账套"
        confirmKeyword={deletingBook?.name}
        confirmKeywordPlaceholder="请输入完整企业名称"
        requirePassword
        busy={deleteBookBusy}
        error={deleteBookError}
        onCancel={() => setDeletingBook(null)}
        onConfirm={handleConfirmDeleteBook}
      />

      {/* 移出成员确认弹窗 */}
      <ConfirmDialog
        open={Boolean(removingMember)}
        tone="danger"
        title={`移出成员「${removingMember?.full_name ?? ""}」`}
        description={`确认将 ${removingMember?.email ?? ""} 移出当前工作区？移出后该账号将立即失去本工作区访问权限，但历史操作审计记录会被保留。`}
        confirmLabel="确认移出"
        busy={removeBusy}
        error={removeError}
        onCancel={() => setRemovingMember(null)}
        onConfirm={() => void handleConfirmRemoveMember()}
      />

      {/* 注销个人账号确认弹窗 */}
      <ConfirmDialog
        open={deleteAcctOpen}
        tone="danger"
        title="确认注销我的账号"
        description="账号注销后无法恢复，全部登录会话将立即失效。若仅需停用测试账号，请核对下方选项。"
        confirmLabel="永久注销账号"
        confirmKeyword={user?.email}
        confirmKeywordPlaceholder="请输入您的登录邮箱"
        requirePassword
        checkboxLabel="同时彻底销毁我独自拥有的工作区与全部企业账套（仅对只有我 1 名成员的工作区生效）"
        checkboxChecked={destroySolo}
        onCheckboxChange={setDestroySolo}
        busy={deleteAcctBusy}
        error={deleteAcctError}
        onCancel={() => setDeleteAcctOpen(false)}
        onConfirm={handleConfirmDeleteAccount}
      />
    </AppShell>
  );
}
