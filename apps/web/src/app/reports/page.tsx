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
import { NoBookEmptyState, PageHeader } from "@/components/UiPrimitives";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
import { Alert } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { PrintPreviewDialog } from "@/components/ui/print-preview-dialog";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { NativeSelect } from "@/components/ui/select";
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
import { formatMoneyStr, formatRmb } from "@/lib/money";

type ReportTab = "BALANCE_SHEET" | "INCOME_STATEMENT" | "CASH_FLOW";

const TAB_OPTIONS = [
  { value: "BALANCE_SHEET", label: "资产负债表" },
  { value: "INCOME_STATEMENT", label: "利润表" },
  { value: "CASH_FLOW", label: "现金流量表" },
] as const;

const PERIOD_TYPE_OPTIONS = [
  { value: "MONTH", label: "月报" },
  { value: "QUARTER", label: "季报" },
] as const;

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

  const [acctDrillOpen, setAcctDrillOpen] = useState(false);
  const [acctDrillTitle, setAcctDrillTitle] = useState("");
  const [acctDrillCodes, setAcctDrillCodes] = useState<string[]>([]);
  const [acctDrillPeriodFrom, setAcctDrillPeriodFrom] = useState("");
  const [acctDrillData, setAcctDrillData] = useState<TrialBalanceLedgerResponse | null>(null);
  const [acctDrillLoading, setAcctDrillLoading] = useState(false);

  const [cfDrillOpen, setCfDrillOpen] = useState(false);
  const [cfDrillData, setCfDrillData] = useState<CashFlowDrilldownResponse | null>(null);
  const [cfDrillLoading, setCfDrillLoading] = useState(false);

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

  const standardLabel =
    activeBook?.accounting_standard === "SMALL_ENTERPRISE"
      ? "《小企业会计准则》（财会〔2011〕17号）"
      : "《企业会计准则》";

  const renderBsSideCell = (line: BalanceSheetLine | undefined, isLeft: boolean) => {
    if (!line) {
      return (
        <>
          <td className="border-r border-[#f0f2f7] px-3 py-2" />
          <td className="border-r border-[#f0f2f7] px-2 py-2" />
          <td className="border-r border-[#f0f2f7] px-3 py-2" />
          <td className={`${isLeft ? "border-r border-[#d9dfec]" : ""} px-3 py-2`} />
        </>
      );
    }
    const clickable = line.account_codes.length > 0;
    const isTotal = line.is_total;
    const isSub = !isTotal && line.is_subtotal;
    const rowCls = isTotal
      ? "bg-[#f3f9f6] font-semibold text-[#1e2433] border-t border-[#c5ddd1] border-b-[3px] border-double border-b-[#75b397]"
      : isSub
        ? "bg-[#f8f9fc] font-semibold text-[#2f364d]"
        : "text-[#2f364d]";
    return (
      <>
        <td
          className={`border-r border-[#f0f2f7] px-3.5 py-2 ${rowCls} ${!isTotal && !isSub ? "pl-5" : ""}`}
          title={line.formula}
        >
          {clickable ? (
            <button
              type="button"
              onClick={() => void openAccountDrill(line.label, line.account_codes)}
              className="text-left text-[#3c436b] transition hover:text-[#16794d] hover:underline"
            >
              {line.label}
            </button>
          ) : (
            <span>{line.label}</span>
          )}
        </td>
        <td className={`num border-r border-[#f0f2f7] px-2 py-2 text-center text-[#8a92a6] ${rowCls}`}>
          {line.line_no}
        </td>
        <td className={`num border-r border-[#f0f2f7] px-3 py-2 text-right font-mono ${rowCls}`}>
          {formatMoneyStr(line.ending_amount)}
        </td>
        <td
          className={`num px-3 py-2 text-right font-mono ${
            isLeft ? "border-r border-[#d9dfec]" : ""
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
        <NoBookEmptyState icon={<FileSpreadsheet className="h-6 w-6 text-[#8a92a6]" />} />
      ) : (
        <div className="space-y-4">
          {/* 单行一体化紧凑工具栏 */}
          <div className="space-y-3 border-b border-[#eceef4] pb-3">
            <PageHeader
              title="财务报表"
              subtitle={standardLabel}
              actions={
                <>
                  <Button variant="outline" onClick={() => void handleExport("ALL", "html")}>
                    <Printer className="h-3.5 w-3.5" />
                    预览套打
                  </Button>
                  <Button variant="outline" onClick={() => void handleExport("ALL", "pdf")}>
                    <Download className="h-3.5 w-3.5" />
                    下载 PDF
                  </Button>
                  <Button variant="outline" onClick={() => void handleExport(tab, "xlsx")}>
                    <FileSpreadsheet className="h-3.5 w-3.5" />
                    导出当前表 Excel
                  </Button>
                  <Button variant="primary" onClick={() => void handleExport("ALL", "xlsx")}>
                    <FileSpreadsheet className="h-3.5 w-3.5" />
                    导出三表 Excel
                  </Button>
                </>
              }
            />

            <div className="flex flex-wrap items-center justify-between gap-2.5 pt-1">
              <SegmentedControl value={tab} options={TAB_OPTIONS} onChange={setTab} />

              <div className="flex flex-wrap items-center gap-2">
                <NativeSelect
                  value={period}
                  onChange={(e) => setPeriod(e.target.value)}
                  aria-label="选择报表期间"
                  className="num"
                >
                  {periods.length === 0 && period && <option value={period}>{period}</option>}
                  {periods.map((p) => (
                    <option key={p.id} value={p.period}>
                      {p.period} ({p.status === "OPEN" ? "未结账" : "已结账"})
                    </option>
                  ))}
                </NativeSelect>
                {tab !== "BALANCE_SHEET" && (
                  <SegmentedControl
                    size="sm"
                    value={periodType}
                    options={PERIOD_TYPE_OPTIONS}
                    onChange={setPeriodType}
                  />
                )}
                <Button
                  variant="outline"
                  onClick={() => void loadReports()}
                  disabled={loading}
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                  刷新
                </Button>
              </div>
            </div>
          </div>

          {error && (
            <Alert tone="danger" icon={<AlertCircle className="h-4 w-4" />}>
              {error}
            </Alert>
          )}

          {/* 勾稽校验紧凑条 */}
          {recon && (
            <div
              className={`overflow-hidden rounded-xl border ${
                recon.all_passed
                  ? "border-[#cce6d8] bg-[#f3f9f6]"
                  : "border-rose-200 bg-rose-50/80"
              }`}
            >
              <button
                type="button"
                onClick={() => setReconOpen((prev) => !prev)}
                className="flex w-full flex-wrap items-center justify-between gap-2 px-4 py-2 text-left text-xs"
              >
                <span className="flex items-center gap-2 font-medium text-[#1e2433]">
                  {recon.all_passed ? (
                    <CheckCircle2 className="h-4 w-4 text-[#168a5a]" />
                  ) : (
                    <AlertCircle className="h-4 w-4 text-rose-600" />
                  )}
                  <span>
                    表内/表间四项勾稽校验（{recon.period}）：
                    {recon.all_passed ? "全部通过（0.00 误差）" : "存在差异，请展开排查"}
                  </span>
                </span>
                <span className="flex items-center gap-1.5">
                  {recon.checks.map((ck) => (
                    <span
                      key={ck.code}
                      className={`hidden rounded-full px-2 py-0.5 text-[10px] font-medium md:inline ${
                        ck.passed
                          ? "bg-white text-[#16794d] ring-1 ring-[#168a5a]/20"
                          : "bg-white text-rose-700 ring-1 ring-rose-500/20"
                      }`}
                    >
                      {ck.passed ? "✓" : "✗"} 差额 {ck.diff}
                    </span>
                  ))}
                  {reconOpen ? (
                    <ChevronDown className="h-4 w-4 text-[#8a92a6]" />
                  ) : (
                    <ChevronRight className="h-4 w-4 text-[#8a92a6]" />
                  )}
                </span>
              </button>
              {reconOpen && (
                <div className="border-t border-[#dfe4ee] bg-white px-4 py-3">
                  <table className="fin-table-clean">
                    <thead>
                      <tr>
                        <th className="text-left">校验项</th>
                        <th className="text-left">左端</th>
                        <th className="text-right">左端金额</th>
                        <th className="pl-4 text-left">右端</th>
                        <th className="text-right">右端金额</th>
                        <th className="text-right">差额</th>
                      </tr>
                    </thead>
                    <tbody>
                      {recon.checks.map((ck) => (
                        <tr key={ck.code}>
                          <td className="font-medium text-[#1e2433]">{ck.label}</td>
                          <td className="text-[#525b73]">{ck.lhs_label}</td>
                          <td className="num text-right font-mono">
                            {formatMoneyStr(ck.lhs_amount)}
                          </td>
                          <td className="pl-4 text-[#525b73]">{ck.rhs_label}</td>
                          <td className="num text-right font-mono">
                            {formatMoneyStr(ck.rhs_amount)}
                          </td>
                          <td
                            className={`num text-right font-mono font-semibold ${
                              ck.passed ? "text-[#16794d]" : "text-rose-600"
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

          {/* 居中纯白纸张式报表展示区 */}
          <div className="report-backdrop">
            {tab === "BALANCE_SHEET" && (
              <div className="report-sheet max-w-[1160px]">
                {loading || !bs ? (
                  <div className="py-16 text-center text-xs text-[#8a92a6]">
                    正在计算资产负债表…
                  </div>
                ) : (
                  <>
                    <div className="border-b border-[#eceef4] px-6 py-6 text-center">
                      <div className="text-xs font-medium tracking-wide text-[#8a92a6]">
                        {activeBook.name}
                      </div>
                      <h2 className="mt-1 text-lg font-semibold tracking-tight text-[#1e2433]">
                        {bs.report_name}
                      </h2>
                      <div className="num mt-1.5 flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-[11px] text-[#8a92a6]">
                        <span>期间：{bs.period}</span>
                        <span>年初基期：{bs.year_start_period}</span>
                        <span>未结转损益：{formatRmb(bs.unclosed_pnl_ending)}</span>
                        <span>单位：元</span>
                      </div>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[920px] border-collapse text-xs">
                        <thead>
                          <tr className="border-b border-[#d9dfec] bg-[#f8f9fc] text-[#525b73]">
                            <th className="w-[22%] border-r border-[#eceef4] px-3.5 py-2.5 text-left font-semibold">
                              资产
                            </th>
                            <th className="w-[5%] border-r border-[#eceef4] px-2 py-2.5 text-center font-medium">
                              行次
                            </th>
                            <th className="w-[11.5%] border-r border-[#eceef4] px-3 py-2.5 text-right font-medium">
                              期末余额
                            </th>
                            <th className="w-[11.5%] border-r border-[#d9dfec] px-3 py-2.5 text-right font-medium">
                              年初余额
                            </th>
                            <th className="w-[22%] border-r border-[#eceef4] px-3.5 py-2.5 text-left font-semibold">
                              负债和所有者权益
                            </th>
                            <th className="w-[5%] border-r border-[#eceef4] px-2 py-2.5 text-center font-medium">
                              行次
                            </th>
                            <th className="w-[11.5%] border-r border-[#eceef4] px-3 py-2.5 text-right font-medium">
                              期末余额
                            </th>
                            <th className="w-[11.5%] px-3 py-2.5 text-right font-medium">
                              年初余额
                            </th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#f0f2f7]">
                          {Array.from({
                            length: Math.max(
                              bs.assets_lines.length,
                              bs.liabilities_equity_lines.length,
                            ),
                          }).map((_, idx) => (
                            <tr key={idx} className="transition-colors hover:bg-[#fafbfe]">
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

            {tab === "INCOME_STATEMENT" && (
              <div className="report-sheet max-w-[920px]">
                {loading || !inc ? (
                  <div className="py-16 text-center text-xs text-[#8a92a6]">正在计算利润表…</div>
                ) : (
                  <>
                    <div className="border-b border-[#eceef4] px-6 py-6 text-center">
                      <div className="text-xs font-medium tracking-wide text-[#8a92a6]">
                        {activeBook.name}
                      </div>
                      <h2 className="mt-1 text-lg font-semibold tracking-tight text-[#1e2433]">
                        {inc.report_name}
                      </h2>
                      <div className="num mt-1.5 flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-[11px] text-[#8a92a6]">
                        <span>{inc.current_period_label}</span>
                        <span>单位：元</span>
                      </div>
                    </div>
                    <div className="overflow-x-auto px-2 pb-2">
                      <table className="w-full min-w-[680px] border-collapse text-xs">
                        <thead>
                          <tr className="border-b border-[#d9dfec] bg-[#f8f9fc] text-[#525b73]">
                            <th className="px-5 py-2.5 text-left font-semibold">项目</th>
                            <th className="w-16 px-2 py-2.5 text-center font-medium">行次</th>
                            <th className="w-36 px-4 py-2.5 text-right font-medium">
                              本年累计金额
                            </th>
                            <th className="w-36 px-4 py-2.5 text-right font-medium">本期金额</th>
                            <th className="w-56 px-4 py-2.5 text-left font-medium">取数公式</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#f0f2f7]">
                          {inc.lines.map((ln) => {
                            const clickable = ln.account_codes.length > 0;
                            const isTotal = ln.is_total;
                            const isSub = !isTotal && ln.is_subtotal;
                            return (
                              <tr
                                key={ln.line_no}
                                className={
                                  isTotal
                                    ? "report-total-row"
                                    : isSub
                                      ? "bg-[#f8f9fc] font-semibold text-[#1e2433]"
                                      : "text-[#2f364d] transition-colors hover:bg-[#fafbfe]"
                                }
                              >
                                <td className={`px-5 py-2.5 ${!isTotal && !isSub ? "pl-8" : ""}`}>
                                  {clickable ? (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        void openAccountDrill(ln.label, ln.account_codes)
                                      }
                                      className="text-left text-[#3c436b] hover:text-[#16794d] hover:underline"
                                    >
                                      {ln.label}
                                    </button>
                                  ) : (
                                    ln.label
                                  )}
                                </td>
                                <td className="num px-2 py-2.5 text-center text-[#8a92a6]">
                                  {ln.line_no}
                                </td>
                                <td className="num px-4 py-2.5 text-right font-mono">
                                  {formatMoneyStr(ln.ytd_amount)}
                                </td>
                                <td className="num px-4 py-2.5 text-right font-mono">
                                  {formatMoneyStr(ln.current_amount)}
                                </td>
                                <td className="px-4 py-2.5 font-mono text-[11px] text-[#9aa1b3]">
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

            {tab === "CASH_FLOW" && (
              <div className="report-sheet max-w-[920px]">
                {loading || !cf ? (
                  <div className="py-16 text-center text-xs text-[#8a92a6]">
                    正在计算现金流量表…
                  </div>
                ) : (
                  <>
                    <div className="border-b border-[#eceef4] px-6 py-6 text-center">
                      <div className="text-xs font-medium tracking-wide text-[#8a92a6]">
                        {activeBook.name}
                      </div>
                      <h2 className="mt-1 text-lg font-semibold tracking-tight text-[#1e2433]">
                        {cf.report_name}
                      </h2>
                      <div className="num mt-1.5 flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-[11px] text-[#8a92a6]">
                        <span>{cf.current_period_label}</span>
                        <span>
                          期末货币资金勾稽差额{" "}
                          <span
                            className={`font-mono font-semibold ${
                              cf.is_cash_tied ? "text-[#16794d]" : "text-rose-600"
                            }`}
                          >
                            {cf.cash_tie_diff}
                          </span>
                        </span>
                        <span>单位：元</span>
                      </div>
                    </div>
                    <div className="overflow-x-auto px-2 pb-2">
                      <table className="w-full min-w-[680px] border-collapse text-xs">
                        <thead>
                          <tr className="border-b border-[#d9dfec] bg-[#f8f9fc] text-[#525b73]">
                            <th className="px-5 py-2.5 text-left font-semibold">项目</th>
                            <th className="w-16 px-2 py-2.5 text-center font-medium">行次</th>
                            <th className="w-36 px-4 py-2.5 text-right font-medium">
                              本年累计金额
                            </th>
                            <th className="w-36 px-4 py-2.5 text-right font-medium">本期金额</th>
                            <th className="w-56 px-4 py-2.5 text-left font-medium">公式 / 穿透</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#f0f2f7]">
                          {cf.lines.map((ln) => {
                            const clickable = ln.cf_buckets.length > 0;
                            const isTotal = ln.is_total;
                            const isSub = !isTotal && ln.is_subtotal;
                            return (
                              <tr
                                key={ln.line_no}
                                className={
                                  isTotal
                                    ? "report-total-row"
                                    : isSub
                                      ? "bg-[#f8f9fc] font-semibold text-[#1e2433]"
                                      : "text-[#2f364d] transition-colors hover:bg-[#fafbfe]"
                                }
                              >
                                <td className={`px-5 py-2.5 ${!isTotal && !isSub ? "pl-8" : ""}`}>
                                  {clickable ? (
                                    <button
                                      type="button"
                                      onClick={() => void openCashFlowDrill(ln)}
                                      className="text-left text-[#3c436b] hover:text-[#16794d] hover:underline"
                                    >
                                      {ln.label}
                                    </button>
                                  ) : (
                                    ln.label
                                  )}
                                </td>
                                <td className="num px-2 py-2.5 text-center text-[#8a92a6]">
                                  {ln.line_no}
                                </td>
                                <td className="num px-4 py-2.5 text-right font-mono">
                                  {formatMoneyStr(ln.ytd_amount)}
                                </td>
                                <td className="num px-4 py-2.5 text-right font-mono">
                                  {formatMoneyStr(ln.current_amount)}
                                </td>
                                <td className="px-4 py-2.5 font-mono text-[11px] text-[#9aa1b3]">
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
            className={buttonVariants({ variant: "primary", size: "md" })}
          >
            在科目余额表中打开
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        }
      >
        {acctDrillLoading || !acctDrillData ? (
          <div className="py-12 text-center text-xs text-[#8a92a6]">正在加载科目构成…</div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-[#e3e7f1]">
            <table className="fin-table">
              <thead>
                <tr>
                  <th className="text-left">科目编码</th>
                  <th className="text-left">科目名称</th>
                  <th className="text-right">期初净借/贷</th>
                  <th className="text-right">本期借方</th>
                  <th className="text-right">本期贷方</th>
                  <th className="text-right">期末余额</th>
                </tr>
              </thead>
              <tbody>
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
                    <tr key={r.account_id}>
                      <td className="num font-mono text-[#525b73]">{r.code}</td>
                      <td>
                        <Link
                          href={`/ledgers?tab=subsidiary&account=${encodeURIComponent(r.code)}&period_from=${encodeURIComponent(acctDrillPeriodFrom || period)}&period_to=${encodeURIComponent(period)}&from_report=1`}
                          className="font-medium text-[#3c436b] hover:text-[#16794d] hover:underline"
                        >
                          {r.name}
                        </Link>
                      </td>
                      <td className="num text-right font-mono text-[#525b73]">{openTxt}</td>
                      <td className="num text-right font-mono">
                        {formatMoneyStr(r.period_debit)}
                      </td>
                      <td className="num text-right font-mono">
                        {formatMoneyStr(r.period_credit)}
                      </td>
                      <td className="num text-right font-mono font-medium">{endTxt}</td>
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
            ? `合计现金流影响 ${formatRmb(cfDrillData.total_amount)} · 共 ${cfDrillData.items.length} 条分录`
            : undefined
        }
        widthClass="max-w-3xl"
      >
        {cfDrillLoading || !cfDrillData ? (
          <div className="py-12 text-center text-xs text-[#8a92a6]">正在溯源关联现金凭证…</div>
        ) : cfDrillData.items.length === 0 ? (
          <div className="py-12 text-center text-xs text-[#8a92a6]">当前区间无关联现金流分录</div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-[#e3e7f1]">
            <table className="fin-table">
              <thead>
                <tr>
                  <th className="text-left">日期</th>
                  <th className="text-left">凭证号</th>
                  <th className="text-left">对方科目</th>
                  <th className="text-left">摘要</th>
                  <th className="text-right">现金流金额</th>
                </tr>
              </thead>
              <tbody>
                {cfDrillData.items.map((item) => (
                  <tr
                    key={item.voucher_line_id}
                    className="cursor-pointer"
                    onClick={() => setVoucherId(item.voucher_id)}
                  >
                    <td className="num font-mono text-[#525b73]">{item.voucher_date}</td>
                    <td className="num font-mono font-medium text-[#3c436b]">
                      {item.voucher_no_display}
                    </td>
                    <td className="text-[#2f364d]">
                      <span className="num font-mono text-[#8a92a6]">{item.account_code}</span>{" "}
                      {item.account_name}
                    </td>
                    <td className="max-w-xs truncate text-[#1e2433]">{item.summary}</td>
                    <td className="num text-right font-mono font-medium">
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
      <PrintPreviewDialog
        open={printHtml !== null}
        title={`财务报表套打预览（${period}）`}
        html={printHtml}
        onClose={() => setPrintHtml(null)}
      />
    </AppShell>
  );
}
