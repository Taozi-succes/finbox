"""独立模块与税期锁账服务（TransactionsLocking）。"""

import calendar
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.audit import record_audit
from finbox.core.responses import ConflictAppError, NotFoundAppError
from finbox.models.book import Book
from finbox.models.ledger import LockModule, TransactionLock
from finbox.modules.ledger.schemas import CreateTransactionLockRequest

_SOURCE_MODULE_MAP: dict[str, str] = {
    "INVOICE": LockModule.INVOICE.value,
    "BANKING": LockModule.BANKING.value,
    "PAYROLL": LockModule.PAYROLL.value,
    "ASSET": LockModule.ASSET.value,
    "TAX": LockModule.TAX.value,
}


def period_date_bounds(period: str) -> tuple[date, date]:
    """返回 YYYY-MM 期间的起止自然日。"""
    year, month = (int(part) for part in period.split("-"))
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def next_period_str(period: str) -> str:
    year, month = (int(part) for part in period.split("-"))
    if month == 12:
        return f"{year + 1:04d}-01"
    return f"{year:04d}-{month + 1:02d}"


async def list_locks(
    db: AsyncSession,
    *,
    active_only: bool = False,
) -> list[TransactionLock]:
    stmt = select(TransactionLock)
    if active_only:
        stmt = stmt.where(TransactionLock.is_active.is_(True))
    stmt = stmt.order_by(TransactionLock.is_active.desc(), TransactionLock.lock_date.desc())
    return list((await db.execute(stmt)).scalars().all())


async def find_blocking_lock(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    tx_date: date | None = None,
    period: str | None = None,
    module: str = LockModule.LEDGER.value,
    source_type: str | None = None,
) -> TransactionLock | None:
    """检查目标日期/期间是否命中任何生效中的模块或税期锁账规则。"""
    modules_to_check = {LockModule.ALL.value, module}
    if module == LockModule.LEDGER.value:
        modules_to_check.add(LockModule.TAX.value)
    if source_type and source_type in _SOURCE_MODULE_MAP:
        modules_to_check.add(_SOURCE_MODULE_MAP[source_type])

    if tx_date is not None:
        cutoff = tx_date
    elif period is not None:
        cutoff = period_date_bounds(period)[0]
    else:
        return None

    stmt = (
        select(TransactionLock)
        .where(
            TransactionLock.book_id == book_id,
            TransactionLock.is_active.is_(True),
            TransactionLock.module.in_(sorted(modules_to_check)),
            TransactionLock.lock_date >= cutoff,
        )
        .order_by(TransactionLock.lock_date.desc())
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def assert_not_locked(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    tx_date: date | None = None,
    period: str | None = None,
    module: str = LockModule.LEDGER.value,
    source_type: str | None = None,
) -> None:
    """若目标日期/期间被锁账保护，则抛出 409 TRANSACTION_LOCKED。"""
    lock = await find_blocking_lock(
        db,
        book_id=book_id,
        tx_date=tx_date,
        period=period,
        module=module,
        source_type=source_type,
    )
    if lock is not None:
        raise ConflictAppError(
            f"期间/日期已被 [{lock.module}] 锁账保护（截至 {lock.lock_date.isoformat()}，"
            f"原因：{lock.reason or '已锁账'}），无法执行此操作",
            error_code="TRANSACTION_LOCKED",
            details={
                "lock_id": str(lock.id),
                "module": lock.module,
                "lock_date": lock.lock_date.isoformat(),
                "lock_period": lock.lock_period,
                "reason": lock.reason,
            },
        )


async def create_lock(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateTransactionLockRequest,
    ip_address: str | None = None,
) -> TransactionLock:
    if payload.lock_date is not None:
        lock_date = payload.lock_date
        lock_period = lock_date.strftime("%Y-%m")
    else:
        assert payload.lock_period is not None
        lock_period = payload.lock_period
        lock_date = period_date_bounds(lock_period)[1]

    lock = TransactionLock(
        tenant_id=book.tenant_id,
        book_id=book.id,
        module=payload.module,
        lock_date=lock_date,
        lock_period=lock_period,
        reason=payload.reason.strip(),
        is_active=True,
        locked_by=actor_user_id,
        locked_at=datetime.now(UTC),
    )
    db.add(lock)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TRANSACTION_LOCK_CREATED",
        entity_type="TRANSACTION_LOCK",
        entity_id=lock.id,
        after_data={
            "module": lock.module,
            "lock_date": lock.lock_date.isoformat(),
            "lock_period": lock.lock_period,
            "reason": lock.reason,
        },
        ip_address=ip_address,
    )
    return lock


async def unlock_lock(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    lock_id: uuid.UUID,
    unlock_reason: str,
    ip_address: str | None = None,
) -> TransactionLock:
    lock = (
        await db.execute(
            select(TransactionLock).where(TransactionLock.id == lock_id).with_for_update()
        )
    ).scalar_one_or_none()
    if lock is None:
        raise NotFoundAppError("锁账记录不存在", error_code="LOCK_NOT_FOUND")
    if not lock.is_active:
        raise ConflictAppError("该锁账记录已解除", error_code="LOCK_ALREADY_UNLOCKED")

    before = {
        "module": lock.module,
        "lock_date": lock.lock_date.isoformat(),
        "is_active": True,
    }
    lock.is_active = False
    lock.unlocked_by = actor_user_id
    lock.unlocked_at = datetime.now(UTC)
    lock.unlock_reason = unlock_reason.strip()
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TRANSACTION_LOCK_UNLOCKED",
        entity_type="TRANSACTION_LOCK",
        entity_id=lock.id,
        before_data=before,
        after_data={
            "module": lock.module,
            "lock_date": lock.lock_date.isoformat(),
            "is_active": False,
            "unlock_reason": lock.unlock_reason,
        },
        ip_address=ip_address,
    )
    return lock
