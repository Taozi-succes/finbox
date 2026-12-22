"""一人公司股东往来台账与报税待办清单数据表迁移。

Revision ID: 20261222_0008
Revises: 20261222_0007
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261222_0008"
down_revision: str | None = "20261222_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "owner_transactions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("tx_type", sa.String(length=24), nullable=False),
        sa.Column("tx_date", sa.Date(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("counterparty_name", sa.String(length=64), nullable=False),
        sa.Column("expense_account_code", sa.String(length=32), nullable=True),
        sa.Column("bank_account_code", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("payment_channel", sa.String(length=32), nullable=False),
        sa.Column("has_invoice", sa.Boolean(), nullable=False),
        sa.Column("invoice_no", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("voucher_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "tx_type IN ('ADVANCE_EXPENSE','REIMBURSEMENT','OWNER_LOAN_IN',"
            "'OWNER_LOAN_OUT','OWNER_REPAY_IN')",
            name=op.f("ck_owner_transactions_tx_type_valid"),
        ),
        sa.CheckConstraint(
            "payment_channel IN ('PERSONAL_WECHAT','PERSONAL_ALIPAY','PERSONAL_CARD',"
            "'CORPORATE_BANK','CASH')",
            name=op.f("ck_owner_transactions_payment_channel_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT','VOUCHERED')",
            name=op.f("ck_owner_transactions_status_valid"),
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_owner_transactions_amount_positive")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_owner_transactions_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_owner_transactions_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_owner_transactions_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_owner_transactions_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_owner_transactions")),
    )
    op.create_index(
        "ix_owner_txns_tenant_book", "owner_transactions", ["tenant_id", "book_id"]
    )
    op.create_index("ix_owner_txns_book_period", "owner_transactions", ["book_id", "period"])

    op.create_table(
        "tax_filing_checklists",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("item_code", sa.String(length=48), nullable=False),
        sa.Column("is_completed", sa.Boolean(), nullable=False),
        sa.Column("is_zero_filing", sa.Boolean(), nullable=False),
        sa.Column("receipt_no", sa.String(length=64), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_tax_filing_checklists_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_tax_filing_checklists_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["completed_by"],
            ["users.id"],
            name=op.f("fk_tax_filing_checklists_completed_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_filing_checklists")),
        sa.UniqueConstraint(
            "book_id", "period", "item_code", name="uq_tax_checklists_book_period_item"
        ),
    )
    op.create_index("ix_tax_checklists_book_period", "tax_filing_checklists", ["book_id", "period"])


def downgrade() -> None:
    op.drop_index("ix_tax_checklists_book_period", table_name="tax_filing_checklists")
    op.drop_table("tax_filing_checklists")
    op.drop_index("ix_owner_txns_book_period", table_name="owner_transactions")
    op.drop_index("ix_owner_txns_tenant_book", table_name="owner_transactions")
    op.drop_table("owner_transactions")
