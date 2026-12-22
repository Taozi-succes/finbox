"""认证、租户/账套全局隔离作用域与 RBAC 权限依赖注入。"""

import uuid
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass

from fastapi import Depends, Header, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.features import is_subscription_expired
from finbox.core.responses import AppException, ForbiddenAppError, NotFoundAppError
from finbox.core.scope import ScopeContext, bypass_scope, db_scope_ctx
from finbox.core.security import decode_access_token
from finbox.models.book import Book
from finbox.models.tenant import Tenant, TenantMember, TenantStatus, User

_EXPIRED_WRITE_ALLOWLIST = frozenset(
    {
        "/api/v1/tenants/subscription",
        "/api/v1/tenants/license/activate",
    }
)
_READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(slots=True)
class AuthenticatedUser:
    user: User
    token_payload: dict


@dataclass(slots=True)
class AuthContext:
    user: User
    tenant: Tenant
    membership: TenantMember
    book: Book | None = None

    @property
    def role(self) -> str:
        return self.membership.role


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppException("缺少访问令牌", error_code="UNAUTHORIZED", status_code=401)
    payload = decode_access_token(credentials.credentials)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AppException("身份令牌格式非法", error_code="UNAUTHORIZED", status_code=401) from exc

    with bypass_scope():
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise AppException("用户不存在或已停用", error_code="UNAUTHORIZED", status_code=401)
    return AuthenticatedUser(user=user, token_payload=payload)


async def get_tenant_context(
    request: Request,
    auth: AuthenticatedUser = Depends(get_current_user),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    db: AsyncSession = Depends(get_db),
) -> AsyncGenerator[AuthContext, None]:
    raw_tid = x_tenant_id.strip() if x_tenant_id else auth.token_payload.get("tid")
    if not raw_tid:
        raise AppException("缺少租户上下文", error_code="UNAUTHORIZED", status_code=401)
    try:
        tenant_id = uuid.UUID(str(raw_tid))
    except ValueError as exc:
        raise AppException(
            "X-Tenant-ID 格式非法", error_code="VALIDATION_ERROR", status_code=422
        ) from exc

    with bypass_scope():
        row = (
            await db.execute(
                select(TenantMember, Tenant)
                .join(Tenant, TenantMember.tenant_id == Tenant.id)
                .where(
                    TenantMember.user_id == auth.user.id,
                    TenantMember.tenant_id == tenant_id,
                    TenantMember.is_active.is_(True),
                )
            )
        ).first()

    if row is None:
        raise ForbiddenAppError("无权访问该企业租户", error_code="TENANT_ACCESS_DENIED")

    membership, tenant = row
    if tenant.status == TenantStatus.SUSPENDED.value:
        raise ForbiddenAppError(
            f"当前租户状态为 {tenant.status}，暂不可操作",
            error_code="TENANT_INACTIVE",
        )
    if (
        is_subscription_expired(tenant)
        and request.method.upper() not in _READ_ONLY_METHODS
        and request.url.path not in _EXPIRED_WRITE_ALLOWLIST
    ):
        raise ForbiddenAppError(
            "企业订阅或授权已到期，当前仅支持只读查账与导出，请续费或激活有效 License",
            error_code="SUBSCRIPTION_EXPIRED",
            details={"expires_at": tenant.expires_at.isoformat() if tenant.expires_at else None},
        )

    token = db_scope_ctx.set(ScopeContext(tenant_id=tenant.id, book_id=None, bypass=False))
    try:
        yield AuthContext(user=auth.user, tenant=tenant, membership=membership)
    finally:
        db_scope_ctx.reset(token)


async def get_book_context(
    book_id: uuid.UUID = Path(..., description="企业账套 ID"),
    ctx: AuthContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> AsyncGenerator[AuthContext, None]:
    # 在当前租户作用域内查找账套，跨租户请求统一返回 404 避免泄漏账套存在性
    book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None:
        raise NotFoundAppError("账套不存在或无权访问", error_code="BOOK_NOT_FOUND")

    token = db_scope_ctx.set(
        ScopeContext(tenant_id=ctx.tenant.id, book_id=book.id, bypass=False)
    )
    try:
        yield AuthContext(
            user=ctx.user,
            tenant=ctx.tenant,
            membership=ctx.membership,
            book=book,
        )
    finally:
        db_scope_ctx.reset(token)


def require_roles(*allowed_roles: str) -> Callable[..., AuthContext]:
    allowed = frozenset(allowed_roles)

    async def _checker(ctx: AuthContext = Depends(get_tenant_context)) -> AuthContext:
        if ctx.role not in allowed:
            raise ForbiddenAppError(
                f"当前角色（{ctx.role}）无权执行此操作",
                error_code="ROLE_FORBIDDEN",
                details={"required_roles": sorted(allowed), "current_role": ctx.role},
            )
        return ctx

    return _checker


def require_book_roles(*allowed_roles: str) -> Callable[..., AuthContext]:
    allowed = frozenset(allowed_roles)

    async def _checker(ctx: AuthContext = Depends(get_book_context)) -> AuthContext:
        if ctx.role not in allowed:
            raise ForbiddenAppError(
                f"当前角色（{ctx.role}）无权执行此账套操作",
                error_code="ROLE_FORBIDDEN",
                details={"required_roles": sorted(allowed), "current_role": ctx.role},
            )
        return ctx

    return _checker
