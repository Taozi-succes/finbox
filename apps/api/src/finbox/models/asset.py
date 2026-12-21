"""固定资产卡片、变动记录与月度折旧台账模型。"""

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from finbox.core.database import (
    MONEY_TYPE,
    RATE_TYPE,
    Base,
    TenantBookMixin,
    TimestampMixin,
    UUIDMixin,
)


class AssetCategory(StrEnum):
    BUILDING = "BUILDING"
    MACHINERY = "MACHINERY"
    FURNITURE = "FURNITURE"
    VEHICLE = "VEHICLE"
    ELECTRONICS = "ELECTRONICS"
    OTHER = "OTHER"


class DepreciationMethod(StrEnum):
    STRAIGHT_LINE = "STRAIGHT_LINE"
    DOUBLE_DECLINING = "DOUBLE_DECLINING"
    SUM_OF_YEARS = "SUM_OF_YEARS"
    NONE = "NONE"


class FixedAssetStatus(StrEnum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    FULLY_DEPRECIATED = "FULLY_DEPRECIATED"
    DISPOSED = "DISPOSED"
    SCRAPPED = "SCRAPPED"


class AssetChangeType(StrEnum):
    ORIGINAL_VALUE = "ORIGINAL_VALUE"
    USEFUL_LIFE = "USEFUL_LIFE"
    SALVAGE_RATE = "SALVAGE_RATE"
    DEPARTMENT = "DEPARTMENT"
    EXPENSE_ACCOUNT = "EXPENSE_ACCOUNT"
    METHOD = "METHOD"
    STATUS_PAUSE = "STATUS_PAUSE"
    STATUS_RESUME = "STATUS_RESUME"
    DISPOSAL = "DISPOSAL"
    SCRAP = "SCRAP"


class FixedAsset(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """固定资产卡片主表。"""

    __tablename__ = "fixed_assets"
    __table_args__ = (
        UniqueConstraint("book_id", "asset_code", name="uq_fixed_assets_book_code"),
        Index("ix_fixed_assets_tenant_book_status", "tenant_id", "book_id", "status"),
        CheckConstraint(
            "category IN ('BUILDING','MACHINERY','FURNITURE','VEHICLE','ELECTRONICS','OTHER')",
            name="category_valid",
        ),
        CheckConstraint(
            "depreciation_method IN ('STRAIGHT_LINE','DOUBLE_DECLINING','SUM_OF_YEARS','NONE')",
            name="method_valid",
        ),
        CheckConstraint(
            "status IN ('ACTIVE','PAUSED','FULLY_DEPRECIATED','DISPOSED','SCRAPPED')",
            name="status_valid",
        ),
        CheckConstraint(
            "start_depreciation_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name="start_period_format",
        ),
        CheckConstraint(
            "disposal_period IS NULL OR disposal_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name="disposal_period_format",
        ),
        CheckConstraint("original_value > 0", name="original_value_positive"),
        CheckConstraint("salvage_rate >= 0 AND salvage_rate < 1", name="salvage_rate_range"),
        CheckConstraint(
            "salvage_value >= 0 AND salvage_value < original_value",
            name="salvage_value_range",
        ),
        CheckConstraint("useful_life_months >= 1", name="useful_life_positive"),
        CheckConstraint(
            "initial_accumulated_depreciation >= 0", name="init_accum_dep_non_negative"
        ),
        CheckConstraint(
            "accumulated_depreciation >= 0 AND accumulated_depreciation <= original_value",
            name="accum_dep_range",
        ),
        CheckConstraint("impairment_reserve >= 0", name="impairment_non_negative"),
        CheckConstraint("depreciated_months >= 0", name="depreciated_months_non_negative"),
        CheckConstraint("disposal_income >= 0", name="disposal_income_non_negative"),
        CheckConstraint("disposal_expense >= 0", name="disposal_expense_non_negative"),
    )

    asset_code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    specification: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    location: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    department_aux_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auxiliary_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    purchase_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_depreciation_period: Mapped[str] = mapped_column(String(7), nullable=False)
    depreciation_method: Mapped[str] = mapped_column(
        String(32), nullable=False, default=DepreciationMethod.STRAIGHT_LINE.value
    )
    original_value: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    salvage_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.050000")
    )
    salvage_value: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    useful_life_months: Mapped[int] = mapped_column(Integer, nullable=False)
    initial_accumulated_depreciation: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    accumulated_depreciation: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    impairment_reserve: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    depreciated_months: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    asset_account_code: Mapped[str] = mapped_column(String(32), nullable=False, default="1601")
    accumulated_dep_account_code: Mapped[str] = mapped_column(
        String(32), nullable=False, default="1602"
    )
    expense_account_code: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=FixedAssetStatus.ACTIVE.value
    )
    disposal_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    disposal_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    disposal_income: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    disposal_expense: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    disposal_voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="SET NULL"),
        nullable=True,
    )
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    changes: Mapped[list["FixedAssetChange"]] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        order_by="FixedAssetChange.change_date.desc(), FixedAssetChange.created_at.desc()",
    )
    depreciation_records: Mapped[list["DepreciationRecord"]] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        order_by="DepreciationRecord.period.desc()",
    )


class FixedAssetChange(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """固定资产卡片变动与处置留痕记录。"""

    __tablename__ = "fixed_asset_changes"
    __table_args__ = (
        Index("ix_fixed_asset_changes_tenant_book_asset", "tenant_id", "book_id", "asset_id"),
        CheckConstraint(
            "change_type IN ('ORIGINAL_VALUE','USEFUL_LIFE','SALVAGE_RATE','DEPARTMENT',"
            "'EXPENSE_ACCOUNT','METHOD','STATUS_PAUSE','STATUS_RESUME','DISPOSAL','SCRAP')",
            name="change_type_valid",
        ),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
    )

    asset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("fixed_assets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    change_date: Mapped[date] = mapped_column(Date, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    change_type: Mapped[str] = mapped_column(String(32), nullable=False)
    before_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    after_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    asset: Mapped["FixedAsset"] = relationship(back_populates="changes")


class DepreciationRecord(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """固定资产月度折旧计提记录（每张卡片每期间唯一防重）。"""

    __tablename__ = "depreciation_records"
    __table_args__ = (
        UniqueConstraint("asset_id", "period", name="uq_depreciation_records_asset_period"),
        Index("ix_depreciation_records_tenant_book_period", "tenant_id", "book_id", "period"),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
        CheckConstraint("depreciation_amount >= 0", name="dep_amount_non_negative"),
        CheckConstraint("ending_net_value >= 0", name="ending_net_non_negative"),
    )

    asset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("fixed_assets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    depreciation_method: Mapped[str] = mapped_column(String(32), nullable=False)
    opening_original_value: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    opening_accumulated_depreciation: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    depreciation_amount: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    ending_accumulated_depreciation: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    ending_net_value: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    expense_account_code: Mapped[str] = mapped_column(String(32), nullable=False)
    department_aux_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auxiliary_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    asset: Mapped["FixedAsset"] = relationship(back_populates="depreciation_records")
