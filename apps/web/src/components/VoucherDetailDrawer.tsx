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
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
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
import { formatFileSize, formatMoneyStr, formatRmb } from "@/lib/money";

const STATUS_BADGES: Record<string, { label: string; tone: "neutral" | "warning" | "success" }> = {
  DRAFT: { label: "草稿", tone: "neutral" },
  APPROVED: { label: "已审核", tone: "warning" },
  POSTED: { label: "已过账", tone: "success" },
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
            .catch(() => {});
        } else if (res.source_id && res.source_type === "BANKING") {
          apiRequest<BankTxnItem>(`/books/${activeBookId}/banking/transactions/${res.source_id}`)
            .then((txn) => {
              if (!cancelled) setSourceTxn(txn);
            })
            .catch(() => {});
        } else if (res.source_id && res.source_type === "ASSET") {
          apiRequest<AssetVoucherSourceSummary>(
            `/books/${activeBookId}/assets/source-summary/${res.source_id}`,
          )
            .then((a) => {
              if (!cancelled) setSourceAsset(a);
            })
            .catch(() => {});
        } else if (res.source_id && res.source_type === "PAYROLL") {
          apiRequest<PayrollRunDetail>(`/books/${activeBookId}/payroll/runs/${res.source_id}`)
            .then((p) => {
              if (!cancelled) setSourcePayroll(p);
            })
            .catch(() => {});
        } else if (res.source_id && res.source_type === "TAX") {
          apiRequest<TaxVoucherSourceSummary>(
            `/books/${activeBookId}/tax/source-summary/${res.source_id}`,
          )
            .then((t) => {
              if (!cancelled) setSourceTax(t);
            })
            .catch(() => {});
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

  const badge = detail
    ? STATUS_BADGES[detail.status] ?? { label: detail.status, tone: "neutral" as const }
    : null;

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
              <Button variant="outline" onClick={() => void handlePrintPreview()}>
                <Printer className="h-3.5 w-3.5" />
                预览套打
              </Button>
              <Button variant="outline" onClick={() => void handleDownloadPdf()}>
                <Download className="h-3.5 w-3.5" />
                下载 PDF
              </Button>
            </div>
            <Link
              href={`/vouchers?period=${encodeURIComponent(detail.period)}`}
              className={buttonVariants({ variant: "primary", size: "md" })}
            >
              前往凭证工作台
              <ExternalLink className="h-3 w-3" />
            </Link>
          </div>
        )
      }
    >
      {loading && <div className="py-12 text-center text-xs text-[#8a92a6]">加载中…</div>}
      {error && <Alert tone="danger">{error}</Alert>}
      {!loading && detail && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {badge && <Badge tone={badge.tone}>{badge.label}</Badge>}
            <Badge tone="neutral">
              来源：{SOURCE_LABELS[detail.source_type] ?? detail.source_type}
            </Badge>
            {detail.is_reversed && <Badge tone="danger">已红字冲销</Badge>}
            <span className="text-[#8a92a6]">附单据 {detail.attachment_count} 张</span>
          </div>

          {sourceInvoice && (
            <Alert
              tone="success"
              icon={<FileSpreadsheet className="h-4 w-4" />}
              action={
                sourceInvoice.file_name ? (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void handleDownloadInvoiceOriginal()}
                  >
                    <Download className="h-3 w-3" />
                    下载原件
                  </Button>
                ) : undefined
              }
            >
              <div className="font-medium text-[#1e2433]">
                源单追溯：数电票 {sourceInvoice.invoice_no}（
                {sourceInvoice.direction === "OUTPUT" ? "销项" : "进项"} ·{" "}
                {sourceInvoice.file_format}）
              </div>
              <div className="text-[11px] text-[#525b73]">
                开票日 {sourceInvoice.issue_date} ·{" "}
                {sourceInvoice.direction === "OUTPUT"
                  ? sourceInvoice.buyer_name
                  : sourceInvoice.seller_name}{" "}
                · 价税合计 {formatRmb(sourceInvoice.total_amount)}
              </div>
            </Alert>
          )}

          {sourceTxn && (
            <Alert
              tone="info"
              icon={<Landmark className="h-4 w-4 text-[#454a78]" />}
              action={
                <Link href="/banking" className={buttonVariants({ variant: "outline", size: "sm" })}>
                  前往银行流水
                  <ExternalLink className="h-3 w-3" />
                </Link>
              }
            >
              <div className="font-medium text-[#1e2433]">
                源单追溯：银行流水（{sourceTxn.direction === "IN" ? "收款" : "付款"}{" "}
                {formatRmb(sourceTxn.amount)}）
              </div>
              <div className="text-[11px] text-[#525b73]">
                {sourceTxn.txn_date} · {sourceTxn.bank_account_name} · 对方{" "}
                {sourceTxn.counterparty_name || "-"} · 流水号 {sourceTxn.bank_serial_no || "-"}
              </div>
            </Alert>
          )}

          {sourceAsset && (
            <Alert
              tone="warning"
              icon={<Layers className="h-4 w-4" />}
              action={
                <Link href="/assets" className={buttonVariants({ variant: "outline", size: "sm" })}>
                  前往固定资产
                  <ExternalLink className="h-3 w-3" />
                </Link>
              }
            >
              <div className="font-medium text-[#1e2433]">源单追溯：{sourceAsset.title}</div>
              <div className="text-[11px] text-[#525b73]">{sourceAsset.subtitle}</div>
            </Alert>
          )}

          {sourcePayroll && (
            <Alert
              tone="success"
              icon={<Users className="h-4 w-4" />}
              action={
                <Link href="/payroll" className={buttonVariants({ variant: "outline", size: "sm" })}>
                  前往薪酬个税
                  <ExternalLink className="h-3 w-3" />
                </Link>
              }
            >
              <div className="font-medium text-[#1e2433]">
                源单追溯：{sourcePayroll.period} 工资表（{sourcePayroll.employee_count} 人）
              </div>
              <div className="text-[11px] text-[#525b73]">
                应发 {formatRmb(sourcePayroll.total_gross_pay)} · 个税{" "}
                {formatRmb(sourcePayroll.total_iit)} · 实发{" "}
                {formatRmb(sourcePayroll.total_net_pay)}
              </div>
            </Alert>
          )}

          {sourceTax && (
            <Alert
              tone="info"
              icon={<Calculator className="h-4 w-4 text-[#454a78]" />}
              action={
                <Link href="/tax" className={buttonVariants({ variant: "outline", size: "sm" })}>
                  前往税务申报
                  <ExternalLink className="h-3 w-3" />
                </Link>
              }
            >
              <div className="font-medium text-[#1e2433]">源单追溯：{sourceTax.title}</div>
              <div className="text-[11px] text-[#525b73]">{sourceTax.subtitle}</div>
            </Alert>
          )}

          <div className="overflow-x-auto rounded-xl border border-[#e3e7f1]">
            <table className="fin-table">
              <thead>
                <tr>
                  <th className="w-10 text-center">#</th>
                  <th className="text-left">摘要</th>
                  <th className="text-left">会计科目 / 辅助核算</th>
                  <th className="text-right">借方金额</th>
                  <th className="text-right">贷方金额</th>
                </tr>
              </thead>
              <tbody>
                {detail.lines.map((ln) => (
                  <tr key={ln.id}>
                    <td className="num text-center text-[#8a92a6]">{ln.line_no}</td>
                    <td className="text-[#1e2433]">{ln.summary}</td>
                    <td className="text-[#1e2433]">
                      <span className="num font-mono text-[#8a92a6]">{ln.account_code}</span>{" "}
                      {ln.account_name}
                      {ln.aux_display.length > 0 && (
                        <div className="mt-0.5 text-[11px] text-[#16794d]">
                          {ln.aux_display.map((d) => `${d.code} ${d.name}`).join(" / ")}
                        </div>
                      )}
                    </td>
                    <td className="num text-right font-mono">
                      {formatMoneyStr(ln.debit_amount, true)}
                    </td>
                    <td className="num text-right font-mono">
                      {formatMoneyStr(ln.credit_amount, true)}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t border-[#dfe4ee] bg-[#f8f9fc] font-semibold text-[#1e2433]">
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
            <div className="rounded-xl border border-[#e3e7f1] p-3">
              <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-[#525b73]">
                <Paperclip className="h-3.5 w-3.5 text-[#8a92a6]" />
                电子附件（{detail.attachments.length}）
              </div>
              <ul className="space-y-1 text-xs">
                {detail.attachments.map((att) => (
                  <li
                    key={att.id}
                    className="flex items-center justify-between rounded-lg bg-[#f8f9fc] px-2.5 py-1.5"
                  >
                    <span className="truncate text-[#2f364d]">{att.file_name}</span>
                    <span className="num shrink-0 text-[#8a92a6]">
                      {formatFileSize(att.file_size)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {printHtml && (
            <div className="overflow-hidden rounded-xl border border-[#e3e7f1]">
              <div className="flex items-center justify-between border-b border-[#eceef4] bg-[#f8f9fc] px-3 py-1.5 text-xs text-[#525b73]">
                <span>套打预览</span>
                <button
                  type="button"
                  onClick={() => setPrintHtml(null)}
                  className="text-[#8a92a6] hover:text-[#1e2433]"
                >
                  收起
                </button>
              </div>
              <iframe title="凭证套打预览" srcDoc={printHtml} className="h-[460px] w-full bg-white" />
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}
