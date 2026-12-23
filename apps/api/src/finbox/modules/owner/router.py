"""一人公司股东往来与个人垫付报销 HTTP 路由。"""

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.idempotency import execute_idempotent
from finbox.core.responses import ApiResponse, get_request_id, ok
from finbox.modules.auth.deps import AuthContext, get_book_context, require_book_roles
from finbox.modules.owner.schemas import (
    CreateOwnerCapitalContributionRequest,
    CreateOwnerTransactionRequest,
    GenerateOwnerVoucherRequest,
    OwnerCapitalContributionItem,
    OwnerCapitalResponse,
    OwnerLedgerResponse,
    OwnerTransactionItem,
    UpdateOwnerCapitalProfileRequest,
)
from finbox.modules.owner.service import (
    create_owner_capital_contribution,
    create_owner_transaction,
    delete_owner_capital_contribution,
    delete_owner_transaction,
    generate_voucher_for_capital_contribution,
    generate_voucher_for_owner_tx,
    get_owner_capital,
    list_owner_ledger,
    upsert_owner_capital_profile,
)

owner_router = APIRouter(prefix="/books/{book_id}", tags=["股东往来与垫付报销"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@owner_router.get(
    "/owner/transactions",
    response_model=ApiResponse[OwnerLedgerResponse],
    summary="查询股东往来台账与双向余额汇总",
)
async def list_owner_transactions_route(
    period: str | None = Query(default=None),
    tx_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[OwnerLedgerResponse]:
    assert ctx.book is not None
    data = await list_owner_ledger(
        db,
        book=ctx.book,
        period=period,
        tx_type=tx_type,
        status=status,
        keyword=keyword,
    )
    return ok(data)


@owner_router.post(
    "/owner/transactions",
    status_code=201,
    summary="登记股东往来记录（支持同步生成草稿凭证与 Idempotency-Key）",
)
async def create_owner_transaction_route(
    payload: CreateOwnerTransactionRequest,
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
        item = await create_owner_transaction(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            actor_role=ctx.role,
            payload=payload,
            ip_address=ip,
        )
        return 201, {
            "code": "OK",
            "message": "股东往来记录已保存",
            "data": item.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/owner/transactions",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@owner_router.post(
    "/owner/transactions/{tx_id}/generate-voucher",
    response_model=ApiResponse[OwnerTransactionItem],
    summary="将草稿态股东往来记录一键生成记账凭证",
)
async def generate_owner_voucher_route(
    tx_id: uuid.UUID,
    payload: GenerateOwnerVoucherRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[OwnerTransactionItem]:
    assert ctx.book is not None
    item = await generate_voucher_for_owner_tx(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        actor_role=ctx.role,
        tx_id=tx_id,
        auto_post=payload.auto_post,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(item, message="已生成记账凭证")


@owner_router.delete(
    "/owner/transactions/{tx_id}",
    response_model=ApiResponse[dict[str, object]],
    summary="删除未生成凭证的股东往来记录",
)
async def delete_owner_transaction_route(
    tx_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, object]]:
    assert ctx.book is not None
    res = await delete_owner_transaction(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        tx_id=tx_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(res, message="已删除股东往来记录")


# ---------------- 5 年实缴资本追踪 ----------------


@owner_router.get(
    "/owner/capital",
    response_model=ApiResponse[OwnerCapitalResponse],
    summary="查询 5 年实缴资本档案、进度与出资明细",
)
async def get_owner_capital_route(
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[OwnerCapitalResponse]:
    assert ctx.book is not None
    return ok(await get_owner_capital(db, book=ctx.book))


@owner_router.put(
    "/owner/capital/profile",
    response_model=ApiResponse[OwnerCapitalResponse],
    summary="更新认缴资本总额与 5 年实缴截止日",
)
async def upsert_owner_capital_profile_route(
    payload: UpdateOwnerCapitalProfileRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[OwnerCapitalResponse]:
    assert ctx.book is not None
    res = await upsert_owner_capital_profile(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(res, message="实缴资本配置已保存")


@owner_router.post(
    "/owner/capital/contributions",
    status_code=201,
    summary="登记股东实缴出资（可选联动营业账簿印花税与草稿凭证）",
)
async def create_owner_capital_contrib_route(
    payload: CreateOwnerCapitalContributionRequest,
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
        item = await create_owner_capital_contribution(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            actor_role=ctx.role,
            payload=payload,
            ip_address=ip,
        )
        return 201, {
            "code": "OK",
            "message": "实缴出资记录已保存",
            "data": item.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/owner/capital/contributions",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@owner_router.post(
    "/owner/capital/contributions/{contrib_id}/generate-voucher",
    response_model=ApiResponse[OwnerCapitalContributionItem],
    summary="将草稿态实缴出资记录一键生成实收资本凭证",
)
async def generate_capital_voucher_route(
    contrib_id: uuid.UUID,
    payload: GenerateOwnerVoucherRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[OwnerCapitalContributionItem]:
    assert ctx.book is not None
    item = await generate_voucher_for_capital_contribution(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        actor_role=ctx.role,
        contrib_id=contrib_id,
        auto_post=payload.auto_post,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(item, message="已生成实收资本凭证")


@owner_router.delete(
    "/owner/capital/contributions/{contrib_id}",
    response_model=ApiResponse[dict[str, object]],
    summary="删除未生成凭证的实缴出资记录",
)
async def delete_capital_contrib_route(
    contrib_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, object]]:
    assert ctx.book is not None
    res = await delete_owner_capital_contribution(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        contrib_id=contrib_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(res, message="已删除实缴出资记录")
