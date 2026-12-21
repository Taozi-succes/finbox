"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { AlertCircle, CheckCircle2, Save, Scale } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import {
  ApiError,
  apiRequest,
  createIdempotencyKey,
  type OpeningBalanceRow,
  type OpeningBalancesResponse,
  type TrialBalanceSummary,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";

const CATEGORY_LABELS: Record<string, string> = {
  ASSET: "资产",
  LIABILITY: "负债",
  EQUITY: "所有者权益",
  COST: "成本",
  PROFIT_LOSS: "损益",
};

// 全整数分（BigInt）计算前端实时试算平衡，杜绝任何 JS 浮点误差
function toCents(raw: string): bigint {
  const s = raw.trim();
  if (!s) return BigInt(0);
  if (!/^\d+(\.\d{0,2})?$/.test(s)) return BigInt(0);
  const [intPart, fracPart = ""] = s.split(".");
  return BigInt(intPart) * BigInt(100) + BigInt(fracPart.padEnd(2, "0"));
}

function formatCents(cents: bigint): string {
  const neg = cents < BigInt(0);
  const abs = neg ? -cents : cents;
  const intStr = (abs / BigInt(100)).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const fracStr = (abs % BigInt(100)).toString().padStart(2, "0");
  return `${neg ? "-" : ""}¥${intStr}.${fracStr}`;
}

export default function OpeningBalancesPage() {
  const { activeBook, role, refreshBooks } = useAuth();
  const canEdit =
    role === "OWNER" ||
    role === "ADMIN" ||
    role === "CHIEF_ACCOUNTANT" ||
    role === "ACCOUNTANT";

  const [rows, setRows] = useState<OpeningBalanceRow[]>([]);
  const [drafts, setDrafts] = useState<Record<string, { debit: string; credit: string }>>({});
  const [dirtyIds, setDirtyIds] = useState<Set<string>>(new Set());
  const [serverSummary, setServerSummary] = useState<TrialBalanceSummary | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const loadData = useCallback(async () => {
    if (!activeBook) {
      setRows([]);
      setServerSummary(null);
      return;
    }
    setLoading(true);
    setMessage(null);
    try {
      const data = await apiRequest<OpeningBalancesResponse>(
        `/books/${activeBook.id}/opening-balances`,
      );
      setRows(data.rows);
      setServerSummary(data.trial_balance);
      const initial: Record<string, { debit: string; credit: string }> = {};
      for (const r of data.rows) {
        initial[r.account_id] = {
          debit: r.opening_debit === "0.00" ? "" : r.opening_debit,
          credit: r.opening_credit === "0.00" ? "" : r.opening_credit,
        };
      }
      setDrafts(initial);
      setDirtyIds(new Set());
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "加载期初余额失败",
      });
    } finally {
      setLoading(false);
    }
  }, [activeBook]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const updateCell = (accountId: string, side: "debit" | "credit", value: string) => {
    if (value && !/^\d*(\.\d{0,2})?$/.test(value)) return;
    setDrafts((prev) => ({
      ...prev,
      [accountId]: {
        debit: side === "debit" ? value : value ? "" : prev[accountId]?.debit ?? "",
        credit: side === "credit" ? value : value ? "" : prev[accountId]?.credit ?? "",
      },
    }));
    setDirtyIds((prev) => {
      const next = new Set(prev);
      next.add(accountId);
      return next;
    });
  };

  const liveTotals = useMemo(() => {
    let totalDr = BigInt(0);
    let totalCr = BigInt(0);
    let assetsNet = BigInt(0);

    for (const r of rows) {
      const d = drafts[r.account_id];
      const dr = toCents(d?.debit ?? "");
      const cr = toCents(d?.credit ?? "");
      totalDr += dr;
      totalCr += cr;
      if (r.category === "ASSET") assetsNet += dr - cr;
    }
    const diff = totalDr - totalCr;
    return {
      totalDr,
      totalCr,
      diff,
      balanced: diff === BigInt(0),
      assetsNet,
    };
  }, [rows, drafts]);

  const handleSave = async () => {
    if (!activeBook) return;
    const ids = Array.from(dirtyIds);
    if (ids.length === 0) {
      setMessage({ type: "ok", text: "当前没有待保存的修改" });
      return;
    }
    setSaving(true);
    setMessage(null);
    try {
      const items = ids.map((account_id) => {
        const d = drafts[account_id] ?? { debit: "", credit: "" };
        return {
          account_id,
          opening_debit: d.debit.trim() || "0.00",
          opening_credit: d.credit.trim() || "0.00",
        };
      });
      const res = await apiRequest<OpeningBalancesResponse>(
        `/books/${activeBook.id}/opening-balances`,
        {
          method: "PUT",
          idempotencyKey: createIdempotencyKey(),
          body: { items },
        },
      );
      setServerSummary(res.trial_balance);
      setDirtyIds(new Set());
      await refreshBooks(activeBook.id);
      setMessage({
        type: res.trial_balance.status === "BALANCED" ? "ok" : "err",
        text:
          res.trial_balance.status === "BALANCED"
            ? "期初余额已保存，借贷与会计恒等式校验平衡！"
            : `已保存，但当前借贷差额 ${res.trial_balance.opening_diff} 元，请继续调整至 0.00。`,
      });
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "保存期初余额失败",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleTrialBalance = async () => {
    if (!activeBook) return;
    setMessage(null);
    try {
      const summary = await apiRequest<TrialBalanceSummary>(
        `/books/${activeBook.id}/opening-balances/trial-balance`,
        { method: "POST" },
      );
      setServerSummary(summary);
      await refreshBooks(activeBook.id);
      setMessage({
        type: summary.status === "BALANCED" ? "ok" : "err",
        text:
          summary.status === "BALANCED"
            ? `服务端试算平衡通过：借方 ${summary.total_opening_debit} = 贷方 ${summary.total_opening_credit}`
            : `试算不平衡：差额 ${summary.opening_diff} 元（资产净额 ${summary.assets_net}）`,
      });
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "试算平衡失败",
      });
    }
  };

  const visibleRows = categoryFilter
    ? rows.filter((r) => r.category === categoryFilter)
    : rows;

  return (
    <AppShell>
      {!activeBook ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center">
          <div className="text-sm font-medium text-slate-700">请先创建企业账套</div>
          <Link
            href="/setup"
            className="mt-4 inline-flex items-center rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-700"
          >
            前往建账向导
          </Link>
        </div>
      ) : (
        <div className="space-y-4 pb-20">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-xl font-semibold text-slate-900">期初余额与试算平衡</h1>
              <p className="mt-0.5 text-xs text-slate-500">
                启用期间 <span className="num font-mono">{activeBook.start_period}</span> · 仅展示末级可记账科目，同一科目单边录入，输入即实时计算借贷差额
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void handleTrialBalance()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Scale className="h-3.5 w-3.5" />
                试算平衡校验
              </button>
              {canEdit && (
                <button
                  type="button"
                  disabled={saving || serverSummary?.opening_locked}
                  onClick={() => void handleSave()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
                >
                  <Save className="h-3.5 w-3.5" />
                  {saving ? "保存中…" : `保存期初余额${dirtyIds.size > 0 ? ` (${dirtyIds.size})` : ""}`}
                </button>
              )}
            </div>
          </div>

          {message && (
            <div
              className={`flex items-center gap-2 rounded-lg border px-4 py-2.5 text-xs ${
                message.type === "ok"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border-rose-200 bg-rose-50 text-rose-700"
              }`}
            >
              {message.type === "ok" ? (
                <CheckCircle2 className="h-4 w-4 shrink-0" />
              ) : (
                <AlertCircle className="h-4 w-4 shrink-0" />
              )}
              <span>{message.text}</span>
            </div>
          )}

          {/* 分类筛选 */}
          <div className="flex flex-wrap items-center gap-1 rounded-xl border border-slate-200 bg-white p-1.5">
            {[{ k: "", l: "全部末级科目" }, ...Object.entries(CATEGORY_LABELS).map(([k, l]) => ({ k, l }))].map(
              (tab) => (
                <button
                  key={tab.k || "ALL"}
                  type="button"
                  onClick={() => setCategoryFilter(tab.k)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    categoryFilter === tab.k
                      ? "bg-emerald-600 text-white"
                      : "text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {tab.l}
                </button>
              ),
            )}
          </div>

          {/* 高密度期初录入表格 */}
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[680px] border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                    <th className="px-4 py-2.5 text-left font-medium">编码</th>
                    <th className="px-4 py-2.5 text-left font-medium">科目名称</th>
                    <th className="px-4 py-2.5 text-left font-medium">大类</th>
                    <th className="px-4 py-2.5 text-center font-medium">方向</th>
                    <th className="px-4 py-2.5 text-right font-medium">期初借方（元）</th>
                    <th className="px-4 py-2.5 text-right font-medium">期初贷方（元）</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {loading ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                        正在加载末级科目…
                      </td>
                    </tr>
                  ) : (
                    visibleRows.map((r) => {
                      const d = drafts[r.account_id] ?? { debit: "", credit: "" };
                      return (
                        <tr key={r.account_id} className="hover:bg-slate-50/80">
                          <td className="num px-4 py-1.5 font-mono text-slate-700">{r.code}</td>
                          <td className="px-4 py-1.5 font-medium text-slate-900">{r.name}</td>
                          <td className="px-4 py-1.5 text-slate-500">
                            {CATEGORY_LABELS[r.category] ?? r.category}
                          </td>
                          <td className="px-4 py-1.5 text-center">
                            <span
                              className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                                r.normal_balance === "DEBIT"
                                  ? "bg-sky-50 text-sky-700"
                                  : "bg-amber-50 text-amber-700"
                              }`}
                            >
                              {r.normal_balance === "DEBIT" ? "借" : "贷"}
                            </span>
                          </td>
                          <td className="px-4 py-1.5 text-right">
                            <input
                              disabled={!canEdit || serverSummary?.opening_locked}
                              value={d.debit}
                              onChange={(e) => updateCell(r.account_id, "debit", e.target.value)}
                              placeholder="0.00"
                              className="num w-36 rounded border border-slate-200 bg-white px-2.5 py-1 text-right font-mono text-xs focus:border-teal-600 focus:outline-none disabled:bg-slate-100"
                            />
                          </td>
                          <td className="px-4 py-1.5 text-right">
                            <input
                              disabled={!canEdit || serverSummary?.opening_locked}
                              value={d.credit}
                              onChange={(e) => updateCell(r.account_id, "credit", e.target.value)}
                              placeholder="0.00"
                              className="num w-36 rounded border border-slate-200 bg-white px-2.5 py-1 text-right font-mono text-xs focus:border-teal-600 focus:outline-none disabled:bg-slate-100"
                            />
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* 吸底 TotalLines 试算平衡合计条 */}
          <div className="sticky bottom-3 z-20 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white/95 px-5 py-3 shadow-lg backdrop-blur">
            <div className="flex flex-wrap items-center gap-6 text-xs">
              <div>
                <div className="text-[11px] text-slate-400">借方合计</div>
                <div className="num text-base font-semibold text-slate-900">
                  {formatCents(liveTotals.totalDr)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-slate-400">贷方合计</div>
                <div className="num text-base font-semibold text-slate-900">
                  {formatCents(liveTotals.totalCr)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-slate-400">借贷差额</div>
                <div
                  className={`num text-base font-semibold ${
                    liveTotals.balanced ? "text-emerald-700" : "text-rose-600"
                  }`}
                >
                  {formatCents(liveTotals.diff)}
                </div>
              </div>
              <div className="hidden border-l border-slate-200 pl-6 sm:block">
                <div className="text-[11px] text-slate-400">资产净额</div>
                <div className="num text-sm font-medium text-slate-800">
                  {formatCents(liveTotals.assetsNet)}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              {liveTotals.balanced ? (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-700 ring-1 ring-emerald-600/20">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  借贷已平衡
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-3 py-1 text-xs font-medium text-rose-700 ring-1 ring-rose-600/20">
                  <AlertCircle className="h-3.5 w-3.5" />
                  借贷不平衡
                </span>
              )}
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
