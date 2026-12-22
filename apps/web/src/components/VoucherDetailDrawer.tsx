"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Calculator,
  Download,
  ExternalLink,
  FileSpreadsheet,
  Landmark,
  Layers,
  Paperclip,
  Printer,
  Users,
} from "lucide-react";
import { Drawer } from "@/components/Drawer";
import {
  ApiError,
  apiFetchBlob,
  apiRequest,
  type AssetVoucherSourceSummary,
  type BankTxnItem,
  type InvoiceDetail,
  type PayrollRunDetail,
  type TaxVoucherSourceSummary,
  type VoucherDetail,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatFileSize, formatMoneyStr } from "@/lib/money";

const STATUS_BADGES: Record<string, { label: string; cls: string }> = {
  DRAFT: { label: "草稿", cls: "bg-slate-100 text-slate-600" },
  APPROVED: { label: "已审核", cls: "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20" },
  POSTED: { label: "已过账", cls: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-600/20" },
};

const SOURCE_LABELS: Record<string, string> = {
  MANUAL: "手工",
  INVOICE: "发票",
  BANKING: "银行",
  PAYROLL: "薪酬",
  ASSET: "资产",
  TAX: "税务",
  CLOSING: "结转",
  OPENING: "期初",
  REVERSAL: "红冲",
};

interface VoucherDetailDrawerProps {
  open: boolean;
  voucherId: string | null;
  onClose: () => void;
}

export function VoucherDetailDrawer({ open, voucherId, onClose }: VoucherDetailDrawerProps) {
  const { activeBook } = useAuth();
  const activeBookId = activeBook?.id ?? null;
  const [detail, setDetail] = useState<VoucherDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [printHtml, setPrintHtml] = useState<string | null>(null);
  const [sourceInvoice, setSourceInvoice] = useState<InvoiceDetail | null>(null);
  const [sourceTxn, setSourceTxn] = useState<BankTxnItem | null>(null);
  const [sourceAsset, setSourceAsset] = useState<AssetVoucherSourceSummary | null>(null);
  const [sourcePayroll, setSourcePayroll] = useState<PayrollRunDetail | null>(null);
  const [sourceTax, setSourceTax] = useState<TaxVoucherSourceSummary | null>(null);

  useEffect(() => {
    if (!open || !voucherId || !activeBookId) {
      setDetail(null);
      setPrintHtml(null);
      setError(null);
      setSourceInvoice(null);
      setSourceTxn(null);
      setSourceAsset(null);
      setSourcePayroll(null);
      setSourceTax(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    setPrintHtml(null);
    setSourceInvoice(null);
    setSourceTxn(null);
    setSourceAsset(null);
    setSourcePayroll(null);
    setSourceTax(null);
    apiRequest<VoucherDetail>(`/books/${activeBookId}/vouchers/${voucherId}`)
      .then((res) => {
        if (cancelled) return;
        setDetail(res);
        if (res.source_id && res.source_type === "INVOICE") {
          apiRequest<InvoiceDetail>(`/books/${activeBookId}/invoices/${res.source_id}`)
            .then((inv) => {
              if (!cancelled) setSourceInvoice(inv);
            })
            .catch(() => {
              // 静默忽略非关键源单加载失败
            });
        } else if (res.source_id && res.source_type === "BANKING") {
          apiRequest<BankTxnItem>(`/books/${activeBookId}/banking/transactions/${res.source_id}`)
            .then((txn) => {
              if (!cancelled) setSourceTxn(txn);
            })
            .catch(() => {
              // 静默忽略非关键源单加载失败
            });
        } else if (res.source_id && res.source_type === "ASSET") {
          apiRequest<AssetVoucherSourceSummary>(
            `/books/${activeBookId}/assets/source-summary/${res.source_id}`,
          )
            .then((a) => {
              if (!cancelled) setSourceAsset(a);
            })
            .catch(() => {
              // 静默忽略非关键源单加载失败
            });
        } else if (res.source_id && res.source_type === "PAYROLL") {
          apiRequest<PayrollRunDetail>(`/books/${activeBookId}/payroll/runs/${res.source_id}`)
            .then((p) => {
              if (!cancelled) setSourcePayroll(p);
            })
            .catch(() => {
              // 静默忽略非关键源单加载失败
            });
        } else if (res.source_id && res.source_type === "TAX") {
          apiRequest<TaxVoucherSourceSummary>(
            `/books/${activeBookId}/tax/source-summary/${res.source_id}`,
          )
            .then((t) => {
              if (!cancelled) setSourceTax(t);
            })
            .catch(() => {
              // 静默忽略非关键源单加载失败
            });
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "加载凭证详情失败");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, voucherId, activeBookId]);

  const handleDownloadInvoiceOriginal = async () => {
    if (!activeBookId || !sourceInvoice) return;
    try {
      const { blob } = await apiFetchBlob(
        `/books/${activeBookId}/invoices/${sourceInvoice.id}/original`,
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download =
        sourceInvoice.file_name ||
        `${sourceInvoice.invoice_no}.${sourceInvoice.file_format.toLowerCase()}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "下载发票原件失败");
    }
  };

  const handlePrintPreview = async () => {
    if (!activeBookId || !detail) return;
    try {
      const { blob } = await apiFetchBlob(
        `/books/${activeBookId}/vouchers/${detail.id}/print?format=html`,
      );
      setPrintHtml(await blob.text());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载套打预览失败");
    }
  };

  const handleDownloadPdf = async () => {
    if (!activeBookId || !detail) return;
    try {
      const { blob } = await apiFetchBlob(
        `/books/${activeBookId}/vouchers/${detail.id}/print?format=pdf`,
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${detail.voucher_no_display}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "生成 PDF 失败");
    }
  };

  const badge = detail ? STATUS_BADGES[detail.status] ?? { label: detail.status, cls: "" } : null;

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={detail ? `原始凭证：${detail.period} ${detail.voucher_no_display}` : "原始凭证穿透"}
      subtitle={
        detail
          ? `日期 ${detail.voucher_date} · 制单 ${detail.created_by_name ?? "-"} · 审核 ${detail.approved_by_name ?? "-"} · 记账 ${detail.posted_by_name ?? "-"}`
          : undefined
      }
      widthClass="max-w-3xl"
      footer={
        detail && (
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void handlePrintPreview()}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
              >
                <Printer className="h-3.5 w-3.5" />
                预览套打
              </button>
              <button
                type="button"
                onClick={() => void handleDownloadPdf()}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
              >
                <Download className="h-3.5 w-3.5" />
                下载 PDF
              </button>
            </div>
            <Link
              href={`/vouchers?period=${encodeURIComponent(detail.period)}`}
              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
            >
              前往凭证工作台
              <ExternalLink className="h-3 w-3" />
            </Link>
          </div>
        )
      }
    >
      {loading && <div className="py-12 text-center text-xs text-slate-400">正在加载凭证…</div>}
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </div>
      )}
      {!loading && detail && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {badge && (
              <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${badge.cls}`}>
                {badge.label}
              </span>
            )}
            <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">
              来源：{SOURCE_LABELS[detail.source_type] ?? detail.source_type}
            </span>
            {detail.is_reversed && (
              <span className="rounded bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-600">
                已红字冲销
              </span>
            )}
            <span className="text-slate-500">附单据 {detail.attachment_count} 张</span>
          </div>

          {sourceInvoice && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-teal-200 bg-teal-50/70 px-3 py-2 text-xs">
              <div className="flex items-center gap-2 text-teal-900">
                <FileSpreadsheet className="h-4 w-4 shrink-0 text-teal-600" />
                <div>
                  <div className="font-medium">
                    源单追溯：数电票 {sourceInvoice.invoice_no}（
                    {sourceInvoice.direction === "OUTPUT" ? "销项" : "进项"} ·{" "}
                    {sourceInvoice.file_format}）
                  </div>
                  <div className="text-[11px] text-teal-700">
                    开票日 {sourceInvoice.issue_date} ·{" "}
                    {sourceInvoice.direction === "OUTPUT"
                      ? sourceInvoice.buyer_name
                      : sourceInvoice.seller_name}{" "}
                    · 价税合计 ¥{formatMoneyStr(sourceInvoice.total_amount)}
                  </div>
                </div>
              </div>
              {sourceInvoice.file_name && (
                <button
                  type="button"
                  onClick={() => void handleDownloadInvoiceOriginal()}
                  className="inline-flex items-center gap-1 rounded border border-teal-300 bg-white px-2.5 py-1 text-[11px] font-medium text-teal-800 hover:bg-teal-50"
                >
                  <Download className="h-3 w-3" />
                  下载原件
                </button>
              )}
            </div>
          )}

          {sourceTxn && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-200 bg-sky-50/70 px-3 py-2 text-xs">
              <div className="flex items-center gap-2 text-sky-900">
                <Landmark className="h-4 w-4 shrink-0 text-sky-600" />
                <div>
                  <div className="font-medium">
                    源单追溯：银行流水（{sourceTxn.direction === "IN" ? "收款" : "付款"} ¥
                    {formatMoneyStr(sourceTxn.amount)}）
                  </div>
                  <div className="text-[11px] text-sky-700">
                    {sourceTxn.txn_date} · {sourceTxn.bank_account_name} · 对方{" "}
                    {sourceTxn.counterparty_name || "-"} · 流水号{" "}
                    {sourceTxn.bank_serial_no || "-"}
                  </div>
                </div>
              </div>
              <Link
                href="/banking"
                className="inline-flex items-center gap-1 rounded border border-sky-300 bg-white px-2.5 py-1 text-[11px] font-medium text-sky-800 hover:bg-sky-50"
              >
                前往银行流水
                <ExternalLink className="h-3 w-3" />
              </Link>
            </div>
          )}

          {sourceAsset && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs">
              <div className="flex items-center gap-2 text-amber-900">
                <Layers className="h-4 w-4 shrink-0 text-amber-600" />
                <div>
                  <div className="font-medium">源单追溯：{sourceAsset.title}</div>
                  <div className="text-[11px] text-amber-700">{sourceAsset.subtitle}</div>
                </div>
              </div>
              <Link
                href="/assets"
                className="inline-flex items-center gap-1 rounded border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-medium text-amber-800 hover:bg-amber-50"
              >
                前往固定资产
                <ExternalLink className="h-3 w-3" />
              </Link>
            </div>
          )}

          {sourcePayroll && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs">
              <div className="flex items-center gap-2 text-emerald-900">
                <Users className="h-4 w-4 shrink-0 text-emerald-600" />
                <div>
                  <div className="font-medium">
                    源单追溯：{sourcePayroll.period} 工资表（{sourcePayroll.employee_count} 人）
                  </div>
                  <div className="text-[11px] text-emerald-700">
                    应发 ¥{formatMoneyStr(sourcePayroll.total_gross_pay)} · 个税 ¥
                    {formatMoneyStr(sourcePayroll.total_iit)} · 实发 ¥
                    {formatMoneyStr(sourcePayroll.total_net_pay)}
                  </div>
                </div>
              </div>
              <Link
                href="/payroll"
                className="inline-flex items-center gap-1 rounded border border-emerald-300 bg-white px-2.5 py-1 text-[11px] font-medium text-emerald-800 hover:bg-emerald-50"
              >
                前往薪酬个税
                <ExternalLink className="h-3 w-3" />
              </Link>
            </div>
          )}

          {sourceTax && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-200 bg-indigo-50/70 px-3 py-2 text-xs">
              <div className="flex items-center gap-2 text-indigo-900">
                <Calculator className="h-4 w-4 shrink-0 text-indigo-600" />
                <div>
                  <div className="font-medium">源单追溯：{sourceTax.title}</div>
                  <div className="text-[11px] text-indigo-700">{sourceTax.subtitle}</div>
                </div>
              </div>
              <Link
                href="/tax"
                className="inline-flex items-center gap-1 rounded border border-indigo-300 bg-white px-2.5 py-1 text-[11px] font-medium text-indigo-800 hover:bg-indigo-50"
              >
                前往税务申报
                <ExternalLink className="h-3 w-3" />
              </Link>
            </div>
          )}

          <div className="overflow-hidden rounded-lg border border-slate-200">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                  <th className="w-10 px-2 py-2 text-center font-medium">#</th>
                  <th className="px-3 py-2 text-left font-medium">摘要</th>
                  <th className="px-3 py-2 text-left font-medium">会计科目 / 辅助核算</th>
                  <th className="px-3 py-2 text-right font-medium">借方金额</th>
                  <th className="px-3 py-2 text-right font-medium">贷方金额</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {detail.lines.map((ln) => (
                  <tr key={ln.id}>
                    <td className="num px-2 py-2 text-center text-slate-400">{ln.line_no}</td>
                    <td className="px-3 py-2 text-slate-800">{ln.summary}</td>
                    <td className="px-3 py-2 text-slate-800">
                      <span className="num font-mono text-slate-500">{ln.account_code}</span>{" "}
                      {ln.account_name}
                      {ln.aux_display.length > 0 && (
                        <div className="mt-0.5 text-[11px] text-teal-700">
                          {ln.aux_display.map((d) => `${d.code} ${d.name}`).join(" / ")}
                        </div>
                      )}
                    </td>
                    <td className="num px-3 py-2 text-right font-mono">
                      {formatMoneyStr(ln.debit_amount, true)}
                    </td>
                    <td className="num px-3 py-2 text-right font-mono">
                      {formatMoneyStr(ln.credit_amount, true)}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t border-slate-200 bg-slate-50 font-semibold">
                  <td colSpan={3} className="px-3 py-2">
                    合计（人民币大写）：{detail.total_debit_upper}
                  </td>
                  <td className="num px-3 py-2 text-right font-mono">
                    {formatMoneyStr(detail.total_debit)}
                  </td>
                  <td className="num px-3 py-2 text-right font-mono">
                    {formatMoneyStr(detail.total_credit)}
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>

          {detail.attachments.length > 0 && (
            <div className="rounded-lg border border-slate-200 p-3">
              <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-slate-700">
                <Paperclip className="h-3.5 w-3.5 text-slate-400" />
                电子附件（{detail.attachments.length}）
              </div>
              <ul className="space-y-1 text-xs">
                {detail.attachments.map((att) => (
                  <li
                    key={att.id}
                    className="flex items-center justify-between rounded bg-slate-50 px-2.5 py-1.5"
                  >
                    <span className="truncate text-slate-700">{att.file_name}</span>
                    <span className="num shrink-0 text-slate-400">
                      {formatFileSize(att.file_size)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {printHtml && (
            <div className="overflow-hidden rounded-lg border border-slate-200">
              <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-600">
                <span>套打预览</span>
                <button
                  type="button"
                  onClick={() => setPrintHtml(null)}
                  className="text-slate-400 hover:text-slate-700"
                >
                  收起
                </button>
              </div>
              <iframe
                title="凭证套打预览"
                srcDoc={printHtml}
                className="h-[460px] w-full bg-white"
              />
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}
