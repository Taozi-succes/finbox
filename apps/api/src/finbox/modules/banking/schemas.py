"""银行流水 5 步状态机与期末银行余额调节表 Pydantic 模型。"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from finbox.core.money import to_money


def _parse_signed_money(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    return to_money(value)


def _parse_optional_signed_money(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    return to_money(value)


class CreateBankAccountRequest(BaseModel):
    bank_name: str = Field(..., min_length=1, max_length=128)
    account_name: str = Field(..., min_length=1, max_length=128)
    account_no: str = Field(..., min_length=1, max_length=64)
    account_code: str = Field(default="1002", max_length=32)
    opening_bank_balance: Decimal = Decimal("0.00")
    currency: str = Field(default="CNY", max_length=3)

    @field_validator("opening_bank_balance", mode="before")
    @classmethod
    def _validate_opening_balance(cls, value: Any) -> Decimal:
        return _parse_signed_money(value)


class UpdateBankAccountRequest(BaseModel):
    bank_name: str | None = Field(default=None, min_length=1, max_length=128)
    account_name: str | None = Field(default=None, min_length=1, max_length=128)
    opening_bank_balance: Decimal | None = None
    is_active: bool | None = None

    @field_validator("opening_bank_balance", mode="before")
    @classmethod
    def _validate_opening_balance(cls, value: Any) -> Decimal | None:
        return _parse_optional_signed_money(value)


class BankAccountResponse(BaseModel):
    id: uuid.UUID
    bank_name: str
    account_name: str
    account_no: str
    account_id: uuid.UUID
    account_code: str
    account_name_ledger: str
    opening_bank_balance: str
    currency: str
    is_active: bool
    txn_count: int = 0
    created_at: datetime


class CreateBankRuleRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    priority: int = Field(default=100, ge=1, le=9999)
    direction: Literal["IN", "OUT", "BOTH"] = "BOTH"
    match_field: Literal["COUNTERPARTY", "SUMMARY", "BOTH"] = "BOTH"
    match_keyword: str = Field(..., min_length=1, max_length=255)
    target_account_code: str = Field(default="", max_length=32)
    aux_type: str | None = Field(default=None, max_length=32)
    aux_item_id: uuid.UUID | None = None
    is_internal_transfer: bool = False
    summary_template: str = Field(default="", max_length=255)
    is_active: bool = True


class BankRuleResponse(BaseModel):
    id: uuid.UUID
    name: str
    priority: int
    direction: str
    match_field: str
    match_keyword: str
    target_account_code: str
    aux_type: str | None = None
    aux_item_id: uuid.UUID | None = None
    is_internal_transfer: bool
    summary_template: str
    is_active: bool
    created_at: datetime


class BankImportResponse(BaseModel):
    bank_account_id: uuid.UUID
    file_name: str
    bank_preset: str
    total_rows: int
    imported_count: int
    duplicate_count: int
    failed_count: int
    detected_columns: dict[str, str]
    errors: list[dict[str, object]]


class BankStepSummaryResponse(BaseModel):
    step: str
    processed: int
    updated: int
    details: dict[str, int] = Field(default_factory=dict)


class BankTxnItem(BaseModel):
    id: uuid.UUID
    bank_account_id: uuid.UUID
    bank_account_name: str
    txn_date: date
    period: str
    direction: str
    amount: str
    balance_after: str | None = None
    counterparty_name: str
    counterparty_account: str
    summary: str
    bank_serial_no: str
    source_file_name: str | None = None
    status: str
    rule_id: uuid.UUID | None = None
    rule_name: str | None = None
    target_account_code: str | None = None
    matched_invoice_id: uuid.UUID | None = None
    matched_invoice_no: str | None = None
    matched_aux_type: str | None = None
    matched_aux_item_id: uuid.UUID | None = None
    transfer_pair_id: uuid.UUID | None = None
    voucher_id: uuid.UUID | None = None
    voucher_no_display: str | None = None
    voucher_status: str | None = None
    match_note: str
    is_reconciled: bool
    reconciled_period: str | None = None
    created_at: datetime


class BankTxnListPageResponse(BaseModel):
    total: int
    limit: int
    offset: int
    sum_in: str
    sum_out: str
    status_counts: dict[str, int]
    items: list[BankTxnItem]


class UpdateBankTxnRequest(BaseModel):
    target_account_code: str | None = Field(default=None, max_length=32)
    matched_aux_type: str | None = Field(default=None, max_length=32)
    matched_aux_item_id: uuid.UUID | None = None
    status: (
        Literal["IMPORTED", "CLASSIFIED", "MATCHED", "INTERNAL_TRANSFER", "IGNORED"] | None
    ) = None
    match_note: str | None = Field(default=None, max_length=500)


class BatchGenerateBankVouchersRequest(BaseModel):
    txn_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=200)
    voucher_word: str = Field(default="记", min_length=1, max_length=8)
    auto_post: bool = False
    auto_create_aux: bool = True
    include_internal_transfers: bool = False


class BankPipelineActionRequest(BaseModel):
    bank_account_id: uuid.UUID | None = None
    period: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class ReconciliationUnmatchedItem(BaseModel):
    item_id: str
    txn_date: date
    counterparty_or_summary: str
    reference_no: str
    amount: str
    status: str


class BankReconciliationResponse(BaseModel):
    bank_account_id: uuid.UUID
    bank_name: str
    account_name: str
    account_no: str
    ledger_account_code: str
    ledger_account_name: str
    period: str
    book_ending_balance: str
    bank_ending_balance: str
    bank_in_not_book_items: list[ReconciliationUnmatchedItem]
    bank_out_not_book_items: list[ReconciliationUnmatchedItem]
    book_in_not_bank_items: list[ReconciliationUnmatchedItem]
    book_out_not_bank_items: list[ReconciliationUnmatchedItem]
    bank_in_not_book_total: str
    bank_out_not_book_total: str
    book_in_not_bank_total: str
    book_out_not_bank_total: str
    adjusted_book_balance: str
    adjusted_bank_balance: str
    diff: str
    opening_diff: str
    is_balanced: bool
