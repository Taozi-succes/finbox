"""Phase 3 凭证附件、模块/税期锁账与红字冲销唯一索引。

Revision ID: 20261221_0003
Revises: 20261221_0002
Create Date: 2026-12-21 18:15:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261221_0003"
down_revision: str | None = "20261221_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_vouchers_reversal_of_id",
        "vouchers",
        ["reversal_of_id"],
        unique=True,
        postgresql_where=sa.text("reversal_of_id IS NOT NULL"),
    )

    op.create_table(
        "voucher_attachments",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("voucher_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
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
            "file_size >= 0", name=op.f("ck_voucher_attachments_file_size_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_voucher_attachments_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_voucher_attachments_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_voucher_attachments_voucher_id_vouchers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            name=op.f("fk_voucher_attachments_uploaded_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_voucher_attachments")),
        sa.UniqueConstraint("storage_key", name=op.f("uq_voucher_attachments_storage_key")),
    )
    op.create_index(
        "ix_voucher_attachments_tenant_book_voucher",
        "voucher_attachments",
        ["tenant_id", "book_id", "voucher_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_voucher_attachments_tenant_id"),
        "voucher_attachments",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_voucher_attachments_book_id"),
        "voucher_attachments",
        ["book_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_voucher_attachments_voucher_id"),
        "voucher_attachments",
        ["voucher_id"],
        unique=False,
    )

    op.create_table(
        "transaction_locks",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("module", sa.String(length=32), nullable=False),
        sa.Column("lock_date", sa.Date(), nullable=False),
        sa.Column("lock_period", sa.String(length=7), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("locked_by", sa.Uuid(), nullable=True),
        sa.Column(
            "locked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("unlocked_by", sa.Uuid(), nullable=True),
        sa.Column("unlocked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unlock_reason", sa.String(length=500), nullable=True),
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
            "module IN ('ALL','LEDGER','INVOICE','BANKING','PAYROLL','ASSET','TAX')",
            name=op.f("ck_transaction_locks_module_valid"),
        ),
        sa.CheckConstraint(
            "lock_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_transaction_locks_lock_period_format"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_transaction_locks_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_transaction_locks_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["locked_by"],
            ["users.id"],
            name=op.f("fk_transaction_locks_locked_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["unlocked_by"],
            ["users.id"],
            name=op.f("fk_transaction_locks_unlocked_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transaction_locks")),
    )
    op.create_index(
        "ix_transaction_locks_tenant_book_active",
        "transaction_locks",
        ["tenant_id", "book_id", "module", "is_active"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transaction_locks_tenant_id"),
        "transaction_locks",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transaction_locks_book_id"),
        "transaction_locks",
        ["book_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_transaction_locks_book_id"), table_name="transaction_locks")
    op.drop_index(op.f("ix_transaction_locks_tenant_id"), table_name="transaction_locks")
    op.drop_index("ix_transaction_locks_tenant_book_active", table_name="transaction_locks")
    op.drop_table("transaction_locks")

    op.drop_index(op.f("ix_voucher_attachments_voucher_id"), table_name="voucher_attachments")
    op.drop_index(op.f("ix_voucher_attachments_book_id"), table_name="voucher_attachments")
    op.drop_index(op.f("ix_voucher_attachments_tenant_id"), table_name="voucher_attachments")
    op.drop_index(
        "ix_voucher_attachments_tenant_book_voucher",
        table_name="voucher_attachments",
    )
    op.drop_table("voucher_attachments")

    op.drop_index("uq_vouchers_reversal_of_id", table_name="vouchers")
