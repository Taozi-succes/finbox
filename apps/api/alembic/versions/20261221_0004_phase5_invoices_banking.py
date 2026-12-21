"""Phase 5 数电票（XML/PDF/OFD）台账与银行流水 5 步状态机数据表。

Revision ID: 20261221_0004
Revises: 20261221_0003
Create Date: 2026-12-21 20:50:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261221_0004"
down_revision: str | None = "20261221_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "invoices",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("invoice_type", sa.String(length=32), nullable=False),
        sa.Column("invoice_no", sa.String(length=32), nullable=False),
        sa.Column("invoice_code", sa.String(length=32), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("buyer_name", sa.String(length=255), nullable=False),
        sa.Column("buyer_tax_no", sa.String(length=32), nullable=False),
        sa.Column("seller_name", sa.String(length=255), nullable=False),
        sa.Column("seller_tax_no", sa.String(length=32), nullable=False),
        sa.Column("amount_excl_tax", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tax_rate", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("tax_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("total_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("is_red_letter", sa.Boolean(), nullable=False),
        sa.Column("remark", sa.String(length=500), nullable=False),
        sa.Column("title_check_status", sa.String(length=16), nullable=False),
        sa.Column("title_check_message", sa.String(length=500), nullable=False),
        sa.Column("file_format", sa.String(length=16), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=True),
        sa.Column("content_type", sa.String(length=128), nullable=True),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=True),
        sa.Column("storage_key", sa.String(length=512), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("suggested_account_code", sa.String(length=32), nullable=True),
        sa.Column("suggested_account_reason", sa.String(length=255), nullable=False),
        sa.Column("suggested_confidence", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("aux_type", sa.String(length=32), nullable=True),
        sa.Column("aux_item_id", sa.Uuid(), nullable=True),
        sa.Column("voucher_id", sa.Uuid(), nullable=True),
        sa.Column(
            "parsed_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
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
            "direction IN ('INPUT','OUTPUT')",
            name=op.f("ck_invoices_direction_valid"),
        ),
        sa.CheckConstraint(
            "invoice_type IN ('VAT_SPECIAL','VAT_NORMAL','DIGITAL_SPECIAL','DIGITAL_NORMAL')",
            name=op.f("ck_invoices_invoice_type_valid"),
        ),
        sa.CheckConstraint(
            "file_format IN ('XML','PDF','OFD','MANUAL')",
            name=op.f("ck_invoices_file_format_valid"),
        ),
        sa.CheckConstraint(
            "title_check_status IN ('PASS','WARN','MISMATCH')",
            name=op.f("ck_invoices_title_check_status_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','VOUCHERED','VOIDED')",
            name=op.f("ck_invoices_status_valid"),
        ),
        sa.CheckConstraint(
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_invoices_period_format"),
        ),
        sa.CheckConstraint("file_size >= 0", name=op.f("ck_invoices_file_size_non_negative")),
        sa.CheckConstraint(
            "amount_excl_tax + tax_amount = total_amount",
            name=op.f("ck_invoices_amount_sum_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_invoices_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_invoices_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["aux_item_id"],
            ["auxiliary_items.id"],
            name=op.f("fk_invoices_aux_item_id_auxiliary_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_invoices_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            name=op.f("fk_invoices_uploaded_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invoices")),
        sa.UniqueConstraint("book_id", "invoice_no", name="uq_invoices_book_invoice_no"),
        sa.UniqueConstraint("storage_key", name=op.f("uq_invoices_storage_key")),
    )
    op.create_index(
        "uq_invoices_book_file_sha256",
        "invoices",
        ["book_id", "file_sha256"],
        unique=True,
        postgresql_where=sa.text("file_sha256 IS NOT NULL"),
    )
    op.create_index(
        "ix_invoices_tenant_book_period",
        "invoices",
        ["tenant_id", "book_id", "period"],
        unique=False,
    )
    op.create_index(
        "ix_invoices_tenant_book_status",
        "invoices",
        ["tenant_id", "book_id", "direction", "status"],
        unique=False,
    )
    op.create_index(op.f("ix_invoices_tenant_id"), "invoices", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_invoices_book_id"), "invoices", ["book_id"], unique=False)
    op.create_index(op.f("ix_invoices_voucher_id"), "invoices", ["voucher_id"], unique=False)

    op.create_table(
        "invoice_items",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("goods_name", sa.String(length=255), nullable=False),
        sa.Column("specification", sa.String(length=128), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tax_rate", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("tax_amount", sa.Numeric(precision=18, scale=2), nullable=False),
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
        sa.CheckConstraint("line_no >= 1", name=op.f("ck_invoice_items_line_no_positive")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_invoice_items_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_invoice_items_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            name=op.f("fk_invoice_items_invoice_id_invoices"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invoice_items")),
        sa.UniqueConstraint("invoice_id", "line_no", name="uq_invoice_items_invoice_line_no"),
    )
    op.create_index(
        "ix_invoice_items_tenant_book_invoice",
        "invoice_items",
        ["tenant_id", "book_id", "invoice_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_invoice_items_tenant_id"), "invoice_items", ["tenant_id"], unique=False
    )
    op.create_index(op.f("ix_invoice_items_book_id"), "invoice_items", ["book_id"], unique=False)
    op.create_index(
        op.f("ix_invoice_items_invoice_id"), "invoice_items", ["invoice_id"], unique=False
    )

    op.create_table(
        "bank_accounts",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("bank_name", sa.String(length=128), nullable=False),
        sa.Column("account_name", sa.String(length=128), nullable=False),
        sa.Column("account_no", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("opening_bank_balance", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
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
            name=op.f("fk_bank_accounts_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_bank_accounts_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_bank_accounts_account_id_accounts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bank_accounts")),
        sa.UniqueConstraint("book_id", "account_no", name="uq_bank_accounts_book_account_no"),
    )
    op.create_index(
        "ix_bank_accounts_tenant_book", "bank_accounts", ["tenant_id", "book_id"], unique=False
    )
    op.create_index(
        op.f("ix_bank_accounts_tenant_id"), "bank_accounts", ["tenant_id"], unique=False
    )
    op.create_index(op.f("ix_bank_accounts_book_id"), "bank_accounts", ["book_id"], unique=False)
    op.create_index(
        op.f("ix_bank_accounts_account_id"), "bank_accounts", ["account_id"], unique=False
    )

    op.create_table(
        "bank_classification_rules",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("match_field", sa.String(length=16), nullable=False),
        sa.Column("match_keyword", sa.String(length=255), nullable=False),
        sa.Column("target_account_code", sa.String(length=32), nullable=False),
        sa.Column("aux_type", sa.String(length=32), nullable=True),
        sa.Column("aux_item_id", sa.Uuid(), nullable=True),
        sa.Column("is_internal_transfer", sa.Boolean(), nullable=False),
        sa.Column("summary_template", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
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
            "priority >= 1", name=op.f("ck_bank_classification_rules_priority_positive")
        ),
        sa.CheckConstraint(
            "direction IN ('IN','OUT','BOTH')",
            name=op.f("ck_bank_classification_rules_direction_valid"),
        ),
        sa.CheckConstraint(
            "match_field IN ('COUNTERPARTY','SUMMARY','BOTH')",
            name=op.f("ck_bank_classification_rules_match_field_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_bank_classification_rules_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_bank_classification_rules_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["aux_item_id"],
            ["auxiliary_items.id"],
            name=op.f("fk_bank_classification_rules_aux_item_id_auxiliary_items"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bank_classification_rules")),
    )
    op.create_index(
        "ix_bank_rules_tenant_book_priority",
        "bank_classification_rules",
        ["tenant_id", "book_id", "priority"],
        unique=False,
    )
    op.create_index(
        op.f("ix_bank_classification_rules_tenant_id"),
        "bank_classification_rules",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_bank_classification_rules_book_id"),
        "bank_classification_rules",
        ["book_id"],
        unique=False,
    )

    op.create_table(
        "bank_transactions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("bank_account_id", sa.Uuid(), nullable=False),
        sa.Column("txn_date", sa.Date(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("balance_after", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("counterparty_name", sa.String(length=255), nullable=False),
        sa.Column("counterparty_account", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("bank_serial_no", sa.String(length=128), nullable=False),
        sa.Column("dedup_hash", sa.String(length=64), nullable=False),
        sa.Column("source_file_name", sa.String(length=255), nullable=True),
        sa.Column("source_file_sha256", sa.String(length=64), nullable=True),
        sa.Column("source_storage_key", sa.String(length=512), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("rule_id", sa.Uuid(), nullable=True),
        sa.Column("target_account_code", sa.String(length=32), nullable=True),
        sa.Column("matched_invoice_id", sa.Uuid(), nullable=True),
        sa.Column("matched_aux_type", sa.String(length=32), nullable=True),
        sa.Column("matched_aux_item_id", sa.Uuid(), nullable=True),
        sa.Column("transfer_pair_id", sa.Uuid(), nullable=True),
        sa.Column("voucher_id", sa.Uuid(), nullable=True),
        sa.Column("match_note", sa.String(length=500), nullable=False),
        sa.Column("is_reconciled", sa.Boolean(), nullable=False),
        sa.Column("reconciled_period", sa.String(length=7), nullable=True),
        sa.Column("imported_by", sa.Uuid(), nullable=True),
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
            "direction IN ('IN','OUT')", name=op.f("ck_bank_transactions_direction_valid")
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_bank_transactions_amount_positive")),
        sa.CheckConstraint(
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_bank_transactions_period_format"),
        ),
        sa.CheckConstraint(
            "status IN ('IMPORTED','CLASSIFIED','MATCHED','INTERNAL_TRANSFER','VOUCHERED','IGNORED')",
            name=op.f("ck_bank_transactions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_bank_transactions_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_bank_transactions_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["bank_account_id"],
            ["bank_accounts.id"],
            name=op.f("fk_bank_transactions_bank_account_id_bank_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["rule_id"],
            ["bank_classification_rules.id"],
            name=op.f("fk_bank_transactions_rule_id_bank_classification_rules"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["matched_invoice_id"],
            ["invoices.id"],
            name=op.f("fk_bank_transactions_matched_invoice_id_invoices"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["matched_aux_item_id"],
            ["auxiliary_items.id"],
            name=op.f("fk_bank_transactions_matched_aux_item_id_auxiliary_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["transfer_pair_id"],
            ["bank_transactions.id"],
            name=op.f("fk_bank_transactions_transfer_pair_id_bank_transactions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_bank_transactions_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["imported_by"],
            ["users.id"],
            name=op.f("fk_bank_transactions_imported_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bank_transactions")),
        sa.UniqueConstraint(
            "book_id",
            "bank_account_id",
            "dedup_hash",
            name="uq_bank_txns_book_account_dedup",
        ),
    )
    op.create_index(
        "ix_bank_txns_tenant_book_acct_period",
        "bank_transactions",
        ["tenant_id", "book_id", "bank_account_id", "period"],
        unique=False,
    )
    op.create_index(
        "ix_bank_txns_tenant_book_status",
        "bank_transactions",
        ["tenant_id", "book_id", "status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_bank_transactions_tenant_id"), "bank_transactions", ["tenant_id"], unique=False
    )
    op.create_index(
        op.f("ix_bank_transactions_book_id"), "bank_transactions", ["book_id"], unique=False
    )
    op.create_index(
        op.f("ix_bank_transactions_bank_account_id"),
        "bank_transactions",
        ["bank_account_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_bank_transactions_voucher_id"), "bank_transactions", ["voucher_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_bank_transactions_voucher_id"), table_name="bank_transactions")
    op.drop_index(op.f("ix_bank_transactions_bank_account_id"), table_name="bank_transactions")
    op.drop_index(op.f("ix_bank_transactions_book_id"), table_name="bank_transactions")
    op.drop_index(op.f("ix_bank_transactions_tenant_id"), table_name="bank_transactions")
    op.drop_index("ix_bank_txns_tenant_book_status", table_name="bank_transactions")
    op.drop_index("ix_bank_txns_tenant_book_acct_period", table_name="bank_transactions")
    op.drop_table("bank_transactions")

    op.drop_index(
        op.f("ix_bank_classification_rules_book_id"), table_name="bank_classification_rules"
    )
    op.drop_index(
        op.f("ix_bank_classification_rules_tenant_id"), table_name="bank_classification_rules"
    )
    op.drop_index("ix_bank_rules_tenant_book_priority", table_name="bank_classification_rules")
    op.drop_table("bank_classification_rules")

    op.drop_index(op.f("ix_bank_accounts_account_id"), table_name="bank_accounts")
    op.drop_index(op.f("ix_bank_accounts_book_id"), table_name="bank_accounts")
    op.drop_index(op.f("ix_bank_accounts_tenant_id"), table_name="bank_accounts")
    op.drop_index("ix_bank_accounts_tenant_book", table_name="bank_accounts")
    op.drop_table("bank_accounts")

    op.drop_index(op.f("ix_invoice_items_invoice_id"), table_name="invoice_items")
    op.drop_index(op.f("ix_invoice_items_book_id"), table_name="invoice_items")
    op.drop_index(op.f("ix_invoice_items_tenant_id"), table_name="invoice_items")
    op.drop_index("ix_invoice_items_tenant_book_invoice", table_name="invoice_items")
    op.drop_table("invoice_items")

    op.drop_index(op.f("ix_invoices_voucher_id"), table_name="invoices")
    op.drop_index(op.f("ix_invoices_book_id"), table_name="invoices")
    op.drop_index(op.f("ix_invoices_tenant_id"), table_name="invoices")
    op.drop_index("ix_invoices_tenant_book_status", table_name="invoices")
    op.drop_index("ix_invoices_tenant_book_period", table_name="invoices")
    op.drop_index("uq_invoices_book_file_sha256", table_name="invoices")
    op.drop_table("invoices")
