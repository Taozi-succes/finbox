"""业务合同 Pydantic 模型（严禁浮点与布尔金额/税率）。"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from finbox.core.money import to_money, to_rate

ContractDirectionCode = Literal["SALES", "PURCHASE"]
ContractStatusCode = Literal["DRAFT", "ACTIVE", "COMPLETED", "TERMINATED"]
ContractCreateStatusCode = Literal["DRAFT", "ACTIVE"]
ContractStampDutyItemCode = Literal[
    "SALES_PURCHASE",
    "TECH_CONTRACT",
    "PROCESSING",
    "LEASE_CONTRACT",
    "LOAN_CONTRACT",
    "NONE",
]
ContractPaymentChannelCode = Literal[
    "CORPORATE_BANK",
    "PERSONAL_WECHAT",
    "PERSONAL_ALIPAY",
    "CASH",
    "OTHER",
]


def _parse_money(value: Any, *, allow_zero: bool, allow_negative: bool = False) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    amount = to_money(value)
    if not allow_negative:
        if allow_zero and amount < Decimal("0.00"):
            raise ValueError("金额不能为负数")
        if not allow_zero and amount <= Decimal("0.00"):
            raise ValueError("金额必须大于 0")
    elif not allow_zero and amount == Decimal("0.00"):
        raise ValueError("金额不能为 0")
    return amount


def _parse_rate(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("税率严禁使用 float 或 bool，请传入字符串或整数")
    rate = to_rate(value)
    if rate < Decimal("0.000000") or rate > Decimal("1.000000"):
        raise ValueError("税率必须在 0 到 1 之间（例如 0.01 表示 1%）")
    return rate


def _parse_pct(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("比例严禁使用 float 或 bool，请传入字符串或整数")
    pct = to_money(value)
    if pct < Decimal("0.00") or pct > Decimal("100.00"):
        raise ValueError("比例必须在 0 到 100 之间")
    return pct


class ContractMilestoneInput(BaseModel):
    stage_no: int | None = Field(default=None, ge=1)
    name: str = Field(..., min_length=1, max_length=128)
    ratio_pct: Decimal | None = None
    planned_amount: Decimal
    due_date: date | None = None
    trigger_condition: str = Field(default="", max_length=255)

    @field_validator("planned_amount", mode="before")
    @classmethod
    def _val_planned(cls, v: Any) -> Decimal:
        return _parse_money(v, allow_zero=False)

    @field_validator("ratio_pct", mode="before")
    @classmethod
    def _val_ratio(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_pct(v)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("节点名称不能为空")
        return cleaned


class CreateContractRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    contract_no: str = Field(default="", max_length=64)
    direction: ContractDirectionCode = "SALES"
    status: ContractCreateStatusCode = "ACTIVE"
    counterparty_name: str = Field(..., min_length=1, max_length=128)
    counterparty_tax_no: str = Field(default="", max_length=32)
    sign_date: date
    start_date: date | None = None
    end_date: date | None = None
    total_amount: Decimal
    tax_rate: Decimal | None = None
    amount_excl_tax: Decimal | None = None
    tax_amount: Decimal | None = None
    stamp_duty_item_code: ContractStampDutyItemCode | None = None
    record_stamp_duty: bool = False
    remark: str = Field(default="", max_length=500)
    milestones: list[ContractMilestoneInput] = Field(default_factory=list)
    ai_extracted_summary: dict[str, Any] | None = None

    @field_validator("total_amount", mode="before")
    @classmethod
    def _val_total(cls, v: Any) -> Decimal:
        return _parse_money(v, allow_zero=False)

    @field_validator("amount_excl_tax", "tax_amount", mode="before")
    @classmethod
    def _val_opt_non_neg(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_money(v, allow_zero=True)

    @field_validator("tax_rate", mode="before")
    @classmethod
    def _val_tax_rate(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_rate(v)

    @field_validator("title", "counterparty_name")
    @classmethod
    def _strip_req(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("必填字段不能为空")
        return cleaned


class UpdateContractRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    contract_no: str | None = Field(default=None, min_length=1, max_length=64)
    status: ContractStatusCode | None = None
    counterparty_name: str | None = Field(default=None, min_length=1, max_length=128)
    counterparty_tax_no: str | None = Field(default=None, max_length=32)
    sign_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    total_amount: Decimal | None = None
    tax_rate: Decimal | None = None
    amount_excl_tax: Decimal | None = None
    tax_amount: Decimal | None = None
    stamp_duty_item_code: ContractStampDutyItemCode | None = None
    remark: str | None = Field(default=None, max_length=500)
    milestones: list[ContractMilestoneInput] | None = None

    @field_validator("total_amount", mode="before")
    @classmethod
    def _val_opt_pos(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_money(v, allow_zero=False)

    @field_validator("amount_excl_tax", "tax_amount", mode="before")
    @classmethod
    def _val_opt_non_neg(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_money(v, allow_zero=True)

    @field_validator("tax_rate", mode="before")
    @classmethod
    def _val_opt_rate(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_rate(v)


class LinkContractInvoiceRequest(BaseModel):
    invoice_id: uuid.UUID
    allocated_amount: Decimal | None = None
    note: str = Field(default="", max_length=255)

    @field_validator("allocated_amount", mode="before")
    @classmethod
    def _val_alloc(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_money(v, allow_zero=False, allow_negative=True)


class LinkContractPaymentRequest(BaseModel):
    milestone_id: uuid.UUID | None = None
    bank_transaction_id: uuid.UUID | None = None
    payment_date: date | None = None
    amount: Decimal | None = None
    channel: ContractPaymentChannelCode = "CORPORATE_BANK"
    note: str = Field(default="", max_length=255)

    @field_validator("amount", mode="before")
    @classmethod
    def _val_pay_amt(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_money(v, allow_zero=False)


class RecordContractStampDutyRequest(BaseModel):
    stamp_duty_item_code: ContractStampDutyItemCode | None = None


class ContractMilestoneItem(BaseModel):
    id: uuid.UUID
    stage_no: int
    name: str
    ratio_pct: str | None
    planned_amount: str
    due_date: date | None
    trigger_condition: str
    paid_amount: str
    remaining_amount: str
    status: Literal["PENDING", "PARTIAL", "PAID", "OVERDUE"]


class ContractInvoiceLinkItem(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_no: str
    issue_date: date
    direction: str
    counterparty_name: str
    invoice_total_amount: str
    is_red_letter: bool
    allocated_amount: str
    note: str
    created_at: datetime


class ContractPaymentLinkItem(BaseModel):
    id: uuid.UUID
    milestone_id: uuid.UUID | None
    milestone_name: str | None
    bank_transaction_id: uuid.UUID | None
    bank_summary: str | None
    bank_counterparty_name: str | None
    payment_date: date
    amount: str
    channel: str
    note: str
    created_at: datetime


class ContractSummaryMetrics(BaseModel):
    sales_total: str
    sales_invoiced: str
    sales_uninvoiced: str
    sales_paid: str
    sales_unpaid: str
    sales_ar_balance: str
    sales_overdue: str
    purchase_total: str
    purchase_unpaid: str
    purchase_ap_balance: str
    active_count: int
    stamp_duty_linked_count: int
    small_scale_quarter_key: str | None
    small_scale_quarter_invoiced_excl_tax: str | None
    small_scale_quarter_remaining_exempt: str | None
    small_scale_active_sales_uninvoiced_excl_tax: str | None
    small_scale_exceed_warning: bool


class ContractListItem(BaseModel):
    id: uuid.UUID
    contract_no: str
    title: str
    direction: str
    status: str
    counterparty_name: str
    counterparty_tax_no: str
    sign_date: date
    start_date: date | None
    end_date: date | None
    total_amount: str
    tax_rate: str | None
    amount_excl_tax: str
    tax_amount: str
    invoiced_amount: str
    uninvoiced_amount: str
    paid_amount: str
    unpaid_amount: str
    ar_ap_balance: str
    overdue_amount: str
    stamp_duty_item_code: str | None
    stamp_duty_entry_id: uuid.UUID | None
    file_name: str | None
    file_format: str | None
    has_file: bool
    milestone_count: int
    invoice_count: int
    payment_count: int
    created_at: datetime


class ContractListResponse(BaseModel):
    summary: ContractSummaryMetrics
    items: list[ContractListItem]


class ContractDetailResponse(ContractListItem):
    aux_item_id: uuid.UUID | None
    file_size: int
    ai_extracted_summary: dict[str, Any]
    remark: str
    milestones: list[ContractMilestoneItem]
    invoice_links: list[ContractInvoiceLinkItem]
    payment_links: list[ContractPaymentLinkItem]


class CandidateInvoiceItem(BaseModel):
    invoice_id: uuid.UUID
    invoice_no: str
    issue_date: date
    direction: str
    counterparty_name: str
    total_amount: str
    allocated_amount: str
    remaining_amount: str
    is_red_letter: bool
    counterparty_match: bool


class CandidateBankTxnItem(BaseModel):
    bank_transaction_id: uuid.UUID
    txn_date: date
    direction: str
    counterparty_name: str
    summary: str
    amount: str
    allocated_amount: str
    remaining_amount: str
    counterparty_match: bool


class ContractCandidatesResponse(BaseModel):
    invoices: list[CandidateInvoiceItem]
    bank_transactions: list[CandidateBankTxnItem]


class ExtractedMilestoneItem(BaseModel):
    stage_no: int
    name: str
    ratio_pct: str | None
    planned_amount: str
    due_date: date | None = None
    trigger_condition: str = ""


class ContractExtractResponse(BaseModel):
    engine: Literal["LLM", "RULES", "EMPTY"]
    file_name: str
    file_format: str
    title: str
    contract_no: str
    direction: ContractDirectionCode
    counterparty_name: str
    counterparty_tax_no: str
    sign_date: date | None
    start_date: date | None
    end_date: date | None
    total_amount: str | None
    tax_rate: str | None
    amount_excl_tax: str | None
    tax_amount: str | None
    tax_included_explicitly: bool
    stamp_duty_item_code: ContractStampDutyItemCode
    milestones: list[ExtractedMilestoneItem]
    risk_notes: list[str]
    excerpt: str
    warning_message: str | None = None
