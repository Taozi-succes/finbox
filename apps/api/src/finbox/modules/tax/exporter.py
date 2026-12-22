"""电子税务局同口径 Excel 申报底稿与逐栏填报核对指引导出器。"""

import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from finbox.core.money import ZERO_MONEY, to_money
from finbox.models.book import Book
from finbox.models.tax import CitAdjustment, StampDutyEntry, TaxFiling


def _style_headers(ws, headers: tuple[str, ...]) -> None:
    fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
    align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28
    for idx, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=idx, value=title)
        cell.fill = fill
        cell.font = font
        cell.alignment = align
        ws.column_dimensions[get_column_letter(idx)].width = max(
            14, min(36, len(title) * 2 + 6)
        )
    ws.freeze_panes = "A2"


def _write_guidance_sheet(ws, *, book: Book, title: str, rows: list[tuple[str, str]]) -> None:
    _style_headers(ws, ("核对项", "内容与填报指引"))
    text_font = Font(name="Microsoft YaHei", size=10)
    left_align = Alignment(horizontal="left", vertical="center", wrap_text=True)
    all_rows = [
        ("申报主体", book.name),
        ("统一社会信用代码", book.credit_code),
        (
            "会计准则",
            "《企业会计准则》"
            if book.accounting_standard == "ENTERPRISE"
            else "《小企业会计准则》",
        ),
        ("纳税人身份", "一般纳税人" if book.taxpayer_type == "GENERAL" else "小规模纳税人"),
        ("报表名称", title),
        *rows,
    ]
    for r_idx, (k, v) in enumerate(all_rows, start=2):
        ck = ws.cell(row=r_idx, column=1, value=k)
        cv = ws.cell(row=r_idx, column=2, value=v)
        ck.font = Font(name="Microsoft YaHei", size=10, bold=True)
        cv.font = text_font
        ck.alignment = left_align
        cv.alignment = left_align
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 68


def _to_bytes(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_vat_filing_excel(*, book: Book, filing: TaxFiling) -> bytes:
    wb = Workbook()
    bd = filing.calc_breakdown or {}
    text_font = Font(name="Microsoft YaHei", size=10)
    num_align = Alignment(horizontal="right", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center", wrap_text=True)

    # Sheet 1: 增值税及附加税费申报表
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "增值税及附加税费申报表"
    _style_headers(ws1, ("栏次", "项目名称", "数据列", "申报金额（元）", "取数与口径说明"))
    for r_idx, item in enumerate(bd.get("declaration_rows", []), start=2):
        amt = to_money(item["amount"])
        vals = [item["row_no"], item["item"], item["column_label"], amt, item["hint"]]
        for c_idx, val in enumerate(vals, start=1):
            cell = ws1.cell(row=r_idx, column=c_idx, value=val)
            cell.font = text_font
            if isinstance(val, Decimal):
                cell.number_format = "0.00"
                cell.alignment = num_align
            else:
                cell.alignment = left_align

    # Sheet 2: 附加税费与六税两费减免表
    ws2 = wb.create_sheet(title="附加税费与六税两费减免表")
    _style_headers(
        ws2,
        ("税种", "计税依据", "法定税率", "减免前税额", "六税两费减免额", "实缴税额", "备注"),
    )
    surtaxes = bd.get("surtaxes", {})
    city_data = surtaxes.get("city_maintenance", {})
    edu_data = surtaxes.get("education_surcharge", {})
    local_edu_data = surtaxes.get("local_education_surcharge", {})

    def _edu_note(item: dict) -> str:
        if item.get("exempt"):
            return "免征额内全免"
        if to_money(item.get("reduction", "0.00")) > ZERO_MONEY:
            return "超免征额·六税两费减半"
        return "按法定税率全额征收"

    city_note = (
        "按地区档次·六税两费减半"
        if to_money(city_data.get("reduction", "0.00")) > ZERO_MONEY
        else "按地区档次法定税率征收"
    )
    s_rows = [
        ("城市维护建设税", city_data, city_note),
        ("教育费附加", edu_data, _edu_note(edu_data)),
        ("地方教育附加", local_edu_data, _edu_note(local_edu_data)),
    ]
    for r_idx, (label, data, note) in enumerate(s_rows, start=2):
        vals = [
            label,
            to_money(data.get("base", "0.00")),
            data.get("rate", "0.000000"),
            to_money(data.get("gross", "0.00")),
            to_money(data.get("reduction", "0.00")),
            to_money(data.get("payable", "0.00")),
            note,
        ]
        for c_idx, val in enumerate(vals, start=1):
            cell = ws2.cell(row=r_idx, column=c_idx, value=val)
            cell.font = text_font
            if isinstance(val, Decimal):
                cell.number_format = "0.00"
                cell.alignment = num_align
            else:
                cell.alignment = left_align

    # Sheet 3: 电子税局逐栏填报核对指引
    ws3 = wb.create_sheet(title="电子税局逐栏填报核对指引")
    _write_guidance_sheet(
        ws3,
        book=book,
        title=f"增值税及附加税费申报表（{filing.period_key}）",
        rows=[
            (
                "申报所属期",
                f"{filing.period_start} 至 {filing.period_end}（{filing.filing_frequency}）",
            ),
            ("法定申报截止日", filing.due_date.isoformat()),
            ("本期应补（退）增值税", f"{to_money(filing.tax_payable):.2f} 元"),
            ("本期应纳附加税费", f"{to_money(filing.surtax_payable):.2f} 元"),
            ("本期政策减免合计", f"{to_money(filing.tax_reduction):.2f} 元"),
            ("期末留抵税额", f"{to_money(filing.credit_carryforward):.2f} 元"),
            ("合计应缴税费", f"{to_money(filing.total_tax_due):.2f} 元"),
            (
                "电子税局操作提示",
                "登录电子税务局 -> 我要办税 -> 税费申报及缴纳 -> 增值税及附加税费申报，"
                "按 Sheet1/Sheet2 核对提交。",
            ),
        ],
    )
    return _to_bytes(wb)


def build_cit_filing_excel(
    *, book: Book, filing: TaxFiling, adjustments: list[CitAdjustment]
) -> bytes:
    wb = Workbook()
    bd = filing.calc_breakdown or {}
    text_font = Font(name="Microsoft YaHei", size=10)
    num_align = Alignment(horizontal="right", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center", wrap_text=True)

    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "企业所得税月季预缴申报表A类"
    _style_headers(ws1, ("行次", "项目名称", "数据列", "申报金额（元）", "取数与政策口径"))
    for r_idx, item in enumerate(bd.get("declaration_rows", []), start=2):
        vals = [
            item["row_no"],
            item["item"],
            item["column_label"],
            to_money(item["amount"]),
            item["hint"],
        ]
        for c_idx, val in enumerate(vals, start=1):
            cell = ws1.cell(row=r_idx, column=c_idx, value=val)
            cell.font = text_font
            if isinstance(val, Decimal):
                cell.number_format = "0.00"
                cell.alignment = num_align
            else:
                cell.alignment = left_align

    ws2 = wb.create_sheet(title="纳税调整明细台账")
    _style_headers(
        ws2,
        (
            "期间",
            "类别",
            "项目编码",
            "项目名称",
            "账面金额",
            "税法允许额",
            "调整额",
            "政策依据",
            "备注",
        ),
    )
    cat_labels = {
        "ADD_BACK": "纳税调增",
        "DEDUCTION": "纳税调减",
        "LOSS_CARRYFORWARD": "弥补亏损",
    }
    for r_idx, adj in enumerate(adjustments, start=2):
        vals = [
            adj.period_key,
            cat_labels.get(adj.category, adj.category),
            adj.item_code,
            adj.item_name,
            to_money(adj.book_amount),
            to_money(adj.tax_allowed_amount),
            to_money(adj.adjustment_amount),
            adj.legal_basis,
            adj.remark,
        ]
        for c_idx, val in enumerate(vals, start=1):
            cell = ws2.cell(row=r_idx, column=c_idx, value=val)
            cell.font = text_font
            if isinstance(val, Decimal):
                cell.number_format = "0.00"
                cell.alignment = num_align
            else:
                cell.alignment = left_align

    ws3 = wb.create_sheet(title="电子税局逐栏填报核对指引")
    disqual = bd.get("disqualify_reasons", [])
    _write_guidance_sheet(
        ws3,
        book=book,
        title=f"企业所得税月（季）度预缴纳税申报表（A类）（{filing.period_key}）",
        rows=[
            ("申报所属期", f"{filing.period_start} 至 {filing.period_end}"),
            ("适用税率模式", str(bd.get("applied_mode", ""))),
            ("小微优惠资格", "符合" if bd.get("small_low_profit_eligible") else "不符合"),
            ("不符合原因", "；".join(disqual) if disqual else "无"),
            (
                "从业人数 / 资产总额",
                f"{bd.get('employee_count', 0)} 人 / {bd.get('total_assets', '0.00')} 元",
            ),
            ("本年累计应纳所得税额", f"{to_money(filing.tax_payable):.2f} 元"),
            ("本期减免所得税额", f"{to_money(filing.tax_reduction):.2f} 元"),
            ("本期应补（退）所得税额", f"{to_money(filing.total_tax_due):.2f} 元"),
        ],
    )
    return _to_bytes(wb)


def build_stamp_duty_excel(
    *, book: Book, period_label: str, entries: list[StampDutyEntry]
) -> bytes:
    wb = Workbook()
    text_font = Font(name="Microsoft YaHei", size=10)
    num_align = Alignment(horizontal="right", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center", wrap_text=True)

    kind_labels = {
        "STAMP_DUTY": "印花税",
        "PROPERTY_TAX": "房产税",
        "LAND_USE_TAX": "城镇土地使用税",
        "VEHICLE_VESSEL_TAX": "车船税",
    }

    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "财产和行为税税源明细表"
    _style_headers(
        ws1,
        (
            "税种",
            "税目",
            "合同编号",
            "对方单位",
            "签订日期",
            "所属期",
            "计税金额",
            "税率",
            "减免前税额",
            "减免比例",
            "减免金额",
            "应纳税额",
            "备注",
        ),
    )
    for r_idx, e in enumerate(entries, start=2):
        vals = [
            kind_labels.get(e.tax_kind, e.tax_kind),
            e.tax_item_name,
            e.contract_no,
            e.counterparty_name,
            e.sign_date.isoformat(),
            e.period,
            to_money(e.taxable_amount),
            f"{e.tax_rate:.6f}",
            to_money(e.gross_tax),
            f"{e.reduction_rate:.6f}",
            to_money(e.reduction_amount),
            to_money(e.net_tax),
            e.remark,
        ]
        for c_idx, val in enumerate(vals, start=1):
            cell = ws1.cell(row=r_idx, column=c_idx, value=val)
            cell.font = text_font
            if isinstance(val, Decimal):
                cell.number_format = "0.00"
                cell.alignment = num_align
            else:
                cell.alignment = left_align

    ws2 = wb.create_sheet(title="电子税局填报核对指引")
    total_net = sum((to_money(e.net_tax) for e in entries), Decimal("0.00"))
    _write_guidance_sheet(
        ws2,
        book=book,
        title=f"财产和行为税税源采集表（{period_label}）",
        rows=[
            ("明细记录数", str(len(entries))),
            ("应纳税额合计", f"{total_net:.2f} 元"),
            (
                "电子税局操作提示",
                "登录电子税务局 -> 财产和行为税税源信息报告 -> "
                "采集对应税目并确认六税两费减免后合并申报。",
            ),
        ],
    )
    return _to_bytes(wb)
