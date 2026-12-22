"""Phase 7 全税种核算、纳税调整、印花税、风控体检与电子税局导出领域服务。"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.audit import record_audit
from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import (
    ConflictAppError,
    NotFoundAppError,
    ValidationAppError,
)
from finbox.models.book import Book
from finbox.models.invoice import Invoice, InvoiceDirection, InvoiceStatus, InvoiceType
from finbox.models.ledger import (
    Account,
    PeriodAccountBalance,
    Voucher,
    VoucherLine,
    VoucherSourceType,
    VoucherStatus,
)
from finbox.models.payroll import Employee, EmployeeStatus, PayrollRun
from finbox.models.tax import (
    BookTaxProfile,
    CitAdjustment,
    CitFilingFrequency,
    CitRateMode,
    CityTier,
    StampDutyEntry,
    TaxFiling,
    TaxFilingChecklist,
    TaxFilingStatus,
    TaxFilingType,
    TaxHealthScan,
    TaxPolicyVersion,
)
from finbox.modules.ledger.locks_service import assert_not_locked, create_lock
from finbox.modules.ledger.schemas import (
    CreateTransactionLockRequest,
    CreateVoucherRequest,
    VoucherLineInput,
)
from finbox.modules.ledger.voucher_service import (
    approve_voucher,
    create_voucher_draft,
    format_voucher_no,
    post_voucher,
)
from finbox.modules.report.statement_service import (
    generate_balance_sheet,
    generate_income_statement,
)
from finbox.modules.tax.engines import (
    calculate_cit_prepayment,
    calculate_stamp_duty_item,
    calculate_vat_and_surtax,
    compute_due_date,
    month_last_day,
    parse_period_key,
    previous_period_key,
)
from finbox.modules.tax.exporter import (
    build_cit_filing_excel,
    build_stamp_duty_excel,
    build_vat_filing_excel,
)
from finbox.modules.tax.health_engine import run_tax_health_checks
from finbox.modules.tax.schemas import (
    BookTaxProfileResponse,
    CitAdjustmentResponse,
    CitCalculateRequest,
    CreateCitAdjustmentRequest,
    CreateStampDutyEntryRequest,
    ETaxCopyRow,
    GenerateStampDutyVoucherRequest,
    GenerateTaxVouchersRequest,
    MarkTaxFilingFiledRequest,
    StampDutyEntryResponse,
    StampDutyListResponse,
    TaxCalendarItem,
    TaxCalendarResponse,
    TaxFilingDetailResponse,
    TaxFilingGuideItem,
    TaxFilingGuideResponse,
    TaxFilingSummaryItem,
    TaxHealthFinding,
    TaxHealthScanDetailResponse,
    TaxHealthScanSummaryItem,
    TaxVoucherSourceSummary,
    UpdateBookTaxProfileRequest,
    UpdateTaxChecklistRequest,
    VatCalculateRequest,
)
from finbox.seeds.loader import load_tax_policies


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _std_accounts(standard: str) -> dict[str, str]:
    if standard == "ENTERPRISE":
        return {
            "city_exp": "640301",
            "edu_exp": "640302",
            "local_edu_exp": "640303",
            "stamp_exp": "640304",
            "other_tax_exp": "640305",
            "cit_exp": "6801",
            "exempt_income": "6117",
            "rev_codes": "6001,6051",
        }
    return {
        "city_exp": "540301",
        "edu_exp": "540302",
        "local_edu_exp": "540303",
        "stamp_exp": "540304",
        "other_tax_exp": "540305",
        "cit_exp": "5801",
        "exempt_income": "5301",
        "rev_codes": "5001,5051",
    }


async def _find_leaf_account(db: AsyncSession, *, book_id: uuid.UUID, code: str) -> Account:
    cleaned = code.strip()
    acct = (
        await db.execute(
            select(Account).where(Account.book_id == book_id, Account.code == cleaned)
        )
    ).scalar_one_or_none()
    if acct is None or not acct.is_active or not acct.is_leaf:
        raise ValidationAppError(
            f"会计科目 {cleaned} 不存在、已停用或非末级科目",
            error_code="INVALID_ACCOUNT",
        )
    return acct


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


async def _load_active_policy(
    db: AsyncSession, *, policy_code: str, ref_date: date
) -> dict[str, Any]:
    row = (
        await db.execute(
            select(TaxPolicyVersion)
            .where(
                TaxPolicyVersion.policy_code == policy_code,
                TaxPolicyVersion.is_active.is_(True),
                TaxPolicyVersion.effective_from <= ref_date,
                or_(
                    TaxPolicyVersion.effective_to.is_(None),
                    TaxPolicyVersion.effective_to >= ref_date,
                ),
            )
            .order_by(TaxPolicyVersion.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is not None:
        return dict(row.rules)

    bundle = load_tax_policies()
    for p in bundle.policies:
        if p.policy_code == policy_code and p.is_active:
            return dict(p.rules)
    raise NotFoundAppError(f"未找到税收政策 {policy_code}", error_code="TAX_POLICY_NOT_FOUND")


async def _sum_posted_net_by_codes(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    codes: list[str],
    period_start: str,
    period_end: str,
    credit_normal: bool,
) -> Decimal:
    rows = (
        await db.execute(
            select(VoucherLine.debit_amount, VoucherLine.credit_amount)
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .join(Account, VoucherLine.account_id == Account.id)
            .where(
                Voucher.book_id == book_id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.source_type != VoucherSourceType.CLOSING.value,
                Voucher.period >= period_start,
                Voucher.period <= period_end,
                Account.code.in_(codes),
            )
        )
    ).all()
    total = ZERO_MONEY
    for dr, cr in rows:
        total += (to_money(cr) - to_money(dr)) if credit_normal else (to_money(dr) - to_money(cr))
    return total


async def _load_vat_leaf_net_debit_ending(
    db: AsyncSession, *, book_id: uuid.UUID, before_period: str
) -> Decimal:
    """读取 222101 应交增值税下属末级科目在目标期间前的累计净借方余额（留抵）。"""
    leaf_ids = (
        await db.execute(
            select(Account.id).where(
                Account.book_id == book_id,
                Account.code.like("222101%"),
                Account.is_leaf.is_(True),
            )
        )
    ).scalars().all()
    if not leaf_ids:
        return ZERO_MONEY

    rows = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book_id,
                PeriodAccountBalance.account_id.in_(leaf_ids),
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.period < before_period,
            )
            .order_by(PeriodAccountBalance.period.asc())
        )
    ).scalars().all()
    latest_by_acct: dict[uuid.UUID, Decimal] = {}
    for r in rows:
        latest_by_acct[r.account_id] = to_money(r.ending_debit) - to_money(r.ending_credit)
    total_net_dr = sum(latest_by_acct.values(), ZERO_MONEY)
    return max(ZERO_MONEY, total_net_dr)


def _to_profile_resp(p: BookTaxProfile) -> BookTaxProfileResponse:
    return BookTaxProfileResponse(
        id=p.id,
        book_id=p.book_id,
        city_tier=p.city_tier,
        use_preferential_vat_rate=p.use_preferential_vat_rate,
        surtax_reduction_eligible=p.surtax_reduction_eligible,
        cit_rate_mode=p.cit_rate_mode,
        cit_filing_frequency=p.cit_filing_frequency,
        employee_count_override=p.employee_count_override,
        total_assets_override=(
            _fmt(p.total_assets_override) if p.total_assets_override is not None else None
        ),
        industry_vat_burden_min=f"{p.industry_vat_burden_min:.6f}",
        industry_vat_burden_max=f"{p.industry_vat_burden_max:.6f}",
        large_balance_threshold=_fmt(p.large_balance_threshold),
        default_bank_account_code=p.default_bank_account_code,
        remark=p.remark,
        updated_at=p.updated_at,
    )


async def get_or_create_profile_model(db: AsyncSession, *, book: Book) -> BookTaxProfile:
    profile = (
        await db.execute(select(BookTaxProfile).where(BookTaxProfile.book_id == book.id))
    ).scalar_one_or_none()
    if profile is None:
        profile = BookTaxProfile(
            tenant_id=book.tenant_id,
            book_id=book.id,
            city_tier=CityTier.URBAN.value,
            use_preferential_vat_rate=True,
            surtax_reduction_eligible=True,
            cit_rate_mode=CitRateMode.SMALL_LOW_PROFIT.value,
            cit_filing_frequency=CitFilingFrequency.QUARTERLY.value,
            industry_vat_burden_min=Decimal("0.010000"),
            industry_vat_burden_max=Decimal("0.080000"),
            large_balance_threshold=Decimal("500000.00"),
            default_bank_account_code="1002",
            remark="",
        )
        db.add(profile)
        await db.flush()
    return profile


async def get_tax_profile(db: AsyncSession, *, book: Book) -> BookTaxProfileResponse:
    return _to_profile_resp(await get_or_create_profile_model(db, book=book))


async def update_tax_profile(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: UpdateBookTaxProfileRequest,
    ip_address: str | None = None,
) -> BookTaxProfileResponse:
    profile = await get_or_create_profile_model(db, book=book)
    updates = payload.model_dump(exclude_unset=True)
    if "default_bank_account_code" in updates and updates["default_bank_account_code"]:
        await _find_leaf_account(db, book_id=book.id, code=updates["default_bank_account_code"])
    new_min = updates.get("industry_vat_burden_min", profile.industry_vat_burden_min)
    new_max = updates.get("industry_vat_burden_max", profile.industry_vat_burden_max)
    if new_max < new_min:
        raise ValidationAppError("行业税负率上限不能小于下限")

    for field, val in updates.items():
        if isinstance(val, str):
            setattr(profile, field, val.strip())
        else:
            setattr(profile, field, val)
    await db.flush()
    await db.refresh(profile)
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TAX_PROFILE_UPDATED",
        entity_type="BOOK_TAX_PROFILE",
        entity_id=profile.id,
        after_data={k: str(v) if v is not None else None for k, v in updates.items()},
        ip_address=ip_address,
    )
    return _to_profile_resp(profile)


def _to_filing_summary(f: TaxFiling, vmap: dict[uuid.UUID, str]) -> TaxFilingSummaryItem:
    return TaxFilingSummaryItem(
        id=f.id,
        tax_type=f.tax_type,
        period_key=f.period_key,
        period_start=f.period_start,
        period_end=f.period_end,
        tax_year=f.tax_year,
        filing_frequency=f.filing_frequency,
        status=f.status,
        due_date=f.due_date,
        taxable_base=_fmt(f.taxable_base),
        exempt_amount=_fmt(f.exempt_amount),
        tax_payable=_fmt(f.tax_payable),
        surtax_payable=_fmt(f.surtax_payable),
        tax_reduction=_fmt(f.tax_reduction),
        credit_carryforward=_fmt(f.credit_carryforward),
        total_tax_due=_fmt(f.total_tax_due),
        accrual_voucher_id=f.accrual_voucher_id,
        accrual_voucher_no=vmap.get(f.accrual_voucher_id) if f.accrual_voucher_id else None,
        payment_voucher_id=f.payment_voucher_id,
        payment_voucher_no=vmap.get(f.payment_voucher_id) if f.payment_voucher_id else None,
        filed_receipt_no=f.filed_receipt_no,
        remark=f.remark,
        created_at=f.created_at,
        updated_at=f.updated_at,
    )


def _to_filing_detail(f: TaxFiling, vmap: dict[uuid.UUID, str]) -> TaxFilingDetailResponse:
    base = _to_filing_summary(f, vmap)
    return TaxFilingDetailResponse(
        **base.model_dump(),
        policy_snapshot=f.policy_snapshot or {},
        input_overrides=f.input_overrides or {},
        calc_breakdown=f.calc_breakdown or {},
        confirmed_at=f.confirmed_at,
        filed_at=f.filed_at,
    )


async def list_tax_filings(
    db: AsyncSession,
    *,
    book: Book,
    tax_type: str | None = None,
    tax_year: int | None = None,
) -> list[TaxFilingSummaryItem]:
    stmt = select(TaxFiling).where(TaxFiling.book_id == book.id)
    if tax_type:
        stmt = stmt.where(TaxFiling.tax_type == tax_type)
    if tax_year:
        stmt = stmt.where(TaxFiling.tax_year == tax_year)
    stmt = stmt.order_by(TaxFiling.period_end.desc(), TaxFiling.tax_type.asc())
    rows = (await db.execute(stmt)).scalars().all()
    vids: set[uuid.UUID] = set()
    for r in rows:
        if r.accrual_voucher_id:
            vids.add(r.accrual_voucher_id)
        if r.payment_voucher_id:
            vids.add(r.payment_voucher_id)
    vmap = await _load_voucher_nos(db, vids)
    return [_to_filing_summary(r, vmap) for r in rows]


async def get_tax_filing_detail(
    db: AsyncSession, *, filing_id: uuid.UUID
) -> TaxFilingDetailResponse:
    filing = (
        await db.execute(
            select(TaxFiling)
            .where(TaxFiling.id == filing_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if filing is None:
        raise NotFoundAppError("税务申报底稿不存在或无权访问", error_code="TAX_FILING_NOT_FOUND")
    vids = {v for v in (filing.accrual_voucher_id, filing.payment_voucher_id) if v is not None}
    vmap = await _load_voucher_nos(db, vids)
    return _to_filing_detail(filing, vmap)


async def calculate_and_save_vat_filing(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: VatCalculateRequest,
    ip_address: str | None = None,
) -> TaxFilingDetailResponse:
    period_start, period_end, tax_year, freq = parse_period_key(payload.period_key)
    ref_date = month_last_day(period_end)
    await assert_not_locked(
        db, book_id=book.id, tx_date=ref_date, period=period_end, module="TAX"
    )

    existing = (
        await db.execute(
            select(TaxFiling)
            .where(
                TaxFiling.book_id == book.id,
                TaxFiling.tax_type == TaxFilingType.VAT_SURTAX.value,
                TaxFiling.period_key == payload.period_key.strip().upper(),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if existing is not None and existing.status != TaxFilingStatus.DRAFT.value:
        raise ConflictAppError(
            "该期间增值税申报底稿已确认或已申报，如需重算请先撤回确认",
            error_code="TAX_FILING_LOCKED",
        )

    profile = await get_or_create_profile_model(db, book=book)
    vat_small_rules = await _load_active_policy(
        db, policy_code="VAT_SMALL_SCALE", ref_date=ref_date
    )
    vat_general_rules = await _load_active_policy(db, policy_code="VAT_GENERAL", ref_date=ref_date)
    surtax_rules = await _load_active_policy(db, policy_code="SURTAXES", ref_date=ref_date)

    # 自动取数：发票台账
    invs = (
        await db.execute(
            select(Invoice).where(
                Invoice.book_id == book.id,
                Invoice.period >= period_start,
                Invoice.period <= period_end,
                Invoice.status != InvoiceStatus.VOIDED.value,
            )
        )
    ).scalars().all()
    special_types = {InvoiceType.VAT_SPECIAL.value, InvoiceType.DIGITAL_SPECIAL.value}
    inv_spec_sales = sum(
        (
            to_money(i.amount_excl_tax)
            for i in invs
            if i.direction == InvoiceDirection.OUTPUT.value and i.invoice_type in special_types
        ),
        ZERO_MONEY,
    )
    inv_norm_sales = sum(
        (
            to_money(i.amount_excl_tax)
            for i in invs
            if i.direction == InvoiceDirection.OUTPUT.value and i.invoice_type not in special_types
        ),
        ZERO_MONEY,
    )
    inv_out_tax = sum(
        (
            to_money(i.tax_amount)
            for i in invs
            if i.direction == InvoiceDirection.OUTPUT.value
        ),
        ZERO_MONEY,
    )
    inv_in_spec_tax = sum(
        (
            to_money(i.tax_amount)
            for i in invs
            if i.direction == InvoiceDirection.INPUT.value and i.invoice_type in special_types
        ),
        ZERO_MONEY,
    )

    std_accts = _std_accounts(book.accounting_standard)
    rev_codes = std_accts["rev_codes"].split(",")
    book_rev = await _sum_posted_net_by_codes(
        db,
        book_id=book.id,
        codes=rev_codes,
        period_start=period_start,
        period_end=period_end,
        credit_normal=True,
    )
    uninvoiced_auto = max(ZERO_MONEY, book_rev - (inv_spec_sales + inv_norm_sales))

    # 一般纳税人优先从总账 2221 明细读取；若科目无发生额则按发票台账兜底
    ledger_out_vat = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210105"],
        period_start=period_start, period_end=period_end, credit_normal=True,
    )
    ledger_in_vat = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210101"],
        period_start=period_start, period_end=period_end, credit_normal=False,
    )
    ledger_trans_out = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210107"],
        period_start=period_start, period_end=period_end, credit_normal=True,
    )
    ledger_simp_vat = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["222115"],
        period_start=period_start, period_end=period_end, credit_normal=True,
    )
    ledger_vat_red = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210103"],
        period_start=period_start, period_end=period_end, credit_normal=False,
    )
    ledger_vat_pre = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210102"],
        period_start=period_start, period_end=period_end, credit_normal=False,
    )

    prev_key = previous_period_key(payload.period_key)
    prev_filing = (
        await db.execute(
            select(TaxFiling).where(
                TaxFiling.book_id == book.id,
                TaxFiling.tax_type == TaxFilingType.VAT_SURTAX.value,
                TaxFiling.period_key == prev_key,
            )
        )
    ).scalar_one_or_none()
    if prev_filing is not None:
        auto_prior_cf = to_money(prev_filing.credit_carryforward)
    else:
        auto_prior_cf = await _load_vat_leaf_net_debit_ending(
            db, book_id=book.id, before_period=period_start
        )

    eff_spec_sales = (
        payload.special_invoice_sales
        if payload.special_invoice_sales is not None
        else inv_spec_sales
    )
    eff_norm_sales = (
        payload.normal_invoice_sales
        if payload.normal_invoice_sales is not None
        else inv_norm_sales
    )
    eff_unin_sales = (
        payload.uninvoiced_sales if payload.uninvoiced_sales is not None else uninvoiced_auto
    )
    eff_out_vat = (
        payload.output_vat
        if payload.output_vat is not None
        else (ledger_out_vat if ledger_out_vat > ZERO_MONEY else inv_out_tax)
    )
    eff_in_vat = (
        payload.input_vat
        if payload.input_vat is not None
        else (ledger_in_vat if ledger_in_vat > ZERO_MONEY else inv_in_spec_tax)
    )
    eff_trans_out = (
        payload.input_tax_transfer_out
        if payload.input_tax_transfer_out is not None
        else max(ZERO_MONEY, ledger_trans_out)
    )
    eff_simp_vat = (
        payload.simplified_vat
        if payload.simplified_vat is not None
        else max(ZERO_MONEY, ledger_simp_vat)
    )
    eff_prior_cf = (
        payload.prior_credit_carryforward
        if payload.prior_credit_carryforward is not None
        else auto_prior_cf
    )
    eff_vat_red = (
        payload.vat_tax_reduction
        if payload.vat_tax_reduction is not None
        else max(ZERO_MONEY, ledger_vat_red)
    )
    eff_vat_pre = (
        payload.vat_prepaid if payload.vat_prepaid is not None else max(ZERO_MONEY, ledger_vat_pre)
    )

    calc = calculate_vat_and_surtax(
        taxpayer_type=book.taxpayer_type,
        filing_frequency=freq,
        city_tier=profile.city_tier,
        use_preferential_vat_rate=profile.use_preferential_vat_rate,
        surtax_reduction_eligible=profile.surtax_reduction_eligible,
        special_invoice_sales=eff_spec_sales,
        normal_invoice_sales=eff_norm_sales,
        uninvoiced_sales=eff_unin_sales,
        output_vat=eff_out_vat,
        input_vat=eff_in_vat,
        input_tax_transfer_out=eff_trans_out,
        simplified_vat=eff_simp_vat,
        prior_credit_carryforward=eff_prior_cf,
        vat_tax_reduction=eff_vat_red,
        vat_prepaid=eff_vat_pre,
        vat_small_rules=vat_small_rules,
        surtax_rules=surtax_rules,
    )

    overrides: dict[str, Any] = {}
    for k in (
        "special_invoice_sales",
        "normal_invoice_sales",
        "uninvoiced_sales",
        "output_vat",
        "input_vat",
        "input_tax_transfer_out",
        "simplified_vat",
        "prior_credit_carryforward",
        "vat_tax_reduction",
        "vat_prepaid",
    ):
        val = getattr(payload, k)
        if val is not None:
            overrides[k] = _fmt(val)

    policy_snap = {
        "VAT_SMALL_SCALE": vat_small_rules,
        "VAT_GENERAL": vat_general_rules,
        "SURTAXES": surtax_rules,
    }
    norm_key = payload.period_key.strip().upper()
    if existing is None:
        filing = TaxFiling(
            tenant_id=book.tenant_id,
            book_id=book.id,
            tax_type=TaxFilingType.VAT_SURTAX.value,
            period_key=norm_key,
            period_start=period_start,
            period_end=period_end,
            tax_year=tax_year,
            filing_frequency=freq,
            status=TaxFilingStatus.DRAFT.value,
            due_date=compute_due_date(period_end),
            policy_snapshot=policy_snap,
            input_overrides=overrides,
            calc_breakdown=calc.breakdown,
            taxable_base=calc.taxable_base,
            exempt_amount=calc.exempt_amount,
            tax_payable=calc.tax_payable,
            surtax_payable=calc.surtax_payable,
            tax_reduction=calc.tax_reduction,
            credit_carryforward=calc.credit_carryforward,
            total_tax_due=calc.total_tax_due,
            remark=payload.remark.strip(),
            created_by=actor_user_id,
        )
        db.add(filing)
    else:
        filing = existing
        filing.due_date = compute_due_date(period_end)
        filing.policy_snapshot = policy_snap
        filing.input_overrides = overrides
        filing.calc_breakdown = calc.breakdown
        filing.taxable_base = calc.taxable_base
        filing.exempt_amount = calc.exempt_amount
        filing.tax_payable = calc.tax_payable
        filing.surtax_payable = calc.surtax_payable
        filing.tax_reduction = calc.tax_reduction
        filing.credit_carryforward = calc.credit_carryforward
        filing.total_tax_due = calc.total_tax_due
        if payload.remark.strip():
            filing.remark = payload.remark.strip()

    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TAX_VAT_CALCULATED",
        entity_type="TAX_FILING",
        entity_id=filing.id,
        after_data={
            "period_key": norm_key,
            "tax_payable": _fmt(filing.tax_payable),
            "surtax_payable": _fmt(filing.surtax_payable),
            "credit_carryforward": _fmt(filing.credit_carryforward),
            "total_tax_due": _fmt(filing.total_tax_due),
        },
        ip_address=ip_address,
    )
    return await get_tax_filing_detail(db, filing_id=filing.id)


async def calculate_and_save_cit_filing(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CitCalculateRequest,
    ip_address: str | None = None,
) -> TaxFilingDetailResponse:
    period_start, period_end, tax_year, freq = parse_period_key(payload.period_key)
    ref_date = month_last_day(period_end)
    await assert_not_locked(
        db, book_id=book.id, tx_date=ref_date, period=period_end, module="TAX"
    )

    norm_key = payload.period_key.strip().upper()
    existing = (
        await db.execute(
            select(TaxFiling)
            .where(
                TaxFiling.book_id == book.id,
                TaxFiling.tax_type == TaxFilingType.CIT_PREPAY.value,
                TaxFiling.period_key == norm_key,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if existing is not None and existing.status != TaxFilingStatus.DRAFT.value:
        raise ConflictAppError(
            "该期间企业所得税预缴底稿已确认或已申报，如需重算请先撤回确认",
            error_code="TAX_FILING_LOCKED",
        )

    profile = await get_or_create_profile_model(db, book=book)
    cit_rules = await _load_active_policy(db, policy_code="CIT_CORPORATE", ref_date=ref_date)

    # 自动取自利润表本年累计（行1/行2/行30）与资产负债表期末资产总额
    inc_stmt = await generate_income_statement(
        db, book=book, period=period_end, period_type="YTD"
    )
    is_by_line = {ln.line_no: to_money(ln.ytd_amount) for ln in inc_stmt.lines}
    auto_rev = is_by_line.get(1, ZERO_MONEY)
    auto_cost = is_by_line.get(2, ZERO_MONEY)
    auto_profit = is_by_line.get(30, ZERO_MONEY)

    bs = await generate_balance_sheet(db, book=book, period=period_end)
    auto_assets = (
        to_money(profile.total_assets_override)
        if profile.total_assets_override is not None
        else to_money(bs.assets_ending_total)
    )
    active_emp_cnt = int(
        (
            await db.execute(
                select(func.count(Employee.id)).where(
                    Employee.book_id == book.id,
                    Employee.status == EmployeeStatus.ACTIVE.value,
                )
            )
        ).scalar_one()
    )
    auto_emp = (
        profile.employee_count_override
        if profile.employee_count_override is not None
        else active_emp_cnt
    )

    all_year_adjs = (
        await db.execute(
            select(CitAdjustment).where(
                CitAdjustment.book_id == book.id,
                CitAdjustment.tax_year == tax_year,
            )
        )
    ).scalars().all()
    adjs = [a for a in all_year_adjs if parse_period_key(a.period_key)[1] <= period_end]
    add_b = sum(
        (to_money(a.adjustment_amount) for a in adjs if a.category == "ADD_BACK"), ZERO_MONEY
    )
    ded = sum(
        (to_money(a.adjustment_amount) for a in adjs if a.category == "DEDUCTION"), ZERO_MONEY
    )
    loss_c = sum(
        (to_money(a.adjustment_amount) for a in adjs if a.category == "LOSS_CARRYFORWARD"),
        ZERO_MONEY,
    )

    # 同年度前期已确认/已申报的累计已预缴所得税额
    prior_filings = (
        await db.execute(
            select(TaxFiling).where(
                TaxFiling.book_id == book.id,
                TaxFiling.tax_type == TaxFilingType.CIT_PREPAY.value,
                TaxFiling.tax_year == tax_year,
                TaxFiling.period_end < period_start,
                TaxFiling.status.in_(
                    [TaxFilingStatus.CONFIRMED.value, TaxFilingStatus.FILED.value]
                ),
            )
        )
    ).scalars().all()
    auto_prior_paid = sum((to_money(pf.total_tax_due) for pf in prior_filings), ZERO_MONEY)

    calc = calculate_cit_prepayment(
        cit_rate_mode=profile.cit_rate_mode,
        ytd_revenue=payload.ytd_revenue if payload.ytd_revenue is not None else auto_rev,
        ytd_cost=payload.ytd_cost if payload.ytd_cost is not None else auto_cost,
        ytd_book_profit=(
            payload.ytd_book_profit if payload.ytd_book_profit is not None else auto_profit
        ),
        total_add_back=add_b,
        total_deduction=ded,
        total_loss_carryforward=loss_c,
        ytd_prior_prepaid=(
            payload.ytd_prior_prepaid if payload.ytd_prior_prepaid is not None else auto_prior_paid
        ),
        employee_count=payload.employee_count if payload.employee_count is not None else auto_emp,
        total_assets=payload.total_assets if payload.total_assets is not None else auto_assets,
        cit_rules=cit_rules,
    )

    overrides: dict[str, Any] = {}
    for k in ("ytd_revenue", "ytd_cost", "ytd_book_profit", "ytd_prior_prepaid", "total_assets"):
        val = getattr(payload, k)
        if val is not None:
            overrides[k] = _fmt(val)
    if payload.employee_count is not None:
        overrides["employee_count"] = payload.employee_count

    policy_snap = {"CIT_CORPORATE": cit_rules}
    if existing is None:
        filing = TaxFiling(
            tenant_id=book.tenant_id,
            book_id=book.id,
            tax_type=TaxFilingType.CIT_PREPAY.value,
            period_key=norm_key,
            period_start=period_start,
            period_end=period_end,
            tax_year=tax_year,
            filing_frequency=freq,
            status=TaxFilingStatus.DRAFT.value,
            due_date=compute_due_date(period_end),
            policy_snapshot=policy_snap,
            input_overrides=overrides,
            calc_breakdown=calc.breakdown,
            taxable_base=calc.taxable_base,
            exempt_amount=ZERO_MONEY,
            tax_payable=calc.tax_payable,
            surtax_payable=ZERO_MONEY,
            tax_reduction=calc.tax_reduction,
            credit_carryforward=ZERO_MONEY,
            total_tax_due=calc.total_tax_due,
            remark=payload.remark.strip(),
            created_by=actor_user_id,
        )
        db.add(filing)
    else:
        filing = existing
        filing.due_date = compute_due_date(period_end)
        filing.policy_snapshot = policy_snap
        filing.input_overrides = overrides
        filing.calc_breakdown = calc.breakdown
        filing.taxable_base = calc.taxable_base
        filing.tax_payable = calc.tax_payable
        filing.tax_reduction = calc.tax_reduction
        filing.total_tax_due = calc.total_tax_due
        if payload.remark.strip():
            filing.remark = payload.remark.strip()

    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TAX_CIT_CALCULATED",
        entity_type="TAX_FILING",
        entity_id=filing.id,
        after_data={
            "period_key": norm_key,
            "taxable_base": _fmt(filing.taxable_base),
            "tax_payable": _fmt(filing.tax_payable),
            "total_tax_due": _fmt(filing.total_tax_due),
        },
        ip_address=ip_address,
    )
    return await get_tax_filing_detail(db, filing_id=filing.id)


async def confirm_tax_filing(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    filing_id: uuid.UUID,
    ip_address: str | None = None,
) -> TaxFilingDetailResponse:
    filing = (
        await db.execute(select(TaxFiling).where(TaxFiling.id == filing_id).with_for_update())
    ).scalar_one_or_none()
    if filing is None:
        raise NotFoundAppError("税务申报底稿不存在", error_code="TAX_FILING_NOT_FOUND")
    if filing.status != TaxFilingStatus.DRAFT.value:
        raise ConflictAppError("当前状态不可重复确认", error_code="TAX_FILING_INVALID_STATE")
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=month_last_day(filing.period_end),
        period=filing.period_end,
        module="TAX",
    )
    filing.status = TaxFilingStatus.CONFIRMED.value
    filing.confirmed_by = actor_user_id
    filing.confirmed_at = datetime.now(UTC)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TAX_FILING_CONFIRMED",
        entity_type="TAX_FILING",
        entity_id=filing.id,
        after_data={"tax_type": filing.tax_type, "period_key": filing.period_key},
        ip_address=ip_address,
    )
    return await get_tax_filing_detail(db, filing_id=filing.id)


async def reopen_tax_filing(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    filing_id: uuid.UUID,
    ip_address: str | None = None,
) -> TaxFilingDetailResponse:
    filing = (
        await db.execute(select(TaxFiling).where(TaxFiling.id == filing_id).with_for_update())
    ).scalar_one_or_none()
    if filing is None:
        raise NotFoundAppError("税务申报底稿不存在", error_code="TAX_FILING_NOT_FOUND")
    if filing.status == TaxFilingStatus.FILED.value:
        raise ConflictAppError("已标记申报的底稿不允许撤回", error_code="TAX_FILING_ALREADY_FILED")
    if filing.accrual_voucher_id is not None or filing.payment_voucher_id is not None:
        raise ConflictAppError(
            "已关联记账凭证，请先删除草稿凭证后再撤回确认",
            error_code="TAX_FILING_HAS_VOUCHERS",
        )
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=month_last_day(filing.period_end),
        period=filing.period_end,
        module="TAX",
    )
    filing.status = TaxFilingStatus.DRAFT.value
    filing.confirmed_by = None
    filing.confirmed_at = None
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TAX_FILING_REOPENED",
        entity_type="TAX_FILING",
        entity_id=filing.id,
        after_data={"tax_type": filing.tax_type, "period_key": filing.period_key},
        ip_address=ip_address,
    )
    return await get_tax_filing_detail(db, filing_id=filing.id)


async def mark_tax_filing_filed(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    filing_id: uuid.UUID,
    payload: MarkTaxFilingFiledRequest,
    ip_address: str | None = None,
) -> TaxFilingDetailResponse:
    filing = (
        await db.execute(select(TaxFiling).where(TaxFiling.id == filing_id).with_for_update())
    ).scalar_one_or_none()
    if filing is None:
        raise NotFoundAppError("税务申报底稿不存在", error_code="TAX_FILING_NOT_FOUND")
    if filing.status == TaxFilingStatus.DRAFT.value:
        raise ConflictAppError("请先确认底稿后再标记已申报", error_code="TAX_FILING_NOT_CONFIRMED")
    if filing.status == TaxFilingStatus.FILED.value:
        raise ConflictAppError("该申报单已标记为已申报", error_code="TAX_FILING_ALREADY_FILED")

    filing.status = TaxFilingStatus.FILED.value
    filing.filed_by = actor_user_id
    filing.filed_at = datetime.now(UTC)
    filing.filed_receipt_no = payload.receipt_no.strip()
    if payload.remark.strip():
        filing.remark = payload.remark.strip()
    await db.flush()

    if payload.lock_tax_period:
        tax_label = "增值税及附加" if filing.tax_type == "VAT_SURTAX" else "企业所得税预缴"
        await create_lock(
            db,
            book=book,
            actor_user_id=actor_user_id,
            payload=CreateTransactionLockRequest(
                module="TAX",
                lock_period=filing.period_end,
                reason=f"{filing.period_key} {tax_label}已申报自动锁账",
            ),
            ip_address=ip_address,
        )

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TAX_FILING_MARKED_FILED",
        entity_type="TAX_FILING",
        entity_id=filing.id,
        after_data={
            "period_key": filing.period_key,
            "receipt_no": filing.filed_receipt_no,
            "locked": payload.lock_tax_period,
        },
        ip_address=ip_address,
    )
    return await get_tax_filing_detail(db, filing_id=filing.id)


async def generate_tax_filing_vouchers(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    filing_id: uuid.UUID,
    payload: GenerateTaxVouchersRequest,
    ip_address: str | None = None,
) -> TaxFilingDetailResponse:
    filing = (
        await db.execute(select(TaxFiling).where(TaxFiling.id == filing_id).with_for_update())
    ).scalar_one_or_none()
    if filing is None:
        raise NotFoundAppError("税务申报底稿不存在", error_code="TAX_FILING_NOT_FOUND")
    if filing.status == TaxFilingStatus.DRAFT.value:
        raise ConflictAppError(
            "请先确认申报底稿后再生成凭证", error_code="TAX_FILING_NOT_CONFIRMED"
        )

    v_date = payload.voucher_date or month_last_day(filing.period_end)
    v_period = v_date.strftime("%Y-%m")
    await assert_not_locked(db, book_id=book.id, tx_date=v_date, period=v_period, module="TAX")

    want_accrual = payload.mode in {"BOTH", "ACCRUAL"} and filing.accrual_voucher_id is None
    want_payment = payload.mode in {"BOTH", "PAYMENT"} and filing.payment_voucher_id is None
    if not want_accrual and not want_payment:
        raise ConflictAppError("所需凭证已生成，请勿重复生单", error_code="TAX_VOUCHERS_EXIST")

    accts = _std_accounts(book.accounting_standard)
    bd = filing.calc_breakdown or {}
    created_any = False

    if want_accrual:
        lines: list[VoucherLineInput] = []
        summary = (
            f"计提 {filing.period_key} 增值税及附加税费"
            if filing.tax_type == TaxFilingType.VAT_SURTAX.value
            else f"计提 {filing.period_key} 企业所得税预缴"
        )
        if filing.tax_type == TaxFilingType.VAT_SURTAX.value:
            if book.taxpayer_type == "SMALL_SCALE":
                exempt_saved = to_money(bd.get("vat_exempt_saved", "0.00"))
                if exempt_saved > ZERO_MONEY:
                    a_simp = await _find_leaf_account(db, book_id=book.id, code="222115")
                    a_inc = await _find_leaf_account(
                        db, book_id=book.id, code=accts["exempt_income"]
                    )
                    lines.extend(
                        [
                            VoucherLineInput(
                                account_id=a_simp.id,
                                summary="小规模免征增值税减免结转",
                                debit_amount=exempt_saved,
                                credit_amount=ZERO_MONEY,
                            ),
                            VoucherLineInput(
                                account_id=a_inc.id,
                                summary="小规模免征增值税减免结转",
                                debit_amount=ZERO_MONEY,
                                credit_amount=exempt_saved,
                            ),
                        ]
                    )
            else:
                gen_vat = to_money(bd.get("general_vat_payable", "0.00"))
                if gen_vat > ZERO_MONEY:
                    a_out = await _find_leaf_account(db, book_id=book.id, code="22210110")
                    a_unpaid = await _find_leaf_account(db, book_id=book.id, code="222102")
                    lines.extend(
                        [
                            VoucherLineInput(
                                account_id=a_out.id,
                                summary=f"结转 {filing.period_key} 未交增值税",
                                debit_amount=gen_vat,
                                credit_amount=ZERO_MONEY,
                            ),
                            VoucherLineInput(
                                account_id=a_unpaid.id,
                                summary=f"结转 {filing.period_key} 未交增值税",
                                debit_amount=ZERO_MONEY,
                                credit_amount=gen_vat,
                            ),
                        ]
                    )
            surtaxes = bd.get("surtaxes", {})
            for key, exp_code, liab_code, label in (
                ("city_maintenance", accts["city_exp"], "222104", "城市维护建设税"),
                ("education_surcharge", accts["edu_exp"], "222107", "教育费附加"),
                ("local_education_surcharge", accts["local_edu_exp"], "222108", "地方教育附加"),
            ):
                amt = to_money(surtaxes.get(key, {}).get("payable", "0.00"))
                if amt > ZERO_MONEY:
                    a_exp = await _find_leaf_account(db, book_id=book.id, code=exp_code)
                    a_liab = await _find_leaf_account(db, book_id=book.id, code=liab_code)
                    lines.extend(
                        [
                            VoucherLineInput(
                                account_id=a_exp.id,
                                summary=f"计提 {filing.period_key} {label}",
                                debit_amount=amt,
                                credit_amount=ZERO_MONEY,
                            ),
                            VoucherLineInput(
                                account_id=a_liab.id,
                                summary=f"计提 {filing.period_key} {label}",
                                debit_amount=ZERO_MONEY,
                                credit_amount=amt,
                            ),
                        ]
                    )
        else:
            cit_due = to_money(bd.get("current_cit_due", "0.00"))
            if cit_due > ZERO_MONEY:
                a_exp = await _find_leaf_account(db, book_id=book.id, code=accts["cit_exp"])
                a_liab = await _find_leaf_account(db, book_id=book.id, code="222105")
                lines.extend(
                    [
                        VoucherLineInput(
                            account_id=a_exp.id,
                            summary=summary,
                            debit_amount=cit_due,
                            credit_amount=ZERO_MONEY,
                        ),
                        VoucherLineInput(
                            account_id=a_liab.id,
                            summary=summary,
                            debit_amount=ZERO_MONEY,
                            credit_amount=cit_due,
                        ),
                    ]
                )

        if lines:
            v_acc = await create_voucher_draft(
                db,
                book=book,
                actor_user_id=actor_user_id,
                payload=CreateVoucherRequest(voucher_date=v_date, summary=summary, lines=lines),
                source_type=VoucherSourceType.TAX.value,
                source_id=filing.id,
                ip_address=ip_address,
            )
            filing.accrual_voucher_id = v_acc.id
            created_any = True
            if payload.auto_post:
                await approve_voucher(
                    db, book=book, actor_user_id=actor_user_id, voucher_id=v_acc.id,
                    ip_address=ip_address,
                )
                await post_voucher(
                    db, book=book, actor_user_id=actor_user_id, voucher_id=v_acc.id,
                    ip_address=ip_address,
                )

    if want_payment:
        lines_p: list[VoucherLineInput] = []
        summary_p = (
            f"缴纳 {filing.period_key} 增值税及附加税费"
            if filing.tax_type == TaxFilingType.VAT_SURTAX.value
            else f"缴纳 {filing.period_key} 企业所得税"
        )
        bank_acct = await _find_leaf_account(db, book_id=book.id, code=payload.bank_account_code)
        total_pay = ZERO_MONEY

        if filing.tax_type == TaxFilingType.VAT_SURTAX.value:
            vat_due = to_money(bd.get("vat_net_due", "0.00"))
            if book.taxpayer_type == "SMALL_SCALE":
                if vat_due > ZERO_MONEY:
                    a_simp = await _find_leaf_account(db, book_id=book.id, code="222115")
                    lines_p.append(
                        VoucherLineInput(
                            account_id=a_simp.id,
                            summary=f"缴纳 {filing.period_key} 增值税",
                            debit_amount=vat_due,
                            credit_amount=ZERO_MONEY,
                        )
                    )
                    total_pay += vat_due
            else:
                gen_vat = to_money(bd.get("general_vat_payable", "0.00"))
                gen_pay = min(gen_vat, vat_due)
                simp_pay = max(ZERO_MONEY, vat_due - gen_pay)
                if gen_pay > ZERO_MONEY:
                    a_unpaid = await _find_leaf_account(db, book_id=book.id, code="222102")
                    lines_p.append(
                        VoucherLineInput(
                            account_id=a_unpaid.id,
                            summary=f"缴纳 {filing.period_key} 一般计税增值税",
                            debit_amount=gen_pay,
                            credit_amount=ZERO_MONEY,
                        )
                    )
                    total_pay += gen_pay
                if simp_pay > ZERO_MONEY:
                    a_simp = await _find_leaf_account(db, book_id=book.id, code="222115")
                    lines_p.append(
                        VoucherLineInput(
                            account_id=a_simp.id,
                            summary=f"缴纳 {filing.period_key} 简易计税增值税",
                            debit_amount=simp_pay,
                            credit_amount=ZERO_MONEY,
                        )
                    )
                    total_pay += simp_pay

            surtaxes = bd.get("surtaxes", {})
            for key, liab_code, label in (
                ("city_maintenance", "222104", "城市维护建设税"),
                ("education_surcharge", "222107", "教育费附加"),
                ("local_education_surcharge", "222108", "地方教育附加"),
            ):
                amt = to_money(surtaxes.get(key, {}).get("payable", "0.00"))
                if amt > ZERO_MONEY:
                    a_liab = await _find_leaf_account(db, book_id=book.id, code=liab_code)
                    lines_p.append(
                        VoucherLineInput(
                            account_id=a_liab.id,
                            summary=f"缴纳 {filing.period_key} {label}",
                            debit_amount=amt,
                            credit_amount=ZERO_MONEY,
                        )
                    )
                    total_pay += amt
        else:
            cit_due = to_money(bd.get("current_cit_due", "0.00"))
            if cit_due > ZERO_MONEY:
                a_liab = await _find_leaf_account(db, book_id=book.id, code="222105")
                lines_p.append(
                    VoucherLineInput(
                        account_id=a_liab.id,
                        summary=summary_p,
                        debit_amount=cit_due,
                        credit_amount=ZERO_MONEY,
                    )
                )
                total_pay += cit_due

        if total_pay > ZERO_MONEY:
            lines_p.append(
                VoucherLineInput(
                    account_id=bank_acct.id,
                    summary=summary_p,
                    debit_amount=ZERO_MONEY,
                    credit_amount=total_pay,
                )
            )
            v_pay = await create_voucher_draft(
                db,
                book=book,
                actor_user_id=actor_user_id,
                payload=CreateVoucherRequest(voucher_date=v_date, summary=summary_p, lines=lines_p),
                source_type=VoucherSourceType.TAX.value,
                source_id=filing.id,
                ip_address=ip_address,
            )
            filing.payment_voucher_id = v_pay.id
            created_any = True
            if payload.auto_post:
                await approve_voucher(
                    db, book=book, actor_user_id=actor_user_id, voucher_id=v_pay.id,
                    ip_address=ip_address,
                )
                await post_voucher(
                    db, book=book, actor_user_id=actor_user_id, voucher_id=v_pay.id,
                    ip_address=ip_address,
                )

    if not created_any:
        raise ValidationAppError("本期无需要生成凭证的应税金额")

    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TAX_VOUCHERS_GENERATED",
        entity_type="TAX_FILING",
        entity_id=filing.id,
        after_data={
            "mode": payload.mode,
            "accrual_voucher_id": (
                str(filing.accrual_voucher_id) if filing.accrual_voucher_id else None
            ),
            "payment_voucher_id": (
                str(filing.payment_voucher_id) if filing.payment_voucher_id else None
            ),
        },
        ip_address=ip_address,
    )
    return await get_tax_filing_detail(db, filing_id=filing.id)


async def export_tax_filing_excel(
    db: AsyncSession, *, book: Book, filing_id: uuid.UUID
) -> tuple[str, bytes]:
    filing = (
        await db.execute(
            select(TaxFiling)
            .where(TaxFiling.id == filing_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if filing is None:
        raise NotFoundAppError("税务申报底稿不存在", error_code="TAX_FILING_NOT_FOUND")
    if filing.tax_type == TaxFilingType.VAT_SURTAX.value:
        fname = f"电子税局_增值税及附加税费申报表_{filing.period_key}.xlsx"
        return fname, build_vat_filing_excel(book=book, filing=filing)
    all_year_adjs = (
        await db.execute(
            select(CitAdjustment)
            .where(
                CitAdjustment.book_id == book.id,
                CitAdjustment.tax_year == filing.tax_year,
            )
            .order_by(CitAdjustment.created_at.asc())
        )
    ).scalars().all()
    adjs = sorted(
        (a for a in all_year_adjs if parse_period_key(a.period_key)[1] <= filing.period_end),
        key=lambda a: (parse_period_key(a.period_key)[1], a.created_at),
    )
    fname = f"电子税局_企业所得税月季预缴A类_{filing.period_key}.xlsx"
    return fname, build_cit_filing_excel(book=book, filing=filing, adjustments=adjs)


# ---------------- 企税纳税调整台账 ----------------


def _to_adj_resp(a: CitAdjustment) -> CitAdjustmentResponse:
    return CitAdjustmentResponse(
        id=a.id,
        tax_year=a.tax_year,
        period_key=a.period_key,
        category=a.category,
        item_code=a.item_code,
        item_name=a.item_name,
        book_amount=_fmt(a.book_amount),
        tax_allowed_amount=_fmt(a.tax_allowed_amount),
        adjustment_amount=_fmt(a.adjustment_amount),
        legal_basis=a.legal_basis,
        remark=a.remark,
        created_at=a.created_at,
    )


async def list_cit_adjustments(
    db: AsyncSession, *, book: Book, tax_year: int | None = None
) -> list[CitAdjustmentResponse]:
    stmt = select(CitAdjustment).where(CitAdjustment.book_id == book.id)
    if tax_year is not None:
        stmt = stmt.where(CitAdjustment.tax_year == tax_year)
    rows = (
        await db.execute(
            stmt.order_by(CitAdjustment.period_key.desc(), CitAdjustment.created_at.desc())
        )
    ).scalars().all()
    return [_to_adj_resp(r) for r in rows]


async def create_cit_adjustment(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateCitAdjustmentRequest,
    ip_address: str | None = None,
) -> CitAdjustmentResponse:
    _, period_end, parsed_year, _ = parse_period_key(payload.period_key)
    if parsed_year != payload.tax_year:
        raise ValidationAppError(
            f"所属期间 {payload.period_key} 的年份（{parsed_year}）与纳税年度"
            f"（{payload.tax_year}）不一致",
            error_code="TAX_YEAR_PERIOD_MISMATCH",
        )
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=month_last_day(period_end),
        period=period_end,
        module="TAX",
    )
    if payload.adjustment_amount is not None:
        adj_amt = to_money(payload.adjustment_amount)
    elif payload.category == "ADD_BACK":
        adj_amt = max(
            ZERO_MONEY, to_money(payload.book_amount) - to_money(payload.tax_allowed_amount)
        )
    elif payload.category == "DEDUCTION":
        adj_amt = max(
            ZERO_MONEY, to_money(payload.tax_allowed_amount) - to_money(payload.book_amount)
        )
    else:
        adj_amt = to_money(payload.book_amount)

    adj = CitAdjustment(
        tenant_id=book.tenant_id,
        book_id=book.id,
        tax_year=payload.tax_year,
        period_key=payload.period_key.strip().upper(),
        category=payload.category,
        item_code=payload.item_code.strip().upper(),
        item_name=payload.item_name.strip(),
        book_amount=to_money(payload.book_amount),
        tax_allowed_amount=to_money(payload.tax_allowed_amount),
        adjustment_amount=adj_amt,
        legal_basis=payload.legal_basis.strip(),
        remark=payload.remark.strip(),
        created_by=actor_user_id,
    )
    db.add(adj)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="CIT_ADJUSTMENT_CREATED",
        entity_type="CIT_ADJUSTMENT",
        entity_id=adj.id,
        after_data={
            "category": adj.category,
            "item_name": adj.item_name,
            "adjustment_amount": _fmt(adj.adjustment_amount),
        },
        ip_address=ip_address,
    )
    return _to_adj_resp(adj)


async def delete_cit_adjustment(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    adj_id: uuid.UUID,
    ip_address: str | None = None,
) -> None:
    adj = (
        await db.execute(select(CitAdjustment).where(CitAdjustment.id == adj_id).with_for_update())
    ).scalar_one_or_none()
    if adj is None:
        raise NotFoundAppError("纳税调整记录不存在", error_code="CIT_ADJUSTMENT_NOT_FOUND")
    _, period_end, _, _ = parse_period_key(adj.period_key)
    await assert_not_locked(
        db, book_id=book.id, tx_date=month_last_day(period_end), period=period_end, module="TAX"
    )
    await db.delete(adj)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="CIT_ADJUSTMENT_DELETED",
        entity_type="CIT_ADJUSTMENT",
        entity_id=adj_id,
        ip_address=ip_address,
    )


# ---------------- 印花税与财产行为税 ----------------


def _to_stamp_resp(e: StampDutyEntry, vmap: dict[uuid.UUID, str]) -> StampDutyEntryResponse:
    return StampDutyEntryResponse(
        id=e.id,
        tax_kind=e.tax_kind,
        tax_item_code=e.tax_item_code,
        tax_item_name=e.tax_item_name,
        contract_no=e.contract_no,
        counterparty_name=e.counterparty_name,
        sign_date=e.sign_date,
        period=e.period,
        taxable_amount=_fmt(e.taxable_amount),
        tax_rate=f"{e.tax_rate:.6f}",
        gross_tax=_fmt(e.gross_tax),
        reduction_rate=f"{e.reduction_rate:.6f}",
        reduction_amount=_fmt(e.reduction_amount),
        net_tax=_fmt(e.net_tax),
        voucher_id=e.voucher_id,
        voucher_no=vmap.get(e.voucher_id) if e.voucher_id else None,
        remark=e.remark,
        created_at=e.created_at,
    )


async def list_stamp_duty_entries(
    db: AsyncSession,
    *,
    book: Book,
    period: str | None = None,
    tax_kind: str | None = None,
) -> StampDutyListResponse:
    stmt = select(StampDutyEntry).where(StampDutyEntry.book_id == book.id)
    if period:
        stmt = stmt.where(StampDutyEntry.period == period)
    if tax_kind:
        stmt = stmt.where(StampDutyEntry.tax_kind == tax_kind)
    rows = (
        await db.execute(
            stmt.order_by(StampDutyEntry.sign_date.desc(), StampDutyEntry.created_at.desc())
        )
    ).scalars().all()
    vids = {r.voucher_id for r in rows if r.voucher_id is not None}
    vmap = await _load_voucher_nos(db, vids)
    return StampDutyListResponse(
        total_taxable_amount=_fmt(sum((to_money(r.taxable_amount) for r in rows), ZERO_MONEY)),
        total_gross_tax=_fmt(sum((to_money(r.gross_tax) for r in rows), ZERO_MONEY)),
        total_reduction_amount=_fmt(sum((to_money(r.reduction_amount) for r in rows), ZERO_MONEY)),
        total_net_tax=_fmt(sum((to_money(r.net_tax) for r in rows), ZERO_MONEY)),
        items=[_to_stamp_resp(r, vmap) for r in rows],
    )


async def create_stamp_duty_entry(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateStampDutyEntryRequest,
    ip_address: str | None = None,
) -> StampDutyEntryResponse:
    period = payload.sign_date.strftime("%Y-%m")
    await assert_not_locked(
        db, book_id=book.id, tx_date=payload.sign_date, period=period, module="TAX"
    )
    profile = await get_or_create_profile_model(db, book=book)
    stamp_rules = await _load_active_policy(
        db, policy_code="STAMP_DUTY", ref_date=payload.sign_date
    )
    apply_red = (
        payload.apply_six_taxes_reduction
        if payload.apply_six_taxes_reduction is not None
        else profile.surtax_reduction_eligible
    )
    item_name, rate, gross, red_rate, red_amt, net = calculate_stamp_duty_item(
        tax_kind=payload.tax_kind,
        tax_item_code=payload.tax_item_code.strip().upper(),
        tax_item_name=payload.tax_item_name,
        taxable_amount=payload.taxable_amount,
        tax_rate_override=payload.tax_rate,
        apply_six_taxes_reduction=apply_red,
        stamp_rules=stamp_rules,
    )
    entry = StampDutyEntry(
        tenant_id=book.tenant_id,
        book_id=book.id,
        tax_kind=payload.tax_kind,
        tax_item_code=payload.tax_item_code.strip().upper(),
        tax_item_name=item_name,
        contract_no=payload.contract_no.strip(),
        counterparty_name=payload.counterparty_name.strip(),
        sign_date=payload.sign_date,
        period=period,
        taxable_amount=to_money(payload.taxable_amount),
        tax_rate=rate,
        gross_tax=gross,
        reduction_rate=red_rate,
        reduction_amount=red_amt,
        net_tax=net,
        remark=payload.remark.strip(),
        created_by=actor_user_id,
    )
    db.add(entry)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="STAMP_DUTY_CREATED",
        entity_type="STAMP_DUTY_ENTRY",
        entity_id=entry.id,
        after_data={"item": item_name, "net_tax": _fmt(net)},
        ip_address=ip_address,
    )
    return _to_stamp_resp(entry, {})


async def delete_stamp_duty_entry(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    entry_id: uuid.UUID,
    ip_address: str | None = None,
) -> None:
    entry = (
        await db.execute(
            select(StampDutyEntry).where(StampDutyEntry.id == entry_id).with_for_update()
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundAppError("税源台账记录不存在", error_code="STAMP_DUTY_NOT_FOUND")
    if entry.voucher_id is not None:
        raise ConflictAppError(
            "该记录已关联凭证，请先删除草稿凭证后再删除", error_code="STAMP_DUTY_VOUCHERED"
        )
    await assert_not_locked(
        db, book_id=book.id, tx_date=entry.sign_date, period=entry.period, module="TAX"
    )
    await db.delete(entry)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="STAMP_DUTY_DELETED",
        entity_type="STAMP_DUTY_ENTRY",
        entity_id=entry_id,
        ip_address=ip_address,
    )


async def generate_stamp_duty_voucher(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: GenerateStampDutyVoucherRequest,
    ip_address: str | None = None,
) -> StampDutyListResponse:
    requested_ids = set(payload.entry_ids)
    entries = (
        await db.execute(
            select(StampDutyEntry)
            .where(StampDutyEntry.id.in_(requested_ids))
            .with_for_update()
        )
    ).scalars().all()
    if len(entries) != len(requested_ids):
        raise NotFoundAppError(
            "部分或全部税源记录不存在或无权访问", error_code="STAMP_DUTY_NOT_FOUND"
        )
    if any(e.voucher_id is not None for e in entries):
        raise ConflictAppError(
            "存在已生凭证的税源记录，请勿重复勾选", error_code="STAMP_DUTY_VOUCHERED"
        )

    v_date = payload.voucher_date or max(e.sign_date for e in entries)
    v_period = v_date.strftime("%Y-%m")
    await assert_not_locked(db, book_id=book.id, tx_date=v_date, period=v_period, module="TAX")

    accts = _std_accounts(book.accounting_standard)
    kind_liab_map = {
        "STAMP_DUTY": (accts["stamp_exp"], "222109", "印花税"),
        "PROPERTY_TAX": (accts["other_tax_exp"], "222110", "房产税"),
        "LAND_USE_TAX": (accts["other_tax_exp"], "222111", "城镇土地使用税"),
        "VEHICLE_VESSEL_TAX": (accts["other_tax_exp"], "222112", "车船税"),
    }
    grouped: dict[str, Decimal] = {}
    for e in entries:
        amt = to_money(e.net_tax)
        if amt > ZERO_MONEY:
            grouped[e.tax_kind] = grouped.get(e.tax_kind, ZERO_MONEY) + amt
    if not grouped:
        raise ValidationAppError("选中税源记录的应纳税额合计为 0，无需生成凭证")

    lines: list[VoucherLineInput] = []
    for kind, amt in sorted(grouped.items()):
        exp_code, liab_code, label = kind_liab_map[kind]
        a_exp = await _find_leaf_account(db, book_id=book.id, code=exp_code)
        a_liab = await _find_leaf_account(db, book_id=book.id, code=liab_code)
        lines.extend(
            [
                VoucherLineInput(
                    account_id=a_exp.id,
                    summary=f"计提 {v_period} {label}",
                    debit_amount=amt,
                    credit_amount=ZERO_MONEY,
                ),
                VoucherLineInput(
                    account_id=a_liab.id,
                    summary=f"计提 {v_period} {label}",
                    debit_amount=ZERO_MONEY,
                    credit_amount=amt,
                ),
            ]
        )

    v = await create_voucher_draft(
        db,
        book=book,
        actor_user_id=actor_user_id,
        payload=CreateVoucherRequest(
            voucher_date=v_date,
            summary=f"计提 {v_period} 印花税及财产行为税（{len(entries)} 笔）",
            lines=lines,
        ),
        source_type=VoucherSourceType.TAX.value,
        source_id=entries[0].id,
        ip_address=ip_address,
    )
    for e in entries:
        e.voucher_id = v.id
    if payload.auto_post:
        await approve_voucher(
            db, book=book, actor_user_id=actor_user_id, voucher_id=v.id, ip_address=ip_address
        )
        await post_voucher(
            db, book=book, actor_user_id=actor_user_id, voucher_id=v.id, ip_address=ip_address
        )
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="STAMP_DUTY_VOUCHER_GENERATED",
        entity_type="VOUCHER",
        entity_id=v.id,
        after_data={
            "voucher_id": str(v.id),
            "entry_count": len(entries),
            "entry_ids": [str(e.id) for e in entries],
            "auto_post": payload.auto_post,
        },
        ip_address=ip_address,
    )
    return await list_stamp_duty_entries(db, book=book)


async def export_stamp_duty_excel(
    db: AsyncSession, *, book: Book, period: str | None = None
) -> tuple[str, bytes]:
    stmt = select(StampDutyEntry).where(StampDutyEntry.book_id == book.id)
    if period:
        stmt = stmt.where(StampDutyEntry.period == period)
    entries = (
        await db.execute(stmt.order_by(StampDutyEntry.sign_date.asc()))
    ).scalars().all()
    label = period or "全部期间"
    return f"电子税局_财产和行为税税源明细_{label}.xlsx", build_stamp_duty_excel(
        book=book, period_label=label, entries=list(entries)
    )


# ---------------- 征期日历 ----------------


async def get_tax_calendar(
    db: AsyncSession, *, book: Book, year: int | None = None, as_of: date | None = None
) -> TaxCalendarResponse:
    target_year = year or int(book.current_period[:4])
    ref_day = as_of or date.today()
    profile = await get_or_create_profile_model(db, book=book)

    filings = (
        await db.execute(
            select(TaxFiling).where(
                TaxFiling.book_id == book.id, TaxFiling.tax_year == target_year
            )
        )
    ).scalars().all()
    filing_map = {(f.tax_type, f.period_key): f for f in filings}

    payrolls = (
        await db.execute(
            select(PayrollRun).where(
                PayrollRun.book_id == book.id, PayrollRun.tax_year == target_year
            )
        )
    ).scalars().all()
    payroll_map = {r.period: r for r in payrolls}

    duties = (
        await db.execute(
            select(StampDutyEntry).where(
                StampDutyEntry.book_id == book.id,
                StampDutyEntry.period.like(f"{target_year:04d}-%"),
            )
        )
    ).scalars().all()
    duty_by_q: dict[str, list[StampDutyEntry]] = {}
    for d in duties:
        m = int(d.period[5:7])
        qkey = f"{target_year:04d}-Q{(m - 1) // 3 + 1}"
        duty_by_q.setdefault(qkey, []).append(d)

    items: list[TaxCalendarItem] = []

    def _add_filing_node(tax_type: str, label: str, pkey: str, pend: str) -> None:
        due = compute_due_date(pend)
        f = filing_map.get((tax_type, pkey))
        status = f.status if f is not None else "UNSTARTED"
        items.append(
            TaxCalendarItem(
                tax_type=tax_type,
                tax_label=label,
                period_key=pkey,
                due_date=due,
                days_remaining=(due - ref_day).days,
                status=status,
                filing_id=f.id if f is not None else None,
                total_tax_due=_fmt(f.total_tax_due) if f is not None else "0.00",
            )
        )

    if book.vat_filing_frequency == "MONTHLY":
        for m in range(1, 13):
            pk = f"{target_year:04d}-{m:02d}"
            _add_filing_node("VAT_SURTAX", "增值税及附加（月报）", pk, pk)
    else:
        for q in range(1, 5):
            _add_filing_node(
                "VAT_SURTAX",
                "增值税及附加（季报）",
                f"{target_year:04d}-Q{q}",
                f"{target_year:04d}-{q * 3:02d}",
            )

    if profile.cit_filing_frequency == "MONTHLY":
        for m in range(1, 13):
            pk = f"{target_year:04d}-{m:02d}"
            _add_filing_node("CIT_PREPAY", "企业所得税预缴（月报）", pk, pk)
    else:
        for q in range(1, 5):
            _add_filing_node(
                "CIT_PREPAY",
                "企业所得税预缴（季报）",
                f"{target_year:04d}-Q{q}",
                f"{target_year:04d}-{q * 3:02d}",
            )

    for m in range(1, 13):
        pk = f"{target_year:04d}-{m:02d}"
        due = compute_due_date(pk)
        pr = payroll_map.get(pk)
        status = (
            "FILED"
            if pr is not None and pr.status == "PAID"
            else pr.status
            if pr is not None
            else "UNSTARTED"
        )
        items.append(
            TaxCalendarItem(
                tax_type="IIT",
                tax_label="个人所得税（工资薪金）",
                period_key=pk,
                due_date=due,
                days_remaining=(due - ref_day).days,
                status=status,
                filing_id=None,
                total_tax_due=_fmt(pr.total_iit) if pr is not None else "0.00",
            )
        )

    for q in range(1, 5):
        qk = f"{target_year:04d}-Q{q}"
        due = compute_due_date(f"{target_year:04d}-{q * 3:02d}")
        q_entries = duty_by_q.get(qk, [])
        if not q_entries:
            st = "UNSTARTED"
        elif all(e.voucher_id is not None for e in q_entries):
            st = "CONFIRMED"
        else:
            st = "DRAFT"
        items.append(
            TaxCalendarItem(
                tax_type="STAMP_DUTY",
                tax_label="印花税及财产行为税",
                period_key=qk,
                due_date=due,
                days_remaining=(due - ref_day).days,
                status=st,
                filing_id=None,
                total_tax_due=_fmt(sum((to_money(e.net_tax) for e in q_entries), ZERO_MONEY)),
            )
        )

    items.sort(key=lambda x: (x.due_date, x.tax_type))
    overdue = sum(1 for i in items if i.days_remaining < 0 and i.status != "FILED")
    upcoming = sum(1 for i in items if 0 <= i.days_remaining <= 15 and i.status != "FILED")
    return TaxCalendarResponse(
        year=target_year,
        as_of=ref_day,
        upcoming_count=upcoming,
        overdue_count=overdue,
        items=items,
    )


# ---------------- 税务风控体检 ----------------


def _to_scan_summary(s: TaxHealthScan) -> TaxHealthScanSummaryItem:
    return TaxHealthScanSummaryItem(
        id=s.id,
        period=s.period,
        score=s.score,
        risk_level=s.risk_level,
        total_checks=s.total_checks,
        passed_count=s.passed_count,
        warn_count=s.warn_count,
        high_risk_count=s.high_risk_count,
        created_at=s.created_at,
    )


def _to_scan_detail(s: TaxHealthScan) -> TaxHealthScanDetailResponse:
    return TaxHealthScanDetailResponse(
        **_to_scan_summary(s).model_dump(),
        metrics=s.metrics or {},
        findings=[TaxHealthFinding.model_validate(f) for f in (s.findings or [])],
    )


async def execute_tax_health_scan(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    period: str,
    ip_address: str | None = None,
) -> TaxHealthScanDetailResponse:
    profile = await get_or_create_profile_model(db, book=book)
    score, risk_level, metrics, findings = await run_tax_health_checks(
        db, book=book, profile=profile, period=period
    )
    scan = TaxHealthScan(
        tenant_id=book.tenant_id,
        book_id=book.id,
        period=period,
        score=score,
        risk_level=risk_level,
        total_checks=len(findings),
        passed_count=sum(1 for f in findings if f["severity"] == "PASS"),
        warn_count=sum(1 for f in findings if f["severity"] == "WARN"),
        high_risk_count=sum(1 for f in findings if f["severity"] == "HIGH"),
        metrics=metrics,
        findings=findings,
        created_by=actor_user_id,
    )
    db.add(scan)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TAX_HEALTH_SCAN_EXECUTED",
        entity_type="TAX_HEALTH_SCAN",
        entity_id=scan.id,
        after_data={"period": period, "score": score, "risk_level": risk_level},
        ip_address=ip_address,
    )
    return _to_scan_detail(scan)


async def list_tax_health_scans(
    db: AsyncSession, *, book: Book, period: str | None = None
) -> list[TaxHealthScanSummaryItem]:
    stmt = select(TaxHealthScan).where(TaxHealthScan.book_id == book.id)
    if period:
        stmt = stmt.where(TaxHealthScan.period == period)
    rows = (
        await db.execute(stmt.order_by(TaxHealthScan.created_at.desc()).limit(50))
    ).scalars().all()
    return [_to_scan_summary(r) for r in rows]


async def get_tax_health_scan(
    db: AsyncSession, *, scan_id: uuid.UUID
) -> TaxHealthScanDetailResponse:
    scan = (
        await db.execute(select(TaxHealthScan).where(TaxHealthScan.id == scan_id))
    ).scalar_one_or_none()
    if scan is None:
        raise NotFoundAppError("税务风控体检报告不存在", error_code="TAX_SCAN_NOT_FOUND")
    return _to_scan_detail(scan)


# ---------------- 凭证源单追溯 ----------------


async def get_tax_voucher_source_summary(
    db: AsyncSession, *, book: Book, source_id: uuid.UUID
) -> TaxVoucherSourceSummary:
    filing = (
        await db.execute(
            select(TaxFiling).where(TaxFiling.book_id == book.id, TaxFiling.id == source_id)
        )
    ).scalar_one_or_none()
    if filing is not None:
        label = "增值税及附加税费" if filing.tax_type == "VAT_SURTAX" else "企业所得税预缴"
        return TaxVoucherSourceSummary(
            source_kind="TAX_FILING",
            source_id=filing.id,
            title=f"{filing.period_key} {label}申报底稿",
            subtitle=f"应缴税费合计 ¥{_fmt(filing.total_tax_due)} · 状态 {filing.status}",
            period_key=filing.period_key,
        )

    duty = (
        await db.execute(
            select(StampDutyEntry).where(
                StampDutyEntry.book_id == book.id, StampDutyEntry.id == source_id
            )
        )
    ).scalar_one_or_none()
    if duty is not None:
        return TaxVoucherSourceSummary(
            source_kind="STAMP_DUTY",
            source_id=duty.id,
            title=f"{duty.period} 印花税及财产行为税计提",
            subtitle=f"首笔税目：{duty.tax_item_name} · 计税金额 ¥{_fmt(duty.taxable_amount)}",
            period_key=duty.period,
        )

    raise NotFoundAppError("未找到关联税务源单记录", error_code="TAX_SOURCE_NOT_FOUND")


# ---------------- 报税待办清单与电子税局栏次照抄表 ----------------


async def _preview_vat_calc(
    db: AsyncSession, *, book: Book, profile: BookTaxProfile, period_key: str
) -> tuple[Decimal, list[dict[str, Any]], dict[str, Any]]:
    """只读计算指定期间增值税及附加税费申报栏次（不写入 TaxFiling）。"""
    period_start, period_end, _tax_year, freq = parse_period_key(period_key)
    ref_date = month_last_day(period_end)
    vat_small_rules = await _load_active_policy(
        db, policy_code="VAT_SMALL_SCALE", ref_date=ref_date
    )
    surtax_rules = await _load_active_policy(db, policy_code="SURTAXES", ref_date=ref_date)

    invs = (
        await db.execute(
            select(Invoice).where(
                Invoice.book_id == book.id,
                Invoice.period >= period_start,
                Invoice.period <= period_end,
                Invoice.status != InvoiceStatus.VOIDED.value,
            )
        )
    ).scalars().all()
    special_types = {InvoiceType.VAT_SPECIAL.value, InvoiceType.DIGITAL_SPECIAL.value}
    inv_spec_sales = sum(
        (
            to_money(i.amount_excl_tax)
            for i in invs
            if i.direction == InvoiceDirection.OUTPUT.value and i.invoice_type in special_types
        ),
        ZERO_MONEY,
    )
    inv_norm_sales = sum(
        (
            to_money(i.amount_excl_tax)
            for i in invs
            if i.direction == InvoiceDirection.OUTPUT.value and i.invoice_type not in special_types
        ),
        ZERO_MONEY,
    )
    inv_out_tax = sum(
        (
            to_money(i.tax_amount)
            for i in invs
            if i.direction == InvoiceDirection.OUTPUT.value
        ),
        ZERO_MONEY,
    )
    inv_in_spec_tax = sum(
        (
            to_money(i.tax_amount)
            for i in invs
            if i.direction == InvoiceDirection.INPUT.value and i.invoice_type in special_types
        ),
        ZERO_MONEY,
    )

    std_accts = _std_accounts(book.accounting_standard)
    rev_codes = std_accts["rev_codes"].split(",")
    book_rev = await _sum_posted_net_by_codes(
        db,
        book_id=book.id,
        codes=rev_codes,
        period_start=period_start,
        period_end=period_end,
        credit_normal=True,
    )
    uninvoiced_auto = max(ZERO_MONEY, book_rev - (inv_spec_sales + inv_norm_sales))
    ledger_out_vat = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210105"],
        period_start=period_start, period_end=period_end, credit_normal=True,
    )
    ledger_in_vat = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210101"],
        period_start=period_start, period_end=period_end, credit_normal=False,
    )
    ledger_trans_out = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210107"],
        period_start=period_start, period_end=period_end, credit_normal=True,
    )
    ledger_simp_vat = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["222115"],
        period_start=period_start, period_end=period_end, credit_normal=True,
    )
    ledger_vat_red = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210103"],
        period_start=period_start, period_end=period_end, credit_normal=False,
    )
    ledger_vat_pre = await _sum_posted_net_by_codes(
        db, book_id=book.id, codes=["22210102"],
        period_start=period_start, period_end=period_end, credit_normal=False,
    )
    prev_key = previous_period_key(period_key)
    prev_filing = (
        await db.execute(
            select(TaxFiling).where(
                TaxFiling.book_id == book.id,
                TaxFiling.tax_type == TaxFilingType.VAT_SURTAX.value,
                TaxFiling.period_key == prev_key,
            )
        )
    ).scalar_one_or_none()
    if prev_filing is not None:
        auto_prior_cf = to_money(prev_filing.credit_carryforward)
    else:
        auto_prior_cf = await _load_vat_leaf_net_debit_ending(
            db, book_id=book.id, before_period=period_start
        )

    calc = calculate_vat_and_surtax(
        taxpayer_type=book.taxpayer_type,
        filing_frequency=freq,
        city_tier=profile.city_tier,
        use_preferential_vat_rate=profile.use_preferential_vat_rate,
        surtax_reduction_eligible=profile.surtax_reduction_eligible,
        special_invoice_sales=inv_spec_sales,
        normal_invoice_sales=inv_norm_sales,
        uninvoiced_sales=uninvoiced_auto,
        output_vat=ledger_out_vat if ledger_out_vat > ZERO_MONEY else inv_out_tax,
        input_vat=ledger_in_vat if ledger_in_vat > ZERO_MONEY else inv_in_spec_tax,
        input_tax_transfer_out=max(ZERO_MONEY, ledger_trans_out),
        simplified_vat=max(ZERO_MONEY, ledger_simp_vat),
        prior_credit_carryforward=auto_prior_cf,
        vat_tax_reduction=max(ZERO_MONEY, ledger_vat_red),
        vat_prepaid=max(ZERO_MONEY, ledger_vat_pre),
        vat_small_rules=vat_small_rules,
        surtax_rules=surtax_rules,
    )
    return (
        calc.total_tax_due,
        list(calc.breakdown.get("declaration_rows", [])),
        calc.breakdown,
    )


async def _preview_cit_calc(
    db: AsyncSession, *, book: Book, profile: BookTaxProfile, period_key: str
) -> tuple[Decimal, list[dict[str, Any]], dict[str, Any]]:
    """只读计算指定期间企业所得税预缴（A 类）申报栏次（不写入 TaxFiling）。"""
    period_start, period_end, tax_year, _freq = parse_period_key(period_key)
    ref_date = month_last_day(period_end)
    cit_rules = await _load_active_policy(db, policy_code="CIT_CORPORATE", ref_date=ref_date)

    inc_stmt = await generate_income_statement(
        db, book=book, period=period_end, period_type="YTD"
    )
    is_by_line = {ln.line_no: to_money(ln.ytd_amount) for ln in inc_stmt.lines}
    auto_rev = is_by_line.get(1, ZERO_MONEY)
    auto_cost = is_by_line.get(2, ZERO_MONEY)
    auto_profit = is_by_line.get(30, ZERO_MONEY)

    bs = await generate_balance_sheet(db, book=book, period=period_end)
    auto_assets = (
        to_money(profile.total_assets_override)
        if profile.total_assets_override is not None
        else to_money(bs.assets_ending_total)
    )
    active_emp_cnt = int(
        (
            await db.execute(
                select(func.count(Employee.id)).where(
                    Employee.book_id == book.id,
                    Employee.status == EmployeeStatus.ACTIVE.value,
                )
            )
        ).scalar_one()
    )
    auto_emp = (
        profile.employee_count_override
        if profile.employee_count_override is not None
        else active_emp_cnt
    )
    all_year_adjs = (
        await db.execute(
            select(CitAdjustment).where(
                CitAdjustment.book_id == book.id,
                CitAdjustment.tax_year == tax_year,
            )
        )
    ).scalars().all()
    adjs = [a for a in all_year_adjs if parse_period_key(a.period_key)[1] <= period_end]
    add_b = sum(
        (to_money(a.adjustment_amount) for a in adjs if a.category == "ADD_BACK"), ZERO_MONEY
    )
    ded = sum(
        (to_money(a.adjustment_amount) for a in adjs if a.category == "DEDUCTION"), ZERO_MONEY
    )
    loss_c = sum(
        (to_money(a.adjustment_amount) for a in adjs if a.category == "LOSS_CARRYFORWARD"),
        ZERO_MONEY,
    )
    prior_filings = (
        await db.execute(
            select(TaxFiling).where(
                TaxFiling.book_id == book.id,
                TaxFiling.tax_type == TaxFilingType.CIT_PREPAY.value,
                TaxFiling.tax_year == tax_year,
                TaxFiling.period_end < period_start,
                TaxFiling.status.in_(
                    [TaxFilingStatus.CONFIRMED.value, TaxFilingStatus.FILED.value]
                ),
            )
        )
    ).scalars().all()
    auto_prior_paid = sum((to_money(pf.total_tax_due) for pf in prior_filings), ZERO_MONEY)

    calc = calculate_cit_prepayment(
        cit_rate_mode=profile.cit_rate_mode,
        ytd_revenue=auto_rev,
        ytd_cost=auto_cost,
        ytd_book_profit=auto_profit,
        total_add_back=add_b,
        total_deduction=ded,
        total_loss_carryforward=loss_c,
        ytd_prior_prepaid=auto_prior_paid,
        employee_count=auto_emp,
        total_assets=auto_assets,
        cit_rules=cit_rules,
    )
    return (
        calc.total_tax_due,
        list(calc.breakdown.get("declaration_rows", [])),
        calc.breakdown,
    )


def _find_bs_line(bs_lines: list[Any], keyword: str) -> tuple[str, str]:
    for ln in bs_lines:
        if ln.label == keyword:
            return str(ln.line_no), ln.ending_amount
    for ln in bs_lines:
        if keyword in ln.label:
            return str(ln.line_no), ln.ending_amount
    return "", "0.00"


def _find_bs_amount(bs_lines: list[Any], keyword: str) -> str:
    return _find_bs_line(bs_lines, keyword)[1]


async def get_tax_filing_guide(
    db: AsyncSession, *, book: Book, period: str | None = None
) -> TaxFilingGuideResponse:
    raw_period = (period or book.current_period).strip()
    _, target_period, year, _ = parse_period_key(raw_period)
    month = int(target_period[5:7])
    quarter = (month - 1) // 3 + 1
    quarter_key = f"{year:04d}-Q{quarter}"
    is_quarter_end = month in (3, 6, 9, 12)
    due_day = compute_due_date(target_period)
    ref_day = date.today()
    days_remaining = (due_day - ref_day).days

    profile = await get_or_create_profile_model(db, book=book)
    checklist_rows = (
        await db.execute(
            select(TaxFilingChecklist).where(
                TaxFilingChecklist.book_id == book.id,
                TaxFilingChecklist.period == target_period,
            )
        )
    ).scalars().all()
    ck_map = {c.item_code: c for c in checklist_rows}

    def _ck(code: str) -> tuple[bool, bool, str, str, datetime | None]:
        row = ck_map.get(code)
        if row is None:
            return False, False, "", "", None
        return row.is_completed, row.is_zero_filing, row.receipt_no, row.note, row.completed_at

    items: list[TaxFilingGuideItem] = []

    # 1. 个税扣缴端全员全额申报（每月必报，无工资时零申报）
    pr = (
        await db.execute(
            select(PayrollRun).where(
                PayrollRun.book_id == book.id, PayrollRun.period == target_period
            )
        )
    ).scalar_one_or_none()
    iit_gross = to_money(pr.total_gross_pay) if pr else ZERO_MONEY
    iit_due = to_money(pr.total_iit) if pr else ZERO_MONEY
    iit_emp = int(pr.employee_count) if pr else 0
    iit_zero = iit_gross == ZERO_MONEY and iit_due == ZERO_MONEY
    c_done, c_zero, c_rcpt, c_note, c_at = _ck("IIT_MONTHLY")
    iit_personal_ded = (
        to_money(pr.total_personal_social_security) + to_money(pr.total_personal_housing_fund)
        if pr
        else ZERO_MONEY
    )
    iit_rows = [
        ETaxCopyRow(
            row_no="1", label="申报人数", value=str(iit_emp), hint="无发薪可填 0 人零申报"
        ),
        ETaxCopyRow(
            row_no="2", label="收入总额（元）", value=_fmt(iit_gross), hint="税前应发工资合计"
        ),
        ETaxCopyRow(
            row_no="3",
            label="三险一金个人扣除（元）",
            value=_fmt(iit_personal_ded),
            hint="个人社保 + 公积金",
        ),
        ETaxCopyRow(
            row_no="4",
            label="专项附加扣除（元）",
            value=_fmt(to_money(pr.total_special_additional_deduction) if pr else ZERO_MONEY),
            hint="子女教育/租房/房贷等",
        ),
        ETaxCopyRow(
            row_no="5",
            label="应补（退）个税（元）",
            value=_fmt(iit_due),
            hint="扣缴端汇总实缴额",
        ),
    ]
    items.append(
        TaxFilingGuideItem(
            item_code="IIT_MONTHLY",
            title="个人所得税全员全额申报",
            portal_name="自然人电子税务局扣缴端",
            period_key=target_period,
            due_date=due_day,
            days_remaining=days_remaining,
            is_required=True,
            recommended_zero_filing=iit_zero,
            estimated_tax_due=_fmt(iit_due),
            is_completed=c_done,
            is_zero_filing=c_zero or (c_done and iit_zero),
            receipt_no=c_rcpt,
            note=c_note,
            completed_at=c_at,
            step_guide=(
                "打开扣缴端 → 综合所得申报 → 若无发薪，选“正常工资薪金所得”零申报直接发送。"
                if iit_zero
                else "在薪酬个税页导出扣缴端 Excel → 导入扣缴端 → 算税并发送申报。"
            ),
            copy_rows=iit_rows,
        )
    )

    # 2. 增值税及附加税费
    vat_freq = book.vat_filing_frequency
    vat_required = vat_freq == "MONTHLY" or book.taxpayer_type == "GENERAL" or is_quarter_end
    if vat_required:
        vat_key = (
            target_period
            if (vat_freq == "MONTHLY" or book.taxpayer_type == "GENERAL")
            else quarter_key
        )
        saved_vat = (
            await db.execute(
                select(TaxFiling).where(
                    TaxFiling.book_id == book.id,
                    TaxFiling.tax_type == TaxFilingType.VAT_SURTAX.value,
                    TaxFiling.period_key == vat_key,
                )
            )
        ).scalar_one_or_none()
        if saved_vat is not None:
            vat_due = to_money(saved_vat.total_tax_due)
            vat_base = to_money(saved_vat.taxable_base)
            vat_raw_rows = list((saved_vat.calc_breakdown or {}).get("declaration_rows", []))
            vat_bd = saved_vat.calc_breakdown or {}
        else:
            vat_due, vat_raw_rows, vat_bd = await _preview_vat_calc(
                db, book=book, profile=profile, period_key=vat_key
            )
            vat_base = to_money(vat_bd.get("total_sales", "0.00"))
        vat_zero = vat_base == ZERO_MONEY and vat_due == ZERO_MONEY
        c_done, c_zero, c_rcpt, c_note, c_at = _ck("VAT_PERIOD")
        if saved_vat is not None and saved_vat.status == TaxFilingStatus.FILED.value and not c_done:
            c_done = True
            c_rcpt = c_rcpt or saved_vat.filed_receipt_no
        vat_copy = [
            ETaxCopyRow(
                row_no=str(r.get("row_no", "")),
                label=str(r.get("item", "")),
                value=str(r.get("amount", "0.00")),
                hint=str(r.get("hint", "")),
            )
            for r in vat_raw_rows
        ]
        surtax_amt = to_money(vat_bd.get("surtax_payable", "0.00"))
        vat_copy.append(
            ETaxCopyRow(
                row_no="附表",
                label="附加税费合计（城建+教育+地方教育）",
                value=_fmt(surtax_amt),
                hint="免征额内为 0.00，超额自动减半",
            )
        )
        items.append(
            TaxFilingGuideItem(
                item_code="VAT_PERIOD",
                title="增值税及附加税费申报",
                portal_name="电子税务局",
                period_key=vat_key,
                due_date=due_day,
                days_remaining=days_remaining,
                is_required=True,
                recommended_zero_filing=vat_zero,
                estimated_tax_due=_fmt(vat_due),
                is_completed=c_done,
                is_zero_filing=c_zero or (c_done and vat_zero),
                receipt_no=c_rcpt,
                note=c_note,
                completed_at=c_at,
                step_guide=(
                    "登录电子税务局 → 我要办税 → 税费申报及缴纳 → "
                    "增值税及附加税费申报，按栏次核对为 0 后提交。"
                    if vat_zero
                    else "按下方栏次逐行录入电子税务局，提交前核对合计应缴金额。"
                ),
                copy_rows=vat_copy,
            )
        )

    # 3. 企业所得税月/季预缴（A 类）
    cit_freq = profile.cit_filing_frequency
    cit_required = cit_freq == "MONTHLY" or is_quarter_end
    if cit_required:
        cit_key = target_period if cit_freq == "MONTHLY" else quarter_key
        saved_cit = (
            await db.execute(
                select(TaxFiling).where(
                    TaxFiling.book_id == book.id,
                    TaxFiling.tax_type == TaxFilingType.CIT_PREPAY.value,
                    TaxFiling.period_key == cit_key,
                )
            )
        ).scalar_one_or_none()
        if saved_cit is not None:
            cit_due = to_money(saved_cit.total_tax_due)
            cit_raw_rows = list((saved_cit.calc_breakdown or {}).get("declaration_rows", []))
        else:
            cit_due, cit_raw_rows, _cit_bd = await _preview_cit_calc(
                db, book=book, profile=profile, period_key=cit_key
            )
        cit_zero = cit_due == ZERO_MONEY and all(
            to_money(str(r.get("amount", "0.00"))) == ZERO_MONEY
            for r in cit_raw_rows
            if str(r.get("row_no", "")) in ("1", "3", "10")
        )
        c_done, c_zero, c_rcpt, c_note, c_at = _ck("CIT_PERIOD")
        if saved_cit is not None and saved_cit.status == TaxFilingStatus.FILED.value and not c_done:
            c_done = True
            c_rcpt = c_rcpt or saved_cit.filed_receipt_no
        cit_copy = [
            ETaxCopyRow(
                row_no=str(r.get("row_no", "")),
                label=str(r.get("item", "")),
                value=str(r.get("amount", "0.00")),
                hint=str(r.get("hint", "")),
            )
            for r in cit_raw_rows
        ]
        items.append(
            TaxFilingGuideItem(
                item_code="CIT_PERIOD",
                title="企业所得税月/季预缴申报（A 类）",
                portal_name="电子税务局",
                period_key=cit_key,
                due_date=due_day,
                days_remaining=days_remaining,
                is_required=True,
                recommended_zero_filing=cit_zero,
                estimated_tax_due=_fmt(cit_due),
                is_completed=c_done,
                is_zero_filing=c_zero or (c_done and cit_zero),
                receipt_no=c_rcpt,
                note=c_note,
                completed_at=c_at,
                step_guide=(
                    "登录电子税务局 → 企业所得税 A 类预缴，确认从业人数与资产总额后按 0 提交。"
                    if cit_zero
                    else "按本年累计数填报 A 类预缴表，核对小微减免额后提交。"
                ),
                copy_rows=cit_copy,
            )
        )

    # 4. 财务报表报送（资产负债表 + 利润表）
    bs = await generate_balance_sheet(db, book=book, period=target_period)
    inc = await generate_income_statement(db, book=book, period=target_period, period_type="YTD")
    inc_by_line = {ln.line_no: ln for ln in inc.lines}
    net_profit_ytd = (
        inc_by_line[32].ytd_amount
        if 32 in inc_by_line
        else (inc_by_line[30].ytd_amount if 30 in inc_by_line else "0.00")
    )
    rev_ytd = inc_by_line[1].ytd_amount if 1 in inc_by_line else "0.00"
    admin_exp_ytd = inc_by_line[5].ytd_amount if 5 in inc_by_line else "0.00"
    if is_quarter_end or book.taxpayer_type == "GENERAL":
        c_done, c_zero, c_rcpt, c_note, c_at = _ck("FIN_STATEMENTS")
        bs_cash_no, bs_cash_val = _find_bs_line(bs.assets_lines, "货币资金")
        bs_ar_no, bs_ar_val = _find_bs_line(bs.assets_lines, "应收账款")
        bs_oar_no, bs_oar_val = _find_bs_line(bs.assets_lines, "其他应收款")
        bs_ap_no, bs_ap_val = _find_bs_line(bs.liabilities_equity_lines, "应付账款")
        bs_oap_no, bs_oap_val = _find_bs_line(bs.liabilities_equity_lines, "其他应付款")
        fin_rows = [
            ETaxCopyRow(
                row_no=f"BS-{bs_cash_no or '1'}",
                label="货币资金",
                value=bs_cash_val,
            ),
            ETaxCopyRow(
                row_no=f"BS-{bs_ar_no or '4'}",
                label="应收账款",
                value=bs_ar_val,
            ),
            ETaxCopyRow(
                row_no=f"BS-{bs_oar_no or '8'}",
                label="其他应收款（含股东借款）",
                value=bs_oar_val,
            ),
            ETaxCopyRow(row_no="BS-合计", label="资产总计", value=bs.assets_ending_total),
            ETaxCopyRow(
                row_no=f"BS-{bs_ap_no or '33'}",
                label="应付账款",
                value=bs_ap_val,
            ),
            ETaxCopyRow(
                row_no=f"BS-{bs_oap_no or '39'}",
                label="其他应付款（含股东垫付）",
                value=bs_oap_val,
            ),
            ETaxCopyRow(
                row_no="BS-权益合计",
                label="负债和所有者权益总计",
                value=bs.liabilities_equity_ending_total,
            ),
            ETaxCopyRow(row_no="IS-1", label="营业收入（本年累计）", value=rev_ytd),
            ETaxCopyRow(row_no="IS-5", label="管理费用（本年累计）", value=admin_exp_ytd),
            ETaxCopyRow(row_no="IS-32", label="净利润（本年累计）", value=net_profit_ytd),
        ]
        items.append(
            TaxFilingGuideItem(
                item_code="FIN_STATEMENTS",
                title="财务报表报送（资产负债表 + 利润表）",
                portal_name="电子税务局",
                period_key=quarter_key if book.taxpayer_type == "SMALL_SCALE" else target_period,
                due_date=due_day,
                days_remaining=days_remaining,
                is_required=True,
                recommended_zero_filing=False,
                estimated_tax_due="0.00",
                is_completed=c_done,
                is_zero_filing=c_zero,
                receipt_no=c_rcpt,
                note=c_note,
                completed_at=c_at,
                step_guide=(
                    "建议先在财务报表页核对勾稽 0.00 误差，"
                    "再照抄核心栏次完成电子税务局财务报表报送。"
                ),
                copy_rows=fin_rows,
            )
        )

    # 5. 印花税及财产行为税（按季申报）
    if is_quarter_end:
        q_start = f"{year:04d}-{(quarter - 1) * 3 + 1:02d}"
        q_end = f"{year:04d}-{quarter * 3:02d}"
        duty_rows = (
            await db.execute(
                select(StampDutyEntry).where(
                    StampDutyEntry.book_id == book.id,
                    StampDutyEntry.period >= q_start,
                    StampDutyEntry.period <= q_end,
                )
            )
        ).scalars().all()
        duty_base = sum((to_money(d.taxable_amount) for d in duty_rows), ZERO_MONEY)
        duty_due = sum((to_money(d.net_tax) for d in duty_rows), ZERO_MONEY)
        duty_zero = duty_due == ZERO_MONEY and duty_base == ZERO_MONEY
        c_done, c_zero, c_rcpt, c_note, c_at = _ck("STAMP_DUTY")
        items.append(
            TaxFilingGuideItem(
                item_code="STAMP_DUTY",
                title="印花税及财产行为税申报",
                portal_name="电子税务局",
                period_key=quarter_key,
                due_date=due_day,
                days_remaining=days_remaining,
                is_required=True,
                recommended_zero_filing=duty_zero,
                estimated_tax_due=_fmt(duty_due),
                is_completed=c_done,
                is_zero_filing=c_zero or (c_done and duty_zero),
                receipt_no=c_rcpt,
                note=c_note,
                completed_at=c_at,
                step_guide=(
                    "若本季未签订应税合同且未增加实收资本，进入财产和行为税税源采集进行零申报即可。"
                    if duty_zero
                    else "按本季印花税台账核对税目及六税两费减半额后提交申报。"
                ),
                copy_rows=[
                    ETaxCopyRow(row_no="1", label="应税合同/账簿计税金额", value=_fmt(duty_base)),
                    ETaxCopyRow(row_no="2", label="本期应纳印花税（减免后）", value=_fmt(duty_due)),
                ],
            )
        )

    # 6. 季节性年度合规提醒（12月及次年1–6月）
    if month == 12 or month <= 6:
        report_year = year if month == 12 else year - 1
        aic_due = date(report_year + 1, 6, 30)
        cit_annual_due = date(report_year + 1, 5, 31)
        c_done, c_zero, c_rcpt, c_note, c_at = _ck("ANNUAL_AIC_REPORT")
        items.append(
            TaxFilingGuideItem(
                item_code="ANNUAL_AIC_REPORT",
                title=f"{report_year} 年度工商年报（公示系统）",
                portal_name="国家企业信用信息公示系统",
                period_key=f"{report_year:04d}",
                due_date=aic_due,
                days_remaining=(aic_due - ref_day).days,
                is_required=False,
                recommended_zero_filing=False,
                estimated_tax_due="0.00",
                is_completed=c_done,
                is_zero_filing=c_zero,
                receipt_no=c_rcpt,
                note=c_note,
                completed_at=c_at,
                step_guide=(
                    f"每年 1 月 1 日至 6 月 30 日报送上一年度（{report_year}）企业年报，"
                    "避免列入经营异常名录。"
                ),
                copy_rows=[
                    ETaxCopyRow(row_no="1", label="资产总额", value=bs.assets_ending_total),
                    ETaxCopyRow(
                        row_no="2",
                        label="负债总额",
                        value=_find_bs_amount(bs.liabilities_equity_lines, "负债合计"),
                    ),
                    ETaxCopyRow(
                        row_no="3",
                        label="所有者权益合计",
                        value=_find_bs_amount(bs.liabilities_equity_lines, "所有者权益合计"),
                    ),
                    ETaxCopyRow(row_no="4", label="营业总收入", value=rev_ytd),
                    ETaxCopyRow(row_no="5", label="净利润", value=net_profit_ytd),
                ],
            )
        )
        c_done, c_zero, c_rcpt, c_note, c_at = _ck("ANNUAL_CIT_RECON")
        items.append(
            TaxFilingGuideItem(
                item_code="ANNUAL_CIT_RECON",
                title=f"{report_year} 年度企业所得税汇算清缴",
                portal_name="电子税务局",
                period_key=f"{report_year:04d}",
                due_date=cit_annual_due,
                days_remaining=(cit_annual_due - ref_day).days,
                is_required=False,
                recommended_zero_filing=False,
                estimated_tax_due="0.00",
                is_completed=c_done,
                is_zero_filing=c_zero,
                receipt_no=c_rcpt,
                note=c_note,
                completed_at=c_at,
                step_guide=(
                    f"于 {report_year + 1} 年 5 月 31 日前完成年度汇算清缴"
                    "（含纳税调增/调减项与小微资质确认）。"
                ),
                copy_rows=[],
            )
        )

    req_items = [it for it in items if it.is_required]
    completed_count = sum(1 for it in req_items if it.is_completed)
    est_total = sum((to_money(it.estimated_tax_due) for it in req_items), ZERO_MONEY)
    all_zero = est_total == ZERO_MONEY and all(
        it.recommended_zero_filing for it in req_items if it.item_code != "FIN_STATEMENTS"
    )

    return TaxFilingGuideResponse(
        period=target_period,
        quarter_key=quarter_key,
        due_date=due_day,
        days_remaining=days_remaining,
        taxpayer_type=book.taxpayer_type,
        accounting_standard=book.accounting_standard,
        completed_count=completed_count,
        total_required_count=len(req_items),
        all_zero_recommended=all_zero,
        estimated_total_tax=_fmt(est_total),
        items=items,
    )


async def upsert_tax_checklist_item(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: UpdateTaxChecklistRequest,
    ip_address: str | None = None,
) -> TaxFilingGuideResponse:
    row = (
        await db.execute(
            select(TaxFilingChecklist).where(
                TaxFilingChecklist.book_id == book.id,
                TaxFilingChecklist.period == payload.period,
                TaxFilingChecklist.item_code == payload.item_code,
            )
        )
    ).scalar_one_or_none()
    now_dt = datetime.now(UTC)
    if row is None:
        row = TaxFilingChecklist(
            tenant_id=book.tenant_id,
            book_id=book.id,
            period=payload.period,
            item_code=payload.item_code,
            is_completed=payload.is_completed,
            is_zero_filing=payload.is_zero_filing,
            receipt_no=payload.receipt_no.strip(),
            note=payload.note.strip(),
            completed_at=now_dt if payload.is_completed else None,
            completed_by=actor_user_id if payload.is_completed else None,
        )
        db.add(row)
    else:
        row.is_completed = payload.is_completed
        row.is_zero_filing = payload.is_zero_filing
        row.receipt_no = payload.receipt_no.strip()
        row.note = payload.note.strip()
        row.completed_at = now_dt if payload.is_completed else None
        row.completed_by = actor_user_id if payload.is_completed else None
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="TAX_CHECKLIST_UPDATED",
        entity_type="TAX_FILING_CHECKLIST",
        entity_id=row.id,
        after_data={
            "period": payload.period,
            "item_code": payload.item_code,
            "is_completed": payload.is_completed,
            "receipt_no": row.receipt_no,
        },
        ip_address=ip_address,
    )
    return await get_tax_filing_guide(db, book=book, period=payload.period)
