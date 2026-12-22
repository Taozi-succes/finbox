"""标准化中国记账凭证 HTML 套打模板与无头浏览器 PDF 转换。"""

import asyncio
import html
import shutil
import tempfile
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from finbox.core.config import get_settings
from finbox.core.money import to_money
from finbox.core.responses import AppException
from finbox.models.book import Book
from finbox.modules.ledger.schemas import VoucherDetailResponse

_SOURCE_LABELS: dict[str, str] = {
    "MANUAL": "手工",
    "INVOICE": "发票",
    "BANKING": "银行",
    "PAYROLL": "薪酬",
    "ASSET": "资产",
    "TAX": "税务",
    "CLOSING": "结转",
    "OPENING": "期初",
    "REVERSAL": "红冲",
}

_STATUS_LABELS: dict[str, str] = {
    "DRAFT": "草稿",
    "APPROVED": "已审核",
    "POSTED": "已过账",
}


def _fmt_plain(val: str) -> str:
    amount = to_money(val)
    if amount == Decimal("0.00"):
        return ""
    return f"{amount:,.2f}"


def _esc(val: object) -> str:
    return html.escape(str(val or ""), quote=True)


def render_vouchers_html(book: Book, vouchers: Sequence[VoucherDetailResponse]) -> str:
    """渲染标准 A4 记账凭证套打 HTML（所有用户输入均做 HTML 转义）。"""
    cards: list[str] = []
    for idx, v in enumerate(vouchers):
        rows_html: list[str] = []
        for line in v.lines:
            aux_txt = ""
            if line.aux_display:
                tags = " / ".join(
                    f"{d.name or d.code}" for d in line.aux_display
                )
                aux_txt = f'<div class="aux">[{_esc(tags)}]</div>'
            rows_html.append(
                f"""
                <tr>
                  <td class="col-summary">{_esc(line.summary)}</td>
                  <td class="col-account">
                    {_esc(line.account_code)} {_esc(line.account_name)}{aux_txt}
                  </td>
                  <td class="col-amt num">{_esc(_fmt_plain(line.debit_amount))}</td>
                  <td class="col-amt num">{_esc(_fmt_plain(line.credit_amount))}</td>
                </tr>
                """
            )
        # 补足至少 5 行，符合中国纸质凭证套打美观度
        for _ in range(max(0, 5 - len(v.lines))):
            rows_html.append(
                """
                <tr class="empty-row">
                  <td class="col-summary">&nbsp;</td>
                  <td class="col-account">&nbsp;</td>
                  <td class="col-amt">&nbsp;</td>
                  <td class="col-amt">&nbsp;</td>
                </tr>
                """
            )

        stamp = (
            '<div class="stamp-rev">红字冲销</div>'
            if v.source_type == "REVERSAL"
            else ('<div class="stamp-rev">已冲销</div>' if v.is_reversed else "")
        )
        page_break_cls = "page-break" if idx < len(vouchers) - 1 else ""
        src_label = _SOURCE_LABELS.get(v.source_type, v.source_type)
        st_label = _STATUS_LABELS.get(v.status, v.status)
        dr_total = f"{to_money(v.total_debit):,.2f}"
        cr_total = f"{to_money(v.total_credit):,.2f}"

        cards.append(
            f"""
            <article class="voucher-sheet {page_break_cls}">
              {stamp}
              <div class="voucher-header">
                <div class="title">记 账 凭 证</div>
                <div class="sub-line">
                  <span class="left">核算单位：<strong>{_esc(book.name)}</strong></span>
                  <span class="center">日期：{_esc(v.voucher_date.isoformat())}</span>
                  <span class="right">
                    字第：<strong>{_esc(v.voucher_no_display)}</strong>
                    （{_esc(src_label)} · {_esc(st_label)}）
                  </span>
                </div>
                <div class="sub-line meta">
                  <span class="left">统一社会信用代码：{_esc(book.credit_code)}</span>
                  <span class="center">会计期间：{_esc(v.period)}</span>
                  <span class="right">附单据：{_esc(v.attachment_count)} 张</span>
                </div>
              </div>
              <table class="grid">
                <thead>
                  <tr>
                    <th class="col-summary">摘 要</th>
                    <th class="col-account">会计科目 / 辅助核算</th>
                    <th class="col-amt">借方金额（元）</th>
                    <th class="col-amt">贷方金额（元）</th>
                  </tr>
                </thead>
                <tbody>
                  {"".join(rows_html)}
                </tbody>
                <tfoot>
                  <tr>
                    <td colspan="2" class="total-upper">
                      合计（人民币大写）：<strong>{_esc(v.total_debit_upper)}</strong>
                    </td>
                    <td class="col-amt num total-num">{_esc(dr_total)}</td>
                    <td class="col-amt num total-num">{_esc(cr_total)}</td>
                  </tr>
                </tfoot>
              </table>
              <div class="sig-row">
                <span>会计主管：_____________</span>
                <span>记账：{_esc(v.posted_by_name or "______")}</span>
                <span>审核：{_esc(v.approved_by_name or "______")}</span>
                <span>制单：{_esc(v.created_by_name or "______")}</span>
              </div>
            </article>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>记账凭证套打 - {_esc(book.name)}</title>
<style>
  @page {{ size: A4 portrait; margin: 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 0;
    font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif;
    color: #0f172a;
    background: #ffffff;
    font-size: 12px;
  }}
  .voucher-sheet {{
    position: relative;
    padding: 18px 20px 14px;
    border: 1px solid #cbd5e1;
    margin-bottom: 18px;
  }}
  .page-break {{
    page-break-after: always;
  }}
  .stamp-rev {{
    position: absolute;
    right: 22px;
    top: 14px;
    border: 2px solid #e11d48;
    color: #e11d48;
    padding: 2px 10px;
    font-size: 12px;
    font-weight: 700;
    transform: rotate(-6deg);
    letter-spacing: 2px;
  }}
  .title {{
    text-align: center;
    font-size: 22px;
    font-weight: 700;
    letter-spacing: 8px;
    border-bottom: 2px double #0f172a;
    padding-bottom: 6px;
    width: 240px;
    margin: 0 auto 12px;
  }}
  .sub-line {{
    display: flex;
    justify-content: space-between;
    font-size: 11px;
    margin-bottom: 4px;
  }}
  .sub-line.meta {{
    color: #475569;
    margin-bottom: 8px;
  }}
  table.grid {{
    width: 100%;
    border-collapse: collapse;
    border: 1.5px solid #0f172a;
  }}
  table.grid th, table.grid td {{
    border: 1px solid #334155;
    padding: 7px 8px;
    vertical-align: middle;
  }}
  table.grid th {{
    background: #f1f5f9;
    font-weight: 600;
    text-align: center;
  }}
  .col-summary {{ width: 32%; }}
  .col-account {{ width: 36%; }}
  .col-amt {{ width: 16%; }}
  .num {{
    text-align: right;
    font-variant-numeric: tabular-nums lining-nums;
    font-family: "Consolas", "Courier New", monospace;
  }}
  .empty-row td {{ height: 30px; }}
  .aux {{
    margin-top: 2px;
    font-size: 10px;
    color: #475569;
  }}
  .total-upper {{
    font-size: 12px;
    background: #f8fafc;
  }}
  .total-num {{
    font-weight: 700;
    background: #f8fafc;
  }}
  .sig-row {{
    display: flex;
    justify-content: space-between;
    margin-top: 14px;
    font-size: 11px;
    color: #1e293b;
  }}
</style>
</head>
<body>
{"".join(cards)}
</body>
</html>
"""


def find_pdf_browser() -> str | None:
    """探测本地可用 Chromium/Chrome/Edge 可执行文件。"""
    settings = get_settings()
    if settings.pdf_browser_path and Path(settings.pdf_browser_path).is_file():
        return settings.pdf_browser_path

    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for path_str in candidates:
        if Path(path_str).is_file():
            return path_str

    for bin_name in ("google-chrome", "chromium", "chromium-browser", "msedge"):
        found = shutil.which(bin_name)
        if found:
            return found
    return None


async def html_to_pdf_bytes(html_content: str) -> bytes:
    """通过无头浏览器将凭证 HTML 渲染为标准 PDF 字节流。"""
    browser = find_pdf_browser()
    if not browser:
        raise AppException(
            "未检测到可用的 PDF 渲染浏览器（Chrome / Edge / Chromium）",
            error_code="PDF_ENGINE_UNAVAILABLE",
            status_code=503,
        )

    with tempfile.TemporaryDirectory(prefix="finbox_pdf_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        html_path = tmp_path / "voucher.html"
        pdf_path = tmp_path / "voucher.pdf"
        html_path.write_text(html_content, encoding="utf-8")

        proc = await asyncio.create_subprocess_exec(
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=20.0)
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise AppException(
                "生成 PDF 超时，请稍后重试",
                error_code="PDF_RENDER_TIMEOUT",
                status_code=504,
            ) from exc

        if proc.returncode != 0 or not pdf_path.is_file():
            err_hint = stderr.decode("utf-8", errors="ignore")[:200]
            raise AppException(
                f"生成 PDF 失败：{err_hint or '未知错误'}",
                error_code="PDF_RENDER_FAILED",
                status_code=500,
            )

        pdf_bytes = pdf_path.read_bytes()
        if not pdf_bytes.startswith(b"%PDF-"):
            raise AppException(
                "生成的 PDF 内容校验失败",
                error_code="PDF_RENDER_FAILED",
                status_code=500,
            )
        return pdf_bytes
