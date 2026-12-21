"""FinBox Phase 1 初始数据库底座（12 张核心表与财务约束）。

Revision ID: 20261221_0001
Revises:
Create Date: 2026-12-21 16:15:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261221_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. tenants
    op.create_table(
        "tenants",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("plan", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("max_books", sa.Integer(), nullable=False),
        sa.Column("max_members", sa.Integer(), nullable=False),
        sa.Column("storage_quota_mb", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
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
            "plan IN ('FREE','STARTER','PRO','ENTERPRISE','ON_PREMISE')",
            name=op.f("ck_tenants_plan_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE','SUSPENDED','EXPIRED')",
            name=op.f("ck_tenants_status_valid"),
        ),
        sa.CheckConstraint("max_books >= 1", name=op.f("ck_tenants_max_books_positive")),
        sa.CheckConstraint("max_members >= 1", name=op.f("ck_tenants_max_members_positive")),
        sa.CheckConstraint(
            "storage_quota_mb >= 1", name=op.f("ck_tenants_storage_quota_positive")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tenants")),
        sa.UniqueConstraint("code", name=op.f("uq_tenants_code")),
    )
    op.create_index(op.f("ix_tenants_code"), "tenants", ["code"], unique=True)

    # 2. users
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("full_name", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_platform_admin", sa.Boolean(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
        sa.UniqueConstraint("phone", name=op.f("uq_users_phone")),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    # 3. tax_policy_versions
    op.create_table(
        "tax_policy_versions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("policy_code", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("rules", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
        sa.CheckConstraint("version >= 1", name=op.f("ck_tax_policy_versions_version_positive")),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name=op.f("ck_tax_policy_versions_effective_range_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_policy_versions")),
        sa.UniqueConstraint(
            "policy_code", "version", name="uq_tax_policies_code_version"
        ),
    )
    op.create_index(
        op.f("ix_tax_policy_versions_policy_code"),
        "tax_policy_versions",
        ["policy_code"],
        unique=False,
    )

    # 4. tenant_members
    op.create_table(
        "tenant_members",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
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
            "role IN ('OWNER','ADMIN','CHIEF_ACCOUNTANT','ACCOUNTANT','CASHIER','VIEWER')",
            name=op.f("ck_tenant_members_role_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_tenant_members_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_tenant_members_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tenant_members")),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_tenant_members_tenant_user"),
    )
    op.create_index(
        op.f("ix_tenant_members_tenant_id"), "tenant_members", ["tenant_id"], unique=False
    )
    op.create_index(
        op.f("ix_tenant_members_user_id"), "tenant_members", ["user_id"], unique=False
    )

    # 5. books
    op.create_table(
        "books",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("credit_code", sa.String(length=18), nullable=False),
        sa.Column("accounting_standard", sa.String(length=32), nullable=False),
        sa.Column("taxpayer_type", sa.String(length=32), nullable=False),
        sa.Column("vat_filing_frequency", sa.String(length=32), nullable=False),
        sa.Column("start_period", sa.String(length=7), nullable=False),
        sa.Column("current_period", sa.String(length=7), nullable=False),
        sa.Column("base_currency", sa.String(length=3), nullable=False),
        sa.Column("region_code", sa.String(length=12), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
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
            "accounting_standard IN ('SMALL_ENTERPRISE','ENTERPRISE')",
            name=op.f("ck_books_standard_valid"),
        ),
        sa.CheckConstraint(
            "taxpayer_type IN ('SMALL_SCALE','GENERAL')",
            name=op.f("ck_books_taxpayer_valid"),
        ),
        sa.CheckConstraint(
            "vat_filing_frequency IN ('MONTHLY','QUARTERLY')",
            name=op.f("ck_books_vat_frequency_valid"),
        ),
        sa.CheckConstraint("status IN ('ACTIVE','ARCHIVED')", name=op.f("ck_books_status_valid")),
        sa.CheckConstraint(
            "start_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_books_start_period_format"),
        ),
        sa.CheckConstraint(
            "current_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_books_current_period_format"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_books_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_books")),
        sa.UniqueConstraint("tenant_id", "credit_code", name="uq_books_tenant_credit_code"),
    )
    op.create_index(op.f("ix_books_tenant_id"), "books", ["tenant_id"], unique=False)

    # 6. fiscal_periods
    op.create_table(
        "fiscal_periods",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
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
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_fiscal_periods_period_format"),
        ),
        sa.CheckConstraint("month >= 1 AND month <= 12", name=op.f("ck_fiscal_periods_month_range")),
        sa.CheckConstraint(
            "status IN ('OPEN','CLOSED','LOCKED')",
            name=op.f("ck_fiscal_periods_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_fiscal_periods_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_fiscal_periods_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["closed_by"],
            ["users.id"],
            name=op.f("fk_fiscal_periods_closed_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fiscal_periods")),
        sa.UniqueConstraint("book_id", "period", name="uq_fiscal_periods_book_period"),
    )
    op.create_index(
        "ix_fiscal_periods_tenant_book", "fiscal_periods", ["tenant_id", "book_id"], unique=False
    )
    op.create_index(
        op.f("ix_fiscal_periods_tenant_id"), "fiscal_periods", ["tenant_id"], unique=False
    )
    op.create_index(op.f("ix_fiscal_periods_book_id"), "fiscal_periods", ["book_id"], unique=False)

    # 7. auxiliary_items
    op.create_table(
        "auxiliary_items",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("aux_type", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("tax_no", sa.String(length=32), nullable=True),
        sa.Column("contact_info", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            "aux_type IN ('CUSTOMER','SUPPLIER','DEPARTMENT','PROJECT','EMPLOYEE')",
            name=op.f("ck_auxiliary_items_aux_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_auxiliary_items_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_auxiliary_items_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auxiliary_items")),
        sa.UniqueConstraint(
            "book_id", "aux_type", "code", name="uq_auxiliary_items_book_type_code"
        ),
    )
    op.create_index(
        "ix_auxiliary_items_tenant_book", "auxiliary_items", ["tenant_id", "book_id"], unique=False
    )
    op.create_index(
        op.f("ix_auxiliary_items_tenant_id"), "auxiliary_items", ["tenant_id"], unique=False
    )
    op.create_index(
        op.f("ix_auxiliary_items_book_id"), "auxiliary_items", ["book_id"], unique=False
    )

    # 8. accounts
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("normal_balance", sa.String(length=16), nullable=False),
        sa.Column("is_leaf", sa.Boolean(), nullable=False),
        sa.Column("aux_types", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("cash_flow_flag", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_system", sa.Boolean(), nullable=False),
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
        sa.CheckConstraint("level >= 1", name=op.f("ck_accounts_level_positive")),
        sa.CheckConstraint(
            "category IN ('ASSET','LIABILITY','EQUITY','COST','PROFIT_LOSS')",
            name=op.f("ck_accounts_category_valid"),
        ),
        sa.CheckConstraint(
            "normal_balance IN ('DEBIT','CREDIT')",
            name=op.f("ck_accounts_normal_balance_valid"),
        ),
        sa.CheckConstraint(
            "cash_flow_flag IN ('CASH','NON_CASH')",
            name=op.f("ck_accounts_cash_flow_flag_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_accounts_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_accounts_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["accounts.id"],
            name=op.f("fk_accounts_parent_id_accounts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
        sa.UniqueConstraint("book_id", "code", name="uq_accounts_book_code"),
    )
    op.create_index("ix_accounts_tenant_book", "accounts", ["tenant_id", "book_id"], unique=False)
    op.create_index(op.f("ix_accounts_tenant_id"), "accounts", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_accounts_book_id"), "accounts", ["book_id"], unique=False)
    op.create_index(op.f("ix_accounts_parent_id"), "accounts", ["parent_id"], unique=False)

    # 9. vouchers
    op.create_table(
        "vouchers",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("voucher_word", sa.String(length=8), nullable=False),
        sa.Column("voucher_no", sa.Integer(), nullable=False),
        sa.Column("voucher_date", sa.Date(), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("attachment_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("is_reversed", sa.Boolean(), nullable=False),
        sa.Column("reversal_of_id", sa.Uuid(), nullable=True),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("total_debit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("total_credit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_by", sa.Uuid(), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("voucher_no >= 1", name=op.f("ck_vouchers_voucher_no_positive")),
        sa.CheckConstraint(
            "attachment_count >= 0", name=op.f("ck_vouchers_attachment_count_non_negative")
        ),
        sa.CheckConstraint(
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_vouchers_period_format"),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT','APPROVED','POSTED')",
            name=op.f("ck_vouchers_status_valid"),
        ),
        sa.CheckConstraint(
            "source_type IN ('MANUAL','INVOICE','BANKING','PAYROLL','ASSET',"
            "'CLOSING','OPENING','REVERSAL')",
            name=op.f("ck_vouchers_source_type_valid"),
        ),
        sa.CheckConstraint(
            "total_debit >= 0 AND total_credit >= 0",
            name=op.f("ck_vouchers_non_negative_totals"),
        ),
        sa.CheckConstraint("total_debit = total_credit", name=op.f("ck_vouchers_balanced")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_vouchers_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_vouchers_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reversal_of_id"],
            ["vouchers.id"],
            name=op.f("fk_vouchers_reversal_of_id_vouchers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_vouchers_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"],
            ["users.id"],
            name=op.f("fk_vouchers_approved_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["posted_by"],
            ["users.id"],
            name=op.f("fk_vouchers_posted_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vouchers")),
        sa.UniqueConstraint(
            "book_id",
            "period",
            "voucher_word",
            "voucher_no",
            name="uq_vouchers_book_period_word_no",
        ),
    )
    op.create_index(
        "ix_vouchers_tenant_book_period",
        "vouchers",
        ["tenant_id", "book_id", "period"],
        unique=False,
    )
    op.create_index(op.f("ix_vouchers_tenant_id"), "vouchers", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_vouchers_book_id"), "vouchers", ["book_id"], unique=False)

    # 10. voucher_lines
    op.create_table(
        "voucher_lines",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("voucher_id", sa.Uuid(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("debit_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("credit_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("aux_items", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
        sa.CheckConstraint("line_no >= 1", name=op.f("ck_voucher_lines_line_no_positive")),
        sa.CheckConstraint(
            "debit_amount >= 0 AND credit_amount >= 0",
            name=op.f("ck_voucher_lines_non_negative_amounts"),
        ),
        sa.CheckConstraint(
            "NOT (debit_amount > 0 AND credit_amount > 0)",
            name=op.f("ck_voucher_lines_single_side"),
        ),
        sa.CheckConstraint(
            "(debit_amount > 0 OR credit_amount > 0)",
            name=op.f("ck_voucher_lines_non_zero_amount"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_voucher_lines_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_voucher_lines_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_voucher_lines_voucher_id_vouchers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_voucher_lines_account_id_accounts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_voucher_lines")),
        sa.UniqueConstraint("voucher_id", "line_no", name="uq_voucher_lines_voucher_line_no"),
    )
    op.create_index(
        "ix_voucher_lines_tenant_book_account",
        "voucher_lines",
        ["tenant_id", "book_id", "account_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_voucher_lines_tenant_id"), "voucher_lines", ["tenant_id"], unique=False
    )
    op.create_index(op.f("ix_voucher_lines_book_id"), "voucher_lines", ["book_id"], unique=False)
    op.create_index(
        op.f("ix_voucher_lines_voucher_id"), "voucher_lines", ["voucher_id"], unique=False
    )
    op.create_index(
        op.f("ix_voucher_lines_account_id"), "voucher_lines", ["account_id"], unique=False
    )

    # 11. period_account_balances
    op.create_table(
        "period_account_balances",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("aux_hash", sa.String(length=64), nullable=False),
        sa.Column("aux_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("opening_debit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("opening_credit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("period_debit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("period_credit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ending_debit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ending_credit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ytd_debit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ytd_credit", sa.Numeric(precision=18, scale=2), nullable=False),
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
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_period_account_balances_period_format"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_period_account_balances_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_period_account_balances_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_period_account_balances_account_id_accounts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_period_account_balances")),
        sa.UniqueConstraint(
            "book_id",
            "period",
            "account_id",
            "aux_hash",
            name="uq_period_balances_book_period_account_aux",
        ),
    )
    op.create_index(
        "ix_period_balances_tenant_book_period",
        "period_account_balances",
        ["tenant_id", "book_id", "period"],
        unique=False,
    )
    op.create_index(
        op.f("ix_period_account_balances_tenant_id"),
        "period_account_balances",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_period_account_balances_book_id"),
        "period_account_balances",
        ["book_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_period_account_balances_account_id"),
        "period_account_balances",
        ["account_id"],
        unique=False,
    )

    # 12. audit_logs
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=True),
        sa.Column("book_id", sa.Uuid(), nullable=True),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False),
        sa.Column("before_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_audit_logs_tenant_id_tenants"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_audit_logs_book_id_books"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_audit_logs_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index(
        "ix_audit_logs_tenant_book_created",
        "audit_logs",
        ["tenant_id", "book_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id"], unique=False
    )
    op.create_index(op.f("ix_audit_logs_tenant_id"), "audit_logs", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_audit_logs_book_id"), "audit_logs", ["book_id"], unique=False)


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("period_account_balances")
    op.drop_table("voucher_lines")
    op.drop_table("vouchers")
    op.drop_table("accounts")
    op.drop_table("auxiliary_items")
    op.drop_table("fiscal_periods")
    op.drop_table("books")
    op.drop_table("tenant_members")
    op.drop_table("tax_policy_versions")
    op.drop_table("users")
    op.drop_table("tenants")
