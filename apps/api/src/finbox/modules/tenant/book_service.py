"""租户成员 RBAC、企业账套一键初始化、会计科目与辅助核算服务。"""

import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.audit import record_audit
from finbox.core.config import get_settings
from finbox.core.features import (
    PLAN_CONFIG,
    days_until_expiry,
    enforce_book_quota,
    enforce_member_quota,
    get_plan_features,
    get_tenant_storage_used_bytes,
    is_subscription_expired,
)
from finbox.core.license import (
    compute_machine_fingerprint,
    load_configured_public_key_pem,
    verify_license,
)
from finbox.core.responses import (
    AppException,
    ConflictAppError,
    ForbiddenAppError,
    NotFoundAppError,
    ValidationAppError,
)
from finbox.core.scope import bypass_scope
from finbox.core.security import hash_password, verify_password
from finbox.core.storage import delete_object
from finbox.models.asset import DepreciationRecord, FixedAsset, FixedAssetChange
from finbox.models.auth import IdempotencyRecord
from finbox.models.banking import BankAccount, BankClassificationRule, BankTransaction
from finbox.models.book import AuxiliaryItem, Book, FiscalPeriod
from finbox.models.contract import (
    Contract,
    ContractInvoiceLink,
    ContractMilestone,
    ContractPaymentLink,
)
from finbox.models.invoice import Invoice, InvoiceItem
from finbox.models.ledger import (
    Account,
    PeriodAccountBalance,
    TransactionLock,
    Voucher,
    VoucherAttachment,
    VoucherLine,
)
from finbox.models.owner import (
    OwnerCapitalContribution,
    OwnerCapitalProfile,
    OwnerTransaction,
)
from finbox.models.payroll import Employee, PayrollItem, PayrollRun
from finbox.models.tax import (
    BookTaxProfile,
    CitAdjustment,
    StampDutyEntry,
    TaxFiling,
    TaxFilingChecklist,
    TaxHealthScan,
    TaxPolicyVersion,
)
from finbox.models.tenant import (
    MemberRole,
    SystemLicense,
    Tenant,
    TenantMember,
    TenantStatus,
    User,
)
from finbox.modules.tenant.schemas import (
    AddMemberRequest,
    BookCreatedResponse,
    BookResponse,
    CreateAccountRequest,
    CreateAuxItemRequest,
    CreateBookRequest,
    LicenseStatusSummary,
    MemberResponse,
    TenantDetailResponse,
    UpdateAccountRequest,
    UpdateAuxItemRequest,
    UpdateBookRequest,
    UpdateMemberRequest,
    UpdateSubscriptionRequest,
)
from finbox.seeds.loader import load_chart_of_accounts, load_tax_policies


def _to_book_response(book: Book) -> BookResponse:
    return BookResponse(
        id=book.id,
        tenant_id=book.tenant_id,
        name=book.name,
        credit_code=book.credit_code,
        accounting_standard=book.accounting_standard,
        taxpayer_type=book.taxpayer_type,
        vat_filing_frequency=book.vat_filing_frequency,
        start_period=book.start_period,
        current_period=book.current_period,
        base_currency=book.base_currency,
        region_code=book.region_code,
        status=book.status,
        opening_balanced=book.opening_balanced,
        opening_locked=book.opening_locked,
        created_at=book.created_at,
        updated_at=book.updated_at,
    )


async def get_license_status(db: AsyncSession) -> LicenseStatusSummary:
    settings = get_settings()
    pub_pem = load_configured_public_key_pem()
    fp = compute_machine_fingerprint()

    with bypass_scope():
        lic = (
            await db.execute(
                select(SystemLicense)
                .where(SystemLicense.is_active.is_(True))
                .order_by(SystemLicense.updated_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    token_to_check = lic.raw_license if lic is not None else ""
    if not token_to_check and settings.license_file_path.strip():
        lic_path = Path(settings.license_file_path.strip())
        if lic_path.is_file():
            token_to_check = lic_path.read_text(encoding="utf-8").strip()

    if not token_to_check:
        return LicenseStatusSummary(
            deployment_mode=settings.deployment_mode,
            machine_fingerprint=fp,
            public_key_configured=bool(pub_pem),
            status="NOT_CONFIGURED",
            message=(
                "尚未激活离线 License；SaaS 模式可直接使用订阅套餐，"
                "私有化部署请配置公钥并激活 .lic 令牌"
            ),
        )

    if not pub_pem and lic is not None:
        now = datetime.now(UTC)
        exp = lic.expires_at if lic.expires_at.tzinfo else lic.expires_at.replace(tzinfo=UTC)
        expired = exp <= now
        rem_days = 0 if expired else max(0, int(((exp - now).total_seconds() + 86399) // 86400))
        return LicenseStatusSummary(
            deployment_mode=settings.deployment_mode,
            machine_fingerprint=fp,
            public_key_configured=False,
            status="EXPIRED" if expired else "INVALID",
            license_id=lic.license_id,
            licensee_name=lic.licensee_name,
            plan=lic.plan,
            max_books=lic.max_books,
            max_members=lic.max_members,
            storage_quota_mb=lic.storage_quota_mb,
            features=list(lic.features or []),
            issued_at=lic.issued_at,
            expires_at=lic.expires_at,
            days_remaining=rem_days,
            hardware_fingerprint=lic.hardware_fingerprint,
            message="未配置验签公钥，无法验证离线 License 签名（以下展示数据库存档记录）",
        )

    if not pub_pem:
        return LicenseStatusSummary(
            deployment_mode=settings.deployment_mode,
            machine_fingerprint=fp,
            public_key_configured=False,
            status="INVALID",
            message="检测到离线 License 文件但服务端未配置 LICENSE_PUBLIC_KEY_PEM",
        )

    try:
        verified = verify_license(token_to_check, public_key_pem=pub_pem, machine_fingerprint=fp)
        return LicenseStatusSummary(
            deployment_mode=settings.deployment_mode,
            machine_fingerprint=fp,
            public_key_configured=True,
            status="VALID",
            license_id=verified.license_id,
            licensee_name=verified.licensee_name,
            plan=verified.plan,
            max_books=verified.max_books,
            max_members=verified.max_members,
            storage_quota_mb=verified.storage_quota_mb,
            features=verified.features,
            issued_at=verified.issued_at,
            expires_at=verified.expires_at,
            days_remaining=verified.days_remaining,
            hardware_fingerprint=verified.hardware_fingerprint,
            message="离线 Ed25519 数字签名校验通过",
        )
    except AppException as exc:
        status_val = "EXPIRED" if exc.error_code == "LICENSE_EXPIRED" else "INVALID"
        return LicenseStatusSummary(
            deployment_mode=settings.deployment_mode,
            machine_fingerprint=fp,
            public_key_configured=True,
            status=status_val,
            license_id=lic.license_id if lic is not None else None,
            licensee_name=lic.licensee_name if lic is not None else None,
            expires_at=lic.expires_at if lic is not None else None,
            days_remaining=0 if status_val == "EXPIRED" else None,
            message=exc.message,
        )


async def get_tenant_detail(db: AsyncSession, tenant: Tenant) -> TenantDetailResponse:
    settings = get_settings()
    with bypass_scope():
        books_used = int(
            (
                await db.execute(
                    select(func.count(Book.id)).where(
                        Book.tenant_id == tenant.id,
                        Book.status == "ACTIVE",
                    )
                )
            ).scalar_one()
        )
        members_used = int(
            (
                await db.execute(
                    select(func.count(TenantMember.id)).where(
                        TenantMember.tenant_id == tenant.id,
                        TenantMember.is_active.is_(True),
                    )
                )
            ).scalar_one()
        )
    storage_used_bytes = await get_tenant_storage_used_bytes(db, tenant.id)
    storage_used_mb = (
        Decimal(storage_used_bytes) / Decimal(1024 * 1024)
    ).quantize(Decimal("0.01"))
    lic_status = await get_license_status(db)
    return TenantDetailResponse(
        id=tenant.id,
        name=tenant.name,
        code=tenant.code,
        plan=tenant.plan,
        status=tenant.status,
        books_used=books_used,
        max_books=tenant.max_books,
        members_used=members_used,
        max_members=tenant.max_members,
        storage_used_bytes=storage_used_bytes,
        storage_used_mb=f"{storage_used_mb:.2f}",
        storage_quota_mb=tenant.storage_quota_mb,
        features=get_plan_features(tenant.plan),
        expires_at=tenant.expires_at,
        subscription_expired=is_subscription_expired(tenant),
        days_until_expiry=days_until_expiry(tenant),
        deployment_mode=settings.deployment_mode,
        license_status=lic_status,
        created_at=tenant.created_at,
    )


async def update_tenant_subscription(
    db: AsyncSession,
    *,
    tenant: Tenant,
    actor_user_id: uuid.UUID,
    payload: UpdateSubscriptionRequest,
    ip_address: str | None = None,
) -> TenantDetailResponse:
    before = {
        "plan": tenant.plan,
        "status": tenant.status,
        "max_books": tenant.max_books,
        "max_members": tenant.max_members,
        "storage_quota_mb": tenant.storage_quota_mb,
        "expires_at": tenant.expires_at.isoformat() if tenant.expires_at else None,
    }
    if payload.plan is not None:
        spec = PLAN_CONFIG[payload.plan]
        tenant.plan = payload.plan
        tenant.max_books = (
            payload.max_books if payload.max_books is not None else spec.default_max_books
        )
        tenant.max_members = (
            payload.max_members if payload.max_members is not None else spec.default_max_members
        )
        tenant.storage_quota_mb = (
            payload.storage_quota_mb
            if payload.storage_quota_mb is not None
            else spec.default_storage_quota_mb
        )
    else:
        if payload.max_books is not None:
            tenant.max_books = payload.max_books
        if payload.max_members is not None:
            tenant.max_members = payload.max_members
        if payload.storage_quota_mb is not None:
            tenant.storage_quota_mb = payload.storage_quota_mb

    if payload.renew_days is not None:
        now = datetime.now(UTC)
        cur_exp = tenant.expires_at
        if cur_exp is not None and cur_exp.tzinfo is None:
            cur_exp = cur_exp.replace(tzinfo=UTC)
        base_dt = max(now, cur_exp.astimezone(UTC)) if cur_exp is not None else now
        tenant.expires_at = base_dt + timedelta(days=payload.renew_days)
        tenant.status = TenantStatus.ACTIVE.value
    elif tenant.status == TenantStatus.EXPIRED.value:
        cur_exp = tenant.expires_at
        if cur_exp is not None and cur_exp.tzinfo is None:
            cur_exp = cur_exp.replace(tzinfo=UTC)
        if cur_exp is None or cur_exp.astimezone(UTC) > datetime.now(UTC):
            tenant.status = TenantStatus.ACTIVE.value

    await db.flush()
    await record_audit(
        db,
        tenant_id=tenant.id,
        book_id=None,
        actor_user_id=actor_user_id,
        action="SUBSCRIPTION_UPDATED",
        entity_type="TENANT",
        entity_id=tenant.id,
        before_data=before,
        after_data={
            "plan": tenant.plan,
            "status": tenant.status,
            "max_books": tenant.max_books,
            "max_members": tenant.max_members,
            "storage_quota_mb": tenant.storage_quota_mb,
            "expires_at": tenant.expires_at.isoformat() if tenant.expires_at else None,
            "renew_days": payload.renew_days,
        },
        ip_address=ip_address,
    )
    await db.commit()
    return await get_tenant_detail(db, tenant)


async def activate_system_license(
    db: AsyncSession,
    *,
    tenant: Tenant,
    actor_user_id: uuid.UUID,
    license_key: str,
    ip_address: str | None = None,
) -> LicenseStatusSummary:
    pub_pem = load_configured_public_key_pem()
    if not pub_pem:
        raise ValidationAppError(
            "服务端尚未配置 LICENSE_PUBLIC_KEY_PEM 验签公钥，无法激活离线 License",
            error_code="LICENSE_PUBLIC_KEY_NOT_CONFIGURED",
        )
    fp = compute_machine_fingerprint()
    verified = verify_license(license_key, public_key_pem=pub_pem, machine_fingerprint=fp)
    cleaned_token = "".join(license_key.strip().split())

    with bypass_scope():
        await db.execute(update(SystemLicense).values(is_active=False))
        existing = (
            await db.execute(
                select(SystemLicense).where(SystemLicense.license_id == verified.license_id)
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.licensee_name = verified.licensee_name
            existing.deployment_mode = verified.deployment_mode
            existing.plan = verified.plan
            existing.max_books = verified.max_books
            existing.max_members = verified.max_members
            existing.storage_quota_mb = verified.storage_quota_mb
            existing.features = verified.features
            existing.issued_at = verified.issued_at
            existing.expires_at = verified.expires_at
            existing.hardware_fingerprint = verified.hardware_fingerprint
            existing.raw_license = cleaned_token
            existing.is_active = True
            existing.uploaded_by = actor_user_id
        else:
            db.add(
                SystemLicense(
                    license_id=verified.license_id,
                    licensee_name=verified.licensee_name,
                    deployment_mode=verified.deployment_mode,
                    plan=verified.plan,
                    max_books=verified.max_books,
                    max_members=verified.max_members,
                    storage_quota_mb=verified.storage_quota_mb,
                    features=verified.features,
                    issued_at=verified.issued_at,
                    expires_at=verified.expires_at,
                    hardware_fingerprint=verified.hardware_fingerprint,
                    raw_license=cleaned_token,
                    is_active=True,
                    uploaded_by=actor_user_id,
                )
            )

    tenant.plan = verified.plan
    tenant.max_books = verified.max_books
    tenant.max_members = verified.max_members
    tenant.storage_quota_mb = verified.storage_quota_mb
    tenant.expires_at = verified.expires_at
    tenant.status = TenantStatus.ACTIVE.value
    await db.flush()

    await record_audit(
        db,
        tenant_id=tenant.id,
        book_id=None,
        actor_user_id=actor_user_id,
        action="LICENSE_ACTIVATED",
        entity_type="SYSTEM_LICENSE",
        entity_id=verified.license_id,
        after_data={
            "license_id": verified.license_id,
            "licensee_name": verified.licensee_name,
            "plan": verified.plan,
            "max_books": verified.max_books,
            "max_members": verified.max_members,
            "storage_quota_mb": verified.storage_quota_mb,
            "expires_at": verified.expires_at.isoformat(),
        },
        ip_address=ip_address,
    )
    await db.commit()
    return await get_license_status(db)


async def list_tenant_members(db: AsyncSession, tenant: Tenant) -> list[MemberResponse]:
    rows = (
        await db.execute(
            select(TenantMember, User)
            .join(User, TenantMember.user_id == User.id)
            .where(TenantMember.tenant_id == tenant.id)
            .order_by(TenantMember.created_at.asc())
        )
    ).all()
    return [
        MemberResponse(
            id=member.id,
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            phone=user.phone,
            role=member.role,
            is_active=member.is_active,
            last_login_at=user.last_login_at,
            created_at=member.created_at,
        )
        for member, user in rows
    ]


async def add_tenant_member(
    db: AsyncSession,
    *,
    tenant: Tenant,
    actor_user_id: uuid.UUID,
    payload: AddMemberRequest,
    ip_address: str | None = None,
) -> MemberResponse:
    await enforce_member_quota(db, tenant)

    with bypass_scope():
        user = (
            await db.execute(select(User).where(User.email == payload.email))
        ).scalar_one_or_none()

    if user is None:
        if not payload.full_name or not payload.password:
            raise ValidationAppError(
                "该邮箱尚未注册，新增成员时需填写姓名与初始密码（至少 8 位）",
                error_code="NEW_USER_FIELDS_REQUIRED",
            )
        user = User(
            email=payload.email,
            full_name=payload.full_name.strip(),
            password_hash=hash_password(payload.password),
            is_active=True,
        )
        db.add(user)
        await db.flush()

    with bypass_scope():
        existing_member = (
            await db.execute(
                select(TenantMember).where(
                    TenantMember.tenant_id == tenant.id,
                    TenantMember.user_id == user.id,
                )
            )
        ).scalar_one_or_none()

    if existing_member is not None:
        raise ConflictAppError("该用户已是当前租户成员", error_code="MEMBER_EXISTS")

    member = TenantMember(
        tenant_id=tenant.id,
        user_id=user.id,
        role=payload.role,
        is_active=True,
    )
    db.add(member)
    await db.flush()

    await record_audit(
        db,
        tenant_id=tenant.id,
        book_id=None,
        actor_user_id=actor_user_id,
        action="MEMBER_ADDED",
        entity_type="TENANT_MEMBER",
        entity_id=member.id,
        after_data={"email": user.email, "role": member.role, "is_active": member.is_active},
        ip_address=ip_address,
    )
    await db.commit()
    return MemberResponse(
        id=member.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone=user.phone,
        role=member.role,
        is_active=member.is_active,
        last_login_at=user.last_login_at,
        created_at=member.created_at,
    )


async def update_tenant_member(
    db: AsyncSession,
    *,
    tenant: Tenant,
    actor_user_id: uuid.UUID,
    actor_role: str = MemberRole.OWNER.value,
    member_id: uuid.UUID,
    payload: UpdateMemberRequest,
    ip_address: str | None = None,
) -> MemberResponse:
    row = (
        await db.execute(
            select(TenantMember, User)
            .join(User, TenantMember.user_id == User.id)
            .where(
                TenantMember.id == member_id,
                TenantMember.tenant_id == tenant.id,
            )
        )
    ).first()
    if row is None:
        raise NotFoundAppError("租户成员不存在", error_code="MEMBER_NOT_FOUND")
    member, user = row

    new_role = payload.role if payload.role is not None else member.role
    new_active = payload.is_active if payload.is_active is not None else member.is_active

    if actor_role != MemberRole.OWNER.value and (
        member.role == MemberRole.OWNER.value or new_role == MemberRole.OWNER.value
    ):
        raise ForbiddenAppError(
            "仅拥有者（OWNER）可调整拥有者角色或授予拥有者权限",
            error_code="ROLE_FORBIDDEN",
        )

    # 保护机制：禁止降级或停用最后一个活跃的 OWNER
    removing_owner = member.role == MemberRole.OWNER.value and member.is_active and (
        new_role != MemberRole.OWNER.value or not new_active
    )
    if removing_owner:
        owner_count = int(
            (
                await db.execute(
                    select(func.count(TenantMember.id)).where(
                        TenantMember.tenant_id == tenant.id,
                        TenantMember.role == MemberRole.OWNER.value,
                        TenantMember.is_active.is_(True),
                    )
                )
            ).scalar_one()
        )
        if owner_count <= 1:
            raise ConflictAppError(
                "至少需保留一位活跃的租户拥有者（OWNER）",
                error_code="LAST_OWNER_REQUIRED",
            )

    before = {"role": member.role, "is_active": member.is_active}
    member.role = new_role
    member.is_active = new_active
    await db.flush()

    await record_audit(
        db,
        tenant_id=tenant.id,
        book_id=None,
        actor_user_id=actor_user_id,
        action="MEMBER_UPDATED",
        entity_type="TENANT_MEMBER",
        entity_id=member.id,
        before_data=before,
        after_data={"role": member.role, "is_active": member.is_active},
        ip_address=ip_address,
    )
    await db.commit()
    return MemberResponse(
        id=member.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone=user.phone,
        role=member.role,
        is_active=member.is_active,
        last_login_at=user.last_login_at,
        created_at=member.created_at,
    )


async def remove_tenant_member(
    db: AsyncSession,
    *,
    tenant: Tenant,
    actor_user_id: uuid.UUID,
    actor_role: str,
    member_id: uuid.UUID,
    ip_address: str | None = None,
) -> dict[str, object]:
    row = (
        await db.execute(
            select(TenantMember, User)
            .join(User, TenantMember.user_id == User.id)
            .where(
                TenantMember.id == member_id,
                TenantMember.tenant_id == tenant.id,
            )
        )
    ).first()
    if row is None:
        raise NotFoundAppError("租户成员不存在", error_code="MEMBER_NOT_FOUND")
    member, user = row

    if member.role == MemberRole.OWNER.value and actor_role != MemberRole.OWNER.value:
        raise ForbiddenAppError(
            "仅拥有者（OWNER）可移除其他拥有者",
            error_code="ROLE_FORBIDDEN",
        )

    if member.role == MemberRole.OWNER.value and member.is_active:
        owner_count = int(
            (
                await db.execute(
                    select(func.count(TenantMember.id)).where(
                        TenantMember.tenant_id == tenant.id,
                        TenantMember.role == MemberRole.OWNER.value,
                        TenantMember.is_active.is_(True),
                    )
                )
            ).scalar_one()
        )
        if owner_count <= 1:
            raise ConflictAppError(
                "至少需保留一位活跃的租户拥有者（OWNER）",
                error_code="LAST_OWNER_REQUIRED",
            )

    before = {"email": user.email, "full_name": user.full_name, "role": member.role}
    await db.delete(member)
    await db.flush()

    await record_audit(
        db,
        tenant_id=tenant.id,
        book_id=None,
        actor_user_id=actor_user_id,
        action="MEMBER_REMOVED",
        entity_type="TENANT_MEMBER",
        entity_id=member_id,
        before_data=before,
        ip_address=ip_address,
    )
    await db.commit()
    return {"removed": True, "member_id": str(member_id)}


async def _ensure_default_tax_policies(db: AsyncSession) -> int:
    bundle = load_tax_policies()
    with bypass_scope():
        existing_rows = (
            await db.execute(select(TaxPolicyVersion.policy_code, TaxPolicyVersion.version))
        ).all()
    existing_keys = {(code, ver) for code, ver in existing_rows}

    for policy in bundle.policies:
        if (policy.policy_code, policy.version) not in existing_keys:
            db.add(
                TaxPolicyVersion(
                    policy_code=policy.policy_code,
                    version=policy.version,
                    name=policy.name,
                    effective_from=policy.effective_from,
                    effective_to=policy.effective_to,
                    rules=policy.rules,
                    is_active=policy.is_active,
                )
            )
    await db.flush()
    return len(bundle.policies)


async def create_book_with_seeds(
    db: AsyncSession,
    *,
    tenant: Tenant,
    actor_user_id: uuid.UUID,
    payload: CreateBookRequest,
    ip_address: str | None = None,
) -> BookCreatedResponse:
    """一键建账：原子创建账套、启用期间、完整标准科目树与默认税收政策。"""
    await enforce_book_quota(db, tenant)

    existing = (
        await db.execute(
            select(Book).where(
                Book.tenant_id == tenant.id,
                Book.credit_code == payload.credit_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictAppError(
            "该统一社会信用代码在本租户下已建账",
            error_code="BOOK_CREDIT_CODE_EXISTS",
        )

    vat_freq = payload.vat_filing_frequency or (
        "QUARTERLY" if payload.taxpayer_type == "SMALL_SCALE" else "MONTHLY"
    )
    book = Book(
        tenant_id=tenant.id,
        name=payload.name,
        credit_code=payload.credit_code,
        accounting_standard=payload.accounting_standard,
        taxpayer_type=payload.taxpayer_type,
        vat_filing_frequency=vat_freq,
        start_period=payload.start_period,
        current_period=payload.start_period,
        base_currency="CNY",
        region_code=payload.region_code,
        status="ACTIVE",
        opening_balanced=False,
        opening_locked=False,
    )
    db.add(book)
    await db.flush()

    year, month = (int(part) for part in payload.start_period.split("-"))
    db.add(
        FiscalPeriod(
            tenant_id=tenant.id,
            book_id=book.id,
            period=payload.start_period,
            year=year,
            month=month,
            status="OPEN",
        )
    )

    coa = load_chart_of_accounts(payload.accounting_standard)
    code_to_account: dict[str, Account] = {}
    levels: dict[int, list] = {}
    for acct_seed in sorted(coa.accounts, key=lambda a: (a.level, a.code)):
        levels.setdefault(acct_seed.level, []).append(acct_seed)

    # 按层级分批写入，仅 3 次 flush 即可建立完整自引用科目树
    for level_no in sorted(levels.keys()):
        batch: list[Account] = []
        for acct_seed in levels[level_no]:
            parent = code_to_account.get(acct_seed.parent_code) if acct_seed.parent_code else None
            acct = Account(
                tenant_id=tenant.id,
                book_id=book.id,
                code=acct_seed.code,
                name=acct_seed.name,
                parent_id=parent.id if parent else None,
                level=acct_seed.level,
                category=acct_seed.category,
                normal_balance=acct_seed.normal_balance,
                is_leaf=acct_seed.is_leaf,
                aux_types=list(acct_seed.aux_types),
                cash_flow_flag=acct_seed.cash_flow_flag,
                is_active=True,
                is_system=True,
            )
            batch.append(acct)
            code_to_account[acct.code] = acct
        db.add_all(batch)
        await db.flush()

    tax_policies_count = await _ensure_default_tax_policies(db)
    leaf_count = sum(1 for a in coa.accounts if a.is_leaf)

    await record_audit(
        db,
        tenant_id=tenant.id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BOOK_CREATED",
        entity_type="BOOK",
        entity_id=book.id,
        after_data={
            "name": book.name,
            "credit_code": book.credit_code,
            "accounting_standard": book.accounting_standard,
            "taxpayer_type": book.taxpayer_type,
            "start_period": book.start_period,
            "seeded_accounts_count": len(coa.accounts),
        },
        ip_address=ip_address,
    )

    base_resp = _to_book_response(book)
    return BookCreatedResponse(
        **base_resp.model_dump(),
        seeded_accounts_count=len(coa.accounts),
        seeded_leaf_accounts_count=leaf_count,
        seeded_tax_policies_count=tax_policies_count,
        initial_period=payload.start_period,
    )


async def update_book(
    db: AsyncSession,
    *,
    tenant: Tenant | None = None,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: UpdateBookRequest,
    ip_address: str | None = None,
) -> BookResponse:
    before = {
        "name": book.name,
        "region_code": book.region_code,
        "vat_filing_frequency": book.vat_filing_frequency,
        "status": book.status,
    }
    if payload.status == "ACTIVE" and book.status == "ARCHIVED":
        owner_tenant = tenant
        if owner_tenant is None:
            with bypass_scope():
                owner_tenant = (
                    await db.execute(select(Tenant).where(Tenant.id == book.tenant_id))
                ).scalar_one()
        await enforce_book_quota(db, owner_tenant)

    if payload.name is not None:
        book.name = payload.name.strip()
    if payload.region_code is not None:
        book.region_code = payload.region_code.strip()
    if payload.vat_filing_frequency is not None:
        book.vat_filing_frequency = payload.vat_filing_frequency
    if payload.status is not None:
        book.status = payload.status
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BOOK_UPDATED",
        entity_type="BOOK",
        entity_id=book.id,
        before_data=before,
        after_data={
            "name": book.name,
            "region_code": book.region_code,
            "vat_filing_frequency": book.vat_filing_frequency,
            "status": book.status,
        },
        ip_address=ip_address,
    )
    await db.refresh(book)
    resp = _to_book_response(book)
    await db.commit()
    return resp


async def purge_book_records(db: AsyncSession, book_id: uuid.UUID) -> list[str]:
    """按外键依赖逆序彻底删除指定账套及其全部子表记录（不提交事务）。

    返回待尽力清理的 S3 对象键列表。
    """
    s3_keys: set[str] = set()
    with bypass_scope():
        att_keys = (
            await db.execute(
                select(VoucherAttachment.storage_key).where(
                    VoucherAttachment.book_id == book_id,
                    VoucherAttachment.storage_key.is_not(None),
                )
            )
        ).scalars().all()
        inv_keys = (
            await db.execute(
                select(Invoice.storage_key).where(
                    Invoice.book_id == book_id,
                    Invoice.storage_key.is_not(None),
                )
            )
        ).scalars().all()
        bank_keys = (
            await db.execute(
                select(BankTransaction.source_storage_key).where(
                    BankTransaction.book_id == book_id,
                    BankTransaction.source_storage_key.is_not(None),
                )
            )
        ).scalars().all()
        contract_keys = (
            await db.execute(
                select(Contract.storage_key).where(
                    Contract.book_id == book_id,
                    Contract.storage_key.is_not(None),
                )
            )
        ).scalars().all()
        for k in (*att_keys, *inv_keys, *bank_keys, *contract_keys):
            if k:
                s3_keys.add(k)

        # 0. 业务合同及核销关联（须在删除税务/银行/发票前清理）
        await db.execute(
            delete(ContractPaymentLink).where(ContractPaymentLink.book_id == book_id)
        )
        await db.execute(
            delete(ContractInvoiceLink).where(ContractInvoiceLink.book_id == book_id)
        )
        await db.execute(delete(ContractMilestone).where(ContractMilestone.book_id == book_id))
        await db.execute(delete(Contract).where(Contract.book_id == book_id))

        # 1. 税务中心与股东往来/实缴资本
        await db.execute(delete(TaxFilingChecklist).where(TaxFilingChecklist.book_id == book_id))
        await db.execute(
            delete(OwnerCapitalContribution).where(OwnerCapitalContribution.book_id == book_id)
        )
        await db.execute(
            delete(OwnerCapitalProfile).where(OwnerCapitalProfile.book_id == book_id)
        )
        await db.execute(delete(OwnerTransaction).where(OwnerTransaction.book_id == book_id))
        await db.execute(delete(TaxHealthScan).where(TaxHealthScan.book_id == book_id))
        await db.execute(delete(StampDutyEntry).where(StampDutyEntry.book_id == book_id))
        await db.execute(delete(CitAdjustment).where(CitAdjustment.book_id == book_id))
        await db.execute(delete(TaxFiling).where(TaxFiling.book_id == book_id))
        await db.execute(delete(BookTaxProfile).where(BookTaxProfile.book_id == book_id))

        # 2. 薪酬个税
        await db.execute(delete(PayrollItem).where(PayrollItem.book_id == book_id))
        await db.execute(delete(PayrollRun).where(PayrollRun.book_id == book_id))
        await db.execute(delete(Employee).where(Employee.book_id == book_id))

        # 3. 固定资产
        await db.execute(delete(DepreciationRecord).where(DepreciationRecord.book_id == book_id))
        await db.execute(delete(FixedAssetChange).where(FixedAssetChange.book_id == book_id))
        await db.execute(delete(FixedAsset).where(FixedAsset.book_id == book_id))

        # 4. 银行流水（先断开自引用配对）
        await db.execute(
            update(BankTransaction)
            .where(BankTransaction.book_id == book_id)
            .values(transfer_pair_id=None)
        )
        await db.execute(delete(BankTransaction).where(BankTransaction.book_id == book_id))
        await db.execute(
            delete(BankClassificationRule).where(BankClassificationRule.book_id == book_id)
        )
        await db.execute(delete(BankAccount).where(BankAccount.book_id == book_id))

        # 5. 数电票
        await db.execute(delete(InvoiceItem).where(InvoiceItem.book_id == book_id))
        await db.execute(delete(Invoice).where(Invoice.book_id == book_id))

        # 6. 总账凭证与科目（先断开红冲与科目自引用）
        await db.execute(delete(VoucherAttachment).where(VoucherAttachment.book_id == book_id))
        await db.execute(delete(VoucherLine).where(VoucherLine.book_id == book_id))
        await db.execute(
            update(Voucher).where(Voucher.book_id == book_id).values(reversal_of_id=None)
        )
        await db.execute(delete(Voucher).where(Voucher.book_id == book_id))
        await db.execute(
            delete(PeriodAccountBalance).where(PeriodAccountBalance.book_id == book_id)
        )
        await db.execute(delete(TransactionLock).where(TransactionLock.book_id == book_id))
        await db.execute(update(Account).where(Account.book_id == book_id).values(parent_id=None))
        await db.execute(delete(Account).where(Account.book_id == book_id))

        # 7. 账套基础元数据与幂等键
        await db.execute(delete(AuxiliaryItem).where(AuxiliaryItem.book_id == book_id))
        await db.execute(delete(FiscalPeriod).where(FiscalPeriod.book_id == book_id))
        await db.execute(
            delete(IdempotencyRecord).where(IdempotencyRecord.scope_key == f"book:{book_id}")
        )

        # 8. 删除账套本体（AuditLog.book_id 通过 ON DELETE SET NULL 保留留痕）
        await db.execute(delete(Book).where(Book.id == book_id))

    return sorted(s3_keys)


async def delete_book_permanently(
    db: AsyncSession,
    *,
    tenant: Tenant,
    book: Book,
    actor_user: User,
    confirm_name: str,
    password: str,
    ip_address: str | None = None,
) -> dict[str, object]:
    if confirm_name.strip() != book.name:
        raise ValidationAppError(
            "输入的企业账套名称不匹配，已取消删除",
            error_code="CONFIRM_NAME_MISMATCH",
        )
    if not verify_password(password, actor_user.password_hash):
        raise AppException("当前登录密码不正确", error_code="INVALID_PASSWORD", status_code=401)

    book_id = book.id
    book_name = book.name
    await record_audit(
        db,
        tenant_id=tenant.id,
        book_id=None,
        actor_user_id=actor_user.id,
        action="BOOK_DELETED",
        entity_type="BOOK",
        entity_id=book_id,
        before_data={
            "name": book.name,
            "credit_code": book.credit_code,
            "current_period": book.current_period,
            "accounting_standard": book.accounting_standard,
        },
        ip_address=ip_address,
    )
    s3_keys = await purge_book_records(db, book_id)
    await db.commit()

    for key in s3_keys:
        with contextlib.suppress(Exception):
            await delete_object(key)

    return {"deleted": True, "book_id": str(book_id), "book_name": book_name}


async def create_sub_account(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateAccountRequest,
    ip_address: str | None = None,
) -> Account:
    if payload.parent_id is not None:
        parent = (
            await db.execute(select(Account).where(Account.id == payload.parent_id))
        ).scalar_one_or_none()
    elif payload.parent_code:
        parent = (
            await db.execute(select(Account).where(Account.code == payload.parent_code.strip()))
        ).scalar_one_or_none()
    else:
        raise ValidationAppError("新增子科目必须指定上级科目（parent_id 或 parent_code）")

    if parent is None:
        raise NotFoundAppError("上级科目不存在", error_code="PARENT_ACCOUNT_NOT_FOUND")

    if not payload.code.startswith(parent.code) or len(payload.code) <= len(parent.code):
        raise ValidationAppError(
            f"子科目编码必须以上级编码 {parent.code} 开头且位数更长",
            error_code="INVALID_SUBACCOUNT_CODE",
        )

    dup = (
        await db.execute(select(Account).where(Account.code == payload.code))
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictAppError(f"科目编码 {payload.code} 已存在", error_code="ACCOUNT_CODE_EXISTS")

    # 检查父科目是否已有凭证分录或非零期初/余额
    line_count = int(
        (
            await db.execute(
                select(func.count(VoucherLine.id)).where(VoucherLine.account_id == parent.id)
            )
        ).scalar_one()
    )
    if line_count > 0:
        raise ConflictAppError(
            "该上级科目已存在凭证分录，不能直接新增下级科目",
            error_code="PARENT_HAS_DATA",
        )

    nonzero_bal_count = int(
        (
            await db.execute(
                select(func.count(PeriodAccountBalance.id)).where(
                    PeriodAccountBalance.account_id == parent.id,
                    (PeriodAccountBalance.opening_debit != Decimal("0.00"))
                    | (PeriodAccountBalance.opening_credit != Decimal("0.00"))
                    | (PeriodAccountBalance.period_debit != Decimal("0.00"))
                    | (PeriodAccountBalance.period_credit != Decimal("0.00")),
                )
            )
        ).scalar_one()
    )
    if nonzero_bal_count > 0:
        raise ConflictAppError(
            "该上级科目已存在非零余额，不能直接新增下级科目",
            error_code="PARENT_HAS_DATA",
        )

    parent.is_leaf = False
    account = Account(
        tenant_id=book.tenant_id,
        book_id=book.id,
        code=payload.code,
        name=payload.name,
        parent_id=parent.id,
        level=parent.level + 1,
        category=parent.category,
        normal_balance=payload.normal_balance or parent.normal_balance,
        is_leaf=True,
        aux_types=list(payload.aux_types),
        cash_flow_flag=payload.cash_flow_flag or parent.cash_flow_flag,
        is_active=True,
        is_system=False,
    )
    db.add(account)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="ACCOUNT_CREATED",
        entity_type="ACCOUNT",
        entity_id=account.id,
        after_data={
            "code": account.code,
            "name": account.name,
            "parent_code": parent.code,
            "level": account.level,
        },
        ip_address=ip_address,
    )
    await db.commit()
    return account


async def update_account(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    account_id: uuid.UUID,
    payload: UpdateAccountRequest,
    ip_address: str | None = None,
) -> Account:
    account = (
        await db.execute(select(Account).where(Account.id == account_id))
    ).scalar_one_or_none()
    if account is None:
        raise NotFoundAppError("会计科目不存在", error_code="ACCOUNT_NOT_FOUND")

    before = {
        "name": account.name,
        "is_active": account.is_active,
        "aux_types": account.aux_types,
    }
    if payload.name is not None:
        account.name = payload.name.strip()
    if payload.is_active is not None:
        account.is_active = payload.is_active
    if payload.aux_types is not None:
        account.aux_types = list(payload.aux_types)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="ACCOUNT_UPDATED",
        entity_type="ACCOUNT",
        entity_id=account.id,
        before_data=before,
        after_data={
            "name": account.name,
            "is_active": account.is_active,
            "aux_types": account.aux_types,
        },
        ip_address=ip_address,
    )
    await db.commit()
    return account


async def create_aux_item(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateAuxItemRequest,
    ip_address: str | None = None,
) -> AuxiliaryItem:
    dup = (
        await db.execute(
            select(AuxiliaryItem).where(
                AuxiliaryItem.aux_type == payload.aux_type,
                AuxiliaryItem.code == payload.code,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictAppError(
            f"辅助核算 [{payload.aux_type}] 编码 {payload.code} 已存在",
            error_code="AUX_CODE_EXISTS",
        )

    item = AuxiliaryItem(
        tenant_id=book.tenant_id,
        book_id=book.id,
        aux_type=payload.aux_type,
        code=payload.code,
        name=payload.name,
        tax_no=payload.tax_no.strip() if payload.tax_no else None,
        contact_info=dict(payload.contact_info),
        is_active=True,
    )
    db.add(item)
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="AUX_ITEM_CREATED",
        entity_type="AUXILIARY_ITEM",
        entity_id=item.id,
        after_data={"aux_type": item.aux_type, "code": item.code, "name": item.name},
        ip_address=ip_address,
    )
    await db.commit()
    return item


async def update_aux_item(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: UpdateAuxItemRequest,
    ip_address: str | None = None,
) -> AuxiliaryItem:
    item = (
        await db.execute(select(AuxiliaryItem).where(AuxiliaryItem.id == item_id))
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundAppError("辅助核算档案不存在", error_code="AUX_ITEM_NOT_FOUND")

    before = {
        "name": item.name,
        "tax_no": item.tax_no,
        "is_active": item.is_active,
    }
    if payload.name is not None:
        item.name = payload.name.strip()
    if payload.tax_no is not None:
        item.tax_no = payload.tax_no.strip() or None
    if payload.contact_info is not None:
        item.contact_info = dict(payload.contact_info)
    if payload.is_active is not None:
        item.is_active = payload.is_active
    await db.flush()

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="AUX_ITEM_UPDATED",
        entity_type="AUXILIARY_ITEM",
        entity_id=item.id,
        before_data=before,
        after_data={"name": item.name, "tax_no": item.tax_no, "is_active": item.is_active},
        ip_address=ip_address,
    )
    await db.commit()
    return item
