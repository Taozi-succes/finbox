"""轻量业务合同、分期收付款计划与发票/流水核销数据模型。"""

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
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


class ContractDirection(StrEnum):
    SALES = "SALES"
    PURCHASE = "PURCHASE"


class ContractStatus(StrEnum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    TERMINATED = "TERMINATED"


class ContractStampDutyItem(StrEnum):
    SALES_PURCHASE = "SALES_PURCHASE"
    TECH_CONTRACT = "TECH_CONTRACT"
    PROCESSING = "PROCESSING"
    LEASE_CONTRACT = "LEASE_CONTRACT"
    LOAN_CONTRACT = "LOAN_CONTRACT"
    NONE = "NONE"


class ContractPaymentChannel(StrEnum):
    CORPORATE_BANK = "CORPORATE_BANK"
    PERSONAL_WECHAT = "PERSONAL_WECHAT"
    PERSONAL_ALIPAY = "PERSONAL_ALIPAY"
    CASH = "CASH"
    OTHER = "OTHER"


class Contract(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """业务合同主表（关联印花税、原件归档、AI 提取摘要与核销计划）。"""

    __tablename__ = "contracts"
    __table_args__ = (
        UniqueConstraint("book_id", "contract_no", name="uq_contracts_book_contract_no"),
        Index(
            "ix_contracts_tenant_book_dir_status",
            "tenant_id",
            "book_id",
            "direction",
            "status",
        ),
        CheckConstraint("direction IN ('SALES','PURCHASE')", name="direction_valid"),
        CheckConstraint(
            "status IN ('DRAFT','ACTIVE','COMPLETED','TERMINATED')",
            name="status_valid",
        ),
        CheckConstraint("total_amount > 0", name="total_amount_positive"),
        CheckConstraint("amount_excl_tax >= 0", name="amount_excl_tax_non_negative"),
        CheckConstraint("tax_amount >= 0", name="tax_amount_non_negative"),
        CheckConstraint(
            "amount_excl_tax + tax_amount = total_amount",
            name="amount_sum_valid",
        ),
        CheckConstraint("file_size >= 0", name="file_size_non_negative"),
        CheckConstraint(
            "stamp_duty_item_code IS NULL OR stamp_duty_item_code IN ("
            "'SALES_PURCHASE','TECH_CONTRACT','PROCESSING',"
            "'LEASE_CONTRACT','LOAN_CONTRACT','NONE')",
            name="stamp_duty_item_valid",
        ),
    )

    contract_no: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ContractStatus.ACTIVE.value
    )
    counterparty_name: Mapped[str] = mapped_column(String(128), nullable=False)
    counterparty_tax_no: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    aux_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auxiliary_items.id", ondelete="SET NULL"),
        nullable=True,
    )

    sign_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    total_amount: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    tax_rate: Mapped[Decimal | None] = mapped_column(RATE_TYPE, nullable=True)
    amount_excl_tax: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )

    stamp_duty_item_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    stamp_duty_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("stamp_duty_entries.id", ondelete="SET NULL"),
        nullable=True,
    )

    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_format: Mapped[str | None] = mapped_column(String(16), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True, unique=True)

    ai_extracted_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    milestones: Mapped[list["ContractMilestone"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        order_by="ContractMilestone.stage_no",
    )
    invoice_links: Mapped[list["ContractInvoiceLink"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
    )
    payment_links: Mapped[list["ContractPaymentLink"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
    )


class ContractMilestone(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """合同分期收付款计划节点。"""

    __tablename__ = "contract_milestones"
    __table_args__ = (
        UniqueConstraint("contract_id", "stage_no", name="uq_contract_milestones_contract_stage"),
        Index("ix_contract_milestones_book_contract", "book_id", "contract_id"),
        CheckConstraint("stage_no >= 1", name="stage_no_positive"),
        CheckConstraint("planned_amount > 0", name="planned_amount_positive"),
        CheckConstraint(
            "ratio_pct IS NULL OR (ratio_pct >= 0 AND ratio_pct <= 100)",
            name="ratio_pct_range",
        ),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("contracts.id", ondelete="CASCADE"),
        nullable=False,
    )
    stage_no: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    ratio_pct: Mapped[Decimal | None] = mapped_column(MONEY_TYPE, nullable=True)
    planned_amount: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    trigger_condition: Mapped[str] = mapped_column(String(255), nullable=False, default="")

    contract: Mapped["Contract"] = relationship(back_populates="milestones")


class ContractInvoiceLink(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """合同与数电票多对多核销关联表。"""

    __tablename__ = "contract_invoice_links"
    __table_args__ = (
        UniqueConstraint("contract_id", "invoice_id", name="uq_contract_invoice_links_pair"),
        Index("ix_contract_invoice_links_book_contract", "book_id", "contract_id"),
        Index("ix_contract_invoice_links_invoice", "invoice_id"),
        CheckConstraint("allocated_amount != 0", name="allocated_amount_nonzero"),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("contracts.id", ondelete="CASCADE"),
        nullable=False,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
    )
    allocated_amount: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    note: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    contract: Mapped["Contract"] = relationship(back_populates="invoice_links")


class ContractPaymentLink(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """合同与银行流水或手工收付款核销关联表。"""

    __tablename__ = "contract_payment_links"
    __table_args__ = (
        Index("ix_contract_payment_links_book_contract", "book_id", "contract_id"),
        Index("ix_contract_payment_links_bank_txn", "bank_transaction_id"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint(
            "channel IN ('CORPORATE_BANK','PERSONAL_WECHAT','PERSONAL_ALIPAY','CASH','OTHER')",
            name="channel_valid",
        ),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("contracts.id", ondelete="CASCADE"),
        nullable=False,
    )
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("contract_milestones.id", ondelete="SET NULL"),
        nullable=True,
    )
    bank_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bank_transactions.id", ondelete="CASCADE"),
        nullable=True,
    )
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    channel: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ContractPaymentChannel.CORPORATE_BANK.value
    )
    note: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    contract: Mapped["Contract"] = relationship(back_populates="payment_links")
