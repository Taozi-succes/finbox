"""银行账户、自动归类规则与银行流水 5 步状态机数据模型。"""

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from finbox.core.database import (
    MONEY_TYPE,
    Base,
    TenantBookMixin,
    TimestampMixin,
    UUIDMixin,
)


class BankTxnDirection(StrEnum):
    IN = "IN"
    OUT = "OUT"


class BankRuleDirection(StrEnum):
    IN = "IN"
    OUT = "OUT"
    BOTH = "BOTH"


class BankRuleMatchField(StrEnum):
    COUNTERPARTY = "COUNTERPARTY"
    SUMMARY = "SUMMARY"
    BOTH = "BOTH"


class BankTxnStatus(StrEnum):
    IMPORTED = "IMPORTED"
    CLASSIFIED = "CLASSIFIED"
    MATCHED = "MATCHED"
    INTERNAL_TRANSFER = "INTERNAL_TRANSFER"
    VOUCHERED = "VOUCHERED"
    IGNORED = "IGNORED"


class BankAccount(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """企业银行账户（映射至 1002/1012 等活跃末级货币资金科目）。"""

    __tablename__ = "bank_accounts"
    __table_args__ = (
        UniqueConstraint("book_id", "account_no", name="uq_bank_accounts_book_account_no"),
        Index("ix_bank_accounts_tenant_book", "tenant_id", "book_id"),
    )

    bank_name: Mapped[str] = mapped_column(String(128), nullable=False)
    account_name: Mapped[str] = mapped_column(String(128), nullable=False)
    account_no: Mapped[str] = mapped_column(String(64), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    opening_bank_balance: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="CNY")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class BankClassificationRule(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """银行流水自动归类规则模板。"""

    __tablename__ = "bank_classification_rules"
    __table_args__ = (
        Index("ix_bank_rules_tenant_book_priority", "tenant_id", "book_id", "priority"),
        CheckConstraint("priority >= 1", name="priority_positive"),
        CheckConstraint("direction IN ('IN','OUT','BOTH')", name="direction_valid"),
        CheckConstraint(
            "match_field IN ('COUNTERPARTY','SUMMARY','BOTH')",
            name="match_field_valid",
        ),
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    direction: Mapped[str] = mapped_column(
        String(16), nullable=False, default=BankRuleDirection.BOTH.value
    )
    match_field: Mapped[str] = mapped_column(
        String(16), nullable=False, default=BankRuleMatchField.BOTH.value
    )
    match_keyword: Mapped[str] = mapped_column(String(255), nullable=False)
    target_account_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    aux_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    aux_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auxiliary_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_internal_transfer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary_template: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class BankTransaction(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """银行流水明细与 5 步对账状态机。"""

    __tablename__ = "bank_transactions"
    __table_args__ = (
        UniqueConstraint(
            "book_id",
            "bank_account_id",
            "dedup_hash",
            name="uq_bank_txns_book_account_dedup",
        ),
        Index(
            "ix_bank_txns_tenant_book_acct_period",
            "tenant_id",
            "book_id",
            "bank_account_id",
            "period",
        ),
        Index("ix_bank_txns_tenant_book_status", "tenant_id", "book_id", "status"),
        CheckConstraint("direction IN ('IN','OUT')", name="direction_valid"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
        CheckConstraint(
            "status IN ("
            "'IMPORTED','CLASSIFIED','MATCHED','INTERNAL_TRANSFER','VOUCHERED','IGNORED')",
            name="status_valid",
        ),
    )

    bank_account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    txn_date: Mapped[date] = mapped_column(Date, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    balance_after: Mapped[Decimal | None] = mapped_column(MONEY_TYPE, nullable=True)

    counterparty_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    counterparty_account: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    bank_serial_no: Mapped[str] = mapped_column(String(128), nullable=False, default="")

    dedup_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)

    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=BankTxnStatus.IMPORTED.value
    )
    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bank_classification_rules.id", ondelete="SET NULL"),
        nullable=True,
    )
    target_account_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    matched_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )
    matched_aux_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    matched_aux_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auxiliary_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    transfer_pair_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bank_transactions.id", ondelete="SET NULL"),
        nullable=True,
    )
    voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    match_note: Mapped[str] = mapped_column(String(500), nullable=False, default="")

    is_reconciled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reconciled_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    imported_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
