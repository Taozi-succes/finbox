"""认证与会话 HTTP 路由。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.responses import ApiResponse, ok
from finbox.modules.auth.deps import (
    AuthContext,
    AuthenticatedUser,
    get_current_user,
    get_tenant_context,
)
from finbox.modules.auth.schemas import (
    AuthTokenResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    DeleteAccountResponse,
    LoginRequest,
    LogoutRequest,
    MeResponse,
    RefreshRequest,
    RegisterRequest,
    UpdateProfileRequest,
    UserSummary,
)
from finbox.modules.auth.service import (
    build_tenant_summary,
    build_user_summary,
    change_user_password,
    delete_user_account,
    format_membership_summaries,
    load_user_memberships,
    login_user,
    logout_user,
    refresh_tokens,
    register_user,
    update_user_profile,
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


@router.patch(
    "/profile",
    response_model=ApiResponse[UserSummary],
    summary="更新当前用户个人资料（姓名、手机号）",
)
async def patch_profile(
    payload: UpdateProfileRequest,
    auth: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[UserSummary]:
    updated = await update_user_profile(db, user=auth.user, payload=payload)
    return ok(updated, message="个人资料已更新")


@router.post(
    "/change-password",
    response_model=ApiResponse[dict[str, bool]],
    summary="修改当前用户登录密码并吊销历史刷新令牌",
)
async def change_password_route(
    payload: ChangePasswordRequest,
    request: Request,
    auth: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    await change_user_password(
        db,
        user=auth.user,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok({"changed": True}, message="登录密码已修改")


@router.post(
    "/delete-account",
    response_model=ApiResponse[DeleteAccountResponse],
    summary="安全注销本人账号（可选一并销毁独自拥有的测试工作区及账套）",
)
async def delete_account_route(
    payload: DeleteAccountRequest,
    request: Request,
    auth: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[DeleteAccountResponse]:
    res = await delete_user_account(
        db,
        user=auth.user,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok(res, message="账号已安全注销")
