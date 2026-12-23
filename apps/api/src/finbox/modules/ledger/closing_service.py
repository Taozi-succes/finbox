"""分布式锁保护的期末结转、年末结转与反结账向导服务。"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.audit import record_audit
from finbox.core.locks import closing_lock_key, distributed_lock
from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import (
    AccountingInvariantError,
    ConflictAppError,
    NotFoundAppError,
)
from finbox.models.banking import BankTransaction
from finbox.models.book import Book, FiscalPeriod
from finbox.models.invoice import Invoice, InvoiceStatus
from finbox.models.ledger import (
    Account,
    PeriodAccountBalance,
    Voucher,
    VoucherLine,
    VoucherSourceType,
    VoucherStatus,
)
from finbox.models.owner import OwnerTransaction, OwnerTxStatus, OwnerTxType
from finbox.modules.ledger.balance_service import apply_voucher_to_balances
from finbox.modules.ledger.locks_service import (
    find_blocking_lock,
    next_period_str,
    period_date_bounds,
)
from finbox.modules.ledger.schemas import (
    ClosePeriodResponse,
    ClosingCheckItem,
    ClosingPreviewResponse,
    FiscalPeriodResponse,
    MonthEndChecklistResponse,
    MonthEndStepItem,
    PnlTransferPreview,
    ReopenPeriodResponse,
)
from finbox.modules.ledger.voucher_service import (
    allocate_voucher_no,
    format_voucher_no,
    load_aux_snapshots_for_lines,
    period_lock_key,
)


def _fmt(amount: Decimal) -> str:
    return f"{to_money(amount):.2f}"


def _closing_account_codes(accounting_standard: str) -> dict[str, str | None]:
    if accounting_standard == "ENTERPRISE":
        return {
            "profit_code": "4103",
            "retained_code": "410415",
            "appropriation_parent_code": "4104",
            "prior_year_adj_code": "6901",
        }
    return {
        "profit_code": "3103",
        "retained_code": "310415",
        "appropriation_parent_code": "3104",
        "prior_year_adj_code": None,
    }


def _net_debit(bal: PeriodAccountBalance) -> Decimal:
    return to_money(bal.ending_debit) - to_money(bal.ending_credit)


async def list_fiscal_periods(db: AsyncSession, *, book: Book) -> list[FiscalPeriodResponse]:
    periods = (
        await db.execute(
            select(FiscalPeriod)
            .where(FiscalPeriod.book_id == book.id)
            .order_by(FiscalPeriod.period.desc())
        )
    ).scalars().all()

    cnt_rows = (
        await db.execute(
            select(Voucher.period, Voucher.status, func.count(Voucher.id))
            .where(Voucher.book_id == book.id)
            .group_by(Voucher.period, Voucher.status)
        )
    ).all()
    counts: dict[str, dict[str, int]] = {}
    for per, st, cnt in cnt_rows:
        bucket = counts.setdefault(per, {"DRAFT": 0, "APPROVED": 0, "POSTED": 0})
        bucket[st] = int(cnt)

    items: list[FiscalPeriodResponse] = []
    for fp in periods:
        c = counts.get(fp.period, {"DRAFT": 0, "APPROVED": 0, "POSTED": 0})
        items.append(
            FiscalPeriodResponse(
                id=fp.id,
                period=fp.period,
                year=fp.year,
                month=fp.month,
                status=fp.status,
                closed_at=fp.closed_at,
                closed_by=fp.closed_by,
                total_vouchers=c["DRAFT"] + c["APPROVED"] + c["POSTED"],
                draft_count=c["DRAFT"],
                approved_count=c["APPROVED"],
                posted_count=c["POSTED"],
                is_current=fp.period == book.current_period,
            )
        )
    return items


async def _load_closing_accounts(
    db: AsyncSession, *, book: Book
) -> tuple[Account, Account, list[Account], Account | None, list[Account]]:
    codes = _closing_account_codes(book.accounting_standard)
    all_accts = (
        await db.execute(
            select(Account).where(Account.book_id == book.id).order_by(Account.code.asc())
        )
    ).scalars().all()
    by_code = {a.code: a for a in all_accts}

    profit_acct = by_code.get(str(codes["profit_code"]))
    retained_acct = by_code.get(str(codes["retained_code"]))
    if profit_acct is None or retained_acct is None:
        raise AccountingInvariantError(
            "账套缺少本年利润或未分配利润标准科目，无法执行期末结转",
            error_code="CLOSING_ACCOUNTS_MISSING",
        )

    prior_year_adj_code = codes["prior_year_adj_code"]
    prior_year_adj_acct = by_code.get(prior_year_adj_code) if prior_year_adj_code else None

    pnl_leaf_accounts = [
        a
        for a in all_accts
        if a.category == "PROFIT_LOSS"
        and a.is_leaf
        and (prior_year_adj_acct is None or a.id != prior_year_adj_acct.id)
    ]

    app_parent_code = str(codes["appropriation_parent_code"])
    appropriation_leaves = [
        a
        for a in all_accts
        if a.is_leaf and a.code.startswith(app_parent_code) and a.id != retained_acct.id
    ]
    return profit_acct, retained_acct, pnl_leaf_accounts, prior_year_adj_acct, appropriation_leaves


async def _compute_closing_diagnostics(
    db: AsyncSession, *, book: Book, period: str
) -> tuple[FiscalPeriod | None, list[ClosingCheckItem], PnlTransferPreview]:
    fp = (
        await db.execute(
            select(FiscalPeriod).where(
                FiscalPeriod.book_id == book.id,
                FiscalPeriod.period == period,
            )
        )
    ).scalar_one_or_none()

    profit_acct, retained_acct, pnl_leaves, prior_adj_acct, app_leaves = (
        await _load_closing_accounts(db, book=book)
    )
    pnl_ids = {a.id for a in pnl_leaves}

    # 1. PERIOD_IS_OPEN
    checks: list[ClosingCheckItem] = []
    period_open = fp is not None and fp.status == "OPEN"
    checks.append(
        ClosingCheckItem(
            code="PERIOD_IS_OPEN",
            label="会计期间状态检查",
            severity="BLOCKER",
            passed=period_open,
            message=(
                f"期间 {period} 当前为 OPEN，可执行结账"
                if period_open
                else (
                    f"期间 {period} 尚未启用"
                    if fp is None
                    else f"期间 {period} 当前状态为 {fp.status}，无法重复结账"
                )
            ),
        )
    )

    # 2. OPENING_BALANCED & TRIAL_BALANCE_EQUAL
    agg = (
        await db.execute(
            select(
                func.coalesce(func.sum(PeriodAccountBalance.opening_debit), ZERO_MONEY),
                func.coalesce(func.sum(PeriodAccountBalance.opening_credit), ZERO_MONEY),
                func.coalesce(func.sum(PeriodAccountBalance.ending_debit), ZERO_MONEY),
                func.coalesce(func.sum(PeriodAccountBalance.ending_credit), ZERO_MONEY),
            ).where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.period == period,
                PeriodAccountBalance.aux_hash == "",
            )
        )
    ).one()
    open_dr, open_cr, end_dr, end_cr = (to_money(x) for x in agg)
    opening_ok = open_dr == open_cr
    checks.append(
        ClosingCheckItem(
            code="OPENING_BALANCED",
            label="期初余额试算平衡",
            severity="BLOCKER",
            passed=opening_ok,
            message=(
                f"期初借方 {_fmt(open_dr)} = 期初贷方 {_fmt(open_cr)}"
                if opening_ok
                else f"期初借贷不平衡（差额 {_fmt(open_dr - open_cr)}），请先修正期初余额"
            ),
        )
    )

    # 3. NO_UNPOSTED_VOUCHERS
    unposted_count = int(
        (
            await db.execute(
                select(func.count(Voucher.id)).where(
                    Voucher.book_id == book.id,
                    Voucher.period == period,
                    Voucher.status.in_([VoucherStatus.DRAFT.value, VoucherStatus.APPROVED.value]),
                )
            )
        ).scalar_one()
    )
    checks.append(
        ClosingCheckItem(
            code="NO_UNPOSTED_VOUCHERS",
            label="全部凭证已过账",
            severity="BLOCKER",
            passed=unposted_count == 0,
            message=(
                "本期无待审核或待过账凭证"
                if unposted_count == 0
                else f"本期仍有 {unposted_count} 张未过账凭证，请先完成审核与过账"
            ),
        )
    )

    # 4. NO_ACTIVE_LOCKS
    blocking_lock = await find_blocking_lock(
        db,
        book_id=book.id,
        period=period,
        module="LEDGER",
    )
    checks.append(
        ClosingCheckItem(
            code="NO_ACTIVE_LOCKS",
            label="模块/税期锁账检查",
            severity="BLOCKER",
            passed=blocking_lock is None,
            message=(
                "当前期间未被锁账保护"
                if blocking_lock is None
                else (
                    f"被 [{blocking_lock.module}] 锁账保护"
                    f"（截至 {blocking_lock.lock_date.isoformat()}）"
                )
            ),
        )
    )

    # 5. TRIAL_BALANCE_EQUAL
    trial_ok = end_dr == end_cr
    checks.append(
        ClosingCheckItem(
            code="TRIAL_BALANCE_EQUAL",
            label="期末余额试算平衡",
            severity="BLOCKER",
            passed=trial_ok,
            message=(
                f"期末借方 {_fmt(end_dr)} = 期末贷方 {_fmt(end_cr)}"
                if trial_ok
                else f"期末试算不平衡（差额 {_fmt(end_dr - end_cr)}），禁止结账"
            ),
        )
    )

    # 6. VOUCHER_NO_CONTINUOUS (warning only)
    word_rows = (
        await db.execute(
            select(Voucher.voucher_word, Voucher.voucher_no)
            .where(Voucher.book_id == book.id, Voucher.period == period)
            .order_by(Voucher.voucher_word.asc(), Voucher.voucher_no.asc())
        )
    ).all()
    by_word: dict[str, list[int]] = {}
    for w, no in word_rows:
        by_word.setdefault(w, []).append(int(no))
    broken_words = [w for w, nos in by_word.items() if nos != list(range(1, len(nos) + 1))]
    checks.append(
        ClosingCheckItem(
            code="VOUCHER_NO_CONTINUOUS",
            label="凭证号连续性检查",
            severity="WARNING",
            passed=len(broken_words) == 0,
            message=(
                "所有凭证字编号连续无断号"
                if not broken_words
                else f"凭证字 {', '.join(broken_words)} 存在断号，可在凭证工作台执行「断号整理」"
            ),
        )
    )

    # 计算损益结转预览
    bal_rows = (
        await db.execute(
            select(PeriodAccountBalance).where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.period == period,
                PeriodAccountBalance.aux_hash == "",
            )
        )
    ).scalars().all()
    bal_by_acct = {b.account_id: b for b in bal_rows}

    revenue_total = ZERO_MONEY
    expense_total = ZERO_MONEY
    pnl_count = 0
    for acct_id in pnl_ids:
        bal = bal_by_acct.get(acct_id)
        if bal is None:
            continue
        net_dr = _net_debit(bal)
        if net_dr == ZERO_MONEY:
            continue
        pnl_count += 1
        if net_dr < ZERO_MONEY:
            revenue_total += -net_dr
        else:
            expense_total += net_dr

    net_profit = to_money(revenue_total - expense_total)
    is_year_end = period.endswith("-12")

    prior_adj_amt = ZERO_MONEY
    if prior_adj_acct is not None and prior_adj_acct.id in bal_by_acct:
        prior_adj_amt = -_net_debit(bal_by_acct[prior_adj_acct.id])

    existing_profit_cr = (
        -_net_debit(bal_by_acct[profit_acct.id])
        if profit_acct.id in bal_by_acct
        else ZERO_MONEY
    )
    year_end_profit_to_transfer = (
        to_money(existing_profit_cr + net_profit) if is_year_end else ZERO_MONEY
    )
    app_to_transfer = ZERO_MONEY
    if is_year_end:
        for app_acct in app_leaves:
            if app_acct.id in bal_by_acct:
                app_to_transfer += _net_debit(bal_by_acct[app_acct.id])

    preview = PnlTransferPreview(
        is_year_end=is_year_end,
        revenue_total=_fmt(revenue_total),
        expense_total=_fmt(expense_total),
        net_profit=_fmt(net_profit),
        pnl_account_count=pnl_count,
        prior_year_adj_amount=_fmt(prior_adj_amt),
        year_end_profit_to_transfer=_fmt(year_end_profit_to_transfer),
        appropriation_to_transfer=_fmt(app_to_transfer),
        profit_account_code=profit_acct.code,
        profit_account_name=profit_acct.name,
        retained_account_code=retained_acct.code,
        retained_account_name=retained_acct.name,
    )
    return fp, checks, preview


async def preview_period_closing(
    db: AsyncSession,
    *,
    book: Book,
    period: str,
) -> ClosingPreviewResponse:
    fp, checks, pnl_preview = await _compute_closing_diagnostics(db, book=book, period=period)
    can_close = all(c.passed for c in checks if c.severity == "BLOCKER")
    return ClosingPreviewResponse(
        period=period,
        next_period=next_period_str(period),
        period_status=fp.status if fp is not None else "UNOPENED",
        can_close=can_close,
        checks=checks,
        pnl_preview=pnl_preview,
    )


async def _create_and_post_closing_voucher(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    period: str,
    voucher_date: date,
    summary: str,
    line_specs: list[dict[str, Any]],
) -> Voucher:
    total_dr = sum((to_money(s["debit_amount"]) for s in line_specs), ZERO_MONEY)
    total_cr = sum((to_money(s["credit_amount"]) for s in line_specs), ZERO_MONEY)
    if total_dr != total_cr or total_dr <= ZERO_MONEY:
        raise AccountingInvariantError(
            f"结转凭证借贷不平（借 {_fmt(total_dr)} / 贷 {_fmt(total_cr)}）",
            error_code="CLOSING_VOUCHER_UNBALANCED",
        )

    vno = await allocate_voucher_no(db, book_id=book.id, period=period, voucher_word="记")
    now_utc = datetime.now(UTC)
    voucher = Voucher(
        tenant_id=book.tenant_id,
        book_id=book.id,
        period=period,
        voucher_word="记",
        voucher_no=vno,
        voucher_date=voucher_date,
        summary=summary,
        attachment_count=0,
        status=VoucherStatus.POSTED.value,
        source_type=VoucherSourceType.CLOSING.value,
        total_debit=total_dr,
        total_credit=total_cr,
        created_by=actor_user_id,
        approved_by=actor_user_id,
        approved_at=now_utc,
        posted_by=actor_user_id,
        posted_at=now_utc,
    )
    for idx, spec in enumerate(line_specs, start=1):
        voucher.lines.append(
            VoucherLine(
                tenant_id=book.tenant_id,
                book_id=book.id,
                line_no=idx,
                account_id=spec["account_id"],
                summary=spec["summary"],
                debit_amount=to_money(spec["debit_amount"]),
                credit_amount=to_money(spec["credit_amount"]),
                aux_items=dict(spec.get("aux_items") or {}),
            )
        )
    db.add(voucher)
    await db.flush()

    snapshots = await load_aux_snapshots_for_lines(db, book_id=book.id, lines=voucher.lines)
    await apply_voucher_to_balances(
        db,
        voucher=voucher,
        lines=voucher.lines,
        aux_snapshots_by_hash=snapshots,
        sign=1,
    )
    return voucher


async def close_period(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    period: str,
    note: str = "",
    ip_address: str | None = None,
) -> ClosePeriodResponse:
    """分布式锁保护的期末结账与损益/年末利润结转。"""
    async with distributed_lock(
        closing_lock_key(book.id),
        ttl_ms=30_000,
        error_message="该账套正在执行结账或反结账操作，请稍后重试",
    ):
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": period_lock_key(book.id, period)},
        )

        fp, checks, pnl_preview = await _compute_closing_diagnostics(db, book=book, period=period)
        blockers = [c for c in checks if c.severity == "BLOCKER" and not c.passed]
        if blockers or fp is None:
            raise ConflictAppError(
                f"结账前置检查未通过：{blockers[0].message}" if blockers else "期间未启用",
                error_code="CLOSING_CHECK_FAILED",
                details={"failed_checks": [b.model_dump() for b in blockers]},
            )

        profit_acct, retained_acct, pnl_leaves, prior_adj_acct, app_leaves = (
            await _load_closing_accounts(db, book=book)
        )
        end_date = period_date_bounds(period)[1]
        is_year_end = period.endswith("-12")
        closing_vouchers: list[Voucher] = []

        # Step A: 结转本期所有损益类末级科目（含辅助核算切片，保证所有维度清零）
        pnl_ids = [a.id for a in pnl_leaves]
        pnl_balances = (
            await db.execute(
                select(PeriodAccountBalance).where(
                    PeriodAccountBalance.book_id == book.id,
                    PeriodAccountBalance.period == period,
                    PeriodAccountBalance.account_id.in_(pnl_ids),
                )
            )
        ).scalars().all()

        by_acct_all: dict[uuid.UUID, list[PeriodAccountBalance]] = {}
        for row in pnl_balances:
            by_acct_all.setdefault(row.account_id, []).append(row)

        acct_name_by_id = {a.id: a.name for a in pnl_leaves}
        pnl_lines: list[dict[str, Any]] = []
        sum_dr = ZERO_MONEY
        sum_cr = ZERO_MONEY

        for acct_id, rows in sorted(by_acct_all.items(), key=lambda x: str(x[0])):
            summary_row = next((r for r in rows if r.aux_hash == ""), None)
            if summary_row is None:
                continue
            aux_rows = [r for r in rows if r.aux_hash != "" and _net_debit(r) != ZERO_MONEY]
            aux_net_sum = ZERO_MONEY
            for aux_row in aux_rows:
                net_dr = _net_debit(aux_row)
                aux_net_sum += net_dr
                reconstructed_aux = {
                    str(k): str(v["id"])
                    for k, v in (aux_row.aux_snapshot or {}).items()
                    if isinstance(v, dict) and "id" in v
                }
                if net_dr > ZERO_MONEY:
                    pnl_lines.append(
                        {
                            "account_id": acct_id,
                            "summary": f"结转{acct_name_by_id.get(acct_id, '损益')}",
                            "debit_amount": ZERO_MONEY,
                            "credit_amount": net_dr,
                            "aux_items": reconstructed_aux,
                        }
                    )
                    sum_cr += net_dr
                else:
                    pnl_lines.append(
                        {
                            "account_id": acct_id,
                            "summary": f"结转{acct_name_by_id.get(acct_id, '损益')}",
                            "debit_amount": -net_dr,
                            "credit_amount": ZERO_MONEY,
                            "aux_items": reconstructed_aux,
                        }
                    )
                    sum_dr += -net_dr

            remainder = _net_debit(summary_row) - aux_net_sum
            if remainder > ZERO_MONEY:
                pnl_lines.append(
                    {
                        "account_id": acct_id,
                        "summary": f"结转{acct_name_by_id.get(acct_id, '损益')}",
                        "debit_amount": ZERO_MONEY,
                        "credit_amount": remainder,
                        "aux_items": {},
                    }
                )
                sum_cr += remainder
            elif remainder < ZERO_MONEY:
                pnl_lines.append(
                    {
                        "account_id": acct_id,
                        "summary": f"结转{acct_name_by_id.get(acct_id, '损益')}",
                        "debit_amount": -remainder,
                        "credit_amount": ZERO_MONEY,
                        "aux_items": {},
                    }
                )
                sum_dr += -remainder

        if pnl_lines:
            diff = to_money(sum_cr - sum_dr)
            if diff > ZERO_MONEY:
                pnl_lines.append(
                    {
                        "account_id": profit_acct.id,
                        "summary": "结转本期损益至本年利润",
                        "debit_amount": diff,
                        "credit_amount": ZERO_MONEY,
                        "aux_items": {},
                    }
                )
            elif diff < ZERO_MONEY:
                pnl_lines.append(
                    {
                        "account_id": profit_acct.id,
                        "summary": "结转本期损益至本年利润",
                        "debit_amount": ZERO_MONEY,
                        "credit_amount": -diff,
                        "aux_items": {},
                    }
                )
            v_pnl = await _create_and_post_closing_voucher(
                db,
                book=book,
                actor_user_id=actor_user_id,
                period=period,
                voucher_date=end_date,
                summary=f"结转 {period} 本期损益",
                line_specs=pnl_lines,
            )
            closing_vouchers.append(v_pnl)

        # Step B: 企业准则 6901 以前年度损益调整直接结转至 410415 未分配利润
        if prior_adj_acct is not None:
            adj_bal = (
                await db.execute(
                    select(PeriodAccountBalance).where(
                        PeriodAccountBalance.book_id == book.id,
                        PeriodAccountBalance.period == period,
                        PeriodAccountBalance.account_id == prior_adj_acct.id,
                        PeriodAccountBalance.aux_hash == "",
                    )
                )
            ).scalar_one_or_none()
            if adj_bal is not None and _net_debit(adj_bal) != ZERO_MONEY:
                adj_net = _net_debit(adj_bal)
                amt = abs(adj_net)
                if adj_net < ZERO_MONEY:
                    # 贷方余额（调增利润）
                    adj_lines = [
                        {
                            "account_id": prior_adj_acct.id,
                            "summary": "结转以前年度损益调整",
                            "debit_amount": amt,
                            "credit_amount": ZERO_MONEY,
                        },
                        {
                            "account_id": retained_acct.id,
                            "summary": "结转以前年度损益调整至未分配利润",
                            "debit_amount": ZERO_MONEY,
                            "credit_amount": amt,
                        },
                    ]
                else:
                    adj_lines = [
                        {
                            "account_id": retained_acct.id,
                            "summary": "结转以前年度损益调整至未分配利润",
                            "debit_amount": amt,
                            "credit_amount": ZERO_MONEY,
                        },
                        {
                            "account_id": prior_adj_acct.id,
                            "summary": "结转以前年度损益调整",
                            "debit_amount": ZERO_MONEY,
                            "credit_amount": amt,
                        },
                    ]
                v_adj = await _create_and_post_closing_voucher(
                    db,
                    book=book,
                    actor_user_id=actor_user_id,
                    period=period,
                    voucher_date=end_date,
                    summary=f"结转 {period} 以前年度损益调整",
                    line_specs=adj_lines,
                )
                closing_vouchers.append(v_adj)

        # Step C: 年末（12月）将本年利润及利润分配其他明细结转至未分配利润
        year_end_transferred = ZERO_MONEY
        if is_year_end:
            profit_bal = (
                await db.execute(
                    select(PeriodAccountBalance).where(
                        PeriodAccountBalance.book_id == book.id,
                        PeriodAccountBalance.period == period,
                        PeriodAccountBalance.account_id == profit_acct.id,
                        PeriodAccountBalance.aux_hash == "",
                    )
                )
            ).scalar_one_or_none()
            if profit_bal is not None and _net_debit(profit_bal) != ZERO_MONEY:
                p_net = _net_debit(profit_bal)
                amt = abs(p_net)
                year_end_transferred = -p_net
                if p_net < ZERO_MONEY:
                    # 盈利：借 本年利润 / 贷 利润分配-未分配利润
                    ye_lines = [
                        {
                            "account_id": profit_acct.id,
                            "summary": "年度结转本年利润",
                            "debit_amount": amt,
                            "credit_amount": ZERO_MONEY,
                        },
                        {
                            "account_id": retained_acct.id,
                            "summary": "年度结转净利润至未分配利润",
                            "debit_amount": ZERO_MONEY,
                            "credit_amount": amt,
                        },
                    ]
                else:
                    # 亏损：借 利润分配-未分配利润 / 贷 本年利润
                    ye_lines = [
                        {
                            "account_id": retained_acct.id,
                            "summary": "年度结转净亏损至未分配利润",
                            "debit_amount": amt,
                            "credit_amount": ZERO_MONEY,
                        },
                        {
                            "account_id": profit_acct.id,
                            "summary": "年度结转本年利润",
                            "debit_amount": ZERO_MONEY,
                            "credit_amount": amt,
                        },
                    ]
                v_ye = await _create_and_post_closing_voucher(
                    db,
                    book=book,
                    actor_user_id=actor_user_id,
                    period=period,
                    voucher_date=end_date,
                    summary=f"{period[:4]} 年度结转本年利润",
                    line_specs=ye_lines,
                )
                closing_vouchers.append(v_ye)

            if app_leaves:
                app_ids = [a.id for a in app_leaves]
                app_bals = (
                    await db.execute(
                        select(PeriodAccountBalance).where(
                            PeriodAccountBalance.book_id == book.id,
                            PeriodAccountBalance.period == period,
                            PeriodAccountBalance.account_id.in_(app_ids),
                            PeriodAccountBalance.aux_hash == "",
                        )
                    )
                ).scalars().all()
                app_lines: list[dict[str, Any]] = []
                app_dr = ZERO_MONEY
                app_cr = ZERO_MONEY
                app_name_map = {a.id: a.name for a in app_leaves}
                for ab in app_bals:
                    net_dr = _net_debit(ab)
                    if net_dr == ZERO_MONEY:
                        continue
                    if net_dr > ZERO_MONEY:
                        app_lines.append(
                            {
                                "account_id": ab.account_id,
                                "summary": f"结转{app_name_map.get(ab.account_id, '利润分配')}",
                                "debit_amount": ZERO_MONEY,
                                "credit_amount": net_dr,
                            }
                        )
                        app_cr += net_dr
                    else:
                        app_lines.append(
                            {
                                "account_id": ab.account_id,
                                "summary": f"结转{app_name_map.get(ab.account_id, '利润分配')}",
                                "debit_amount": -net_dr,
                                "credit_amount": ZERO_MONEY,
                            }
                        )
                        app_dr += -net_dr
                if app_lines:
                    app_diff = to_money(app_cr - app_dr)
                    if app_diff > ZERO_MONEY:
                        app_lines.append(
                            {
                                "account_id": retained_acct.id,
                                "summary": "结转利润分配明细至未分配利润",
                                "debit_amount": app_diff,
                                "credit_amount": ZERO_MONEY,
                            }
                        )
                    elif app_diff < ZERO_MONEY:
                        app_lines.append(
                            {
                                "account_id": retained_acct.id,
                                "summary": "结转利润分配明细至未分配利润",
                                "debit_amount": ZERO_MONEY,
                                "credit_amount": -app_diff,
                            }
                        )
                    v_app = await _create_and_post_closing_voucher(
                        db,
                        book=book,
                        actor_user_id=actor_user_id,
                        period=period,
                        voucher_date=end_date,
                        summary=f"{period[:4]} 年度利润分配明细对冲",
                        line_specs=app_lines,
                    )
                    closing_vouchers.append(v_app)

        # Step D: 结转后强不变量断言（损益全零、年末本年利润全零、总账借贷平衡）
        all_pnl_check_ids = list(pnl_ids)
        if prior_adj_acct is not None:
            all_pnl_check_ids.append(prior_adj_acct.id)
        remaining_pnl = (
            await db.execute(
                select(func.count(PeriodAccountBalance.id)).where(
                    PeriodAccountBalance.book_id == book.id,
                    PeriodAccountBalance.period == period,
                    PeriodAccountBalance.account_id.in_(all_pnl_check_ids),
                    PeriodAccountBalance.aux_hash == "",
                    (PeriodAccountBalance.ending_debit != ZERO_MONEY)
                    | (PeriodAccountBalance.ending_credit != ZERO_MONEY),
                )
            )
        ).scalar_one()
        if int(remaining_pnl) > 0:
            raise AccountingInvariantError(
                "结转后仍存在非零损益类科目余额，已回滚",
                error_code="PNL_NOT_ZEROED",
            )

        if is_year_end:
            rem_profit = (
                await db.execute(
                    select(PeriodAccountBalance).where(
                        PeriodAccountBalance.book_id == book.id,
                        PeriodAccountBalance.period == period,
                        PeriodAccountBalance.account_id == profit_acct.id,
                        PeriodAccountBalance.aux_hash == "",
                    )
                )
            ).scalar_one_or_none()
            if rem_profit is not None and _net_debit(rem_profit) != ZERO_MONEY:
                raise AccountingInvariantError(
                    "年末结转后本年利润余额未清零，已回滚",
                    error_code="PROFIT_NOT_ZEROED",
                )

        end_totals = (
            await db.execute(
                select(
                    func.coalesce(func.sum(PeriodAccountBalance.ending_debit), ZERO_MONEY),
                    func.coalesce(func.sum(PeriodAccountBalance.ending_credit), ZERO_MONEY),
                ).where(
                    PeriodAccountBalance.book_id == book.id,
                    PeriodAccountBalance.period == period,
                    PeriodAccountBalance.aux_hash == "",
                )
            )
        ).one()
        final_end_dr, final_end_cr = to_money(end_totals[0]), to_money(end_totals[1])
        if final_end_dr != final_end_cr:
            raise AccountingInvariantError(
                f"结转后试算不平衡（借 {_fmt(final_end_dr)} ≠ 贷 {_fmt(final_end_cr)}）",
                error_code="POST_CLOSING_UNBALANCED",
            )

        # Step E: 关闭本期并滚存至下期
        fp.status = "CLOSED"
        fp.closed_at = datetime.now(UTC)
        fp.closed_by = actor_user_id
        if period == book.start_period:
            book.opening_locked = True

        next_period = next_period_str(period)
        ny, nm = (int(part) for part in next_period.split("-"))
        next_fp = (
            await db.execute(
                select(FiscalPeriod).where(
                    FiscalPeriod.book_id == book.id,
                    FiscalPeriod.period == next_period,
                )
            )
        ).scalar_one_or_none()
        if next_fp is None:
            next_fp = FiscalPeriod(
                tenant_id=book.tenant_id,
                book_id=book.id,
                period=next_period,
                year=ny,
                month=nm,
                status="OPEN",
            )
            db.add(next_fp)
        else:
            next_fp.status = "OPEN"

        # 清理下期可能残留的旧余额（理论上不存在）并执行全量滚存（含辅助维度）
        await db.execute(
            delete(PeriodAccountBalance).where(
                PeriodAccountBalance.tenant_id == book.tenant_id,
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.period == next_period,
            )
        )
        cur_balances = (
            await db.execute(
                select(PeriodAccountBalance).where(
                    PeriodAccountBalance.book_id == book.id,
                    PeriodAccountBalance.period == period,
                )
            )
        ).scalars().all()
        carried: list[PeriodAccountBalance] = []
        for row in cur_balances:
            has_end = (
                to_money(row.ending_debit) != ZERO_MONEY
                or to_money(row.ending_credit) != ZERO_MONEY
            )
            has_ytd = (not is_year_end) and (
                to_money(row.ytd_debit) != ZERO_MONEY or to_money(row.ytd_credit) != ZERO_MONEY
            )
            if not has_end and not has_ytd:
                continue
            carried.append(
                PeriodAccountBalance(
                    tenant_id=book.tenant_id,
                    book_id=book.id,
                    period=next_period,
                    account_id=row.account_id,
                    aux_hash=row.aux_hash,
                    aux_snapshot=dict(row.aux_snapshot or {}),
                    opening_debit=row.ending_debit,
                    opening_credit=row.ending_credit,
                    period_debit=ZERO_MONEY,
                    period_credit=ZERO_MONEY,
                    ending_debit=row.ending_debit,
                    ending_credit=row.ending_credit,
                    ytd_debit=ZERO_MONEY if is_year_end else row.ytd_debit,
                    ytd_credit=ZERO_MONEY if is_year_end else row.ytd_credit,
                )
            )
        if carried:
            db.add_all(carried)

        book.current_period = next_period
        await db.flush()

        await record_audit(
            db,
            tenant_id=book.tenant_id,
            book_id=book.id,
            actor_user_id=actor_user_id,
            action="PERIOD_CLOSED",
            entity_type="FISCAL_PERIOD",
            entity_id=fp.id,
            after_data={
                "closed_period": period,
                "next_period": next_period,
                "closing_voucher_nos": [
                    format_voucher_no(v.voucher_word, v.voucher_no) for v in closing_vouchers
                ],
                "net_profit": pnl_preview.net_profit,
                "year_end_transferred": _fmt(year_end_transferred),
                "carried_forward_rows": len(carried),
                "note": note.strip(),
            },
            ip_address=ip_address,
        )

        return ClosePeriodResponse(
            closed_period=period,
            next_period=next_period,
            closing_voucher_ids=[v.id for v in closing_vouchers],
            closing_voucher_nos=[
                format_voucher_no(v.voucher_word, v.voucher_no) for v in closing_vouchers
            ],
            net_profit=pnl_preview.net_profit,
            year_end_transferred=_fmt(year_end_transferred),
            carried_forward_rows=len(carried),
            trial_balance_ending_debit=_fmt(final_end_dr),
            trial_balance_ending_credit=_fmt(final_end_cr),
        )


async def reopen_period(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    period: str,
    reason: str,
    ip_address: str | None = None,
) -> ReopenPeriodResponse:
    """分布式锁保护的反结账：仅允许回退当前活跃期间的前一个已结账期间，且下期须无任何凭证。"""
    next_period = next_period_str(period)
    async with distributed_lock(
        closing_lock_key(book.id),
        ttl_ms=30_000,
        error_message="该账套正在执行结账或反结账操作，请稍后重试",
    ):
        for p in sorted([period, next_period]):
            await db.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
                {"lock_key": period_lock_key(book.id, p)},
            )

        fp = (
            await db.execute(
                select(FiscalPeriod)
                .where(FiscalPeriod.book_id == book.id, FiscalPeriod.period == period)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if fp is None:
            raise NotFoundAppError(f"会计期间 {period} 不存在", error_code="PERIOD_NOT_FOUND")
        if fp.status == "LOCKED":
            raise ConflictAppError(
                f"会计期间 {period} 已永久锁账（LOCKED），禁止反结账",
                error_code="PERIOD_LOCKED",
            )
        if fp.status != "CLOSED":
            raise ConflictAppError(
                f"会计期间 {period} 当前为 {fp.status}，无需反结账",
                error_code="PERIOD_NOT_CLOSED",
            )
        if next_period != book.current_period:
            raise ConflictAppError(
                f"仅允许反结账当前期间（{book.current_period}）的上一期，请按期间倒序逐期反结账",
                error_code="REOPEN_NOT_LATEST_PERIOD",
            )

        for p in (period, next_period):
            blocking_lock = await find_blocking_lock(db, book_id=book.id, period=p, module="LEDGER")
            if blocking_lock is not None:
                raise ConflictAppError(
                    f"期间 {p} 已被 [{blocking_lock.module}] 锁账保护"
                    f"（截至 {blocking_lock.lock_date.isoformat()}），无法反结账",
                    error_code="TRANSACTION_LOCKED",
                )

        next_vouchers_count = int(
            (
                await db.execute(
                    select(func.count(Voucher.id)).where(
                        Voucher.book_id == book.id,
                        Voucher.period == next_period,
                    )
                )
            ).scalar_one()
        )
        if next_vouchers_count > 0:
            raise ConflictAppError(
                f"下期 {next_period} 已存在 {next_vouchers_count} 张凭证，"
                "请先清理下期凭证后再反结账",
                error_code="NEXT_PERIOD_HAS_VOUCHERS",
            )

        # 删除下期滚存余额与下期期间记录
        await db.execute(
            delete(PeriodAccountBalance).where(
                PeriodAccountBalance.tenant_id == book.tenant_id,
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.period == next_period,
            )
        )
        await db.execute(
            delete(FiscalPeriod).where(
                FiscalPeriod.tenant_id == book.tenant_id,
                FiscalPeriod.book_id == book.id,
                FiscalPeriod.period == next_period,
            )
        )

        # 撤回并删除系统自动生成的 CLOSING 结转凭证
        closing_vouchers = (
            await db.execute(
                select(Voucher)
                .where(
                    Voucher.book_id == book.id,
                    Voucher.period == period,
                    Voucher.source_type == VoucherSourceType.CLOSING.value,
                )
                .order_by(Voucher.voucher_no.desc())
                .with_for_update()
            )
        ).scalars().all()
        removed_nos: list[str] = []
        for cv in closing_vouchers:
            cv_lines = (
                await db.execute(
                    select(VoucherLine)
                    .where(VoucherLine.voucher_id == cv.id)
                    .order_by(VoucherLine.line_no.asc())
                )
            ).scalars().all()
            snapshots = await load_aux_snapshots_for_lines(db, book_id=book.id, lines=cv_lines)
            await apply_voucher_to_balances(
                db,
                voucher=cv,
                lines=cv_lines,
                aux_snapshots_by_hash=snapshots,
                sign=-1,
            )
            removed_nos.append(format_voucher_no(cv.voucher_word, cv.voucher_no))
            await db.delete(cv)

        fp.status = "OPEN"
        fp.closed_at = None
        fp.closed_by = None
        book.current_period = period
        await db.flush()

        if period == book.start_period:
            posted_cnt = int(
                (
                    await db.execute(
                        select(func.count(Voucher.id)).where(
                            Voucher.book_id == book.id,
                            Voucher.period == period,
                            Voucher.status == VoucherStatus.POSTED.value,
                        )
                    )
                ).scalar_one()
            )
            if posted_cnt == 0:
                book.opening_locked = False
        await db.flush()

        await record_audit(
            db,
            tenant_id=book.tenant_id,
            book_id=book.id,
            actor_user_id=actor_user_id,
            action="PERIOD_REOPENED",
            entity_type="FISCAL_PERIOD",
            entity_id=fp.id,
            after_data={
                "reopened_period": period,
                "removed_next_period": next_period,
                "removed_closing_vouchers": removed_nos,
                "reason": reason.strip(),
            },
            ip_address=ip_address,
        )
        return ReopenPeriodResponse(
            reopened_period=period,
            removed_next_period=next_period,
            removed_closing_voucher_count=len(removed_nos),
        )


async def get_month_end_checklist(
    db: AsyncSession, *, book: Book, period: str
) -> MonthEndChecklistResponse:
    """汇总月底 5 分钟关账向导五步状态（股东往来 -> 票据流水 -> 过账 -> 结转 -> 报税）。"""
    from finbox.modules.report.statement_service import compute_report_reconciliation
    from finbox.modules.tax.service import get_tax_filing_guide

    owner_draft = int(
        (
            await db.execute(
                select(func.count(OwnerTransaction.id)).where(
                    OwnerTransaction.book_id == book.id,
                    OwnerTransaction.period == period,
                    OwnerTransaction.status == OwnerTxStatus.DRAFT.value,
                )
            )
        ).scalar_one()
    )
    owner_missing_inv = int(
        (
            await db.execute(
                select(func.count(OwnerTransaction.id)).where(
                    OwnerTransaction.book_id == book.id,
                    OwnerTransaction.period == period,
                    OwnerTransaction.tx_type == OwnerTxType.ADVANCE_EXPENSE.value,
                    OwnerTransaction.has_invoice.is_(False),
                )
            )
        ).scalar_one()
    )
    if owner_draft > 0:
        s1_status = "ACTION_NEEDED"
        s1_text = f"待生凭证 {owner_draft} 笔 · 待补票 {owner_missing_inv} 笔"
    elif owner_missing_inv > 0:
        s1_status, s1_text = "WARNING", f"待补发票 {owner_missing_inv} 笔"
    else:
        s1_status, s1_text = "DONE", "本期无待处理垫付或欠票"

    pending_inv = int(
        (
            await db.execute(
                select(func.count(Invoice.id)).where(
                    Invoice.book_id == book.id,
                    Invoice.period == period,
                    Invoice.status == InvoiceStatus.PENDING.value,
                )
            )
        ).scalar_one()
    )
    pending_bank = int(
        (
            await db.execute(
                select(func.count(BankTransaction.id)).where(
                    BankTransaction.book_id == book.id,
                    BankTransaction.period == period,
                    BankTransaction.voucher_id.is_(None),
                    BankTransaction.status.notin_(("IGNORED", "INTERNAL_TRANSFER")),
                )
            )
        ).scalar_one()
    )
    if pending_inv == 0 and pending_bank == 0:
        s2_status, s2_text = "DONE", "票据与流水均已入账"
        s2_href, s2_label = "/invoices", "查看票据"
    elif pending_inv == 0 and pending_bank > 0:
        s2_status, s2_text = "ACTION_NEEDED", f"待入账流水 {pending_bank} 笔"
        s2_href, s2_label = "/banking", "处理流水"
    else:
        s2_status = "ACTION_NEEDED"
        s2_text = f"待入账发票 {pending_inv} 张 · 待入账流水 {pending_bank} 笔"
        s2_href, s2_label = "/invoices", "处理票据"

    unposted_vouchers = int(
        (
            await db.execute(
                select(func.count(Voucher.id)).where(
                    Voucher.book_id == book.id,
                    Voucher.period == period,
                    Voucher.status.in_((VoucherStatus.DRAFT.value, VoucherStatus.APPROVED.value)),
                )
            )
        ).scalar_one()
    )
    if unposted_vouchers == 0:
        s3_status, s3_text = "DONE", "本期凭证已全部过账"
    else:
        s3_status, s3_text = "ACTION_NEEDED", f"未过账凭证 {unposted_vouchers} 张"

    preview = await preview_period_closing(db, book=book, period=period)
    recon = await compute_report_reconciliation(db, book=book, period=period)
    if preview.period_status in ("CLOSED", "LOCKED"):
        status_cn = "已锁账" if preview.period_status == "LOCKED" else "已结账"
        if recon.all_passed:
            s4_status, s4_text = "DONE", f"{period} {status_cn} · 勾稽正常"
        else:
            s4_status, s4_text = "WARNING", f"{period} {status_cn} · 报表存在勾稽差异"
    elif preview.can_close and recon.all_passed:
        s4_status, s4_text = "WARNING", "结转前置与勾稽已就绪，待执行结账"
    elif not recon.all_passed:
        s4_status, s4_text = "ACTION_NEEDED", "财务报表存在勾稽差异，请核对"
    else:
        blocker_cnt = sum(1 for c in preview.checks if c.severity == "BLOCKER" and not c.passed)
        s4_status, s4_text = "ACTION_NEEDED", f"存在 {blocker_cnt} 项结账阻断"

    guide = await get_tax_filing_guide(db, book=book, period=period)
    if guide.total_required_count > 0 and guide.completed_count >= guide.total_required_count:
        s5_status = "DONE"
        s5_text = f"已完成 {guide.completed_count} / {guide.total_required_count} 项申报"
    else:
        s5_status = "ACTION_NEEDED"
        s5_text = (
            f"已完成 {guide.completed_count} / {guide.total_required_count} 项"
            f"（截止 {guide.due_date}）"
        )

    steps = [
        MonthEndStepItem(
            step_no=1,
            code="OWNER_LEDGER",
            title="核对股东垫付与发票",
            status=s1_status,
            metric_text=s1_text,
            action_label="去股东往来",
            action_href="/owner",
        ),
        MonthEndStepItem(
            step_no=2,
            code="INVOICE_AND_BANK",
            title="数电票与网银流水入账",
            status=s2_status,
            metric_text=s2_text,
            action_label=s2_label,
            action_href=s2_href,
        ),
        MonthEndStepItem(
            step_no=3,
            code="VOUCHER_POSTING",
            title="草稿凭证批量审过",
            status=s3_status,
            metric_text=s3_text,
            action_label="去凭证页",
            action_href="/vouchers",
        ),
        MonthEndStepItem(
            step_no=4,
            code="PERIOD_CLOSING",
            title="三表勾稽与期末结转",
            status=s4_status,
            metric_text=s4_text,
            action_label="核对结转",
            action_href="/closing",
        ),
        MonthEndStepItem(
            step_no=5,
            code="TAX_FILING_GUIDE",
            title="照抄填表并归档回执",
            status=s5_status,
            metric_text=s5_text,
            action_label="去报税清单",
            action_href="/tax?tab=guide",
        ),
    ]
    completed = sum(1 for st in steps if st.status == "DONE")
    return MonthEndChecklistResponse(
        period=period,
        completed_steps=completed,
        total_steps=len(steps),
        ready_to_close=preview.can_close and recon.all_passed,
        steps=steps,
    )
