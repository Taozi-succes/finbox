"""中国居民工资薪金累计预扣法个税引擎与五险一金精确拆算（全链路 Decimal）。"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.money import ZERO_MONEY, to_money, to_rate
from finbox.core.scope import bypass_scope
from finbox.models.tax import TaxPolicyVersion


@dataclass(frozen=True, slots=True)
class IitBracket:
    level: int
    max_income: Decimal | None
    rate: Decimal
    quick_deduction: Decimal


DEFAULT_IIT_MONTHLY_BASIC_DEDUCTION = Decimal("5000.00")
DEFAULT_IIT_BRACKETS: tuple[IitBracket, ...] = (
    IitBracket(1, Decimal("36000.00"), Decimal("0.030000"), Decimal("0.00")),
    IitBracket(2, Decimal("144000.00"), Decimal("0.100000"), Decimal("2520.00")),
    IitBracket(3, Decimal("300000.00"), Decimal("0.200000"), Decimal("16920.00")),
    IitBracket(4, Decimal("420000.00"), Decimal("0.250000"), Decimal("31920.00")),
    IitBracket(5, Decimal("660000.00"), Decimal("0.300000"), Decimal("52920.00")),
    IitBracket(6, Decimal("960000.00"), Decimal("0.350000"), Decimal("85920.00")),
    IitBracket(7, None, Decimal("0.450000"), Decimal("181920.00")),
)


@dataclass(frozen=True, slots=True)
class SocialSecurityBreakdown:
    emp_pension: Decimal
    emp_medical: Decimal
    emp_unemployment: Decimal
    emp_housing_fund: Decimal
    personal_social_security: Decimal
    personal_housing_fund: Decimal
    co_pension: Decimal
    co_medical: Decimal
    co_unemployment: Decimal
    co_injury: Decimal
    co_housing_fund: Decimal
    company_social_security: Decimal
    company_housing_fund: Decimal


@dataclass(frozen=True, slots=True)
class IitCalcResult:
    ytd_months: int
    ytd_gross_pay: Decimal
    ytd_basic_deduction: Decimal
    ytd_special_deduction: Decimal
    ytd_special_additional_deduction: Decimal
    ytd_other_deduction: Decimal
    ytd_taxable_income: Decimal
    tax_bracket_level: int
    tax_rate: Decimal
    quick_deduction: Decimal
    ytd_tax_payable: Decimal
    ytd_tax_already_withheld: Decimal
    current_iit: Decimal


async def load_iit_policy(
    db: AsyncSession,
) -> tuple[Decimal, tuple[IitBracket, ...]]:
    """读取库中生效的 IIT_SALARY 政策版本，缺失时回退至现行国家七级标准表。"""
    with bypass_scope():
        policy = (
            await db.execute(
                select(TaxPolicyVersion)
                .where(
                    TaxPolicyVersion.policy_code == "IIT_SALARY",
                    TaxPolicyVersion.is_active.is_(True),
                )
                .order_by(TaxPolicyVersion.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    if policy is None or not policy.rules:
        return DEFAULT_IIT_MONTHLY_BASIC_DEDUCTION, DEFAULT_IIT_BRACKETS
    rules = policy.rules
    monthly_basic = to_money(
        rules.get("monthly_basic_deduction", str(DEFAULT_IIT_MONTHLY_BASIC_DEDUCTION))
    )
    raw_brackets = rules.get("brackets") or []
    if not raw_brackets:
        return monthly_basic, DEFAULT_IIT_BRACKETS
    parsed: list[IitBracket] = []
    for item in raw_brackets:
        max_inc = item.get("max_income")
        parsed.append(
            IitBracket(
                level=int(item["level"]),
                max_income=to_money(max_inc) if max_inc is not None else None,
                rate=to_rate(item["rate"]),
                quick_deduction=to_money(item["quick_deduction"]),
            )
        )
    parsed.sort(key=lambda b: b.level)
    return monthly_basic, tuple(parsed)


def compute_social_security_and_hf(
    *,
    social_security_base: Decimal,
    housing_fund_base: Decimal,
    pension_emp_rate: Decimal,
    medical_emp_rate: Decimal,
    unemployment_emp_rate: Decimal,
    housing_fund_emp_rate: Decimal,
    pension_co_rate: Decimal,
    medical_co_rate: Decimal,
    unemployment_co_rate: Decimal,
    injury_co_rate: Decimal,
    housing_fund_co_rate: Decimal,
) -> SocialSecurityBreakdown:
    """精确到分拆算个人与单位五险一金。"""
    ss_base = to_money(social_security_base)
    hf_base = to_money(housing_fund_base)

    emp_pension = to_money(ss_base * pension_emp_rate)
    emp_medical = to_money(ss_base * medical_emp_rate)
    emp_unemp = to_money(ss_base * unemployment_emp_rate)
    emp_hf = to_money(hf_base * housing_fund_emp_rate)
    personal_ss = emp_pension + emp_medical + emp_unemp

    co_pension = to_money(ss_base * pension_co_rate)
    co_medical = to_money(ss_base * medical_co_rate)
    co_unemp = to_money(ss_base * unemployment_co_rate)
    co_injury = to_money(ss_base * injury_co_rate)
    co_hf = to_money(hf_base * housing_fund_co_rate)
    company_ss = co_pension + co_medical + co_unemp + co_injury

    return SocialSecurityBreakdown(
        emp_pension=emp_pension,
        emp_medical=emp_medical,
        emp_unemployment=emp_unemp,
        emp_housing_fund=emp_hf,
        personal_social_security=personal_ss,
        personal_housing_fund=emp_hf,
        co_pension=co_pension,
        co_medical=co_medical,
        co_unemployment=co_unemp,
        co_injury=co_injury,
        co_housing_fund=co_hf,
        company_social_security=company_ss,
        company_housing_fund=co_hf,
    )


def compute_ytd_months(
    *,
    hire_date: date,
    leave_date: date | None,
    tax_year: int,
    tax_month: int,
) -> int:
    """计算员工在本纳税年度截至当前月的可计税累计减除月数（处理年中入职与离职）。"""
    start_month = hire_date.month if hire_date.year == tax_year else 1
    end_month = (
        min(tax_month, leave_date.month)
        if (leave_date is not None and leave_date.year == tax_year)
        else tax_month
    )
    return max(1, min(12, end_month - start_month + 1))


def match_iit_bracket(
    ytd_taxable_income: Decimal,
    brackets: tuple[IitBracket, ...] = DEFAULT_IIT_BRACKETS,
) -> IitBracket:
    """匹配累计预扣七级超额累进税率表档位。"""
    for br in brackets:
        if br.max_income is None or ytd_taxable_income <= br.max_income:
            return br
    return brackets[-1]


def calculate_cumulative_iit(
    *,
    ytd_months: int,
    prev_gross_pay: Decimal,
    prev_special_deduction: Decimal,
    prev_special_additional_deduction: Decimal,
    prev_other_deduction: Decimal,
    prev_tax_withheld: Decimal,
    current_gross_pay: Decimal,
    current_special_deduction: Decimal,
    current_special_additional_deduction: Decimal,
    current_other_deduction: Decimal = ZERO_MONEY,
    monthly_basic_deduction: Decimal = DEFAULT_IIT_MONTHLY_BASIC_DEDUCTION,
    brackets: tuple[IitBracket, ...] = DEFAULT_IIT_BRACKETS,
) -> IitCalcResult:
    """执行居民个人工资薪金累计预扣预缴个税计算（当期差额为负时不退税，置 0.00）。"""
    months = max(1, min(12, ytd_months))
    ytd_gross = to_money(prev_gross_pay) + to_money(current_gross_pay)
    ytd_basic = to_money(monthly_basic_deduction * Decimal(months))
    ytd_special = to_money(prev_special_deduction) + to_money(current_special_deduction)
    ytd_special_add = to_money(prev_special_additional_deduction) + to_money(
        current_special_additional_deduction
    )
    ytd_other = to_money(prev_other_deduction) + to_money(current_other_deduction)

    raw_taxable = ytd_gross - ytd_basic - ytd_special - ytd_special_add - ytd_other
    ytd_taxable = raw_taxable if raw_taxable > ZERO_MONEY else ZERO_MONEY

    br = match_iit_bracket(ytd_taxable, brackets)
    raw_payable = to_money(ytd_taxable * br.rate - br.quick_deduction)
    ytd_tax_payable = raw_payable if raw_payable > ZERO_MONEY else ZERO_MONEY

    prev_tax = to_money(prev_tax_withheld)
    diff = ytd_tax_payable - prev_tax
    current_iit = diff if diff > ZERO_MONEY else ZERO_MONEY

    return IitCalcResult(
        ytd_months=months,
        ytd_gross_pay=ytd_gross,
        ytd_basic_deduction=ytd_basic,
        ytd_special_deduction=ytd_special,
        ytd_special_additional_deduction=ytd_special_add,
        ytd_other_deduction=ytd_other,
        ytd_taxable_income=ytd_taxable,
        tax_bracket_level=br.level,
        tax_rate=br.rate,
        quick_deduction=br.quick_deduction,
        ytd_tax_payable=ytd_tax_payable,
        ytd_tax_already_withheld=prev_tax,
        current_iit=current_iit,
    )
