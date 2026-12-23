"""轻量业务合同、AI 提条款、原件归档、印花税联动与核销 HTTP 路由。"""

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Header, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.config import get_settings
from finbox.core.database import get_db
from finbox.core.idempotency import execute_idempotent
from finbox.core.responses import ApiResponse, ValidationAppError, get_request_id, ok
from finbox.core.storage import delete_object
from finbox.modules.auth.deps import AuthContext, get_book_context, require_book_roles
from finbox.modules.contract.exporter import build_contract_statement_excel
from finbox.modules.contract.extractor import extract_contract_terms
from finbox.modules.contract.schemas import (
    ContractCandidatesResponse,
    ContractDetailResponse,
    ContractExtractResponse,
    ContractListResponse,
    CreateContractRequest,
    LinkContractInvoiceRequest,
    LinkContractPaymentRequest,
    RecordContractStampDutyRequest,
    UpdateContractRequest,
)
from finbox.modules.contract.service import (
    create_contract,
    delete_contract,
    download_contract_file,
    get_contract_detail,
    link_contract_invoice,
    link_contract_payment,
    list_contract_candidates,
    list_contracts,
    record_stamp_duty_for_contract,
    unlink_contract_invoice,
    unlink_contract_payment,
    update_contract,
    upload_contract_file,
)

contract_router = APIRouter(prefix="/books/{book_id}", tags=["业务合同与核销"])

_EDIT_ROLES = ("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
_TAX_ROLES = ("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@contract_router.get(
    "/contracts",
    response_model=ApiResponse[ContractListResponse],
    summary="查询业务合同台账、应收应付进度与小规模季 30 万免税预警",
)
async def list_contracts_route(
    direction: str | None = Query(default=None),
    status: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContractListResponse]:
    assert ctx.book is not None
    return ok(
        await list_contracts(
            db, book=ctx.book, direction=direction, status=status, keyword=keyword
        )
    )


@contract_router.post(
    "/contracts/extract",
    response_model=ApiResponse[ContractExtractResponse],
    summary="上传合同原件（PDF/DOCX/TXT）提取条款草稿（不直接落库）",
)
async def extract_contract_route(
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(require_book_roles(*_EDIT_ROLES)),
) -> ApiResponse[ContractExtractResponse]:
    assert ctx.book is not None
    settings = get_settings()
    data = await file.read()
    if not data:
        raise ValidationAppError("上传文件为空", error_code="EMPTY_FILE")
    if len(data) > settings.max_attachment_size_bytes:
        raise ValidationAppError("合同文件超过 20MB 限制", error_code="FILE_TOO_LARGE")
    res = await extract_contract_terms(
        file.filename or "contract.pdf",
        data,
        book_name=ctx.book.name,
        taxpayer_type=ctx.book.taxpayer_type,
    )
    return ok(ContractExtractResponse.model_validate(res))


@contract_router.post(
    "/contracts",
    status_code=201,
    summary="创建业务合同（支持分期计划、印花税联动与 Idempotency-Key）",
)
async def create_contract_route(
    payload: CreateContractRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_book_roles(*_EDIT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await create_contract(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            actor_role=ctx.role,
            payload=payload,
            ip_address=ip,
        )
        return 201, {
            "code": "OK",
            "message": "合同已保存",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/contracts",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@contract_router.get(
    "/contracts/{contract_id}",
    response_model=ApiResponse[ContractDetailResponse],
    summary="查询单份合同详情（含分期进度、发票与收付款核销明细）",
)
async def get_contract_detail_route(
    contract_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContractDetailResponse]:
    assert ctx.book is not None
    return ok(await get_contract_detail(db, book=ctx.book, contract_id=contract_id))


@contract_router.patch(
    "/contracts/{contract_id}",
    response_model=ApiResponse[ContractDetailResponse],
    summary="更新业务合同基础信息、状态或分期计划",
)
async def update_contract_route(
    contract_id: uuid.UUID,
    payload: UpdateContractRequest,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles(*_EDIT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContractDetailResponse]:
    assert ctx.book is not None
    detail = await update_contract(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        actor_role=ctx.role,
        contract_id=contract_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="合同已更新")


@contract_router.delete(
    "/contracts/{contract_id}",
    response_model=ApiResponse[dict[str, object]],
    summary="删除合同（未生凭证印花税级联清理，已生凭证返回 409）",
)
async def delete_contract_route(
    contract_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles(*_EDIT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, object]]:
    assert ctx.book is not None
    res = await delete_contract(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        contract_id=contract_id,
        actor_role=ctx.role,
        ip_address=_client_ip(request),
    )
    storage_key = res.pop("_storage_key", None)
    await db.commit()
    if isinstance(storage_key, str) and storage_key:
        await delete_object(storage_key)
    return ok(res, message="合同已删除")


@contract_router.post(
    "/contracts/{contract_id}/file",
    response_model=ApiResponse[ContractDetailResponse],
    summary="上传或替换合同已签章原件",
)
async def upload_contract_file_route(
    contract_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(require_book_roles(*_EDIT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContractDetailResponse]:
    assert ctx.book is not None
    data = await file.read()
    detail, old_key, new_key = await upload_contract_file(
        db,
        book=ctx.book,
        tenant=ctx.tenant,
        actor_user_id=ctx.user.id,
        contract_id=contract_id,
        file_name=file.filename or "contract.pdf",
        content_type=file.content_type,
        data=data,
        ip_address=_client_ip(request),
    )
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        await delete_object(new_key)
        raise
    if old_key and old_key != new_key:
        await delete_object(old_key)
    return ok(detail, message="合同原件已上传")


@contract_router.get(
    "/contracts/{contract_id}/file",
    summary="下载合同归档原件",
)
async def download_contract_file_route(
    contract_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    assert ctx.book is not None
    filename, content_type, data = await download_contract_file(
        db, book=ctx.book, contract_id=contract_id
    )
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        },
    )


@contract_router.post(
    "/contracts/{contract_id}/record-stamp-duty",
    response_model=ApiResponse[ContractDetailResponse],
    summary="为应税合同补登营业税源印花税记录（按不含税金额计税）",
)
async def record_contract_stamp_duty_route(
    contract_id: uuid.UUID,
    payload: RecordContractStampDutyRequest,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles(*_TAX_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContractDetailResponse]:
    assert ctx.book is not None
    detail = await record_stamp_duty_for_contract(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        contract_id=contract_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="已联动登记印花税")


@contract_router.get(
    "/contracts/{contract_id}/candidates",
    response_model=ApiResponse[ContractCandidatesResponse],
    summary="查询待核销候选数电票与银行流水（按对方单位优先排序）",
)
async def contract_candidates_route(
    contract_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContractCandidatesResponse]:
    assert ctx.book is not None
    return ok(await list_contract_candidates(db, book=ctx.book, contract_id=contract_id))


@contract_router.post(
    "/contracts/{contract_id}/invoices",
    status_code=201,
    summary="关联合同与数电票（支持一对多及红字冲销）",
)
async def link_contract_invoice_route(
    contract_id: uuid.UUID,
    payload: LinkContractInvoiceRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_book_roles(*_EDIT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await link_contract_invoice(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            contract_id=contract_id,
            payload=payload,
            ip_address=ip,
        )
        return 201, {
            "code": "OK",
            "message": "已关联发票",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/contracts/{contract_id}/invoices",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@contract_router.delete(
    "/contracts/{contract_id}/invoices/{link_id}",
    response_model=ApiResponse[ContractDetailResponse],
    summary="解除合同与发票的关联",
)
async def unlink_contract_invoice_route(
    contract_id: uuid.UUID,
    link_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles(*_EDIT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContractDetailResponse]:
    assert ctx.book is not None
    detail = await unlink_contract_invoice(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        contract_id=contract_id,
        link_id=link_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="已解除发票关联")


@contract_router.post(
    "/contracts/{contract_id}/payments",
    status_code=201,
    summary="登记合同收付款核销（支持关联银行流水或手工登记）",
)
async def link_contract_payment_route(
    contract_id: uuid.UUID,
    payload: LinkContractPaymentRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_book_roles(*_EDIT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await link_contract_payment(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            contract_id=contract_id,
            payload=payload,
            ip_address=ip,
        )
        return 201, {
            "code": "OK",
            "message": "收付款核销已保存",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/contracts/{contract_id}/payments",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@contract_router.delete(
    "/contracts/{contract_id}/payments/{link_id}",
    response_model=ApiResponse[ContractDetailResponse],
    summary="解除合同收付款核销记录",
)
async def unlink_contract_payment_route(
    contract_id: uuid.UUID,
    link_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles(*_EDIT_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ContractDetailResponse]:
    assert ctx.book is not None
    detail = await unlink_contract_payment(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        contract_id=contract_id,
        link_id=link_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="已解除收付款核销")


@contract_router.get(
    "/contracts/{contract_id}/statement/excel",
    summary="导出客户 / 供应商合同对账单 Excel",
)
async def export_contract_statement_excel_route(
    contract_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    assert ctx.book is not None
    detail = await get_contract_detail(db, book=ctx.book, contract_id=contract_id)
    content = build_contract_statement_excel(book=ctx.book, detail=detail)
    fname = f"合同对账单_{detail.contract_no}_{detail.counterparty_name}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}",
        },
    )
