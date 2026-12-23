"""记账凭证、批量审核过账、附件、套打、期末结转与独立锁账 HTTP 路由。"""

import uuid
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Header, Path, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.batch import BatchActionResult, run_batch_action
from finbox.core.database import get_db
from finbox.core.idempotency import execute_idempotent
from finbox.core.responses import ApiResponse, get_request_id, ok
from finbox.modules.auth.deps import AuthContext, get_book_context, require_book_roles
from finbox.modules.ledger.balance_service import get_period_balances
from finbox.modules.ledger.closing_service import (
    close_period,
    get_month_end_checklist,
    list_fiscal_periods,
    preview_period_closing,
    reopen_period,
)
from finbox.modules.ledger.locks_service import create_lock, list_locks, unlock_lock
from finbox.modules.ledger.printing import html_to_pdf_bytes, render_vouchers_html
from finbox.modules.ledger.schemas import (
    BatchPrintRequest,
    BatchVoucherActionRequest,
    ClosePeriodRequest,
    ClosePeriodResponse,
    ClosingPreviewResponse,
    CreateTransactionLockRequest,
    CreateVoucherRequest,
    FiscalPeriodResponse,
    MonthEndChecklistResponse,
    PeriodBalancesResponse,
    RenumberResponse,
    RenumberVouchersRequest,
    ReopenPeriodRequest,
    ReopenPeriodResponse,
    ReverseVoucherRequest,
    SummarySuggestionItem,
    TransactionLockResponse,
    UnlockTransactionLockRequest,
    UpdateVoucherRequest,
    VoucherAttachmentResponse,
    VoucherDetailResponse,
    VoucherListPageResponse,
)
from finbox.modules.ledger.voucher_service import (
    approve_voucher,
    cleanup_storage_keys,
    create_voucher_draft,
    delete_attachment,
    delete_voucher_draft,
    download_attachment,
    get_voucher_detail,
    list_attachments,
    list_summary_suggestions,
    list_vouchers,
    load_user_names,
    post_voucher,
    renumber_vouchers,
    reverse_voucher,
    unapprove_voucher,
    update_voucher_draft,
    upload_attachment,
)

ledger_router = APIRouter(prefix="/books/{book_id}", tags=["总账、凭证与期末结转"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ---------------- 凭证列表与摘要记忆 ----------------


@ledger_router.get(
    "/vouchers",
    response_model=ApiResponse[VoucherListPageResponse],
    summary="分页查询记账凭证列表",
)
async def list_vouchers_route(
    period: str | None = Query(default=None),
    status: str | None = Query(default=None),
    voucher_word: str | None = Query(default=None),
    source_type: str | None = Query(default=None),
    is_reversed: bool | None = Query(default=None),
    keyword: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[VoucherListPageResponse]:
    assert ctx.book is not None
    return ok(
        await list_vouchers(
            db,
            book=ctx.book,
            period=period,
            status=status,
            voucher_word=voucher_word,
            source_type=source_type,
            is_reversed=is_reversed,
            keyword=keyword,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )
    )


@ledger_router.get(
    "/vouchers/summaries",
    response_model=ApiResponse[list[SummarySuggestionItem]],
    summary="摘要记忆联想建议",
)
async def voucher_summaries_route(
    q: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SummarySuggestionItem]]:
    assert ctx.book is not None
    return ok(await list_summary_suggestions(db, book=ctx.book, q=q, limit=limit))


# ---------------- 批量审核 / 过账 / 断号整理 / 批量套打 ----------------


@ledger_router.post(
    "/vouchers/batch-approve",
    summary="批量审核凭证（SAVEPOINT 隔离逐条失败报告）",
)
async def batch_approve_route(
    payload: BatchVoucherActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        async def _one(vid: uuid.UUID) -> str:
            detail = await approve_voucher(
                db, book=ctx.book, actor_user_id=ctx.user.id, voucher_id=vid, ip_address=ip
            )
            return detail.voucher_no_display

        res: BatchActionResult = await run_batch_action(
            db, action="BATCH_APPROVE", item_ids=payload.voucher_ids, handler=_one
        )
        return 200, {
            "code": "OK",
            "message": f"批量审核完成：成功 {res.succeeded}，失败 {res.failed}",
            "data": res.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/vouchers/batch-approve",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@ledger_router.post(
    "/vouchers/batch-post",
    summary="批量过账凭证（SAVEPOINT 隔离逐条失败报告）",
)
async def batch_post_route(
    payload: BatchVoucherActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        async def _one(vid: uuid.UUID) -> str:
            detail = await post_voucher(
                db, book=ctx.book, actor_user_id=ctx.user.id, voucher_id=vid, ip_address=ip
            )
            return detail.voucher_no_display

        res: BatchActionResult = await run_batch_action(
            db, action="BATCH_POST", item_ids=payload.voucher_ids, handler=_one
        )
        return 200, {
            "code": "OK",
            "message": f"批量过账完成：成功 {res.succeeded}，失败 {res.failed}",
            "data": res.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/vouchers/batch-post",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@ledger_router.post(
    "/vouchers/renumber",
    response_model=ApiResponse[RenumberResponse],
    summary="凭证断号整理（两阶段重排）",
)
async def renumber_vouchers_route(
    payload: RenumberVouchersRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[RenumberResponse]:
    assert ctx.book is not None
    result = await renumber_vouchers(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(result, message=f"断号整理完成，共重排 {result.renumbered_count} 张凭证")


@ledger_router.post(
    "/vouchers/batch-print",
    summary="批量生成记账凭证套打 HTML / PDF",
)
async def batch_print_route(
    payload: BatchPrintRequest,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    assert ctx.book is not None
    details = []
    for vid in dict.fromkeys(payload.voucher_ids):
        details.append(await get_voucher_detail(db, voucher_id=vid))
    html_content = render_vouchers_html(ctx.book, details)
    if payload.format == "html":
        return HTMLResponse(content=html_content)
    pdf_bytes = await html_to_pdf_bytes(html_content)
    filename = quote(f"记账凭证批量套打_{len(details)}张.pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{filename}"},
    )


# ---------------- 单张凭证 CRUD 与生命周期 ----------------


@ledger_router.post(
    "/vouchers",
    status_code=201,
    summary="新建记账凭证草稿（支持 Idempotency-Key）",
)
async def create_voucher_route(
    payload: CreateVoucherRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await create_voucher_draft(
            db, book=ctx.book, actor_user_id=ctx.user.id, payload=payload, ip_address=ip
        )
        return 201, {
            "code": "OK",
            "message": "凭证草稿已保存",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/vouchers",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@ledger_router.get(
    "/vouchers/{voucher_id}",
    response_model=ApiResponse[VoucherDetailResponse],
    summary="获取单张记账凭证详情（含分录与附件）",
)
async def get_voucher_route(
    voucher_id: uuid.UUID,
    _ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[VoucherDetailResponse]:
    return ok(await get_voucher_detail(db, voucher_id=voucher_id))


@ledger_router.put(
    "/vouchers/{voucher_id}",
    response_model=ApiResponse[VoucherDetailResponse],
    summary="修改草稿记账凭证（已过账不可修改）",
)
async def update_voucher_route(
    voucher_id: uuid.UUID,
    payload: UpdateVoucherRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[VoucherDetailResponse]:
    assert ctx.book is not None
    detail = await update_voucher_draft(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        voucher_id=voucher_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="凭证草稿已更新")


@ledger_router.delete(
    "/vouchers/{voucher_id}",
    response_model=ApiResponse[dict[str, bool]],
    summary="删除草稿记账凭证（已过账不可删除）",
)
async def delete_voucher_route(
    voucher_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    assert ctx.book is not None
    storage_keys = await delete_voucher_draft(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        voucher_id=voucher_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    if storage_keys:
        await cleanup_storage_keys(storage_keys)
    return ok({"deleted": True}, message="凭证草稿已删除")


@ledger_router.post(
    "/vouchers/{voucher_id}/approve",
    response_model=ApiResponse[VoucherDetailResponse],
    summary="审核凭证",
)
async def approve_voucher_route(
    voucher_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[VoucherDetailResponse]:
    assert ctx.book is not None
    detail = await approve_voucher(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        voucher_id=voucher_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="凭证已审核")


@ledger_router.post(
    "/vouchers/{voucher_id}/unapprove",
    response_model=ApiResponse[VoucherDetailResponse],
    summary="反审核凭证（仅限未过账）",
)
async def unapprove_voucher_route(
    voucher_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[VoucherDetailResponse]:
    assert ctx.book is not None
    detail = await unapprove_voucher(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        voucher_id=voucher_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="凭证已反审核退回草稿")


@ledger_router.post(
    "/vouchers/{voucher_id}/post",
    summary="原子过账凭证并更新期间余额（支持 Idempotency-Key）",
)
async def post_voucher_route(
    voucher_id: uuid.UUID,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await post_voucher(
            db, book=ctx.book, actor_user_id=ctx.user.id, voucher_id=voucher_id, ip_address=ip
        )
        return 200, {
            "code": "OK",
            "message": "凭证已过账",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/vouchers/{voucher_id}/post",
        payload={"voucher_id": str(voucher_id)},
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@ledger_router.post(
    "/vouchers/{voucher_id}/reverse",
    status_code=201,
    summary="红字冲销已过账凭证（支持 Idempotency-Key）",
)
async def reverse_voucher_route(
    voucher_id: uuid.UUID,
    payload: ReverseVoucherRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await reverse_voucher(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            voucher_id=voucher_id,
            payload=payload,
            ip_address=ip,
        )
        return 201, {
            "code": "OK",
            "message": "已生成红字冲销凭证",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/vouchers/{voucher_id}/reverse",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@ledger_router.get(
    "/vouchers/{voucher_id}/print",
    summary="单张记账凭证套打 HTML / PDF",
)
async def print_voucher_route(
    voucher_id: uuid.UUID,
    format: str = Query(default="pdf", pattern="^(pdf|html)$"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    assert ctx.book is not None
    detail = await get_voucher_detail(db, voucher_id=voucher_id)
    html_content = render_vouchers_html(ctx.book, [detail])
    if format == "html":
        return HTMLResponse(content=html_content)
    pdf_bytes = await html_to_pdf_bytes(html_content)
    filename = quote(f"{detail.period}_{detail.voucher_no_display}.pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{filename}"},
    )


# ---------------- 凭证附件 ----------------


@ledger_router.get(
    "/vouchers/{voucher_id}/attachments",
    response_model=ApiResponse[list[VoucherAttachmentResponse]],
    summary="列出凭证附件",
)
async def list_attachments_route(
    voucher_id: uuid.UUID,
    _ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[VoucherAttachmentResponse]]:
    return ok(await list_attachments(db, voucher_id=voucher_id))


@ledger_router.post(
    "/vouchers/{voucher_id}/attachments",
    status_code=201,
    response_model=ApiResponse[VoucherAttachmentResponse],
    summary="上传凭证附件至 SeaweedFS S3（仅草稿）",
)
async def upload_attachment_route(
    voucher_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[VoucherAttachmentResponse]:
    assert ctx.book is not None
    data = await file.read()
    att = await upload_attachment(
        db,
        tenant=ctx.tenant,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        voucher_id=voucher_id,
        file_name=file.filename or "attachment",
        content_type=file.content_type or "application/octet-stream",
        data=data,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(att, message="附件上传成功")


@ledger_router.get(
    "/vouchers/{voucher_id}/attachments/{attachment_id}/download",
    summary="下载凭证附件原件",
)
async def download_attachment_route(
    voucher_id: uuid.UUID,
    attachment_id: uuid.UUID,
    _ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    att, content, content_type = await download_attachment(
        db, voucher_id=voucher_id, attachment_id=attachment_id
    )
    filename = quote(att.file_name)
    return Response(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@ledger_router.delete(
    "/vouchers/{voucher_id}/attachments/{attachment_id}",
    response_model=ApiResponse[dict[str, bool]],
    summary="删除草稿凭证附件",
)
async def delete_attachment_route(
    voucher_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    assert ctx.book is not None
    storage_key = await delete_attachment(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        voucher_id=voucher_id,
        attachment_id=attachment_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    await cleanup_storage_keys([storage_key])
    return ok({"deleted": True}, message="附件已删除")


# ---------------- 会计期间、余额检查与期末结转 ----------------


@ledger_router.get(
    "/periods",
    response_model=ApiResponse[list[FiscalPeriodResponse]],
    summary="获取账套全部会计期间及凭证统计",
)
async def list_periods_route(
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[FiscalPeriodResponse]]:
    assert ctx.book is not None
    return ok(await list_fiscal_periods(db, book=ctx.book))


@ledger_router.get(
    "/periods/{period}/balances",
    response_model=ApiResponse[PeriodBalancesResponse],
    summary="查询指定会计期间的科目余额汇总（含可选辅助明细）",
)
async def period_balances_route(
    period: str = Path(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
    include_aux: bool = Query(default=False),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PeriodBalancesResponse]:
    assert ctx.book is not None
    return ok(await get_period_balances(db, book=ctx.book, period=period, include_aux=include_aux))


@ledger_router.get(
    "/periods/{period}/closing-preview",
    response_model=ApiResponse[ClosingPreviewResponse],
    summary="期末结转前置体检与损益结转预览",
)
async def closing_preview_route(
    period: str = Path(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ClosingPreviewResponse]:
    assert ctx.book is not None
    return ok(await preview_period_closing(db, book=ctx.book, period=period))


@ledger_router.get(
    "/periods/{period}/month-end-checklist",
    response_model=ApiResponse[MonthEndChecklistResponse],
    summary="月底 5 分钟一键月结向导五步进度汇总",
)
async def month_end_checklist_route(
    period: str = Path(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[MonthEndChecklistResponse]:
    assert ctx.book is not None
    data = await get_month_end_checklist(db, book=ctx.book, period=period)
    await db.commit()
    return ok(data)


@ledger_router.post(
    "/periods/{period}/close",
    summary="执行期末结账（分布式锁保护，含年末结转与下期滚存）",
)
async def close_period_route(
    payload: ClosePeriodRequest,
    request: Request,
    period: str = Path(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        res: ClosePeriodResponse = await close_period(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            period=period,
            note=payload.note,
            ip_address=ip,
        )
        return 200, {
            "code": "OK",
            "message": f"期间 {period} 已完成结账并切换至 {res.next_period}",
            "data": res.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/periods/{period}/close",
        payload={"period": period, **payload.model_dump(mode="json")},
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@ledger_router.post(
    "/periods/{period}/reopen",
    response_model=ApiResponse[ReopenPeriodResponse],
    summary="反结账回退至上一期间（分布式锁保护）",
)
async def reopen_period_route(
    payload: ReopenPeriodRequest,
    request: Request,
    period: str = Path(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ReopenPeriodResponse]:
    assert ctx.book is not None
    res = await reopen_period(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        period=period,
        reason=payload.reason,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(res, message=f"已反结账回退至期间 {period}")


# ---------------- 独立模块与税期锁账（TransactionsLocking） ----------------


@ledger_router.get(
    "/locks",
    response_model=ApiResponse[list[TransactionLockResponse]],
    summary="查询模块与税期锁账记录",
)
async def list_locks_route(
    active_only: bool = Query(default=False),
    _ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[TransactionLockResponse]]:
    rows = await list_locks(db, active_only=active_only)
    user_ids = {
        uid for r in rows for uid in (r.locked_by, r.unlocked_by) if uid is not None
    }
    names = await load_user_names(db, user_ids)
    return ok(
        [
            TransactionLockResponse(
                id=r.id,
                module=r.module,
                lock_date=r.lock_date,
                lock_period=r.lock_period,
                reason=r.reason,
                is_active=r.is_active,
                locked_by=r.locked_by,
                locked_by_name=names.get(r.locked_by) if r.locked_by else None,
                locked_at=r.locked_at,
                unlocked_by=r.unlocked_by,
                unlocked_by_name=names.get(r.unlocked_by) if r.unlocked_by else None,
                unlocked_at=r.unlocked_at,
                unlock_reason=r.unlock_reason,
            )
            for r in rows
        ]
    )


@ledger_router.post(
    "/locks",
    status_code=201,
    response_model=ApiResponse[TransactionLockResponse],
    summary="创建模块或税期锁账",
)
async def create_lock_route(
    payload: CreateTransactionLockRequest,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TransactionLockResponse]:
    assert ctx.book is not None
    lock = await create_lock(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    names = await load_user_names(db, {ctx.user.id})
    return ok(
        TransactionLockResponse(
            id=lock.id,
            module=lock.module,
            lock_date=lock.lock_date,
            lock_period=lock.lock_period,
            reason=lock.reason,
            is_active=lock.is_active,
            locked_by=lock.locked_by,
            locked_by_name=names.get(ctx.user.id),
            locked_at=lock.locked_at,
            unlocked_by=lock.unlocked_by,
            unlocked_by_name=None,
            unlocked_at=lock.unlocked_at,
            unlock_reason=lock.unlock_reason,
        ),
        message="锁账规则已生效",
    )


@ledger_router.post(
    "/locks/{lock_id}/unlock",
    response_model=ApiResponse[TransactionLockResponse],
    summary="解除模块或税期锁账",
)
async def unlock_lock_route(
    lock_id: uuid.UUID,
    payload: UnlockTransactionLockRequest,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TransactionLockResponse]:
    assert ctx.book is not None
    lock = await unlock_lock(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        lock_id=lock_id,
        unlock_reason=payload.unlock_reason,
        ip_address=_client_ip(request),
    )
    await db.commit()
    user_ids = {uid for uid in (lock.locked_by, lock.unlocked_by) if uid is not None}
    names = await load_user_names(db, user_ids)
    return ok(
        TransactionLockResponse(
            id=lock.id,
            module=lock.module,
            lock_date=lock.lock_date,
            lock_period=lock.lock_period,
            reason=lock.reason,
            is_active=lock.is_active,
            locked_by=lock.locked_by,
            locked_by_name=names.get(lock.locked_by) if lock.locked_by else None,
            locked_at=lock.locked_at,
            unlocked_by=lock.unlocked_by,
            unlocked_by_name=names.get(lock.unlocked_by) if lock.unlocked_by else None,
            unlocked_at=lock.unlocked_at,
            unlock_reason=lock.unlock_reason,
        ),
        message="锁账已解除",
    )
