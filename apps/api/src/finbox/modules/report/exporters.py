"""电子税局同口径 Excel (.xlsx) 与标准化 HTML/PDF 账簿报表导出器。"""

import html
import io
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from finbox.core.money import to_money
from finbox.models.book import Book
from finbox.modules.report.schemas import (
    AuxBalanceLedgerResponse,
    BalanceSheetResponse,
    CashFlowStatementResponse,
    ChronologicalLedgerResponse,
    GeneralLedgerResponse,
    IncomeStatementResponse,
    MultiColumnLedgerResponse,
    ReportReconciliationResponse,
    SubsidiaryLedgerResponse,
    TrialBalanceLedgerResponse,
)

_THIN = Side(border_style="thin", color="334155")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEADER_FILL = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
_TOTAL_FILL = PatternFill(start_color="ECFDF5", end_color="ECFDF5", fill_type="solid")
_TITLE_FONT = Font(name="Microsoft YaHei", size=14, bold=True, color="0F172A")
_META_FONT = Font(name="Microsoft YaHei", size=9, color="475569")
_HEADER_FONT = Font(name="Microsoft YaHei", size=10, bold=True, color="0F172A")
_BODY_FONT = Font(name="Microsoft YaHei", size=9, color="0F172A")
_TOTAL_FONT = Font(name="Microsoft YaHei", size=9, bold=True, color="0F172A")
_NUM_FMT = "#,##0.00"


def _esc(val: object) -> str:
    return html.escape(str(val or ""), quote=True)


def _fmt_display(val: str) -> str:
    return f"{to_money(val):,.2f}"


def _write_sheet_banner(ws: Any, title: str, book: Book, period_label: str, col_count: int) -> int:
    end_col = get_column_letter(col_count)
    ws.merge_cells(f"A1:{end_col}1")
    ws["A1"] = title
    ws["A1"].font = _TITLE_FONT
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells(f"A2:{end_col}2")
    ws["A2"] = (
        f"编制单位：{book.name}    统一社会信用代码：{book.credit_code}"
        f"    所属期间：{period_label}    单位：元"
    )
    ws["A2"].font = _META_FONT
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20
    return 3


def _style_header_row(ws: Any, row_idx: int, headers: list[str]) -> None:
    for col_idx, text in enumerate(headers, start=1):
        cell = ws.cell(row=row_idx, column=col_idx, value=text)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.border = _BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row_idx].height = 24


def _set_cell_money(cell: Any, value: str | Decimal, bold: bool = False, fill: Any = None) -> None:
    dec = to_money(value)
    cell.value = dec
    cell.number_format = _NUM_FMT
    cell.alignment = Alignment(horizontal="right", vertical="center")
    cell.font = _TOTAL_FONT if bold else _BODY_FONT
    cell.border = _BORDER
    if fill is not None:
        cell.fill = fill


def _auto_widths(ws: Any, widths: list[float]) -> None:
    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w


def _build_bs_sheet(ws: Any, book: Book, bs: BalanceSheetResponse) -> None:
    headers = [
        "资产",
        "行次",
        "期末余额",
        "年初余额",
        "负债和所有者权益",
        "行次",
        "期末余额",
        "年初余额",
    ]
    row_idx = _write_sheet_banner(ws, bs.report_name, book, bs.period, 8)
    _style_header_row(ws, row_idx, headers)
    row_idx += 1

    max_len = max(len(bs.assets_lines), len(bs.liabilities_equity_lines))
    for i in range(max_len):
        a = bs.assets_lines[i] if i < len(bs.assets_lines) else None
        b = bs.liabilities_equity_lines[i] if i < len(bs.liabilities_equity_lines) else None

        if a is not None:
            fill = _TOTAL_FILL if a.is_total else (_HEADER_FILL if a.is_subtotal else None)
            font = _TOTAL_FONT if (a.is_total or a.is_subtotal) else _BODY_FONT
            c1 = ws.cell(row=row_idx, column=1, value=a.label)
            c1.font, c1.border, c1.alignment = font, _BORDER, Alignment(horizontal="left")
            if fill:
                c1.fill = fill
            c2 = ws.cell(row=row_idx, column=2, value=a.line_no)
            c2.font, c2.border, c2.alignment = font, _BORDER, Alignment(horizontal="center")
            if fill:
                c2.fill = fill
            _set_cell_money(
                ws.cell(row=row_idx, column=3),
                a.ending_amount,
                bold=a.is_total or a.is_subtotal,
                fill=fill,
            )
            _set_cell_money(
                ws.cell(row=row_idx, column=4),
                a.beginning_amount,
                bold=a.is_total or a.is_subtotal,
                fill=fill,
            )
        else:
            for col in (1, 2, 3, 4):
                c = ws.cell(row=row_idx, column=col, value="")
                c.border = _BORDER

        if b is not None:
            fill = _TOTAL_FILL if b.is_total else (_HEADER_FILL if b.is_subtotal else None)
            font = _TOTAL_FONT if (b.is_total or b.is_subtotal) else _BODY_FONT
            c5 = ws.cell(row=row_idx, column=5, value=b.label)
            c5.font, c5.border, c5.alignment = font, _BORDER, Alignment(horizontal="left")
            if fill:
                c5.fill = fill
            c6 = ws.cell(row=row_idx, column=6, value=b.line_no)
            c6.font, c6.border, c6.alignment = font, _BORDER, Alignment(horizontal="center")
            if fill:
                c6.fill = fill
            _set_cell_money(
                ws.cell(row=row_idx, column=7),
                b.ending_amount,
                bold=b.is_total or b.is_subtotal,
                fill=fill,
            )
            _set_cell_money(
                ws.cell(row=row_idx, column=8),
                b.beginning_amount,
                bold=b.is_total or b.is_subtotal,
                fill=fill,
            )
        else:
            for col in (5, 6, 7, 8):
                c = ws.cell(row=row_idx, column=col, value="")
                c.border = _BORDER
        row_idx += 1

    _auto_widths(ws, [26, 7, 16, 16, 26, 7, 16, 16])


def _build_vertical_sheet(
    ws: Any,
    book: Book,
    title: str,
    period_label: str,
    lines: list[Any],
) -> None:
    row_idx = _write_sheet_banner(ws, title, book, period_label, 4)
    _style_header_row(ws, row_idx, ["项目", "行次", "本年累计金额", "本期金额"])
    row_idx += 1
    for ln in lines:
        fill = _TOTAL_FILL if ln.is_total else (_HEADER_FILL if ln.is_subtotal else None)
        font = _TOTAL_FONT if (ln.is_total or ln.is_subtotal) else _BODY_FONT
        c1 = ws.cell(row=row_idx, column=1, value=ln.label)
        c1.font, c1.border, c1.alignment = font, _BORDER, Alignment(horizontal="left")
        if fill:
            c1.fill = fill
        c2 = ws.cell(row=row_idx, column=2, value=ln.line_no)
        c2.font, c2.border, c2.alignment = font, _BORDER, Alignment(horizontal="center")
        if fill:
            c2.fill = fill
        _set_cell_money(
            ws.cell(row=row_idx, column=3),
            ln.ytd_amount,
            bold=ln.is_total or ln.is_subtotal,
            fill=fill,
        )
        _set_cell_money(
            ws.cell(row=row_idx, column=4),
            ln.current_amount,
            bold=ln.is_total or ln.is_subtotal,
            fill=fill,
        )
        row_idx += 1
    _auto_widths(ws, [42, 8, 18, 18])


def _build_recon_sheet(ws: Any, book: Book, recon: ReportReconciliationResponse) -> None:
    row_idx = _write_sheet_banner(ws, "财务报表表内/表间勾稽校验", book, recon.period, 6)
    _style_header_row(
        ws, row_idx, ["校验项目", "左端项", "左端金额", "右端项", "右端金额", "差额/结论"]
    )
    row_idx += 1
    for ck in recon.checks:
        c1 = ws.cell(row=row_idx, column=1, value=ck.label)
        c1.font, c1.border = _BODY_FONT, _BORDER
        c2 = ws.cell(row=row_idx, column=2, value=ck.lhs_label)
        c2.font, c2.border = _BODY_FONT, _BORDER
        _set_cell_money(ws.cell(row=row_idx, column=3), ck.lhs_amount)
        c4 = ws.cell(row=row_idx, column=4, value=ck.rhs_label)
        c4.font, c4.border = _BODY_FONT, _BORDER
        _set_cell_money(ws.cell(row=row_idx, column=5), ck.rhs_amount)
        c6 = ws.cell(
            row=row_idx,
            column=6,
            value=f"{'通过' if ck.passed else '不平'}（差额 {ck.diff}）",
        )
        c6.font, c6.border = _TOTAL_FONT if ck.passed else _BODY_FONT, _BORDER
        c6.alignment = Alignment(horizontal="center")
        if ck.passed:
            c6.fill = _TOTAL_FILL
        row_idx += 1
    _auto_widths(ws, [28, 28, 16, 26, 16, 22])


def export_reports_xlsx(
    book: Book,
    *,
    bs: BalanceSheetResponse | None = None,
    inc: IncomeStatementResponse | None = None,
    cf: CashFlowStatementResponse | None = None,
    recon: ReportReconciliationResponse | None = None,
    report_type: str = "ALL",
) -> bytes:
    """导出电子税局同口径三大财务报表 Excel（纯 Decimal 写入，绝不转 float）。"""
    wb = Workbook()
    first = True

    def _sheet(name: str) -> Any:
        nonlocal first
        if first:
            ws = wb.active
            ws.title = name
            first = False
            return ws
        return wb.create_sheet(title=name)

    if report_type in ("ALL", "BALANCE_SHEET") and bs is not None:
        _build_bs_sheet(_sheet("资产负债表"), book, bs)
    if report_type in ("ALL", "INCOME_STATEMENT") and inc is not None:
        _build_vertical_sheet(
            _sheet("利润表"), book, inc.report_name, inc.current_period_label, inc.lines
        )
    if report_type in ("ALL", "CASH_FLOW") and cf is not None:
        _build_vertical_sheet(
            _sheet("现金流量表"), book, cf.report_name, cf.current_period_label, cf.lines
        )
    if report_type == "ALL" and recon is not None:
        _build_recon_sheet(_sheet("勾稽校验"), book, recon)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_ledger_xlsx(book: Book, ledger_type: str, data: Any) -> bytes:
    """导出六大账簿 Excel 工作簿。"""
    wb = Workbook()
    ws = wb.active

    if ledger_type == "trial-balance":
        tb: TrialBalanceLedgerResponse = data
        ws.title = "科目余额表"
        r = _write_sheet_banner(ws, "科目余额表", book, f"{tb.period_from}~{tb.period_to}", 10)
        _style_header_row(
            ws,
            r,
            [
                "科目编码",
                "科目名称",
                "期初借方",
                "期初贷方",
                "本期借方",
                "本期贷方",
                "期末借方",
                "期末贷方",
                "本年累计借方",
                "本年累计贷方",
            ],
        )
        r += 1
        for row in tb.rows:
            indent = "  " * max(0, row.level - 1)
            bold = not row.is_leaf
            c1 = ws.cell(row=r, column=1, value=row.code)
            c2 = ws.cell(row=r, column=2, value=f"{indent}{row.name}")
            c1.font = c2.font = _TOTAL_FONT if bold else _BODY_FONT
            c1.border = c2.border = _BORDER
            for idx, val in enumerate(
                [
                    row.opening_debit,
                    row.opening_credit,
                    row.period_debit,
                    row.period_credit,
                    row.ending_debit,
                    row.ending_credit,
                    row.ytd_debit,
                    row.ytd_credit,
                ],
                start=3,
            ):
                _set_cell_money(ws.cell(row=r, column=idx), val, bold=bold)
            r += 1
        ws.cell(row=r, column=1, value="合计").font = _TOTAL_FONT
        ws.cell(row=r, column=1).border = _BORDER
        ws.cell(row=r, column=1).fill = _TOTAL_FILL
        ws.cell(row=r, column=2, value="末级科目汇总").font = _TOTAL_FONT
        ws.cell(row=r, column=2).border = _BORDER
        ws.cell(row=r, column=2).fill = _TOTAL_FILL
        for idx, val in enumerate(
            [
                tb.total_opening_debit,
                tb.total_opening_credit,
                tb.total_period_debit,
                tb.total_period_credit,
                tb.total_ending_debit,
                tb.total_ending_credit,
                tb.total_ytd_debit,
                tb.total_ytd_credit,
            ],
            start=3,
        ):
            _set_cell_money(ws.cell(row=r, column=idx), val, bold=True, fill=_TOTAL_FILL)
        _auto_widths(ws, [14, 28, 14, 14, 14, 14, 14, 14, 15, 15])

    elif ledger_type == "chronological":
        ch: ChronologicalLedgerResponse = data
        ws.title = "序时账"
        r = _write_sheet_banner(ws, "序时账", book, f"{ch.period_from}~{ch.period_to}", 8)
        _style_header_row(
            ws,
            r,
            ["日期", "期间", "凭证号", "科目编码", "科目名称", "摘要", "借方金额", "贷方金额"],
        )
        r += 1
        for item in ch.items:
            vals = [
                item.voucher_date.isoformat(),
                item.period,
                item.voucher_no_display,
                item.account_code,
                item.account_name,
                item.summary,
            ]
            for idx, v in enumerate(vals, start=1):
                c = ws.cell(row=r, column=idx, value=v)
                c.font, c.border = _BODY_FONT, _BORDER
            _set_cell_money(ws.cell(row=r, column=7), item.debit_amount)
            _set_cell_money(ws.cell(row=r, column=8), item.credit_amount)
            r += 1
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
        tot_cell = ws.cell(row=r, column=1, value=f"合计（共 {ch.total} 条分录）")
        tot_cell.font, tot_cell.fill = _TOTAL_FONT, _TOTAL_FILL
        tot_cell.alignment = Alignment(horizontal="left", vertical="center")
        for col_idx in range(1, 7):
            ws.cell(row=r, column=col_idx).border = _BORDER
            ws.cell(row=r, column=col_idx).fill = _TOTAL_FILL
        _set_cell_money(ws.cell(row=r, column=7), ch.sum_debit, bold=True, fill=_TOTAL_FILL)
        _set_cell_money(ws.cell(row=r, column=8), ch.sum_credit, bold=True, fill=_TOTAL_FILL)
        _auto_widths(ws, [12, 10, 12, 12, 22, 34, 14, 14])

    elif ledger_type == "general":
        gl: GeneralLedgerResponse = data
        ws.title = "总账"
        r = _write_sheet_banner(ws, "总分类账（总账）", book, f"{gl.period_from}~{gl.period_to}", 7)
        _style_header_row(
            ws, r, ["科目编码", "科目名称", "期间/摘要", "借方金额", "贷方金额", "方向", "余额"]
        )
        r += 1
        for blk in gl.accounts:
            for row in blk.rows:
                bold = row.row_type != "OPENING"
                for idx, v in enumerate([blk.code, blk.name, row.label], start=1):
                    c = ws.cell(row=r, column=idx, value=v)
                    c.font, c.border = _TOTAL_FONT if bold else _BODY_FONT, _BORDER
                _set_cell_money(ws.cell(row=r, column=4), row.debit_amount, bold=bold)
                _set_cell_money(ws.cell(row=r, column=5), row.credit_amount, bold=bold)
                cd = ws.cell(row=r, column=6, value=row.direction)
                cd.font, cd.border = _BODY_FONT, _BORDER
                cd.alignment = Alignment(horizontal="center")
                _set_cell_money(ws.cell(row=r, column=7), row.balance, bold=bold)
                r += 1
        _auto_widths(ws, [12, 20, 22, 15, 15, 6, 15])

    elif ledger_type == "subsidiary":
        sub: SubsidiaryLedgerResponse = data
        ws.title = "明细账"
        title = f"明细账：{sub.account_code} {sub.account_name}"
        r = _write_sheet_banner(ws, title, book, f"{sub.period_from}~{sub.period_to}", 7)
        _style_header_row(
            ws, r, ["日期", "凭证号", "摘要", "借方金额", "贷方金额", "方向", "余额"]
        )
        r += 1
        for row in sub.rows:
            bold = row.row_type in ("PERIOD_SUBTOTAL", "YTD_SUBTOTAL")
            fill = _HEADER_FILL if bold else None
            c1 = ws.cell(
                row=r, column=1, value=row.voucher_date.isoformat() if row.voucher_date else ""
            )
            c2 = ws.cell(row=r, column=2, value=row.voucher_no_display or "")
            c3 = ws.cell(row=r, column=3, value=row.summary)
            for c in (c1, c2, c3):
                c.font, c.border = _TOTAL_FONT if bold else _BODY_FONT, _BORDER
                if fill:
                    c.fill = fill
            _set_cell_money(ws.cell(row=r, column=4), row.debit_amount, bold=bold, fill=fill)
            _set_cell_money(ws.cell(row=r, column=5), row.credit_amount, bold=bold, fill=fill)
            cd = ws.cell(row=r, column=6, value=row.direction)
            cd.font, cd.border, cd.alignment = _BODY_FONT, _BORDER, Alignment(horizontal="center")
            if fill:
                cd.fill = fill
            _set_cell_money(ws.cell(row=r, column=7), row.balance, bold=bold, fill=fill)
            r += 1
        _auto_widths(ws, [12, 12, 34, 14, 14, 6, 14])

    elif ledger_type == "multi-column":
        mc: MultiColumnLedgerResponse = data
        ws.title = "多栏账"
        col_count = 7 + len(mc.columns)
        r = _write_sheet_banner(
            ws,
            f"多栏账：{mc.account_code} {mc.account_name}",
            book,
            f"{mc.period_from}~{mc.period_to}",
            col_count,
        )
        headers = ["日期", "凭证号", "摘要", "借方", "贷方", "方向", "余额"] + [
            f"{c.name}" for c in mc.columns
        ]
        _style_header_row(ws, r, headers)
        r += 1
        for row in mc.rows:
            bold = row.row_type in ("PERIOD_SUBTOTAL", "YTD_SUBTOTAL")
            c1 = ws.cell(
                row=r, column=1, value=row.voucher_date.isoformat() if row.voucher_date else ""
            )
            c2 = ws.cell(row=r, column=2, value=row.voucher_no_display or "")
            c3 = ws.cell(row=r, column=3, value=row.summary)
            for c in (c1, c2, c3):
                c.font, c.border = _TOTAL_FONT if bold else _BODY_FONT, _BORDER
            _set_cell_money(ws.cell(row=r, column=4), row.debit_amount, bold=bold)
            _set_cell_money(ws.cell(row=r, column=5), row.credit_amount, bold=bold)
            cd = ws.cell(row=r, column=6, value=row.direction)
            cd.font, cd.border, cd.alignment = _BODY_FONT, _BORDER, Alignment(horizontal="center")
            _set_cell_money(ws.cell(row=r, column=7), row.balance, bold=bold)
            for idx, col in enumerate(mc.columns, start=8):
                val = row.column_amounts.get(col.code, "0.00")
                _set_cell_money(ws.cell(row=r, column=idx), val, bold=bold)
            r += 1
        _auto_widths(ws, [12, 12, 26, 13, 13, 6, 13] + [14] * len(mc.columns))

    else:
        ab: AuxBalanceLedgerResponse = data
        ws.title = "辅助核算余额表"
        r = _write_sheet_banner(
            ws, f"辅助核算余额表（{ab.aux_type}）", book, f"{ab.period_from}~{ab.period_to}", 10
        )
        _style_header_row(
            ws,
            r,
            [
                "辅助编码",
                "辅助名称",
                "科目编码",
                "科目名称",
                "期初借方",
                "期初贷方",
                "本期借方",
                "本期贷方",
                "期末借方",
                "期末贷方",
            ],
        )
        r += 1
        for row in ab.rows:
            for idx, v in enumerate(
                [row.aux_code, row.aux_name, row.account_code, row.account_name], start=1
            ):
                c = ws.cell(row=r, column=idx, value=v)
                c.font, c.border = _BODY_FONT, _BORDER
            for idx, v in enumerate(
                [
                    row.opening_debit,
                    row.opening_credit,
                    row.period_debit,
                    row.period_credit,
                    row.ending_debit,
                    row.ending_credit,
                ],
                start=5,
            ):
                _set_cell_money(ws.cell(row=r, column=idx), v)
            r += 1
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        tot_cell = ws.cell(row=r, column=1, value=f"合计（共 {len(ab.rows)} 项）")
        tot_cell.font, tot_cell.fill = _TOTAL_FONT, _TOTAL_FILL
        tot_cell.alignment = Alignment(horizontal="left", vertical="center")
        for col_idx in range(1, 5):
            ws.cell(row=r, column=col_idx).border = _BORDER
            ws.cell(row=r, column=col_idx).fill = _TOTAL_FILL
        for idx, val in enumerate(
            [
                ab.total_opening_debit,
                ab.total_opening_credit,
                ab.total_period_debit,
                ab.total_period_credit,
                ab.total_ending_debit,
                ab.total_ending_credit,
            ],
            start=5,
        ):
            _set_cell_money(ws.cell(row=r, column=idx), val, bold=True, fill=_TOTAL_FILL)
        _auto_widths(ws, [12, 24, 12, 22, 13, 13, 13, 13, 13, 13])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_reports_html(
    book: Book,
    *,
    bs: BalanceSheetResponse | None = None,
    inc: IncomeStatementResponse | None = None,
    cf: CashFlowStatementResponse | None = None,
    recon: ReportReconciliationResponse | None = None,
    report_type: str = "ALL",
) -> str:
    """渲染标准 A4 财务报表套打 HTML（供浏览器预览与无头 Chromium 转 PDF）。"""
    sections: list[str] = []

    if report_type in ("ALL", "BALANCE_SHEET") and bs is not None:
        max_len = max(len(bs.assets_lines), len(bs.liabilities_equity_lines))
        trows: list[str] = []
        for i in range(max_len):
            a = bs.assets_lines[i] if i < len(bs.assets_lines) else None
            b = bs.liabilities_equity_lines[i] if i < len(bs.liabilities_equity_lines) else None
            a_cls = "tot" if (a and a.is_total) else ("sub" if (a and a.is_subtotal) else "")
            b_cls = "tot" if (b and b.is_total) else ("sub" if (b and b.is_subtotal) else "")
            trows.append(
                f"""<tr>
                  <td class="{a_cls}">{_esc(a.label) if a else ""}</td>
                  <td class="c {a_cls}">{a.line_no if a else ""}</td>
                  <td class="num {a_cls}">{_fmt_display(a.ending_amount) if a else ""}</td>
                  <td class="num {a_cls}">{_fmt_display(a.beginning_amount) if a else ""}</td>
                  <td class="{b_cls}">{_esc(b.label) if b else ""}</td>
                  <td class="c {b_cls}">{b.line_no if b else ""}</td>
                  <td class="num {b_cls}">{_fmt_display(b.ending_amount) if b else ""}</td>
                  <td class="num {b_cls}">{_fmt_display(b.beginning_amount) if b else ""}</td>
                </tr>"""
            )
        sections.append(
            f"""<section class="sheet">
              <h2>{_esc(bs.report_name)}</h2>
              <div class="meta">
                <span>编制单位：<strong>{_esc(book.name)}</strong></span>
                <span>信用代码：{_esc(book.credit_code)}</span>
                <span>所属期间：{_esc(bs.period)}</span>
                <span>单位：元</span>
              </div>
              <table>
                <thead><tr>
                  <th>资产</th><th>行次</th><th>期末余额</th><th>年初余额</th>
                  <th>负债和所有者权益</th><th>行次</th><th>期末余额</th><th>年初余额</th>
                </tr></thead>
                <tbody>{"".join(trows)}</tbody>
              </table>
              <div class="sig">
                <span>单位负责人：___________</span>
                <span>财务负责人：___________</span>
                <span>制表人：___________</span>
              </div>
            </section>"""
        )

    def _add_vertical(title: str, period_label: str, lines: list[Any]) -> None:
        vrows = []
        for ln in lines:
            cls = "tot" if ln.is_total else ("sub" if ln.is_subtotal else "")
            vrows.append(
                f"""<tr>
                  <td class="{cls}">{_esc(ln.label)}</td>
                  <td class="c {cls}">{ln.line_no}</td>
                  <td class="num {cls}">{_fmt_display(ln.ytd_amount)}</td>
                  <td class="num {cls}">{_fmt_display(ln.current_amount)}</td>
                </tr>"""
            )
        sections.append(
            f"""<section class="sheet">
              <h2>{_esc(title)}</h2>
              <div class="meta">
                <span>编制单位：<strong>{_esc(book.name)}</strong></span>
                <span>信用代码：{_esc(book.credit_code)}</span>
                <span>{_esc(period_label)}</span>
                <span>单位：元</span>
              </div>
              <table>
                <thead><tr>
                  <th>项目</th><th>行次</th><th>本年累计金额</th><th>本期金额</th>
                </tr></thead>
                <tbody>{"".join(vrows)}</tbody>
              </table>
              <div class="sig">
                <span>单位负责人：___________</span>
                <span>财务负责人：___________</span>
                <span>制表人：___________</span>
              </div>
            </section>"""
        )

    if report_type in ("ALL", "INCOME_STATEMENT") and inc is not None:
        _add_vertical(inc.report_name, inc.current_period_label, inc.lines)
    if report_type in ("ALL", "CASH_FLOW") and cf is not None:
        _add_vertical(cf.report_name, cf.current_period_label, cf.lines)
    if recon is not None and report_type == "ALL":
        badge = "全部通过（0.00 误差）" if recon.all_passed else "存在勾稽差异"
        ck_rows = "".join(
            f"""<tr>
              <td>{_esc(c.label)}</td>
              <td>{_esc(c.lhs_label)}</td>
              <td class="num">{_fmt_display(c.lhs_amount)}</td>
              <td>{_esc(c.rhs_label)}</td>
              <td class="num">{_fmt_display(c.rhs_amount)}</td>
              <td class="c {'tot' if c.passed else ''}">
                {'通过' if c.passed else '不平'} ({_esc(c.diff)})
              </td>
            </tr>"""
            for c in recon.checks
        )
        sections.append(
            f"""<section class="sheet">
              <h2>报表勾稽校验报告（{_esc(badge)}）</h2>
              <div class="meta">
                <span>编制单位：<strong>{_esc(book.name)}</strong></span>
                <span>期间：{_esc(recon.period)}</span>
              </div>
              <table>
                <thead><tr>
                  <th>校验项</th><th>左端项</th><th>左端金额</th>
                  <th>右端项</th><th>右端金额</th><th>结果</th>
                </tr></thead>
                <tbody>{ck_rows}</tbody>
              </table>
            </section>"""
        )

    orientation = "landscape" if report_type in ("ALL", "BALANCE_SHEET") else "portrait"
    body = "".join(sections)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>财务报表 - {_esc(book.name)}</title>
<style>
  @page {{ size: A4 {orientation}; margin: 10mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif;
    font-size: 10.5px;
    color: #0f172a;
    background: #fff;
  }}
  .sheet {{ page-break-after: always; padding: 6px 4px; }}
  .sheet:last-child {{ page-break-after: auto; }}
  h2 {{ text-align: center; margin: 0 0 8px; font-size: 16px; letter-spacing: 2px; }}
  .meta {{
    display: flex;
    justify-content: space-between;
    font-size: 10px;
    color: #475569;
    margin-bottom: 6px;
  }}
  table {{ width: 100%; border-collapse: collapse; border: 1.5px solid #0f172a; }}
  th, td {{ border: 1px solid #475569; padding: 3.5px 6px; }}
  th {{ background: #f1f5f9; font-weight: 600; text-align: center; }}
  .c {{ text-align: center; }}
  .num {{
    text-align: right;
    font-variant-numeric: tabular-nums lining-nums;
    font-family: "Consolas", "Courier New", monospace;
  }}
  .sub {{ background: #f8fafc; font-weight: 600; }}
  .tot {{ background: #ecfdf5; font-weight: 700; }}
  .sig {{
    display: flex;
    justify-content: space-between;
    margin-top: 12px;
    font-size: 10px;
  }}
</style>
</head>
<body>{body}</body>
</html>"""
