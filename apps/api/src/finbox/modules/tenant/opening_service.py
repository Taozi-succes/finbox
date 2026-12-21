"""期初余额录入、汇总与试算平衡校验服务。"""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.audit import record_audit
from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import ConflictAppError, ValidationAppError
from finbox.models.book import Book
from finbox.models.ledger import Account, PeriodAccountBalance, Voucher, VoucherStatus
from finbox.modules.tenant.schemas import (
    BatchUpdateOpeningBalancesRequest,
    OpeningBalanceRow,
    OpeningBalancesResponse,
    TrialBalanceSummary,
)


def _fmt(amount: Decimal) -> str:
    return f"{to_money(amount):.2f}"


def compute_trial_balance(
    *,
    book: Book,
    leaf_accounts: list[Account],
    balances_by_account: dict[uuid.UUID, PeriodAccountBalance],
) -> TrialBalanceSummary:
    total_debit = ZERO_MONEY
    total_credit = ZERO_MONEY
    assets_net = ZERO_MONEY
    liabilities_net = ZERO_MONEY
    equity_net = ZERO_MONEY
    cost_net = ZERO_MONEY
    pnl_net = ZERO_MONEY

    for acct in leaf_accounts:
        bal = balances_by_account.get(acct.id)
        if bal is None:
            continue
        dr = to_money(bal.opening_debit)
        cr = to_money(bal.opening_credit)
        total_debit += dr
        total_credit += cr

        # 按科目大类净额计算，天然兼容备抵科目（如 1602 累计折旧为 ASSET + CREDIT）
        if acct.category == "ASSET":
            assets_net += dr - cr
        elif acct.category == "LIABILITY":
            liabilities_net += cr - dr
        elif acct.category == "EQUITY":
            equity_net += cr - dr
        elif acct.category == "COST":
            cost_net += dr - cr
        elif acct.category == "PROFIT_LOSS":
            pnl_net += cr - dr

    opening_diff = to_money(total_debit - total_credit)
    is_opening_balanced = opening_diff == ZERO_MONEY
    equation_diff = to_money((assets_net + cost_net) - (liabilities_net + equity_net + pnl_net))
    is_equation_balanced = equation_diff == ZERO_MONEY

    return TrialBalanceSummary(
        start_period=book.start_period,
        total_opening_debit=_fmt(total_debit),
        total_opening_credit=_fmt(total_credit),
        opening_diff=_fmt(opening_diff),
        is_opening_balanced=is_opening_balanced,
        assets_net=_fmt(assets_net),
        liabilities_net=_fmt(liabilities_net),
        equity_net=_fmt(equity_net),
        cost_net=_fmt(cost_net),
        pnl_net=_fmt(pnl_net),
        equation_diff=_fmt(equation_diff),
        is_equation_balanced=is_equation_balanced,
        opening_locked=book.opening_locked,
        status="BALANCED" if (is_opening_balanced and is_equation_balanced) else "UNBALANCED",
    )


async def _load_opening_state(
    db: AsyncSession, book: Book
) -> tuple[list[Account], dict[uuid.UUID, PeriodAccountBalance]]:
    leaf_accounts = list(
        (
            await db.execute(
                select(Account)
                .where(Account.is_leaf.is_(True), Account.is_active.is_(True))
                .order_by(Account.code.asc())
            )
        )
        .scalars()
        .all()
    )
    balances = list(
        (
            await db.execute(
                select(PeriodAccountBalance).where(
                    PeriodAccountBalance.period == book.start_period,
                    PeriodAccountBalance.aux_hash == "",
                )
            )
        )
        .scalars()
        .all()
    )
    by_acct = {bal.account_id: bal for bal in balances}
    return leaf_accounts, by_acct


async def get_opening_balances(db: AsyncSession, book: Book) -> OpeningBalancesResponse:
    leaf_accounts, by_acct = await _load_opening_state(db, book)
    rows: list[OpeningBalanceRow] = []
    for acct in leaf_accounts:
        bal = by_acct.get(acct.id)
        rows.append(
            OpeningBalanceRow(
                account_id=acct.id,
                code=acct.code,
                name=acct.name,
                category=acct.category,
                normal_balance=acct.normal_balance,
                level=acct.level,
                opening_debit=_fmt(bal.opening_debit if bal else ZERO_MONEY),
                opening_credit=_fmt(bal.opening_credit if bal else ZERO_MONEY),
                ytd_debit=_fmt(bal.ytd_debit if bal else ZERO_MONEY),
                ytd_credit=_fmt(bal.ytd_credit if bal else ZERO_MONEY),
            )
        )
    summary = compute_trial_balance(
        book=book,
        leaf_accounts=leaf_accounts,
        balances_by_account=by_acct,
    )
    return OpeningBalancesResponse(
        book_id=book.id,
        start_period=book.start_period,
        rows=rows,
        trial_balance=summary,
    )


async def batch_upsert_opening_balances(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: BatchUpdateOpeningBalancesRequest,
    ip_address: str | None = None,
) -> OpeningBalancesResponse:
    if book.opening_locked:
        raise ConflictAppError("当前账套期初余额已锁定，无法修改", error_code="OPENING_LOCKED")

    posted_exists = (
        await db.execute(
            select(Voucher.id)
            .where(
                Voucher.period == book.start_period,
                Voucher.status == VoucherStatus.POSTED.value,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if posted_exists is not None:
        raise ConflictAppError(
            "启用期间已有已过账凭证，期初余额不可再修改",
            error_code="OPENING_LOCKED",
        )

    leaf_accounts, by_acct = await _load_opening_state(db, book)
    valid_leaf_map = {acct.id: acct for acct in leaf_accounts}

    # 校验所有传入科目均为本账套末级科目，且单边金额合法
    seen_ids: set[uuid.UUID] = set()
    for item in payload.items:
        if item.account_id in seen_ids:
            raise ValidationAppError("提交列表中存在重复的科目 ID", error_code="DUPLICATE_ACCOUNT")
        seen_ids.add(item.account_id)

        if item.account_id not in valid_leaf_map:
            raise ValidationAppError(
                f"科目 {item.account_id} 不存在、已停用或非末级科目，禁止录入期初余额",
                error_code="INVALID_OPENING_ACCOUNT",
            )
        if item.opening_debit > ZERO_MONEY and item.opening_credit > ZERO_MONEY:
            acct = valid_leaf_map[item.account_id]
            raise ValidationAppError(
                f"科目 {acct.code} {acct.name} 期初借方与贷方不能同时大于 0",
                error_code="BOTH_SIDES_NON_ZERO",
            )

    changed_count = 0
    for item in payload.items:
        existing = by_acct.get(item.account_id)
        if existing is None:
            if (
                item.opening_debit == ZERO_MONEY
                and item.opening_credit == ZERO_MONEY
                and item.ytd_debit == ZERO_MONEY
                and item.ytd_credit == ZERO_MONEY
            ):
                continue
            new_row = PeriodAccountBalance(
                tenant_id=book.tenant_id,
                book_id=book.id,
                period=book.start_period,
                account_id=item.account_id,
                aux_hash="",
                aux_snapshot={},
                opening_debit=item.opening_debit,
                opening_credit=item.opening_credit,
                period_debit=ZERO_MONEY,
                period_credit=ZERO_MONEY,
                ending_debit=item.opening_debit,
                ending_credit=item.opening_credit,
                ytd_debit=item.ytd_debit,
                ytd_credit=item.ytd_credit,
            )
            db.add(new_row)
            by_acct[item.account_id] = new_row
            changed_count += 1
        else:
            existing.opening_debit = item.opening_debit
            existing.opening_credit = item.opening_credit
            existing.ending_debit = item.opening_debit
            existing.ending_credit = item.opening_credit
            existing.ytd_debit = item.ytd_debit
            existing.ytd_credit = item.ytd_credit
            changed_count += 1

    await db.flush()
    summary = compute_trial_balance(
        book=book,
        leaf_accounts=leaf_accounts,
        balances_by_account=by_acct,
    )
    book.opening_balanced = summary.status == "BALANCED"
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="OPENING_BALANCE_UPDATED",
        entity_type="BOOK",
        entity_id=book.id,
        after_data={
            "start_period": book.start_period,
            "changed_count": changed_count,
            "total_opening_debit": summary.total_opening_debit,
            "total_opening_credit": summary.total_opening_credit,
            "opening_diff": summary.opening_diff,
            "status": summary.status,
        },
        ip_address=ip_address,
    )

    rows = [
        OpeningBalanceRow(
            account_id=acct.id,
            code=acct.code,
            name=acct.name,
            category=acct.category,
            normal_balance=acct.normal_balance,
            level=acct.level,
            opening_debit=_fmt(
                by_acct[acct.id].opening_debit if acct.id in by_acct else ZERO_MONEY
            ),
            opening_credit=_fmt(
                by_acct[acct.id].opening_credit if acct.id in by_acct else ZERO_MONEY
            ),
            ytd_debit=_fmt(by_acct[acct.id].ytd_debit if acct.id in by_acct else ZERO_MONEY),
            ytd_credit=_fmt(by_acct[acct.id].ytd_credit if acct.id in by_acct else ZERO_MONEY),
        )
        for acct in leaf_accounts
    ]
    return OpeningBalancesResponse(
        book_id=book.id,
        start_period=book.start_period,
        rows=rows,
        trial_balance=summary,
    )


async def run_trial_balance_check(db: AsyncSession, book: Book) -> TrialBalanceSummary:
    leaf_accounts, by_acct = await _load_opening_state(db, book)
    summary = compute_trial_balance(
        book=book,
        leaf_accounts=leaf_accounts,
        balances_by_account=by_acct,
    )
    book.opening_balanced = summary.status == "BALANCED"
    await db.commit()
    return summary
