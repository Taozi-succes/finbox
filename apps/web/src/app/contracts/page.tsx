"use client";

import { useCallback, useEffect, useState } from "react";
import { Eye, FileCheck2, Plus, RefreshCw, Trash2, Upload } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ContractCreateDrawer } from "@/components/ContractCreateDrawer";
import { ContractDetailDrawer } from "@/components/ContractDetailDrawer";
import { useToast } from "@/components/ToastProvider";
import {
  EmptyState,
  NoBookEmptyState,
  PageHeader,
  StatStrip,
  TableSkeleton,
} from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { FilterBar, SearchInput } from "@/components/ui/filter-bar";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { NativeSelect } from "@/components/ui/select";
import {
  ApiError,
  apiRequest,
  type ContractDirection,
  type ContractListItem,
  type ContractListResponse,
  type ContractStatus,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatRmb, toCents } from "@/lib/money";

const STATUS_LABELS: Record<ContractStatus, { label: string; tone: "neutral" | "success" | "warning" | "indigo" }> = {
  DRAFT: { label: "草稿", tone: "neutral" },
  ACTIVE: { label: "执行中", tone: "indigo" },
  COMPLETED: { label: "已完成", tone: "success" },
  TERMINATED: { label: "已终止", tone: "neutral" },
};

function calcPct(part: string, total: string): number {
  const t = toCents(total);
  if (t <= BigInt(0)) return 0;
  const p = toCents(part);
  if (p <= BigInt(0)) return 0;
  const pct = Number((p * BigInt(100)) / t);
  return Math.min(100, Math.max(0, pct));
}

export default function ContractsPage() {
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

  const [data, setData] = useState<ContractListResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dirFilter, setDirFilter] = useState<"ALL" | ContractDirection>("ALL");
  const [statusFilter, setStatusFilter] = useState<"" | ContractStatus>("");
  const [keyword, setKeyword] = useState("");

  const [createOpen, setCreateOpen] = useState(false);
  const [autoUpload, setAutoUpload] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (!bookId) return;
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (dirFilter !== "ALL") qs.set("direction", dirFilter);
      if (statusFilter) qs.set("status", statusFilter);
      if (keyword.trim()) qs.set("keyword", keyword.trim());
      const q = qs.toString();
      const res = await apiRequest<ContractListResponse>(
        `/books/${bookId}/contracts${q ? `?${q}` : ""}`,
      );
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载合同台账失败");
    } finally {
      setLoading(false);
    }
  }, [bookId, dirFilter, statusFilter, keyword]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleDelete = async (row: ContractListItem) => {
    if (!bookId) return;
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/contracts/${row.id}`, { method: "DELETE" });
      toastApi.success("合同已删除");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "删除合同失败");
    }
  };

  const summary = data?.summary;
  const overduePos = summary ? toCents(summary.sales_overdue) > BigInt(0) : false;

  return (
    <AppShell>
      {!activeBook ? (
        <NoBookEmptyState />
      ) : (
        <div className="space-y-4">
          <PageHeader
            title="业务合同"
            subtitle={activeBook.name}
            actions={
              <>
                <Button variant="outline" onClick={() => void loadData()} disabled={loading}>
                  <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                  刷新
                </Button>
                {canEdit && (
                  <>
                    <Button
                      variant="outline"
                      onClick={() => {
                        setAutoUpload(true);
                        setCreateOpen(true);
                      }}
                    >
                      <Upload className="h-3.5 w-3.5" />
                      上传提取
                    </Button>
                    <Button
                      variant="primary"
                      onClick={() => {
                        setAutoUpload(false);
                        setCreateOpen(true);
                      }}
                    >
                      <Plus className="h-3.5 w-3.5" />
                      新建合同
                    </Button>
                  </>
                )}
              </>
            }
          />

          {error && <Alert tone="danger">{error}</Alert>}

          <StatStrip
            items={[
              {
                label: "销售在手总额",
                value: formatRmb(summary?.sales_total ?? "0.00"),
                meta: `待开票 ${formatRmb(summary?.sales_uninvoiced ?? "0.00")}`,
                tone: "indigo",
              },
              {
                label: "应收未收",
                value: formatRmb(summary?.sales_unpaid ?? "0.00"),
                meta: `已开未收 ${formatRmb(summary?.sales_ar_balance ?? "0.00")} · 逾期 ${formatRmb(summary?.sales_overdue ?? "0.00")}`,
                tone: overduePos ? "danger" : "default",
              },
              {
                label: "采购待付",
                value: formatRmb(summary?.purchase_unpaid ?? "0.00"),
                meta: `采购总额 ${formatRmb(summary?.purchase_total ?? "0.00")}`,
                tone: "default",
              },
              summary?.small_scale_quarter_key
                ? {
                    label: `${summary.small_scale_quarter_key} 剩余免税额`,
                    value: formatRmb(summary.small_scale_quarter_remaining_exempt ?? "0.00"),
                    meta: `已开 ${formatRmb(summary.small_scale_quarter_invoiced_excl_tax ?? "0.00")} · 待开 ${formatRmb(summary.small_scale_active_sales_uninvoiced_excl_tax ?? "0.00")}`,
                    tone: summary.small_scale_exceed_warning ? "warning" : "success",
                  }
                : {
                    label: "已联动印花税",
                    value: `${summary?.stamp_duty_linked_count ?? 0} 份`,
                    meta: `执行中 ${summary?.active_count ?? 0} 份`,
                    tone: "success",
                  },
            ]}
          />

          <FilterBar>
            <SegmentedControl
              value={dirFilter}
              options={[
                { value: "ALL", label: "全部" },
                { value: "SALES", label: "销售合同" },
                { value: "PURCHASE", label: "采购合同" },
              ]}
              onChange={setDirFilter}
            />
            <NativeSelect
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as "" | ContractStatus)}
              className="h-9 w-28 text-xs"
            >
              <option value="">全部状态</option>
              <option value="ACTIVE">执行中</option>
              <option value="DRAFT">草稿</option>
              <option value="COMPLETED">已完成</option>
              <option value="TERMINATED">已终止</option>
            </NativeSelect>
            <SearchInput
              value={keyword}
              onChange={setKeyword}
              placeholder="搜编号/合同名/对方单位"
            />
          </FilterBar>

          {loading && !data ? (
            <TableSkeleton rows={5} cols={8} />
          ) : (data?.items ?? []).length === 0 ? (
            <EmptyState
              icon={<FileCheck2 className="h-6 w-6 text-[#8a92a6]" />}
              title="暂无合同记录"
              action={
                canEdit ? (
                  <Button
                    variant="primary"
                    onClick={() => {
                      setAutoUpload(false);
                      setCreateOpen(true);
                    }}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    新建首份合同
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
              <table className="fin-table min-w-[920px]">
                <thead>
                  <tr>
                    <th className="text-left">编号 / 合同名称</th>
                    <th className="text-left">对方单位</th>
                    <th className="text-left">签约日</th>
                    <th className="text-right">合同总额</th>
                    <th className="text-left">开票进度</th>
                    <th className="text-left">收付进度</th>
                    <th className="text-left">印花税</th>
                    <th className="text-left">状态</th>
                    <th className="text-right">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.items ?? []).map((row) => {
                    const invPct = calcPct(row.invoiced_amount, row.total_amount);
                    const payPct = calcPct(row.paid_amount, row.total_amount);
                    const st = STATUS_LABELS[row.status] ?? STATUS_LABELS.ACTIVE;
                    return (
                      <tr key={row.id}>
                        <td>
                          <button
                            type="button"
                            onClick={() => setDetailId(row.id)}
                            className="text-left font-medium text-[#1e2433] hover:text-[#454a78] hover:underline"
                          >
                            {row.title}
                          </button>
                          <div className="num flex items-center gap-1.5 font-mono text-[11px] text-[#8a92a6]">
                            <span>{row.contract_no}</span>
                            <Badge tone={row.direction === "SALES" ? "indigo" : "neutral"}>
                              {row.direction === "SALES" ? "销" : "采"}
                            </Badge>
                          </div>
                        </td>
                        <td className="text-[#525b73]">{row.counterparty_name}</td>
                        <td className="num font-mono text-[#525b73]">{row.sign_date}</td>
                        <td className="num text-right font-mono font-semibold text-[#1e2433]">
                          {formatRmb(row.total_amount)}
                        </td>
                        <td className="w-32">
                          <div className="num flex justify-between text-[11px] text-[#6d768d]">
                            <span>{invPct}%</span>
                            <span>{formatRmb(row.invoiced_amount)}</span>
                          </div>
                          <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-[#eceef4]">
                            <div
                              className="h-full rounded-full bg-[#454a78]"
                              style={{ width: `${invPct}%` }}
                            />
                          </div>
                        </td>
                        <td className="w-32">
                          <div className="num flex justify-between text-[11px] text-[#6d768d]">
                            <span>{payPct}%</span>
                            <span>{formatRmb(row.paid_amount)}</span>
                          </div>
                          <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-[#eceef4]">
                            <div
                              className="h-full rounded-full bg-[#168a5a]"
                              style={{ width: `${payPct}%` }}
                            />
                          </div>
                        </td>
                        <td>
                          {row.stamp_duty_entry_id ? (
                            <Badge tone="success">已登记</Badge>
                          ) : row.stamp_duty_item_code && row.stamp_duty_item_code !== "NONE" ? (
                            <Badge tone="warning">未登记</Badge>
                          ) : (
                            <Badge tone="neutral">非应税</Badge>
                          )}
                        </td>
                        <td>
                          <Badge tone={st.tone}>{st.label}</Badge>
                        </td>
                        <td className="text-right">
                          <div className="inline-flex items-center gap-1">
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => setDetailId(row.id)}
                            >
                              <Eye className="h-3 w-3" />
                              详情
                            </Button>
                            {canEdit && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => void handleDelete(row)}
                                aria-label="删除合同"
                              >
                                <Trash2 className="h-3.5 w-3.5 text-rose-500" />
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {bookId && (
            <>
              <ContractCreateDrawer
                open={createOpen}
                bookId={bookId}
                defaultPeriod={activeBook.current_period}
                taxpayerType={activeBook.taxpayer_type}
                canVoucher={canVoucher}
                autoTriggerUpload={autoUpload}
                onClose={() => setCreateOpen(false)}
                onCreated={() => void loadData()}
              />
              <ContractDetailDrawer
                open={Boolean(detailId)}
                bookId={bookId}
                contractId={detailId}
                canEdit={canEdit}
                canVoucher={canVoucher}
                onClose={() => setDetailId(null)}
                onChanged={() => void loadData()}
              />
            </>
          )}
        </div>
      )}
    </AppShell>
  );
}
