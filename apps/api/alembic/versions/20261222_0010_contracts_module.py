"""轻量业务合同、分期计划与发票/流水核销表迁移。

Revision ID: 20261222_0010
Revises: 20261222_0009
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261222_0010"
down_revision: str | None = "20261222_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contracts",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("contract_no", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("counterparty_name", sa.String(length=128), nullable=False),
        sa.Column("counterparty_tax_no", sa.String(length=32), nullable=False),
        sa.Column("aux_item_id", sa.Uuid(), nullable=True),
        sa.Column("sign_date", sa.Date(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("total_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tax_rate", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("amount_excl_tax", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tax_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("stamp_duty_item_code", sa.String(length=32), nullable=True),
        sa.Column("stamp_duty_entry_id", sa.Uuid(), nullable=True),
        sa.Column("file_name", sa.String(length=255), nullable=True),
        sa.Column("file_format", sa.String(length=16), nullable=True),
        sa.Column("content_type", sa.String(length=128), nullable=True),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=True),
        sa.Column("storage_key", sa.String(length=512), nullable=True),
        sa.Column(
            "ai_extracted_summary",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("remark", sa.String(length=500), nullable=False),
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
            "direction IN ('SALES','PURCHASE')",
            name=op.f("ck_contracts_direction_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT','ACTIVE','COMPLETED','TERMINATED')",
            name=op.f("ck_contracts_status_valid"),
        ),
        sa.CheckConstraint(
            "total_amount > 0",
            name=op.f("ck_contracts_total_amount_positive"),
        ),
        sa.CheckConstraint(
            "amount_excl_tax >= 0",
            name=op.f("ck_contracts_amount_excl_tax_non_negative"),
        ),
        sa.CheckConstraint(
            "tax_amount >= 0",
            name=op.f("ck_contracts_tax_amount_non_negative"),
        ),
        sa.CheckConstraint(
            "amount_excl_tax + tax_amount = total_amount",
            name=op.f("ck_contracts_amount_sum_valid"),
        ),
        sa.CheckConstraint(
            "file_size >= 0",
            name=op.f("ck_contracts_file_size_non_negative"),
        ),
        sa.CheckConstraint(
            "stamp_duty_item_code IS NULL OR stamp_duty_item_code IN ("
            "'SALES_PURCHASE','TECH_CONTRACT','PROCESSING',"
            "'LEASE_CONTRACT','LOAN_CONTRACT','NONE')",
            name=op.f("ck_contracts_stamp_duty_item_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_contracts_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_contracts_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["aux_item_id"],
            ["auxiliary_items.id"],
            name=op.f("fk_contracts_aux_item_id_auxiliary_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["stamp_duty_entry_id"],
            ["stamp_duty_entries.id"],
            name=op.f("fk_contracts_stamp_duty_entry_id_stamp_duty_entries"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_contracts_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contracts")),
        sa.UniqueConstraint("book_id", "contract_no", name="uq_contracts_book_contract_no"),
        sa.UniqueConstraint("storage_key", name=op.f("uq_contracts_storage_key")),
    )
    op.create_index(
        "ix_contracts_tenant_book_dir_status",
        "contracts",
        ["tenant_id", "book_id", "direction", "status"],
    )

    op.create_table(
        "contract_milestones",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=False),
        sa.Column("stage_no", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("ratio_pct", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("planned_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("trigger_condition", sa.String(length=255), nullable=False),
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
            "stage_no >= 1",
            name=op.f("ck_contract_milestones_stage_no_positive"),
        ),
        sa.CheckConstraint(
            "planned_amount > 0",
            name=op.f("ck_contract_milestones_planned_amount_positive"),
        ),
        sa.CheckConstraint(
            "ratio_pct IS NULL OR (ratio_pct >= 0 AND ratio_pct <= 100)",
            name=op.f("ck_contract_milestones_ratio_pct_range"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_contract_milestones_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_contract_milestones_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["contract_id"],
            ["contracts.id"],
            name=op.f("fk_contract_milestones_contract_id_contracts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contract_milestones")),
        sa.UniqueConstraint(
            "contract_id", "stage_no", name="uq_contract_milestones_contract_stage"
        ),
    )
    op.create_index(
        "ix_contract_milestones_book_contract",
        "contract_milestones",
        ["book_id", "contract_id"],
    )

    op.create_table(
        "contract_invoice_links",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("allocated_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("note", sa.String(length=255), nullable=False),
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
            "allocated_amount != 0",
            name=op.f("ck_contract_invoice_links_allocated_amount_nonzero"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_contract_invoice_links_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_contract_invoice_links_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["contract_id"],
            ["contracts.id"],
            name=op.f("fk_contract_invoice_links_contract_id_contracts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            name=op.f("fk_contract_invoice_links_invoice_id_invoices"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_contract_invoice_links_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contract_invoice_links")),
        sa.UniqueConstraint("contract_id", "invoice_id", name="uq_contract_invoice_links_pair"),
    )
    op.create_index(
        "ix_contract_invoice_links_book_contract",
        "contract_invoice_links",
        ["book_id", "contract_id"],
    )
    op.create_index(
        "ix_contract_invoice_links_invoice",
        "contract_invoice_links",
        ["invoice_id"],
    )

    op.create_table(
        "contract_payment_links",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=False),
        sa.Column("milestone_id", sa.Uuid(), nullable=True),
        sa.Column("bank_transaction_id", sa.Uuid(), nullable=True),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("channel", sa.String(length=24), nullable=False),
        sa.Column("note", sa.String(length=255), nullable=False),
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
            "amount > 0",
            name=op.f("ck_contract_payment_links_amount_positive"),
        ),
        sa.CheckConstraint(
            "channel IN ('CORPORATE_BANK','PERSONAL_WECHAT','PERSONAL_ALIPAY','CASH','OTHER')",
            name=op.f("ck_contract_payment_links_channel_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_contract_payment_links_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_contract_payment_links_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["contract_id"],
            ["contracts.id"],
            name=op.f("fk_contract_payment_links_contract_id_contracts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["milestone_id"],
            ["contract_milestones.id"],
            name=op.f("fk_contract_payment_links_milestone_id_contract_milestones"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["bank_transaction_id"],
            ["bank_transactions.id"],
            name=op.f("fk_contract_payment_links_bank_transaction_id_bank_transactions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_contract_payment_links_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contract_payment_links")),
    )
    op.create_index(
        "ix_contract_payment_links_book_contract",
        "contract_payment_links",
        ["book_id", "contract_id"],
    )
    op.create_index(
        "ix_contract_payment_links_bank_txn",
        "contract_payment_links",
        ["bank_transaction_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_contract_payment_links_bank_txn", table_name="contract_payment_links")
    op.drop_index("ix_contract_payment_links_book_contract", table_name="contract_payment_links")
    op.drop_table("contract_payment_links")

    op.drop_index("ix_contract_invoice_links_invoice", table_name="contract_invoice_links")
    op.drop_index("ix_contract_invoice_links_book_contract", table_name="contract_invoice_links")
    op.drop_table("contract_invoice_links")

    op.drop_index("ix_contract_milestones_book_contract", table_name="contract_milestones")
    op.drop_table("contract_milestones")

    op.drop_index("ix_contracts_tenant_book_dir_status", table_name="contracts")
    op.drop_table("contracts")
