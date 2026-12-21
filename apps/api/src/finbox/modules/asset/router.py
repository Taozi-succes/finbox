"""固定资产与折旧 API 路由。"""

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.features import ensure_feature
from finbox.core.idempotency import execute_idempotent
from finbox.core.responses import ApiResponse, ForbiddenAppError, get_request_id, ok
from finbox.modules.asset.schemas import (
    AssetChangeRequest,
    AssetListResponse,
    AssetVoucherSourceSummary,
    CreateFixedAssetRequest,
    DepreciationPreviewResponse,
    DepreciationRunResponse,
    DisposeAssetRequest,
    FixedAssetDetailResponse,
    RunDepreciationRequest,
)
from finbox.modules.asset.service import (
    create_fixed_asset,
    dispose_fixed_asset,
    get_asset_voucher_source_summary,
    get_fixed_asset_detail,
    list_fixed_assets,
    preview_depreciation,
    record_asset_change,
    run_depreciation,
)
from finbox.modules.auth.deps import AuthContext, get_book_context, require_book_roles

asset_router = APIRouter(prefix="/books/{book_id}", tags=["固定资产与折旧"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@asset_router.get(
    "/assets",
    response_model=ApiResponse[AssetListResponse],
    summary="查询固定资产卡片台账及资产总额汇总",
)
async def list_assets_route(
    status: str | None = Query(default=None),
    category: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AssetListResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "ASSET_DEPRECIATION")
    return ok(
        await list_fixed_assets(
            db, book=ctx.book, status=status, category=category, keyword=keyword
        )
    )


@asset_router.post(
    "/assets",
    summary="新增固定资产卡片（支持幂等键，默认当月增加次月起提）",
)
async def create_asset_route(
    payload: CreateFixedAssetRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "ASSET_DEPRECIATION")
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await create_fixed_asset(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=ip,
        )
        return 201, {
            "code": "OK",
            "message": f"固定资产卡片 {detail.asset_code} 已创建",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/assets",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@asset_router.get(
    "/assets/depreciation/preview",
    response_model=ApiResponse[DepreciationPreviewResponse],
    summary="预览指定会计期间固定资产折旧计提明细",
)
async def preview_depreciation_route(
    period: str = Query(..., pattern="^[0-9]{4}-(0[1-9]|1[0-2])$"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[DepreciationPreviewResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "ASSET_DEPRECIATION")
    return ok(await preview_depreciation(db, book=ctx.book, period=period))


@asset_router.post(
    "/assets/depreciation/run",
    summary="一键执行月度折旧计提并生成汇总凭证（防重复计提）",
)
async def run_depreciation_route(
    payload: RunDepreciationRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "ASSET_DEPRECIATION")
    if payload.auto_post and ctx.role not in {"OWNER", "ADMIN", "CHIEF_ACCOUNTANT"}:
        raise ForbiddenAppError(
            "仅主管会计及以上角色允许启用自动审核过账", error_code="ROLE_FORBIDDEN"
        )
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        res: DepreciationRunResponse = await run_depreciation(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=ip,
        )
        return 200, {
            "code": "OK",
            "message": (
                f"{res.period} 折旧计提完成：{res.processed_count} 项，"
                f"合计 ¥{res.total_depreciation}"
            ),
            "data": res.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/assets/depreciation/run",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@asset_router.get(
    "/assets/source-summary/{source_id}",
    response_model=ApiResponse[AssetVoucherSourceSummary],
    summary="查询 ASSET 来源凭证对应的折旧批次或资产处置摘要",
)
async def get_asset_source_summary_route(
    source_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AssetVoucherSourceSummary]:
    ensure_feature(ctx.tenant, "ASSET_DEPRECIATION")
    return ok(await get_asset_voucher_source_summary(db, source_id=source_id))


@asset_router.get(
    "/assets/{asset_id}",
    response_model=ApiResponse[FixedAssetDetailResponse],
    summary="查询单张固定资产卡片详情（含变动记录与折旧台账）",
)
async def get_asset_detail_route(
    asset_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[FixedAssetDetailResponse]:
    ensure_feature(ctx.tenant, "ASSET_DEPRECIATION")
    return ok(await get_fixed_asset_detail(db, asset_id=asset_id))


@asset_router.post(
    "/assets/{asset_id}/changes",
    response_model=ApiResponse[FixedAssetDetailResponse],
    summary="登记固定资产变动（原值/年限/残值率/部门/折旧方法/停启提）",
)
async def create_asset_change_route(
    asset_id: uuid.UUID,
    payload: AssetChangeRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[FixedAssetDetailResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "ASSET_DEPRECIATION")
    detail = await record_asset_change(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        asset_id=asset_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="固定资产变动已登记")


@asset_router.post(
    "/assets/{asset_id}/dispose",
    summary="固定资产处置转让或报废清理（自动生成 1606 清理平衡凭证）",
)
async def dispose_asset_route(
    asset_id: uuid.UUID,
    payload: DisposeAssetRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "ASSET_DEPRECIATION")
    if payload.auto_post and ctx.role not in {"OWNER", "ADMIN", "CHIEF_ACCOUNTANT"}:
        raise ForbiddenAppError(
            "仅主管会计及以上角色允许启用自动审核过账", error_code="ROLE_FORBIDDEN"
        )
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await dispose_fixed_asset(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            asset_id=asset_id,
            payload=payload,
            ip_address=ip,
        )
        return 200, {
            "code": "OK",
            "message": f"固定资产 {detail.asset_code} 已完成处置清理",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/assets/{asset_id}/dispose",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)
