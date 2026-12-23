"""中国全税种纯 Decimal 算税引擎（增值税及附加、六税两费、企税预缴、印花税）。"""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from finbox.core.money import ZERO_MONEY, to_money, to_rate
from finbox.core.responses import ValidationAppError

_MONTH_RE = re.compile(r"^([0-9]{4})-(0[1-9]|1[0-2])$")
_QUARTER_RE = re.compile(r"^([0-9]{4})-Q([1-4])$")

STAMP_DUTY_ITEM_META: dict[str, tuple[str, str]] = {
    "SALES_PURCHASE": ("买卖合同", "sales_purchase"),
    "TECH_CONTRACT": ("技术合同", "tech_contract"),
    "PROCESSING": ("承揽合同", "processing"),
    "LEASE_CONTRACT": ("租赁合同", "lease_contract"),
    "LOAN_CONTRACT": ("借款合同", "loan_contract"),
    "CAPITAL_BOOK": ("营业账簿", "capital_book"),
}

_DEFAULT_STAMP_RATES: dict[str, str] = {
    "sales_purchase": "0.0003",
    "tech_contract": "0.0003",
    "processing": "0.0003",
    "lease_contract": "0.001",
    "loan_contract": "0.00005",
    "capital_book": "0.00025",
}


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _fmt_rate(val: Decimal) -> str:
    return f"{to_rate(val):.6f}"


def parse_period_key(period_key: str) -> tuple[str, str, int, str]:
    """解析月度 (YYYY-MM) 或季度 (YYYY-Q1~Q4) 申报期键。"""
    cleaned = period_key.strip().upper()
    m = _MONTH_RE.fullmatch(cleaned)
    if m:
        year = int(m.group(1))
        return cleaned, cleaned, year, "MONTHLY"
    q = _QUARTER_RE.fullmatch(cleaned)
    if q:
        year = int(q.group(1))
        quarter = int(q.group(2))
        start_m = (quarter - 1) * 3 + 1
        end_m = quarter * 3
        return f"{year:04d}-{start_m:02d}", f"{year:04d}-{end_m:02d}", year, "QUARTERLY"
    raise ValidationAppError(
        "申报期格式必须为 YYYY-MM（月报）或 YYYY-Q1~Q4（季报）",
        error_code="INVALID_TAX_PERIOD",
    )


def compute_due_date(period_end: str) -> date:
    """按次月 15 日计算法定申报截止日（遇周末顺延至周一）。"""
    year, month = (int(part) for part in period_end.split("-"))
    due = date(year + 1, 1, 15) if month == 12 else date(year, month + 1, 15)
    if due.weekday() == 5:
        due += timedelta(days=2)
    elif due.weekday() == 6:
        due += timedelta(days=1)
    return due


def previous_period_key(period_key: str) -> str:
    """返回紧邻上一申报期键。"""
    cleaned = period_key.strip().upper()
    m = _MONTH_RE.fullmatch(cleaned)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
        if month == 1:
            return f"{year - 1:04d}-12"
        return f"{year:04d}-{month - 1:02d}"
    q = _QUARTER_RE.fullmatch(cleaned)
    if q:
        year, quarter = int(q.group(1)), int(q.group(2))
        if quarter == 1:
            return f"{year - 1:04d}-Q4"
        return f"{year:04d}-Q{quarter - 1}"
    raise ValidationAppError("申报期格式无效", error_code="INVALID_TAX_PERIOD")


def month_last_day(period: str) -> date:
    year, month = (int(p) for p in period.split("-"))
    return date(year, month, calendar.monthrange(year, month)[1])


@dataclass(frozen=True, slots=True)
class VatSurtaxCalcResult:
    taxable_base: Decimal
    exempt_amount: Decimal
    tax_payable: Decimal
    surtax_payable: Decimal
    tax_reduction: Decimal
    credit_carryforward: Decimal
    total_tax_due: Decimal
    breakdown: dict[str, Any]


def calculate_vat_and_surtax(
    *,
    taxpayer_type: str,
    filing_frequency: str,
    city_tier: str,
    use_preferential_vat_rate: bool,
    surtax_reduction_eligible: bool,
    special_invoice_sales: Decimal,
    normal_invoice_sales: Decimal,
    uninvoiced_sales: Decimal,
    output_vat: Decimal,
    input_vat: Decimal,
    input_tax_transfer_out: Decimal,
    simplified_vat: Decimal,
    prior_credit_carryforward: Decimal,
    vat_tax_reduction: Decimal,
    vat_prepaid: Decimal,
    vat_small_rules: dict[str, Any],
    surtax_rules: dict[str, Any],
) -> VatSurtaxCalcResult:
    """精确到分计算小规模/一般纳税人增值税及城市维护建设税、教育费附加、地方教育附加。"""
    spec_s = to_money(special_invoice_sales)
    norm_s = to_money(normal_invoice_sales)
    unin_s = to_money(uninvoiced_sales)
    total_sales = spec_s + norm_s + unin_s
    out_v = to_money(output_vat)
    in_v = to_money(input_vat)
    trans_out = to_money(input_tax_transfer_out)
    simp_v = to_money(simplified_vat)
    prior_cf = to_money(prior_credit_carryforward)
    vat_red = to_money(vat_tax_reduction)
    vat_pre = to_money(vat_prepaid)

    exempt_sales = ZERO_MONEY
    vat_exempt_saved = ZERO_MONEY
    general_vat_payable = ZERO_MONEY
    applied_vat_rate = Decimal("0.000000")
    vat_exemption_threshold = ZERO_MONEY
    exemption_applied = False

    if taxpayer_type == "SMALL_SCALE":
        applied_vat_rate = to_rate(
            vat_small_rules["preferential_rate"]
            if use_preferential_vat_rate
            else vat_small_rules["statutory_rate"]
        )
        vat_exemption_threshold = to_money(
            vat_small_rules["monthly_exemption"]
            if filing_frequency == "MONTHLY"
            else vat_small_rules["quarterly_exemption"]
        )
        if total_sales <= vat_exemption_threshold:
            exemption_applied = True
            exempt_sales = norm_s + unin_s
            vat_exempt_saved = to_money(exempt_sales * applied_vat_rate)
            vat_payable = to_money(spec_s * applied_vat_rate)
        else:
            vat_payable = to_money(total_sales * applied_vat_rate)
        credit_carryforward = ZERO_MONEY
    else:
        raw_general = out_v + trans_out - in_v - prior_cf
        if raw_general >= ZERO_MONEY:
            general_vat_payable = raw_general
            credit_carryforward = ZERO_MONEY
        else:
            general_vat_payable = ZERO_MONEY
            credit_carryforward = -raw_general
        vat_payable = max(ZERO_MONEY, general_vat_payable + simp_v - vat_red)

    vat_net_due = max(ZERO_MONEY, vat_payable - vat_pre)

    # 附加税费与六税两费减免测算
    cm_rates = surtax_rules["city_maintenance_rates"]
    city_rate_key = {"URBAN": "urban", "COUNTY": "county", "OTHER": "other"}.get(city_tier, "urban")
    city_rate = to_rate(cm_rates[city_rate_key])
    edu_rate = to_rate(surtax_rules["education_surcharge"])
    local_edu_rate = to_rate(surtax_rules["local_education_surcharge"])
    edu_exemption = to_money(
        surtax_rules["education_exemption_monthly"]
        if filing_frequency == "MONTHLY"
        else surtax_rules["education_exemption_quarterly"]
    )
    six_taxes_rate = (
        to_rate(surtax_rules["six_taxes_two_fees_reduction"])
        if surtax_reduction_eligible
        else Decimal("0.000000")
    )

    edu_exempt_applied = total_sales <= edu_exemption

    city_gross = to_money(vat_payable * city_rate)
    city_reduction = to_money(city_gross * six_taxes_rate)
    city_payable = max(ZERO_MONEY, city_gross - city_reduction)

    if edu_exempt_applied:
        edu_gross = to_money(vat_payable * edu_rate)
        edu_reduction = edu_gross
        edu_payable = ZERO_MONEY
        local_edu_gross = to_money(vat_payable * local_edu_rate)
        local_edu_reduction = local_edu_gross
        local_edu_payable = ZERO_MONEY
    else:
        edu_gross = to_money(vat_payable * edu_rate)
        edu_reduction = to_money(edu_gross * six_taxes_rate)
        edu_payable = max(ZERO_MONEY, edu_gross - edu_reduction)
        local_edu_gross = to_money(vat_payable * local_edu_rate)
        local_edu_reduction = to_money(local_edu_gross * six_taxes_rate)
        local_edu_payable = max(ZERO_MONEY, local_edu_gross - local_edu_reduction)

    surtax_reduction_total = city_reduction + edu_reduction + local_edu_reduction
    surtax_payable = city_payable + edu_payable + local_edu_payable
    total_tax_due = vat_net_due + surtax_payable
    total_reduction = vat_exempt_saved + vat_red + surtax_reduction_total

    if taxpayer_type == "SMALL_SCALE":
        declaration_rows = [
            {
                "row_no": "1",
                "item": "应征增值税不含税销售额（合计）",
                "column_label": "本期数",
                "amount": _fmt(total_sales),
                "hint": "专票 + 普票 + 未开票不含税销售额",
            },
            {
                "row_no": "2",
                "item": "其中：税务机关代开/自开增值税专用发票销售额",
                "column_label": "本期数",
                "amount": _fmt(spec_s),
                "hint": "小规模免征额内专票不免税",
            },
            {
                "row_no": "9",
                "item": "免税销售额（未达起征点普票与未开票）",
                "column_label": "本期数",
                "amount": _fmt(exempt_sales),
                "hint": f"免征门槛 {_fmt(vat_exemption_threshold)}",
            },
            {
                "row_no": "15",
                "item": "本期应纳税额",
                "column_label": "本期数",
                "amount": _fmt(vat_payable),
                "hint": f"适用征收率 {applied_vat_rate * 100:.2f}%",
            },
            {
                "row_no": "18",
                "item": "本期免税额（政策减免测算）",
                "column_label": "本期数",
                "amount": _fmt(vat_exempt_saved),
                "hint": "仅达免税条件时有值",
            },
            {
                "row_no": "21",
                "item": "本期预缴税额",
                "column_label": "本期数",
                "amount": _fmt(vat_pre),
                "hint": "可人工覆盖修正",
            },
            {
                "row_no": "22",
                "item": "本期应补（退）增值税额",
                "column_label": "本期数",
                "amount": _fmt(vat_net_due),
                "hint": "行15 - 行21（最低 0.00）",
            },
        ]
    else:
        declaration_rows = [
            {
                "row_no": "1",
                "item": "按适用税率计税销售额（不含税）",
                "column_label": "一般项目本月数",
                "amount": _fmt(total_sales),
                "hint": "专票 + 普票 + 未开票不含税销售额",
            },
            {
                "row_no": "11",
                "item": "销项税额",
                "column_label": "一般项目本月数",
                "amount": _fmt(out_v),
                "hint": "来源 22210105 或销项发票",
            },
            {
                "row_no": "12",
                "item": "进项税额",
                "column_label": "一般项目本月数",
                "amount": _fmt(in_v),
                "hint": "来源 22210101 或已认证进项专票",
            },
            {
                "row_no": "13",
                "item": "上期留抵税额",
                "column_label": "一般项目本月数",
                "amount": _fmt(prior_cf),
                "hint": "自动带出上期申报期末留抵或 222101 借方余额",
            },
            {
                "row_no": "14",
                "item": "进项税额转出",
                "column_label": "一般项目本月数",
                "amount": _fmt(trans_out),
                "hint": "来源 22210107",
            },
            {
                "row_no": "19",
                "item": "应纳税额（一般计税）",
                "column_label": "一般项目本月数",
                "amount": _fmt(general_vat_payable),
                "hint": "max(0, 销项+转出-进项-上期留抵)",
            },
            {
                "row_no": "20",
                "item": "期末留抵税额",
                "column_label": "一般项目本月数",
                "amount": _fmt(credit_carryforward),
                "hint": "可自动结转至下期行13",
            },
            {
                "row_no": "21",
                "item": "简易计税办法计算的应纳税额",
                "column_label": "简易计税本月数",
                "amount": _fmt(simp_v),
                "hint": "来源 222115",
            },
            {
                "row_no": "23",
                "item": "应纳税额减征额",
                "column_label": "本月数",
                "amount": _fmt(vat_red),
                "hint": "来源 22210103",
            },
            {
                "row_no": "24",
                "item": "应纳税额合计",
                "column_label": "本月数",
                "amount": _fmt(vat_payable),
                "hint": "行19 + 行21 - 行23",
            },
            {
                "row_no": "28",
                "item": "本期已缴税额",
                "column_label": "本月数",
                "amount": _fmt(vat_pre),
                "hint": "来源 22210102",
            },
            {
                "row_no": "34",
                "item": "本期应补（退）增值税额",
                "column_label": "本月数",
                "amount": _fmt(vat_net_due),
                "hint": "行24 - 行28（最低 0.00）",
            },
        ]

    breakdown: dict[str, Any] = {
        "taxpayer_type": taxpayer_type,
        "filing_frequency": filing_frequency,
        "city_tier": city_tier,
        "use_preferential_vat_rate": use_preferential_vat_rate,
        "surtax_reduction_eligible": surtax_reduction_eligible,
        "applied_vat_rate": _fmt_rate(applied_vat_rate),
        "vat_exemption_threshold": _fmt(vat_exemption_threshold),
        "exemption_applied": exemption_applied,
        "special_invoice_sales": _fmt(spec_s),
        "normal_invoice_sales": _fmt(norm_s),
        "uninvoiced_sales": _fmt(unin_s),
        "total_sales": _fmt(total_sales),
        "exempt_sales": _fmt(exempt_sales),
        "output_vat": _fmt(out_v),
        "input_vat": _fmt(in_v),
        "input_tax_transfer_out": _fmt(trans_out),
        "simplified_vat": _fmt(simp_v),
        "prior_credit_carryforward": _fmt(prior_cf),
        "general_vat_payable": _fmt(general_vat_payable),
        "vat_tax_reduction": _fmt(vat_red),
        "vat_exempt_saved": _fmt(vat_exempt_saved),
        "vat_payable": _fmt(vat_payable),
        "vat_prepaid": _fmt(vat_pre),
        "vat_net_due": _fmt(vat_net_due),
        "credit_carryforward": _fmt(credit_carryforward),
        "edu_exemption_threshold": _fmt(edu_exemption),
        "edu_exempt_applied": edu_exempt_applied,
        "six_taxes_reduction_rate": _fmt_rate(six_taxes_rate),
        "surtaxes": {
            "city_maintenance": {
                "rate": _fmt_rate(city_rate),
                "base": _fmt(vat_payable),
                "gross": _fmt(city_gross),
                "reduction": _fmt(city_reduction),
                "payable": _fmt(city_payable),
            },
            "education_surcharge": {
                "rate": _fmt_rate(edu_rate),
                "base": _fmt(vat_payable),
                "gross": _fmt(edu_gross),
                "reduction": _fmt(edu_reduction),
                "payable": _fmt(edu_payable),
                "exempt": edu_exempt_applied,
            },
            "local_education_surcharge": {
                "rate": _fmt_rate(local_edu_rate),
                "base": _fmt(vat_payable),
                "gross": _fmt(local_edu_gross),
                "reduction": _fmt(local_edu_reduction),
                "payable": _fmt(local_edu_payable),
                "exempt": edu_exempt_applied,
            },
        },
        "surtax_payable": _fmt(surtax_payable),
        "surtax_reduction_total": _fmt(surtax_reduction_total),
        "total_tax_due": _fmt(total_tax_due),
        "declaration_rows": declaration_rows,
    }
    return VatSurtaxCalcResult(
        taxable_base=total_sales,
        exempt_amount=exempt_sales,
        tax_payable=vat_net_due,
        surtax_payable=surtax_payable,
        tax_reduction=total_reduction,
        credit_carryforward=credit_carryforward,
        total_tax_due=total_tax_due,
        breakdown=breakdown,
    )


@dataclass(frozen=True, slots=True)
class CitPrepayCalcResult:
    taxable_base: Decimal
    tax_payable: Decimal
    tax_reduction: Decimal
    total_tax_due: Decimal
    breakdown: dict[str, Any]


def calculate_cit_prepayment(
    *,
    cit_rate_mode: str,
    ytd_revenue: Decimal,
    ytd_cost: Decimal,
    ytd_book_profit: Decimal,
    total_add_back: Decimal,
    total_deduction: Decimal,
    total_loss_carryforward: Decimal,
    ytd_prior_prepaid: Decimal,
    employee_count: int,
    total_assets: Decimal,
    cit_rules: dict[str, Any],
) -> CitPrepayCalcResult:
    """精确到分计算企业所得税月（季）度预缴（A类）与小型微利企业三指标判定。"""
    rev = to_money(ytd_revenue)
    cost = to_money(ytd_cost)
    profit = to_money(ytd_book_profit)
    add_b = to_money(total_add_back)
    ded = to_money(total_deduction)
    loss_avail = to_money(total_loss_carryforward)
    prior_paid = to_money(ytd_prior_prepaid)
    assets = to_money(total_assets)

    adjusted_before_loss = profit + add_b - ded
    actual_loss_used = min(max(ZERO_MONEY, adjusted_before_loss), loss_avail)
    actual_taxable_income = adjusted_before_loss - actual_loss_used

    standard_rate = to_rate(cit_rules["standard_rate"])
    high_tech_rate = to_rate(cit_rules["high_tech_rate"])
    slp = cit_rules["small_low_profit"]
    slp_max_income = to_money(slp["max_taxable_income"])
    slp_max_emp = int(slp["max_employees"])
    slp_max_assets = to_money(slp["max_total_assets"])
    slp_inclusion = to_rate(slp["income_inclusion_factor"])
    slp_rate = to_rate(slp["tax_rate"])
    slp_eff_rate = to_rate(slp["effective_rate"])

    disqualify_reasons: list[str] = []
    if cit_rate_mode == "SMALL_LOW_PROFIT":
        if actual_taxable_income > slp_max_income:
            disqualify_reasons.append(
                f"应纳税所得额 {_fmt(actual_taxable_income)} 超过 {_fmt(slp_max_income)}"
            )
        if employee_count > slp_max_emp:
            disqualify_reasons.append(f"从业人数 {employee_count} 超过 {slp_max_emp} 人")
        if assets > slp_max_assets:
            disqualify_reasons.append(f"资产总额 {_fmt(assets)} 超过 {_fmt(slp_max_assets)}")

    slp_eligible = cit_rate_mode == "SMALL_LOW_PROFIT" and len(disqualify_reasons) == 0

    if actual_taxable_income <= ZERO_MONEY:
        ytd_tax_statutory = ZERO_MONEY
        ytd_tax_payable = ZERO_MONEY
        ytd_tax_reduction = ZERO_MONEY
        applied_mode = cit_rate_mode if not disqualify_reasons else "STANDARD"
        applied_effective_rate = Decimal("0.000000")
    else:
        ytd_tax_statutory = to_money(actual_taxable_income * standard_rate)
        if slp_eligible:
            included_income = to_money(actual_taxable_income * slp_inclusion)
            ytd_tax_payable = to_money(included_income * slp_rate)
            applied_mode = "SMALL_LOW_PROFIT"
            applied_effective_rate = slp_eff_rate
        elif cit_rate_mode == "HIGH_TECH":
            ytd_tax_payable = to_money(actual_taxable_income * high_tech_rate)
            applied_mode = "HIGH_TECH"
            applied_effective_rate = high_tech_rate
        else:
            ytd_tax_payable = ytd_tax_statutory
            applied_mode = "STANDARD"
            applied_effective_rate = standard_rate
        ytd_tax_reduction = max(ZERO_MONEY, ytd_tax_statutory - ytd_tax_payable)

    current_cit_due = max(ZERO_MONEY, ytd_tax_payable - prior_paid)
    overpaid_amount = max(ZERO_MONEY, prior_paid - ytd_tax_payable)

    declaration_rows = [
        {
            "row_no": "1",
            "item": "营业收入",
            "column_label": "本年累计",
            "amount": _fmt(rev),
            "hint": "取自利润表本年累计行1",
        },
        {
            "row_no": "2",
            "item": "营业成本",
            "column_label": "本年累计",
            "amount": _fmt(cost),
            "hint": "取自利润表本年累计行2",
        },
        {
            "row_no": "3",
            "item": "利润总额",
            "column_label": "本年累计",
            "amount": _fmt(profit),
            "hint": "取自利润表本年累计行30",
        },
        {
            "row_no": "4",
            "item": "加：纳税调增额",
            "column_label": "本年累计",
            "amount": _fmt(add_b),
            "hint": "汇总纳税调整台账 ADD_BACK",
        },
        {
            "row_no": "5",
            "item": "减：纳税调减额",
            "column_label": "本年累计",
            "amount": _fmt(ded),
            "hint": "汇总纳税调整台账 DEDUCTION",
        },
        {
            "row_no": "8",
            "item": "减：弥补以前年度亏损",
            "column_label": "本年累计",
            "amount": _fmt(actual_loss_used),
            "hint": "实际可弥补额（不超过调整后所得）",
        },
        {
            "row_no": "10",
            "item": "实际利润额（应纳税所得额）",
            "column_label": "本年累计",
            "amount": _fmt(actual_taxable_income),
            "hint": "行3 + 行4 - 行5 - 行8",
        },
        {
            "row_no": "11",
            "item": "法定税率（25%）应纳所得税额",
            "column_label": "本年累计",
            "amount": _fmt(ytd_tax_statutory),
            "hint": "max(0, 行10) × 25%",
        },
        {
            "row_no": "12",
            "item": "减：减免所得税额（小微/高新）",
            "column_label": "本年累计",
            "amount": _fmt(ytd_tax_reduction),
            "hint": "小微按减按25%计入×20%（实际5%）",
        },
        {
            "row_no": "13",
            "item": "实际应纳所得税额",
            "column_label": "本年累计",
            "amount": _fmt(ytd_tax_payable),
            "hint": "行11 - 行12",
        },
        {
            "row_no": "14",
            "item": "减：本年累计已预缴所得税额",
            "column_label": "本年累计",
            "amount": _fmt(prior_paid),
            "hint": "前期已确认/已申报预缴额汇总",
        },
        {
            "row_no": "15",
            "item": "本期应补（退）所得税额",
            "column_label": "本期数",
            "amount": _fmt(current_cit_due),
            "hint": "行13 - 行14（最低 0.00）",
        },
        {
            "row_no": "16",
            "item": "本期多缴待抵退额",
            "column_label": "本期数",
            "amount": _fmt(overpaid_amount),
            "hint": "max(0, 行14 - 行13)",
        },
    ]

    breakdown: dict[str, Any] = {
        "requested_mode": cit_rate_mode,
        "applied_mode": applied_mode,
        "small_low_profit_eligible": slp_eligible,
        "disqualify_reasons": disqualify_reasons,
        "employee_count": employee_count,
        "total_assets": _fmt(assets),
        "ytd_revenue": _fmt(rev),
        "ytd_cost": _fmt(cost),
        "ytd_book_profit": _fmt(profit),
        "total_add_back": _fmt(add_b),
        "total_deduction": _fmt(ded),
        "loss_carryforward_available": _fmt(loss_avail),
        "actual_loss_used": _fmt(actual_loss_used),
        "actual_taxable_income": _fmt(actual_taxable_income),
        "applied_effective_rate": _fmt_rate(applied_effective_rate),
        "ytd_tax_statutory": _fmt(ytd_tax_statutory),
        "ytd_tax_reduction": _fmt(ytd_tax_reduction),
        "ytd_tax_payable": _fmt(ytd_tax_payable),
        "ytd_prior_prepaid": _fmt(prior_paid),
        "current_cit_due": _fmt(current_cit_due),
        "overpaid_amount": _fmt(overpaid_amount),
        "declaration_rows": declaration_rows,
    }
    return CitPrepayCalcResult(
        taxable_base=actual_taxable_income,
        tax_payable=ytd_tax_payable,
        tax_reduction=ytd_tax_reduction,
        total_tax_due=current_cit_due,
        breakdown=breakdown,
    )


def calculate_stamp_duty_item(
    *,
    tax_kind: str,
    tax_item_code: str,
    tax_item_name: str | None,
    taxable_amount: Decimal,
    tax_rate_override: Decimal | None,
    apply_six_taxes_reduction: bool,
    stamp_rules: dict[str, Any],
) -> tuple[str, Decimal, Decimal, Decimal, Decimal, Decimal]:
    """返回 (item_name, rate, gross_tax, reduction_rate, reduction_amount, net_tax)。"""
    amt = to_money(taxable_amount)
    meta = STAMP_DUTY_ITEM_META.get(tax_item_code)
    if tax_kind == "STAMP_DUTY" and meta is not None:
        resolved_name = (
            tax_item_name.strip() if tax_item_name and tax_item_name.strip() else meta[0]
        )
        rate = (
            to_rate(tax_rate_override)
            if tax_rate_override is not None
            else to_rate(stamp_rules.get(meta[1], _DEFAULT_STAMP_RATES[meta[1]]))
        )
    else:
        if tax_rate_override is None:
            raise ValidationAppError("非预置印花税税目必须显式指定适用税率")
        resolved_name = (
            tax_item_name.strip() if tax_item_name and tax_item_name.strip() else tax_item_code
        )
        rate = to_rate(tax_rate_override)

    gross = to_money(amt * rate)
    red_rate = (
        to_rate(stamp_rules["six_taxes_two_fees_reduction"])
        if apply_six_taxes_reduction
        else Decimal("0.000000")
    )
    red_amt = to_money(gross * red_rate)
    net = max(ZERO_MONEY, gross - red_amt)
    return resolved_name, rate, gross, red_rate, red_amt, net
