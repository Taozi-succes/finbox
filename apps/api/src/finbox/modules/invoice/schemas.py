"""数电票解析中心 Pydantic 请求与响应模型。"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from finbox.core.money import to_money, to_quantity, to_rate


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


def _parse_optional_signed_quantity(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, (bool, float)):
        raise ValueError("数量严禁使用 float 或 bool，请传入字符串或整数")
    return to_quantity(value)


def _parse_optional_rate(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, (bool, float)):
        raise ValueError("单价或税率严禁使用 float 或 bool，请传入字符串或整数")
    rate = to_rate(value)
    if rate < Decimal("0.000000"):
        raise ValueError("单价或税率不能为负数")
    return rate


class InvoiceItemInput(BaseModel):
    goods_name: str = Field(..., min_length=1, max_length=255)
    specification: str = Field(default="", max_length=128)
    unit: str = Field(default="", max_length=32)
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal = Decimal("0.00")
    tax_rate: Decimal | None = None
    tax_amount: Decimal = Decimal("0.00")

    @field_validator("amount", "tax_amount", mode="before")
    @classmethod
    def _validate_item_money(cls, value: Any) -> Decimal:
        return _parse_signed_money(value)

    @field_validator("quantity", mode="before")
    @classmethod
    def _validate_item_quantity(cls, value: Any) -> Decimal | None:
        return _parse_optional_signed_quantity(value)

    @field_validator("unit_price", "tax_rate", mode="before")
    @classmethod
    def _validate_item_rate(cls, value: Any) -> Decimal | None:
        return _parse_optional_rate(value)

    def normalized(self) -> "InvoiceItemInput":
        return self.model_copy(
            update={
                "quantity": to_quantity(self.quantity) if self.quantity is not None else None,
                "unit_price": to_rate(self.unit_price) if self.unit_price is not None else None,
                "amount": to_money(self.amount),
                "tax_rate": to_rate(self.tax_rate) if self.tax_rate is not None else None,
                "tax_amount": to_money(self.tax_amount),
            }
        )


class InvoiceItemResponse(BaseModel):
    id: uuid.UUID
    line_no: int
    goods_name: str
    specification: str
    unit: str
    quantity: str | None = None
    unit_price: str | None = None
    amount: str
    tax_rate: str | None = None
    tax_amount: str


class CreateManualInvoiceRequest(BaseModel):
    direction: Literal["INPUT", "OUTPUT"]
    invoice_type: Literal[
        "VAT_SPECIAL", "VAT_NORMAL", "DIGITAL_SPECIAL", "DIGITAL_NORMAL"
    ] = "DIGITAL_NORMAL"
    invoice_no: str = Field(..., min_length=1, max_length=32)
    invoice_code: str = Field(default="", max_length=32)
    issue_date: date
    buyer_name: str = Field(default="", max_length=255)
    buyer_tax_no: str = Field(default="", max_length=32)
    seller_name: str = Field(default="", max_length=255)
    seller_tax_no: str = Field(default="", max_length=32)
    amount_excl_tax: Decimal
    tax_rate: Decimal | None = None
    tax_amount: Decimal = Decimal("0.00")
    total_amount: Decimal | None = None
    remark: str = Field(default="", max_length=500)
    suggested_account_code: str | None = Field(default=None, max_length=32)
    aux_type: str | None = Field(default=None, max_length=32)
    aux_item_id: uuid.UUID | None = None
    items: list[InvoiceItemInput] = Field(default_factory=list)

    @field_validator("amount_excl_tax", "tax_amount", mode="before")
    @classmethod
    def _validate_invoice_money(cls, value: Any) -> Decimal:
        return _parse_signed_money(value)

    @field_validator("total_amount", mode="before")
    @classmethod
    def _validate_invoice_total(cls, value: Any) -> Decimal | None:
        return _parse_optional_signed_money(value)

    @field_validator("tax_rate", mode="before")
    @classmethod
    def _validate_invoice_tax_rate(cls, value: Any) -> Decimal | None:
        return _parse_optional_rate(value)


class UpdateInvoiceRequest(BaseModel):
    direction: Literal["INPUT", "OUTPUT"] | None = None
    invoice_type: Literal[
        "VAT_SPECIAL", "VAT_NORMAL", "DIGITAL_SPECIAL", "DIGITAL_NORMAL"
    ] | None = None
    suggested_account_code: str | None = Field(default=None, max_length=32)
    aux_type: str | None = Field(default=None, max_length=32)
    aux_item_id: uuid.UUID | None = None
    remark: str | None = Field(default=None, max_length=500)
    status: Literal["PENDING", "VOIDED"] | None = None


class InvoiceSummaryItem(BaseModel):
    id: uuid.UUID
    direction: str
    invoice_type: str
    invoice_no: str
    invoice_code: str
    issue_date: date
    period: str
    buyer_name: str
    buyer_tax_no: str
    seller_name: str
    seller_tax_no: str
    amount_excl_tax: str
    tax_rate: str | None = None
    tax_amount: str
    total_amount: str
    is_red_letter: bool
    title_check_status: str
    title_check_message: str
    file_format: str
    file_name: str | None = None
    file_size: int
    file_sha256: str | None = None
    status: str
    suggested_account_code: str | None = None
    suggested_account_reason: str
    suggested_confidence: str | None = None
    aux_type: str | None = None
    aux_item_id: uuid.UUID | None = None
    voucher_id: uuid.UUID | None = None
    voucher_no_display: str | None = None
    voucher_status: str | None = None
    created_at: datetime


class InvoiceDetailResponse(InvoiceSummaryItem):
    remark: str
    parsed_payload: dict[str, Any]
    items: list[InvoiceItemResponse]
    updated_at: datetime


class InvoiceListPageResponse(BaseModel):
    total: int
    limit: int
    offset: int
    sum_amount_excl_tax: str
    sum_tax_amount: str
    sum_total_amount: str
    pending_count: int
    vouchered_count: int
    mismatch_count: int
    items: list[InvoiceSummaryItem]


class InvoiceUploadItemResult(BaseModel):
    file_name: str
    success: bool
    invoice_id: str | None = None
    invoice_no: str | None = None
    direction: str | None = None
    title_check_status: str | None = None
    error_code: str | None = None
    message: str | None = None


class InvoiceBatchUploadResponse(BaseModel):
    total: int
    succeeded: int
    failed: int
    results: list[InvoiceUploadItemResult]


class BatchGenerateInvoiceVouchersRequest(BaseModel):
    invoice_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=200)
    settlement_mode: Literal["ACCRUAL", "BANK"] = "ACCRUAL"
    bank_account_code: str = Field(default="1002", max_length=32)
    voucher_word: str = Field(default="记", min_length=1, max_length=8)
    auto_post: bool = False
    auto_create_aux: bool = True
    allow_title_mismatch: bool = False
    override_period: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class AdapterInfo(BaseModel):
    name: str
    configured: bool
    description: str


class AdapterStatusResponse(BaseModel):
    ocr: AdapterInfo
    ai_recommender: AdapterInfo
