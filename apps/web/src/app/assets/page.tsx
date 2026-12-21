"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ArrowRightLeft,
  Calculator,
  Eye,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
import {
  ApiError,
  apiRequest,
  createIdempotencyKey,
  type AccountItem,
  type AssetListResponse,
  type AuxItem,
  type DepreciationPreviewResponse,
  type DepreciationRunResponse,
  type FixedAssetDetail,
  type FixedAssetSummaryItem,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMoneyStr } from "@/lib/money";

const CATEGORY_LABELS: Record<string, string> = {
  BUILDING: "房屋建筑物",
  MACHINERY: "机械设备",
  FURNITURE: "器具家具",
  VEHICLE: "运输设备",
  ELECTRONICS: "电子设备",
  OTHER: "其他资产",
};

const DEFAULT_LIFE_MONTHS: Record<string, number> = {
  BUILDING: 240,
  MACHINERY: 120,
  FURNITURE: 60,
  VEHICLE: 48,
  ELECTRONICS: 36,
  OTHER: 60,
};

const METHOD_LABELS: Record<string, string> = {
  STRAIGHT_LINE: "年限平均法",
  DOUBLE_DECLINING: "双倍余额递减",
  SUM_OF_YEARS: "年数总和法",
  NONE: "不计提折旧",
};

const STATUS_BADGES: Record<string, { label: string; cls: string }> = {
  ACTIVE: { label: "在用计提", cls: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-600/20" },
  PAUSED: { label: "暂停折旧", cls: "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20" },
  FULLY_DEPRECIATED: { label: "已提足", cls: "bg-sky-50 text-sky-700 ring-1 ring-sky-600/20" },
  DISPOSED: { label: "已处置", cls: "bg-slate-100 text-slate-500" },
  SCRAPPED: { label: "已报废", cls: "bg-rose-50 text-rose-600" },
};

const CHANGE_TYPE_LABELS: Record<string, string> = {
  ORIGINAL_VALUE: "原值调整",
  USEFUL_LIFE: "使用年限变更",
  SALVAGE_RATE: "残值率变更",
  DEPARTMENT: "使用部门调拨",
  EXPENSE_ACCOUNT: "折旧费用科目变更",
  METHOD: "折旧方法变更",
  STATUS_PAUSE: "暂停计提",
  STATUS_RESUME: "恢复计提",
  DISPOSAL: "处置转让",
  SCRAP: "报废清理",
};

function nextPeriodStr(period: string): string {
  const [y, m] = period.split("-").map(Number);
  if (m === 12) return `${y + 1}-01`;
  return `${y}-${String(m + 1).padStart(2, "0")}`;
}

export default function AssetsPage() {
  const { activeBook, role } = useAuth();
  const bookId = activeBook?.id ?? null;
  const canEdit =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT" || role === "ACCOUNTANT";
  const canAutoPost = role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";

  const [tab, setTab] = useState<"cards" | "depreciation">("cards");
  const [data, setData] = useState<AssetListResponse | null>(null);
  const [depts, setDepts] = useState<AuxItem[]>([]);
  const [leafAccounts, setLeafAccounts] = useState<AccountItem[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const [depPeriod, setDepPeriod] = useState("");
  const [preview, setPreview] = useState<DepreciationPreviewResponse | null>(null);
  const [autoPost, setAutoPost] = useState(false);
  const [runningDep, setRunningDep] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [createForm, setCreateForm] = useState({
    name: "",
    category: "ELECTRONICS",
    specification: "",
    location: "",
    department_aux_id: "",
    purchase_date: "",
    start_depreciation_period: "",
    depreciation_method: "STRAIGHT_LINE",
    original_value: "",
    salvage_rate: "0.05",
    useful_life_months: "36",
    expense_account_code: "",
    remark: "",
  });

  const [detailOpen, setDetailOpen] = useState(false);
  const [detail, setDetail] = useState<FixedAssetDetail | null>(null);

  const [changeAsset, setChangeAsset] = useState<FixedAssetSummaryItem | null>(null);
  const [changeForm, setChangeForm] = useState({
    change_date: "",
    change_type: "ORIGINAL_VALUE",
    new_original_value: "",
    new_useful_life_months: "",
    new_salvage_rate: "",
    new_department_aux_id: "",
    new_expense_account_code: "",
    new_method: "STRAIGHT_LINE",
    reason: "",
  });

  const [disposeAsset, setDisposeAsset] = useState<FixedAssetSummaryItem | null>(null);
  const [disposeAutoPost, setDisposeAutoPost] = useState(false);
  const [disposeForm, setDisposeForm] = useState({
    disposal_type: "DISPOSAL" as "DISPOSAL" | "SCRAP",
    disposal_date: "",
    disposal_income: "0.00",
    disposal_expense: "0.00",
    bank_account_code: "1002",
    generate_voucher: true,
    reason: "",
  });

  const [voucherDrawerId, setVoucherDrawerId] = useState<string | null>(null);

  useEffect(() => {
    setData(null);
    setDepts([]);
    setLeafAccounts([]);
    setPreview(null);
    setDetail(null);
    setDetailOpen(false);
    setChangeAsset(null);
    setDisposeAsset(null);
    setDisposeAutoPost(false);
    setVoucherDrawerId(null);
    setError(null);
    setToast(null);
    if (activeBook) {
      const defaultExp = activeBook.accounting_standard === "ENTERPRISE" ? "660205" : "560205";
      setDepPeriod(activeBook.current_period);
      setCreateForm((p) => ({
        ...p,
        purchase_date: `${activeBook.current_period}-01`,
        start_depreciation_period: nextPeriodStr(activeBook.current_period),
        expense_account_code: defaultExp,
      }));
      setChangeForm((p) => ({ ...p, change_date: `${activeBook.current_period}-15` }));
      setDisposeForm((p) => ({ ...p, disposal_date: `${activeBook.current_period}-25` }));
    }
  }, [bookId]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadAssets = useCallback(async () => {
    if (!bookId) return;
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (statusFilter) qs.set("status", statusFilter);
      if (categoryFilter) qs.set("category", categoryFilter);
      if (keyword.trim()) qs.set("keyword", keyword.trim());
      const res = await apiRequest<AssetListResponse>(
        `/books/${bookId}/assets${qs.toString() ? `?${qs.toString()}` : ""}`,
      );
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载固定资产列表失败");
    } finally {
      setLoading(false);
    }
  }, [bookId, statusFilter, categoryFilter, keyword]);

  const loadAuxAndAccounts = useCallback(async () => {
    if (!bookId) return;
    try {
      const [auxRows, accts] = await Promise.all([
        apiRequest<AuxItem[]>(`/books/${bookId}/aux-items?aux_type=DEPARTMENT`),
        apiRequest<AccountItem[]>(`/books/${bookId}/accounts`),
      ]);
      setDepts(auxRows.filter((d) => d.is_active));
      setLeafAccounts(accts.filter((a) => a.is_leaf && a.is_active));
    } catch {
      // 忽略辅助加载异常
    }
  }, [bookId]);

  const loadPreview = useCallback(async () => {
    if (!bookId || !depPeriod) return;
    setError(null);
    try {
      const res = await apiRequest<DepreciationPreviewResponse>(
        `/books/${bookId}/assets/depreciation/preview?period=${encodeURIComponent(depPeriod)}`,
      );
      setPreview(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载折旧预览失败");
    }
  }, [bookId, depPeriod]);

  useEffect(() => {
    void loadAssets();
    void loadAuxAndAccounts();
  }, [loadAssets, loadAuxAndAccounts]);

  useEffect(() => {
    if (tab === "depreciation") void loadPreview();
  }, [tab, loadPreview]);

  const handleCreateAsset = async () => {
    if (!bookId) return;
    setError(null);
    try {
      const created = await apiRequest<FixedAssetDetail>(`/books/${bookId}/assets`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body: {
          name: createForm.name,
          category: createForm.category,
          specification: createForm.specification,
          location: createForm.location,
          department_aux_id: createForm.department_aux_id || null,
          purchase_date: createForm.purchase_date,
          start_depreciation_period: createForm.start_depreciation_period || null,
          depreciation_method: createForm.depreciation_method,
          original_value: createForm.original_value,
          salvage_rate: createForm.salvage_rate,
          useful_life_months: Number(createForm.useful_life_months) || null,
          expense_account_code: createForm.expense_account_code || null,
          remark: createForm.remark,
        },
      });
      setCreateOpen(false);
      setCreateForm((p) => ({ ...p, name: "", original_value: "", specification: "", remark: "" }));
      setToast(`固定资产卡片 ${created.asset_code} 已创建`);
      await loadAssets();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "新增固定资产卡片失败");
    }
  };

  const openDetail = async (id: string) => {
    if (!bookId) return;
    setDetailOpen(true);
    setDetail(null);
    try {
      const res = await apiRequest<FixedAssetDetail>(`/books/${bookId}/assets/${id}`);
      setDetail(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载资产详情失败");
    }
  };

  const handleChangeSubmit = async () => {
    if (!bookId || !changeAsset) return;
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/assets/${changeAsset.id}/changes`, {
        method: "POST",
        body: {
          change_date: changeForm.change_date,
          change_type: changeForm.change_type,
          new_original_value:
            changeForm.change_type === "ORIGINAL_VALUE" ? changeForm.new_original_value : null,
          new_useful_life_months:
            changeForm.change_type === "USEFUL_LIFE"
              ? Number(changeForm.new_useful_life_months)
              : null,
          new_salvage_rate:
            changeForm.change_type === "SALVAGE_RATE" ? changeForm.new_salvage_rate : null,
          new_department_aux_id:
            changeForm.change_type === "DEPARTMENT"
              ? changeForm.new_department_aux_id || null
              : null,
          new_expense_account_code:
            changeForm.change_type === "EXPENSE_ACCOUNT"
              ? changeForm.new_expense_account_code
              : null,
          new_method: changeForm.change_type === "METHOD" ? changeForm.new_method : null,
          reason: changeForm.reason,
        },
      });
      setToast(`资产 ${changeAsset.asset_code} 变动已登记`);
      setChangeAsset(null);
      await loadAssets();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登记变动失败");
    }
  };

  const handleDisposeSubmit = async () => {
    if (!bookId || !disposeAsset) return;
    setError(null);
    try {
      const res = await apiRequest<FixedAssetDetail>(
        `/books/${bookId}/assets/${disposeAsset.id}/dispose`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: {
            ...disposeForm,
            auto_post: canAutoPost && disposeForm.generate_voucher && disposeAutoPost,
          },
        },
      );
      setToast(
        `资产 ${res.asset_code} 已完成${disposeForm.disposal_type === "DISPOSAL" ? "处置" : "报废"}${res.disposal_voucher_no ? `，凭证 ${res.disposal_voucher_no}` : ""}`,
      );
      setDisposeAsset(null);
      await loadAssets();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "处置固定资产失败");
    }
  };

  const handleRunDepreciation = async () => {
    if (!bookId || !depPeriod) return;
    setRunningDep(true);
    setError(null);
    try {
      const res = await apiRequest<DepreciationRunResponse>(
        `/books/${bookId}/assets/depreciation/run`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: {
            period: depPeriod,
            generate_voucher: true,
            auto_post: canAutoPost && autoPost,
          },
        },
      );
      setToast(
        `${res.period} 折旧计提完成：${res.processed_count} 项，合计 ¥${formatMoneyStr(res.total_depreciation)}${res.voucher_no ? `，已生成凭证 ${res.voucher_no}` : ""}`,
      );
      await Promise.all([loadPreview(), loadAssets()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "执行月度折旧计提失败");
    } finally {
      setRunningDep(false);
    }
  };

  const ov = data?.overview;

  return (
    <AppShell>
      <div className="space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold text-slate-900">固定资产与自动折旧</h1>
            <p className="mt-0.5 text-xs text-slate-500">
              当月增加次月起提、当月减少当月照提，支持年限平均法与加速折旧、1606 清理与凭证溯源。
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                void loadAssets();
                if (tab === "depreciation") void loadPreview();
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              刷新
            </button>
            {canEdit && (
              <button
                type="button"
                onClick={() => setCreateOpen(true)}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
              >
                <Plus className="h-3.5 w-3.5" />
                新增资产卡片
              </button>
            )}
          </div>
        </div>

        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
            {error}
          </div>
        )}
        {toast && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-800">
            {toast}
          </div>
        )}

        {/* 汇总 KPI */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] text-slate-500">在账资产原值合计</div>
            <div className="num mt-1 font-mono text-lg font-semibold text-slate-900">
              ¥{formatMoneyStr(ov?.total_original_value ?? "0.00")}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] text-slate-500">累计折旧合计</div>
            <div className="num mt-1 font-mono text-lg font-semibold text-amber-700">
              ¥{formatMoneyStr(ov?.total_accumulated_depreciation ?? "0.00")}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] text-slate-500">账面净值合计</div>
            <div className="num mt-1 font-mono text-lg font-semibold text-emerald-700">
              ¥{formatMoneyStr(ov?.total_net_value ?? "0.00")}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] text-slate-500">资产状态分布</div>
            <div className="num mt-1 text-xs font-medium text-slate-800">
              在用 {ov?.active_count ?? 0} · 提足 {ov?.fully_depreciated_count ?? 0} · 已处置{" "}
              {ov?.disposed_count ?? 0}
            </div>
          </div>
        </div>

        {/* 标签切换 */}
        <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-1 w-fit text-xs">
          <button
            type="button"
            onClick={() => setTab("cards")}
            className={`rounded-md px-3 py-1.5 font-medium transition ${
              tab === "cards"
                ? "bg-slate-900 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            固定资产卡片
          </button>
          <button
            type="button"
            onClick={() => setTab("depreciation")}
            className={`rounded-md px-3 py-1.5 font-medium transition ${
              tab === "depreciation"
                ? "bg-slate-900 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            月度折旧计提
          </button>
        </div>

        {tab === "cards" && (
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 p-3 text-xs">
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="rounded border border-slate-200 px-2 py-1"
              >
                <option value="">全部状态</option>
                {Object.entries(STATUS_BADGES).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v.label}
                  </option>
                ))}
              </select>
              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="rounded border border-slate-200 px-2 py-1"
              >
                <option value="">全部类别</option>
                {Object.entries(CATEGORY_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
              <input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                placeholder="搜索编号、名称或存放地点…"
                className="w-56 rounded border border-slate-200 px-2.5 py-1"
              />
            </div>

            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                    <th className="px-3 py-2 text-left font-medium">编码 / 名称</th>
                    <th className="px-3 py-2 text-left font-medium">类别 / 部门</th>
                    <th className="px-3 py-2 text-left font-medium">起提期 / 方法</th>
                    <th className="px-3 py-2 text-right font-medium">原值</th>
                    <th className="px-3 py-2 text-right font-medium">累计折旧</th>
                    <th className="px-3 py-2 text-right font-medium">账面净值</th>
                    <th className="px-3 py-2 text-center font-medium">进度</th>
                    <th className="px-3 py-2 text-center font-medium">状态</th>
                    <th className="px-3 py-2 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {loading && (
                    <tr>
                      <td colSpan={9} className="py-10 text-center text-slate-400">
                        加载中…
                      </td>
                    </tr>
                  )}
                  {!loading && (data?.items.length ?? 0) === 0 && (
                    <tr>
                      <td colSpan={9} className="py-10 text-center text-slate-400">
                        暂无固定资产卡片，点击右上角「新增资产卡片」开始登记
                      </td>
                    </tr>
                  )}
                  {(data?.items ?? []).map((item) => {
                    const badge = STATUS_BADGES[item.status] ?? { label: item.status, cls: "" };
                    const closed = item.status === "DISPOSED" || item.status === "SCRAPPED";
                    return (
                      <tr key={item.id} className="hover:bg-slate-50/60">
                        <td className="px-3 py-2.5">
                          <div className="num font-mono text-[11px] text-slate-500">
                            {item.asset_code}
                          </div>
                          <div className="font-medium text-slate-900">{item.name}</div>
                        </td>
                        <td className="px-3 py-2.5 text-slate-600">
                          <div>{CATEGORY_LABELS[item.category] ?? item.category}</div>
                          <div className="text-[11px] text-slate-400">
                            {item.department_name ?? "未指定部门"}
                          </div>
                        </td>
                        <td className="px-3 py-2.5 text-slate-600">
                          <div className="num">{item.start_depreciation_period}</div>
                          <div className="text-[11px] text-slate-400">
                            {METHOD_LABELS[item.depreciation_method] ?? item.depreciation_method}
                          </div>
                        </td>
                        <td className="num px-3 py-2.5 text-right font-mono">
                          {formatMoneyStr(item.original_value)}
                        </td>
                        <td className="num px-3 py-2.5 text-right font-mono text-amber-700">
                          {formatMoneyStr(item.accumulated_depreciation)}
                        </td>
                        <td className="num px-3 py-2.5 text-right font-mono font-medium text-emerald-700">
                          {formatMoneyStr(item.net_value)}
                        </td>
                        <td className="num px-3 py-2.5 text-center text-slate-600">
                          {item.depreciated_months}/{item.useful_life_months}月
                        </td>
                        <td className="px-3 py-2.5 text-center">
                          <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${badge.cls}`}>
                            {badge.label}
                          </span>
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => void openDetail(item.id)}
                              className="rounded border border-slate-200 px-2 py-0.5 text-[11px] text-slate-700 hover:bg-slate-50"
                            >
                              <Eye className="mr-0.5 inline h-3 w-3" />
                              详情
                            </button>
                            {canEdit && !closed && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setChangeForm((p) => ({
                                      ...p,
                                      new_original_value: item.original_value,
                                      new_useful_life_months: String(item.useful_life_months),
                                      new_salvage_rate: item.salvage_rate,
                                      new_department_aux_id: item.department_aux_id ?? "",
                                      new_expense_account_code: item.expense_account_code,
                                      new_method: item.depreciation_method,
                                      reason: "",
                                    }));
                                    setChangeAsset(item);
                                  }}
                                  className="rounded border border-sky-200 px-2 py-0.5 text-[11px] text-sky-700 hover:bg-sky-50"
                                >
                                  <ArrowRightLeft className="mr-0.5 inline h-3 w-3" />
                                  变动
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDisposeAsset(item)}
                                  className="rounded border border-rose-200 px-2 py-0.5 text-[11px] text-rose-700 hover:bg-rose-50"
                                >
                                  <Trash2 className="mr-0.5 inline h-3 w-3" />
                                  处置
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === "depreciation" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 text-xs">
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-1.5 text-slate-600">
                  计提期间
                  <input
                    value={depPeriod}
                    onChange={(e) => setDepPeriod(e.target.value)}
                    placeholder="YYYY-MM"
                    className="num w-28 rounded border border-slate-200 px-2.5 py-1 font-mono"
                  />
                </label>
                <button
                  type="button"
                  onClick={() => void loadPreview()}
                  className="rounded border border-slate-200 bg-white px-3 py-1.5 text-slate-700 hover:bg-slate-50"
                >
                  预览计提明细
                </button>
                <span className="num text-slate-500">
                  待计提 {preview?.eligible_count ?? 0} 项（¥
                  {formatMoneyStr(preview?.planned_total ?? "0.00")}） · 已计提{" "}
                  {preview?.already_depreciated_count ?? 0} 项（¥
                  {formatMoneyStr(preview?.posted_total ?? "0.00")}）
                </span>
              </div>
              {canEdit && (
                <div className="flex items-center gap-3">
                  {canAutoPost && (
                    <label className="inline-flex items-center gap-1 text-slate-600">
                      <input
                        type="checkbox"
                        checked={autoPost}
                        onChange={(e) => setAutoPost(e.target.checked)}
                      />
                      自动过账
                    </label>
                  )}
                  <button
                    type="button"
                    disabled={runningDep || (preview?.eligible_count ?? 0) === 0}
                    onClick={() => void handleRunDepreciation()}
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3.5 py-1.5 font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                  >
                    <Calculator className="h-3.5 w-3.5" />
                    {runningDep ? "计提中…" : "一键计提折旧并生凭证"}
                  </button>
                </div>
              )}
            </div>

            <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                    <th className="px-3 py-2 text-left font-medium">资产</th>
                    <th className="px-3 py-2 text-left font-medium">部门 / 费用科目</th>
                    <th className="px-3 py-2 text-right font-medium">原值</th>
                    <th className="px-3 py-2 text-right font-medium">期初累折</th>
                    <th className="px-3 py-2 text-right font-medium">本期折旧额</th>
                    <th className="px-3 py-2 text-right font-medium">期末净值</th>
                    <th className="px-3 py-2 text-center font-medium">状态 / 凭证</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(preview?.items.length ?? 0) === 0 && (
                    <tr>
                      <td colSpan={7} className="py-10 text-center text-slate-400">
                        当前期间 {depPeriod} 暂无应计提或已计提折旧的固定资产
                      </td>
                    </tr>
                  )}
                  {(preview?.items ?? []).map((row) => (
                    <tr key={row.asset_id}>
                      <td className="px-3 py-2">
                        <span className="num mr-1.5 font-mono text-slate-500">
                          {row.asset_code}
                        </span>
                        <span className="font-medium text-slate-900">{row.name}</span>
                      </td>
                      <td className="px-3 py-2 text-slate-600">
                        {row.department_name ?? "未指定"} ·{" "}
                        <span className="num font-mono">{row.expense_account_code}</span>
                      </td>
                      <td className="num px-3 py-2 text-right font-mono">
                        {formatMoneyStr(row.original_value)}
                      </td>
                      <td className="num px-3 py-2 text-right font-mono">
                        {formatMoneyStr(row.opening_accumulated_depreciation)}
                      </td>
                      <td className="num px-3 py-2 text-right font-mono font-semibold text-emerald-700">
                        {formatMoneyStr(row.planned_depreciation)}
                      </td>
                      <td className="num px-3 py-2 text-right font-mono">
                        {formatMoneyStr(row.ending_net_value)}
                      </td>
                      <td className="px-3 py-2 text-center">
                        {row.already_depreciated ? (
                          row.voucher_id && row.voucher_no ? (
                            <button
                              type="button"
                              onClick={() => setVoucherDrawerId(row.voucher_id)}
                              className="num font-mono text-emerald-700 underline hover:text-emerald-900"
                            >
                              {row.voucher_no}
                            </button>
                          ) : (
                            <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] text-slate-600">
                              已计提
                            </span>
                          )
                        ) : (
                          <span className="rounded bg-amber-50 px-2 py-0.5 text-[10px] text-amber-700">
                            待计提
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      {/* 新增卡片抽屉 */}
      <Drawer
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="新增固定资产卡片"
        subtitle="默认遵循当月增加次月起提规则，支持自定义起提期间"
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-600"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleCreateAsset()}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
            >
              确认登记
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">资产名称 *</span>
              <input
                value={createForm.name}
                onChange={(e) => setCreateForm((p) => ({ ...p, name: e.target.value }))}
                placeholder="例如：MacBook Pro 研发电脑"
                className="w-full rounded border border-slate-200 px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">资产类别</span>
              <select
                value={createForm.category}
                onChange={(e) => {
                  const cat = e.target.value;
                  setCreateForm((p) => ({
                    ...p,
                    category: cat,
                    useful_life_months: String(DEFAULT_LIFE_MONTHS[cat] ?? 60),
                  }));
                }}
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                {Object.entries(CATEGORY_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">资产原值（元）*</span>
              <input
                value={createForm.original_value}
                onChange={(e) => setCreateForm((p) => ({ ...p, original_value: e.target.value }))}
                placeholder="例如 18000.00"
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">预计净残值率（0~1）</span>
              <input
                value={createForm.salvage_rate}
                onChange={(e) => setCreateForm((p) => ({ ...p, salvage_rate: e.target.value }))}
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">购置日期 *</span>
              <input
                type="date"
                value={createForm.purchase_date}
                onChange={(e) => {
                  const d = e.target.value;
                  setCreateForm((p) => ({
                    ...p,
                    purchase_date: d,
                    start_depreciation_period: d ? nextPeriodStr(d.slice(0, 7)) : "",
                  }));
                }}
                className="w-full rounded border border-slate-200 px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">开始折旧期间</span>
              <input
                value={createForm.start_depreciation_period}
                onChange={(e) =>
                  setCreateForm((p) => ({ ...p, start_depreciation_period: e.target.value }))
                }
                placeholder="YYYY-MM"
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">折旧方法</span>
              <select
                value={createForm.depreciation_method}
                onChange={(e) =>
                  setCreateForm((p) => ({ ...p, depreciation_method: e.target.value }))
                }
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                {Object.entries(METHOD_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">预计使用月数</span>
              <input
                value={createForm.useful_life_months}
                onChange={(e) =>
                  setCreateForm((p) => ({ ...p, useful_life_months: e.target.value }))
                }
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">使用部门</span>
              <select
                value={createForm.department_aux_id}
                onChange={(e) =>
                  setCreateForm((p) => ({ ...p, department_aux_id: e.target.value }))
                }
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                <option value="">自动匹配默认部门</option>
                {depts.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.code} {d.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">折旧费用科目</span>
              <select
                value={createForm.expense_account_code}
                onChange={(e) =>
                  setCreateForm((p) => ({ ...p, expense_account_code: e.target.value }))
                }
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                {leafAccounts.map((a) => (
                  <option key={a.id} value={a.code}>
                    {a.code} {a.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-slate-600">备注</span>
            <input
              value={createForm.remark}
              onChange={(e) => setCreateForm((p) => ({ ...p, remark: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
        </div>
      </Drawer>

      {/* 卡片详情抽屉 */}
      <Drawer
        open={detailOpen}
        onClose={() => setDetailOpen(false)}
        title={detail ? `${detail.asset_code} ${detail.name}` : "固定资产详情"}
        widthClass="max-w-2xl"
      >
        {!detail ? (
          <div className="py-10 text-center text-xs text-slate-400">正在加载…</div>
        ) : (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-3 gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div>
                <div className="text-slate-500">原值</div>
                <div className="num font-mono font-semibold">
                  ¥{formatMoneyStr(detail.original_value)}
                </div>
              </div>
              <div>
                <div className="text-slate-500">累计折旧</div>
                <div className="num font-mono font-semibold text-amber-700">
                  ¥{formatMoneyStr(detail.accumulated_depreciation)}
                </div>
              </div>
              <div>
                <div className="text-slate-500">账面净值</div>
                <div className="num font-mono font-semibold text-emerald-700">
                  ¥{formatMoneyStr(detail.net_value)}
                </div>
              </div>
            </div>

            <div>
              <h3 className="mb-1.5 font-semibold text-slate-800">
                折旧计提记录（{detail.depreciation_records.length}）
              </h3>
              <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                {detail.depreciation_records.length === 0 ? (
                  <div className="py-4 text-center text-slate-400">暂无折旧计提记录</div>
                ) : (
                  detail.depreciation_records.map((rec) => (
                    <div key={rec.id} className="flex items-center justify-between px-3 py-2">
                      <div>
                        <span className="num font-mono font-medium">{rec.period}</span> · 计提 ¥
                        {formatMoneyStr(rec.depreciation_amount)} · 期末净值 ¥
                        {formatMoneyStr(rec.ending_net_value)}
                      </div>
                      {rec.voucher_id && rec.voucher_no && (
                        <button
                          type="button"
                          onClick={() => setVoucherDrawerId(rec.voucher_id)}
                          className="num font-mono text-emerald-700 underline"
                        >
                          {rec.voucher_no}
                        </button>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>

            <div>
              <h3 className="mb-1.5 font-semibold text-slate-800">
                变动与处置记录（{detail.changes.length}）
              </h3>
              <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                {detail.changes.length === 0 ? (
                  <div className="py-4 text-center text-slate-400">暂无变动记录</div>
                ) : (
                  detail.changes.map((ch) => (
                    <div key={ch.id} className="flex items-center justify-between px-3 py-2">
                      <div>
                        <span className="font-medium">
                          {CHANGE_TYPE_LABELS[ch.change_type] ?? ch.change_type}
                        </span>{" "}
                        <span className="text-slate-400">({ch.change_date})</span>
                        {ch.reason && <span className="ml-2 text-slate-600">{ch.reason}</span>}
                      </div>
                      {ch.voucher_id && ch.voucher_no && (
                        <button
                          type="button"
                          onClick={() => setVoucherDrawerId(ch.voucher_id)}
                          className="num font-mono text-emerald-700 underline"
                        >
                          {ch.voucher_no}
                        </button>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
      </Drawer>

      {/* 资产变动抽屉 */}
      <Drawer
        open={Boolean(changeAsset)}
        onClose={() => setChangeAsset(null)}
        title={changeAsset ? `资产变动：${changeAsset.asset_code}` : "资产变动"}
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setChangeAsset(null)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleChangeSubmit()}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-medium text-white"
            >
              保存变动
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="text-slate-600">变动类型</span>
            <select
              value={changeForm.change_type}
              onChange={(e) => setChangeForm((p) => ({ ...p, change_type: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2 py-1.5"
            >
              <option value="ORIGINAL_VALUE">原值调整</option>
              <option value="USEFUL_LIFE">使用年限变更</option>
              <option value="SALVAGE_RATE">残值率变更</option>
              <option value="DEPARTMENT">使用部门调拨</option>
              <option value="EXPENSE_ACCOUNT">折旧费用科目变更</option>
              <option value="METHOD">折旧方法变更</option>
              <option value="STATUS_PAUSE">暂停计提</option>
              <option value="STATUS_RESUME">恢复计提</option>
            </select>
          </label>
          <label className="block space-y-1">
            <span className="text-slate-600">变动日期</span>
            <input
              type="date"
              value={changeForm.change_date}
              onChange={(e) => setChangeForm((p) => ({ ...p, change_date: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
          {changeForm.change_type === "ORIGINAL_VALUE" && (
            <label className="block space-y-1">
              <span className="text-slate-600">新原值</span>
              <input
                value={changeForm.new_original_value}
                onChange={(e) =>
                  setChangeForm((p) => ({ ...p, new_original_value: e.target.value }))
                }
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          )}
          {changeForm.change_type === "USEFUL_LIFE" && (
            <label className="block space-y-1">
              <span className="text-slate-600">新使用月数</span>
              <input
                value={changeForm.new_useful_life_months}
                onChange={(e) =>
                  setChangeForm((p) => ({ ...p, new_useful_life_months: e.target.value }))
                }
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          )}
          {changeForm.change_type === "SALVAGE_RATE" && (
            <label className="block space-y-1">
              <span className="text-slate-600">新残值率（0~1）</span>
              <input
                value={changeForm.new_salvage_rate}
                onChange={(e) =>
                  setChangeForm((p) => ({ ...p, new_salvage_rate: e.target.value }))
                }
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          )}
          {changeForm.change_type === "DEPARTMENT" && (
            <label className="block space-y-1">
              <span className="text-slate-600">新使用部门</span>
              <select
                value={changeForm.new_department_aux_id}
                onChange={(e) =>
                  setChangeForm((p) => ({ ...p, new_department_aux_id: e.target.value }))
                }
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                <option value="">不指定</option>
                {depts.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.code} {d.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {changeForm.change_type === "EXPENSE_ACCOUNT" && (
            <label className="block space-y-1">
              <span className="text-slate-600">新折旧费用科目</span>
              <select
                value={changeForm.new_expense_account_code}
                onChange={(e) =>
                  setChangeForm((p) => ({ ...p, new_expense_account_code: e.target.value }))
                }
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                <option value="">请选择末级科目</option>
                {leafAccounts.map((a) => (
                  <option key={a.id} value={a.code}>
                    {a.code} {a.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {changeForm.change_type === "METHOD" && (
            <label className="block space-y-1">
              <span className="text-slate-600">新折旧方法</span>
              <select
                value={changeForm.new_method}
                onChange={(e) => setChangeForm((p) => ({ ...p, new_method: e.target.value }))}
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                {Object.entries(METHOD_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="block space-y-1">
            <span className="text-slate-600">变动原因</span>
            <input
              value={changeForm.reason}
              onChange={(e) => setChangeForm((p) => ({ ...p, reason: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
        </div>
      </Drawer>

      {/* 资产处置抽屉 */}
      <Drawer
        open={Boolean(disposeAsset)}
        onClose={() => setDisposeAsset(null)}
        title={disposeAsset ? `处置/报废：${disposeAsset.asset_code}` : "资产处置"}
        subtitle="自动按双准则生成 1606 固定资产清理平衡凭证"
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDisposeAsset(null)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleDisposeSubmit()}
              className="rounded-lg bg-rose-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-rose-700"
            >
              确认处置清理
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">处置类型</span>
              <select
                value={disposeForm.disposal_type}
                onChange={(e) =>
                  setDisposeForm((p) => ({
                    ...p,
                    disposal_type: e.target.value as "DISPOSAL" | "SCRAP",
                  }))
                }
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                <option value="DISPOSAL">出售转让（处置损益）</option>
                <option value="SCRAP">报废毁损（营业外收支）</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">处置日期</span>
              <input
                type="date"
                value={disposeForm.disposal_date}
                onChange={(e) =>
                  setDisposeForm((p) => ({ ...p, disposal_date: e.target.value }))
                }
                className="w-full rounded border border-slate-200 px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">处置/残值收入</span>
              <input
                value={disposeForm.disposal_income}
                onChange={(e) =>
                  setDisposeForm((p) => ({ ...p, disposal_income: e.target.value }))
                }
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">清理费用</span>
              <input
                value={disposeForm.disposal_expense}
                onChange={(e) =>
                  setDisposeForm((p) => ({ ...p, disposal_expense: e.target.value }))
                }
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          </div>
          <label className="inline-flex items-center gap-1.5 text-slate-600">
            <input
              type="checkbox"
              checked={disposeForm.generate_voucher}
              onChange={(e) =>
                setDisposeForm((p) => ({ ...p, generate_voucher: e.target.checked }))
              }
            />
            同步生成 1606 固定资产清理记账凭证
          </label>
          {disposeForm.generate_voucher && canAutoPost && (
            <label className="ml-4 inline-flex items-center gap-1.5 text-slate-600">
              <input
                type="checkbox"
                checked={disposeAutoPost}
                onChange={(e) => setDisposeAutoPost(e.target.checked)}
              />
              自动过账
            </label>
          )}
          <label className="block space-y-1">
            <span className="text-slate-600">处置说明</span>
            <input
              value={disposeForm.reason}
              onChange={(e) => setDisposeForm((p) => ({ ...p, reason: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
        </div>
      </Drawer>

      <VoucherDetailDrawer
        open={Boolean(voucherDrawerId)}
        voucherId={voucherDrawerId}
        onClose={() => setVoucherDrawerId(null)}
      />
    </AppShell>
  );
}
