"""数电票解析中心领域服务（批量防重解析、核验、原件存储与双准则智能生凭证）。"""

import hashlib
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from finbox.core.audit import record_audit
from finbox.core.money import ZERO_MONEY, to_money, to_quantity, to_rate
from finbox.core.responses import (
    AppException,
    ConflictAppError,
    ForbiddenAppError,
    NotFoundAppError,
    ValidationAppError,
)
from finbox.core.scope import bypass_scope
from finbox.core.storage import (
    build_invoice_file_key,
    delete_object,
    get_object,
    put_object,
    sanitize_filename,
)
from finbox.models.book import AuxiliaryItem, AuxType, Book
from finbox.models.invoice import (
    Invoice,
    InvoiceDirection,
    InvoiceFileFormat,
    InvoiceItem,
    InvoiceStatus,
    InvoiceTitleCheckStatus,
    InvoiceType,
)
from finbox.models.ledger import Account, Voucher, VoucherAttachment, VoucherSourceType
from finbox.models.tenant import Tenant
from finbox.modules.invoice.adapters import get_account_recommender
from finbox.modules.invoice.parser import (
    MAX_INVOICE_FILE_BYTES,
    ParsedInvoiceData,
    parse_invoice_file,
    verify_invoice_title,
)
from finbox.modules.invoice.schemas import (
    BatchGenerateInvoiceVouchersRequest,
    CreateManualInvoiceRequest,
    InvoiceBatchUploadResponse,
    InvoiceDetailResponse,
    InvoiceItemResponse,
    InvoiceListPageResponse,
    InvoiceSummaryItem,
    InvoiceUploadItemResult,
    UpdateInvoiceRequest,
)
from finbox.modules.ledger.locks_service import assert_not_locked, period_date_bounds
from finbox.modules.ledger.schemas import CreateVoucherRequest, VoucherLineInput
from finbox.modules.ledger.voucher_service import (
    approve_voucher,
    create_voucher_draft,
    format_voucher_no,
    post_voucher,
)


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _clean_tax_no(raw: str | None) -> str:
    return (raw or "").strip().upper()


async def _find_leaf_account_by_code(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    code: str,
) -> Account:
    acct = (
        await db.execute(
            select(Account).where(Account.book_id == book_id, Account.code == code)
        )
    ).scalar_one_or_none()
    if acct is None:
        raise ValidationAppError(
            f"会计科目 {code} 不存在于当前账套，请先维护科目表或调整推荐科目",
            error_code="ACCOUNT_NOT_FOUND",
        )
    if not acct.is_active:
        raise ValidationAppError(
            f"会计科目 {code} {acct.name} 已停用",
            error_code="INACTIVE_ACCOUNT",
        )
    if not acct.is_leaf:
        # 若该科目为父级且存在唯一/首个活跃末级子科目，提示用户显式指定
        raise ValidationAppError(
            f"会计科目 {code} {acct.name} 非末级科目，请指定具体末级子科目",
            error_code="NON_LEAF_ACCOUNT",
        )
    return acct


async def _next_aux_code(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    aux_type: str,
    prefix: str,
) -> str:
    existing = (
        await db.execute(
            select(AuxiliaryItem.code).where(
                AuxiliaryItem.book_id == book_id,
                AuxiliaryItem.aux_type == aux_type,
                AuxiliaryItem.code.like(f"{prefix}%"),
            )
        )
    ).scalars().all()
    max_num = 0
    for code in existing:
        suffix = code[len(prefix) :]
        if suffix.isdigit():
            max_num = max(max_num, int(suffix))
    return f"{prefix}{max_num + 1:04d}"


async def resolve_aux_for_account(
    db: AsyncSession,
    *,
    book: Book,
    account: Account,
    preferred_aux_type: str | None = None,
    preferred_aux_item_id: uuid.UUID | None = None,
    counterparty_name: str = "",
    counterparty_tax_no: str = "",
    party_hint: str = "CUSTOMER",
    auto_create_aux: bool = True,
) -> dict[str, uuid.UUID]:
    """为自动生凭证的分录科目匹配或创建必需的辅助核算档案（供发票与银行共用）。"""
    allowed = list(account.aux_types or [])
    if not allowed:
        return {}

    # 1. 显式指定的辅助档案优先
    if preferred_aux_item_id is not None:
        item = (
            await db.execute(
                select(AuxiliaryItem).where(
                    AuxiliaryItem.book_id == book.id,
                    AuxiliaryItem.id == preferred_aux_item_id,
                    AuxiliaryItem.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if item is not None and item.aux_type in allowed:
            return {item.aux_type: item.id}

    # 2. 按优先级尝试匹配客户/供应商往来辅助
    party_candidates = [party_hint] if party_hint in allowed else []
    for t in (AuxType.CUSTOMER.value, AuxType.SUPPLIER.value):
        if t in allowed and t not in party_candidates:
            party_candidates.append(t)

    norm_tax = _clean_tax_no(counterparty_tax_no)
    clean_name = counterparty_name.strip()

    for aux_type in party_candidates:
        found: AuxiliaryItem | None = None
        if norm_tax:
            found = (
                await db.execute(
                    select(AuxiliaryItem)
                    .where(
                        AuxiliaryItem.book_id == book.id,
                        AuxiliaryItem.aux_type == aux_type,
                        AuxiliaryItem.is_active.is_(True),
                        AuxiliaryItem.tax_no == norm_tax,
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
        if found is None and clean_name:
            found = (
                await db.execute(
                    select(AuxiliaryItem)
                    .where(
                        AuxiliaryItem.book_id == book.id,
                        AuxiliaryItem.aux_type == aux_type,
                        AuxiliaryItem.is_active.is_(True),
                        AuxiliaryItem.name == clean_name,
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
        if found is not None:
            return {aux_type: found.id}

        if auto_create_aux and (clean_name or norm_tax):
            prefix = "CUST-" if aux_type == AuxType.CUSTOMER.value else "SUPP-"
            new_code = await _next_aux_code(db, book_id=book.id, aux_type=aux_type, prefix=prefix)
            created = AuxiliaryItem(
                tenant_id=book.tenant_id,
                book_id=book.id,
                aux_type=aux_type,
                code=new_code,
                name=(clean_name or norm_tax)[:128],
                tax_no=norm_tax[:32] if norm_tax else None,
                is_active=True,
            )
            db.add(created)
            await db.flush()
            return {aux_type: created.id}

    # 3. 费用类科目默认部门辅助（优先选首个活跃部门，缺失则自动建 D001 综合管理部）
    if AuxType.DEPARTMENT.value in allowed:
        dept = (
            await db.execute(
                select(AuxiliaryItem)
                .where(
                    AuxiliaryItem.book_id == book.id,
                    AuxiliaryItem.aux_type == AuxType.DEPARTMENT.value,
                    AuxiliaryItem.is_active.is_(True),
                )
                .order_by(AuxiliaryItem.code.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if dept is not None:
            return {AuxType.DEPARTMENT.value: dept.id}
        if auto_create_aux:
            code = "D001"
            exists = (
                await db.execute(
                    select(AuxiliaryItem.id).where(
                        AuxiliaryItem.book_id == book.id,
                        AuxiliaryItem.aux_type == AuxType.DEPARTMENT.value,
                        AuxiliaryItem.code == code,
                    )
                )
            ).scalar_one_or_none()
            if exists is not None:
                code = await _next_aux_code(
                    db, book_id=book.id, aux_type=AuxType.DEPARTMENT.value, prefix="DEPT-"
                )
            dept = AuxiliaryItem(
                tenant_id=book.tenant_id,
                book_id=book.id,
                aux_type=AuxType.DEPARTMENT.value,
                code=code,
                name="综合管理部",
                is_active=True,
            )
            db.add(dept)
            await db.flush()
            return {AuxType.DEPARTMENT.value: dept.id}

    # 4. 兜底取任意允许维度的首个活跃档案（如员工/项目）
    target_type = preferred_aux_type if preferred_aux_type in allowed else allowed[0]
    fallback = (
        await db.execute(
            select(AuxiliaryItem)
            .where(
                AuxiliaryItem.book_id == book.id,
                AuxiliaryItem.aux_type == target_type,
                AuxiliaryItem.is_active.is_(True),
            )
            .order_by(AuxiliaryItem.code.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if fallback is not None:
        return {target_type: fallback.id}

    raise ValidationAppError(
        f"科目 {account.code} {account.name} 需要启用辅助核算（{'/'.join(allowed)}），"
        "请先在辅助核算档案中添加或手工指定",
        error_code="MISSING_REQUIRED_AUX",
    )


async def validate_aux_item_in_book(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    aux_item_id: uuid.UUID | None,
    aux_type: str | None,
) -> tuple[str | None, uuid.UUID | None]:
    """校验辅助核算档案归属当前账套、处于启用状态且与指定维度一致。"""
    cleaned_type = aux_type.strip() if aux_type and aux_type.strip() else None
    if aux_item_id is None:
        return cleaned_type, None
    item = (
        await db.execute(
            select(AuxiliaryItem).where(
                AuxiliaryItem.id == aux_item_id,
                AuxiliaryItem.book_id == book_id,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise ValidationAppError(
            "指定的辅助核算档案不存在或不属于当前账套",
            error_code="INVALID_AUX_ITEM",
        )
    if not item.is_active:
        raise ValidationAppError(
            f"辅助核算档案 {item.code} {item.name} 已停用",
            error_code="INACTIVE_AUX_ITEM",
        )
    if cleaned_type is not None and cleaned_type != item.aux_type:
        raise ValidationAppError(
            f"辅助核算档案维度不匹配：期望 {cleaned_type}，实际为 {item.aux_type}",
            error_code="AUX_TYPE_MISMATCH",
        )
    return item.aux_type, item.id


async def check_tenant_storage_quota(db: AsyncSession, tenant: Tenant, add_bytes: int) -> None:
    with bypass_scope():
        att_bytes = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(VoucherAttachment.file_size), 0)).where(
                        VoucherAttachment.tenant_id == tenant.id
                    )
                )
            ).scalar_one()
        )
        inv_bytes = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Invoice.file_size), 0)).where(
                        Invoice.tenant_id == tenant.id
                    )
                )
            ).scalar_one()
        )
    quota_bytes = tenant.storage_quota_mb * 1024 * 1024
    if att_bytes + inv_bytes + add_bytes > quota_bytes:
        raise ForbiddenAppError(
            f"租户存储空间已达配额上限（{tenant.storage_quota_mb} MB），请升级套餐或清理文件",
            error_code="STORAGE_QUOTA_EXCEEDED",
        )


async def _load_voucher_display_map(
    db: AsyncSession, voucher_ids: set[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, str]]:
    if not voucher_ids:
        return {}
    rows = (
        await db.execute(
            select(Voucher.id, Voucher.voucher_word, Voucher.voucher_no, Voucher.status).where(
                Voucher.id.in_(voucher_ids)
            )
        )
    ).all()
    return {vid: (format_voucher_no(word, no), status) for vid, word, no, status in rows}


def _to_summary(
    inv: Invoice, voucher_map: dict[uuid.UUID, tuple[str, str]]
) -> InvoiceSummaryItem:
    v_info = voucher_map.get(inv.voucher_id) if inv.voucher_id else None
    return InvoiceSummaryItem(
        id=inv.id,
        direction=inv.direction,
        invoice_type=inv.invoice_type,
        invoice_no=inv.invoice_no,
        invoice_code=inv.invoice_code,
        issue_date=inv.issue_date,
        period=inv.period,
        buyer_name=inv.buyer_name,
        buyer_tax_no=inv.buyer_tax_no,
        seller_name=inv.seller_name,
        seller_tax_no=inv.seller_tax_no,
        amount_excl_tax=_fmt(inv.amount_excl_tax),
        tax_rate=f"{inv.tax_rate:.6f}" if inv.tax_rate is not None else None,
        tax_amount=_fmt(inv.tax_amount),
        total_amount=_fmt(inv.total_amount),
        is_red_letter=inv.is_red_letter,
        title_check_status=inv.title_check_status,
        title_check_message=inv.title_check_message,
        file_format=inv.file_format,
        file_name=inv.file_name,
        file_size=inv.file_size,
        file_sha256=inv.file_sha256,
        status=inv.status,
        suggested_account_code=inv.suggested_account_code,
        suggested_account_reason=inv.suggested_account_reason,
        suggested_confidence=(
            f"{inv.suggested_confidence:.6f}" if inv.suggested_confidence is not None else None
        ),
        aux_type=inv.aux_type,
        aux_item_id=inv.aux_item_id,
        voucher_id=inv.voucher_id,
        voucher_no_display=v_info[0] if v_info else None,
        voucher_status=v_info[1] if v_info else None,
        created_at=inv.created_at,
    )


async def build_invoice_detail(db: AsyncSession, inv: Invoice) -> InvoiceDetailResponse:
    loaded = (
        await db.execute(
            select(Invoice).options(selectinload(Invoice.items)).where(Invoice.id == inv.id)
        )
    ).scalar_one()
    v_map = await _load_voucher_display_map(
        db, {loaded.voucher_id} if loaded.voucher_id else set()
    )
    summary = _to_summary(loaded, v_map)
    return InvoiceDetailResponse(
        **summary.model_dump(),
        remark=loaded.remark,
        parsed_payload=dict(loaded.parsed_payload or {}),
        items=[
            InvoiceItemResponse(
                id=ln.id,
                line_no=ln.line_no,
                goods_name=ln.goods_name,
                specification=ln.specification,
                unit=ln.unit,
                quantity=f"{ln.quantity:.4f}" if ln.quantity is not None else None,
                unit_price=f"{ln.unit_price:.6f}" if ln.unit_price is not None else None,
                amount=_fmt(ln.amount),
                tax_rate=f"{ln.tax_rate:.6f}" if ln.tax_rate is not None else None,
                tax_amount=_fmt(ln.tax_amount),
            )
            for ln in loaded.items
        ],
        updated_at=loaded.updated_at,
    )


async def _ensure_not_duplicate(
    db: AsyncSession,
    *,
    book_id: uuid.UUID,
    invoice_no: str,
    file_sha256: str | None,
) -> None:
    if file_sha256:
        dup_file = (
            await db.execute(
                select(Invoice.invoice_no).where(
                    Invoice.book_id == book_id,
                    Invoice.file_sha256 == file_sha256,
                )
            )
        ).scalar_one_or_none()
        if dup_file is not None:
            raise ConflictAppError(
                f"文件指纹重复（SHA-256），已存在发票 {dup_file}",
                error_code="DUPLICATE_INVOICE_FILE",
            )
    dup_no = (
        await db.execute(
            select(Invoice.id).where(
                Invoice.book_id == book_id,
                Invoice.invoice_no == invoice_no,
            )
        )
    ).scalar_one_or_none()
    if dup_no is not None:
        raise ConflictAppError(
            f"发票号码 {invoice_no} 已存在，禁止重复导入",
            error_code="DUPLICATE_INVOICE_NO",
        )


async def _persist_parsed_invoice(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    parsed: ParsedInvoiceData,
    direction_hint: str,
    file_name: str | None = None,
    content_type: str | None = None,
    file_data: bytes | None = None,
    ip_address: str | None = None,
) -> tuple[Invoice, str | None]:
    file_sha = hashlib.sha256(file_data).hexdigest() if file_data is not None else None
    await _ensure_not_duplicate(
        db, book_id=book.id, invoice_no=parsed.invoice_no, file_sha256=file_sha
    )

    direction, check_status, check_msg = verify_invoice_title(
        book,
        buyer_name=parsed.buyer_name,
        buyer_tax_no=parsed.buyer_tax_no,
        seller_name=parsed.seller_name,
        seller_tax_no=parsed.seller_tax_no,
        direction_hint=direction_hint,
    )
    period = parsed.issue_date.strftime("%Y-%m")
    await assert_not_locked(
        db, book_id=book.id, tx_date=parsed.issue_date, period=period, module="INVOICE"
    )

    counterparty_name = parsed.seller_name if direction == "INPUT" else parsed.buyer_name
    rec = get_account_recommender().recommend(
        accounting_standard=book.accounting_standard,
        direction=direction,
        goods_names=[ln.goods_name for ln in parsed.items],
        counterparty_name=counterparty_name,
        total_amount=parsed.total_amount,
    )

    inv_id = uuid.uuid4()
    storage_key: str | None = None
    safe_name: str | None = None
    if file_data is not None and file_name:
        safe_name = sanitize_filename(file_name)
        storage_key = build_invoice_file_key(book.tenant_id, book.id, inv_id, safe_name)

    inv = Invoice(
        id=inv_id,
        tenant_id=book.tenant_id,
        book_id=book.id,
        direction=direction,
        invoice_type=parsed.invoice_type,
        invoice_no=parsed.invoice_no,
        invoice_code=parsed.invoice_code,
        issue_date=parsed.issue_date,
        period=period,
        buyer_name=parsed.buyer_name,
        buyer_tax_no=parsed.buyer_tax_no,
        seller_name=parsed.seller_name,
        seller_tax_no=parsed.seller_tax_no,
        amount_excl_tax=parsed.amount_excl_tax,
        tax_rate=parsed.tax_rate,
        tax_amount=parsed.tax_amount,
        total_amount=parsed.total_amount,
        is_red_letter=parsed.is_red_letter,
        remark=parsed.remark,
        title_check_status=check_status,
        title_check_message=check_msg,
        file_format=parsed.file_format,
        file_name=safe_name,
        content_type=content_type if file_data is not None else None,
        file_size=len(file_data) if file_data is not None else 0,
        file_sha256=file_sha,
        storage_key=storage_key,
        status=InvoiceStatus.PENDING.value,
        suggested_account_code=rec.account_code,
        suggested_account_reason=rec.reason,
        suggested_confidence=rec.confidence,
        parsed_payload=parsed.raw_summary,
        uploaded_by=actor_user_id,
    )
    for ln in parsed.items:
        inv.items.append(
            InvoiceItem(
                tenant_id=book.tenant_id,
                book_id=book.id,
                line_no=ln.line_no,
                goods_name=ln.goods_name,
                specification=ln.specification,
                unit=ln.unit,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                amount=ln.amount,
                tax_rate=ln.tax_rate,
                tax_amount=ln.tax_amount,
            )
        )
    db.add(inv)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="INVOICE_IMPORTED",
        entity_type="INVOICE",
        entity_id=inv.id,
        after_data={
            "invoice_no": inv.invoice_no,
            "direction": inv.direction,
            "file_format": inv.file_format,
            "total_amount": _fmt(inv.total_amount),
            "title_check_status": inv.title_check_status,
        },
        ip_address=ip_address,
    )
    uploaded_key: str | None = None
    if file_data is not None and storage_key is not None:
        await put_object(storage_key, file_data, content_type or "application/octet-stream")
        uploaded_key = storage_key
    return inv, uploaded_key


async def batch_upload_invoices(
    db: AsyncSession,
    *,
    tenant: Tenant,
    book: Book,
    actor_user_id: uuid.UUID,
    files: list[tuple[str, str, bytes]],
    direction_hint: str = "AUTO",
    ip_address: str | None = None,
) -> InvoiceBatchUploadResponse:
    if not files:
        raise ValidationAppError("请至少上传一个数电票文件（XML / PDF / OFD）")
    if len(files) > 50:
        raise ValidationAppError("单次最多上传 50 张发票文件")

    total_bytes = sum(len(data) for _, _, data in files)
    await check_tenant_storage_quota(db, tenant, total_bytes)

    results: list[InvoiceUploadItemResult] = []
    succeeded = 0
    failed = 0

    for file_name, content_type, data in files:
        uploaded_key: str | None = None
        try:
            if len(data) > MAX_INVOICE_FILE_BYTES:
                raise ValidationAppError(
                    "单个发票文件不能超过 20 MB", error_code="INVOICE_FILE_TOO_LARGE"
                )
            async with db.begin_nested():
                parsed = parse_invoice_file(file_name, data)
                inv, uploaded_key = await _persist_parsed_invoice(
                    db,
                    book=book,
                    actor_user_id=actor_user_id,
                    parsed=parsed,
                    direction_hint=direction_hint,
                    file_name=file_name,
                    content_type=content_type,
                    file_data=data,
                    ip_address=ip_address,
                )
            succeeded += 1
            results.append(
                InvoiceUploadItemResult(
                    file_name=file_name,
                    success=True,
                    invoice_id=str(inv.id),
                    invoice_no=inv.invoice_no,
                    direction=inv.direction,
                    title_check_status=inv.title_check_status,
                    message=inv.title_check_message,
                )
            )
        except IntegrityError as exc:
            failed += 1
            if uploaded_key:
                await delete_object(uploaded_key)
            orig_msg = str(exc.orig or exc)
            error_code = (
                "DUPLICATE_INVOICE_FILE"
                if "file_sha256" in orig_msg
                else "DUPLICATE_INVOICE_NO"
            )
            results.append(
                InvoiceUploadItemResult(
                    file_name=file_name,
                    success=False,
                    error_code=error_code,
                    message="检测到并发重复发票，已自动跳过",
                )
            )
        except AppException as exc:
            failed += 1
            if uploaded_key:
                await delete_object(uploaded_key)
            results.append(
                InvoiceUploadItemResult(
                    file_name=file_name,
                    success=False,
                    error_code=exc.error_code,
                    message=exc.message,
                )
            )
        except Exception:
            if uploaded_key:
                await delete_object(uploaded_key)
            raise

    return InvoiceBatchUploadResponse(
        total=len(files),
        succeeded=succeeded,
        failed=failed,
        results=results,
    )


async def create_manual_invoice(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateManualInvoiceRequest,
    ip_address: str | None = None,
) -> InvoiceDetailResponse:
    amt = to_money(payload.amount_excl_tax)
    tax = to_money(payload.tax_amount)
    total = to_money(payload.total_amount) if payload.total_amount is not None else amt + tax
    if amt + tax != total:
        raise ValidationAppError(
            f"不含税金额 {amt} + 税额 {tax} ≠ 价税合计 {total}",
            error_code="INVOICE_AMOUNT_MISMATCH",
        )

    await _ensure_not_duplicate(
        db, book_id=book.id, invoice_no=payload.invoice_no.strip(), file_sha256=None
    )
    period = payload.issue_date.strftime("%Y-%m")
    await assert_not_locked(
        db, book_id=book.id, tx_date=payload.issue_date, period=period, module="INVOICE"
    )

    _, check_status, check_msg = verify_invoice_title(
        book,
        buyer_name=payload.buyer_name,
        buyer_tax_no=payload.buyer_tax_no,
        seller_name=payload.seller_name,
        seller_tax_no=payload.seller_tax_no,
        direction_hint=payload.direction,
    )

    norm_items = [ln.normalized() for ln in payload.items]
    rec = get_account_recommender().recommend(
        accounting_standard=book.accounting_standard,
        direction=payload.direction,
        goods_names=[ln.goods_name for ln in norm_items],
        counterparty_name=(
            payload.seller_name if payload.direction == "INPUT" else payload.buyer_name
        ),
        total_amount=total,
    )

    suggested_code = payload.suggested_account_code or rec.account_code
    if payload.suggested_account_code:
        await _find_leaf_account_by_code(db, book_id=book.id, code=payload.suggested_account_code)
    aux_type, aux_item_id = await validate_aux_item_in_book(
        db,
        book_id=book.id,
        aux_item_id=payload.aux_item_id,
        aux_type=payload.aux_type,
    )

    inv = Invoice(
        tenant_id=book.tenant_id,
        book_id=book.id,
        direction=payload.direction,
        invoice_type=payload.invoice_type,
        invoice_no=payload.invoice_no.strip(),
        invoice_code=payload.invoice_code.strip(),
        issue_date=payload.issue_date,
        period=period,
        buyer_name=payload.buyer_name.strip(),
        buyer_tax_no=_clean_tax_no(payload.buyer_tax_no),
        seller_name=payload.seller_name.strip(),
        seller_tax_no=_clean_tax_no(payload.seller_tax_no),
        amount_excl_tax=amt,
        tax_rate=to_rate(payload.tax_rate) if payload.tax_rate is not None else None,
        tax_amount=tax,
        total_amount=total,
        is_red_letter=total < ZERO_MONEY,
        remark=payload.remark.strip(),
        title_check_status=check_status,
        title_check_message=check_msg,
        file_format=InvoiceFileFormat.MANUAL.value,
        file_size=0,
        status=InvoiceStatus.PENDING.value,
        suggested_account_code=suggested_code,
        suggested_account_reason=("手工指定科目" if payload.suggested_account_code else rec.reason),
        suggested_confidence=(
            Decimal("1.000000") if payload.suggested_account_code else rec.confidence
        ),
        aux_type=aux_type,
        aux_item_id=aux_item_id,
        parsed_payload={"source": "manual"},
        uploaded_by=actor_user_id,
    )
    for idx, ln in enumerate(norm_items, start=1):
        inv.items.append(
            InvoiceItem(
                tenant_id=book.tenant_id,
                book_id=book.id,
                line_no=idx,
                goods_name=ln.goods_name,
                specification=ln.specification,
                unit=ln.unit,
                quantity=to_quantity(ln.quantity) if ln.quantity is not None else None,
                unit_price=to_rate(ln.unit_price) if ln.unit_price is not None else None,
                amount=ln.amount,
                tax_rate=ln.tax_rate,
                tax_amount=ln.tax_amount,
            )
        )
    db.add(inv)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="INVOICE_CREATED_MANUAL",
        entity_type="INVOICE",
        entity_id=inv.id,
        after_data={"invoice_no": inv.invoice_no, "total_amount": _fmt(inv.total_amount)},
        ip_address=ip_address,
    )
    return await build_invoice_detail(db, inv)


async def list_invoices(
    db: AsyncSession,
    *,
    book: Book,
    direction: str | None = None,
    status: str | None = None,
    title_check_status: str | None = None,
    period: str | None = None,
    keyword: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> InvoiceListPageResponse:
    filters = [Invoice.book_id == book.id]
    if direction:
        filters.append(Invoice.direction == direction)
    if status:
        filters.append(Invoice.status == status)
    if title_check_status:
        filters.append(Invoice.title_check_status == title_check_status)
    if period:
        filters.append(Invoice.period == period)
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        filters.append(
            or_(
                Invoice.invoice_no.ilike(kw),
                Invoice.buyer_name.ilike(kw),
                Invoice.seller_name.ilike(kw),
                Invoice.buyer_tax_no.ilike(kw),
                Invoice.seller_tax_no.ilike(kw),
            )
        )

    agg = (
        await db.execute(
            select(
                func.count(Invoice.id),
                func.coalesce(func.sum(Invoice.amount_excl_tax), ZERO_MONEY),
                func.coalesce(func.sum(Invoice.tax_amount), ZERO_MONEY),
                func.coalesce(func.sum(Invoice.total_amount), ZERO_MONEY),
            ).where(*filters)
        )
    ).one()

    pending_cnt = int(
        (
            await db.execute(
                select(func.count(Invoice.id)).where(
                    *filters, Invoice.status == InvoiceStatus.PENDING.value
                )
            )
        ).scalar_one()
    )
    vouchered_cnt = int(
        (
            await db.execute(
                select(func.count(Invoice.id)).where(
                    *filters, Invoice.status == InvoiceStatus.VOUCHERED.value
                )
            )
        ).scalar_one()
    )
    mismatch_cnt = int(
        (
            await db.execute(
                select(func.count(Invoice.id)).where(
                    *filters,
                    Invoice.title_check_status == InvoiceTitleCheckStatus.MISMATCH.value,
                )
            )
        ).scalar_one()
    )

    rows = (
        await db.execute(
            select(Invoice)
            .where(*filters)
            .order_by(Invoice.issue_date.desc(), Invoice.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()

    voucher_map = await _load_voucher_display_map(
        db, {inv.voucher_id for inv in rows if inv.voucher_id is not None}
    )
    return InvoiceListPageResponse(
        total=int(agg[0]),
        limit=limit,
        offset=offset,
        sum_amount_excl_tax=_fmt(to_money(agg[1])),
        sum_tax_amount=_fmt(to_money(agg[2])),
        sum_total_amount=_fmt(to_money(agg[3])),
        pending_count=pending_cnt,
        vouchered_count=vouchered_cnt,
        mismatch_count=mismatch_cnt,
        items=[_to_summary(inv, voucher_map) for inv in rows],
    )


async def get_invoice_detail(
    db: AsyncSession, *, invoice_id: uuid.UUID
) -> InvoiceDetailResponse:
    inv = (
        await db.execute(select(Invoice).where(Invoice.id == invoice_id))
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundAppError("发票不存在或无权访问", error_code="INVOICE_NOT_FOUND")
    return await build_invoice_detail(db, inv)


async def update_invoice(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    invoice_id: uuid.UUID,
    payload: UpdateInvoiceRequest,
    ip_address: str | None = None,
) -> InvoiceDetailResponse:
    inv = (
        await db.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundAppError("发票不存在或无权访问", error_code="INVOICE_NOT_FOUND")
    if inv.status == InvoiceStatus.VOUCHERED.value:
        raise ConflictAppError("已生成凭证的发票不允许修改", error_code="INVOICE_ALREADY_VOUCHERED")

    await assert_not_locked(
        db, book_id=book.id, tx_date=inv.issue_date, period=inv.period, module="INVOICE"
    )

    if payload.direction is not None and payload.direction != inv.direction:
        direction, check_status, check_msg = verify_invoice_title(
            book,
            buyer_name=inv.buyer_name,
            buyer_tax_no=inv.buyer_tax_no,
            seller_name=inv.seller_name,
            seller_tax_no=inv.seller_tax_no,
            direction_hint=payload.direction,
        )
        inv.direction = direction
        inv.title_check_status = check_status
        inv.title_check_message = check_msg

    if payload.invoice_type is not None:
        inv.invoice_type = payload.invoice_type
    if payload.suggested_account_code is not None:
        if payload.suggested_account_code.strip():
            await _find_leaf_account_by_code(
                db, book_id=book.id, code=payload.suggested_account_code.strip()
            )
            inv.suggested_account_code = payload.suggested_account_code.strip()
            inv.suggested_account_reason = "人工确认/调整入账科目"
        else:
            inv.suggested_account_code = None
    if payload.aux_item_id is not None:
        expected_type = (
            payload.aux_type.strip() or None if payload.aux_type is not None else None
        )
        inv.aux_type, inv.aux_item_id = await validate_aux_item_in_book(
            db,
            book_id=book.id,
            aux_item_id=payload.aux_item_id,
            aux_type=expected_type,
        )
    elif payload.aux_type is not None:
        cleaned_type = payload.aux_type.strip() or None
        if cleaned_type is not None and inv.aux_item_id is not None:
            inv.aux_type, inv.aux_item_id = await validate_aux_item_in_book(
                db,
                book_id=book.id,
                aux_item_id=inv.aux_item_id,
                aux_type=cleaned_type,
            )
        else:
            inv.aux_type = cleaned_type
    if payload.remark is not None:
        inv.remark = payload.remark.strip()
    if payload.status is not None:
        inv.status = payload.status

    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="INVOICE_UPDATED",
        entity_type="INVOICE",
        entity_id=inv.id,
        after_data={
            "direction": inv.direction,
            "status": inv.status,
            "suggested_account_code": inv.suggested_account_code,
        },
        ip_address=ip_address,
    )
    return await build_invoice_detail(db, inv)


async def delete_invoice(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    invoice_id: uuid.UUID,
    ip_address: str | None = None,
) -> str | None:
    inv = (
        await db.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundAppError("发票不存在或无权访问", error_code="INVOICE_NOT_FOUND")
    if inv.status == InvoiceStatus.VOUCHERED.value:
        raise ConflictAppError(
            "该发票已生成记账凭证，请先删除草稿凭证或进行红字冲销",
            error_code="INVOICE_ALREADY_VOUCHERED",
        )
    await assert_not_locked(
        db, book_id=book.id, tx_date=inv.issue_date, period=inv.period, module="INVOICE"
    )
    storage_key = inv.storage_key
    inv_no = inv.invoice_no
    await db.delete(inv)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="INVOICE_DELETED",
        entity_type="INVOICE",
        entity_id=invoice_id,
        before_data={"invoice_no": inv_no},
        ip_address=ip_address,
    )
    return storage_key


async def download_invoice_file(
    db: AsyncSession, *, invoice_id: uuid.UUID
) -> tuple[Invoice, bytes, str]:
    inv = (
        await db.execute(select(Invoice).where(Invoice.id == invoice_id))
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundAppError("发票不存在或无权访问", error_code="INVOICE_NOT_FOUND")
    if not inv.storage_key:
        raise NotFoundAppError("该发票为手工录入，无关联电子原件", error_code="INVOICE_NO_ORIGINAL")
    data, ct = await get_object(inv.storage_key)
    return inv, data, inv.content_type or ct


async def generate_voucher_for_invoice(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    invoice_id: uuid.UUID,
    options: BatchGenerateInvoiceVouchersRequest,
    ip_address: str | None = None,
) -> str:
    """为单张待记账发票生成借贷严格平衡的记账凭证，并返回凭证号标签。"""
    inv = (
        await db.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundAppError("发票不存在或无权访问", error_code="INVOICE_NOT_FOUND")
    if inv.status == InvoiceStatus.VOUCHERED.value:
        raise ConflictAppError(
            f"发票 {inv.invoice_no} 已生成凭证，请勿重复生成",
            error_code="INVOICE_ALREADY_VOUCHERED",
        )
    if inv.status == InvoiceStatus.VOIDED.value:
        raise ConflictAppError(
            f"发票 {inv.invoice_no} 已作废，不可生成凭证",
            error_code="INVOICE_VOIDED",
        )
    if (
        inv.title_check_status == InvoiceTitleCheckStatus.MISMATCH.value
        and not options.allow_title_mismatch
    ):
        raise ValidationAppError(
            f"发票 {inv.invoice_no} 抬头/税号校验未通过：{inv.title_check_message}",
            error_code="INVOICE_TITLE_MISMATCH",
        )

    target_period = options.override_period or inv.period
    if target_period == inv.period:
        voucher_date = inv.issue_date
    else:
        _, last_day = period_date_bounds(target_period)
        voucher_date = date(last_day.year, last_day.month, last_day.day)

    await assert_not_locked(
        db, book_id=book.id, tx_date=voucher_date, period=target_period, module="INVOICE"
    )

    is_ent = book.accounting_standard == "ENTERPRISE"
    is_red = inv.total_amount < ZERO_MONEY
    abs_total = to_money(abs(inv.total_amount))
    abs_excl = to_money(abs(inv.amount_excl_tax))
    abs_tax = to_money(abs(inv.tax_amount))
    if abs_total <= ZERO_MONEY:
        raise ValidationAppError(
            f"发票 {inv.invoice_no} 价税合计为 0，无法生成凭证",
            error_code="INVOICE_ZERO_AMOUNT",
        )

    default_main_code = (
        ("6001" if is_ent else "5001")
        if inv.direction == InvoiceDirection.OUTPUT.value
        else ("660219" if is_ent else "560219")
    )
    main_code = (inv.suggested_account_code or default_main_code).strip()
    main_acct = await _find_leaf_account_by_code(db, book_id=book.id, code=main_code)

    lines: list[VoucherLineInput] = []
    label_prefix = "红字冲回" if is_red else ""

    if inv.direction == InvoiceDirection.OUTPUT.value:
        party_code = options.bank_account_code if options.settlement_mode == "BANK" else "1122"
        party_acct = await _find_leaf_account_by_code(db, book_id=book.id, code=party_code)
        party_aux = await resolve_aux_for_account(
            db,
            book=book,
            account=party_acct,
            preferred_aux_type=inv.aux_type,
            preferred_aux_item_id=inv.aux_item_id,
            counterparty_name=inv.buyer_name,
            counterparty_tax_no=inv.buyer_tax_no,
            party_hint=AuxType.CUSTOMER.value,
            auto_create_aux=options.auto_create_aux,
        )
        main_aux = await resolve_aux_for_account(
            db,
            book=book,
            account=main_acct,
            preferred_aux_type=inv.aux_type,
            preferred_aux_item_id=inv.aux_item_id,
            counterparty_name=inv.buyer_name,
            counterparty_tax_no=inv.buyer_tax_no,
            party_hint=AuxType.CUSTOMER.value,
            auto_create_aux=options.auto_create_aux,
        )
        summary = f"{label_prefix}销项开票 {inv.buyer_name or '客户'} {inv.invoice_no}"

        # 正常销项：借 应收/银行 total，贷 收入 excl_tax，贷 销项税/简易计税 tax；红字反向
        if not is_red:
            lines.append(
                VoucherLineInput(
                    account_id=party_acct.id,
                    summary=summary,
                    debit_amount=abs_total,
                    credit_amount=ZERO_MONEY,
                    aux_items=party_aux,
                )
            )
            if abs_excl > ZERO_MONEY:
                lines.append(
                    VoucherLineInput(
                        account_id=main_acct.id,
                        summary=summary,
                        debit_amount=ZERO_MONEY,
                        credit_amount=abs_excl,
                        aux_items=main_aux,
                    )
                )
            if abs_tax > ZERO_MONEY:
                tax_code = "22210105" if book.taxpayer_type == "GENERAL" else "222115"
                tax_acct = await _find_leaf_account_by_code(db, book_id=book.id, code=tax_code)
                lines.append(
                    VoucherLineInput(
                        account_id=tax_acct.id,
                        summary=f"{summary}（税额）",
                        debit_amount=ZERO_MONEY,
                        credit_amount=abs_tax,
                    )
                )
        else:
            if abs_excl > ZERO_MONEY:
                lines.append(
                    VoucherLineInput(
                        account_id=main_acct.id,
                        summary=summary,
                        debit_amount=abs_excl,
                        credit_amount=ZERO_MONEY,
                        aux_items=main_aux,
                    )
                )
            if abs_tax > ZERO_MONEY:
                tax_code = "22210105" if book.taxpayer_type == "GENERAL" else "222115"
                tax_acct = await _find_leaf_account_by_code(db, book_id=book.id, code=tax_code)
                lines.append(
                    VoucherLineInput(
                        account_id=tax_acct.id,
                        summary=f"{summary}（红字税额）",
                        debit_amount=abs_tax,
                        credit_amount=ZERO_MONEY,
                    )
                )
            lines.append(
                VoucherLineInput(
                    account_id=party_acct.id,
                    summary=summary,
                    debit_amount=ZERO_MONEY,
                    credit_amount=abs_total,
                    aux_items=party_aux,
                )
            )
    else:
        # 进项发票：仅一般纳税人 + 专票拆分 22210101 进项税额
        deductible = (
            book.taxpayer_type == "GENERAL"
            and inv.invoice_type
            in (InvoiceType.VAT_SPECIAL.value, InvoiceType.DIGITAL_SPECIAL.value)
            and abs_tax > ZERO_MONEY
        )
        party_code = options.bank_account_code if options.settlement_mode == "BANK" else "2202"
        party_acct = await _find_leaf_account_by_code(db, book_id=book.id, code=party_code)
        party_aux = await resolve_aux_for_account(
            db,
            book=book,
            account=party_acct,
            preferred_aux_type=inv.aux_type,
            preferred_aux_item_id=inv.aux_item_id,
            counterparty_name=inv.seller_name,
            counterparty_tax_no=inv.seller_tax_no,
            party_hint=AuxType.SUPPLIER.value,
            auto_create_aux=options.auto_create_aux,
        )
        main_aux = await resolve_aux_for_account(
            db,
            book=book,
            account=main_acct,
            preferred_aux_type=inv.aux_type,
            preferred_aux_item_id=inv.aux_item_id,
            counterparty_name=inv.seller_name,
            counterparty_tax_no=inv.seller_tax_no,
            party_hint=AuxType.SUPPLIER.value,
            auto_create_aux=options.auto_create_aux,
        )
        summary = f"{label_prefix}进项入账 {inv.seller_name or '供应商'} {inv.invoice_no}"
        cost_amount = abs_excl if deductible else abs_total

        if not is_red:
            if cost_amount > ZERO_MONEY:
                lines.append(
                    VoucherLineInput(
                        account_id=main_acct.id,
                        summary=summary,
                        debit_amount=cost_amount,
                        credit_amount=ZERO_MONEY,
                        aux_items=main_aux,
                    )
                )
            if deductible:
                vat_in_acct = await _find_leaf_account_by_code(db, book_id=book.id, code="22210101")
                lines.append(
                    VoucherLineInput(
                        account_id=vat_in_acct.id,
                        summary=f"{summary}（进项税额）",
                        debit_amount=abs_tax,
                        credit_amount=ZERO_MONEY,
                    )
                )
            lines.append(
                VoucherLineInput(
                    account_id=party_acct.id,
                    summary=summary,
                    debit_amount=ZERO_MONEY,
                    credit_amount=abs_total,
                    aux_items=party_aux,
                )
            )
        else:
            lines.append(
                VoucherLineInput(
                    account_id=party_acct.id,
                    summary=summary,
                    debit_amount=abs_total,
                    credit_amount=ZERO_MONEY,
                    aux_items=party_aux,
                )
            )
            if cost_amount > ZERO_MONEY:
                lines.append(
                    VoucherLineInput(
                        account_id=main_acct.id,
                        summary=summary,
                        debit_amount=ZERO_MONEY,
                        credit_amount=cost_amount,
                        aux_items=main_aux,
                    )
                )
            if deductible:
                vat_in_acct = await _find_leaf_account_by_code(db, book_id=book.id, code="22210101")
                lines.append(
                    VoucherLineInput(
                        account_id=vat_in_acct.id,
                        summary=f"{summary}（红字进项转出）",
                        debit_amount=ZERO_MONEY,
                        credit_amount=abs_tax,
                    )
                )

    voucher = await create_voucher_draft(
        db,
        book=book,
        actor_user_id=actor_user_id,
        payload=CreateVoucherRequest(
            period=target_period,
            voucher_word=options.voucher_word,
            voucher_date=voucher_date,
            summary=summary,
            attachment_count=1 if inv.storage_key else 0,
            lines=lines,
        ),
        source_type=VoucherSourceType.INVOICE.value,
        source_id=inv.id,
        ip_address=ip_address,
    )

    if options.auto_post:
        await approve_voucher(
            db, book=book, actor_user_id=actor_user_id, voucher_id=voucher.id, ip_address=ip_address
        )
        voucher = await post_voucher(
            db, book=book, actor_user_id=actor_user_id, voucher_id=voucher.id, ip_address=ip_address
        )

    inv.voucher_id = voucher.id
    inv.status = InvoiceStatus.VOUCHERED.value
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="INVOICE_VOUCHER_GENERATED",
        entity_type="INVOICE",
        entity_id=inv.id,
        after_data={
            "invoice_no": inv.invoice_no,
            "voucher_id": str(voucher.id),
            "voucher_no": voucher.voucher_no_display,
            "auto_post": options.auto_post,
        },
        ip_address=ip_address,
    )
    return voucher.voucher_no_display
