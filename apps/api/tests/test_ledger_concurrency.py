"""真实多连接并发过账与结账竞争测试（验证零丢失更新、零双过账、零死锁）。"""

import asyncio
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from finbox.core.responses import ConflictAppError
from finbox.core.scope import bypass_scope, tenant_book_scope
from finbox.core.security import hash_password
from finbox.models import (
    Account,
    AuditLog,
    Book,
    FiscalPeriod,
    PeriodAccountBalance,
    Tenant,
    TenantMember,
    User,
    Voucher,
    VoucherLine,
)
from finbox.modules.ledger.closing_service import close_period
from finbox.modules.ledger.voucher_service import post_voucher


async def _cleanup_tenant(
    session_factory: async_sessionmaker[AsyncSession], tid: uuid.UUID, uid: uuid.UUID
) -> None:
    async with session_factory() as s:
        with bypass_scope():
            await s.execute(delete(AuditLog).where(AuditLog.tenant_id == tid))
            await s.execute(
                delete(PeriodAccountBalance).where(PeriodAccountBalance.tenant_id == tid)
            )
            await s.execute(delete(VoucherLine).where(VoucherLine.tenant_id == tid))
            await s.execute(delete(Voucher).where(Voucher.tenant_id == tid))
            await s.execute(delete(FiscalPeriod).where(FiscalPeriod.tenant_id == tid))
            await s.execute(delete(Account).where(Account.tenant_id == tid))
            await s.execute(delete(Book).where(Book.tenant_id == tid))
            await s.execute(delete(TenantMember).where(TenantMember.tenant_id == tid))
            await s.execute(delete(Tenant).where(Tenant.id == tid))
            await s.execute(delete(User).where(User.id == uid))
            await s.commit()


async def test_concurrent_double_post_and_overlapping_posts(test_database_url: str) -> None:
    engine = create_async_engine(test_database_url, pool_size=15, max_overflow=10)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    tag = uuid.uuid4().hex[:8]
    tid = uuid.uuid4()
    uid = uuid.uuid4()
    bid = uuid.uuid4()

    try:
        # 准备隔离测试数据并真实提交
        async with session_factory() as s:
            tenant = Tenant(
                id=tid, name=f"并发测试-{tag}", code=f"conc-{tag}", plan="PRO", max_books=5
            )
            user = User(
                id=uid,
                email=f"conc-{tag}@finbox-test.cn",
                full_name="并发测试员",
                password_hash=hash_password("StrongPass123!"),
                is_active=True,
            )
            s.add_all([tenant, user])
            await s.flush()

            member = TenantMember(tenant_id=tid, user_id=uid, role="OWNER", is_active=True)
            book = Book(
                id=bid,
                tenant_id=tid,
                name="并发测试企业",
                credit_code=f"91310000CC{tag.upper()}",
                accounting_standard="SMALL_ENTERPRISE",
                taxpayer_type="SMALL_SCALE",
                vat_filing_frequency="QUARTERLY",
                start_period="2026-12",
                current_period="2026-12",
                opening_balanced=True,
            )
            s.add_all([member, book])
            await s.flush()

            fp = FiscalPeriod(
                tenant_id=tid, book_id=bid, period="2026-12", year=2026, month=12, status="OPEN"
            )
            cash = Account(
                tenant_id=tid,
                book_id=bid,
                code="1002",
                name="银行存款",
                level=1,
                category="ASSET",
                normal_balance="DEBIT",
                is_leaf=True,
            )
            rev = Account(
                tenant_id=tid,
                book_id=bid,
                code="5001",
                name="主营业务收入",
                level=1,
                category="PROFIT_LOSS",
                normal_balance="CREDIT",
                is_leaf=True,
            )
            profit = Account(
                tenant_id=tid,
                book_id=bid,
                code="3103",
                name="本年利润",
                level=1,
                category="EQUITY",
                normal_balance="CREDIT",
                is_leaf=True,
            )
            retained = Account(
                tenant_id=tid,
                book_id=bid,
                code="310415",
                name="未分配利润",
                level=1,
                category="EQUITY",
                normal_balance="CREDIT",
                is_leaf=True,
            )
            s.add_all([fp, cash, rev, profit, retained])
            await s.flush()

            # 1 张待并发双过账凭证 + 10 张待并发重叠过账凭证 + 1 张与结账并发竞争凭证
            all_vids: list[uuid.UUID] = []
            for idx in range(1, 13):
                v = Voucher(
                    tenant_id=tid,
                    book_id=bid,
                    period="2026-12",
                    voucher_word="记",
                    voucher_no=idx,
                    voucher_date=date(2026, 12, 10),
                    summary=f"并发收入-{idx}",
                    status="APPROVED",
                    total_debit=Decimal("1000.00"),
                    total_credit=Decimal("1000.00"),
                    created_by=uid,
                    approved_by=uid,
                )
                v.lines.extend(
                    [
                        VoucherLine(
                            tenant_id=tid,
                            book_id=bid,
                            line_no=1,
                            account_id=cash.id,
                            summary="收款",
                            debit_amount=Decimal("1000.00"),
                            credit_amount=Decimal("0.00"),
                        ),
                        VoucherLine(
                            tenant_id=tid,
                            book_id=bid,
                            line_no=2,
                            account_id=rev.id,
                            summary="收入",
                            debit_amount=Decimal("0.00"),
                            credit_amount=Decimal("1000.00"),
                        ),
                    ]
                )
                s.add(v)
                await s.flush()
                all_vids.append(v.id)
            cash_id = cash.id
            rev_id = rev.id
            await s.commit()

        async def _post_one(vid: uuid.UUID) -> bool:
            async with session_factory() as s:
                with tenant_book_scope(tenant_id=tid, book_id=bid):
                    bk = (await s.execute(select(Book).where(Book.id == bid))).scalar_one()
                    try:
                        await post_voucher(s, book=bk, actor_user_id=uid, voucher_id=vid)
                        await s.commit()
                        return True
                    except ConflictAppError:
                        await s.rollback()
                        return False

        # 场景 1：5 并发双过账同一凭证 -> 仅 1 次成功
        double_results = await asyncio.gather(*[_post_one(all_vids[0]) for _ in range(5)])
        assert double_results.count(True) == 1
        assert double_results.count(False) == 4

        # 场景 2：10 张不同凭证并发过账触碰同一科目 1002 & 5001 -> 全部成功且无丢失更新
        overlap_results = await asyncio.gather(*[_post_one(vid) for vid in all_vids[1:11]])
        assert overlap_results.count(True) == 10

        async with session_factory() as s:
            with tenant_book_scope(tenant_id=tid, book_id=bid):
                cash_bal = (
                    await s.execute(
                        select(PeriodAccountBalance).where(
                            PeriodAccountBalance.account_id == cash_id,
                            PeriodAccountBalance.aux_hash == "",
                        )
                    )
                ).scalar_one()
                rev_bal = (
                    await s.execute(
                        select(PeriodAccountBalance).where(
                            PeriodAccountBalance.account_id == rev_id,
                            PeriodAccountBalance.aux_hash == "",
                        )
                    )
                ).scalar_one()
                assert cash_bal.ending_debit == Decimal("11000.00")
                assert rev_bal.ending_credit == Decimal("11000.00")

        # 场景 3：第 12 张凭证过账 与 期末结账 并发执行 -> 无死锁、最终借贷严格相等
        async def _try_close() -> bool:
            async with session_factory() as s:
                with tenant_book_scope(tenant_id=tid, book_id=bid):
                    bk = (await s.execute(select(Book).where(Book.id == bid))).scalar_one()
                    try:
                        await close_period(s, book=bk, actor_user_id=uid, period="2026-12")
                        await s.commit()
                        return True
                    except ConflictAppError:
                        await s.rollback()
                        return False

        race_post, race_close = await asyncio.gather(_post_one(all_vids[11]), _try_close())
        assert race_post or race_close

        async with session_factory() as s:
            with tenant_book_scope(tenant_id=tid, book_id=bid):
                end_dr, end_cr = (
                    await s.execute(
                        select(
                            func.coalesce(
                                func.sum(PeriodAccountBalance.ending_debit), Decimal("0.00")
                            ),
                            func.coalesce(
                                func.sum(PeriodAccountBalance.ending_credit), Decimal("0.00")
                            ),
                        ).where(
                            PeriodAccountBalance.period == "2026-12",
                            PeriodAccountBalance.aux_hash == "",
                        )
                    )
                ).one()
                assert end_dr == end_cr
    finally:
        await _cleanup_tenant(session_factory, tid, uid)
        await engine.dispose()
