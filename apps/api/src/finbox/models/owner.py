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
