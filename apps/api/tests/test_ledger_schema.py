"""PostgreSQL 数据库级复式记账不变量与多账套隔离集成测试。"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from finbox.models import (
    Account,
    Book,
    FiscalPeriod,
    PeriodAccountBalance,
    Tenant,
    Voucher,
    VoucherLine,
)


async def _seed_tenant_book_accounts(
    session: AsyncSession,
) -> tuple[Tenant, Book, Book, Account, Account]:
    tenant = Tenant(name="星辰科技集团", code="xingchen-test", plan="PRO", max_books=10)
    session.add(tenant)
    await session.flush()

    book_a = Book(
        tenant_id=tenant.id,
        name="星辰科技（上海）有限公司",
        credit_code="91310000MA1TEST01X",
        accounting_standard="SMALL_ENTERPRISE",
        taxpayer_type="SMALL_SCALE",
        vat_filing_frequency="QUARTERLY",
        start_period="2026-01",
        current_period="2026-12",
    )
    book_b = Book(
        tenant_id=tenant.id,
        name="星辰商贸（北京）有限公司",
        credit_code="91110000MA1TEST02Y",
        accounting_standard="ENTERPRISE",
        taxpayer_type="GENERAL",
        vat_filing_frequency="MONTHLY",
        start_period="2026-01",
        current_period="2026-12",
    )
    session.add_all([book_a, book_b])
    await session.flush()

    period_a = FiscalPeriod(
        tenant_id=tenant.id,
        book_id=book_a.id,
        period="2026-12",
        year=2026,
        month=12,
        status="OPEN",
    )
    cash_a = Account(
        tenant_id=tenant.id,
        book_id=book_a.id,
        code="1002",
        name="银行存款",
        level=1,
        category="ASSET",
        normal_balance="DEBIT",
        is_leaf=True,
        cash_flow_flag="CASH",
    )
    revenue_a = Account(
        tenant_id=tenant.id,
        book_id=book_a.id,
        code="5001",
        name="主营业务收入",
        level=1,
        category="PROFIT_LOSS",
        normal_balance="CREDIT",
        is_leaf=True,
    )
    session.add_all([period_a, cash_a, revenue_a])
    await session.flush()
    return tenant, book_a, book_b, cash_a, revenue_a


async def test_balanced_voucher_persists_exact_decimal_cents(db_session: AsyncSession) -> None:
    tenant, book_a, _book_b, cash_a, revenue_a = await _seed_tenant_book_accounts(db_session)

    voucher = Voucher(
        tenant_id=tenant.id,
        book_id=book_a.id,
        period="2026-12",
        voucher_word="记",
        voucher_no=1,
        voucher_date=date(2026, 12, 21),
        summary="收到技术服务款",
        total_debit=Decimal("10000.35"),
        total_credit=Decimal("10000.35"),
    )
    voucher.lines.extend(
        [
            VoucherLine(
                tenant_id=tenant.id,
                book_id=book_a.id,
                line_no=1,
                account_id=cash_a.id,
                summary="收到客户付款",
                debit_amount=Decimal("10000.35"),
                credit_amount=Decimal("0.00"),
            ),
            VoucherLine(
                tenant_id=tenant.id,
                book_id=book_a.id,
                line_no=2,
                account_id=revenue_a.id,
                summary="确认技术服务收入",
                debit_amount=Decimal("0.00"),
                credit_amount=Decimal("10000.35"),
            ),
        ]
    )
    db_session.add(voucher)
    await db_session.flush()
    reloaded = (
        await db_session.execute(
            select(Voucher)
            .options(selectinload(Voucher.lines))
            .where(Voucher.id == voucher.id)
        )
    ).scalar_one()

    assert reloaded.total_debit == Decimal("10000.35")
    assert reloaded.total_credit == Decimal("10000.35")
    assert len(reloaded.lines) == 2
    assert sum((line.debit_amount for line in reloaded.lines), Decimal("0.00")) == Decimal(
        "10000.35"
    )
    assert sum((line.credit_amount for line in reloaded.lines), Decimal("0.00")) == Decimal(
        "10000.35"
    )


async def test_unbalanced_voucher_rejected_by_postgres(db_session: AsyncSession) -> None:
    tenant, book_a, _book_b, _cash_a, _revenue_a = await _seed_tenant_book_accounts(db_session)

    bad_voucher = Voucher(
        tenant_id=tenant.id,
        book_id=book_a.id,
        period="2026-12",
        voucher_word="记",
        voucher_no=2,
        voucher_date=date(2026, 12, 21),
        summary="借贷不平异常测试",
        total_debit=Decimal("100.00"),
        total_credit=Decimal("99.99"),
    )
    db_session.add(bad_voucher)
    with pytest.raises(IntegrityError, match="ck_vouchers_balanced"):
        await db_session.flush()


async def test_voucher_line_constraints_enforced(db_session: AsyncSession) -> None:
    tenant, book_a, _book_b, cash_a, _revenue_a = await _seed_tenant_book_accounts(db_session)
    voucher = Voucher(
        tenant_id=tenant.id,
        book_id=book_a.id,
        period="2026-12",
        voucher_word="记",
        voucher_no=3,
        voucher_date=date(2026, 12, 21),
        summary="分录约束测试",
        total_debit=Decimal("10.00"),
        total_credit=Decimal("10.00"),
    )
    db_session.add(voucher)
    await db_session.flush()

    # 同时借贷大于 0 必须被拒绝
    both_sides = VoucherLine(
        tenant_id=tenant.id,
        book_id=book_a.id,
        voucher_id=voucher.id,
        line_no=1,
        account_id=cash_a.id,
        summary="双边发生额非法",
        debit_amount=Decimal("10.00"),
        credit_amount=Decimal("10.00"),
    )
    async with db_session.begin_nested():
        db_session.add(both_sides)
        with pytest.raises(IntegrityError, match="ck_voucher_lines_single_side"):
            await db_session.flush()

    # 借贷全为 0 必须被拒绝
    zero_line = VoucherLine(
        tenant_id=tenant.id,
        book_id=book_a.id,
        voucher_id=voucher.id,
        line_no=2,
        account_id=cash_a.id,
        summary="零金额非法",
        debit_amount=Decimal("0.00"),
        credit_amount=Decimal("0.00"),
    )
    async with db_session.begin_nested():
        db_session.add(zero_line)
        with pytest.raises(IntegrityError, match="ck_voucher_lines_non_zero_amount"):
            await db_session.flush()

    # 负数金额必须被拒绝
    negative_line = VoucherLine(
        tenant_id=tenant.id,
        book_id=book_a.id,
        voucher_id=voucher.id,
        line_no=3,
        account_id=cash_a.id,
        summary="负数金额非法",
        debit_amount=Decimal("-5.00"),
        credit_amount=Decimal("0.00"),
    )
    async with db_session.begin_nested():
        db_session.add(negative_line)
        with pytest.raises(IntegrityError, match="ck_voucher_lines_non_negative_amounts"):
            await db_session.flush()


async def test_account_code_unique_per_book_but_isolated_across_books(
    db_session: AsyncSession,
) -> None:
    tenant, book_a, book_b, _cash_a, _revenue_a = await _seed_tenant_book_accounts(db_session)

    # 不同账套可使用相同科目编码 1002
    cash_b = Account(
        tenant_id=tenant.id,
        book_id=book_b.id,
        code="1002",
        name="银行存款",
        level=1,
        category="ASSET",
        normal_balance="DEBIT",
        is_leaf=True,
        cash_flow_flag="CASH",
    )
    db_session.add(cash_b)
    await db_session.flush()

    # 同账套重复科目编码 1002 必须报错
    dup_cash_a = Account(
        tenant_id=tenant.id,
        book_id=book_a.id,
        code="1002",
        name="重复银行存款",
        level=1,
        category="ASSET",
        normal_balance="DEBIT",
        is_leaf=True,
    )
    async with db_session.begin_nested():
        db_session.add(dup_cash_a)
        with pytest.raises(IntegrityError, match="uq_accounts_book_code"):
            await db_session.flush()


async def test_period_account_balance_aux_hash_uniqueness(db_session: AsyncSession) -> None:
    tenant, book_a, _book_b, cash_a, _revenue_a = await _seed_tenant_book_accounts(db_session)

    # 科目汇总余额 aux_hash = ""
    total_bal = PeriodAccountBalance(
        tenant_id=tenant.id,
        book_id=book_a.id,
        period="2026-12",
        account_id=cash_a.id,
        aux_hash="",
        period_debit=Decimal("500.00"),
    )
    # 辅助维度余额 aux_hash = sha256 摘要
    aux_bal = PeriodAccountBalance(
        tenant_id=tenant.id,
        book_id=book_a.id,
        period="2026-12",
        account_id=cash_a.id,
        aux_hash="a" * 64,
        aux_snapshot={"DEPARTMENT": "SALES"},
        period_debit=Decimal("500.00"),
    )
    db_session.add_all([total_bal, aux_bal])
    await db_session.flush()

    # 重复的科目汇总余额必须被拒绝
    dup_total = PeriodAccountBalance(
        tenant_id=tenant.id,
        book_id=book_a.id,
        period="2026-12",
        account_id=cash_a.id,
        aux_hash="",
    )
    async with db_session.begin_nested():
        db_session.add(dup_total)
        with pytest.raises(IntegrityError, match="uq_period_balances_book_period_account_aux"):
            await db_session.flush()
