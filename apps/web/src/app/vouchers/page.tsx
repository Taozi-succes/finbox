"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  BookmarkPlus,
  Download,
  Edit3,
  FileCheck2,
  FileText,
  ListOrdered,
  Paperclip,
  Plus,
  Printer,
  RotateCcw,
  Send,
  Trash2,
  Undo2,
  Upload,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { useToast } from "@/components/ToastProvider";
import { EmptyState, NoBookEmptyState, PageHeader, TableSkeleton } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { FilterBar, SearchInput } from "@/components/ui/filter-bar";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/select";
import {
  ApiError,
  apiFetchBlob,
  apiRequest,
  apiUploadFile,
  createIdempotencyKey,
  type BatchActionResult,
  type FiscalPeriodItem,
  type RenumberResult,
  type VoucherAttachmentItem,
  type VoucherDetail,
  type VoucherListPage,
  type VoucherSummaryItem,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatFileSize, formatMoneyStr } from "@/lib/money";

const SAVED_VIEWS_KEY = "finbox.voucher_saved_views";

interface SavedView {
  id: string;
  label: string;
  status: string;
  sourceType: string;
  keyword: string;
  builtin?: boolean;
}

const BUILTIN_VIEWS: SavedView[] = [
  { id: "all", label: "全部凭证", status: "", sourceType: "", keyword: "", builtin: true },
  { id: "draft", label: "待审核", status: "DRAFT", sourceType: "", keyword: "", builtin: true },
  { id: "approved", label: "待过账", status: "APPROVED", sourceType: "", keyword: "", builtin: true },
  { id: "posted", label: "已过账", status: "POSTED", sourceType: "", keyword: "", builtin: true },
  {
    id: "reversal",
    label: "红字冲销",
    status: "",
    sourceType: "REVERSAL",
    keyword: "",
    builtin: true,
  },
];

const STATUS_BADGES: Record<string, { label: string; cls: string }> = {
  DRAFT: { label: "草稿", cls: "bg-slate-100 text-slate-600" },
  APPROVED: { label: "已审核", cls: "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20" },
  POSTED: { label: "已过账", cls: "bg-[#edf7f1] text-[#16794d] ring-1 ring-[#168a5a]/20" },
};

const SOURCE_LABELS: Record<string, string> = {
  MANUAL: "手工",
  INVOICE: "发票",
  BANKING: "银行",
  PAYROLL: "薪酬",
  ASSET: "资产",
  TAX: "税务",
  CLOSING: "结转",
  OPENING: "期初",
  REVERSAL: "红冲",
};

export default function VouchersPage() {
  const { activeBook, role } = useAuth();
  const toastApi = useToast();
  const canCreate = Boolean(role && role !== "VIEWER");
  const canApprove = role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";
  const canPost = canApprove || role === "ACCOUNTANT";

  const [periods, setPeriods] = useState<FiscalPeriodItem[]>([]);
  const [period, setPeriod] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [keyword, setKeyword] = useState("");
  const [activeViewId, setActiveViewId] = useState("all");
  const [customViews, setCustomViews] = useState<SavedView[]>([]);

  const [pageData, setPageData] = useState<VoucherListPage | null>(null);
  const [loading, setLoading] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [batchReport, setBatchReport] = useState<BatchActionResult | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [detail, setDetail] = useState<VoucherDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [reverseModalOpen, setReverseModalOpen] = useState(false);
  const [reverseReason, setReverseReason] = useState("");
  const [printHtml, setPrintHtml] = useState<string | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const p = params.get("period");
    if (p) setPeriod(p);
    try {
      const raw = window.localStorage.getItem(SAVED_VIEWS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) setCustomViews(parsed);
      }
    } catch {
      // 忽略损坏缓存
    }
  }, []);

  const loadPeriods = useCallback(async () => {
    if (!activeBook) {
      setPeriods([]);
      return;
    }
    try {
      const list = await apiRequest<FiscalPeriodItem[]>(`/books/${activeBook.id}/periods`);
      setPeriods(list);
      setPeriod((prev) => prev || activeBook.current_period);
    } catch {
      // 忽略
    }
  }, [activeBook]);

  useEffect(() => {
    void loadPeriods();
  }, [loadPeriods]);

  const loadVouchers = useCallback(async () => {
    if (!activeBook) {
      setPageData(null);
      return;
    }
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (period) params.set("period", period);
      if (statusFilter) params.set("status", statusFilter);
      if (sourceFilter) params.set("source_type", sourceFilter);
      if (keyword.trim()) params.set("keyword", keyword.trim());
      params.set("limit", "100");
      const data = await apiRequest<VoucherListPage>(
        `/books/${activeBook.id}/vouchers?${params.toString()}`,
      );
      setPageData(data);
      setSelectedIds(new Set());
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "加载凭证列表失败");
    } finally {
      setLoading(false);
    }
  }, [activeBook, period, statusFilter, sourceFilter, keyword]);

  useEffect(() => {
    void loadVouchers();
  }, [loadVouchers]);

  const openDetail = async (id: string) => {
    if (!activeBook) return;
    setDrawerOpen(true);
    setDetailLoading(true);
    setPrintHtml(null);
    try {
      const d = await apiRequest<VoucherDetail>(`/books/${activeBook.id}/vouchers/${id}`);
      setDetail(d);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "加载凭证详情失败");
      setDrawerOpen(false);
    } finally {
      setDetailLoading(false);
    }
  };

  const applyView = (v: SavedView) => {
    setActiveViewId(v.id);
    setStatusFilter(v.status);
    setSourceFilter(v.sourceType);
    setKeyword(v.keyword);
  };

  const saveCurrentView = () => {
    const label = window.prompt("输入自定义筛选视图名称（例如：本月未审核报销）");
    if (!label || !label.trim()) return;
    const view: SavedView = {
      id: `custom-${Date.now()}`,
      label: label.trim(),
      status: statusFilter,
      sourceType: sourceFilter,
      keyword: keyword.trim(),
    };
    const next = [...customViews, view];
    setCustomViews(next);
    setActiveViewId(view.id);
    window.localStorage.setItem(SAVED_VIEWS_KEY, JSON.stringify(next));
  };

  const items = pageData?.items ?? [];
  const allSelected = items.length > 0 && selectedIds.size === items.length;

  const toggleAll = () => {
    if (allSelected) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(items.map((i) => i.id)));
    }
  };

  const toggleRow = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleBatchAction = async (kind: "approve" | "post") => {
    if (!activeBook || selectedIds.size === 0) return;
    setActionBusy(true);
    setErrorMsg(null);
    setBatchReport(null);
    try {
      const res = await apiRequest<BatchActionResult>(
        `/books/${activeBook.id}/vouchers/batch-${kind}`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: { voucher_ids: Array.from(selectedIds) },
        },
      );
      setBatchReport(res);
      await Promise.all([loadVouchers(), loadPeriods()]);
      const summary = `批量${kind === "approve" ? "审核" : "过账"}完成：成功 ${res.succeeded} 张，失败 ${res.failed} 张`;
      if (res.failed === 0) toastApi.success(summary);
      else setErrorMsg(summary);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "批量操作失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handleRenumber = async () => {
    if (!activeBook || !period) return;
    setActionBusy(true);
    setErrorMsg(null);
    try {
      const res = await apiRequest<RenumberResult>(`/books/${activeBook.id}/vouchers/renumber`, {
        method: "POST",
        body: { period, voucher_word: "记", sort_by: "voucher_date" },
      });
      toastApi.success(
        `期间 ${period} 断号整理完成，重排 ${res.renumbered_count} 张凭证（共 ${res.total_vouchers} 张）`,
      );
      await loadVouchers();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "断号整理失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handleSingleAction = async (
    kind: "approve" | "unapprove" | "post" | "delete",
    v: VoucherDetail,
  ) => {
    if (!activeBook) return;
    setActionBusy(true);
    setErrorMsg(null);
    try {
      if (kind === "delete") {
        await apiRequest(`/books/${activeBook.id}/vouchers/${v.id}`, { method: "DELETE" });
        setDrawerOpen(false);
        setDetail(null);
        toastApi.success(`草稿凭证 ${v.voucher_no_display} 已删除`);
      } else {
        const updated = await apiRequest<VoucherDetail>(
          `/books/${activeBook.id}/vouchers/${v.id}/${kind}`,
          {
            method: "POST",
            idempotencyKey: kind === "post" ? createIdempotencyKey() : undefined,
          },
        );
        setDetail(updated);
        const label = kind === "approve" ? "已审核" : kind === "unapprove" ? "已反审核" : "已过账";
        toastApi.success(`凭证 ${updated.voucher_no_display} ${label}`);
      }
      await loadVouchers();
      await loadPeriods();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "操作失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handleReverse = async () => {
    if (!activeBook || !detail) return;
    setActionBusy(true);
    setErrorMsg(null);
    try {
      const rev = await apiRequest<VoucherDetail>(
        `/books/${activeBook.id}/vouchers/${detail.id}/reverse`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: { reason: reverseReason.trim(), auto_post: true },
        },
      );
      setReverseModalOpen(false);
      setReverseReason("");
      setDetail(rev);
      toastApi.success(`已生成并过账红字冲销凭证 ${rev.voucher_no_display}`);
      await loadVouchers();
      await loadPeriods();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "红字冲销失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handlePrintPreview = async (id: string) => {
    if (!activeBook) return;
    try {
      const { blob } = await apiFetchBlob(`/books/${activeBook.id}/vouchers/${id}/print?format=html`);
      const text = await blob.text();
      setPrintHtml(text);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "加载套打预览失败");
    }
  };

  const handleDownloadPdf = async (id: string, displayNo: string) => {
    if (!activeBook) return;
    try {
      const { blob } = await apiFetchBlob(`/books/${activeBook.id}/vouchers/${id}/print?format=pdf`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${displayNo}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "生成 PDF 失败");
    }
  };

  const handleBatchPrintPdf = async () => {
    if (!activeBook || selectedIds.size === 0) return;
    setActionBusy(true);
    try {
      const { blob } = await apiFetchBlob(`/books/${activeBook.id}/vouchers/batch-print`, {
        method: "POST",
        body: { voucher_ids: Array.from(selectedIds), format: "pdf" },
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `凭证批量套打_${selectedIds.size}张.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "批量打印 PDF 失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handleUploadAttachment = async (file: File | undefined) => {
    if (!file || !activeBook || !detail) return;
    try {
      const fd = new FormData();
      fd.append("file", file);
      const att = await apiUploadFile<VoucherAttachmentItem>(
        `/books/${activeBook.id}/vouchers/${detail.id}/attachments`,
        fd,
      );
      setDetail((prev) =>
        prev
          ? {
              ...prev,
              attachment_count: prev.attachment_count + 1,
              attachments: [...prev.attachments, att],
            }
          : prev,
      );
      await loadVouchers();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "上传附件失败");
    }
  };

  return (
    <AppShell>
      {!activeBook ? (
        <NoBookEmptyState />
      ) : (
        <div className="space-y-4">
          <PageHeader
            title="凭证"
            subtitle={`当前期间 ${activeBook.current_period}`}
            actions={
              <>
                {canPost && period && (
                  <Button
                    variant="outline"
                    disabled={actionBusy}
                    onClick={() => void handleRenumber()}
                  >
                    <ListOrdered className="h-3.5 w-3.5" />
                    断号整理
                  </Button>
                )}
                {canCreate && (
                  <Link
                    href="/vouchers/new"
                    className={buttonVariants({ variant: "primary", size: "md" })}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    录入凭证
                  </Link>
                )}
              </>
            }
          />

          {errorMsg && (
            <Alert tone="danger" icon={<AlertCircle className="h-4 w-4" />}>
              {errorMsg}
            </Alert>
          )}

          {/* 批量失败报告 */}
          {batchReport && batchReport.failed > 0 && (
            <Alert tone="warning" className="block">
              <div className="font-semibold text-amber-900">
                批量操作逐条明细（成功 {batchReport.succeeded} / 失败 {batchReport.failed}）
              </div>
              <ul className="mt-2 space-y-1 text-amber-800">
                {batchReport.results
                  .filter((r) => !r.success)
                  .map((r) => (
                    <li key={r.item_id} className="font-mono">
                      • {r.item_id.slice(0, 8)}…：{r.message} ({r.error_code})
                    </li>
                  ))}
              </ul>
            </Alert>
          )}

          {/* 单行紧凑筛选视图栏 */}
          <FilterBar
            right={
              <>
                <NativeSelect
                  value={period}
                  onChange={(e) => setPeriod(e.target.value)}
                  className="num"
                >
                  <option value="">全部期间</option>
                  {periods.map((p) => (
                    <option key={p.id} value={p.period}>
                      {p.period} ({p.status === "OPEN" ? "未结账" : "已结账"})
                    </option>
                  ))}
                </NativeSelect>
                <SearchInput
                  value={keyword}
                  onChange={setKeyword}
                  placeholder="搜索摘要或科目…"
                />
              </>
            }
          >
            {[...BUILTIN_VIEWS, ...customViews].map((v) => (
              <button
                key={v.id}
                type="button"
                onClick={() => applyView(v)}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  activeViewId === v.id
                    ? "bg-[#f3f5fa] text-[#1e2433] shadow-xs ring-1 ring-[#dfe4ee]"
                    : "text-[#8a92a6] hover:bg-[#f6f7fb] hover:text-[#1e2433]"
                }`}
              >
                {v.label}
              </button>
            ))}
            <button
              type="button"
              onClick={saveCurrentView}
              className="ml-1 inline-flex items-center gap-1 rounded-md border border-dashed border-[#d6dce8] px-2.5 py-1 text-[11px] text-[#8a92a6] transition hover:border-[#168a5a] hover:text-[#16794d]"
            >
              <BookmarkPlus className="h-3 w-3" />
              保存视图
            </button>
          </FilterBar>

          {/* 批量操作条 */}
          {selectedIds.size > 0 && (
            <div className="animate-slide-up sticky top-14 z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#cce6d8] bg-[#f3f9f6]/95 px-4 py-2 text-xs shadow-sm backdrop-blur-xs lg:top-2">
              <span className="font-medium text-[#16794d]">
                已选择 <span className="num font-semibold">{selectedIds.size}</span> 张凭证
              </span>
              <div className="flex items-center gap-2">
                {canApprove && (
                  <Button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => void handleBatchAction("approve")}
                    className="border-amber-600 bg-amber-600 text-white hover:bg-amber-700"
                  >
                    <FileCheck2 className="h-3.5 w-3.5" />
                    批量审核
                  </Button>
                )}
                {canPost && (
                  <Button
                    variant="primary"
                    disabled={actionBusy}
                    onClick={() => void handleBatchAction("post")}
                  >
                    <Send className="h-3.5 w-3.5" />
                    批量过账
                  </Button>
                )}
                <Button
                  variant="outline"
                  disabled={actionBusy}
                  onClick={() => void handleBatchPrintPdf()}
                >
                  <Printer className="h-3.5 w-3.5" />
                  批量套打 PDF
                </Button>
              </div>
            </div>
          )}

          {/* 极简无框凭证表格 */}
          {loading ? (
            <TableSkeleton rows={6} cols={8} />
          ) : items.length === 0 ? (
            <EmptyState
              icon={<FileText className="h-6 w-6 text-[#8a92a6]" />}
              title="暂无凭证"
              action={
                canCreate ? (
                  <Link
                    href="/vouchers/new"
                    className={buttonVariants({ variant: "primary", size: "md" })}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    录入凭证
                  </Link>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
              <table className="fin-table min-w-[780px]">
                <thead>
                  <tr className="text-[#525b73]">
                    <th className="w-10 px-3 py-2.5 text-center">
                      <input
                        type="checkbox"
                        checked={allSelected}
                        onChange={toggleAll}
                        aria-label="全选凭证"
                      />
                    </th>
                    <th className="px-3 py-2.5 text-left font-medium">凭证号</th>
                    <th className="px-3 py-2.5 text-left font-medium">日期</th>
                    <th className="px-3 py-2.5 text-left font-medium">摘要</th>
                    <th className="px-3 py-2.5 text-right font-medium">借方合计</th>
                    <th className="px-3 py-2.5 text-right font-medium">贷方合计</th>
                    <th className="px-3 py-2.5 text-center font-medium">来源</th>
                    <th className="px-3 py-2.5 text-center font-medium">状态</th>
                    <th className="px-3 py-2.5 text-center font-medium">附件</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((v: VoucherSummaryItem) => {
                      const badge = STATUS_BADGES[v.status] ?? {
                        label: v.status,
                        cls: "bg-slate-100 text-slate-600",
                      };
                      return (
                        <tr
                          key={v.id}
                          className="cursor-pointer transition hover:bg-slate-50"
                          onClick={() => void openDetail(v.id)}
                        >
                          <td
                            className="px-3 py-2.5 text-center"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <input
                              type="checkbox"
                              checked={selectedIds.has(v.id)}
                              onChange={() => toggleRow(v.id)}
                              aria-label={`选择凭证 ${v.voucher_no_display}`}
                            />
                          </td>
                          <td className="num px-3 py-2.5 font-mono font-medium text-[#3c436b]">
                            {v.voucher_no_display}
                          </td>
                          <td className="num px-3 py-2.5 font-mono text-slate-600">
                            {v.voucher_date}
                          </td>
                          <td className="max-w-xs truncate px-3 py-2.5 text-slate-900">
                            {v.summary}
                            {v.is_reversed && (
                              <span className="ml-1.5 rounded bg-rose-50 px-1.5 py-0.5 text-[10px] font-medium text-rose-600">
                                已冲销
                              </span>
                            )}
                          </td>
                          <td className="num px-3 py-2.5 text-right font-mono text-slate-900">
                            {formatMoneyStr(v.total_debit)}
                          </td>
                          <td className="num px-3 py-2.5 text-right font-mono text-slate-900">
                            {formatMoneyStr(v.total_credit)}
                          </td>
                          <td className="px-3 py-2.5 text-center">
                            <span
                              className={`rounded px-1.5 py-0.5 text-[10px] ${
                                v.source_type === "REVERSAL"
                                  ? "bg-rose-50 text-rose-700"
                                  : v.source_type === "CLOSING"
                                    ? "bg-sky-50 text-sky-700"
                                    : "bg-slate-100 text-slate-600"
                              }`}
                            >
                              {SOURCE_LABELS[v.source_type] ?? v.source_type}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 text-center">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${badge.cls}`}
                            >
                              {badge.label}
                            </span>
                          </td>
                          <td className="num px-3 py-2.5 text-center text-slate-500">
                            {v.attachment_count > 0 ? v.attachment_count : "-"}
                          </td>
                        </tr>
                      );
                    })}
                </tbody>
                {pageData && items.length > 0 && (
                  <tfoot>
                    <tr className="border-t border-[#dfe4ee] bg-[#f8f9fc] text-xs font-semibold text-[#1e2433]">
                      <td colSpan={4} className="px-3 py-2.5">
                        筛选合计（共 <span className="num">{pageData.total}</span> 张）
                      </td>
                      <td className="num px-3 py-2.5 text-right font-mono">
                        {formatMoneyStr(pageData.sum_debit)}
                      </td>
                      <td className="num px-3 py-2.5 text-right font-mono">
                        {formatMoneyStr(pageData.sum_credit)}
                      </td>
                      <td colSpan={3} />
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
          )}
        </div>
      )}

      {/* 右侧凭证详情穿透抽屉 */}
      <Drawer
        open={drawerOpen}
        onClose={() => {
          setDrawerOpen(false);
          setPrintHtml(null);
        }}
        title={detail ? `凭证详情：${detail.period} ${detail.voucher_no_display}` : "凭证详情"}
        subtitle={
          detail
            ? `日期 ${detail.voucher_date} · 制单 ${detail.created_by_name ?? "-"} · 审核 ${detail.approved_by_name ?? "-"} · 记账 ${detail.posted_by_name ?? "-"}`
            : undefined
        }
        widthClass="max-w-3xl"
        footer={
          detail && (
            <div className="flex w-full flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handlePrintPreview(detail.id)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                >
                  <Printer className="h-3.5 w-3.5" />
                  预览套打
                </button>
                <button
                  type="button"
                  onClick={() => void handleDownloadPdf(detail.id, detail.voucher_no_display)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  下载 PDF
                </button>
              </div>
              <div className="flex items-center gap-2">
                {detail.status === "DRAFT" && canCreate && (
                  <>
                    <Link
                      href={`/vouchers/${detail.id}/edit`}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                    >
                      <Edit3 className="h-3.5 w-3.5" />
                      编辑草稿
                    </Link>
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => void handleSingleAction("delete", detail)}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-xs text-rose-600 hover:bg-rose-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      删除草稿
                    </button>
                  </>
                )}
                {detail.status === "DRAFT" && canApprove && (
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => void handleSingleAction("approve", detail)}
                    className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
                  >
                    <FileCheck2 className="h-3.5 w-3.5" />
                    审核
                  </button>
                )}
                {detail.status === "APPROVED" && canApprove && (
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => void handleSingleAction("unapprove", detail)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                  >
                    <Undo2 className="h-3.5 w-3.5" />
                    反审核
                  </button>
                )}
                {detail.status === "APPROVED" && canPost && (
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => void handleSingleAction("post", detail)}
                    className="inline-flex items-center gap-1 rounded-lg bg-[#168a5a] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#12744b]"
                  >
                    <Send className="h-3.5 w-3.5" />
                    过账
                  </button>
                )}
                {detail.status === "POSTED" && !detail.is_reversed && canPost && (
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => setReverseModalOpen(true)}
                    className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-rose-700"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    红字冲销
                  </button>
                )}
              </div>
            </div>
          )
        }
      >
        {detailLoading || !detail ? (
          <div className="py-12 text-center text-xs text-slate-400">正在加载凭证详情…</div>
        ) : printHtml ? (
          <div className="space-y-3">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-slate-800">记账凭证套打预览</span>
              <button
                type="button"
                onClick={() => setPrintHtml(null)}
                className="text-[#3c436b] hover:underline"
              >
                返回分录明细
              </button>
            </div>
            <iframe
              title="凭证套打预览"
              srcDoc={printHtml}
              className="h-[520px] w-full rounded-lg border border-slate-200 bg-white"
            />
          </div>
        ) : (
          <div className="space-y-5 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`rounded-full px-2.5 py-0.5 font-medium ${
                  STATUS_BADGES[detail.status]?.cls ?? "bg-slate-100 text-slate-600"
                }`}
              >
                {STATUS_BADGES[detail.status]?.label ?? detail.status}
              </span>
              <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-600">
                来源：{SOURCE_LABELS[detail.source_type] ?? detail.source_type}
              </span>
              {detail.is_reversed && (
                <span className="rounded bg-rose-50 px-2 py-0.5 font-medium text-rose-700">
                  已红字冲销（不可再次冲销）
                </span>
              )}
              {detail.status === "POSTED" && (
                <span className="text-[11px] text-slate-400">
                  已过账凭证不可直接修改或删除
                </span>
              )}
            </div>

            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full border-collapse">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                    <th className="px-3 py-2 text-left font-medium">摘要</th>
                    <th className="px-3 py-2 text-left font-medium">会计科目</th>
                    <th className="px-3 py-2 text-right font-medium">借方</th>
                    <th className="px-3 py-2 text-right font-medium">贷方</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {detail.lines.map((l) => (
                    <tr key={l.id}>
                      <td className="px-3 py-2 text-slate-800">{l.summary}</td>
                      <td className="px-3 py-2">
                        <div className="font-medium text-slate-900">
                          <span className="num mr-1.5 font-mono text-slate-500">
                            {l.account_code}
                          </span>
                          {l.account_name}
                        </div>
                        {l.aux_display.length > 0 && (
                          <div className="mt-0.5 flex flex-wrap gap-1">
                            {l.aux_display.map((d) => (
                              <span
                                key={`${d.aux_type}-${d.id}`}
                                className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600"
                              >
                                {d.name || d.code}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="num px-3 py-2 text-right font-mono text-slate-900">
                        {formatMoneyStr(l.debit_amount, true)}
                      </td>
                      <td className="num px-3 py-2 text-right font-mono text-slate-900">
                        {formatMoneyStr(l.credit_amount, true)}
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="border-t border-slate-200 bg-slate-50 font-semibold">
                    <td colSpan={2} className="px-3 py-2">
                      合计：{detail.total_debit_upper}
                    </td>
                    <td className="num px-3 py-2 text-right font-mono">
                      {formatMoneyStr(detail.total_debit)}
                    </td>
                    <td className="num px-3 py-2 text-right font-mono">
                      {formatMoneyStr(detail.total_credit)}
                    </td>
                  </tr>
                </tfoot>
              </table>
            </div>

            {/* 附件列表 */}
            <div className="rounded-lg border border-slate-200 p-3.5">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 font-semibold text-slate-800">
                  <Paperclip className="h-3.5 w-3.5 text-teal-600" />
                  原始单据附件（{detail.attachments.length}）
                </span>
                {detail.status === "DRAFT" && canCreate && (
                  <label className="inline-flex cursor-pointer items-center gap-1 rounded border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] text-slate-700 hover:bg-slate-100">
                    <Upload className="h-3 w-3" />
                    上传
                    <input
                      type="file"
                      className="hidden"
                      onChange={(e) => {
                        void handleUploadAttachment(e.target.files?.[0]);
                        e.target.value = "";
                      }}
                    />
                  </label>
                )}
              </div>
              {detail.attachments.length === 0 ? (
                <div className="mt-2 text-slate-400">暂无电子附件</div>
              ) : (
                <div className="mt-2 space-y-1.5">
                  {detail.attachments.map((att) => (
                    <div key={att.id} className="flex items-center justify-between text-[11px]">
                      <span className="truncate text-slate-700">
                        {att.file_name} ({formatFileSize(att.file_size)})
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          if (!activeBook) return;
                          void apiFetchBlob(
                            `/books/${activeBook.id}/vouchers/${detail.id}/attachments/${att.id}/download`,
                          ).then(({ blob }) => {
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement("a");
                            a.href = url;
                            a.download = att.file_name;
                            a.click();
                            URL.revokeObjectURL(url);
                          });
                        }}
                        className="text-[#3c436b] hover:underline"
                      >
                        下载
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </Drawer>

      {/* 红字冲销弹窗 */}
      <Dialog
        open={Boolean(reverseModalOpen && detail)}
        onOpenChange={(open) => {
          if (!open) setReverseModalOpen(false);
        }}
      >
        <DialogContent className="p-5">
          <DialogHeader className="p-0">
            <div>
              <DialogTitle className="text-sm font-semibold text-slate-900">
                确认红字冲销 {detail?.voucher_no_display}
              </DialogTitle>
              <DialogDescription className="mt-1 text-xs text-slate-500">
                系统将自动生成一张相反借贷方向的冲销凭证并立即过账，原凭证将标记为「已冲销」且保留完整审计留痕。
              </DialogDescription>
            </div>
          </DialogHeader>
          <Input
            value={reverseReason}
            onChange={(e) => setReverseReason(e.target.value)}
            placeholder="冲销原因（选填，例如：金额录入错误）"
            className="mt-3 text-xs focus:border-rose-500 focus:ring-rose-500/15"
          />
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="outline" onClick={() => setReverseModalOpen(false)}>
              取消
            </Button>
            <Button
              variant="destructive"
              disabled={actionBusy}
              onClick={() => void handleReverse()}
            >
              确认红字冲销
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </AppShell>
  );
}
