"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Lock,
  Plus,
  RotateCcw,
  ShieldCheck,
  Unlock,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import {
  ApiError,
  apiRequest,
  createIdempotencyKey,
  type ClosePeriodResult,
  type ClosingPreviewResponse,
  type FiscalPeriodItem,
  type LockModule,
  type PeriodBalancesResponse,
  type ReopenPeriodResult,
  type TransactionLockItem,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMoneyStr } from "@/lib/money";

const MODULE_LABELS: Record<LockModule, string> = {
  ALL: "全账套锁账",
  LEDGER: "总账凭证",
  INVOICE: "数电票",
  BANKING: "银行流水",
  PAYROLL: "薪酬个税",
  ASSET: "固定资产",
  TAX: "税务申报期",
};

export default function ClosingPage() {
  const { activeBook, role, refreshBooks } = useAuth();
  const canManage = role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";

  const [tab, setTab] = useState<"closing" | "locks">("closing");
  const [periods, setPeriods] = useState<FiscalPeriodItem[]>([]);
  const [selectedPeriod, setSelectedPeriod] = useState("");
  const [preview, setPreview] = useState<ClosingPreviewResponse | null>(null);
  const [balances, setBalances] = useState<PeriodBalancesResponse | null>(null);
  const [locks, setLocks] = useState<TransactionLockItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const [lockDrawerOpen, setLockDrawerOpen] = useState(false);
  const [lockModule, setLockModule] = useState<LockModule>("TAX");
  const [lockPeriod, setLockPeriod] = useState("");
  const [lockReason, setLockReason] = useState("");

  const [unlockTarget, setUnlockTarget] = useState<TransactionLockItem | null>(null);
  const [unlockReason, setUnlockReason] = useState("");

  const [reopenTarget, setReopenTarget] = useState<string | null>(null);
  const [reopenReason, setReopenReason] = useState("");

  const activeBookId = activeBook?.id ?? null;
  const activeBookCurrentPeriod = activeBook?.current_period ?? "";

  const loadAll = useCallback(async () => {
    if (!activeBookId) return;
    setLoading(true);
    try {
      const [pList, lList] = await Promise.all([
        apiRequest<FiscalPeriodItem[]>(`/books/${activeBookId}/periods`),
        apiRequest<TransactionLockItem[]>(`/books/${activeBookId}/locks`),
      ]);
      setPeriods(pList);
      setLocks(lList);
      const targetPeriod =
        selectedPeriod && pList.some((p) => p.period === selectedPeriod)
          ? selectedPeriod
          : activeBookCurrentPeriod;
      setSelectedPeriod(targetPeriod);
      setLockPeriod((prev) => prev || activeBookCurrentPeriod);

      const [prevRes, balRes] = await Promise.all([
        apiRequest<ClosingPreviewResponse>(
          `/books/${activeBookId}/periods/${targetPeriod}/closing-preview`,
        ),
        apiRequest<PeriodBalancesResponse>(
          `/books/${activeBookId}/periods/${targetPeriod}/balances`,
        ),
      ]);
      setPreview(prevRes);
      setBalances(balRes);
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "加载结账与锁账信息失败",
      });
    } finally {
      setLoading(false);
    }
  }, [activeBookId, activeBookCurrentPeriod, selectedPeriod]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleClosePeriod = async () => {
    if (!activeBook || !preview) return;
    setBusy(true);
    setMessage(null);
    try {
      const res = await apiRequest<ClosePeriodResult>(
        `/books/${activeBook.id}/periods/${preview.period}/close`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: { note: "期末结账向导执行" },
        },
      );
      await refreshBooks(activeBook.id);
      setSelectedPeriod(res.next_period);
      setMessage({
        type: "ok",
        text: `期间 ${res.closed_period} 结账成功！生成结转凭证 ${res.closing_voucher_nos.join("、") || "无（本期损益为零）"}，已切换至 ${res.next_period}，滚存 ${res.carried_forward_rows} 条余额。`,
      });
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "期末结账失败",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleReopen = async () => {
    if (!activeBook || !reopenTarget || reopenReason.trim().length < 2) return;
    setBusy(true);
    setMessage(null);
    try {
      const res = await apiRequest<ReopenPeriodResult>(
        `/books/${activeBook.id}/periods/${reopenTarget}/reopen`,
        {
          method: "POST",
          body: { reason: reopenReason.trim() },
        },
      );
      setReopenTarget(null);
      setReopenReason("");
      await refreshBooks(activeBook.id);
      setSelectedPeriod(res.reopened_period);
      setMessage({
        type: "ok",
        text: `已反结账回退至 ${res.reopened_period}，撤回结转凭证 ${res.removed_closing_voucher_count} 张`,
      });
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "反结账失败",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleCreateLock = async () => {
    if (!activeBook || !lockPeriod) return;
    setBusy(true);
    setMessage(null);
    try {
      await apiRequest(`/books/${activeBook.id}/locks`, {
        method: "POST",
        body: {
          module: lockModule,
          lock_period: lockPeriod,
          reason: lockReason.trim() || `${MODULE_LABELS[lockModule]}锁账`,
        },
      });
      setLockDrawerOpen(false);
      setLockReason("");
      setMessage({ type: "ok", text: `已启用 [${MODULE_LABELS[lockModule]}] 锁账（截至 ${lockPeriod}）` });
      await loadAll();
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "创建锁账失败",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleUnlock = async () => {
    if (!activeBook || !unlockTarget || unlockReason.trim().length < 2) return;
    setBusy(true);
    setMessage(null);
    try {
      await apiRequest(`/books/${activeBook.id}/locks/${unlockTarget.id}/unlock`, {
        method: "POST",
        body: { unlock_reason: unlockReason.trim() },
      });
      setUnlockTarget(null);
      setUnlockReason("");
      setMessage({ type: "ok", text: "锁账已解除并写入审计日志" });
      await loadAll();
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "解锁失败",
      });
    } finally {
      setBusy(false);
    }
  };

  const latestClosedPeriod = (() => {
    const curIdx = periods.findIndex((p) => p.period === activeBook?.current_period);
    if (curIdx >= 0 && periods[curIdx + 1]?.status === "CLOSED") {
      return periods[curIdx + 1].period;
    }
    return null;
  })();

  return (
    <AppShell>
      {!activeBook ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center">
          <div className="text-sm font-medium text-slate-700">尚未创建企业账套</div>
          <Link
            href="/setup"
            className="mt-4 inline-flex items-center rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-700"
          >
            前往建账向导
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-xl font-semibold text-slate-900">期末结转与模块锁账</h1>
              <p className="mt-0.5 text-xs text-slate-500">
                Redis 分布式锁 + PostgreSQL 事务锁双重保护 · 自动结转损益、年末本年利润与独立税期锁账
              </p>
            </div>
            <div className="flex items-center gap-1 rounded-xl border border-slate-200 bg-white p-1">
              <button
                type="button"
                onClick={() => setTab("closing")}
                className={`rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
                  tab === "closing" ? "bg-emerald-600 text-white" : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                期末结转向导
              </button>
              <button
                type="button"
                onClick={() => setTab("locks")}
                className={`rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
                  tab === "locks" ? "bg-emerald-600 text-white" : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                模块/税期锁账 ({locks.filter((l) => l.is_active).length})
              </button>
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

          {tab === "closing" ? (
            <div className="space-y-4">
              {/* 会计期间时间轴 */}
              <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3">
                {periods.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setSelectedPeriod(p.period)}
                    className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs transition ${
                      selectedPeriod === p.period
                        ? "border-emerald-500 bg-emerald-50 text-emerald-900"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    <span className="num font-mono font-semibold">{p.period}</span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                        p.status === "OPEN"
                          ? "bg-sky-50 text-sky-700"
                          : p.status === "CLOSED"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-slate-200 text-slate-700"
                      }`}
                    >
                      {p.status === "OPEN" ? "未结账" : p.status === "CLOSED" ? "已结账" : "已锁定"}
                    </span>
                    <span className="num text-[10px] text-slate-400">
                      {p.total_vouchers}张
                    </span>
                  </button>
                ))}
              </div>

              {loading || !preview ? (
                <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-400">
                  正在执行结账前置体检…
                </div>
              ) : (
                <div className="grid gap-4 lg:grid-cols-5">
                  {/* 左侧：6 项结账体检清单 */}
                  <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-3">
                    <div className="flex items-center justify-between">
                      <h2 className="text-sm font-semibold text-slate-900">
                        期间 {preview.period} 结账前置体检
                      </h2>
                      {preview.can_close ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700">
                          <ShieldCheck className="h-3.5 w-3.5" />
                          可安全结账
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-0.5 text-[11px] font-medium text-rose-700">
                          <AlertCircle className="h-3.5 w-3.5" />
                          存在阻断项
                        </span>
                      )}
                    </div>

                    <div className="mt-3 divide-y divide-slate-100">
                      {preview.checks.map((c) => (
                        <div key={c.code} className="flex items-start justify-between gap-4 py-2.5 text-xs">
                          <div className="flex items-start gap-2">
                            {c.passed ? (
                              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                            ) : c.severity === "WARNING" ? (
                              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
                            ) : (
                              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                            )}
                            <div>
                              <div className="font-medium text-slate-900">{c.label}</div>
                              <div className="mt-0.5 text-[11px] text-slate-500">{c.message}</div>
                            </div>
                          </div>
                          <span className="shrink-0 text-[10px] text-slate-400">
                            {c.severity === "BLOCKER" ? "必检" : "提醒"}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* 右侧：损益结转预览与操作 */}
                  <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 lg:col-span-2">
                    <div className="space-y-3 text-xs">
                      <h2 className="text-sm font-semibold text-slate-900">
                        损益结转预览{preview.pnl_preview.is_year_end ? "（年末决算）" : ""}
                      </h2>
                      <div className="space-y-2 rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="flex justify-between">
                          <span className="text-slate-500">收入类合计</span>
                          <span className="num font-mono font-medium text-slate-900">
                            ¥{formatMoneyStr(preview.pnl_preview.revenue_total)}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-500">成本费用合计</span>
                          <span className="num font-mono font-medium text-slate-900">
                            ¥{formatMoneyStr(preview.pnl_preview.expense_total)}
                          </span>
                        </div>
                        <div className="flex justify-between border-t border-slate-200 pt-2 font-semibold">
                          <span className="text-slate-700">本期净利润</span>
                          <span className="num font-mono text-emerald-700">
                            ¥{formatMoneyStr(preview.pnl_preview.net_profit)}
                          </span>
                        </div>
                        {preview.pnl_preview.is_year_end && (
                          <div className="mt-2 rounded bg-amber-50 p-2 text-[11px] text-amber-800">
                            年末 12 月将自动把 {preview.pnl_preview.profit_account_code}{" "}
                            {preview.pnl_preview.profit_account_name}（预计 ¥
                            {formatMoneyStr(preview.pnl_preview.year_end_profit_to_transfer)}）结转至{" "}
                            {preview.pnl_preview.retained_account_code}{" "}
                            {preview.pnl_preview.retained_account_name}，并将下年 YTD 清零。
                          </div>
                        )}
                      </div>
                    </div>

                    <div className="mt-5 space-y-2">
                      {canManage && preview.period_status === "OPEN" && (
                        <button
                          type="button"
                          disabled={busy || !preview.can_close}
                          onClick={() => void handleClosePeriod()}
                          className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                        >
                          <Lock className="h-3.5 w-3.5" />
                          {busy ? "正在执行结账…" : `执行期末结账（${preview.period} → ${preview.next_period}）`}
                        </button>
                      )}
                      {canManage && latestClosedPeriod === preview.period && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => setReopenTarget(preview.period)}
                          className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-xs font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-60"
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                          反结账回退至 {preview.period}
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* 期间科目余额核对表 */}
              {balances && (
                <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs">
                    <span className="font-semibold text-slate-800">
                      期间 {balances.period} 科目余额核对表（{balances.rows.length} 条）
                    </span>
                    <span
                      className={`font-medium ${
                        balances.is_ending_balanced ? "text-emerald-700" : "text-rose-600"
                      }`}
                    >
                      期末借方 ¥{formatMoneyStr(balances.total_ending_debit)} / 贷方 ¥
                      {formatMoneyStr(balances.total_ending_credit)}
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[720px] border-collapse text-xs">
                      <thead>
                        <tr className="border-b border-slate-100 text-slate-500">
                          <th className="px-4 py-2 text-left font-medium">编码</th>
                          <th className="px-4 py-2 text-left font-medium">科目名称</th>
                          <th className="px-4 py-2 text-right font-medium">期初借方</th>
                          <th className="px-4 py-2 text-right font-medium">期初贷方</th>
                          <th className="px-4 py-2 text-right font-medium">本期借方</th>
                          <th className="px-4 py-2 text-right font-medium">本期贷方</th>
                          <th className="px-4 py-2 text-right font-medium">期末借方</th>
                          <th className="px-4 py-2 text-right font-medium">期末贷方</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {balances.rows.length === 0 ? (
                          <tr>
                            <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                              本期间暂无发生额或余额记录
                            </td>
                          </tr>
                        ) : (
                          balances.rows.map((r) => (
                            <tr key={`${r.account_id}-${r.aux_hash}`} className="hover:bg-slate-50">
                              <td className="num px-4 py-2 font-mono text-slate-600">{r.code}</td>
                              <td className="px-4 py-2 font-medium text-slate-900">{r.name}</td>
                              <td className="num px-4 py-2 text-right font-mono">{formatMoneyStr(r.opening_debit, true)}</td>
                              <td className="num px-4 py-2 text-right font-mono">{formatMoneyStr(r.opening_credit, true)}</td>
                              <td className="num px-4 py-2 text-right font-mono">{formatMoneyStr(r.period_debit, true)}</td>
                              <td className="num px-4 py-2 text-right font-mono">{formatMoneyStr(r.period_credit, true)}</td>
                              <td className="num px-4 py-2 text-right font-mono font-medium">{formatMoneyStr(r.ending_debit, true)}</td>
                              <td className="num px-4 py-2 text-right font-mono font-medium">{formatMoneyStr(r.ending_credit, true)}</td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-500">
                  税期锁账（TAX）或全账套锁账（ALL）生效后，将阻止对应截止日期及以前的凭证新增/修改/过账/反结账操作。
                </p>
                {canManage && (
                  <button
                    type="button"
                    onClick={() => setLockDrawerOpen(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-700"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    新增锁账规则
                  </button>
                )}
              </div>

              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                      <th className="px-4 py-2.5 text-left font-medium">锁定模块</th>
                      <th className="px-4 py-2.5 text-left font-medium">锁账截止日</th>
                      <th className="px-4 py-2.5 text-left font-medium">原因</th>
                      <th className="px-4 py-2.5 text-center font-medium">状态</th>
                      <th className="px-4 py-2.5 text-left font-medium">操作人</th>
                      <th className="px-4 py-2.5 text-right font-medium">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {locks.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                          当前暂无锁账记录
                        </td>
                      </tr>
                    ) : (
                      locks.map((l) => (
                        <tr key={l.id} className="hover:bg-slate-50">
                          <td className="px-4 py-2.5 font-medium text-slate-900">
                            {MODULE_LABELS[l.module] ?? l.module}
                          </td>
                          <td className="num px-4 py-2.5 font-mono text-slate-700">{l.lock_date}</td>
                          <td className="px-4 py-2.5 text-slate-600">
                            {l.reason}
                            {!l.is_active && l.unlock_reason && (
                              <span className="ml-2 text-[11px] text-slate-400">
                                （解锁原因：{l.unlock_reason}）
                              </span>
                            )}
                          </td>
                          <td className="px-4 py-2.5 text-center">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                l.is_active
                                  ? "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20"
                                  : "bg-slate-100 text-slate-500"
                              }`}
                            >
                              {l.is_active ? "生效中" : "已解锁"}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-slate-500">{l.locked_by_name ?? "-"}</td>
                          <td className="px-4 py-2.5 text-right">
                            {l.is_active && canManage && (
                              <button
                                type="button"
                                onClick={() => {
                                  setUnlockTarget(l);
                                  setUnlockReason("");
                                }}
                                className="inline-flex items-center gap-1 text-teal-700 hover:underline"
                              >
                                <Unlock className="h-3 w-3" />
                                解锁
                              </button>
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* 新增锁账抽屉 */}
      <Drawer
        open={lockDrawerOpen}
        onClose={() => setLockDrawerOpen(false)}
        title="新增独立模块 / 税期锁账"
        subtitle="锁定截止日及之前的单据将受到严格写保护"
        footer={
          <>
            <button
              type="button"
              onClick={() => setLockDrawerOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-1.5 text-xs text-slate-700 hover:bg-slate-100"
            >
              取消
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleCreateLock()}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
            >
              确认锁账
            </button>
          </>
        }
      >
        <div className="space-y-4 text-xs">
          <div>
            <label className="mb-1 block font-medium text-slate-700">锁定模块</label>
            <select
              value={lockModule}
              onChange={(e) => setLockModule(e.target.value as LockModule)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              {Object.entries(MODULE_LABELS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v} ({k})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-medium text-slate-700">锁定期间（截至月末）</label>
            <input
              type="month"
              value={lockPeriod}
              onChange={(e) => setLockPeriod(e.target.value)}
              className="num w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="mb-1 block font-medium text-slate-700">锁账原因</label>
            <input
              value={lockReason}
              onChange={(e) => setLockReason(e.target.value)}
              placeholder="例如：已完成 2026-12 增值税与附加税申报"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
        </div>
      </Drawer>

      {/* 反结账弹窗 */}
      {reopenTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="fixed inset-0 bg-slate-900/40" onClick={() => setReopenTarget(null)} aria-hidden="true" />
          <div className="relative z-10 w-full max-w-md rounded-xl border border-slate-200 bg-white p-5 shadow-2xl">
            <h3 className="text-sm font-semibold text-slate-900">确认反结账回退至 {reopenTarget}</h3>
            <p className="mt-1 text-xs text-slate-500">
              将自动撤回并删除 {reopenTarget} 的系统结转凭证，并清理下一期滚存余额。
            </p>
            <input
              value={reopenReason}
              onChange={(e) => setReopenReason(e.target.value)}
              placeholder="请输入反结账原因（必填，至少 2 个字）"
              className="mt-3 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setReopenTarget(null)}
                className="rounded-lg border border-slate-200 px-3.5 py-1.5 text-xs text-slate-600"
              >
                取消
              </button>
              <button
                type="button"
                disabled={busy || reopenReason.trim().length < 2}
                onClick={() => void handleReopen()}
                className="rounded-lg bg-amber-600 px-4 py-1.5 text-xs font-medium text-white disabled:opacity-50"
              >
                确认反结账
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 解锁弹窗 */}
      {unlockTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="fixed inset-0 bg-slate-900/40" onClick={() => setUnlockTarget(null)} aria-hidden="true" />
          <div className="relative z-10 w-full max-w-md rounded-xl border border-slate-200 bg-white p-5 shadow-2xl">
            <h3 className="text-sm font-semibold text-slate-900">
              解除 [{MODULE_LABELS[unlockTarget.module]}] 锁账
            </h3>
            <p className="mt-1 text-xs text-slate-500">
              原锁账截止日：{unlockTarget.lock_date}（原因：{unlockTarget.reason}）
            </p>
            <input
              value={unlockReason}
              onChange={(e) => setUnlockReason(e.target.value)}
              placeholder="请输入解锁原因（必填，将记录至审计日志）"
              className="mt-3 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setUnlockTarget(null)}
                className="rounded-lg border border-slate-200 px-3.5 py-1.5 text-xs text-slate-600"
              >
                取消
              </button>
              <button
                type="button"
                disabled={busy || unlockReason.trim().length < 2}
                onClick={() => void handleUnlock()}
                className="rounded-lg bg-teal-700 px-4 py-1.5 text-xs font-medium text-white disabled:opacity-50"
              >
                确认解锁
              </button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
