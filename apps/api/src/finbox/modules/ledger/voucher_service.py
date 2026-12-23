"""不可变记账凭证领域服务（CRUD、审核、过账、红字冲销、断号整理、附件、摘要记忆）。"""

import hashlib
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from finbox.core.audit import record_audit
from finbox.core.config import get_settings
from finbox.core.features import enforce_storage_quota
from finbox.core.money import ZERO_MONEY, money_to_chinese_upper, sum_money, to_money
from finbox.core.responses import (
    AccountingInvariantError,
    ConflictAppError,
    NotFoundAppError,
    ValidationAppError,
)
from finbox.core.scope import bypass_scope
from finbox.core.storage import (
    build_voucher_attachment_key,
    delete_object,
    get_object,
    put_object,
    sanitize_filename,
)
from finbox.models.asset import (
    DepreciationRecord,
    FixedAsset,
    FixedAssetChange,
    FixedAssetStatus,
)
from finbox.models.banking import BankTransaction, BankTxnStatus
from finbox.models.book import AuxiliaryItem, Book, FiscalPeriod
from finbox.models.invoice import Invoice, InvoiceStatus
from finbox.models.ledger import (
    Account,
    Voucher,
    VoucherAttachment,
    VoucherLine,
    VoucherSourceType,
    VoucherStatus,
)
from finbox.models.owner import OwnerCapitalContribution, OwnerTransaction, OwnerTxStatus
from finbox.models.payroll import PayrollRun, PayrollRunStatus
from finbox.models.tax import StampDutyEntry, TaxFiling
from finbox.models.tenant import Tenant, User
from finbox.modules.ledger.balance_service import apply_voucher_to_balances, compute_aux_hash
from finbox.modules.ledger.locks_service import assert_not_locked, period_date_bounds
from finbox.modules.ledger.schemas import (
    CreateVoucherRequest,
    RenumberResponse,
    RenumberVouchersRequest,
    ReverseVoucherRequest,
    SummarySuggestionItem,
    UpdateVoucherRequest,
    VoucherAttachmentResponse,
    VoucherAuxDisplay,
    VoucherDetailResponse,
    VoucherLineInput,
    VoucherLineResponse,
    VoucherListPageResponse,
    VoucherSummaryItem,
)

ALLOWED_ATTACHMENT_EXTENSIONS = frozenset(
    {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".xml", ".ofd", ".xlsx", ".xls", ".csv", ".txt"}
)

PRESET_SUMMARIES: tuple[str, ...] = (
    "收到客户货款",
    "确认销售收入",
    "支付供应商货款",
    "采购原材料/商品",
    "支付办公费用",
    "支付房屋租金及物业费",
    "支付差旅费报销",
    "支付银行手续费",
    "收到银行存款利息",
    "计提本月员工工资",
    "发放本月员工工资",
    "计提本月固定资产折旧",
    "缴纳增值税及附加税",
    "计提企业所得税",
    "股东实缴出资款",
)


def _fmt(amount: Decimal) -> str:
    return f"{to_money(amount):.2f}"


def format_voucher_no(voucher_word: str, voucher_no: int) -> str:
    return f"{voucher_word}-{voucher_no:04d}"


def period_lock_key(book_id: uuid.UUID, period: str) -> str:
    return f"finbox:period:{book_id}:{period}"


def voucher_no_lock_key(book_id: uuid.UUID, period: str, voucher_word: str) -> str:
    return f"finbox:vno:{book_id}:{period}:{voucher_word}"


async def ensure_open_period(db: AsyncSession, *, book: Book, period: str) -> FiscalPeriod:
    fp = (
        await db.execute(
            select(FiscalPeriod).where(
                FiscalPeriod.book_id == book.id,
                FiscalPeriod.period == period,
            )
        )
    ).scalar_one_or_none()
    if fp is None:
        raise ValidationAppError(
            f"会计期间 {period} 尚未启用，请先完成前期结账或调整凭证日期",
            error_code="PERIOD_NOT_OPEN",
        )
    if fp.status != "OPEN":
        raise ConflictAppError(
            f"会计期间 {period} 当前状态为 {fp.status}，禁止操作凭证",
            error_code="PERIOD_CLOSED",
        )
    return fp


async def allocate_voucher_no(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    period: str,
    voucher_word: str,
    requested_no: int | None = None,
) -> int:
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": voucher_no_lock_key(book_id, period, voucher_word)},
    )
    if requested_no is not None:
        exists = (
            await db.execute(
                select(Voucher.id).where(
                    Voucher.book_id == book_id,
                    Voucher.period == period,
                    Voucher.voucher_word == voucher_word,
                    Voucher.voucher_no == requested_no,
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            raise ConflictAppError(
                f"期间 {period} 凭证号 {format_voucher_no(voucher_word, requested_no)} 已存在",
                error_code="VOUCHER_NO_EXISTS",
            )
        return requested_no

    max_no = (
        await db.execute(
            select(func.coalesce(func.max(Voucher.voucher_no), 0)).where(
                Voucher.book_id == book_id,
                Voucher.period == period,
                Voucher.voucher_word == voucher_word,
            )
        )
    ).scalar_one()
    return int(max_no) + 1


async def load_aux_snapshots_for_lines(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    lines: list[VoucherLine],
) -> dict[str, dict[str, Any]]:
    aux_ids: set[uuid.UUID] = set()
    for line in lines:
        for raw_id in (line.aux_items or {}).values():
            try:
                aux_ids.add(uuid.UUID(str(raw_id)))
            except ValueError:
                continue
    if not aux_ids:
        return {}

    aux_rows = (
        await db.execute(
            select(AuxiliaryItem).where(
                AuxiliaryItem.book_id == book_id,
                AuxiliaryItem.id.in_(aux_ids),
            )
        )
    ).scalars().all()
    aux_by_id = {str(item.id): item for item in aux_rows}

    snapshots: dict[str, dict[str, Any]] = {}
    for line in lines:
        if not line.aux_items:
            continue
        normalized = {str(k): str(v) for k, v in line.aux_items.items()}
        aux_hash = compute_aux_hash(normalized)
        snap: dict[str, Any] = {}
        for aux_type, id_str in sorted(normalized.items()):
            item = aux_by_id.get(id_str)
            if item is not None:
                snap[aux_type] = {"id": id_str, "code": item.code, "name": item.name}
            else:
                snap[aux_type] = {"id": id_str, "code": "", "name": id_str}
        snapshots[aux_hash] = snap
    return snapshots


async def _validate_voucher_lines(
    db: AsyncSession,
    *,
    book: Book,
    lines_input: list[VoucherLineInput],
) -> tuple[Decimal, Decimal, list[dict[str, Any]], dict[str, dict[str, Any]]]:
    if len(lines_input) < 2:
        raise ValidationAppError("凭证至少需要两条分录", error_code="INSUFFICIENT_LINES")

    for idx, line in enumerate(lines_input, start=1):
        has_dr = line.debit_amount > ZERO_MONEY
        has_cr = line.credit_amount > ZERO_MONEY
        if has_dr and has_cr:
            raise ValidationAppError(
                f"第 {idx} 行借方与贷方不能同时大于 0",
                error_code="BOTH_SIDES_NON_ZERO",
            )
        if not has_dr and not has_cr:
            raise ValidationAppError(
                f"第 {idx} 行借方与贷方不能同时为 0",
                error_code="ZERO_AMOUNT_LINE",
            )

    total_debit = sum_money(line.debit_amount for line in lines_input)
    total_credit = sum_money(line.credit_amount for line in lines_input)
    if total_debit <= ZERO_MONEY or total_debit != total_credit:
        raise ValidationAppError(
            f"借贷合计不平衡（借方 {_fmt(total_debit)} ≠ 贷方 {_fmt(total_credit)}）",
            error_code="VOUCHER_UNBALANCED",
            details={
                "total_debit": _fmt(total_debit),
                "total_credit": _fmt(total_credit),
                "diff": _fmt(total_debit - total_credit),
            },
        )

    account_ids = {line.account_id for line in lines_input}
    accounts = (
        await db.execute(
            select(Account).where(Account.book_id == book.id, Account.id.in_(account_ids))
        )
    ).scalars().all()
    acct_map = {a.id: a for a in accounts}

    aux_ids: set[uuid.UUID] = set()
    for line in lines_input:
        aux_ids.update(line.aux_items.values())

    aux_map: dict[uuid.UUID, AuxiliaryItem] = {}
    if aux_ids:
        aux_rows = (
            await db.execute(
                select(AuxiliaryItem).where(
                    AuxiliaryItem.book_id == book.id,
                    AuxiliaryItem.id.in_(aux_ids),
                )
            )
        ).scalars().all()
        aux_map = {item.id: item for item in aux_rows}

    prepared_lines: list[dict[str, Any]] = []
    snapshots_by_hash: dict[str, dict[str, Any]] = {}

    for idx, line in enumerate(lines_input, start=1):
        acct = acct_map.get(line.account_id)
        if acct is None:
            raise ValidationAppError(
                f"第 {idx} 行会计科目不存在或不属于当前账套",
                error_code="INVALID_ACCOUNT",
            )
        if not acct.is_active:
            raise ValidationAppError(
                f"第 {idx} 行科目 {acct.code} {acct.name} 已停用",
                error_code="INACTIVE_ACCOUNT",
            )
        if not acct.is_leaf:
            raise ValidationAppError(
                f"第 {idx} 行科目 {acct.code} {acct.name} 非末级科目，禁止直接入账",
                error_code="NON_LEAF_ACCOUNT",
            )

        allowed_aux = set(acct.aux_types or [])
        normalized_aux: dict[str, str] = {}
        snap: dict[str, Any] = {}
        for aux_type, item_id in sorted(line.aux_items.items()):
            if aux_type not in allowed_aux:
                raise ValidationAppError(
                    f"第 {idx} 行科目 {acct.code} 未启用 [{aux_type}] 辅助核算",
                    error_code="UNSUPPORTED_AUX_TYPE",
                )
            aux_item = aux_map.get(item_id)
            if aux_item is None or aux_item.aux_type != aux_type:
                raise ValidationAppError(
                    f"第 {idx} 行辅助核算档案 [{aux_type}] 不存在或维度不匹配",
                    error_code="INVALID_AUX_ITEM",
                )
            if not aux_item.is_active:
                raise ValidationAppError(
                    f"第 {idx} 行辅助核算档案 {aux_item.code} {aux_item.name} 已停用",
                    error_code="INACTIVE_AUX_ITEM",
                )
            normalized_aux[aux_type] = str(aux_item.id)
            snap[aux_type] = {
                "id": str(aux_item.id),
                "code": aux_item.code,
                "name": aux_item.name,
            }

        if allowed_aux and not normalized_aux:
            raise ValidationAppError(
                f"第 {idx} 行科目 {acct.code} {acct.name} 需选择辅助核算"
                f"（可选：{' / '.join(sorted(allowed_aux))}）",
                error_code="MISSING_REQUIRED_AUX",
            )

        if normalized_aux:
            snapshots_by_hash[compute_aux_hash(normalized_aux)] = snap

        prepared_lines.append(
            {
                "line_no": idx,
                "account_id": acct.id,
                "summary": line.summary.strip(),
                "debit_amount": line.debit_amount,
                "credit_amount": line.credit_amount,
                "quantity": line.quantity,
                "unit_price": line.unit_price,
                "aux_items": normalized_aux,
            }
        )

    return total_debit, total_credit, prepared_lines, snapshots_by_hash


async def load_user_names(db: AsyncSession, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not user_ids:
        return {}
    with bypass_scope():
        rows = (
            await db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids)))
        ).all()
    return {uid: name for uid, name in rows}


async def build_voucher_detail(db: AsyncSession, voucher: Voucher) -> VoucherDetailResponse:
    loaded = (
        await db.execute(
            select(Voucher)
            .options(selectinload(Voucher.lines), selectinload(Voucher.attachments))
            .where(Voucher.id == voucher.id)
        )
    ).scalar_one()

    account_ids = {line.account_id for line in loaded.lines}
    acct_map: dict[uuid.UUID, Account] = {}
    if account_ids:
        accts = (
            await db.execute(select(Account).where(Account.id.in_(account_ids)))
        ).scalars().all()
        acct_map = {a.id: a for a in accts}

    aux_ids: set[uuid.UUID] = set()
    for line in loaded.lines:
        for raw_id in (line.aux_items or {}).values():
            try:
                aux_ids.add(uuid.UUID(str(raw_id)))
            except ValueError:
                continue
    aux_map: dict[str, AuxiliaryItem] = {}
    if aux_ids:
        aux_rows = (
            await db.execute(select(AuxiliaryItem).where(AuxiliaryItem.id.in_(aux_ids)))
        ).scalars().all()
        aux_map = {str(item.id): item for item in aux_rows}

    user_ids = {
        uid for uid in (loaded.created_by, loaded.approved_by, loaded.posted_by) if uid is not None
    }
    user_names = await load_user_names(db, user_ids)

    line_responses: list[VoucherLineResponse] = []
    for line in loaded.lines:
        acct = acct_map.get(line.account_id)
        aux_dict = {str(k): str(v) for k, v in (line.aux_items or {}).items()}
        aux_display: list[VoucherAuxDisplay] = []
        for aux_type, id_str in sorted(aux_dict.items()):
            item = aux_map.get(id_str)
            aux_display.append(
                VoucherAuxDisplay(
                    aux_type=aux_type,
                    id=id_str,
                    code=item.code if item else "",
                    name=item.name if item else id_str,
                )
            )
        line_responses.append(
            VoucherLineResponse(
                id=line.id,
                line_no=line.line_no,
                account_id=line.account_id,
                account_code=acct.code if acct else "",
                account_name=acct.name if acct else "",
                summary=line.summary,
                debit_amount=_fmt(line.debit_amount),
                credit_amount=_fmt(line.credit_amount),
                quantity=f"{line.quantity:.4f}" if line.quantity is not None else None,
                unit_price=f"{line.unit_price:.6f}" if line.unit_price is not None else None,
                aux_items=aux_dict,
                aux_display=aux_display,
            )
        )

    att_responses = [
        VoucherAttachmentResponse(
            id=att.id,
            voucher_id=att.voucher_id,
            file_name=att.file_name,
            content_type=att.content_type,
            file_size=att.file_size,
            sha256=att.sha256,
            uploaded_by=att.uploaded_by,
            created_at=att.created_at,
        )
        for att in loaded.attachments
    ]

    return VoucherDetailResponse(
        id=loaded.id,
        period=loaded.period,
        voucher_word=loaded.voucher_word,
        voucher_no=loaded.voucher_no,
        voucher_no_display=format_voucher_no(loaded.voucher_word, loaded.voucher_no),
        voucher_date=loaded.voucher_date,
        summary=loaded.summary,
        attachment_count=loaded.attachment_count,
        status=loaded.status,
        is_reversed=loaded.is_reversed,
        reversal_of_id=loaded.reversal_of_id,
        source_type=loaded.source_type,
        source_id=loaded.source_id,
        total_debit=_fmt(loaded.total_debit),
        total_credit=_fmt(loaded.total_credit),
        total_debit_upper=money_to_chinese_upper(loaded.total_debit),
        line_count=len(loaded.lines),
        created_by=loaded.created_by,
        created_by_name=user_names.get(loaded.created_by) if loaded.created_by else None,
        approved_by=loaded.approved_by,
        approved_by_name=user_names.get(loaded.approved_by) if loaded.approved_by else None,
        approved_at=loaded.approved_at,
        posted_by=loaded.posted_by,
        posted_by_name=user_names.get(loaded.posted_by) if loaded.posted_by else None,
        posted_at=loaded.posted_at,
        created_at=loaded.created_at,
        updated_at=loaded.updated_at,
        lines=line_responses,
        attachments=att_responses,
    )


async def list_vouchers(
    db: AsyncSession,
    *,
    book: Book,
    period: str | None = None,
    status: str | None = None,
    voucher_word: str | None = None,
    source_type: str | None = None,
    is_reversed: bool | None = None,
    keyword: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> VoucherListPageResponse:
    filters = [Voucher.book_id == book.id]
    if period:
        filters.append(Voucher.period == period)
    if status:
        filters.append(Voucher.status == status)
    if voucher_word:
        filters.append(Voucher.voucher_word == voucher_word)
    if source_type:
        filters.append(Voucher.source_type == source_type)
    if is_reversed is not None:
        filters.append(Voucher.is_reversed.is_(is_reversed))
    if date_from is not None:
        filters.append(Voucher.voucher_date >= date_from)
    if date_to is not None:
        filters.append(Voucher.voucher_date <= date_to)
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        subq = (
            select(VoucherLine.voucher_id)
            .join(Account, VoucherLine.account_id == Account.id)
            .where(
                VoucherLine.book_id == book.id,
                or_(
                    VoucherLine.summary.ilike(kw),
                    Account.code.ilike(kw),
                    Account.name.ilike(kw),
                ),
            )
        )
        filters.append(or_(Voucher.summary.ilike(kw), Voucher.id.in_(subq)))

    agg = (
        await db.execute(
            select(
                func.count(Voucher.id),
                func.coalesce(func.sum(Voucher.total_debit), ZERO_MONEY),
                func.coalesce(func.sum(Voucher.total_credit), ZERO_MONEY),
            ).where(*filters)
        )
    ).one()
    total = int(agg[0])
    sum_debit = to_money(agg[1])
    sum_credit = to_money(agg[2])

    rows = (
        await db.execute(
            select(Voucher)
            .where(*filters)
            .order_by(
                Voucher.period.desc(),
                Voucher.voucher_word.asc(),
                Voucher.voucher_no.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()

    voucher_ids = [v.id for v in rows]
    line_counts: dict[uuid.UUID, int] = {}
    if voucher_ids:
        cnt_rows = (
            await db.execute(
                select(VoucherLine.voucher_id, func.count(VoucherLine.id))
                .where(VoucherLine.voucher_id.in_(voucher_ids))
                .group_by(VoucherLine.voucher_id)
            )
        ).all()
        line_counts = {vid: int(cnt) for vid, cnt in cnt_rows}

    user_ids = {
        uid for v in rows for uid in (v.created_by, v.approved_by, v.posted_by) if uid is not None
    }
    user_names = await load_user_names(db, user_ids)

    items = [
        VoucherSummaryItem(
            id=v.id,
            period=v.period,
            voucher_word=v.voucher_word,
            voucher_no=v.voucher_no,
            voucher_no_display=format_voucher_no(v.voucher_word, v.voucher_no),
            voucher_date=v.voucher_date,
            summary=v.summary,
            attachment_count=v.attachment_count,
            status=v.status,
            is_reversed=v.is_reversed,
            reversal_of_id=v.reversal_of_id,
            source_type=v.source_type,
            total_debit=_fmt(v.total_debit),
            total_credit=_fmt(v.total_credit),
            line_count=line_counts.get(v.id, 0),
            created_by_name=user_names.get(v.created_by) if v.created_by else None,
            approved_by_name=user_names.get(v.approved_by) if v.approved_by else None,
            posted_by_name=user_names.get(v.posted_by) if v.posted_by else None,
            created_at=v.created_at,
            posted_at=v.posted_at,
        )
        for v in rows
    ]

    return VoucherListPageResponse(
        total=total,
        limit=limit,
        offset=offset,
        sum_debit=_fmt(sum_debit),
        sum_credit=_fmt(sum_credit),
        items=items,
    )


async def get_voucher_detail(
    db: AsyncSession,
    *,
    voucher_id: uuid.UUID,
) -> VoucherDetailResponse:
    voucher = (
        await db.execute(select(Voucher).where(Voucher.id == voucher_id))
    ).scalar_one_or_none()
    if voucher is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    return await build_voucher_detail(db, voucher)


async def create_voucher_draft(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateVoucherRequest,
    source_type: str = VoucherSourceType.MANUAL.value,
    source_id: uuid.UUID | None = None,
    ip_address: str | None = None,
) -> VoucherDetailResponse:
    period = payload.period or payload.voucher_date.strftime("%Y-%m")
    await ensure_open_period(db, book=book, period=period)
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=payload.voucher_date,
        period=period,
        module="LEDGER",
        source_type=source_type,
    )

    total_dr, total_cr, prepared_lines, _ = await _validate_voucher_lines(
        db, book=book, lines_input=payload.lines
    )
    voucher_no = await allocate_voucher_no(
        db,
        book_id=book.id,
        period=period,
        voucher_word=payload.voucher_word,
        requested_no=payload.voucher_no,
    )
    header_summary = payload.summary.strip() or prepared_lines[0]["summary"]

    voucher = Voucher(
        tenant_id=book.tenant_id,
        book_id=book.id,
        period=period,
        voucher_word=payload.voucher_word,
        voucher_no=voucher_no,
        voucher_date=payload.voucher_date,
        summary=header_summary,
        attachment_count=payload.attachment_count,
        status=VoucherStatus.DRAFT.value,
        source_type=source_type,
        source_id=source_id,
        total_debit=total_dr,
        total_credit=total_cr,
        created_by=actor_user_id,
    )
    for line_data in prepared_lines:
        voucher.lines.append(
            VoucherLine(
                tenant_id=book.tenant_id,
                book_id=book.id,
                **line_data,
            )
        )
    db.add(voucher)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHER_CREATED",
        entity_type="VOUCHER",
        entity_id=voucher.id,
        after_data={
            "voucher_no": format_voucher_no(voucher.voucher_word, voucher.voucher_no),
            "period": voucher.period,
            "voucher_date": voucher.voucher_date.isoformat(),
            "source_type": source_type,
            "source_id": str(source_id) if source_id else None,
            "total_debit": _fmt(total_dr),
            "line_count": len(prepared_lines),
        },
        ip_address=ip_address,
    )
    return await build_voucher_detail(db, voucher)


async def update_voucher_draft(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    voucher_id: uuid.UUID,
    payload: UpdateVoucherRequest,
    ip_address: str | None = None,
) -> VoucherDetailResponse:
    voucher = (
        await db.execute(select(Voucher).where(Voucher.id == voucher_id).with_for_update())
    ).scalar_one_or_none()
    if voucher is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    if voucher.status == VoucherStatus.POSTED.value:
        raise AccountingInvariantError(
            "已过账凭证严禁修改，请使用红字冲销更正",
            error_code="VOUCHER_IMMUTABLE",
        )
    if voucher.status != VoucherStatus.DRAFT.value:
        raise ConflictAppError(
            "仅草稿状态凭证允许修改，请先反审核",
            error_code="VOUCHER_NOT_DRAFT",
        )

    new_period = payload.period or payload.voucher_date.strftime("%Y-%m")
    await ensure_open_period(db, book=book, period=voucher.period)
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=voucher.voucher_date,
        period=voucher.period,
        module="LEDGER",
        source_type=voucher.source_type,
    )
    if new_period != voucher.period or payload.voucher_date != voucher.voucher_date:
        await ensure_open_period(db, book=book, period=new_period)
        await assert_not_locked(
            db,
            book_id=book.id,
            tx_date=payload.voucher_date,
            period=new_period,
            module="LEDGER",
            source_type=voucher.source_type,
        )

    total_dr, total_cr, prepared_lines, _ = await _validate_voucher_lines(
        db, book=book, lines_input=payload.lines
    )

    if (
        new_period != voucher.period
        or payload.voucher_word != voucher.voucher_word
        or (payload.voucher_no is not None and payload.voucher_no != voucher.voucher_no)
    ):
        new_no = await allocate_voucher_no(
            db,
            book_id=book.id,
            period=new_period,
            voucher_word=payload.voucher_word,
            requested_no=payload.voucher_no,
        )
    else:
        new_no = voucher.voucher_no

    before = {
        "voucher_no": format_voucher_no(voucher.voucher_word, voucher.voucher_no),
        "period": voucher.period,
        "voucher_date": voucher.voucher_date.isoformat(),
        "total_debit": _fmt(voucher.total_debit),
    }

    # 先删除旧分录并 flush，防止触发 (voucher_id, line_no) 唯一约束冲突
    await db.execute(
        delete(VoucherLine).where(
            VoucherLine.tenant_id == book.tenant_id,
            VoucherLine.book_id == book.id,
            VoucherLine.voucher_id == voucher.id,
        )
    )
    await db.flush()
    db.expire(voucher, ["lines"])

    uploaded_att_count = int(
        (
            await db.execute(
                select(func.count(VoucherAttachment.id)).where(
                    VoucherAttachment.voucher_id == voucher.id
                )
            )
        ).scalar_one()
    )
    voucher.period = new_period
    voucher.voucher_word = payload.voucher_word
    voucher.voucher_no = new_no
    voucher.voucher_date = payload.voucher_date
    voucher.summary = payload.summary.strip() or prepared_lines[0]["summary"]
    voucher.attachment_count = max(payload.attachment_count, uploaded_att_count, 0)
    voucher.total_debit = total_dr
    voucher.total_credit = total_cr
    db.add_all(
        [
            VoucherLine(
                tenant_id=book.tenant_id,
                book_id=book.id,
                voucher_id=voucher.id,
                **line_data,
            )
            for line_data in prepared_lines
        ]
    )
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHER_UPDATED",
        entity_type="VOUCHER",
        entity_id=voucher.id,
        before_data=before,
        after_data={
            "voucher_no": format_voucher_no(voucher.voucher_word, voucher.voucher_no),
            "period": voucher.period,
            "voucher_date": voucher.voucher_date.isoformat(),
            "total_debit": _fmt(total_dr),
            "line_count": len(prepared_lines),
        },
        ip_address=ip_address,
    )
    return await build_voucher_detail(db, voucher)


async def delete_voucher_draft(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    voucher_id: uuid.UUID,
    ip_address: str | None = None,
) -> list[str]:
    """删除草稿凭证并返回待清理的 S3 对象键列表（提交后再执行删除）。"""
    voucher = (
        await db.execute(
            select(Voucher)
            .options(selectinload(Voucher.attachments))
            .where(Voucher.id == voucher_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if voucher is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    if voucher.status == VoucherStatus.POSTED.value:
        raise AccountingInvariantError(
            "已过账凭证严禁删除，请使用红字冲销更正",
            error_code="VOUCHER_IMMUTABLE",
        )
    if voucher.status != VoucherStatus.DRAFT.value:
        raise ConflictAppError(
            "仅草稿状态凭证允许删除，请先反审核",
            error_code="VOUCHER_NOT_DRAFT",
        )

    await ensure_open_period(db, book=book, period=voucher.period)
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=voucher.voucher_date,
        period=voucher.period,
        module="LEDGER",
        source_type=voucher.source_type,
    )

    storage_keys = [att.storage_key for att in voucher.attachments]
    before = {
        "voucher_no": format_voucher_no(voucher.voucher_word, voucher.voucher_no),
        "period": voucher.period,
        "total_debit": _fmt(voucher.total_debit),
    }

    if voucher.reversal_of_id is not None:
        orig = (
            await db.execute(
                select(Voucher).where(Voucher.id == voucher.reversal_of_id).with_for_update()
            )
        ).scalar_one_or_none()
        if orig is not None:
            orig.is_reversed = False

    if voucher.source_type == VoucherSourceType.INVOICE.value:
        linked_invoices = (
            await db.execute(
                select(Invoice).where(Invoice.voucher_id == voucher.id).with_for_update()
            )
        ).scalars().all()
        for inv in linked_invoices:
            inv.voucher_id = None
            if inv.status == InvoiceStatus.VOUCHERED.value:
                inv.status = InvoiceStatus.PENDING.value

    if voucher.source_type == VoucherSourceType.BANKING.value:
        linked_txns = (
            await db.execute(
                select(BankTransaction)
                .where(BankTransaction.voucher_id == voucher.id)
                .with_for_update()
            )
        ).scalars().all()
        for txn in linked_txns:
            txn.voucher_id = None
            txn.is_reconciled = False
            txn.reconciled_period = None
            if txn.transfer_pair_id is not None:
                txn.status = BankTxnStatus.INTERNAL_TRANSFER.value
            elif txn.matched_invoice_id is not None or txn.matched_aux_item_id is not None:
                txn.status = BankTxnStatus.MATCHED.value
            elif txn.target_account_code:
                txn.status = BankTxnStatus.CLASSIFIED.value
            else:
                txn.status = BankTxnStatus.IMPORTED.value

    if voucher.source_type == VoucherSourceType.ASSET.value:
        dep_recs = (
            await db.execute(
                select(DepreciationRecord)
                .where(DepreciationRecord.voucher_id == voucher.id)
                .with_for_update()
            )
        ).scalars().all()
        if dep_recs:
            for rec in dep_recs:
                later = (
                    await db.execute(
                        select(DepreciationRecord.id).where(
                            DepreciationRecord.asset_id == rec.asset_id,
                            DepreciationRecord.period > rec.period,
                        ).limit(1)
                    )
                ).scalar_one_or_none()
                if later is not None:
                    raise ConflictAppError(
                        "存在更晚期间的折旧记录，请先回滚最新一期折旧凭证",
                        error_code="ASSET_LATER_DEPRECIATION_EXISTS",
                    )
            for rec in dep_recs:
                asset = (
                    await db.execute(
                        select(FixedAsset)
                        .where(FixedAsset.id == rec.asset_id)
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if asset is not None:
                    asset.accumulated_depreciation = max(
                        ZERO_MONEY,
                        to_money(asset.accumulated_depreciation)
                        - to_money(rec.depreciation_amount),
                    )
                    asset.depreciated_months = max(0, asset.depreciated_months - 1)
                    if asset.status == FixedAssetStatus.FULLY_DEPRECIATED.value:
                        asset.status = FixedAssetStatus.ACTIVE.value
                await db.delete(rec)

        disp_assets = (
            await db.execute(
                select(FixedAsset)
                .where(FixedAsset.disposal_voucher_id == voucher.id)
                .with_for_update()
            )
        ).scalars().all()
        for a in disp_assets:
            a.disposal_voucher_id = None

        ch_rows = (
            await db.execute(
                select(FixedAssetChange)
                .where(FixedAssetChange.voucher_id == voucher.id)
                .with_for_update()
            )
        ).scalars().all()
        for ch in ch_rows:
            ch.voucher_id = None

    if voucher.source_type == VoucherSourceType.PAYROLL.value:
        linked_runs = (
            await db.execute(
                select(PayrollRun)
                .where(
                    or_(
                        PayrollRun.accrual_voucher_id == voucher.id,
                        PayrollRun.payment_voucher_id == voucher.id,
                    )
                )
                .with_for_update()
            )
        ).scalars().all()
        for run in linked_runs:
            if run.accrual_voucher_id == voucher.id:
                run.accrual_voucher_id = None
            if run.payment_voucher_id == voucher.id:
                run.payment_voucher_id = None
                if run.status == PayrollRunStatus.PAID.value:
                    run.status = PayrollRunStatus.CONFIRMED.value

    if voucher.source_type == VoucherSourceType.TAX.value:
        linked_filings = (
            await db.execute(
                select(TaxFiling)
                .where(
                    or_(
                        TaxFiling.accrual_voucher_id == voucher.id,
                        TaxFiling.payment_voucher_id == voucher.id,
                    )
                )
                .with_for_update()
            )
        ).scalars().all()
        for filing in linked_filings:
            if filing.accrual_voucher_id == voucher.id:
                filing.accrual_voucher_id = None
            if filing.payment_voucher_id == voucher.id:
                filing.payment_voucher_id = None

        linked_duties = (
            await db.execute(
                select(StampDutyEntry)
                .where(StampDutyEntry.voucher_id == voucher.id)
                .with_for_update()
            )
        ).scalars().all()
        for duty in linked_duties:
            duty.voucher_id = None

    if voucher.source_type == VoucherSourceType.MANUAL.value and voucher.source_id is not None:
        linked_owner_txns = (
            await db.execute(
                select(OwnerTransaction)
                .where(OwnerTransaction.voucher_id == voucher.id)
                .with_for_update()
            )
        ).scalars().all()
        for otx in linked_owner_txns:
            otx.voucher_id = None
            if otx.status == OwnerTxStatus.VOUCHERED.value:
                otx.status = OwnerTxStatus.DRAFT.value

        linked_contribs = (
            await db.execute(
                select(OwnerCapitalContribution)
                .where(OwnerCapitalContribution.voucher_id == voucher.id)
                .with_for_update()
            )
        ).scalars().all()
        for contrib in linked_contribs:
            contrib.voucher_id = None
            if contrib.status == OwnerTxStatus.VOUCHERED.value:
                contrib.status = OwnerTxStatus.DRAFT.value

    await db.delete(voucher)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHER_DELETED",
        entity_type="VOUCHER",
        entity_id=voucher_id,
        before_data=before,
        ip_address=ip_address,
    )
    return storage_keys


async def cleanup_storage_keys(keys: list[str]) -> None:
    for key in keys:
        await delete_object(key)


async def approve_voucher(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    voucher_id: uuid.UUID,
    ip_address: str | None = None,
) -> VoucherDetailResponse:
    voucher = (
        await db.execute(select(Voucher).where(Voucher.id == voucher_id).with_for_update())
    ).scalar_one_or_none()
    if voucher is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    if voucher.status == VoucherStatus.POSTED.value:
        raise ConflictAppError("凭证已过账，无需重复审核", error_code="VOUCHER_ALREADY_POSTED")
    if voucher.status == VoucherStatus.APPROVED.value:
        raise ConflictAppError("凭证已审核，请勿重复操作", error_code="VOUCHER_ALREADY_APPROVED")

    await ensure_open_period(db, book=book, period=voucher.period)
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=voucher.voucher_date,
        period=voucher.period,
        module="LEDGER",
        source_type=voucher.source_type,
    )

    voucher.status = VoucherStatus.APPROVED.value
    voucher.approved_by = actor_user_id
    voucher.approved_at = datetime.now(UTC)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHER_APPROVED",
        entity_type="VOUCHER",
        entity_id=voucher.id,
        after_data={
            "voucher_no": format_voucher_no(voucher.voucher_word, voucher.voucher_no),
            "period": voucher.period,
            "status": voucher.status,
        },
        ip_address=ip_address,
    )
    return await build_voucher_detail(db, voucher)


async def unapprove_voucher(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    voucher_id: uuid.UUID,
    ip_address: str | None = None,
) -> VoucherDetailResponse:
    voucher = (
        await db.execute(select(Voucher).where(Voucher.id == voucher_id).with_for_update())
    ).scalar_one_or_none()
    if voucher is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    if voucher.status == VoucherStatus.POSTED.value:
        raise AccountingInvariantError(
            "已过账凭证不可反审核，请使用红字冲销",
            error_code="VOUCHER_IMMUTABLE",
        )
    if voucher.status != VoucherStatus.APPROVED.value:
        raise ConflictAppError("当前凭证未处于已审核状态", error_code="VOUCHER_NOT_APPROVED")

    await ensure_open_period(db, book=book, period=voucher.period)
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=voucher.voucher_date,
        period=voucher.period,
        module="LEDGER",
        source_type=voucher.source_type,
    )

    voucher.status = VoucherStatus.DRAFT.value
    voucher.approved_by = None
    voucher.approved_at = None
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHER_UNAPPROVED",
        entity_type="VOUCHER",
        entity_id=voucher.id,
        after_data={
            "voucher_no": format_voucher_no(voucher.voucher_word, voucher.voucher_no),
            "period": voucher.period,
            "status": voucher.status,
        },
        ip_address=ip_address,
    )
    return await build_voucher_detail(db, voucher)


async def post_voucher(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    voucher_id: uuid.UUID,
    ip_address: str | None = None,
) -> VoucherDetailResponse:
    """原子过账凭证：共享期间锁 + 凭证行锁 + 有序余额行锁增量更新。"""
    # 先无锁读取 period，按固定锁序：period advisory shared lock -> voucher FOR UPDATE -> balances
    meta_row = (
        await db.execute(select(Voucher.id, Voucher.period).where(Voucher.id == voucher_id))
    ).first()
    if meta_row is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    period = meta_row[1]

    await db.execute(
        text("SELECT pg_advisory_xact_lock_shared(hashtext(:lock_key))"),
        {"lock_key": period_lock_key(book.id, period)},
    )

    voucher = (
        await db.execute(
            select(Voucher)
            .options(selectinload(Voucher.lines))
            .where(Voucher.id == voucher_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if voucher is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    if voucher.status == VoucherStatus.POSTED.value:
        raise ConflictAppError("凭证已过账，请勿重复过账", error_code="VOUCHER_ALREADY_POSTED")
    if voucher.status != VoucherStatus.APPROVED.value:
        raise ConflictAppError("凭证尚未审核，请先审核后再过账", error_code="VOUCHER_NOT_APPROVED")

    await ensure_open_period(db, book=book, period=voucher.period)
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=voucher.voucher_date,
        period=voucher.period,
        module="LEDGER",
        source_type=voucher.source_type,
    )

    snapshots = await load_aux_snapshots_for_lines(db, book_id=book.id, lines=voucher.lines)
    await apply_voucher_to_balances(
        db,
        voucher=voucher,
        lines=voucher.lines,
        aux_snapshots_by_hash=snapshots,
        sign=1,
    )

    voucher.status = VoucherStatus.POSTED.value
    voucher.posted_by = actor_user_id
    voucher.posted_at = datetime.now(UTC)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHER_POSTED",
        entity_type="VOUCHER",
        entity_id=voucher.id,
        after_data={
            "voucher_no": format_voucher_no(voucher.voucher_word, voucher.voucher_no),
            "period": voucher.period,
            "total_debit": _fmt(voucher.total_debit),
            "status": voucher.status,
        },
        ip_address=ip_address,
    )
    return await build_voucher_detail(db, voucher)


async def reverse_voucher(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    voucher_id: uuid.UUID,
    payload: ReverseVoucherRequest,
    ip_address: str | None = None,
) -> VoucherDetailResponse:
    """对已过账凭证生成相反方向红字冲销凭证（满足 DB 非负与单边发生额铁律）。"""
    orig = (
        await db.execute(
            select(Voucher)
            .options(selectinload(Voucher.lines))
            .where(Voucher.id == voucher_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if orig is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    if orig.status != VoucherStatus.POSTED.value:
        raise ConflictAppError("仅已过账凭证允许红字冲销", error_code="VOUCHER_NOT_POSTED")
    if orig.is_reversed:
        raise ConflictAppError(
            "该凭证已被红字冲销，请勿重复冲销",
            error_code="VOUCHER_ALREADY_REVERSED",
        )

    if payload.target_period:
        target_period = payload.target_period
    else:
        orig_fp = (
            await db.execute(
                select(FiscalPeriod).where(
                    FiscalPeriod.book_id == book.id,
                    FiscalPeriod.period == orig.period,
                )
            )
        ).scalar_one_or_none()
        orig_open = orig_fp is not None and orig_fp.status == "OPEN"
        target_period = orig.period if orig_open else book.current_period

    if payload.voucher_date is not None:
        if payload.voucher_date.strftime("%Y-%m") != target_period:
            raise ValidationAppError(
                f"冲销日期（{payload.voucher_date}）必须落在目标期间 {target_period} 内"
            )
        target_date = payload.voucher_date
    else:
        today = date.today()
        target_date = (
            today
            if today.strftime("%Y-%m") == target_period
            else period_date_bounds(target_period)[1]
        )

    if payload.auto_post:
        await db.execute(
            text("SELECT pg_advisory_xact_lock_shared(hashtext(:lock_key))"),
            {"lock_key": period_lock_key(book.id, target_period)},
        )

    await ensure_open_period(db, book=book, period=target_period)
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=target_date,
        period=target_period,
        module="LEDGER",
    )

    rev_no = await allocate_voucher_no(
        db,
        book_id=book.id,
        period=target_period,
        voucher_word=orig.voucher_word,
    )
    orig_label = format_voucher_no(orig.voucher_word, orig.voucher_no)
    reason_suffix = f"（{payload.reason.strip()}）" if payload.reason.strip() else ""
    now_utc = datetime.now(UTC)

    reversal = Voucher(
        tenant_id=book.tenant_id,
        book_id=book.id,
        period=target_period,
        voucher_word=orig.voucher_word,
        voucher_no=rev_no,
        voucher_date=target_date,
        summary=f"红字冲销 {orig.period} {orig_label}{reason_suffix}",
        attachment_count=0,
        status=VoucherStatus.POSTED.value if payload.auto_post else VoucherStatus.DRAFT.value,
        is_reversed=False,
        reversal_of_id=orig.id,
        source_type=VoucherSourceType.REVERSAL.value,
        source_id=orig.id,
        total_debit=orig.total_credit,
        total_credit=orig.total_debit,
        created_by=actor_user_id,
        approved_by=actor_user_id if payload.auto_post else None,
        approved_at=now_utc if payload.auto_post else None,
        posted_by=actor_user_id if payload.auto_post else None,
        posted_at=now_utc if payload.auto_post else None,
    )
    for line in orig.lines:
        reversal.lines.append(
            VoucherLine(
                tenant_id=book.tenant_id,
                book_id=book.id,
                line_no=line.line_no,
                account_id=line.account_id,
                summary=f"冲销：{line.summary}".strip("："),
                debit_amount=line.credit_amount,
                credit_amount=line.debit_amount,
                quantity=line.quantity,
                unit_price=line.unit_price,
                aux_items=dict(line.aux_items or {}),
            )
        )
    db.add(reversal)
    orig.is_reversed = True
    await db.flush()

    if payload.auto_post:
        snapshots = await load_aux_snapshots_for_lines(db, book_id=book.id, lines=reversal.lines)
        await apply_voucher_to_balances(
            db,
            voucher=reversal,
            lines=reversal.lines,
            aux_snapshots_by_hash=snapshots,
            sign=1,
        )

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHER_REVERSED",
        entity_type="VOUCHER",
        entity_id=orig.id,
        after_data={
            "original_voucher_no": orig_label,
            "reversal_voucher_id": str(reversal.id),
            "reversal_voucher_no": format_voucher_no(reversal.voucher_word, reversal.voucher_no),
            "target_period": target_period,
            "auto_post": payload.auto_post,
        },
        ip_address=ip_address,
    )
    return await build_voucher_detail(db, reversal)


async def renumber_vouchers(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: RenumberVouchersRequest,
    ip_address: str | None = None,
) -> RenumberResponse:
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": period_lock_key(book.id, payload.period)},
    )
    await ensure_open_period(db, book=book, period=payload.period)
    await assert_not_locked(db, book_id=book.id, period=payload.period, module="LEDGER")

    order_cols = (
        (
            Voucher.voucher_date.asc(),
            Voucher.voucher_no.asc(),
            Voucher.created_at.asc(),
            Voucher.id.asc(),
        )
        if payload.sort_by == "voucher_date"
        else (Voucher.voucher_no.asc(), Voucher.created_at.asc(), Voucher.id.asc())
    )
    vouchers = (
        await db.execute(
            select(Voucher)
            .where(
                Voucher.book_id == book.id,
                Voucher.period == payload.period,
                Voucher.voucher_word == payload.voucher_word,
            )
            .order_by(*order_cols)
            .with_for_update()
        )
    ).scalars().all()

    if not vouchers:
        return RenumberResponse(
            period=payload.period,
            voucher_word=payload.voucher_word,
            total_vouchers=0,
            renumbered_count=0,
            mappings=[],
        )

    plan: list[tuple[Voucher, int, int]] = []
    for new_no, v in enumerate(vouchers, start=1):
        if v.voucher_no != new_no:
            plan.append((v, v.voucher_no, new_no))

    if not plan:
        return RenumberResponse(
            period=payload.period,
            voucher_word=payload.voucher_word,
            total_vouchers=len(vouchers),
            renumbered_count=0,
            mappings=[],
        )

    offset = max(v.voucher_no for v in vouchers) + len(vouchers) + 1000
    # 两阶段更新避开 (book_id, period, voucher_word, voucher_no) 唯一约束碰撞
    for v, old_no, _new_no in plan:
        v.voucher_no = old_no + offset
    await db.flush()

    mappings: list[dict[str, Any]] = []
    for v, old_no, new_no in plan:
        v.voucher_no = new_no
        mappings.append(
            {
                "voucher_id": str(v.id),
                "old_no": old_no,
                "new_no": new_no,
            }
        )
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHERS_RENUMBERED",
        entity_type="FISCAL_PERIOD",
        entity_id=f"{book.id}:{payload.period}:{payload.voucher_word}",
        after_data={
            "period": payload.period,
            "voucher_word": payload.voucher_word,
            "renumbered_count": len(mappings),
            "sort_by": payload.sort_by,
        },
        ip_address=ip_address,
    )
    return RenumberResponse(
        period=payload.period,
        voucher_word=payload.voucher_word,
        total_vouchers=len(vouchers),
        renumbered_count=len(mappings),
        mappings=mappings,
    )


async def list_summary_suggestions(
    db: AsyncSession,
    *,
    book: Book,
    q: str | None = None,
    limit: int = 20,
) -> list[SummarySuggestionItem]:
    kw = (q or "").strip().lower()
    counts: dict[str, int] = {}

    v_stmt = (
        select(Voucher.summary, func.count(Voucher.id))
        .where(Voucher.book_id == book.id, Voucher.summary != "")
        .group_by(Voucher.summary)
        .order_by(func.count(Voucher.id).desc())
        .limit(50)
    )
    for text_val, cnt in (await db.execute(v_stmt)).all():
        cleaned = str(text_val).strip()
        if cleaned:
            counts[cleaned] = counts.get(cleaned, 0) + int(cnt)

    l_stmt = (
        select(VoucherLine.summary, func.count(VoucherLine.id))
        .where(VoucherLine.book_id == book.id, VoucherLine.summary != "")
        .group_by(VoucherLine.summary)
        .order_by(func.count(VoucherLine.id).desc())
        .limit(50)
    )
    for text_val, cnt in (await db.execute(l_stmt)).all():
        cleaned = str(text_val).strip()
        if cleaned:
            counts[cleaned] = counts.get(cleaned, 0) + int(cnt)

    items: list[SummarySuggestionItem] = []
    seen: set[str] = set()
    for text_val, cnt in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
        if kw and kw not in text_val.lower():
            continue
        items.append(SummarySuggestionItem(text=text_val, source="HISTORY", count=cnt))
        seen.add(text_val)
        if len(items) >= limit:
            return items

    for preset in PRESET_SUMMARIES:
        if preset in seen:
            continue
        if kw and kw not in preset.lower():
            continue
        items.append(SummarySuggestionItem(text=preset, source="PRESET", count=0))
        if len(items) >= limit:
            break
    return items


# ---------------- 凭证附件（SeaweedFS S3） ----------------


async def list_attachments(
    db: AsyncSession,
    *,
    voucher_id: uuid.UUID,
) -> list[VoucherAttachmentResponse]:
    voucher = (
        await db.execute(select(Voucher.id).where(Voucher.id == voucher_id))
    ).scalar_one_or_none()
    if voucher is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    rows = (
        await db.execute(
            select(VoucherAttachment)
            .where(VoucherAttachment.voucher_id == voucher_id)
            .order_by(VoucherAttachment.created_at.asc())
        )
    ).scalars().all()
    return [
        VoucherAttachmentResponse(
            id=att.id,
            voucher_id=att.voucher_id,
            file_name=att.file_name,
            content_type=att.content_type,
            file_size=att.file_size,
            sha256=att.sha256,
            uploaded_by=att.uploaded_by,
            created_at=att.created_at,
        )
        for att in rows
    ]


async def upload_attachment(
    db: AsyncSession,
    *,
    tenant: Tenant,
    book: Book,
    actor_user_id: uuid.UUID,
    voucher_id: uuid.UUID,
    file_name: str,
    content_type: str,
    data: bytes,
    ip_address: str | None = None,
) -> VoucherAttachmentResponse:
    settings = get_settings()
    voucher = (
        await db.execute(select(Voucher).where(Voucher.id == voucher_id).with_for_update())
    ).scalar_one_or_none()
    if voucher is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    if voucher.status == VoucherStatus.POSTED.value:
        raise AccountingInvariantError(
            "已过账凭证不可新增附件",
            error_code="VOUCHER_IMMUTABLE",
        )
    if voucher.status != VoucherStatus.DRAFT.value:
        raise ConflictAppError(
            "仅草稿状态凭证允许上传附件，请先反审核",
            error_code="VOUCHER_NOT_DRAFT",
        )
    await ensure_open_period(db, book=book, period=voucher.period)
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=voucher.voucher_date,
        period=voucher.period,
        module="LEDGER",
        source_type=voucher.source_type,
    )

    safe_name = sanitize_filename(file_name)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_ATTACHMENT_EXTENSIONS:
        allowed_str = ", ".join(sorted(ALLOWED_ATTACHMENT_EXTENSIONS))
        raise ValidationAppError(
            f"不支持的附件格式（{ext or '无后缀'}），允许：{allowed_str}",
            error_code="UNSUPPORTED_FILE_TYPE",
        )
    file_size = len(data)
    if file_size == 0:
        raise ValidationAppError("附件文件内容为空", error_code="EMPTY_FILE")
    if file_size > settings.max_attachment_size_bytes:
        raise ValidationAppError(
            f"单个附件不能超过 {settings.max_attachment_size_bytes // (1024 * 1024)} MB",
            error_code="FILE_TOO_LARGE",
        )

    # 校验租户总存储配额（含凭证附件与发票原件）
    await enforce_storage_quota(db, tenant, file_size)

    att_id = uuid.uuid4()
    storage_key = build_voucher_attachment_key(
        book.tenant_id, book.id, voucher.id, att_id, safe_name
    )
    sha256_hex = hashlib.sha256(data).hexdigest()

    await put_object(storage_key, data, content_type or "application/octet-stream")

    att = VoucherAttachment(
        id=att_id,
        tenant_id=book.tenant_id,
        book_id=book.id,
        voucher_id=voucher.id,
        file_name=safe_name,
        content_type=content_type or "application/octet-stream",
        file_size=file_size,
        sha256=sha256_hex,
        storage_key=storage_key,
        uploaded_by=actor_user_id,
    )
    db.add(att)
    voucher.attachment_count = int(voucher.attachment_count) + 1
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHER_ATTACHMENT_UPLOADED",
        entity_type="VOUCHER",
        entity_id=voucher.id,
        after_data={"attachment_id": str(att.id), "file_name": safe_name, "file_size": file_size},
        ip_address=ip_address,
    )
    return VoucherAttachmentResponse(
        id=att.id,
        voucher_id=att.voucher_id,
        file_name=att.file_name,
        content_type=att.content_type,
        file_size=att.file_size,
        sha256=att.sha256,
        uploaded_by=att.uploaded_by,
        created_at=att.created_at,
    )


async def download_attachment(
    db: AsyncSession,
    *,
    voucher_id: uuid.UUID,
    attachment_id: uuid.UUID,
) -> tuple[VoucherAttachment, bytes, str]:
    att = (
        await db.execute(
            select(VoucherAttachment).where(
                VoucherAttachment.id == attachment_id,
                VoucherAttachment.voucher_id == voucher_id,
            )
        )
    ).scalar_one_or_none()
    if att is None:
        raise NotFoundAppError("凭证附件不存在", error_code="ATTACHMENT_NOT_FOUND")
    content, ct = await get_object(att.storage_key)
    return att, content, att.content_type or ct


async def delete_attachment(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    voucher_id: uuid.UUID,
    attachment_id: uuid.UUID,
    ip_address: str | None = None,
) -> str:
    voucher = (
        await db.execute(select(Voucher).where(Voucher.id == voucher_id).with_for_update())
    ).scalar_one_or_none()
    if voucher is None:
        raise NotFoundAppError("凭证不存在或无权访问", error_code="VOUCHER_NOT_FOUND")
    if voucher.status == VoucherStatus.POSTED.value:
        raise AccountingInvariantError(
            "已过账凭证不可删除附件",
            error_code="VOUCHER_IMMUTABLE",
        )
    if voucher.status != VoucherStatus.DRAFT.value:
        raise ConflictAppError(
            "仅草稿状态凭证允许删除附件，请先反审核",
            error_code="VOUCHER_NOT_DRAFT",
        )
    await ensure_open_period(db, book=book, period=voucher.period)
    await assert_not_locked(
        db,
        book_id=book.id,
        tx_date=voucher.voucher_date,
        period=voucher.period,
        module="LEDGER",
        source_type=voucher.source_type,
    )

    att = (
        await db.execute(
            select(VoucherAttachment).where(
                VoucherAttachment.id == attachment_id,
                VoucherAttachment.voucher_id == voucher_id,
            )
        )
    ).scalar_one_or_none()
    if att is None:
        raise NotFoundAppError("凭证附件不存在", error_code="ATTACHMENT_NOT_FOUND")

    storage_key = att.storage_key
    file_name = att.file_name
    await db.delete(att)
    voucher.attachment_count = max(0, int(voucher.attachment_count) - 1)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="VOUCHER_ATTACHMENT_DELETED",
        entity_type="VOUCHER",
        entity_id=voucher.id,
        before_data={"attachment_id": str(attachment_id), "file_name": file_name},
        ip_address=ip_address,
    )
    return storage_key
