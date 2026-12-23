"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Lock,
  Plus,
  RotateCcw,
  ShieldCheck,
  Unlock,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { NoBookEmptyState, PageHeader, TableSkeleton } from "@/components/UiPrimitives";
import { useToast } from "@/components/ToastProvider";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PeriodInput } from "@/components/ui/period-input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { NativeSelect } from "@/components/ui/select";
import {
  ApiError,
  apiRequest,
  createIdempotencyKey,
  type ClosePeriodResult,
  type ClosingPreviewResponse,
  type FiscalPeriodItem,
  type LockModule,
  type MonthEndChecklistResponse,
  type PeriodBalancesResponse,
  type ReopenPeriodResult,
  type TransactionLockItem,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMoneyStr, formatRmb } from "@/lib/money";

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
  const toastApi = useToast();
  const canManage = role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";

  const [tab, setTab] = useState<"closing" | "locks">("closing");
  const [periods, setPeriods] = useState<FiscalPeriodItem[]>([]);
  const [selectedPeriod, setSelectedPeriod] = useState("");
  const [preview, setPreview] = useState<ClosingPreviewResponse | null>(null);
  const [monthEnd, setMonthEnd] = useState<MonthEndChecklistResponse | null>(null);
  const [balances, setBalances] = useState<PeriodBalancesResponse | null>(null);
  const [locks, setLocks] = useState<TransactionLockItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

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

      const [prevRes, balRes, meRes] = await Promise.all([
        apiRequest<ClosingPreviewResponse>(
          `/books/${activeBookId}/periods/${targetPeriod}/closing-preview`,
        ),
        apiRequest<PeriodBalancesResponse>(
          `/books/${activeBookId}/periods/${targetPeriod}/balances`,
        ),
        apiRequest<MonthEndChecklistResponse>(
          `/books/${activeBookId}/periods/${targetPeriod}/month-end-checklist`,
        ).catch(() => null),
      ]);
      setPreview(prevRes);
      setBalances(balRes);
      setMonthEnd(meRes);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "加载结账与锁账信息失败");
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
    setErrorMsg(null);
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
      toastApi.success(
        `期间 ${res.closed_period} 结账成功！生成结转凭证 ${res.closing_voucher_nos.join("、") || "无（本期损益为零）"}，已切换至 ${res.next_period}，滚存 ${res.carried_forward_rows} 条余额。`,
      );
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "期末结账失败");
    } finally {
      setBusy(false);
    }
  };

  const handleReopen = async () => {
    if (!activeBook || !reopenTarget || reopenReason.trim().length < 2) return;
    setBusy(true);
    setErrorMsg(null);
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
      toastApi.success(
        `已反结账回退至 ${res.reopened_period}，撤回结转凭证 ${res.removed_closing_voucher_count} 张`,
      );
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "反结账失败");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateLock = async () => {
    if (!activeBook || !lockPeriod) return;
    setBusy(true);
    setErrorMsg(null);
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
      toastApi.success(`已启用 [${MODULE_LABELS[lockModule]}] 锁账（截至 ${lockPeriod}）`);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "创建锁账失败");
    } finally {
      setBusy(false);
    }
  };

  const handleUnlock = async () => {
    if (!activeBook || !unlockTarget || unlockReason.trim().length < 2) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiRequest(`/books/${activeBook.id}/locks/${unlockTarget.id}/unlock`, {
        method: "POST",
        body: { unlock_reason: unlockReason.trim() },
      });
      setUnlockTarget(null);
      setUnlockReason("");
      toastApi.success("锁账已解除并写入审计日志");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "解锁失败");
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
        <NoBookEmptyState />
      ) : (
        <div className="space-y-5">
          <PageHeader
            title="期末结转"
            actions={
              <SegmentedControl
                value={tab}
                options={[
                  { value: "closing", label: "期末结转向导" },
                  {
                    value: "locks",
                    label: `模块/税期锁账 (${locks.filter((l) => l.is_active).length})`,
                  },
                ]}
                onChange={setTab}
              />
            }
          />

          {errorMsg && (
            <Alert tone="danger" icon={<AlertCircle className="h-4 w-4" />}>
              {errorMsg}
            </Alert>
          )}

          {tab === "closing" ? (
            <div className="space-y-4">
              {/* 会计期间时间轴 */}
              <div className="flex flex-wrap items-center gap-2 border-y border-[#eceef4] py-3">
                {periods.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setSelectedPeriod(p.period)}
                    className={`flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs transition ${
                      selectedPeriod === p.period
                        ? "border-[#168a5a] bg-[#edf7f1] text-[#16794d]"
                        : "border-[#e3e7f1] bg-white text-[#525b73] hover:bg-[#f6f7fb]"
                    }`}
                  >
                    <span className="num font-mono font-semibold">{p.period}</span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                        p.status === "OPEN"
                          ? "bg-sky-50 text-sky-700"
                          : p.status === "CLOSED"
                            ? "bg-[#dff2e8] text-[#16794d]"
                            : "bg-[#e8ecf7] text-[#3c436b]"
                      }`}
                    >
                      {p.status === "OPEN" ? "未结账" : p.status === "CLOSED" ? "已结账" : "已锁定"}
                    </span>
                    <span className="num text-[10px] text-[#8a92a6]">
                      {p.total_vouchers}张
                    </span>
                  </button>
                ))}
              </div>

              {monthEnd && (
                <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-sm font-semibold text-[#1e2433]">
                      月底关账 5 步清单（{monthEnd.period}）
                    </h2>
                    <Badge
                      tone={
                        monthEnd.completed_steps === monthEnd.total_steps
                          ? "success"
                          : "warning"
                      }
                    >
                      已完成 {monthEnd.completed_steps} / {monthEnd.total_steps} 步
                    </Badge>
                  </div>
                  <div className="grid gap-2.5 md:grid-cols-5">
                    {monthEnd.steps.map((st) => (
                      <div
                        key={st.code}
                        className={`flex flex-col justify-between rounded-lg border p-3 text-xs ${
                          st.status === "DONE"
                            ? "border-[#c7e4d5] bg-[#fafdfb]"
                            : st.status === "WARNING"
                              ? "border-amber-200 bg-amber-50/40"
                              : "border-[#e3e7f1] bg-[#fafbfe]"
                        }`}
                      >
                        <div className="space-y-1.5">
                          <div className="flex items-center gap-1.5 font-medium text-[#1e2433]">
                            {st.status === "DONE" ? (
                              <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#168a5a]" />
                            ) : (
                              <AlertTriangle
                                className={`h-3.5 w-3.5 shrink-0 ${
                                  st.status === "WARNING"
                                    ? "text-amber-600"
                                    : "text-[#454a78]"
                                }`}
                              />
                            )}
                            <span className="truncate">
                              {st.step_no}. {st.title}
                            </span>
                          </div>
                          <div className="text-[11px] text-[#6d768d]">{st.metric_text}</div>
                        </div>
                        <Link
                          href={st.action_href}
                          className="mt-2.5 inline-flex items-center gap-1 text-[11px] font-medium text-[#3c436b] hover:underline"
                        >
                          {st.action_label}
                          <ArrowRight className="h-3 w-3" />
                        </Link>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {loading || !preview ? (
                <TableSkeleton rows={5} cols={4} />
              ) : (
                <div className="grid gap-5 lg:grid-cols-5">
                  {/* 左侧：6 项结账体检清单 */}
                  <div className="rounded-xl border border-[#e3e7f1] bg-white p-5 lg:col-span-3">
                    <div className="flex items-center justify-between">
                      <h2 className="text-sm font-semibold text-[#1e2433]">
                        期间 {preview.period} 结账前置体检
                      </h2>
                      {preview.can_close ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-[#edf7f1] px-2.5 py-0.5 text-[11px] font-medium text-[#16794d]">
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

                    <div className="mt-3 divide-y divide-[#eceef4]">
                      {preview.checks.map((c) => (
                        <div key={c.code} className="flex items-start justify-between gap-4 py-2.5 text-xs">
                          <div className="flex items-start gap-2">
                            {c.passed ? (
                              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#168a5a]" />
                            ) : c.severity === "WARNING" ? (
                              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
                            ) : (
                              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                            )}
                            <div>
                              <div className="font-medium text-[#1e2433]">{c.label}</div>
                              <div className="mt-0.5 text-[11px] text-[#8a92a6]">{c.message}</div>
                            </div>
                          </div>
                          <span className="shrink-0 text-[10px] text-[#8a92a6]">
                            {c.severity === "BLOCKER" ? "必检" : "提醒"}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* 右侧：损益结转预览与操作 */}
                  <div className="flex flex-col justify-between rounded-xl border border-[#e3e7f1] bg-white p-5 lg:col-span-2">
                    <div className="space-y-3 text-xs">
                      <h2 className="text-sm font-semibold text-slate-900">
                        损益结转预览{preview.pnl_preview.is_year_end ? "（年末决算）" : ""}
                      </h2>
                      <div className="space-y-2 rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="flex justify-between">
                          <span className="text-slate-500">收入类合计</span>
                          <span className="num font-mono font-medium text-[#1e2433]">
                            {formatRmb(preview.pnl_preview.revenue_total)}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-[#8a92a6]">成本费用合计</span>
                          <span className="num font-mono font-medium text-[#1e2433]">
                            {formatRmb(preview.pnl_preview.expense_total)}
                          </span>
                        </div>
                        <div className="flex justify-between border-t border-[#e3e7f1] pt-2 font-semibold">
                          <span className="text-[#2f364d]">本期净利润</span>
                          <span className="num font-mono text-[#16794d]">
                            {formatRmb(preview.pnl_preview.net_profit)}
                          </span>
                        </div>
                        {preview.pnl_preview.is_year_end && (
                          <div className="mt-2 rounded bg-amber-50 p-2 text-[11px] text-amber-800">
                            年末 12 月结转 {preview.pnl_preview.profit_account_code}{" "}
                            {preview.pnl_preview.profit_account_name}（
                            {formatRmb(preview.pnl_preview.year_end_profit_to_transfer)}）→{" "}
                            {preview.pnl_preview.retained_account_code}{" "}
                            {preview.pnl_preview.retained_account_name}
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
                          className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-[#168a5a] px-4 py-2.5 text-xs font-medium text-white hover:bg-[#12744b] disabled:opacity-50"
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
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-[#1e2433]">
                      期间 {balances.period} 科目余额核对表（{balances.rows.length} 条）
                    </span>
                    <span
                      className={`num font-medium ${
                        balances.is_ending_balanced ? "text-[#16794d]" : "text-rose-600"
                      }`}
                    >
                      期末借方 {formatRmb(balances.total_ending_debit)} / 贷方{" "}
                      {formatRmb(balances.total_ending_credit)}
                    </span>
                  </div>
                  <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
                    <table className="fin-table min-w-[720px]">
                      <thead>
                        <tr>
                          <th className="text-left">编码</th>
                          <th className="text-left">科目名称</th>
                          <th className="text-right">期初借方</th>
                          <th className="text-right">期初贷方</th>
                          <th className="text-right">本期借方</th>
                          <th className="text-right">本期贷方</th>
                          <th className="text-right">期末借方</th>
                          <th className="text-right">期末贷方</th>
                        </tr>
                      </thead>
                      <tbody>
                        {balances.rows.length === 0 ? (
                          <tr>
                            <td colSpan={8} className="px-4 py-8 text-center text-[#8a92a6]">
                              本期间暂无发生额或余额记录
                            </td>
                          </tr>
                        ) : (
                          balances.rows.map((r) => (
                            <tr key={`${r.account_id}-${r.aux_hash}`}>
                              <td className="num font-mono text-[#525b73]">{r.code}</td>
                              <td className="font-medium text-[#1e2433]">{r.name}</td>
                              <td className="num text-right font-mono">{formatMoneyStr(r.opening_debit, true)}</td>
                              <td className="num text-right font-mono">{formatMoneyStr(r.opening_credit, true)}</td>
                              <td className="num text-right font-mono">{formatMoneyStr(r.period_debit, true)}</td>
                              <td className="num text-right font-mono">{formatMoneyStr(r.period_credit, true)}</td>
                              <td className="num text-right font-mono font-medium">{formatMoneyStr(r.ending_debit, true)}</td>
                              <td className="num text-right font-mono font-medium">{formatMoneyStr(r.ending_credit, true)}</td>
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
              <div className="flex items-center justify-end">
                {canManage && (
                  <Button variant="primary" onClick={() => setLockDrawerOpen(true)}>
                    <Plus className="h-3.5 w-3.5" />
                    新增锁账规则
                  </Button>
                )}
              </div>

              <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
                <table className="fin-table">
                  <thead>
                    <tr>
                      <th className="text-left">锁定模块</th>
                      <th className="text-left">锁账截止日</th>
                      <th className="text-left">原因</th>
                      <th className="text-center">状态</th>
                      <th className="text-left">操作人</th>
                      <th className="text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {locks.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-4 py-10 text-center text-[#8a92a6]">
                          当前暂无锁账记录
                        </td>
                      </tr>
                    ) : (
                      locks.map((l) => (
                        <tr key={l.id}>
                          <td className="font-medium text-[#1e2433]">
                            {MODULE_LABELS[l.module] ?? l.module}
                          </td>
                          <td className="num font-mono text-[#525b73]">{l.lock_date}</td>
                          <td className="text-[#525b73]">
                            {l.reason}
                            {!l.is_active && l.unlock_reason && (
                              <span className="ml-2 text-[11px] text-[#8a92a6]">
                                （解锁原因：{l.unlock_reason}）
                              </span>
                            )}
                          </td>
                          <td className="text-center">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                l.is_active
                                  ? "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20"
                                  : "bg-[#f3f5fa] text-[#8a92a6]"
                              }`}
                            >
                              {l.is_active ? "生效中" : "已解锁"}
                            </span>
                          </td>
                          <td className="text-[#8a92a6]">{l.locked_by_name ?? "-"}</td>
                          <td className="text-right">
                            {l.is_active && canManage && (
                              <button
                                type="button"
                                onClick={() => {
                                  setUnlockTarget(l);
                                  setUnlockReason("");
                                }}
                                className="inline-flex items-center gap-1 text-[#3c436b] hover:underline"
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
        footer={
          <>
            <Button variant="outline" onClick={() => setLockDrawerOpen(false)}>
              取消
            </Button>
            <Button variant="primary" disabled={busy} onClick={() => void handleCreateLock()}>
              确认锁账
            </Button>
          </>
        }
      >
        <div className="space-y-4 text-xs">
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">锁定模块</label>
            <NativeSelect
              value={lockModule}
              onChange={(e) => setLockModule(e.target.value as LockModule)}
              className="h-[38px] w-full text-sm"
            >
              {Object.entries(MODULE_LABELS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v} ({k})
                </option>
              ))}
            </NativeSelect>
          </div>
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">锁定期间（截至月末）</label>
            <PeriodInput
              value={lockPeriod}
              onChange={setLockPeriod}
              showSteppers={false}
              fullWidth
              label=""
              ariaLabel="锁定期间"
              className="h-[38px] text-sm"
            />
          </div>
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">锁账原因</label>
            <Input
              value={lockReason}
              onChange={(e) => setLockReason(e.target.value)}
              placeholder="例如：已完成 2026-12 增值税与附加税申报"
            />
          </div>
        </div>
      </Drawer>

      {/* 反结账弹窗 */}
      <Dialog
        open={Boolean(reopenTarget)}
        onOpenChange={(open) => {
          if (!open) setReopenTarget(null);
        }}
      >
        <DialogContent className="p-5">
          <DialogHeader className="p-0">
            <div>
              <DialogTitle className="text-sm font-semibold text-slate-900">
                确认反结账回退至 {reopenTarget}
              </DialogTitle>
              <DialogDescription className="mt-1 text-xs text-slate-500">
                将自动撤回并删除 {reopenTarget} 的系统结转凭证，并清理下一期滚存余额。
              </DialogDescription>
            </div>
          </DialogHeader>
          <Input
            value={reopenReason}
            onChange={(e) => setReopenReason(e.target.value)}
            placeholder="请输入反结账原因（必填，至少 2 个字）"
            className="mt-3 text-xs"
          />
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="outline" onClick={() => setReopenTarget(null)}>
              取消
            </Button>
            <Button
              variant="default"
              disabled={busy || reopenReason.trim().length < 2}
              onClick={() => void handleReopen()}
              className="bg-amber-600 text-white hover:bg-amber-700"
            >
              确认反结账
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* 解锁弹窗 */}
      <Dialog
        open={Boolean(unlockTarget)}
        onOpenChange={(open) => {
          if (!open) setUnlockTarget(null);
        }}
      >
        <DialogContent className="p-5">
          <DialogHeader className="p-0">
            <div>
              <DialogTitle className="text-sm font-semibold text-slate-900">
                解除 [{unlockTarget ? MODULE_LABELS[unlockTarget.module] : ""}] 锁账
              </DialogTitle>
              <DialogDescription className="mt-1 text-xs text-slate-500">
                原锁账截止日：{unlockTarget?.lock_date}（原因：{unlockTarget?.reason}）
              </DialogDescription>
            </div>
          </DialogHeader>
          <Input
            value={unlockReason}
            onChange={(e) => setUnlockReason(e.target.value)}
            placeholder="请输入解锁原因（必填，将记录至审计日志）"
            className="mt-3 text-xs"
          />
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="outline" onClick={() => setUnlockTarget(null)}>
              取消
            </Button>
            <Button
              variant="primary"
              disabled={busy || unlockReason.trim().length < 2}
              onClick={() => void handleUnlock()}
            >
              确认解锁
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </AppShell>
  );
}
