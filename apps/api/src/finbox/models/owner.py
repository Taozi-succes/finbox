"""一人公司股东往来与个人垫付报销台账模型。"""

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


class OwnerTxType(StrEnum):
    ADVANCE_EXPENSE = "ADVANCE_EXPENSE"
    REIMBURSEMENT = "REIMBURSEMENT"
    OWNER_LOAN_IN = "OWNER_LOAN_IN"
    OWNER_LOAN_OUT = "OWNER_LOAN_OUT"
    OWNER_REPAY_IN = "OWNER_REPAY_IN"


class OwnerPaymentChannel(StrEnum):
    PERSONAL_WECHAT = "PERSONAL_WECHAT"
    PERSONAL_ALIPAY = "PERSONAL_ALIPAY"
    PERSONAL_CARD = "PERSONAL_CARD"
    CORPORATE_BANK = "CORPORATE_BANK"
    CASH = "CASH"


class OwnerTxStatus(StrEnum):
    DRAFT = "DRAFT"
    VOUCHERED = "VOUCHERED"


class OwnerTransaction(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """股东往来台账（垫付费用、偿还垫付、股东借入、股东临时借款与归还）。"""

    __tablename__ = "owner_transactions"
    __table_args__ = (
        Index("ix_owner_txns_tenant_book", "tenant_id", "book_id"),
        Index("ix_owner_txns_book_period", "book_id", "period"),
        CheckConstraint(
            "tx_type IN ('ADVANCE_EXPENSE','REIMBURSEMENT','OWNER_LOAN_IN',"
            "'OWNER_LOAN_OUT','OWNER_REPAY_IN')",
            name="tx_type_valid",
        ),
        CheckConstraint(
            "payment_channel IN ('PERSONAL_WECHAT','PERSONAL_ALIPAY','PERSONAL_CARD',"
            "'CORPORATE_BANK','CASH')",
            name="payment_channel_valid",
        ),
        CheckConstraint("status IN ('DRAFT','VOUCHERED')", name="status_valid"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )

    tx_type: Mapped[str] = mapped_column(String(24), nullable=False)
    tx_date: Mapped[date] = mapped_column(Date, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    counterparty_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="股东本人"
    )
    expense_account_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    bank_account_code: Mapped[str] = mapped_column(String(32), nullable=False, default="1002")
    amount: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    payment_channel: Mapped[str] = mapped_column(String(32), nullable=False)
    has_invoice: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    invoice_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    summary: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=OwnerTxStatus.DRAFT.value
    )
    voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class OwnerCapitalMethod(StrEnum):
    MONETARY = "MONETARY"
    INTANGIBLE = "INTANGIBLE"
    EQUIPMENT = "EQUIPMENT"
    OTHER = "OTHER"


class OwnerCapitalProfile(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """新《公司法》5 年实缴资本配置档案（每账套一条）。"""

    __tablename__ = "owner_capital_profiles"
    __table_args__ = (
        UniqueConstraint("book_id", name="uq_owner_capital_profiles_book_id"),
        CheckConstraint("subscribed_capital >= 0", name="subscribed_capital_non_negative"),
    )

    subscribed_capital: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    established_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    paid_in_deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    shareholder_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="股东本人"
    )
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")


class OwnerCapitalContribution(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """股东实缴出资记录（可联动生成实收资本凭证与营业账簿印花税）。"""

    __tablename__ = "owner_capital_contributions"
    __table_args__ = (
        Index("ix_owner_capital_contribs_book_date", "book_id", "contribution_date"),
        CheckConstraint(
            "method IN ('MONETARY','INTANGIBLE','EQUIPMENT','OTHER')",
            name="capital_method_valid",
        ),
        CheckConstraint("status IN ('DRAFT','VOUCHERED')", name="capital_status_valid"),
        CheckConstraint("amount > 0", name="capital_amount_positive"),
    )

    contribution_date: Mapped[date] = mapped_column(Date, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    shareholder_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="股东本人"
    )
    method: Mapped[str] = mapped_column(
        String(24), nullable=False, default=OwnerCapitalMethod.MONETARY.value
    )
    amount: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    bank_account_code: Mapped[str] = mapped_column(String(32), nullable=False, default="1002")
    bank_receipt_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    summary: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=OwnerTxStatus.DRAFT.value
    )
    voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("vouchers.id", ondelete="SET NULL"), nullable=True
    )
    stamp_duty_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("stamp_duty_entries.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
