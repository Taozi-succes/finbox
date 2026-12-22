"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  FileText,
  HardDrive,
  Landmark,
  Layers,
  ListTree,
  Lock,
  Plus,
  RefreshCw,
  Scale,
  Server,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Tags,
  TrendingUp,
  Users,
  Wallet,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { AgingBars, CashFlowTrendChart, PnlTrendChart } from "@/components/DashboardCharts";
import {
  ApiError,
  apiRequest,
  fetchReadyz,
  fetchStandardsMeta,
  type DashboardOverviewResponse,
  type ReadyzData,
  type StandardsMeta,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMoneyStr, toCents } from "@/lib/money";

interface RoadmapPhase {
  phase: string;
  title: string;
  status: "done" | "planned";
  summary: string;
}

const ROADMAP: RoadmapPhase[] = [
  {
    phase: "Phase 1",
    title: "工程底座、基础设施、核心数据模型与双准则种子数据",
    status: "done",
    summary: "PostgreSQL 17 / Redis 7 / SeaweedFS、双准则科目表、6 项税规种子与 12 张核心表。",
  },
  {
    phase: "Phase 2",
    title: "多租户鉴权、RBAC、全局隔离、幂等底座、一键建账与期初试算平衡",
    status: "done",
    summary: "Argon2id+JWT 轮换、ORM 自动隔离、Idempotency-Key、3 步向导、科目/辅助核算与期初平衡。",
  },
  {
    phase: "Phase 3",
    title: "不可变复式记账引擎、键盘流凭证工作台与期末结转向导",
    status: "done",
    summary: "凭证状态机、Redis+PG 分布式锁结账与税期锁账、批量审核过账、附件与 PDF 套打。",
  },
  {
    phase: "Phase 4",
    title: "六大账簿穿透查询与公式驱动三大财务报表",
    status: "done",
    summary: "报表 → 余额 → 明细 → 凭证抽屉穿透与电子税局同口径 Excel/PDF 导出。",
  },
  {
    phase: "Phase 5",
    title: "数电票（XML/PDF/OFD）解析、银行流水 5 步状态机与智能生凭证",
    status: "done",
    summary: "文件指纹防重、规则归类、智能匹配、内部互转排除与银行余额调节表。",
  },
  {
    phase: "Phase 6",
    title: "固定资产折旧与薪酬个税中心",
    status: "done",
    summary: "固定资产卡片/处置/自动计提折旧、累计预扣七级算税与自然人扣缴端导出。",
  },
  {
    phase: "Phase 7",
    title: "中国全税种核算、风控体检与电子税局申报辅助导出",
    status: "done",
    summary: "小规模/一般纳税人增值税、六税两费、小微企税、印花税、风控体检与电子税局导出包。",
  },
  {
    phase: "Phase 8",
    title: "老板经营驾驶舱、订阅配额/私有化 License 与生产一键交付包",
    status: "done",
    summary: "经营看板（趋势/现金流/FIFO账龄/税负/待办）、Ed25519 离线 License 与 AES-256-GCM 加密备份包。",
  },
];

function StatusPill({ status }: { status: "up" | "down" | "degraded" | "loading" }) {
  if (status === "up") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-600/20">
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
  const [months, setMonths] = useState<6 | 12>(6);
  const [agingTab, setAgingTab] = useState<"AR" | "AP">("AR");
  const [dashLoading, setDashLoading] = useState(false);
  const [dashError, setDashError] = useState<string | null>(null);
  const [overview, setOverview] = useState<DashboardOverviewResponse | null>(null);
  const dashReqIdRef = useRef(0);

  const [infraOpen, setInfraOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [readyz, setReadyz] = useState<ReadyzData | null>(null);
  const [readyzReachable, setReadyzReachable] = useState(false);
  const [readyzError, setReadyzError] = useState<string | undefined>();
  const [meta, setMeta] = useState<StandardsMeta | null>(null);
  const [expandedPhase, setExpandedPhase] = useState<string>("Phase 8");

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
      const qs = new URLSearchParams({ months: String(months), period: targetPeriod });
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

  const loadStatus = useCallback(async () => {
    setLoading(true);
    const [readyRes, metaRes] = await Promise.all([fetchReadyz(), fetchStandardsMeta()]);
    setReadyz(readyRes.data);
    setReadyzReachable(readyRes.reachable);
    setReadyzError(readyRes.ok ? undefined : readyRes.error ?? "服务未就绪");
    setMeta(metaRes.data);
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  const pgStatus = loading ? "loading" : readyz?.components.postgres.status ?? "down";
  const redisStatus = loading ? "loading" : readyz?.components.redis.status ?? "down";
  const storageStatus = loading ? "loading" : readyz?.components.storage.status ?? "down";
  const apiStatus = loading
    ? "loading"
    : readyz && !readyzError
      ? "up"
      : readyzReachable
        ? "degraded"
        : "down";

  const activeAging = overview ? (agingTab === "AR" ? overview.ar_aging : overview.ap_aging) : null;
  const sub = overview?.subscription;
  const monthProfitPositive = overview
    ? toCents(overview.kpis.month_net_profit) >= BigInt(0)
    : true;

  return (
    <AppShell>
      <div className="space-y-5">
        {books.length === 0 ? (
          <section className="flex flex-col items-start justify-between gap-4 rounded-xl border border-emerald-200 bg-gradient-to-r from-emerald-50 to-teal-50/60 p-6 md:flex-row md:items-center">
            <div>
              <div className="inline-flex items-center gap-1.5 rounded-full bg-white px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-600/20">
                <Sparkles className="h-3.5 w-3.5" />
                冷启动引导
              </div>
              <h1 className="mt-2 text-xl font-semibold text-slate-900">
                欢迎使用 {tenant?.name ?? "FinBox"}，先创建您的第一个企业账套
              </h1>
              <p className="mt-1 text-xs text-slate-600">
                3 步完成建账：自动导入《小企业会计准则》或《企业会计准则》科目树与默认税收政策，随后录入期初余额并试算平衡。
              </p>
            </div>
            <Link
              href="/setup"
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-emerald-600 px-5 py-2.5 text-sm font-medium text-white shadow-xs hover:bg-emerald-700"
            >
              <Plus className="h-4 w-4" />
              开始 3 步建账
            </Link>
          </section>
        ) : (
          activeBook && (
            <>
              {/* 顶部经营驾驶舱控制栏 */}
              <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white px-5 py-4">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h1 className="text-lg font-semibold text-slate-900">老板经营驾驶舱</h1>
                    <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-600/20">
                      {activeBook.taxpayer_type === "SMALL_SCALE" ? "小规模纳税人" : "一般纳税人"}
                    </span>
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                      {activeBook.accounting_standard === "SMALL_ENTERPRISE"
                        ? "小企业会计准则"
                        : "企业会计准则"}
                    </span>
                  </div>
                  <p className="num mt-0.5 font-mono text-xs text-slate-500">
                    {activeBook.name} · 信用代码 {activeBook.credit_code}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <label className="flex items-center gap-1.5 text-slate-600">
                    统计期间
                    <input
                      aria-label="驾驶舱统计期间"
                      value={period}
                      onChange={(e) =>
                        setPeriodOverride({ bookId: activeBook.id, period: e.target.value })
                      }
                      placeholder="YYYY-MM"
                      className="num w-24 rounded-lg border border-slate-200 px-2.5 py-1.5 font-mono text-xs"
                    />
                  </label>
                  <div className="flex rounded-lg border border-slate-200 bg-slate-50 p-0.5">
                    {([6, 12] as const).map((m) => (
                      <button
                        key={m}
                        type="button"
                        onClick={() => setMonths(m)}
                        className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                          months === m
                            ? "bg-white text-slate-900 shadow-xs"
                            : "text-slate-500 hover:text-slate-800"
                        }`}
                      >
                        近{m}月
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    disabled={dashLoading}
                    onClick={() => void loadDashboard()}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${dashLoading ? "animate-spin" : ""}`} />
                    刷新
                  </button>
                </div>
              </section>

              {/* 订阅到期/临期横幅 */}
              {sub && (sub.subscription_expired || (sub.days_until_expiry !== null && sub.days_until_expiry <= 15)) && (
                <div
                  className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs ${
                    sub.subscription_expired
                      ? "border-rose-200 bg-rose-50 text-rose-800"
                      : "border-amber-200 bg-amber-50 text-amber-800"
                  }`}
                >
                  <span className="flex items-center gap-2 font-medium">
                    <ShieldAlert className="h-4 w-4 shrink-0" />
                    {sub.subscription_expired
                      ? "企业订阅/授权已到期，当前处于只读查账模式。请续费或激活有效离线 License 以恢复写入。"
                      : `当前订阅套餐（${sub.plan}）将在 ${sub.days_until_expiry} 天后到期，建议提前续费。`}
                  </span>
                  <Link
                    href="/settings"
                    className="rounded-lg bg-white px-3 py-1 font-medium text-slate-800 ring-1 ring-slate-200 hover:bg-slate-50"
                  >
                    前往续费 / 激活 License
                  </Link>
                </div>
              )}

              {dashError && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
                  {dashError}
                </div>
              )}

              {/* 6 大核心 KPI 卡片 */}
              <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="flex items-center justify-between text-[11px] text-slate-500">
                    <span>货币资金余额</span>
                    <Wallet className="h-3.5 w-3.5 text-emerald-600" />
                  </div>
                  <div
                    data-testid="kpi-cash-balance"
                    className="num mt-1.5 font-mono text-lg font-semibold text-slate-900"
                  >
                    ¥{formatMoneyStr(overview?.kpis.cash_balance ?? "0.00")}
                  </div>
                  <div className="mt-0.5 text-[10px] text-slate-400">资产负债表口径</div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="flex items-center justify-between text-[11px] text-slate-500">
                    <span>本期营业收入</span>
                    <TrendingUp className="h-3.5 w-3.5 text-teal-600" />
                  </div>
                  <div
                    data-testid="kpi-month-revenue"
                    className="num mt-1.5 font-mono text-lg font-semibold text-emerald-700"
                  >
                    ¥{formatMoneyStr(overview?.kpis.month_revenue ?? "0.00")}
                  </div>
                  <div className="num mt-0.5 font-mono text-[10px] text-slate-400">
                    年累计 ¥{formatMoneyStr(overview?.kpis.ytd_revenue ?? "0.00")}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="flex items-center justify-between text-[11px] text-slate-500">
                    <span>本期净利润</span>
                    <BarChart3 className="h-3.5 w-3.5 text-sky-600" />
                  </div>
                  <div
                    className={`num mt-1.5 font-mono text-lg font-semibold ${
                      monthProfitPositive ? "text-sky-700" : "text-rose-600"
                    }`}
                  >
                    ¥{formatMoneyStr(overview?.kpis.month_net_profit ?? "0.00")}
                  </div>
                  <div className="num mt-0.5 text-[10px] text-slate-400">
                    年毛利率 {overview?.kpis.ytd_gross_margin_pct ?? "0.00%"}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="flex items-center justify-between text-[11px] text-slate-500">
                    <span>应收账款合计</span>
                    <FileText className="h-3.5 w-3.5 text-amber-600" />
                  </div>
                  <div
                    data-testid="kpi-ar-total"
                    className="num mt-1.5 font-mono text-lg font-semibold text-slate-900"
                  >
                    ¥{formatMoneyStr(overview?.kpis.ar_total ?? "0.00")}
                  </div>
                  <div className="num mt-0.5 font-mono text-[10px] text-rose-500">
                    90+天 ¥{formatMoneyStr(overview?.ar_aging.overdue_90_plus ?? "0.00")}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="flex items-center justify-between text-[11px] text-slate-500">
                    <span>应付账款合计</span>
                    <Landmark className="h-3.5 w-3.5 text-slate-500" />
                  </div>
                  <div className="num mt-1.5 font-mono text-lg font-semibold text-slate-900">
                    ¥{formatMoneyStr(overview?.kpis.ap_total ?? "0.00")}
                  </div>
                  <div className="num mt-0.5 font-mono text-[10px] text-slate-400">
                    预付抵扣 ¥{formatMoneyStr(overview?.ap_aging.advance_balance ?? "0.00")}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="flex items-center justify-between text-[11px] text-slate-500">
                    <span>年度综合税负</span>
                    <Scale className="h-3.5 w-3.5 text-indigo-600" />
                  </div>
                  <div className="num mt-1.5 font-mono text-lg font-semibold text-indigo-700">
                    ¥{formatMoneyStr(overview?.kpis.ytd_total_tax ?? "0.00")}
                  </div>
                  <div className="num mt-0.5 font-mono text-[10px] text-teal-600">
                    已减免 ¥{formatMoneyStr(overview?.tax_summary.total_reduction_ytd ?? "0.00")}
                  </div>
                </div>
              </section>

              {/* 双联经营趋势图 */}
              <section className="grid gap-4 lg:grid-cols-2">
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="mb-3 flex items-center justify-between">
                    <h2 className="text-sm font-semibold text-slate-900">收入 / 成本费用 / 净利润趋势</h2>
                    <Link href="/reports" className="text-[11px] text-teal-700 hover:underline">
                      查看利润表 →
                    </Link>
                  </div>
                  <PnlTrendChart data={overview?.pnl_trend ?? []} />
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="mb-3 flex items-center justify-between">
                    <h2 className="text-sm font-semibold text-slate-900">现金流趋势（自动排除现金互转）</h2>
                    <Link href="/banking" className="text-[11px] text-teal-700 hover:underline">
                      银行流水 →
                    </Link>
                  </div>
                  <CashFlowTrendChart data={overview?.cashflow_trend ?? []} />
                </div>
              </section>

              {/* 账龄分析 + 全税种税负汇总 */}
              <section className="grid gap-4 lg:grid-cols-3">
                <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 lg:col-span-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-sm font-semibold text-slate-900">往来账龄分析（FIFO 核销）</h2>
                      <p className="text-[11px] text-slate-400">
                        基准日 {activeAging?.as_of_date ?? "--"} · 先进先出自动扣减回款与付款
                      </p>
                    </div>
                    <div className="flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
                      <button
                        type="button"
                        onClick={() => setAgingTab("AR")}
                        className={`rounded-md px-3 py-1 font-medium ${
                          agingTab === "AR" ? "bg-white text-slate-900 shadow-xs" : "text-slate-500"
                        }`}
                      >
                        应收账款 (1122)
                      </button>
                      <button
                        type="button"
                        onClick={() => setAgingTab("AP")}
                        className={`rounded-md px-3 py-1 font-medium ${
                          agingTab === "AP" ? "bg-white text-slate-900 shadow-xs" : "text-slate-500"
                        }`}
                      >
                        应付账款 (2202)
                      </button>
                    </div>
                  </div>

                  {activeAging && (
                    <>
                      <AgingBars buckets={activeAging.buckets} />
                      <div className="overflow-x-auto rounded-lg border border-slate-100">
                        <table className="w-full border-collapse text-xs">
                          <thead>
                            <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                              <th className="px-3 py-2 text-left font-medium">往来单位</th>
                              <th className="px-3 py-2 text-right font-medium">未结余额</th>
                              <th className="px-3 py-2 text-right font-medium">0-30天</th>
                              <th className="px-3 py-2 text-right font-medium">31-60天</th>
                              <th className="px-3 py-2 text-right font-medium">61-90天</th>
                              <th className="px-3 py-2 text-right font-medium">90天+</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {activeAging.top_counterparties.length === 0 ? (
                              <tr>
                                <td colSpan={6} className="py-6 text-center text-slate-400">
                                  当前期间暂无未结{agingTab === "AR" ? "应收" : "应付"}余额
                                </td>
                              </tr>
                            ) : (
                              activeAging.top_counterparties.map((cp) => (
                                <tr key={cp.counterparty_id} className="hover:bg-slate-50/70">
                                  <td className="px-3 py-2 font-medium text-slate-800">
                                    {cp.counterparty_name}
                                  </td>
                                  <td className="num px-3 py-2 text-right font-mono font-semibold text-slate-900">
                                    ¥{formatMoneyStr(cp.total)}
                                  </td>
                                  <td className="num px-3 py-2 text-right font-mono text-slate-600">
                                    ¥{formatMoneyStr(cp.days_0_30)}
                                  </td>
                                  <td className="num px-3 py-2 text-right font-mono text-slate-600">
                                    ¥{formatMoneyStr(cp.days_31_60)}
                                  </td>
                                  <td className="num px-3 py-2 text-right font-mono text-amber-700">
                                    ¥{formatMoneyStr(cp.days_61_90)}
                                  </td>
                                  <td className="num px-3 py-2 text-right font-mono text-rose-600">
                                    ¥{formatMoneyStr(cp.days_90_plus)}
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

                {/* 全税种税负汇总与风控体检卡 */}
                <div className="space-y-4">
                  <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs">
                    <div className="mb-3 flex items-center justify-between">
                      <h2 className="text-sm font-semibold text-slate-900">
                        {overview?.tax_summary.tax_year ?? ""} 年度税负汇总
                      </h2>
                      <Link href="/tax" className="text-[11px] text-teal-700 hover:underline">
                        税务中心 →
                      </Link>
                    </div>
                    <div className="space-y-2">
                      {[
                        { label: "增值税", val: overview?.tax_summary.vat_payable_ytd ?? "0.00" },
                        { label: "城建及附加", val: overview?.tax_summary.surtax_payable_ytd ?? "0.00" },
                        { label: "企业所得税（累计预缴）", val: overview?.tax_summary.cit_payable_ytd ?? "0.00" },
                        { label: "印花税及财产行为税", val: overview?.tax_summary.stamp_duty_ytd ?? "0.00" },
                        { label: "代扣个人所得税", val: overview?.tax_summary.iit_withheld_ytd ?? "0.00" },
                      ].map((row) => (
                        <div key={row.label} className="flex items-center justify-between border-b border-slate-100 pb-1.5">
                          <span className="text-slate-600">{row.label}</span>
                          <span className="num font-mono font-medium text-slate-900">
                            ¥{formatMoneyStr(row.val)}
                          </span>
                        </div>
                      ))}
                      <div className="flex items-center justify-between pt-1 font-semibold">
                        <span className="text-slate-900">税费合计</span>
                        <span className="num font-mono text-indigo-700">
                          ¥{formatMoneyStr(overview?.tax_summary.total_tax_ytd ?? "0.00")}
                        </span>
                      </div>
                      <div className="flex items-center justify-between text-[11px] text-teal-700">
                        <span>享受政策减免累计</span>
                        <span className="num font-mono">
                          ¥{formatMoneyStr(overview?.tax_summary.total_reduction_ytd ?? "0.00")}
                        </span>
                      </div>
                    </div>

                    {overview?.tax_summary.latest_health_scan && (
                      <div className="mt-4 rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="flex items-center justify-between">
                          <span className="inline-flex items-center gap-1.5 font-medium text-slate-700">
                            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                            最近风控体检（{overview.tax_summary.latest_health_scan.period}）
                          </span>
                          <span className="num font-mono text-sm font-bold text-slate-900">
                            {overview.tax_summary.latest_health_scan.score} 分
                          </span>
                        </div>
                        <div className="mt-1 text-[11px] text-slate-500">
                          高危 {overview.tax_summary.latest_health_scan.high_risk_count} 项 · 警示{" "}
                          {overview.tax_summary.latest_health_scan.warn_count} 项
                        </div>
                      </div>
                    )}
                  </div>

                  {/* 实时待办中心 */}
                  <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs">
                    <h2 className="mb-3 text-sm font-semibold text-slate-900">
                      财税待办与风险提醒（{overview?.todos.length ?? 0}）
                    </h2>
                    {!overview || overview.todos.length === 0 ? (
                      <div className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-3 text-emerald-800">
                        <CheckCircle2 className="h-4 w-4 shrink-0" />
                        <span>当前期间账务与税务状态良好，暂无待处理事项。</span>
                      </div>
                    ) : (
                      <div className="space-y-2">
                        {overview.todos.map((todo) => (
                          <Link
                            key={todo.code}
                            href={todo.href}
                            className={`block rounded-lg border px-3 py-2.5 transition hover:shadow-xs ${
                              todo.severity === "HIGH"
                                ? "border-rose-200 bg-rose-50/60"
                                : todo.severity === "WARN"
                                  ? "border-amber-200 bg-amber-50/60"
                                  : "border-slate-200 bg-slate-50/60"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="inline-flex items-center gap-1.5 font-medium text-slate-900">
                                {todo.severity === "HIGH" ? (
                                  <ShieldAlert className="h-3.5 w-3.5 text-rose-600" />
                                ) : (
                                  <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                                )}
                                {todo.title}
                              </span>
                              <span className="num rounded-full bg-white px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-700">
                                {todo.count}
                              </span>
                            </div>
                            <p className="mt-1 text-[11px] text-slate-600">{todo.detail}</p>
                          </Link>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </section>

              {/* 常用工作台快捷入口 */}
              <section className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="mb-2.5 text-xs font-semibold text-slate-700">高频财务工作台</div>
                <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
                  {[
                    { href: "/vouchers/new", label: "录入记账凭证", icon: FileText },
                    { href: "/invoices", label: "数电票解析", icon: Sparkles },
                    { href: "/banking", label: "银行流水对账", icon: Landmark },
                    { href: "/assets", label: "固定资产折旧", icon: Layers },
                    { href: "/payroll", label: "薪酬个税中心", icon: Users },
                    { href: "/closing", label: "期末结转锁账", icon: Lock },
                    { href: "/ledgers", label: "六大账簿查询", icon: ListTree },
                    { href: "/reports", label: "三大财务报表", icon: Scale },
                    { href: "/aux-items", label: "五维辅助核算", icon: Tags },
                    { href: "/opening-balances", label: "期初余额平衡", icon: Scale },
                    { href: "/tax", label: "全税种申报", icon: Sparkles },
                    { href: "/settings", label: "订阅与 License", icon: ShieldCheck },
                  ].map((item) => {
                    const Icon = item.icon;
                    return (
                      <Link
                        key={item.href}
                        href={item.href}
                        className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-700 transition hover:border-teal-400 hover:bg-slate-50"
                      >
                        <span className="flex items-center gap-1.5 font-medium">
                          <Icon className="h-3.5 w-3.5 text-teal-600" />
                          {item.label}
                        </span>
                        <ArrowRight className="h-3 w-3 text-slate-400" />
                      </Link>
                    );
                  })}
                </div>
              </section>
            </>
          )
        )}

        {/* 可折叠基础设施探针与 8 阶段工程交付状态 */}
        <section className="rounded-xl border border-slate-200 bg-white">
          <button
            type="button"
            onClick={() => setInfraOpen((v) => !v)}
            className="flex w-full items-center justify-between px-5 py-3.5 text-left hover:bg-slate-50"
          >
            <div className="flex flex-wrap items-center gap-2.5 text-xs">
              {infraOpen ? (
                <ChevronDown className="h-4 w-4 text-slate-400" />
              ) : (
                <ChevronRight className="h-4 w-4 text-slate-400" />
              )}
              <span className="font-semibold text-slate-800">基础设施探针与 8 阶段交付状态</span>
              <StatusPill status={apiStatus} />
              <span className="num text-[11px] text-slate-400">
                PostgreSQL 17（33 张核心表）· Redis 7 · SeaweedFS S3
              </span>
            </div>
            <span className="text-[11px] text-slate-400">{infraOpen ? "收起" : "展开详情"}</span>
          </button>

          {infraOpen && (
            <div className="space-y-5 border-t border-slate-100 p-5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-800">实时依赖探针</span>
                <button
                  type="button"
                  onClick={() => void loadStatus()}
                  disabled={loading}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-60"
                >
                  <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
                  重新探测
                </button>
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                      <Server className="h-3.5 w-3.5 text-teal-600" />
                      FastAPI
                    </span>
                    <StatusPill status={apiStatus} />
                  </div>
                  <div className="num mt-1.5 text-base font-semibold text-slate-900">
                    v{readyz?.version ?? "0.1.0"} · {readyz?.deployment_mode ?? "SAAS"}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                      <Database className="h-3.5 w-3.5 text-emerald-600" />
                      PostgreSQL 17
                    </span>
                    <StatusPill status={pgStatus} />
                  </div>
                  <div className="num mt-1.5 text-base font-semibold text-slate-900">
                    {readyz?.components.postgres.latency_ms !== undefined
                      ? `${readyz.components.postgres.latency_ms} ms`
                      : "--"}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                      <Activity className="h-3.5 w-3.5 text-sky-600" />
                      Redis 7
                    </span>
                    <StatusPill status={redisStatus} />
                  </div>
                  <div className="num mt-1.5 text-base font-semibold text-slate-900">
                    {readyz?.components.redis.latency_ms !== undefined
                      ? `${readyz.components.redis.latency_ms} ms`
                      : "--"}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                      <HardDrive className="h-3.5 w-3.5 text-slate-600" />
                      SeaweedFS (S3)
                    </span>
                    <StatusPill status={storageStatus} />
                  </div>
                  <div className="num mt-1.5 text-base font-semibold text-slate-900">
                    {readyz?.components.storage.latency_ms !== undefined
                      ? `${readyz.components.storage.latency_ms} ms`
                      : "--"}
                  </div>
                </div>
              </div>

              <div className="grid gap-5 lg:grid-cols-5">
                <div className="space-y-2 lg:col-span-2">
                  <div className="text-xs font-semibold text-slate-800">已加载财税标准</div>
                  {(meta?.accounting_standards ?? []).map((std) => (
                    <div
                      key={std.code}
                      className="rounded-lg border border-slate-200/80 bg-slate-50 p-3 text-xs"
                    >
                      <div className="font-semibold text-slate-900">{std.name}</div>
                      <div className="num mt-1 flex items-center gap-3 text-slate-600">
                        <span>总数 {std.total_accounts}</span>
                        <span>末级 {std.leaf_accounts}</span>
                        <span>{std.max_level} 级树</span>
                      </div>
                    </div>
                  ))}
                  {meta && (
                    <div className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                      预置 <span className="num font-semibold">{meta.tax_policies.length}</span>{" "}
                      项版本化中国税收政策 ·{" "}
                      <span className="num font-semibold">{meta.report_templates.length}</span>{" "}
                      套报表公式模板
                    </div>
                  )}
                </div>

                <div className="divide-y divide-slate-100 rounded-lg border border-slate-200/80 lg:col-span-3">
                  {ROADMAP.map((item) => {
                    const isOpen = expandedPhase === item.phase;
                    return (
                      <div key={item.phase}>
                        <button
                          type="button"
                          onClick={() => setExpandedPhase(isOpen ? "" : item.phase)}
                          className="flex w-full items-center justify-between gap-3 px-3.5 py-2 text-left hover:bg-slate-50"
                        >
                          <span className="flex min-w-0 items-center gap-2">
                            {isOpen ? (
                              <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                            )}
                            <span className="shrink-0 rounded bg-emerald-600 px-1.5 py-0.5 text-[10px] font-medium text-white">
                              {item.phase}
                            </span>
                            <span className="truncate text-xs font-medium text-slate-900">
                              {item.title}
                            </span>
                          </span>
                          <span className="shrink-0 text-[11px] font-medium text-emerald-700">
                            已完成
                          </span>
                        </button>
                        {isOpen && (
                          <div className="border-t border-slate-100 bg-slate-50/70 px-10 py-2 text-xs text-slate-600">
                            {item.summary}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}
        </section>
      </div>
    </AppShell>
  );
}
