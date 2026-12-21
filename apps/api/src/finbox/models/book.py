"""企业账套、会计期间与辅助核算档案模型。"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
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

from finbox.core.database import Base, TenantBookMixin, TimestampMixin, UUIDMixin


class AccountingStandard(StrEnum):
    SMALL_ENTERPRISE = "SMALL_ENTERPRISE"
    ENTERPRISE = "ENTERPRISE"


class TaxpayerType(StrEnum):
    SMALL_SCALE = "SMALL_SCALE"
    GENERAL = "GENERAL"


class VatFilingFrequency(StrEnum):
    MONTHLY = "MONTHLY"
    QUARTERLY = "QUARTERLY"


class BookStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class PeriodStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    LOCKED = "LOCKED"


class AuxType(StrEnum):
    CUSTOMER = "CUSTOMER"
    SUPPLIER = "SUPPLIER"
    DEPARTMENT = "DEPARTMENT"
    PROJECT = "PROJECT"
    EMPLOYEE = "EMPLOYEE"


class Book(Base, UUIDMixin, TimestampMixin):
    """独立核算账套（对应单一纳税主体）。"""

    __tablename__ = "books"
    __table_args__ = (
        UniqueConstraint("tenant_id", "credit_code", name="uq_books_tenant_credit_code"),
        CheckConstraint(
            "accounting_standard IN ('SMALL_ENTERPRISE','ENTERPRISE')",
            name="standard_valid",
        ),
        CheckConstraint("taxpayer_type IN ('SMALL_SCALE','GENERAL')", name="taxpayer_valid"),
        CheckConstraint(
            "vat_filing_frequency IN ('MONTHLY','QUARTERLY')",
            name="vat_frequency_valid",
        ),
        CheckConstraint("status IN ('ACTIVE','ARCHIVED')", name="status_valid"),
        CheckConstraint(
            "start_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name="start_period_format",
        ),
        CheckConstraint(
            "current_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name="current_period_format",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    credit_code: Mapped[str] = mapped_column(String(18), nullable=False)
    accounting_standard: Mapped[str] = mapped_column(
        String(32), nullable=False, default=AccountingStandard.SMALL_ENTERPRISE.value
    )
    taxpayer_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=TaxpayerType.SMALL_SCALE.value
    )
    vat_filing_frequency: Mapped[str] = mapped_column(
        String(32), nullable=False, default=VatFilingFrequency.QUARTERLY.value
    )
    start_period: Mapped[str] = mapped_column(String(7), nullable=False)
    current_period: Mapped[str] = mapped_column(String(7), nullable=False)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="CNY")
    region_code: Mapped[str] = mapped_column(String(12), nullable=False, default="310000")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=BookStatus.ACTIVE.value)
    opening_balanced: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    opening_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


class FiscalPeriod(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """会计期间状态机（OPEN -> CLOSED -> LOCKED）。"""

    __tablename__ = "fiscal_periods"
    __table_args__ = (
        UniqueConstraint("book_id", "period", name="uq_fiscal_periods_book_period"),
        Index("ix_fiscal_periods_tenant_book", "tenant_id", "book_id"),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
        CheckConstraint("month >= 1 AND month <= 12", name="month_range"),
        CheckConstraint("status IN ('OPEN','CLOSED','LOCKED')", name="status_valid"),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=PeriodStatus.OPEN.value)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class AuxiliaryItem(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """五维辅助核算档案（客户/供应商/部门/项目/员工）。"""

    __tablename__ = "auxiliary_items"
    __table_args__ = (
        UniqueConstraint("book_id", "aux_type", "code", name="uq_auxiliary_items_book_type_code"),
        Index("ix_auxiliary_items_tenant_book", "tenant_id", "book_id"),
        CheckConstraint(
            "aux_type IN ('CUSTOMER','SUPPLIER','DEPARTMENT','PROJECT','EMPLOYEE')",
            name="aux_type_valid",
        ),
    )

    aux_type: Mapped[str] = mapped_column(String(32), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    tax_no: Mapped[str | None] = mapped_column(String(32), nullable=True)
    contact_info: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
