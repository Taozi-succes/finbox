"""六大账簿（序时账、科目余额表、总账、明细账、多栏账、辅助核算账）查询服务。"""

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import NotFoundAppError, ValidationAppError
from finbox.models.book import AuxiliaryItem, Book, FiscalPeriod
from finbox.models.ledger import (
    Account,
    PeriodAccountBalance,
    Voucher,
    VoucherLine,
    VoucherStatus,
)
from finbox.modules.ledger.schemas import VoucherAuxDisplay
from finbox.modules.ledger.voucher_service import format_voucher_no
from finbox.modules.report.schemas import (
    AuxBalanceLedgerResponse,
    AuxBalanceLedgerRow,
    BalanceDirection,
    ChronologicalLedgerResponse,
    ChronologicalLedgerRow,
    GeneralLedgerAccountBlock,
    GeneralLedgerResponse,
    GeneralLedgerRow,
    MultiColumnLedgerResponse,
    MultiColumnLedgerRow,
    MultiColumnMeta,
    MultiColumnParentOption,
    SubsidiaryLedgerResponse,
    SubsidiaryLedgerRow,
    TrialBalanceLedgerResponse,
    TrialBalanceLedgerRow,
)

_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_PREFERRED_MULTI_COL_CODES = ("5602", "6602", "5601", "6601", "5403", "6403", "2221")


def fmt_money(amount: Decimal) -> str:
    return f"{to_money(amount):.2f}"


def split_signed_net(net_debit: Decimal) -> tuple[Decimal, Decimal]:
    """将借方净额拆分为单边 (借方余额, 贷方余额)。"""
    net = to_money(net_debit)
    if net > ZERO_MONEY:
        return net, ZERO_MONEY
    if net < ZERO_MONEY:
        return ZERO_MONEY, -net
    return ZERO_MONEY, ZERO_MONEY


def balance_dir_abs(net_debit: Decimal) -> tuple[BalanceDirection, Decimal]:
    """返回 (方向, 正数余额)。"""
    net = to_money(net_debit)
    if net > ZERO_MONEY:
        return "借", net
    if net < ZERO_MONEY:
        return "贷", -net
    return "平", ZERO_MONEY


def validate_period_range(period_from: str, period_to: str) -> tuple[str, str]:
    if not _PERIOD_RE.fullmatch(period_from) or not _PERIOD_RE.fullmatch(period_to):
        raise ValidationAppError("会计期间格式必须为 YYYY-MM", error_code="INVALID_PERIOD")
    if period_from > period_to:
        raise ValidationAppError("起始期间不能晚于截止期间", error_code="INVALID_PERIOD_RANGE")
    return period_from, period_to


def enumerate_periods(period_from: str, period_to: str) -> list[str]:
    """枚举闭区间 [period_from, period_to] 内的全部 YYYY-MM。"""
    validate_period_range(period_from, period_to)
    y, m = (int(p) for p in period_from.split("-"))
    ty, tm = (int(p) for p in period_to.split("-"))
    out: list[str] = []
    while (y, m) <= (ty, tm):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def _effective_open_period(book: Book, period_from: str, period_to: str) -> str:
    """当查询区间跨越账套启用期间时，将期初基准期间收敛为启用期间。"""
    if period_from < book.start_period <= period_to:
        return book.start_period
    return period_from


@dataclass(slots=True)
class AccountTree:
    """基于 parent_id 构建的科目树索引（绝不依赖编码前缀猜测层级）。"""

    accounts: list[Account]
    leaf_accounts: list[Account]
    by_id: dict[uuid.UUID, Account]
    by_code: dict[str, Account]
    children_by_parent: dict[uuid.UUID | None, list[Account]]
    leaf_descendants_by_id: dict[uuid.UUID, list[uuid.UUID]]
    root_code_by_id: dict[uuid.UUID, str]

    def subtree_leaf_ids(self, account_id: uuid.UUID) -> list[uuid.UUID]:
        return self.leaf_descendants_by_id.get(account_id, [])

    def subtree_all_ids(self, account_id: uuid.UUID) -> list[uuid.UUID]:
        result: list[uuid.UUID] = []
        stack = [account_id]
        while stack:
            cur = stack.pop()
            result.append(cur)
            for child in self.children_by_parent.get(cur, ()):
                stack.append(child.id)
        return result


def build_account_tree(accounts: Sequence[Account]) -> AccountTree:
    sorted_accts = sorted(accounts, key=lambda a: a.code)
    by_id = {a.id: a for a in sorted_accts}
    by_code = {a.code: a for a in sorted_accts}
    children_by_parent: dict[uuid.UUID | None, list[Account]] = {}
    for a in sorted_accts:
        pid = a.parent_id if a.parent_id in by_id else None
        children_by_parent.setdefault(pid, []).append(a)
    for children in children_by_parent.values():
        children.sort(key=lambda a: a.code)

    leaf_accounts = [a for a in sorted_accts if not children_by_parent.get(a.id)]
    leaf_desc_cache: dict[uuid.UUID, list[uuid.UUID]] = {}

    def collect_leaves(acct_id: uuid.UUID) -> list[uuid.UUID]:
        if acct_id in leaf_desc_cache:
            return leaf_desc_cache[acct_id]
        children = children_by_parent.get(acct_id)
        if not children:
            res = [acct_id]
        else:
            res = []
            for ch in children:
                res.extend(collect_leaves(ch.id))
        leaf_desc_cache[acct_id] = res
        return res

    root_code_by_id: dict[uuid.UUID, str] = {}
    for a in sorted_accts:
        collect_leaves(a.id)
        cur = a
        seen: set[uuid.UUID] = set()
        while cur.parent_id is not None and cur.parent_id in by_id and cur.id not in seen:
            seen.add(cur.id)
            cur = by_id[cur.parent_id]
        root_code_by_id[a.id] = cur.code

    return AccountTree(
        accounts=sorted_accts,
        leaf_accounts=leaf_accounts,
        by_id=by_id,
        by_code=by_code,
        children_by_parent=children_by_parent,
        leaf_descendants_by_id=leaf_desc_cache,
        root_code_by_id=root_code_by_id,
    )


async def load_account_tree(db: AsyncSession, book: Book) -> AccountTree:
    rows = (
        await db.execute(
            select(Account)
            .where(Account.book_id == book.id)
            .order_by(Account.code.asc())
        )
    ).scalars().all()
    return build_account_tree(rows)


async def load_aux_item_map(
    db: AsyncSession,
    book_id: uuid.UUID,
    aux_dicts: Iterable[dict[str, Any]],
) -> dict[uuid.UUID, AuxiliaryItem]:
    ids: set[uuid.UUID] = set()
    for d in aux_dicts:
        for val in (d or {}).values():
            try:
                ids.add(uuid.UUID(str(val)))
            except ValueError:
                continue
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(AuxiliaryItem).where(
                AuxiliaryItem.book_id == book_id,
                AuxiliaryItem.id.in_(list(ids)),
            )
        )
    ).scalars().all()
    return {r.id: r for r in rows}


def format_aux_display(
    aux_items: dict[str, Any] | None,
    aux_map: dict[uuid.UUID, AuxiliaryItem],
) -> list[VoucherAuxDisplay]:
    if not aux_items:
        return []
    out: list[VoucherAuxDisplay] = []
    for k, v in aux_items.items():
        try:
            item_id = uuid.UUID(str(v))
        except ValueError:
            continue
        item = aux_map.get(item_id)
        out.append(
            VoucherAuxDisplay(
                aux_type=k,
                id=str(item_id),
                code=item.code if item else "",
                name=item.name if item else str(v),
            )
        )
    return out


async def _load_leaf_summary_balances(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    period_from: str,
    period_to: str,
    effective_from: str | None = None,
) -> tuple[
    dict[uuid.UUID, Decimal],
    dict[uuid.UUID, tuple[Decimal, Decimal]],
    dict[uuid.UUID, tuple[Decimal, Decimal]],
]:
    """加载科目级 (aux_hash='') 期初净借额、区间借贷发生额、期末本年累计借贷额。"""
    open_anchor = effective_from or period_from
    year_start = f"{period_to[:4]}-01"
    rows = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book_id,
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.period <= period_to,
            )
            .order_by(PeriodAccountBalance.period.asc())
        )
    ).scalars().all()

    open_exact: dict[uuid.UUID, Decimal] = {}
    open_fallback: dict[uuid.UUID, Decimal] = {}
    period_mov: dict[uuid.UUID, list[Decimal]] = {}
    ytd_latest: dict[uuid.UUID, tuple[Decimal, Decimal]] = {}

    for r in rows:
        if r.period == open_anchor:
            open_exact[r.account_id] = to_money(r.opening_debit) - to_money(r.opening_credit)
        elif r.period < open_anchor:
            open_fallback[r.account_id] = to_money(r.ending_debit) - to_money(r.ending_credit)

        if period_from <= r.period <= period_to:
            bucket = period_mov.setdefault(r.account_id, [ZERO_MONEY, ZERO_MONEY])
            bucket[0] += to_money(r.period_debit)
            bucket[1] += to_money(r.period_credit)

        if year_start <= r.period <= period_to:
            ytd_latest[r.account_id] = (to_money(r.ytd_debit), to_money(r.ytd_credit))

    opening_map: dict[uuid.UUID, Decimal] = {}
    all_ids = set(open_exact) | set(open_fallback) | set(period_mov) | set(ytd_latest)
    for aid in all_ids:
        if aid in open_exact:
            opening_map[aid] = open_exact[aid]
        else:
            opening_map[aid] = open_fallback.get(aid, ZERO_MONEY)

    mov_map = {aid: (vals[0], vals[1]) for aid, vals in period_mov.items()}
    return opening_map, mov_map, ytd_latest


# ---------------- 1. 序时账 ----------------


async def query_chronological_ledger(
    db: AsyncSession,
    *,
    book: Book,
    period_from: str,
    period_to: str,
    include_unposted: bool = False,
    account_code: str | None = None,
    voucher_word: str | None = None,
    keyword: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> ChronologicalLedgerResponse:
    validate_period_range(period_from, period_to)
    tree = await load_account_tree(db, book)

    conditions = [
        Voucher.book_id == book.id,
        Voucher.period >= period_from,
        Voucher.period <= period_to,
    ]
    if not include_unposted:
        conditions.append(Voucher.status == VoucherStatus.POSTED.value)
    if voucher_word:
        conditions.append(Voucher.voucher_word == voucher_word)
    if account_code:
        acct = tree.by_code.get(account_code.strip())
        if acct is None:
            return ChronologicalLedgerResponse(
                period_from=period_from,
                period_to=period_to,
                include_unposted=include_unposted,
                total=0,
                limit=limit,
                offset=offset,
                sum_debit="0.00",
                sum_credit="0.00",
                items=[],
            )
        target_ids = tree.subtree_leaf_ids(acct.id)
        conditions.append(VoucherLine.account_id.in_(target_ids))
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        conditions.append(
            or_(
                VoucherLine.summary.ilike(kw),
                Voucher.summary.ilike(kw),
                Account.code.ilike(kw),
                Account.name.ilike(kw),
            )
        )

    agg_row = (
        await db.execute(
            select(
                func.count(VoucherLine.id),
                func.coalesce(func.sum(VoucherLine.debit_amount), ZERO_MONEY),
                func.coalesce(func.sum(VoucherLine.credit_amount), ZERO_MONEY),
            )
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .join(Account, VoucherLine.account_id == Account.id)
            .where(*conditions)
        )
    ).one()
    total = int(agg_row[0])
    sum_dr = to_money(agg_row[1])
    sum_cr = to_money(agg_row[2])

    joined = (
        await db.execute(
            select(VoucherLine, Voucher, Account)
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .join(Account, VoucherLine.account_id == Account.id)
            .where(*conditions)
            .order_by(
                Voucher.voucher_date.asc(),
                Voucher.period.asc(),
                Voucher.voucher_word.asc(),
                Voucher.voucher_no.asc(),
                VoucherLine.line_no.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
    ).all()

    aux_map = await load_aux_item_map(db, book.id, [ln.aux_items for ln, _v, _a in joined])
    items: list[ChronologicalLedgerRow] = []
    for ln, v, acct in joined:
        items.append(
            ChronologicalLedgerRow(
                voucher_id=v.id,
                line_id=ln.id,
                period=v.period,
                voucher_date=v.voucher_date,
                voucher_word=v.voucher_word,
                voucher_no=v.voucher_no,
                voucher_no_display=format_voucher_no(v.voucher_word, v.voucher_no),
                line_no=ln.line_no,
                status=v.status,
                source_type=v.source_type,
                account_id=acct.id,
                account_code=acct.code,
                account_name=acct.name,
                summary=ln.summary or v.summary,
                aux_display=format_aux_display(ln.aux_items, aux_map),
                debit_amount=fmt_money(ln.debit_amount),
                credit_amount=fmt_money(ln.credit_amount),
            )
        )

    return ChronologicalLedgerResponse(
        period_from=period_from,
        period_to=period_to,
        include_unposted=include_unposted,
        total=total,
        limit=limit,
        offset=offset,
        sum_debit=fmt_money(sum_dr),
        sum_credit=fmt_money(sum_cr),
        items=items,
    )


# ---------------- 2. 科目余额表 ----------------


async def query_trial_balance_ledger(
    db: AsyncSession,
    *,
    book: Book,
    period_from: str,
    period_to: str,
    level_max: int | None = None,
    category: str | None = None,
    account_codes: list[str] | None = None,
    show_zero: bool = False,
) -> TrialBalanceLedgerResponse:
    validate_period_range(period_from, period_to)
    tree = await load_account_tree(db, book)
    effective_from = _effective_open_period(book, period_from, period_to)
    opening_map, mov_map, ytd_map = await _load_leaf_summary_balances(
        db,
        book_id=book.id,
        period_from=period_from,
        period_to=period_to,
        effective_from=effective_from,
    )

    # 先确定每个末级科目的原始数值
    leaf_stats: dict[uuid.UUID, tuple[Decimal, Decimal, Decimal, Decimal, Decimal, Decimal]] = {}
    for leaf in tree.leaf_accounts:
        open_net = opening_map.get(leaf.id, ZERO_MONEY)
        per_dr, per_cr = mov_map.get(leaf.id, (ZERO_MONEY, ZERO_MONEY))
        end_net = open_net + per_dr - per_cr
        ytd_dr, ytd_cr = ytd_map.get(leaf.id, (ZERO_MONEY, ZERO_MONEY))
        leaf_stats[leaf.id] = (open_net, per_dr, per_cr, end_net, ytd_dr, ytd_cr)

    # 若指定 account_codes，匹配这些科目及其全部子孙科目（用于报表穿透）
    allowed_ids: set[uuid.UUID] | None = None
    total_leaf_ids: set[uuid.UUID]
    if account_codes:
        allowed_ids = set()
        total_leaf_ids = set()
        for raw_code in account_codes:
            acct = tree.by_code.get(raw_code.strip())
            if acct is not None:
                allowed_ids.update(tree.subtree_all_ids(acct.id))
                total_leaf_ids.update(tree.subtree_leaf_ids(acct.id))
    else:
        total_leaf_ids = {a.id for a in tree.leaf_accounts}

    rows: list[TrialBalanceLedgerRow] = []
    for acct in tree.accounts:
        if allowed_ids is not None and acct.id not in allowed_ids:
            continue
        if level_max is not None and acct.level > level_max:
            continue
        if category and acct.category != category:
            continue

        desc_leaves = tree.subtree_leaf_ids(acct.id)
        open_net = ZERO_MONEY
        per_dr = ZERO_MONEY
        per_cr = ZERO_MONEY
        end_net = ZERO_MONEY
        ytd_dr = ZERO_MONEY
        ytd_cr = ZERO_MONEY
        for lid in desc_leaves:
            o_net, p_dr, p_cr, e_net, y_dr, y_cr = leaf_stats.get(
                lid, (ZERO_MONEY,) * 6
            )
            open_net += o_net
            per_dr += p_dr
            per_cr += p_cr
            end_net += e_net
            ytd_dr += y_dr
            ytd_cr += y_cr

        is_all_zero = (
            open_net == ZERO_MONEY
            and per_dr == ZERO_MONEY
            and per_cr == ZERO_MONEY
            and end_net == ZERO_MONEY
            and ytd_dr == ZERO_MONEY
            and ytd_cr == ZERO_MONEY
        )
        if not show_zero and is_all_zero and allowed_ids is None:
            continue

        o_dr, o_cr = split_signed_net(open_net)
        e_dr, e_cr = split_signed_net(end_net)
        rows.append(
            TrialBalanceLedgerRow(
                account_id=acct.id,
                code=acct.code,
                name=acct.name,
                parent_id=acct.parent_id,
                level=acct.level,
                category=acct.category,
                normal_balance=acct.normal_balance,
                is_leaf=acct.is_leaf,
                opening_debit=fmt_money(o_dr),
                opening_credit=fmt_money(o_cr),
                period_debit=fmt_money(per_dr),
                period_credit=fmt_money(per_cr),
                ending_debit=fmt_money(e_dr),
                ending_credit=fmt_money(e_cr),
                ytd_debit=fmt_money(ytd_dr),
                ytd_credit=fmt_money(ytd_cr),
            )
        )

    # 仅累加末级科目计算总计，彻底杜绝父子科目重复相加
    tot_open_dr = ZERO_MONEY
    tot_open_cr = ZERO_MONEY
    tot_per_dr = ZERO_MONEY
    tot_per_cr = ZERO_MONEY
    tot_end_dr = ZERO_MONEY
    tot_end_cr = ZERO_MONEY
    tot_ytd_dr = ZERO_MONEY
    tot_ytd_cr = ZERO_MONEY
    for lid in total_leaf_ids:
        acct = tree.by_id[lid]
        if category and acct.category != category:
            continue
        o_net, p_dr, p_cr, e_net, y_dr, y_cr = leaf_stats.get(lid, (ZERO_MONEY,) * 6)
        o_dr, o_cr = split_signed_net(o_net)
        e_dr, e_cr = split_signed_net(e_net)
        tot_open_dr += o_dr
        tot_open_cr += o_cr
        tot_per_dr += p_dr
        tot_per_cr += p_cr
        tot_end_dr += e_dr
        tot_end_cr += e_cr
        tot_ytd_dr += y_dr
        tot_ytd_cr += y_cr

    return TrialBalanceLedgerResponse(
        period_from=period_from,
        period_to=period_to,
        total_opening_debit=fmt_money(tot_open_dr),
        total_opening_credit=fmt_money(tot_open_cr),
        total_period_debit=fmt_money(tot_per_dr),
        total_period_credit=fmt_money(tot_per_cr),
        total_ending_debit=fmt_money(tot_end_dr),
        total_ending_credit=fmt_money(tot_end_cr),
        total_ytd_debit=fmt_money(tot_ytd_dr),
        total_ytd_credit=fmt_money(tot_ytd_cr),
        is_opening_balanced=tot_open_dr == tot_open_cr,
        is_period_balanced=tot_per_dr == tot_per_cr,
        is_ending_balanced=tot_end_dr == tot_end_cr,
        rows=rows,
    )


# ---------------- 3. 总账 ----------------


async def query_general_ledger(
    db: AsyncSession,
    *,
    book: Book,
    period_from: str,
    period_to: str,
    account_code: str | None = None,
    show_zero: bool = False,
) -> GeneralLedgerResponse:
    validate_period_range(period_from, period_to)
    tree = await load_account_tree(db, book)

    # 确定区间内需要展示的期间列表（优先覆盖已有期间或余额记录的月份）
    fp_periods = set(
        (
            await db.execute(
                select(FiscalPeriod.period).where(
                    FiscalPeriod.book_id == book.id,
                    FiscalPeriod.period >= period_from,
                    FiscalPeriod.period <= period_to,
                )
            )
        ).scalars().all()
    )
    bal_rows = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.period <= period_to,
            )
            .order_by(PeriodAccountBalance.period.asc())
        )
    ).scalars().all()
    for b in bal_rows:
        if period_from <= b.period <= period_to:
            fp_periods.add(b.period)

    all_range_periods = enumerate_periods(period_from, period_to)
    target_periods = sorted(fp_periods) if fp_periods else all_range_periods

    if account_code:
        selected = tree.by_code.get(account_code.strip())
        target_accounts = [selected] if selected is not None else []
    else:
        target_accounts = [a for a in tree.accounts if a.level == 1]

    by_acct_period: dict[tuple[uuid.UUID, str], PeriodAccountBalance] = {
        (b.account_id, b.period): b for b in bal_rows
    }
    latest_before: dict[uuid.UUID, Decimal] = {}
    for b in bal_rows:
        if b.period < period_from:
            latest_before[b.account_id] = to_money(b.ending_debit) - to_money(b.ending_credit)

    blocks: list[GeneralLedgerAccountBlock] = []
    for acct in target_accounts:
        leaf_ids = tree.subtree_leaf_ids(acct.id)
        # 计算起始期初净借额
        open_net = ZERO_MONEY
        for lid in leaf_ids:
            row_start = by_acct_period.get((lid, target_periods[0]))
            if row_start is not None:
                open_net += to_money(row_start.opening_debit) - to_money(row_start.opening_credit)
            else:
                open_net += latest_before.get(lid, ZERO_MONEY)

        running_net = open_net
        open_dir, open_abs = balance_dir_abs(open_net)
        gl_rows: list[GeneralLedgerRow] = [
            GeneralLedgerRow(
                row_type="OPENING",
                period=target_periods[0],
                label="期初余额",
                debit_amount="0.00",
                credit_amount="0.00",
                direction=open_dir,
                balance=fmt_money(open_abs),
            )
        ]

        has_activity = open_net != ZERO_MONEY
        ytd_by_year_dr: dict[str, Decimal] = {}
        ytd_by_year_cr: dict[str, Decimal] = {}

        # 若起始期间不是 1 月，预先读取当年起始前已发生的 YTD
        first_year = target_periods[0][:4]
        for lid in leaf_ids:
            row_start = by_acct_period.get((lid, target_periods[0]))
            if row_start is not None:
                pre_dr = to_money(row_start.ytd_debit) - to_money(row_start.period_debit)
                pre_cr = to_money(row_start.ytd_credit) - to_money(row_start.period_credit)
                ytd_by_year_dr[first_year] = ytd_by_year_dr.get(first_year, ZERO_MONEY) + pre_dr
                ytd_by_year_cr[first_year] = ytd_by_year_cr.get(first_year, ZERO_MONEY) + pre_cr
            else:
                prev_same_year = [
                    b
                    for b in bal_rows
                    if b.account_id == lid
                    and b.period.startswith(first_year)
                    and b.period < target_periods[0]
                ]
                if prev_same_year:
                    last_b = prev_same_year[-1]
                    ytd_by_year_dr[first_year] = ytd_by_year_dr.get(
                        first_year, ZERO_MONEY
                    ) + to_money(last_b.ytd_debit)
                    ytd_by_year_cr[first_year] = ytd_by_year_cr.get(
                        first_year, ZERO_MONEY
                    ) + to_money(last_b.ytd_credit)

        for per in target_periods:
            yr = per[:4]
            per_dr = ZERO_MONEY
            per_cr = ZERO_MONEY
            for lid in leaf_ids:
                b = by_acct_period.get((lid, per))
                if b is not None:
                    per_dr += to_money(b.period_debit)
                    per_cr += to_money(b.period_credit)
            if per_dr != ZERO_MONEY or per_cr != ZERO_MONEY:
                has_activity = True
            running_net = running_net + per_dr - per_cr
            ytd_by_year_dr[yr] = ytd_by_year_dr.get(yr, ZERO_MONEY) + per_dr
            ytd_by_year_cr[yr] = ytd_by_year_cr.get(yr, ZERO_MONEY) + per_cr
            cur_dir, cur_abs = balance_dir_abs(running_net)

            gl_rows.append(
                GeneralLedgerRow(
                    row_type="PERIOD_SUBTOTAL",
                    period=per,
                    label=f"{per} 本期合计",
                    debit_amount=fmt_money(per_dr),
                    credit_amount=fmt_money(per_cr),
                    direction=cur_dir,
                    balance=fmt_money(cur_abs),
                )
            )
            gl_rows.append(
                GeneralLedgerRow(
                    row_type="YTD_SUBTOTAL",
                    period=per,
                    label=f"{yr} 本年累计",
                    debit_amount=fmt_money(ytd_by_year_dr[yr]),
                    credit_amount=fmt_money(ytd_by_year_cr[yr]),
                    direction=cur_dir,
                    balance=fmt_money(cur_abs),
                )
            )

        if not show_zero and not has_activity and account_code is None:
            continue

        blocks.append(
            GeneralLedgerAccountBlock(
                account_id=acct.id,
                code=acct.code,
                name=acct.name,
                category=acct.category,
                normal_balance=acct.normal_balance,
                rows=gl_rows,
            )
        )

    return GeneralLedgerResponse(
        period_from=period_from,
        period_to=period_to,
        accounts=blocks,
    )


# ---------------- 4. 明细账 & 辅助明细账 ----------------


def _matches_aux_snapshot(
    snapshot: dict[str, Any] | None,
    aux_type: str,
    aux_item_id: uuid.UUID,
) -> bool:
    if not snapshot:
        return False
    entry = snapshot.get(aux_type)
    if not isinstance(entry, dict):
        return False
    return str(entry.get("id", "")) == str(aux_item_id)


def _matches_aux_items(
    aux_items: dict[str, Any] | None,
    aux_type: str,
    aux_item_id: uuid.UUID,
) -> bool:
    if not aux_items:
        return False
    return str(aux_items.get(aux_type, "")) == str(aux_item_id)


async def query_subsidiary_ledger(
    db: AsyncSession,
    *,
    book: Book,
    period_from: str,
    period_to: str,
    account_id: uuid.UUID | None = None,
    account_code: str | None = None,
    aux_type: str | None = None,
    aux_item_id: uuid.UUID | None = None,
) -> SubsidiaryLedgerResponse:
    validate_period_range(period_from, period_to)
    tree = await load_account_tree(db, book)

    target_acct: Account | None = None
    if account_id is not None:
        target_acct = tree.by_id.get(account_id)
        if target_acct is None:
            raise NotFoundAppError("会计科目不存在", error_code="ACCOUNT_NOT_FOUND")
    elif account_code:
        target_acct = tree.by_code.get(account_code.strip())
        if target_acct is None:
            raise NotFoundAppError(
                f"会计科目 {account_code} 不存在", error_code="ACCOUNT_NOT_FOUND"
            )

    if target_acct is None and (not aux_type or not aux_item_id):
        raise ValidationAppError(
            "查询明细账需指定科目，或同时指定辅助核算维度与档案",
            error_code="SUBSIDIARY_FILTER_REQUIRED",
        )

    aux_item_name: str | None = None
    if aux_type and aux_item_id:
        aux_obj = (
            await db.execute(
                select(AuxiliaryItem).where(
                    AuxiliaryItem.book_id == book.id,
                    AuxiliaryItem.id == aux_item_id,
                )
            )
        ).scalar_one_or_none()
        if aux_obj is not None:
            aux_item_name = f"{aux_obj.code} {aux_obj.name}"

    if target_acct is not None:
        target_leaf_ids = tree.subtree_leaf_ids(target_acct.id)
        resp_acct_id: uuid.UUID | None = target_acct.id
        resp_code = target_acct.code
        resp_name = target_acct.name
        normal_balance = target_acct.normal_balance
        is_leaf = target_acct.is_leaf
    else:
        target_leaf_ids = [a.id for a in tree.leaf_accounts]
        resp_acct_id = None
        resp_code = "ALL"
        resp_name = f"全部关联科目（{aux_item_name or ''}）"
        normal_balance = "DEBIT"
        is_leaf = False

    # 计算期初余额及当年起始前累计发生额
    effective_from = _effective_open_period(book, period_from, period_to)
    year_start = f"{effective_from[:4]}-01"
    bal_stmt = (
        select(PeriodAccountBalance)
        .where(
            PeriodAccountBalance.book_id == book.id,
            PeriodAccountBalance.account_id.in_(target_leaf_ids),
            PeriodAccountBalance.period <= effective_from,
        )
        .order_by(PeriodAccountBalance.period.asc())
    )
    if aux_type and aux_item_id:
        bal_stmt = bal_stmt.where(PeriodAccountBalance.aux_hash != "")
    else:
        bal_stmt = bal_stmt.where(PeriodAccountBalance.aux_hash == "")
    bal_rows = (await db.execute(bal_stmt)).scalars().all()
    if aux_type and aux_item_id:
        bal_rows = [
            b for b in bal_rows if _matches_aux_snapshot(b.aux_snapshot, aux_type, aux_item_id)
        ]

    # 按 (account_id, aux_hash) 归集精确期初或最近前期期末
    open_exact_by_key: dict[tuple[uuid.UUID, str], Decimal] = {}
    open_fallback_by_key: dict[tuple[uuid.UUID, str], Decimal] = {}
    pre_ytd_by_key: dict[tuple[uuid.UUID, str], tuple[Decimal, Decimal]] = {}
    for b in bal_rows:
        key = (b.account_id, b.aux_hash)
        if b.period == effective_from:
            open_exact_by_key[key] = to_money(b.opening_debit) - to_money(b.opening_credit)
            pre_ytd_by_key[key] = (
                to_money(b.ytd_debit) - to_money(b.period_debit),
                to_money(b.ytd_credit) - to_money(b.period_credit),
            )
        elif b.period < effective_from:
            open_fallback_by_key[key] = to_money(b.ending_debit) - to_money(b.ending_credit)
            if b.period >= year_start:
                pre_ytd_by_key[key] = (to_money(b.ytd_debit), to_money(b.ytd_credit))

    all_keys = set(open_exact_by_key) | set(open_fallback_by_key)
    opening_net = ZERO_MONEY
    for key in all_keys:
        opening_net += (
            open_exact_by_key[key] if key in open_exact_by_key else open_fallback_by_key[key]
        )
    pre_ytd_dr = sum((v[0] for v in pre_ytd_by_key.values()), ZERO_MONEY)
    pre_ytd_cr = sum((v[1] for v in pre_ytd_by_key.values()), ZERO_MONEY)

    # 拉取区间内全部已过账分录
    joined = (
        await db.execute(
            select(VoucherLine, Voucher, Account)
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .join(Account, VoucherLine.account_id == Account.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.period >= period_from,
                Voucher.period <= period_to,
                VoucherLine.account_id.in_(target_leaf_ids),
            )
            .order_by(
                Voucher.voucher_date.asc(),
                Voucher.period.asc(),
                Voucher.voucher_word.asc(),
                Voucher.voucher_no.asc(),
                VoucherLine.line_no.asc(),
            )
        )
    ).all()
    if aux_type and aux_item_id:
        joined = [
            (ln, v, a)
            for ln, v, a in joined
            if _matches_aux_items(ln.aux_items, aux_type, aux_item_id)
        ]

    aux_map = await load_aux_item_map(db, book.id, [ln.aux_items for ln, _v, _a in joined])

    open_dir, open_abs = balance_dir_abs(opening_net)
    rows: list[SubsidiaryLedgerRow] = [
        SubsidiaryLedgerRow(
            row_type="OPENING",
            period=period_from,
            summary="期初余额",
            debit_amount="0.00",
            credit_amount="0.00",
            direction=open_dir,
            balance=fmt_money(open_abs),
        )
    ]

    lines_by_period: dict[str, list[tuple[VoucherLine, Voucher, Account]]] = {}
    for ln, v, a in joined:
        lines_by_period.setdefault(v.period, []).append((ln, v, a))

    running_net = opening_net
    total_dr = ZERO_MONEY
    total_cr = ZERO_MONEY
    first_year = period_from[:4]
    ytd_dr_map: dict[str, Decimal] = {first_year: pre_ytd_dr}
    ytd_cr_map: dict[str, Decimal] = {first_year: pre_ytd_cr}

    active_periods = sorted(set(lines_by_period) | {period_to})
    for per in active_periods:
        yr = per[:4]
        per_dr = ZERO_MONEY
        per_cr = ZERO_MONEY
        for ln, v, a in lines_by_period.get(per, ()):
            dr = to_money(ln.debit_amount)
            cr = to_money(ln.credit_amount)
            per_dr += dr
            per_cr += cr
            total_dr += dr
            total_cr += cr
            running_net = running_net + dr - cr
            cur_dir, cur_abs = balance_dir_abs(running_net)
            rows.append(
                SubsidiaryLedgerRow(
                    row_type="ENTRY",
                    period=v.period,
                    voucher_id=v.id,
                    voucher_date=v.voucher_date,
                    voucher_no_display=format_voucher_no(v.voucher_word, v.voucher_no),
                    source_type=v.source_type,
                    account_code=a.code,
                    account_name=a.name,
                    summary=ln.summary or v.summary,
                    aux_display=format_aux_display(ln.aux_items, aux_map),
                    debit_amount=fmt_money(dr),
                    credit_amount=fmt_money(cr),
                    direction=cur_dir,
                    balance=fmt_money(cur_abs),
                )
            )
        ytd_dr_map[yr] = ytd_dr_map.get(yr, ZERO_MONEY) + per_dr
        ytd_cr_map[yr] = ytd_cr_map.get(yr, ZERO_MONEY) + per_cr
        sub_dir, sub_abs = balance_dir_abs(running_net)
        rows.append(
            SubsidiaryLedgerRow(
                row_type="PERIOD_SUBTOTAL",
                period=per,
                summary=f"{per} 本期合计",
                debit_amount=fmt_money(per_dr),
                credit_amount=fmt_money(per_cr),
                direction=sub_dir,
                balance=fmt_money(sub_abs),
            )
        )
        rows.append(
            SubsidiaryLedgerRow(
                row_type="YTD_SUBTOTAL",
                period=per,
                summary=f"{yr} 本年累计",
                debit_amount=fmt_money(ytd_dr_map[yr]),
                credit_amount=fmt_money(ytd_cr_map[yr]),
                direction=sub_dir,
                balance=fmt_money(sub_abs),
            )
        )

    end_dir, end_abs = balance_dir_abs(running_net)
    return SubsidiaryLedgerResponse(
        account_id=resp_acct_id,
        account_code=resp_code,
        account_name=resp_name,
        normal_balance=normal_balance,
        is_leaf=is_leaf,
        period_from=period_from,
        period_to=period_to,
        aux_type=aux_type,
        aux_item_id=aux_item_id,
        aux_item_name=aux_item_name,
        opening_direction=open_dir,
        opening_balance=fmt_money(open_abs),
        total_debit=fmt_money(total_dr),
        total_credit=fmt_money(total_cr),
        ending_direction=end_dir,
        ending_balance=fmt_money(end_abs),
        rows=rows,
    )


# ---------------- 5. 多栏账 ----------------


async def query_multi_column_ledger(
    db: AsyncSession,
    *,
    book: Book,
    period_from: str,
    period_to: str,
    account_id: uuid.UUID | None = None,
    account_code: str | None = None,
    show_all_columns: bool = False,
) -> MultiColumnLedgerResponse:
    validate_period_range(period_from, period_to)
    tree = await load_account_tree(db, book)

    available_parents = [
        MultiColumnParentOption(
            id=a.id,
            code=a.code,
            name=a.name,
            normal_balance=a.normal_balance,
        )
        for a in tree.accounts
        if tree.children_by_parent.get(a.id)
    ]
    if not available_parents:
        raise NotFoundAppError(
            "当前账套不存在带明细子科目的父级科目", error_code="NO_PARENT_ACCOUNT"
        )

    parent: Account | None = None
    if account_id is not None:
        parent = tree.by_id.get(account_id)
    elif account_code:
        parent = tree.by_code.get(account_code.strip())
    else:
        for code in _PREFERRED_MULTI_COL_CODES:
            candidate = tree.by_code.get(code)
            if candidate is not None and tree.children_by_parent.get(candidate.id):
                parent = candidate
                break
        if parent is None:
            parent = tree.by_id[available_parents[0].id]

    if parent is None or not tree.children_by_parent.get(parent.id):
        raise NotFoundAppError(
            "所选科目无下级明细科目，无法生成多栏账", error_code="NO_CHILD_ACCOUNTS"
        )

    direct_children = tree.children_by_parent[parent.id]
    leaf_to_col: dict[uuid.UUID, str] = {}
    all_target_leaves: list[uuid.UUID] = []
    for ch in direct_children:
        for lid in tree.subtree_leaf_ids(ch.id):
            leaf_to_col[lid] = ch.code
            all_target_leaves.append(lid)

    is_debit_normal = parent.normal_balance == "DEBIT"

    def _signed(dr: Decimal, cr: Decimal) -> Decimal:
        return (dr - cr) if is_debit_normal else (cr - dr)

    # 读取期初与区间发生额
    effective_from = _effective_open_period(book, period_from, period_to)
    opening_map, mov_map, _ytd_map = await _load_leaf_summary_balances(
        db,
        book_id=book.id,
        period_from=period_from,
        period_to=period_to,
        effective_from=effective_from,
    )
    open_by_col: dict[str, Decimal] = {ch.code: ZERO_MONEY for ch in direct_children}
    active_cols: set[str] = set()
    opening_net = ZERO_MONEY
    for lid in all_target_leaves:
        col = leaf_to_col[lid]
        o_net = opening_map.get(lid, ZERO_MONEY)
        opening_net += o_net
        o_signed = o_net if is_debit_normal else -o_net
        open_by_col[col] += o_signed
        p_dr, p_cr = mov_map.get(lid, (ZERO_MONEY, ZERO_MONEY))
        if o_net != ZERO_MONEY or p_dr != ZERO_MONEY or p_cr != ZERO_MONEY:
            active_cols.add(col)

    # 计算起始期之前的同年累计发生额（保证多期与年中查询逐期准确递进）
    first_year = effective_from[:4]
    pre_year_start = f"{first_year}-01"
    pre_bal_rows = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.account_id.in_(all_target_leaves),
                PeriodAccountBalance.period <= effective_from,
            )
            .order_by(PeriodAccountBalance.period.asc())
        )
    ).scalars().all()
    pre_ytd_by_leaf: dict[uuid.UUID, tuple[Decimal, Decimal]] = {}
    for b in pre_bal_rows:
        if b.period == effective_from:
            pre_ytd_by_leaf[b.account_id] = (
                to_money(b.ytd_debit) - to_money(b.period_debit),
                to_money(b.ytd_credit) - to_money(b.period_credit),
            )
        elif b.period >= pre_year_start:
            pre_ytd_by_leaf[b.account_id] = (to_money(b.ytd_debit), to_money(b.ytd_credit))

    pre_ytd_dr = ZERO_MONEY
    pre_ytd_cr = ZERO_MONEY
    pre_ytd_col: dict[str, Decimal] = {ch.code: ZERO_MONEY for ch in direct_children}
    for lid, (p_dr, p_cr) in pre_ytd_by_leaf.items():
        pre_ytd_dr += p_dr
        pre_ytd_cr += p_cr
        col = leaf_to_col[lid]
        pre_ytd_col[col] += _signed(p_dr, p_cr)

    if show_all_columns:
        selected_children = direct_children
    else:
        selected_children = [ch for ch in direct_children if ch.code in active_cols]
        if not selected_children:
            selected_children = direct_children[:8]

    col_metas = [
        MultiColumnMeta(code=ch.code, name=ch.name, account_id=ch.id)
        for ch in selected_children
    ]
    visible_codes = {c.code for c in col_metas}

    # 查询已过账分录
    joined = (
        await db.execute(
            select(VoucherLine, Voucher)
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.period >= period_from,
                Voucher.period <= period_to,
                VoucherLine.account_id.in_(all_target_leaves),
            )
            .order_by(
                Voucher.voucher_date.asc(),
                Voucher.period.asc(),
                Voucher.voucher_word.asc(),
                Voucher.voucher_no.asc(),
                VoucherLine.line_no.asc(),
            )
        )
    ).all()

    open_dir, open_abs = balance_dir_abs(opening_net)
    rows: list[MultiColumnLedgerRow] = [
        MultiColumnLedgerRow(
            row_type="OPENING",
            period=period_from,
            summary="期初余额",
            debit_amount="0.00",
            credit_amount="0.00",
            direction=open_dir,
            balance=fmt_money(open_abs),
            column_amounts={c: fmt_money(open_by_col[c]) for c in visible_codes},
        )
    ]

    lines_by_period: dict[str, list[tuple[VoucherLine, Voucher]]] = {}
    for ln, v in joined:
        lines_by_period.setdefault(v.period, []).append((ln, v))

    running_net = opening_net
    ytd_dr_by_year: dict[str, Decimal] = {first_year: pre_ytd_dr}
    ytd_cr_by_year: dict[str, Decimal] = {first_year: pre_ytd_cr}
    ytd_col_by_year: dict[str, dict[str, Decimal]] = {
        first_year: {c: pre_ytd_col[c] for c in visible_codes}
    }
    for per in sorted(set(lines_by_period) | {period_to}):
        yr = per[:4]
        ytd_col = ytd_col_by_year.setdefault(yr, {c: ZERO_MONEY for c in visible_codes})
        per_dr = ZERO_MONEY
        per_cr = ZERO_MONEY
        per_col: dict[str, Decimal] = {c: ZERO_MONEY for c in visible_codes}
        for ln, v in lines_by_period.get(per, ()):
            dr = to_money(ln.debit_amount)
            cr = to_money(ln.credit_amount)
            per_dr += dr
            per_cr += cr
            running_net = running_net + dr - cr
            col = leaf_to_col[ln.account_id]
            signed_amt = _signed(dr, cr)
            if col in visible_codes:
                per_col[col] += signed_amt
                ytd_col[col] += signed_amt
            cur_dir, cur_abs = balance_dir_abs(running_net)
            rows.append(
                MultiColumnLedgerRow(
                    row_type="ENTRY",
                    period=v.period,
                    voucher_id=v.id,
                    voucher_date=v.voucher_date,
                    voucher_no_display=format_voucher_no(v.voucher_word, v.voucher_no),
                    summary=ln.summary or v.summary,
                    debit_amount=fmt_money(dr),
                    credit_amount=fmt_money(cr),
                    direction=cur_dir,
                    balance=fmt_money(cur_abs),
                    column_amounts={col: fmt_money(signed_amt)} if col in visible_codes else {},
                )
            )
        ytd_dr_by_year[yr] = ytd_dr_by_year.get(yr, ZERO_MONEY) + per_dr
        ytd_cr_by_year[yr] = ytd_cr_by_year.get(yr, ZERO_MONEY) + per_cr
        sub_dir, sub_abs = balance_dir_abs(running_net)
        rows.append(
            MultiColumnLedgerRow(
                row_type="PERIOD_SUBTOTAL",
                period=per,
                summary=f"{per} 本期合计",
                debit_amount=fmt_money(per_dr),
                credit_amount=fmt_money(per_cr),
                direction=sub_dir,
                balance=fmt_money(sub_abs),
                column_amounts={c: fmt_money(per_col[c]) for c in visible_codes},
            )
        )
        rows.append(
            MultiColumnLedgerRow(
                row_type="YTD_SUBTOTAL",
                period=per,
                summary=f"{yr} 本年累计",
                debit_amount=fmt_money(ytd_dr_by_year[yr]),
                credit_amount=fmt_money(ytd_cr_by_year[yr]),
                direction=sub_dir,
                balance=fmt_money(sub_abs),
                column_amounts={c: fmt_money(ytd_col[c]) for c in visible_codes},
            )
        )

    return MultiColumnLedgerResponse(
        account_id=parent.id,
        account_code=parent.code,
        account_name=parent.name,
        normal_balance=parent.normal_balance,
        period_from=period_from,
        period_to=period_to,
        columns=col_metas,
        available_parents=available_parents,
        rows=rows,
    )


# ---------------- 6. 辅助核算余额表 ----------------


async def query_aux_balance_ledger(
    db: AsyncSession,
    *,
    book: Book,
    aux_type: str,
    period_from: str,
    period_to: str,
    account_code: str | None = None,
    aux_item_id: uuid.UUID | None = None,
    show_zero: bool = False,
) -> AuxBalanceLedgerResponse:
    validate_period_range(period_from, period_to)
    tree = await load_account_tree(db, book)

    target_account_ids: set[uuid.UUID] | None = None
    if account_code:
        acct = tree.by_code.get(account_code.strip())
        if acct is None:
            return AuxBalanceLedgerResponse(
                aux_type=aux_type,
                period_from=period_from,
                period_to=period_to,
                total_opening_debit="0.00",
                total_opening_credit="0.00",
                total_period_debit="0.00",
                total_period_credit="0.00",
                total_ending_debit="0.00",
                total_ending_credit="0.00",
                rows=[],
            )
        target_account_ids = set(tree.subtree_leaf_ids(acct.id))

    year_start = f"{period_to[:4]}-01"
    stmt = (
        select(PeriodAccountBalance)
        .where(
            PeriodAccountBalance.book_id == book.id,
            PeriodAccountBalance.aux_hash != "",
            PeriodAccountBalance.period <= period_to,
        )
        .order_by(PeriodAccountBalance.period.asc())
    )
    if target_account_ids is not None:
        stmt = stmt.where(PeriodAccountBalance.account_id.in_(list(target_account_ids)))
    bal_rows = (await db.execute(stmt)).scalars().all()

    # 按 (aux_item_id, account_id, aux_hash) 跟踪精确期初或最近前期期末，再聚合至维度对
    effective_from = _effective_open_period(book, period_from, period_to)
    per_hash_open_exact: dict[tuple[uuid.UUID, uuid.UUID, str], Decimal] = {}
    per_hash_open_fb: dict[tuple[uuid.UUID, uuid.UUID, str], Decimal] = {}
    per_hash_ytd: dict[tuple[uuid.UUID, uuid.UUID, str], tuple[Decimal, Decimal]] = {}
    pair_mov: dict[tuple[uuid.UUID, uuid.UUID], list[Decimal]] = {}
    all_pairs: set[tuple[uuid.UUID, uuid.UUID]] = set()
    hash_keys: set[tuple[uuid.UUID, uuid.UUID, str]] = set()
    snap_meta: dict[uuid.UUID, tuple[str, str]] = {}

    for b in bal_rows:
        entry = (b.aux_snapshot or {}).get(aux_type)
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        try:
            item_uid = uuid.UUID(str(entry["id"]))
        except ValueError:
            continue
        if aux_item_id is not None and item_uid != aux_item_id:
            continue

        snap_meta[item_uid] = (str(entry.get("code") or ""), str(entry.get("name") or ""))
        pair = (item_uid, b.account_id)
        hkey = (item_uid, b.account_id, b.aux_hash)
        all_pairs.add(pair)
        hash_keys.add(hkey)

        if b.period == effective_from:
            per_hash_open_exact[hkey] = to_money(b.opening_debit) - to_money(b.opening_credit)
        elif b.period < effective_from:
            per_hash_open_fb[hkey] = to_money(b.ending_debit) - to_money(b.ending_credit)

        if period_from <= b.period <= period_to:
            mv = pair_mov.setdefault(pair, [ZERO_MONEY, ZERO_MONEY])
            mv[0] += to_money(b.period_debit)
            mv[1] += to_money(b.period_credit)

        if year_start <= b.period <= period_to:
            per_hash_ytd[hkey] = (to_money(b.ytd_debit), to_money(b.ytd_credit))

    pair_open: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = {}
    pair_ytd: dict[tuple[uuid.UUID, uuid.UUID], list[Decimal]] = {}
    for hkey in hash_keys:
        pair = (hkey[0], hkey[1])
        o_net = per_hash_open_exact.get(hkey, per_hash_open_fb.get(hkey, ZERO_MONEY))
        pair_open[pair] = pair_open.get(pair, ZERO_MONEY) + o_net
        y_dr, y_cr = per_hash_ytd.get(hkey, (ZERO_MONEY, ZERO_MONEY))
        yt = pair_ytd.setdefault(pair, [ZERO_MONEY, ZERO_MONEY])
        yt[0] += y_dr
        yt[1] += y_cr

    aux_objs: dict[uuid.UUID, AuxiliaryItem] = {}
    if all_pairs:
        fetched = (
            await db.execute(
                select(AuxiliaryItem).where(
                    AuxiliaryItem.book_id == book.id,
                    AuxiliaryItem.id.in_(list({p[0] for p in all_pairs})),
                )
            )
        ).scalars().all()
        aux_objs = {x.id: x for x in fetched}

    rows: list[AuxBalanceLedgerRow] = []
    tot_o_dr = ZERO_MONEY
    tot_o_cr = ZERO_MONEY
    tot_p_dr = ZERO_MONEY
    tot_p_cr = ZERO_MONEY
    tot_e_dr = ZERO_MONEY
    tot_e_cr = ZERO_MONEY

    def _sort_key(pair: tuple[uuid.UUID, uuid.UUID]) -> tuple[str, str]:
        item = aux_objs.get(pair[0])
        a = tree.by_id.get(pair[1])
        aux_code = item.code if item else snap_meta.get(pair[0], ("", ""))[0]
        acct_code = a.code if a else ""
        return (aux_code, acct_code)

    for item_uid, acct_id in sorted(all_pairs, key=_sort_key):
        acct = tree.by_id.get(acct_id)
        if acct is None:
            continue
        o_net = pair_open.get((item_uid, acct_id), ZERO_MONEY)
        p_dr, p_cr = pair_mov.get((item_uid, acct_id), [ZERO_MONEY, ZERO_MONEY])
        y_dr, y_cr = pair_ytd.get((item_uid, acct_id), [ZERO_MONEY, ZERO_MONEY])
        e_net = o_net + p_dr - p_cr
        if not show_zero and o_net == ZERO_MONEY and p_dr == ZERO_MONEY and p_cr == ZERO_MONEY:
            continue
        o_dr, o_cr = split_signed_net(o_net)
        e_dr, e_cr = split_signed_net(e_net)
        tot_o_dr += o_dr
        tot_o_cr += o_cr
        tot_p_dr += p_dr
        tot_p_cr += p_cr
        tot_e_dr += e_dr
        tot_e_cr += e_cr

        item_obj = aux_objs.get(item_uid)
        fallback_code, fallback_name = snap_meta.get(item_uid, ("", ""))
        rows.append(
            AuxBalanceLedgerRow(
                aux_type=aux_type,
                aux_item_id=item_uid,
                aux_code=item_obj.code if item_obj else fallback_code,
                aux_name=item_obj.name if item_obj else fallback_name,
                account_id=acct.id,
                account_code=acct.code,
                account_name=acct.name,
                normal_balance=acct.normal_balance,
                opening_debit=fmt_money(o_dr),
                opening_credit=fmt_money(o_cr),
                period_debit=fmt_money(p_dr),
                period_credit=fmt_money(p_cr),
                ending_debit=fmt_money(e_dr),
                ending_credit=fmt_money(e_cr),
                ytd_debit=fmt_money(y_dr),
                ytd_credit=fmt_money(y_cr),
            )
        )

    return AuxBalanceLedgerResponse(
        aux_type=aux_type,
        period_from=period_from,
        period_to=period_to,
        total_opening_debit=fmt_money(tot_o_dr),
        total_opening_credit=fmt_money(tot_o_cr),
        total_period_debit=fmt_money(tot_p_dr),
        total_period_credit=fmt_money(tot_p_cr),
        total_ending_debit=fmt_money(tot_e_dr),
        total_ending_credit=fmt_money(tot_e_cr),
        rows=rows,
    )
