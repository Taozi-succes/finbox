"""轻量业务合同、印花税联动、原件归档与多对多核销领域服务。"""

import hashlib
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from finbox.core.audit import record_audit
from finbox.core.config import get_settings
from finbox.core.features import enforce_storage_quota
from finbox.core.money import ZERO_MONEY, to_money, to_rate
from finbox.core.responses import (
    ConflictAppError,
    ForbiddenAppError,
    NotFoundAppError,
    ValidationAppError,
)
from finbox.core.storage import (
    build_contract_file_key,
    get_object,
    put_object,
)
from finbox.models.banking import BankTransaction, BankTxnDirection, BankTxnStatus
from finbox.models.book import AuxiliaryItem, AuxType, Book
from finbox.models.contract import (
    Contract,
    ContractDirection,
    ContractInvoiceLink,
    ContractMilestone,
    ContractPaymentLink,
    ContractStampDutyItem,
    ContractStatus,
)
from finbox.models.invoice import Invoice, InvoiceDirection, InvoiceStatus
from finbox.models.tax import StampDutyEntry
from finbox.modules.contract.schemas import (
    CandidateBankTxnItem,
    CandidateInvoiceItem,
    ContractCandidatesResponse,
    ContractDetailResponse,
    ContractInvoiceLinkItem,
    ContractListItem,
    ContractListResponse,
    ContractMilestoneInput,
    ContractMilestoneItem,
    ContractPaymentLinkItem,
    ContractSummaryMetrics,
    CreateContractRequest,
    LinkContractInvoiceRequest,
    LinkContractPaymentRequest,
    RecordContractStampDutyRequest,
    UpdateContractRequest,
)
from finbox.modules.ledger.locks_service import assert_not_locked
from finbox.modules.tax.schemas import CreateStampDutyEntryRequest
from finbox.modules.tax.service import create_stamp_duty_entry

_TWO = Decimal("0.01")
_SMALL_SCALE_QUARTER_EXEMPT = Decimal("300000.00")
_VOUCHER_ROLES = {"OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT"}
_ALLOWED_CONTRACT_EXTS = {".pdf", ".docx", ".txt", ".md"}


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _fmt_rate(val: Decimal | None) -> str | None:
    if val is None:
        return None
    return f"{to_rate(val):.6f}"


def _resolve_amounts(
    *,
    total_amount: Decimal,
    tax_rate: Decimal | None,
    amount_excl_tax: Decimal | None,
    tax_amount: Decimal | None,
) -> tuple[Decimal, Decimal | None, Decimal, Decimal]:
    total = to_money(total_amount)
    if total <= ZERO_MONEY:
        raise ValidationAppError("合同含税总额必须大于 0", error_code="INVALID_CONTRACT_AMOUNT")
    rate = to_rate(tax_rate) if tax_rate is not None else None

    if amount_excl_tax is not None and tax_amount is not None:
        excl = to_money(amount_excl_tax)
        tax = to_money(tax_amount)
        if excl + tax != total:
            raise ValidationAppError(
                f"不含税金额（{_fmt(excl)}）+ 税额（{_fmt(tax)}）必须等于合同总额（{_fmt(total)}）",
                error_code="CONTRACT_AMOUNT_SUM_MISMATCH",
            )
        return total, rate, excl, tax

    if amount_excl_tax is not None:
        excl = to_money(amount_excl_tax)
        if excl > total:
            raise ValidationAppError(
                "不含税金额不能大于合同含税总额", error_code="INVALID_CONTRACT_AMOUNT"
            )
        return total, rate, excl, total - excl

    if tax_amount is not None:
        tax = to_money(tax_amount)
        if tax > total:
            raise ValidationAppError(
                "税额不能大于合同含税总额", error_code="INVALID_CONTRACT_AMOUNT"
            )
        return total, rate, total - tax, tax

    if rate is not None and rate > Decimal("0"):
        excl = (total / (Decimal("1") + rate)).quantize(_TWO, rounding=ROUND_HALF_UP)
        return total, rate, excl, total - excl

    return total, rate, total, ZERO_MONEY


async def _next_contract_no(db: AsyncSession, *, book_id: uuid.UUID, sign_date: date) -> str:
    prefix = f"HT-{sign_date.strftime('%Y%m')}-"
    existing = (
        await db.execute(
            select(Contract.contract_no).where(
                Contract.book_id == book_id,
                Contract.contract_no.like(f"{prefix}%"),
            )
        )
    ).scalars().all()
    max_seq = 0
    for code in existing:
        tail = code[len(prefix) :]
        if tail.isdigit():
            max_seq = max(max_seq, int(tail))
    return f"{prefix}{max_seq + 1:04d}"


async def _ensure_counterparty_aux(
    db: AsyncSession,
    *,
    book: Book,
    direction: str,
    name: str,
    tax_no: str,
) -> uuid.UUID:
    aux_type = (
        AuxType.CUSTOMER.value
        if direction == ContractDirection.SALES.value
        else AuxType.SUPPLIER.value
    )
    clean_name = name.strip()[:128]
    clean_tax = tax_no.strip().upper()[:32]
    found: AuxiliaryItem | None = None
    if clean_tax:
        found = (
            await db.execute(
                select(AuxiliaryItem).where(
                    AuxiliaryItem.book_id == book.id,
                    AuxiliaryItem.aux_type == aux_type,
                    AuxiliaryItem.tax_no == clean_tax,
                )
            )
        ).scalars().first()
    if found is None:
        found = (
            await db.execute(
                select(AuxiliaryItem).where(
                    AuxiliaryItem.book_id == book.id,
                    AuxiliaryItem.aux_type == aux_type,
                    AuxiliaryItem.name == clean_name,
                )
            )
        ).scalars().first()
    if found is not None:
        return found.id

    prefix = "CUST-" if aux_type == AuxType.CUSTOMER.value else "SUPP-"
    existing_codes = (
        await db.execute(
            select(AuxiliaryItem.code).where(
                AuxiliaryItem.book_id == book.id,
                AuxiliaryItem.aux_type == aux_type,
                AuxiliaryItem.code.like(f"{prefix}%"),
            )
        )
    ).scalars().all()
    seq = 1
    for c in existing_codes:
        tail = c[len(prefix) :]
        if tail.isdigit():
            seq = max(seq, int(tail) + 1)
    created = AuxiliaryItem(
        tenant_id=book.tenant_id,
        book_id=book.id,
        aux_type=aux_type,
        code=f"{prefix}{seq:03d}",
        name=clean_name,
        tax_no=clean_tax or None,
        is_active=True,
    )
    db.add(created)
    await db.flush()
    return created.id


def _compute_milestone_progress(
    milestones: list[ContractMilestone],
    payment_links: list[ContractPaymentLink],
) -> tuple[list[ContractMilestoneItem], Decimal]:
    direct_paid: dict[uuid.UUID, Decimal] = {}
    pool_paid = ZERO_MONEY
    for pay in payment_links:
        amt = to_money(pay.amount)
        if pay.milestone_id is not None:
            direct_paid[pay.milestone_id] = direct_paid.get(pay.milestone_id, ZERO_MONEY) + amt
        else:
            pool_paid += amt

    today = date.today()
    items: list[ContractMilestoneItem] = []
    overdue_total = ZERO_MONEY
    for m in sorted(milestones, key=lambda x: x.stage_no):
        planned = to_money(m.planned_amount)
        paid = min(planned, direct_paid.get(m.id, ZERO_MONEY))
        need = planned - paid
        if need > ZERO_MONEY and pool_paid > ZERO_MONEY:
            take = min(need, pool_paid)
            paid += take
            pool_paid -= take
        remaining = max(ZERO_MONEY, planned - paid)
        if remaining == ZERO_MONEY:
            status = "PAID"
        elif m.due_date is not None and m.due_date < today:
            status = "OVERDUE"
            overdue_total += remaining
        elif paid > ZERO_MONEY:
            status = "PARTIAL"
        else:
            status = "PENDING"
        items.append(
            ContractMilestoneItem(
                id=m.id,
                stage_no=m.stage_no,
                name=m.name,
                ratio_pct=_fmt(m.ratio_pct) if m.ratio_pct is not None else None,
                planned_amount=_fmt(planned),
                due_date=m.due_date,
                trigger_condition=m.trigger_condition,
                paid_amount=_fmt(paid),
                remaining_amount=_fmt(remaining),
                status=status,
            )
        )
    return items, overdue_total


def _compute_contract_metrics(
    c: Contract,
) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal, Decimal, list[ContractMilestoneItem]]:
    total = to_money(c.total_amount)
    invoiced = sum((to_money(lk.allocated_amount) for lk in c.invoice_links), ZERO_MONEY)
    uninvoiced = max(ZERO_MONEY, total - invoiced)
    paid = sum((to_money(lk.amount) for lk in c.payment_links), ZERO_MONEY)
    unpaid = max(ZERO_MONEY, total - paid)
    ar_ap = invoiced - paid
    ms_items, overdue = _compute_milestone_progress(c.milestones, c.payment_links)
    return invoiced, uninvoiced, paid, unpaid, ar_ap, overdue, ms_items


def _to_list_item(c: Contract) -> tuple[ContractListItem, list[ContractMilestoneItem]]:
    invoiced, uninvoiced, paid, unpaid, ar_ap, overdue, ms_items = _compute_contract_metrics(c)
    item = ContractListItem(
        id=c.id,
        contract_no=c.contract_no,
        title=c.title,
        direction=c.direction,
        status=c.status,
        counterparty_name=c.counterparty_name,
        counterparty_tax_no=c.counterparty_tax_no,
        sign_date=c.sign_date,
        start_date=c.start_date,
        end_date=c.end_date,
        total_amount=_fmt(c.total_amount),
        tax_rate=_fmt_rate(c.tax_rate),
        amount_excl_tax=_fmt(c.amount_excl_tax),
        tax_amount=_fmt(c.tax_amount),
        invoiced_amount=_fmt(invoiced),
        uninvoiced_amount=_fmt(uninvoiced),
        paid_amount=_fmt(paid),
        unpaid_amount=_fmt(unpaid),
        ar_ap_balance=_fmt(ar_ap),
        overdue_amount=_fmt(overdue),
        stamp_duty_item_code=c.stamp_duty_item_code,
        stamp_duty_entry_id=c.stamp_duty_entry_id,
        file_name=c.file_name,
        file_format=c.file_format,
        has_file=bool(c.storage_key),
        milestone_count=len(c.milestones),
        invoice_count=len(c.invoice_links),
        payment_count=len(c.payment_links),
        created_at=c.created_at,
    )
    return item, ms_items


def _quarter_bounds(period: str) -> tuple[str, str, str]:
    y_str, m_str = period.split("-")
    year = int(y_str)
    month = int(m_str)
    q = (month - 1) // 3 + 1
    q_start = f"{year:04d}-{(q - 1) * 3 + 1:02d}"
    q_end = f"{year:04d}-{q * 3:02d}"
    return f"{year:04d}-Q{q}", q_start, q_end


async def _load_contract_full(
    db: AsyncSession, *, book_id: uuid.UUID, contract_id: uuid.UUID
) -> Contract:
    stmt = (
        select(Contract)
        .options(
            selectinload(Contract.milestones),
            selectinload(Contract.invoice_links),
            selectinload(Contract.payment_links),
        )
        .where(Contract.book_id == book_id, Contract.id == contract_id)
    )
    contract = (await db.execute(stmt)).scalar_one_or_none()
    if contract is None:
        raise NotFoundAppError("合同记录不存在", error_code="CONTRACT_NOT_FOUND")
    return contract


async def list_contracts(
    db: AsyncSession,
    *,
    book: Book,
    direction: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> ContractListResponse:
    all_rows = (
        await db.execute(
            select(Contract)
            .options(
                selectinload(Contract.milestones),
                selectinload(Contract.invoice_links),
                selectinload(Contract.payment_links),
            )
            .where(Contract.book_id == book.id)
            .order_by(Contract.sign_date.desc(), Contract.created_at.desc())
        )
    ).scalars().all()

    sales_total = ZERO_MONEY
    sales_invoiced = ZERO_MONEY
    sales_uninvoiced = ZERO_MONEY
    sales_paid = ZERO_MONEY
    sales_unpaid = ZERO_MONEY
    sales_ar = ZERO_MONEY
    sales_overdue = ZERO_MONEY
    purchase_total = ZERO_MONEY
    purchase_unpaid = ZERO_MONEY
    purchase_ap = ZERO_MONEY
    active_count = 0
    sd_linked_count = 0
    active_sales_uninvoiced_excl = ZERO_MONEY

    for c in all_rows:
        invoiced, uninvoiced, paid, unpaid, ar_ap, overdue, _ = _compute_contract_metrics(c)
        if c.status == ContractStatus.ACTIVE.value:
            active_count += 1
        if c.stamp_duty_entry_id is not None:
            sd_linked_count += 1
        if c.status == ContractStatus.TERMINATED.value:
            continue
        if c.direction == ContractDirection.SALES.value:
            sales_total += to_money(c.total_amount)
            sales_invoiced += invoiced
            sales_uninvoiced += uninvoiced
            sales_paid += paid
            sales_unpaid += unpaid
            sales_ar += ar_ap
            sales_overdue += overdue
            if (
                c.status == ContractStatus.ACTIVE.value
                and uninvoiced > ZERO_MONEY
                and to_money(c.total_amount) > ZERO_MONEY
            ):
                ratio = uninvoiced / to_money(c.total_amount)
                active_sales_uninvoiced_excl += (
                    to_money(c.amount_excl_tax) * ratio
                ).quantize(_TWO, rounding=ROUND_HALF_UP)
        else:
            purchase_total += to_money(c.total_amount)
            purchase_unpaid += unpaid
            purchase_ap += ar_ap

    ss_q_key: str | None = None
    ss_q_inv: str | None = None
    ss_q_rem: str | None = None
    ss_q_pending: str | None = None
    ss_warn = False
    if book.taxpayer_type == "SMALL_SCALE":
        q_key, q_start, q_end = _quarter_bounds(book.current_period)
        q_inv_excl = to_money(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Invoice.amount_excl_tax), ZERO_MONEY)).where(
                        Invoice.book_id == book.id,
                        Invoice.direction == InvoiceDirection.OUTPUT.value,
                        Invoice.status != InvoiceStatus.VOIDED.value,
                        Invoice.period >= q_start,
                        Invoice.period <= q_end,
                    )
                )
            ).scalar_one()
        )
        rem_exempt = max(ZERO_MONEY, _SMALL_SCALE_QUARTER_EXEMPT - q_inv_excl)
        ss_q_key = q_key
        ss_q_inv = _fmt(q_inv_excl)
        ss_q_rem = _fmt(rem_exempt)
        ss_q_pending = _fmt(active_sales_uninvoiced_excl)
        ss_warn = q_inv_excl + active_sales_uninvoiced_excl > _SMALL_SCALE_QUARTER_EXEMPT

    kw = (keyword or "").strip().lower()
    items: list[ContractListItem] = []
    for c in all_rows:
        if direction and c.direction != direction.upper():
            continue
        if status and c.status != status.upper():
            continue
        if kw and not (
            kw in c.title.lower()
            or kw in c.contract_no.lower()
            or kw in c.counterparty_name.lower()
        ):
            continue
        li, _ = _to_list_item(c)
        items.append(li)

    return ContractListResponse(
        summary=ContractSummaryMetrics(
            sales_total=_fmt(sales_total),
            sales_invoiced=_fmt(sales_invoiced),
            sales_uninvoiced=_fmt(sales_uninvoiced),
            sales_paid=_fmt(sales_paid),
            sales_unpaid=_fmt(sales_unpaid),
            sales_ar_balance=_fmt(sales_ar),
            sales_overdue=_fmt(sales_overdue),
            purchase_total=_fmt(purchase_total),
            purchase_unpaid=_fmt(purchase_unpaid),
            purchase_ap_balance=_fmt(purchase_ap),
            active_count=active_count,
            stamp_duty_linked_count=sd_linked_count,
            small_scale_quarter_key=ss_q_key,
            small_scale_quarter_invoiced_excl_tax=ss_q_inv,
            small_scale_quarter_remaining_exempt=ss_q_rem,
            small_scale_active_sales_uninvoiced_excl_tax=ss_q_pending,
            small_scale_exceed_warning=ss_warn,
        ),
        items=items,
    )


async def get_contract_detail(
    db: AsyncSession, *, book: Book, contract_id: uuid.UUID
) -> ContractDetailResponse:
    c = await _load_contract_full(db, book_id=book.id, contract_id=contract_id)
    base, ms_items = _to_list_item(c)

    inv_ids = {lk.invoice_id for lk in c.invoice_links}
    inv_map: dict[uuid.UUID, Invoice] = {}
    if inv_ids:
        inv_rows = (
            await db.execute(
                select(Invoice).where(Invoice.book_id == book.id, Invoice.id.in_(inv_ids))
            )
        ).scalars().all()
        inv_map = {r.id: r for r in inv_rows}

    inv_items: list[ContractInvoiceLinkItem] = []
    for lk in sorted(c.invoice_links, key=lambda x: x.created_at, reverse=True):
        inv = inv_map.get(lk.invoice_id)
        if inv is None:
            continue
        party = (
            inv.buyer_name
            if inv.direction == InvoiceDirection.OUTPUT.value
            else inv.seller_name
        )
        inv_items.append(
            ContractInvoiceLinkItem(
                id=lk.id,
                invoice_id=inv.id,
                invoice_no=inv.invoice_no,
                issue_date=inv.issue_date,
                direction=inv.direction,
                counterparty_name=party,
                invoice_total_amount=_fmt(inv.total_amount),
                is_red_letter=inv.is_red_letter,
                allocated_amount=_fmt(lk.allocated_amount),
                note=lk.note,
                created_at=lk.created_at,
            )
        )

    ms_name_map = {m.id: m.name for m in c.milestones}
    txn_ids = {lk.bank_transaction_id for lk in c.payment_links if lk.bank_transaction_id}
    txn_map: dict[uuid.UUID, BankTransaction] = {}
    if txn_ids:
        txn_rows = (
            await db.execute(
                select(BankTransaction).where(
                    BankTransaction.book_id == book.id,
                    BankTransaction.id.in_(txn_ids),
                )
            )
        ).scalars().all()
        txn_map = {t.id: t for t in txn_rows}

    pay_items: list[ContractPaymentLinkItem] = []
    for lk in sorted(
        c.payment_links, key=lambda x: (x.payment_date, x.created_at), reverse=True
    ):
        txn = txn_map.get(lk.bank_transaction_id) if lk.bank_transaction_id else None
        pay_items.append(
            ContractPaymentLinkItem(
                id=lk.id,
                milestone_id=lk.milestone_id,
                milestone_name=ms_name_map.get(lk.milestone_id) if lk.milestone_id else None,
                bank_transaction_id=lk.bank_transaction_id,
                bank_summary=txn.summary if txn else None,
                bank_counterparty_name=txn.counterparty_name if txn else None,
                payment_date=lk.payment_date,
                amount=_fmt(lk.amount),
                channel=lk.channel,
                note=lk.note,
                created_at=lk.created_at,
            )
        )

    return ContractDetailResponse(
        **base.model_dump(),
        aux_item_id=c.aux_item_id,
        file_size=c.file_size,
        ai_extracted_summary=c.ai_extracted_summary or {},
        remark=c.remark,
        milestones=ms_items,
        invoice_links=inv_items,
        payment_links=pay_items,
    )


def _build_milestones(
    book: Book, contract_id: uuid.UUID, inputs: list[ContractMilestoneInput]
) -> list[ContractMilestone]:
    result: list[ContractMilestone] = []
    seen_stages: set[int] = set()
    for idx, inp in enumerate(inputs, start=1):
        stage_no = inp.stage_no or idx
        if stage_no in seen_stages:
            raise ValidationAppError(
                f"分期节点期次号 {stage_no} 重复", error_code="DUPLICATE_MILESTONE_STAGE"
            )
        seen_stages.add(stage_no)
        result.append(
            ContractMilestone(
                tenant_id=book.tenant_id,
                book_id=book.id,
                contract_id=contract_id,
                stage_no=stage_no,
                name=inp.name,
                ratio_pct=to_money(inp.ratio_pct) if inp.ratio_pct is not None else None,
                planned_amount=to_money(inp.planned_amount),
                due_date=inp.due_date,
                trigger_condition=inp.trigger_condition.strip(),
            )
        )
    return result


async def _create_contract_stamp_duty(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    contract: Contract,
    item_code: str,
    ip_address: str | None = None,
) -> StampDutyEntry:
    sd_resp = await create_stamp_duty_entry(
        db,
        book=book,
        actor_user_id=actor_user_id,
        payload=CreateStampDutyEntryRequest(
            tax_kind="STAMP_DUTY",
            tax_item_code=item_code,
            sign_date=contract.sign_date,
            taxable_amount=to_money(contract.amount_excl_tax),
            counterparty_name=contract.counterparty_name,
            contract_no=contract.contract_no,
            remark=f"业务合同联动：{contract.title[:100]}",
        ),
        ip_address=ip_address,
    )
    sd = (
        await db.execute(
            select(StampDutyEntry).where(
                StampDutyEntry.book_id == book.id,
                StampDutyEntry.id == sd_resp.id,
            )
        )
    ).scalar_one()
    contract.stamp_duty_entry_id = sd.id
    await db.flush()
    return sd


async def create_contract(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    actor_role: str | None,
    payload: CreateContractRequest,
    ip_address: str | None = None,
) -> ContractDetailResponse:
    if payload.record_stamp_duty and actor_role not in _VOUCHER_ROLES:
        raise ForbiddenAppError(
            "当前角色无权联动登记印花税台账", error_code="FORBIDDEN_TAX_ROLE"
        )
    total, rate, excl, tax = _resolve_amounts(
        total_amount=payload.total_amount,
        tax_rate=payload.tax_rate,
        amount_excl_tax=payload.amount_excl_tax,
        tax_amount=payload.tax_amount,
    )
    contract_no = payload.contract_no.strip() or await _next_contract_no(
        db, book_id=book.id, sign_date=payload.sign_date
    )
    dup = (
        await db.execute(
            select(Contract.id).where(
                Contract.book_id == book.id, Contract.contract_no == contract_no
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictAppError(
            f"合同编号 {contract_no} 已存在", error_code="CONTRACT_NO_DUPLICATE"
        )

    aux_id = await _ensure_counterparty_aux(
        db,
        book=book,
        direction=payload.direction,
        name=payload.counterparty_name,
        tax_no=payload.counterparty_tax_no,
    )
    stamp_code = payload.stamp_duty_item_code or ContractStampDutyItem.NONE.value

    contract = Contract(
        tenant_id=book.tenant_id,
        book_id=book.id,
        contract_no=contract_no,
        title=payload.title.strip(),
        direction=payload.direction,
        status=payload.status,
        counterparty_name=payload.counterparty_name.strip(),
        counterparty_tax_no=payload.counterparty_tax_no.strip().upper(),
        aux_item_id=aux_id,
        sign_date=payload.sign_date,
        start_date=payload.start_date,
        end_date=payload.end_date,
        total_amount=total,
        tax_rate=rate,
        amount_excl_tax=excl,
        tax_amount=tax,
        stamp_duty_item_code=stamp_code,
        ai_extracted_summary=payload.ai_extracted_summary or {},
        remark=payload.remark.strip(),
        created_by=actor_user_id,
    )
    db.add(contract)
    await db.flush()

    if payload.milestones:
        db.add_all(_build_milestones(book, contract.id, payload.milestones))
        await db.flush()

    if payload.record_stamp_duty and stamp_code != ContractStampDutyItem.NONE.value:
        await _create_contract_stamp_duty(
            db,
            book=book,
            actor_user_id=actor_user_id,
            contract=contract,
            item_code=stamp_code,
            ip_address=ip_address,
        )

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="CONTRACT_CREATED",
        entity_type="CONTRACT",
        entity_id=contract.id,
        after_data={
            "contract_no": contract.contract_no,
            "direction": contract.direction,
            "total_amount": _fmt(contract.total_amount),
            "stamp_duty_entry_id": (
                str(contract.stamp_duty_entry_id) if contract.stamp_duty_entry_id else None
            ),
        },
        ip_address=ip_address,
    )
    return await get_contract_detail(db, book=book, contract_id=contract.id)


async def update_contract(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    actor_role: str | None,
    contract_id: uuid.UUID,
    payload: UpdateContractRequest,
    ip_address: str | None = None,
) -> ContractDetailResponse:
    contract = (
        await db.execute(
            select(Contract)
            .where(Contract.book_id == book.id, Contract.id == contract_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if contract is None:
        raise NotFoundAppError("合同记录不存在", error_code="CONTRACT_NOT_FOUND")

    old_excl = to_money(contract.amount_excl_tax)
    old_sign = contract.sign_date
    old_stamp_code = contract.stamp_duty_item_code or ContractStampDutyItem.NONE.value
    old_party = contract.counterparty_name
    old_tax_no = contract.counterparty_tax_no

    if payload.contract_no is not None:
        new_no = payload.contract_no.strip()
        if new_no and new_no != contract.contract_no:
            dup = (
                await db.execute(
                    select(Contract.id).where(
                        Contract.book_id == book.id,
                        Contract.contract_no == new_no,
                        Contract.id != contract.id,
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                raise ConflictAppError(
                    f"合同编号 {new_no} 已存在", error_code="CONTRACT_NO_DUPLICATE"
                )
            contract.contract_no = new_no

    if payload.title is not None:
        contract.title = payload.title.strip()
    if payload.status is not None:
        contract.status = payload.status
    if payload.counterparty_name is not None:
        contract.counterparty_name = payload.counterparty_name.strip()
    if payload.counterparty_tax_no is not None:
        contract.counterparty_tax_no = payload.counterparty_tax_no.strip().upper()
    if (
        contract.counterparty_name != old_party
        or contract.counterparty_tax_no != old_tax_no
    ):
        contract.aux_item_id = await _ensure_counterparty_aux(
            db,
            book=book,
            direction=contract.direction,
            name=contract.counterparty_name,
            tax_no=contract.counterparty_tax_no,
        )
    if payload.sign_date is not None:
        contract.sign_date = payload.sign_date
    if "start_date" in payload.model_fields_set:
        contract.start_date = payload.start_date
    if "end_date" in payload.model_fields_set:
        contract.end_date = payload.end_date
    if payload.remark is not None:
        contract.remark = payload.remark.strip()
    if payload.stamp_duty_item_code is not None:
        contract.stamp_duty_item_code = payload.stamp_duty_item_code

    amt_fields = {"total_amount", "tax_rate", "amount_excl_tax", "tax_amount"}
    if amt_fields & payload.model_fields_set:
        total_in = (
            payload.total_amount if payload.total_amount is not None else contract.total_amount
        )
        rate_in = payload.tax_rate if "tax_rate" in payload.model_fields_set else contract.tax_rate
        excl_in = payload.amount_excl_tax if "amount_excl_tax" in payload.model_fields_set else None
        tax_in = payload.tax_amount if "tax_amount" in payload.model_fields_set else None
        total, rate, excl, tax = _resolve_amounts(
            total_amount=total_in,
            tax_rate=rate_in,
            amount_excl_tax=excl_in,
            tax_amount=tax_in,
        )
        contract.total_amount = total
        contract.tax_rate = rate
        contract.amount_excl_tax = excl
        contract.tax_amount = tax

    new_stamp_code = contract.stamp_duty_item_code or ContractStampDutyItem.NONE.value
    stamp_changed = (
        to_money(contract.amount_excl_tax) != old_excl
        or contract.sign_date != old_sign
        or new_stamp_code != old_stamp_code
    )
    if contract.stamp_duty_entry_id is not None and stamp_changed:
        if actor_role not in _VOUCHER_ROLES:
            raise ForbiddenAppError(
                "当前角色无权修改已联动印花税的合同计税字段", error_code="FORBIDDEN_TAX_ROLE"
            )
        sd = (
            await db.execute(
                select(StampDutyEntry)
                .where(
                    StampDutyEntry.book_id == book.id,
                    StampDutyEntry.id == contract.stamp_duty_entry_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if sd is not None:
            if sd.voucher_id is not None:
                raise ConflictAppError(
                    "关联印花税已生成凭证，请先删除印花税草稿凭证后再修改金额或税目",
                    error_code="CONTRACT_STAMP_DUTY_VOUCHERED",
                )
            await assert_not_locked(
                db,
                book_id=book.id,
                tx_date=sd.sign_date,
                period=sd.period,
                module="TAX",
            )
            contract.stamp_duty_entry_id = None
            await db.flush()
            await db.delete(sd)
            await db.flush()
            if new_stamp_code != ContractStampDutyItem.NONE.value:
                await _create_contract_stamp_duty(
                    db,
                    book=book,
                    actor_user_id=actor_user_id,
                    contract=contract,
                    item_code=new_stamp_code,
                    ip_address=ip_address,
                )

    if payload.milestones is not None:
        await db.execute(
            update(ContractPaymentLink)
            .where(ContractPaymentLink.contract_id == contract.id)
            .values(milestone_id=None)
        )
        await db.execute(
            delete(ContractMilestone).where(ContractMilestone.contract_id == contract.id)
        )
        await db.flush()
        if payload.milestones:
            db.add_all(_build_milestones(book, contract.id, payload.milestones))
            await db.flush()

    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="CONTRACT_UPDATED",
        entity_type="CONTRACT",
        entity_id=contract.id,
        after_data={"contract_no": contract.contract_no, "status": contract.status},
        ip_address=ip_address,
    )
    return await get_contract_detail(db, book=book, contract_id=contract.id)


async def record_stamp_duty_for_contract(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    contract_id: uuid.UUID,
    payload: RecordContractStampDutyRequest,
    ip_address: str | None = None,
) -> ContractDetailResponse:
    contract = (
        await db.execute(
            select(Contract)
            .where(Contract.book_id == book.id, Contract.id == contract_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if contract is None:
        raise NotFoundAppError("合同记录不存在", error_code="CONTRACT_NOT_FOUND")
    if contract.stamp_duty_entry_id is not None:
        raise ConflictAppError(
            "该合同已登记印花税台账，请勿重复操作", error_code="STAMP_DUTY_EXISTS"
        )
    item_code = payload.stamp_duty_item_code or contract.stamp_duty_item_code
    if not item_code or item_code == ContractStampDutyItem.NONE.value:
        raise ValidationAppError("请选择应税印花税税目", error_code="INVALID_STAMP_DUTY_ITEM")
    contract.stamp_duty_item_code = item_code
    await _create_contract_stamp_duty(
        db,
        book=book,
        actor_user_id=actor_user_id,
        contract=contract,
        item_code=item_code,
        ip_address=ip_address,
    )
    return await get_contract_detail(db, book=book, contract_id=contract.id)


async def delete_contract(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    contract_id: uuid.UUID,
    actor_role: str | None = None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    contract = (
        await db.execute(
            select(Contract)
            .where(Contract.book_id == book.id, Contract.id == contract_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if contract is None:
        raise NotFoundAppError("合同记录不存在", error_code="CONTRACT_NOT_FOUND")

    sd: StampDutyEntry | None = None
    if contract.stamp_duty_entry_id is not None:
        sd = (
            await db.execute(
                select(StampDutyEntry)
                .where(
                    StampDutyEntry.book_id == book.id,
                    StampDutyEntry.id == contract.stamp_duty_entry_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if sd is not None:
            if actor_role not in _VOUCHER_ROLES:
                raise ForbiddenAppError(
                    "该合同已联动印花税台账，当前角色无权删除",
                    error_code="FORBIDDEN_TAX_ROLE",
                )
            if sd.voucher_id is not None:
                raise ConflictAppError(
                    "关联印花税已生成凭证，请先删除印花税草稿凭证后再删除合同",
                    error_code="CONTRACT_STAMP_DUTY_VOUCHERED",
                )
            await assert_not_locked(
                db,
                book_id=book.id,
                tx_date=sd.sign_date,
                period=sd.period,
                module="TAX",
            )

    storage_key = contract.storage_key
    before = {
        "contract_no": contract.contract_no,
        "title": contract.title,
        "total_amount": _fmt(contract.total_amount),
        "deleted_stamp_duty_entry_id": str(sd.id) if sd is not None else None,
    }
    await db.delete(contract)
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
        action="CONTRACT_DELETED",
        entity_type="CONTRACT",
        entity_id=contract_id,
        before_data=before,
        ip_address=ip_address,
    )
    return {"deleted": True, "id": str(contract_id), "_storage_key": storage_key}


async def upload_contract_file(
    db: AsyncSession,
    *,
    book: Book,
    tenant,
    actor_user_id: uuid.UUID,
    contract_id: uuid.UUID,
    file_name: str,
    content_type: str | None,
    data: bytes,
    ip_address: str | None = None,
) -> tuple[ContractDetailResponse, str | None, str]:
    settings = get_settings()
    if not data:
        raise ValidationAppError("上传文件为空", error_code="EMPTY_FILE")
    if len(data) > settings.max_attachment_size_bytes:
        raise ValidationAppError("合同原件超过 20MB 限制", error_code="FILE_TOO_LARGE")

    lower = (file_name or "").lower()
    ext = "." + lower.rsplit(".", 1)[1] if "." in lower else ""
    if ext and ext not in _ALLOWED_CONTRACT_EXTS:
        raise ValidationAppError(
            "仅支持 .pdf / .docx / .txt 格式的合同原件", error_code="UNSUPPORTED_FILE_TYPE"
        )
    file_format = (
        "PDF" if ext == ".pdf" else "DOCX" if ext == ".docx" else "TXT" if ext else "OTHER"
    )

    contract = (
        await db.execute(
            select(Contract)
            .where(Contract.book_id == book.id, Contract.id == contract_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if contract is None:
        raise NotFoundAppError("合同记录不存在", error_code="CONTRACT_NOT_FOUND")

    net_incoming = max(0, len(data) - contract.file_size)
    if net_incoming > 0:
        await enforce_storage_quota(db, tenant, net_incoming)

    old_key = contract.storage_key
    new_key = build_contract_file_key(
        book.tenant_id, book.id, contract.id, f"{uuid.uuid4().hex[:6]}_{file_name}"
    )
    resolved_ct = content_type or "application/octet-stream"
    await put_object(new_key, data, resolved_ct)

    contract.file_name = file_name[:255]
    contract.file_format = file_format
    contract.content_type = resolved_ct[:128]
    contract.file_size = len(data)
    contract.file_sha256 = hashlib.sha256(data).hexdigest()
    contract.storage_key = new_key
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="CONTRACT_FILE_UPLOADED",
        entity_type="CONTRACT",
        entity_id=contract.id,
        after_data={"file_name": contract.file_name, "file_size": contract.file_size},
        ip_address=ip_address,
    )
    detail = await get_contract_detail(db, book=book, contract_id=contract.id)
    return detail, old_key, new_key


async def download_contract_file(
    db: AsyncSession, *, book: Book, contract_id: uuid.UUID
) -> tuple[str, str, bytes]:
    contract = (
        await db.execute(
            select(Contract).where(Contract.book_id == book.id, Contract.id == contract_id)
        )
    ).scalar_one_or_none()
    if contract is None or not contract.storage_key:
        raise NotFoundAppError("合同原件不存在", error_code="CONTRACT_FILE_NOT_FOUND")
    content, ct = await get_object(contract.storage_key)
    return contract.file_name or "contract", contract.content_type or ct, content


async def list_contract_candidates(
    db: AsyncSession, *, book: Book, contract_id: uuid.UUID
) -> ContractCandidatesResponse:
    contract = (
        await db.execute(
            select(Contract).where(Contract.book_id == book.id, Contract.id == contract_id)
        )
    ).scalar_one_or_none()
    if contract is None:
        raise NotFoundAppError("合同记录不存在", error_code="CONTRACT_NOT_FOUND")

    party_key = contract.counterparty_name.strip().lower()
    want_inv_dir = (
        InvoiceDirection.OUTPUT.value
        if contract.direction == ContractDirection.SALES.value
        else InvoiceDirection.INPUT.value
    )
    want_txn_dir = (
        BankTxnDirection.IN.value
        if contract.direction == ContractDirection.SALES.value
        else BankTxnDirection.OUT.value
    )

    inv_rows = (
        await db.execute(
            select(Invoice)
            .where(
                Invoice.book_id == book.id,
                Invoice.direction == want_inv_dir,
                Invoice.status != InvoiceStatus.VOIDED.value,
            )
            .order_by(Invoice.issue_date.desc())
            .limit(100)
        )
    ).scalars().all()
    inv_alloc_rows = (
        await db.execute(
            select(
                ContractInvoiceLink.invoice_id,
                func.coalesce(func.sum(ContractInvoiceLink.allocated_amount), ZERO_MONEY),
            )
            .where(ContractInvoiceLink.book_id == book.id)
            .group_by(ContractInvoiceLink.invoice_id)
        )
    ).all()
    inv_alloc_map = {row[0]: to_money(row[1]) for row in inv_alloc_rows}
    already_linked_inv_ids = set(
        (
            await db.execute(
                select(ContractInvoiceLink.invoice_id).where(
                    ContractInvoiceLink.book_id == book.id,
                    ContractInvoiceLink.contract_id == contract.id,
                )
            )
        ).scalars().all()
    )

    cand_invs: list[CandidateInvoiceItem] = []
    for inv in inv_rows:
        if inv.id in already_linked_inv_ids:
            continue
        allocated = inv_alloc_map.get(inv.id, ZERO_MONEY)
        total = to_money(inv.total_amount)
        rem = total - allocated
        if (inv.is_red_letter and rem >= ZERO_MONEY) or (
            not inv.is_red_letter and rem <= ZERO_MONEY
        ):
            continue
        party = (
            inv.buyer_name
            if inv.direction == InvoiceDirection.OUTPUT.value
            else inv.seller_name
        )
        matched = bool(
            party_key and (party_key in party.lower() or party.lower() in party_key)
        )
        cand_invs.append(
            CandidateInvoiceItem(
                invoice_id=inv.id,
                invoice_no=inv.invoice_no,
                issue_date=inv.issue_date,
                direction=inv.direction,
                counterparty_name=party,
                total_amount=_fmt(total),
                allocated_amount=_fmt(allocated),
                remaining_amount=_fmt(rem),
                is_red_letter=inv.is_red_letter,
                counterparty_match=matched,
            )
        )
    cand_invs.sort(key=lambda x: (not x.counterparty_match, -x.issue_date.toordinal()))

    txn_rows = (
        await db.execute(
            select(BankTransaction)
            .where(
                BankTransaction.book_id == book.id,
                BankTransaction.direction == want_txn_dir,
                BankTransaction.status.notin_(
                    (BankTxnStatus.IGNORED.value, BankTxnStatus.INTERNAL_TRANSFER.value)
                ),
            )
            .order_by(BankTransaction.txn_date.desc())
            .limit(100)
        )
    ).scalars().all()
    txn_alloc_rows = (
        await db.execute(
            select(
                ContractPaymentLink.bank_transaction_id,
                func.coalesce(func.sum(ContractPaymentLink.amount), ZERO_MONEY),
            )
            .where(
                ContractPaymentLink.book_id == book.id,
                ContractPaymentLink.bank_transaction_id.is_not(None),
            )
            .group_by(ContractPaymentLink.bank_transaction_id)
        )
    ).all()
    txn_alloc_map = {row[0]: to_money(row[1]) for row in txn_alloc_rows}

    cand_txns: list[CandidateBankTxnItem] = []
    for t in txn_rows:
        allocated = txn_alloc_map.get(t.id, ZERO_MONEY)
        rem = to_money(t.amount) - allocated
        if rem <= ZERO_MONEY:
            continue
        t_party = t.counterparty_name or ""
        matched = bool(
            party_key
            and t_party
            and (party_key in t_party.lower() or t_party.lower() in party_key)
        )
        cand_txns.append(
            CandidateBankTxnItem(
                bank_transaction_id=t.id,
                txn_date=t.txn_date,
                direction=t.direction,
                counterparty_name=t_party,
                summary=t.summary,
                amount=_fmt(t.amount),
                allocated_amount=_fmt(allocated),
                remaining_amount=_fmt(rem),
                counterparty_match=matched,
            )
        )
    cand_txns.sort(key=lambda x: (not x.counterparty_match, -x.txn_date.toordinal()))
    return ContractCandidatesResponse(invoices=cand_invs, bank_transactions=cand_txns)


async def link_contract_invoice(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    contract_id: uuid.UUID,
    payload: LinkContractInvoiceRequest,
    ip_address: str | None = None,
) -> ContractDetailResponse:
    contract = (
        await db.execute(
            select(Contract)
            .where(Contract.book_id == book.id, Contract.id == contract_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if contract is None:
        raise NotFoundAppError("合同记录不存在", error_code="CONTRACT_NOT_FOUND")
    inv = (
        await db.execute(
            select(Invoice)
            .where(Invoice.book_id == book.id, Invoice.id == payload.invoice_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundAppError("数电票不存在", error_code="INVOICE_NOT_FOUND")
    if inv.status == InvoiceStatus.VOIDED.value:
        raise ValidationAppError("已作废发票不能关联至合同", error_code="INVOICE_VOIDED")

    want_dir = (
        InvoiceDirection.OUTPUT.value
        if contract.direction == ContractDirection.SALES.value
        else InvoiceDirection.INPUT.value
    )
    if inv.direction != want_dir:
        raise ValidationAppError(
            "发票方向与合同类型不匹配（销售合同仅能关联销项票，采购合同仅能关联进项票）",
            error_code="INVOICE_DIRECTION_MISMATCH",
        )

    dup = (
        await db.execute(
            select(ContractInvoiceLink.id).where(
                ContractInvoiceLink.contract_id == contract.id,
                ContractInvoiceLink.invoice_id == inv.id,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictAppError("该发票已关联至此合同", error_code="CONTRACT_INVOICE_EXISTS")

    already = to_money(
        (
            await db.execute(
                select(func.coalesce(func.sum(ContractInvoiceLink.allocated_amount), ZERO_MONEY))
                .where(
                    ContractInvoiceLink.book_id == book.id,
                    ContractInvoiceLink.invoice_id == inv.id,
                )
            )
        ).scalar_one()
    )
    inv_total = to_money(inv.total_amount)
    if inv.is_red_letter:
        rem = inv_total - already
        alloc = to_money(payload.allocated_amount) if payload.allocated_amount is not None else rem
        if alloc >= ZERO_MONEY:
            raise ValidationAppError("红字发票核销金额必须为负数", error_code="INVALID_ALLOCATION")
        if abs(already) + abs(alloc) > abs(inv_total):
            raise ValidationAppError(
                f"发票可冲减余额不足（剩余 {_fmt(rem)}）", error_code="INVOICE_OVER_ALLOCATED"
            )
    else:
        rem = inv_total - already
        alloc = to_money(payload.allocated_amount) if payload.allocated_amount is not None else rem
        if alloc <= ZERO_MONEY:
            raise ValidationAppError("蓝字发票核销金额必须大于 0", error_code="INVALID_ALLOCATION")
        if already + alloc > inv_total:
            raise ValidationAppError(
                f"发票可分配余额不足（剩余 {_fmt(rem)}）", error_code="INVOICE_OVER_ALLOCATED"
            )

    link = ContractInvoiceLink(
        tenant_id=book.tenant_id,
        book_id=book.id,
        contract_id=contract.id,
        invoice_id=inv.id,
        allocated_amount=alloc,
        note=payload.note.strip(),
        created_by=actor_user_id,
    )
    db.add(link)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="CONTRACT_INVOICE_LINKED",
        entity_type="CONTRACT",
        entity_id=contract.id,
        after_data={"invoice_no": inv.invoice_no, "allocated_amount": _fmt(alloc)},
        ip_address=ip_address,
    )
    return await get_contract_detail(db, book=book, contract_id=contract.id)


async def unlink_contract_invoice(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    contract_id: uuid.UUID,
    link_id: uuid.UUID,
    ip_address: str | None = None,
) -> ContractDetailResponse:
    link = (
        await db.execute(
            select(ContractInvoiceLink).where(
                ContractInvoiceLink.book_id == book.id,
                ContractInvoiceLink.contract_id == contract_id,
                ContractInvoiceLink.id == link_id,
            )
        )
    ).scalar_one_or_none()
    if link is None:
        raise NotFoundAppError("发票关联记录不存在", error_code="LINK_NOT_FOUND")
    await db.delete(link)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="CONTRACT_INVOICE_UNLINKED",
        entity_type="CONTRACT",
        entity_id=contract_id,
        before_data={"link_id": str(link_id), "allocated_amount": _fmt(link.allocated_amount)},
        ip_address=ip_address,
    )
    return await get_contract_detail(db, book=book, contract_id=contract_id)


async def link_contract_payment(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    contract_id: uuid.UUID,
    payload: LinkContractPaymentRequest,
    ip_address: str | None = None,
) -> ContractDetailResponse:
    contract = (
        await db.execute(
            select(Contract)
            .where(Contract.book_id == book.id, Contract.id == contract_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if contract is None:
        raise NotFoundAppError("合同记录不存在", error_code="CONTRACT_NOT_FOUND")

    if payload.milestone_id is not None:
        ms = (
            await db.execute(
                select(ContractMilestone).where(
                    ContractMilestone.book_id == book.id,
                    ContractMilestone.contract_id == contract.id,
                    ContractMilestone.id == payload.milestone_id,
                )
            )
        ).scalar_one_or_none()
        if ms is None:
            raise ValidationAppError("所选分期节点不属于当前合同", error_code="INVALID_MILESTONE")

    txn: BankTransaction | None = None
    pay_date = payload.payment_date
    pay_amount = to_money(payload.amount) if payload.amount is not None else None
    if payload.bank_transaction_id is not None:
        txn = (
            await db.execute(
                select(BankTransaction)
                .where(
                    BankTransaction.book_id == book.id,
                    BankTransaction.id == payload.bank_transaction_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if txn is None:
            raise NotFoundAppError("银行流水不存在", error_code="BANK_TXN_NOT_FOUND")
        if txn.status in (
            BankTxnStatus.IGNORED.value,
            BankTxnStatus.INTERNAL_TRANSFER.value,
        ):
            raise ValidationAppError(
                "已忽略或内部互转状态的银行流水不可核销至合同",
                error_code="BANK_TXN_INVALID_STATUS",
            )
        want_dir = (
            BankTxnDirection.IN.value
            if contract.direction == ContractDirection.SALES.value
            else BankTxnDirection.OUT.value
        )
        if txn.direction != want_dir:
            raise ValidationAppError(
                "流水方向与合同类型不匹配（销售合同仅关联收款，采购合同仅关联付款）",
                error_code="BANK_TXN_DIRECTION_MISMATCH",
            )
        already = to_money(
            (
                await db.execute(
                    select(func.coalesce(func.sum(ContractPaymentLink.amount), ZERO_MONEY)).where(
                        ContractPaymentLink.book_id == book.id,
                        ContractPaymentLink.bank_transaction_id == txn.id,
                    )
                )
            ).scalar_one()
        )
        rem = to_money(txn.amount) - already
        if pay_amount is None:
            pay_amount = rem
        if pay_amount <= ZERO_MONEY:
            raise ValidationAppError("核销金额必须大于 0", error_code="INVALID_ALLOCATION")
        if already + pay_amount > to_money(txn.amount):
            raise ValidationAppError(
                f"银行流水可核销余额不足（剩余 {_fmt(rem)}）",
                error_code="BANK_TXN_OVER_ALLOCATED",
            )
        if pay_date is None:
            pay_date = txn.txn_date

    if pay_amount is None or pay_amount <= ZERO_MONEY or pay_date is None:
        raise ValidationAppError(
            "手工登记收付款时必须填写日期与正数金额", error_code="PAYMENT_FIELDS_REQUIRED"
        )

    link = ContractPaymentLink(
        tenant_id=book.tenant_id,
        book_id=book.id,
        contract_id=contract.id,
        milestone_id=payload.milestone_id,
        bank_transaction_id=txn.id if txn else None,
        payment_date=pay_date,
        amount=pay_amount,
        channel=payload.channel,
        note=payload.note.strip(),
        created_by=actor_user_id,
    )
    db.add(link)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="CONTRACT_PAYMENT_LINKED",
        entity_type="CONTRACT",
        entity_id=contract.id,
        after_data={
            "amount": _fmt(pay_amount),
            "bank_transaction_id": str(txn.id) if txn else None,
        },
        ip_address=ip_address,
    )
    return await get_contract_detail(db, book=book, contract_id=contract.id)


async def unlink_contract_payment(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    contract_id: uuid.UUID,
    link_id: uuid.UUID,
    ip_address: str | None = None,
) -> ContractDetailResponse:
    link = (
        await db.execute(
            select(ContractPaymentLink).where(
                ContractPaymentLink.book_id == book.id,
                ContractPaymentLink.contract_id == contract_id,
                ContractPaymentLink.id == link_id,
            )
        )
    ).scalar_one_or_none()
    if link is None:
        raise NotFoundAppError("收付款核销记录不存在", error_code="LINK_NOT_FOUND")
    await db.delete(link)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="CONTRACT_PAYMENT_UNLINKED",
        entity_type="CONTRACT",
        entity_id=contract_id,
        before_data={"link_id": str(link_id), "amount": _fmt(link.amount)},
        ip_address=ip_address,
    )
    return await get_contract_detail(db, book=book, contract_id=contract_id)
