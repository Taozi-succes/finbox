"""一人公司老板拿钱最优税负测算引擎（纯 Decimal 零浮点）。"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import ValidationAppError

_TWO = Decimal("0.01")
_HUNDRED = Decimal("100")
_DIVIDEND_RATE = Decimal("0.20")
_CIT_SMALL_LIMIT = Decimal("3000000.00")
_CIT_SMALL_RATE = Decimal("0.05")
_CIT_STD_RATE = Decimal("0.25")
_TWELVE = Decimal("12")

_ANNUAL_IIT_BRACKETS: tuple[tuple[Decimal | None, Decimal, Decimal], ...] = (
    (Decimal("36000.00"), Decimal("0.03"), Decimal("0.00")),
    (Decimal("144000.00"), Decimal("0.10"), Decimal("2520.00")),
    (Decimal("300000.00"), Decimal("0.20"), Decimal("16920.00")),
    (Decimal("420000.00"), Decimal("0.25"), Decimal("31920.00")),
    (Decimal("660000.00"), Decimal("0.30"), Decimal("52920.00")),
    (Decimal("960000.00"), Decimal("0.35"), Decimal("85920.00")),
    (None, Decimal("0.45"), Decimal("181920.00")),
)

_BONUS_MONTHLY_BRACKETS: tuple[tuple[Decimal | None, Decimal, Decimal], ...] = (
    (Decimal("3000.00"), Decimal("0.03"), Decimal("0.00")),
    (Decimal("12000.00"), Decimal("0.10"), Decimal("210.00")),
    (Decimal("25000.00"), Decimal("0.20"), Decimal("1410.00")),
    (Decimal("35000.00"), Decimal("0.25"), Decimal("2660.00")),
    (Decimal("55000.00"), Decimal("0.30"), Decimal("4410.00")),
    (Decimal("80000.00"), Decimal("0.35"), Decimal("7160.00")),
    (None, Decimal("0.45"), Decimal("15160.00")),
)

_ANNUAL_BONUS_KINKS = (
    Decimal("0.00"),
    Decimal("36000.00"),
    Decimal("144000.00"),
    Decimal("300000.00"),
    Decimal("420000.00"),
    Decimal("660000.00"),
    Decimal("960000.00"),
)

_SALARY_TAXABLE_KINKS = (
    Decimal("0.00"),
    Decimal("36000.00"),
    Decimal("144000.00"),
    Decimal("300000.00"),
    Decimal("420000.00"),
    Decimal("660000.00"),
    Decimal("960000.00"),
)


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _calc_bracket_tax(
    amount: Decimal, brackets: tuple[tuple[Decimal | None, Decimal, Decimal], ...]
) -> Decimal:
    amt = to_money(amount)
    if amt <= ZERO_MONEY:
        return ZERO_MONEY
    for limit, rate, quick_ded in brackets:
        if limit is None or amt <= limit:
            return max(ZERO_MONEY, (amt * rate - quick_ded).quantize(_TWO, rounding=ROUND_HALF_UP))
    return ZERO_MONEY


def calc_comprehensive_iit(taxable_income: Decimal) -> Decimal:
    return _calc_bracket_tax(taxable_income, _ANNUAL_IIT_BRACKETS)


def calc_annual_bonus_iit(annual_bonus: Decimal) -> Decimal:
    bonus = to_money(annual_bonus)
    if bonus <= ZERO_MONEY:
        return ZERO_MONEY
    monthly = (bonus / _TWELVE).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    for limit, rate, quick_ded in _BONUS_MONTHLY_BRACKETS:
        if limit is None or monthly <= limit:
            return max(
                ZERO_MONEY, (bonus * rate - quick_ded).quantize(_TWO, rounding=ROUND_HALF_UP)
            )
    return ZERO_MONEY


def calc_cit(taxable_profit: Decimal, *, small_low_profit_eligible: bool) -> Decimal:
    profit = to_money(taxable_profit)
    if profit <= ZERO_MONEY:
        return ZERO_MONEY
    rate = (
        _CIT_SMALL_RATE
        if small_low_profit_eligible and profit <= _CIT_SMALL_LIMIT
        else _CIT_STD_RATE
    )
    return (profit * rate).quantize(_TWO, rounding=ROUND_HALF_UP)


def _eval_plan(
    *,
    code: str,
    label: str,
    annual_salary: Decimal,
    annual_bonus: Decimal,
    pre_tax_profit: Decimal,
    social_personal: Decimal,
    social_company: Decimal,
    special_deduction: Decimal,
    basic_deduction: Decimal,
    small_low_profit_eligible: bool,
) -> dict[str, Any]:
    deduction_total = basic_deduction + social_personal + special_deduction
    salary = max(ZERO_MONEY, to_money(annual_salary))
    bonus = max(ZERO_MONEY, to_money(annual_bonus))
    payroll_cost = salary + bonus + social_company
    company_profit_before_cit = max(ZERO_MONEY, pre_tax_profit - payroll_cost)
    cit_tax = calc_cit(
        company_profit_before_cit, small_low_profit_eligible=small_low_profit_eligible
    )
    distributable = max(ZERO_MONEY, company_profit_before_cit - cit_tax)
    dividend_iit = (distributable * _DIVIDEND_RATE).quantize(_TWO, rounding=ROUND_HALF_UP)
    salary_taxable = max(ZERO_MONEY, salary - deduction_total)
    salary_iit = calc_comprehensive_iit(salary_taxable)
    bonus_iit = calc_annual_bonus_iit(bonus)
    total_tax = cit_tax + dividend_iit + salary_iit + bonus_iit
    net_to_owner = max(
        ZERO_MONEY,
        (salary - social_personal - salary_iit)
        + (bonus - bonus_iit)
        + (distributable - dividend_iit),
    )
    if pre_tax_profit > ZERO_MONEY:
        eff_rate = (total_tax * _HUNDRED / pre_tax_profit).quantize(_TWO, rounding=ROUND_HALF_UP)
    else:
        eff_rate = ZERO_MONEY

    return {
        "plan_code": code,
        "plan_label": label,
        "monthly_salary": _fmt((salary / _TWELVE).quantize(_TWO, rounding=ROUND_HALF_UP)),
        "annual_salary": _fmt(salary),
        "annual_bonus": _fmt(bonus),
        "company_taxable_profit": _fmt(company_profit_before_cit),
        "cit_tax": _fmt(cit_tax),
        "distributable_dividend": _fmt(distributable),
        "dividend_iit": _fmt(dividend_iit),
        "salary_iit": _fmt(salary_iit),
        "bonus_iit": _fmt(bonus_iit),
        "total_tax": _fmt(total_tax),
        "net_to_owner": _fmt(net_to_owner),
        "effective_tax_rate_pct": f"{eff_rate:.2f}",
        "saved_vs_all_dividend": "0.00",
        "is_recommended": False,
        "_total_tax_dec": total_tax,
    }


def _find_optimal_split(
    *,
    pre_tax_profit: Decimal,
    social_personal: Decimal,
    social_company: Decimal,
    special_deduction: Decimal,
    basic_deduction: Decimal,
    small_low_profit_eligible: bool,
) -> tuple[Decimal, Decimal]:
    max_payroll = max(ZERO_MONEY, pre_tax_profit - social_company)
    if max_payroll == ZERO_MONEY:
        return ZERO_MONEY, ZERO_MONEY

    deduction_total = basic_deduction + social_personal + special_deduction
    salary_candidates: set[Decimal] = {ZERO_MONEY, max_payroll}
    for kink in _SALARY_TAXABLE_KINKS:
        cand = deduction_total + kink
        if ZERO_MONEY <= cand <= max_payroll:
            salary_candidates.add(cand)

    bonus_candidates: set[Decimal] = {ZERO_MONEY}
    for b in _ANNUAL_BONUS_KINKS:
        if ZERO_MONEY <= b <= max_payroll:
            bonus_candidates.add(b)

    pairs: set[tuple[Decimal, Decimal]] = set()
    for s in salary_candidates:
        for b in bonus_candidates:
            if s + b <= max_payroll:
                pairs.add((s, b))
        rem = max_payroll - s
        if rem >= ZERO_MONEY:
            pairs.add((s, rem))
    for b in bonus_candidates:
        rem_s = max_payroll - b
        if rem_s >= ZERO_MONEY:
            pairs.add((rem_s, b))

    # 小微 300 万临界点候选（防止 300 万以上全额按 25% 计征企税）
    if small_low_profit_eligible and max_payroll > _CIT_SMALL_LIMIT:
        needed_to_3m = max_payroll - _CIT_SMALL_LIMIT
        for b in bonus_candidates:
            s_for_cliff = needed_to_3m - b
            if ZERO_MONEY <= s_for_cliff <= max_payroll:
                pairs.add((s_for_cliff, b))
        for s in salary_candidates:
            b_for_cliff = needed_to_3m - s
            if ZERO_MONEY <= b_for_cliff <= max_payroll:
                pairs.add((s, b_for_cliff))

    best_pair = (ZERO_MONEY, ZERO_MONEY)
    best_tax: Decimal | None = None
    for s, b in sorted(pairs):
        evaluated = _eval_plan(
            code="TMP",
            label="TMP",
            annual_salary=s,
            annual_bonus=b,
            pre_tax_profit=pre_tax_profit,
            social_personal=social_personal,
            social_company=social_company,
            special_deduction=special_deduction,
            basic_deduction=basic_deduction,
            small_low_profit_eligible=small_low_profit_eligible,
        )
        t = evaluated["_total_tax_dec"]
        if best_tax is None or t < best_tax:
            best_tax = t
            best_pair = (s, b)
    return best_pair


def simulate_owner_compensation(
    *,
    pre_tax_profit_before_salary: Decimal,
    annual_social_security_personal: Decimal = ZERO_MONEY,
    annual_social_security_company: Decimal = ZERO_MONEY,
    annual_special_additional_deduction: Decimal = ZERO_MONEY,
    annual_basic_deduction: Decimal = Decimal("60000.00"),
    cit_small_low_profit_eligible: bool = True,
    custom_monthly_salary: Decimal | None = None,
    custom_annual_bonus: Decimal | None = None,
) -> dict[str, Any]:
    profit = max(ZERO_MONEY, to_money(pre_tax_profit_before_salary))
    ss_pers = max(ZERO_MONEY, to_money(annual_social_security_personal))
    ss_comp = max(ZERO_MONEY, to_money(annual_social_security_company))
    spec_ded = max(ZERO_MONEY, to_money(annual_special_additional_deduction))
    basic_ded = max(ZERO_MONEY, to_money(annual_basic_deduction))
    deduction_total = basic_ded + ss_pers + spec_ded
    max_payroll = max(ZERO_MONEY, profit - ss_comp)

    all_div = _eval_plan(
        code="ALL_DIVIDEND",
        label="不发工资全部分红",
        annual_salary=ZERO_MONEY,
        annual_bonus=ZERO_MONEY,
        pre_tax_profit=profit,
        social_personal=ss_pers,
        social_company=ss_comp,
        special_deduction=spec_ded,
        basic_deduction=basic_ded,
        small_low_profit_eligible=cit_small_low_profit_eligible,
    )
    tax_free_salary = min(max_payroll, deduction_total)
    tax_free_plan = _eval_plan(
        code="TAX_FREE_SALARY_PLUS_DIVIDEND",
        label="免税额发薪 + 剩余分红",
        annual_salary=tax_free_salary,
        annual_bonus=ZERO_MONEY,
        pre_tax_profit=profit,
        social_personal=ss_pers,
        social_company=ss_comp,
        special_deduction=spec_ded,
        basic_deduction=basic_ded,
        small_low_profit_eligible=cit_small_low_profit_eligible,
    )
    opt_s, opt_b = _find_optimal_split(
        pre_tax_profit=profit,
        social_personal=ss_pers,
        social_company=ss_comp,
        special_deduction=spec_ded,
        basic_deduction=basic_ded,
        small_low_profit_eligible=cit_small_low_profit_eligible,
    )
    opt_plan = _eval_plan(
        code="OPTIMAL_MIX",
        label="工资 + 年终奖 + 分红最优组合",
        annual_salary=opt_s,
        annual_bonus=opt_b,
        pre_tax_profit=profit,
        social_personal=ss_pers,
        social_company=ss_comp,
        special_deduction=spec_ded,
        basic_deduction=basic_ded,
        small_low_profit_eligible=cit_small_low_profit_eligible,
    )
    all_sal_bonus = min(max_payroll, Decimal("36000.00"))
    all_sal_salary = max(ZERO_MONEY, max_payroll - all_sal_bonus)
    all_salary_plan = _eval_plan(
        code="ALL_SALARY_AND_BONUS",
        label="全额工资 + 3.6万年终奖",
        annual_salary=all_sal_salary,
        annual_bonus=all_sal_bonus,
        pre_tax_profit=profit,
        social_personal=ss_pers,
        social_company=ss_comp,
        special_deduction=spec_ded,
        basic_deduction=basic_ded,
        small_low_profit_eligible=cit_small_low_profit_eligible,
    )

    plans = [all_div, tax_free_plan, opt_plan, all_salary_plan]
    if custom_monthly_salary is not None or custom_annual_bonus is not None:
        c_sal = max(ZERO_MONEY, to_money(custom_monthly_salary or ZERO_MONEY) * _TWELVE)
        c_bon = max(ZERO_MONEY, to_money(custom_annual_bonus or ZERO_MONEY))
        if c_sal + c_bon + ss_comp > profit:
            raise ValidationAppError(
                "自定义年薪、年终奖与公司社保合计不能超过预计年税前利润",
                error_code="CUSTOM_COMP_EXCEEDS_PROFIT",
            )
        plans.append(
            _eval_plan(
                code="CUSTOM",
                label="自定义方案",
                annual_salary=c_sal,
                annual_bonus=c_bon,
                pre_tax_profit=profit,
                social_personal=ss_pers,
                social_company=ss_comp,
                special_deduction=spec_ded,
                basic_deduction=basic_ded,
                small_low_profit_eligible=cit_small_low_profit_eligible,
            )
        )

    baseline_tax: Decimal = all_div["_total_tax_dec"]
    min_tax = min(p["_total_tax_dec"] for p in plans[:4])
    recommended = opt_plan if opt_plan["_total_tax_dec"] == min_tax else next(
        p for p in plans[:4] if p["_total_tax_dec"] == min_tax
    )
    recommended["is_recommended"] = True

    cleaned_plans: list[dict[str, Any]] = []
    for p in plans:
        saved = baseline_tax - p["_total_tax_dec"]
        p["saved_vs_all_dividend"] = _fmt(saved)
        p.pop("_total_tax_dec", None)
        cleaned_plans.append(p)

    summary = (
        f"推荐月薪 ¥{recommended['monthly_salary']}、年终奖 ¥{recommended['annual_bonus']}，"
        f"综合税负 ¥{recommended['total_tax']}（{recommended['effective_tax_rate_pct']}%），"
        f"较全部分红节省 ¥{recommended['saved_vs_all_dividend']}。"
    )
    return {
        "pre_tax_profit_before_salary": _fmt(profit),
        "deduction_total": _fmt(deduction_total),
        "cit_small_low_profit_eligible": cit_small_low_profit_eligible,
        "recommended_plan_code": recommended["plan_code"],
        "recommendation_summary": summary,
        "plans": cleaned_plans,
    }
