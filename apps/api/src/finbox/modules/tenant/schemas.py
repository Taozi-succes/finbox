"""多租户、成员 RBAC、账套、会计科目、辅助核算、期初余额与审计日志 Pydantic 模型。"""

import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from finbox.core.money import to_money

MemberRoleCode = Literal[
    "OWNER",
    "ADMIN",
    "CHIEF_ACCOUNTANT",
    "ACCOUNTANT",
    "CASHIER",
    "VIEWER",
]
StandardCode = Literal["SMALL_ENTERPRISE", "ENTERPRISE"]
TaxpayerTypeCode = Literal["SMALL_SCALE", "GENERAL"]
VatFrequencyCode = Literal["MONTHLY", "QUARTERLY"]
BookStatusCode = Literal["ACTIVE", "ARCHIVED"]
TenantPlanCode = Literal["FREE", "STARTER", "PRO", "ENTERPRISE", "ON_PREMISE"]
AuxTypeCode = Literal["CUSTOMER", "SUPPLIER", "DEPARTMENT", "PROJECT", "EMPLOYEE"]
AccountCategoryCode = Literal["ASSET", "LIABILITY", "EQUITY", "COST", "PROFIT_LOSS"]
NormalBalanceCode = Literal["DEBIT", "CREDIT"]
CashFlowFlagCode = Literal["CASH", "NON_CASH"]

_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_CREDIT_CODE_RE = re.compile(r"^[0-9A-Z]{18}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _parse_money_field(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    amount = to_money(value)
    if amount < Decimal("0.00"):
        raise ValueError("金额不能为负数")
    return amount


# ---------------- 租户与成员 RBAC ----------------


class PlanCatalogItem(BaseModel):
    plan: TenantPlanCode
    display_name: str
    default_max_books: int
    default_max_members: int
    default_storage_quota_mb: int
    monthly_price_cny: str
    description: str
    features: list[str]


class LicenseStatusSummary(BaseModel):
    deployment_mode: str
    machine_fingerprint: str
    public_key_configured: bool
    status: Literal["VALID", "EXPIRED", "INVALID", "NOT_CONFIGURED"]
    license_id: str | None = None
    licensee_name: str | None = None
    plan: str | None = None
    max_books: int | None = None
    max_members: int | None = None
    storage_quota_mb: int | None = None
    features: list[str] = Field(default_factory=list)
    issued_at: datetime | None = None
    expires_at: datetime | None = None
    days_remaining: int | None = None
    hardware_fingerprint: str = ""
    message: str = ""


class UpdateSubscriptionRequest(BaseModel):
    plan: TenantPlanCode | None = None
    renew_days: int | None = Field(default=None, ge=1, le=3650)
    max_books: int | None = Field(default=None, ge=1, le=10000)
    max_members: int | None = Field(default=None, ge=1, le=50000)
    storage_quota_mb: int | None = Field(default=None, ge=1, le=10485760)


class ActivateLicenseRequest(BaseModel):
    license_key: str = Field(min_length=20, max_length=16384)


class TenantDetailResponse(BaseModel):
    id: uuid.UUID
    name: str
    code: str
    plan: str
    status: str
    books_used: int
    max_books: int
    members_used: int
    max_members: int
    storage_used_bytes: int = 0
    storage_used_mb: str = "0.00"
    storage_quota_mb: int
    features: list[str]
    expires_at: datetime | None = None
    subscription_expired: bool = False
    days_until_expiry: int | None = None
    deployment_mode: str = "SAAS"
    license_status: LicenseStatusSummary | None = None
    created_at: datetime


class MemberResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    phone: str | None = None
    role: str
    is_active: bool
    last_login_at: datetime | None = None
    created_at: datetime


class AddMemberRequest(BaseModel):
    email: str = Field(max_length=255)
    role: MemberRoleCode = "ACCOUNTANT"
    full_name: str | None = Field(default=None, max_length=64)
    password: str | None = Field(default=None, min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not _EMAIL_RE.match(cleaned):
            raise ValueError("邮箱格式不正确")
        return cleaned


class UpdateMemberRequest(BaseModel):
    role: MemberRoleCode | None = None
    is_active: bool | None = None


# ---------------- 企业账套 ----------------


class CreateBookRequest(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    credit_code: str = Field(min_length=18, max_length=18)
    accounting_standard: StandardCode = "SMALL_ENTERPRISE"
    taxpayer_type: TaxpayerTypeCode = "SMALL_SCALE"
    vat_filing_frequency: VatFrequencyCode | None = None
    start_period: str = Field(default="2026-01")
    region_code: str = Field(default="310000", max_length=12)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("企业名称至少 2 个字符")
        return cleaned

    @field_validator("credit_code")
    @classmethod
    def _validate_credit_code(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not _CREDIT_CODE_RE.match(cleaned):
            raise ValueError("统一社会信用代码必须为 18 位大写字母或数字")
        return cleaned

    @field_validator("start_period")
    @classmethod
    def _validate_period(cls, v: str) -> str:
        cleaned = v.strip()
        if not _PERIOD_RE.match(cleaned):
            raise ValueError("启用会计期间格式必须为 YYYY-MM（例如 2026-01）")
        return cleaned


class UpdateBookRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    region_code: str | None = Field(default=None, max_length=12)
    vat_filing_frequency: VatFrequencyCode | None = None
    status: BookStatusCode | None = None


class DeleteBookRequest(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=128)


class DeleteBookResponse(BaseModel):
    deleted: bool
    book_id: str
    book_name: str


class RemoveMemberResponse(BaseModel):
    removed: bool
    member_id: str


class BookResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    credit_code: str
    accounting_standard: str
    taxpayer_type: str
    vat_filing_frequency: str
    start_period: str
    current_period: str
    base_currency: str
    region_code: str
    status: str
    opening_balanced: bool
    opening_locked: bool
    created_at: datetime
    updated_at: datetime


class BookCreatedResponse(BookResponse):
    seeded_accounts_count: int
    seeded_leaf_accounts_count: int
    seeded_tax_policies_count: int
    initial_period: str


# ---------------- 会计科目 ----------------


class AccountResponse(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    parent_id: uuid.UUID | None = None
    level: int
    category: str
    normal_balance: str
    is_leaf: bool
    aux_types: list[str]
    cash_flow_flag: str
    is_active: bool
    is_system: bool


class CreateAccountRequest(BaseModel):
    code: str = Field(min_length=4, max_length=32)
    name: str = Field(min_length=1, max_length=128)
    parent_id: uuid.UUID | None = None
    parent_code: str | None = Field(default=None, max_length=32)
    normal_balance: NormalBalanceCode | None = None
    aux_types: list[AuxTypeCode] = Field(default_factory=list)
    cash_flow_flag: CashFlowFlagCode | None = None

    @field_validator("code")
    @classmethod
    def _validate_code(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned.isalnum():
            raise ValueError("科目编码只能包含数字或字母")
        return cleaned

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("科目名称不能为空")
        return cleaned


class UpdateAccountRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    is_active: bool | None = None
    aux_types: list[AuxTypeCode] | None = None


# ---------------- 五维辅助核算 ----------------


class AuxItemResponse(BaseModel):
    id: uuid.UUID
    aux_type: str
    code: str
    name: str
    tax_no: str | None = None
    contact_info: dict[str, Any]
    is_active: bool
    created_at: datetime


class CreateAuxItemRequest(BaseModel):
    aux_type: AuxTypeCode
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    tax_no: str | None = Field(default=None, max_length=32)
    contact_info: dict[str, Any] = Field(default_factory=dict)

    @field_validator("code", "name")
    @classmethod
    def _strip_req(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("编码与名称不能为空")
        return cleaned


class UpdateAuxItemRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    tax_no: str | None = Field(default=None, max_length=32)
    contact_info: dict[str, Any] | None = None
    is_active: bool | None = None


# ---------------- 期初余额与试算平衡 ----------------


class OpeningBalanceInput(BaseModel):
    account_id: uuid.UUID
    opening_debit: Decimal = Field(default=Decimal("0.00"))
    opening_credit: Decimal = Field(default=Decimal("0.00"))
    ytd_debit: Decimal = Field(default=Decimal("0.00"))
    ytd_credit: Decimal = Field(default=Decimal("0.00"))

    @field_validator("opening_debit", "opening_credit", "ytd_debit", "ytd_credit", mode="before")
    @classmethod
    def _coerce_money(cls, v: Any) -> Decimal:
        if v is None or v == "":
            return Decimal("0.00")
        return _parse_money_field(v)


class BatchUpdateOpeningBalancesRequest(BaseModel):
    items: list[OpeningBalanceInput] = Field(min_length=1)


class OpeningBalanceRow(BaseModel):
    account_id: uuid.UUID
    code: str
    name: str
    category: str
    normal_balance: str
    level: int
    opening_debit: str
    opening_credit: str
    ytd_debit: str
    ytd_credit: str


class TrialBalanceSummary(BaseModel):
    start_period: str
    total_opening_debit: str
    total_opening_credit: str
    opening_diff: str
    is_opening_balanced: bool
    assets_net: str
    liabilities_net: str
    equity_net: str
    cost_net: str
    pnl_net: str
    equation_diff: str
    is_equation_balanced: bool
    opening_locked: bool
    status: Literal["BALANCED", "UNBALANCED"]


class OpeningBalancesResponse(BaseModel):
    book_id: uuid.UUID
    start_period: str
    rows: list[OpeningBalanceRow]
    trial_balance: TrialBalanceSummary


# ---------------- 审计日志 ----------------


class AuditLogResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID | None = None
    book_id: uuid.UUID | None = None
    actor_user_id: uuid.UUID | None = None
    action: str
    entity_type: str
    entity_id: str
    before_data: dict[str, Any] | None = None
    after_data: dict[str, Any] | None = None
    ip_address: str | None = None
    request_id: str | None = None
    created_at: datetime


class AuditLogPageResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[AuditLogResponse]
