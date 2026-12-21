"""公式驱动三大财务报表（资产负债表、利润表、现金流量表）与表间勾稽校验服务。"""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import NotFoundAppError
from finbox.models.book import Book
from finbox.models.ledger import (
    Account,
    PeriodAccountBalance,
    Voucher,
    VoucherLine,
    VoucherSourceType,
    VoucherStatus,
)
from finbox.modules.ledger.voucher_service import format_voucher_no
from finbox.modules.report.formula_engine import (
    FormulaContext,
    evaluate_template_lines,
    extract_cf_buckets,
)
from finbox.modules.report.ledger_books_service import (
    AccountTree,
    enumerate_periods,
    fmt_money,
    load_account_tree,
)
from finbox.modules.report.schemas import (
    BalanceSheetLine,
    BalanceSheetResponse,
    CashFlowDrilldownItem,
    CashFlowDrilldownResponse,
    CashFlowStatementResponse,
    IncomeStatementResponse,
    ReconciliationCheckItem,
    ReportPeriodType,
    ReportReconciliationResponse,
    StatementPeriodLine,
)
from finbox.seeds.loader import ReportTemplateSeed, load_report_templates


def _get_template(standard: str, report_type: str) -> ReportTemplateSeed:
    bundle = load_report_templates()
    for tmpl in bundle.templates:
        if tmpl.standard == standard and tmpl.report_type == report_type:
            return tmpl
    raise NotFoundAppError(
        f"未找到报表模板：{standard} / {report_type}",
        error_code="REPORT_TEMPLATE_NOT_FOUND",
    )


def _period_window(period: str, period_type: ReportPeriodType) -> tuple[list[str], str]:
    year = period[:4]
    month = int(period[5:7])
    if period_type == "MONTH":
        return [period], f"{period} 月报"
    if period_type == "QUARTER":
        q = (month - 1) // 3 + 1
        q_start = f"{year}-{(q - 1) * 3 + 1:02d}"
        return enumerate_periods(q_start, period), f"{year}年第{q}季度（{q_start}~{period}）"
    return enumerate_periods(f"{year}-01", period), f"{year}年累计（{year}-01~{period}）"


def _year_start_for_book(book: Book, period: str) -> str:
    jan = f"{period[:4]}-01"
    if book.start_period[:4] == period[:4] and book.start_period > jan:
        return book.start_period
    return jan


async def _load_balance_snapshots(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    period: str,
    year_start: str,
) -> tuple[dict[uuid.UUID, Decimal], dict[uuid.UUID, Decimal]]:
    """返回 (期末净借额映射, 年初净借额映射)；若目标期间尚无行则取最近前期期末。"""
    rows = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book_id,
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.period <= period,
            )
            .order_by(PeriodAccountBalance.period.asc())
        )
    ).scalars().all()

    ending_map: dict[uuid.UUID, Decimal] = {}
    beg_exact: dict[uuid.UUID, Decimal] = {}
    beg_fallback: dict[uuid.UUID, Decimal] = {}

    for r in rows:
        ending_map[r.account_id] = to_money(r.ending_debit) - to_money(r.ending_credit)
        if r.period == year_start:
            beg_exact[r.account_id] = to_money(r.opening_debit) - to_money(r.opening_credit)
        elif r.period < year_start:
            beg_fallback[r.account_id] = to_money(r.ending_debit) - to_money(r.ending_credit)

    beg_map: dict[uuid.UUID, Decimal] = {}
    for aid in set(beg_exact) | set(beg_fallback):
        beg_map[aid] = beg_exact[aid] if aid in beg_exact else beg_fallback[aid]
    return ending_map, beg_map


def _make_bs_context(tree: AccountTree, net_debit_map: dict[uuid.UUID, Decimal]) -> FormulaContext:
    def _bal(code: str) -> Decimal:
        acct = tree.by_code.get(code)
        if acct is None:
            return ZERO_MONEY
        net_dr = sum(
            (net_debit_map.get(lid, ZERO_MONEY) for lid in tree.subtree_leaf_ids(acct.id)),
            ZERO_MONEY,
        )
        return net_dr if acct.normal_balance == "DEBIT" else -net_dr

    def _unclosed_pnl() -> Decimal:
        pnl_net_dr = sum(
            (
                net_debit_map.get(a.id, ZERO_MONEY)
                for a in tree.leaf_accounts
                if a.category == "PROFIT_LOSS"
            ),
            ZERO_MONEY,
        )
        return -pnl_net_dr

    return FormulaContext(bal=_bal, unclosed_pnl=_unclosed_pnl)


async def generate_balance_sheet(
    db: AsyncSession,
    *,
    book: Book,
    period: str,
    tree: AccountTree | None = None,
) -> BalanceSheetResponse:
    """生成资产负债表（支持未结账期间实时并入 UNCLOSED_PNL() 保证严格平衡）。"""
    acct_tree = tree or await load_account_tree(db, book)
    tmpl = _get_template(book.accounting_standard, "BALANCE_SHEET")
    year_start = _year_start_for_book(book, period)
    end_map, beg_map = await _load_balance_snapshots(
        db, book_id=book.id, period=period, year_start=year_start
    )

    end_ctx = _make_bs_context(acct_tree, end_map)
    beg_ctx = _make_bs_context(acct_tree, beg_map)
    end_vals = evaluate_template_lines(tmpl.lines, end_ctx)
    beg_vals = evaluate_template_lines(tmpl.lines, beg_ctx)

    assets_lines: list[BalanceSheetLine] = []
    le_lines: list[BalanceSheetLine] = []
    assets_end_total = ZERO_MONEY
    assets_beg_total = ZERO_MONEY
    le_end_total = ZERO_MONEY
    le_beg_total = ZERO_MONEY

    for line in tmpl.lines:
        is_total = line.section in {"ASSETS_TOTAL", "LIABILITIES_AND_EQUITY_TOTAL"}
        is_subtotal = is_total or ("合计" in line.label)
        item = BalanceSheetLine(
            line_no=line.line_no,
            section=line.section,
            label=line.label,
            formula=line.formula,
            account_codes=list(line.account_codes),
            ending_amount=fmt_money(end_vals[line.line_no]),
            beginning_amount=fmt_money(beg_vals[line.line_no]),
            is_subtotal=is_subtotal,
            is_total=is_total,
        )
        if line.section.startswith("ASSETS"):
            assets_lines.append(item)
            if line.section == "ASSETS_TOTAL":
                assets_end_total = end_vals[line.line_no]
                assets_beg_total = beg_vals[line.line_no]
        else:
            le_lines.append(item)
            if line.section == "LIABILITIES_AND_EQUITY_TOTAL":
                le_end_total = end_vals[line.line_no]
                le_beg_total = beg_vals[line.line_no]

    end_diff = to_money(assets_end_total - le_end_total)
    beg_diff = to_money(assets_beg_total - le_beg_total)
    return BalanceSheetResponse(
        standard=book.accounting_standard,
        report_name=tmpl.name,
        period=period,
        year_start_period=year_start,
        assets_lines=assets_lines,
        liabilities_equity_lines=le_lines,
        assets_ending_total=fmt_money(assets_end_total),
        liabilities_equity_ending_total=fmt_money(le_end_total),
        assets_beginning_total=fmt_money(assets_beg_total),
        liabilities_equity_beginning_total=fmt_money(le_beg_total),
        ending_diff=fmt_money(end_diff),
        beginning_diff=fmt_money(beg_diff),
        is_ending_balanced=end_diff == ZERO_MONEY,
        is_beginning_balanced=beg_diff == ZERO_MONEY,
        unclosed_pnl_ending=fmt_money(end_ctx.unclosed_pnl()),
    )


async def _load_pre_start_ytd(
    db: AsyncSession,
    *,
    book: Book,
    period: str,
) -> dict[uuid.UUID, tuple[Decimal, Decimal]]:
    """读取启用期间存在年中建账初始累计损益时的启用前 YTD 发生额。"""
    if book.start_period[:4] != period[:4] or book.start_period > period:
        return {}
    rows = (
        await db.execute(
            select(PeriodAccountBalance).where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.period == book.start_period,
                PeriodAccountBalance.aux_hash == "",
            )
        )
    ).scalars().all()
    out: dict[uuid.UUID, tuple[Decimal, Decimal]] = {}
    for r in rows:
        pre_dr = to_money(r.ytd_debit) - to_money(r.period_debit)
        pre_cr = to_money(r.ytd_credit) - to_money(r.period_credit)
        if pre_dr != ZERO_MONEY or pre_cr != ZERO_MONEY:
            out[r.account_id] = (pre_dr, pre_cr)
    return out


async def generate_income_statement(
    db: AsyncSession,
    *,
    book: Book,
    period: str,
    period_type: ReportPeriodType = "MONTH",
    tree: AccountTree | None = None,
) -> IncomeStatementResponse:
    """生成利润表（基于已过账非结转凭证汇总，确保结账后历史月份仍准确还原）。"""
    acct_tree = tree or await load_account_tree(db, book)
    tmpl = _get_template(book.accounting_standard, "INCOME_STATEMENT")
    cur_periods, cur_label = _period_window(period, period_type)
    cur_set = set(cur_periods)
    year_start = f"{period[:4]}-01"

    rows = (
        await db.execute(
            select(
                Voucher.period,
                VoucherLine.account_id,
                VoucherLine.debit_amount,
                VoucherLine.credit_amount,
            )
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.source_type != VoucherSourceType.CLOSING.value,
                Voucher.period >= year_start,
                Voucher.period <= period,
            )
        )
    ).all()

    cur_dr_cr: dict[uuid.UUID, list[Decimal]] = {}
    ytd_dr_cr: dict[uuid.UUID, list[Decimal]] = {}
    for v_period, acct_id, dr_raw, cr_raw in rows:
        dr = to_money(dr_raw)
        cr = to_money(cr_raw)
        yb = ytd_dr_cr.setdefault(acct_id, [ZERO_MONEY, ZERO_MONEY])
        yb[0] += dr
        yb[1] += cr
        if v_period in cur_set:
            cb = cur_dr_cr.setdefault(acct_id, [ZERO_MONEY, ZERO_MONEY])
            cb[0] += dr
            cb[1] += cr

    pre_ytd = await _load_pre_start_ytd(db, book=book, period=period)
    for acct_id, (p_dr, p_cr) in pre_ytd.items():
        yb = ytd_dr_cr.setdefault(acct_id, [ZERO_MONEY, ZERO_MONEY])
        yb[0] += p_dr
        yb[1] += p_cr

    def _make_is_ctx(bucket: dict[uuid.UUID, list[Decimal]]) -> FormulaContext:
        def _sum_side(code: str, debit_minus_credit: bool) -> Decimal:
            acct = acct_tree.by_code.get(code)
            if acct is None:
                return ZERO_MONEY
            total = ZERO_MONEY
            for lid in acct_tree.subtree_leaf_ids(acct.id):
                pair = bucket.get(lid)
                if pair is None:
                    continue
                total += (pair[0] - pair[1]) if debit_minus_credit else (pair[1] - pair[0])
            return total

        return FormulaContext(
            net_debit=lambda code: _sum_side(code, True),
            net_credit=lambda code: _sum_side(code, False),
        )

    cur_vals = evaluate_template_lines(tmpl.lines, _make_is_ctx(cur_dr_cr))
    ytd_vals = evaluate_template_lines(tmpl.lines, _make_is_ctx(ytd_dr_cr))

    lines: list[StatementPeriodLine] = []
    cur_net_profit = ZERO_MONEY
    ytd_net_profit = ZERO_MONEY
    for line in tmpl.lines:
        is_total = "净利润" in line.label
        is_subtotal = line.section == "PROFIT"
        lines.append(
            StatementPeriodLine(
                line_no=line.line_no,
                section=line.section,
                label=line.label,
                formula=line.formula,
                account_codes=list(line.account_codes),
                current_amount=fmt_money(cur_vals[line.line_no]),
                ytd_amount=fmt_money(ytd_vals[line.line_no]),
                is_subtotal=is_subtotal,
                is_total=is_total,
            )
        )
        if is_total:
            cur_net_profit = cur_vals[line.line_no]
            ytd_net_profit = ytd_vals[line.line_no]

    return IncomeStatementResponse(
        standard=book.accounting_standard,
        report_name=tmpl.name,
        period=period,
        period_type=period_type,
        current_period_label=cur_label,
        lines=lines,
        current_net_profit=fmt_money(cur_net_profit),
        ytd_net_profit=fmt_money(ytd_net_profit),
    )


# ---------------- 现金流量表分类器与穿透引擎 ----------------


def classify_cash_flow_line(
    standard: str,
    account_code: str,
    root_code: str,
    impact: Decimal,
    has_capex: bool,
    has_revenue: bool = False,
) -> tuple[str, Decimal]:
    """根据会计准则映射非现金分录至标准现金流项目；impact = credit - debit。

    所有 *_IN_* 桶累加 +impact，所有 *_OUT_* 桶累加 -impact，
    数学上恒保证 SUM(IN) - SUM(OUT) == 现金净变动（0.00 误差）。
    """
    is_ent = standard == "ENTERPRISE"
    if is_ent:
        capex_roots = {"1601", "1604", "1606", "1701", "1801", "1901", "5301"}
        revenue_roots = {"6001", "6051"}
        cost_roots = {"5001", "5101", "5201", "6401", "6402"}
        equity_roots = {"4001", "4002"}
        dividend_codes = {"2232", "410402"}
        tax_expense_roots = {"6403", "6801"}
        payroll_codes = {"660101", "660201", "660209"}
        invest_return_roots = {"1131", "1132", "6111"}
        interest_codes = {"2231", "660301"}
        invest_asset_roots = {"1101", "1511", "1521"}
        borrow_roots = {"2001", "2501"}
        lt_payable_roots = {"2701", "2702"}
    else:
        capex_roots = {"1601", "1604", "1606", "1701", "1801", "4301"}
        revenue_roots = {"5001", "5051"}
        cost_roots = {"4001", "4101", "4401", "5401", "5402"}
        equity_roots = {"3001", "3002"}
        dividend_codes = {"2232", "310402"}
        tax_expense_roots = {"5403", "5801"}
        payroll_codes = {"560101", "560201", "560209"}
        invest_return_roots = {"1131", "1132", "5111"}
        interest_codes = {"2231", "560301"}
        invest_asset_roots = {"1101", "1501", "1511"}
        borrow_roots = {"2001", "2501"}
        lt_payable_roots = {"2701"}

    # 1. 增值税与各项税费
    if account_code in {"22210105", "222115"} and (impact > ZERO_MONEY or has_revenue):
        return "OP_IN_SALES", impact
    if account_code in {"22210101", "222116"}:
        return ("INV_OUT_CAPEX" if has_capex else "OP_OUT_PURCHASE"), -impact
    if root_code == "2221" or root_code in tax_expense_roots:
        if impact > ZERO_MONEY:
            return ("OP_IN_TAX_REFUND" if is_ent else "OP_IN_OTHER"), impact
        return "OP_OUT_TAX", -impact

    # 2. 职工薪酬
    if root_code == "2211" or account_code in payroll_codes:
        return "OP_OUT_PAYROLL", -impact

    # 3. 销售商品、提供劳务收到现金及应收/预收/合同负债
    if root_code in {"1121", "1122", "2203", "2205"} or root_code in revenue_roots:
        return "OP_IN_SALES", impact

    # 4. 购买商品、接受劳务支付现金及应付/预付/存货/成本
    if (
        root_code
        in {
            "1123",
            "1401",
            "1402",
            "1403",
            "1405",
            "1406",
            "1408",
            "1411",
            "2201",
            "2202",
        }
        or root_code in cost_roots
    ):
        return "OP_OUT_PURCHASE", -impact

    # 5. 投资活动：购建/处置长期资产、对外投资、投资收益
    if root_code in capex_roots:
        return ("INV_IN_ASSET", impact) if impact > ZERO_MONEY else ("INV_OUT_CAPEX", -impact)
    if root_code in invest_asset_roots:
        return (
            ("INV_IN_DISPOSAL", impact) if impact > ZERO_MONEY else ("INV_OUT_INVEST", -impact)
        )
    if root_code in invest_return_roots:
        return "INV_IN_RETURN", impact

    # 6. 筹资活动：资本、借款、利息、股利、租赁负债/长期应付款
    if root_code in equity_roots:
        return "FIN_IN_EQUITY", impact
    if root_code in borrow_roots:
        return ("FIN_IN_BORROW", impact) if impact > ZERO_MONEY else ("FIN_OUT_REPAY", -impact)
    if account_code in interest_codes:
        return "FIN_OUT_INTEREST", -impact
    if account_code in dividend_codes:
        return "FIN_OUT_DIVIDEND", -impact
    if root_code in lt_payable_roots:
        if impact > ZERO_MONEY:
            return "FIN_IN_BORROW", impact
        return ("FIN_OUT_OTHER" if is_ent else "FIN_OUT_REPAY"), -impact

    # 7. 其他经营活动兜底（保障与货币资金变动严格 0.00 勾稽）
    return ("OP_IN_OTHER", impact) if impact > ZERO_MONEY else ("OP_OUT_OTHER", -impact)


def _cash_leaf_ids(tree: AccountTree) -> set[uuid.UUID]:
    ids: set[uuid.UUID] = set()
    for a in tree.accounts:
        if a.cash_flow_flag == "CASH":
            ids.update(tree.subtree_leaf_ids(a.id))
    return ids


async def _compute_cash_balances(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    cash_ids: set[uuid.UUID],
    period_start: str,
    period_end: str,
    book_start_period: str,
) -> tuple[Decimal, Decimal]:
    if not cash_ids:
        return ZERO_MONEY, ZERO_MONEY
    effective_start = (
        book_start_period if period_start < book_start_period <= period_end else period_start
    )
    rows = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book_id,
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.account_id.in_(list(cash_ids)),
                PeriodAccountBalance.period <= period_end,
            )
            .order_by(PeriodAccountBalance.period.asc())
        )
    ).scalars().all()

    beg_exact: dict[uuid.UUID, Decimal] = {}
    beg_fb: dict[uuid.UUID, Decimal] = {}
    end_map: dict[uuid.UUID, Decimal] = {}
    for r in rows:
        end_map[r.account_id] = to_money(r.ending_debit) - to_money(r.ending_credit)
        if r.period == effective_start:
            beg_exact[r.account_id] = to_money(r.opening_debit) - to_money(r.opening_credit)
        elif r.period < effective_start:
            beg_fb[r.account_id] = to_money(r.ending_debit) - to_money(r.ending_credit)

    cash_begin = sum(
        (beg_exact.get(aid, beg_fb.get(aid, ZERO_MONEY)) for aid in cash_ids),
        ZERO_MONEY,
    )
    cash_end = sum((end_map.get(aid, ZERO_MONEY) for aid in cash_ids), ZERO_MONEY)
    return cash_begin, cash_end


async def _collect_cash_flow_buckets(
    db: AsyncSession,
    *,
    book: Book,
    tree: AccountTree,
    period: str,
    cur_periods: list[str],
) -> tuple[dict[str, Decimal], dict[str, Decimal], list[CashFlowDrilldownItem]]:
    cash_ids = _cash_leaf_ids(tree)
    year_start = f"{period[:4]}-01"
    cur_set = set(cur_periods)

    # 先找出年初至 period 内触及现金类科目的已过账非结转凭证 ID
    cash_voucher_ids = (
        await db.execute(
            select(Voucher.id)
            .join(VoucherLine, VoucherLine.voucher_id == Voucher.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.source_type != VoucherSourceType.CLOSING.value,
                Voucher.period >= year_start,
                Voucher.period <= period,
                VoucherLine.account_id.in_(list(cash_ids)) if cash_ids else False,
            )
            .distinct()
        )
    ).scalars().all()

    cur_buckets: dict[str, Decimal] = {}
    ytd_buckets: dict[str, Decimal] = {}
    drill_items: list[CashFlowDrilldownItem] = []

    if not cash_voucher_ids:
        return cur_buckets, ytd_buckets, drill_items

    joined = (
        await db.execute(
            select(VoucherLine, Voucher, Account)
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .join(Account, VoucherLine.account_id == Account.id)
            .where(VoucherLine.voucher_id.in_(cash_voucher_ids))
            .order_by(
                Voucher.voucher_date.asc(),
                Voucher.period.asc(),
                Voucher.voucher_word.asc(),
                Voucher.voucher_no.asc(),
                VoucherLine.line_no.asc(),
            )
        )
    ).all()

    by_voucher: dict[uuid.UUID, list[tuple[VoucherLine, Voucher, Account]]] = {}
    for ln, v, a in joined:
        by_voucher.setdefault(v.id, []).append((ln, v, a))

    capex_roots = (
        {"1601", "1604", "1606", "1701", "1801", "1901", "5301"}
        if book.accounting_standard == "ENTERPRISE"
        else {"1601", "1604", "1606", "1701", "1801", "4301"}
    )
    revenue_roots = (
        {"6001", "6051"} if book.accounting_standard == "ENTERPRISE" else {"5001", "5051"}
    )

    for v_lines in by_voucher.values():
        non_cash = [(ln, v, a) for ln, v, a in v_lines if ln.account_id not in cash_ids]
        if not non_cash:
            # 纯现金内部互转（如提现、存现、银行间调拨）不产生现金流量
            continue
        has_capex = any(
            tree.root_code_by_id.get(a.id, a.code) in capex_roots
            and to_money(ln.debit_amount) > ZERO_MONEY
            for ln, _v, a in non_cash
        )
        has_revenue = any(
            tree.root_code_by_id.get(a.id, a.code) in revenue_roots
            for _ln, _v, a in non_cash
        )
        for ln, v, a in non_cash:
            impact = to_money(ln.credit_amount) - to_money(ln.debit_amount)
            root_code = tree.root_code_by_id.get(a.id, a.code)
            bucket, signed_val = classify_cash_flow_line(
                book.accounting_standard, a.code, root_code, impact, has_capex, has_revenue
            )
            ytd_buckets[bucket] = ytd_buckets.get(bucket, ZERO_MONEY) + signed_val
            if v.period in cur_set:
                cur_buckets[bucket] = cur_buckets.get(bucket, ZERO_MONEY) + signed_val
            drill_items.append(
                CashFlowDrilldownItem(
                    voucher_id=v.id,
                    voucher_line_id=ln.id,
                    period=v.period,
                    voucher_date=v.voucher_date,
                    voucher_no_display=format_voucher_no(v.voucher_word, v.voucher_no),
                    summary=ln.summary or v.summary,
                    account_code=a.code,
                    account_name=a.name,
                    bucket=bucket,
                    debit_amount=fmt_money(ln.debit_amount),
                    credit_amount=fmt_money(ln.credit_amount),
                    cash_impact=fmt_money(signed_val),
                )
            )

    return cur_buckets, ytd_buckets, drill_items


async def generate_cash_flow_statement(
    db: AsyncSession,
    *,
    book: Book,
    period: str,
    period_type: ReportPeriodType = "MONTH",
    tree: AccountTree | None = None,
    bs_monetary_funds_ending: Decimal | None = None,
) -> CashFlowStatementResponse:
    """生成直接法现金流量表（含与资产负债表货币资金严格勾稽）。"""
    acct_tree = tree or await load_account_tree(db, book)
    tmpl = _get_template(book.accounting_standard, "CASH_FLOW")
    cur_periods, cur_label = _period_window(period, period_type)
    year_start = _year_start_for_book(book, period)
    cash_ids = _cash_leaf_ids(acct_tree)

    cur_buckets, ytd_buckets, _drill = await _collect_cash_flow_buckets(
        db, book=book, tree=acct_tree, period=period, cur_periods=cur_periods
    )
    cur_cash_begin, cur_cash_end = await _compute_cash_balances(
        db,
        book_id=book.id,
        cash_ids=cash_ids,
        period_start=cur_periods[0],
        period_end=cur_periods[-1],
        book_start_period=book.start_period,
    )
    ytd_cash_begin, ytd_cash_end = await _compute_cash_balances(
        db,
        book_id=book.id,
        cash_ids=cash_ids,
        period_start=year_start,
        period_end=period,
        book_start_period=book.start_period,
    )

    cur_ctx = FormulaContext(
        cf=lambda b: cur_buckets.get(b, ZERO_MONEY),
        cash_begin=lambda: cur_cash_begin,
        cash_end=lambda: cur_cash_end,
    )
    ytd_ctx = FormulaContext(
        cf=lambda b: ytd_buckets.get(b, ZERO_MONEY),
        cash_begin=lambda: ytd_cash_begin,
        cash_end=lambda: ytd_cash_end,
    )
    cur_vals = evaluate_template_lines(tmpl.lines, cur_ctx)
    ytd_vals = evaluate_template_lines(tmpl.lines, ytd_ctx)

    lines: list[StatementPeriodLine] = []
    cur_net_inc = ZERO_MONEY
    ytd_net_inc = ZERO_MONEY
    ytd_stmt_cash_end = ZERO_MONEY
    for line in tmpl.lines:
        is_net_inc = "现金净增加额" in line.label or "现金及现金等价物净增加额" in line.label
        is_total = is_net_inc or ("期末现金" in line.label)
        is_subtotal = is_total or ("小计" in line.label) or ("净额" in line.label)
        lines.append(
            StatementPeriodLine(
                line_no=line.line_no,
                section=line.section,
                label=line.label,
                formula=line.formula,
                account_codes=[],
                cf_buckets=extract_cf_buckets(line.formula),
                current_amount=fmt_money(cur_vals[line.line_no]),
                ytd_amount=fmt_money(ytd_vals[line.line_no]),
                is_subtotal=is_subtotal,
                is_total=is_total,
            )
        )
        if is_net_inc:
            cur_net_inc = cur_vals[line.line_no]
            ytd_net_inc = ytd_vals[line.line_no]
        if "期末现金" in line.label:
            ytd_stmt_cash_end = ytd_vals[line.line_no]

    bs_cash = bs_monetary_funds_ending if bs_monetary_funds_ending is not None else ytd_cash_end
    tie_diff = to_money(ytd_stmt_cash_end - bs_cash)

    return CashFlowStatementResponse(
        standard=book.accounting_standard,
        report_name=tmpl.name,
        period=period,
        period_type=period_type,
        current_period_label=cur_label,
        lines=lines,
        current_net_increase=fmt_money(cur_net_inc),
        ytd_net_increase=fmt_money(ytd_net_inc),
        current_cash_begin=fmt_money(cur_cash_begin),
        current_cash_end=fmt_money(cur_cash_end),
        ytd_cash_begin=fmt_money(ytd_cash_begin),
        ytd_cash_end=fmt_money(ytd_cash_end),
        bs_monetary_funds_ending=fmt_money(bs_cash),
        cash_tie_diff=fmt_money(tie_diff),
        is_cash_tied=tie_diff == ZERO_MONEY,
    )


async def get_cash_flow_drilldown(
    db: AsyncSession,
    *,
    book: Book,
    period: str,
    line_no: int,
    period_type: ReportPeriodType = "YTD",
) -> CashFlowDrilldownResponse:
    """现金流量表指定行次穿透至贡献该现金流的全部记账凭证分录。"""
    acct_tree = await load_account_tree(db, book)
    tmpl = _get_template(book.accounting_standard, "CASH_FLOW")
    target = next((ln for ln in tmpl.lines if ln.line_no == line_no), None)
    if target is None:
        raise NotFoundAppError(
            f"现金流量表行次 {line_no} 不存在", error_code="REPORT_LINE_NOT_FOUND"
        )
    buckets = extract_cf_buckets(target.formula)
    bucket_set = set(buckets)
    cur_periods, _ = _period_window(period, period_type)
    cur_set = set(cur_periods)

    _cur_b, _ytd_b, all_items = await _collect_cash_flow_buckets(
        db, book=book, tree=acct_tree, period=period, cur_periods=cur_periods
    )
    filtered = [
        item
        for item in all_items
        if item.bucket in bucket_set and (period_type == "YTD" or item.period in cur_set)
    ]
    total_amt = sum((to_money(item.cash_impact) for item in filtered), ZERO_MONEY)
    return CashFlowDrilldownResponse(
        period=period,
        period_type=period_type,
        line_no=target.line_no,
        label=target.label,
        buckets=buckets,
        total_amount=fmt_money(total_amt),
        items=filtered,
    )


# ---------------- 四项表内/表间强勾稽校验 ----------------


async def compute_report_reconciliation(
    db: AsyncSession,
    *,
    book: Book,
    period: str,
    tree: AccountTree | None = None,
    bs: BalanceSheetResponse | None = None,
    inc_ytd: IncomeStatementResponse | None = None,
    cf_ytd: CashFlowStatementResponse | None = None,
) -> ReportReconciliationResponse:
    acct_tree = tree or await load_account_tree(db, book)
    bs_resp = bs or await generate_balance_sheet(db, book=book, period=period, tree=acct_tree)
    inc = inc_ytd or await generate_income_statement(
        db, book=book, period=period, period_type="YTD", tree=acct_tree
    )
    monetary_line = next((ln for ln in bs_resp.assets_lines if ln.line_no == 1), None)
    bs_cash_end = to_money(monetary_line.ending_amount) if monetary_line else ZERO_MONEY
    cf = cf_ytd or await generate_cash_flow_statement(
        db,
        book=book,
        period=period,
        period_type="YTD",
        tree=acct_tree,
        bs_monetary_funds_ending=bs_cash_end,
    )
    bs = bs_resp

    # 定位未分配利润行次
    bs_undist = next((ln for ln in bs.liabilities_equity_lines if ln.label == "未分配利润"), None)
    undist_end = to_money(bs_undist.ending_amount) if bs_undist else ZERO_MONEY
    undist_beg = to_money(bs_undist.beginning_amount) if bs_undist else ZERO_MONEY

    # 计算本年非结转利润分配明细净借方与企业准则 6901 以前年度损益调整净贷方
    is_ent = book.accounting_standard == "ENTERPRISE"
    app_parent_code = "4104" if is_ent else "3104"
    retained_leaf_code = "410415" if is_ent else "310415"
    prior_adj_code = "6901" if is_ent else None

    app_leaf_ids = {
        a.id
        for a in acct_tree.leaf_accounts
        if a.code.startswith(app_parent_code) and a.code != retained_leaf_code
    }
    prior_adj_acct = acct_tree.by_code.get(prior_adj_code) if prior_adj_code else None
    year_start = f"{period[:4]}-01"

    adj_rows = (
        await db.execute(
            select(VoucherLine.account_id, VoucherLine.debit_amount, VoucherLine.credit_amount)
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.source_type != VoucherSourceType.CLOSING.value,
                Voucher.period >= year_start,
                Voucher.period <= period,
            )
        )
    ).all()

    app_net_debit = ZERO_MONEY
    prior_adj_net_credit = ZERO_MONEY
    for acct_id, dr_raw, cr_raw in adj_rows:
        if acct_id in app_leaf_ids:
            app_net_debit += to_money(dr_raw) - to_money(cr_raw)
        if prior_adj_acct is not None and acct_id == prior_adj_acct.id:
            prior_adj_net_credit += to_money(cr_raw) - to_money(dr_raw)

    # 若存在启用前损益类累计发生额，纳入利润勾稽调整项
    pre_ytd = await _load_pre_start_ytd(db, book=book, period=period)
    pre_start_pnl_credit = ZERO_MONEY
    for acct_id, (p_dr, p_cr) in pre_ytd.items():
        acct = acct_tree.by_id.get(acct_id)
        if acct and acct.category == "PROFIT_LOSS":
            if prior_adj_acct is not None and acct_id == prior_adj_acct.id:
                continue
            pre_start_pnl_credit += p_cr - p_dr

    bs_profit_implied = to_money(
        (undist_end - undist_beg) + app_net_debit - prior_adj_net_credit + pre_start_pnl_credit
    )
    is_ytd_profit = to_money(inc.ytd_net_profit)
    profit_diff = to_money(bs_profit_implied - is_ytd_profit)

    bs_end_assets = to_money(bs.assets_ending_total)
    bs_end_le = to_money(bs.liabilities_equity_ending_total)
    bs_beg_assets = to_money(bs.assets_beginning_total)
    bs_beg_le = to_money(bs.liabilities_equity_beginning_total)

    cf_end_line = next((ln for ln in cf.lines if "期末现金" in ln.label), None)
    cf_stmt_end = to_money(cf_end_line.ytd_amount) if cf_end_line else ZERO_MONEY
    cf_cash_diff = to_money(cf_stmt_end - bs_cash_end)

    checks = [
        ReconciliationCheckItem(
            code="BS_ENDING_EQUATION",
            label="资产负债表期末恒等式",
            lhs_label="期末资产总计",
            lhs_amount=fmt_money(bs_end_assets),
            rhs_label="期末负债和所有者权益总计",
            rhs_amount=fmt_money(bs_end_le),
            diff=fmt_money(bs_end_assets - bs_end_le),
            passed=bs_end_assets == bs_end_le,
            message=(
                "资产 = 负债 + 所有者权益（0.00 误差）"
                if bs_end_assets == bs_end_le
                else f"期末差额 {fmt_money(bs_end_assets - bs_end_le)}"
            ),
        ),
        ReconciliationCheckItem(
            code="BS_BEGINNING_EQUATION",
            label="资产负债表年初恒等式",
            lhs_label="年初资产总计",
            lhs_amount=fmt_money(bs_beg_assets),
            rhs_label="年初负债和所有者权益总计",
            rhs_amount=fmt_money(bs_beg_le),
            diff=fmt_money(bs_beg_assets - bs_beg_le),
            passed=bs_beg_assets == bs_beg_le,
            message=(
                "年初资产 = 负债 + 所有者权益（0.00 误差）"
                if bs_beg_assets == bs_beg_le
                else f"年初差额 {fmt_money(bs_beg_assets - bs_beg_le)}"
            ),
        ),
        ReconciliationCheckItem(
            code="BS_IS_PROFIT_LINK",
            label="资产负债表与利润表利润勾稽",
            lhs_label="未分配利润变动（含分配/调账修正）",
            lhs_amount=fmt_money(bs_profit_implied),
            rhs_label="利润表本年累计净利润",
            rhs_amount=fmt_money(is_ytd_profit),
            diff=fmt_money(profit_diff),
            passed=profit_diff == ZERO_MONEY,
            message=(
                "两表净利润严格一致（0.00 误差）"
                if profit_diff == ZERO_MONEY
                else f"利润勾稽差额 {fmt_money(profit_diff)}"
            ),
        ),
        ReconciliationCheckItem(
            code="CF_BS_CASH_LINK",
            label="现金流量表与资产负债表货币资金勾稽",
            lhs_label="现金流量表期末现金余额",
            lhs_amount=fmt_money(cf_stmt_end),
            rhs_label="资产负债表期末货币资金",
            rhs_amount=fmt_money(bs_cash_end),
            diff=fmt_money(cf_cash_diff),
            passed=cf_cash_diff == ZERO_MONEY,
            message=(
                "两表货币资金严格一致（0.00 误差）"
                if cf_cash_diff == ZERO_MONEY
                else f"货币资金差额 {fmt_money(cf_cash_diff)}"
            ),
        ),
    ]
    return ReportReconciliationResponse(
        period=period,
        all_passed=all(c.passed for c in checks),
        checks=checks,
    )
