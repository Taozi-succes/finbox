"""一人公司 5 年实缴资本档案与股东出资记录数据表迁移。

Revision ID: 20261222_0009
Revises: 20261222_0008
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261222_0009"
down_revision: str | None = "20261222_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "owner_capital_profiles",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("subscribed_capital", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("established_date", sa.Date(), nullable=True),
        sa.Column("paid_in_deadline", sa.Date(), nullable=True),
        sa.Column("shareholder_name", sa.String(length=64), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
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
            "subscribed_capital >= 0",
            name=op.f("ck_owner_capital_profiles_subscribed_capital_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_owner_capital_profiles_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_owner_capital_profiles_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_owner_capital_profiles")),
        sa.UniqueConstraint("book_id", name="uq_owner_capital_profiles_book_id"),
    )

    op.create_table(
        "owner_capital_contributions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("contribution_date", sa.Date(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("shareholder_name", sa.String(length=64), nullable=False),
        sa.Column("method", sa.String(length=24), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("bank_account_code", sa.String(length=32), nullable=False),
        sa.Column("bank_receipt_no", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("voucher_id", sa.Uuid(), nullable=True),
        sa.Column("stamp_duty_entry_id", sa.Uuid(), nullable=True),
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
            "method IN ('MONETARY','INTANGIBLE','EQUIPMENT','OTHER')",
            name=op.f("ck_owner_capital_contributions_capital_method_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT','VOUCHERED')",
            name=op.f("ck_owner_capital_contributions_capital_status_valid"),
        ),
        sa.CheckConstraint(
            "amount > 0",
            name=op.f("ck_owner_capital_contributions_capital_amount_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_owner_capital_contributions_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_owner_capital_contributions_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_owner_capital_contributions_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["stamp_duty_entry_id"],
            ["stamp_duty_entries.id"],
            name=op.f("fk_owner_capital_contributions_stamp_duty_entry_id_stamp_duty_entries"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_owner_capital_contributions_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_owner_capital_contributions")),
    )
    op.create_index(
        "ix_owner_capital_contribs_book_date",
        "owner_capital_contributions",
        ["book_id", "contribution_date"],
    )


def downgrade() -> None:
    op.drop_index("ix_owner_capital_contribs_book_date", table_name="owner_capital_contributions")
    op.drop_table("owner_capital_contributions")
    op.drop_table("owner_capital_profiles")
