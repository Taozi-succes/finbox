"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowDownLeft,
  ArrowUpRight,
  Plus,
  RefreshCw,
  Trash2,
  Wallet,
  Wand2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { OwnerCapitalTab } from "@/components/OwnerCapitalTab";
import { useToast } from "@/components/ToastProvider";
import {
  EmptyState,
  NoBookEmptyState,
  PageHeader,
  StatStrip,
  TableSkeleton,
} from "@/components/UiPrimitives";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { FilterBar, SearchInput } from "@/components/ui/filter-bar";
import { Input } from "@/components/ui/input";
import { PeriodInput } from "@/components/ui/period-input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { NativeSelect } from "@/components/ui/select";
import {
  ApiError,
  apiRequest,
  createIdempotencyKey,
  type AccountItem,
  type OwnerLedgerResponse,
  type OwnerTransactionItem,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatRmb, toCents } from "@/lib/money";

const TX_TYPE_LABELS: Record<OwnerTransactionItem["tx_type"], string> = {
  ADVANCE_EXPENSE: "股东垫付费用",
  REIMBURSEMENT: "公户偿还垫付",
  OWNER_LOAN_IN: "股东借入周转",
  OWNER_LOAN_OUT: "股东临时借款",
  OWNER_REPAY_IN: "股东归还借款",
};

const TX_TYPE_TONES: Record<
  OwnerTransactionItem["tx_type"],
  "success" | "warning" | "danger" | "neutral" | "indigo"
> = {
  ADVANCE_EXPENSE: "indigo",
  REIMBURSEMENT: "success",
  OWNER_LOAN_IN: "indigo",
  OWNER_LOAN_OUT: "warning",
  OWNER_REPAY_IN: "success",
};

const CHANNEL_LABELS: Record<OwnerTransactionItem["payment_channel"], string> = {
  PERSONAL_WECHAT: "个人微信",
  PERSONAL_ALIPAY: "个人支付宝",
  PERSONAL_CARD: "个人银行卡",
  CORPORATE_BANK: "对公账户",
  CASH: "现金",
};

export default function OwnerLedgerPage() {
  const { activeBook, role } = useAuth();
  const toastApi = useToast();
  const bookId = activeBook?.id ?? null;
  const canEdit =
    role === "OWNER" ||
    role === "ADMIN" ||
    role === "CHIEF_ACCOUNTANT" ||
    role === "ACCOUNTANT" ||
    role === "CASHIER";
  const canVoucher =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT" || role === "ACCOUNTANT";
  const canAutoPost = role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";

  const [tab, setTab] = useState<"ledger" | "capital">("ledger");
  const [data, setData] = useState<OwnerLedgerResponse | null>(null);
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [typeFilter, setTypeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [periodFilter, setPeriodFilter] = useState("");
  const [keyword, setKeyword] = useState("");

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [voucherDrawerId, setVoucherDrawerId] = useState<string | null>(null);

  const defaultExpCode =
    activeBook?.accounting_standard === "ENTERPRISE" ? "660202" : "560202";

  const [form, setForm] = useState({
    tx_type: "ADVANCE_EXPENSE" as OwnerTransactionItem["tx_type"],
    tx_date: "",
    amount: "",
    counterparty_name: "股东本人",
    expense_account_code: "",
    bank_account_code: "1002",
    payment_channel: "PERSONAL_WECHAT" as OwnerTransactionItem["payment_channel"],
    has_invoice: false,
    invoice_no: "",
    summary: "",
    generate_voucher: true,
    auto_post: false,
  });

  const loadData = useCallback(async () => {
    if (!bookId) {
      setData(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (typeFilter) qs.set("tx_type", typeFilter);
      if (statusFilter) qs.set("status", statusFilter);
      if (periodFilter.trim()) qs.set("period", periodFilter.trim());
      if (keyword.trim()) qs.set("keyword", keyword.trim());
      const res = await apiRequest<OwnerLedgerResponse>(
        `/books/${bookId}/owner/transactions${qs.toString() ? `?${qs.toString()}` : ""}`,
      );
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载股东往来台账失败");
    } finally {
      setLoading(false);
    }
  }, [bookId, typeFilter, statusFilter, periodFilter, keyword]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("tab") === "capital") {
      setTab("capital");
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (!bookId) return;
    apiRequest<AccountItem[]>(`/books/${bookId}/accounts`)
      .then((rows) => setAccounts(rows.filter((a) => a.is_leaf && a.is_active)))
      .catch(() => {});
  }, [bookId]);

  const expenseAccounts = useMemo(
    () =>
      accounts.filter(
        (a) =>
          a.code.startsWith("560") ||
          a.code.startsWith("660") ||
          a.code.startsWith("540") ||
          a.code.startsWith("640"),
      ),
    [accounts],
  );

  const openPresetDrawer = (
    presetType: OwnerTransactionItem["tx_type"],
    presetAmount = "",
    presetSummary = "",
  ) => {
    const today = activeBook ? `${activeBook.current_period}-15` : "";
    const isPersonal = presetType === "ADVANCE_EXPENSE";
    setForm({
      tx_type: presetType,
      tx_date: today,
      amount: presetAmount,
      counterparty_name: "股东本人",
      expense_account_code: defaultExpCode,
      bank_account_code: "1002",
      payment_channel: isPersonal ? "PERSONAL_WECHAT" : "CORPORATE_BANK",
      has_invoice: false,
      invoice_no: "",
      summary: presetSummary,
      generate_voucher: canVoucher,
      auto_post: false,
    });
    setError(null);
    setDrawerOpen(true);
  };

  const handleSubmit = async () => {
    if (!bookId) return;
    if (!form.tx_date || !form.amount.trim()) {
      setError("请填写日期与金额");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await apiRequest<OwnerTransactionItem>(`/books/${bookId}/owner/transactions`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body: {
          tx_type: form.tx_type,
          tx_date: form.tx_date,
          amount: form.amount.trim(),
          counterparty_name: form.counterparty_name.trim() || "股东本人",
          expense_account_code:
            form.tx_type === "ADVANCE_EXPENSE"
              ? form.expense_account_code || defaultExpCode
              : null,
          bank_account_code: form.bank_account_code || "1002",
          payment_channel: form.payment_channel,
          has_invoice: form.has_invoice,
          invoice_no: form.invoice_no.trim(),
          summary: form.summary.trim(),
          generate_voucher: canVoucher && form.generate_voucher,
          auto_post: canAutoPost && form.auto_post,
        },
      });
      toastApi.success("股东往来记录已保存");
      setDrawerOpen(false);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存股东往来记录失败");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateVoucher = async (tx: OwnerTransactionItem) => {
    if (!bookId) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await apiRequest<OwnerTransactionItem>(
        `/books/${bookId}/owner/transactions/${tx.id}/generate-voucher`,
        {
          method: "POST",
          body: { auto_post: false },
        },
      );
      toastApi.success(`已生成草稿凭证 ${updated.voucher_no_display ?? ""}`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "生成凭证失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (tx: OwnerTransactionItem) => {
    if (!bookId) return;
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/owner/transactions/${tx.id}`, { method: "DELETE" });
      toastApi.success("已删除往来记录");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "删除失败");
    } finally {
      setBusy(false);
    }
  };

  const summary = data?.summary;
  const companyOwesPositive = summary ? toCents(summary.company_owes_owner) > BigInt(0) : false;
  const ownerOwesPositive = summary ? toCents(summary.owner_owes_company) > BigInt(0) : false;

  return (
    <AppShell>
      {!activeBook ? (
        <NoBookEmptyState icon={<Wallet className="h-6 w-6 text-[#8a92a6]" />} />
      ) : (
        <div className="space-y-5">
          <PageHeader
            title="股东往来"
            subtitle={activeBook.name}
            actions={
              tab === "ledger" ? (
                <>
                  {canEdit && companyOwesPositive && (
                    <Button
                      variant="outline"
                      onClick={() =>
                        openPresetDrawer(
                          "REIMBURSEMENT",
                          summary?.company_owes_owner ?? "",
                          "对公账户偿还股东垫付",
                        )
                      }
                    >
                      <ArrowUpRight className="h-3.5 w-3.5" />
                      偿还垫付
                    </Button>
                  )}
                  {canEdit && ownerOwesPositive && (
                    <Button
                      variant="outline"
                      onClick={() =>
                        openPresetDrawer(
                          "OWNER_REPAY_IN",
                          summary?.owner_owes_company ?? "",
                          "股东归还公司临时借款",
                        )
                      }
                    >
                      <ArrowDownLeft className="h-3.5 w-3.5" />
                      归还借款
                    </Button>
                  )}
                  <Button variant="outline" onClick={() => void loadData()} disabled={loading}>
                    <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                    刷新
                  </Button>
                  {canEdit && (
                    <Button variant="primary" onClick={() => openPresetDrawer("ADVANCE_EXPENSE")}>
                      <Plus className="h-3.5 w-3.5" />
                      记一笔
                    </Button>
                  )}
                </>
              ) : undefined
            }
          />

          <SegmentedControl
            value={tab}
            options={[
              { value: "ledger", label: "股东往来" },
              { value: "capital", label: "实缴资本" },
            ]}
            onChange={setTab}
          />

          {tab === "capital" && bookId ? (
            <OwnerCapitalTab
              bookId={bookId}
              defaultPeriod={activeBook.current_period}
              canEdit={canEdit}
              canVoucher={canVoucher}
              canAutoPost={canAutoPost}
            />
          ) : (
            <>
          {error && <Alert tone="danger">{error}</Alert>}

          {summary?.year_end_dividend_risk && (
            <Alert tone="danger" icon={<AlertTriangle className="h-4 w-4" />}>
              <span className="font-medium">{summary.risk_message}</span>
            </Alert>
          )}
          {summary && !summary.year_end_dividend_risk && summary.risk_message && (
            <Alert tone="warning" icon={<AlertTriangle className="h-4 w-4" />}>
              {summary.risk_message}
            </Alert>
          )}

          <StatStrip
            items={[
              {
                label: "公司欠股东（2241）",
                value: formatRmb(summary?.company_owes_owner ?? "0.00"),
                meta: `总账余额 ${formatRmb(summary?.ledger_2241_credit_balance ?? "0.00")}`,
                tone: companyOwesPositive ? "indigo" : "default",
              },
              {
                label: "股东欠公司（1221）",
                value: formatRmb(summary?.owner_owes_company ?? "0.00"),
                meta: `总账余额 ${formatRmb(summary?.ledger_1221_debit_balance ?? "0.00")}`,
                tone: ownerOwesPositive ? "danger" : "default",
              },
              {
                label: "往来净额",
                value: formatRmb(summary?.net_balance ?? "0.00"),
                meta:
                  summary && toCents(summary.net_balance) >= BigInt(0)
                    ? "公司应付净额"
                    : "股东应还净额",
                tone: "success",
              },
              {
                label: "待生凭证 / 待补票",
                value: `${summary?.unvouchered_count ?? 0} / ${summary?.missing_invoice_count ?? 0}`,
                meta: `垫付累计 ${formatRmb(summary?.total_advances ?? "0.00")}`,
                tone:
                  (summary?.unvouchered_count ?? 0) > 0 || (summary?.missing_invoice_count ?? 0) > 0
                    ? "warning"
                    : "default",
              },
            ]}
          />

          <FilterBar>
            <NativeSelect value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
              <option value="">全部类型</option>
              {Object.entries(TX_TYPE_LABELS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </NativeSelect>
            <NativeSelect value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">全部状态</option>
              <option value="DRAFT">待生凭证</option>
              <option value="VOUCHERED">已生凭证</option>
            </NativeSelect>
            <PeriodInput
              value={periodFilter}
              onChange={setPeriodFilter}
              allowClear
              showSteppers={false}
              label=""
              placeholder="全部期间"
              ariaLabel="筛选往来期间"
            />
            <SearchInput
              value={keyword}
              onChange={setKeyword}
              placeholder="搜摘要/股东/发票号"
            />
          </FilterBar>

          {loading && !data ? (
            <TableSkeleton rows={5} cols={8} />
          ) : (data?.items ?? []).length === 0 ? (
            <EmptyState
              icon={<Wallet className="h-6 w-6 text-[#8a92a6]" />}
              title="暂无股东往来记录"
              action={
                canEdit ? (
                  <Button variant="primary" onClick={() => openPresetDrawer("ADVANCE_EXPENSE")}>
                    <Plus className="h-3.5 w-3.5" />
                    登记首笔垫付
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
              <table className="fin-table min-w-[820px]">
                <thead>
                  <tr>
                    <th className="text-left">日期</th>
                    <th className="text-left">类型</th>
                    <th className="text-left">摘要 / 对象</th>
                    <th className="text-left">科目 / 渠道</th>
                    <th className="text-left">票据</th>
                    <th className="text-right">金额</th>
                    <th className="text-left">凭证</th>
                    <th className="text-right">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.items ?? []).map((tx) => (
                    <tr key={tx.id}>
                      <td className="num font-mono text-[#525b73]">{tx.tx_date}</td>
                      <td>
                        <Badge tone={TX_TYPE_TONES[tx.tx_type]}>{TX_TYPE_LABELS[tx.tx_type]}</Badge>
                      </td>
                      <td>
                        <div className="font-medium text-[#1e2433]">{tx.summary}</div>
                        <div className="text-[11px] text-[#8a92a6]">{tx.counterparty_name}</div>
                      </td>
                      <td>
                        <div className="text-[#1e2433]">
                          {tx.tx_type === "ADVANCE_EXPENSE"
                            ? `${tx.expense_account_code ?? ""} ${tx.expense_account_name ?? ""}`
                            : `资金 ${tx.bank_account_code}`}
                        </div>
                        <div className="text-[11px] text-[#8a92a6]">
                          {CHANNEL_LABELS[tx.payment_channel]}
                        </div>
                      </td>
                      <td>
                        {tx.tx_type === "ADVANCE_EXPENSE" ? (
                          tx.has_invoice ? (
                            <Badge tone="success">{tx.invoice_no || "有票"}</Badge>
                          ) : (
                            <Badge tone="warning">待补票</Badge>
                          )
                        ) : (
                          <span className="text-[#a0a7b8]">-</span>
                        )}
                      </td>
                      <td className="num text-right font-mono font-semibold text-[#1e2433]">
                        {formatRmb(tx.amount)}
                      </td>
                      <td>
                        {tx.voucher_id ? (
                          <button
                            type="button"
                            onClick={() => setVoucherDrawerId(tx.voucher_id)}
                            className="num font-mono text-xs font-medium text-[#454a78] hover:underline"
                          >
                            {tx.voucher_no_display ?? "查看凭证"}
                          </button>
                        ) : (
                          <Badge tone="neutral">待生凭证</Badge>
                        )}
                      </td>
                      <td className="text-right">
                        {tx.status === "DRAFT" && (
                          <div className="inline-flex items-center gap-1.5">
                            {canVoucher && (
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={busy}
                                onClick={() => void handleGenerateVoucher(tx)}
                              >
                                <Wand2 className="h-3 w-3" />
                                生成凭证
                              </Button>
                            )}
                            {canEdit && (
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={busy}
                                onClick={() => void handleDelete(tx)}
                                aria-label="删除往来记录"
                              >
                                <Trash2 className="h-3.5 w-3.5 text-rose-500" />
                              </Button>
                            )}
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
            </>
          )}
        </div>
      )}

      <Drawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        title="登记股东往来"
        footer={
          <>
            <Button variant="outline" onClick={() => setDrawerOpen(false)}>
              取消
            </Button>
            <Button variant="primary" disabled={busy} onClick={() => void handleSubmit()}>
              {busy ? "保存中…" : "确认保存"}
            </Button>
          </>
        }
      >
        <div className="space-y-4 text-xs">
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">业务类型</label>
            <NativeSelect
              value={form.tx_type}
              onChange={(e) => {
                const nextType = e.target.value as OwnerTransactionItem["tx_type"];
                setForm((p) => ({
                  ...p,
                  tx_type: nextType,
                  payment_channel:
                    nextType === "ADVANCE_EXPENSE" ? "PERSONAL_WECHAT" : "CORPORATE_BANK",
                }));
              }}
              className="h-[38px] w-full text-sm"
            >
              {Object.entries(TX_TYPE_LABELS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </NativeSelect>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <span className="block font-medium text-[#525b73]">业务日期</span>
              <DatePicker
                value={form.tx_date}
                onChange={(next) => setForm((p) => ({ ...p, tx_date: next }))}
                ariaLabel="业务日期"
                className="h-[38px] text-sm"
              />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-[#525b73]">金额（元）</label>
              <Input
                value={form.amount}
                onChange={(e) => setForm((p) => ({ ...p, amount: e.target.value }))}
                placeholder="500.00"
                aria-label="往来金额"
                className="num font-mono"
              />
            </div>
          </div>

          {form.tx_type === "ADVANCE_EXPENSE" && (
            <div>
              <label className="mb-1 block font-medium text-[#525b73]">费用科目</label>
              <NativeSelect
                value={form.expense_account_code || defaultExpCode}
                onChange={(e) =>
                  setForm((p) => ({ ...p, expense_account_code: e.target.value }))
                }
                className="h-[38px] w-full text-sm"
              >
                {expenseAccounts.map((a) => (
                  <option key={a.id} value={a.code}>
                    {a.code} {a.name}
                  </option>
                ))}
              </NativeSelect>
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block font-medium text-[#525b73]">资金渠道</label>
              <NativeSelect
                value={form.payment_channel}
                onChange={(e) =>
                  setForm((p) => ({
                    ...p,
                    payment_channel: e.target.value as OwnerTransactionItem["payment_channel"],
                  }))
                }
                className="h-[38px] w-full text-sm"
              >
                {Object.entries(CHANNEL_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </NativeSelect>
            </div>
            <div>
              <label className="mb-1 block font-medium text-[#525b73]">股东名称</label>
              <Input
                value={form.counterparty_name}
                onChange={(e) => setForm((p) => ({ ...p, counterparty_name: e.target.value }))}
                placeholder="股东本人"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block font-medium text-[#525b73]">摘要说明</label>
            <Input
              value={form.summary}
              onChange={(e) => setForm((p) => ({ ...p, summary: e.target.value }))}
              placeholder="例如：刻章费、域名服务器年费"
            />
          </div>

          {form.tx_type === "ADVANCE_EXPENSE" && (
            <div className="space-y-2 rounded-lg border border-[#eceef4] bg-[#fafbfe] p-3">
              <label className="inline-flex cursor-pointer items-center gap-2 font-medium text-[#1e2433]">
                <input
                  type="checkbox"
                  checked={form.has_invoice}
                  onChange={(e) => setForm((p) => ({ ...p, has_invoice: e.target.checked }))}
                />
                已取得合规发票 / 收据
              </label>
              {form.has_invoice && (
                <Input
                  value={form.invoice_no}
                  onChange={(e) => setForm((p) => ({ ...p, invoice_no: e.target.value }))}
                  placeholder="发票号码（选填）"
                  className="font-mono text-xs"
                />
              )}
            </div>
          )}

          {canVoucher && (
            <div className="flex flex-wrap items-center gap-4 pt-1">
              <label className="inline-flex cursor-pointer items-center gap-2 text-[#525b73]">
                <input
                  type="checkbox"
                  checked={form.generate_voucher}
                  onChange={(e) => setForm((p) => ({ ...p, generate_voucher: e.target.checked }))}
                />
                保存并生成草稿凭证
              </label>
              {canAutoPost && form.generate_voucher && (
                <label className="inline-flex cursor-pointer items-center gap-2 text-[#525b73]">
                  <input
                    type="checkbox"
                    checked={form.auto_post}
                    onChange={(e) => setForm((p) => ({ ...p, auto_post: e.target.checked }))}
                  />
                  同时审核并过账
                </label>
              )}
            </div>
          )}
        </div>
      </Drawer>

      <VoucherDetailDrawer
        open={Boolean(voucherDrawerId)}
        voucherId={voucherDrawerId}
        onClose={() => setVoucherDrawerId(null)}
      />
    </AppShell>
  );
}
