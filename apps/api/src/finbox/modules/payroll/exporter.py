"""自然人电子税务局（扣缴端）标准 Excel 导入文件导出器。"""

import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from finbox.core.money import ZERO_MONEY, to_money
from finbox.models.book import Book
from finbox.models.payroll import Employee, PayrollItem, PayrollRun

# 严格对齐自然人电子税务局（扣缴端）正常工资薪金所得 23 列标准表头
BUREAU_HEADERS: tuple[str, ...] = (
    "工号",
    "姓名",
    "证照类型",
    "证照号码",
    "本期收入",
    "本期免税收入",
    "基本养老保险费",
    "基本医疗保险费",
    "失业保险费",
    "住房公积金",
    "累计子女教育",
    "累计继续教育",
    "累计住房贷款利息",
    "累计住房租金",
    "累计赡养老人",
    "累计3岁以下婴幼儿照护",
    "企业(职业)年金",
    "商业健康保险",
    "税延养老保险",
    "其他",
    "准予扣除的捐赠额",
    "减免税额",
    "备注",
)

AUDIT_HEADERS: tuple[str, ...] = (
    "工号",
    "姓名",
    "应发合计",
    "个人社保",
    "个人公积金",
    "单位社保",
    "单位公积金",
    "本月专项附加扣除",
    "累计月数",
    "累计应纳税所得额",
    "税率档位",
    "税率",
    "速算扣除数",
    "累计应纳税额",
    "前期已扣税额",
    "本期代扣个税",
    "实发工资",
)


def _style_header_row(ws, headers: tuple[str, ...]) -> None:
    fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
    align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28
    for col_idx, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=title)
        cell.fill = fill
        cell.font = font
        cell.alignment = align
        width = 22 if title == "证照号码" else max(12, min(20, len(title) * 2 + 4))
        ws.column_dimensions[get_column_letter(col_idx)].width = width


def build_iit_bureau_excel(
    *,
    book: Book,
    run: PayrollRun,
    rows: list[tuple[PayrollItem, Employee]],
    ytd_ded_by_emp: dict[str, dict[str, Decimal]],
) -> bytes:
    """生成可直接导入自然人电子税务局（扣缴端）的双 Sheet Excel 工作簿。"""
    wb = Workbook()

    # Sheet 1：自然人电子税务局（扣缴端）标准 23 列
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "正常工资薪金所得"
    _style_header_row(ws1, BUREAU_HEADERS)

    text_font = Font(name="Microsoft YaHei", size=10)
    money_align = Alignment(horizontal="right", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center")

    for r_idx, (item, emp) in enumerate(rows, start=2):
        ytd_d = ytd_ded_by_emp.get(str(emp.id), {})
        values: list[object] = [
            emp.emp_code,
            emp.name,
            emp.id_type,
            str(emp.id_number),
            to_money(item.gross_pay),
            ZERO_MONEY,
            to_money(item.emp_pension),
            to_money(item.emp_medical),
            to_money(item.emp_unemployment),
            to_money(item.emp_housing_fund),
            to_money(ytd_d.get("ded_child_edu", ZERO_MONEY)),
            to_money(ytd_d.get("ded_continuing_edu", ZERO_MONEY)),
            to_money(ytd_d.get("ded_housing_loan", ZERO_MONEY)),
            to_money(ytd_d.get("ded_housing_rent", ZERO_MONEY)),
            to_money(ytd_d.get("ded_elderly_care", ZERO_MONEY)),
            to_money(ytd_d.get("ded_infant_care", ZERO_MONEY)),
            ZERO_MONEY,
            ZERO_MONEY,
            ZERO_MONEY,
            to_money(ytd_d.get("ded_other", ZERO_MONEY)),
            ZERO_MONEY,
            ZERO_MONEY,
            item.remark or "",
        ]
        for c_idx, val in enumerate(values, start=1):
            cell = ws1.cell(row=r_idx, column=c_idx, value=val)
            cell.font = text_font
            if c_idx == 4:
                # 身份证/证照号强制文本格式，严禁科学计数法失真
                cell.number_format = "@"
                cell.alignment = left_align
            elif isinstance(val, Decimal):
                cell.number_format = "0.00"
                cell.alignment = money_align
            else:
                cell.alignment = left_align

    ws1.freeze_panes = "A2"

    # Sheet 2：个税算税核对表（含合计与税期标识）
    ws2 = wb.create_sheet(title="个税算税核对表")
    _style_header_row(ws2, AUDIT_HEADERS)

    for r_idx, (item, emp) in enumerate(rows, start=2):
        values = [
            emp.emp_code,
            emp.name,
            to_money(item.gross_pay),
            to_money(item.personal_social_security),
            to_money(item.personal_housing_fund),
            to_money(item.company_social_security),
            to_money(item.company_housing_fund),
            to_money(item.special_additional_deduction),
            item.ytd_months,
            to_money(item.ytd_taxable_income),
            f"第{item.tax_bracket_level}档",
            f"{(item.tax_rate * Decimal('100')).quantize(Decimal('0.01'))}%",
            to_money(item.quick_deduction),
            to_money(item.ytd_tax_payable),
            to_money(item.ytd_tax_already_withheld),
            to_money(item.current_iit),
            to_money(item.net_pay),
        ]
        for c_idx, val in enumerate(values, start=1):
            cell = ws2.cell(row=r_idx, column=c_idx, value=val)
            cell.font = text_font
            if isinstance(val, Decimal):
                cell.number_format = "0.00"
                cell.alignment = money_align
            else:
                cell.alignment = left_align

    tot_row = len(rows) + 2
    tot_font = Font(name="Microsoft YaHei", size=10, bold=True)
    tot_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    ws2.cell(row=tot_row, column=1, value="合计").font = tot_font
    ws2.cell(row=tot_row, column=2, value=f"{book.name} · {run.period}").font = tot_font
    totals: dict[int, Decimal] = {
        3: to_money(run.total_gross_pay),
        4: to_money(run.total_personal_social_security),
        5: to_money(run.total_personal_housing_fund),
        6: to_money(run.total_company_social_security),
        7: to_money(run.total_company_housing_fund),
        8: to_money(run.total_special_additional_deduction),
        16: to_money(run.total_iit),
        17: to_money(run.total_net_pay),
    }
    for c_idx in range(1, len(AUDIT_HEADERS) + 1):
        cell = ws2.cell(row=tot_row, column=c_idx)
        cell.fill = tot_fill
        cell.font = tot_font
        if c_idx in totals:
            cell.value = totals[c_idx]
            cell.number_format = "0.00"
            cell.alignment = money_align
    ws2.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
