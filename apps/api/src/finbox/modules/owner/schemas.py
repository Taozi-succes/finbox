"""一人公司股东往来与个人垫付报销 Pydantic 模型（严禁浮点与布尔）。"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from finbox.core.money import to_money

OwnerTxTypeCode = Literal[
    "ADVANCE_EXPENSE",
    "REIMBURSEMENT",
    "OWNER_LOAN_IN",
    "OWNER_LOAN_OUT",
    "OWNER_REPAY_IN",
]

OwnerPaymentChannelCode = Literal[
    "PERSONAL_WECHAT",
    "PERSONAL_ALIPAY",
    "PERSONAL_CARD",
    "CORPORATE_BANK",
    "CASH",
]


def _parse_positive_money(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    amount = to_money(value)
    if amount <= Decimal("0.00"):
        raise ValueError("金额必须大于 0")
    return amount


def _parse_non_negative_money(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    amount = to_money(value)
    if amount < Decimal("0.00"):
        raise ValueError("金额不能为负数")
    return amount


class CreateOwnerTransactionRequest(BaseModel):
    tx_type: OwnerTxTypeCode
    tx_date: date
    amount: Decimal
    counterparty_name: str = Field(default="股东本人", min_length=1, max_length=64)
    expense_account_code: str | None = Field(default=None, max_length=32)
    bank_account_code: str = Field(default="1002", min_length=1, max_length=32)
    payment_channel: OwnerPaymentChannelCode = "PERSONAL_WECHAT"
    has_invoice: bool = False
    invoice_no: str = Field(default="", max_length=64)
    summary: str = Field(default="", max_length=255)
    generate_voucher: bool = False
    auto_post: bool = False

    @field_validator("amount", mode="before")
    @classmethod
    def _val_amount(cls, v: Any) -> Decimal:
        return _parse_positive_money(v)

    @field_validator("counterparty_name", "bank_account_code")
    @classmethod
    def _strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned


class GenerateOwnerVoucherRequest(BaseModel):
    auto_post: bool = False


class OwnerTransactionItem(BaseModel):
    id: uuid.UUID
    tx_type: str
    tx_date: date
    period: str
    counterparty_name: str
    expense_account_code: str | None
    expense_account_name: str | None
    bank_account_code: str
    amount: str
    payment_channel: str
    has_invoice: bool
    invoice_no: str
    summary: str
    status: str
    voucher_id: uuid.UUID | None
    voucher_no_display: str | None
    created_at: datetime


class OwnerSummaryMetrics(BaseModel):
    company_owes_owner: str
    owner_owes_company: str
    net_balance: str
    total_advances: str
    total_reimbursements: str
    total_loans_in: str
    total_loans_out: str
    total_repays_in: str
    unvouchered_count: int
    missing_invoice_count: int
    year_end_dividend_risk: bool
    risk_message: str
    ledger_2241_credit_balance: str
    ledger_1221_debit_balance: str


class OwnerLedgerResponse(BaseModel):
    summary: OwnerSummaryMetrics
    items: list[OwnerTransactionItem]


OwnerCapitalMethodCode = Literal["MONETARY", "INTANGIBLE", "EQUIPMENT", "OTHER"]


class UpdateOwnerCapitalProfileRequest(BaseModel):
    subscribed_capital: Decimal
    established_date: date | None = None
    paid_in_deadline: date | None = None
    shareholder_name: str = Field(default="股东本人", min_length=1, max_length=64)
    note: str = Field(default="", max_length=500)

    @field_validator("subscribed_capital", mode="before")
    @classmethod
    def _val_subscribed(cls, v: Any) -> Decimal:
        return _parse_non_negative_money(v)

    @field_validator("shareholder_name")
    @classmethod
    def _strip_sh(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("股东名称不能为空")
        return cleaned


class CreateOwnerCapitalContributionRequest(BaseModel):
    contribution_date: date
    amount: Decimal
    shareholder_name: str = Field(default="股东本人", min_length=1, max_length=64)
    method: OwnerCapitalMethodCode = "MONETARY"
    bank_account_code: str = Field(default="1002", min_length=1, max_length=32)
    bank_receipt_no: str = Field(default="", max_length=64)
    summary: str = Field(default="", max_length=255)
    generate_voucher: bool = True
    auto_post: bool = False
    record_stamp_duty: bool = True

    @field_validator("amount", mode="before")
    @classmethod
    def _val_contrib_amount(cls, v: Any) -> Decimal:
        return _parse_positive_money(v)

    @field_validator("shareholder_name", "bank_account_code")
    @classmethod
    def _strip_contrib_req(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned


class OwnerCapitalProfileItem(BaseModel):
    subscribed_capital: str
    established_date: date | None
    paid_in_deadline: date | None
    shareholder_name: str
    note: str


class OwnerCapitalSummaryMetrics(BaseModel):
    subscribed_capital: str
    paid_in_total: str
    remaining_capital: str
    completion_ratio_pct: str
    days_to_deadline: int | None
    is_overdue: bool
    equity_account_code: str
    ledger_equity_credit_balance: str
    contribution_count: int
    unvouchered_count: int


class OwnerCapitalContributionItem(BaseModel):
    id: uuid.UUID
    contribution_date: date
    period: str
    shareholder_name: str
    method: str
    amount: str
    bank_account_code: str
    bank_receipt_no: str
    summary: str
    status: str
    voucher_id: uuid.UUID | None
    voucher_no_display: str | None
    stamp_duty_entry_id: uuid.UUID | None
    created_at: datetime


class OwnerCapitalResponse(BaseModel):
    profile: OwnerCapitalProfileItem
    summary: OwnerCapitalSummaryMetrics
    contributions: list[OwnerCapitalContributionItem]
