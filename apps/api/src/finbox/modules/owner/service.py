"""一人公司股东往来与个人垫付报销领域服务。"""

import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.audit import record_audit
from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import (
    ConflictAppError,
    ForbiddenAppError,
    NotFoundAppError,
    ValidationAppError,
)
from finbox.models.book import AuxType, Book
from finbox.models.ledger import Account, PeriodAccountBalance, Voucher
from finbox.models.owner import (
    OwnerCapitalContribution,
    OwnerCapitalProfile,
    OwnerTransaction,
    OwnerTxStatus,
    OwnerTxType,
)
from finbox.models.tax import StampDutyEntry
from finbox.modules.invoice.service import resolve_aux_for_account
from finbox.modules.ledger.locks_service import assert_not_locked
from finbox.modules.ledger.schemas import CreateVoucherRequest, VoucherLineInput
from finbox.modules.ledger.voucher_service import (
    approve_voucher,
    create_voucher_draft,
    format_voucher_no,
    post_voucher,
)
from finbox.modules.owner.schemas import (
    CreateOwnerCapitalContributionRequest,
    CreateOwnerTransactionRequest,
    OwnerCapitalContributionItem,
    OwnerCapitalProfileItem,
    OwnerCapitalResponse,
    OwnerCapitalSummaryMetrics,
    OwnerLedgerResponse,
    OwnerSummaryMetrics,
    OwnerTransactionItem,
    UpdateOwnerCapitalProfileRequest,
)
from finbox.modules.tax.schemas import CreateStampDutyEntryRequest
from finbox.modules.tax.service import create_stamp_duty_entry

_CHIEF_ROLES = {"OWNER", "ADMIN", "CHIEF_ACCOUNTANT"}
_VOUCHER_ROLES = {"OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT"}

_TX_LABELS: dict[str, str] = {
    OwnerTxType.ADVANCE_EXPENSE.value: "股东垫付费用",
    OwnerTxType.REIMBURSEMENT.value: "公户偿还垫付",
    OwnerTxType.OWNER_LOAN_IN.value: "股东借入周转",
    OwnerTxType.OWNER_LOAN_OUT.value: "股东临时借款",
    OwnerTxType.OWNER_REPAY_IN.value: "股东归还借款",
}


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _default_expense_code(standard: str) -> str:
    return "660202" if standard == "ENTERPRISE" else "560202"


async def _load_account_by_code(
    db: AsyncSession, *, book_id: uuid.UUID, code: str, label: str
) -> Account:
    acct = (
        await db.execute(
            select(Account).where(Account.book_id == book_id, Account.code == code)
        )
    ).scalar_one_or_none()
    if acct is None or not acct.is_active:
        raise ValidationAppError(
            f"未找到启用的{label}科目（{code}）",
            error_code="ACCOUNT_NOT_FOUND",
        )
    if not acct.is_leaf:
        raise ValidationAppError(
            f"{label}科目（{code} {acct.name}）为父级科目，请选择末级明细科目",
            error_code="ACCOUNT_NOT_LEAF",
        )
    return acct


async def _latest_account_net_balance(
    db: AsyncSession, *, book_id: uuid.UUID, code: str, credit_normal: bool
) -> Decimal:
    acct = (
        await db.execute(
            select(Account).where(Account.book_id == book_id, Account.code == code)
        )
    ).scalar_one_or_none()
    if acct is None:
        return ZERO_MONEY
    row = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book_id,
                PeriodAccountBalance.account_id == acct.id,
                PeriodAccountBalance.aux_hash == "",
            )
            .order_by(PeriodAccountBalance.period.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return ZERO_MONEY
    dr = to_money(row.ending_debit)
    cr = to_money(row.ending_credit)
    return (cr - dr) if credit_normal else (dr - cr)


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


async def _load_account_names(
    db: AsyncSession, book_id: uuid.UUID, codes: set[str]
) -> dict[str, str]:
    if not codes:
        return {}
    rows = (
        await db.execute(
            select(Account.code, Account.name).where(
                Account.book_id == book_id, Account.code.in_(codes)
            )
        )
    ).all()
    return {c: n for c, n in rows}


def _to_item(
    tx: OwnerTransaction,
    *,
    vmap: dict[uuid.UUID, str],
    amap: dict[str, str],
) -> OwnerTransactionItem:
    return OwnerTransactionItem(
        id=tx.id,
        tx_type=tx.tx_type,
        tx_date=tx.tx_date,
        period=tx.period,
        counterparty_name=tx.counterparty_name,
        expense_account_code=tx.expense_account_code,
        expense_account_name=amap.get(tx.expense_account_code)
        if tx.expense_account_code
        else None,
        bank_account_code=tx.bank_account_code,
        amount=_fmt(tx.amount),
        payment_channel=tx.payment_channel,
        has_invoice=tx.has_invoice,
        invoice_no=tx.invoice_no,
        summary=tx.summary,
        status=tx.status,
        voucher_id=tx.voucher_id,
        voucher_no_display=vmap.get(tx.voucher_id) if tx.voucher_id else None,
        created_at=tx.created_at,
    )


async def list_owner_ledger(
    db: AsyncSession,
    *,
    book: Book,
    period: str | None = None,
    tx_type: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> OwnerLedgerResponse:
    all_rows = (
        await db.execute(
            select(OwnerTransaction)
            .where(OwnerTransaction.book_id == book.id)
            .order_by(OwnerTransaction.tx_date.desc(), OwnerTransaction.created_at.desc())
        )
    ).scalars().all()

    total_adv = ZERO_MONEY
    total_reimb = ZERO_MONEY
    total_loan_in = ZERO_MONEY
    total_loan_out = ZERO_MONEY
    total_repay_in = ZERO_MONEY
    unvouchered = 0
    missing_inv = 0
    cur_year = int(book.current_period[:4])
    cur_month = int(book.current_period[5:7])
    has_prior_year_loan_out = False

    for r in all_rows:
        amt = to_money(r.amount)
        if r.tx_type == OwnerTxType.ADVANCE_EXPENSE.value:
            total_adv += amt
            if not r.has_invoice:
                missing_inv += 1
        elif r.tx_type == OwnerTxType.REIMBURSEMENT.value:
            total_reimb += amt
        elif r.tx_type == OwnerTxType.OWNER_LOAN_IN.value:
            total_loan_in += amt
        elif r.tx_type == OwnerTxType.OWNER_LOAN_OUT.value:
            total_loan_out += amt
            if r.tx_date.year < cur_year:
                has_prior_year_loan_out = True
        elif r.tx_type == OwnerTxType.OWNER_REPAY_IN.value:
            total_repay_in += amt
        if r.status == OwnerTxStatus.DRAFT.value:
            unvouchered += 1

    company_owes = max(ZERO_MONEY, total_adv + total_loan_in - total_reimb)
    owner_owes = max(ZERO_MONEY, total_loan_out - total_repay_in)
    net_balance = company_owes - owner_owes

    year_end_risk = False
    risk_msg = ""
    if owner_owes > ZERO_MONEY and (cur_month >= 11 or has_prior_year_loan_out):
        year_end_risk = True
        risk_msg = (
            f"股东尚欠公司 ¥{_fmt(owner_owes)}，请务必在当年 12 月 31 日前归还，"
            "避免跨年被税务机关视同分红补征 20% 个人所得税。"
        )
    elif owner_owes > ZERO_MONEY:
        risk_msg = f"股东当前临时借款余额 ¥{_fmt(owner_owes)}，建议年底前结清以防范公私混同风险。"

    bal_2241 = await _latest_account_net_balance(
        db, book_id=book.id, code="2241", credit_normal=True
    )
    bal_1221 = await _latest_account_net_balance(
        db, book_id=book.id, code="1221", credit_normal=False
    )

    filtered: list[OwnerTransaction] = []
    kw = (keyword or "").strip().lower()
    for r in all_rows:
        if period and r.period != period:
            continue
        if tx_type and r.tx_type != tx_type:
            continue
        if status and r.status != status:
            continue
        if kw and (
            kw not in r.summary.lower()
            and kw not in r.counterparty_name.lower()
            and kw not in r.invoice_no.lower()
        ):
            continue
        filtered.append(r)

    vids = {r.voucher_id for r in filtered if r.voucher_id is not None}
    exp_codes = {r.expense_account_code for r in filtered if r.expense_account_code}
    vmap = await _load_voucher_nos(db, vids)
    amap = await _load_account_names(db, book.id, exp_codes)

    return OwnerLedgerResponse(
        summary=OwnerSummaryMetrics(
            company_owes_owner=_fmt(company_owes),
            owner_owes_company=_fmt(owner_owes),
            net_balance=_fmt(net_balance),
            total_advances=_fmt(total_adv),
            total_reimbursements=_fmt(total_reimb),
            total_loans_in=_fmt(total_loan_in),
            total_loans_out=_fmt(total_loan_out),
            total_repays_in=_fmt(total_repay_in),
            unvouchered_count=unvouchered,
            missing_invoice_count=missing_inv,
            year_end_dividend_risk=year_end_risk,
            risk_message=risk_msg,
            ledger_2241_credit_balance=_fmt(bal_2241),
            ledger_1221_debit_balance=_fmt(bal_1221),
        ),
        items=[_to_item(r, vmap=vmap, amap=amap) for r in filtered],
    )


async def generate_voucher_for_owner_tx(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    actor_role: str | None,
    tx_id: uuid.UUID,
    auto_post: bool = False,
    ip_address: str | None = None,
) -> OwnerTransactionItem:
    tx = (
        await db.execute(
            select(OwnerTransaction)
            .where(OwnerTransaction.book_id == book.id, OwnerTransaction.id == tx_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if tx is None:
        raise NotFoundAppError("股东往来记录不存在", error_code="OWNER_TX_NOT_FOUND")
    if tx.status != OwnerTxStatus.DRAFT.value or tx.voucher_id is not None:
        raise ConflictAppError("该记录已生成凭证，请勿重复操作", error_code="OWNER_TX_VOUCHERED")

    await assert_not_locked(
        db, book_id=book.id, tx_date=tx.tx_date, period=tx.period, module="LEDGER"
    )

    amt = to_money(tx.amount)
    label = _TX_LABELS.get(tx.tx_type, tx.tx_type)
    v_summary = tx.summary.strip() or f"{label}（{tx.counterparty_name}）"

    if tx.tx_type == OwnerTxType.ADVANCE_EXPENSE.value:
        exp_code = tx.expense_account_code or _default_expense_code(book.accounting_standard)
        dr_acct = await _load_account_by_code(db, book_id=book.id, code=exp_code, label="费用")
        cr_acct = await _load_account_by_code(
            db, book_id=book.id, code="2241", label="其他应付款"
        )
    elif tx.tx_type == OwnerTxType.REIMBURSEMENT.value:
        dr_acct = await _load_account_by_code(
            db, book_id=book.id, code="2241", label="其他应付款"
        )
        cr_acct = await _load_account_by_code(
            db, book_id=book.id, code=tx.bank_account_code, label="资金"
        )
    elif tx.tx_type == OwnerTxType.OWNER_LOAN_IN.value:
        dr_acct = await _load_account_by_code(
            db, book_id=book.id, code=tx.bank_account_code, label="资金"
        )
        cr_acct = await _load_account_by_code(
            db, book_id=book.id, code="2241", label="其他应付款"
        )
    elif tx.tx_type == OwnerTxType.OWNER_LOAN_OUT.value:
        dr_acct = await _load_account_by_code(
            db, book_id=book.id, code="1221", label="其他应收款"
        )
        cr_acct = await _load_account_by_code(
            db, book_id=book.id, code=tx.bank_account_code, label="资金"
        )
    else:
        dr_acct = await _load_account_by_code(
            db, book_id=book.id, code=tx.bank_account_code, label="资金"
        )
        cr_acct = await _load_account_by_code(
            db, book_id=book.id, code="1221", label="其他应收款"
        )

    party_name = (tx.counterparty_name or "").strip() or "股东本人"
    dr_aux = await resolve_aux_for_account(
        db,
        book=book,
        account=dr_acct,
        counterparty_name=party_name,
        party_hint=AuxType.EMPLOYEE.value,
        auto_create_aux=True,
    )
    cr_aux = await resolve_aux_for_account(
        db,
        book=book,
        account=cr_acct,
        counterparty_name=party_name,
        party_hint=AuxType.EMPLOYEE.value,
        auto_create_aux=True,
    )

    v_req = CreateVoucherRequest(
        voucher_date=tx.tx_date,
        voucher_word="记",
        summary=v_summary,
        attachment_count=1 if tx.has_invoice else 0,
        lines=[
            VoucherLineInput(
                account_id=dr_acct.id,
                summary=v_summary,
                debit_amount=amt,
                credit_amount=ZERO_MONEY,
                aux_items=dr_aux,
            ),
            VoucherLineInput(
                account_id=cr_acct.id,
                summary=v_summary,
                debit_amount=ZERO_MONEY,
                credit_amount=amt,
                aux_items=cr_aux,
            ),
        ],
    )
    voucher = await create_voucher_draft(
        db,
        book=book,
        actor_user_id=actor_user_id,
        payload=v_req,
        source_type="MANUAL",
        source_id=tx.id,
        ip_address=ip_address,
    )
    if auto_post and actor_role in _CHIEF_ROLES:
        await approve_voucher(
            db, book=book, actor_user_id=actor_user_id, voucher_id=voucher.id, ip_address=ip_address
        )
        voucher = await post_voucher(
            db, book=book, actor_user_id=actor_user_id, voucher_id=voucher.id, ip_address=ip_address
        )

    tx.status = OwnerTxStatus.VOUCHERED.value
    tx.voucher_id = voucher.id
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="OWNER_TX_VOUCHERED",
        entity_type="OWNER_TRANSACTION",
        entity_id=tx.id,
        after_data={"voucher_id": str(voucher.id), "voucher_no": voucher.voucher_no_display},
        ip_address=ip_address,
    )
    amap = await _load_account_names(
        db, book.id, {tx.expense_account_code} if tx.expense_account_code else set()
    )
    return _to_item(tx, vmap={voucher.id: voucher.voucher_no_display}, amap=amap)


async def create_owner_transaction(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    actor_role: str | None,
    payload: CreateOwnerTransactionRequest,
    ip_address: str | None = None,
) -> OwnerTransactionItem:
    if payload.generate_voucher and actor_role not in _VOUCHER_ROLES:
        raise ForbiddenAppError(
            "当前角色无权生成记账凭证",
            error_code="FORBIDDEN_VOUCHER_ROLE",
        )
    exp_code: str | None = None
    if payload.tx_type == "ADVANCE_EXPENSE":
        exp_code = (payload.expense_account_code or "").strip() or _default_expense_code(
            book.accounting_standard
        )
        await _load_account_by_code(db, book_id=book.id, code=exp_code, label="费用")
    else:
        await _load_account_by_code(
            db, book_id=book.id, code=payload.bank_account_code, label="资金"
        )

    period = payload.tx_date.strftime("%Y-%m")
    tx = OwnerTransaction(
        tenant_id=book.tenant_id,
        book_id=book.id,
        tx_type=payload.tx_type,
        tx_date=payload.tx_date,
        period=period,
        counterparty_name=payload.counterparty_name,
        expense_account_code=exp_code,
        bank_account_code=payload.bank_account_code,
        amount=to_money(payload.amount),
        payment_channel=payload.payment_channel,
        has_invoice=payload.has_invoice,
        invoice_no=payload.invoice_no.strip(),
        summary=payload.summary.strip() or _TX_LABELS.get(payload.tx_type, ""),
        status=OwnerTxStatus.DRAFT.value,
        created_by=actor_user_id,
    )
    db.add(tx)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="OWNER_TX_CREATED",
        entity_type="OWNER_TRANSACTION",
        entity_id=tx.id,
        after_data={
            "tx_type": tx.tx_type,
            "tx_date": tx.tx_date.isoformat(),
            "amount": _fmt(tx.amount),
        },
        ip_address=ip_address,
    )

    if payload.generate_voucher:
        return await generate_voucher_for_owner_tx(
            db,
            book=book,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            tx_id=tx.id,
            auto_post=payload.auto_post,
            ip_address=ip_address,
        )

    amap = await _load_account_names(db, book.id, {exp_code} if exp_code else set())
    return _to_item(tx, vmap={}, amap=amap)


async def delete_owner_transaction(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    tx_id: uuid.UUID,
    ip_address: str | None = None,
) -> dict[str, object]:
    tx = (
        await db.execute(
            select(OwnerTransaction).where(
                OwnerTransaction.book_id == book.id, OwnerTransaction.id == tx_id
            )
        )
    ).scalar_one_or_none()
    if tx is None:
        raise NotFoundAppError("股东往来记录不存在", error_code="OWNER_TX_NOT_FOUND")
    if tx.status != OwnerTxStatus.DRAFT.value:
        raise ConflictAppError(
            "已生成凭证的往来记录不可直接删除，请先在凭证页红字冲销",
            error_code="OWNER_TX_VOUCHERED",
        )
    before = {"tx_type": tx.tx_type, "amount": _fmt(tx.amount), "summary": tx.summary}
    await db.delete(tx)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="OWNER_TX_DELETED",
        entity_type="OWNER_TRANSACTION",
        entity_id=tx_id,
        before_data=before,
        ip_address=ip_address,
    )
    return {"deleted": True, "id": str(tx_id)}


# ---------------- 5 年实缴资本追踪 ----------------


def _add_five_years(d: date) -> date:
    try:
        return d.replace(year=d.year + 5)
    except ValueError:
        return date(d.year + 5, 2, 28)


def _equity_account_code(standard: str) -> str:
    return "4001" if standard == "ENTERPRISE" else "3001"


def _to_contrib_item(
    row: OwnerCapitalContribution, *, vmap: dict[uuid.UUID, str]
) -> OwnerCapitalContributionItem:
    return OwnerCapitalContributionItem(
        id=row.id,
        contribution_date=row.contribution_date,
        period=row.period,
        shareholder_name=row.shareholder_name,
        method=row.method,
        amount=_fmt(row.amount),
        bank_account_code=row.bank_account_code,
        bank_receipt_no=row.bank_receipt_no,
        summary=row.summary,
        status=row.status,
        voucher_id=row.voucher_id,
        voucher_no_display=vmap.get(row.voucher_id) if row.voucher_id else None,
        stamp_duty_entry_id=row.stamp_duty_entry_id,
        created_at=row.created_at,
    )


async def get_owner_capital(db: AsyncSession, *, book: Book) -> OwnerCapitalResponse:
    profile = (
        await db.execute(
            select(OwnerCapitalProfile).where(OwnerCapitalProfile.book_id == book.id)
        )
    ).scalar_one_or_none()
    contribs = (
        await db.execute(
            select(OwnerCapitalContribution)
            .where(OwnerCapitalContribution.book_id == book.id)
            .order_by(
                OwnerCapitalContribution.contribution_date.desc(),
                OwnerCapitalContribution.created_at.desc(),
            )
        )
    ).scalars().all()

    subscribed = to_money(profile.subscribed_capital) if profile else ZERO_MONEY
    est_date = profile.established_date if profile else None
    deadline = profile.paid_in_deadline if profile else None
    sh_name = profile.shareholder_name if profile else "股东本人"
    note = profile.note if profile else ""

    paid_in = sum((to_money(c.amount) for c in contribs), ZERO_MONEY)
    remaining = max(ZERO_MONEY, subscribed - paid_in)
    if subscribed > ZERO_MONEY:
        ratio = (paid_in * Decimal("100") / subscribed).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        ratio = min(Decimal("100.00"), max(Decimal("0.00"), ratio))
    else:
        ratio = Decimal("0.00")

    days_left: int | None = None
    is_overdue = False
    if deadline is not None:
        days_left = (deadline - date.today()).days
        is_overdue = days_left < 0 and remaining > ZERO_MONEY

    eq_code = _equity_account_code(book.accounting_standard)
    eq_bal = await _latest_account_net_balance(
        db, book_id=book.id, code=eq_code, credit_normal=True
    )
    unvouchered = sum(1 for c in contribs if c.status == OwnerTxStatus.DRAFT.value)
    vids = {c.voucher_id for c in contribs if c.voucher_id is not None}
    vmap = await _load_voucher_nos(db, vids)

    return OwnerCapitalResponse(
        profile=OwnerCapitalProfileItem(
            subscribed_capital=_fmt(subscribed),
            established_date=est_date,
            paid_in_deadline=deadline,
            shareholder_name=sh_name,
            note=note,
        ),
        summary=OwnerCapitalSummaryMetrics(
            subscribed_capital=_fmt(subscribed),
            paid_in_total=_fmt(paid_in),
            remaining_capital=_fmt(remaining),
            completion_ratio_pct=f"{ratio:.2f}",
            days_to_deadline=days_left,
            is_overdue=is_overdue,
            equity_account_code=eq_code,
            ledger_equity_credit_balance=_fmt(eq_bal),
            contribution_count=len(contribs),
            unvouchered_count=unvouchered,
        ),
        contributions=[_to_contrib_item(c, vmap=vmap) for c in contribs],
    )


async def upsert_owner_capital_profile(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: UpdateOwnerCapitalProfileRequest,
    ip_address: str | None = None,
) -> OwnerCapitalResponse:
    deadline = payload.paid_in_deadline
    if deadline is None and payload.established_date is not None:
        deadline = _add_five_years(payload.established_date)

    profile = (
        await db.execute(
            select(OwnerCapitalProfile).where(OwnerCapitalProfile.book_id == book.id)
        )
    ).scalar_one_or_none()
    if profile is None:
        profile = OwnerCapitalProfile(
            tenant_id=book.tenant_id,
            book_id=book.id,
            subscribed_capital=to_money(payload.subscribed_capital),
            established_date=payload.established_date,
            paid_in_deadline=deadline,
            shareholder_name=payload.shareholder_name,
            note=payload.note.strip(),
        )
        db.add(profile)
    else:
        profile.subscribed_capital = to_money(payload.subscribed_capital)
        profile.established_date = payload.established_date
        profile.paid_in_deadline = deadline
        profile.shareholder_name = payload.shareholder_name
        profile.note = payload.note.strip()
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="OWNER_CAPITAL_PROFILE_UPDATED",
        entity_type="OWNER_CAPITAL_PROFILE",
        entity_id=profile.id,
        after_data={
            "subscribed_capital": _fmt(profile.subscribed_capital),
            "paid_in_deadline": deadline.isoformat() if deadline else None,
        },
        ip_address=ip_address,
    )
    return await get_owner_capital(db, book=book)


async def generate_voucher_for_capital_contribution(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    actor_role: str | None,
    contrib_id: uuid.UUID,
    auto_post: bool = False,
    ip_address: str | None = None,
) -> OwnerCapitalContributionItem:
    contrib = (
        await db.execute(
            select(OwnerCapitalContribution)
            .where(
                OwnerCapitalContribution.book_id == book.id,
                OwnerCapitalContribution.id == contrib_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if contrib is None:
        raise NotFoundAppError("实缴出资记录不存在", error_code="CAPITAL_CONTRIB_NOT_FOUND")
    if contrib.status != OwnerTxStatus.DRAFT.value or contrib.voucher_id is not None:
        raise ConflictAppError(
            "该出资记录已生成凭证，请勿重复操作", error_code="CAPITAL_CONTRIB_VOUCHERED"
        )

    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=contrib.contribution_date,
        period=contrib.period,
        module="LEDGER",
    )
    eq_code = _equity_account_code(book.accounting_standard)
    dr_acct = await _load_account_by_code(
        db, book_id=book.id, code=contrib.bank_account_code, label="资金"
    )
    cr_acct = await _load_account_by_code(db, book_id=book.id, code=eq_code, label="实收资本")
    party_name = (contrib.shareholder_name or "").strip() or "股东本人"
    dr_aux = await resolve_aux_for_account(
        db,
        book=book,
        account=dr_acct,
        counterparty_name=party_name,
        party_hint=AuxType.EMPLOYEE.value,
        auto_create_aux=True,
    )
    cr_aux = await resolve_aux_for_account(
        db,
        book=book,
        account=cr_acct,
        counterparty_name=party_name,
        party_hint=AuxType.EMPLOYEE.value,
        auto_create_aux=True,
    )
    amt = to_money(contrib.amount)
    v_summary = contrib.summary.strip() or f"收到股东实缴出资（{party_name}）"
    v_req = CreateVoucherRequest(
        voucher_date=contrib.contribution_date,
        voucher_word="记",
        summary=v_summary,
        attachment_count=1 if contrib.bank_receipt_no.strip() else 0,
        lines=[
            VoucherLineInput(
                account_id=dr_acct.id,
                summary=v_summary,
                debit_amount=amt,
                credit_amount=ZERO_MONEY,
                aux_items=dr_aux,
            ),
            VoucherLineInput(
                account_id=cr_acct.id,
                summary=v_summary,
                debit_amount=ZERO_MONEY,
                credit_amount=amt,
                aux_items=cr_aux,
            ),
        ],
    )
    voucher = await create_voucher_draft(
        db,
        book=book,
        actor_user_id=actor_user_id,
        payload=v_req,
        source_type="MANUAL",
        source_id=contrib.id,
        ip_address=ip_address,
    )
    if auto_post and actor_role in _CHIEF_ROLES:
        await approve_voucher(
            db,
            book=book,
            actor_user_id=actor_user_id,
            voucher_id=voucher.id,
            ip_address=ip_address,
        )
        voucher = await post_voucher(
            db,
            book=book,
            actor_user_id=actor_user_id,
            voucher_id=voucher.id,
            ip_address=ip_address,
        )

    contrib.status = OwnerTxStatus.VOUCHERED.value
    contrib.voucher_id = voucher.id
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="OWNER_CAPITAL_VOUCHERED",
        entity_type="OWNER_CAPITAL_CONTRIBUTION",
        entity_id=contrib.id,
        after_data={"voucher_id": str(voucher.id), "voucher_no": voucher.voucher_no_display},
        ip_address=ip_address,
    )
    return _to_contrib_item(contrib, vmap={voucher.id: voucher.voucher_no_display})


async def create_owner_capital_contribution(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    actor_role: str | None,
    payload: CreateOwnerCapitalContributionRequest,
    ip_address: str | None = None,
) -> OwnerCapitalContributionItem:
    if payload.generate_voucher and actor_role not in _VOUCHER_ROLES:
        raise ForbiddenAppError(
            "当前角色无权生成记账凭证",
            error_code="FORBIDDEN_VOUCHER_ROLE",
        )
    if payload.record_stamp_duty and actor_role not in _VOUCHER_ROLES:
        raise ForbiddenAppError(
            "当前角色无权联动登记印花税台账",
            error_code="FORBIDDEN_TAX_ROLE",
        )
    eq_code = _equity_account_code(book.accounting_standard)
    await _load_account_by_code(
        db, book_id=book.id, code=payload.bank_account_code, label="资金"
    )
    await _load_account_by_code(db, book_id=book.id, code=eq_code, label="实收资本")

    period = payload.contribution_date.strftime("%Y-%m")
    contrib = OwnerCapitalContribution(
        tenant_id=book.tenant_id,
        book_id=book.id,
        contribution_date=payload.contribution_date,
        period=period,
        shareholder_name=payload.shareholder_name,
        method=payload.method,
        amount=to_money(payload.amount),
        bank_account_code=payload.bank_account_code,
        bank_receipt_no=payload.bank_receipt_no.strip(),
        summary=payload.summary.strip() or f"股东实缴出资（{payload.shareholder_name}）",
        status=OwnerTxStatus.DRAFT.value,
        created_by=actor_user_id,
    )
    db.add(contrib)
    await db.flush()

    if payload.record_stamp_duty:
        sd = await create_stamp_duty_entry(
            db,
            book=book,
            actor_user_id=actor_user_id,
            payload=CreateStampDutyEntryRequest(
                tax_kind="STAMP_DUTY",
                tax_item_code="CAPITAL_BOOK",
                sign_date=payload.contribution_date,
                taxable_amount=to_money(payload.amount),
                counterparty_name=payload.shareholder_name,
                contract_no=payload.bank_receipt_no.strip(),
                remark=f"股东实缴出资（{payload.shareholder_name}）",
            ),
            ip_address=ip_address,
        )
        contrib.stamp_duty_entry_id = sd.id
        await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="OWNER_CAPITAL_CONTRIB_CREATED",
        entity_type="OWNER_CAPITAL_CONTRIBUTION",
        entity_id=contrib.id,
        after_data={
            "amount": _fmt(contrib.amount),
            "contribution_date": contrib.contribution_date.isoformat(),
            "stamp_duty_entry_id": (
                str(contrib.stamp_duty_entry_id) if contrib.stamp_duty_entry_id else None
            ),
        },
        ip_address=ip_address,
    )

    if payload.generate_voucher:
        return await generate_voucher_for_capital_contribution(
            db,
            book=book,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            contrib_id=contrib.id,
            auto_post=payload.auto_post,
            ip_address=ip_address,
        )

    return _to_contrib_item(contrib, vmap={})


async def delete_owner_capital_contribution(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    contrib_id: uuid.UUID,
    ip_address: str | None = None,
) -> dict[str, object]:
    contrib = (
        await db.execute(
            select(OwnerCapitalContribution)
            .where(
                OwnerCapitalContribution.book_id == book.id,
                OwnerCapitalContribution.id == contrib_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if contrib is None:
        raise NotFoundAppError("实缴出资记录不存在", error_code="CAPITAL_CONTRIB_NOT_FOUND")
    if contrib.status != OwnerTxStatus.DRAFT.value or contrib.voucher_id is not None:
        raise ConflictAppError(
            "已生成凭证的出资记录不可直接删除，请先删除草稿凭证或红字冲销",
            error_code="CAPITAL_CONTRIB_VOUCHERED",
        )

    sd: StampDutyEntry | None = None
    if contrib.stamp_duty_entry_id is not None:
        sd = (
            await db.execute(
                select(StampDutyEntry)
                .where(
                    StampDutyEntry.book_id == book.id,
                    StampDutyEntry.id == contrib.stamp_duty_entry_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if sd is not None:
            if sd.voucher_id is not None:
                raise ConflictAppError(
                    "关联的营业账簿印花税记录已生成凭证，"
                    "请先删除印花税草稿凭证后再删除出资记录",
                    error_code="CAPITAL_STAMP_DUTY_VOUCHERED",
                )
            await assert_not_locked(
                db,
                book_id=book.id,
                tx_date=sd.sign_date,
                period=sd.period,
                module="TAX",
            )

    deleted_sd_id = str(sd.id) if sd is not None else None
    before = {
        "amount": _fmt(contrib.amount),
        "summary": contrib.summary,
        "deleted_stamp_duty_entry_id": deleted_sd_id,
    }
    await db.delete(contrib)
    await db.flush()
    if sd is not None:
        await db.delete(sd)
        await db.flush()
        await record_audit(
            db,
            tenant_id=book.tenant_id,
            book_id=book.id,
            actor_user_id=actor_user_id,
            action="STAMP_DUTY_DELETED",
            entity_type="STAMP_DUTY_ENTRY",
            entity_id=sd.id,
            before_data={"tax_item_code": sd.tax_item_code, "net_tax": _fmt(sd.net_tax)},
            ip_address=ip_address,
        )
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="OWNER_CAPITAL_CONTRIB_DELETED",
        entity_type="OWNER_CAPITAL_CONTRIBUTION",
        entity_id=contrib_id,
        before_data=before,
        ip_address=ip_address,
    )
    return {"deleted": True, "id": str(contrib_id)}
