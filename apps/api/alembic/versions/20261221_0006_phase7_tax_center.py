"""Phase 7 全税种核算、纳税调整、印花税及风控体检数据表迁移。

Revision ID: 20261221_0006
Revises: 20261221_0005
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261221_0006"
down_revision: str | None = "20261221_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_vouchers_source_type_valid"), "vouchers", type_="check")
    op.create_check_constraint(
        op.f("ck_vouchers_source_type_valid"),
        "vouchers",
        "source_type IN ('MANUAL','INVOICE','BANKING','PAYROLL','ASSET','TAX',"
        "'CLOSING','OPENING','REVERSAL')",
    )

    op.create_table(
        "book_tax_profiles",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("city_tier", sa.String(length=16), nullable=False),
        sa.Column("use_preferential_vat_rate", sa.Boolean(), nullable=False),
        sa.Column("surtax_reduction_eligible", sa.Boolean(), nullable=False),
        sa.Column("cit_rate_mode", sa.String(length=32), nullable=False),
        sa.Column("cit_filing_frequency", sa.String(length=16), nullable=False),
        sa.Column("employee_count_override", sa.Integer(), nullable=True),
        sa.Column("total_assets_override", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("industry_vat_burden_min", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("industry_vat_burden_max", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("large_balance_threshold", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("default_bank_account_code", sa.String(length=32), nullable=False),
        sa.Column("remark", sa.String(length=500), nullable=False),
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
            "city_tier IN ('URBAN','COUNTY','OTHER')",
            name=op.f("ck_book_tax_profiles_city_tier_valid"),
        ),
        sa.CheckConstraint(
            "cit_rate_mode IN ('SMALL_LOW_PROFIT','HIGH_TECH','STANDARD')",
            name=op.f("ck_book_tax_profiles_cit_rate_mode_valid"),
        ),
        sa.CheckConstraint(
            "cit_filing_frequency IN ('QUARTERLY','MONTHLY')",
            name=op.f("ck_book_tax_profiles_cit_filing_frequency_valid"),
        ),
        sa.CheckConstraint(
            "employee_count_override IS NULL OR employee_count_override >= 0",
            name=op.f("ck_book_tax_profiles_emp_override_non_negative"),
        ),
        sa.CheckConstraint(
            "total_assets_override IS NULL OR total_assets_override >= 0",
            name=op.f("ck_book_tax_profiles_assets_override_non_negative"),
        ),
        sa.CheckConstraint(
            "industry_vat_burden_min >= 0 AND industry_vat_burden_max >= industry_vat_burden_min",
            name=op.f("ck_book_tax_profiles_vat_burden_range_valid"),
        ),
        sa.CheckConstraint(
            "large_balance_threshold >= 0",
            name=op.f("ck_book_tax_profiles_large_balance_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_book_tax_profiles_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_book_tax_profiles_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_book_tax_profiles")),
        sa.UniqueConstraint("book_id", name="uq_book_tax_profiles_book"),
    )
    op.create_index(
        "ix_book_tax_profiles_tenant_book", "book_tax_profiles", ["tenant_id", "book_id"]
    )
    op.create_index(
        op.f("ix_book_tax_profiles_tenant_id"), "book_tax_profiles", ["tenant_id"]
    )
    op.create_index(
        op.f("ix_book_tax_profiles_book_id"), "book_tax_profiles", ["book_id"]
    )

    op.create_table(
        "tax_filings",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("tax_type", sa.String(length=32), nullable=False),
        sa.Column("period_key", sa.String(length=16), nullable=False),
        sa.Column("period_start", sa.String(length=7), nullable=False),
        sa.Column("period_end", sa.String(length=7), nullable=False),
        sa.Column("tax_year", sa.Integer(), nullable=False),
        sa.Column("filing_frequency", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("policy_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("input_overrides", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("calc_breakdown", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("taxable_base", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("exempt_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tax_payable", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("surtax_payable", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tax_reduction", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("credit_carryforward", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("total_tax_due", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("accrual_voucher_id", sa.Uuid(), nullable=True),
        sa.Column("payment_voucher_id", sa.Uuid(), nullable=True),
        sa.Column("confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("filed_by", sa.Uuid(), nullable=True),
        sa.Column("filed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("filed_receipt_no", sa.String(length=64), nullable=False),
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
            "tax_type IN ('VAT_SURTAX','CIT_PREPAY')",
            name=op.f("ck_tax_filings_tax_type_valid"),
        ),
        sa.CheckConstraint(
            "filing_frequency IN ('MONTHLY','QUARTERLY')",
            name=op.f("ck_tax_filings_frequency_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT','CONFIRMED','FILED')",
            name=op.f("ck_tax_filings_status_valid"),
        ),
        sa.CheckConstraint(
            "period_start ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_tax_filings_period_start_format"),
        ),
        sa.CheckConstraint(
            "period_end ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_tax_filings_period_end_format"),
        ),
        sa.ForeignKeyConstraint(
            ["accrual_voucher_id"], ["vouchers.id"],
            name=op.f("fk_tax_filings_accrual_voucher_id_vouchers"), ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_tax_filings_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by"], ["users.id"], name=op.f("fk_tax_filings_confirmed_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_tax_filings_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["filed_by"], ["users.id"], name=op.f("fk_tax_filings_filed_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["payment_voucher_id"], ["vouchers.id"],
            name=op.f("fk_tax_filings_payment_voucher_id_vouchers"), ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_tax_filings_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_filings")),
        sa.UniqueConstraint(
            "book_id", "tax_type", "period_key", name="uq_tax_filings_book_type_period"
        ),
    )
    op.create_index(
        "ix_tax_filings_tenant_book_type_year",
        "tax_filings",
        ["tenant_id", "book_id", "tax_type", "tax_year"],
    )
    op.create_index(
        op.f("ix_tax_filings_accrual_voucher_id"), "tax_filings", ["accrual_voucher_id"]
    )
    op.create_index(
        op.f("ix_tax_filings_payment_voucher_id"), "tax_filings", ["payment_voucher_id"]
    )
    op.create_index(op.f("ix_tax_filings_tenant_id"), "tax_filings", ["tenant_id"])
    op.create_index(op.f("ix_tax_filings_book_id"), "tax_filings", ["book_id"])

    op.create_table(
        "cit_adjustments",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("tax_year", sa.Integer(), nullable=False),
        sa.Column("period_key", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("item_code", sa.String(length=32), nullable=False),
        sa.Column("item_name", sa.String(length=128), nullable=False),
        sa.Column("book_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tax_allowed_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("adjustment_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("legal_basis", sa.String(length=255), nullable=False),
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
            "category IN ('ADD_BACK','DEDUCTION','LOSS_CARRYFORWARD')",
            name=op.f("ck_cit_adjustments_category_valid"),
        ),
        sa.CheckConstraint(
            "book_amount >= 0", name=op.f("ck_cit_adjustments_book_amount_non_negative")
        ),
        sa.CheckConstraint(
            "tax_allowed_amount >= 0", name=op.f("ck_cit_adjustments_tax_allowed_non_negative")
        ),
        sa.CheckConstraint(
            "adjustment_amount >= 0",
            name=op.f("ck_cit_adjustments_adjustment_amount_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_cit_adjustments_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_cit_adjustments_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_cit_adjustments_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cit_adjustments")),
    )
    op.create_index(
        "ix_cit_adjustments_tenant_book_year",
        "cit_adjustments",
        ["tenant_id", "book_id", "tax_year", "period_key"],
    )
    op.create_index(op.f("ix_cit_adjustments_tenant_id"), "cit_adjustments", ["tenant_id"])
    op.create_index(op.f("ix_cit_adjustments_book_id"), "cit_adjustments", ["book_id"])

    op.create_table(
        "stamp_duty_entries",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("tax_kind", sa.String(length=24), nullable=False),
        sa.Column("tax_item_code", sa.String(length=32), nullable=False),
        sa.Column("tax_item_name", sa.String(length=128), nullable=False),
        sa.Column("contract_no", sa.String(length=64), nullable=False),
        sa.Column("counterparty_name", sa.String(length=128), nullable=False),
        sa.Column("sign_date", sa.Date(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("taxable_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tax_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("gross_tax", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("reduction_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("reduction_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("net_tax", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("voucher_id", sa.Uuid(), nullable=True),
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
            "tax_kind IN ('STAMP_DUTY','PROPERTY_TAX','LAND_USE_TAX','VEHICLE_VESSEL_TAX')",
            name=op.f("ck_stamp_duty_entries_tax_kind_valid"),
        ),
        sa.CheckConstraint(
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_stamp_duty_entries_period_format"),
        ),
        sa.CheckConstraint(
            "taxable_amount >= 0", name=op.f("ck_stamp_duty_entries_taxable_amount_non_negative")
        ),
        sa.CheckConstraint(
            "tax_rate >= 0", name=op.f("ck_stamp_duty_entries_tax_rate_non_negative")
        ),
        sa.CheckConstraint(
            "gross_tax >= 0", name=op.f("ck_stamp_duty_entries_gross_tax_non_negative")
        ),
        sa.CheckConstraint(
            "reduction_rate >= 0 AND reduction_rate <= 1",
            name=op.f("ck_stamp_duty_entries_reduction_rate_range"),
        ),
        sa.CheckConstraint(
            "reduction_amount >= 0",
            name=op.f("ck_stamp_duty_entries_reduction_amount_non_negative"),
        ),
        sa.CheckConstraint(
            "net_tax >= 0", name=op.f("ck_stamp_duty_entries_net_tax_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_stamp_duty_entries_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_stamp_duty_entries_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_stamp_duty_entries_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["voucher_id"], ["vouchers.id"], name=op.f("fk_stamp_duty_entries_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stamp_duty_entries")),
    )
    op.create_index(
        "ix_stamp_duty_tenant_book_period",
        "stamp_duty_entries",
        ["tenant_id", "book_id", "period"],
    )
    op.create_index(op.f("ix_stamp_duty_entries_voucher_id"), "stamp_duty_entries", ["voucher_id"])
    op.create_index(op.f("ix_stamp_duty_entries_tenant_id"), "stamp_duty_entries", ["tenant_id"])
    op.create_index(op.f("ix_stamp_duty_entries_book_id"), "stamp_duty_entries", ["book_id"])

    op.create_table(
        "tax_health_scans",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("risk_level", sa.String(length=16), nullable=False),
        sa.Column("total_checks", sa.Integer(), nullable=False),
        sa.Column("passed_count", sa.Integer(), nullable=False),
        sa.Column("warn_count", sa.Integer(), nullable=False),
        sa.Column("high_risk_count", sa.Integer(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("findings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_tax_health_scans_period_format"),
        ),
        sa.CheckConstraint(
            "score >= 0 AND score <= 100", name=op.f("ck_tax_health_scans_score_range")
        ),
        sa.CheckConstraint(
            "risk_level IN ('LOW','MEDIUM','HIGH')",
            name=op.f("ck_tax_health_scans_risk_level_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name=op.f("fk_tax_health_scans_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_tax_health_scans_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_tax_health_scans_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_health_scans")),
    )
    op.create_index(
        "ix_tax_health_scans_tenant_book_period",
        "tax_health_scans",
        ["tenant_id", "book_id", "period", "created_at"],
    )
    op.create_index(op.f("ix_tax_health_scans_tenant_id"), "tax_health_scans", ["tenant_id"])
    op.create_index(op.f("ix_tax_health_scans_book_id"), "tax_health_scans", ["book_id"])


def downgrade() -> None:
    op.drop_table("tax_health_scans")
    op.drop_table("stamp_duty_entries")
    op.drop_table("cit_adjustments")
    op.drop_table("tax_filings")
    op.drop_table("book_tax_profiles")

    op.drop_constraint(op.f("ck_vouchers_source_type_valid"), "vouchers", type_="check")
    op.create_check_constraint(
        op.f("ck_vouchers_source_type_valid"),
        "vouchers",
        "source_type IN ('MANUAL','INVOICE','BANKING','PAYROLL','ASSET',"
        "'CLOSING','OPENING','REVERSAL')",
    )
