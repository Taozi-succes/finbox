"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Eye,
  FileSpreadsheet,
  Plus,
  RefreshCw,
  Trash2,
  Upload,
  Wand2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Drawer } from "@/components/Drawer";
import { useToast } from "@/components/ToastProvider";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FilterBar, SearchInput } from "@/components/ui/filter-bar";
import { Input } from "@/components/ui/input";
import { DatePicker } from "@/components/ui/date-picker";
import { PeriodInput } from "@/components/ui/period-input";
import { RowActionMenu } from "@/components/ui/row-action-menu";
import { NativeSelect } from "@/components/ui/select";
import {
  ApiError,
  apiFetchBlob,
  apiRequest,
  apiUploadFile,
  createIdempotencyKey,
  type AccountItem,
  type AdapterStatusInfo,
  type BatchActionResult,
  type InvoiceBatchUploadResponse,
  type InvoiceDetail,
  type InvoiceListPage,
  type InvoiceSummaryItem,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { EmptyState, NoBookEmptyState, PageHeader, TableSkeleton } from "@/components/UiPrimitives";
import { formatFileSize, formatMoneyStr, formatRmb } from "@/lib/money";

const TYPE_LABELS: Record<string, string> = {
  DIGITAL_SPECIAL: "数电专票",
  DIGITAL_NORMAL: "数电普票",
  VAT_SPECIAL: "增值税专票",
  VAT_NORMAL: "增值税普票",
};

const TITLE_BADGES: Record<string, { label: string; cls: string }> = {
  PASS: { label: "抬头一致", cls: "bg-[#edf7f1] text-[#16794d] ring-1 ring-[#168a5a]/20" },
  WARN: { label: "待复核", cls: "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20" },
  MISMATCH: { label: "抬头不符", cls: "bg-rose-50 text-rose-700 ring-1 ring-rose-600/20" },
};

const STATUS_BADGES: Record<string, { label: string; cls: string }> = {
  PENDING: { label: "待生凭证", cls: "bg-[#f3f5fa] text-[#525b73]" },
  VOUCHERED: { label: "已生凭证", cls: "bg-[#edf7f1] text-[#16794d] ring-1 ring-[#168a5a]/20" },
  VOIDED: { label: "已作废", cls: "bg-rose-50 text-rose-600" },
};

export default function InvoicesPage() {
  const { activeBook, role } = useAuth();
  const toastApi = useToast();
  const bookId = activeBook?.id ?? null;
  const canEdit = Boolean(role && role !== "VIEWER");
  const canVoucher =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT" || role === "ACCOUNTANT";
  const canAutoPost =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";

  const fileInputRef = useRef<HTMLInputElement>(null);

  const [data, setData] = useState<InvoiceListPage | null>(null);
  const [adapters, setAdapters] = useState<AdapterStatusInfo | null>(null);
  const [leafAccounts, setLeafAccounts] = useState<AccountItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<InvoiceSummaryItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  const [directionFilter, setDirectionFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [titleFilter, setTitleFilter] = useState("");
  const [periodFilter, setPeriodFilter] = useState("");
  const [keyword, setKeyword] = useState("");
  const [uploadDirection, setUploadDirection] = useState<"AUTO" | "INPUT" | "OUTPUT">("AUTO");
  const [uploading, setUploading] = useState(false);
  const [uploadReport, setUploadReport] = useState<InvoiceBatchUploadResponse | null>(null);

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [settlementMode, setSettlementMode] = useState<"ACCRUAL" | "BANK">("ACCRUAL");
  const [autoPost, setAutoPost] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [batchReport, setBatchReport] = useState<BatchActionResult | null>(null);

  const [detailOpen, setDetailOpen] = useState(false);
  const [detail, setDetail] = useState<InvoiceDetail | null>(null);
  const [editAccountCode, setEditAccountCode] = useState("");
  const [editRemark, setEditRemark] = useState("");
  const [savingDetail, setSavingDetail] = useState(false);

  const [manualOpen, setManualOpen] = useState(false);
  const [manualForm, setManualForm] = useState({
    direction: "INPUT" as "INPUT" | "OUTPUT",
    invoice_type: "DIGITAL_SPECIAL" as
      | "VAT_SPECIAL"
      | "VAT_NORMAL"
      | "DIGITAL_SPECIAL"
      | "DIGITAL_NORMAL",
    invoice_no: "",
    issue_date: "",
    buyer_name: "",
    buyer_tax_no: "",
    seller_name: "",
    seller_tax_no: "",
    amount_excl_tax: "",
    tax_amount: "0.00",
    remark: "",
    suggested_account_code: "",
  });

  const [voucherDrawerId, setVoucherDrawerId] = useState<string | null>(null);

  // 切换账套时彻底重置页面状态
  useEffect(() => {
    setData(null);
    setAdapters(null);
    setLeafAccounts([]);
    setSelectedIds([]);
    setUploadReport(null);
    setBatchReport(null);
    setDetail(null);
    setDetailOpen(false);
    setVoucherDrawerId(null);
    setError(null);
    setDeleteTarget(null);
    setPeriodFilter("");
    if (activeBook) {
      setManualForm((prev) => ({
        ...prev,
        issue_date: `${activeBook.current_period}-15`,
        buyer_name: activeBook.name,
        buyer_tax_no: activeBook.credit_code,
      }));
    }
  }, [bookId]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadList = useCallback(async () => {
    if (!bookId) return;
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (directionFilter) qs.set("direction", directionFilter);
      if (statusFilter) qs.set("status", statusFilter);
      if (titleFilter) qs.set("title_check_status", titleFilter);
      if (periodFilter) qs.set("period", periodFilter);
      if (keyword.trim()) qs.set("keyword", keyword.trim());
      qs.set("limit", "100");
      const res = await apiRequest<InvoiceListPage>(`/books/${bookId}/invoices?${qs.toString()}`);
      setData(res);
      setSelectedIds((prev) =>
        prev.filter((id) => res.items.some((it) => it.id === id && it.status === "PENDING")),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载数电票台账失败");
    } finally {
      setLoading(false);
    }
  }, [bookId, directionFilter, statusFilter, titleFilter, periodFilter, keyword]);

  useEffect(() => {
    if (!bookId) return;
    void loadList();
  }, [bookId, loadList]);

  useEffect(() => {
    if (!bookId) return;
    let cancelled = false;
    Promise.all([
      apiRequest<AdapterStatusInfo>(`/books/${bookId}/invoices/adapters`),
      apiRequest<AccountItem[]>(`/books/${bookId}/accounts`),
    ])
      .then(([ad, accts]) => {
        if (!cancelled) {
          setAdapters(ad);
          setLeafAccounts(accts.filter((a) => a.is_leaf && a.is_active));
        }
      })
      .catch(() => {
        // 忽略非阻塞辅助元数据加载错误
      });
    return () => {
      cancelled = true;
    };
  }, [bookId]);

  const handleUploadFiles = async (fileList: FileList | null) => {
    if (!bookId || !fileList || fileList.length === 0) return;
    setUploading(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("direction", uploadDirection);
      Array.from(fileList).forEach((f) => fd.append("files", f));
      const report = await apiUploadFile<InvoiceBatchUploadResponse>(
        `/books/${bookId}/invoices/upload`,
        fd,
      );
      setUploadReport(report);
      toastApi.success(`批量解析完成：成功 ${report.succeeded} 张，拦截/失败 ${report.failed} 张`);
      await loadList();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "上传解析数电票失败");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleOpenDetail = async (row: InvoiceSummaryItem) => {
    if (!bookId) return;
    setDetailOpen(true);
    setError(null);
    try {
      const d = await apiRequest<InvoiceDetail>(`/books/${bookId}/invoices/${row.id}`);
      setDetail(d);
      setEditAccountCode(d.suggested_account_code ?? "");
      setEditRemark(d.remark ?? "");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载发票详情失败");
    }
  };

  const handleSaveDetail = async () => {
    if (!bookId || !detail) return;
    setSavingDetail(true);
    setError(null);
    try {
      const updated = await apiRequest<InvoiceDetail>(`/books/${bookId}/invoices/${detail.id}`, {
        method: "PUT",
        body: {
          suggested_account_code: editAccountCode.trim(),
          remark: editRemark,
        },
      });
      setDetail(updated);
      toastApi.success("发票入账科目与备注已更新");
      await loadList();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "更新发票失败");
    } finally {
      setSavingDetail(false);
    }
  };

  const handleDownloadOriginal = async (inv: InvoiceSummaryItem) => {
    if (!bookId) return;
    try {
      const { blob } = await apiFetchBlob(`/books/${bookId}/invoices/${inv.id}/original`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = inv.file_name || `${inv.invoice_no}.${inv.file_format.toLowerCase()}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "下载原件失败");
    }
  };

  const handleConfirmDeleteInvoice = async () => {
    if (!bookId || !deleteTarget) return;
    setDeleting(true);
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/invoices/${deleteTarget.id}`, { method: "DELETE" });
      if (detail?.id === deleteTarget.id) {
        setDetailOpen(false);
        setDetail(null);
      }
      toastApi.success(`发票 ${deleteTarget.invoice_no} 已删除`);
      setDeleteTarget(null);
      await loadList();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "删除发票失败");
    } finally {
      setDeleting(false);
    }
  };

  const handleBatchGenerate = async (ids?: string[]) => {
    if (!bookId) return;
    const targets = ids ?? selectedIds;
    if (targets.length === 0) return;
    setGenerating(true);
    setError(null);
    setBatchReport(null);
    try {
      const res = await apiRequest<BatchActionResult>(
        `/books/${bookId}/invoices/batch-generate-vouchers`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: {
            invoice_ids: targets,
            settlement_mode: settlementMode,
            auto_post: canAutoPost && autoPost,
            auto_create_aux: true,
          },
        },
      );
      setBatchReport(res);
      toastApi.success(`批量生凭证完成：成功 ${res.succeeded}，失败 ${res.failed}`);
      await loadList();
      if (detail && targets.includes(detail.id)) {
        const refreshed = await apiRequest<InvoiceDetail>(`/books/${bookId}/invoices/${detail.id}`);
        setDetail(refreshed);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量生成凭证失败");
    } finally {
      setGenerating(false);
    }
  };

  const handleManualSubmit = async () => {
    if (!bookId) return;
    setError(null);
    try {
      await apiRequest<InvoiceDetail>(`/books/${bookId}/invoices/manual`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body: {
          ...manualForm,
          suggested_account_code: manualForm.suggested_account_code || undefined,
        },
      });
      setManualOpen(false);
      toastApi.success(`手工发票 ${manualForm.invoice_no} 已登记`);
      setManualForm((prev) => ({ ...prev, invoice_no: "", amount_excl_tax: "", tax_amount: "0.00" }));
      await loadList();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "手工登记发票失败");
    }
  };

  const pendingItems = (data?.items ?? []).filter((it) => it.status === "PENDING");
  const allPendingSelected =
    pendingItems.length > 0 && pendingItems.every((it) => selectedIds.includes(it.id));

  return (
    <AppShell>
      {!activeBook ? (
        <NoBookEmptyState />
      ) : (
      <div className="space-y-4">
        <PageHeader
          title="数电票"
          actions={
            <>
              {canEdit && (
                <Button variant="outline" onClick={() => setManualOpen(true)}>
                  <Plus className="h-3.5 w-3.5" />
                  手工录票
                </Button>
              )}
              <Button variant="outline" onClick={() => void loadList()}>
                <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                刷新
              </Button>
            </>
          }
        />

        {/* 提示与报错 */}
        {error && <Alert tone="danger">{error}</Alert>}

        {/* 上传解析区域 */}
        {canEdit && (
          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              void handleUploadFiles(e.dataTransfer.files);
            }}
            className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-dashed border-[#c5ddd1] bg-[#f5fbf8] px-5 py-4"
          >
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-[#e6f4ed] text-[#168a5a]">
                <Upload className="h-5 w-5" />
              </div>
              <div className="text-xs font-medium text-[#1e2433]">
                拖拽或点击上传 .xml / .ofd / .pdf（单次最多 50 张）
              </div>
            </div>
            <div className="flex items-center gap-2">
              <NativeSelect
                value={uploadDirection}
                onChange={(e) =>
                  setUploadDirection(e.target.value as "AUTO" | "INPUT" | "OUTPUT")
                }
                aria-label="发票方向"
              >
                <option value="AUTO">自动识别进/销项</option>
                <option value="INPUT">强制按进项导入</option>
                <option value="OUTPUT">强制按销项导入</option>
              </NativeSelect>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".xml,.ofd,.pdf"
                data-testid="invoice-file-input"
                onChange={(e) => void handleUploadFiles(e.target.files)}
                className="hidden"
              />
              <Button
                variant="primary"
                disabled={uploading || !bookId}
                onClick={() => fileInputRef.current?.click()}
              >
                <Upload className="h-3.5 w-3.5" />
                {uploading ? "解析中…" : "选择文件并解析"}
              </Button>
            </div>
          </div>
        )}

        {/* 上传解析逐条报告 */}
        {uploadReport && (
          <div className="rounded-xl border border-[#e3e7f1] bg-white p-3 text-xs">
            <div className="mb-2 flex items-center justify-between">
              <span className="font-semibold text-[#1e2433]">
                本次上传解析报告（共 {uploadReport.total} 个，成功 {uploadReport.succeeded}，失败{" "}
                {uploadReport.failed}）
              </span>
              <button
                type="button"
                onClick={() => setUploadReport(null)}
                className="text-[#8a92a6] hover:text-[#1e2433]"
              >
                收起
              </button>
            </div>
            <div className="max-h-36 space-y-1 overflow-y-auto">
              {uploadReport.results.map((r, idx) => (
                <div
                  key={`${r.file_name}-${idx}`}
                  className={`flex items-center justify-between gap-3 rounded px-2.5 py-1.5 ${
                    r.success ? "bg-[#f3f9f6] text-[#16794d]" : "bg-rose-50/70 text-rose-700"
                  }`}
                >
                  <span className="flex items-center gap-1.5 font-medium">
                    {r.success ? (
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                    ) : (
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    )}
                    {r.file_name}
                    {r.invoice_no ? ` · ${r.invoice_no}` : ""}
                  </span>
                  <span className="truncate text-[11px]">{r.message}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 批量生凭证逐条报告 */}
        {batchReport && (
          <div className="rounded-xl border border-[#d5dced] bg-white p-3 text-xs">
            <div className="mb-2 flex items-center justify-between">
              <span className="font-semibold text-[#3c436b]">
                批量生凭证报告（{batchReport.action}）：共 {batchReport.total} 张，成功{" "}
                {batchReport.succeeded}，失败 {batchReport.failed}
              </span>
              <button
                type="button"
                onClick={() => setBatchReport(null)}
                className="text-[#8a92a6] hover:text-[#1e2433]"
              >
                收起
              </button>
            </div>
            <div className="max-h-36 space-y-1 overflow-y-auto">
              {batchReport.results.map((r) => (
                <div
                  key={r.item_id}
                  className={`flex items-center justify-between gap-2 rounded px-2.5 py-1 ${
                    r.success ? "bg-[#f3f9f6] text-[#16794d]" : "bg-rose-50 text-rose-700"
                  }`}
                >
                  <span>{r.success ? `✓ 已生成凭证 ${r.label}` : `✗ 失败（${r.error_code}）`}</span>
                  <span className="text-[11px]">{r.message ?? ""}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 单行极简筛选条 */}
        <FilterBar
          right={
            canVoucher && selectedIds.length > 0 ? (
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-[#525b73]">已选 {selectedIds.length} 张</span>
                <NativeSelect
                  value={settlementMode}
                  onChange={(e) => setSettlementMode(e.target.value as "ACCRUAL" | "BANK")}
                >
                  <option value="ACCRUAL">挂往来（应收/应付）</option>
                  <option value="BANK">银存现结（1002）</option>
                </NativeSelect>
                {canAutoPost && (
                  <label className="inline-flex items-center gap-1 text-[#525b73]">
                    <input
                      type="checkbox"
                      checked={autoPost}
                      onChange={(e) => setAutoPost(e.target.checked)}
                    />
                    自动过账
                  </label>
                )}
                <Button
                  variant="primary"
                  disabled={generating}
                  onClick={() => void handleBatchGenerate()}
                >
                  <Wand2 className="h-3.5 w-3.5" />
                  {generating ? "生成中…" : "一键批量生凭证"}
                </Button>
              </div>
            ) : undefined
          }
        >
          <NativeSelect
            value={directionFilter}
            onChange={(e) => setDirectionFilter(e.target.value)}
          >
            <option value="">全部方向</option>
            <option value="INPUT">进项发票</option>
            <option value="OUTPUT">销项发票</option>
          </NativeSelect>
          <NativeSelect
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">全部状态</option>
            <option value="PENDING">待生凭证</option>
            <option value="VOUCHERED">已生凭证</option>
            <option value="VOIDED">已作废</option>
          </NativeSelect>
          <NativeSelect
            value={titleFilter}
            onChange={(e) => setTitleFilter(e.target.value)}
          >
            <option value="">全部抬头核验</option>
            <option value="PASS">抬头一致</option>
            <option value="WARN">待复核</option>
            <option value="MISMATCH">抬头不符</option>
          </NativeSelect>
          <PeriodInput
            value={periodFilter}
            onChange={setPeriodFilter}
            allowClear
            showSteppers={false}
            label=""
            placeholder="全部期间"
            ariaLabel="筛选发票期间"
          />
          <SearchInput
            value={keyword}
            onChange={setKeyword}
            placeholder="搜发票号/购销方/税号"
          />
        </FilterBar>

        {/* 极简无框台账表 */}
        {loading && !data ? (
          <TableSkeleton rows={6} cols={9} />
        ) : (data?.items ?? []).length === 0 ? (
          <EmptyState
            icon={<FileSpreadsheet className="h-6 w-6 text-[#8a92a6]" />}
            title="暂无发票记录"
          />
        ) : (
          <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
            <table className="fin-table">
              <thead>
                <tr className="text-[#525b73]">
                  <th className="w-9 px-3 py-2.5 text-center">
                    <input
                      type="checkbox"
                      checked={allPendingSelected}
                      onChange={(e) =>
                        setSelectedIds(
                          e.target.checked ? pendingItems.map((it) => it.id) : [],
                        )
                      }
                      aria-label="全选待生凭证发票"
                    />
                  </th>
                  <th className="px-3 py-2.5 text-left font-medium">方向 / 类型</th>
                  <th className="px-3 py-2.5 text-left font-medium">发票号码 / 开票日</th>
                  <th className="px-3 py-2.5 text-left font-medium">往来对方</th>
                  <th className="px-3 py-2.5 text-right font-medium">不含税金额</th>
                  <th className="px-3 py-2.5 text-right font-medium">税额</th>
                  <th className="px-3 py-2.5 text-right font-medium">价税合计</th>
                  <th className="px-3 py-2.5 text-left font-medium">抬头核验</th>
                  <th className="px-3 py-2.5 text-left font-medium">推荐科目</th>
                  <th className="px-3 py-2.5 text-left font-medium">状态 / 凭证号</th>
                  <th className="w-10 px-2 py-2.5 text-right font-medium" />
                </tr>
              </thead>
              <tbody>
                {(data?.items ?? []).map((inv) => {
                    const tBadge = TITLE_BADGES[inv.title_check_status] ?? {
                      label: inv.title_check_status,
                      cls: "bg-slate-100 text-slate-600",
                    };
                    const sBadge = STATUS_BADGES[inv.status] ?? {
                      label: inv.status,
                      cls: "bg-slate-100 text-slate-600",
                    };
                    const isChecked = selectedIds.includes(inv.id);
                    return (
                      <tr
                        key={inv.id}
                        className="cursor-pointer transition hover:bg-slate-50/90"
                        onClick={() => void handleOpenDetail(inv)}
                      >
                        <td
                          className="px-3 py-2.5 text-center"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {inv.status === "PENDING" && (
                            <input
                              type="checkbox"
                              checked={isChecked}
                              onChange={(e) =>
                                setSelectedIds((prev) =>
                                  e.target.checked
                                    ? [...prev, inv.id]
                                    : prev.filter((id) => id !== inv.id),
                                )
                              }
                            />
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                              inv.direction === "OUTPUT"
                                ? "bg-sky-50 text-sky-700"
                                : "bg-violet-50 text-violet-700"
                            }`}
                          >
                            {inv.direction === "OUTPUT" ? "销项" : "进项"}
                          </span>
                          <span className="ml-1.5 text-slate-600">
                            {TYPE_LABELS[inv.invoice_type] ?? inv.invoice_type}
                          </span>
                          <span className="ml-1 rounded bg-slate-100 px-1 py-0.5 font-mono text-[10px] text-slate-500">
                            {inv.file_format}
                          </span>
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="num font-mono font-medium text-slate-900">
                            {inv.invoice_no}
                            {inv.is_red_letter && (
                              <span className="ml-1 rounded bg-rose-50 px-1 text-[10px] text-rose-600">
                                红字
                              </span>
                            )}
                          </div>
                          <div className="num text-[11px] text-slate-400">{inv.issue_date}</div>
                        </td>
                        <td className="max-w-[200px] truncate px-3 py-2.5 text-slate-700">
                          {inv.direction === "OUTPUT" ? inv.buyer_name : inv.seller_name}
                        </td>
                        <td className="num px-3 py-2.5 text-right font-mono text-slate-700">
                          {formatMoneyStr(inv.amount_excl_tax)}
                        </td>
                        <td className="num px-3 py-2.5 text-right font-mono text-slate-500">
                          {formatMoneyStr(inv.tax_amount)}
                        </td>
                        <td className="num px-3 py-2.5 text-right font-mono font-semibold text-slate-900">
                          {formatMoneyStr(inv.total_amount)}
                        </td>
                        <td className="px-3 py-2.5">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${tBadge.cls}`}
                            title={inv.title_check_message}
                          >
                            {tBadge.label}
                          </span>
                        </td>
                        <td className="num px-3 py-2.5 font-mono text-slate-700">
                          {inv.suggested_account_code || "-"}
                        </td>
                        <td
                          className="px-3 py-2.5"
                          onClick={(e) => {
                            if (inv.voucher_id) e.stopPropagation();
                          }}
                        >
                          <div className="flex items-center gap-1.5">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${sBadge.cls}`}
                            >
                              {sBadge.label}
                            </span>
                            {inv.voucher_id && inv.voucher_no_display && (
                              <button
                                type="button"
                                onClick={() => setVoucherDrawerId(inv.voucher_id)}
                                className="num font-mono text-[11px] font-medium text-[#3c436b] underline decoration-[#c3cbe0] hover:text-[#1e2433]"
                              >
                                {inv.voucher_no_display}
                              </button>
                            )}
                          </div>
                        </td>
                        <td className="px-2 py-2.5 text-right">
                          <RowActionMenu
                            items={[
                              {
                                label: "查看详情",
                                icon: <Eye className="h-3.5 w-3.5 text-[#8a92a6]" />,
                                onSelect: () => void handleOpenDetail(inv),
                              },
                              {
                                label: "下载原件",
                                icon: <Download className="h-3.5 w-3.5 text-[#8a92a6]" />,
                                hidden: !inv.file_name,
                                onSelect: () => void handleDownloadOriginal(inv),
                              },
                              {
                                label: "删除",
                                icon: <Trash2 className="h-3.5 w-3.5" />,
                                danger: true,
                                hidden: !canVoucher || inv.status === "VOUCHERED",
                                onSelect: () => setDeleteTarget(inv),
                              },
                            ]}
                          />
                        </td>
                      </tr>
                    );
                  })}
              </tbody>
              {data && data.total > 0 && (
                <tfoot>
                  <tr className="border-t border-[#dfe4ee] bg-[#f8f9fc] font-semibold text-[#1e2433]">
                    <td colSpan={4} className="px-3 py-2.5">
                      合计（共 <span className="num">{data.total}</span> 张 · 待记账{" "}
                      <span className="num">{data.pending_count}</span> · 已生凭证{" "}
                      <span className="num">{data.vouchered_count}</span> · 抬头不符{" "}
                      <span className="num text-rose-600">{data.mismatch_count}</span>）
                    </td>
                    <td className="num px-3 py-2.5 text-right font-mono">
                      {formatMoneyStr(data.sum_amount_excl_tax)}
                    </td>
                    <td className="num px-3 py-2.5 text-right font-mono">
                      {formatMoneyStr(data.sum_tax_amount)}
                    </td>
                    <td className="num px-3 py-2.5 text-right font-mono">
                      {formatMoneyStr(data.sum_total_amount)}
                    </td>
                    <td colSpan={4} />
                  </tr>
                </tfoot>
              )}
            </table>
          </div>
        )}
      </div>
      )}

      {/* 右侧发票详情抽屉 */}
      <Drawer
        open={detailOpen}
        onClose={() => setDetailOpen(false)}
        title={detail ? `发票详情：${detail.invoice_no}` : "发票详情"}
        subtitle={
          detail
            ? `${TYPE_LABELS[detail.invoice_type] ?? detail.invoice_type} · 开票日 ${detail.issue_date} · 格式 ${detail.file_format}`
            : undefined
        }
        widthClass="max-w-2xl"
        footer={
          detail && (
            <div className="flex w-full flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {detail.file_name && (
                  <button
                    type="button"
                    onClick={() => void handleDownloadOriginal(detail)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                  >
                    <Download className="h-3.5 w-3.5" />
                    下载原件
                  </button>
                )}
                {canVoucher && detail.status !== "VOUCHERED" && (
                  <Button
                    variant="outline"
                    onClick={() => setDeleteTarget(detail)}
                    className="border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    删除
                  </Button>
                )}
              </div>
              <div className="flex items-center gap-2">
                {detail.voucher_id && (
                  <button
                    type="button"
                    onClick={() => setVoucherDrawerId(detail.voucher_id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#d5dced] bg-[#eef0f7] px-3 py-1.5 text-xs font-medium text-[#3c436b] hover:bg-[#e3e7f1]"
                  >
                    查看凭证 {detail.voucher_no_display}
                  </button>
                )}
                {canVoucher && detail.status === "PENDING" && (
                  <>
                    <button
                      type="button"
                      disabled={savingDetail}
                      onClick={() => void handleSaveDetail()}
                      className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      {savingDetail ? "保存中…" : "保存科目"}
                    </button>
                    <button
                      type="button"
                      disabled={generating}
                      onClick={() => void handleBatchGenerate([detail.id])}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#168a5a] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#12744b]"
                    >
                      <Wand2 className="h-3.5 w-3.5" />
                      生成凭证
                    </button>
                  </>
                )}
              </div>
            </div>
          )
        }
      >
        {!detail ? (
          <div className="py-10 text-center text-xs text-slate-400">正在加载发票详情…</div>
        ) : (
          <div className="space-y-4 text-xs">
            <div
              className={`rounded-lg border px-3 py-2 ${
                detail.title_check_status === "PASS"
                  ? "border-[#cce6d8] bg-[#f3f9f6] text-[#16794d]"
                  : detail.title_check_status === "WARN"
                    ? "border-amber-200 bg-amber-50 text-amber-800"
                    : "border-rose-200 bg-rose-50 text-rose-700"
              }`}
            >
              <div className="font-semibold">
                抬头核验：{TITLE_BADGES[detail.title_check_status]?.label}
              </div>
              <div className="mt-0.5 text-[11px]">{detail.title_check_message}</div>
            </div>

            <div className="grid gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-2">
              <div>
                <div className="text-[11px] text-slate-400">购买方</div>
                <div className="mt-0.5 font-medium text-slate-900">{detail.buyer_name || "-"}</div>
                <div className="num font-mono text-[11px] text-slate-500">
                  {detail.buyer_tax_no || "-"}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-slate-400">销售方</div>
                <div className="mt-0.5 font-medium text-slate-900">{detail.seller_name || "-"}</div>
                <div className="num font-mono text-[11px] text-slate-500">
                  {detail.seller_tax_no || "-"}
                </div>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2 rounded-lg bg-slate-50 p-3">
              <div>
                <div className="text-[11px] text-slate-400">不含税金额</div>
                <div className="num font-mono text-sm font-semibold">
                  {formatRmb(detail.amount_excl_tax)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-slate-400">税额</div>
                <div className="num font-mono text-sm font-semibold">
                  {formatRmb(detail.tax_amount)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-slate-400">价税合计</div>
                <div className="num font-mono text-sm font-semibold text-[#16794d]">
                  {formatRmb(detail.total_amount)}
                </div>
              </div>
            </div>

            {detail.status === "PENDING" && canVoucher && (
              <div className="space-y-2 rounded-lg border border-slate-200 p-3">
                <label className="block text-[11px] font-medium text-slate-600">
                  入账对方科目（推荐：{detail.suggested_account_code || "-"} ·{" "}
                  {detail.suggested_account_reason}）
                </label>
                <select
                  value={editAccountCode}
                  onChange={(e) => setEditAccountCode(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                >
                  <option value="">自动使用默认科目</option>
                  {leafAccounts.map((a) => (
                    <option key={a.id} value={a.code}>
                      {a.code} {a.name}
                    </option>
                  ))}
                </select>
                <label className="block text-[11px] font-medium text-slate-600">备注</label>
                <input
                  value={editRemark}
                  onChange={(e) => setEditRemark(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                />
              </div>
            )}

            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                    <th className="px-2.5 py-2 text-left font-medium">货物/应税劳务名称</th>
                    <th className="px-2.5 py-2 text-right font-medium">金额</th>
                    <th className="px-2.5 py-2 text-right font-medium">税额</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {detail.items.length === 0 ? (
                    <tr>
                      <td colSpan={3} className="py-4 text-center text-slate-400">
                        无明细行
                      </td>
                    </tr>
                  ) : (
                    detail.items.map((ln) => (
                      <tr key={ln.id}>
                        <td className="px-2.5 py-2 text-slate-800">{ln.goods_name}</td>
                        <td className="num px-2.5 py-2 text-right font-mono">
                          {formatMoneyStr(ln.amount)}
                        </td>
                        <td className="num px-2.5 py-2 text-right font-mono text-slate-500">
                          {formatMoneyStr(ln.tax_amount)}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            {detail.file_sha256 && (
              <div className="rounded bg-slate-50 p-2.5 text-[11px] text-slate-500">
                <div>
                  原件：{detail.file_name}（{formatFileSize(detail.file_size)}）
                </div>
                <div className="mt-0.5 break-all font-mono">SHA-256：{detail.file_sha256}</div>
              </div>
            )}
          </div>
        )}
      </Drawer>

      {/* 手工登记发票抽屉 */}
      <Drawer
        open={manualOpen}
        onClose={() => setManualOpen(false)}
        title="手工登记发票"
        widthClass="max-w-lg"
        footer={
          <div className="flex w-full justify-end gap-2">
            <button
              type="button"
              onClick={() => setManualOpen(false)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-600"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleManualSubmit()}
              className="rounded-lg bg-[#168a5a] px-4 py-1.5 text-xs font-medium text-white hover:bg-[#12744b]"
            >
              确认登记
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">方向</span>
              <select
                value={manualForm.direction}
                onChange={(e) => {
                  const nextDir = e.target.value as "INPUT" | "OUTPUT";
                  setManualForm((p) => {
                    if (nextDir === p.direction) return p;
                    return {
                      ...p,
                      direction: nextDir,
                      buyer_name: p.seller_name,
                      buyer_tax_no: p.seller_tax_no,
                      seller_name: p.buyer_name,
                      seller_tax_no: p.buyer_tax_no,
                    };
                  });
                }}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
              >
                <option value="INPUT">进项</option>
                <option value="OUTPUT">销项</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">发票类型</span>
              <select
                value={manualForm.invoice_type}
                onChange={(e) =>
                  setManualForm((p) => ({
                    ...p,
                    invoice_type: e.target.value as typeof p.invoice_type,
                  }))
                }
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
              >
                <option value="DIGITAL_SPECIAL">数电专票</option>
                <option value="DIGITAL_NORMAL">数电普票</option>
                <option value="VAT_SPECIAL">增值税专票</option>
                <option value="VAT_NORMAL">增值税普票</option>
              </select>
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">发票号码</span>
              <input
                value={manualForm.invoice_no}
                onChange={(e) => setManualForm((p) => ({ ...p, invoice_no: e.target.value }))}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <div className="space-y-1">
              <span className="block text-slate-600">开票日期</span>
              <DatePicker
                value={manualForm.issue_date}
                onChange={(next) => setManualForm((p) => ({ ...p, issue_date: next }))}
                ariaLabel="开票日期"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">购买方名称</span>
              <input
                value={manualForm.buyer_name}
                onChange={(e) => setManualForm((p) => ({ ...p, buyer_name: e.target.value }))}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">购买方税号</span>
              <input
                value={manualForm.buyer_tax_no}
                onChange={(e) => setManualForm((p) => ({ ...p, buyer_tax_no: e.target.value }))}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">销售方名称</span>
              <input
                value={manualForm.seller_name}
                onChange={(e) => setManualForm((p) => ({ ...p, seller_name: e.target.value }))}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">销售方税号</span>
              <input
                value={manualForm.seller_tax_no}
                onChange={(e) => setManualForm((p) => ({ ...p, seller_tax_no: e.target.value }))}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">不含税金额</span>
              <input
                value={manualForm.amount_excl_tax}
                onChange={(e) => setManualForm((p) => ({ ...p, amount_excl_tax: e.target.value }))}
                placeholder="例如 1000.00"
                className="num w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">税额</span>
              <input
                value={manualForm.tax_amount}
                onChange={(e) => setManualForm((p) => ({ ...p, tax_amount: e.target.value }))}
                placeholder="例如 60.00"
                className="num w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-slate-600">入账科目（可选）</span>
            <select
              value={manualForm.suggested_account_code}
              onChange={(e) =>
                setManualForm((p) => ({ ...p, suggested_account_code: e.target.value }))
              }
              className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            >
              <option value="">自动智能推荐</option>
              {leafAccounts.map((a) => (
                <option key={a.id} value={a.code}>
                  {a.code} {a.name}
                </option>
              ))}
            </select>
          </label>
        </div>
      </Drawer>

      <VoucherDetailDrawer
        open={Boolean(voucherDrawerId)}
        voucherId={voucherDrawerId}
        onClose={() => setVoucherDrawerId(null)}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onCancel={() => setDeleteTarget(null)}
        title="删除发票"
        description={deleteTarget ? `确认删除发票 ${deleteTarget.invoice_no}？` : ""}
        confirmLabel="确认删除"
        tone="danger"
        busy={deleting}
        onConfirm={() => void handleConfirmDeleteInvoice()}
      />
    </AppShell>
  );
}
