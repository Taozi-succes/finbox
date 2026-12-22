"""版本化中国税收政策配置及 Phase 7 全税种核算、申报、印花税与风控体检数据模型。"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finbox.core.database import (
    MONEY_TYPE,
    RATE_TYPE,
    Base,
    TenantBookMixin,
    TimestampMixin,
    UUIDMixin,
)


class CityTier(StrEnum):
    URBAN = "URBAN"
    COUNTY = "COUNTY"
    OTHER = "OTHER"


class CitRateMode(StrEnum):
    SMALL_LOW_PROFIT = "SMALL_LOW_PROFIT"
    HIGH_TECH = "HIGH_TECH"
    STANDARD = "STANDARD"


class CitFilingFrequency(StrEnum):
    QUARTERLY = "QUARTERLY"
    MONTHLY = "MONTHLY"


class TaxFilingType(StrEnum):
    VAT_SURTAX = "VAT_SURTAX"
    CIT_PREPAY = "CIT_PREPAY"


class TaxFilingStatus(StrEnum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    FILED = "FILED"


class CitAdjustmentCategory(StrEnum):
    ADD_BACK = "ADD_BACK"
    DEDUCTION = "DEDUCTION"
    LOSS_CARRYFORWARD = "LOSS_CARRYFORWARD"


class PropertyTaxKind(StrEnum):
    STAMP_DUTY = "STAMP_DUTY"
    PROPERTY_TAX = "PROPERTY_TAX"
    LAND_USE_TAX = "LAND_USE_TAX"
    VEHICLE_VESSEL_TAX = "VEHICLE_VESSEL_TAX"


class TaxRiskLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class TaxPolicyVersion(Base, UUIDMixin, TimestampMixin):
    """按生效日期版本化存储的税收政策参数。"""

    __tablename__ = "tax_policy_versions"
    __table_args__ = (
        UniqueConstraint("policy_code", "version", name="uq_tax_policies_code_version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="effective_range_valid",
        ),
    )

    policy_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    rules: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class BookTaxProfile(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """账套级税务档案与风控阈值配置。"""

    __tablename__ = "book_tax_profiles"
    __table_args__ = (
        UniqueConstraint("book_id", name="uq_book_tax_profiles_book"),
        Index("ix_book_tax_profiles_tenant_book", "tenant_id", "book_id"),
        CheckConstraint("city_tier IN ('URBAN','COUNTY','OTHER')", name="city_tier_valid"),
        CheckConstraint(
            "cit_rate_mode IN ('SMALL_LOW_PROFIT','HIGH_TECH','STANDARD')",
            name="cit_rate_mode_valid",
        ),
        CheckConstraint(
            "cit_filing_frequency IN ('QUARTERLY','MONTHLY')",
            name="cit_filing_frequency_valid",
        ),
        CheckConstraint(
            "employee_count_override IS NULL OR employee_count_override >= 0",
            name="emp_override_non_negative",
        ),
        CheckConstraint(
            "total_assets_override IS NULL OR total_assets_override >= 0",
            name="assets_override_non_negative",
        ),
        CheckConstraint(
            "industry_vat_burden_min >= 0 AND industry_vat_burden_max >= industry_vat_burden_min",
            name="vat_burden_range_valid",
        ),
        CheckConstraint("large_balance_threshold >= 0", name="large_balance_non_negative"),
    )

    city_tier: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CityTier.URBAN.value
    )
    use_preferential_vat_rate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    surtax_reduction_eligible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    cit_rate_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default=CitRateMode.SMALL_LOW_PROFIT.value
    )
    cit_filing_frequency: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CitFilingFrequency.QUARTERLY.value
    )
    employee_count_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_assets_override: Mapped[Decimal | None] = mapped_column(MONEY_TYPE, nullable=True)
    industry_vat_burden_min: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.010000")
    )
    industry_vat_burden_max: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.080000")
    )
    large_balance_threshold: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("500000.00")
    )
    default_bank_account_code: Mapped[str] = mapped_column(
        String(32), nullable=False, default="1002"
    )
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")


class TaxFiling(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """增值税及附加、企业所得税预缴申报底稿表。"""

    __tablename__ = "tax_filings"
    __table_args__ = (
        UniqueConstraint(
            "book_id", "tax_type", "period_key", name="uq_tax_filings_book_type_period"
        ),
        Index(
            "ix_tax_filings_tenant_book_type_year",
            "tenant_id",
            "book_id",
            "tax_type",
            "tax_year",
        ),
        CheckConstraint("tax_type IN ('VAT_SURTAX','CIT_PREPAY')", name="tax_type_valid"),
        CheckConstraint("filing_frequency IN ('MONTHLY','QUARTERLY')", name="frequency_valid"),
        CheckConstraint("status IN ('DRAFT','CONFIRMED','FILED')", name="status_valid"),
        CheckConstraint(
            "period_start ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name="period_start_format",
        ),
        CheckConstraint(
            "period_end ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name="period_end_format",
        ),
    )

    tax_type: Mapped[str] = mapped_column(String(32), nullable=False)
    period_key: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start: Mapped[str] = mapped_column(String(7), nullable=False)
    period_end: Mapped[str] = mapped_column(String(7), nullable=False)
    tax_year: Mapped[int] = mapped_column(Integer, nullable=False)
    filing_frequency: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=TaxFilingStatus.DRAFT.value
    )
    due_date: Mapped[date] = mapped_column(Date, nullable=False)

    policy_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    input_overrides: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    calc_breakdown: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    taxable_base: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    exempt_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    tax_payable: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    surtax_payable: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    tax_reduction: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    credit_carryforward: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_tax_due: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )

    accrual_voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    payment_voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    filed_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    filed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    filed_receipt_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class CitAdjustment(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """企业所得税纳税调整台账（纳税调增、纳税调减、弥补亏损）。"""

    __tablename__ = "cit_adjustments"
    __table_args__ = (
        Index(
            "ix_cit_adjustments_tenant_book_year",
            "tenant_id",
            "book_id",
            "tax_year",
            "period_key",
        ),
        CheckConstraint(
            "category IN ('ADD_BACK','DEDUCTION','LOSS_CARRYFORWARD')",
            name="category_valid",
        ),
        CheckConstraint("book_amount >= 0", name="book_amount_non_negative"),
        CheckConstraint("tax_allowed_amount >= 0", name="tax_allowed_non_negative"),
        CheckConstraint("adjustment_amount >= 0", name="adjustment_amount_non_negative"),
    )

    tax_year: Mapped[int] = mapped_column(Integer, nullable=False)
    period_key: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    item_code: Mapped[str] = mapped_column(String(32), nullable=False)
    item_name: Mapped[str] = mapped_column(String(128), nullable=False)
    book_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    tax_allowed_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    adjustment_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    legal_basis: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class StampDutyEntry(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """印花税及财产和行为税税源明细台账。"""

    __tablename__ = "stamp_duty_entries"
    __table_args__ = (
        Index("ix_stamp_duty_tenant_book_period", "tenant_id", "book_id", "period"),
        CheckConstraint(
            "tax_kind IN ('STAMP_DUTY','PROPERTY_TAX','LAND_USE_TAX','VEHICLE_VESSEL_TAX')",
            name="tax_kind_valid",
        ),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
        CheckConstraint("taxable_amount >= 0", name="taxable_amount_non_negative"),
        CheckConstraint("tax_rate >= 0", name="tax_rate_non_negative"),
        CheckConstraint("gross_tax >= 0", name="gross_tax_non_negative"),
        CheckConstraint("reduction_rate >= 0 AND reduction_rate <= 1", name="reduction_rate_range"),
        CheckConstraint("reduction_amount >= 0", name="reduction_amount_non_negative"),
        CheckConstraint("net_tax >= 0", name="net_tax_non_negative"),
    )

    tax_kind: Mapped[str] = mapped_column(
        String(24), nullable=False, default=PropertyTaxKind.STAMP_DUTY.value
    )
    tax_item_code: Mapped[str] = mapped_column(String(32), nullable=False)
    tax_item_name: Mapped[str] = mapped_column(String(128), nullable=False)
    contract_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    counterparty_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    sign_date: Mapped[date] = mapped_column(Date, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    taxable_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    tax_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.000000")
    )
    gross_tax: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False, default=Decimal("0.00"))
    reduction_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.000000")
    )
    reduction_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    net_tax: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False, default=Decimal("0.00"))
    voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class TaxHealthScan(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """税务风控体检报告留痕。"""

    __tablename__ = "tax_health_scans"
    __table_args__ = (
        Index(
            "ix_tax_health_scans_tenant_book_period",
            "tenant_id",
            "book_id",
            "period",
            "created_at",
        ),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
        CheckConstraint("score >= 0 AND score <= 100", name="score_range"),
        CheckConstraint("risk_level IN ('LOW','MEDIUM','HIGH')", name="risk_level_valid"),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    risk_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TaxRiskLevel.LOW.value
    )
    total_checks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warn_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    high_risk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class TaxFilingChecklist(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """月/季报税待办与零申报完成留痕（支持回执编号记录）。"""

    __tablename__ = "tax_filing_checklists"
    __table_args__ = (
        UniqueConstraint(
            "book_id", "period", "item_code", name="uq_tax_checklists_book_period_item"
        ),
        Index("ix_tax_checklists_book_period", "book_id", "period"),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    item_code: Mapped[str] = mapped_column(String(48), nullable=False)
    is_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_zero_filing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    receipt_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
