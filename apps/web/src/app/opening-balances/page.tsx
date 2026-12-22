"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, CheckCircle2, Save, Scale } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { useToast } from "@/components/ToastProvider";
import { NoBookEmptyState, PageHeader } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import {
  ApiError,
  apiRequest,
  createIdempotencyKey,
  type OpeningBalanceRow,
  type OpeningBalancesResponse,
  type TrialBalanceSummary,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatCents, toCents } from "@/lib/money";

const CATEGORY_LABELS: Record<string, string> = {
  ASSET: "资产",
  LIABILITY: "负债",
  EQUITY: "所有者权益",
  COST: "成本",
  PROFIT_LOSS: "损益",
};

const CATEGORY_OPTIONS = [
  { value: "", label: "全部末级科目" },
  ...Object.entries(CATEGORY_LABELS).map(([value, label]) => ({ value, label })),
];

export default function OpeningBalancesPage() {
  const { activeBook, role, refreshBooks } = useAuth();
  const toastApi = useToast();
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
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const activeBookId = activeBook?.id ?? null;

  const loadData = useCallback(async () => {
    if (!activeBookId) {
      setRows([]);
      setServerSummary(null);
      return;
    }
    setLoading(true);
    try {
      const data = await apiRequest<OpeningBalancesResponse>(
        `/books/${activeBookId}/opening-balances`,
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
      setErrorMsg(err instanceof ApiError ? err.message : "加载期初余额失败");
    } finally {
      setLoading(false);
    }
  }, [activeBookId]);

  useEffect(() => {
    setErrorMsg(null);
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
      toastApi.info("当前没有待保存的修改");
      return;
    }
    setSaving(true);
    setErrorMsg(null);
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
      if (res.trial_balance.status === "BALANCED") {
        toastApi.success("期初余额已保存，借贷与会计恒等式校验平衡！");
      } else {
        setErrorMsg(`已保存，当前借贷差额 ${res.trial_balance.opening_diff} 元`);
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "保存期初余额失败");
    } finally {
      setSaving(false);
    }
  };

  const handleTrialBalance = async () => {
    if (!activeBook) return;
    setErrorMsg(null);
    try {
      const summary = await apiRequest<TrialBalanceSummary>(
        `/books/${activeBook.id}/opening-balances/trial-balance`,
        { method: "POST" },
      );
      setServerSummary(summary);
      await refreshBooks(activeBook.id);
      if (summary.status === "BALANCED") {
        toastApi.success(
          `服务端试算平衡通过：借方 ${summary.total_opening_debit} = 贷方 ${summary.total_opening_credit}`,
        );
      } else {
        setErrorMsg(
          `试算不平衡：差额 ${summary.opening_diff} 元（资产净额 ${summary.assets_net}）`,
        );
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "试算平衡失败");
    }
  };

  const visibleRows = categoryFilter
    ? rows.filter((r) => r.category === categoryFilter)
    : rows;

  return (
    <AppShell>
      {!activeBook ? (
        <NoBookEmptyState />
      ) : (
        <div className="space-y-4 pb-20">
          <PageHeader
            title="期初余额"
            subtitle={`启用期间 ${activeBook.start_period}`}
            actions={
              <>
                <Button variant="outline" onClick={() => void handleTrialBalance()}>
                  <Scale className="h-3.5 w-3.5" />
                  试算平衡校验
                </Button>
                {canEdit && (
                  <Button
                    variant="primary"
                    disabled={saving || serverSummary?.opening_locked}
                    onClick={() => void handleSave()}
                  >
                    <Save className="h-3.5 w-3.5" />
                    {saving
                      ? "保存中…"
                      : `保存期初余额${dirtyIds.size > 0 ? ` (${dirtyIds.size})` : ""}`}
                  </Button>
                )}
              </>
            }
          />

          {errorMsg && (
            <Alert tone="danger" icon={<AlertCircle className="h-4 w-4" />}>
              {errorMsg}
            </Alert>
          )}

          <div className="border-y border-[#eceef4] py-2.5">
            <SegmentedControl
              size="sm"
              value={categoryFilter}
              options={CATEGORY_OPTIONS}
              onChange={setCategoryFilter}
            />
          </div>

          <div className="overflow-x-auto rounded-xl border border-[#e3e7f1] bg-white">
            <table className="fin-table min-w-[680px]">
              <thead>
                <tr>
                  <th className="text-left">编码</th>
                  <th className="text-left">科目名称</th>
                  <th className="text-left">大类</th>
                  <th className="text-center">方向</th>
                  <th className="text-right">期初借方（元）</th>
                  <th className="text-right">期初贷方（元）</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-[#8a92a6]">
                      加载中…
                    </td>
                  </tr>
                ) : (
                  visibleRows.map((r) => {
                    const d = drafts[r.account_id] ?? { debit: "", credit: "" };
                    return (
                      <tr key={r.account_id}>
                        <td className="num font-mono text-[#525b73]">{r.code}</td>
                        <td className="font-medium text-[#1e2433]">{r.name}</td>
                        <td className="text-[#8a92a6]">
                          {CATEGORY_LABELS[r.category] ?? r.category}
                        </td>
                        <td className="text-center">
                          <Badge tone={r.normal_balance === "DEBIT" ? "indigo" : "warning"}>
                            {r.normal_balance === "DEBIT" ? "借" : "贷"}
                          </Badge>
                        </td>
                        <td className="text-right">
                          <input
                            disabled={!canEdit || serverSummary?.opening_locked}
                            value={d.debit}
                            onChange={(e) => updateCell(r.account_id, "debit", e.target.value)}
                            placeholder="0.00"
                            className="num w-36 rounded-md border border-[#dfe4ee] bg-white px-2.5 py-1 text-right font-mono text-xs text-[#1e2433] transition focus:border-[#168a5a] focus:outline-none focus:ring-2 focus:ring-[#168a5a]/15 disabled:bg-[#f6f7fb]"
                          />
                        </td>
                        <td className="text-right">
                          <input
                            disabled={!canEdit || serverSummary?.opening_locked}
                            value={d.credit}
                            onChange={(e) => updateCell(r.account_id, "credit", e.target.value)}
                            placeholder="0.00"
                            className="num w-36 rounded-md border border-[#dfe4ee] bg-white px-2.5 py-1 text-right font-mono text-xs text-[#1e2433] transition focus:border-[#168a5a] focus:outline-none focus:ring-2 focus:ring-[#168a5a]/15 disabled:bg-[#f6f7fb]"
                          />
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {/* 吸底试算平衡合计条 */}
          <div className="sticky bottom-3 z-20 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[#e3e7f1] bg-white/95 px-5 py-3 shadow-[0_12px_32px_-12px_rgba(30,36,51,0.16)] backdrop-blur">
            <div className="flex flex-wrap items-center gap-6 text-xs">
              <div>
                <div className="text-[11px] text-[#8a92a6]">借方合计</div>
                <div className="num font-mono text-base font-medium text-[#1e2433]">
                  {formatCents(liveTotals.totalDr)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-[#8a92a6]">贷方合计</div>
                <div className="num font-mono text-base font-medium text-[#1e2433]">
                  {formatCents(liveTotals.totalCr)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-[#8a92a6]">借贷差额</div>
                <div
                  className={`num font-mono text-base font-semibold ${
                    liveTotals.balanced ? "text-[#16794d]" : "text-rose-600"
                  }`}
                >
                  {formatCents(liveTotals.diff)}
                </div>
              </div>
              <div className="hidden border-l border-[#eceef4] pl-6 sm:block">
                <div className="text-[11px] text-[#8a92a6]">资产净额</div>
                <div className="num font-mono text-sm font-medium text-[#2f364d]">
                  {formatCents(liveTotals.assetsNet)}
                </div>
              </div>
            </div>
            <div>
              {liveTotals.balanced ? (
                <Badge tone="success">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  借贷已平衡
                </Badge>
              ) : (
                <Badge tone="danger">
                  <AlertCircle className="h-3.5 w-3.5" />
                  借贷不平衡
                </Badge>
              )}
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
