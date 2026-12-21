"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  FileSpreadsheet,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
import {
  ApiError,
  apiFetchBlob,
  apiRequest,
  type AccountItem,
  type AuxBalanceLedgerResponse,
  type AuxItem,
  type AuxType,
  type ChronologicalLedgerResponse,
  type FiscalPeriodItem,
  type GeneralLedgerResponse,
  type MultiColumnLedgerResponse,
  type SubsidiaryLedgerResponse,
  type TrialBalanceLedgerResponse,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMoneyStr } from "@/lib/money";

type LedgerTab =
  | "trial-balance"
  | "subsidiary"
  | "general"
  | "chronological"
  | "multi-column"
  | "auxiliary";

const TABS: { key: LedgerTab; label: string }[] = [
  { key: "trial-balance", label: "科目余额表" },
  { key: "subsidiary", label: "明细账" },
  { key: "general", label: "总账" },
  { key: "chronological", label: "序时账" },
  { key: "multi-column", label: "多栏账" },
  { key: "auxiliary", label: "辅助核算" },
];

const AUX_TABS: { key: AuxType; label: string }[] = [
  { key: "CUSTOMER", label: "客户" },
  { key: "SUPPLIER", label: "供应商" },
  { key: "DEPARTMENT", label: "部门" },
  { key: "PROJECT", label: "项目" },
  { key: "EMPLOYEE", label: "员工" },
];

export default function LedgersPage() {
  const { activeBook } = useAuth();
  const activeBookId = activeBook?.id ?? null;
  const activeBookCurrentPeriod = activeBook?.current_period ?? "";

  const [tab, setTab] = useState<LedgerTab>("trial-balance");
  const [fromReport, setFromReport] = useState(false);

  const [periods, setPeriods] = useState<FiscalPeriodItem[]>([]);
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [auxItemsList, setAuxItemsList] = useState<AuxItem[]>([]);

  const [periodFrom, setPeriodFrom] = useState("");
  const [periodTo, setPeriodTo] = useState("");
  const [showZero, setShowZero] = useState(false);
  const [accountCodesFilter, setAccountCodesFilter] = useState<string>("");

  // 明细账 / 总账 / 序时账 / 多栏账筛选
  const [selectedAcctCode, setSelectedAcctCode] = useState("1002");
  const [acctSearch, setAcctSearch] = useState("");
  const [generalAcctCode, setGeneralAcctCode] = useState("");
  const [includeUnposted, setIncludeUnposted] = useState(false);
  const [chronoKeyword, setChronoKeyword] = useState("");
  const [multiColCode, setMultiColCode] = useState("");
  const [showAllCols, setShowAllCols] = useState(false);

  // 辅助核算筛选
  const [auxType, setAuxType] = useState<AuxType>("CUSTOMER");
  const [auxSubView, setAuxSubView] = useState<"balance" | "detail">("balance");
  const [auxItemId, setAuxItemId] = useState("");
  const [auxAcctCode, setAuxAcctCode] = useState("");

  // 查询数据
  const [tbData, setTbData] = useState<TrialBalanceLedgerResponse | null>(null);
  const [subData, setSubData] = useState<SubsidiaryLedgerResponse | null>(null);
  const [glData, setGlData] = useState<GeneralLedgerResponse | null>(null);
  const [chData, setChData] = useState<ChronologicalLedgerResponse | null>(null);
  const [mcData, setMcData] = useState<MultiColumnLedgerResponse | null>(null);
  const [abData, setAbData] = useState<AuxBalanceLedgerResponse | null>(null);
  const [adData, setAdData] = useState<SubsidiaryLedgerResponse | null>(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voucherId, setVoucherId] = useState<string | null>(null);

  // 初始化读取 URL 查询参数（避免 Next.js 15 useSearchParams Suspense 问题）
  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    const t = sp.get("tab") as LedgerTab | null;
    if (t && TABS.some((x) => x.key === t)) setTab(t);
    const pf = sp.get("period_from");
    const pt = sp.get("period_to");
    if (pf) setPeriodFrom(pf);
    if (pt) setPeriodTo(pt);
    const acct = sp.get("account");
    if (acct) setSelectedAcctCode(acct);
    const codes = sp.get("account_codes");
    if (codes) setAccountCodesFilter(codes);
    const at = sp.get("aux_type") as AuxType | null;
    if (at && AUX_TABS.some((x) => x.key === at)) setAuxType(at);
    const aid = sp.get("aux_id");
    if (aid) {
      setAuxItemId(aid);
      setAuxSubView("detail");
    }
    if (sp.get("from_report") === "1") setFromReport(true);
  }, []);

  // 加载期间、科目、辅助档案
  useEffect(() => {
    if (!activeBookId) {
      setPeriods([]);
      setAccounts([]);
      setAuxItemsList([]);
      return;
    }
    Promise.all([
      apiRequest<FiscalPeriodItem[]>(`/books/${activeBookId}/periods`),
      apiRequest<AccountItem[]>(`/books/${activeBookId}/accounts`),
      apiRequest<AuxItem[]>(`/books/${activeBookId}/aux-items`),
    ])
      .then(([pList, aList, auxList]) => {
        setPeriods(pList);
        setAccounts(aList);
        setAuxItemsList(auxList);
        const validPeriods = new Set(pList.map((p) => p.period));
        const validCodes = new Set(aList.map((a) => a.code));
        setPeriodFrom((prev) =>
          prev && (validPeriods.size === 0 || validPeriods.has(prev))
            ? prev
            : activeBookCurrentPeriod,
        );
        setPeriodTo((prev) =>
          prev && (validPeriods.size === 0 || validPeriods.has(prev))
            ? prev
            : activeBookCurrentPeriod,
        );
        setSelectedAcctCode((prev) => {
          if (prev && validCodes.has(prev)) return prev;
          return aList.find((a) => a.code === "1002")?.code ?? aList[0]?.code ?? "";
        });
        setMultiColCode((prev) => (prev && validCodes.has(prev) ? prev : ""));
        setGeneralAcctCode((prev) => (prev && validCodes.has(prev) ? prev : ""));
        setAccountCodesFilter((prev) => {
          if (!prev) return "";
          const kept = prev
            .split(",")
            .map((c) => c.trim())
            .filter((c) => validCodes.has(c));
          return kept.length > 0 ? kept.join(",") : "";
        });
        const validAuxIds = new Set(auxList.map((x) => x.id));
        setAuxItemId((prev) => {
          if (prev && !validAuxIds.has(prev)) {
            setAuxSubView("balance");
            return "";
          }
          return prev;
        });
      })
      .catch(() => {
        setPeriodFrom((prev) => prev || activeBookCurrentPeriod);
        setPeriodTo((prev) => prev || activeBookCurrentPeriod);
      });
  }, [activeBookId, activeBookCurrentPeriod]);

  const loadLedger = useCallback(async () => {
    if (!activeBookId || !periodFrom || !periodTo) return;
    setLoading(true);
    setError(null);
    try {
      const base = `/books/${activeBookId}/ledgers`;
      const range = `period_from=${encodeURIComponent(periodFrom)}&period_to=${encodeURIComponent(periodTo)}`;

      if (tab === "trial-balance") {
        const params = new URLSearchParams({ period_from: periodFrom, period_to: periodTo });
        if (showZero) params.set("show_zero", "true");
        if (accountCodesFilter) params.set("account_codes", accountCodesFilter);
        setTbData(
          await apiRequest<TrialBalanceLedgerResponse>(`${base}/trial-balance?${params}`),
        );
      } else if (tab === "subsidiary") {
        if (!selectedAcctCode) {
          setSubData(null);
          return;
        }
        setSubData(
          await apiRequest<SubsidiaryLedgerResponse>(
            `${base}/subsidiary?${range}&account_code=${encodeURIComponent(selectedAcctCode)}`,
          ),
        );
      } else if (tab === "general") {
        const params = new URLSearchParams({ period_from: periodFrom, period_to: periodTo });
        if (showZero) params.set("show_zero", "true");
        if (generalAcctCode.trim()) {
          params.set("account_code", generalAcctCode.trim());
        }
        setGlData(await apiRequest<GeneralLedgerResponse>(`${base}/general?${params}`));
      } else if (tab === "chronological") {
        const params = new URLSearchParams({
          period_from: periodFrom,
          period_to: periodTo,
          limit: "200",
        });
        if (includeUnposted) params.set("include_unposted", "true");
        if (chronoKeyword.trim()) params.set("keyword", chronoKeyword.trim());
        setChData(
          await apiRequest<ChronologicalLedgerResponse>(`${base}/chronological?${params}`),
        );
      } else if (tab === "multi-column") {
        const params = new URLSearchParams({ period_from: periodFrom, period_to: periodTo });
        if (multiColCode) params.set("account_code", multiColCode);
        if (showAllCols) params.set("show_all_columns", "true");
        const res = await apiRequest<MultiColumnLedgerResponse>(`${base}/multi-column?${params}`);
        setMcData(res);
        if (!multiColCode) setMultiColCode(res.account_code);
      } else {
        if (auxSubView === "balance") {
          const params = new URLSearchParams({
            aux_type: auxType,
            period_from: periodFrom,
            period_to: periodTo,
          });
          if (showZero) params.set("show_zero", "true");
          if (auxAcctCode.trim()) params.set("account_code", auxAcctCode.trim());
          setAbData(
            await apiRequest<AuxBalanceLedgerResponse>(`${base}/auxiliary-balance?${params}`),
          );
        } else if (auxItemId) {
          const params = new URLSearchParams({
            aux_type: auxType,
            aux_item_id: auxItemId,
            period_from: periodFrom,
            period_to: periodTo,
          });
          if (auxAcctCode.trim()) params.set("account_code", auxAcctCode.trim());
          setAdData(
            await apiRequest<SubsidiaryLedgerResponse>(`${base}/auxiliary-detail?${params}`),
          );
        } else {
          setAdData(null);
        }
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载账簿数据失败");
    } finally {
      setLoading(false);
    }
  }, [
    activeBookId,
    periodFrom,
    periodTo,
    tab,
    showZero,
    accountCodesFilter,
    selectedAcctCode,
    generalAcctCode,
    includeUnposted,
    chronoKeyword,
    multiColCode,
    showAllCols,
    auxSubView,
    auxType,
    auxItemId,
    auxAcctCode,
  ]);

  useEffect(() => {
    void loadLedger();
  }, [loadLedger]);

  const handleExportExcel = async () => {
    if (!activeBookId || !periodFrom || !periodTo) return;
    const exportType = tab === "auxiliary" ? "auxiliary-balance" : tab;
    const params = new URLSearchParams({
      ledger_type: exportType,
      period_from: periodFrom,
      period_to: periodTo,
    });
    if (showZero) params.set("show_zero", "true");
    if (tab === "trial-balance" && accountCodesFilter) {
      params.set("account_codes", accountCodesFilter);
    } else if (tab === "subsidiary" && selectedAcctCode) {
      params.set("account_code", selectedAcctCode);
    } else if (tab === "multi-column" && multiColCode) {
      params.set("account_code", multiColCode);
      if (showAllCols) params.set("show_all_columns", "true");
    } else if (tab === "chronological") {
      if (includeUnposted) params.set("include_unposted", "true");
      if (chronoKeyword.trim()) params.set("keyword", chronoKeyword.trim());
    } else if (tab === "general" && generalAcctCode.trim()) {
      params.set("account_code", generalAcctCode.trim());
    } else if (tab === "auxiliary") {
      params.set("aux_type", auxType);
      if (auxAcctCode.trim()) params.set("account_code", auxAcctCode.trim());
    }
    try {
      const { blob } = await apiFetchBlob(`/books/${activeBookId}/ledgers/export?${params}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${exportType}_${periodFrom}_${periodTo}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出账簿 Excel 失败");
    }
  };

  const drillToSubsidiary = (code: string, targetPeriod?: string) => {
    setSelectedAcctCode(code);
    if (targetPeriod) {
      setPeriodFrom(targetPeriod);
      setPeriodTo(targetPeriod);
    }
    setTab("subsidiary");
  };

  const filteredAccounts = useMemo(() => {
    const kw = acctSearch.trim().toLowerCase();
    if (!kw) return accounts;
    return accounts.filter(
      (a) => a.code.toLowerCase().includes(kw) || a.name.toLowerCase().includes(kw),
    );
  }, [accounts, acctSearch]);

  const currentAuxOptions = useMemo(
    () => auxItemsList.filter((x) => x.aux_type === auxType),
    [auxItemsList, auxType],
  );

  return (
    <AppShell>
      {!activeBook ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center">
          <div className="text-sm font-medium text-slate-700">尚未创建企业账套</div>
          <Link
            href="/setup"
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-700"
          >
            前往建账向导
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          {/* 顶栏 */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                {fromReport && (
                  <Link
                    href="/reports"
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-xs text-slate-600 hover:bg-slate-50"
                  >
                    <ArrowLeft className="h-3.5 w-3.5" />
                    返回财务报表
                  </Link>
                )}
                <h1 className="text-xl font-semibold text-slate-900">六大账簿查询</h1>
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                支持科目余额表 → 明细账 → 原始记账凭证逐级穿透，全量 Decimal 精度零误差汇总
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void handleExportExcel()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-xs hover:bg-emerald-700"
              >
                <FileSpreadsheet className="h-3.5 w-3.5" />
                导出 Excel
              </button>
            </div>
          </div>

          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {/* 账簿标签与期间控件 */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-1.5">
              {TABS.map((t) => (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => setTab(t.key)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    tab === t.key
                      ? "bg-emerald-600 text-white"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <select
                value={periodFrom}
                onChange={(e) => {
                  const v = e.target.value;
                  setPeriodFrom(v);
                  if (periodTo && v > periodTo) setPeriodTo(v);
                }}
                aria-label="起始期间"
                className="num rounded-lg border border-slate-200 bg-slate-50 px-2 py-1.5"
              >
                {periods.length === 0 && periodFrom && (
                  <option value={periodFrom}>{periodFrom}</option>
                )}
                {periods.map((p) => (
                  <option key={p.id} value={p.period}>
                    {p.period}
                  </option>
                ))}
              </select>
              <span className="text-slate-400">至</span>
              <select
                value={periodTo}
                onChange={(e) => {
                  const v = e.target.value;
                  setPeriodTo(v);
                  if (periodFrom && v < periodFrom) setPeriodFrom(v);
                }}
                aria-label="截止期间"
                className="num rounded-lg border border-slate-200 bg-slate-50 px-2 py-1.5"
              >
                {periods.length === 0 && periodTo && <option value={periodTo}>{periodTo}</option>}
                {periods.map((p) => (
                  <option key={p.id} value={p.period}>
                    {p.period}
                  </option>
                ))}
              </select>
              {(tab === "trial-balance" || tab === "general" || tab === "auxiliary") && (
                <label className="ml-1 flex cursor-pointer items-center gap-1.5 text-slate-600">
                  <input
                    type="checkbox"
                    checked={showZero}
                    onChange={(e) => setShowZero(e.target.checked)}
                  />
                  <span>显示零余额</span>
                </label>
              )}
              <button
                type="button"
                onClick={() => void loadLedger()}
                disabled={loading}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-slate-600 hover:bg-slate-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                刷新
              </button>
            </div>
          </div>

          {/* 1. 科目余额表 */}
          {tab === "trial-balance" && (
            <div className="space-y-2">
              {accountCodesFilter && (
                <div className="flex items-center gap-2 text-xs text-slate-600">
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-teal-50 px-3 py-1 font-medium text-teal-700 ring-1 ring-teal-600/20">
                    穿透筛选科目：{accountCodesFilter}
                    <button
                      type="button"
                      onClick={() => setAccountCodesFilter("")}
                      className="rounded-full hover:bg-teal-100"
                      aria-label="清除科目筛选"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </span>
                </div>
              )}
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[960px] border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                        <th className="px-3 py-2 text-left font-medium">科目编码</th>
                        <th className="px-3 py-2 text-left font-medium">科目名称</th>
                        <th className="px-2.5 py-2 text-right font-medium">期初借方</th>
                        <th className="px-2.5 py-2 text-right font-medium">期初贷方</th>
                        <th className="px-2.5 py-2 text-right font-medium">本期借方</th>
                        <th className="px-2.5 py-2 text-right font-medium">本期贷方</th>
                        <th className="px-2.5 py-2 text-right font-medium">期末借方</th>
                        <th className="px-2.5 py-2 text-right font-medium">期末贷方</th>
                        <th className="px-2.5 py-2 text-right font-medium">本年累计借方</th>
                        <th className="px-2.5 py-2 text-right font-medium">本年累计贷方</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {loading ? (
                        <tr>
                          <td colSpan={10} className="py-10 text-center text-slate-400">
                            正在加载科目余额表…
                          </td>
                        </tr>
                      ) : !tbData || tbData.rows.length === 0 ? (
                        <tr>
                          <td colSpan={10} className="py-10 text-center text-slate-400">
                            当前期间暂无发生额或余额记录
                          </td>
                        </tr>
                      ) : (
                        tbData.rows.map((r) => (
                          <tr
                            key={r.account_id}
                            className={`cursor-pointer transition hover:bg-slate-50 ${
                              !r.is_leaf ? "bg-slate-50/50 font-semibold text-slate-900" : ""
                            }`}
                            onClick={() => drillToSubsidiary(r.code)}
                          >
                            <td className="num px-3 py-2 font-mono text-teal-700">{r.code}</td>
                            <td className="px-3 py-2">
                              <span style={{ paddingLeft: `${Math.max(0, r.level - 1) * 16}px` }}>
                                {r.name}
                              </span>
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.opening_debit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.opening_credit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.period_debit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.period_credit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.ending_debit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.ending_credit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono text-slate-600">
                              {formatMoneyStr(r.ytd_debit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono text-slate-600">
                              {formatMoneyStr(r.ytd_credit, true)}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                    {tbData && (
                      <tfoot className="sticky bottom-0 border-t border-slate-300 bg-slate-50 font-semibold text-slate-900">
                        <tr>
                          <td colSpan={2} className="px-3 py-2.5">
                            <span className="inline-flex items-center gap-1.5">
                              合计（仅末级科目）
                              {tbData.is_ending_balanced ? (
                                <span className="inline-flex items-center gap-0.5 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] text-emerald-700 ring-1 ring-emerald-600/20">
                                  <CheckCircle2 className="h-3 w-3" />
                                  平衡
                                </span>
                              ) : (
                                <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[10px] text-rose-700">
                                  不平
                                </span>
                              )}
                            </span>
                          </td>
                          <td className="num px-2.5 py-2.5 text-right font-mono">
                            {formatMoneyStr(tbData.total_opening_debit)}
                          </td>
                          <td className="num px-2.5 py-2.5 text-right font-mono">
                            {formatMoneyStr(tbData.total_opening_credit)}
                          </td>
                          <td className="num px-2.5 py-2.5 text-right font-mono">
                            {formatMoneyStr(tbData.total_period_debit)}
                          </td>
                          <td className="num px-2.5 py-2.5 text-right font-mono">
                            {formatMoneyStr(tbData.total_period_credit)}
                          </td>
                          <td className="num px-2.5 py-2.5 text-right font-mono">
                            {formatMoneyStr(tbData.total_ending_debit)}
                          </td>
                          <td className="num px-2.5 py-2.5 text-right font-mono">
                            {formatMoneyStr(tbData.total_ending_credit)}
                          </td>
                          <td className="num px-2.5 py-2.5 text-right font-mono">
                            {formatMoneyStr(tbData.total_ytd_debit)}
                          </td>
                          <td className="num px-2.5 py-2.5 text-right font-mono">
                            {formatMoneyStr(tbData.total_ytd_credit)}
                          </td>
                        </tr>
                      </tfoot>
                    )}
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* 2. 明细账 */}
          {tab === "subsidiary" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs">
                <div className="relative">
                  <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                  <input
                    value={acctSearch}
                    onChange={(e) => setAcctSearch(e.target.value)}
                    placeholder="过滤科目编码/名称…"
                    className="w-44 rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-2.5 focus:border-teal-600 focus:bg-white focus:outline-none"
                  />
                </div>
                <select
                  value={selectedAcctCode}
                  onChange={(e) => setSelectedAcctCode(e.target.value)}
                  aria-label="选择明细账科目"
                  className="min-w-[260px] rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
                >
                  {filteredAccounts.map((a) => (
                    <option key={a.id} value={a.code}>
                      {a.code} {a.name} {a.is_leaf ? "" : "(汇总父级)"}
                    </option>
                  ))}
                </select>
                {subData && (
                  <span className="num ml-auto text-slate-500">
                    期末余额：{subData.ending_direction} ¥{formatMoneyStr(subData.ending_balance)}
                  </span>
                )}
              </div>
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                <table className="w-full min-w-[780px] border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                      <th className="px-3 py-2 text-left font-medium">日期</th>
                      <th className="px-3 py-2 text-left font-medium">凭证号</th>
                      <th className="px-3 py-2 text-left font-medium">摘要</th>
                      <th className="px-3 py-2 text-right font-medium">借方金额</th>
                      <th className="px-3 py-2 text-right font-medium">贷方金额</th>
                      <th className="w-12 px-2 py-2 text-center font-medium">方向</th>
                      <th className="px-3 py-2 text-right font-medium">余额</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {loading || !subData ? (
                      <tr>
                        <td colSpan={7} className="py-10 text-center text-slate-400">
                          {loading ? "正在加载明细账…" : "请选择会计科目"}
                        </td>
                      </tr>
                    ) : (
                      subData.rows.map((r, idx) => {
                        const isSubtotal =
                          r.row_type === "PERIOD_SUBTOTAL" || r.row_type === "YTD_SUBTOTAL";
                        const clickable = Boolean(r.voucher_id);
                        return (
                          <tr
                            key={`${r.row_type}-${idx}`}
                            className={`${
                              isSubtotal
                                ? "bg-slate-50 font-semibold text-slate-800"
                                : clickable
                                  ? "cursor-pointer hover:bg-slate-50"
                                  : "text-slate-600"
                            }`}
                            onClick={() => {
                              if (r.voucher_id) setVoucherId(r.voucher_id);
                            }}
                          >
                            <td className="num px-3 py-2 font-mono text-slate-600">
                              {r.voucher_date ?? r.period}
                            </td>
                            <td className="num px-3 py-2 font-mono font-medium text-teal-700">
                              {r.voucher_no_display ?? "-"}
                            </td>
                            <td className="px-3 py-2">
                              <span>{r.summary}</span>
                              {r.aux_display.length > 0 && (
                                <span className="ml-2 rounded bg-teal-50 px-1.5 py-0.5 text-[10px] text-teal-700">
                                  {r.aux_display.map((d) => d.name).join(" / ")}
                                </span>
                              )}
                            </td>
                            <td className="num px-3 py-2 text-right font-mono">
                              {formatMoneyStr(r.debit_amount, !isSubtotal)}
                            </td>
                            <td className="num px-3 py-2 text-right font-mono">
                              {formatMoneyStr(r.credit_amount, !isSubtotal)}
                            </td>
                            <td className="px-2 py-2 text-center text-slate-500">{r.direction}</td>
                            <td className="num px-3 py-2 text-right font-mono">
                              {formatMoneyStr(r.balance)}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* 3. 总账 */}
          {tab === "general" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs">
                <span className="text-slate-500">筛选科目：</span>
                <input
                  value={generalAcctCode}
                  onChange={(e) => setGeneralAcctCode(e.target.value)}
                  placeholder="输入一级科目编码，留空查全部"
                  className="num w-56 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 focus:border-teal-600 focus:bg-white focus:outline-none"
                />
                {generalAcctCode && (
                  <button
                    type="button"
                    onClick={() => setGeneralAcctCode("")}
                    className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-slate-600 hover:bg-slate-50"
                  >
                    <X className="h-3 w-3" />
                    清除
                  </button>
                )}
              </div>
              {loading || !glData ? (
                <div className="rounded-xl border border-slate-200 bg-white py-10 text-center text-xs text-slate-400">
                  {loading ? "正在加载总账…" : "暂无数据"}
                </div>
              ) : glData.accounts.length === 0 ? (
                <div className="rounded-xl border border-slate-200 bg-white py-10 text-center text-xs text-slate-400">
                  当前区间暂无有发生或余额的一级科目
                </div>
              ) : (
                glData.accounts.map((blk) => (
                  <div
                    key={blk.account_id}
                    className="overflow-hidden rounded-xl border border-slate-200 bg-white"
                  >
                    <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-2 text-xs font-semibold text-slate-900">
                      <span>
                        <span className="num font-mono text-teal-700">{blk.code}</span> {blk.name}
                      </span>
                      <button
                        type="button"
                        onClick={() => drillToSubsidiary(blk.code)}
                        className="text-[11px] font-medium text-teal-700 hover:underline"
                      >
                        穿透至明细账 →
                      </button>
                    </div>
                    <table className="w-full border-collapse text-xs">
                      <thead>
                        <tr className="border-b border-slate-100 text-slate-500">
                          <th className="px-4 py-1.5 text-left font-medium">期间/摘要</th>
                          <th className="w-36 px-3 py-1.5 text-right font-medium">借方金额</th>
                          <th className="w-36 px-3 py-1.5 text-right font-medium">贷方金额</th>
                          <th className="w-12 px-2 py-1.5 text-center font-medium">方向</th>
                          <th className="w-36 px-4 py-1.5 text-right font-medium">余额</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {blk.rows.map((r, i) => (
                          <tr
                            key={i}
                            className={`cursor-pointer hover:bg-slate-50 ${
                              r.row_type === "YTD_SUBTOTAL" ? "bg-slate-50/50 font-semibold" : ""
                            }`}
                            onClick={() => drillToSubsidiary(blk.code, r.period)}
                          >
                            <td className="px-4 py-2">{r.label}</td>
                            <td className="num px-3 py-2 text-right font-mono">
                              {formatMoneyStr(r.debit_amount, r.row_type === "OPENING")}
                            </td>
                            <td className="num px-3 py-2 text-right font-mono">
                              {formatMoneyStr(r.credit_amount, r.row_type === "OPENING")}
                            </td>
                            <td className="px-2 py-2 text-center text-slate-500">{r.direction}</td>
                            <td className="num px-4 py-2 text-right font-mono">
                              {formatMoneyStr(r.balance)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ))
              )}
            </div>
          )}

          {/* 4. 序时账 */}
          {tab === "chronological" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs">
                <div className="relative">
                  <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                  <input
                    value={chronoKeyword}
                    onChange={(e) => setChronoKeyword(e.target.value)}
                    placeholder="搜索摘要、科目编码或名称…"
                    className="w-60 rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-2.5 focus:border-teal-600 focus:bg-white focus:outline-none"
                  />
                </div>
                <label className="flex cursor-pointer items-center gap-1.5 text-slate-600">
                  <input
                    type="checkbox"
                    checked={includeUnposted}
                    onChange={(e) => setIncludeUnposted(e.target.checked)}
                  />
                  <span>包含未过账凭证</span>
                </label>
                {chData && (
                  <span className="num ml-auto text-slate-500">共 {chData.total} 条分录</span>
                )}
              </div>
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                <table className="w-full min-w-[820px] border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                      <th className="px-3 py-2 text-left font-medium">日期</th>
                      <th className="px-3 py-2 text-left font-medium">凭证号</th>
                      <th className="px-3 py-2 text-left font-medium">科目</th>
                      <th className="px-3 py-2 text-left font-medium">摘要</th>
                      <th className="px-3 py-2 text-right font-medium">借方金额</th>
                      <th className="px-3 py-2 text-right font-medium">贷方金额</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {loading || !chData ? (
                      <tr>
                        <td colSpan={6} className="py-10 text-center text-slate-400">
                          正在加载序时账…
                        </td>
                      </tr>
                    ) : chData.items.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="py-10 text-center text-slate-400">
                          当前筛选条件下无凭证分录
                        </td>
                      </tr>
                    ) : (
                      chData.items.map((item) => (
                        <tr
                          key={item.line_id}
                          className="cursor-pointer hover:bg-slate-50"
                          onClick={() => setVoucherId(item.voucher_id)}
                        >
                          <td className="num px-3 py-2 font-mono text-slate-600">
                            {item.voucher_date}
                          </td>
                          <td className="num px-3 py-2 font-mono font-medium text-teal-700">
                            {item.voucher_no_display}
                          </td>
                          <td className="px-3 py-2">
                            <span className="num font-mono text-slate-500">
                              {item.account_code}
                            </span>{" "}
                            {item.account_name}
                          </td>
                          <td className="max-w-xs truncate px-3 py-2 text-slate-800">
                            {item.summary}
                          </td>
                          <td className="num px-3 py-2 text-right font-mono">
                            {formatMoneyStr(item.debit_amount, true)}
                          </td>
                          <td className="num px-3 py-2 text-right font-mono">
                            {formatMoneyStr(item.credit_amount, true)}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                  {chData && chData.items.length > 0 && (
                    <tfoot className="border-t border-slate-300 bg-slate-50 font-semibold">
                      <tr>
                        <td colSpan={4} className="px-3 py-2">
                          合计
                        </td>
                        <td className="num px-3 py-2 text-right font-mono">
                          {formatMoneyStr(chData.sum_debit)}
                        </td>
                        <td className="num px-3 py-2 text-right font-mono">
                          {formatMoneyStr(chData.sum_credit)}
                        </td>
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
            </div>
          )}

          {/* 5. 多栏账 */}
          {tab === "multi-column" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs">
                <select
                  value={multiColCode}
                  onChange={(e) => setMultiColCode(e.target.value)}
                  aria-label="选择多栏账父级科目"
                  className="min-w-[220px] rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
                >
                  {(mcData?.available_parents ?? []).map((p) => (
                    <option key={p.id} value={p.code}>
                      {p.code} {p.name}
                    </option>
                  ))}
                </select>
                <label className="flex cursor-pointer items-center gap-1.5 text-slate-600">
                  <input
                    type="checkbox"
                    checked={showAllCols}
                    onChange={(e) => setShowAllCols(e.target.checked)}
                  />
                  <span>显示全部子科目专栏</span>
                </label>
              </div>
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[900px] border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                        <th className="px-3 py-2 text-left font-medium">日期</th>
                        <th className="px-3 py-2 text-left font-medium">凭证号</th>
                        <th className="px-3 py-2 text-left font-medium">摘要</th>
                        <th className="px-2.5 py-2 text-right font-medium">借方</th>
                        <th className="px-2.5 py-2 text-right font-medium">贷方</th>
                        <th className="w-10 px-2 py-2 text-center font-medium">方向</th>
                        <th className="px-2.5 py-2 text-right font-medium">余额</th>
                        {(mcData?.columns ?? []).map((col) => (
                          <th
                            key={col.code}
                            className="border-l border-slate-200 px-2.5 py-2 text-right font-medium"
                          >
                            {col.name}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {loading || !mcData ? (
                        <tr>
                          <td
                            colSpan={7 + (mcData?.columns.length ?? 0)}
                            className="py-10 text-center text-slate-400"
                          >
                            正在加载多栏账…
                          </td>
                        </tr>
                      ) : (
                        mcData.rows.map((r, i) => {
                          const isSub =
                            r.row_type === "PERIOD_SUBTOTAL" || r.row_type === "YTD_SUBTOTAL";
                          return (
                            <tr
                              key={i}
                              className={`${
                                isSub
                                  ? "bg-slate-50 font-semibold"
                                  : r.voucher_id
                                    ? "cursor-pointer hover:bg-slate-50"
                                    : ""
                              }`}
                              onClick={() => {
                                if (r.voucher_id) setVoucherId(r.voucher_id);
                              }}
                            >
                              <td className="num px-3 py-2 font-mono text-slate-600">
                                {r.voucher_date ?? r.period}
                              </td>
                              <td className="num px-3 py-2 font-mono font-medium text-teal-700">
                                {r.voucher_no_display ?? "-"}
                              </td>
                              <td className="px-3 py-2">{r.summary}</td>
                              <td className="num px-2.5 py-2 text-right font-mono">
                                {formatMoneyStr(r.debit_amount, !isSub)}
                              </td>
                              <td className="num px-2.5 py-2 text-right font-mono">
                                {formatMoneyStr(r.credit_amount, !isSub)}
                              </td>
                              <td className="px-2 py-2 text-center text-slate-500">
                                {r.direction}
                              </td>
                              <td className="num px-2.5 py-2 text-right font-mono">
                                {formatMoneyStr(r.balance)}
                              </td>
                              {mcData.columns.map((col) => (
                                <td
                                  key={col.code}
                                  className="num border-l border-slate-100 px-2.5 py-2 text-right font-mono"
                                >
                                  {formatMoneyStr(r.column_amounts[col.code] ?? "0.00", !isSub)}
                                </td>
                              ))}
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* 6. 辅助核算余额表 / 明细账 */}
          {tab === "auxiliary" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs">
                <div className="flex flex-wrap items-center gap-1.5">
                  {AUX_TABS.map((at) => (
                    <button
                      key={at.key}
                      type="button"
                      onClick={() => {
                        setAuxType(at.key);
                        setAuxItemId("");
                        setAuxSubView("balance");
                      }}
                      className={`rounded-md px-2.5 py-1 font-medium transition ${
                        auxType === at.key
                          ? "bg-teal-600 text-white"
                          : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                      }`}
                    >
                      {at.label}
                    </button>
                  ))}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={auxAcctCode}
                    onChange={(e) => setAuxAcctCode(e.target.value)}
                    placeholder="限定科目编码（可选）"
                    className="num w-36 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
                  />
                  <div className="flex rounded-lg border border-slate-200 bg-slate-50 p-0.5">
                    <button
                      type="button"
                      onClick={() => setAuxSubView("balance")}
                      className={`rounded px-2.5 py-1 ${
                        auxSubView === "balance"
                          ? "bg-white font-medium text-teal-700 shadow-xs"
                          : "text-slate-500"
                      }`}
                    >
                      辅助余额表
                    </button>
                    <button
                      type="button"
                      onClick={() => setAuxSubView("detail")}
                      className={`rounded px-2.5 py-1 ${
                        auxSubView === "detail"
                          ? "bg-white font-medium text-teal-700 shadow-xs"
                          : "text-slate-500"
                      }`}
                    >
                      辅助明细账
                    </button>
                  </div>
                </div>
              </div>

              {auxSubView === "detail" && (
                <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs">
                  <span className="text-slate-500">选择辅助档案：</span>
                  <select
                    value={auxItemId}
                    onChange={(e) => setAuxItemId(e.target.value)}
                    aria-label="选择辅助核算档案"
                    className="min-w-[220px] rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
                  >
                    <option value="">-- 请选择 --</option>
                    {currentAuxOptions.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.code} {item.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {auxSubView === "balance" ? (
                <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                  <table className="w-full min-w-[820px] border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                        <th className="px-3 py-2 text-left font-medium">辅助编码/名称</th>
                        <th className="px-3 py-2 text-left font-medium">核算科目</th>
                        <th className="px-2.5 py-2 text-right font-medium">期初借方</th>
                        <th className="px-2.5 py-2 text-right font-medium">期初贷方</th>
                        <th className="px-2.5 py-2 text-right font-medium">本期借方</th>
                        <th className="px-2.5 py-2 text-right font-medium">本期贷方</th>
                        <th className="px-2.5 py-2 text-right font-medium">期末借方</th>
                        <th className="px-2.5 py-2 text-right font-medium">期末贷方</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {loading || !abData ? (
                        <tr>
                          <td colSpan={8} className="py-10 text-center text-slate-400">
                            正在加载辅助核算余额表…
                          </td>
                        </tr>
                      ) : abData.rows.length === 0 ? (
                        <tr>
                          <td colSpan={8} className="py-10 text-center text-slate-400">
                            当前维度暂无已过账辅助核算记录
                          </td>
                        </tr>
                      ) : (
                        abData.rows.map((r) => (
                          <tr
                            key={`${r.aux_item_id}-${r.account_id}`}
                            className="cursor-pointer hover:bg-slate-50"
                            onClick={() => {
                              setAuxItemId(r.aux_item_id);
                              setAuxAcctCode(r.account_code);
                              setAuxSubView("detail");
                            }}
                          >
                            <td className="px-3 py-2 font-medium text-teal-700">
                              <span className="num font-mono text-slate-500">{r.aux_code}</span>{" "}
                              {r.aux_name}
                            </td>
                            <td className="px-3 py-2">
                              <span className="num font-mono text-slate-500">{r.account_code}</span>{" "}
                              {r.account_name}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.opening_debit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.opening_credit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.period_debit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.period_credit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.ending_debit, true)}
                            </td>
                            <td className="num px-2.5 py-2 text-right font-mono">
                              {formatMoneyStr(r.ending_credit, true)}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                  <table className="w-full min-w-[760px] border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                        <th className="px-3 py-2 text-left font-medium">日期</th>
                        <th className="px-3 py-2 text-left font-medium">凭证号</th>
                        <th className="px-3 py-2 text-left font-medium">科目</th>
                        <th className="px-3 py-2 text-left font-medium">摘要</th>
                        <th className="px-3 py-2 text-right font-medium">借方</th>
                        <th className="px-3 py-2 text-right font-medium">贷方</th>
                        <th className="w-12 px-2 py-2 text-center font-medium">方向</th>
                        <th className="px-3 py-2 text-right font-medium">余额</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {!auxItemId ? (
                        <tr>
                          <td colSpan={8} className="py-10 text-center text-slate-400">
                            请先选择具体辅助档案或从辅助余额表点击穿透
                          </td>
                        </tr>
                      ) : loading || !adData ? (
                        <tr>
                          <td colSpan={8} className="py-10 text-center text-slate-400">
                            正在加载辅助明细账…
                          </td>
                        </tr>
                      ) : (
                        adData.rows.map((r, i) => {
                          const isSub =
                            r.row_type === "PERIOD_SUBTOTAL" || r.row_type === "YTD_SUBTOTAL";
                          return (
                            <tr
                              key={i}
                              className={`${
                                isSub
                                  ? "bg-slate-50 font-semibold"
                                  : r.voucher_id
                                    ? "cursor-pointer hover:bg-slate-50"
                                    : ""
                              }`}
                              onClick={() => {
                                if (r.voucher_id) setVoucherId(r.voucher_id);
                              }}
                            >
                              <td className="num px-3 py-2 font-mono text-slate-600">
                                {r.voucher_date ?? r.period}
                              </td>
                              <td className="num px-3 py-2 font-mono font-medium text-teal-700">
                                {r.voucher_no_display ?? "-"}
                              </td>
                              <td className="px-3 py-2 text-slate-600">
                                {r.account_code ? `${r.account_code} ${r.account_name}` : "-"}
                              </td>
                              <td className="px-3 py-2">{r.summary}</td>
                              <td className="num px-3 py-2 text-right font-mono">
                                {formatMoneyStr(r.debit_amount, !isSub)}
                              </td>
                              <td className="num px-3 py-2 text-right font-mono">
                                {formatMoneyStr(r.credit_amount, !isSub)}
                              </td>
                              <td className="px-2 py-2 text-center text-slate-500">
                                {r.direction}
                              </td>
                              <td className="num px-3 py-2 text-right font-mono">
                                {formatMoneyStr(r.balance)}
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <VoucherDetailDrawer
        open={voucherId !== null}
        voucherId={voucherId}
        onClose={() => setVoucherId(null)}
      />
    </AppShell>
  );
}
