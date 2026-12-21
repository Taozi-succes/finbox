"""数电票解析中心 HTTP 路由。"""

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.batch import BatchActionResult, run_batch_action
from finbox.core.database import get_db
from finbox.core.features import ensure_feature
from finbox.core.idempotency import execute_idempotent
from finbox.core.responses import ApiResponse, ForbiddenAppError, get_request_id, ok
from finbox.core.storage import delete_object
from finbox.modules.auth.deps import AuthContext, get_book_context, require_book_roles
from finbox.modules.invoice.adapters import get_adapter_status
from finbox.modules.invoice.schemas import (
    AdapterStatusResponse,
    BatchGenerateInvoiceVouchersRequest,
    CreateManualInvoiceRequest,
    InvoiceBatchUploadResponse,
    InvoiceDetailResponse,
    InvoiceListPageResponse,
    UpdateInvoiceRequest,
)
from finbox.modules.invoice.service import (
    batch_upload_invoices,
    create_manual_invoice,
    delete_invoice,
    download_invoice_file,
    generate_voucher_for_invoice,
    get_invoice_detail,
    list_invoices,
    update_invoice,
)

invoice_router = APIRouter(prefix="/books/{book_id}", tags=["数电票解析中心"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@invoice_router.get(
    "/invoices/adapters",
    response_model=ApiResponse[AdapterStatusResponse],
    summary="查询 OCR 与 AI 智能科目推荐适配器状态",
)
async def invoice_adapters_route(
    ctx: AuthContext = Depends(get_book_context),
) -> ApiResponse[AdapterStatusResponse]:
    ensure_feature(ctx.tenant, "EINVOICE_PARSE")
    return ok(AdapterStatusResponse(**get_adapter_status()))


@invoice_router.get(
    "/invoices",
    response_model=ApiResponse[InvoiceListPageResponse],
    summary="分页查询数电票进项/销项台账",
)
async def list_invoices_route(
    direction: str | None = Query(default=None),
    status: str | None = Query(default=None),
    title_check_status: str | None = Query(default=None),
    period: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[InvoiceListPageResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "EINVOICE_PARSE")
    return ok(
        await list_invoices(
            db,
            book=ctx.book,
            direction=direction,
            status=status,
            title_check_status=title_check_status,
            period=period,
            keyword=keyword,
            limit=limit,
            offset=offset,
        )
    )


@invoice_router.post(
    "/invoices/upload",
    response_model=ApiResponse[InvoiceBatchUploadResponse],
    summary="批量上传并解析数电票（XML / PDF / OFD，双重防重与抬头核验）",
)
async def upload_invoices_route(
    request: Request,
    files: list[UploadFile] = File(...),
    direction: str = Form(default="AUTO"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[InvoiceBatchUploadResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "EINVOICE_PARSE")
    payload_files: list[tuple[str, str, bytes]] = []
    for upload in files:
        data = await upload.read()
        payload_files.append(
            (
                upload.filename or "invoice.xml",
                upload.content_type or "application/octet-stream",
                data,
            )
        )
    result = await batch_upload_invoices(
        db,
        tenant=ctx.tenant,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        files=payload_files,
        direction_hint=direction if direction in ("AUTO", "INPUT", "OUTPUT") else "AUTO",
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(result, message=f"解析完成：成功 {result.succeeded}，失败 {result.failed}")


@invoice_router.post(
    "/invoices/manual",
    status_code=201,
    summary="手工登记发票（支持 Idempotency-Key）",
)
async def create_manual_invoice_route(
    payload: CreateManualInvoiceRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "EINVOICE_PARSE")
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await create_manual_invoice(
            db, book=ctx.book, actor_user_id=ctx.user.id, payload=payload, ip_address=ip
        )
        return 201, {
            "code": "OK",
            "message": "发票已登记",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/invoices/manual",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@invoice_router.post(
    "/invoices/batch-generate-vouchers",
    summary="一键批量生成平衡记账凭证（SAVEPOINT 隔离逐条失败报告）",
)
async def batch_generate_invoice_vouchers_route(
    payload: BatchGenerateInvoiceVouchersRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "EINVOICE_PARSE")
    if payload.auto_post and ctx.role not in {"OWNER", "ADMIN", "CHIEF_ACCOUNTANT"}:
        raise ForbiddenAppError(
            "仅主管会计及以上角色允许启用自动审核过账", error_code="ROLE_FORBIDDEN"
        )
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        async def _one(inv_id: uuid.UUID) -> str:
            return await generate_voucher_for_invoice(
                db,
                book=ctx.book,
                actor_user_id=ctx.user.id,
                invoice_id=inv_id,
                options=payload,
                ip_address=ip,
            )

        res: BatchActionResult = await run_batch_action(
            db, action="INVOICE_BATCH_VOUCHER", item_ids=payload.invoice_ids, handler=_one
        )
        return 200, {
            "code": "OK",
            "message": f"批量生凭证完成：成功 {res.succeeded}，失败 {res.failed}",
            "data": res.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/invoices/batch-generate-vouchers",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@invoice_router.get(
    "/invoices/{invoice_id}",
    response_model=ApiResponse[InvoiceDetailResponse],
    summary="查询单张发票详情（含明细行与关联凭证）",
)
async def get_invoice_route(
    invoice_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[InvoiceDetailResponse]:
    ensure_feature(ctx.tenant, "EINVOICE_PARSE")
    return ok(await get_invoice_detail(db, invoice_id=invoice_id))


@invoice_router.put(
    "/invoices/{invoice_id}",
    response_model=ApiResponse[InvoiceDetailResponse],
    summary="更新待记账发票方向、推荐科目或状态",
)
async def update_invoice_route(
    invoice_id: uuid.UUID,
    payload: UpdateInvoiceRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[InvoiceDetailResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "EINVOICE_PARSE")
    detail = await update_invoice(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        invoice_id=invoice_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="发票信息已更新")


@invoice_router.delete(
    "/invoices/{invoice_id}",
    response_model=ApiResponse[dict[str, bool]],
    summary="删除未生成凭证的发票及原件",
)
async def delete_invoice_route(
    invoice_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "EINVOICE_PARSE")
    storage_key = await delete_invoice(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        invoice_id=invoice_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    if storage_key:
        await delete_object(storage_key)
    return ok({"deleted": True}, message="发票已删除")


@invoice_router.get(
    "/invoices/{invoice_id}/original",
    summary="下载发票电子原件（XML / PDF / OFD）",
)
async def download_invoice_original_route(
    invoice_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    ensure_feature(ctx.tenant, "EINVOICE_PARSE")
    inv, content, ct = await download_invoice_file(db, invoice_id=invoice_id)
    fname = quote(inv.file_name or f"{inv.invoice_no}.{inv.file_format.lower()}")
    return Response(
        content=content,
        media_type=ct,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{fname}"},
    )
