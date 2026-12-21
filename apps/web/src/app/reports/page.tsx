"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  FileSpreadsheet,
  Printer,
  RefreshCw,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
import {
  ApiError,
  apiFetchBlob,
  apiRequest,
  type BalanceSheetLine,
  type BalanceSheetResponse,
  type CashFlowDrilldownResponse,
  type CashFlowStatementResponse,
  type FiscalPeriodItem,
  type IncomeStatementResponse,
  type ReportPeriodType,
  type ReportReconciliationResponse,
  type StatementPeriodLine,
  type TrialBalanceLedgerResponse,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMoneyStr } from "@/lib/money";

type ReportTab = "BALANCE_SHEET" | "INCOME_STATEMENT" | "CASH_FLOW";

const TAB_META: { key: ReportTab; label: string }[] = [
  { key: "BALANCE_SHEET", label: "资产负债表" },
  { key: "INCOME_STATEMENT", label: "利润表" },
  { key: "CASH_FLOW", label: "现金流量表" },
];

export default function ReportsPage() {
  const { activeBook } = useAuth();
  const activeBookId = activeBook?.id ?? null;
  const activeBookCurrentPeriod = activeBook?.current_period ?? "";

  const [tab, setTab] = useState<ReportTab>("BALANCE_SHEET");
  const [periods, setPeriods] = useState<FiscalPeriodItem[]>([]);
  const [period, setPeriod] = useState("");
  const [periodType, setPeriodType] = useState<ReportPeriodType>("MONTH");

  const [bs, setBs] = useState<BalanceSheetResponse | null>(null);
  const [inc, setInc] = useState<IncomeStatementResponse | null>(null);
  const [cf, setCf] = useState<CashFlowStatementResponse | null>(null);
  const [recon, setRecon] = useState<ReportReconciliationResponse | null>(null);
  const [reconOpen, setReconOpen] = useState(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [printHtml, setPrintHtml] = useState<string | null>(null);

  // 资产负债表/利润表穿透抽屉（科目余额拆解）
  const [acctDrillOpen, setAcctDrillOpen] = useState(false);
  const [acctDrillTitle, setAcctDrillTitle] = useState("");
  const [acctDrillCodes, setAcctDrillCodes] = useState<string[]>([]);
  const [acctDrillPeriodFrom, setAcctDrillPeriodFrom] = useState("");
  const [acctDrillData, setAcctDrillData] = useState<TrialBalanceLedgerResponse | null>(null);
  const [acctDrillLoading, setAcctDrillLoading] = useState(false);

  // 现金流量表穿透抽屉
  const [cfDrillOpen, setCfDrillOpen] = useState(false);
  const [cfDrillData, setCfDrillData] = useState<CashFlowDrilldownResponse | null>(null);
  const [cfDrillLoading, setCfDrillLoading] = useState(false);

  // 原始凭证穿透抽屉
  const [voucherId, setVoucherId] = useState<string | null>(null);

  useEffect(() => {
    if (!activeBookId) {
      setPeriods([]);
      setPeriod("");
      return;
    }
    apiRequest<FiscalPeriodItem[]>(`/books/${activeBookId}/periods`)
      .then((list) => {
        setPeriods(list);
        setPeriod((prev) =>
          prev && list.some((p) => p.period === prev) ? prev : activeBookCurrentPeriod,
        );
      })
      .catch(() => {
        setPeriod((prev) => prev || activeBookCurrentPeriod);
      });
  }, [activeBookId, activeBookCurrentPeriod]);

  const loadReports = useCallback(async () => {
    if (!activeBookId || !period) return;
    setLoading(true);
    setError(null);
    try {
      const [bsRes, incRes, cfRes, reconRes] = await Promise.all([
        apiRequest<BalanceSheetResponse>(
          `/books/${activeBookId}/reports/balance-sheet?period=${encodeURIComponent(period)}`,
        ),
        apiRequest<IncomeStatementResponse>(
          `/books/${activeBookId}/reports/income-statement?period=${encodeURIComponent(period)}&period_type=${periodType}`,
        ),
        apiRequest<CashFlowStatementResponse>(
          `/books/${activeBookId}/reports/cash-flow?period=${encodeURIComponent(period)}&period_type=${periodType}`,
        ),
        apiRequest<ReportReconciliationResponse>(
          `/books/${activeBookId}/reports/reconciliation?period=${encodeURIComponent(period)}`,
        ),
      ]);
      setBs(bsRes);
      setInc(incRes);
      setCf(cfRes);
      setRecon(reconRes);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载财务报表失败");
    } finally {
      setLoading(false);
    }
  }, [activeBookId, period, periodType]);

  useEffect(() => {
    void loadReports();
  }, [loadReports]);

  const openAccountDrill = async (label: string, codes: string[]) => {
    if (!activeBookId || !period || codes.length === 0) return;
    const pFrom = tab === "BALANCE_SHEET" ? period : `${period.slice(0, 4)}-01`;
    setAcctDrillTitle(label);
    setAcctDrillCodes(codes);
    setAcctDrillPeriodFrom(pFrom);
    setAcctDrillOpen(true);
    setAcctDrillLoading(true);
    try {
      const data = await apiRequest<TrialBalanceLedgerResponse>(
        `/books/${activeBookId}/ledgers/trial-balance?period_from=${encodeURIComponent(pFrom)}&period_to=${encodeURIComponent(period)}&account_codes=${encodeURIComponent(codes.join(","))}&show_zero=true`,
      );
      setAcctDrillData(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "穿透科目余额失败");
      setAcctDrillOpen(false);
    } finally {
      setAcctDrillLoading(false);
    }
  };

  const openCashFlowDrill = async (ln: StatementPeriodLine) => {
    if (!activeBookId || !period || ln.cf_buckets.length === 0) return;
    setCfDrillOpen(true);
    setCfDrillLoading(true);
    try {
      const data = await apiRequest<CashFlowDrilldownResponse>(
        `/books/${activeBookId}/reports/cash-flow/drilldown?period=${encodeURIComponent(period)}&line_no=${ln.line_no}&period_type=${periodType}`,
      );
      setCfDrillData(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "穿透现金流明细失败");
      setCfDrillOpen(false);
    } finally {
      setCfDrillLoading(false);
    }
  };

  const handleExport = async (
    reportType: "ALL" | ReportTab,
    format: "xlsx" | "pdf" | "html",
  ) => {
    if (!activeBookId || !period) return;
    setError(null);
    try {
      const url = `/books/${activeBookId}/reports/export?period=${encodeURIComponent(period)}&report_type=${reportType}&period_type=${periodType}&format=${format}`;
      const { blob } = await apiFetchBlob(url);
      if (format === "html") {
        setPrintHtml(await blob.text());
        return;
      }
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = `财务报表_${period}_${reportType}.${format}`;
      a.click();
      URL.revokeObjectURL(objUrl);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出报表失败");
    }
  };

  const renderBsSideCell = (
    line: BalanceSheetLine | undefined,
    isLeft: boolean,
  ) => {
    if (!line) {
      return (
        <>
          <td className="border-r border-slate-100 px-3 py-2" />
          <td className="border-r border-slate-100 px-2 py-2" />
          <td className="border-r border-slate-100 px-3 py-2" />
          <td className={`${isLeft ? "border-r border-slate-300" : ""} px-3 py-2`} />
        </>
      );
    }
    const clickable = line.account_codes.length > 0;
    const rowCls = line.is_total
      ? "bg-emerald-50/70 font-semibold text-slate-900"
      : line.is_subtotal
        ? "bg-slate-50 font-semibold text-slate-800"
        : "text-slate-800";
    return (
      <>
        <td className={`border-r border-slate-100 px-3 py-2 ${rowCls}`} title={line.formula}>
          {clickable ? (
            <button
              type="button"
              onClick={() => void openAccountDrill(line.label, line.account_codes)}
              className="text-left text-teal-700 hover:text-teal-900 hover:underline"
            >
              {line.label}
            </button>
          ) : (
            <span>{line.label}</span>
          )}
        </td>
        <td className={`num border-r border-slate-100 px-2 py-2 text-center text-slate-500 ${rowCls}`}>
          {line.line_no}
        </td>
        <td className={`num border-r border-slate-100 px-3 py-2 text-right font-mono ${rowCls}`}>
          {formatMoneyStr(line.ending_amount)}
        </td>
        <td
          className={`num px-3 py-2 text-right font-mono ${
            isLeft ? "border-r border-slate-300" : ""
          } ${rowCls}`}
        >
          {formatMoneyStr(line.beginning_amount)}
        </td>
      </>
    );
  };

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
              <h1 className="text-xl font-semibold text-slate-900">三大财务报表</h1>
              <p className="mt-0.5 text-xs text-slate-500">
                {activeBook.accounting_standard === "SMALL_ENTERPRISE"
                  ? "《小企业会计准则》（财会〔2011〕17号）"
                  : "《企业会计准则》"}{" "}
                · 点击任意取数行次即可逐级穿透至科目余额表、明细账与原始记账凭证
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void handleExport("ALL", "html")}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Printer className="h-3.5 w-3.5" />
                预览套打
              </button>
              <button
                type="button"
                onClick={() => void handleExport("ALL", "pdf")}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Download className="h-3.5 w-3.5" />
                下载 PDF
              </button>
              <button
                type="button"
                onClick={() => void handleExport(tab, "xlsx")}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <FileSpreadsheet className="h-3.5 w-3.5" />
                导出当前表 Excel
              </button>
              <button
                type="button"
                onClick={() => void handleExport("ALL", "xlsx")}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white shadow-xs hover:bg-emerald-700"
              >
                <FileSpreadsheet className="h-3.5 w-3.5" />
                导出三表 Excel
              </button>
            </div>
          </div>

          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {/* 勾稽校验横幅 */}
          {recon && (
            <div
              className={`rounded-xl border ${
                recon.all_passed
                  ? "border-emerald-200 bg-emerald-50/70"
                  : "border-rose-200 bg-rose-50/80"
              }`}
            >
              <button
                type="button"
                onClick={() => setReconOpen((prev) => !prev)}
                className="flex w-full flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-left text-xs"
              >
                <span className="flex items-center gap-2 font-medium text-slate-900">
                  {recon.all_passed ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  ) : (
                    <AlertCircle className="h-4 w-4 text-rose-600" />
                  )}
                  <span>
                    表内/表间四项勾稽校验（{recon.period}）：
                    {recon.all_passed ? "全部通过（0.00 误差）" : "存在差异，请展开排查"}
                  </span>
                </span>
                <span className="flex items-center gap-2">
                  {recon.checks.map((ck) => (
                    <span
                      key={ck.code}
                      className={`hidden rounded-full px-2 py-0.5 text-[10px] font-medium md:inline ${
                        ck.passed
                          ? "bg-white text-emerald-700 ring-1 ring-emerald-600/20"
                          : "bg-white text-rose-700 ring-1 ring-rose-600/20"
                      }`}
                    >
                      {ck.passed ? "✓" : "✗"} 差额 {ck.diff}
                    </span>
                  ))}
                  {reconOpen ? (
                    <ChevronDown className="h-4 w-4 text-slate-500" />
                  ) : (
                    <ChevronRight className="h-4 w-4 text-slate-500" />
                  )}
                </span>
              </button>
              {reconOpen && (
                <div className="border-t border-slate-200/70 bg-white px-4 py-3">
                  <table className="w-full border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 text-slate-500">
                        <th className="py-1.5 text-left font-medium">校验项</th>
                        <th className="py-1.5 text-left font-medium">左端</th>
                        <th className="py-1.5 text-right font-medium">左端金额</th>
                        <th className="py-1.5 pl-4 text-left font-medium">右端</th>
                        <th className="py-1.5 text-right font-medium">右端金额</th>
                        <th className="py-1.5 text-right font-medium">差额</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {recon.checks.map((ck) => (
                        <tr key={ck.code}>
                          <td className="py-2 font-medium text-slate-800">{ck.label}</td>
                          <td className="py-2 text-slate-600">{ck.lhs_label}</td>
                          <td className="num py-2 text-right font-mono">
                            {formatMoneyStr(ck.lhs_amount)}
                          </td>
                          <td className="py-2 pl-4 text-slate-600">{ck.rhs_label}</td>
                          <td className="num py-2 text-right font-mono">
                            {formatMoneyStr(ck.rhs_amount)}
                          </td>
                          <td
                            className={`num py-2 text-right font-mono font-semibold ${
                              ck.passed ? "text-emerald-700" : "text-rose-600"
                            }`}
                          >
                            {ck.diff}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* 报表切换与期间控件 */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-2.5">
            <div className="flex items-center gap-1.5">
              {TAB_META.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => setTab(item.key)}
                  className={`rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
                    tab === item.key
                      ? "bg-emerald-600 text-white"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={period}
                onChange={(e) => setPeriod(e.target.value)}
                aria-label="选择报表期间"
                className="num rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs"
              >
                {periods.length === 0 && period && <option value={period}>{period}</option>}
                {periods.map((p) => (
                  <option key={p.id} value={p.period}>
                    {p.period} ({p.status === "OPEN" ? "未结账" : "已结账"})
                  </option>
                ))}
              </select>
              {tab !== "BALANCE_SHEET" && (
                <div className="flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
                  {(
                    [
                      ["MONTH", "月报"],
                      ["QUARTER", "季报"],
                    ] as const
                  ).map(([val, label]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setPeriodType(val)}
                      className={`rounded-md px-2.5 py-1 font-medium transition ${
                        periodType === val
                          ? "bg-white text-emerald-700 shadow-xs"
                          : "text-slate-500 hover:text-slate-700"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              )}
              <button
                type="button"
                onClick={() => void loadReports()}
                disabled={loading}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-60"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                刷新
              </button>
            </div>
          </div>

          {/* 资产负债表 T 型双栏 */}
          {tab === "BALANCE_SHEET" && (
            <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
              {loading || !bs ? (
                <div className="py-12 text-center text-xs text-slate-400">正在计算资产负债表…</div>
              ) : (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/70 px-4 py-2.5 text-xs">
                    <span className="font-semibold text-slate-900">{bs.report_name}</span>
                    <span className="num text-slate-500">
                      期间 {bs.period} · 年初基期 {bs.year_start_period} · 未结转损益{" "}
                      {formatMoneyStr(bs.unclosed_pnl_ending)} · 单位：元
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[960px] border-collapse text-xs">
                      <thead>
                        <tr className="border-b border-slate-300 bg-slate-50 text-slate-600">
                          <th className="w-[21%] border-r border-slate-200 px-3 py-2 text-left font-semibold">
                            资产
                          </th>
                          <th className="w-[5%] border-r border-slate-200 px-2 py-2 text-center font-medium">
                            行次
                          </th>
                          <th className="w-[12%] border-r border-slate-200 px-3 py-2 text-right font-medium">
                            期末余额
                          </th>
                          <th className="w-[12%] border-r border-slate-300 px-3 py-2 text-right font-medium">
                            年初余额
                          </th>
                          <th className="w-[21%] border-r border-slate-200 px-3 py-2 text-left font-semibold">
                            负债和所有者权益
                          </th>
                          <th className="w-[5%] border-r border-slate-200 px-2 py-2 text-center font-medium">
                            行次
                          </th>
                          <th className="w-[12%] border-r border-slate-200 px-3 py-2 text-right font-medium">
                            期末余额
                          </th>
                          <th className="w-[12%] px-3 py-2 text-right font-medium">年初余额</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {Array.from({
                          length: Math.max(bs.assets_lines.length, bs.liabilities_equity_lines.length),
                        }).map((_, idx) => (
                          <tr key={idx} className="hover:bg-slate-50/70">
                            {renderBsSideCell(bs.assets_lines[idx], true)}
                            {renderBsSideCell(bs.liabilities_equity_lines[idx], false)}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </div>
          )}

          {/* 利润表 */}
          {tab === "INCOME_STATEMENT" && (
            <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
              {loading || !inc ? (
                <div className="py-12 text-center text-xs text-slate-400">正在计算利润表…</div>
              ) : (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/70 px-4 py-2.5 text-xs">
                    <span className="font-semibold text-slate-900">{inc.report_name}</span>
                    <span className="num text-slate-500">
                      {inc.current_period_label} · 单位：元
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[720px] border-collapse text-xs">
                      <thead>
                        <tr className="border-b border-slate-300 bg-slate-50 text-slate-600">
                          <th className="px-4 py-2 text-left font-semibold">项目</th>
                          <th className="w-16 px-2 py-2 text-center font-medium">行次</th>
                          <th className="w-40 px-4 py-2 text-right font-medium">本年累计金额</th>
                          <th className="w-40 px-4 py-2 text-right font-medium">本期金额</th>
                          <th className="w-60 px-4 py-2 text-left font-medium">取数公式</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {inc.lines.map((ln) => {
                          const clickable = ln.account_codes.length > 0;
                          const rowCls = ln.is_total
                            ? "bg-emerald-50/70 font-semibold text-slate-900"
                            : ln.is_subtotal
                              ? "bg-slate-50 font-semibold text-slate-800"
                              : "text-slate-800";
                          return (
                            <tr key={ln.line_no} className={`hover:bg-slate-50/80 ${rowCls}`}>
                              <td className="px-4 py-2">
                                {clickable ? (
                                  <button
                                    type="button"
                                    onClick={() => void openAccountDrill(ln.label, ln.account_codes)}
                                    className="text-left text-teal-700 hover:text-teal-900 hover:underline"
                                  >
                                    {ln.label}
                                  </button>
                                ) : (
                                  ln.label
                                )}
                              </td>
                              <td className="num px-2 py-2 text-center text-slate-500">
                                {ln.line_no}
                              </td>
                              <td className="num px-4 py-2 text-right font-mono">
                                {formatMoneyStr(ln.ytd_amount)}
                              </td>
                              <td className="num px-4 py-2 text-right font-mono">
                                {formatMoneyStr(ln.current_amount)}
                              </td>
                              <td className="px-4 py-2 font-mono text-[11px] text-slate-400">
                                {ln.formula}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </div>
          )}

          {/* 现金流量表 */}
          {tab === "CASH_FLOW" && (
            <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
              {loading || !cf ? (
                <div className="py-12 text-center text-xs text-slate-400">正在计算现金流量表…</div>
              ) : (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/70 px-4 py-2.5 text-xs">
                    <span className="font-semibold text-slate-900">{cf.report_name}</span>
                    <span className="num text-slate-500">
                      {cf.current_period_label} · 期末货币资金勾稽差额{" "}
                      <span className={cf.is_cash_tied ? "text-emerald-700" : "text-rose-600"}>
                        {cf.cash_tie_diff}
                      </span>{" "}
                      · 单位：元
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[720px] border-collapse text-xs">
                      <thead>
                        <tr className="border-b border-slate-300 bg-slate-50 text-slate-600">
                          <th className="px-4 py-2 text-left font-semibold">项目</th>
                          <th className="w-16 px-2 py-2 text-center font-medium">行次</th>
                          <th className="w-40 px-4 py-2 text-right font-medium">本年累计金额</th>
                          <th className="w-40 px-4 py-2 text-right font-medium">本期金额</th>
                          <th className="w-56 px-4 py-2 text-left font-medium">公式 / 穿透</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {cf.lines.map((ln) => {
                          const clickable = ln.cf_buckets.length > 0;
                          const rowCls = ln.is_total
                            ? "bg-emerald-50/70 font-semibold text-slate-900"
                            : ln.is_subtotal
                              ? "bg-slate-50 font-semibold text-slate-800"
                              : "text-slate-800";
                          return (
                            <tr key={ln.line_no} className={`hover:bg-slate-50/80 ${rowCls}`}>
                              <td className="px-4 py-2">
                                {clickable ? (
                                  <button
                                    type="button"
                                    onClick={() => void openCashFlowDrill(ln)}
                                    className="text-left text-teal-700 hover:text-teal-900 hover:underline"
                                  >
                                    {ln.label}
                                  </button>
                                ) : (
                                  ln.label
                                )}
                              </td>
                              <td className="num px-2 py-2 text-center text-slate-500">
                                {ln.line_no}
                              </td>
                              <td className="num px-4 py-2 text-right font-mono">
                                {formatMoneyStr(ln.ytd_amount)}
                              </td>
                              <td className="num px-4 py-2 text-right font-mono">
                                {formatMoneyStr(ln.current_amount)}
                              </td>
                              <td className="px-4 py-2 font-mono text-[11px] text-slate-400">
                                {ln.formula}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      )}

      {/* 资产负债表 / 利润表 科目余额穿透抽屉 */}
      <Drawer
        open={acctDrillOpen}
        onClose={() => setAcctDrillOpen(false)}
        title={`报表穿透：${acctDrillTitle}`}
        subtitle={`期间 ${acctDrillPeriodFrom && acctDrillPeriodFrom !== period ? `${acctDrillPeriodFrom} ~ ${period}` : period} · 关联科目 ${acctDrillCodes.join("、")}`}
        widthClass="max-w-3xl"
        footer={
          <Link
            href={`/ledgers?tab=trial-balance&period_from=${encodeURIComponent(acctDrillPeriodFrom || period)}&period_to=${encodeURIComponent(period)}&account_codes=${encodeURIComponent(acctDrillCodes.join(","))}&from_report=1`}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-700"
          >
            在科目余额表中打开
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        }
      >
        {acctDrillLoading || !acctDrillData ? (
          <div className="py-12 text-center text-xs text-slate-400">正在加载科目构成…</div>
        ) : (
          <div className="overflow-hidden rounded-lg border border-slate-200">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                  <th className="px-3 py-2 text-left font-medium">科目编码</th>
                  <th className="px-3 py-2 text-left font-medium">科目名称</th>
                  <th className="px-3 py-2 text-right font-medium">期初净借/贷</th>
                  <th className="px-3 py-2 text-right font-medium">本期借方</th>
                  <th className="px-3 py-2 text-right font-medium">本期贷方</th>
                  <th className="px-3 py-2 text-right font-medium">期末余额</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {acctDrillData.rows.map((r) => {
                  const openTxt =
                    r.opening_debit !== "0.00"
                      ? `借 ${formatMoneyStr(r.opening_debit)}`
                      : r.opening_credit !== "0.00"
                        ? `贷 ${formatMoneyStr(r.opening_credit)}`
                        : "0.00";
                  const endTxt =
                    r.ending_debit !== "0.00"
                      ? `借 ${formatMoneyStr(r.ending_debit)}`
                      : r.ending_credit !== "0.00"
                        ? `贷 ${formatMoneyStr(r.ending_credit)}`
                        : "0.00";
                  return (
                    <tr key={r.account_id} className="hover:bg-slate-50">
                      <td className="num px-3 py-2 font-mono text-slate-600">{r.code}</td>
                      <td className="px-3 py-2">
                        <Link
                          href={`/ledgers?tab=subsidiary&account=${encodeURIComponent(r.code)}&period_from=${encodeURIComponent(acctDrillPeriodFrom || period)}&period_to=${encodeURIComponent(period)}&from_report=1`}
                          className="font-medium text-teal-700 hover:underline"
                        >
                          {r.name}
                        </Link>
                      </td>
                      <td className="num px-3 py-2 text-right font-mono text-slate-600">
                        {openTxt}
                      </td>
                      <td className="num px-3 py-2 text-right font-mono">
                        {formatMoneyStr(r.period_debit)}
                      </td>
                      <td className="num px-3 py-2 text-right font-mono">
                        {formatMoneyStr(r.period_credit)}
                      </td>
                      <td className="num px-3 py-2 text-right font-mono font-medium">
                        {endTxt}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Drawer>

      {/* 现金流量表行次穿透抽屉 */}
      <Drawer
        open={cfDrillOpen}
        onClose={() => setCfDrillOpen(false)}
        title={cfDrillData ? `现金流穿透：${cfDrillData.label}` : "现金流穿透"}
        subtitle={
          cfDrillData
            ? `合计现金流影响 ¥${formatMoneyStr(cfDrillData.total_amount)} · 共 ${cfDrillData.items.length} 条分录`
            : undefined
        }
        widthClass="max-w-3xl"
      >
        {cfDrillLoading || !cfDrillData ? (
          <div className="py-12 text-center text-xs text-slate-400">正在溯源关联现金凭证…</div>
        ) : cfDrillData.items.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-400">当前区间无关联现金流分录</div>
        ) : (
          <div className="overflow-hidden rounded-lg border border-slate-200">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                  <th className="px-3 py-2 text-left font-medium">日期</th>
                  <th className="px-3 py-2 text-left font-medium">凭证号</th>
                  <th className="px-3 py-2 text-left font-medium">对方科目</th>
                  <th className="px-3 py-2 text-left font-medium">摘要</th>
                  <th className="px-3 py-2 text-right font-medium">现金流金额</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {cfDrillData.items.map((item) => (
                  <tr
                    key={item.voucher_line_id}
                    className="cursor-pointer hover:bg-slate-50"
                    onClick={() => setVoucherId(item.voucher_id)}
                  >
                    <td className="num px-3 py-2 font-mono text-slate-600">{item.voucher_date}</td>
                    <td className="num px-3 py-2 font-mono font-medium text-teal-700">
                      {item.voucher_no_display}
                    </td>
                    <td className="px-3 py-2 text-slate-700">
                      <span className="num font-mono text-slate-500">{item.account_code}</span>{" "}
                      {item.account_name}
                    </td>
                    <td className="max-w-xs truncate px-3 py-2 text-slate-800">{item.summary}</td>
                    <td className="num px-3 py-2 text-right font-mono font-medium">
                      {formatMoneyStr(item.cash_impact)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Drawer>

      {/* 原始凭证抽屉 */}
      <VoucherDetailDrawer
        open={voucherId !== null}
        voucherId={voucherId}
        onClose={() => setVoucherId(null)}
      />

      {/* 财务报表套打预览弹层 */}
      {printHtml && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-6">
          <div
            className="fixed inset-0 bg-slate-900/50 backdrop-blur-[1px]"
            onClick={() => setPrintHtml(null)}
            aria-hidden="true"
          />
          <div
            role="dialog"
            aria-modal="true"
            aria-label="财务报表套打预览"
            className="relative z-10 flex h-[85vh] w-full max-w-6xl flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs">
              <span className="font-semibold text-slate-800">财务报表套打预览（{period}）</span>
              <button
                type="button"
                onClick={() => setPrintHtml(null)}
                className="rounded border border-slate-200 bg-white px-2.5 py-1 text-slate-600 hover:bg-slate-100"
              >
                关闭
              </button>
            </div>
            <iframe
              title="财务报表套打预览"
              srcDoc={printHtml}
              className="flex-1 bg-white"
            />
          </div>
        </div>
      )}
    </AppShell>
  );
}
