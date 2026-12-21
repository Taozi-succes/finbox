"""不可变复式记账总账核心模型（科目、凭证、分录、期间余额）。"""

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


class AccountCategory(StrEnum):
    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    EQUITY = "EQUITY"
    COST = "COST"
    PROFIT_LOSS = "PROFIT_LOSS"


class NormalBalance(StrEnum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class CashFlowFlag(StrEnum):
    CASH = "CASH"
    NON_CASH = "NON_CASH"


class VoucherStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    POSTED = "POSTED"


class VoucherSourceType(StrEnum):
    MANUAL = "MANUAL"
    INVOICE = "INVOICE"
    BANKING = "BANKING"
    PAYROLL = "PAYROLL"
    ASSET = "ASSET"
    CLOSING = "CLOSING"
    OPENING = "OPENING"
    REVERSAL = "REVERSAL"


class Account(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """账套多级会计科目。"""

    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("book_id", "code", name="uq_accounts_book_code"),
        Index("ix_accounts_tenant_book", "tenant_id", "book_id"),
        CheckConstraint("level >= 1", name="level_positive"),
        CheckConstraint(
            "category IN ('ASSET','LIABILITY','EQUITY','COST','PROFIT_LOSS')",
            name="category_valid",
        ),
        CheckConstraint("normal_balance IN ('DEBIT','CREDIT')", name="normal_balance_valid"),
        CheckConstraint("cash_flow_flag IN ('CASH','NON_CASH')", name="cash_flow_flag_valid"),
    )

    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    normal_balance: Mapped[str] = mapped_column(String(16), nullable=False)
    is_leaf: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    aux_types: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    cash_flow_flag: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CashFlowFlag.NON_CASH.value
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Voucher(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """记账凭证头表（数据库层强制借贷必平）。"""

    __tablename__ = "vouchers"
    __table_args__ = (
        UniqueConstraint(
            "book_id",
            "period",
            "voucher_word",
            "voucher_no",
            name="uq_vouchers_book_period_word_no",
        ),
        Index("ix_vouchers_tenant_book_period", "tenant_id", "book_id", "period"),
        CheckConstraint("voucher_no >= 1", name="voucher_no_positive"),
        CheckConstraint("attachment_count >= 0", name="attachment_count_non_negative"),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
        CheckConstraint("status IN ('DRAFT','APPROVED','POSTED')", name="status_valid"),
        CheckConstraint(
            "source_type IN ('MANUAL','INVOICE','BANKING','PAYROLL','ASSET',"
            "'CLOSING','OPENING','REVERSAL')",
            name="source_type_valid",
        ),
        CheckConstraint("total_debit >= 0 AND total_credit >= 0", name="non_negative_totals"),
        CheckConstraint("total_debit = total_credit", name="balanced"),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    voucher_word: Mapped[str] = mapped_column(String(8), nullable=False, default="记")
    voucher_no: Mapped[int] = mapped_column(Integer, nullable=False)
    voucher_date: Mapped[date] = mapped_column(Date, nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    attachment_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=VoucherStatus.DRAFT.value
    )
    is_reversed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reversal_of_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="RESTRICT"),
        nullable=True,
    )
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=VoucherSourceType.MANUAL.value
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    total_debit: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_credit: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    lines: Mapped[list["VoucherLine"]] = relationship(
        back_populates="voucher",
        cascade="all, delete-orphan",
        order_by="VoucherLine.line_no",
    )


class VoucherLine(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """记账凭证分录行（数据库层强制单边非零非负）。"""

    __tablename__ = "voucher_lines"
    __table_args__ = (
        UniqueConstraint("voucher_id", "line_no", name="uq_voucher_lines_voucher_line_no"),
        Index("ix_voucher_lines_tenant_book_account", "tenant_id", "book_id", "account_id"),
        CheckConstraint("line_no >= 1", name="line_no_positive"),
        CheckConstraint("debit_amount >= 0 AND credit_amount >= 0", name="non_negative_amounts"),
        CheckConstraint("NOT (debit_amount > 0 AND credit_amount > 0)", name="single_side"),
        CheckConstraint("(debit_amount > 0 OR credit_amount > 0)", name="non_zero_amount"),
    )

    voucher_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    debit_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    credit_amount: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    quantity: Mapped[Decimal | None] = mapped_column(QUANTITY_TYPE, nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(RATE_TYPE, nullable=True)
    aux_items: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    voucher: Mapped["Voucher"] = relationship(back_populates="lines")


class PeriodAccountBalance(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """期间科目及辅助核算增量余额汇总表（毫秒级账簿与报表底座）。"""

    __tablename__ = "period_account_balances"
    __table_args__ = (
        UniqueConstraint(
            "book_id",
            "period",
            "account_id",
            "aux_hash",
            name="uq_period_balances_book_period_account_aux",
        ),
        Index("ix_period_balances_tenant_book_period", "tenant_id", "book_id", "period"),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # 空字符串 '' 表示科目级总余额，其余为规范化辅助组合 SHA-256 哈希
    aux_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    aux_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    opening_debit: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    opening_credit: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    period_debit: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    period_credit: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ending_debit: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ending_credit: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ytd_debit: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False, default=Decimal("0.00"))
    ytd_credit: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False, default=Decimal("0.00"))
