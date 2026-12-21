"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  Wand2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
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
import { formatFileSize, formatMoneyStr } from "@/lib/money";

const TYPE_LABELS: Record<string, string> = {
  DIGITAL_SPECIAL: "数电专票",
  DIGITAL_NORMAL: "数电普票",
  VAT_SPECIAL: "增值税专票",
  VAT_NORMAL: "增值税普票",
};

const TITLE_BADGES: Record<string, { label: string; cls: string }> = {
  PASS: { label: "抬头一致", cls: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-600/20" },
  WARN: { label: "待复核", cls: "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20" },
  MISMATCH: { label: "抬头不符", cls: "bg-rose-50 text-rose-700 ring-1 ring-rose-600/20" },
};

const STATUS_BADGES: Record<string, { label: string; cls: string }> = {
  PENDING: { label: "待生凭证", cls: "bg-slate-100 text-slate-700" },
  VOUCHERED: { label: "已生凭证", cls: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-600/20" },
  VOIDED: { label: "已作废", cls: "bg-rose-50 text-rose-600" },
};

export default function InvoicesPage() {
  const { activeBook, role } = useAuth();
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
  const [toast, setToast] = useState<string | null>(null);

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
    setToast(null);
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
    setToast(null);
    try {
      const fd = new FormData();
      fd.append("direction", uploadDirection);
      Array.from(fileList).forEach((f) => fd.append("files", f));
      const report = await apiUploadFile<InvoiceBatchUploadResponse>(
        `/books/${bookId}/invoices/upload`,
        fd,
      );
      setUploadReport(report);
      setToast(`批量解析完成：成功 ${report.succeeded} 张，拦截/失败 ${report.failed} 张`);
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
      setToast("发票入账科目与备注已更新");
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

  const handleDeleteInvoice = async (inv: InvoiceSummaryItem) => {
    if (!bookId) return;
    if (!window.confirm(`确认删除发票 ${inv.invoice_no}？`)) return;
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/invoices/${inv.id}`, { method: "DELETE" });
      setDetailOpen(false);
      setDetail(null);
      setToast(`发票 ${inv.invoice_no} 已删除`);
      await loadList();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "删除发票失败");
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
      setToast(`批量生凭证完成：成功 ${res.succeeded}，失败 ${res.failed}`);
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
      setToast(`手工发票 ${manualForm.invoice_no} 已登记`);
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
      <div className="space-y-4">
        {/* 页头 */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
              <FileSpreadsheet className="h-5 w-5 text-emerald-600" />
              数电票解析中心
            </h1>
            <p className="mt-0.5 text-xs text-slate-500">
              支持 XML / PDF / OFD 批量解析、SHA-256 与发票号双重防重、抬头税号核验与一键批量生凭证
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {adapters && (
              <div className="hidden items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] text-slate-600 lg:flex">
                <Sparkles className="h-3.5 w-3.5 text-teal-600" />
                <span>推荐引擎：{adapters.ai_recommender.name}</span>
                <span className="text-slate-300">|</span>
                <span>
                  OCR：{adapters.ocr.configured ? adapters.ocr.name : "未接入（支持电子原件）"}
                </span>
              </div>
            )}
            {canEdit && (
              <button
                type="button"
                onClick={() => setManualOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Plus className="h-3.5 w-3.5" />
                手工录票
              </button>
            )}
            <button
              type="button"
              onClick={() => void loadList()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              刷新
            </button>
          </div>
        </div>

        {/* 提示与报错 */}
        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}
        {toast && (
          <div className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
            <span>{toast}</span>
            <button type="button" onClick={() => setToast(null)} className="text-emerald-600">
              关闭
            </button>
          </div>
        )}

        {/* 上传解析区域 */}
        {canEdit && (
          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              void handleUploadFiles(e.dataTransfer.files);
            }}
            className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-dashed border-emerald-300 bg-emerald-50/40 px-5 py-4"
          >
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-emerald-100 text-emerald-700">
                <Upload className="h-5 w-5" />
              </div>
              <div>
                <div className="text-xs font-semibold text-slate-900">
                  拖拽或点击批量上传数电票原件（.xml / .ofd / .pdf，单次最多 50 张）
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  自动执行文件指纹与发票号双重防重、抬头/税号一致性核验、原件归档对象存储与智能科目推荐
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <select
                value={uploadDirection}
                onChange={(e) =>
                  setUploadDirection(e.target.value as "AUTO" | "INPUT" | "OUTPUT")
                }
                aria-label="发票方向"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700"
              >
                <option value="AUTO">自动识别进/销项</option>
                <option value="INPUT">强制按进项导入</option>
                <option value="OUTPUT">强制按销项导入</option>
              </select>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".xml,.ofd,.pdf"
                data-testid="invoice-file-input"
                onChange={(e) => void handleUploadFiles(e.target.files)}
                className="hidden"
              />
              <button
                type="button"
                disabled={uploading || !bookId}
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-medium text-white shadow-xs hover:bg-emerald-700 disabled:opacity-60"
              >
                <Upload className="h-3.5 w-3.5" />
                {uploading ? "解析中…" : "选择文件并解析"}
              </button>
            </div>
          </div>
        )}

        {/* 上传解析逐条报告 */}
        {uploadReport && (
          <div className="rounded-xl border border-slate-200 bg-white p-3 text-xs">
            <div className="mb-2 flex items-center justify-between">
              <span className="font-semibold text-slate-800">
                本次上传解析报告（共 {uploadReport.total} 个，成功 {uploadReport.succeeded}，失败{" "}
                {uploadReport.failed}）
              </span>
              <button
                type="button"
                onClick={() => setUploadReport(null)}
                className="text-slate-400 hover:text-slate-700"
              >
                收起
              </button>
            </div>
            <div className="max-h-36 space-y-1 overflow-y-auto">
              {uploadReport.results.map((r, idx) => (
                <div
                  key={`${r.file_name}-${idx}`}
                  className={`flex items-center justify-between gap-3 rounded px-2.5 py-1.5 ${
                    r.success ? "bg-emerald-50/60 text-emerald-800" : "bg-rose-50/70 text-rose-700"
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
          <div className="rounded-xl border border-teal-200 bg-white p-3 text-xs">
            <div className="mb-2 flex items-center justify-between">
              <span className="font-semibold text-teal-900">
                批量生凭证报告（{batchReport.action}）：共 {batchReport.total} 张，成功{" "}
                {batchReport.succeeded}，失败 {batchReport.failed}
              </span>
              <button
                type="button"
                onClick={() => setBatchReport(null)}
                className="text-slate-400 hover:text-slate-700"
              >
                收起
              </button>
            </div>
            <div className="max-h-36 space-y-1 overflow-y-auto">
              {batchReport.results.map((r) => (
                <div
                  key={r.item_id}
                  className={`flex items-center justify-between gap-2 rounded px-2.5 py-1 ${
                    r.success ? "bg-emerald-50/60 text-emerald-800" : "bg-rose-50 text-rose-700"
                  }`}
                >
                  <span>{r.success ? `✓ 已生成凭证 ${r.label}` : `✗ 失败（${r.error_code}）`}</span>
                  <span className="text-[11px]">{r.message ?? ""}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 筛选条与统计 */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              value={directionFilter}
              onChange={(e) => setDirectionFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
            >
              <option value="">全部方向</option>
              <option value="INPUT">进项发票</option>
              <option value="OUTPUT">销项发票</option>
            </select>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
            >
              <option value="">全部状态</option>
              <option value="PENDING">待生凭证</option>
              <option value="VOUCHERED">已生凭证</option>
              <option value="VOIDED">已作废</option>
            </select>
            <select
              value={titleFilter}
              onChange={(e) => setTitleFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
            >
              <option value="">全部抬头核验</option>
              <option value="PASS">抬头一致</option>
              <option value="WARN">待复核</option>
              <option value="MISMATCH">抬头不符</option>
            </select>
            <input
              type="month"
              value={periodFilter}
              onChange={(e) => setPeriodFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
            />
            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                placeholder="搜发票号/购销方/税号"
                className="w-48 rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-2.5 focus:border-teal-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          {canVoucher && selectedIds.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="text-slate-500">已选 {selectedIds.length} 张</span>
              <select
                value={settlementMode}
                onChange={(e) => setSettlementMode(e.target.value as "ACCRUAL" | "BANK")}
                className="rounded border border-slate-200 px-2 py-1"
              >
                <option value="ACCRUAL">挂往来（应收/应付）</option>
                <option value="BANK">银存现结（1002）</option>
              </select>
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
                disabled={generating}
                onClick={() => void handleBatchGenerate()}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
              >
                <Wand2 className="h-3.5 w-3.5" />
                {generating ? "生成中…" : "一键批量生凭证"}
              </button>
            </div>
          )}
        </div>

        {/* 高密度台账表 */}
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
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
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading && !data ? (
                  <tr>
                    <td colSpan={10} className="py-12 text-center text-slate-400">
                      正在加载数电票台账…
                    </td>
                  </tr>
                ) : (data?.items ?? []).length === 0 ? (
                  <tr>
                    <td colSpan={10} className="py-12 text-center text-slate-400">
                      暂无发票记录，请上传 XML / PDF / OFD 原件或手工登记
                    </td>
                  </tr>
                ) : (
                  (data?.items ?? []).map((inv) => {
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
                                className="num font-mono text-[11px] font-medium text-teal-700 underline decoration-teal-300 hover:text-teal-900"
                              >
                                {inv.voucher_no_display}
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
              {data && data.total > 0 && (
                <tfoot>
                  <tr className="border-t border-slate-200 bg-slate-50 font-semibold text-slate-800">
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
                    <td colSpan={3} />
                  </tr>
                </tfoot>
              )}
            </table>
          </div>
        </div>
      </div>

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
                  <button
                    type="button"
                    onClick={() => void handleDeleteInvoice(detail)}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs text-rose-700 hover:bg-rose-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    删除
                  </button>
                )}
              </div>
              <div className="flex items-center gap-2">
                {detail.voucher_id && (
                  <button
                    type="button"
                    onClick={() => setVoucherDrawerId(detail.voucher_id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-teal-200 bg-teal-50 px-3 py-1.5 text-xs font-medium text-teal-800 hover:bg-teal-100"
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
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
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
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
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
                  ¥{formatMoneyStr(detail.amount_excl_tax)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-slate-400">税额</div>
                <div className="num font-mono text-sm font-semibold">
                  ¥{formatMoneyStr(detail.tax_amount)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-slate-400">价税合计</div>
                <div className="num font-mono text-sm font-semibold text-emerald-700">
                  ¥{formatMoneyStr(detail.total_amount)}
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

            <div className="overflow-hidden rounded-lg border border-slate-200">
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
            <label className="space-y-1">
              <span className="text-slate-600">开票日期</span>
              <input
                type="date"
                value={manualForm.issue_date}
                onChange={(e) => setManualForm((p) => ({ ...p, issue_date: e.target.value }))}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
              />
            </label>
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
    </AppShell>
  );
}
