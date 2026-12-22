"""Phase 8 老板经营驾驶舱全维度聚合服务（纯 Decimal、无 N+1 查询）。"""

import re
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.features import (
    days_until_expiry,
    get_tenant_storage_used_bytes,
    is_subscription_expired,
)
from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import ValidationAppError
from finbox.core.scope import bypass_scope
from finbox.models.asset import DepreciationRecord, FixedAsset, FixedAssetStatus
from finbox.models.banking import BankTransaction, BankTxnStatus
from finbox.models.book import AuxiliaryItem, Book
from finbox.models.invoice import Invoice, InvoiceStatus
from finbox.models.ledger import (
    Account,
    PeriodAccountBalance,
    Voucher,
    VoucherLine,
    VoucherSourceType,
    VoucherStatus,
)
from finbox.models.payroll import PayrollRun
from finbox.models.tax import (
    StampDutyEntry,
    TaxFiling,
    TaxFilingStatus,
    TaxFilingType,
    TaxHealthScan,
)
from finbox.models.tenant import Tenant, TenantMember
from finbox.modules.dashboard.schemas import (
    AgingBucketItem,
    AgingCounterpartyRow,
    AgingSummary,
    CashFlowTrendPoint,
    DashboardKpis,
    DashboardOverviewResponse,
    DashboardSubscriptionSummary,
    DashboardTaxSummary,
    DashboardTodoItem,
    PnlTrendPoint,
    TaxHealthSnapshot,
)
from finbox.modules.report.statement_service import (
    generate_balance_sheet,
    generate_income_statement,
)
from finbox.modules.tax.engines import compute_due_date, month_last_day

_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _pct(num: Decimal, denom: Decimal) -> str:
    if denom <= ZERO_MONEY:
        return "0.00%"
    return f"{to_money(num * Decimal('100') / denom):.2f}%"


def _shift_month(period: str, delta: int) -> str:
    y, m = (int(p) for p in period.split("-"))
    idx = y * 12 + (m - 1) + delta
    return f"{idx // 12:04d}-{(idx % 12) + 1:02d}"


def _trailing_periods(end_period: str, count: int) -> list[str]:
    return [_shift_month(end_period, -(count - 1 - i)) for i in range(count)]


def _period_first_day(period: str) -> date:
    y, m = (int(p) for p in period.split("-"))
    return date(y, m, 1)


async def _compute_pnl_trend(
    db: AsyncSession,
    *,
    book: Book,
    window: list[str],
) -> list[PnlTrendPoint]:
    if book.accounting_standard == "ENTERPRISE":
        rev_prefixes = ("6001", "6051")
        cost_prefixes = ("6401", "6402")
        exp_prefixes = ("6403", "6601", "6602", "6603", "6604")
    else:
        rev_prefixes = ("5001", "5051")
        cost_prefixes = ("5401", "5402")
        exp_prefixes = ("5403", "5601", "5602", "5603")

    rows = (
        await db.execute(
            select(
                Voucher.period,
                Account.code,
                Account.category,
                VoucherLine.debit_amount,
                VoucherLine.credit_amount,
            )
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .join(Account, VoucherLine.account_id == Account.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.source_type != VoucherSourceType.CLOSING.value,
                Voucher.period >= window[0],
                Voucher.period <= window[-1],
            )
        )
    ).all()

    rev_by_p: dict[str, Decimal] = defaultdict(lambda: ZERO_MONEY)
    cost_by_p: dict[str, Decimal] = defaultdict(lambda: ZERO_MONEY)
    exp_by_p: dict[str, Decimal] = defaultdict(lambda: ZERO_MONEY)
    pnl_by_p: dict[str, Decimal] = defaultdict(lambda: ZERO_MONEY)

    for p, code, cat, dr_raw, cr_raw in rows:
        dr = to_money(dr_raw)
        cr = to_money(cr_raw)
        if code.startswith(rev_prefixes):
            rev_by_p[p] += cr - dr
        elif code.startswith(cost_prefixes):
            cost_by_p[p] += dr - cr
        elif code.startswith(exp_prefixes):
            exp_by_p[p] += dr - cr
        if cat == "PROFIT_LOSS" and code != "6901":
            pnl_by_p[p] += cr - dr

    return [
        PnlTrendPoint(
            period=p,
            revenue=_fmt(rev_by_p[p]),
            cost=_fmt(cost_by_p[p]),
            expenses=_fmt(exp_by_p[p]),
            net_profit=_fmt(pnl_by_p[p]),
        )
        for p in window
    ]


async def _compute_cashflow_trend(
    db: AsyncSession,
    *,
    book: Book,
    window: list[str],
    cash_account_ids: list[uuid.UUID],
) -> list[CashFlowTrendPoint]:
    if not cash_account_ids:
        return [
            CashFlowTrendPoint(
                period=p, inflow="0.00", outflow="0.00", net_flow="0.00", ending_cash="0.00"
            )
            for p in window
        ]

    # 1. 月度现金流入/流出（自动排除同一凭证内现金科目之间的内部互转）
    line_rows = (
        await db.execute(
            select(
                Voucher.period,
                Voucher.id,
                VoucherLine.debit_amount,
                VoucherLine.credit_amount,
            )
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.source_type != VoucherSourceType.CLOSING.value,
                Voucher.period >= window[0],
                Voucher.period <= window[-1],
                VoucherLine.account_id.in_(cash_account_ids),
            )
        )
    ).all()

    by_voucher: dict[tuple[str, uuid.UUID], list[Decimal]] = {}
    for p, vid, dr_raw, cr_raw in line_rows:
        acc = by_voucher.setdefault((p, vid), [ZERO_MONEY, ZERO_MONEY])
        acc[0] += to_money(dr_raw)
        acc[1] += to_money(cr_raw)

    inflow_by_p: dict[str, Decimal] = defaultdict(lambda: ZERO_MONEY)
    outflow_by_p: dict[str, Decimal] = defaultdict(lambda: ZERO_MONEY)
    for (p, _vid), (dr_sum, cr_sum) in by_voucher.items():
        xfer = min(dr_sum, cr_sum)
        inflow_by_p[p] += dr_sum - xfer
        outflow_by_p[p] += cr_sum - xfer

    # 2. 月末货币资金累计余额
    bal_rows = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.account_id.in_(cash_account_ids),
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.period <= window[-1],
            )
            .order_by(PeriodAccountBalance.period.asc())
        )
    ).scalars().all()

    bal_by_period_acct: dict[str, dict[uuid.UUID, Decimal]] = defaultdict(dict)
    for r in bal_rows:
        bal_by_period_acct[r.period][r.account_id] = (
            to_money(r.ending_debit) - to_money(r.ending_credit)
        )

    latest_by_acct: dict[uuid.UUID, Decimal] = {}
    for p in sorted(bal_by_period_acct.keys()):
        if p < window[0]:
            latest_by_acct.update(bal_by_period_acct[p])

    points: list[CashFlowTrendPoint] = []
    for p in window:
        if p in bal_by_period_acct:
            latest_by_acct.update(bal_by_period_acct[p])
        ending_cash = sum(latest_by_acct.values(), ZERO_MONEY)
        inflow = inflow_by_p[p]
        outflow = outflow_by_p[p]
        points.append(
            CashFlowTrendPoint(
                period=p,
                inflow=_fmt(inflow),
                outflow=_fmt(outflow),
                net_flow=_fmt(inflow - outflow),
                ending_cash=_fmt(ending_cash),
            )
        )
    return points


async def _compute_fifo_aging(
    db: AsyncSession,
    *,
    book: Book,
    account_code: str,
    title: str,
    aux_type: str,
    debit_normal: bool,
    target_period: str,
    as_of: date,
) -> AgingSummary:
    acct_ids = (
        await db.execute(
            select(Account.id).where(
                Account.book_id == book.id,
                Account.is_leaf.is_(True),
                (Account.code == account_code) | Account.code.like(f"{account_code}%"),
            )
        )
    ).scalars().all()

    empty_buckets = [
        AgingBucketItem(bucket="0_30", label="0-30天", amount="0.00", ratio_pct="0.00%"),
        AgingBucketItem(bucket="31_60", label="31-60天", amount="0.00", ratio_pct="0.00%"),
        AgingBucketItem(bucket="61_90", label="61-90天", amount="0.00", ratio_pct="0.00%"),
        AgingBucketItem(bucket="90_plus", label="90天以上", amount="0.00", ratio_pct="0.00%"),
    ]
    if not acct_ids:
        return AgingSummary(
            account_code=account_code,
            title=title,
            as_of_date=as_of.isoformat(),
            total_balance="0.00",
            advance_balance="0.00",
            overdue_90_plus="0.00",
            buckets=empty_buckets,
            top_counterparties=[],
        )

    aux_rows = (
        await db.execute(
            select(AuxiliaryItem.id, AuxiliaryItem.name).where(
                AuxiliaryItem.book_id == book.id,
                AuxiliaryItem.aux_type == aux_type,
            )
        )
    ).all()
    aux_name_map = {str(aid): name for aid, name in aux_rows}

    positives: dict[str, list[tuple[date, Decimal]]] = defaultdict(list)
    negatives: dict[str, Decimal] = defaultdict(lambda: ZERO_MONEY)

    # 1. 启用期期初余额（优先辅助明细行，避免与科目汇总行重复计算）
    opening_date = _period_first_day(book.start_period) - timedelta(days=1)
    ob_rows = (
        await db.execute(
            select(PeriodAccountBalance).where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.account_id.in_(acct_ids),
                PeriodAccountBalance.period == book.start_period,
            )
        )
    ).scalars().all()
    accts_with_aux_ob = {
        r.account_id
        for r in ob_rows
        if r.aux_hash != ""
        and (
            to_money(r.opening_debit) != ZERO_MONEY
            or to_money(r.opening_credit) != ZERO_MONEY
        )
    }
    for r in ob_rows:
        if r.account_id in accts_with_aux_ob and r.aux_hash == "":
            continue
        snap = r.aux_snapshot or {}
        cid = str(snap.get(aux_type) or "__UNASSIGNED__")
        ob_net = (
            to_money(r.opening_debit) - to_money(r.opening_credit)
            if debit_normal
            else to_money(r.opening_credit) - to_money(r.opening_debit)
        )
        if ob_net > ZERO_MONEY:
            positives[cid].append((opening_date, ob_net))
        elif ob_net < ZERO_MONEY:
            negatives[cid] += -ob_net

    # 2. 截至 target_period 的全部已过账非结转凭证分录
    line_rows = (
        await db.execute(
            select(
                Voucher.voucher_date,
                VoucherLine.aux_items,
                VoucherLine.debit_amount,
                VoucherLine.credit_amount,
            )
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.source_type != VoucherSourceType.CLOSING.value,
                Voucher.period <= target_period,
                VoucherLine.account_id.in_(acct_ids),
            )
            .order_by(
                Voucher.voucher_date.asc(),
                Voucher.created_at.asc(),
                VoucherLine.line_no.asc(),
            )
        )
    ).all()
    for v_date, aux_items, dr_raw, cr_raw in line_rows:
        cid = str((aux_items or {}).get(aux_type) or "__UNASSIGNED__")
        delta = (
            to_money(dr_raw) - to_money(cr_raw)
            if debit_normal
            else to_money(cr_raw) - to_money(dr_raw)
        )
        if delta > ZERO_MONEY:
            positives[cid].append((v_date, delta))
        elif delta < ZERO_MONEY:
            negatives[cid] += -delta

    # 3. 逐往来单位执行 FIFO 核销与 4 档账龄归集
    totals_bucket = {
        "0_30": ZERO_MONEY,
        "31_60": ZERO_MONEY,
        "61_90": ZERO_MONEY,
        "90_plus": ZERO_MONEY,
    }
    advance_total = ZERO_MONEY
    cp_rows: list[tuple[Decimal, AgingCounterpartyRow]] = []

    for cid in sorted(set(positives.keys()) | set(negatives.keys())):
        items = sorted(positives.get(cid, []), key=lambda x: x[0])
        rem_neg = negatives.get(cid, ZERO_MONEY)
        cp_b = {
            "0_30": ZERO_MONEY,
            "31_60": ZERO_MONEY,
            "61_90": ZERO_MONEY,
            "90_plus": ZERO_MONEY,
        }
        for dt, amt in items:
            if rem_neg >= amt:
                rem_neg -= amt
                continue
            unpaid = amt - rem_neg
            rem_neg = ZERO_MONEY
            age_days = (as_of - dt).days
            if age_days <= 30:
                key = "0_30"
            elif age_days <= 60:
                key = "31_60"
            elif age_days <= 90:
                key = "61_90"
            else:
                key = "90_plus"
            cp_b[key] += unpaid
            totals_bucket[key] += unpaid

        if rem_neg > ZERO_MONEY:
            advance_total += rem_neg

        cp_total = cp_b["0_30"] + cp_b["31_60"] + cp_b["61_90"] + cp_b["90_plus"]
        if cp_total > ZERO_MONEY:
            name = (
                "未指定往来单位"
                if cid == "__UNASSIGNED__"
                else aux_name_map.get(cid, f"往来#{cid[:8]}")
            )
            cp_rows.append(
                (
                    cp_total,
                    AgingCounterpartyRow(
                        counterparty_id=cid,
                        counterparty_name=name,
                        total=_fmt(cp_total),
                        days_0_30=_fmt(cp_b["0_30"]),
                        days_31_60=_fmt(cp_b["31_60"]),
                        days_61_90=_fmt(cp_b["61_90"]),
                        days_90_plus=_fmt(cp_b["90_plus"]),
                    ),
                )
            )

    cp_rows.sort(key=lambda x: x[0], reverse=True)
    grand_total = (
        totals_bucket["0_30"]
        + totals_bucket["31_60"]
        + totals_bucket["61_90"]
        + totals_bucket["90_plus"]
    )
    buckets = [
        AgingBucketItem(
            bucket="0_30",
            label="0-30天",
            amount=_fmt(totals_bucket["0_30"]),
            ratio_pct=_pct(totals_bucket["0_30"], grand_total),
        ),
        AgingBucketItem(
            bucket="31_60",
            label="31-60天",
            amount=_fmt(totals_bucket["31_60"]),
            ratio_pct=_pct(totals_bucket["31_60"], grand_total),
        ),
        AgingBucketItem(
            bucket="61_90",
            label="61-90天",
            amount=_fmt(totals_bucket["61_90"]),
            ratio_pct=_pct(totals_bucket["61_90"], grand_total),
        ),
        AgingBucketItem(
            bucket="90_plus",
            label="90天以上",
            amount=_fmt(totals_bucket["90_plus"]),
            ratio_pct=_pct(totals_bucket["90_plus"], grand_total),
        ),
    ]
    return AgingSummary(
        account_code=account_code,
        title=title,
        as_of_date=as_of.isoformat(),
        total_balance=_fmt(grand_total),
        advance_balance=_fmt(advance_total),
        overdue_90_plus=_fmt(totals_bucket["90_plus"]),
        buckets=buckets,
        top_counterparties=[row for _, row in cp_rows[:8]],
    )


async def get_dashboard_overview(
    db: AsyncSession,
    *,
    tenant: Tenant,
    book: Book,
    period: str | None = None,
    months: int = 6,
) -> DashboardOverviewResponse:
    target_period = (period or book.current_period).strip()
    if not _PERIOD_RE.match(target_period):
        raise ValidationAppError("会计期间格式必须为 YYYY-MM", error_code="INVALID_PERIOD")

    window = _trailing_periods(target_period, months)
    as_of = month_last_day(target_period)
    tax_year = int(target_period[:4])
    year_start = f"{tax_year:04d}-01"

    # 1. 报表级精确 KPI
    bs = await generate_balance_sheet(db, book=book, period=target_period)
    inc = await generate_income_statement(
        db, book=book, period=target_period, period_type="MONTH"
    )
    monetary_line = next((ln for ln in bs.assets_lines if ln.line_no == 1), None)
    cash_bal = to_money(monetary_line.ending_amount) if monetary_line else ZERO_MONEY

    m_by_line = {ln.line_no: to_money(ln.current_amount) for ln in inc.lines}
    ytd_by_line = {ln.line_no: to_money(ln.ytd_amount) for ln in inc.lines}
    month_rev = m_by_line.get(1, ZERO_MONEY)
    month_cost = m_by_line.get(2, ZERO_MONEY)
    month_profit = to_money(inc.current_net_profit)
    ytd_rev = ytd_by_line.get(1, ZERO_MONEY)
    ytd_cost = ytd_by_line.get(2, ZERO_MONEY)
    ytd_profit = to_money(inc.ytd_net_profit)
    gross_margin_pct = _pct(ytd_rev - ytd_cost, ytd_rev)

    # 2. 收支趋势 & 现金流趋势
    pnl_trend = await _compute_pnl_trend(db, book=book, window=window)
    cash_ids = list(
        (
            await db.execute(
                select(Account.id).where(
                    Account.book_id == book.id,
                    Account.is_leaf.is_(True),
                    Account.cash_flow_flag == "CASH",
                )
            )
        ).scalars().all()
    )
    cashflow_trend = await _compute_cashflow_trend(
        db, book=book, window=window, cash_account_ids=cash_ids
    )

    # 3. 应收 / 应付 FIFO 账龄分析
    ar_aging = await _compute_fifo_aging(
        db,
        book=book,
        account_code="1122",
        title="应收账款账龄（FIFO）",
        aux_type="CUSTOMER",
        debit_normal=True,
        target_period=target_period,
        as_of=as_of,
    )
    ap_aging = await _compute_fifo_aging(
        db,
        book=book,
        account_code="2202",
        title="应付账款账龄（FIFO）",
        aux_type="SUPPLIER",
        debit_normal=False,
        target_period=target_period,
        as_of=as_of,
    )

    # 4. 年度累计税负汇总与最新风控体检
    filings = (
        await db.execute(
            select(TaxFiling).where(
                TaxFiling.book_id == book.id,
                TaxFiling.tax_year == tax_year,
                TaxFiling.period_end <= target_period,
            )
        )
    ).scalars().all()

    vat_ytd = sum(
        (
            to_money(f.tax_payable)
            for f in filings
            if f.tax_type == TaxFilingType.VAT_SURTAX.value
        ),
        ZERO_MONEY,
    )
    surtax_ytd = sum(
        (
            to_money(f.surtax_payable)
            for f in filings
            if f.tax_type == TaxFilingType.VAT_SURTAX.value
        ),
        ZERO_MONEY,
    )
    vat_red_ytd = sum(
        (
            to_money(f.tax_reduction)
            for f in filings
            if f.tax_type == TaxFilingType.VAT_SURTAX.value
        ),
        ZERO_MONEY,
    )
    cit_filings = sorted(
        (f for f in filings if f.tax_type == TaxFilingType.CIT_PREPAY.value),
        key=lambda f: f.period_end,
        reverse=True,
    )
    cit_ytd = to_money(cit_filings[0].tax_payable) if cit_filings else ZERO_MONEY
    cit_red_ytd = to_money(cit_filings[0].tax_reduction) if cit_filings else ZERO_MONEY

    sd_rows = (
        await db.execute(
            select(
                func.coalesce(func.sum(StampDutyEntry.net_tax), ZERO_MONEY),
                func.coalesce(func.sum(StampDutyEntry.reduction_amount), ZERO_MONEY),
            ).where(
                StampDutyEntry.book_id == book.id,
                StampDutyEntry.period >= year_start,
                StampDutyEntry.period <= target_period,
            )
        )
    ).one()
    stamp_ytd = to_money(sd_rows[0])
    stamp_red_ytd = to_money(sd_rows[1])

    iit_ytd = to_money(
        (
            await db.execute(
                select(func.coalesce(func.sum(PayrollRun.total_iit), ZERO_MONEY)).where(
                    PayrollRun.book_id == book.id,
                    PayrollRun.tax_year == tax_year,
                    PayrollRun.period <= target_period,
                )
            )
        ).scalar_one()
    )
    total_tax_ytd = vat_ytd + surtax_ytd + cit_ytd + stamp_ytd + iit_ytd
    total_red_ytd = vat_red_ytd + cit_red_ytd + stamp_red_ytd

    latest_scan = (
        await db.execute(
            select(TaxHealthScan)
            .where(TaxHealthScan.book_id == book.id, TaxHealthScan.period <= target_period)
            .order_by(TaxHealthScan.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    scan_snap = (
        TaxHealthSnapshot(
            scan_id=str(latest_scan.id),
            period=latest_scan.period,
            score=latest_scan.score,
            risk_level=latest_scan.risk_level,
            high_risk_count=latest_scan.high_risk_count,
            warn_count=latest_scan.warn_count,
        )
        if latest_scan is not None
        else None
    )

    # 5. 商业化订阅与配额状态
    with bypass_scope():
        books_used = int(
            (
                await db.execute(
                    select(func.count(Book.id)).where(
                        Book.tenant_id == tenant.id,
                        Book.status == "ACTIVE",
                    )
                )
            ).scalar_one()
        )
        members_used = int(
            (
                await db.execute(
                    select(func.count(TenantMember.id)).where(
                        TenantMember.tenant_id == tenant.id,
                        TenantMember.is_active.is_(True),
                    )
                )
            ).scalar_one()
        )
    storage_used_bytes = await get_tenant_storage_used_bytes(db, tenant.id)
    storage_used_mb = (
        Decimal(storage_used_bytes) / Decimal(1024 * 1024)
    ).quantize(Decimal("0.01"))
    sub_expired = is_subscription_expired(tenant)
    sub_days = days_until_expiry(tenant)

    # 6. 实时待办提醒
    todos: list[DashboardTodoItem] = []
    if not book.opening_balanced:
        todos.append(
            DashboardTodoItem(
                code="OPENING_UNBALANCED",
                severity="HIGH",
                title="期初余额尚未试算平衡",
                count=1,
                detail="请先完成期初余额录入并确保资产 = 负债 + 所有者权益。",
                href="/opening-balances",
            )
        )

    unposted_cnt = int(
        (
            await db.execute(
                select(func.count(Voucher.id)).where(
                    Voucher.book_id == book.id,
                    Voucher.period == target_period,
                    Voucher.status != VoucherStatus.POSTED.value,
                )
            )
        ).scalar_one()
    )
    if unposted_cnt > 0:
        todos.append(
            DashboardTodoItem(
                code="UNPOSTED_VOUCHERS",
                severity="WARN",
                title="本期存在待审核/待过账凭证",
                count=unposted_cnt,
                detail=f"{target_period} 共有 {unposted_cnt} 张凭证尚未过账，影响报表与算税。",
                href="/vouchers",
            )
        )

    pending_inv_cnt = int(
        (
            await db.execute(
                select(func.count(Invoice.id)).where(
                    Invoice.book_id == book.id,
                    Invoice.period == target_period,
                    Invoice.status == InvoiceStatus.PENDING.value,
                )
            )
        ).scalar_one()
    )
    if pending_inv_cnt > 0:
        todos.append(
            DashboardTodoItem(
                code="PENDING_INVOICES",
                severity="WARN",
                title="数电票待生成记账凭证",
                count=pending_inv_cnt,
                detail=f"{target_period} 共有 {pending_inv_cnt} 张数电票尚未生单入账。",
                href="/invoices",
            )
        )

    open_bank_cnt = int(
        (
            await db.execute(
                select(func.count(BankTransaction.id)).where(
                    BankTransaction.book_id == book.id,
                    BankTransaction.period == target_period,
                    BankTransaction.status.in_(
                        [
                            BankTxnStatus.IMPORTED.value,
                            BankTxnStatus.CLASSIFIED.value,
                            BankTxnStatus.MATCHED.value,
                        ]
                    ),
                )
            )
        ).scalar_one()
    )
    if open_bank_cnt > 0:
        todos.append(
            DashboardTodoItem(
                code="PENDING_BANK_TXNS",
                severity="INFO",
                title="银行流水待归类或生凭证",
                count=open_bank_cnt,
                detail=f"{target_period} 尚有 {open_bank_cnt} 条银行流水待完成对账入账。",
                href="/banking",
            )
        )

    active_assets_cnt = int(
        (
            await db.execute(
                select(func.count(FixedAsset.id)).where(
                    FixedAsset.book_id == book.id,
                    FixedAsset.status == FixedAssetStatus.ACTIVE.value,
                    FixedAsset.start_depreciation_period <= target_period,
                )
            )
        ).scalar_one()
    )
    depreciated_cnt = int(
        (
            await db.execute(
                select(func.count(func.distinct(DepreciationRecord.asset_id))).where(
                    DepreciationRecord.book_id == book.id,
                    DepreciationRecord.period == target_period,
                )
            )
        ).scalar_one()
    )
    undep_cnt = max(0, active_assets_cnt - depreciated_cnt)
    if undep_cnt > 0:
        todos.append(
            DashboardTodoItem(
                code="UNDEPRECIATED_ASSETS",
                severity="INFO",
                title="固定资产本月尚未计提折旧",
                count=undep_cnt,
                detail=f"{target_period} 有 {undep_cnt} 张在用资产卡片待计提月度折旧。",
                href="/assets",
            )
        )

    # 征期提醒（无写入副作用：直接基于已有 TaxFiling 计算已到期/临期 15 天未申报节点）
    filing_status_map = {(f.tax_type, f.period_key): f.status for f in filings}
    upcoming_or_overdue = 0
    if book.vat_filing_frequency == "MONTHLY":
        vat_keys = [(f"{tax_year:04d}-{m:02d}", f"{tax_year:04d}-{m:02d}") for m in range(1, 13)]
    else:
        vat_keys = [
            (f"{tax_year:04d}-Q{q}", f"{tax_year:04d}-{q * 3:02d}") for q in range(1, 5)
        ]
    for pkey, pend in vat_keys:
        if pend > target_period:
            continue
        due = compute_due_date(pend)
        st = filing_status_map.get((TaxFilingType.VAT_SURTAX.value, pkey), "UNSTARTED")
        if st != TaxFilingStatus.FILED.value and (due - as_of).days <= 15:
            upcoming_or_overdue += 1
    if upcoming_or_overdue > 0:
        todos.append(
            DashboardTodoItem(
                code="TAX_DEADLINE_ALERT",
                severity="WARN",
                title="增值税征期临期或未标记已申报",
                count=upcoming_or_overdue,
                detail=f"截至 {as_of.isoformat()} 有 {upcoming_or_overdue} 个税期需完成核对申报。",
                href="/tax",
            )
        )

    if scan_snap is not None and scan_snap.risk_level == "HIGH":
        todos.append(
            DashboardTodoItem(
                code="TAX_HIGH_RISK",
                severity="HIGH",
                title=f"税务风控体检高风险（得分 {scan_snap.score}）",
                count=max(1, scan_snap.high_risk_count),
                detail=f"{scan_snap.period} 检出 {scan_snap.high_risk_count} 项高危风险指标。",
                href="/tax",
            )
        )

    if sub_expired:
        todos.append(
            DashboardTodoItem(
                code="SUBSCRIPTION_EXPIRED",
                severity="HIGH",
                title="企业订阅/授权已到期（只读模式）",
                count=1,
                detail="请前往租户设置页续费或激活离线 License 以恢复写入权限。",
                href="/settings",
            )
        )
    elif sub_days is not None and sub_days <= 15:
        todos.append(
            DashboardTodoItem(
                code="SUBSCRIPTION_EXPIRING",
                severity="WARN",
                title=f"订阅将在 {sub_days} 天后到期",
                count=1,
                detail="建议提前续费以免影响凭证录入与算税申报。",
                href="/settings",
            )
        )
    if (
        tenant.storage_quota_mb > 0
        and storage_used_bytes * 100 >= tenant.storage_quota_mb * 1024 * 1024 * 80
    ):
        todos.append(
            DashboardTodoItem(
                code="STORAGE_QUOTA_WARN",
                severity="WARN",
                title="存储空间使用率已超过 80%",
                count=1,
                detail=f"当前已用 {storage_used_mb:.2f} / {tenant.storage_quota_mb} MB。",
                href="/settings",
            )
        )

    return DashboardOverviewResponse(
        book_id=str(book.id),
        book_name=book.name,
        period=target_period,
        months=months,
        kpis=DashboardKpis(
            cash_balance=_fmt(cash_bal),
            month_revenue=_fmt(month_rev),
            month_cost=_fmt(month_cost),
            month_net_profit=_fmt(month_profit),
            ytd_revenue=_fmt(ytd_rev),
            ytd_cost=_fmt(ytd_cost),
            ytd_net_profit=_fmt(ytd_profit),
            ytd_gross_margin_pct=gross_margin_pct,
            ar_total=ar_aging.total_balance,
            ap_total=ap_aging.total_balance,
            ytd_total_tax=_fmt(total_tax_ytd),
        ),
        pnl_trend=pnl_trend,
        cashflow_trend=cashflow_trend,
        ar_aging=ar_aging,
        ap_aging=ap_aging,
        tax_summary=DashboardTaxSummary(
            tax_year=tax_year,
            vat_payable_ytd=_fmt(vat_ytd),
            surtax_payable_ytd=_fmt(surtax_ytd),
            cit_payable_ytd=_fmt(cit_ytd),
            stamp_duty_ytd=_fmt(stamp_ytd),
            iit_withheld_ytd=_fmt(iit_ytd),
            total_tax_ytd=_fmt(total_tax_ytd),
            total_reduction_ytd=_fmt(total_red_ytd),
            latest_health_scan=scan_snap,
        ),
        todos=todos,
        subscription=DashboardSubscriptionSummary(
            plan=tenant.plan,
            status=tenant.status,
            expires_at=tenant.expires_at.isoformat() if tenant.expires_at else None,
            subscription_expired=sub_expired,
            days_until_expiry=sub_days,
            books_used=books_used,
            max_books=tenant.max_books,
            members_used=members_used,
            max_members=tenant.max_members,
            storage_used_mb=f"{storage_used_mb:.2f}",
            storage_quota_mb=tenant.storage_quota_mb,
        ),
    )
