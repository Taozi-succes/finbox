"use client";

import { useCallback, useEffect, useState } from "react";
import { Download, FileUp, Link2, Trash2 } from "lucide-react";
import { Drawer } from "@/components/Drawer";
import { useToast } from "@/components/ToastProvider";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { NativeSelect } from "@/components/ui/select";
import {
  ApiError,
  apiFetchBlob,
  apiRequest,
  apiUploadFile,
  createIdempotencyKey,
  type ContractCandidatesResponse,
  type ContractDetailResponse,
  type ContractPaymentChannel,
  type ContractStatus,
} from "@/lib/api";
import { formatRmb, toCents } from "@/lib/money";

const STATUS_LABELS: Record<ContractStatus, string> = {
  DRAFT: "草稿",
  ACTIVE: "执行中",
  COMPLETED: "已完成",
  TERMINATED: "已终止",
};

const MILESTONE_STATUS: Record<string, { label: string; tone: "neutral" | "success" | "warning" | "danger" }> = {
  PENDING: { label: "待结", tone: "neutral" },
  PARTIAL: { label: "部分", tone: "warning" },
  PAID: { label: "已结", tone: "success" },
  OVERDUE: { label: "逾期", tone: "danger" },
};

const CHANNEL_LABELS: Record<ContractPaymentChannel, string> = {
  CORPORATE_BANK: "对公银行",
  PERSONAL_WECHAT: "个人微信",
  PERSONAL_ALIPAY: "个人支付宝",
  CASH: "现金",
  OTHER: "其他",
};

export function ContractDetailDrawer({
  open,
  bookId,
  contractId,
  canEdit,
  canVoucher,
  onClose,
  onChanged,
}: {
  open: boolean;
  bookId: string;
  contractId: string | null;
  canEdit: boolean;
  canVoucher: boolean;
  onClose: () => void;
  onChanged: () => void;
}) {
  const toastApi = useToast();
  const [detail, setDetail] = useState<ContractDetailResponse | null>(null);
  const [cands, setCands] = useState<ContractCandidatesResponse | null>(null);
  const [tab, setTab] = useState<"milestones" | "invoices" | "payments">("milestones");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [invId, setInvId] = useState("");
  const [invAmt, setInvAmt] = useState("");

  const [payMode, setPayMode] = useState<"BANK" | "MANUAL">("BANK");
  const [bankTxnId, setBankTxnId] = useState("");
  const [payMilestoneId, setPayMilestoneId] = useState("");
  const [payDate, setPayDate] = useState("");
  const [payAmt, setPayAmt] = useState("");
  const [payChannel, setPayChannel] = useState<ContractPaymentChannel>("CORPORATE_BANK");
  const [payNote, setPayNote] = useState("");

  const loadAll = useCallback(async () => {
    if (!contractId) return;
    setError(null);
    try {
      const [d, c] = await Promise.all([
        apiRequest<ContractDetailResponse>(`/books/${bookId}/contracts/${contractId}`),
        apiRequest<ContractCandidatesResponse>(
          `/books/${bookId}/contracts/${contractId}/candidates`,
        ),
      ]);
      setDetail(d);
      setCands(c);
      setPayDate((prev) => prev || d.sign_date);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载合同详情失败");
    }
  }, [bookId, contractId]);

  useEffect(() => {
    if (open && contractId) {
      setTab("milestones");
      void loadAll();
    } else {
      setDetail(null);
      setCands(null);
    }
  }, [open, contractId, loadAll]);

  const handleStatusChange = async (nextStatus: ContractStatus) => {
    if (!detail) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await apiRequest<ContractDetailResponse>(
        `/books/${bookId}/contracts/${detail.id}`,
        { method: "PATCH", body: { status: nextStatus } },
      );
      setDetail(updated);
      onChanged();
      toastApi.success("状态已更新");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "更新状态失败");
    } finally {
      setBusy(false);
    }
  };

  const handleRecordStampDuty = async () => {
    if (!detail) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await apiRequest<ContractDetailResponse>(
        `/books/${bookId}/contracts/${detail.id}/record-stamp-duty`,
        { method: "POST", body: { stamp_duty_item_code: detail.stamp_duty_item_code } },
      );
      setDetail(updated);
      onChanged();
      toastApi.success("已联动登记印花税");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登记印花税失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDownload = async (kind: "statement" | "file") => {
    if (!detail) return;
    try {
      const path =
        kind === "statement"
          ? `/books/${bookId}/contracts/${detail.id}/statement/excel`
          : `/books/${bookId}/contracts/${detail.id}/file`;
      const { blob } = await apiFetchBlob(path);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download =
        kind === "statement"
          ? `合同对账单_${detail.contract_no}.xlsx`
          : detail.file_name || "contract";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "下载失败");
    }
  };

  const handleUploadOriginal = async (file: File) => {
    if (!detail) return;
    setBusy(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const updated = await apiUploadFile<ContractDetailResponse>(
        `/books/${bookId}/contracts/${detail.id}/file`,
        fd,
      );
      setDetail(updated);
      onChanged();
      toastApi.success("合同原件已上传");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "上传原件失败");
    } finally {
      setBusy(false);
    }
  };

  const handleLinkInvoice = async () => {
    if (!detail || !invId) return;
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/contracts/${detail.id}/invoices`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body: { invoice_id: invId, allocated_amount: invAmt.trim() || null },
      });
      setInvId("");
      setInvAmt("");
      await loadAll();
      onChanged();
      toastApi.success("发票已关联");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "关联发票失败");
    } finally {
      setBusy(false);
    }
  };

  const handleUnlinkInvoice = async (linkId: string) => {
    if (!detail) return;
    setBusy(true);
    try {
      await apiRequest(`/books/${bookId}/contracts/${detail.id}/invoices/${linkId}`, {
        method: "DELETE",
      });
      await loadAll();
      onChanged();
    } finally {
      setBusy(false);
    }
  };

  const handleLinkPayment = async () => {
    if (!detail) return;
    if (payMode === "BANK" && !bankTxnId) {
      setError("请选择待核销银行流水");
      return;
    }
    if (payMode === "MANUAL" && (!payDate || !payAmt.trim())) {
      setError("请填写收付日期与金额");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/contracts/${detail.id}/payments`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body: {
          milestone_id: payMilestoneId || null,
          bank_transaction_id: payMode === "BANK" ? bankTxnId : null,
          payment_date: payMode === "MANUAL" ? payDate : null,
          amount: payAmt.trim() || null,
          channel: payMode === "BANK" ? "CORPORATE_BANK" : payChannel,
          note: payNote.trim(),
        },
      });
      setBankTxnId("");
      setPayAmt("");
      setPayNote("");
      await loadAll();
      onChanged();
      toastApi.success("收付款核销已保存");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "核销失败");
    } finally {
      setBusy(false);
    }
  };

  const handleUnlinkPayment = async (linkId: string) => {
    if (!detail) return;
    setBusy(true);
    try {
      await apiRequest(`/books/${bookId}/contracts/${detail.id}/payments/${linkId}`, {
        method: "DELETE",
      });
      await loadAll();
      onChanged();
    } finally {
      setBusy(false);
    }
  };

  const isSales = detail?.direction === "SALES";
  const arPositive = detail ? toCents(detail.ar_ap_balance) > BigInt(0) : false;

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={detail ? detail.title : "合同详情"}
      subtitle={detail ? `${detail.contract_no} · ${detail.counterparty_name}` : undefined}
      widthClass="max-w-3xl"
    >
      {error && (
        <div className="mb-3">
          <Alert tone="danger">{error}</Alert>
        </div>
      )}
      {!detail ? (
        <div className="py-12 text-center text-xs text-[#8a92a6]">加载中…</div>
      ) : (
        <div className="space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={isSales ? "indigo" : "neutral"}>
                {isSales ? "销售合同" : "采购合同"}
              </Badge>
              {detail.stamp_duty_entry_id ? (
                <Badge tone="success">已登记印花税</Badge>
              ) : detail.stamp_duty_item_code && detail.stamp_duty_item_code !== "NONE" ? (
                <Badge tone="warning">待登记印花税</Badge>
              ) : (
                <Badge tone="neutral">非应税合同</Badge>
              )}
              {canEdit && (
                <NativeSelect
                  value={detail.status}
                  onChange={(e) => void handleStatusChange(e.target.value as ContractStatus)}
                  className="h-7 w-24 text-xs"
                  aria-label="合同状态"
                >
                  {Object.entries(STATUS_LABELS).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {canVoucher &&
                !detail.stamp_duty_entry_id &&
                detail.stamp_duty_item_code &&
                detail.stamp_duty_item_code !== "NONE" && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    onClick={() => void handleRecordStampDuty()}
                  >
                    补登印花税
                  </Button>
                )}
              {detail.has_file && (
                <Button size="sm" variant="outline" onClick={() => void handleDownload("file")}>
                  <Download className="h-3 w-3" />
                  下载原件
                </Button>
              )}
              {canEdit && (
                <label className="inline-flex h-8 cursor-pointer items-center gap-1 rounded-md border border-[#dde2ee] bg-white px-2.5 text-xs font-medium text-[#3c436b] hover:bg-[#f5f7fc]">
                  <FileUp className="h-3 w-3" />
                  {detail.has_file ? "替换原件" : "上传原件"}
                  <input
                    type="file"
                    accept=".pdf,.docx,.txt,.md"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) void handleUploadOriginal(f);
                      e.target.value = "";
                    }}
                  />
                </label>
              )}
              <Button size="sm" variant="outline" onClick={() => void handleDownload("statement")}>
                <Download className="h-3 w-3" />
                导出对账单
              </Button>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2 rounded-lg border border-[#e3e7f1] bg-[#fafbfe] p-3 md:grid-cols-4">
            <div>
              <div className="text-[11px] text-[#8a92a6]">含税总额</div>
              <div className="num mt-0.5 font-mono text-sm font-semibold text-[#1e2433]">
                {formatRmb(detail.total_amount)}
              </div>
              <div className="num text-[10px] text-[#8a92a6]">
                不含税 {formatRmb(detail.amount_excl_tax)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[#8a92a6]">{isSales ? "已开票" : "已收票"}</div>
              <div className="num mt-0.5 font-mono text-sm font-semibold text-[#1e2433]">
                {formatRmb(detail.invoiced_amount)}
              </div>
              <div className="num text-[10px] text-[#8a92a6]">
                待{isSales ? "开" : "收"} {formatRmb(detail.uninvoiced_amount)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[#8a92a6]">{isSales ? "已收款" : "已付款"}</div>
              <div className="num mt-0.5 font-mono text-sm font-semibold text-[#16794d]">
                {formatRmb(detail.paid_amount)}
              </div>
              <div className="num text-[10px] text-[#8a92a6]">
                未{isSales ? "收" : "付"} {formatRmb(detail.unpaid_amount)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[#8a92a6]">
                {isSales ? "已开票未收" : "已收票未付"}
              </div>
              <div
                className={`num mt-0.5 font-mono text-sm font-semibold ${
                  arPositive ? "text-amber-600" : "text-[#1e2433]"
                }`}
              >
                {formatRmb(detail.ar_ap_balance)}
              </div>
              <div className="num text-[10px] text-[#8a92a6]">
                逾期 {formatRmb(detail.overdue_amount)}
              </div>
            </div>
          </div>

          <SegmentedControl
            value={tab}
            options={[
              { value: "milestones", label: `分期计划 (${detail.milestones.length})` },
              { value: "invoices", label: `发票核销 (${detail.invoice_links.length})` },
              { value: "payments", label: `收付款核销 (${detail.payment_links.length})` },
            ]}
            onChange={setTab}
          />

          {tab === "milestones" && (
            <div className="overflow-x-auto border-y border-[#eceef4]">
              {detail.milestones.length === 0 ? (
                <div className="py-8 text-center text-[#8a92a6]">暂无分期计划</div>
              ) : (
                <table className="fin-table">
                  <thead>
                    <tr>
                      <th className="text-left">节点</th>
                      <th className="text-right">比例</th>
                      <th className="text-right">计划额</th>
                      <th className="text-right">已结额</th>
                      <th className="text-left">到期日</th>
                      <th className="text-left">状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.milestones.map((m) => {
                      const st = MILESTONE_STATUS[m.status] ?? MILESTONE_STATUS.PENDING;
                      return (
                        <tr key={m.id}>
                          <td className="font-medium text-[#1e2433]">
                            {m.stage_no}. {m.name}
                          </td>
                          <td className="num text-right font-mono">
                            {m.ratio_pct ? `${m.ratio_pct}%` : "-"}
                          </td>
                          <td className="num text-right font-mono">{formatRmb(m.planned_amount)}</td>
                          <td className="num text-right font-mono text-[#16794d]">
                            {formatRmb(m.paid_amount)}
                          </td>
                          <td className="num font-mono text-[#525b73]">{m.due_date ?? "-"}</td>
                          <td>
                            <Badge tone={st.tone}>{st.label}</Badge>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {tab === "invoices" && (
            <div className="space-y-3">
              {canEdit && (
                <div className="flex flex-wrap items-end gap-2 rounded-lg border border-[#e3e7f1] bg-[#fafbfe] p-3">
                  <div className="min-w-[220px] flex-1">
                    <label className="mb-1 block text-[11px] font-medium text-[#525b73]">
                      选择候选发票
                    </label>
                    <NativeSelect
                      value={invId}
                      onChange={(e) => {
                        const id = e.target.value;
                        setInvId(id);
                        const match = cands?.invoices.find((x) => x.invoice_id === id);
                        setInvAmt(match ? match.remaining_amount : "");
                      }}
                      className="h-9 w-full text-xs"
                    >
                      <option value="">请选择数电票…</option>
                      {(cands?.invoices ?? []).map((inv) => (
                        <option key={inv.invoice_id} value={inv.invoice_id}>
                          {inv.counterparty_match ? "★ " : ""}
                          {inv.invoice_no} · {inv.counterparty_name}（剩余 {inv.remaining_amount}）
                        </option>
                      ))}
                    </NativeSelect>
                  </div>
                  <div className="w-32">
                    <label className="mb-1 block text-[11px] font-medium text-[#525b73]">
                      分配金额
                    </label>
                    <Input
                      value={invAmt}
                      onChange={(e) => setInvAmt(e.target.value)}
                      placeholder="自动取余"
                      className="num h-9 font-mono text-xs"
                    />
                  </div>
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={busy || !invId}
                    onClick={() => void handleLinkInvoice()}
                  >
                    <Link2 className="h-3.5 w-3.5" />
                    关联发票
                  </Button>
                </div>
              )}
              {detail.invoice_links.length === 0 ? (
                <div className="py-8 text-center text-[#8a92a6]">暂无关联发票</div>
              ) : (
                <table className="fin-table">
                  <thead>
                    <tr>
                      <th className="text-left">发票号</th>
                      <th className="text-left">开票日</th>
                      <th className="text-left">对方</th>
                      <th className="text-right">分配额</th>
                      <th className="text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.invoice_links.map((lk) => (
                      <tr key={lk.id}>
                        <td className="num font-mono text-[#1e2433]">
                          {lk.invoice_no} {lk.is_red_letter && <Badge tone="danger">红字</Badge>}
                        </td>
                        <td className="num font-mono text-[#525b73]">{lk.issue_date}</td>
                        <td>{lk.counterparty_name}</td>
                        <td className="num text-right font-mono font-medium">
                          {formatRmb(lk.allocated_amount)}
                        </td>
                        <td className="text-right">
                          {canEdit && (
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={busy}
                              onClick={() => void handleUnlinkInvoice(lk.id)}
                              aria-label="解除发票关联"
                            >
                              <Trash2 className="h-3.5 w-3.5 text-rose-500" />
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {tab === "payments" && (
            <div className="space-y-3">
              {canEdit && (
                <div className="space-y-2.5 rounded-lg border border-[#e3e7f1] bg-[#fafbfe] p-3">
                  <SegmentedControl
                    value={payMode}
                    options={[
                      { value: "BANK", label: "关联银行流水" },
                      { value: "MANUAL", label: "手工登记收付" },
                    ]}
                    onChange={setPayMode}
                  />
                  <div className="flex flex-wrap items-end gap-2">
                    {payMode === "BANK" ? (
                      <div className="min-w-[220px] flex-1">
                        <label className="mb-1 block text-[11px] font-medium text-[#525b73]">
                          选择银行流水
                        </label>
                        <NativeSelect
                          value={bankTxnId}
                          onChange={(e) => {
                            const id = e.target.value;
                            setBankTxnId(id);
                            const match = cands?.bank_transactions.find(
                              (x) => x.bank_transaction_id === id,
                            );
                            setPayAmt(match ? match.remaining_amount : "");
                          }}
                          className="h-9 w-full text-xs"
                        >
                          <option value="">请选择流水…</option>
                          {(cands?.bank_transactions ?? []).map((t) => (
                            <option key={t.bank_transaction_id} value={t.bank_transaction_id}>
                              {t.counterparty_match ? "★ " : ""}
                              {t.txn_date} · {t.counterparty_name || t.summary}（剩{" "}
                              {t.remaining_amount}）
                            </option>
                          ))}
                        </NativeSelect>
                      </div>
                    ) : (
                      <>
                        <div className="w-36 space-y-1">
                          <span className="block text-[11px] font-medium text-[#525b73]">日期</span>
                          <DatePicker
                            value={payDate}
                            onChange={setPayDate}
                            ariaLabel="收付日期"
                            className="h-9 text-xs"
                          />
                        </div>
                        <div className="w-28">
                          <label className="mb-1 block text-[11px] font-medium text-[#525b73]">
                            渠道
                          </label>
                          <NativeSelect
                            value={payChannel}
                            onChange={(e) =>
                              setPayChannel(e.target.value as ContractPaymentChannel)
                            }
                            className="h-9 w-full text-xs"
                          >
                            {Object.entries(CHANNEL_LABELS).map(([k, v]) => (
                              <option key={k} value={k}>
                                {v}
                              </option>
                            ))}
                          </NativeSelect>
                        </div>
                      </>
                    )}
                    <div className="w-28">
                      <label className="mb-1 block text-[11px] font-medium text-[#525b73]">
                        金额
                      </label>
                      <Input
                        value={payAmt}
                        onChange={(e) => setPayAmt(e.target.value)}
                        placeholder="自动取余"
                        className="num h-9 font-mono text-xs"
                      />
                    </div>
                    {detail.milestones.length > 0 && (
                      <div className="w-32">
                        <label className="mb-1 block text-[11px] font-medium text-[#525b73]">
                          对应分期
                        </label>
                        <NativeSelect
                          value={payMilestoneId}
                          onChange={(e) => setPayMilestoneId(e.target.value)}
                          className="h-9 w-full text-xs"
                        >
                          <option value="">自动顺延</option>
                          {detail.milestones.map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.stage_no}. {m.name}
                            </option>
                          ))}
                        </NativeSelect>
                      </div>
                    )}
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={busy}
                      onClick={() => void handleLinkPayment()}
                    >
                      登记核销
                    </Button>
                  </div>
                </div>
              )}
              {detail.payment_links.length === 0 ? (
                <div className="py-8 text-center text-[#8a92a6]">暂无核销记录</div>
              ) : (
                <table className="fin-table">
                  <thead>
                    <tr>
                      <th className="text-left">日期</th>
                      <th className="text-left">渠道 / 摘要</th>
                      <th className="text-left">节点</th>
                      <th className="text-right">金额</th>
                      <th className="text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.payment_links.map((lk) => (
                      <tr key={lk.id}>
                        <td className="num font-mono text-[#525b73]">{lk.payment_date}</td>
                        <td>
                          <div>{CHANNEL_LABELS[lk.channel] ?? lk.channel}</div>
                          {lk.bank_summary && (
                            <div className="text-[11px] text-[#8a92a6]">{lk.bank_summary}</div>
                          )}
                        </td>
                        <td className="text-[#525b73]">{lk.milestone_name ?? "自动顺延"}</td>
                        <td className="num text-right font-mono font-medium text-[#16794d]">
                          {formatRmb(lk.amount)}
                        </td>
                        <td className="text-right">
                          {canEdit && (
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={busy}
                              onClick={() => void handleUnlinkPayment(lk.id)}
                              aria-label="解除核销"
                            >
                              <Trash2 className="h-3.5 w-3.5 text-rose-500" />
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}
