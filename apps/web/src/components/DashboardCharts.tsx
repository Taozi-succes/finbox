"use client";

import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { AgingBucketItem, CashFlowTrendPoint, PnlTrendPoint } from "@/lib/api";
import { formatCents, formatRmb, toCents } from "@/lib/money";

function formatCompactYuan(value: number): string {
  const neg = value < 0;
  const abs = Math.abs(value);
  const prefix = neg ? "-" : "";
  if (abs >= 100000000) {
    const num = abs / 100000000;
    return `${prefix}${num >= 10 ? num.toFixed(0) : num.toFixed(1).replace(/\.0$/, "")}亿`;
  }
  if (abs >= 10000) {
    const num = abs / 10000;
    return `${prefix}${num >= 10 ? num.toFixed(0) : num.toFixed(1).replace(/\.0$/, "")}万`;
  }
  return `${prefix}${Math.round(abs).toLocaleString("en-US")}`;
}

function centsToChartNum(cents: bigint): number {
  return Number(cents) / 100;
}

function computeNiceAxis(
  minVal: number,
  maxVal: number,
  fallbackDomain: [number, number],
): { domain: [number, number]; ticks?: number[] } {
  const maxPos = Math.max(maxVal, 0);
  const maxNeg = Math.max(-minVal, 0);
  if (maxPos === 0 && maxNeg === 0) {
    return { domain: fallbackDomain };
  }

  const paddedPos = maxPos > 0 ? maxPos * 1.15 : 0;
  const paddedNeg = maxNeg > 0 ? maxNeg * 1.15 : 0;
  const rawStep = (paddedPos + paddedNeg) / 4.5;

  let step: number;
  if (rawStep < 10) {
    step = [1, 2, 5, 10].find((s) => s >= rawStep) ?? 10;
  } else {
    const exp = Math.pow(10, Math.floor(Math.log10(rawStep)));
    const frac = rawStep / exp;
    const mult = [1, 2, 2.5, 3, 5, 10].find((m) => m >= frac) ?? 10;
    step = Math.round(mult * exp);
  }
  if (!Number.isFinite(step) || step <= 0) {
    return { domain: fallbackDomain };
  }

  const posCount = maxPos > 0 ? Math.max(1, Math.ceil(paddedPos / step)) : 0;
  const negCount = maxNeg > 0 ? Math.max(1, Math.ceil(paddedNeg / step)) : 0;
  const ticks: number[] = [];
  for (let i = -negCount; i <= posCount; i += 1) {
    ticks.push(i * step);
  }

  return {
    domain: [-negCount * step, posCount * step],
    ticks,
  };
}

interface PnlChartDatum {
  period: string;
  label: string;
  revenueNum: number;
  outNum: number;
  netNum: number;
  revenueStr: string;
  costStr: string;
  expStr: string;
  netStr: string;
}

function PnlTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ payload?: PnlChartDatum }>;
}) {
  const item = active && payload && payload[0] ? payload[0].payload : null;
  if (!item) return null;
  return (
    <div className="w-52 rounded-xl border border-[#2f364d] bg-[#1e2433]/95 p-3 text-[11px] text-slate-100 shadow-xl">
      <div className="num mb-1.5 border-b border-white/10 pb-1 font-mono font-semibold text-white">
        {item.period}
      </div>
      <div className="space-y-1 font-mono">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[#96cf88]">营业收入</span>
          <span className="num">{formatRmb(item.revenueStr)}</span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-slate-300">营业成本</span>
          <span className="num">{formatRmb(item.costStr)}</span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-slate-300">期间费用</span>
          <span className="num">{formatRmb(item.expStr)}</span>
        </div>
        <div className="flex items-center justify-between gap-2 border-t border-white/10 pt-1">
          <span className="text-[#b8bce3]">净利润</span>
          <span className="num font-semibold text-white">{formatRmb(item.netStr)}</span>
        </div>
      </div>
    </div>
  );
}

export function PnlTrendChart({ data }: { data: PnlTrendPoint[] }) {
  const chartData: PnlChartDatum[] = data.map((d) => {
    const revCents = toCents(d.revenue);
    const costCents = toCents(d.cost);
    const expCents = toCents(d.expenses);
    const netCents = toCents(d.net_profit);
    return {
      period: d.period,
      label: `${d.period.slice(2, 4)}/${d.period.slice(5, 7)}`,
      revenueNum: centsToChartNum(revCents),
      outNum: centsToChartNum(costCents + expCents),
      netNum: centsToChartNum(netCents),
      revenueStr: d.revenue,
      costStr: d.cost,
      expStr: d.expenses,
      netStr: d.net_profit,
    };
  });

  const hasData = chartData.some(
    (p) => p.revenueNum !== 0 || p.outNum !== 0 || p.netNum !== 0,
  );
  const pnlAxis = computeNiceAxis(
    Math.min(0, ...chartData.map((p) => p.netNum)),
    Math.max(0, ...chartData.flatMap((p) => [p.revenueNum, p.outNum, p.netNum])),
    [0, 100],
  );

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-4 text-[11px] text-[#525b73]">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-[#74b466]" />
          营业收入
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-[#f1959b]" />
          成本与费用
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-[#55588b]" />
          净利润
        </span>
      </div>

      <div
        role="img"
        aria-label="收支与净利润趋势图"
        className="relative h-[252px] w-full min-w-0"
      >
        <ResponsiveContainer width="100%" height="100%" minWidth={0}>
          <ComposedChart data={chartData} margin={{ top: 12, right: 8, left: -8, bottom: 0 }}>
            <CartesianGrid stroke="#eceef4" strokeDasharray="3 3" vertical={false} />
            <XAxis
              dataKey="label"
              tick={{ fill: "#8a92a6", fontSize: 10 }}
              axisLine={{ stroke: "#e3e7f1" }}
              tickLine={false}
            />
            <YAxis
              domain={pnlAxis.domain}
              ticks={pnlAxis.ticks}
              tickFormatter={formatCompactYuan}
              tick={{ fill: "#8a92a6", fontSize: 10 }}
              axisLine={false}
              tickLine={false}
              width={54}
            />
            <ReferenceLine y={0} stroke="#dfe4ee" />
            <Tooltip
              cursor={{ fill: "rgba(85, 88, 139, 0.05)" }}
              content={<PnlTooltip />}
            />
            <Bar
              dataKey="revenueNum"
              fill="#74b466"
              radius={[3, 3, 0, 0]}
              barSize={16}
              isAnimationActive={false}
            />
            <Bar
              dataKey="outNum"
              fill="#f1959b"
              radius={[3, 3, 0, 0]}
              barSize={16}
              isAnimationActive={false}
            />
            <Line
              type="linear"
              dataKey="netNum"
              stroke="#55588b"
              strokeWidth={2}
              dot={{ r: 3.5, fill: "#55588b", stroke: "#ffffff", strokeWidth: 1.5 }}
              activeDot={{ r: 5, fill: "#55588b", stroke: "#ffffff", strokeWidth: 2 }}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>

        {!hasData && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
            <span className="rounded-full bg-white/95 px-3.5 py-1 text-[11px] text-[#8a92a6] ring-1 ring-[#e3e7f1]">
              暂无损益数据
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

interface CashChartDatum {
  period: string;
  label: string;
  inflowNum: number;
  outflowNegNum: number;
  netNum: number;
  inflowStr: string;
  outflowStr: string;
  netStr: string;
  endingStr: string;
}

function CashFlowTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ payload?: CashChartDatum }>;
}) {
  const item = active && payload && payload[0] ? payload[0].payload : null;
  if (!item) return null;
  return (
    <div className="w-52 rounded-xl border border-[#2f364d] bg-[#1e2433]/95 p-3 text-[11px] text-slate-100 shadow-xl">
      <div className="num mb-1.5 border-b border-white/10 pb-1 font-mono font-semibold text-white">
        {item.period}
      </div>
      <div className="space-y-1 font-mono">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[#96cf88]">现金流入</span>
          <span className="num">{formatRmb(item.inflowStr)}</span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[#f7a2a8]">现金流出</span>
          <span className="num">{formatRmb(item.outflowStr)}</span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[#b8bce3]">净现金流</span>
          <span className="num">{formatRmb(item.netStr)}</span>
        </div>
        <div className="flex items-center justify-between gap-2 border-t border-white/10 pt-1">
          <span className="text-slate-200">期末货币资金</span>
          <span className="num font-semibold text-white">{formatRmb(item.endingStr)}</span>
        </div>
      </div>
    </div>
  );
}

export function CashFlowTrendChart({ data }: { data: CashFlowTrendPoint[] }) {
  let totalInCents = BigInt(0);
  let totalOutCents = BigInt(0);
  let latestEndingCents = BigInt(0);

  const chartData: CashChartDatum[] = data.map((d) => {
    const inC = toCents(d.inflow);
    const outC = toCents(d.outflow);
    const netC = toCents(d.net_flow);
    totalInCents += inC;
    totalOutCents += outC;
    latestEndingCents = toCents(d.ending_cash);
    return {
      period: d.period,
      label: `${d.period.slice(2, 4)}/${d.period.slice(5, 7)}`,
      inflowNum: centsToChartNum(inC),
      outflowNegNum: -centsToChartNum(outC),
      netNum: centsToChartNum(netC),
      inflowStr: d.inflow,
      outflowStr: d.outflow,
      netStr: d.net_flow,
      endingStr: d.ending_cash,
    };
  });

  const totalNetCents = totalInCents - totalOutCents;
  const hasData = chartData.some(
    (p) => p.inflowNum !== 0 || p.outflowNegNum !== 0 || p.netNum !== 0,
  );
  const cfAxis = computeNiceAxis(
    Math.min(0, ...chartData.flatMap((p) => [p.outflowNegNum, p.netNum])),
    Math.max(0, ...chartData.flatMap((p) => [p.inflowNum, p.netNum])),
    [-100, 100],
  );

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_200px] lg:items-center">
      <div className="space-y-3 min-w-0">
        <div className="flex flex-wrap items-center gap-4 text-[11px] text-[#525b73]">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#74b466]" />
            现金流入
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#ef737d]" />
            现金流出
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#55588b]" />
            净现金流
          </span>
        </div>

        <div
          role="img"
          aria-label="现金流入流出与期末余额趋势图"
          className="relative h-[256px] w-full min-w-0"
        >
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart
              data={chartData}
              stackOffset="sign"
              margin={{ top: 14, right: 10, left: -6, bottom: 0 }}
            >
              <CartesianGrid stroke="#eceef4" strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="label"
                tick={{ fill: "#8a92a6", fontSize: 10 }}
                axisLine={{ stroke: "#e3e7f1" }}
                tickLine={false}
              />
              <YAxis
                domain={cfAxis.domain}
                ticks={cfAxis.ticks}
                tickFormatter={formatCompactYuan}
                tick={{ fill: "#8a92a6", fontSize: 10 }}
                axisLine={false}
                tickLine={false}
                width={54}
              />
              <ReferenceLine y={0} stroke="#cfd6e6" />
              <Tooltip
                cursor={{ fill: "rgba(85, 88, 139, 0.05)" }}
                content={<CashFlowTooltip />}
              />
              <Bar
                dataKey="inflowNum"
                stackId="cf"
                fill="#74b466"
                radius={[3, 3, 0, 0]}
                barSize={20}
                isAnimationActive={false}
              />
              <Bar
                dataKey="outflowNegNum"
                stackId="cf"
                fill="#ef737d"
                radius={[0, 0, 3, 3]}
                barSize={20}
                isAnimationActive={false}
              />
              <Line
                type="linear"
                dataKey="netNum"
                stroke="#55588b"
                strokeWidth={2}
                dot={{ r: 3.5, fill: "#55588b", stroke: "#ffffff", strokeWidth: 1.5 }}
                activeDot={{ r: 5, fill: "#55588b", stroke: "#ffffff", strokeWidth: 2 }}
                isAnimationActive={false}
              />
            </ComposedChart>
          </ResponsiveContainer>

          {!hasData && (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
              <span className="rounded-full bg-white/95 px-3.5 py-1 text-[11px] text-[#8a92a6] ring-1 ring-[#e3e7f1]">
                暂无资金流动数据
              </span>
            </div>
          )}
        </div>
      </div>

      {/* 等式汇总列（BigInt 精确求和） */}
      <div className="flex flex-row items-center justify-between gap-3 border-t border-[#eceef4] pt-4 text-center lg:flex-col lg:border-t-0 lg:border-l lg:pt-0 lg:pl-6">
        <div>
          <div className="num font-mono text-lg font-medium tracking-tight text-[#1e2433]">
            {formatCents(totalInCents, true)}
          </div>
          <div className="mt-0.5 text-[11px] font-medium text-[#5a9e4c]">期间总流入</div>
        </div>
        <div className="text-sm font-light text-[#8a92a6]">−</div>
        <div>
          <div className="num font-mono text-lg font-medium tracking-tight text-[#1e2433]">
            {formatCents(totalOutCents, true)}
          </div>
          <div className="mt-0.5 text-[11px] font-medium text-[#d85460]">期间总流出</div>
        </div>
        <div className="text-sm font-light text-[#8a92a6]">=</div>
        <div>
          <div
            className={`num font-mono text-lg font-semibold tracking-tight ${
              totalNetCents >= BigInt(0) ? "text-[#454a78]" : "text-rose-600"
            }`}
          >
            {formatCents(totalNetCents, true)}
          </div>
          <div className="mt-0.5 text-[11px] font-medium text-[#55588b]">净现金流</div>
        </div>
        {data.length > 0 && (
          <div className="hidden w-full border-t border-[#eceef4] pt-2.5 text-[11px] text-[#8a92a6] lg:block">
            期末资金{" "}
            <span className="num font-mono font-medium text-[#1e2433]">
              {formatCents(latestEndingCents, true)}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

const BUCKET_COLORS = ["bg-[#74b466]", "bg-[#f4d06f]", "bg-[#f2a65a]", "bg-[#ef737d]"];

export function AgingBars({ buckets }: { buckets: AgingBucketItem[] }) {
  const total = buckets.reduce((acc, b) => acc + toCents(b.amount), BigInt(0));
  return (
    <div className="space-y-2.5 rounded-xl bg-[#fafbfe] px-4 py-3 ring-1 ring-[#eceef4]">
      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-[#f1f3f8]">
        {buckets.map((b, idx) => {
          const amt = toCents(b.amount);
          const pct = total > BigInt(0) ? Number((amt * BigInt(1000)) / total) / 10 : 0;
          if (pct <= 0) return null;
          return (
            <div
              key={b.bucket}
              className={`h-full transition-all ${BUCKET_COLORS[idx] ?? "bg-slate-400"}`}
              style={{ width: `${pct}%` }}
              title={`${b.label}: ${formatRmb(b.amount)} (${b.ratio_pct})`}
            />
          );
        })}
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {buckets.map((b, idx) => (
          <div key={`lbl-${b.bucket}`} className="space-y-0.5">
            <div className="flex items-center gap-1.5 text-[11px] text-[#8a92a6]">
              <span className={`h-2 w-2 rounded-full ${BUCKET_COLORS[idx] ?? "bg-slate-400"}`} />
              {b.label}
            </div>
            <div className="num font-mono text-sm font-medium text-[#1e2433]">
              {formatRmb(b.amount)}
            </div>
            <div className="num text-[10px] text-[#a0a7b8]">{b.ratio_pct}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
