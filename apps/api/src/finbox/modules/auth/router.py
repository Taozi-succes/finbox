"""认证与会话 HTTP 路由。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.responses import ApiResponse, ok
from finbox.modules.auth.deps import AuthContext, get_tenant_context
from finbox.modules.auth.schemas import (
    AuthTokenResponse,
    LoginRequest,
    LogoutRequest,
    MeResponse,
    RefreshRequest,
    RegisterRequest,
)
from finbox.modules.auth.service import (
    build_tenant_summary,
    build_user_summary,
    format_membership_summaries,
    load_user_memberships,
    login_user,
    logout_user,
    refresh_tokens,
    register_user,
)

router = APIRouter(prefix="/auth", tags=["认证与会话"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post(
    "/register",
    status_code=201,
    response_model=ApiResponse[AuthTokenResponse],
    summary="注册新用户并初始化默认企业租户（OWNER）",
)
async def register(
    payload: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AuthTokenResponse]:
    data = await register_user(
        db,
        payload,
        user_agent=request.headers.get("User-Agent"),
        ip_address=_client_ip(request),
    )
    return ok(data, message="注册成功")


@router.post(
    "/login",
    response_model=ApiResponse[AuthTokenResponse],
    summary="邮箱密码登录并签发 Access/Refresh 令牌",
)
async def login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AuthTokenResponse]:
    data = await login_user(
        db,
        payload,
        user_agent=request.headers.get("User-Agent"),
        ip_address=_client_ip(request),
    )
    return ok(data, message="登录成功")


@router.post(
    "/refresh",
    response_model=ApiResponse[AuthTokenResponse],
    summary="刷新并轮换令牌对",
)
async def refresh(
    payload: RefreshRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AuthTokenResponse]:
    data = await refresh_tokens(
        db,
        payload,
        user_agent=request.headers.get("User-Agent"),
        ip_address=_client_ip(request),
    )
    return ok(data, message="令牌已刷新")


@router.post(
    "/logout",
    response_model=ApiResponse[dict[str, bool]],
    summary="退出登录并吊销刷新令牌",
)
async def logout(
    payload: LogoutRequest,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    await logout_user(db, payload)
    return ok({"revoked": True}, message="已退出登录")


@router.get(
    "/me",
    response_model=ApiResponse[MeResponse],
    summary="获取当前用户信息、生效租户与角色权限",
)
async def me(
    ctx: AuthContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[MeResponse]:
    memberships = await load_user_memberships(db, ctx.user.id)
    return ok(
        MeResponse(
            user=build_user_summary(ctx.user),
            active_tenant=build_tenant_summary(ctx.tenant),
            active_role=ctx.role,
            memberships=format_membership_summaries(memberships),
        )
    )
