"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeftRight,
  CheckCircle2,
  Download,
  Landmark,
  Link2,
  Plus,
  RefreshCw,
  Scale,
  Settings2,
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
  type BankAccountItem,
  type BankImportResponse,
  type BankReconciliationResponse,
  type BankRuleItem,
  type BankStepSummaryResponse,
  type BankTxnItem,
  type BankTxnListPage,
  type BatchActionResult,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMoneyStr } from "@/lib/money";

const STATUS_BADGES: Record<string, { label: string; cls: string }> = {
  IMPORTED: { label: "1·已导入", cls: "bg-slate-100 text-slate-700" },
  CLASSIFIED: { label: "2·已归类", cls: "bg-sky-50 text-sky-700 ring-1 ring-sky-600/20" },
  MATCHED: { label: "3·已匹配", cls: "bg-teal-50 text-teal-700 ring-1 ring-teal-600/20" },
  INTERNAL_TRANSFER: {
    label: "4·内部互转",
    cls: "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20",
  },
  VOUCHERED: { label: "5·已生凭证", cls: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-600/20" },
  IGNORED: { label: "已忽略", cls: "bg-slate-100 text-slate-400" },
};

export default function BankingPage() {
  const { activeBook, role } = useAuth();
  const bookId = activeBook?.id ?? null;
  const canEdit = Boolean(role && role !== "VIEWER");
  const canVoucher =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT" || role === "ACCOUNTANT";
  const canAutoPost =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";

  const fileInputRef = useRef<HTMLInputElement>(null);

  const [tab, setTab] = useState<"pipeline" | "reconciliation">("pipeline");
  const [bankAccounts, setBankAccounts] = useState<BankAccountItem[]>([]);
  const [selectedBankAcctId, setSelectedBankAcctId] = useState<string>("");
  const [period, setPeriod] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState("");
  const [txns, setTxns] = useState<BankTxnListPage | null>(null);
  const [rules, setRules] = useState<BankRuleItem[]>([]);
  const [leafAccounts, setLeafAccounts] = useState<AccountItem[]>([]);
  const [recon, setRecon] = useState<BankReconciliationResponse | null>(null);

  const [loading, setLoading] = useState(false);
  const [busyStep, setBusyStep] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [autoPost, setAutoPost] = useState(false);
  const [batchReport, setBatchReport] = useState<BatchActionResult | null>(null);

  const [acctDrawerOpen, setAcctDrawerOpen] = useState(false);
  const [newAcct, setNewAcct] = useState({
    bank_name: "招商银行",
    account_name: "基本户",
    account_no: "",
    account_code: "1002",
    opening_bank_balance: "0.00",
  });

  const [rulesDrawerOpen, setRulesDrawerOpen] = useState(false);
  const [newRule, setNewRule] = useState({
    name: "",
    priority: 50,
    direction: "BOTH" as "IN" | "OUT" | "BOTH",
    match_field: "BOTH" as "COUNTERPARTY" | "SUMMARY" | "BOTH",
    match_keyword: "",
    target_account_code: "",
    is_internal_transfer: false,
  });

  const [editingTxn, setEditingTxn] = useState<BankTxnItem | null>(null);
  const [editTxnCode, setEditTxnCode] = useState("");
  const [editTxnStatus, setEditTxnStatus] = useState<
    "IMPORTED" | "CLASSIFIED" | "MATCHED" | "INTERNAL_TRANSFER" | "IGNORED"
  >("CLASSIFIED");

  const [voucherDrawerId, setVoucherDrawerId] = useState<string | null>(null);

  useEffect(() => {
    setBankAccounts([]);
    setSelectedBankAcctId("");
    setTxns(null);
    setRules([]);
    setRecon(null);
    setSelectedIds([]);
    setBatchReport(null);
    setError(null);
    setToast(null);
    setVoucherDrawerId(null);
    setEditingTxn(null);
    if (activeBook) {
      setPeriod(activeBook.current_period);
      setNewAcct((prev) => ({
        ...prev,
        account_name: `${activeBook.name}基本户`.slice(0, 64),
      }));
    }
  }, [bookId]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadAccountsAndRules = useCallback(async () => {
    if (!bookId) return;
    try {
      const [accts, rList, ledgerAccts] = await Promise.all([
        apiRequest<BankAccountItem[]>(`/books/${bookId}/banking/accounts`),
        apiRequest<BankRuleItem[]>(`/books/${bookId}/banking/rules`),
        apiRequest<AccountItem[]>(`/books/${bookId}/accounts`),
      ]);
      setBankAccounts(accts);
      setRules(rList);
      setLeafAccounts(ledgerAccts.filter((a) => a.is_leaf && a.is_active));
      setSelectedBankAcctId((prev) =>
        prev && accts.some((a) => a.id === prev) ? prev : accts[0]?.id ?? "",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载银行账户配置失败");
    }
  }, [bookId]);

  const loadTxns = useCallback(async () => {
    if (!bookId) return;
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (selectedBankAcctId) qs.set("bank_account_id", selectedBankAcctId);
      if (period) qs.set("period", period);
      if (statusFilter) qs.set("status", statusFilter);
      const res = await apiRequest<BankTxnListPage>(
        `/books/${bookId}/banking/transactions?${qs.toString()}`,
      );
      setTxns(res);
      setSelectedIds((prev) =>
        prev.filter((id) => res.items.some((t) => t.id === id && t.status !== "VOUCHERED")),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载银行流水失败");
    } finally {
      setLoading(false);
    }
  }, [bookId, selectedBankAcctId, period, statusFilter]);

  const loadReconciliation = useCallback(async () => {
    if (!bookId || !selectedBankAcctId || !period) {
      setRecon(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<BankReconciliationResponse>(
        `/books/${bookId}/banking/reconciliation?bank_account_id=${selectedBankAcctId}&period=${period}`,
      );
      setRecon(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "生成银行余额调节表失败");
    } finally {
      setLoading(false);
    }
  }, [bookId, selectedBankAcctId, period]);

  useEffect(() => {
    if (!bookId) return;
    void loadAccountsAndRules();
  }, [bookId, loadAccountsAndRules]);

  useEffect(() => {
    if (!bookId) return;
    if (tab === "pipeline") {
      void loadTxns();
    } else {
      void loadReconciliation();
    }
  }, [bookId, tab, loadTxns, loadReconciliation]);

  const handleCreateAccount = async () => {
    if (!bookId) return;
    setError(null);
    try {
      const created = await apiRequest<BankAccountItem>(`/books/${bookId}/banking/accounts`, {
        method: "POST",
        body: newAcct,
      });
      setAcctDrawerOpen(false);
      setNewAcct((p) => ({ ...p, account_no: "" }));
      setToast(`银行账户 ${created.bank_name}（${created.account_no}）已创建`);
      await loadAccountsAndRules();
      setSelectedBankAcctId(created.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "创建银行账户失败");
    }
  };

  const handleDownloadTemplate = async (format: "csv" | "xlsx") => {
    if (!bookId) return;
    try {
      const { blob } = await apiFetchBlob(`/books/${bookId}/banking/import-template?format=${format}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `FinBox_银行流水导入模板.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "下载导入模板失败");
    }
  };

  const handleImportFile = async (file: File | undefined) => {
    if (!bookId || !selectedBankAcctId || !file) {
      if (!selectedBankAcctId) setError("请先新增或选择一个银行账户后再导入流水");
      return;
    }
    setBusyStep("IMPORT");
    setError(null);
    try {
      const fd = new FormData();
      fd.append("bank_account_id", selectedBankAcctId);
      fd.append("bank_preset", "GENERIC");
      fd.append("file", file);
      const res = await apiUploadFile<BankImportResponse>(`/books/${bookId}/banking/import`, fd);
      setToast(
        `导入完成：新增 ${res.imported_count} 条，重复跳过 ${res.duplicate_count} 条，失败 ${res.failed_count} 条`,
      );
      await loadTxns();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导入银行流水失败");
    } finally {
      setBusyStep(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const runPipelineStep = async (step: "classify" | "match" | "detect-transfers") => {
    if (!bookId) return;
    setBusyStep(step);
    setError(null);
    try {
      const res = await apiRequest<BankStepSummaryResponse>(
        `/books/${bookId}/banking/pipeline/${step}`,
        {
          method: "POST",
          body: {
            bank_account_id: step === "detect-transfers" ? undefined : selectedBankAcctId || undefined,
            period: period || undefined,
          },
        },
      );
      const label =
        step === "classify" ? "规则归类" : step === "match" ? "智能匹配" : "内部互转检测";
      setToast(`${label}完成：处理 ${res.processed} 条，更新 ${res.updated} 条`);
      await loadTxns();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "执行状态机步骤失败");
    } finally {
      setBusyStep(null);
    }
  };

  const handleBatchGenerate = async () => {
    if (!bookId || selectedIds.length === 0) return;
    setBusyStep("VOUCHER");
    setError(null);
    setBatchReport(null);
    try {
      const res = await apiRequest<BatchActionResult>(
        `/books/${bookId}/banking/transactions/batch-generate-vouchers`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: {
            txn_ids: selectedIds,
            auto_post: canAutoPost && autoPost,
            auto_create_aux: true,
            include_internal_transfers: false,
          },
        },
      );
      setBatchReport(res);
      setToast(`批量生凭证完成：成功 ${res.succeeded}，失败/排除 ${res.failed}`);
      await loadTxns();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量生成凭证失败");
    } finally {
      setBusyStep(null);
    }
  };

  const handleCreateRule = async () => {
    if (!bookId) return;
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/banking/rules`, {
        method: "POST",
        body: newRule,
      });
      setNewRule({
        name: "",
        priority: 50,
        direction: "BOTH",
        match_field: "BOTH",
        match_keyword: "",
        target_account_code: "",
        is_internal_transfer: false,
      });
      setToast("归类规则已新增");
      await loadAccountsAndRules();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "新增规则失败");
    }
  };

  const handleDeleteRule = async (id: string) => {
    if (!bookId) return;
    try {
      await apiRequest(`/books/${bookId}/banking/rules/${id}`, { method: "DELETE" });
      await loadAccountsAndRules();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "删除规则失败");
    }
  };

  const handleSeedRules = async () => {
    if (!bookId) return;
    try {
      await apiRequest(`/books/${bookId}/banking/rules/seed-defaults`, { method: "POST" });
      setToast("默认归类规则已同步");
      await loadAccountsAndRules();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "同步默认规则失败");
    }
  };

  const handleSaveTxnEdit = async () => {
    if (!bookId || !editingTxn) return;
    try {
      await apiRequest(`/books/${bookId}/banking/transactions/${editingTxn.id}`, {
        method: "PUT",
        body: {
          target_account_code: editTxnCode,
          status: editTxnStatus,
        },
      });
      setEditingTxn(null);
      setToast("银行流水已更新");
      await loadTxns();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "更新流水失败");
    }
  };

  const counts = txns?.status_counts ?? {};
  const cashLeafAccounts = leafAccounts.filter(
    (a) => a.code.startsWith("1002") || a.code.startsWith("1012") || a.cash_flow_flag === "CASH",
  );
  const selectableItems = (txns?.items ?? []).filter(
    (t) => t.status !== "VOUCHERED" && t.status !== "IGNORED",
  );
  const allSelectableChecked =
    selectableItems.length > 0 && selectableItems.every((t) => selectedIds.includes(t.id));

  return (
    <AppShell>
      <div className="space-y-4">
        {/* 页头 */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
              <Landmark className="h-5 w-5 text-emerald-600" />
              银行流水与余额调节表
            </h1>
            <p className="mt-0.5 text-xs text-slate-500">
              5 步标准对账流水线：模板导入 → 规则自动归类 → 智能匹配发票/往来 → 内部互转排除 → 批量生凭证与期末调节表
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setRulesDrawerOpen(true)}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
            >
              <Settings2 className="h-3.5 w-3.5" />
              归类规则（{rules.length}）
            </button>
            {canEdit && (
              <button
                type="button"
                onClick={() => setAcctDrawerOpen(true)}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
              >
                <Plus className="h-3.5 w-3.5" />
                新增银行账户
              </button>
            )}
          </div>
        </div>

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

        {/* 账户选择与双视图切换 */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedBankAcctId}
              onChange={(e) => setSelectedBankAcctId(e.target.value)}
              aria-label="选择银行账户"
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-medium text-slate-800"
            >
              {bankAccounts.length === 0 ? (
                <option value="">请先新增银行账户</option>
              ) : (
                bankAccounts.map((ba) => (
                  <option key={ba.id} value={ba.id}>
                    {ba.bank_name} · {ba.account_name}（{ba.account_code}）
                  </option>
                ))
              )}
            </select>
            <input
              type="month"
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
            />
            <button
              type="button"
              onClick={() =>
                tab === "pipeline" ? void loadTxns() : void loadReconciliation()
              }
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-slate-600 hover:bg-slate-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              刷新
            </button>
          </div>

          <div className="flex rounded-lg border border-slate-200 bg-slate-50 p-0.5">
            <button
              type="button"
              onClick={() => setTab("pipeline")}
              className={`rounded-md px-3 py-1 font-medium transition ${
                tab === "pipeline" ? "bg-white text-emerald-700 shadow-xs" : "text-slate-600"
              }`}
            >
              5 步流水工作台
            </button>
            <button
              type="button"
              onClick={() => setTab("reconciliation")}
              className={`inline-flex items-center gap-1 rounded-md px-3 py-1 font-medium transition ${
                tab === "reconciliation"
                  ? "bg-white text-emerald-700 shadow-xs"
                  : "text-slate-600"
              }`}
            >
              <Scale className="h-3.5 w-3.5" />
              期末银行余额调节表
            </button>
          </div>
        </div>

        {/* 5 步状态机可视化流水条 */}
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
          <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                STEP 1
              </div>
              <div className="mt-0.5 text-xs font-semibold text-slate-900">模板化导入</div>
              <div className="num mt-1 text-[11px] text-slate-500">
                待处理：{counts.IMPORTED ?? 0} 条
              </div>
            </div>
            <div className="mt-2.5 flex items-center gap-1.5">
              <input
                ref={fileInputRef}
                type="file"
                accept=".csv,.xlsx"
                data-testid="bank-file-input"
                onChange={(e) => void handleImportFile(e.target.files?.[0])}
                className="hidden"
              />
              <button
                type="button"
                disabled={!canEdit || !selectedBankAcctId || busyStep !== null}
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg bg-emerald-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                <Upload className="h-3 w-3" />
                {busyStep === "IMPORT" ? "导入中…" : "导入流水"}
              </button>
              <button
                type="button"
                onClick={() => void handleDownloadTemplate("csv")}
                title="下载 CSV 模板"
                className="inline-flex items-center gap-0.5 rounded-lg border border-slate-200 px-1.5 py-1 text-[10px] font-medium text-slate-600 hover:bg-slate-50"
              >
                <Download className="h-3 w-3" />
                CSV
              </button>
              <button
                type="button"
                onClick={() => void handleDownloadTemplate("xlsx")}
                title="下载 Excel (.xlsx) 模板"
                className="inline-flex items-center gap-0.5 rounded-lg border border-slate-200 px-1.5 py-1 text-[10px] font-medium text-slate-600 hover:bg-slate-50"
              >
                <Download className="h-3 w-3" />
                XLSX
              </button>
            </div>
          </div>

          <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3">
            <div>
              <div className="text-[10px] font-semibold text-sky-600">STEP 2</div>
              <div className="mt-0.5 text-xs font-semibold text-slate-900">规则自动归类</div>
              <div className="num mt-1 text-[11px] text-slate-500">
                已归类：{counts.CLASSIFIED ?? 0} 条
              </div>
            </div>
            <button
              type="button"
              disabled={!canEdit || busyStep !== null}
              onClick={() => void runPipelineStep("classify")}
              className="mt-2.5 inline-flex items-center justify-center gap-1 rounded-lg border border-sky-200 bg-sky-50 px-2 py-1 text-[11px] font-medium text-sky-800 hover:bg-sky-100 disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3" />
              {busyStep === "classify" ? "归类中…" : "执行规则归类"}
            </button>
          </div>

          <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3">
            <div>
              <div className="text-[10px] font-semibold text-teal-600">STEP 3</div>
              <div className="mt-0.5 text-xs font-semibold text-slate-900">智能匹配票/往来</div>
              <div className="num mt-1 text-[11px] text-slate-500">
                已匹配：{counts.MATCHED ?? 0} 条
              </div>
            </div>
            <button
              type="button"
              disabled={!canEdit || busyStep !== null}
              onClick={() => void runPipelineStep("match")}
              className="mt-2.5 inline-flex items-center justify-center gap-1 rounded-lg border border-teal-200 bg-teal-50 px-2 py-1 text-[11px] font-medium text-teal-800 hover:bg-teal-100 disabled:opacity-50"
            >
              <Link2 className="h-3 w-3" />
              {busyStep === "match" ? "匹配中…" : "执行智能匹配"}
            </button>
          </div>

          <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3">
            <div>
              <div className="text-[10px] font-semibold text-amber-600">STEP 4</div>
              <div className="mt-0.5 text-xs font-semibold text-slate-900">内部互转排除</div>
              <div className="num mt-1 text-[11px] text-slate-500">
                互转项：{counts.INTERNAL_TRANSFER ?? 0} 条
              </div>
            </div>
            <button
              type="button"
              disabled={!canEdit || busyStep !== null}
              onClick={() => void runPipelineStep("detect-transfers")}
              className="mt-2.5 inline-flex items-center justify-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-50"
            >
              <ArrowLeftRight className="h-3 w-3" />
              {busyStep === "detect-transfers" ? "检测中…" : "检测内部互转"}
            </button>
          </div>

          <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-3">
            <div>
              <div className="text-[10px] font-semibold text-emerald-600">STEP 5</div>
              <div className="mt-0.5 text-xs font-semibold text-slate-900">生凭证 & 调节表</div>
              <div className="num mt-1 text-[11px] text-slate-500">
                已生凭证：{counts.VOUCHERED ?? 0} 条
              </div>
            </div>
            <button
              type="button"
              onClick={() => setTab("reconciliation")}
              className="mt-2.5 inline-flex items-center justify-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2 py-1 text-[11px] font-medium text-emerald-800 hover:bg-emerald-100"
            >
              <Scale className="h-3 w-3" />
              查看调节表
            </button>
          </div>
        </div>

        {/* 视图一：流水工作台 */}
        {tab === "pipeline" && (
          <div className="space-y-3">
            {batchReport && (
              <div className="rounded-xl border border-teal-200 bg-white p-3 text-xs">
                <div className="mb-1.5 flex items-center justify-between">
                  <span className="font-semibold text-teal-900">
                    批量生凭证逐条报告：共 {batchReport.total} 条，成功 {batchReport.succeeded}，失败/排除{" "}
                    {batchReport.failed}
                  </span>
                  <button
                    type="button"
                    onClick={() => setBatchReport(null)}
                    className="text-slate-400 hover:text-slate-700"
                  >
                    收起
                  </button>
                </div>
                <div className="max-h-32 space-y-1 overflow-y-auto">
                  {batchReport.results.map((r) => (
                    <div
                      key={r.item_id}
                      className={`flex items-center justify-between rounded px-2.5 py-1 ${
                        r.success ? "bg-emerald-50/70 text-emerald-800" : "bg-amber-50 text-amber-800"
                      }`}
                    >
                      <span>{r.success ? `✓ 已生成凭证 ${r.label}` : `○ ${r.error_code}`}</span>
                      <span className="text-[11px]">{r.message ?? ""}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs">
              <div className="flex flex-wrap items-center gap-1.5">
                {[
                  ["", "全部"],
                  ["IMPORTED", "已导入"],
                  ["CLASSIFIED", "已归类"],
                  ["MATCHED", "已匹配"],
                  ["INTERNAL_TRANSFER", "内部互转"],
                  ["VOUCHERED", "已生凭证"],
                ].map(([val, label]) => (
                  <button
                    key={val || "ALL"}
                    type="button"
                    onClick={() => setStatusFilter(val)}
                    className={`rounded-full px-2.5 py-1 text-[11px] transition ${
                      statusFilter === val
                        ? "bg-slate-900 font-medium text-white"
                        : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {canVoucher && selectedIds.length > 0 && (
                <div className="flex items-center gap-2">
                  <span className="text-slate-500">已选 {selectedIds.length} 条</span>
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
                    disabled={busyStep !== null}
                    onClick={() => void handleBatchGenerate()}
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1 font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
                  >
                    <Wand2 className="h-3.5 w-3.5" />
                    一键批量生凭证
                  </button>
                </div>
              )}
            </div>

            <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                      <th className="w-9 px-3 py-2.5 text-center">
                        <input
                          type="checkbox"
                          checked={allSelectableChecked}
                          onChange={(e) =>
                            setSelectedIds(
                              e.target.checked ? selectableItems.map((t) => t.id) : [],
                            )
                          }
                          aria-label="全选流水"
                        />
                      </th>
                      <th className="px-3 py-2.5 text-left font-medium">日期 / 流水号</th>
                      <th className="px-3 py-2.5 text-left font-medium">收支</th>
                      <th className="px-3 py-2.5 text-right font-medium">发生额</th>
                      <th className="px-3 py-2.5 text-left font-medium">对方户名 / 摘要</th>
                      <th className="px-3 py-2.5 text-left font-medium">归类科目</th>
                      <th className="px-3 py-2.5 text-left font-medium">状态机 / 凭证号</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(txns?.items ?? []).length === 0 ? (
                      <tr>
                        <td colSpan={7} className="py-12 text-center text-slate-400">
                          {bankAccounts.length === 0
                            ? "请先点击右上角“新增银行账户”，随后导入 CSV / Excel 对账单"
                            : "当前筛选条件下暂无银行流水"}
                        </td>
                      </tr>
                    ) : (
                      (txns?.items ?? []).map((t) => {
                        const badge = STATUS_BADGES[t.status] ?? {
                          label: t.status,
                          cls: "bg-slate-100 text-slate-600",
                        };
                        return (
                          <tr
                            key={t.id}
                            className="cursor-pointer hover:bg-slate-50/90"
                            onClick={() => {
                              if (t.status !== "VOUCHERED") {
                                setEditingTxn(t);
                                setEditTxnCode(t.target_account_code ?? "");
                                setEditTxnStatus(
                                  t.status === "INTERNAL_TRANSFER" ||
                                    t.status === "IGNORED" ||
                                    t.status === "MATCHED" ||
                                    t.status === "CLASSIFIED" ||
                                    t.status === "IMPORTED"
                                    ? t.status
                                    : "CLASSIFIED",
                                );
                              }
                            }}
                          >
                            <td
                              className="px-3 py-2.5 text-center"
                              onClick={(e) => e.stopPropagation()}
                            >
                              {t.status !== "VOUCHERED" && t.status !== "IGNORED" && (
                                <input
                                  type="checkbox"
                                  checked={selectedIds.includes(t.id)}
                                  onChange={(e) =>
                                    setSelectedIds((prev) =>
                                      e.target.checked
                                        ? [...prev, t.id]
                                        : prev.filter((id) => id !== t.id),
                                    )
                                  }
                                />
                              )}
                            </td>
                            <td className="px-3 py-2.5">
                              <div className="num font-medium text-slate-900">{t.txn_date}</div>
                              <div className="num font-mono text-[10px] text-slate-400">
                                {t.bank_serial_no || "-"}
                              </div>
                            </td>
                            <td className="px-3 py-2.5">
                              <span
                                className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                                  t.direction === "IN"
                                    ? "bg-emerald-50 text-emerald-700"
                                    : "bg-rose-50 text-rose-700"
                                }`}
                              >
                                {t.direction === "IN" ? "收入" : "支出"}
                              </span>
                            </td>
                            <td className="num px-3 py-2.5 text-right font-mono font-semibold">
                              <span
                                className={
                                  t.direction === "IN" ? "text-emerald-700" : "text-slate-900"
                                }
                              >
                                {t.direction === "IN" ? "+" : "-"}
                                {formatMoneyStr(t.amount)}
                              </span>
                            </td>
                            <td className="max-w-xs px-3 py-2.5">
                              <div className="truncate font-medium text-slate-800">
                                {t.counterparty_name || "-"}
                              </div>
                              <div className="truncate text-[11px] text-slate-500">
                                {t.summary}
                                {t.match_note ? ` · ${t.match_note}` : ""}
                              </div>
                            </td>
                            <td className="num px-3 py-2.5 font-mono text-slate-700">
                              {t.target_account_code || "-"}
                              {t.matched_invoice_no && (
                                <div className="text-[10px] text-teal-600">
                                  票 {t.matched_invoice_no}
                                </div>
                              )}
                            </td>
                            <td
                              className="px-3 py-2.5"
                              onClick={(e) => {
                                if (t.voucher_id) e.stopPropagation();
                              }}
                            >
                              <div className="flex items-center gap-1.5">
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${badge.cls}`}
                                >
                                  {badge.label}
                                </span>
                                {t.voucher_id && t.voucher_no_display && (
                                  <button
                                    type="button"
                                    onClick={() => setVoucherDrawerId(t.voucher_id)}
                                    className="num font-mono text-[11px] font-medium text-teal-700 underline decoration-teal-300"
                                  >
                                    {t.voucher_no_display}
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                  {txns && txns.total > 0 && (
                    <tfoot>
                      <tr className="border-t border-slate-200 bg-slate-50 font-semibold text-slate-800">
                        <td colSpan={3} className="px-3 py-2.5">
                          共 <span className="num">{txns.total}</span> 笔流水
                        </td>
                        <td className="num px-3 py-2.5 text-right font-mono">
                          <span className="text-emerald-700">+{formatMoneyStr(txns.sum_in)}</span>{" "}
                          / <span className="text-rose-700">-{formatMoneyStr(txns.sum_out)}</span>
                        </td>
                        <td colSpan={3} />
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
            </div>
          </div>
        )}

        {/* 视图二：期末银行余额调节表 */}
        {tab === "reconciliation" && (
          <div className="space-y-4">
            {!recon ? (
              <div className="rounded-xl border border-slate-200 bg-white py-12 text-center text-xs text-slate-400">
                请选择银行账户与会计期间以生成期末银行余额调节表
              </div>
            ) : (
              <>
                <div
                  className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-5 py-3.5 text-xs ${
                    recon.is_balanced
                      ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                      : "border-amber-200 bg-amber-50 text-amber-900"
                  }`}
                >
                  <div className="flex items-center gap-2 font-semibold">
                    <CheckCircle2
                      className={`h-4 w-4 ${
                        recon.is_balanced ? "text-emerald-600" : "text-amber-600"
                      }`}
                    />
                    <span>
                      {recon.bank_name} · {recon.account_name}（{recon.period}）—{" "}
                      {recon.is_balanced
                        ? "调节后双方余额严格相等（0.00 差额）"
                        : `调节后差额 ¥${formatMoneyStr(recon.diff)}`}
                    </span>
                  </div>
                  <div className="num font-mono text-[11px]">
                    期初账单差额：¥{formatMoneyStr(recon.opening_diff)}
                  </div>
                </div>

                <div className="grid gap-4 lg:grid-cols-2">
                  {/* 左表：企业银行存款日记账 */}
                  <div className="overflow-hidden rounded-xl border border-slate-200 bg-white text-xs">
                    <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5 font-semibold text-slate-800">
                      企业银行存款日记账（科目 {recon.ledger_account_code}{" "}
                      {recon.ledger_account_name}）
                    </div>
                    <table className="w-full border-collapse">
                      <tbody className="divide-y divide-slate-100">
                        <tr className="bg-slate-50/40 font-medium">
                          <td className="px-4 py-2.5">账面期末余额</td>
                          <td className="num px-4 py-2.5 text-right font-mono">
                            {formatMoneyStr(recon.book_ending_balance)}
                          </td>
                        </tr>
                        <tr>
                          <td className="px-4 py-2 font-medium text-emerald-700">
                            加：银行已收、企业未收（{recon.bank_in_not_book_items.length} 笔）
                          </td>
                          <td className="num px-4 py-2 text-right font-mono text-emerald-700">
                            +{formatMoneyStr(recon.bank_in_not_book_total)}
                          </td>
                        </tr>
                        {recon.bank_in_not_book_items.map((it) => (
                          <tr key={it.item_id} className="text-[11px] text-slate-600">
                            <td className="py-1.5 pl-8 pr-4">
                              {it.txn_date} · {it.counterparty_or_summary}
                            </td>
                            <td className="num px-4 py-1.5 text-right font-mono">
                              {formatMoneyStr(it.amount)}
                            </td>
                          </tr>
                        ))}
                        <tr>
                          <td className="px-4 py-2 font-medium text-rose-700">
                            减：银行已付、企业未付（{recon.bank_out_not_book_items.length} 笔）
                          </td>
                          <td className="num px-4 py-2 text-right font-mono text-rose-700">
                            -{formatMoneyStr(recon.bank_out_not_book_total)}
                          </td>
                        </tr>
                        {recon.bank_out_not_book_items.map((it) => (
                          <tr key={it.item_id} className="text-[11px] text-slate-600">
                            <td className="py-1.5 pl-8 pr-4">
                              {it.txn_date} · {it.counterparty_or_summary}
                            </td>
                            <td className="num px-4 py-1.5 text-right font-mono">
                              {formatMoneyStr(it.amount)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                      <tfoot>
                        <tr className="border-t border-slate-200 bg-emerald-50/70 font-semibold text-emerald-900">
                          <td className="px-4 py-2.5">调节后企业存款余额</td>
                          <td
                            data-testid="recon-adjusted-book"
                            className="num px-4 py-2.5 text-right font-mono"
                          >
                            {formatMoneyStr(recon.adjusted_book_balance)}
                          </td>
                        </tr>
                      </tfoot>
                    </table>
                  </div>

                  {/* 右表：银行对账单 */}
                  <div className="overflow-hidden rounded-xl border border-slate-200 bg-white text-xs">
                    <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5 font-semibold text-slate-800">
                      银行对账单（账号 {recon.account_no}）
                    </div>
                    <table className="w-full border-collapse">
                      <tbody className="divide-y divide-slate-100">
                        <tr className="bg-slate-50/40 font-medium">
                          <td className="px-4 py-2.5">对账单期末余额</td>
                          <td className="num px-4 py-2.5 text-right font-mono">
                            {formatMoneyStr(recon.bank_ending_balance)}
                          </td>
                        </tr>
                        <tr>
                          <td className="px-4 py-2 font-medium text-emerald-700">
                            加：企业已收、银行未收（{recon.book_in_not_bank_items.length} 笔）
                          </td>
                          <td className="num px-4 py-2 text-right font-mono text-emerald-700">
                            +{formatMoneyStr(recon.book_in_not_bank_total)}
                          </td>
                        </tr>
                        {recon.book_in_not_bank_items.map((it) => (
                          <tr key={it.item_id} className="text-[11px] text-slate-600">
                            <td className="py-1.5 pl-8 pr-4">
                              {it.txn_date} · {it.reference_no} · {it.counterparty_or_summary}
                            </td>
                            <td className="num px-4 py-1.5 text-right font-mono">
                              {formatMoneyStr(it.amount)}
                            </td>
                          </tr>
                        ))}
                        <tr>
                          <td className="px-4 py-2 font-medium text-rose-700">
                            减：企业已付、银行未付（{recon.book_out_not_bank_items.length} 笔）
                          </td>
                          <td className="num px-4 py-2 text-right font-mono text-rose-700">
                            -{formatMoneyStr(recon.book_out_not_bank_total)}
                          </td>
                        </tr>
                        {recon.book_out_not_bank_items.map((it) => (
                          <tr key={it.item_id} className="text-[11px] text-slate-600">
                            <td className="py-1.5 pl-8 pr-4">
                              {it.txn_date} · {it.reference_no} · {it.counterparty_or_summary}
                            </td>
                            <td className="num px-4 py-1.5 text-right font-mono">
                              {formatMoneyStr(it.amount)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                      <tfoot>
                        <tr className="border-t border-slate-200 bg-emerald-50/70 font-semibold text-emerald-900">
                          <td className="px-4 py-2.5">调节后银行对账单余额</td>
                          <td
                            data-testid="recon-adjusted-bank"
                            className="num px-4 py-2.5 text-right font-mono"
                          >
                            {formatMoneyStr(recon.adjusted_bank_balance)}
                          </td>
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                </div>
              </>
            )}
          </div>
        )}
      </div>

      {/* 新增银行账户抽屉 */}
      <Drawer
        open={acctDrawerOpen}
        onClose={() => setAcctDrawerOpen(false)}
        title="新增企业银行账户"
        widthClass="max-w-md"
        footer={
          <div className="flex w-full justify-end gap-2">
            <button
              type="button"
              onClick={() => setAcctDrawerOpen(false)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-600"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleCreateAccount()}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
            >
              创建账户
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="text-slate-600">开户银行</span>
            <input
              value={newAcct.bank_name}
              onChange={(e) => setNewAcct((p) => ({ ...p, bank_name: e.target.value }))}
              className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-slate-600">账户简称</span>
            <input
              value={newAcct.account_name}
              onChange={(e) => setNewAcct((p) => ({ ...p, account_name: e.target.value }))}
              className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-slate-600">银行账号</span>
            <input
              value={newAcct.account_no}
              onChange={(e) => setNewAcct((p) => ({ ...p, account_no: e.target.value }))}
              placeholder="例如 121900001234567"
              className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-slate-600">映射总账科目</span>
            <select
              value={newAcct.account_code}
              onChange={(e) => setNewAcct((p) => ({ ...p, account_code: e.target.value }))}
              className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            >
              {cashLeafAccounts.map((a) => (
                <option key={a.id} value={a.code}>
                  {a.code} {a.name}
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="text-slate-600">银行对账单期初余额</span>
            <input
              value={newAcct.opening_bank_balance}
              onChange={(e) =>
                setNewAcct((p) => ({ ...p, opening_bank_balance: e.target.value }))
              }
              className="num w-full rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
        </div>
      </Drawer>

      {/* 归类规则抽屉 */}
      <Drawer
        open={rulesDrawerOpen}
        onClose={() => setRulesDrawerOpen(false)}
        title="银行流水自动归类规则库"
        widthClass="max-w-2xl"
        footer={
          canVoucher && (
            <button
              type="button"
              onClick={() => void handleSeedRules()}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
            >
              补充预置默认规则
            </button>
          )
        }
      >
        <div className="space-y-4 text-xs">
          {canVoucher && (
            <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="font-semibold text-slate-800">新增规则</div>
              <div className="grid grid-cols-2 gap-2">
                <input
                  value={newRule.name}
                  onChange={(e) => setNewRule((p) => ({ ...p, name: e.target.value }))}
                  placeholder="规则名称，如：云服务支出"
                  className="rounded border border-slate-200 bg-white px-2.5 py-1.5"
                />
                <input
                  value={newRule.match_keyword}
                  onChange={(e) => setNewRule((p) => ({ ...p, match_keyword: e.target.value }))}
                  placeholder="关键词（支持逗号/|/;分隔）"
                  className="rounded border border-slate-200 bg-white px-2.5 py-1.5"
                />
              </div>
              <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-600">
                <input
                  type="checkbox"
                  checked={newRule.is_internal_transfer}
                  onChange={(e) =>
                    setNewRule((p) => ({
                      ...p,
                      is_internal_transfer: e.target.checked,
                      target_account_code: e.target.checked ? "" : p.target_account_code,
                    }))
                  }
                />
                标记为内部互转（跳过生凭证，避免重记）
              </label>
              <div className="grid grid-cols-3 gap-2">
                <select
                  value={newRule.direction}
                  onChange={(e) =>
                    setNewRule((p) => ({ ...p, direction: e.target.value as typeof p.direction }))
                  }
                  className="rounded border border-slate-200 bg-white px-2 py-1.5"
                >
                  <option value="BOTH">收支不限</option>
                  <option value="IN">仅收入</option>
                  <option value="OUT">仅支出</option>
                </select>
                <select
                  value={newRule.target_account_code}
                  disabled={newRule.is_internal_transfer}
                  onChange={(e) =>
                    setNewRule((p) => ({ ...p, target_account_code: e.target.value }))
                  }
                  className="rounded border border-slate-200 bg-white px-2 py-1.5"
                >
                  <option value="">选择目标科目</option>
                  {leafAccounts.map((a) => (
                    <option key={a.id} value={a.code}>
                      {a.code} {a.name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => void handleCreateRule()}
                  className="rounded bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-700"
                >
                  添加规则
                </button>
              </div>
            </div>
          )}
          <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
            {rules.map((r) => (
              <div key={r.id} className="flex items-center justify-between gap-2 px-3 py-2">
                <div>
                  <div className="font-medium text-slate-900">
                    <span className="num mr-1.5 rounded bg-slate-100 px-1 py-0.5 font-mono text-[10px] text-slate-500">
                      P{r.priority}
                    </span>
                    {r.name}
                  </div>
                  <div className="mt-0.5 text-[11px] text-slate-500">
                    关键词：{r.match_keyword} →{" "}
                    {r.is_internal_transfer ? "内部互转" : `科目 ${r.target_account_code}`}
                  </div>
                </div>
                {canVoucher && (
                  <button
                    type="button"
                    onClick={() => void handleDeleteRule(r.id)}
                    className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </Drawer>

      {/* 手工调整单条流水抽屉 */}
      <Drawer
        open={Boolean(editingTxn)}
        onClose={() => setEditingTxn(null)}
        title="调整流水归类"
        widthClass="max-w-md"
        footer={
          <div className="flex w-full justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditingTxn(null)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-600"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleSaveTxnEdit()}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
            >
              保存
            </button>
          </div>
        }
      >
        {editingTxn && (
          <div className="space-y-3 text-xs">
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="font-medium text-slate-900">{editingTxn.counterparty_name}</div>
              <div className="mt-0.5 text-slate-500">
                {editingTxn.txn_date} · {editingTxn.summary} · ¥{formatMoneyStr(editingTxn.amount)}
              </div>
            </div>
            <label className="block space-y-1">
              <span className="text-slate-600">归类状态</span>
              <select
                value={editTxnStatus}
                onChange={(e) => setEditTxnStatus(e.target.value as typeof editTxnStatus)}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
              >
                <option value="IMPORTED">已导入</option>
                <option value="CLASSIFIED">已归类</option>
                <option value="MATCHED">已匹配</option>
                <option value="INTERNAL_TRANSFER">内部互转</option>
                <option value="IGNORED">忽略</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-slate-600">对方科目</span>
              <select
                value={editTxnCode}
                onChange={(e) => setEditTxnCode(e.target.value)}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
              >
                <option value="">未指定</option>
                {leafAccounts.map((a) => (
                  <option key={a.id} value={a.code}>
                    {a.code} {a.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
      </Drawer>

      <VoucherDetailDrawer
        open={Boolean(voucherDrawerId)}
        voucherId={voucherDrawerId}
        onClose={() => setVoucherDrawerId(null)}
      />
    </AppShell>
  );
}
