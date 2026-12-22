"use client";

import type { AgingBucketItem, CashFlowTrendPoint, PnlTrendPoint } from "@/lib/api";
import { formatCents, formatMoneyStr, toCents } from "@/lib/money";

function bigMax(vals: bigint[], floor: bigint): bigint {
  let max = floor;
  for (const v of vals) {
    const abs = v < BigInt(0) ? -v : v;
    if (abs > max) max = abs;
  }
  return max;
}

function ratio(val: bigint, max: bigint): number {
  if (max <= BigInt(0)) return 0;
  const scaled = (val * BigInt(1000)) / max;
  return Number(scaled) / 1000;
}

export function PnlTrendChart({ data }: { data: PnlTrendPoint[] }) {
  const width = 620;
  const height = 210;
  const padL = 14;
  const padR = 14;
  const padT = 18;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const zeroY = padT + plotH * 0.72;
  const upH = zeroY - padT;
  const downH = padT + plotH - zeroY;

  const points = data.map((d) => {
    const rev = toCents(d.revenue);
    const out = toCents(d.cost) + toCents(d.expenses);
    const net = toCents(d.net_profit);
    return { period: d.period, rev, out, net };
  });

  const maxPos = bigMax(
    points.flatMap((p) => [p.rev, p.out, p.net > BigInt(0) ? p.net : BigInt(0)]),
    BigInt(10000),
  );
  const maxNeg = bigMax(
    points.map((p) => (p.net < BigInt(0) ? -p.net : BigInt(0))),
    BigInt(1),
  );

  const slot = plotW / Math.max(points.length, 1);
  const barW = Math.min(20, slot * 0.28);

  const yForNet = (v: bigint) =>
    v >= BigInt(0) ? zeroY - ratio(v, maxPos) * upH : zeroY + ratio(-v, maxNeg) * downH;

  const linePath = points
    .map((p, idx) => {
      const cx = padL + slot * idx + slot / 2;
      const cy = yForNet(p.net);
      return `${idx === 0 ? "M" : "L"}${cx.toFixed(1)},${cy.toFixed(1)}`;
    })
    .join(" ");

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-600">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-xs bg-emerald-500" />
          营业收入
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-xs bg-slate-300" />
          成本与费用
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-0.5 w-4 bg-sky-600" />
          净利润
        </span>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-48 w-full overflow-visible"
        role="img"
        aria-label="收支与净利润趋势图"
      >
        <line
          x1={padL}
          y1={zeroY}
          x2={width - padR}
          y2={zeroY}
          stroke="#cbd5e1"
          strokeWidth="1"
        />
        {points.map((p, idx) => {
          const cx = padL + slot * idx + slot / 2;
          const revH = ratio(p.rev > BigInt(0) ? p.rev : BigInt(0), maxPos) * upH;
          const outH = ratio(p.out > BigInt(0) ? p.out : BigInt(0), maxPos) * upH;
          return (
            <g key={p.period}>
              <rect
                x={cx - barW - 1.5}
                y={zeroY - revH}
                width={barW}
                height={Math.max(revH, p.rev > BigInt(0) ? 2 : 0)}
                rx={2}
                fill="#10b981"
              />
              <rect
                x={cx + 1.5}
                y={zeroY - outH}
                width={barW}
                height={Math.max(outH, p.out > BigInt(0) ? 2 : 0)}
                rx={2}
                fill="#cbd5e1"
              />
              <text
                x={cx}
                y={height - 10}
                textAnchor="middle"
                className="fill-slate-500 font-mono text-[10px]"
              >
                {p.period.slice(2)}
              </text>
            </g>
          );
        })}
        {points.length > 1 && (
          <path d={linePath} fill="none" stroke="#0284c7" strokeWidth="2.2" />
        )}
        {points.map((p, idx) => {
          const cx = padL + slot * idx + slot / 2;
          const cy = yForNet(p.net);
          return <circle key={`dot-${p.period}`} cx={cx} cy={cy} r={3.5} fill="#0284c7" />;
        })}
      </svg>

      <div className="grid grid-cols-3 gap-2 border-t border-slate-100 pt-2 text-[11px] sm:grid-cols-6">
        {points.slice(-6).map((p) => (
          <div key={`m-${p.period}`} className="rounded bg-slate-50 px-2 py-1.5">
            <div className="num font-mono text-slate-400">{p.period}</div>
            <div className="num font-mono font-semibold text-emerald-700">
              收 ¥{formatCents(p.rev, false)}
            </div>
            <div
              className={`num font-mono ${p.net >= BigInt(0) ? "text-sky-700" : "text-rose-600"}`}
            >
              利 ¥{formatCents(p.net, false)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function CashFlowTrendChart({ data }: { data: CashFlowTrendPoint[] }) {
  const width = 620;
  const height = 210;
  const padL = 14;
  const padR = 14;
  const padT = 18;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const baseY = padT + plotH;

  const points = data.map((d) => ({
    period: d.period,
    inflow: toCents(d.inflow),
    outflow: toCents(d.outflow),
    ending: toCents(d.ending_cash),
  }));

  const maxFlow = bigMax(
    points.flatMap((p) => [p.inflow, p.outflow]),
    BigInt(10000),
  );
  const maxCash = bigMax(
    points.map((p) => (p.ending > BigInt(0) ? p.ending : BigInt(0))),
    BigInt(10000),
  );

  const slot = plotW / Math.max(points.length, 1);
  const barW = Math.min(20, slot * 0.28);

  const linePath = points
    .map((p, idx) => {
      const cx = padL + slot * idx + slot / 2;
      const cy = baseY - ratio(p.ending > BigInt(0) ? p.ending : BigInt(0), maxCash) * plotH;
      return `${idx === 0 ? "M" : "L"}${cx.toFixed(1)},${cy.toFixed(1)}`;
    })
    .join(" ");

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-600">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-xs bg-teal-500" />
          现金流入
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-xs bg-amber-400" />
          现金流出
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-0.5 w-4 bg-slate-800" />
          期末货币资金
        </span>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-48 w-full overflow-visible"
        role="img"
        aria-label="现金流入流出与期末余额趋势图"
      >
        <line
          x1={padL}
          y1={baseY}
          x2={width - padR}
          y2={baseY}
          stroke="#cbd5e1"
          strokeWidth="1"
        />
        {points.map((p, idx) => {
          const cx = padL + slot * idx + slot / 2;
          const inH = ratio(p.inflow, maxFlow) * plotH * 0.88;
          const outH = ratio(p.outflow, maxFlow) * plotH * 0.88;
          return (
            <g key={p.period}>
              <rect
                x={cx - barW - 1.5}
                y={baseY - inH}
                width={barW}
                height={Math.max(inH, p.inflow > BigInt(0) ? 2 : 0)}
                rx={2}
                fill="#14b8a6"
              />
              <rect
                x={cx + 1.5}
                y={baseY - outH}
                width={barW}
                height={Math.max(outH, p.outflow > BigInt(0) ? 2 : 0)}
                rx={2}
                fill="#fbbf24"
              />
              <text
                x={cx}
                y={height - 10}
                textAnchor="middle"
                className="fill-slate-500 font-mono text-[10px]"
              >
                {p.period.slice(2)}
              </text>
            </g>
          );
        })}
        {points.length > 1 && (
          <path d={linePath} fill="none" stroke="#1e293b" strokeWidth="2" strokeDasharray="4 2" />
        )}
        {points.map((p, idx) => {
          const cx = padL + slot * idx + slot / 2;
          const cy =
            baseY - ratio(p.ending > BigInt(0) ? p.ending : BigInt(0), maxCash) * plotH;
          return <circle key={`cd-${p.period}`} cx={cx} cy={cy} r={3} fill="#1e293b" />;
        })}
      </svg>

      <div className="grid grid-cols-3 gap-2 border-t border-slate-100 pt-2 text-[11px] sm:grid-cols-6">
        {points.slice(-6).map((p) => (
          <div key={`cm-${p.period}`} className="rounded bg-slate-50 px-2 py-1.5">
            <div className="num font-mono text-slate-400">{p.period}</div>
            <div className="num font-mono font-semibold text-teal-700">
              入 ¥{formatCents(p.inflow, false)}
            </div>
            <div className="num font-mono text-slate-700">
              余 ¥{formatCents(p.ending, false)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

const BUCKET_COLORS = [
  "bg-emerald-500",
  "bg-sky-500",
  "bg-amber-500",
  "bg-rose-500",
];

export function AgingBars({ buckets }: { buckets: AgingBucketItem[] }) {
  const total = buckets.reduce((acc, b) => acc + toCents(b.amount), BigInt(0));
  return (
    <div className="space-y-2.5">
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-100">
        {buckets.map((b, idx) => {
          const amt = toCents(b.amount);
          const pct = total > BigInt(0) ? Number((amt * BigInt(1000)) / total) / 10 : 0;
          if (pct <= 0) return null;
          return (
            <div
              key={b.bucket}
              className={BUCKET_COLORS[idx] ?? "bg-slate-400"}
              style={{ width: `${pct}%` }}
              title={`${b.label}: ¥${formatMoneyStr(b.amount)} (${b.ratio_pct})`}
            />
          );
        })}
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {buckets.map((b, idx) => (
          <div
            key={`lbl-${b.bucket}`}
            className="rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-2 text-xs"
          >
            <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
              <span
                className={`h-2 w-2 rounded-full ${BUCKET_COLORS[idx] ?? "bg-slate-400"}`}
              />
              {b.label}
            </div>
            <div className="num mt-0.5 font-mono font-semibold text-slate-900">
              ¥{formatMoneyStr(b.amount)}
            </div>
            <div className="num text-[10px] text-slate-400">{b.ratio_pct}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
