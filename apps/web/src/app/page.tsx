"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { AgingBars, CashFlowTrendChart, PnlTrendChart } from "@/components/DashboardCharts";
import { CardSkeleton, EmptyState, PageHeader } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { PeriodInput } from "@/components/ui/period-input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { SectionHeader } from "@/components/ui/section-header";
import { SegmentedControl } from "@/components/ui/segmented-control";
import {
  ApiError,
  apiRequest,
  type AgingSummary,
  type DashboardOverviewResponse,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatCents, formatRmb, toCents } from "@/lib/money";

const MONTH_OPTIONS = [
  { value: "6", label: "近6月" },
  { value: "12", label: "近12月" },
] as const;

const AGING_OPTIONS = [
  { value: "AR", label: "应收账款 (1122)" },
  { value: "AP", label: "应付账款 (2202)" },
] as const;

function AgingSplitBar({
  title,
  totalAmount,
  overdueAmount,
  aging,
  onViewDetail,
  totalTestId,
  normalLabel,
  overdueLabel,
  linkHref,
  linkText,
}: {
  title: string;
  totalAmount: string;
  overdueAmount: string;
  aging?: AgingSummary | null;
  onViewDetail?: () => void;
  totalTestId?: string;
  normalLabel: string;
  overdueLabel: string;
  linkHref: string;
  linkText: string;
}) {
  const [popoverOpen, setPopoverOpen] = useState(false);
  const totalCents = toCents(totalAmount);
  const overdueCents = toCents(overdueAmount);
  const safeOverdue = overdueCents > BigInt(0) ? overdueCents : BigInt(0);
  const normalCents = totalCents > safeOverdue ? totalCents - safeOverdue : BigInt(0);
  const overduePct =
    totalCents > BigInt(0)
      ? Math.min(100, Number((safeOverdue * BigInt(1000)) / totalCents) / 10)
      : 0;
  const normalPct = totalCents > BigInt(0) ? Math.max(0, 100 - overduePct) : 0;

  return (
    <div className="space-y-3">
      <SectionHeader
        title={title}
        action={
          <Link
            href={linkHref}
            className="text-xs font-medium text-[#454a78] transition hover:text-[#1e2433] hover:underline"
          >
            {linkText}
          </Link>
        }
      />

      <div className="text-xs text-[#525b73]">
        未结总额：
        <span
          data-testid={totalTestId}
          className="num ml-1 font-mono text-sm font-semibold text-[#1e2433]"
        >
          {formatRmb(totalAmount)}
        </span>
      </div>

      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-[#f1f3f8]">
        {normalPct > 0 && (
          <div className="h-full bg-[#f6d083] transition-all" style={{ width: `${normalPct}%` }} />
        )}
        {overduePct > 0 && (
          <div className="h-full bg-[#eb8588] transition-all" style={{ width: `${overduePct}%` }} />
        )}
      </div>

      <div className="flex flex-wrap items-center gap-x-8 gap-y-2 pt-0.5">
        <div>
          <div className="text-[11px] font-medium text-[#d4961c]">{normalLabel}</div>
          <div className="num mt-0.5 font-mono text-sm font-medium text-[#1e2433]">
            {formatCents(normalCents, true)}
          </div>
        </div>
        <div>
          <div className="text-[11px] font-medium text-[#cf4e57]">{overdueLabel}</div>
          {aging && aging.buckets.length > 0 ? (
            <Popover open={popoverOpen} onOpenChange={setPopoverOpen}>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  className="num mt-0.5 inline-flex items-center gap-1 rounded px-0.5 font-mono text-sm font-medium text-[#1e2433] transition hover:bg-[#f4f6fb] hover:text-[#454a78] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#168a5a]/25"
                >
                  {formatCents(safeOverdue, true)}
                  <ChevronDown className="h-3.5 w-3.5 text-[#8a92a6]" />
                </button>
              </PopoverTrigger>
              <PopoverContent align="start" sideOffset={6} className="w-64 p-3 text-xs">
                <div className="mb-2 flex items-center justify-between border-b border-[#eceef4] pb-1.5">
                  <span className="font-medium text-[#1e2433]">{title}账龄分布</span>
                  <span className="num text-[10px] text-[#8a92a6]">{aging.as_of_date}</span>
                </div>
                <div className="space-y-1.5">
                  {aging.buckets.map((b) => (
                    <div key={b.bucket} className="flex items-center justify-between gap-2">
                      <span className="text-[#525b73]">{b.label}</span>
                      <span className="num font-mono text-[#1e2433]">
                        {formatRmb(b.amount)}{" "}
                        <span className="text-[10px] text-[#8a92a6]">({b.ratio_pct})</span>
                      </span>
                    </div>
                  ))}
                </div>
                {onViewDetail && (
                  <button
                    type="button"
                    onClick={() => {
                      setPopoverOpen(false);
                      onViewDetail();
                    }}
                    className="mt-2.5 flex w-full items-center justify-center rounded-lg bg-[#f3f5fa] px-2.5 py-1.5 text-[11px] font-medium text-[#454a78] transition hover:bg-[#e8ecf7]"
                  >
                    查看完整账龄明细 →
                  </button>
                )}
              </PopoverContent>
            </Popover>
          ) : (
            <div className="num mt-0.5 font-mono text-sm font-medium text-[#1e2433]">
              {formatCents(safeOverdue, true)}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function getOverdue90(aging: AgingSummary | null | undefined): string {
  return aging?.overdue_90_plus ?? "0.00";
}

export default function HomePage() {
  const { activeBook, books, tenant } = useAuth();
  const bookId = activeBook?.id ?? null;

  const [periodOverride, setPeriodOverride] = useState<{ bookId: string; period: string } | null>(
    null,
  );
  const period = activeBook
    ? periodOverride?.bookId === activeBook.id
      ? periodOverride.period
      : activeBook.current_period
    : "";
  const [months, setMonths] = useState<"6" | "12">("6");
  const [agingTab, setAgingTab] = useState<"AR" | "AP">("AR");
  const [dashLoading, setDashLoading] = useState(false);
  const [dashError, setDashError] = useState<string | null>(null);
  const [overview, setOverview] = useState<DashboardOverviewResponse | null>(null);
  const [guideOpenOverride, setGuideOpenOverride] = useState<boolean | null>(null);
  const dashReqIdRef = useRef(0);

  const loadDashboard = useCallback(async () => {
    if (!bookId) {
      dashReqIdRef.current += 1;
      setOverview(null);
      setDashError(null);
      setDashLoading(false);
      return;
    }
    const targetPeriod = period.trim();
    if (!targetPeriod || !/^\d{4}-(0[1-9]|1[0-2])$/.test(targetPeriod)) return;
    const reqId = ++dashReqIdRef.current;
    setDashLoading(true);
    setDashError(null);
    try {
      const qs = new URLSearchParams({ months, period: targetPeriod });
      const data = await apiRequest<DashboardOverviewResponse>(
        `/books/${bookId}/dashboard/overview?${qs.toString()}`,
      );
      if (reqId !== dashReqIdRef.current) return;
      setOverview(data);
    } catch (err) {
      if (reqId !== dashReqIdRef.current) return;
      setDashError(err instanceof ApiError ? err.message : "加载经营驾驶舱数据失败");
    } finally {
      if (reqId === dashReqIdRef.current) {
        setDashLoading(false);
      }
    }
  }, [bookId, period, months]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  const activeAging = overview ? (agingTab === "AR" ? overview.ar_aging : overview.ap_aging) : null;
  const todoCount = overview?.todos.length ?? 0;
  const hasHighTodo = (overview?.todos ?? []).some((t) => t.severity === "HIGH");
  const sub = overview?.subscription;
  const monthProfitPositive = overview
    ? toCents(overview.kpis.month_net_profit) >= BigInt(0)
    : true;
  const ytdProfitPositive = overview
    ? toCents(overview.kpis.ytd_net_profit) >= BigInt(0)
    : true;

  const isFreshBook =
    Boolean(activeBook) &&
    (!activeBook!.opening_balanced || (overview && overview.kpis.ytd_revenue === "0.00"));
  const guideOpen = guideOpenOverride !== null ? guideOpenOverride : Boolean(isFreshBook);

  const todoMap = new Set((overview?.todos ?? []).map((t) => t.code));
  const workflowSteps = [
    {
      step: 1,
      title: "确认期初余额平衡",
      done: Boolean(activeBook?.opening_balanced),
      href: "/opening-balances",
    },
    {
      step: 2,
      title: "上传数电票或导入流水",
      done:
        Boolean(overview) &&
        !todoMap.has("PENDING_INVOICES") &&
        (overview!.kpis.ytd_revenue !== "0.00" || overview!.kpis.cash_balance !== "0.00"),
      href: "/invoices",
    },
    {
      step: 3,
      title: "凭证过账与月度结账",
      done:
        Boolean(overview) &&
        !todoMap.has("UNPOSTED_VOUCHERS") &&
        Boolean(activeBook?.opening_balanced),
      href: "/closing",
    },
    {
      step: 4,
      title: "核算税费并导出底稿",
      done: Boolean(overview) && !todoMap.has("TAX_DEADLINE_ALERT"),
      href: "/tax",
    },
  ];

  const jumpToAging = (tab: "AR" | "AP") => {
    setAgingTab(tab);
    if (typeof document !== "undefined") {
      document.getElementById("aging-detail-section")?.scrollIntoView({ behavior: "smooth" });
    }
  };

  return (
    <AppShell>
      <div className="space-y-10 pb-6">
        {books.length === 0 ? (
          <div className="pt-8">
            <EmptyState
              icon={<Sparkles className="h-6 w-6 text-[#168a5a]" />}
              title={`创建 ${tenant?.name ?? "FinBox"} 的第一个企业账套`}
              action={
                <Link
                  href="/setup"
                  className={buttonVariants({ variant: "primary", size: "lg" })}
                >
                  <Plus className="h-4 w-4" />
                  开始 3 步建账
                </Link>
              }
            />
          </div>
        ) : (
          activeBook && (
            <>
              <PageHeader
                title="经营总览"
                subtitle={`${activeBook.name} · ${activeBook.credit_code}`}
                badges={
                  <>
                    <Badge tone="success">
                      {activeBook.taxpayer_type === "SMALL_SCALE" ? "小规模纳税人" : "一般纳税人"}
                    </Badge>
                    <Badge tone="neutral">
                      {activeBook.accounting_standard === "SMALL_ENTERPRISE"
                        ? "小企业会计准则"
                        : "企业会计准则"}
                    </Badge>
                  </>
                }
                actions={
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <PeriodInput
                      ariaLabel="驾驶舱统计期间"
                      value={period}
                      onChange={(next) => setPeriodOverride({ bookId: activeBook.id, period: next })}
                    />
                    <SegmentedControl
                      size="sm"
                      value={months}
                      options={MONTH_OPTIONS}
                      onChange={setMonths}
                    />
                    <Button
                      variant="outline"
                      disabled={dashLoading}
                      onClick={() => void loadDashboard()}
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${dashLoading ? "animate-spin" : ""}`} />
                      刷新
                    </Button>
                    <Link
                      href="/vouchers/new"
                      className={buttonVariants({ variant: "primary", size: "md" })}
                    >
                      <Plus className="h-3.5 w-3.5" />
                      录凭证
                    </Link>
                  </div>
                }
              />

              {sub &&
                (sub.subscription_expired ||
                  (sub.days_until_expiry !== null && sub.days_until_expiry <= 15)) && (
                  <Alert
                    tone={sub.subscription_expired ? "danger" : "warning"}
                    icon={<ShieldAlert className="h-4 w-4" />}
                    action={
                      <Link
                        href="/settings?tab=plan"
                        className={buttonVariants({ variant: "outline", size: "sm" })}
                      >
                        前往续费 / 激活 License
                      </Link>
                    }
                  >
                    <span className="font-medium">
                      {sub.subscription_expired
                        ? "企业订阅/授权已到期，当前处于只读查账模式。请续费或激活有效离线 License 以恢复写入。"
                        : `当前订阅套餐（${sub.plan}）将在 ${sub.days_until_expiry} 天后到期，建议提前续费。`}
                    </span>
                  </Alert>
                )}

              {dashError && <Alert tone="danger">{dashError}</Alert>}

              {/* 可折叠 4 步指引 */}
              <section className="rounded-xl bg-[#f7f9fc] px-4 py-1 ring-1 ring-[#eaedf5]">
                <button
                  type="button"
                  onClick={() => setGuideOpenOverride(!guideOpen)}
                  className="flex w-full items-center justify-between py-2 text-left text-xs"
                >
                  <div className="flex items-center gap-2">
                    {guideOpen ? (
                      <ChevronDown className="h-3.5 w-3.5 text-[#55588b]" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5 text-[#55588b]" />
                    )}
                    <span className="font-medium text-[#1e2433]">做账报税流程指引</span>
                    <Badge tone="indigo">
                      已完成 {workflowSteps.filter((s) => s.done).length} / 4 步
                    </Badge>
                  </div>
                  <span className="text-[11px] text-[#8a92a6]">
                    {guideOpen ? "收起指引" : "展开查看"}
                  </span>
                </button>
                {guideOpen && (
                  <div className="grid gap-2.5 border-t border-[#e6eaf3] py-2.5 sm:grid-cols-2 lg:grid-cols-4">
                    {workflowSteps.map((s) => (
                      <Link
                        key={s.step}
                        href={s.href}
                        className="group flex items-center gap-2.5 rounded-lg px-2 py-1.5 transition hover:bg-white"
                      >
                        <span
                          className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold ${
                            s.done
                              ? "bg-[#168a5a] text-white"
                              : "bg-white text-[#8a92a6] ring-1 ring-[#d6dce8] group-hover:text-[#168a5a]"
                          }`}
                        >
                          {s.done ? "✓" : s.step}
                        </span>
                        <span className="truncate text-xs font-medium text-[#1e2433]">
                          {s.title}
                        </span>
                      </Link>
                    ))}
                  </div>
                )}
              </section>

              {/* 双栏应收 / 应付进度条 */}
              <section className="grid gap-8 md:grid-cols-2 lg:gap-12">
                <AgingSplitBar
                  title="应收账款"
                  totalAmount={overview?.kpis.ar_total ?? "0.00"}
                  overdueAmount={getOverdue90(overview?.ar_aging)}
                  aging={overview?.ar_aging}
                  onViewDetail={() => jumpToAging("AR")}
                  totalTestId="kpi-ar-total"
                  normalLabel="正常账期 (0–90天)"
                  overdueLabel="超期 90 天以上"
                  linkHref="/invoices"
                  linkText="查看发票 →"
                />
                <AgingSplitBar
                  title="应付账款"
                  totalAmount={overview?.kpis.ap_total ?? "0.00"}
                  overdueAmount={getOverdue90(overview?.ap_aging)}
                  aging={overview?.ap_aging}
                  onViewDetail={() => jumpToAging("AP")}
                  normalLabel="正常账期 (0–90天)"
                  overdueLabel="超期 90 天以上"
                  linkHref="/banking"
                  linkText="核对流水 →"
                />
              </section>

              {/* 无框 4 列核心财务指标带 */}
              {dashLoading && !overview ? (
                <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  {Array.from({ length: 4 }).map((_, i) => (
                    <CardSkeleton key={i} className="h-20" />
                  ))}
                </section>
              ) : (
                <section className="grid gap-6 border-y border-[#eceef4] py-5 sm:grid-cols-2 lg:grid-cols-4">
                  <div>
                    <div className="text-[11px] text-[#8a92a6]">货币资金余额</div>
                    <div
                      data-testid="kpi-cash-balance"
                      className="num mt-1.5 font-mono text-2xl font-light tracking-tight text-[#1e2433]"
                    >
                      {formatRmb(overview?.kpis.cash_balance ?? "0.00")}
                    </div>
                    <Link
                      href="/banking"
                      className="mt-1 inline-block text-[11px] text-[#454a78] hover:underline"
                    >
                      银行流水 →
                    </Link>
                  </div>

                  <div className="lg:border-l lg:border-[#eceef4] lg:pl-6">
                    <div className="text-[11px] text-[#8a92a6]">本期营业收入</div>
                    <div
                      data-testid="kpi-month-revenue"
                      className="num mt-1.5 font-mono text-2xl font-light tracking-tight text-[#16794d]"
                    >
                      {formatRmb(overview?.kpis.month_revenue ?? "0.00")}
                    </div>
                    <div className="num mt-1 font-mono text-[11px] text-[#8a92a6]">
                      年累计 {formatRmb(overview?.kpis.ytd_revenue ?? "0.00")}
                    </div>
                  </div>

                  <div className="lg:border-l lg:border-[#eceef4] lg:pl-6">
                    <div className="text-[11px] text-[#8a92a6]">本期净利润</div>
                    <div
                      className={`num mt-1.5 font-mono text-2xl font-light tracking-tight ${
                        monthProfitPositive ? "text-[#1e2433]" : "text-rose-600"
                      }`}
                    >
                      {formatRmb(overview?.kpis.month_net_profit ?? "0.00")}
                    </div>
                    <div
                      className={`num mt-1 font-mono text-[11px] ${
                        ytdProfitPositive ? "text-[#8a92a6]" : "text-rose-600"
                      }`}
                    >
                      年累计 {formatRmb(overview?.kpis.ytd_net_profit ?? "0.00")} · 毛利率{" "}
                      {overview?.kpis.ytd_gross_margin_pct ?? "0.00%"}
                    </div>
                  </div>

                  <div className="lg:border-l lg:border-[#eceef4] lg:pl-6">
                    <div className="text-[11px] text-[#8a92a6]">年度综合税负</div>
                    <div className="num mt-1.5 font-mono text-2xl font-light tracking-tight text-[#454a78]">
                      {formatRmb(overview?.kpis.ytd_total_tax ?? "0.00")}
                    </div>
                    <Link
                      href="/tax"
                      className="mt-1 inline-block text-[11px] text-[#454a78] hover:underline"
                    >
                      税务中心 →
                    </Link>
                  </div>
                </section>
              )}

              {/* 全宽现金流趋势与等式汇总 */}
              <section className="space-y-4">
                <SectionHeader
                  title="现金流趋势"
                  action={
                    <Link
                      href="/banking"
                      className="text-xs font-medium text-[#454a78] transition hover:text-[#1e2433] hover:underline"
                    >
                      查看银行流水 →
                    </Link>
                  }
                />
                <CashFlowTrendChart data={overview?.cashflow_trend ?? []} />
              </section>

              {/* 损益趋势 + 年度税负汇总 */}
              <section className="grid gap-8 lg:grid-cols-12 lg:gap-10">
                <div className="min-w-0 space-y-4 lg:col-span-7">
                  <SectionHeader
                    title="收入 / 成本费用 / 净利润趋势"
                    action={
                      <Link
                        href="/reports"
                        className="text-xs font-medium text-[#454a78] transition hover:text-[#1e2433] hover:underline"
                      >
                        查看利润表 →
                      </Link>
                    }
                  />
                  <PnlTrendChart data={overview?.pnl_trend ?? []} />
                </div>

                <div className="min-w-0 space-y-4 text-xs lg:col-span-5">
                  <SectionHeader
                    title={`${overview?.tax_summary.tax_year ?? ""} 年度税负汇总`}
                    action={
                      <Link
                        href="/tax"
                        className="text-xs font-medium text-[#454a78] transition hover:text-[#1e2433] hover:underline"
                      >
                        税务中心 →
                      </Link>
                    }
                  />
                  <div className="divide-y divide-[#f0f2f7]">
                    {[
                      { label: "增值税", val: overview?.tax_summary.vat_payable_ytd ?? "0.00" },
                      {
                        label: "城建及附加",
                        val: overview?.tax_summary.surtax_payable_ytd ?? "0.00",
                      },
                      {
                        label: "企业所得税（累计预缴）",
                        val: overview?.tax_summary.cit_payable_ytd ?? "0.00",
                      },
                      {
                        label: "印花税及财产行为税",
                        val: overview?.tax_summary.stamp_duty_ytd ?? "0.00",
                      },
                      {
                        label: "代扣个人所得税",
                        val: overview?.tax_summary.iit_withheld_ytd ?? "0.00",
                      },
                    ].map((row) => (
                      <div key={row.label} className="flex items-center justify-between py-2">
                        <span className="text-[#525b73]">{row.label}</span>
                        <span className="num font-mono font-medium text-[#1e2433]">
                          {formatRmb(row.val)}
                        </span>
                      </div>
                    ))}
                    <div className="flex items-center justify-between py-2 font-semibold">
                      <span className="text-[#1e2433]">税费合计</span>
                      <span className="num font-mono text-[#454a78]">
                        {formatRmb(overview?.tax_summary.total_tax_ytd ?? "0.00")}
                      </span>
                    </div>
                    <div className="flex items-center justify-between py-2 text-[11px] text-[#16794d]">
                      <span>享受政策减免累计</span>
                      <span className="num font-mono font-medium">
                        {formatRmb(overview?.tax_summary.total_reduction_ytd ?? "0.00")}
                      </span>
                    </div>
                  </div>

                  {overview?.tax_summary.latest_health_scan && (
                    <Link
                      href="/tax"
                      className="mt-1 flex items-center justify-between gap-2 rounded-lg bg-[#f7f9fc] px-3 py-2 ring-1 ring-[#eaedf5] transition hover:bg-[#eef2fa]"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-[#168a5a]" />
                        <span className="truncate font-medium text-[#1e2433]">
                          风控体检（{overview.tax_summary.latest_health_scan.period}）
                        </span>
                        <span className="shrink-0 text-[11px] text-[#8a92a6]">
                          高危 {overview.tax_summary.latest_health_scan.high_risk_count} · 警示{" "}
                          {overview.tax_summary.latest_health_scan.warn_count}
                        </span>
                      </span>
                      <span className="num shrink-0 font-mono text-xs font-semibold text-[#1e2433]">
                        {overview.tax_summary.latest_health_scan.score} 分
                      </span>
                    </Link>
                  )}
                </div>
              </section>

              {/* 账龄明细无框表 + 财税待办 */}
              <section
                id="aging-detail-section"
                className="grid gap-8 lg:grid-cols-12 lg:gap-10"
              >
                <div className="min-w-0 space-y-4 lg:col-span-7">
                  <SectionHeader
                    title="往来账龄明细"
                    meta={`基准日 ${activeAging?.as_of_date ?? "--"}`}
                    action={
                      <SegmentedControl
                        size="sm"
                        value={agingTab}
                        options={AGING_OPTIONS}
                        onChange={setAgingTab}
                      />
                    }
                  />

                  {activeAging && (
                    <>
                      <AgingBars buckets={activeAging.buckets} />
                      <div className="overflow-x-auto pt-1">
                        <table className="fin-table-clean">
                          <thead>
                            <tr>
                              <th className="text-left">往来单位</th>
                              <th className="text-right">未结余额</th>
                              <th className="text-right">0-30天</th>
                              <th className="text-right">31-60天</th>
                              <th className="text-right">61-90天</th>
                              <th className="text-right">90天+</th>
                            </tr>
                          </thead>
                          <tbody>
                            {activeAging.top_counterparties.length === 0 ? (
                              <tr>
                                <td colSpan={6} className="py-6 text-center text-[#8a92a6]">
                                  暂无未结{agingTab === "AR" ? "应收" : "应付"}
                                </td>
                              </tr>
                            ) : (
                              activeAging.top_counterparties.map((cp) => (
                                <tr key={cp.counterparty_id}>
                                  <td className="font-medium text-[#1e2433]">
                                    {cp.counterparty_name}
                                  </td>
                                  <td className="num text-right font-mono font-semibold text-[#1e2433]">
                                    {formatRmb(cp.total)}
                                  </td>
                                  <td className="num text-right font-mono text-[#525b73]">
                                    {formatRmb(cp.days_0_30)}
                                  </td>
                                  <td className="num text-right font-mono text-[#525b73]">
                                    {formatRmb(cp.days_31_60)}
                                  </td>
                                  <td className="num text-right font-mono text-amber-700">
                                    {formatRmb(cp.days_61_90)}
                                  </td>
                                  <td className="num text-right font-mono text-[#cf4e57]">
                                    {formatRmb(cp.days_90_plus)}
                                  </td>
                                </tr>
                              ))
                            )}
                          </tbody>
                        </table>
                      </div>
                    </>
                  )}
                </div>

                <div className="min-w-0 space-y-4 text-xs lg:col-span-5">
                  <SectionHeader
                    title="财税待办与风险提醒"
                    action={
                      <Badge
                        tone={hasHighTodo ? "danger" : todoCount > 0 ? "warning" : "success"}
                      >
                        {todoCount} 项
                      </Badge>
                    }
                  />

                  {!overview || overview.todos.length === 0 ? (
                    <Alert tone="success" icon={<CheckCircle2 className="h-4 w-4" />}>
                      暂无待处理事项
                    </Alert>
                  ) : (
                    <div className="divide-y divide-[#f0f2f7]">
                      {overview.todos.map((todo) => (
                        <Link
                          key={todo.code}
                          href={todo.href}
                          className="group -mx-2 block rounded-lg px-2 py-2.5 transition hover:bg-[#f7f9fc]"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="inline-flex items-center gap-2 font-medium text-[#1e2433]">
                              {todo.severity === "HIGH" ? (
                                <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-[#cf4e57]" />
                              ) : (
                                <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-500" />
                              )}
                              {todo.title}
                            </span>
                            <span className="num rounded-full bg-[#f1f3f8] px-2 py-0.5 font-mono text-[10px] font-semibold text-[#525b73] group-hover:bg-white">
                              {todo.count}
                            </span>
                          </div>
                          <p className="mt-1 pl-5.5 text-[11px] text-[#8a92a6]">{todo.detail}</p>
                        </Link>
                      ))}
                    </div>
                  )}
                </div>
              </section>
            </>
          )
        )}
      </div>
    </AppShell>
  );
}
