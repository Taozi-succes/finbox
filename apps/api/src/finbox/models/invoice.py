"""数电票（XML/PDF/OFD）台账与明细行数据模型。"""

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from finbox.core.database import (
    MONEY_TYPE,
    QUANTITY_TYPE,
    RATE_TYPE,
    Base,
    TenantBookMixin,
    TimestampMixin,
    UUIDMixin,
)


class InvoiceDirection(StrEnum):
    INPUT = "INPUT"
    OUTPUT = "OUTPUT"


class InvoiceType(StrEnum):
    VAT_SPECIAL = "VAT_SPECIAL"
    VAT_NORMAL = "VAT_NORMAL"
    DIGITAL_SPECIAL = "DIGITAL_SPECIAL"
    DIGITAL_NORMAL = "DIGITAL_NORMAL"


class InvoiceFileFormat(StrEnum):
    XML = "XML"
    PDF = "PDF"
    OFD = "OFD"
    MANUAL = "MANUAL"


class InvoiceTitleCheckStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    MISMATCH = "MISMATCH"


class InvoiceStatus(StrEnum):
    PENDING = "PENDING"
    VOUCHERED = "VOUCHERED"
    VOIDED = "VOIDED"


class Invoice(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """数电票与增值税发票台账（文件 SHA-256 与发票号双重防重）。"""

    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("book_id", "invoice_no", name="uq_invoices_book_invoice_no"),
        Index(
            "uq_invoices_book_file_sha256",
            "book_id",
            "file_sha256",
            unique=True,
            postgresql_where=text("file_sha256 IS NOT NULL"),
        ),
        Index("ix_invoices_tenant_book_period", "tenant_id", "book_id", "period"),
        Index(
            "ix_invoices_tenant_book_status",
            "tenant_id",
            "book_id",
            "direction",
            "status",
        ),
        CheckConstraint("direction IN ('INPUT','OUTPUT')", name="direction_valid"),
        CheckConstraint(
            "invoice_type IN ('VAT_SPECIAL','VAT_NORMAL','DIGITAL_SPECIAL','DIGITAL_NORMAL')",
            name="invoice_type_valid",
        ),
        CheckConstraint(
            "file_format IN ('XML','PDF','OFD','MANUAL')",
            name="file_format_valid",
        ),
        CheckConstraint(
            "title_check_status IN ('PASS','WARN','MISMATCH')",
            name="title_check_status_valid",
        ),
        CheckConstraint(
            "status IN ('PENDING','VOUCHERED','VOIDED')",
            name="status_valid",
        ),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
        CheckConstraint("file_size >= 0", name="file_size_non_negative"),
        CheckConstraint(
            "amount_excl_tax + tax_amount = total_amount",
            name="amount_sum_valid",
        ),
    )

    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    invoice_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=InvoiceType.DIGITAL_NORMAL.value
    )
    invoice_no: Mapped[str] = mapped_column(String(32), nullable=False)
    invoice_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)

    buyer_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    buyer_tax_no: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    seller_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    seller_tax_no: Mapped[str] = mapped_column(String(32), nullable=False, default="")

    amount_excl_tax: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    tax_rate: Mapped[Decimal | None] = mapped_column(RATE_TYPE, nullable=True)
    tax_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    is_red_letter: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")

    title_check_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InvoiceTitleCheckStatus.PASS.value
    )
    title_check_message: Mapped[str] = mapped_column(String(500), nullable=False, default="")

    file_format: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InvoiceFileFormat.MANUAL.value
    )
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True, unique=True)

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InvoiceStatus.PENDING.value
    )
    suggested_account_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    suggested_account_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    suggested_confidence: Mapped[Decimal | None] = mapped_column(RATE_TYPE, nullable=True)

    aux_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    aux_item_id: Mapped[uuid.UUID | None] = mapped_column(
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
    parsed_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    items: Mapped[list["InvoiceItem"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceItem.line_no",
    )


class InvoiceItem(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """数电票货物或应税劳务明细行。"""

    __tablename__ = "invoice_items"
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_no", name="uq_invoice_items_invoice_line_no"),
        Index("ix_invoice_items_tenant_book_invoice", "tenant_id", "book_id", "invoice_id"),
        CheckConstraint("line_no >= 1", name="line_no_positive"),
    )

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    goods_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    specification: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    quantity: Mapped[Decimal | None] = mapped_column(QUANTITY_TYPE, nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(RATE_TYPE, nullable=True)
    amount: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False, default=Decimal("0.00"))
    tax_rate: Mapped[Decimal | None] = mapped_column(RATE_TYPE, nullable=True)
    tax_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )

    invoice: Mapped["Invoice"] = relationship(back_populates="items")
