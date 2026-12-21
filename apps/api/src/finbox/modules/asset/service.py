"""固定资产卡片管理、变动、处置清理与月度自动折旧领域服务。"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from finbox.core.audit import record_audit
from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import (
    ConflictAppError,
    NotFoundAppError,
    ValidationAppError,
)
from finbox.models.asset import (
    AssetChangeType,
    DepreciationRecord,
    FixedAsset,
    FixedAssetChange,
    FixedAssetStatus,
)
from finbox.models.book import AuxiliaryItem, AuxType, Book
from finbox.models.ledger import Account, Voucher, VoucherSourceType
from finbox.modules.asset.depreciation import (
    DEFAULT_USEFUL_LIFE_MONTHS,
    compute_monthly_depreciation,
    compute_salvage_value,
    is_asset_eligible_for_period,
)
from finbox.modules.asset.schemas import (
    AssetChangeItem,
    AssetChangeRequest,
    AssetListResponse,
    AssetOverviewResponse,
    AssetVoucherSourceSummary,
    CreateFixedAssetRequest,
    DepreciationPreviewItem,
    DepreciationPreviewResponse,
    DepreciationRecordItem,
    DepreciationRunResponse,
    DisposeAssetRequest,
    FixedAssetDetailResponse,
    FixedAssetSummaryItem,
    RunDepreciationRequest,
)
from finbox.modules.invoice.service import resolve_aux_for_account, validate_aux_item_in_book
from finbox.modules.ledger.locks_service import (
    assert_not_locked,
    next_period_str,
    period_date_bounds,
)
from finbox.modules.ledger.schemas import CreateVoucherRequest, VoucherLineInput
from finbox.modules.ledger.voucher_service import (
    approve_voucher,
    create_voucher_draft,
    format_voucher_no,
    post_voucher,
)


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _default_dep_expense_code(standard: str) -> str:
    return "660205" if standard == "ENTERPRISE" else "560205"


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


async def _load_dept_names(
    db: AsyncSession, dept_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not dept_ids:
        return {}
    rows = (
        await db.execute(
            select(AuxiliaryItem.id, AuxiliaryItem.name).where(AuxiliaryItem.id.in_(dept_ids))
        )
    ).all()
    return {uid: name for uid, name in rows}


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


async def _next_asset_code(db: AsyncSession, *, book_id: uuid.UUID) -> str:
    existing = (
        await db.execute(
            select(FixedAsset.asset_code).where(
                FixedAsset.book_id == book_id,
                FixedAsset.asset_code.like("FA-%"),
            )
        )
    ).scalars().all()
    max_num = 0
    for code in existing:
        tail = code.replace("FA-", "", 1)
        if tail.isdigit():
            max_num = max(max_num, int(tail))
    return f"FA-{max_num + 1:04d}"


def _to_summary(
    asset: FixedAsset,
    dept_map: dict[uuid.UUID, str],
    voucher_map: dict[uuid.UUID, str],
) -> FixedAssetSummaryItem:
    net_val = max(
        ZERO_MONEY,
        to_money(asset.original_value)
        - to_money(asset.accumulated_depreciation)
        - to_money(asset.impairment_reserve),
    )
    return FixedAssetSummaryItem(
        id=asset.id,
        asset_code=asset.asset_code,
        name=asset.name,
        category=asset.category,
        specification=asset.specification,
        location=asset.location,
        department_aux_id=asset.department_aux_id,
        department_name=(
            dept_map.get(asset.department_aux_id) if asset.department_aux_id else None
        ),
        purchase_date=asset.purchase_date,
        start_depreciation_period=asset.start_depreciation_period,
        depreciation_method=asset.depreciation_method,
        original_value=_fmt(asset.original_value),
        salvage_rate=f"{asset.salvage_rate:.6f}",
        salvage_value=_fmt(asset.salvage_value),
        useful_life_months=asset.useful_life_months,
        accumulated_depreciation=_fmt(asset.accumulated_depreciation),
        impairment_reserve=_fmt(asset.impairment_reserve),
        net_value=_fmt(net_val),
        depreciated_months=asset.depreciated_months,
        remaining_months=max(0, asset.useful_life_months - asset.depreciated_months),
        asset_account_code=asset.asset_account_code,
        accumulated_dep_account_code=asset.accumulated_dep_account_code,
        expense_account_code=asset.expense_account_code,
        status=asset.status,
        disposal_date=asset.disposal_date,
        disposal_period=asset.disposal_period,
        disposal_voucher_id=asset.disposal_voucher_id,
        disposal_voucher_no=(
            voucher_map.get(asset.disposal_voucher_id) if asset.disposal_voucher_id else None
        ),
        remark=asset.remark,
        created_at=asset.created_at,
    )


async def create_fixed_asset(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateFixedAssetRequest,
    ip_address: str | None = None,
) -> FixedAssetDetailResponse:
    purchase_period = payload.purchase_date.strftime("%Y-%m")
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=payload.purchase_date,
        period=purchase_period,
        module="ASSET",
    )

    asset_code = (
        payload.asset_code.strip().upper()
        if payload.asset_code and payload.asset_code.strip()
        else await _next_asset_code(db, book_id=book.id)
    )
    dup = (
        await db.execute(
            select(FixedAsset.id).where(
                FixedAsset.book_id == book.id,
                FixedAsset.asset_code == asset_code,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictAppError(
            f"资产编号 {asset_code} 已存在", error_code="DUPLICATE_ASSET_CODE"
        )

    _, dept_aux_id = await validate_aux_item_in_book(
        db,
        book_id=book.id,
        aux_item_id=payload.department_aux_id,
        aux_type=AuxType.DEPARTMENT.value if payload.department_aux_id else None,
    )

    exp_code = (
        payload.expense_account_code.strip()
        if payload.expense_account_code and payload.expense_account_code.strip()
        else _default_dep_expense_code(book.accounting_standard)
    )
    await _find_leaf_account(db, book_id=book.id, code=payload.asset_account_code)
    await _find_leaf_account(db, book_id=book.id, code=payload.accumulated_dep_account_code)
    await _find_leaf_account(db, book_id=book.id, code=exp_code)

    orig = to_money(payload.original_value)
    salvage_val = compute_salvage_value(orig, payload.salvage_rate)
    init_acc = to_money(payload.initial_accumulated_depreciation)
    impairment = to_money(payload.impairment_reserve)
    if init_acc + impairment > orig:
        raise ValidationAppError(
            "期初累计折旧与减值准备之和不能超过资产原值",
            error_code="ASSET_VALUE_EXCEEDED",
        )
    life_months = payload.useful_life_months or DEFAULT_USEFUL_LIFE_MONTHS.get(
        payload.category, 60
    )
    start_period = payload.start_depreciation_period or next_period_str(purchase_period)
    init_status = (
        FixedAssetStatus.FULLY_DEPRECIATED.value
        if init_acc + impairment + salvage_val >= orig
        else FixedAssetStatus.ACTIVE.value
    )

    asset = FixedAsset(
        tenant_id=book.tenant_id,
        book_id=book.id,
        asset_code=asset_code,
        name=payload.name.strip(),
        category=payload.category,
        specification=payload.specification.strip(),
        location=payload.location.strip(),
        department_aux_id=dept_aux_id,
        purchase_date=payload.purchase_date,
        start_depreciation_period=start_period,
        depreciation_method=payload.depreciation_method,
        original_value=orig,
        salvage_rate=payload.salvage_rate,
        salvage_value=salvage_val,
        useful_life_months=life_months,
        initial_accumulated_depreciation=init_acc,
        accumulated_depreciation=init_acc,
        impairment_reserve=impairment,
        depreciated_months=payload.depreciated_months,
        asset_account_code=payload.asset_account_code.strip(),
        accumulated_dep_account_code=payload.accumulated_dep_account_code.strip(),
        expense_account_code=exp_code,
        status=init_status,
        remark=payload.remark.strip(),
        created_by=actor_user_id,
    )
    db.add(asset)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="FIXED_ASSET_CREATED",
        entity_type="FIXED_ASSET",
        entity_id=asset.id,
        after_data={
            "asset_code": asset.asset_code,
            "name": asset.name,
            "original_value": _fmt(orig),
            "start_depreciation_period": start_period,
        },
        ip_address=ip_address,
    )
    return await get_fixed_asset_detail(db, asset_id=asset.id)


async def list_fixed_assets(
    db: AsyncSession,
    *,
    book: Book,
    status: str | None = None,
    category: str | None = None,
    keyword: str | None = None,
) -> AssetListResponse:
    all_rows = (
        await db.execute(
            select(FixedAsset)
            .where(FixedAsset.book_id == book.id)
            .order_by(FixedAsset.asset_code.asc())
        )
    ).scalars().all()

    total_orig = ZERO_MONEY
    total_acc = ZERO_MONEY
    total_net = ZERO_MONEY
    active_cnt = paused_cnt = full_cnt = disp_cnt = 0
    for a in all_rows:
        if a.status in {FixedAssetStatus.DISPOSED.value, FixedAssetStatus.SCRAPPED.value}:
            disp_cnt += 1
            continue
        if a.status == FixedAssetStatus.ACTIVE.value:
            active_cnt += 1
        elif a.status == FixedAssetStatus.PAUSED.value:
            paused_cnt += 1
        elif a.status == FixedAssetStatus.FULLY_DEPRECIATED.value:
            full_cnt += 1
        total_orig += to_money(a.original_value)
        total_acc += to_money(a.accumulated_depreciation)
        total_net += max(
            ZERO_MONEY,
            to_money(a.original_value)
            - to_money(a.accumulated_depreciation)
            - to_money(a.impairment_reserve),
        )

    filters = [FixedAsset.book_id == book.id]
    if status:
        filters.append(FixedAsset.status == status)
    if category:
        filters.append(FixedAsset.category == category)
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        filters.append(
            or_(
                FixedAsset.asset_code.ilike(kw),
                FixedAsset.name.ilike(kw),
                FixedAsset.specification.ilike(kw),
                FixedAsset.location.ilike(kw),
            )
        )
    rows = (
        await db.execute(
            select(FixedAsset).where(*filters).order_by(FixedAsset.asset_code.asc())
        )
    ).scalars().all()

    dept_ids = {r.department_aux_id for r in rows if r.department_aux_id is not None}
    voucher_ids = {r.disposal_voucher_id for r in rows if r.disposal_voucher_id is not None}
    dept_map = await _load_dept_names(db, dept_ids)
    voucher_map = await _load_voucher_nos(db, voucher_ids)

    return AssetListResponse(
        overview=AssetOverviewResponse(
            total_count=len(all_rows),
            active_count=active_cnt,
            paused_count=paused_cnt,
            fully_depreciated_count=full_cnt,
            disposed_count=disp_cnt,
            total_original_value=_fmt(total_orig),
            total_accumulated_depreciation=_fmt(total_acc),
            total_net_value=_fmt(total_net),
        ),
        items=[_to_summary(r, dept_map, voucher_map) for r in rows],
    )


async def get_fixed_asset_detail(
    db: AsyncSession, *, asset_id: uuid.UUID
) -> FixedAssetDetailResponse:
    asset = (
        await db.execute(
            select(FixedAsset)
            .options(
                selectinload(FixedAsset.changes),
                selectinload(FixedAsset.depreciation_records),
            )
            .where(FixedAsset.id == asset_id)
        )
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundAppError("固定资产卡片不存在或无权访问", error_code="ASSET_NOT_FOUND")

    dept_ids: set[uuid.UUID] = set()
    voucher_ids: set[uuid.UUID] = set()
    if asset.department_aux_id:
        dept_ids.add(asset.department_aux_id)
    if asset.disposal_voucher_id:
        voucher_ids.add(asset.disposal_voucher_id)
    for ch in asset.changes:
        if ch.voucher_id:
            voucher_ids.add(ch.voucher_id)
    for rec in asset.depreciation_records:
        if rec.department_aux_id:
            dept_ids.add(rec.department_aux_id)
        if rec.voucher_id:
            voucher_ids.add(rec.voucher_id)

    dept_map = await _load_dept_names(db, dept_ids)
    voucher_map = await _load_voucher_nos(db, voucher_ids)
    summary = _to_summary(asset, dept_map, voucher_map)
    return FixedAssetDetailResponse(
        **summary.model_dump(),
        initial_accumulated_depreciation=_fmt(asset.initial_accumulated_depreciation),
        disposal_income=_fmt(asset.disposal_income),
        disposal_expense=_fmt(asset.disposal_expense),
        changes=[
            AssetChangeItem(
                id=ch.id,
                change_date=ch.change_date,
                period=ch.period,
                change_type=ch.change_type,
                before_data=ch.before_data,
                after_data=ch.after_data,
                reason=ch.reason,
                voucher_id=ch.voucher_id,
                voucher_no=voucher_map.get(ch.voucher_id) if ch.voucher_id else None,
                created_at=ch.created_at,
            )
            for ch in asset.changes
        ],
        depreciation_records=[
            DepreciationRecordItem(
                id=rec.id,
                asset_id=rec.asset_id,
                asset_code=asset.asset_code,
                asset_name=asset.name,
                period=rec.period,
                depreciation_method=rec.depreciation_method,
                opening_original_value=_fmt(rec.opening_original_value),
                opening_accumulated_depreciation=_fmt(rec.opening_accumulated_depreciation),
                depreciation_amount=_fmt(rec.depreciation_amount),
                ending_accumulated_depreciation=_fmt(rec.ending_accumulated_depreciation),
                ending_net_value=_fmt(rec.ending_net_value),
                expense_account_code=rec.expense_account_code,
                department_aux_id=rec.department_aux_id,
                department_name=(
                    dept_map.get(rec.department_aux_id) if rec.department_aux_id else None
                ),
                voucher_id=rec.voucher_id,
                voucher_no=voucher_map.get(rec.voucher_id) if rec.voucher_id else None,
                created_at=rec.created_at,
            )
            for rec in asset.depreciation_records
        ],
    )


async def record_asset_change(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    asset_id: uuid.UUID,
    payload: AssetChangeRequest,
    ip_address: str | None = None,
) -> FixedAssetDetailResponse:
    asset = (
        await db.execute(select(FixedAsset).where(FixedAsset.id == asset_id).with_for_update())
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundAppError("固定资产卡片不存在或无权访问", error_code="ASSET_NOT_FOUND")
    if asset.status in {FixedAssetStatus.DISPOSED.value, FixedAssetStatus.SCRAPPED.value}:
        raise ConflictAppError("已处置或报废的资产不允许再做变动", error_code="ASSET_CLOSED")

    period = payload.change_date.strftime("%Y-%m")
    await assert_not_locked(
        db, book_id=book.id, tx_date=payload.change_date, period=period, module="ASSET"
    )

    before_data: dict[str, object] = {}
    after_data: dict[str, object] = {}
    ct = payload.change_type

    if ct == AssetChangeType.ORIGINAL_VALUE.value:
        if payload.new_original_value is None:
            raise ValidationAppError("请填写调整后的原值")
        new_orig = to_money(payload.new_original_value)
        new_salvage = compute_salvage_value(new_orig, asset.salvage_rate)
        if asset.accumulated_depreciation + asset.impairment_reserve > new_orig:
            raise ValidationAppError("新原值不能低于已计提累计折旧与减值准备之和")
        before_data = {
            "original_value": _fmt(asset.original_value),
            "salvage_value": _fmt(asset.salvage_value),
        }
        asset.original_value = new_orig
        asset.salvage_value = new_salvage
        if (
            asset.status == FixedAssetStatus.FULLY_DEPRECIATED.value
            and asset.accumulated_depreciation + asset.impairment_reserve + new_salvage < new_orig
        ):
            asset.status = FixedAssetStatus.ACTIVE.value
        after_data = {
            "original_value": _fmt(asset.original_value),
            "salvage_value": _fmt(asset.salvage_value),
        }
    elif ct == AssetChangeType.USEFUL_LIFE.value:
        if payload.new_useful_life_months is None:
            raise ValidationAppError("请填写调整后的使用年限（月）")
        if payload.new_useful_life_months < asset.depreciated_months:
            raise ValidationAppError("新使用年限不能小于已计提月数")
        before_data = {"useful_life_months": asset.useful_life_months}
        asset.useful_life_months = payload.new_useful_life_months
        after_data = {"useful_life_months": asset.useful_life_months}
    elif ct == AssetChangeType.SALVAGE_RATE.value:
        if payload.new_salvage_rate is None:
            raise ValidationAppError("请填写调整后的残值率")
        before_data = {
            "salvage_rate": f"{asset.salvage_rate:.6f}",
            "salvage_value": _fmt(asset.salvage_value),
        }
        asset.salvage_rate = payload.new_salvage_rate
        asset.salvage_value = compute_salvage_value(asset.original_value, payload.new_salvage_rate)
        if asset.status in {
            FixedAssetStatus.ACTIVE.value,
            FixedAssetStatus.FULLY_DEPRECIATED.value,
        }:
            if (
                asset.accumulated_depreciation + asset.impairment_reserve + asset.salvage_value
                >= asset.original_value
            ):
                asset.status = FixedAssetStatus.FULLY_DEPRECIATED.value
            else:
                asset.status = FixedAssetStatus.ACTIVE.value
        after_data = {
            "salvage_rate": f"{asset.salvage_rate:.6f}",
            "salvage_value": _fmt(asset.salvage_value),
            "status": asset.status,
        }
    elif ct == AssetChangeType.DEPARTMENT.value:
        _, new_dept_id = await validate_aux_item_in_book(
            db,
            book_id=book.id,
            aux_item_id=payload.new_department_aux_id,
            aux_type=AuxType.DEPARTMENT.value if payload.new_department_aux_id else None,
        )
        before_data = {
            "department_aux_id": str(asset.department_aux_id) if asset.department_aux_id else None
        }
        asset.department_aux_id = new_dept_id
        after_data = {"department_aux_id": str(new_dept_id) if new_dept_id else None}
    elif ct == AssetChangeType.EXPENSE_ACCOUNT.value:
        if not payload.new_expense_account_code or not payload.new_expense_account_code.strip():
            raise ValidationAppError("请填写新的折旧费用科目编码")
        acct = await _find_leaf_account(
            db, book_id=book.id, code=payload.new_expense_account_code
        )
        before_data = {"expense_account_code": asset.expense_account_code}
        asset.expense_account_code = acct.code
        after_data = {"expense_account_code": acct.code}
    elif ct == AssetChangeType.METHOD.value:
        if not payload.new_method:
            raise ValidationAppError("请选择新的折旧方法")
        before_data = {"depreciation_method": asset.depreciation_method}
        asset.depreciation_method = payload.new_method
        after_data = {"depreciation_method": asset.depreciation_method}
    elif ct == AssetChangeType.STATUS_PAUSE.value:
        before_data = {"status": asset.status}
        asset.status = FixedAssetStatus.PAUSED.value
        after_data = {"status": asset.status}
    elif ct == AssetChangeType.STATUS_RESUME.value:
        before_data = {"status": asset.status}
        asset.status = FixedAssetStatus.ACTIVE.value
        after_data = {"status": asset.status}

    ch = FixedAssetChange(
        tenant_id=book.tenant_id,
        book_id=book.id,
        asset_id=asset.id,
        change_date=payload.change_date,
        period=period,
        change_type=ct,
        before_data=before_data,
        after_data=after_data,
        reason=payload.reason.strip(),
        created_by=actor_user_id,
    )
    db.add(ch)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="FIXED_ASSET_CHANGED",
        entity_type="FIXED_ASSET",
        entity_id=asset.id,
        before_data=before_data,
        after_data=after_data,
        ip_address=ip_address,
    )
    return await get_fixed_asset_detail(db, asset_id=asset.id)


async def dispose_fixed_asset(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    asset_id: uuid.UUID,
    payload: DisposeAssetRequest,
    ip_address: str | None = None,
) -> FixedAssetDetailResponse:
    asset = (
        await db.execute(select(FixedAsset).where(FixedAsset.id == asset_id).with_for_update())
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundAppError("固定资产卡片不存在或无权访问", error_code="ASSET_NOT_FOUND")
    if asset.status in {FixedAssetStatus.DISPOSED.value, FixedAssetStatus.SCRAPPED.value}:
        raise ConflictAppError("该资产已处置或报废", error_code="ASSET_ALREADY_DISPOSED")

    period = payload.disposal_date.strftime("%Y-%m")
    await assert_not_locked(
        db, book_id=book.id, tx_date=payload.disposal_date, period=period, module="ASSET"
    )

    prev_status = asset.status
    target_status = (
        FixedAssetStatus.DISPOSED.value
        if payload.disposal_type == "DISPOSAL"
        else FixedAssetStatus.SCRAPPED.value
    )
    income = to_money(payload.disposal_income)
    expense = to_money(payload.disposal_expense)
    orig = to_money(asset.original_value)
    accum = to_money(asset.accumulated_depreciation)
    impairment = to_money(asset.impairment_reserve)
    net_val = max(ZERO_MONEY, orig - accum - impairment)

    voucher_id: uuid.UUID | None = None
    if payload.generate_voucher:
        acct_asset = await _find_leaf_account(db, book_id=book.id, code=asset.asset_account_code)
        acct_accum = await _find_leaf_account(
            db, book_id=book.id, code=asset.accumulated_dep_account_code
        )
        acct_clear = await _find_leaf_account(db, book_id=book.id, code="1606")
        acct_bank = await _find_leaf_account(db, book_id=book.id, code=payload.bank_account_code)
        acct_impairment: Account | None = None
        if impairment > ZERO_MONEY:
            acct_impairment = (
                await db.execute(
                    select(Account).where(Account.book_id == book.id, Account.code == "1603")
                )
            ).scalar_one_or_none()
            if (
                acct_impairment is None
                or not acct_impairment.is_active
                or not acct_impairment.is_leaf
            ):
                raise ValidationAppError(
                    "该资产存在减值准备，请先在科目表中维护 1603 固定资产减值准备末级科目"
                    "后再生成清理凭证",
                    error_code="MISSING_IMPAIRMENT_ACCOUNT",
                )

        asset_aux = await resolve_aux_for_account(
            db,
            book=book,
            account=acct_asset,
            preferred_aux_type=AuxType.DEPARTMENT.value if asset.department_aux_id else None,
            preferred_aux_item_id=asset.department_aux_id,
            counterparty_name="",
            counterparty_tax_no="",
            party_hint=AuxType.DEPARTMENT.value,
            auto_create_aux=True,
        )
        accum_aux = await resolve_aux_for_account(
            db,
            book=book,
            account=acct_accum,
            preferred_aux_type=AuxType.DEPARTMENT.value if asset.department_aux_id else None,
            preferred_aux_item_id=asset.department_aux_id,
            counterparty_name="",
            counterparty_tax_no="",
            party_hint=AuxType.DEPARTMENT.value,
            auto_create_aux=True,
        )
        impairment_aux: dict[str, uuid.UUID] = {}
        if acct_impairment is not None:
            impairment_aux = await resolve_aux_for_account(
                db,
                book=book,
                account=acct_impairment,
                preferred_aux_type=AuxType.DEPARTMENT.value if asset.department_aux_id else None,
                preferred_aux_item_id=asset.department_aux_id,
                counterparty_name="",
                counterparty_tax_no="",
                party_hint=AuxType.DEPARTMENT.value,
                auto_create_aux=True,
            )

        label = "处置转让" if payload.disposal_type == "DISPOSAL" else "报废清理"
        summary = f"固定资产{label}：{asset.asset_code} {asset.name}"
        lines: list[VoucherLineInput] = []

        # Step 1: 结转固定资产原值、累计折旧及减值准备至 1606 固定资产清理
        if net_val > ZERO_MONEY:
            lines.append(
                VoucherLineInput(
                    account_id=acct_clear.id,
                    summary=summary,
                    debit_amount=net_val,
                    credit_amount=ZERO_MONEY,
                )
            )
        if accum > ZERO_MONEY:
            lines.append(
                VoucherLineInput(
                    account_id=acct_accum.id,
                    summary=summary,
                    debit_amount=accum,
                    credit_amount=ZERO_MONEY,
                    aux_items=accum_aux,
                )
            )
        if impairment > ZERO_MONEY and acct_impairment is not None:
            lines.append(
                VoucherLineInput(
                    account_id=acct_impairment.id,
                    summary=summary,
                    debit_amount=impairment,
                    credit_amount=ZERO_MONEY,
                    aux_items=impairment_aux,
                )
            )
        if orig > ZERO_MONEY:
            lines.append(
                VoucherLineInput(
                    account_id=acct_asset.id,
                    summary=summary,
                    debit_amount=ZERO_MONEY,
                    credit_amount=orig,
                    aux_items=asset_aux,
                )
            )

        # Step 2: 清理费用
        if expense > ZERO_MONEY:
            lines.append(
                VoucherLineInput(
                    account_id=acct_clear.id,
                    summary=f"{summary} 清理费用",
                    debit_amount=expense,
                    credit_amount=ZERO_MONEY,
                )
            )
            lines.append(
                VoucherLineInput(
                    account_id=acct_bank.id,
                    summary=f"{summary} 清理费用",
                    debit_amount=ZERO_MONEY,
                    credit_amount=expense,
                )
            )

        # Step 3: 处置/残值收入
        if income > ZERO_MONEY:
            lines.append(
                VoucherLineInput(
                    account_id=acct_bank.id,
                    summary=f"{summary} 残值/变价收入",
                    debit_amount=income,
                    credit_amount=ZERO_MONEY,
                )
            )
            lines.append(
                VoucherLineInput(
                    account_id=acct_clear.id,
                    summary=f"{summary} 残值/变价收入",
                    debit_amount=ZERO_MONEY,
                    credit_amount=income,
                )
            )

        # Step 4: 结转 1606 净损益（严格区分《小企业会计准则》与《企业会计准则》）
        net_gain = income - expense - net_val
        is_ent = book.accounting_standard == "ENTERPRISE"
        if net_gain > ZERO_MONEY:
            gain_code = (
                ("6115" if payload.disposal_type == "DISPOSAL" else "6301")
                if is_ent
                else "5301"
            )
            gain_acct = await _find_leaf_account(db, book_id=book.id, code=gain_code)
            lines.append(
                VoucherLineInput(
                    account_id=acct_clear.id,
                    summary=f"{summary} 结转净收益",
                    debit_amount=net_gain,
                    credit_amount=ZERO_MONEY,
                )
            )
            lines.append(
                VoucherLineInput(
                    account_id=gain_acct.id,
                    summary=f"{summary} 结转净收益",
                    debit_amount=ZERO_MONEY,
                    credit_amount=net_gain,
                )
            )
        elif net_gain < ZERO_MONEY:
            loss = to_money(abs(net_gain))
            loss_code = (
                ("6115" if payload.disposal_type == "DISPOSAL" else "6711")
                if is_ent
                else "5711"
            )
            loss_acct = await _find_leaf_account(db, book_id=book.id, code=loss_code)
            lines.append(
                VoucherLineInput(
                    account_id=loss_acct.id,
                    summary=f"{summary} 结转净损失",
                    debit_amount=loss,
                    credit_amount=ZERO_MONEY,
                )
            )
            lines.append(
                VoucherLineInput(
                    account_id=acct_clear.id,
                    summary=f"{summary} 结转净损失",
                    debit_amount=ZERO_MONEY,
                    credit_amount=loss,
                )
            )

        v_detail = await create_voucher_draft(
            db,
            book=book,
            actor_user_id=actor_user_id,
            payload=CreateVoucherRequest(
                voucher_date=payload.disposal_date,
                summary=summary,
                lines=lines,
            ),
            source_type=VoucherSourceType.ASSET.value,
            source_id=asset.id,
            ip_address=ip_address,
        )
        voucher_id = v_detail.id
        if payload.auto_post:
            await approve_voucher(
                db,
                book=book,
                actor_user_id=actor_user_id,
                voucher_id=voucher_id,
                ip_address=ip_address,
            )
            await post_voucher(
                db,
                book=book,
                actor_user_id=actor_user_id,
                voucher_id=voucher_id,
                ip_address=ip_address,
            )

    asset.status = target_status
    asset.disposal_date = payload.disposal_date
    asset.disposal_period = period
    asset.disposal_income = income
    asset.disposal_expense = expense
    asset.disposal_voucher_id = voucher_id

    ch = FixedAssetChange(
        tenant_id=book.tenant_id,
        book_id=book.id,
        asset_id=asset.id,
        change_date=payload.disposal_date,
        period=period,
        change_type=payload.disposal_type,
        before_data={"status": prev_status, "net_value": _fmt(net_val)},
        after_data={
            "status": target_status,
            "disposal_income": _fmt(income),
            "disposal_expense": _fmt(expense),
            "net_gain": _fmt(income - expense - net_val),
        },
        reason=payload.reason.strip(),
        voucher_id=voucher_id,
        created_by=actor_user_id,
    )
    db.add(ch)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="FIXED_ASSET_DISPOSED",
        entity_type="FIXED_ASSET",
        entity_id=asset.id,
        after_data={"status": target_status, "voucher_id": str(voucher_id) if voucher_id else None},
        ip_address=ip_address,
    )
    return await get_fixed_asset_detail(db, asset_id=asset.id)


async def preview_depreciation(
    db: AsyncSession, *, book: Book, period: str
) -> DepreciationPreviewResponse:
    assets = (
        await db.execute(
            select(FixedAsset)
            .where(FixedAsset.book_id == book.id)
            .order_by(FixedAsset.asset_code.asc())
        )
    ).scalars().all()
    existing_recs = (
        await db.execute(
            select(DepreciationRecord).where(
                DepreciationRecord.book_id == book.id,
                DepreciationRecord.period == period,
            )
        )
    ).scalars().all()
    rec_by_asset = {r.asset_id: r for r in existing_recs}

    dept_ids = {a.department_aux_id for a in assets if a.department_aux_id is not None}
    voucher_ids = {r.voucher_id for r in existing_recs if r.voucher_id is not None}
    dept_map = await _load_dept_names(db, dept_ids)
    voucher_map = await _load_voucher_nos(db, voucher_ids)

    items: list[DepreciationPreviewItem] = []
    planned_total = ZERO_MONEY
    posted_total = ZERO_MONEY
    eligible_cnt = 0
    already_cnt = 0

    for a in assets:
        existing = rec_by_asset.get(a.id)
        if existing is not None:
            already_cnt += 1
            posted_total += to_money(existing.depreciation_amount)
            items.append(
                DepreciationPreviewItem(
                    asset_id=a.id,
                    asset_code=a.asset_code,
                    name=a.name,
                    category=a.category,
                    department_name=(
                        dept_map.get(a.department_aux_id) if a.department_aux_id else None
                    ),
                    depreciation_method=existing.depreciation_method,
                    original_value=_fmt(existing.opening_original_value),
                    opening_accumulated_depreciation=_fmt(
                        existing.opening_accumulated_depreciation
                    ),
                    planned_depreciation=_fmt(existing.depreciation_amount),
                    ending_net_value=_fmt(existing.ending_net_value),
                    expense_account_code=existing.expense_account_code,
                    already_depreciated=True,
                    voucher_id=existing.voucher_id,
                    voucher_no=(
                        voucher_map.get(existing.voucher_id) if existing.voucher_id else None
                    ),
                )
            )
            continue

        if not is_asset_eligible_for_period(
            status=a.status,
            depreciation_method=a.depreciation_method,
            start_depreciation_period=a.start_depreciation_period,
            disposal_period=a.disposal_period,
            original_value=a.original_value,
            salvage_value=a.salvage_value,
            accumulated_depreciation=a.accumulated_depreciation,
            impairment_reserve=a.impairment_reserve,
            period=period,
        ):
            continue

        dep = compute_monthly_depreciation(
            method=a.depreciation_method,
            original_value=a.original_value,
            salvage_value=a.salvage_value,
            accumulated_depreciation=a.accumulated_depreciation,
            impairment_reserve=a.impairment_reserve,
            useful_life_months=a.useful_life_months,
            depreciated_months=a.depreciated_months,
        )
        if dep <= ZERO_MONEY:
            continue
        eligible_cnt += 1
        planned_total += dep
        ending_net = max(
            ZERO_MONEY,
            to_money(a.original_value)
            - to_money(a.accumulated_depreciation)
            - dep
            - to_money(a.impairment_reserve),
        )
        items.append(
            DepreciationPreviewItem(
                asset_id=a.id,
                asset_code=a.asset_code,
                name=a.name,
                category=a.category,
                department_name=(
                    dept_map.get(a.department_aux_id) if a.department_aux_id else None
                ),
                depreciation_method=a.depreciation_method,
                original_value=_fmt(a.original_value),
                opening_accumulated_depreciation=_fmt(a.accumulated_depreciation),
                planned_depreciation=_fmt(dep),
                ending_net_value=_fmt(ending_net),
                expense_account_code=a.expense_account_code,
                already_depreciated=False,
            )
        )

    return DepreciationPreviewResponse(
        period=period,
        eligible_count=eligible_cnt,
        already_depreciated_count=already_cnt,
        planned_total=_fmt(planned_total),
        posted_total=_fmt(posted_total),
        items=items,
    )


async def run_depreciation(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: RunDepreciationRequest,
    ip_address: str | None = None,
) -> DepreciationRunResponse:
    period = payload.period
    _, last_day = period_date_bounds(period)
    voucher_date = payload.voucher_date or date(last_day.year, last_day.month, last_day.day)
    await assert_not_locked(
        db, book_id=book.id, tx_date=voucher_date, period=period, module="ASSET"
    )

    assets = (
        await db.execute(
            select(FixedAsset)
            .where(FixedAsset.book_id == book.id)
            .order_by(FixedAsset.asset_code.asc())
            .with_for_update()
        )
    ).scalars().all()

    already_ids = set(
        (
            await db.execute(
                select(DepreciationRecord.asset_id).where(
                    DepreciationRecord.book_id == book.id,
                    DepreciationRecord.period == period,
                )
            )
        ).scalars().all()
    )

    created_records: list[tuple[FixedAsset, DepreciationRecord]] = []
    skipped = 0
    total_dep = ZERO_MONEY

    for a in assets:
        if a.id in already_ids:
            skipped += 1
            continue
        if not is_asset_eligible_for_period(
            status=a.status,
            depreciation_method=a.depreciation_method,
            start_depreciation_period=a.start_depreciation_period,
            disposal_period=a.disposal_period,
            original_value=a.original_value,
            salvage_value=a.salvage_value,
            accumulated_depreciation=a.accumulated_depreciation,
            impairment_reserve=a.impairment_reserve,
            period=period,
        ):
            continue

        dep = compute_monthly_depreciation(
            method=a.depreciation_method,
            original_value=a.original_value,
            salvage_value=a.salvage_value,
            accumulated_depreciation=a.accumulated_depreciation,
            impairment_reserve=a.impairment_reserve,
            useful_life_months=a.useful_life_months,
            depreciated_months=a.depreciated_months,
        )
        if dep <= ZERO_MONEY:
            continue

        opening_accum = to_money(a.accumulated_depreciation)
        ending_accum = opening_accum + dep
        ending_net = max(
            ZERO_MONEY,
            to_money(a.original_value) - ending_accum - to_money(a.impairment_reserve),
        )
        rec = DepreciationRecord(
            tenant_id=book.tenant_id,
            book_id=book.id,
            asset_id=a.id,
            period=period,
            depreciation_method=a.depreciation_method,
            opening_original_value=to_money(a.original_value),
            opening_accumulated_depreciation=opening_accum,
            depreciation_amount=dep,
            ending_accumulated_depreciation=ending_accum,
            ending_net_value=ending_net,
            expense_account_code=a.expense_account_code,
            department_aux_id=a.department_aux_id,
            created_by=actor_user_id,
        )
        db.add(rec)
        a.accumulated_depreciation = ending_accum
        a.depreciated_months += 1
        if (
            a.status == FixedAssetStatus.ACTIVE.value
            and ending_accum + to_money(a.impairment_reserve) + to_money(a.salvage_value)
            >= to_money(a.original_value)
        ):
            a.status = FixedAssetStatus.FULLY_DEPRECIATED.value
        created_records.append((a, rec))
        total_dep += dep

    if created_records:
        await db.flush()

    voucher_id: uuid.UUID | None = None
    voucher_no: str | None = None
    if payload.generate_voucher and created_records and total_dep > ZERO_MONEY:
        debit_buckets: dict[tuple[str, uuid.UUID | None], Decimal] = {}
        credit_buckets: dict[tuple[str, uuid.UUID | None], Decimal] = {}
        for a, rec in created_records:
            dk = (rec.expense_account_code, rec.department_aux_id)
            debit_buckets[dk] = debit_buckets.get(dk, ZERO_MONEY) + rec.depreciation_amount
            ck = (a.accumulated_dep_account_code, rec.department_aux_id)
            credit_buckets[ck] = credit_buckets.get(ck, ZERO_MONEY) + rec.depreciation_amount

        lines: list[VoucherLineInput] = []
        summary = f"计提 {period} 固定资产折旧（共 {len(created_records)} 项）"
        for (code, dept_id), amt in sorted(debit_buckets.items(), key=lambda x: x[0][0]):
            if amt <= ZERO_MONEY:
                continue
            acct = await _find_leaf_account(db, book_id=book.id, code=code)
            aux = await resolve_aux_for_account(
                db,
                book=book,
                account=acct,
                preferred_aux_type=AuxType.DEPARTMENT.value if dept_id else None,
                preferred_aux_item_id=dept_id,
                counterparty_name="",
                counterparty_tax_no="",
                party_hint=AuxType.DEPARTMENT.value,
                auto_create_aux=True,
            )
            lines.append(
                VoucherLineInput(
                    account_id=acct.id,
                    summary=summary,
                    debit_amount=to_money(amt),
                    credit_amount=ZERO_MONEY,
                    aux_items=aux,
                )
            )
        for (code, dept_id), amt in sorted(credit_buckets.items(), key=lambda x: x[0][0]):
            if amt <= ZERO_MONEY:
                continue
            acct = await _find_leaf_account(db, book_id=book.id, code=code)
            aux = await resolve_aux_for_account(
                db,
                book=book,
                account=acct,
                preferred_aux_type=AuxType.DEPARTMENT.value if dept_id else None,
                preferred_aux_item_id=dept_id,
                counterparty_name="",
                counterparty_tax_no="",
                party_hint=AuxType.DEPARTMENT.value,
                auto_create_aux=True,
            )
            lines.append(
                VoucherLineInput(
                    account_id=acct.id,
                    summary=summary,
                    debit_amount=ZERO_MONEY,
                    credit_amount=to_money(amt),
                    aux_items=aux,
                )
            )

        v_detail = await create_voucher_draft(
            db,
            book=book,
            actor_user_id=actor_user_id,
            payload=CreateVoucherRequest(
                voucher_date=voucher_date,
                summary=summary,
                lines=lines,
            ),
            source_type=VoucherSourceType.ASSET.value,
            source_id=created_records[0][1].id,
            ip_address=ip_address,
        )
        voucher_id = v_detail.id
        voucher_no = v_detail.voucher_no_display
        for _, rec in created_records:
            rec.voucher_id = voucher_id
        await db.flush()

        if payload.auto_post:
            await approve_voucher(
                db,
                book=book,
                actor_user_id=actor_user_id,
                voucher_id=voucher_id,
                ip_address=ip_address,
            )
            await post_voucher(
                db,
                book=book,
                actor_user_id=actor_user_id,
                voucher_id=voucher_id,
                ip_address=ip_address,
            )

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="DEPRECIATION_RUN",
        entity_type="FIXED_ASSET",
        entity_id=created_records[0][1].id if created_records else None,
        after_data={
            "period": period,
            "processed_count": len(created_records),
            "total_depreciation": _fmt(total_dep),
            "voucher_no": voucher_no,
        },
        ip_address=ip_address,
    )

    dept_ids = {r.department_aux_id for _, r in created_records if r.department_aux_id}
    dept_map = await _load_dept_names(db, dept_ids)
    return DepreciationRunResponse(
        period=period,
        processed_count=len(created_records),
        skipped_count=skipped,
        total_depreciation=_fmt(total_dep),
        voucher_id=voucher_id,
        voucher_no=voucher_no,
        records=[
            DepreciationRecordItem(
                id=rec.id,
                asset_id=a.id,
                asset_code=a.asset_code,
                asset_name=a.name,
                period=rec.period,
                depreciation_method=rec.depreciation_method,
                opening_original_value=_fmt(rec.opening_original_value),
                opening_accumulated_depreciation=_fmt(rec.opening_accumulated_depreciation),
                depreciation_amount=_fmt(rec.depreciation_amount),
                ending_accumulated_depreciation=_fmt(rec.ending_accumulated_depreciation),
                ending_net_value=_fmt(rec.ending_net_value),
                expense_account_code=rec.expense_account_code,
                department_aux_id=rec.department_aux_id,
                department_name=(
                    dept_map.get(rec.department_aux_id) if rec.department_aux_id else None
                ),
                voucher_id=voucher_id,
                voucher_no=voucher_no,
                created_at=rec.created_at,
            )
            for a, rec in created_records
        ],
    )


async def get_asset_voucher_source_summary(
    db: AsyncSession, *, source_id: uuid.UUID
) -> AssetVoucherSourceSummary:
    """供凭证详情抽屉穿透展示 ASSET 来源凭证对应的折旧批次或处置卡片。"""
    asset = (
        await db.execute(select(FixedAsset).where(FixedAsset.id == source_id))
    ).scalar_one_or_none()
    if asset is not None:
        label = "处置转让" if asset.status == FixedAssetStatus.DISPOSED.value else "报废清理"
        return AssetVoucherSourceSummary(
            source_kind="DISPOSAL",
            title=f"固定资产{label}：{asset.asset_code} {asset.name}",
            period=asset.disposal_period or asset.start_depreciation_period,
            subtitle=(
                f"原值 ¥{_fmt(asset.original_value)} · "
                f"累计折旧 ¥{_fmt(asset.accumulated_depreciation)} · "
                f"处置收入 ¥{_fmt(asset.disposal_income)}"
            ),
            amount=_fmt(asset.original_value),
            asset_id=asset.id,
        )

    rec = (
        await db.execute(select(DepreciationRecord).where(DepreciationRecord.id == source_id))
    ).scalar_one_or_none()
    if rec is None:
        raise NotFoundAppError("未找到对应的固定资产源单记录", error_code="ASSET_SOURCE_NOT_FOUND")

    if rec.voucher_id is not None:
        agg = (
            await db.execute(
                select(
                    func.count(DepreciationRecord.id),
                    func.coalesce(func.sum(DepreciationRecord.depreciation_amount), ZERO_MONEY),
                ).where(DepreciationRecord.voucher_id == rec.voucher_id)
            )
        ).one()
        cnt = int(agg[0])
        total = to_money(agg[1])
    else:
        cnt = 1
        total = to_money(rec.depreciation_amount)

    return AssetVoucherSourceSummary(
        source_kind="DEPRECIATION",
        title=f"{rec.period} 固定资产月度折旧计提",
        period=rec.period,
        subtitle=f"计提卡片 {cnt} 项 · 折旧合计 ¥{_fmt(total)}",
        amount=_fmt(total),
        asset_id=rec.asset_id,
    )
