"""认证与会话领域服务。"""

import contextlib
import re
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.audit import record_audit
from finbox.core.features import PLAN_CONFIG, get_plan_features, is_subscription_expired
from finbox.core.responses import AppException, ConflictAppError, ValidationAppError
from finbox.core.scope import bypass_scope
from finbox.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    verify_password,
)
from finbox.core.storage import delete_object
from finbox.models.auth import IdempotencyRecord, RefreshToken
from finbox.models.book import Book
from finbox.models.tenant import MemberRole, Tenant, TenantMember, TenantPlan, TenantStatus, User
from finbox.modules.auth.schemas import (
    AuthTokenResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    DeleteAccountResponse,
    LoginRequest,
    LogoutRequest,
    MembershipSummary,
    RefreshRequest,
    RegisterRequest,
    TenantSummary,
    UpdateProfileRequest,
    UserSummary,
)
from finbox.modules.tenant.book_service import purge_book_records


def _generate_tenant_code(tenant_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", tenant_name.lower()).strip("-")[:24]
    suffix = secrets.token_hex(4)
    return f"{slug or 'org'}-{suffix}"


def build_user_summary(user: User) -> UserSummary:
    return UserSummary(
        id=user.id,
        email=user.email,
        phone=user.phone,
        full_name=user.full_name,
        is_active=user.is_active,
        last_login_at=user.last_login_at,
    )


def build_tenant_summary(tenant: Tenant) -> TenantSummary:
    return TenantSummary(
        id=tenant.id,
        name=tenant.name,
        code=tenant.code,
        plan=tenant.plan,
        status=tenant.status,
        max_books=tenant.max_books,
        max_members=tenant.max_members,
        storage_quota_mb=tenant.storage_quota_mb,
        features=get_plan_features(tenant.plan),
        expires_at=tenant.expires_at,
        subscription_expired=is_subscription_expired(tenant),
    )


async def load_user_memberships(
    db: AsyncSession, user_id: uuid.UUID
) -> list[tuple[TenantMember, Tenant]]:
    with bypass_scope():
        rows = (
            await db.execute(
                select(TenantMember, Tenant)
                .join(Tenant, TenantMember.tenant_id == Tenant.id)
                .where(
                    TenantMember.user_id == user_id,
                    TenantMember.is_active.is_(True),
                    Tenant.status.in_([TenantStatus.ACTIVE.value, TenantStatus.EXPIRED.value]),
                )
                .order_by(TenantMember.created_at.asc())
            )
        ).all()
    return [(member, tenant) for member, tenant in rows]


def _pick_active_membership(
    memberships: list[tuple[TenantMember, Tenant]],
    requested_tenant_id: uuid.UUID | None,
) -> tuple[TenantMember, Tenant]:
    if not memberships:
        raise AppException(
            "当前账号未归属任何有效企业租户",
            error_code="NO_ACTIVE_TENANT",
            status_code=403,
        )
    if requested_tenant_id is not None:
        for member, tenant in memberships:
            if tenant.id == requested_tenant_id:
                return member, tenant
        raise AppException(
            "无权访问指定的企业租户",
            error_code="FORBIDDEN",
            status_code=403,
        )
    return memberships[0]


def format_membership_summaries(
    memberships: list[tuple[TenantMember, Tenant]],
) -> list[MembershipSummary]:
    return [
        MembershipSummary(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            tenant_code=tenant.code,
            plan=tenant.plan,
            role=member.role,
        )
        for member, tenant in memberships
    ]


async def _issue_token_pair(
    db: AsyncSession,
    *,
    user: User,
    active_tenant: Tenant,
    active_role: str,
    memberships: list[tuple[TenantMember, Tenant]],
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> AuthTokenResponse:
    access_token, expires_in = create_access_token(
        user_id=user.id,
        tenant_id=active_tenant.id,
        role=active_role,
    )
    raw_refresh, refresh_hash, expires_at = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            expires_at=expires_at,
            user_agent=(user_agent or "")[:255] or None,
            ip_address=ip_address,
        )
    )
    await db.flush()
    return AuthTokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=expires_in,
        user=build_user_summary(user),
        active_tenant=build_tenant_summary(active_tenant),
        active_role=active_role,
        memberships=format_membership_summaries(memberships),
    )


async def register_user(
    db: AsyncSession,
    payload: RegisterRequest,
    *,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> AuthTokenResponse:
    with bypass_scope():
        existing_email = (
            await db.execute(select(User).where(User.email == payload.email))
        ).scalar_one_or_none()
        if existing_email is not None:
            raise ConflictAppError("该邮箱已被注册", error_code="EMAIL_EXISTS")

        if payload.phone:
            existing_phone = (
                await db.execute(select(User).where(User.phone == payload.phone))
            ).scalar_one_or_none()
            if existing_phone is not None:
                raise ConflictAppError("该手机号已被注册", error_code="PHONE_EXISTS")

    starter_spec = PLAN_CONFIG[TenantPlan.STARTER.value]
    user = User(
        email=payload.email,
        phone=payload.phone,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        is_active=True,
        last_login_at=datetime.now(UTC),
    )
    tenant = Tenant(
        name=payload.tenant_name,
        code=_generate_tenant_code(payload.tenant_name),
        plan=TenantPlan.STARTER.value,
        status=TenantStatus.ACTIVE.value,
        max_books=starter_spec.default_max_books,
        max_members=starter_spec.default_max_members,
        storage_quota_mb=starter_spec.default_storage_quota_mb,
    )
    db.add_all([user, tenant])
    await db.flush()

    member = TenantMember(
        tenant_id=tenant.id,
        user_id=user.id,
        role=MemberRole.OWNER.value,
        is_active=True,
    )
    db.add(member)
    await db.flush()

    await record_audit(
        db,
        tenant_id=tenant.id,
        book_id=None,
        actor_user_id=user.id,
        action="TENANT_REGISTERED",
        entity_type="TENANT",
        entity_id=tenant.id,
        after_data={"tenant_name": tenant.name, "plan": tenant.plan, "owner_email": user.email},
        ip_address=ip_address,
    )

    tokens = await _issue_token_pair(
        db,
        user=user,
        active_tenant=tenant,
        active_role=member.role,
        memberships=[(member, tenant)],
        user_agent=user_agent,
        ip_address=ip_address,
    )
    await db.commit()
    return tokens


async def login_user(
    db: AsyncSession,
    payload: LoginRequest,
    *,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> AuthTokenResponse:
    with bypass_scope():
        user = (
            await db.execute(select(User).where(User.email == payload.email))
        ).scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.password_hash):
        raise AppException("邮箱或密码错误", error_code="INVALID_CREDENTIALS", status_code=401)
    if not user.is_active:
        raise AppException(
            "账号已被停用，请联系管理员", error_code="USER_DISABLED", status_code=403
        )

    memberships = await load_user_memberships(db, user.id)
    active_member, active_tenant = _pick_active_membership(memberships, payload.tenant_id)
    user.last_login_at = datetime.now(UTC)

    await record_audit(
        db,
        tenant_id=active_tenant.id,
        book_id=None,
        actor_user_id=user.id,
        action="USER_LOGIN",
        entity_type="USER",
        entity_id=user.id,
        after_data={"email": user.email, "tenant_id": active_tenant.id},
        ip_address=ip_address,
    )

    tokens = await _issue_token_pair(
        db,
        user=user,
        active_tenant=active_tenant,
        active_role=active_member.role,
        memberships=memberships,
        user_agent=user_agent,
        ip_address=ip_address,
    )
    await db.commit()
    return tokens


async def refresh_tokens(
    db: AsyncSession,
    payload: RefreshRequest,
    *,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> AuthTokenResponse:
    token_hash_value = hash_token(payload.refresh_token)
    with bypass_scope():
        stored = (
            await db.execute(
                select(RefreshToken).where(RefreshToken.token_hash == token_hash_value)
            )
        ).scalar_one_or_none()

    if stored is None:
        raise AppException("刷新令牌无效", error_code="UNAUTHORIZED", status_code=401)
    if stored.revoked_at is not None:
        raise AppException("刷新令牌已失效或被吊销", error_code="TOKEN_REVOKED", status_code=401)
    if stored.expires_at <= datetime.now(UTC):
        raise AppException(
            "刷新令牌已过期，请重新登录", error_code="TOKEN_EXPIRED", status_code=401
        )

    with bypass_scope():
        user = (
            await db.execute(select(User).where(User.id == stored.user_id))
        ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise AppException("账号不可用", error_code="UNAUTHORIZED", status_code=401)

    stored.revoked_at = datetime.now(UTC)
    memberships = await load_user_memberships(db, user.id)
    active_member, active_tenant = _pick_active_membership(memberships, payload.tenant_id)

    tokens = await _issue_token_pair(
        db,
        user=user,
        active_tenant=active_tenant,
        active_role=active_member.role,
        memberships=memberships,
        user_agent=user_agent,
        ip_address=ip_address,
    )
    await db.commit()
    return tokens


async def logout_user(db: AsyncSession, payload: LogoutRequest) -> None:
    token_hash_value = hash_token(payload.refresh_token)
    with bypass_scope():
        stored = (
            await db.execute(
                select(RefreshToken).where(RefreshToken.token_hash == token_hash_value)
            )
        ).scalar_one_or_none()
    if stored is not None and stored.revoked_at is None:
        stored.revoked_at = datetime.now(UTC)
        await db.commit()


async def update_user_profile(
    db: AsyncSession,
    *,
    user: User,
    payload: UpdateProfileRequest,
) -> UserSummary:
    with bypass_scope():
        if payload.phone is not None:
            existing_phone = (
                await db.execute(
                    select(User).where(User.phone == payload.phone, User.id != user.id)
                )
            ).scalar_one_or_none()
            if existing_phone is not None:
                raise ConflictAppError("该手机号已被其他账号使用", error_code="PHONE_EXISTS")

    if payload.full_name is not None:
        user.full_name = payload.full_name
    if "phone" in payload.model_fields_set:
        user.phone = payload.phone
    await db.commit()
    await db.refresh(user)
    return build_user_summary(user)


async def change_user_password(
    db: AsyncSession,
    *,
    user: User,
    payload: ChangePasswordRequest,
    ip_address: str | None = None,
) -> None:
    if not verify_password(payload.current_password, user.password_hash):
        raise AppException("当前登录密码不正确", error_code="INVALID_PASSWORD", status_code=401)
    if payload.new_password == payload.current_password:
        raise ValidationAppError("新密码不能与当前密码相同", error_code="PASSWORD_UNCHANGED")

    user.password_hash = hash_password(payload.new_password)
    with bypass_scope():
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
    memberships = await load_user_memberships(db, user.id)
    tenant_id = memberships[0][1].id if memberships else None
    await record_audit(
        db,
        tenant_id=tenant_id,
        book_id=None,
        actor_user_id=user.id,
        action="PASSWORD_CHANGED",
        entity_type="USER",
        entity_id=user.id,
        after_data={"email": user.email},
        ip_address=ip_address,
    )
    await db.commit()


async def delete_user_account(
    db: AsyncSession,
    *,
    user: User,
    payload: DeleteAccountRequest,
    ip_address: str | None = None,
) -> DeleteAccountResponse:
    if not verify_password(payload.password, user.password_hash):
        raise AppException("当前登录密码不正确", error_code="INVALID_PASSWORD", status_code=401)
    if payload.confirm_email.strip().lower() != user.email.lower():
        raise ValidationAppError(
            "输入的确认邮箱与当前账号不一致",
            error_code="CONFIRM_EMAIL_MISMATCH",
        )

    solo_tenants: list[Tenant] = []
    blocking_tenants: list[str] = []

    with bypass_scope():
        rows = (
            await db.execute(
                select(TenantMember, Tenant)
                .join(Tenant, TenantMember.tenant_id == Tenant.id)
                .where(TenantMember.user_id == user.id)
            )
        ).all()

        for member, tenant in rows:
            total_members = int(
                (
                    await db.execute(
                        select(func.count(TenantMember.id)).where(
                            TenantMember.tenant_id == tenant.id
                        )
                    )
                ).scalar_one()
            )
            if total_members <= 1:
                solo_tenants.append(tenant)
                continue

            if member.role == MemberRole.OWNER.value and member.is_active:
                other_owners = int(
                    (
                        await db.execute(
                            select(func.count(TenantMember.id)).where(
                                TenantMember.tenant_id == tenant.id,
                                TenantMember.user_id != user.id,
                                TenantMember.role == MemberRole.OWNER.value,
                                TenantMember.is_active.is_(True),
                            )
                        )
                    ).scalar_one()
                )
                if other_owners == 0:
                    blocking_tenants.append(tenant.name)

    if blocking_tenants:
        names = "、".join(blocking_tenants)
        raise ConflictAppError(
            f"您是工作区「{names}」的唯一拥有者，请先将 OWNER 权限移交给其他成员后再注销账号",
            error_code="LAST_OWNER_TRANSFER_REQUIRED",
            details={"blocking_tenants": blocking_tenants},
        )

    if solo_tenants and not payload.destroy_solo_tenants:
        names = "、".join(t.name for t in solo_tenants)
        raise ConflictAppError(
            f"您独自拥有工作区「{names}」，请勾选确认一并销毁这些工作区及全部账套",
            error_code="SOLO_TENANT_CONFIRM_REQUIRED",
            details={"solo_tenants": [t.name for t in solo_tenants]},
        )

    user_id = user.id
    user_email = user.email
    purged_names = [t.name for t in solo_tenants]
    s3_keys: list[str] = []

    with bypass_scope():
        for tenant in solo_tenants:
            book_ids = (
                await db.execute(select(Book.id).where(Book.tenant_id == tenant.id))
            ).scalars().all()
            for bid in book_ids:
                s3_keys.extend(await purge_book_records(db, bid))
            await db.execute(
                delete(IdempotencyRecord).where(
                    IdempotencyRecord.scope_key == f"tenant:{tenant.id}"
                )
            )
            await db.execute(delete(Tenant).where(Tenant.id == tenant.id))

        await record_audit(
            db,
            tenant_id=None,
            book_id=None,
            actor_user_id=None,
            action="USER_ACCOUNT_DELETED",
            entity_type="USER",
            entity_id=str(user_id),
            after_data={"email": user_email, "purged_tenants": purged_names},
            ip_address=ip_address,
        )
        await db.execute(delete(User).where(User.id == user_id))

    await db.commit()

    for key in set(s3_keys):
        with contextlib.suppress(Exception):
            await delete_object(key)

    return DeleteAccountResponse(deleted=True, purged_tenants=purged_names)
