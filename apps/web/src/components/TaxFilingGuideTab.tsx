"use client";

import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ClipboardCheck,
  Copy,
  RefreshCw,
} from "lucide-react";
import { useToast } from "@/components/ToastProvider";
import { StatStrip, TableSkeleton } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { FilterBar } from "@/components/ui/filter-bar";
import { Input } from "@/components/ui/input";
import { PeriodInput } from "@/components/ui/period-input";
import {
  ApiError,
  apiRequest,
  type TaxFilingGuideItem,
  type TaxFilingGuideResponse,
} from "@/lib/api";
import { formatRmb } from "@/lib/money";

export function TaxFilingGuideTab({
  bookId,
  defaultPeriod,
  canEdit,
}: {
  bookId: string;
  defaultPeriod: string;
  canEdit: boolean;
}) {
  const toastApi = useToast();
  const [period, setPeriod] = useState(defaultPeriod);
  const [guide, setGuide] = useState<TaxFilingGuideResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [savingCode, setSavingCode] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [receipts, setReceipts] = useState<Record<string, string>>({});

  useEffect(() => {
    setPeriod(defaultPeriod);
    setGuide(null);
    setReceipts({});
    setExpanded({});
  }, [bookId, defaultPeriod]);

  const loadGuide = useCallback(async () => {
    if (!period.trim() || !/^\d{4}-(0[1-9]|1[0-2])$/.test(period.trim())) return;
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ period: period.trim() });
      const res = await apiRequest<TaxFilingGuideResponse>(
        `/books/${bookId}/tax/filing-guide?${qs.toString()}`,
      );
      setGuide(res);
      setReceipts(() => {
        const next: Record<string, string> = {};
        for (const it of res.items) next[it.item_code] = it.receipt_no;
        return next;
      });
      setExpanded((prev) => {
        if (Object.keys(prev).length > 0) return prev;
        const next: Record<string, boolean> = {};
        for (const it of res.items) next[it.item_code] = it.is_required;
        return next;
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载报税清单失败");
    } finally {
      setLoading(false);
    }
  }, [bookId, period]);

  useEffect(() => {
    void loadGuide();
  }, [loadGuide]);

  const updateChecklist = async (
    item: TaxFilingGuideItem,
    isCompleted: boolean,
    receiptOverride?: string,
  ) => {
    setSavingCode(item.item_code);
    setError(null);
    try {
      const res = await apiRequest<TaxFilingGuideResponse>(
        `/books/${bookId}/tax/filing-guide/checklist`,
        {
          method: "PUT",
          body: {
            period: guide?.period ?? period,
            item_code: item.item_code,
            is_completed: isCompleted,
            is_zero_filing: item.recommended_zero_filing,
            receipt_no: (receiptOverride ?? receipts[item.item_code] ?? "").trim(),
            note: item.note,
          },
        },
      );
      setGuide(res);
      toastApi.success(isCompleted ? `${item.title} 已标记完成` : `${item.title} 已更新`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存申报状态失败");
    } finally {
      setSavingCode(null);
    }
  };

  const copyValue = async (val: string) => {
    try {
      await navigator.clipboard.writeText(val);
      toastApi.success(`已复制 ${val}`);
    } catch {
      toastApi.error("复制失败，请手动选中复制");
    }
  };

  return (
    <div className="space-y-4">
      <FilterBar
        right={
          guide && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge
                tone={
                  guide.completed_count === guide.total_required_count ? "success" : "warning"
                }
              >
                已完成 {guide.completed_count} / {guide.total_required_count} 项
              </Badge>
              <Badge tone={guide.days_remaining < 0 ? "danger" : "neutral"}>
                截止 {guide.due_date}
              </Badge>
            </div>
          )
        }
      >
        <PeriodInput
          value={period}
          onChange={setPeriod}
          label="所属期"
          ariaLabel="报税清单所属期"
        />
        <Button variant="outline" onClick={() => void loadGuide()} disabled={loading}>
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新
        </Button>
      </FilterBar>

      {error && <Alert tone="danger">{error}</Alert>}

      {loading && !guide ? (
        <TableSkeleton rows={5} cols={4} />
      ) : (
        guide && (
          <>
            <StatStrip
              items={[
                {
                  label: "本期应缴合计",
                  value: formatRmb(guide.estimated_total_tax),
                  tone: guide.all_zero_recommended ? "success" : "indigo",
                },
                {
                  label: "必报完成进度",
                  value: `${guide.completed_count} / ${guide.total_required_count}`,
                  tone:
                    guide.completed_count === guide.total_required_count ? "success" : "warning",
                },
                {
                  label: "征期截止日",
                  value: guide.due_date,
                  meta:
                    guide.days_remaining >= 0
                      ? `剩余 ${guide.days_remaining} 天`
                      : `已逾期 ${Math.abs(guide.days_remaining)} 天`,
                  tone: guide.days_remaining < 0 ? "danger" : "default",
                },
                {
                  label: "申报建议",
                  value: guide.all_zero_recommended ? "全项可零申报" : "存在应税/报表项",
                  meta: guide.taxpayer_type === "SMALL_SCALE" ? "小规模纳税人" : "一般纳税人",
                  tone: guide.all_zero_recommended ? "success" : "default",
                },
              ]}
            />

            <div className="space-y-3">
              {guide.items.map((item) => {
                const isOpen = Boolean(expanded[item.item_code]);
                const saving = savingCode === item.item_code;
                return (
                  <div
                    key={item.item_code}
                    className={`rounded-xl border bg-white transition ${
                      item.is_completed ? "border-[#c7e4d5] bg-[#fafdfb]" : "border-[#e3e7f1]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs">
                      <div className="flex min-w-0 flex-wrap items-center gap-2.5">
                        <label className="inline-flex cursor-pointer items-center gap-2">
                          <input
                            type="checkbox"
                            checked={item.is_completed}
                            disabled={!canEdit || saving}
                            onChange={(e) => void updateChecklist(item, e.target.checked)}
                            aria-label={`标记${item.title}已申报`}
                          />
                          <span
                            className={`font-semibold ${
                              item.is_completed ? "text-[#16794d]" : "text-[#1e2433]"
                            }`}
                          >
                            {item.title}
                          </span>
                        </label>
                        <Badge tone="neutral">{item.portal_name}</Badge>
                        {item.recommended_zero_filing && <Badge tone="success">建议零申报</Badge>}
                        {!item.is_required && <Badge tone="indigo">年度提醒</Badge>}
                        <span className="num font-mono text-[11px] text-[#8a92a6]">
                          {item.period_key} · 截止 {item.due_date}
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <span className="num font-mono font-semibold text-[#1e2433]">
                          {formatRmb(item.estimated_tax_due)}
                        </span>
                        {canEdit && (
                          <div className="flex items-center gap-1.5">
                            <Input
                              value={receipts[item.item_code] ?? ""}
                              onChange={(e) =>
                                setReceipts((p) => ({
                                  ...p,
                                  [item.item_code]: e.target.value,
                                }))
                              }
                              placeholder="回执编号"
                              aria-label={`${item.title}回执编号`}
                              className="h-7 w-32 font-mono text-[11px]"
                            />
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={saving}
                              onClick={() =>
                                void updateChecklist(
                                  item,
                                  true,
                                  receipts[item.item_code] ?? "",
                                )
                              }
                            >
                              <ClipboardCheck className="h-3 w-3" />
                              保存回执
                            </Button>
                          </div>
                        )}
                        {item.copy_rows.length > 0 && (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() =>
                              setExpanded((p) => ({ ...p, [item.item_code]: !isOpen }))
                            }
                          >
                            {isOpen ? (
                              <ChevronDown className="h-3.5 w-3.5" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5" />
                            )}
                            {isOpen ? "收起栏次" : "栏次照抄"}
                          </Button>
                        )}
                      </div>
                    </div>

                    {isOpen && (
                      <div className="border-t border-[#eceef4] px-4 py-3 text-xs">
                        <p className="mb-2.5 flex items-start gap-1.5 text-[11px] text-[#525b73]">
                          <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#168a5a]" />
                          <span>{item.step_guide}</span>
                        </p>
                        {item.copy_rows.length > 0 && (
                          <div className="overflow-x-auto rounded-lg border border-[#eceef4]">
                            <table className="fin-table">
                              <thead>
                                <tr>
                                  <th className="w-20 text-left">栏次</th>
                                  <th className="text-left">申报表项目</th>
                                  <th className="w-44 text-right">填报数值</th>
                                  <th className="text-left">口径说明</th>
                                </tr>
                              </thead>
                              <tbody>
                                {item.copy_rows.map((row) => (
                                  <tr key={`${item.item_code}-${row.row_no}`}>
                                    <td className="num font-mono text-[#8a92a6]">{row.row_no}</td>
                                    <td className="text-[#1e2433]">{row.label}</td>
                                    <td className="text-right">
                                      <button
                                        type="button"
                                        onClick={() => void copyValue(row.value)}
                                        className="num inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono font-medium text-[#3c436b] transition hover:bg-[#eef1f8]"
                                        title="点击复制数值"
                                      >
                                        {row.value}
                                        <Copy className="h-3 w-3 text-[#a0a7b8]" />
                                      </button>
                                    </td>
                                    <td className="text-[11px] text-[#8a92a6]">
                                      {row.hint || "-"}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </>
        )
      )}
    </div>
  );
}
