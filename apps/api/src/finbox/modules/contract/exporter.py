"""客户 / 供应商合同对账单 Excel 导出器（3 个 Sheet）。"""

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from finbox.models.book import Book
from finbox.modules.contract.schemas import ContractDetailResponse

_CHANNEL_LABELS = {
    "CORPORATE_BANK": "对公银行",
    "PERSONAL_WECHAT": "个人微信",
    "PERSONAL_ALIPAY": "个人支付宝",
    "CASH": "现金",
    "OTHER": "其他",
}


def _style_header(ws, headers: tuple[str, ...]) -> None:
    fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
    align = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26
    for idx, title in enumerate(headers, start=1):
        c = ws.cell(row=1, column=idx, value=title)
        c.fill = fill
        c.font = font
        c.alignment = align
        ws.column_dimensions[get_column_letter(idx)].width = max(14, min(34, len(title) * 2 + 8))
    ws.freeze_panes = "A2"


def build_contract_statement_excel(*, book: Book, detail: ContractDetailResponse) -> bytes:
    wb = Workbook()

    # Sheet 1: 合同对账单总览
    ws1 = wb.active
    ws1.title = "合同对账单总览"
    _style_header(ws1, ("项目", "数值 / 内容"))
    is_sales = detail.direction == "SALES"
    overview_rows = [
        ("本方企业", book.name),
        ("统一社会信用代码", book.credit_code),
        ("合同编号", detail.contract_no),
        ("合同名称", detail.title),
        ("合同类型", "销售合同" if is_sales else "采购合同"),
        ("对方单位", detail.counterparty_name),
        ("对方税号", detail.counterparty_tax_no or "-"),
        ("签约日期", detail.sign_date.isoformat()),
        ("合同总额（含税）", detail.total_amount),
        ("不含税金额", detail.amount_excl_tax),
        ("税额", detail.tax_amount),
        ("累计已开票" if is_sales else "累计已收票", detail.invoiced_amount),
        ("待开票余额" if is_sales else "待收票余额", detail.uninvoiced_amount),
        ("累计已收款" if is_sales else "累计已付款", detail.paid_amount),
        ("未收款余额" if is_sales else "未付款余额", detail.unpaid_amount),
        ("已开票未收（应收）" if is_sales else "已收票未付（应付）", detail.ar_ap_balance),
        ("逾期未结金额", detail.overdue_amount),
    ]
    for r_idx, (k, v) in enumerate(overview_rows, start=2):
        ck = ws1.cell(row=r_idx, column=1, value=k)
        ck.font = Font(name="Microsoft YaHei", size=10, bold=True)
        cv = ws1.cell(row=r_idx, column=2, value=v)
        cv.font = Font(name="Microsoft YaHei", size=10)

    if detail.milestones:
        start_r = len(overview_rows) + 4
        ws1.cell(row=start_r - 1, column=1, value="分期收付款计划").font = Font(
            name="Microsoft YaHei", size=10, bold=True
        )
        m_headers = (
            "期次",
            "节点名称",
            "比例(%)",
            "计划金额",
            "已结金额",
            "未结金额",
            "到期日",
            "状态",
        )
        for c_idx, title in enumerate(m_headers, start=1):
            c = ws1.cell(row=start_r, column=c_idx, value=title)
            c.font = Font(name="Microsoft YaHei", size=10, bold=True)
        for offset, m in enumerate(detail.milestones, start=1):
            rr = start_r + offset
            ws1.cell(row=rr, column=1, value=m.stage_no)
            ws1.cell(row=rr, column=2, value=m.name)
            ws1.cell(row=rr, column=3, value=m.ratio_pct or "-")
            ws1.cell(row=rr, column=4, value=m.planned_amount)
            ws1.cell(row=rr, column=5, value=m.paid_amount)
            ws1.cell(row=rr, column=6, value=m.remaining_amount)
            ws1.cell(row=rr, column=7, value=m.due_date.isoformat() if m.due_date else "-")
            ws1.cell(row=rr, column=8, value=m.status)

    # Sheet 2: 关联发票明细
    ws2 = wb.create_sheet("关联发票明细")
    _style_header(
        ws2, ("发票号码", "开票日期", "对方单位", "红字", "发票金额", "本合同分配额", "备注")
    )
    for r_idx, inv in enumerate(detail.invoice_links, start=2):
        ws2.cell(row=r_idx, column=1, value=inv.invoice_no)
        ws2.cell(row=r_idx, column=2, value=inv.issue_date.isoformat())
        ws2.cell(row=r_idx, column=3, value=inv.counterparty_name)
        ws2.cell(row=r_idx, column=4, value="是" if inv.is_red_letter else "否")
        ws2.cell(row=r_idx, column=5, value=inv.invoice_total_amount)
        ws2.cell(row=r_idx, column=6, value=inv.allocated_amount)
        ws2.cell(row=r_idx, column=7, value=inv.note)

    # Sheet 3: 收付款核销明细
    ws3 = wb.create_sheet("收付款核销明细")
    _style_header(ws3, ("日期", "渠道", "对应节点", "核销金额", "网银摘要", "备注"))
    for r_idx, pay in enumerate(detail.payment_links, start=2):
        ws3.cell(row=r_idx, column=1, value=pay.payment_date.isoformat())
        ws3.cell(row=r_idx, column=2, value=_CHANNEL_LABELS.get(pay.channel, pay.channel))
        ws3.cell(row=r_idx, column=3, value=pay.milestone_name or "-")
        ws3.cell(row=r_idx, column=4, value=pay.amount)
        ws3.cell(row=r_idx, column=5, value=pay.bank_summary or "-")
        ws3.cell(row=r_idx, column=6, value=pay.note)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
