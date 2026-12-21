"""期间科目与辅助核算增量余额引擎（行锁防并发丢失更新、死锁免疫排序）。"""

import hashlib
import json
import uuid
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.money import ZERO_MONEY, to_money
from finbox.models.book import Book
from finbox.models.ledger import Account, PeriodAccountBalance, Voucher, VoucherLine
from finbox.modules.ledger.schemas import PeriodBalanceRowResponse, PeriodBalancesResponse


def _fmt(amount: Decimal) -> str:
    return f"{to_money(amount):.2f}"


def compute_aux_hash(aux_items: dict[str, str]) -> str:
    """将规范化辅助核算映射转换为 SHA-256 哈希；空字典返回空字符串代表科目汇总余额。"""
    if not aux_items:
        return ""
    canonical = json.dumps(aux_items, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def recompute_ending(bal: PeriodAccountBalance) -> None:
    """根据期初与本期借贷发生额重算单边期末余额。"""
    net = (to_money(bal.opening_debit) - to_money(bal.opening_credit)) + (
        to_money(bal.period_debit) - to_money(bal.period_credit)
    )
    if net > ZERO_MONEY:
        bal.ending_debit = net
        bal.ending_credit = ZERO_MONEY
    elif net < ZERO_MONEY:
        bal.ending_debit = ZERO_MONEY
        bal.ending_credit = -net
    else:
        bal.ending_debit = ZERO_MONEY
        bal.ending_credit = ZERO_MONEY


async def apply_voucher_to_balances(
    db: AsyncSession,
    *,
    voucher: Voucher,
    lines: Iterable[VoucherLine],
    aux_snapshots_by_hash: dict[str, dict[str, Any]] | None = None,
    sign: int = 1,
) -> None:
    """将凭证分录增量写入/扣减 period_account_balances（sign=+1 过账，sign=-1 撤回结转）。"""
    if sign not in (1, -1):
        raise ValueError("sign 只能为 1 或 -1")

    deltas: dict[tuple[uuid.UUID, str], list[Decimal]] = {}
    snapshots = aux_snapshots_by_hash or {}

    for line in lines:
        dr = to_money(line.debit_amount)
        cr = to_money(line.credit_amount)
        total_key = (line.account_id, "")
        bucket = deltas.setdefault(total_key, [ZERO_MONEY, ZERO_MONEY])
        bucket[0] += dr
        bucket[1] += cr

        if line.aux_items:
            normalized_aux = {str(k): str(v) for k, v in line.aux_items.items()}
            aux_hash = compute_aux_hash(normalized_aux)
            aux_key = (line.account_id, aux_hash)
            aux_bucket = deltas.setdefault(aux_key, [ZERO_MONEY, ZERO_MONEY])
            aux_bucket[0] += dr
            aux_bucket[1] += cr

    # 按 (account_id, aux_hash) 字典序固定加锁顺序，彻底消除并发死锁
    for account_id, aux_hash in sorted(deltas.keys(), key=lambda pair: (str(pair[0]), pair[1])):
        dr_delta, cr_delta = deltas[(account_id, aux_hash)]
        snap = snapshots.get(aux_hash, {}) if aux_hash else {}

        # 原生 INSERT ... ON CONFLICT DO NOTHING 保证行存在（显式携带 tenant_id / book_id）
        insert_stmt = (
            pg_insert(PeriodAccountBalance)
            .values(
                tenant_id=voucher.tenant_id,
                book_id=voucher.book_id,
                period=voucher.period,
                account_id=account_id,
                aux_hash=aux_hash,
                aux_snapshot=snap,
                opening_debit=ZERO_MONEY,
                opening_credit=ZERO_MONEY,
                period_debit=ZERO_MONEY,
                period_credit=ZERO_MONEY,
                ending_debit=ZERO_MONEY,
                ending_credit=ZERO_MONEY,
                ytd_debit=ZERO_MONEY,
                ytd_credit=ZERO_MONEY,
            )
            .on_conflict_do_nothing(constraint="uq_period_balances_book_period_account_aux")
        )
        await db.execute(insert_stmt)

        bal = (
            await db.execute(
                select(PeriodAccountBalance)
                .where(
                    PeriodAccountBalance.tenant_id == voucher.tenant_id,
                    PeriodAccountBalance.book_id == voucher.book_id,
                    PeriodAccountBalance.period == voucher.period,
                    PeriodAccountBalance.account_id == account_id,
                    PeriodAccountBalance.aux_hash == aux_hash,
                )
                .with_for_update()
            )
        ).scalar_one()

        signed_dr = to_money(dr_delta * sign)
        signed_cr = to_money(cr_delta * sign)
        bal.period_debit = to_money(bal.period_debit) + signed_dr
        bal.period_credit = to_money(bal.period_credit) + signed_cr
        bal.ytd_debit = to_money(bal.ytd_debit) + signed_dr
        bal.ytd_credit = to_money(bal.ytd_credit) + signed_cr
        if aux_hash and snap and not bal.aux_snapshot:
            bal.aux_snapshot = snap
        recompute_ending(bal)

    await db.flush()


async def get_period_balances(
    db: AsyncSession,
    *,
    book: Book,
    period: str,
    include_aux: bool = False,
) -> PeriodBalancesResponse:
    stmt = (
        select(PeriodAccountBalance, Account)
        .join(Account, PeriodAccountBalance.account_id == Account.id)
        .where(
            PeriodAccountBalance.book_id == book.id,
            PeriodAccountBalance.period == period,
        )
        .order_by(Account.code.asc(), PeriodAccountBalance.aux_hash.asc())
    )
    if not include_aux:
        stmt = stmt.where(PeriodAccountBalance.aux_hash == "")

    joined_rows = (await db.execute(stmt)).all()

    total_open_dr = ZERO_MONEY
    total_open_cr = ZERO_MONEY
    total_per_dr = ZERO_MONEY
    total_per_cr = ZERO_MONEY
    total_end_dr = ZERO_MONEY
    total_end_cr = ZERO_MONEY

    items: list[PeriodBalanceRowResponse] = []
    for bal, acct in joined_rows:
        if bal.aux_hash == "":
            total_open_dr += to_money(bal.opening_debit)
            total_open_cr += to_money(bal.opening_credit)
            total_per_dr += to_money(bal.period_debit)
            total_per_cr += to_money(bal.period_credit)
            total_end_dr += to_money(bal.ending_debit)
            total_end_cr += to_money(bal.ending_credit)
        items.append(
            PeriodBalanceRowResponse(
                account_id=acct.id,
                code=acct.code,
                name=acct.name,
                category=acct.category,
                normal_balance=acct.normal_balance,
                aux_hash=bal.aux_hash,
                aux_snapshot=dict(bal.aux_snapshot or {}),
                opening_debit=_fmt(bal.opening_debit),
                opening_credit=_fmt(bal.opening_credit),
                period_debit=_fmt(bal.period_debit),
                period_credit=_fmt(bal.period_credit),
                ending_debit=_fmt(bal.ending_debit),
                ending_credit=_fmt(bal.ending_credit),
                ytd_debit=_fmt(bal.ytd_debit),
                ytd_credit=_fmt(bal.ytd_credit),
            )
        )

    return PeriodBalancesResponse(
        period=period,
        total_opening_debit=_fmt(total_open_dr),
        total_opening_credit=_fmt(total_open_cr),
        total_period_debit=_fmt(total_per_dr),
        total_period_credit=_fmt(total_per_cr),
        total_ending_debit=_fmt(total_end_dr),
        total_ending_credit=_fmt(total_end_cr),
        is_opening_balanced=total_open_dr == total_open_cr,
        is_period_balanced=total_per_dr == total_per_cr,
        is_ending_balanced=total_end_dr == total_end_cr,
        rows=items,
    )
