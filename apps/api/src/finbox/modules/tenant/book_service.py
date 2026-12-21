"""租户成员 RBAC、企业账套一键初始化、会计科目与辅助核算服务。"""

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.audit import record_audit
from finbox.core.features import (
    enforce_book_quota,
    enforce_member_quota,
    get_plan_features,
)
from finbox.core.responses import ConflictAppError, NotFoundAppError, ValidationAppError
from finbox.core.scope import bypass_scope
from finbox.core.security import hash_password
from finbox.models.book import AuxiliaryItem, Book, FiscalPeriod
from finbox.models.ledger import Account, PeriodAccountBalance, VoucherLine
from finbox.models.tax import TaxPolicyVersion
from finbox.models.tenant import MemberRole, Tenant, TenantMember, User
from finbox.modules.tenant.schemas import (
    AddMemberRequest,
    BookCreatedResponse,
    BookResponse,
    CreateAccountRequest,
    CreateAuxItemRequest,
    CreateBookRequest,
    MemberResponse,
    TenantDetailResponse,
    UpdateAccountRequest,
    UpdateAuxItemRequest,
    UpdateBookRequest,
    UpdateMemberRequest,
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


async def get_tenant_detail(db: AsyncSession, tenant: Tenant) -> TenantDetailResponse:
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
        storage_quota_mb=tenant.storage_quota_mb,
        features=get_plan_features(tenant.plan),
        expires_at=tenant.expires_at,
        created_at=tenant.created_at,
    )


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
    await db.commit()
    return _to_book_response(book)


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
