"use client";

import { useCallback, useEffect, useState } from "react";
import { Plus, RefreshCw, Settings2, Trash2, Wallet, Wand2 } from "lucide-react";
import { Drawer } from "@/components/Drawer";
import { useToast } from "@/components/ToastProvider";
import { EmptyState, StatStrip, TableSkeleton } from "@/components/UiPrimitives";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/select";
import {
  ApiError,
  apiRequest,
  createIdempotencyKey,
  type OwnerCapitalContributionItem,
  type OwnerCapitalMethod,
  type OwnerCapitalResponse,
} from "@/lib/api";
import { formatRmb, toCents } from "@/lib/money";

const METHOD_LABELS: Record<OwnerCapitalMethod, string> = {
  MONETARY: "货币资金",
  INTANGIBLE: "无形资产",
  EQUIPMENT: "实物设备",
  OTHER: "其他",
};

export function OwnerCapitalTab({
  bookId,
  defaultPeriod,
  canEdit,
  canVoucher,
  canAutoPost,
}: {
  bookId: string;
  defaultPeriod: string;
  canEdit: boolean;
  canVoucher: boolean;
  canAutoPost: boolean;
}) {
  const toastApi = useToast();
  const [data, setData] = useState<OwnerCapitalResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [profileOpen, setProfileOpen] = useState(false);
  const [contribOpen, setContribOpen] = useState(false);
  const [voucherDrawerId, setVoucherDrawerId] = useState<string | null>(null);

  const [profileForm, setProfileForm] = useState({
    subscribed_capital: "",
    established_date: "",
    paid_in_deadline: "",
    shareholder_name: "股东本人",
    note: "",
  });

  const [contribForm, setContribForm] = useState({
    contribution_date: `${defaultPeriod}-15`,
    amount: "",
    shareholder_name: "股东本人",
    method: "MONETARY" as OwnerCapitalMethod,
    bank_account_code: "1002",
    bank_receipt_no: "",
    summary: "",
    generate_voucher: canVoucher,
    auto_post: false,
    record_stamp_duty: canVoucher,
  });

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<OwnerCapitalResponse>(`/books/${bookId}/owner/capital`);
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载实缴资本台账失败");
    } finally {
      setLoading(false);
    }
  }, [bookId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const openProfileDrawer = () => {
    const p = data?.profile;
    setProfileForm({
      subscribed_capital: p?.subscribed_capital ?? "0.00",
      established_date: p?.established_date ?? "",
      paid_in_deadline: p?.paid_in_deadline ?? "",
      shareholder_name: p?.shareholder_name ?? "股东本人",
      note: p?.note ?? "",
    });
    setError(null);
    setProfileOpen(true);
  };

  const openContribDrawer = () => {
    setContribForm({
      contribution_date: `${defaultPeriod}-15`,
      amount: "",
      shareholder_name: data?.profile.shareholder_name ?? "股东本人",
      method: "MONETARY",
      bank_account_code: "1002",
      bank_receipt_no: "",
      summary: "",
      generate_voucher: canVoucher,
      auto_post: false,
      record_stamp_duty: canVoucher,
    });
    setError(null);
    setContribOpen(true);
  };

  const handleSaveProfile = async () => {
    if (!profileForm.subscribed_capital.trim()) {
      setError("请填写认缴资本总额");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<OwnerCapitalResponse>(`/books/${bookId}/owner/capital/profile`, {
        method: "PUT",
        body: {
          subscribed_capital: profileForm.subscribed_capital.trim(),
          established_date: profileForm.established_date || null,
          paid_in_deadline: profileForm.paid_in_deadline || null,
          shareholder_name: profileForm.shareholder_name.trim() || "股东本人",
          note: profileForm.note.trim(),
        },
      });
      setData(res);
      setProfileOpen(false);
      toastApi.success("认缴资本配置已保存");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存认缴配置失败");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateContrib = async () => {
    if (!contribForm.contribution_date || !contribForm.amount.trim()) {
      setError("请填写出资日期与金额");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await apiRequest<OwnerCapitalContributionItem>(
        `/books/${bookId}/owner/capital/contributions`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: {
            contribution_date: contribForm.contribution_date,
            amount: contribForm.amount.trim(),
            shareholder_name: contribForm.shareholder_name.trim() || "股东本人",
            method: contribForm.method,
            bank_account_code: contribForm.bank_account_code || "1002",
            bank_receipt_no: contribForm.bank_receipt_no.trim(),
            summary: contribForm.summary.trim(),
            generate_voucher: canVoucher && contribForm.generate_voucher,
            auto_post: canAutoPost && contribForm.auto_post,
            record_stamp_duty: canVoucher && contribForm.record_stamp_duty,
          },
        },
      );
      setContribOpen(false);
      toastApi.success("实缴出资记录已保存");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存实缴出资失败");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateVoucher = async (row: OwnerCapitalContributionItem) => {
    setBusy(true);
    setError(null);
    try {
      const updated = await apiRequest<OwnerCapitalContributionItem>(
        `/books/${bookId}/owner/capital/contributions/${row.id}/generate-voucher`,
        { method: "POST", body: { auto_post: false } },
      );
      toastApi.success(`已生成草稿凭证 ${updated.voucher_no_display ?? ""}`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "生成凭证失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (row: OwnerCapitalContributionItem) => {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/owner/capital/contributions/${row.id}`, {
        method: "DELETE",
      });
      toastApi.success("已删除出资记录");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "删除失败");
    } finally {
      setBusy(false);
    }
  };

  const summary = data?.summary;
  const remainingPositive = summary ? toCents(summary.remaining_capital) > BigInt(0) : false;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button variant="outline" onClick={() => void loadData()} disabled={loading}>
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新
        </Button>
        {canVoucher && (
          <Button variant="outline" onClick={openProfileDrawer}>
            <Settings2 className="h-3.5 w-3.5" />
            认缴配置
          </Button>
        )}
        {canEdit && (
          <Button variant="primary" onClick={openContribDrawer}>
            <Plus className="h-3.5 w-3.5" />
            登记实缴
          </Button>
        )}
      </div>

      {error && <Alert tone="danger">{error}</Alert>}

      <StatStrip
        items={[
          {
            label: "认缴资本总额",
            value: formatRmb(summary?.subscribed_capital ?? "0.00"),
            meta: data?.profile.shareholder_name ?? "股东本人",
            tone: "default",
          },
          {
            label: "已实缴总额",
            value: formatRmb(summary?.paid_in_total ?? "0.00"),
            meta: `完成率 ${summary?.completion_ratio_pct ?? "0.00"}% · 科目 ${summary?.equity_account_code ?? "3001"}`,
            tone: "success",
          },
          {
            label: "剩余待实缴",
            value: formatRmb(summary?.remaining_capital ?? "0.00"),
            meta: `总账余额 ${formatRmb(summary?.ledger_equity_credit_balance ?? "0.00")}`,
            tone: remainingPositive ? "indigo" : "default",
          },
          {
            label: "5 年实缴截止",
            value: data?.profile.paid_in_deadline ?? "未设置",
            meta:
              summary?.days_to_deadline == null
                ? "请先配置成立日期"
                : summary.is_overdue
                  ? `已逾期 ${Math.abs(summary.days_to_deadline)} 天`
                  : `剩余 ${summary.days_to_deadline} 天`,
            tone: summary?.is_overdue ? "danger" : "default",
          },
        ]}
      />

      {loading && !data ? (
        <TableSkeleton rows={4} cols={7} />
      ) : (data?.contributions ?? []).length === 0 ? (
        <EmptyState
          icon={<Wallet className="h-6 w-6 text-[#8a92a6]" />}
          title="暂无实缴出资记录"
          action={
            canEdit ? (
              <Button variant="primary" onClick={openContribDrawer}>
                <Plus className="h-3.5 w-3.5" />
                登记首笔实缴
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
          <table className="fin-table min-w-[780px]">
            <thead>
              <tr>
                <th className="text-left">出资日期</th>
                <th className="text-left">股东 / 摘要</th>
                <th className="text-left">方式 / 科目</th>
                <th className="text-left">印花税</th>
                <th className="text-right">金额</th>
                <th className="text-left">凭证</th>
                <th className="text-right">操作</th>
              </tr>
            </thead>
            <tbody>
              {(data?.contributions ?? []).map((row) => (
                <tr key={row.id}>
                  <td className="num font-mono text-[#525b73]">{row.contribution_date}</td>
                  <td>
                    <div className="font-medium text-[#1e2433]">{row.summary}</div>
                    <div className="text-[11px] text-[#8a92a6]">{row.shareholder_name}</div>
                  </td>
                  <td>
                    <div className="text-[#1e2433]">{METHOD_LABELS[row.method]}</div>
                    <div className="text-[11px] text-[#8a92a6]">
                      资金 {row.bank_account_code}
                    </div>
                  </td>
                  <td>
                    {row.stamp_duty_entry_id ? (
                      <Badge tone="success">已登记账簿税</Badge>
                    ) : (
                      <Badge tone="neutral">未联动</Badge>
                    )}
                  </td>
                  <td className="num text-right font-mono font-semibold text-[#1e2433]">
                    {formatRmb(row.amount)}
                  </td>
                  <td>
                    {row.voucher_id ? (
                      <button
                        type="button"
                        onClick={() => setVoucherDrawerId(row.voucher_id)}
                        className="num font-mono text-xs font-medium text-[#454a78] hover:underline"
                      >
                        {row.voucher_no_display ?? "查看凭证"}
                      </button>
                    ) : (
                      <Badge tone="neutral">待生凭证</Badge>
                    )}
                  </td>
                  <td className="text-right">
                    {row.status === "DRAFT" && (
                      <div className="inline-flex items-center gap-1.5">
                        {canVoucher && (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={busy}
                            onClick={() => void handleGenerateVoucher(row)}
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
                            onClick={() => void handleDelete(row)}
                            aria-label="删除出资记录"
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

      <Drawer
        open={profileOpen}
        onClose={() => setProfileOpen(false)}
        title="认缴资本配置"
        footer={
          <>
            <Button variant="outline" onClick={() => setProfileOpen(false)}>
              取消
            </Button>
            <Button variant="primary" disabled={busy} onClick={() => void handleSaveProfile()}>
              {busy ? "保存中…" : "保存配置"}
            </Button>
          </>
        }
      >
        <div className="space-y-4 text-xs">
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">认缴资本总额（元）</label>
            <Input
              value={profileForm.subscribed_capital}
              onChange={(e) => setProfileForm((p) => ({ ...p, subscribed_capital: e.target.value }))}
              placeholder="100000.00"
              aria-label="认缴资本总额"
              className="num font-mono"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <span className="block font-medium text-[#525b73]">成立日期</span>
              <DatePicker
                value={profileForm.established_date}
                onChange={(next) => setProfileForm((p) => ({ ...p, established_date: next }))}
                ariaLabel="成立日期"
                className="h-[38px] text-sm"
              />
            </div>
            <div className="space-y-1">
              <span className="block font-medium text-[#525b73]">实缴截止日（选填）</span>
              <DatePicker
                value={profileForm.paid_in_deadline}
                onChange={(next) => setProfileForm((p) => ({ ...p, paid_in_deadline: next }))}
                ariaLabel="实缴截止日"
                className="h-[38px] text-sm"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">股东名称</label>
            <Input
              value={profileForm.shareholder_name}
              onChange={(e) => setProfileForm((p) => ({ ...p, shareholder_name: e.target.value }))}
              placeholder="股东本人"
            />
          </div>
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">备注</label>
            <Input
              value={profileForm.note}
              onChange={(e) => setProfileForm((p) => ({ ...p, note: e.target.value }))}
              placeholder="章程约定 5 年内实缴"
            />
          </div>
        </div>
      </Drawer>

      <Drawer
        open={contribOpen}
        onClose={() => setContribOpen(false)}
        title="登记实缴出资"
        footer={
          <>
            <Button variant="outline" onClick={() => setContribOpen(false)}>
              取消
            </Button>
            <Button variant="primary" disabled={busy} onClick={() => void handleCreateContrib()}>
              {busy ? "保存中…" : "确认保存"}
            </Button>
          </>
        }
      >
        <div className="space-y-4 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <span className="block font-medium text-[#525b73]">出资日期</span>
              <DatePicker
                value={contribForm.contribution_date}
                onChange={(next) => setContribForm((p) => ({ ...p, contribution_date: next }))}
                ariaLabel="出资日期"
                className="h-[38px] text-sm"
              />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-[#525b73]">实缴金额（元）</label>
              <Input
                value={contribForm.amount}
                onChange={(e) => setContribForm((p) => ({ ...p, amount: e.target.value }))}
                placeholder="20000.00"
                aria-label="实缴金额"
                className="num font-mono"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block font-medium text-[#525b73]">出资方式</label>
              <NativeSelect
                value={contribForm.method}
                onChange={(e) =>
                  setContribForm((p) => ({ ...p, method: e.target.value as OwnerCapitalMethod }))
                }
                className="h-[38px] w-full text-sm"
              >
                {Object.entries(METHOD_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </NativeSelect>
            </div>
            <div>
              <label className="mb-1 block font-medium text-[#525b73]">股东名称</label>
              <Input
                value={contribForm.shareholder_name}
                onChange={(e) => setContribForm((p) => ({ ...p, shareholder_name: e.target.value }))}
                placeholder="股东本人"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block font-medium text-[#525b73]">银行回单号</label>
              <Input
                value={contribForm.bank_receipt_no}
                onChange={(e) => setContribForm((p) => ({ ...p, bank_receipt_no: e.target.value }))}
                placeholder="选填"
                className="font-mono text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-[#525b73]">收款科目</label>
              <Input
                value={contribForm.bank_account_code}
                onChange={(e) =>
                  setContribForm((p) => ({ ...p, bank_account_code: e.target.value }))
                }
                placeholder="1002"
                className="font-mono text-xs"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">摘要说明</label>
            <Input
              value={contribForm.summary}
              onChange={(e) => setContribForm((p) => ({ ...p, summary: e.target.value }))}
              placeholder="例如：首期货币实缴出资"
            />
          </div>
          <div className="flex flex-wrap items-center gap-4 pt-1">
            {canVoucher && (
              <label className="inline-flex cursor-pointer items-center gap-2 text-[#525b73]">
                <input
                  type="checkbox"
                  checked={contribForm.record_stamp_duty}
                  onChange={(e) =>
                    setContribForm((p) => ({ ...p, record_stamp_duty: e.target.checked }))
                  }
                />
                联动登记营业账簿印花税
              </label>
            )}
            {canVoucher && (
              <label className="inline-flex cursor-pointer items-center gap-2 text-[#525b73]">
                <input
                  type="checkbox"
                  checked={contribForm.generate_voucher}
                  onChange={(e) =>
                    setContribForm((p) => ({ ...p, generate_voucher: e.target.checked }))
                  }
                />
                同步生成草稿凭证
              </label>
            )}
            {canAutoPost && contribForm.generate_voucher && (
              <label className="inline-flex cursor-pointer items-center gap-2 text-[#525b73]">
                <input
                  type="checkbox"
                  checked={contribForm.auto_post}
                  onChange={(e) =>
                    setContribForm((p) => ({ ...p, auto_post: e.target.checked }))
                  }
                />
                同时审核并过账
              </label>
            )}
          </div>
        </div>
      </Drawer>

      <VoucherDetailDrawer
        open={Boolean(voucherDrawerId)}
        voucherId={voucherDrawerId}
        onClose={() => setVoucherDrawerId(null)}
      />
    </div>
  );
}
