"""薪酬社保拆算、累计预扣法个税计算与计提/发放双凭证领域服务。"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from finbox.core.audit import record_audit
from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import ConflictAppError, NotFoundAppError, ValidationAppError
from finbox.models.book import AuxiliaryItem, AuxType, Book
from finbox.models.ledger import Account, Voucher, VoucherSourceType
from finbox.models.payroll import (
    Employee,
    EmployeeStatus,
    PayrollItem,
    PayrollRun,
    PayrollRunStatus,
)
from finbox.modules.invoice.service import resolve_aux_for_account, validate_aux_item_in_book
from finbox.modules.ledger.locks_service import assert_not_locked, period_date_bounds
from finbox.modules.ledger.schemas import CreateVoucherRequest, VoucherLineInput
from finbox.modules.ledger.voucher_service import (
    approve_voucher,
    create_voucher_draft,
    format_voucher_no,
    post_voucher,
)
from finbox.modules.payroll.exporter import build_iit_bureau_excel
from finbox.modules.payroll.iit_engine import (
    calculate_cumulative_iit,
    compute_social_security_and_hf,
    compute_ytd_months,
    load_iit_policy,
)
from finbox.modules.payroll.schemas import (
    CreateEmployeeRequest,
    EmployeeResponse,
    EmployeeYtdLedgerResponse,
    EmployeeYtdMonthRow,
    GeneratePayrollRunRequest,
    GeneratePayrollVouchersRequest,
    PayrollItemResponse,
    PayrollRunDetailResponse,
    PayrollRunSummaryItem,
    ResignEmployeeRequest,
    UpdateEmployeeRequest,
    UpdatePayrollItemRequest,
)


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _default_salary_expense_code(standard: str) -> str:
    return "660201" if standard == "ENTERPRISE" else "560201"


async def _find_leaf_account(db: AsyncSession, *, book_id: uuid.UUID, code: str) -> Account:
    cleaned = code.strip()
    acct = (
        await db.execute(
            select(Account).where(Account.book_id == book_id, Account.code == cleaned)
        )
    ).scalar_one_or_none()
    if acct is None or not acct.is_active or not acct.is_leaf:
        raise ValidationAppError(
            f"会计科目 {cleaned} 不存在、已停用或非末级科目",
            error_code="INVALID_ACCOUNT",
        )
    return acct


async def _load_dept_names(
    db: AsyncSession, dept_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not dept_ids:
        return {}
    rows = (
        await db.execute(
            select(AuxiliaryItem.id, AuxiliaryItem.name).where(AuxiliaryItem.id.in_(dept_ids))
        )
    ).all()
    return {uid: name for uid, name in rows}


async def _load_voucher_nos(
    db: AsyncSession, voucher_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not voucher_ids:
        return {}
    rows = (
        await db.execute(
            select(Voucher.id, Voucher.voucher_word, Voucher.voucher_no).where(
                Voucher.id.in_(voucher_ids)
            )
        )
    ).all()
    return {vid: format_voucher_no(word, no) for vid, word, no in rows}


async def _next_emp_code(db: AsyncSession, *, book_id: uuid.UUID) -> str:
    existing = (
        await db.execute(
            select(Employee.emp_code).where(
                Employee.book_id == book_id,
                Employee.emp_code.like("EMP-%"),
            )
        )
    ).scalars().all()
    max_num = 0
    for code in existing:
        tail = code.replace("EMP-", "", 1)
        if tail.isdigit():
            max_num = max(max_num, int(tail))
    return f"EMP-{max_num + 1:04d}"


async def _ensure_employee_aux(
    db: AsyncSession, *, book: Book, emp_code: str, name: str
) -> uuid.UUID:
    existing = (
        await db.execute(
            select(AuxiliaryItem).where(
                AuxiliaryItem.book_id == book.id,
                AuxiliaryItem.aux_type == AuxType.EMPLOYEE.value,
                AuxiliaryItem.code == emp_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing.id
    aux = AuxiliaryItem(
        tenant_id=book.tenant_id,
        book_id=book.id,
        aux_type=AuxType.EMPLOYEE.value,
        code=emp_code,
        name=name,
        is_active=True,
    )
    db.add(aux)
    await db.flush()
    return aux.id


def _sum_special_add_ded(obj: Employee | PayrollItem) -> Decimal:
    return to_money(
        obj.ded_child_edu
        + obj.ded_continuing_edu
        + obj.ded_housing_loan
        + obj.ded_housing_rent
        + obj.ded_elderly_care
        + obj.ded_infant_care
        + obj.ded_other
    )


def _to_emp_resp(emp: Employee, dept_map: dict[uuid.UUID, str]) -> EmployeeResponse:
    return EmployeeResponse(
        id=emp.id,
        emp_code=emp.emp_code,
        name=emp.name,
        id_type=emp.id_type,
        id_number=emp.id_number,
        phone=emp.phone,
        bank_name=emp.bank_name,
        bank_account_no=emp.bank_account_no,
        department_aux_id=emp.department_aux_id,
        department_name=dept_map.get(emp.department_aux_id) if emp.department_aux_id else None,
        employee_aux_id=emp.employee_aux_id,
        expense_account_code=emp.expense_account_code,
        hire_date=emp.hire_date,
        leave_date=emp.leave_date,
        status=emp.status,
        base_salary=_fmt(emp.base_salary),
        post_allowance=_fmt(emp.post_allowance),
        social_security_base=_fmt(emp.social_security_base),
        housing_fund_base=_fmt(emp.housing_fund_base),
        pension_emp_rate=f"{emp.pension_emp_rate:.6f}",
        medical_emp_rate=f"{emp.medical_emp_rate:.6f}",
        unemployment_emp_rate=f"{emp.unemployment_emp_rate:.6f}",
        housing_fund_emp_rate=f"{emp.housing_fund_emp_rate:.6f}",
        pension_co_rate=f"{emp.pension_co_rate:.6f}",
        medical_co_rate=f"{emp.medical_co_rate:.6f}",
        unemployment_co_rate=f"{emp.unemployment_co_rate:.6f}",
        injury_co_rate=f"{emp.injury_co_rate:.6f}",
        housing_fund_co_rate=f"{emp.housing_fund_co_rate:.6f}",
        ded_child_edu=_fmt(emp.ded_child_edu),
        ded_continuing_edu=_fmt(emp.ded_continuing_edu),
        ded_housing_loan=_fmt(emp.ded_housing_loan),
        ded_housing_rent=_fmt(emp.ded_housing_rent),
        ded_elderly_care=_fmt(emp.ded_elderly_care),
        ded_infant_care=_fmt(emp.ded_infant_care),
        ded_other=_fmt(emp.ded_other),
        monthly_special_additional_total=_fmt(_sum_special_add_ded(emp)),
        remark=emp.remark,
        created_at=emp.created_at,
    )


async def list_employees(
    db: AsyncSession, *, book: Book, status: str | None = None
) -> list[EmployeeResponse]:
    stmt = select(Employee).where(Employee.book_id == book.id)
    if status:
        stmt = stmt.where(Employee.status == status)
    rows = (await db.execute(stmt.order_by(Employee.emp_code.asc()))).scalars().all()
    dept_ids = {e.department_aux_id for e in rows if e.department_aux_id is not None}
    dept_map = await _load_dept_names(db, dept_ids)
    return [_to_emp_resp(e, dept_map) for e in rows]


async def create_employee(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateEmployeeRequest,
    ip_address: str | None = None,
) -> EmployeeResponse:
    emp_code = (
        payload.emp_code.strip().upper()
        if payload.emp_code and payload.emp_code.strip()
        else await _next_emp_code(db, book_id=book.id)
    )
    dup_code = (
        await db.execute(
            select(Employee.id).where(Employee.book_id == book.id, Employee.emp_code == emp_code)
        )
    ).scalar_one_or_none()
    if dup_code is not None:
        raise ConflictAppError(f"工号 {emp_code} 已存在", error_code="DUPLICATE_EMP_CODE")

    id_no = payload.id_number.strip().upper()
    dup_id = (
        await db.execute(
            select(Employee.id).where(Employee.book_id == book.id, Employee.id_number == id_no)
        )
    ).scalar_one_or_none()
    if dup_id is not None:
        raise ConflictAppError(f"证照号码 {id_no} 已存在", error_code="DUPLICATE_ID_NUMBER")

    _, dept_aux_id = await validate_aux_item_in_book(
        db,
        book_id=book.id,
        aux_item_id=payload.department_aux_id,
        aux_type=AuxType.DEPARTMENT.value if payload.department_aux_id else None,
    )
    exp_code = (
        payload.expense_account_code.strip()
        if payload.expense_account_code and payload.expense_account_code.strip()
        else _default_salary_expense_code(book.accounting_standard)
    )
    await _find_leaf_account(db, book_id=book.id, code=exp_code)

    emp_aux_id = await _ensure_employee_aux(
        db, book=book, emp_code=emp_code, name=payload.name.strip()
    )
    emp = Employee(
        tenant_id=book.tenant_id,
        book_id=book.id,
        emp_code=emp_code,
        name=payload.name.strip(),
        id_type=payload.id_type.strip(),
        id_number=id_no,
        phone=payload.phone.strip(),
        bank_name=payload.bank_name.strip(),
        bank_account_no=payload.bank_account_no.strip(),
        department_aux_id=dept_aux_id,
        employee_aux_id=emp_aux_id,
        expense_account_code=exp_code,
        hire_date=payload.hire_date,
        status=EmployeeStatus.ACTIVE.value,
        base_salary=payload.base_salary,
        post_allowance=payload.post_allowance,
        social_security_base=payload.social_security_base,
        housing_fund_base=payload.housing_fund_base,
        pension_emp_rate=payload.pension_emp_rate,
        medical_emp_rate=payload.medical_emp_rate,
        unemployment_emp_rate=payload.unemployment_emp_rate,
        housing_fund_emp_rate=payload.housing_fund_emp_rate,
        pension_co_rate=payload.pension_co_rate,
        medical_co_rate=payload.medical_co_rate,
        unemployment_co_rate=payload.unemployment_co_rate,
        injury_co_rate=payload.injury_co_rate,
        housing_fund_co_rate=payload.housing_fund_co_rate,
        ded_child_edu=payload.ded_child_edu,
        ded_continuing_edu=payload.ded_continuing_edu,
        ded_housing_loan=payload.ded_housing_loan,
        ded_housing_rent=payload.ded_housing_rent,
        ded_elderly_care=payload.ded_elderly_care,
        ded_infant_care=payload.ded_infant_care,
        ded_other=payload.ded_other,
        remark=payload.remark.strip(),
    )
    db.add(emp)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="EMPLOYEE_CREATED",
        entity_type="EMPLOYEE",
        entity_id=emp.id,
        after_data={"emp_code": emp.emp_code, "name": emp.name},
        ip_address=ip_address,
    )
    dept_map = await _load_dept_names(db, {dept_aux_id} if dept_aux_id else set())
    return _to_emp_resp(emp, dept_map)


async def update_employee(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    employee_id: uuid.UUID,
    payload: UpdateEmployeeRequest,
    ip_address: str | None = None,
) -> EmployeeResponse:
    emp = (
        await db.execute(select(Employee).where(Employee.id == employee_id).with_for_update())
    ).scalar_one_or_none()
    if emp is None:
        raise NotFoundAppError("员工档案不存在或无权访问", error_code="EMPLOYEE_NOT_FOUND")

    if payload.department_aux_id is not None:
        _, emp.department_aux_id = await validate_aux_item_in_book(
            db,
            book_id=book.id,
            aux_item_id=payload.department_aux_id,
            aux_type=AuxType.DEPARTMENT.value,
        )
    if payload.expense_account_code is not None and payload.expense_account_code.strip():
        acct = await _find_leaf_account(
            db, book_id=book.id, code=payload.expense_account_code
        )
        emp.expense_account_code = acct.code

    for field in (
        "name",
        "phone",
        "bank_name",
        "bank_account_no",
        "base_salary",
        "post_allowance",
        "social_security_base",
        "housing_fund_base",
        "pension_emp_rate",
        "medical_emp_rate",
        "unemployment_emp_rate",
        "housing_fund_emp_rate",
        "pension_co_rate",
        "medical_co_rate",
        "unemployment_co_rate",
        "injury_co_rate",
        "housing_fund_co_rate",
        "ded_child_edu",
        "ded_continuing_edu",
        "ded_housing_loan",
        "ded_housing_rent",
        "ded_elderly_care",
        "ded_infant_care",
        "ded_other",
        "remark",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(emp, field, val.strip() if isinstance(val, str) else val)

    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="EMPLOYEE_UPDATED",
        entity_type="EMPLOYEE",
        entity_id=emp.id,
        after_data={"emp_code": emp.emp_code, "name": emp.name},
        ip_address=ip_address,
    )
    dept_map = await _load_dept_names(
        db, {emp.department_aux_id} if emp.department_aux_id else set()
    )
    return _to_emp_resp(emp, dept_map)


async def resign_employee(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    employee_id: uuid.UUID,
    payload: ResignEmployeeRequest,
    ip_address: str | None = None,
) -> EmployeeResponse:
    emp = (
        await db.execute(select(Employee).where(Employee.id == employee_id).with_for_update())
    ).scalar_one_or_none()
    if emp is None:
        raise NotFoundAppError("员工档案不存在或无权访问", error_code="EMPLOYEE_NOT_FOUND")
    if payload.leave_date < emp.hire_date:
        raise ValidationAppError("离职日期不能早于入职日期")

    leave_period = payload.leave_date.strftime("%Y-%m")
    await assert_not_locked(
        db, book_id=book.id, tx_date=payload.leave_date, period=leave_period, module="PAYROLL"
    )

    draft_runs = (
        await db.execute(
            select(PayrollRun)
            .where(
                PayrollRun.book_id == book.id,
                PayrollRun.tax_year == payload.leave_date.year,
                PayrollRun.period >= leave_period,
                PayrollRun.status == PayrollRunStatus.DRAFT.value,
            )
            .order_by(PayrollRun.period.asc())
        )
    ).scalars().all()
    for run in draft_runs:
        await assert_not_locked(
            db, book_id=book.id, tx_date=run.pay_date, period=run.period, module="PAYROLL"
        )

    emp.leave_date = payload.leave_date
    emp.status = EmployeeStatus.RESIGNED.value
    if payload.remark.strip():
        emp.remark = payload.remark.strip()
    await db.flush()

    # 若离职月及同年度后续月份存在 DRAFT 工资表，自动级联重算（含停发及累计月数回退）
    for run in draft_runs:
        await _recalculate_run(db, book=book, run=run)

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="EMPLOYEE_RESIGNED",
        entity_type="EMPLOYEE",
        entity_id=emp.id,
        after_data={"leave_date": emp.leave_date.isoformat()},
        ip_address=ip_address,
    )
    dept_map = await _load_dept_names(
        db, {emp.department_aux_id} if emp.department_aux_id else set()
    )
    return _to_emp_resp(emp, dept_map)


async def _load_prev_ytd_map(
    db: AsyncSession, *, book_id: uuid.UUID, tax_year: int, before_period: str
) -> dict[uuid.UUID, dict[str, Decimal]]:
    rows = (
        await db.execute(
            select(PayrollItem).where(
                PayrollItem.book_id == book_id,
                PayrollItem.tax_year == tax_year,
                PayrollItem.period < before_period,
            )
        )
    ).scalars().all()
    acc: dict[uuid.UUID, dict[str, Decimal]] = {}
    for it in rows:
        bucket = acc.setdefault(
            it.employee_id,
            {
                "gross": ZERO_MONEY,
                "special": ZERO_MONEY,
                "special_add": ZERO_MONEY,
                "other": ZERO_MONEY,
                "tax": ZERO_MONEY,
            },
        )
        bucket["gross"] += to_money(it.gross_pay)
        bucket["special"] += to_money(it.personal_social_security + it.personal_housing_fund)
        bucket["special_add"] += to_money(it.special_additional_deduction)
        bucket["other"] += ZERO_MONEY
        bucket["tax"] += to_money(it.current_iit)
    return acc


def _refresh_run_totals(run: PayrollRun, items: list[PayrollItem]) -> None:
    run.employee_count = len(items)
    run.total_gross_pay = sum((to_money(i.gross_pay) for i in items), ZERO_MONEY)
    run.total_personal_social_security = sum(
        (to_money(i.personal_social_security) for i in items), ZERO_MONEY
    )
    run.total_personal_housing_fund = sum(
        (to_money(i.personal_housing_fund) for i in items), ZERO_MONEY
    )
    run.total_company_social_security = sum(
        (to_money(i.company_social_security) for i in items), ZERO_MONEY
    )
    run.total_company_housing_fund = sum(
        (to_money(i.company_housing_fund) for i in items), ZERO_MONEY
    )
    run.total_special_additional_deduction = sum(
        (to_money(i.special_additional_deduction) for i in items), ZERO_MONEY
    )
    run.total_iit = sum((to_money(i.current_iit) for i in items), ZERO_MONEY)
    run.total_net_pay = sum((to_money(i.net_pay) for i in items), ZERO_MONEY)


async def _recalculate_run(
    db: AsyncSession,
    *,
    book: Book,
    run: PayrollRun,
) -> list[PayrollItem]:
    first_day, last_day = period_date_bounds(run.period)
    monthly_basic, brackets = await load_iit_policy(db)
    prev_map = await _load_prev_ytd_map(
        db, book_id=book.id, tax_year=run.tax_year, before_period=run.period
    )

    eligible_emps = (
        await db.execute(
            select(Employee)
            .where(
                Employee.book_id == book.id,
                Employee.hire_date <= last_day,
            )
            .order_by(Employee.emp_code.asc())
        )
    ).scalars().all()
    active_emps = [
        e for e in eligible_emps if e.leave_date is None or e.leave_date >= first_day
    ]
    active_ids = {e.id for e in active_emps}

    existing_items = (
        await db.execute(
            select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)
        )
    ).scalars().all()
    existing_by_emp = {it.employee_id: it for it in existing_items}

    # 删除已不在发薪范围的旧明细（例如当月之前离职）
    for it in list(existing_items):
        if it.employee_id not in active_ids:
            await db.delete(it)
    await db.flush()

    final_items: list[PayrollItem] = []
    for emp in active_emps:
        existing = existing_by_emp.get(emp.id)
        if existing is None:
            it = PayrollItem(
                tenant_id=book.tenant_id,
                book_id=book.id,
                payroll_run_id=run.id,
                employee_id=emp.id,
                period=run.period,
                tax_year=run.tax_year,
                base_salary=to_money(emp.base_salary),
                post_allowance=to_money(emp.post_allowance),
                bonus=ZERO_MONEY,
                overtime_pay=ZERO_MONEY,
                other_allowance=ZERO_MONEY,
                absence_deduction=ZERO_MONEY,
                gross_pay=ZERO_MONEY,
                ded_child_edu=to_money(emp.ded_child_edu),
                ded_continuing_edu=to_money(emp.ded_continuing_edu),
                ded_housing_loan=to_money(emp.ded_housing_loan),
                ded_housing_rent=to_money(emp.ded_housing_rent),
                ded_elderly_care=to_money(emp.ded_elderly_care),
                ded_infant_care=to_money(emp.ded_infant_care),
                ded_other=to_money(emp.ded_other),
                ytd_months=1,
                ytd_gross_pay=ZERO_MONEY,
                ytd_basic_deduction=ZERO_MONEY,
                ytd_special_deduction=ZERO_MONEY,
                ytd_special_additional_deduction=ZERO_MONEY,
                ytd_other_deduction=ZERO_MONEY,
                ytd_taxable_income=ZERO_MONEY,
                tax_bracket_level=1,
                tax_rate=Decimal("0.030000"),
                quick_deduction=ZERO_MONEY,
                ytd_tax_payable=ZERO_MONEY,
                ytd_tax_already_withheld=ZERO_MONEY,
                current_iit=ZERO_MONEY,
                net_pay=ZERO_MONEY,
            )
            db.add(it)
        else:
            it = existing

        gross = max(
            ZERO_MONEY,
            to_money(it.base_salary)
            + to_money(it.post_allowance)
            + to_money(it.bonus)
            + to_money(it.overtime_pay)
            + to_money(it.other_allowance)
            - to_money(it.absence_deduction),
        )
        it.gross_pay = gross

        ss = compute_social_security_and_hf(
            social_security_base=emp.social_security_base,
            housing_fund_base=emp.housing_fund_base,
            pension_emp_rate=emp.pension_emp_rate,
            medical_emp_rate=emp.medical_emp_rate,
            unemployment_emp_rate=emp.unemployment_emp_rate,
            housing_fund_emp_rate=emp.housing_fund_emp_rate,
            pension_co_rate=emp.pension_co_rate,
            medical_co_rate=emp.medical_co_rate,
            unemployment_co_rate=emp.unemployment_co_rate,
            injury_co_rate=emp.injury_co_rate,
            housing_fund_co_rate=emp.housing_fund_co_rate,
        )
        it.emp_pension = ss.emp_pension
        it.emp_medical = ss.emp_medical
        it.emp_unemployment = ss.emp_unemployment
        it.emp_housing_fund = ss.emp_housing_fund
        it.personal_social_security = ss.personal_social_security
        it.personal_housing_fund = ss.personal_housing_fund
        it.co_pension = ss.co_pension
        it.co_medical = ss.co_medical
        it.co_unemployment = ss.co_unemployment
        it.co_injury = ss.co_injury
        it.co_housing_fund = ss.co_housing_fund
        it.company_social_security = ss.company_social_security
        it.company_housing_fund = ss.company_housing_fund

        cur_special_add = _sum_special_add_ded(it)
        it.special_additional_deduction = cur_special_add

        prev = prev_map.get(emp.id, {})
        ytd_m = compute_ytd_months(
            hire_date=emp.hire_date,
            leave_date=emp.leave_date,
            tax_year=run.tax_year,
            tax_month=run.tax_month,
        )
        iit = calculate_cumulative_iit(
            ytd_months=ytd_m,
            prev_gross_pay=prev.get("gross", ZERO_MONEY),
            prev_special_deduction=prev.get("special", ZERO_MONEY),
            prev_special_additional_deduction=prev.get("special_add", ZERO_MONEY),
            prev_other_deduction=prev.get("other", ZERO_MONEY),
            prev_tax_withheld=prev.get("tax", ZERO_MONEY),
            current_gross_pay=gross,
            current_special_deduction=ss.personal_social_security + ss.personal_housing_fund,
            current_special_additional_deduction=cur_special_add,
            monthly_basic_deduction=monthly_basic,
            brackets=brackets,
        )
        it.ytd_months = iit.ytd_months
        it.ytd_gross_pay = iit.ytd_gross_pay
        it.ytd_basic_deduction = iit.ytd_basic_deduction
        it.ytd_special_deduction = iit.ytd_special_deduction
        it.ytd_special_additional_deduction = iit.ytd_special_additional_deduction
        it.ytd_other_deduction = iit.ytd_other_deduction
        it.ytd_taxable_income = iit.ytd_taxable_income
        it.tax_bracket_level = iit.tax_bracket_level
        it.tax_rate = iit.tax_rate
        it.quick_deduction = iit.quick_deduction
        it.ytd_tax_payable = iit.ytd_tax_payable
        it.ytd_tax_already_withheld = iit.ytd_tax_already_withheld
        it.current_iit = iit.current_iit
        it.net_pay = (
            gross
            - ss.personal_social_security
            - ss.personal_housing_fund
            - iit.current_iit
        )
        final_items.append(it)

    _refresh_run_totals(run, final_items)
    await db.flush()
    return final_items


async def _cascade_recalc_later_drafts(
    db: AsyncSession, *, book: Book, tax_year: int, after_period: str
) -> None:
    later_runs = (
        await db.execute(
            select(PayrollRun)
            .where(
                PayrollRun.book_id == book.id,
                PayrollRun.tax_year == tax_year,
                PayrollRun.period > after_period,
                PayrollRun.status == PayrollRunStatus.DRAFT.value,
            )
            .order_by(PayrollRun.period.asc())
        )
    ).scalars().all()
    for later in later_runs:
        await _recalculate_run(db, book=book, run=later)


async def generate_or_recalc_payroll_run(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: GeneratePayrollRunRequest,
    ip_address: str | None = None,
) -> PayrollRunDetailResponse:
    period = payload.period
    year_s, month_s = period.split("-")
    tax_year, tax_month = int(year_s), int(month_s)
    _, last_day = period_date_bounds(period)
    pay_date = payload.pay_date or date(last_day.year, last_day.month, last_day.day)

    await assert_not_locked(
        db, book_id=book.id, tx_date=pay_date, period=period, module="PAYROLL"
    )

    run = (
        await db.execute(
            select(PayrollRun)
            .where(PayrollRun.book_id == book.id, PayrollRun.period == period)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if run is not None and run.status != PayrollRunStatus.DRAFT.value:
        raise ConflictAppError(
            "该期间工资表已确认或已发放，如需调整请先撤回确认",
            error_code="PAYROLL_RUN_LOCKED",
        )
    if run is None:
        run = PayrollRun(
            tenant_id=book.tenant_id,
            book_id=book.id,
            period=period,
            tax_year=tax_year,
            tax_month=tax_month,
            pay_date=pay_date,
            status=PayrollRunStatus.DRAFT.value,
            remark=payload.remark.strip(),
            created_by=actor_user_id,
        )
        db.add(run)
        await db.flush()
    else:
        run.pay_date = pay_date
        if payload.remark.strip():
            run.remark = payload.remark.strip()

    await _recalculate_run(db, book=book, run=run)
    await _cascade_recalc_later_drafts(
        db, book=book, tax_year=tax_year, after_period=period
    )
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="PAYROLL_RUN_GENERATED",
        entity_type="PAYROLL_RUN",
        entity_id=run.id,
        after_data={
            "period": run.period,
            "employee_count": run.employee_count,
            "total_gross_pay": _fmt(run.total_gross_pay),
            "total_iit": _fmt(run.total_iit),
            "total_net_pay": _fmt(run.total_net_pay),
        },
        ip_address=ip_address,
    )
    return await get_payroll_run_detail(db, run_id=run.id)


async def list_payroll_runs(db: AsyncSession, *, book: Book) -> list[PayrollRunSummaryItem]:
    runs = (
        await db.execute(
            select(PayrollRun)
            .where(PayrollRun.book_id == book.id)
            .order_by(PayrollRun.period.desc())
        )
    ).scalars().all()
    vids: set[uuid.UUID] = set()
    for r in runs:
        if r.accrual_voucher_id:
            vids.add(r.accrual_voucher_id)
        if r.payment_voucher_id:
            vids.add(r.payment_voucher_id)
    vmap = await _load_voucher_nos(db, vids)
    return [
        PayrollRunSummaryItem(
            id=r.id,
            period=r.period,
            tax_year=r.tax_year,
            tax_month=r.tax_month,
            pay_date=r.pay_date,
            status=r.status,
            employee_count=r.employee_count,
            total_gross_pay=_fmt(r.total_gross_pay),
            total_personal_social_security=_fmt(r.total_personal_social_security),
            total_personal_housing_fund=_fmt(r.total_personal_housing_fund),
            total_company_social_security=_fmt(r.total_company_social_security),
            total_company_housing_fund=_fmt(r.total_company_housing_fund),
            total_special_additional_deduction=_fmt(r.total_special_additional_deduction),
            total_iit=_fmt(r.total_iit),
            total_net_pay=_fmt(r.total_net_pay),
            accrual_voucher_id=r.accrual_voucher_id,
            accrual_voucher_no=vmap.get(r.accrual_voucher_id) if r.accrual_voucher_id else None,
            payment_voucher_id=r.payment_voucher_id,
            payment_voucher_no=vmap.get(r.payment_voucher_id) if r.payment_voucher_id else None,
            remark=r.remark,
            created_at=r.created_at,
        )
        for r in runs
    ]


async def get_payroll_run_detail(
    db: AsyncSession, *, run_id: uuid.UUID
) -> PayrollRunDetailResponse:
    run = (
        await db.execute(
            select(PayrollRun)
            .options(selectinload(PayrollRun.items))
            .where(PayrollRun.id == run_id)
        )
    ).scalar_one_or_none()
    if run is None:
        raise NotFoundAppError("工资表批次不存在或无权访问", error_code="PAYROLL_RUN_NOT_FOUND")

    emp_ids = {it.employee_id for it in run.items}
    emp_map: dict[uuid.UUID, Employee] = {}
    if emp_ids:
        emps = (
            await db.execute(select(Employee).where(Employee.id.in_(emp_ids)))
        ).scalars().all()
        emp_map = {e.id: e for e in emps}
    dept_ids = {e.department_aux_id for e in emp_map.values() if e.department_aux_id}
    dept_map = await _load_dept_names(db, dept_ids)
    vids = {v for v in (run.accrual_voucher_id, run.payment_voucher_id) if v is not None}
    vmap = await _load_voucher_nos(db, vids)

    sorted_items = sorted(
        run.items,
        key=lambda it: emp_map[it.employee_id].emp_code if it.employee_id in emp_map else "",
    )
    return PayrollRunDetailResponse(
        id=run.id,
        period=run.period,
        tax_year=run.tax_year,
        tax_month=run.tax_month,
        pay_date=run.pay_date,
        status=run.status,
        employee_count=run.employee_count,
        total_gross_pay=_fmt(run.total_gross_pay),
        total_personal_social_security=_fmt(run.total_personal_social_security),
        total_personal_housing_fund=_fmt(run.total_personal_housing_fund),
        total_company_social_security=_fmt(run.total_company_social_security),
        total_company_housing_fund=_fmt(run.total_company_housing_fund),
        total_special_additional_deduction=_fmt(run.total_special_additional_deduction),
        total_iit=_fmt(run.total_iit),
        total_net_pay=_fmt(run.total_net_pay),
        accrual_voucher_id=run.accrual_voucher_id,
        accrual_voucher_no=vmap.get(run.accrual_voucher_id) if run.accrual_voucher_id else None,
        payment_voucher_id=run.payment_voucher_id,
        payment_voucher_no=vmap.get(run.payment_voucher_id) if run.payment_voucher_id else None,
        remark=run.remark,
        created_at=run.created_at,
        items=[
            PayrollItemResponse(
                id=it.id,
                employee_id=it.employee_id,
                emp_code=emp_map[it.employee_id].emp_code if it.employee_id in emp_map else "",
                employee_name=emp_map[it.employee_id].name if it.employee_id in emp_map else "",
                id_number=emp_map[it.employee_id].id_number if it.employee_id in emp_map else "",
                department_name=(
                    dept_map.get(emp_map[it.employee_id].department_aux_id)
                    if it.employee_id in emp_map and emp_map[it.employee_id].department_aux_id
                    else None
                ),
                period=it.period,
                tax_year=it.tax_year,
                base_salary=_fmt(it.base_salary),
                post_allowance=_fmt(it.post_allowance),
                bonus=_fmt(it.bonus),
                overtime_pay=_fmt(it.overtime_pay),
                other_allowance=_fmt(it.other_allowance),
                absence_deduction=_fmt(it.absence_deduction),
                gross_pay=_fmt(it.gross_pay),
                emp_pension=_fmt(it.emp_pension),
                emp_medical=_fmt(it.emp_medical),
                emp_unemployment=_fmt(it.emp_unemployment),
                emp_housing_fund=_fmt(it.emp_housing_fund),
                personal_social_security=_fmt(it.personal_social_security),
                personal_housing_fund=_fmt(it.personal_housing_fund),
                co_pension=_fmt(it.co_pension),
                co_medical=_fmt(it.co_medical),
                co_unemployment=_fmt(it.co_unemployment),
                co_injury=_fmt(it.co_injury),
                co_housing_fund=_fmt(it.co_housing_fund),
                company_social_security=_fmt(it.company_social_security),
                company_housing_fund=_fmt(it.company_housing_fund),
                ded_child_edu=_fmt(it.ded_child_edu),
                ded_continuing_edu=_fmt(it.ded_continuing_edu),
                ded_housing_loan=_fmt(it.ded_housing_loan),
                ded_housing_rent=_fmt(it.ded_housing_rent),
                ded_elderly_care=_fmt(it.ded_elderly_care),
                ded_infant_care=_fmt(it.ded_infant_care),
                ded_other=_fmt(it.ded_other),
                special_additional_deduction=_fmt(it.special_additional_deduction),
                ytd_months=it.ytd_months,
                ytd_gross_pay=_fmt(it.ytd_gross_pay),
                ytd_basic_deduction=_fmt(it.ytd_basic_deduction),
                ytd_special_deduction=_fmt(it.ytd_special_deduction),
                ytd_special_additional_deduction=_fmt(it.ytd_special_additional_deduction),
                ytd_other_deduction=_fmt(it.ytd_other_deduction),
                ytd_taxable_income=_fmt(it.ytd_taxable_income),
                tax_bracket_level=it.tax_bracket_level,
                tax_rate=f"{it.tax_rate:.6f}",
                quick_deduction=_fmt(it.quick_deduction),
                ytd_tax_payable=_fmt(it.ytd_tax_payable),
                ytd_tax_already_withheld=_fmt(it.ytd_tax_already_withheld),
                current_iit=_fmt(it.current_iit),
                net_pay=_fmt(it.net_pay),
                remark=it.remark,
            )
            for it in sorted_items
        ],
    )


async def update_payroll_item(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    run_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: UpdatePayrollItemRequest,
    ip_address: str | None = None,
) -> PayrollRunDetailResponse:
    run = (
        await db.execute(select(PayrollRun).where(PayrollRun.id == run_id).with_for_update())
    ).scalar_one_or_none()
    if run is None:
        raise NotFoundAppError("工资表批次不存在或无权访问", error_code="PAYROLL_RUN_NOT_FOUND")
    if run.status != PayrollRunStatus.DRAFT.value:
        raise ConflictAppError("仅草稿状态工资表允许调整明细", error_code="PAYROLL_RUN_LOCKED")
    await assert_not_locked(
        db, book_id=book.id, tx_date=run.pay_date, period=run.period, module="PAYROLL"
    )
    it = (
        await db.execute(
            select(PayrollItem)
            .where(PayrollItem.id == item_id, PayrollItem.payroll_run_id == run.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if it is None:
        raise NotFoundAppError("工资明细行不存在", error_code="PAYROLL_ITEM_NOT_FOUND")

    for field in (
        "base_salary",
        "post_allowance",
        "bonus",
        "overtime_pay",
        "other_allowance",
        "absence_deduction",
        "ded_child_edu",
        "ded_continuing_edu",
        "ded_housing_loan",
        "ded_housing_rent",
        "ded_elderly_care",
        "ded_infant_care",
        "ded_other",
        "remark",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(it, field, val.strip() if isinstance(val, str) else val)

    await db.flush()
    await _recalculate_run(db, book=book, run=run)
    await _cascade_recalc_later_drafts(
        db, book=book, tax_year=run.tax_year, after_period=run.period
    )
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="PAYROLL_ITEM_UPDATED",
        entity_type="PAYROLL_RUN",
        entity_id=run.id,
        after_data={"item_id": str(it.id), "period": run.period},
        ip_address=ip_address,
    )
    return await get_payroll_run_detail(db, run_id=run.id)


async def confirm_payroll_run(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    run_id: uuid.UUID,
    ip_address: str | None = None,
) -> PayrollRunDetailResponse:
    run = (
        await db.execute(select(PayrollRun).where(PayrollRun.id == run_id).with_for_update())
    ).scalar_one_or_none()
    if run is None:
        raise NotFoundAppError("工资表批次不存在", error_code="PAYROLL_RUN_NOT_FOUND")
    if run.status != PayrollRunStatus.DRAFT.value:
        raise ConflictAppError("当前状态不可重复确认", error_code="PAYROLL_RUN_INVALID_STATE")
    await assert_not_locked(
        db, book_id=book.id, tx_date=run.pay_date, period=run.period, module="PAYROLL"
    )
    if run.employee_count == 0:
        raise ValidationAppError("工资表没有发薪员工，无法确认")
    run.status = PayrollRunStatus.CONFIRMED.value
    run.confirmed_by = actor_user_id
    run.confirmed_at = datetime.now(UTC)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="PAYROLL_RUN_CONFIRMED",
        entity_type="PAYROLL_RUN",
        entity_id=run.id,
        after_data={"period": run.period, "total_net_pay": _fmt(run.total_net_pay)},
        ip_address=ip_address,
    )
    return await get_payroll_run_detail(db, run_id=run.id)


async def reopen_payroll_run(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    run_id: uuid.UUID,
    ip_address: str | None = None,
) -> PayrollRunDetailResponse:
    run = (
        await db.execute(select(PayrollRun).where(PayrollRun.id == run_id).with_for_update())
    ).scalar_one_or_none()
    if run is None:
        raise NotFoundAppError("工资表批次不存在", error_code="PAYROLL_RUN_NOT_FOUND")
    if run.accrual_voucher_id is not None or run.payment_voucher_id is not None:
        raise ConflictAppError(
            "已关联记账凭证，请先删除草稿凭证或红冲后再撤回确认",
            error_code="PAYROLL_HAS_VOUCHERS",
        )
    await assert_not_locked(
        db, book_id=book.id, tx_date=run.pay_date, period=run.period, module="PAYROLL"
    )
    run.status = PayrollRunStatus.DRAFT.value
    run.confirmed_by = None
    run.confirmed_at = None
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="PAYROLL_RUN_REOPENED",
        entity_type="PAYROLL_RUN",
        entity_id=run.id,
        after_data={"period": run.period},
        ip_address=ip_address,
    )
    return await get_payroll_run_detail(db, run_id=run.id)


async def get_employee_ytd_ledger(
    db: AsyncSession, *, book: Book, employee_id: uuid.UUID, tax_year: int
) -> EmployeeYtdLedgerResponse:
    emp = (
        await db.execute(
            select(Employee).where(Employee.id == employee_id, Employee.book_id == book.id)
        )
    ).scalar_one_or_none()
    if emp is None:
        raise NotFoundAppError("员工档案不存在", error_code="EMPLOYEE_NOT_FOUND")

    items = (
        await db.execute(
            select(PayrollItem)
            .where(
                PayrollItem.book_id == book.id,
                PayrollItem.employee_id == emp.id,
                PayrollItem.tax_year == tax_year,
            )
            .order_by(PayrollItem.period.asc())
        )
    ).scalars().all()
    return EmployeeYtdLedgerResponse(
        employee_id=emp.id,
        emp_code=emp.emp_code,
        name=emp.name,
        tax_year=tax_year,
        months=[
            EmployeeYtdMonthRow(
                period=it.period,
                gross_pay=_fmt(it.gross_pay),
                special_deduction=_fmt(it.personal_social_security + it.personal_housing_fund),
                special_additional_deduction=_fmt(it.special_additional_deduction),
                ytd_months=it.ytd_months,
                ytd_gross_pay=_fmt(it.ytd_gross_pay),
                ytd_basic_deduction=_fmt(it.ytd_basic_deduction),
                ytd_special_deduction=_fmt(it.ytd_special_deduction),
                ytd_special_additional_deduction=_fmt(it.ytd_special_additional_deduction),
                ytd_taxable_income=_fmt(it.ytd_taxable_income),
                tax_bracket_level=it.tax_bracket_level,
                tax_rate=f"{it.tax_rate:.6f}",
                quick_deduction=_fmt(it.quick_deduction),
                ytd_tax_payable=_fmt(it.ytd_tax_payable),
                ytd_tax_already_withheld=_fmt(it.ytd_tax_already_withheld),
                current_iit=_fmt(it.current_iit),
                net_pay=_fmt(it.net_pay),
            )
            for it in items
        ],
    )


async def generate_payroll_vouchers(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    run_id: uuid.UUID,
    payload: GeneratePayrollVouchersRequest,
    ip_address: str | None = None,
) -> PayrollRunDetailResponse:
    run = (
        await db.execute(
            select(PayrollRun)
            .options(selectinload(PayrollRun.items))
            .where(PayrollRun.id == run_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if run is None:
        raise NotFoundAppError("工资表批次不存在", error_code="PAYROLL_RUN_NOT_FOUND")
    if run.status == PayrollRunStatus.DRAFT.value:
        raise ConflictAppError("请先确认工资表后再生成凭证", error_code="PAYROLL_RUN_NOT_CONFIRMED")

    v_date = payload.voucher_date or run.pay_date
    await assert_not_locked(
        db, book_id=book.id, tx_date=v_date, period=run.period, module="PAYROLL"
    )

    emp_ids = {it.employee_id for it in run.items}
    emps = (
        await db.execute(select(Employee).where(Employee.id.in_(emp_ids)))
    ).scalars().all()
    emp_map = {e.id: e for e in emps}

    want_accrual = payload.mode in {"BOTH", "ACCRUAL"} and run.accrual_voucher_id is None
    want_payment = payload.mode in {"BOTH", "PAYMENT"} and run.payment_voucher_id is None
    if not want_accrual and not want_payment:
        raise ConflictAppError("所需凭证已生成，请勿重复生单", error_code="PAYROLL_VOUCHERS_EXIST")

    # 预加载薪酬常用科目
    acct_sal = await _find_leaf_account(db, book_id=book.id, code="221101")
    acct_ss = await _find_leaf_account(db, book_id=book.id, code="221103")
    acct_hf = await _find_leaf_account(db, book_id=book.id, code="221104")
    acct_other_pay = await _find_leaf_account(db, book_id=book.id, code="2241")
    acct_iit = await _find_leaf_account(db, book_id=book.id, code="222106")
    acct_bank = await _find_leaf_account(db, book_id=book.id, code=payload.bank_account_code)

    async def _build_emp_aux(acct: Account, emp: Employee) -> dict[str, uuid.UUID]:
        allowed = set(acct.aux_types or [])
        res: dict[str, uuid.UUID] = {}
        if AuxType.EMPLOYEE.value in allowed and emp.employee_aux_id is not None:
            res[AuxType.EMPLOYEE.value] = emp.employee_aux_id
        if AuxType.DEPARTMENT.value in allowed and emp.department_aux_id is not None:
            res[AuxType.DEPARTMENT.value] = emp.department_aux_id
        if allowed and not res:
            res = await resolve_aux_for_account(
                db,
                book=book,
                account=acct,
                preferred_aux_type=(
                    AuxType.DEPARTMENT.value if AuxType.DEPARTMENT.value in allowed else None
                ),
                preferred_aux_item_id=emp.department_aux_id,
                counterparty_name=emp.name,
                counterparty_tax_no="",
                party_hint=AuxType.EMPLOYEE.value,
                auto_create_aux=True,
            )
        return res

    if want_accrual:
        exp_buckets: dict[tuple[str, uuid.UUID | None], Decimal] = {}
        lines: list[VoucherLineInput] = []
        summary = f"计提 {run.period} 工资及单位社保公积金"

        for it in run.items:
            emp = emp_map[it.employee_id]
            co_cost = (
                to_money(it.gross_pay)
                + to_money(it.company_social_security)
                + to_money(it.company_housing_fund)
            )
            if co_cost > ZERO_MONEY:
                key = (emp.expense_account_code, emp.department_aux_id)
                exp_buckets[key] = exp_buckets.get(key, ZERO_MONEY) + co_cost

        for (code, dept_id), amt in sorted(exp_buckets.items(), key=lambda x: x[0][0]):
            if amt <= ZERO_MONEY:
                continue
            exp_acct = await _find_leaf_account(db, book_id=book.id, code=code)
            exp_aux = await resolve_aux_for_account(
                db,
                book=book,
                account=exp_acct,
                preferred_aux_type=AuxType.DEPARTMENT.value if dept_id else None,
                preferred_aux_item_id=dept_id,
                counterparty_name="",
                counterparty_tax_no="",
                party_hint=AuxType.DEPARTMENT.value,
                auto_create_aux=True,
            )
            lines.append(
                VoucherLineInput(
                    account_id=exp_acct.id,
                    summary=summary,
                    debit_amount=to_money(amt),
                    credit_amount=ZERO_MONEY,
                    aux_items=exp_aux,
                )
            )

        for it in run.items:
            emp = emp_map[it.employee_id]
            if to_money(it.gross_pay) > ZERO_MONEY:
                lines.append(
                    VoucherLineInput(
                        account_id=acct_sal.id,
                        summary=f"计提 {run.period} {emp.name} 应发工资",
                        debit_amount=ZERO_MONEY,
                        credit_amount=to_money(it.gross_pay),
                        aux_items=await _build_emp_aux(acct_sal, emp),
                    )
                )
            if to_money(it.company_social_security) > ZERO_MONEY:
                lines.append(
                    VoucherLineInput(
                        account_id=acct_ss.id,
                        summary=f"计提 {run.period} {emp.name} 单位社保",
                        debit_amount=ZERO_MONEY,
                        credit_amount=to_money(it.company_social_security),
                        aux_items=await _build_emp_aux(acct_ss, emp),
                    )
                )
            if to_money(it.company_housing_fund) > ZERO_MONEY:
                lines.append(
                    VoucherLineInput(
                        account_id=acct_hf.id,
                        summary=f"计提 {run.period} {emp.name} 单位公积金",
                        debit_amount=ZERO_MONEY,
                        credit_amount=to_money(it.company_housing_fund),
                        aux_items=await _build_emp_aux(acct_hf, emp),
                    )
                )

        if lines:
            v_acc = await create_voucher_draft(
                db,
                book=book,
                actor_user_id=actor_user_id,
                payload=CreateVoucherRequest(voucher_date=v_date, summary=summary, lines=lines),
                source_type=VoucherSourceType.PAYROLL.value,
                source_id=run.id,
                ip_address=ip_address,
            )
            run.accrual_voucher_id = v_acc.id
            if payload.auto_post:
                await approve_voucher(
                    db, book=book, actor_user_id=actor_user_id, voucher_id=v_acc.id,
                    ip_address=ip_address,
                )
                await post_voucher(
                    db, book=book, actor_user_id=actor_user_id, voucher_id=v_acc.id,
                    ip_address=ip_address,
                )

    if want_payment:
        lines_p: list[VoucherLineInput] = []
        summary_p = f"发放 {run.period} 员工工资及代扣五险一金个税"
        positive_bank_total = ZERO_MONEY
        acct_other_rec: Account | None = None
        for it in run.items:
            emp = emp_map[it.employee_id]
            gross = to_money(it.gross_pay)
            net = to_money(it.net_pay)
            if gross > ZERO_MONEY:
                lines_p.append(
                    VoucherLineInput(
                        account_id=acct_sal.id,
                        summary=f"发放 {run.period} {emp.name} 工资",
                        debit_amount=gross,
                        credit_amount=ZERO_MONEY,
                        aux_items=await _build_emp_aux(acct_sal, emp),
                    )
                )
            if net < ZERO_MONEY:
                if acct_other_rec is None:
                    acct_other_rec = await _find_leaf_account(db, book_id=book.id, code="1221")
                lines_p.append(
                    VoucherLineInput(
                        account_id=acct_other_rec.id,
                        summary=f"代垫 {run.period} {emp.name} 个人社保公积金",
                        debit_amount=to_money(abs(net)),
                        credit_amount=ZERO_MONEY,
                        aux_items=await _build_emp_aux(acct_other_rec, emp),
                    )
                )
            elif net > ZERO_MONEY:
                positive_bank_total += net
            emp_ded = to_money(it.personal_social_security) + to_money(it.personal_housing_fund)
            if emp_ded > ZERO_MONEY:
                lines_p.append(
                    VoucherLineInput(
                        account_id=acct_other_pay.id,
                        summary=f"代扣 {run.period} {emp.name} 个人社保公积金",
                        debit_amount=ZERO_MONEY,
                        credit_amount=emp_ded,
                        aux_items=await _build_emp_aux(acct_other_pay, emp),
                    )
                )
        if to_money(run.total_iit) > ZERO_MONEY:
            lines_p.append(
                VoucherLineInput(
                    account_id=acct_iit.id,
                    summary=f"代扣 {run.period} 个人所得税",
                    debit_amount=ZERO_MONEY,
                    credit_amount=to_money(run.total_iit),
                )
            )
        if positive_bank_total > ZERO_MONEY:
            lines_p.append(
                VoucherLineInput(
                    account_id=acct_bank.id,
                    summary=summary_p,
                    debit_amount=ZERO_MONEY,
                    credit_amount=positive_bank_total,
                )
            )

        if lines_p:
            v_pay = await create_voucher_draft(
                db,
                book=book,
                actor_user_id=actor_user_id,
                payload=CreateVoucherRequest(voucher_date=v_date, summary=summary_p, lines=lines_p),
                source_type=VoucherSourceType.PAYROLL.value,
                source_id=run.id,
                ip_address=ip_address,
            )
            run.payment_voucher_id = v_pay.id
            run.status = PayrollRunStatus.PAID.value
            if payload.auto_post:
                await approve_voucher(
                    db, book=book, actor_user_id=actor_user_id, voucher_id=v_pay.id,
                    ip_address=ip_address,
                )
                await post_voucher(
                    db, book=book, actor_user_id=actor_user_id, voucher_id=v_pay.id,
                    ip_address=ip_address,
                )

    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="PAYROLL_VOUCHERS_GENERATED",
        entity_type="PAYROLL_RUN",
        entity_id=run.id,
        after_data={
            "mode": payload.mode,
            "accrual_voucher_id": str(run.accrual_voucher_id) if run.accrual_voucher_id else None,
            "payment_voucher_id": str(run.payment_voucher_id) if run.payment_voucher_id else None,
        },
        ip_address=ip_address,
    )
    return await get_payroll_run_detail(db, run_id=run.id)


async def export_payroll_iit_excel(
    db: AsyncSession, *, book: Book, run_id: uuid.UUID
) -> tuple[str, bytes]:
    run = (
        await db.execute(
            select(PayrollRun)
            .options(selectinload(PayrollRun.items))
            .where(PayrollRun.id == run_id)
        )
    ).scalar_one_or_none()
    if run is None:
        raise NotFoundAppError("工资表批次不存在", error_code="PAYROLL_RUN_NOT_FOUND")

    emp_ids = {it.employee_id for it in run.items}
    emps = (
        await db.execute(select(Employee).where(Employee.id.in_(emp_ids)))
    ).scalars().all()
    emp_map = {e.id: e for e in emps}

    ytd_items = (
        await db.execute(
            select(PayrollItem).where(
                PayrollItem.book_id == book.id,
                PayrollItem.tax_year == run.tax_year,
                PayrollItem.period <= run.period,
                PayrollItem.employee_id.in_(emp_ids) if emp_ids else False,
            )
        )
    ).scalars().all()
    ytd_ded_by_emp: dict[str, dict[str, Decimal]] = {}
    for yi in ytd_items:
        b = ytd_ded_by_emp.setdefault(
            str(yi.employee_id),
            {
                "ded_child_edu": ZERO_MONEY,
                "ded_continuing_edu": ZERO_MONEY,
                "ded_housing_loan": ZERO_MONEY,
                "ded_housing_rent": ZERO_MONEY,
                "ded_elderly_care": ZERO_MONEY,
                "ded_infant_care": ZERO_MONEY,
                "ded_other": ZERO_MONEY,
            },
        )
        b["ded_child_edu"] += to_money(yi.ded_child_edu)
        b["ded_continuing_edu"] += to_money(yi.ded_continuing_edu)
        b["ded_housing_loan"] += to_money(yi.ded_housing_loan)
        b["ded_housing_rent"] += to_money(yi.ded_housing_rent)
        b["ded_elderly_care"] += to_money(yi.ded_elderly_care)
        b["ded_infant_care"] += to_money(yi.ded_infant_care)
        b["ded_other"] += to_money(yi.ded_other)

    pairs = sorted(
        [(it, emp_map[it.employee_id]) for it in run.items if it.employee_id in emp_map],
        key=lambda p: p[1].emp_code,
    )
    content = build_iit_bureau_excel(
        book=book, run=run, rows=pairs, ytd_ded_by_emp=ytd_ded_by_emp
    )
    return f"自然人电子税务局_正常工资薪金所得_{run.period}.xlsx", content
