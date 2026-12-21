"""Phase 6 固定资产折旧与薪酬社保个税中心表结构迁移。

Revision ID: 20261221_0005
Revises: 20261221_0004
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261221_0005"
down_revision: str | None = "20261221_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fixed_assets",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("asset_code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("specification", sa.String(length=128), nullable=False),
        sa.Column("location", sa.String(length=128), nullable=False),
        sa.Column("department_aux_id", sa.Uuid(), nullable=True),
        sa.Column("purchase_date", sa.Date(), nullable=False),
        sa.Column("start_depreciation_period", sa.String(length=7), nullable=False),
        sa.Column("depreciation_method", sa.String(length=32), nullable=False),
        sa.Column("original_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("salvage_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("salvage_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("useful_life_months", sa.Integer(), nullable=False),
        sa.Column(
            "initial_accumulated_depreciation", sa.Numeric(precision=18, scale=2), nullable=False
        ),
        sa.Column("accumulated_depreciation", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("impairment_reserve", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("depreciated_months", sa.Integer(), nullable=False),
        sa.Column("asset_account_code", sa.String(length=32), nullable=False),
        sa.Column("accumulated_dep_account_code", sa.String(length=32), nullable=False),
        sa.Column("expense_account_code", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("disposal_date", sa.Date(), nullable=True),
        sa.Column("disposal_period", sa.String(length=7), nullable=True),
        sa.Column("disposal_income", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("disposal_expense", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("disposal_voucher_id", sa.Uuid(), nullable=True),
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
            "category IN ('BUILDING','MACHINERY','FURNITURE','VEHICLE','ELECTRONICS','OTHER')",
            name=op.f("ck_fixed_assets_category_valid"),
        ),
        sa.CheckConstraint(
            "depreciation_method IN ('STRAIGHT_LINE','DOUBLE_DECLINING','SUM_OF_YEARS','NONE')",
            name=op.f("ck_fixed_assets_method_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE','PAUSED','FULLY_DEPRECIATED','DISPOSED','SCRAPPED')",
            name=op.f("ck_fixed_assets_status_valid"),
        ),
        sa.CheckConstraint(
            "start_depreciation_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_fixed_assets_start_period_format"),
        ),
        sa.CheckConstraint(
            "disposal_period IS NULL OR disposal_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_fixed_assets_disposal_period_format"),
        ),
        sa.CheckConstraint(
            "original_value > 0", name=op.f("ck_fixed_assets_original_value_positive")
        ),
        sa.CheckConstraint(
            "salvage_rate >= 0 AND salvage_rate < 1",
            name=op.f("ck_fixed_assets_salvage_rate_range"),
        ),
        sa.CheckConstraint(
            "salvage_value >= 0 AND salvage_value < original_value",
            name=op.f("ck_fixed_assets_salvage_value_range"),
        ),
        sa.CheckConstraint(
            "useful_life_months >= 1", name=op.f("ck_fixed_assets_useful_life_positive")
        ),
        sa.CheckConstraint(
            "initial_accumulated_depreciation >= 0",
            name=op.f("ck_fixed_assets_init_accum_dep_non_negative"),
        ),
        sa.CheckConstraint(
            "accumulated_depreciation >= 0 AND accumulated_depreciation <= original_value",
            name=op.f("ck_fixed_assets_accum_dep_range"),
        ),
        sa.CheckConstraint(
            "impairment_reserve >= 0", name=op.f("ck_fixed_assets_impairment_non_negative")
        ),
        sa.CheckConstraint(
            "depreciated_months >= 0",
            name=op.f("ck_fixed_assets_depreciated_months_non_negative"),
        ),
        sa.CheckConstraint(
            "disposal_income >= 0", name=op.f("ck_fixed_assets_disposal_income_non_negative")
        ),
        sa.CheckConstraint(
            "disposal_expense >= 0", name=op.f("ck_fixed_assets_disposal_expense_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_fixed_assets_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_fixed_assets_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_aux_id"],
            ["auxiliary_items.id"],
            name=op.f("fk_fixed_assets_department_aux_id_auxiliary_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["disposal_voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_fixed_assets_disposal_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_fixed_assets_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fixed_assets")),
        sa.UniqueConstraint("book_id", "asset_code", name="uq_fixed_assets_book_code"),
    )
    op.create_index(op.f("ix_fixed_assets_tenant_id"), "fixed_assets", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_fixed_assets_book_id"), "fixed_assets", ["book_id"], unique=False)
    op.create_index(
        "ix_fixed_assets_tenant_book_status",
        "fixed_assets",
        ["tenant_id", "book_id", "status"],
        unique=False,
    )

    op.create_table(
        "fixed_asset_changes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("change_date", sa.Date(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("change_type", sa.String(length=32), nullable=False),
        sa.Column("before_data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("after_data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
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
            "change_type IN ('ORIGINAL_VALUE','USEFUL_LIFE','SALVAGE_RATE','DEPARTMENT',"
            "'EXPENSE_ACCOUNT','METHOD','STATUS_PAUSE','STATUS_RESUME','DISPOSAL','SCRAP')",
            name=op.f("ck_fixed_asset_changes_change_type_valid"),
        ),
        sa.CheckConstraint(
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_fixed_asset_changes_period_format"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_fixed_asset_changes_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_fixed_asset_changes_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["fixed_assets.id"],
            name=op.f("fk_fixed_asset_changes_asset_id_fixed_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_fixed_asset_changes_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_fixed_asset_changes_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fixed_asset_changes")),
    )
    op.create_index(
        op.f("ix_fixed_asset_changes_tenant_id"),
        "fixed_asset_changes",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fixed_asset_changes_book_id"), "fixed_asset_changes", ["book_id"], unique=False
    )
    op.create_index(
        op.f("ix_fixed_asset_changes_asset_id"), "fixed_asset_changes", ["asset_id"], unique=False
    )
    op.create_index(
        "ix_fixed_asset_changes_tenant_book_asset",
        "fixed_asset_changes",
        ["tenant_id", "book_id", "asset_id"],
        unique=False,
    )

    op.create_table(
        "depreciation_records",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("depreciation_method", sa.String(length=32), nullable=False),
        sa.Column("opening_original_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "opening_accumulated_depreciation", sa.Numeric(precision=18, scale=2), nullable=False
        ),
        sa.Column("depreciation_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "ending_accumulated_depreciation", sa.Numeric(precision=18, scale=2), nullable=False
        ),
        sa.Column("ending_net_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("expense_account_code", sa.String(length=32), nullable=False),
        sa.Column("department_aux_id", sa.Uuid(), nullable=True),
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
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            name=op.f("ck_depreciation_records_period_format"),
        ),
        sa.CheckConstraint(
            "depreciation_amount >= 0",
            name=op.f("ck_depreciation_records_dep_amount_non_negative"),
        ),
        sa.CheckConstraint(
            "ending_net_value >= 0",
            name=op.f("ck_depreciation_records_ending_net_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_depreciation_records_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_depreciation_records_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["fixed_assets.id"],
            name=op.f("fk_depreciation_records_asset_id_fixed_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["department_aux_id"],
            ["auxiliary_items.id"],
            name=op.f("fk_depreciation_records_department_aux_id_auxiliary_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_depreciation_records_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_depreciation_records_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_depreciation_records")),
        sa.UniqueConstraint("asset_id", "period", name="uq_depreciation_records_asset_period"),
    )
    op.create_index(
        op.f("ix_depreciation_records_tenant_id"),
        "depreciation_records",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_depreciation_records_book_id"), "depreciation_records", ["book_id"], unique=False
    )
    op.create_index(
        op.f("ix_depreciation_records_asset_id"),
        "depreciation_records",
        ["asset_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_depreciation_records_voucher_id"),
        "depreciation_records",
        ["voucher_id"],
        unique=False,
    )
    op.create_index(
        "ix_depreciation_records_tenant_book_period",
        "depreciation_records",
        ["tenant_id", "book_id", "period"],
        unique=False,
    )

    op.create_table(
        "employees",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("emp_code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("id_type", sa.String(length=32), nullable=False),
        sa.Column("id_number", sa.String(length=64), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=False),
        sa.Column("bank_name", sa.String(length=64), nullable=False),
        sa.Column("bank_account_no", sa.String(length=64), nullable=False),
        sa.Column("department_aux_id", sa.Uuid(), nullable=True),
        sa.Column("employee_aux_id", sa.Uuid(), nullable=True),
        sa.Column("expense_account_code", sa.String(length=32), nullable=False),
        sa.Column("hire_date", sa.Date(), nullable=False),
        sa.Column("leave_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("base_salary", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("post_allowance", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("social_security_base", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("housing_fund_base", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("pension_emp_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("medical_emp_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("unemployment_emp_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("housing_fund_emp_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("pension_co_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("medical_co_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("unemployment_co_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("injury_co_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("housing_fund_co_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("ded_child_edu", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_continuing_edu", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_housing_loan", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_housing_rent", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_elderly_care", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_infant_care", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_other", sa.Numeric(precision=18, scale=2), nullable=False),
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
            "status IN ('ACTIVE','RESIGNED')", name=op.f("ck_employees_status_valid")
        ),
        sa.CheckConstraint(
            "base_salary >= 0 AND post_allowance >= 0",
            name=op.f("ck_employees_salary_non_negative"),
        ),
        sa.CheckConstraint(
            "social_security_base >= 0 AND housing_fund_base >= 0",
            name=op.f("ck_employees_base_non_negative"),
        ),
        sa.CheckConstraint(
            "pension_emp_rate >= 0 AND pension_emp_rate <= 1 "
            "AND medical_emp_rate >= 0 AND medical_emp_rate <= 1 "
            "AND unemployment_emp_rate >= 0 AND unemployment_emp_rate <= 1 "
            "AND housing_fund_emp_rate >= 0 AND housing_fund_emp_rate <= 1 "
            "AND pension_co_rate >= 0 AND pension_co_rate <= 1 "
            "AND medical_co_rate >= 0 AND medical_co_rate <= 1 "
            "AND unemployment_co_rate >= 0 AND unemployment_co_rate <= 1 "
            "AND injury_co_rate >= 0 AND injury_co_rate <= 1 "
            "AND housing_fund_co_rate >= 0 AND housing_fund_co_rate <= 1",
            name=op.f("ck_employees_rates_range"),
        ),
        sa.CheckConstraint(
            "ded_child_edu >= 0 AND ded_continuing_edu >= 0 AND ded_housing_loan >= 0 "
            "AND ded_housing_rent >= 0 AND ded_elderly_care >= 0 "
            "AND ded_infant_care >= 0 AND ded_other >= 0",
            name=op.f("ck_employees_deductions_non_negative"),
        ),
        sa.CheckConstraint(
            "leave_date IS NULL OR leave_date >= hire_date",
            name=op.f("ck_employees_leave_after_hire"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_employees_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_employees_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_aux_id"],
            ["auxiliary_items.id"],
            name=op.f("fk_employees_department_aux_id_auxiliary_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["employee_aux_id"],
            ["auxiliary_items.id"],
            name=op.f("fk_employees_employee_aux_id_auxiliary_items"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employees")),
        sa.UniqueConstraint("book_id", "emp_code", name="uq_employees_book_code"),
        sa.UniqueConstraint("book_id", "id_number", name="uq_employees_book_id_number"),
    )
    op.create_index(op.f("ix_employees_tenant_id"), "employees", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_employees_book_id"), "employees", ["book_id"], unique=False)
    op.create_index(
        "ix_employees_tenant_book_status",
        "employees",
        ["tenant_id", "book_id", "status"],
        unique=False,
    )

    op.create_table(
        "payroll_runs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("tax_year", sa.Integer(), nullable=False),
        sa.Column("tax_month", sa.Integer(), nullable=False),
        sa.Column("pay_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("employee_count", sa.Integer(), nullable=False),
        sa.Column("total_gross_pay", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "total_personal_social_security", sa.Numeric(precision=18, scale=2), nullable=False
        ),
        sa.Column(
            "total_personal_housing_fund", sa.Numeric(precision=18, scale=2), nullable=False
        ),
        sa.Column(
            "total_company_social_security", sa.Numeric(precision=18, scale=2), nullable=False
        ),
        sa.Column("total_company_housing_fund", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "total_special_additional_deduction",
            sa.Numeric(precision=18, scale=2),
            nullable=False,
        ),
        sa.Column("total_iit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("total_net_pay", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("accrual_voucher_id", sa.Uuid(), nullable=True),
        sa.Column("payment_voucher_id", sa.Uuid(), nullable=True),
        sa.Column("remark", sa.String(length=500), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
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
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name=op.f("ck_payroll_runs_period_format")
        ),
        sa.CheckConstraint(
            "tax_month >= 1 AND tax_month <= 12", name=op.f("ck_payroll_runs_tax_month_range")
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT','CONFIRMED','PAID')", name=op.f("ck_payroll_runs_status_valid")
        ),
        sa.CheckConstraint(
            "employee_count >= 0", name=op.f("ck_payroll_runs_emp_count_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_payroll_runs_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_payroll_runs_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["accrual_voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_payroll_runs_accrual_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["payment_voucher_id"],
            ["vouchers.id"],
            name=op.f("fk_payroll_runs_payment_voucher_id_vouchers"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_payroll_runs_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by"],
            ["users.id"],
            name=op.f("fk_payroll_runs_confirmed_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_runs")),
        sa.UniqueConstraint("book_id", "period", name="uq_payroll_runs_book_period"),
    )
    op.create_index(op.f("ix_payroll_runs_tenant_id"), "payroll_runs", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_payroll_runs_book_id"), "payroll_runs", ["book_id"], unique=False)
    op.create_index(
        "ix_payroll_runs_tenant_book_year",
        "payroll_runs",
        ["tenant_id", "book_id", "tax_year"],
        unique=False,
    )

    op.create_table(
        "payroll_items",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Uuid(), nullable=False),
        sa.Column("payroll_run_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("tax_year", sa.Integer(), nullable=False),
        sa.Column("base_salary", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("post_allowance", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("bonus", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("overtime_pay", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("other_allowance", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("absence_deduction", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("gross_pay", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("emp_pension", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("emp_medical", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("emp_unemployment", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("emp_housing_fund", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("personal_social_security", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("personal_housing_fund", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("co_pension", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("co_medical", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("co_unemployment", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("co_injury", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("co_housing_fund", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("company_social_security", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("company_housing_fund", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_child_edu", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_continuing_edu", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_housing_loan", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_housing_rent", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_elderly_care", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_infant_care", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ded_other", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "special_additional_deduction", sa.Numeric(precision=18, scale=2), nullable=False
        ),
        sa.Column("ytd_months", sa.Integer(), nullable=False),
        sa.Column("ytd_gross_pay", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ytd_basic_deduction", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ytd_special_deduction", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "ytd_special_additional_deduction", sa.Numeric(precision=18, scale=2), nullable=False
        ),
        sa.Column("ytd_other_deduction", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ytd_taxable_income", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tax_bracket_level", sa.Integer(), nullable=False),
        sa.Column("tax_rate", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("quick_deduction", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ytd_tax_payable", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ytd_tax_already_withheld", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("current_iit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("net_pay", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("remark", sa.String(length=300), nullable=False),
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
            "period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name=op.f("ck_payroll_items_period_format")
        ),
        sa.CheckConstraint(
            "ytd_months >= 1 AND ytd_months <= 12", name=op.f("ck_payroll_items_ytd_months_range")
        ),
        sa.CheckConstraint(
            "tax_bracket_level >= 1 AND tax_bracket_level <= 7",
            name=op.f("ck_payroll_items_bracket_level_range"),
        ),
        sa.CheckConstraint(
            "current_iit >= 0", name=op.f("ck_payroll_items_current_iit_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_payroll_items_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_payroll_items_book_id_books"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payroll_run_id"],
            ["payroll_runs.id"],
            name=op.f("fk_payroll_items_payroll_run_id_payroll_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["employee_id"],
            ["employees.id"],
            name=op.f("fk_payroll_items_employee_id_employees"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_items")),
        sa.UniqueConstraint(
            "payroll_run_id", "employee_id", name="uq_payroll_items_run_employee"
        ),
    )
    op.create_index(
        op.f("ix_payroll_items_tenant_id"), "payroll_items", ["tenant_id"], unique=False
    )
    op.create_index(op.f("ix_payroll_items_book_id"), "payroll_items", ["book_id"], unique=False)
    op.create_index(
        op.f("ix_payroll_items_payroll_run_id"),
        "payroll_items",
        ["payroll_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_payroll_items_employee_id"), "payroll_items", ["employee_id"], unique=False
    )
    op.create_index(
        "ix_payroll_items_tenant_book_emp_year",
        "payroll_items",
        ["tenant_id", "book_id", "employee_id", "tax_year"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("payroll_items")
    op.drop_table("payroll_runs")
    op.drop_table("employees")
    op.drop_table("depreciation_records")
    op.drop_table("fixed_asset_changes")
    op.drop_table("fixed_assets")
