"""员工档案、月度工资表与个税累计预扣明细模型。"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from finbox.core.database import (
    MONEY_TYPE,
    RATE_TYPE,
    Base,
    TenantBookMixin,
    TimestampMixin,
    UUIDMixin,
)


class EmployeeStatus(StrEnum):
    ACTIVE = "ACTIVE"
    RESIGNED = "RESIGNED"


class PayrollRunStatus(StrEnum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    PAID = "PAID"


class Employee(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """员工花名册、社保公积金基数/比例及专项附加扣除档案。"""

    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("book_id", "emp_code", name="uq_employees_book_code"),
        UniqueConstraint("book_id", "id_number", name="uq_employees_book_id_number"),
        Index("ix_employees_tenant_book_status", "tenant_id", "book_id", "status"),
        CheckConstraint("status IN ('ACTIVE','RESIGNED')", name="status_valid"),
        CheckConstraint("base_salary >= 0 AND post_allowance >= 0", name="salary_non_negative"),
        CheckConstraint(
            "social_security_base >= 0 AND housing_fund_base >= 0", name="base_non_negative"
        ),
        CheckConstraint(
            "pension_emp_rate >= 0 AND pension_emp_rate <= 1 "
            "AND medical_emp_rate >= 0 AND medical_emp_rate <= 1 "
            "AND unemployment_emp_rate >= 0 AND unemployment_emp_rate <= 1 "
            "AND housing_fund_emp_rate >= 0 AND housing_fund_emp_rate <= 1 "
            "AND pension_co_rate >= 0 AND pension_co_rate <= 1 "
            "AND medical_co_rate >= 0 AND medical_co_rate <= 1 "
            "AND unemployment_co_rate >= 0 AND unemployment_co_rate <= 1 "
            "AND injury_co_rate >= 0 AND injury_co_rate <= 1 "
            "AND housing_fund_co_rate >= 0 AND housing_fund_co_rate <= 1",
            name="rates_range",
        ),
        CheckConstraint(
            "ded_child_edu >= 0 AND ded_continuing_edu >= 0 AND ded_housing_loan >= 0 "
            "AND ded_housing_rent >= 0 AND ded_elderly_care >= 0 "
            "AND ded_infant_care >= 0 AND ded_other >= 0",
            name="deductions_non_negative",
        ),
        CheckConstraint("leave_date IS NULL OR leave_date >= hire_date", name="leave_after_hire"),
    )

    emp_code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    id_type: Mapped[str] = mapped_column(String(32), nullable=False, default="居民身份证")
    id_number: Mapped[str] = mapped_column(String(64), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    bank_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    bank_account_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    department_aux_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auxiliary_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    employee_aux_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auxiliary_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    expense_account_code: Mapped[str] = mapped_column(String(32), nullable=False)
    hire_date: Mapped[date] = mapped_column(Date, nullable=False)
    leave_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=EmployeeStatus.ACTIVE.value
    )
    base_salary: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    post_allowance: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    social_security_base: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    housing_fund_base: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )

    pension_emp_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.080000")
    )
    medical_emp_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.020000")
    )
    unemployment_emp_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.005000")
    )
    housing_fund_emp_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.070000")
    )

    pension_co_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.160000")
    )
    medical_co_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.090000")
    )
    unemployment_co_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.005000")
    )
    injury_co_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.002000")
    )
    housing_fund_co_rate: Mapped[Decimal] = mapped_column(
        RATE_TYPE, nullable=False, default=Decimal("0.070000")
    )

    ded_child_edu: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_continuing_edu: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_housing_loan: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_housing_rent: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_elderly_care: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_infant_care: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_other: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")


class PayrollRun(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """月度薪酬计算批次主表（每账套每期间唯一）。"""

    __tablename__ = "payroll_runs"
    __table_args__ = (
        UniqueConstraint("book_id", "period", name="uq_payroll_runs_book_period"),
        Index("ix_payroll_runs_tenant_book_year", "tenant_id", "book_id", "tax_year"),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
        CheckConstraint("tax_month >= 1 AND tax_month <= 12", name="tax_month_range"),
        CheckConstraint("status IN ('DRAFT','CONFIRMED','PAID')", name="status_valid"),
        CheckConstraint("employee_count >= 0", name="emp_count_non_negative"),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    tax_year: Mapped[int] = mapped_column(Integer, nullable=False)
    tax_month: Mapped[int] = mapped_column(Integer, nullable=False)
    pay_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=PayrollRunStatus.DRAFT.value
    )
    employee_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_gross_pay: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_personal_social_security: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_personal_housing_fund: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_company_social_security: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_company_housing_fund: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_special_additional_deduction: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_iit: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    total_net_pay: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    accrual_voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="SET NULL"),
        nullable=True,
    )
    payment_voucher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vouchers.id", ondelete="SET NULL"),
        nullable=True,
    )
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    items: Mapped[list["PayrollItem"]] = relationship(
        back_populates="payroll_run",
        cascade="all, delete-orphan",
    )


class PayrollItem(Base, UUIDMixin, TenantBookMixin, TimestampMixin):
    """员工月度工资明细与累计预扣法个税计算留痕表。"""

    __tablename__ = "payroll_items"
    __table_args__ = (
        UniqueConstraint(
            "payroll_run_id", "employee_id", name="uq_payroll_items_run_employee"
        ),
        Index(
            "ix_payroll_items_tenant_book_emp_year",
            "tenant_id",
            "book_id",
            "employee_id",
            "tax_year",
        ),
        CheckConstraint("period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="period_format"),
        CheckConstraint("ytd_months >= 1 AND ytd_months <= 12", name="ytd_months_range"),
        CheckConstraint(
            "tax_bracket_level >= 1 AND tax_bracket_level <= 7", name="bracket_level_range"
        ),
        CheckConstraint("current_iit >= 0", name="current_iit_non_negative"),
    )

    payroll_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("payroll_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("employees.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    tax_year: Mapped[int] = mapped_column(Integer, nullable=False)

    base_salary: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    post_allowance: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    bonus: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False, default=Decimal("0.00"))
    overtime_pay: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    other_allowance: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    absence_deduction: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    gross_pay: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)

    emp_pension: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    emp_medical: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    emp_unemployment: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    emp_housing_fund: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    personal_social_security: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    personal_housing_fund: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )

    co_pension: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    co_medical: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    co_unemployment: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    co_injury: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    co_housing_fund: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    company_social_security: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    company_housing_fund: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )

    ded_child_edu: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_continuing_edu: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_housing_loan: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_housing_rent: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_elderly_care: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_infant_care: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    ded_other: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )
    special_additional_deduction: Mapped[Decimal] = mapped_column(
        MONEY_TYPE, nullable=False, default=Decimal("0.00")
    )

    ytd_months: Mapped[int] = mapped_column(Integer, nullable=False)
    ytd_gross_pay: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    ytd_basic_deduction: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    ytd_special_deduction: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    ytd_special_additional_deduction: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    ytd_other_deduction: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    ytd_taxable_income: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    tax_bracket_level: Mapped[int] = mapped_column(Integer, nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(RATE_TYPE, nullable=False)
    quick_deduction: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    ytd_tax_payable: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    ytd_tax_already_withheld: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    current_iit: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    net_pay: Mapped[Decimal] = mapped_column(MONEY_TYPE, nullable=False)
    remark: Mapped[str] = mapped_column(String(300), nullable=False, default="")

    payroll_run: Mapped["PayrollRun"] = relationship(back_populates="items")
