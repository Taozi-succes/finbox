"""不可变复式记账总账、凭证、附件、锁账与期末结转 Pydantic 模型。"""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from finbox.core.money import to_money, to_quantity, to_rate

_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_ALLOWED_AUX_TYPES = {"CUSTOMER", "SUPPLIER", "DEPARTMENT", "PROJECT", "EMPLOYEE"}

LockModuleCode = Literal["ALL", "LEDGER", "INVOICE", "BANKING", "PAYROLL", "ASSET", "TAX"]


def _parse_money_field(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    amount = to_money(value)
    if amount < Decimal("0.00"):
        raise ValueError("金额不能为负数")
    return amount


def _parse_optional_quantity(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, (bool, float)):
        raise ValueError("数量严禁使用 float 或 bool，请传入字符串或整数")
    qty = to_quantity(value)
    if qty < Decimal("0.0000"):
        raise ValueError("数量不能为负数")
    return qty


def _parse_optional_rate(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, (bool, float)):
        raise ValueError("单价严禁使用 float 或 bool，请传入字符串或整数")
    price = to_rate(value)
    if price < Decimal("0.000000"):
        raise ValueError("单价不能为负数")
    return price


def _validate_period_str(value: str) -> str:
    cleaned = value.strip()
    if not _PERIOD_RE.match(cleaned):
        raise ValueError("会计期间格式必须为 YYYY-MM（例如 2026-12）")
    return cleaned


class VoucherLineInput(BaseModel):
    account_id: uuid.UUID
    summary: str = Field(default="", max_length=500)
    debit_amount: Decimal = Field(default=Decimal("0.00"))
    credit_amount: Decimal = Field(default=Decimal("0.00"))
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    aux_items: dict[str, uuid.UUID] = Field(default_factory=dict)

    @field_validator("debit_amount", "credit_amount", mode="before")
    @classmethod
    def _coerce_money(cls, v: Any) -> Decimal:
        return _parse_money_field(v)

    @field_validator("quantity", mode="before")
    @classmethod
    def _coerce_qty(cls, v: Any) -> Decimal | None:
        return _parse_optional_quantity(v)

    @field_validator("unit_price", mode="before")
    @classmethod
    def _coerce_price(cls, v: Any) -> Decimal | None:
        return _parse_optional_rate(v)

    @field_validator("aux_items")
    @classmethod
    def _validate_aux_keys(cls, v: dict[str, uuid.UUID]) -> dict[str, uuid.UUID]:
        normalized: dict[str, uuid.UUID] = {}
        for k, item_id in v.items():
            key = k.strip().upper()
            if key not in _ALLOWED_AUX_TYPES:
                raise ValueError(f"不支持的辅助核算维度：{k}")
            normalized[key] = item_id
        return normalized


class _VoucherBaseRequest(BaseModel):
    voucher_date: date
    period: str | None = None
    voucher_word: str = Field(default="记", min_length=1, max_length=8)
    voucher_no: int | None = Field(default=None, ge=1)
    summary: str = Field(default="", max_length=500)
    attachment_count: int = Field(default=0, ge=0, le=9999)
    lines: list[VoucherLineInput] = Field(min_length=2, max_length=500)

    @field_validator("voucher_word")
    @classmethod
    def _clean_word(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("凭证字不能为空")
        return cleaned

    @field_validator("period")
    @classmethod
    def _clean_period(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_period_str(v)

    @model_validator(mode="after")
    def _sync_and_validate_period(self) -> "_VoucherBaseRequest":
        derived = self.voucher_date.strftime("%Y-%m")
        if self.period is None:
            self.period = derived
        elif self.period != derived:
            raise ValueError(
                f"凭证期间（{self.period}）必须与凭证日期所在月份（{derived}）一致"
            )
        return self


class CreateVoucherRequest(_VoucherBaseRequest):
    pass


class UpdateVoucherRequest(_VoucherBaseRequest):
    pass


class ReverseVoucherRequest(BaseModel):
    target_period: str | None = None
    voucher_date: date | None = None
    reason: str = Field(default="", max_length=300)
    auto_post: bool = True

    @field_validator("target_period")
    @classmethod
    def _clean_period(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_period_str(v)


class RenumberVouchersRequest(BaseModel):
    period: str
    voucher_word: str = Field(default="记", min_length=1, max_length=8)
    sort_by: Literal["voucher_date", "voucher_no"] = "voucher_date"

    @field_validator("period")
    @classmethod
    def _clean_period(cls, v: str) -> str:
        return _validate_period_str(v)

    @field_validator("voucher_word")
    @classmethod
    def _clean_word(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("凭证字不能为空")
        return cleaned


class BatchVoucherActionRequest(BaseModel):
    voucher_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class BatchPrintRequest(BaseModel):
    voucher_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    format: Literal["pdf", "html"] = "pdf"


class VoucherAuxDisplay(BaseModel):
    aux_type: str
    id: str
    code: str
    name: str


class VoucherLineResponse(BaseModel):
    id: uuid.UUID
    line_no: int
    account_id: uuid.UUID
    account_code: str
    account_name: str
    summary: str
    debit_amount: str
    credit_amount: str
    quantity: str | None = None
    unit_price: str | None = None
    aux_items: dict[str, str]
    aux_display: list[VoucherAuxDisplay] = Field(default_factory=list)


class VoucherAttachmentResponse(BaseModel):
    id: uuid.UUID
    voucher_id: uuid.UUID
    file_name: str
    content_type: str
    file_size: int
    sha256: str
    uploaded_by: uuid.UUID | None = None
    created_at: datetime


class VoucherSummaryItem(BaseModel):
    id: uuid.UUID
    period: str
    voucher_word: str
    voucher_no: int
    voucher_no_display: str
    voucher_date: date
    summary: str
    attachment_count: int
    status: str
    is_reversed: bool
    reversal_of_id: uuid.UUID | None = None
    source_type: str
    total_debit: str
    total_credit: str
    line_count: int
    created_by_name: str | None = None
    approved_by_name: str | None = None
    posted_by_name: str | None = None
    created_at: datetime
    posted_at: datetime | None = None


class VoucherDetailResponse(VoucherSummaryItem):
    source_id: uuid.UUID | None = None
    total_debit_upper: str
    created_by: uuid.UUID | None = None
    approved_by: uuid.UUID | None = None
    approved_at: datetime | None = None
    posted_by: uuid.UUID | None = None
    updated_at: datetime
    lines: list[VoucherLineResponse]
    attachments: list[VoucherAttachmentResponse] = Field(default_factory=list)


class VoucherListPageResponse(BaseModel):
    total: int
    limit: int
    offset: int
    sum_debit: str
    sum_credit: str
    items: list[VoucherSummaryItem]


class RenumberResponse(BaseModel):
    period: str
    voucher_word: str
    total_vouchers: int
    renumbered_count: int
    mappings: list[dict[str, Any]]


class SummarySuggestionItem(BaseModel):
    text: str
    source: Literal["HISTORY", "PRESET"]
    count: int = 0


class FiscalPeriodResponse(BaseModel):
    id: uuid.UUID
    period: str
    year: int
    month: int
    status: str
    closed_at: datetime | None = None
    closed_by: uuid.UUID | None = None
    total_vouchers: int = 0
    draft_count: int = 0
    approved_count: int = 0
    posted_count: int = 0
    is_current: bool = False


class PeriodBalanceRowResponse(BaseModel):
    account_id: uuid.UUID
    code: str
    name: str
    category: str
    normal_balance: str
    aux_hash: str
    aux_snapshot: dict[str, Any]
    opening_debit: str
    opening_credit: str
    period_debit: str
    period_credit: str
    ending_debit: str
    ending_credit: str
    ytd_debit: str
    ytd_credit: str


class PeriodBalancesResponse(BaseModel):
    period: str
    total_opening_debit: str
    total_opening_credit: str
    total_period_debit: str
    total_period_credit: str
    total_ending_debit: str
    total_ending_credit: str
    is_opening_balanced: bool
    is_period_balanced: bool
    is_ending_balanced: bool
    rows: list[PeriodBalanceRowResponse]


class ClosingCheckItem(BaseModel):
    code: str
    label: str
    severity: Literal["BLOCKER", "WARNING"]
    passed: bool
    message: str


class PnlTransferPreview(BaseModel):
    is_year_end: bool
    revenue_total: str
    expense_total: str
    net_profit: str
    pnl_account_count: int
    prior_year_adj_amount: str = "0.00"
    year_end_profit_to_transfer: str = "0.00"
    appropriation_to_transfer: str = "0.00"
    profit_account_code: str
    profit_account_name: str
    retained_account_code: str
    retained_account_name: str


class ClosingPreviewResponse(BaseModel):
    period: str
    next_period: str
    period_status: str
    can_close: bool
    checks: list[ClosingCheckItem]
    pnl_preview: PnlTransferPreview


class ClosePeriodRequest(BaseModel):
    note: str = Field(default="", max_length=300)


class ClosePeriodResponse(BaseModel):
    closed_period: str
    next_period: str
    closing_voucher_ids: list[uuid.UUID]
    closing_voucher_nos: list[str]
    net_profit: str
    year_end_transferred: str
    carried_forward_rows: int
    trial_balance_ending_debit: str
    trial_balance_ending_credit: str


class ReopenPeriodRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


class ReopenPeriodResponse(BaseModel):
    reopened_period: str
    removed_next_period: str
    removed_closing_voucher_count: int


class CreateTransactionLockRequest(BaseModel):
    module: LockModuleCode
    lock_date: date | None = None
    lock_period: str | None = None
    reason: str = Field(default="", max_length=500)

    @field_validator("lock_period")
    @classmethod
    def _clean_period(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_period_str(v)

    @model_validator(mode="after")
    def _normalize_date_and_period(self) -> "CreateTransactionLockRequest":
        if self.lock_date is None and self.lock_period is None:
            raise ValueError("必须指定 lock_date（锁账截止日）或 lock_period（锁账期间）")
        if self.lock_date is not None and self.lock_period is not None:
            derived = self.lock_date.strftime("%Y-%m")
            if derived != self.lock_period:
                raise ValueError(
                    f"锁账期间（{self.lock_period}）与锁账截止日所在月份（{derived}）不一致"
                )
        return self


class UnlockTransactionLockRequest(BaseModel):
    unlock_reason: str = Field(min_length=2, max_length=500)


class TransactionLockResponse(BaseModel):
    id: uuid.UUID
    module: str
    lock_date: date
    lock_period: str
    reason: str
    is_active: bool
    locked_by: uuid.UUID | None = None
    locked_by_name: str | None = None
    locked_at: datetime
    unlocked_by: uuid.UUID | None = None
    unlocked_by_name: str | None = None
    unlocked_at: datetime | None = None
    unlock_reason: str | None = None


class MonthEndStepItem(BaseModel):
    step_no: int
    code: str
    title: str
    status: Literal["DONE", "ACTION_NEEDED", "WARNING"]
    metric_text: str
    action_label: str
    action_href: str


class MonthEndChecklistResponse(BaseModel):
    period: str
    completed_steps: int
    total_steps: int
    ready_to_close: bool
    steps: list[MonthEndStepItem]
