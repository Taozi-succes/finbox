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
    GenerateStampDutyVoucherRequest,
    GenerateTaxVouchersRequest,
    MarkTaxFilingFiledRequest,
    StampDutyEntryResponse,
    StampDutyListResponse,
    TaxCalendarItem,
    TaxCalendarResponse,
    TaxFilingDetailResponse,
    TaxFilingSummaryItem,
    TaxHealthFinding,
    TaxHealthScanDetailResponse,
    TaxHealthScanSummaryItem,
    TaxVoucherSourceSummary,
    UpdateBookTaxProfileRequest,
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
