"""薪酬社保与个税累计预扣中心 Pydantic 请求/响应模型（严禁 float / bool）。"""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from finbox.core.money import to_money, to_rate

_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")


def _parse_money(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    amount = to_money(value)
    if amount < Decimal("0.00"):
        raise ValueError("金额不能为负数")
    return amount


def _parse_opt_money(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return _parse_money(value)


def _parse_rate(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("费率严禁使用 float 或 bool，请传入字符串或整数")
    rate = to_rate(value)
    if rate < Decimal("0.000000") or rate > Decimal("1.000000"):
        raise ValueError("社保/公积金费率必须在 [0, 1] 范围内")
    return rate


def _parse_opt_rate(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return _parse_rate(value)


def _validate_period(value: str) -> str:
    cleaned = value.strip()
    if not _PERIOD_RE.match(cleaned):
        raise ValueError("会计期间格式必须为 YYYY-MM（例如 2026-12）")
    return cleaned


class CreateEmployeeRequest(BaseModel):
    emp_code: str | None = Field(default=None, max_length=32)
    name: str = Field(..., min_length=1, max_length=64)
    id_type: str = Field(default="居民身份证", max_length=32)
    id_number: str = Field(..., min_length=6, max_length=64)
    phone: str = Field(default="", max_length=32)
    bank_name: str = Field(default="", max_length=64)
    bank_account_no: str = Field(default="", max_length=64)
    department_aux_id: uuid.UUID | None = None
    expense_account_code: str | None = Field(default=None, max_length=32)
    hire_date: date
    base_salary: Decimal = Decimal("0.00")
    post_allowance: Decimal = Decimal("0.00")
    social_security_base: Decimal = Decimal("0.00")
    housing_fund_base: Decimal = Decimal("0.00")
    pension_emp_rate: Decimal = Decimal("0.080000")
    medical_emp_rate: Decimal = Decimal("0.020000")
    unemployment_emp_rate: Decimal = Decimal("0.005000")
    housing_fund_emp_rate: Decimal = Decimal("0.070000")
    pension_co_rate: Decimal = Decimal("0.160000")
    medical_co_rate: Decimal = Decimal("0.090000")
    unemployment_co_rate: Decimal = Decimal("0.005000")
    injury_co_rate: Decimal = Decimal("0.002000")
    housing_fund_co_rate: Decimal = Decimal("0.070000")
    ded_child_edu: Decimal = Decimal("0.00")
    ded_continuing_edu: Decimal = Decimal("0.00")
    ded_housing_loan: Decimal = Decimal("0.00")
    ded_housing_rent: Decimal = Decimal("0.00")
    ded_elderly_care: Decimal = Decimal("0.00")
    ded_infant_care: Decimal = Decimal("0.00")
    ded_other: Decimal = Decimal("0.00")
    remark: str = Field(default="", max_length=500)

    @field_validator(
        "base_salary",
        "post_allowance",
        "social_security_base",
        "housing_fund_base",
        "ded_child_edu",
        "ded_continuing_edu",
        "ded_housing_loan",
        "ded_housing_rent",
        "ded_elderly_care",
        "ded_infant_care",
        "ded_other",
        mode="before",
    )
    @classmethod
    def _val_money(cls, v: Any) -> Decimal:
        return _parse_money(v)

    @field_validator(
        "pension_emp_rate",
        "medical_emp_rate",
        "unemployment_emp_rate",
        "housing_fund_emp_rate",
        "pension_co_rate",
        "medical_co_rate",
        "unemployment_co_rate",
        "injury_co_rate",
        "housing_fund_co_rate",
        mode="before",
    )
    @classmethod
    def _val_rate(cls, v: Any) -> Decimal:
        return _parse_rate(v)


class UpdateEmployeeRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    bank_name: str | None = Field(default=None, max_length=64)
    bank_account_no: str | None = Field(default=None, max_length=64)
    department_aux_id: uuid.UUID | None = None
    expense_account_code: str | None = Field(default=None, max_length=32)
    base_salary: Decimal | None = None
    post_allowance: Decimal | None = None
    social_security_base: Decimal | None = None
    housing_fund_base: Decimal | None = None
    pension_emp_rate: Decimal | None = None
    medical_emp_rate: Decimal | None = None
    unemployment_emp_rate: Decimal | None = None
    housing_fund_emp_rate: Decimal | None = None
    pension_co_rate: Decimal | None = None
    medical_co_rate: Decimal | None = None
    unemployment_co_rate: Decimal | None = None
    injury_co_rate: Decimal | None = None
    housing_fund_co_rate: Decimal | None = None
    ded_child_edu: Decimal | None = None
    ded_continuing_edu: Decimal | None = None
    ded_housing_loan: Decimal | None = None
    ded_housing_rent: Decimal | None = None
    ded_elderly_care: Decimal | None = None
    ded_infant_care: Decimal | None = None
    ded_other: Decimal | None = None
    remark: str | None = Field(default=None, max_length=500)

    @field_validator(
        "base_salary",
        "post_allowance",
        "social_security_base",
        "housing_fund_base",
        "ded_child_edu",
        "ded_continuing_edu",
        "ded_housing_loan",
        "ded_housing_rent",
        "ded_elderly_care",
        "ded_infant_care",
        "ded_other",
        mode="before",
    )
    @classmethod
    def _val_money(cls, v: Any) -> Decimal | None:
        return _parse_opt_money(v)

    @field_validator(
        "pension_emp_rate",
        "medical_emp_rate",
        "unemployment_emp_rate",
        "housing_fund_emp_rate",
        "pension_co_rate",
        "medical_co_rate",
        "unemployment_co_rate",
        "injury_co_rate",
        "housing_fund_co_rate",
        mode="before",
    )
    @classmethod
    def _val_rate(cls, v: Any) -> Decimal | None:
        return _parse_opt_rate(v)


class ResignEmployeeRequest(BaseModel):
    leave_date: date
    remark: str = Field(default="", max_length=500)


class EmployeeResponse(BaseModel):
    id: uuid.UUID
    emp_code: str
    name: str
    id_type: str
    id_number: str
    phone: str
    bank_name: str
    bank_account_no: str
    department_aux_id: uuid.UUID | None = None
    department_name: str | None = None
    employee_aux_id: uuid.UUID | None = None
    expense_account_code: str
    hire_date: date
    leave_date: date | None = None
    status: str
    base_salary: str
    post_allowance: str
    social_security_base: str
    housing_fund_base: str
    pension_emp_rate: str
    medical_emp_rate: str
    unemployment_emp_rate: str
    housing_fund_emp_rate: str
    pension_co_rate: str
    medical_co_rate: str
    unemployment_co_rate: str
    injury_co_rate: str
    housing_fund_co_rate: str
    ded_child_edu: str
    ded_continuing_edu: str
    ded_housing_loan: str
    ded_housing_rent: str
    ded_elderly_care: str
    ded_infant_care: str
    ded_other: str
    monthly_special_additional_total: str
    remark: str
    created_at: datetime


class GeneratePayrollRunRequest(BaseModel):
    period: str
    pay_date: date | None = None
    remark: str = Field(default="", max_length=500)

    @field_validator("period")
    @classmethod
    def _val_period(cls, v: str) -> str:
        return _validate_period(v)


class UpdatePayrollItemRequest(BaseModel):
    base_salary: Decimal | None = None
    post_allowance: Decimal | None = None
    bonus: Decimal | None = None
    overtime_pay: Decimal | None = None
    other_allowance: Decimal | None = None
    absence_deduction: Decimal | None = None
    ded_child_edu: Decimal | None = None
    ded_continuing_edu: Decimal | None = None
    ded_housing_loan: Decimal | None = None
    ded_housing_rent: Decimal | None = None
    ded_elderly_care: Decimal | None = None
    ded_infant_care: Decimal | None = None
    ded_other: Decimal | None = None
    remark: str | None = Field(default=None, max_length=300)

    @field_validator(
        "base_salary",
        "post_allowance",
        "bonus",
        "overtime_pay",
        "other_allowance",
        "absence_deduction",
        "ded_child_edu",
        "ded_continuing_edu",
        "ded_housing_loan",
        "ded_housing_rent",
        "ded_elderly_care",
        "ded_infant_care",
        "ded_other",
        mode="before",
    )
    @classmethod
    def _val_money(cls, v: Any) -> Decimal | None:
        return _parse_opt_money(v)


class GeneratePayrollVouchersRequest(BaseModel):
    mode: Literal["BOTH", "ACCRUAL", "PAYMENT"] = "BOTH"
    bank_account_code: str = Field(default="1002", max_length=32)
    voucher_date: date | None = None
    auto_post: bool = False


class PayrollItemResponse(BaseModel):
    id: uuid.UUID
    employee_id: uuid.UUID
    emp_code: str
    employee_name: str
    id_number: str
    department_name: str | None = None
    period: str
    tax_year: int
    base_salary: str
    post_allowance: str
    bonus: str
    overtime_pay: str
    other_allowance: str
    absence_deduction: str
    gross_pay: str
    emp_pension: str
    emp_medical: str
    emp_unemployment: str
    emp_housing_fund: str
    personal_social_security: str
    personal_housing_fund: str
    co_pension: str
    co_medical: str
    co_unemployment: str
    co_injury: str
    co_housing_fund: str
    company_social_security: str
    company_housing_fund: str
    ded_child_edu: str
    ded_continuing_edu: str
    ded_housing_loan: str
    ded_housing_rent: str
    ded_elderly_care: str
    ded_infant_care: str
    ded_other: str
    special_additional_deduction: str
    ytd_months: int
    ytd_gross_pay: str
    ytd_basic_deduction: str
    ytd_special_deduction: str
    ytd_special_additional_deduction: str
    ytd_other_deduction: str
    ytd_taxable_income: str
    tax_bracket_level: int
    tax_rate: str
    quick_deduction: str
    ytd_tax_payable: str
    ytd_tax_already_withheld: str
    current_iit: str
    net_pay: str
    remark: str


class PayrollRunSummaryItem(BaseModel):
    id: uuid.UUID
    period: str
    tax_year: int
    tax_month: int
    pay_date: date
    status: str
    employee_count: int
    total_gross_pay: str
    total_personal_social_security: str
    total_personal_housing_fund: str
    total_company_social_security: str
    total_company_housing_fund: str
    total_special_additional_deduction: str
    total_iit: str
    total_net_pay: str
    accrual_voucher_id: uuid.UUID | None = None
    accrual_voucher_no: str | None = None
    payment_voucher_id: uuid.UUID | None = None
    payment_voucher_no: str | None = None
    remark: str
    created_at: datetime


class PayrollRunDetailResponse(PayrollRunSummaryItem):
    items: list[PayrollItemResponse] = Field(default_factory=list)


class EmployeeYtdMonthRow(BaseModel):
    period: str
    gross_pay: str
    special_deduction: str
    special_additional_deduction: str
    ytd_months: int
    ytd_gross_pay: str
    ytd_basic_deduction: str
    ytd_special_deduction: str
    ytd_special_additional_deduction: str
    ytd_taxable_income: str
    tax_bracket_level: int
    tax_rate: str
    quick_deduction: str
    ytd_tax_payable: str
    ytd_tax_already_withheld: str
    current_iit: str
    net_pay: str


class EmployeeYtdLedgerResponse(BaseModel):
    employee_id: uuid.UUID
    emp_code: str
    name: str
    tax_year: int
    months: list[EmployeeYtdMonthRow]
