"""固定资产与折旧管理 Pydantic 请求/响应模型（严禁 float / bool 金额与比例）。"""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from finbox.core.money import to_money, to_rate

_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")

AssetCategoryCode = Literal[
    "BUILDING", "MACHINERY", "FURNITURE", "VEHICLE", "ELECTRONICS", "OTHER"
]
DepreciationMethodCode = Literal["STRAIGHT_LINE", "DOUBLE_DECLINING", "SUM_OF_YEARS", "NONE"]
AssetChangeTypeCode = Literal[
    "ORIGINAL_VALUE",
    "USEFUL_LIFE",
    "SALVAGE_RATE",
    "DEPARTMENT",
    "EXPENSE_ACCOUNT",
    "METHOD",
    "STATUS_PAUSE",
    "STATUS_RESUME",
]


def _parse_money(value: Any, *, allow_zero: bool = True, positive_only: bool = False) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("金额严禁使用 float 或 bool，请传入字符串或整数")
    amount = to_money(value)
    if positive_only and amount <= Decimal("0.00"):
        raise ValueError("金额必须大于 0")
    if not allow_zero and amount == Decimal("0.00"):
        raise ValueError("金额不能为 0")
    if amount < Decimal("0.00"):
        raise ValueError("金额不能为负数")
    return amount


def _parse_salvage_rate(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("残值率严禁使用 float 或 bool，请传入字符串或整数")
    rate = to_rate(value)
    if rate < Decimal("0.000000") or rate >= Decimal("1.000000"):
        raise ValueError("预计净残值率必须在 [0, 1) 范围内")
    return rate


def _validate_period(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    cleaned = value.strip()
    if not _PERIOD_RE.match(cleaned):
        raise ValueError("会计期间格式必须为 YYYY-MM（例如 2026-12）")
    return cleaned


class CreateFixedAssetRequest(BaseModel):
    asset_code: str | None = Field(default=None, max_length=32)
    name: str = Field(..., min_length=1, max_length=128)
    category: AssetCategoryCode
    specification: str = Field(default="", max_length=128)
    location: str = Field(default="", max_length=128)
    department_aux_id: uuid.UUID | None = None
    purchase_date: date
    start_depreciation_period: str | None = None
    depreciation_method: DepreciationMethodCode = "STRAIGHT_LINE"
    original_value: Decimal
    salvage_rate: Decimal = Decimal("0.050000")
    useful_life_months: int | None = Field(default=None, ge=1, le=600)
    initial_accumulated_depreciation: Decimal = Decimal("0.00")
    impairment_reserve: Decimal = Decimal("0.00")
    depreciated_months: int = Field(default=0, ge=0, le=600)
    asset_account_code: str = Field(default="1601", max_length=32)
    accumulated_dep_account_code: str = Field(default="1602", max_length=32)
    expense_account_code: str | None = Field(default=None, max_length=32)
    remark: str = Field(default="", max_length=500)

    @field_validator("original_value", mode="before")
    @classmethod
    def _val_orig(cls, v: Any) -> Decimal:
        return _parse_money(v, positive_only=True)

    @field_validator("initial_accumulated_depreciation", "impairment_reserve", mode="before")
    @classmethod
    def _val_non_neg(cls, v: Any) -> Decimal:
        return _parse_money(v)

    @field_validator("salvage_rate", mode="before")
    @classmethod
    def _val_rate(cls, v: Any) -> Decimal:
        return _parse_salvage_rate(v)

    @field_validator("start_depreciation_period")
    @classmethod
    def _val_period(cls, v: str | None) -> str | None:
        return _validate_period(v)


class AssetChangeRequest(BaseModel):
    change_date: date
    change_type: AssetChangeTypeCode
    new_original_value: Decimal | None = None
    new_useful_life_months: int | None = Field(default=None, ge=1, le=600)
    new_salvage_rate: Decimal | None = None
    new_department_aux_id: uuid.UUID | None = None
    new_expense_account_code: str | None = Field(default=None, max_length=32)
    new_method: DepreciationMethodCode | None = None
    reason: str = Field(default="", max_length=500)

    @field_validator("new_original_value", mode="before")
    @classmethod
    def _val_new_orig(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_money(v, positive_only=True)

    @field_validator("new_salvage_rate", mode="before")
    @classmethod
    def _val_new_rate(cls, v: Any) -> Decimal | None:
        if v is None or v == "":
            return None
        return _parse_salvage_rate(v)


class DisposeAssetRequest(BaseModel):
    disposal_type: Literal["DISPOSAL", "SCRAP"]
    disposal_date: date
    disposal_income: Decimal = Decimal("0.00")
    disposal_expense: Decimal = Decimal("0.00")
    bank_account_code: str = Field(default="1002", max_length=32)
    generate_voucher: bool = True
    auto_post: bool = False
    reason: str = Field(default="", max_length=500)

    @field_validator("disposal_income", "disposal_expense", mode="before")
    @classmethod
    def _val_disp_money(cls, v: Any) -> Decimal:
        return _parse_money(v)


class RunDepreciationRequest(BaseModel):
    period: str
    generate_voucher: bool = True
    auto_post: bool = False
    voucher_date: date | None = None

    @field_validator("period")
    @classmethod
    def _val_period(cls, v: str) -> str:
        res = _validate_period(v)
        if res is None:
            raise ValueError("会计期间不能为空")
        return res


class FixedAssetSummaryItem(BaseModel):
    id: uuid.UUID
    asset_code: str
    name: str
    category: str
    specification: str
    location: str
    department_aux_id: uuid.UUID | None = None
    department_name: str | None = None
    purchase_date: date
    start_depreciation_period: str
    depreciation_method: str
    original_value: str
    salvage_rate: str
    salvage_value: str
    useful_life_months: int
    accumulated_depreciation: str
    impairment_reserve: str
    net_value: str
    depreciated_months: int
    remaining_months: int
    asset_account_code: str
    accumulated_dep_account_code: str
    expense_account_code: str
    status: str
    disposal_date: date | None = None
    disposal_period: str | None = None
    disposal_voucher_id: uuid.UUID | None = None
    disposal_voucher_no: str | None = None
    remark: str
    created_at: datetime


class AssetChangeItem(BaseModel):
    id: uuid.UUID
    change_date: date
    period: str
    change_type: str
    before_data: dict[str, Any]
    after_data: dict[str, Any]
    reason: str
    voucher_id: uuid.UUID | None = None
    voucher_no: str | None = None
    created_at: datetime


class DepreciationRecordItem(BaseModel):
    id: uuid.UUID
    asset_id: uuid.UUID
    asset_code: str
    asset_name: str
    period: str
    depreciation_method: str
    opening_original_value: str
    opening_accumulated_depreciation: str
    depreciation_amount: str
    ending_accumulated_depreciation: str
    ending_net_value: str
    expense_account_code: str
    department_aux_id: uuid.UUID | None = None
    department_name: str | None = None
    voucher_id: uuid.UUID | None = None
    voucher_no: str | None = None
    created_at: datetime


class FixedAssetDetailResponse(FixedAssetSummaryItem):
    initial_accumulated_depreciation: str
    disposal_income: str
    disposal_expense: str
    changes: list[AssetChangeItem] = Field(default_factory=list)
    depreciation_records: list[DepreciationRecordItem] = Field(default_factory=list)


class AssetOverviewResponse(BaseModel):
    total_count: int
    active_count: int
    paused_count: int
    fully_depreciated_count: int
    disposed_count: int
    total_original_value: str
    total_accumulated_depreciation: str
    total_net_value: str


class AssetListResponse(BaseModel):
    overview: AssetOverviewResponse
    items: list[FixedAssetSummaryItem]


class DepreciationPreviewItem(BaseModel):
    asset_id: uuid.UUID
    asset_code: str
    name: str
    category: str
    department_name: str | None = None
    depreciation_method: str
    original_value: str
    opening_accumulated_depreciation: str
    planned_depreciation: str
    ending_net_value: str
    expense_account_code: str
    already_depreciated: bool
    voucher_id: uuid.UUID | None = None
    voucher_no: str | None = None


class DepreciationPreviewResponse(BaseModel):
    period: str
    eligible_count: int
    already_depreciated_count: int
    planned_total: str
    posted_total: str
    items: list[DepreciationPreviewItem]


class DepreciationRunResponse(BaseModel):
    period: str
    processed_count: int
    skipped_count: int
    total_depreciation: str
    voucher_id: uuid.UUID | None = None
    voucher_no: str | None = None
    records: list[DepreciationRecordItem]


class AssetVoucherSourceSummary(BaseModel):
    source_kind: Literal["DEPRECIATION", "DISPOSAL"]
    title: str
    period: str
    subtitle: str
    amount: str
    asset_id: uuid.UUID | None = None
