"""Phase 7 税务核算、申报底稿、调账台账、印花税与风控体检 Pydantic 模型（严禁浮点与布尔）。"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from finbox.core.money import to_money, to_rate

CityTierCode = Literal["URBAN", "COUNTY", "OTHER"]
CitRateModeCode = Literal["SMALL_LOW_PROFIT", "HIGH_TECH", "STANDARD"]
CitFilingFreqCode = Literal["QUARTERLY", "MONTHLY"]
CitAdjCategoryCode = Literal["ADD_BACK", "DEDUCTION", "LOSS_CARRYFORWARD"]
PropertyTaxKindCode = Literal["STAMP_DUTY", "PROPERTY_TAX", "LAND_USE_TAX", "VEHICLE_VESSEL_TAX"]
TaxVoucherModeCode = Literal["BOTH", "ACCRUAL", "PAYMENT"]


def _parse_money(value: Any, *, allow_zero: bool = True) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    amount = to_money(value)
    if amount < Decimal("0.00"):
        raise ValueError("金额不能为负数")
    if not allow_zero and amount == Decimal("0.00"):
        raise ValueError("金额必须大于 0")
    return amount


def _parse_opt_money(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return _parse_money(value)


def _parse_rate(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("税率严禁使用 float 或 bool，请传入字符串或整数")
    rate = to_rate(value)
    if rate < Decimal("0.000000") or rate > Decimal("1.000000"):
        raise ValueError("税率/比例必须在 [0, 1] 范围内")
    return rate


def _parse_opt_rate(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return _parse_rate(value)


class BookTaxProfileResponse(BaseModel):
    id: uuid.UUID
    book_id: uuid.UUID
    city_tier: str
    use_preferential_vat_rate: bool
    surtax_reduction_eligible: bool
    cit_rate_mode: str
    cit_filing_frequency: str
    employee_count_override: int | None
    total_assets_override: str | None
    industry_vat_burden_min: str
    industry_vat_burden_max: str
    large_balance_threshold: str
    default_bank_account_code: str
    remark: str
    updated_at: datetime


class UpdateBookTaxProfileRequest(BaseModel):
    city_tier: CityTierCode | None = None
    use_preferential_vat_rate: bool | None = None
    surtax_reduction_eligible: bool | None = None
    cit_rate_mode: CitRateModeCode | None = None
    cit_filing_frequency: CitFilingFreqCode | None = None
    employee_count_override: int | None = Field(default=None, ge=0, le=1000000)
    total_assets_override: Decimal | None = None
    industry_vat_burden_min: Decimal | None = None
    industry_vat_burden_max: Decimal | None = None
    large_balance_threshold: Decimal | None = None
    default_bank_account_code: str | None = Field(default=None, max_length=32)
    remark: str | None = Field(default=None, max_length=500)

    @field_validator("total_assets_override", "large_balance_threshold", mode="before")
    @classmethod
    def _val_opt_money(cls, v: Any) -> Decimal | None:
        return _parse_opt_money(v)

    @field_validator("industry_vat_burden_min", "industry_vat_burden_max", mode="before")
    @classmethod
    def _val_opt_rate(cls, v: Any) -> Decimal | None:
        return _parse_opt_rate(v)


class VatCalculateRequest(BaseModel):
    period_key: str = Field(..., min_length=7, max_length=7)
    special_invoice_sales: Decimal | None = None
    normal_invoice_sales: Decimal | None = None
    uninvoiced_sales: Decimal | None = None
    output_vat: Decimal | None = None
    input_vat: Decimal | None = None
    input_tax_transfer_out: Decimal | None = None
    simplified_vat: Decimal | None = None
    prior_credit_carryforward: Decimal | None = None
    vat_tax_reduction: Decimal | None = None
    vat_prepaid: Decimal | None = None
    remark: str = Field(default="", max_length=500)

    @field_validator(
        "special_invoice_sales",
        "normal_invoice_sales",
        "uninvoiced_sales",
        "output_vat",
        "input_vat",
        "input_tax_transfer_out",
        "simplified_vat",
        "prior_credit_carryforward",
        "vat_tax_reduction",
        "vat_prepaid",
        mode="before",
    )
    @classmethod
    def _val_money(cls, v: Any) -> Decimal | None:
        return _parse_opt_money(v)


class CitCalculateRequest(BaseModel):
    period_key: str = Field(..., min_length=7, max_length=7)
    ytd_revenue: Decimal | None = None
    ytd_cost: Decimal | None = None
    ytd_book_profit: Decimal | None = None
    ytd_prior_prepaid: Decimal | None = None
    employee_count: int | None = Field(default=None, ge=0, le=1000000)
    total_assets: Decimal | None = None
    remark: str = Field(default="", max_length=500)

    @field_validator("ytd_revenue", "ytd_cost", "ytd_prior_prepaid", "total_assets", mode="before")
    @classmethod
    def _val_non_neg(cls, v: Any) -> Decimal | None:
        return _parse_opt_money(v)

    @field_validator("ytd_book_profit", mode="before")
    @classmethod
    def _val_signed_profit(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        if isinstance(v, (bool, float)):
            raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
        return to_money(v)


class TaxFilingSummaryItem(BaseModel):
    id: uuid.UUID
    tax_type: str
    period_key: str
    period_start: str
    period_end: str
    tax_year: int
    filing_frequency: str
    status: str
    due_date: date
    taxable_base: str
    exempt_amount: str
    tax_payable: str
    surtax_payable: str
    tax_reduction: str
    credit_carryforward: str
    total_tax_due: str
    accrual_voucher_id: uuid.UUID | None
    accrual_voucher_no: str | None
    payment_voucher_id: uuid.UUID | None
    payment_voucher_no: str | None
    filed_receipt_no: str
    remark: str
    created_at: datetime
    updated_at: datetime


class TaxFilingDetailResponse(TaxFilingSummaryItem):
    policy_snapshot: dict[str, Any]
    input_overrides: dict[str, Any]
    calc_breakdown: dict[str, Any]
    confirmed_at: datetime | None
    filed_at: datetime | None


class MarkTaxFilingFiledRequest(BaseModel):
    receipt_no: str = Field(default="", max_length=64)
    lock_tax_period: bool = False
    remark: str = Field(default="", max_length=500)


class GenerateTaxVouchersRequest(BaseModel):
    mode: TaxVoucherModeCode = "BOTH"
    voucher_date: date | None = None
    bank_account_code: str = Field(default="1002", max_length=32)
    auto_post: bool = False


class CreateCitAdjustmentRequest(BaseModel):
    tax_year: int = Field(..., ge=2000, le=2100)
    period_key: str = Field(..., min_length=7, max_length=7)
    category: CitAdjCategoryCode
    item_code: str = Field(..., min_length=1, max_length=32)
    item_name: str = Field(..., min_length=1, max_length=128)
    book_amount: Decimal = Decimal("0.00")
    tax_allowed_amount: Decimal = Decimal("0.00")
    adjustment_amount: Decimal | None = None
    legal_basis: str = Field(default="", max_length=255)
    remark: str = Field(default="", max_length=500)

    @field_validator("book_amount", "tax_allowed_amount", mode="before")
    @classmethod
    def _val_req_money(cls, v: Any) -> Decimal:
        return _parse_money(v)

    @field_validator("adjustment_amount", mode="before")
    @classmethod
    def _val_opt_adj(cls, v: Any) -> Decimal | None:
        return _parse_opt_money(v)


class CitAdjustmentResponse(BaseModel):
    id: uuid.UUID
    tax_year: int
    period_key: str
    category: str
    item_code: str
    item_name: str
    book_amount: str
    tax_allowed_amount: str
    adjustment_amount: str
    legal_basis: str
    remark: str
    created_at: datetime


class CreateStampDutyEntryRequest(BaseModel):
    tax_kind: PropertyTaxKindCode = "STAMP_DUTY"
    tax_item_code: str = Field(..., min_length=1, max_length=32)
    tax_item_name: str | None = Field(default=None, max_length=128)
    contract_no: str = Field(default="", max_length=64)
    counterparty_name: str = Field(default="", max_length=128)
    sign_date: date
    taxable_amount: Decimal
    tax_rate: Decimal | None = None
    apply_six_taxes_reduction: bool | None = None
    remark: str = Field(default="", max_length=500)

    @field_validator("taxable_amount", mode="before")
    @classmethod
    def _val_taxable(cls, v: Any) -> Decimal:
        return _parse_money(v, allow_zero=False)

    @field_validator("tax_rate", mode="before")
    @classmethod
    def _val_rate(cls, v: Any) -> Decimal | None:
        return _parse_opt_rate(v)


class StampDutyEntryResponse(BaseModel):
    id: uuid.UUID
    tax_kind: str
    tax_item_code: str
    tax_item_name: str
    contract_no: str
    counterparty_name: str
    sign_date: date
    period: str
    taxable_amount: str
    tax_rate: str
    gross_tax: str
    reduction_rate: str
    reduction_amount: str
    net_tax: str
    voucher_id: uuid.UUID | None
    voucher_no: str | None
    remark: str
    created_at: datetime


class StampDutyListResponse(BaseModel):
    total_taxable_amount: str
    total_gross_tax: str
    total_reduction_amount: str
    total_net_tax: str
    items: list[StampDutyEntryResponse]


class GenerateStampDutyVoucherRequest(BaseModel):
    entry_ids: list[uuid.UUID] = Field(..., min_length=1)
    voucher_date: date | None = None
    auto_post: bool = False


class TaxCalendarItem(BaseModel):
    tax_type: str
    tax_label: str
    period_key: str
    due_date: date
    days_remaining: int
    status: str
    filing_id: uuid.UUID | None
    total_tax_due: str


class TaxCalendarResponse(BaseModel):
    year: int
    as_of: date
    upcoming_count: int
    overdue_count: int
    items: list[TaxCalendarItem]


class TaxHealthScanRequest(BaseModel):
    period: str = Field(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")


class TaxHealthFinding(BaseModel):
    check_code: str
    title: str
    severity: Literal["PASS", "WARN", "HIGH"]
    current_value: str
    threshold: str
    detail: str
    suggestion: str


class TaxHealthScanSummaryItem(BaseModel):
    id: uuid.UUID
    period: str
    score: int
    risk_level: str
    total_checks: int
    passed_count: int
    warn_count: int
    high_risk_count: int
    created_at: datetime


class TaxHealthScanDetailResponse(TaxHealthScanSummaryItem):
    metrics: dict[str, Any]
    findings: list[TaxHealthFinding]


class TaxVoucherSourceSummary(BaseModel):
    source_kind: Literal["TAX_FILING", "STAMP_DUTY"]
    source_id: uuid.UUID
    title: str
    subtitle: str
    period_key: str


class ETaxCopyRow(BaseModel):
    row_no: str
    label: str
    value: str
    hint: str = ""


class TaxFilingGuideItem(BaseModel):
    item_code: str
    title: str
    portal_name: str
    period_key: str
    due_date: date
    days_remaining: int
    is_required: bool
    recommended_zero_filing: bool
    estimated_tax_due: str
    is_completed: bool
    is_zero_filing: bool
    receipt_no: str
    note: str
    completed_at: datetime | None
    step_guide: str
    copy_rows: list[ETaxCopyRow]


class TaxFilingGuideResponse(BaseModel):
    period: str
    quarter_key: str
    due_date: date
    days_remaining: int
    taxpayer_type: str
    accounting_standard: str
    completed_count: int
    total_required_count: int
    all_zero_recommended: bool
    estimated_total_tax: str
    items: list[TaxFilingGuideItem]


TaxChecklistItemCode = Literal[
    "IIT_MONTHLY",
    "VAT_PERIOD",
    "CIT_PERIOD",
    "FIN_STATEMENTS",
    "STAMP_DUTY",
    "ANNUAL_AIC_REPORT",
    "ANNUAL_CIT_RECON",
]


class UpdateTaxChecklistRequest(BaseModel):
    period: str = Field(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    item_code: TaxChecklistItemCode
    is_completed: bool
    is_zero_filing: bool = False
    receipt_no: str = Field(default="", max_length=64)
    note: str = Field(default="", max_length=500)


class OwnerCompensationSimRequest(BaseModel):
    pre_tax_profit_before_salary: Decimal
    annual_social_security_personal: Decimal = Decimal("0.00")
    annual_social_security_company: Decimal = Decimal("0.00")
    annual_special_additional_deduction: Decimal = Decimal("0.00")
    annual_basic_deduction: Decimal = Decimal("60000.00")
    cit_small_low_profit_eligible: bool = True
    custom_monthly_salary: Decimal | None = None
    custom_annual_bonus: Decimal | None = None

    @field_validator(
        "pre_tax_profit_before_salary",
        "annual_social_security_personal",
        "annual_social_security_company",
        "annual_special_additional_deduction",
        "annual_basic_deduction",
        mode="before",
    )
    @classmethod
    def _val_non_neg(cls, v: Any) -> Decimal:
        return _parse_money(v, allow_zero=True)

    @field_validator("custom_monthly_salary", "custom_annual_bonus", mode="before")
    @classmethod
    def _val_opt_non_neg(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_money(v, allow_zero=True)


class OwnerCompensationPlanItem(BaseModel):
    plan_code: str
    plan_label: str
    monthly_salary: str
    annual_salary: str
    annual_bonus: str
    company_taxable_profit: str
    cit_tax: str
    distributable_dividend: str
    dividend_iit: str
    salary_iit: str
    bonus_iit: str
    total_tax: str
    net_to_owner: str
    effective_tax_rate_pct: str
    saved_vs_all_dividend: str
    is_recommended: bool


class OwnerCompensationSimResponse(BaseModel):
    pre_tax_profit_before_salary: str
    deduction_total: str
    cit_small_low_profit_eligible: bool
    recommended_plan_code: str
    recommendation_summary: str
    plans: list[OwnerCompensationPlanItem]
