"""8 项定量税务风控体检引擎（基于真实总账余额、发票台账与申报测算）。"""

from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.money import ZERO_MONEY, to_money, to_rate
from finbox.models.book import Book
from finbox.models.invoice import Invoice, InvoiceDirection, InvoiceStatus
from finbox.models.ledger import (
    Account,
    PeriodAccountBalance,
    Voucher,
    VoucherLine,
    VoucherSourceType,
    VoucherStatus,
)
from finbox.models.tax import BookTaxProfile, CitAdjustment, TaxFiling, TaxFilingType, TaxRiskLevel
from finbox.modules.report.statement_service import generate_income_statement
from finbox.modules.tax.engines import parse_period_key


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _fmt_pct(ratio: Decimal) -> str:
    return f"{to_money(ratio * Decimal('100')):.2f}%"


def _shift_months(period: str, delta: int) -> str:
    year, month = (int(p) for p in period.split("-"))
    total = year * 12 + (month - 1) + delta
    return f"{total // 12:04d}-{(total % 12) + 1:02d}"


def _count_consecutive_numeric_runs(nos: list[str]) -> int:
    """统计连续编号长度 >= 3 的发票连号组数。"""
    nums = sorted({int(n) for n in nos if n.isdigit()})
    if len(nums) < 3:
        return 0
    runs = 0
    streak = 1
    for idx in range(1, len(nums)):
        if nums[idx] == nums[idx - 1] + 1:
            streak += 1
        else:
            if streak >= 3:
                runs += 1
            streak = 1
    if streak >= 3:
        runs += 1
    return runs


async def _latest_account_net_balance(
    db: AsyncSession,
    *,
    book: Book,
    code: str,
    period: str,
    debit_normal: bool,
) -> Decimal:
    acct = (
        await db.execute(
            select(Account).where(Account.book_id == book.id, Account.code == code)
        )
    ).scalar_one_or_none()
    if acct is None:
        return ZERO_MONEY
    row = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.account_id == acct.id,
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.period <= period,
            )
            .order_by(PeriodAccountBalance.period.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return ZERO_MONEY
    dr_net = to_money(row.ending_debit) - to_money(row.ending_credit)
    return dr_net if debit_normal else -dr_net


async def _sum_posted_revenue(
    db: AsyncSession, *, book: Book, period_start: str, period_end: str
) -> Decimal:
    codes = ["6001", "6051"] if book.accounting_standard == "ENTERPRISE" else ["5001", "5051"]
    rows = (
        await db.execute(
            select(VoucherLine.debit_amount, VoucherLine.credit_amount)
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .join(Account, VoucherLine.account_id == Account.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.source_type != VoucherSourceType.CLOSING.value,
                Voucher.period >= period_start,
                Voucher.period <= period_end,
                Account.code.in_(codes),
            )
        )
    ).all()
    total = ZERO_MONEY
    for dr, cr in rows:
        total += to_money(cr) - to_money(dr)
    return total


async def run_tax_health_checks(
    db: AsyncSession,
    *,
    book: Book,
    profile: BookTaxProfile,
    period: str,
) -> tuple[int, str, dict[str, Any], list[dict[str, Any]]]:
    """执行 8 项定量税务风险扫描，返回 (score, risk_level, metrics, findings)。"""
    findings: list[dict[str, Any]] = []
    penalty = 0

    # 读取当期发票台账
    invs = (
        await db.execute(
            select(Invoice).where(Invoice.book_id == book.id, Invoice.period == period)
        )
    ).scalars().all()
    active_out = [
        i
        for i in invs
        if i.direction == InvoiceDirection.OUTPUT.value and i.status != InvoiceStatus.VOIDED.value
    ]
    active_in = [
        i
        for i in invs
        if i.direction == InvoiceDirection.INPUT.value and i.status != InvoiceStatus.VOIDED.value
    ]
    output_inv_excl = sum((to_money(i.amount_excl_tax) for i in active_out), ZERO_MONEY)
    input_inv_excl = sum((to_money(i.amount_excl_tax) for i in active_in), ZERO_MONEY)
    output_inv_tax = sum((to_money(i.tax_amount) for i in active_out), ZERO_MONEY)
    input_inv_tax = sum((to_money(i.tax_amount) for i in active_in), ZERO_MONEY)
    book_rev = await _sum_posted_revenue(db, book=book, period_start=period, period_end=period)

    # 1. 增值税税负率偏离
    vat_filing = (
        await db.execute(
            select(TaxFiling)
            .where(
                TaxFiling.book_id == book.id,
                TaxFiling.tax_type == TaxFilingType.VAT_SURTAX.value,
                TaxFiling.period_end == period,
            )
            .order_by(TaxFiling.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    vat_exempt_zero = False
    if vat_filing is not None:
        ref_sales = to_money(vat_filing.taxable_base)
        ref_vat = to_money(vat_filing.tax_payable)
        vat_exempt_zero = (
            bool((vat_filing.calc_breakdown or {}).get("exemption_applied"))
            and ref_vat == ZERO_MONEY
        )
    else:
        ref_sales = max(output_inv_excl, book_rev)
        if book.taxpayer_type == "SMALL_SCALE":
            ref_vat = output_inv_tax
        else:
            ref_vat = max(ZERO_MONEY, output_inv_tax - input_inv_tax)

    min_burden = to_rate(profile.industry_vat_burden_min)
    max_burden = to_rate(profile.industry_vat_burden_max)
    vat_burden = to_rate(ref_vat / ref_sales) if ref_sales > ZERO_MONEY else Decimal("0.000000")

    if ref_sales <= ZERO_MONEY:
        sev, p_add = "PASS", 0
        detail = "本期无应税销售额，税负率暂不触发偏离预警。"
        sugg = "确认收入与发票已完整入账后再复核。"
    elif vat_exempt_zero:
        sev, p_add = "PASS", 0
        detail = "本期符合小规模纳税人增值税免征门槛（免征额内零应纳），不触发低税负偏离预警。"
        sugg = "留存免税申报底稿与开票台账以备核查。"
    elif vat_burden < to_rate(min_burden * Decimal("0.5")):
        sev, p_add = "HIGH", 20
        detail = f"当前增值税税负率 {_fmt_pct(vat_burden)} 显著低于行业下限一半。"
        sugg = "请重点核查进项集中抵扣、未开票收入漏记或红冲冲减是否合规。"
    elif vat_burden < min_burden or vat_burden > max_burden:
        sev, p_add = "WARN", 10
        detail = f"当前增值税税负率 {_fmt_pct(vat_burden)} 偏离行业参考区间。"
        sugg = "建议准备业务说明材料，关注留抵变动与免税政策口径。"
    else:
        sev, p_add = "PASS", 0
        detail = f"增值税税负率 {_fmt_pct(vat_burden)} 处于行业参考区间内。"
        sugg = "保持当前开票与进项抵扣节奏。"
    penalty += p_add
    findings.append(
        {
            "check_code": "VAT_BURDEN_DEVIATION",
            "title": "增值税税负率偏离检测",
            "severity": sev,
            "current_value": _fmt_pct(vat_burden),
            "threshold": f"{_fmt_pct(min_burden)} ~ {_fmt_pct(max_burden)}",
            "detail": detail,
            "suggestion": sugg,
        }
    )

    # 2. 开票入账差异与进销背离
    rev_diff = abs(output_inv_excl - book_rev)
    tol = max(Decimal("1000.00"), max(output_inv_excl, book_rev) * Decimal("0.05"))
    if rev_diff > Decimal("100.00") and (book_rev == ZERO_MONEY or rev_diff > tol):
        sev, p_add = "HIGH", 20
        detail = f"销项开票不含税 {_fmt(output_inv_excl)} 与账面收入 {_fmt(book_rev)} 差异显著。"
        sugg = "核查是否存在开票未入账、未开票收入差异或期间错配。"
    elif output_inv_excl > ZERO_MONEY and input_inv_excl > output_inv_excl * Decimal("1.80"):
        sev, p_add = "WARN", 10
        detail = f"进项采购 {_fmt(input_inv_excl)} 高于销项 {_fmt(output_inv_excl)} 的 1.8 倍。"
        sugg = "确认是否存在大额备货、资产购置或进销不匹配风险。"
    elif rev_diff > Decimal("100.00"):
        sev, p_add = "WARN", 8
        detail = f"销项开票与账面收入存在差异 {_fmt(rev_diff)} 元。"
        sugg = "请编制未开票收入/视同销售调节说明。"
    else:
        sev, p_add = "PASS", 0
        detail = "销项开票金额与总账收入基本一致，未见明显进销背离。"
        sugg = "无需调整。"
    penalty += p_add
    findings.append(
        {
            "check_code": "INVOICE_BOOK_DIVERGENCE",
            "title": "开票入账差异与进销背离",
            "severity": sev,
            "current_value": f"差异 ¥{_fmt(rev_diff)}",
            "threshold": "差异 ≤ 5% 或 ≤ ¥1,000",
            "detail": detail,
            "suggestion": sugg,
        }
    )

    # 3. 大额其他应收/应付款挂账
    bal_1221 = await _latest_account_net_balance(
        db, book=book, code="1221", period=period, debit_normal=True
    )
    bal_2241 = await _latest_account_net_balance(
        db, book=book, code="2241", period=period, debit_normal=False
    )
    threshold = to_money(profile.large_balance_threshold)
    max_related = max(abs(bal_1221), abs(bal_2241))
    if threshold > ZERO_MONEY and max_related >= threshold:
        sev, p_add = "HIGH", 15
        detail = (
            f"其他应收款余额 ¥{_fmt(bal_1221)}，其他应付款余额 ¥{_fmt(bal_2241)}，"
            f"已触及大额挂账阈值。"
        )
        sugg = "警惕股东长期借款个税视同分红风险及隐匿收入/无票支出风险，尽快清理往来。"
    elif threshold > ZERO_MONEY and max_related >= to_money(threshold * Decimal("0.70")):
        sev, p_add = "WARN", 8
        detail = f"往来挂账接近阈值（1221: ¥{_fmt(bal_1221)}, 2241: ¥{_fmt(bal_2241)}）。"
        sugg = "建议梳理往来明细账龄与借款合同。"
    else:
        sev, p_add = "PASS", 0
        detail = "其他应收/应付款期末余额处于安全阈值内。"
        sugg = "保持定期对账。"
    penalty += p_add
    findings.append(
        {
            "check_code": "LARGE_RELATED_BALANCES",
            "title": "大额其他应收/应付款挂账预警",
            "severity": sev,
            "current_value": f"¥{_fmt(max_related)}",
            "threshold": f"¥{_fmt(threshold)}",
            "detail": detail,
            "suggestion": sugg,
        }
    )

    # 4. 发票作废与红冲比例
    total_inv = len(invs)
    void_cnt = sum(1 for i in invs if i.status == InvoiceStatus.VOIDED.value)
    red_cnt = sum(1 for i in invs if i.is_red_letter)
    abnormal_cnt = void_cnt + red_cnt
    abnormal_ratio = (
        to_rate(Decimal(abnormal_cnt) / Decimal(total_inv))
        if total_inv > 0
        else Decimal("0.000000")
    )
    if abnormal_ratio >= Decimal("0.200000"):
        sev, p_add = "HIGH", 15
        detail = f"本期作废 {void_cnt} 张、红冲 {red_cnt} 张（共 {total_inv} 张），比例过高。"
        sugg = "排查是否频繁错开或存在虚开冲销异常，留存作废/红冲书面依据。"
    elif abnormal_ratio >= Decimal("0.100000"):
        sev, p_add = "WARN", 8
        detail = f"本期作废 {void_cnt} 张、红冲 {red_cnt} 张（占 {_fmt_pct(abnormal_ratio)}）。"
        sugg = "加强开票复核流程，减少红字信息表使用频率。"
    else:
        sev, p_add = "PASS", 0
        detail = f"发票作废与红冲比例正常（{abnormal_cnt}/{total_inv}）。"
        sugg = "无需调整。"
    penalty += p_add
    findings.append(
        {
            "check_code": "INVOICE_VOID_AND_RED_RATIO",
            "title": "发票作废与红冲比例检测",
            "severity": sev,
            "current_value": _fmt_pct(abnormal_ratio),
            "threshold": "< 10.00%",
            "detail": detail,
            "suggestion": sugg,
        }
    )

    # 5. 发票连号与抬头税号异常
    mismatch_cnt = sum(1 for i in invs if i.title_check_status == "MISMATCH")
    warn_title_cnt = sum(1 for i in invs if i.title_check_status == "WARN")
    out_consec = _count_consecutive_numeric_runs([i.invoice_no for i in active_out])
    in_consec = _count_consecutive_numeric_runs([i.invoice_no for i in active_in])
    consec_runs = out_consec + in_consec
    if mismatch_cnt > 0:
        sev, p_add = "HIGH", 15
        detail = f"发现 {mismatch_cnt} 张抬头/税号严重不匹配发票，连号异常组 {consec_runs} 组。"
        sugg = "不合规抬头发票不得用于税前扣除或进项抵扣，请立即要求重开。"
    elif warn_title_cnt > 0 or consec_runs > 0:
        sev, p_add = "WARN", 8
        detail = f"发现抬头警示 {warn_title_cnt} 张，连续编号≥3张组数 {consec_runs} 组。"
        sugg = "复核同日连号发票真实业务背景（合同、物流、回单三流一致）。"
    else:
        sev, p_add = "PASS", 0
        detail = "未发现抬头异常或异常连号开票。"
        sugg = "无需调整。"
    penalty += p_add
    findings.append(
        {
            "check_code": "INVOICE_CONSECUTIVE_AND_TITLE",
            "title": "发票连号与抬头税号核验",
            "severity": sev,
            "current_value": f"不匹配 {mismatch_cnt} / 连号组 {consec_runs}",
            "threshold": "不匹配 0 / 连号组 0",
            "detail": detail,
            "suggestion": sugg,
        }
    )

    # 6. 小规模连续 12 个月 500 万红线预警
    start_12m = _shift_months(period, -11)
    rev_12m_book = await _sum_posted_revenue(
        db, book=book, period_start=start_12m, period_end=period
    )
    inv_12m_rows = (
        await db.execute(
            select(func.coalesce(func.sum(Invoice.amount_excl_tax), ZERO_MONEY)).where(
                Invoice.book_id == book.id,
                Invoice.direction == InvoiceDirection.OUTPUT.value,
                Invoice.status != InvoiceStatus.VOIDED.value,
                Invoice.period >= start_12m,
                Invoice.period <= period,
            )
        )
    ).scalar_one()
    rolling_12m = max(rev_12m_book, to_money(inv_12m_rows))
    if book.taxpayer_type == "GENERAL":
        sev, p_add = "PASS", 0
        detail = "当前为一般纳税人，不适用小规模 500 万强转预警。"
        sugg = "持续做好进项认证与留抵管理。"
    elif rolling_12m >= Decimal("5000000.00"):
        sev, p_add = "HIGH", 20
        detail = f"近 12 个月累计应税销售额已达 ¥{_fmt(rolling_12m)}，超过 500 万强制认定线。"
        sugg = "需按规定期限办理增值税一般纳税人登记，防止税务机关强制核定。"
    elif rolling_12m >= Decimal("4000000.00"):
        sev, p_add = "WARN", 10
        detail = f"近 12 个月累计应税销售额 ¥{_fmt(rolling_12m)}，已达 500 万红线的 80%。"
        sugg = "提前测算转为一般纳税人后的税负变化并规范进项专票获取。"
    else:
        sev, p_add = "PASS", 0
        detail = f"近 12 个月累计销售额 ¥{_fmt(rolling_12m)}，距 500 万阈值安全。"
        sugg = "维持常规监控。"
    penalty += p_add
    findings.append(
        {
            "check_code": "SMALL_SCALE_5M_THRESHOLD",
            "title": "小规模 12 个月 500 万强转红线",
            "severity": sev,
            "current_value": f"¥{_fmt(rolling_12m)}",
            "threshold": "¥5,000,000.00",
            "detail": detail,
            "suggestion": sugg,
        }
    )

    # 7. 小微企税 300 万临界点预警
    tax_year = int(period[:4])
    inc_stmt = await generate_income_statement(db, book=book, period=period, period_type="YTD")
    ytd_profit = next(
        (to_money(ln.ytd_amount) for ln in inc_stmt.lines if ln.line_no == 30), ZERO_MONEY
    )
    all_year_adjs = (
        await db.execute(
            select(CitAdjustment).where(
                CitAdjustment.book_id == book.id, CitAdjustment.tax_year == tax_year
            )
        )
    ).scalars().all()
    adjs = [a for a in all_year_adjs if parse_period_key(a.period_key)[1] <= period]
    add_b = sum(
        (to_money(a.adjustment_amount) for a in adjs if a.category == "ADD_BACK"), ZERO_MONEY
    )
    ded_a = sum(
        (to_money(a.adjustment_amount) for a in adjs if a.category == "DEDUCTION"), ZERO_MONEY
    )
    loss_c = sum(
        (to_money(a.adjustment_amount) for a in adjs if a.category == "LOSS_CARRYFORWARD"),
        ZERO_MONEY,
    )
    est_before_loss = ytd_profit + add_b - ded_a
    est_taxable = est_before_loss - min(max(ZERO_MONEY, est_before_loss), loss_c)
    if profile.cit_rate_mode != "SMALL_LOW_PROFIT":
        sev, p_add = "PASS", 0
        detail = f"当前企业所得税计税模式为 {profile.cit_rate_mode}，不触发小微 300 万临界预警。"
        sugg = "确认高新资质或标准税率备案持续有效。"
    elif est_taxable > Decimal("3000000.00"):
        sev, p_add = "HIGH", 15
        detail = f"年度累计应税所得 ¥{_fmt(est_taxable)} 已超过 300 万，将失去小微 5% 优惠。"
        sugg = "须按 25% 税率重新测算企税预缴与汇算清缴资金准备。"
    elif est_taxable >= Decimal("2700000.00"):
        sev, p_add = "WARN", 8
        detail = f"年度累计应税所得 ¥{_fmt(est_taxable)} 已进入 270 万~300 万临界敏感区。"
        sugg = "严密核查研发加计扣除、合法扣除凭证及年终支出安排。"
    else:
        sev, p_add = "PASS", 0
        detail = f"预计应纳税所得额 ¥{_fmt(est_taxable)}，处于小微优惠区间内。"
        sugg = "持续核对从业人数（≤300）与资产总额（≤5000 万）。"
    penalty += p_add
    findings.append(
        {
            "check_code": "SMALL_LOW_PROFIT_3M_THRESHOLD",
            "title": "小微企税 300 万临界点预警",
            "severity": sev,
            "current_value": f"¥{_fmt(est_taxable)}",
            "threshold": "¥3,000,000.00",
            "detail": detail,
            "suggestion": sugg,
        }
    )

    # 8. 申报前未过账凭证与待生单发票
    unposted_cnt = int(
        (
            await db.execute(
                select(func.count(Voucher.id)).where(
                    Voucher.book_id == book.id,
                    Voucher.period == period,
                    Voucher.status != VoucherStatus.POSTED.value,
                )
            )
        ).scalar_one()
    )
    pending_inv_cnt = sum(1 for i in invs if i.status == InvoiceStatus.PENDING.value)
    todo_cnt = unposted_cnt + pending_inv_cnt
    if todo_cnt > 5:
        sev, p_add = "HIGH", 15
        detail = f"期间仍有 {unposted_cnt} 张未过账凭证、{pending_inv_cnt} 张待生单发票。"
        sugg = "申报前必须清理待处理发票并完成全部凭证审核过账，确保报表与申报一致。"
    elif todo_cnt > 0:
        sev, p_add = "WARN", 10
        detail = f"期间存在 {unposted_cnt} 张未过账凭证、{pending_inv_cnt} 张待生单发票。"
        sugg = "建议先完成入账与过账后重新生成申报底稿。"
    else:
        sev, p_add = "PASS", 0
        detail = "本期全部发票已入账且无未过账凭证。"
        sugg = "可安心进入申报确认流程。"
    penalty += p_add
    findings.append(
        {
            "check_code": "UNPOSTED_AND_UNVOUCHERED_CHECK",
            "title": "申报前未过账凭证与待生单发票",
            "severity": sev,
            "current_value": f"未过账 {unposted_cnt} / 待生单 {pending_inv_cnt}",
            "threshold": "0 / 0",
            "detail": detail,
            "suggestion": sugg,
        }
    )

    score = max(0, 100 - penalty)
    high_cnt = sum(1 for f in findings if f["severity"] == "HIGH")
    warn_cnt = sum(1 for f in findings if f["severity"] == "WARN")
    if high_cnt > 0 or score < 60:
        risk_level = TaxRiskLevel.HIGH.value
    elif warn_cnt > 0 or score < 85:
        risk_level = TaxRiskLevel.MEDIUM.value
    else:
        risk_level = TaxRiskLevel.LOW.value

    metrics = {
        "period": period,
        "output_invoice_excl": _fmt(output_inv_excl),
        "input_invoice_excl": _fmt(input_inv_excl),
        "book_revenue": _fmt(book_rev),
        "vat_burden_rate": f"{vat_burden:.6f}",
        "balance_1221": _fmt(bal_1221),
        "balance_2241": _fmt(bal_2241),
        "rolling_12m_sales": _fmt(rolling_12m),
        "estimated_cit_taxable": _fmt(est_taxable),
        "unposted_vouchers": unposted_cnt,
        "pending_invoices": pending_inv_cnt,
    }
    return score, risk_level, metrics, findings
