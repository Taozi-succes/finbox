"""多租户、账套初始化、会计科目、辅助核算、期初余额与审计日志 HTTP 路由。"""

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.features import get_plan_catalog
from finbox.core.idempotency import execute_idempotent
from finbox.core.responses import ApiResponse, get_request_id, ok
from finbox.models.audit import AuditLog
from finbox.models.book import AuxiliaryItem, Book
from finbox.models.ledger import Account
from finbox.modules.auth.deps import (
    AuthContext,
    get_book_context,
    get_tenant_context,
    require_book_roles,
    require_roles,
)
from finbox.modules.tenant.book_service import (
    _to_book_response,
    activate_system_license,
    add_tenant_member,
    create_aux_item,
    create_book_with_seeds,
    create_sub_account,
    delete_book_permanently,
    get_license_status,
    get_tenant_detail,
    list_tenant_members,
    remove_tenant_member,
    update_account,
    update_aux_item,
    update_book,
    update_tenant_member,
    update_tenant_subscription,
)
from finbox.modules.tenant.opening_service import (
    batch_upsert_opening_balances,
    get_opening_balances,
    run_trial_balance_check,
)
from finbox.modules.tenant.schemas import (
    AccountResponse,
    ActivateLicenseRequest,
    AddMemberRequest,
    AuditLogPageResponse,
    AuditLogResponse,
    AuxItemResponse,
    BatchUpdateOpeningBalancesRequest,
    BookResponse,
    CreateAccountRequest,
    CreateAuxItemRequest,
    CreateBookRequest,
    DeleteBookRequest,
    DeleteBookResponse,
    LicenseStatusSummary,
    MemberResponse,
    OpeningBalancesResponse,
    PlanCatalogItem,
    RemoveMemberResponse,
    TenantDetailResponse,
    TrialBalanceSummary,
    UpdateAccountRequest,
    UpdateAuxItemRequest,
    UpdateBookRequest,
    UpdateMemberRequest,
    UpdateSubscriptionRequest,
)

tenants_router = APIRouter(prefix="/tenants", tags=["租户与成员管理"])
books_router = APIRouter(prefix="/books", tags=["账套、科目与期初建账"])
audit_router = APIRouter(prefix="/audit-logs", tags=["操作审计日志"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _to_account_resp(acct: Account) -> AccountResponse:
    return AccountResponse(
        id=acct.id,
        code=acct.code,
        name=acct.name,
        parent_id=acct.parent_id,
        level=acct.level,
        category=acct.category,
        normal_balance=acct.normal_balance,
        is_leaf=acct.is_leaf,
        aux_types=list(acct.aux_types),
        cash_flow_flag=acct.cash_flow_flag,
        is_active=acct.is_active,
        is_system=acct.is_system,
    )


def _to_aux_resp(item: AuxiliaryItem) -> AuxItemResponse:
    return AuxItemResponse(
        id=item.id,
        aux_type=item.aux_type,
        code=item.code,
        name=item.name,
        tax_no=item.tax_no,
        contact_info=dict(item.contact_info),
        is_active=item.is_active,
        created_at=item.created_at,
    )


# ---------------- 租户与成员 RBAC ----------------


@tenants_router.get(
    "/current",
    response_model=ApiResponse[TenantDetailResponse],
    summary="获取当前租户套餐、配额与功能开关",
)
async def current_tenant(
    ctx: AuthContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TenantDetailResponse]:
    return ok(await get_tenant_detail(db, ctx.tenant))


@tenants_router.get(
    "/plans",
    response_model=ApiResponse[list[PlanCatalogItem]],
    summary="查询商业化套餐目录与默认配额矩阵",
)
async def list_plans(
    _ctx: AuthContext = Depends(get_tenant_context),
) -> ApiResponse[list[PlanCatalogItem]]:
    return ok([PlanCatalogItem.model_validate(item) for item in get_plan_catalog()])


@tenants_router.put(
    "/subscription",
    response_model=ApiResponse[TenantDetailResponse],
    summary="变更订阅套餐、配额或续费延期（仅 OWNER / ADMIN）",
)
async def update_subscription(
    payload: UpdateSubscriptionRequest,
    request: Request,
    ctx: AuthContext = Depends(require_roles("OWNER", "ADMIN")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TenantDetailResponse]:
    updated = await update_tenant_subscription(
        db,
        tenant=ctx.tenant,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok(updated, message="订阅方案与配额已更新")


@tenants_router.get(
    "/license",
    response_model=ApiResponse[LicenseStatusSummary],
    summary="查询私有化离线 License 校验状态与本机指纹",
)
async def get_license_route(
    _ctx: AuthContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LicenseStatusSummary]:
    return ok(await get_license_status(db))


@tenants_router.post(
    "/license/activate",
    response_model=ApiResponse[LicenseStatusSummary],
    summary="上传并激活 Ed25519 离线签名 License（仅 OWNER / ADMIN）",
)
async def activate_license_route(
    payload: ActivateLicenseRequest,
    request: Request,
    ctx: AuthContext = Depends(require_roles("OWNER", "ADMIN")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LicenseStatusSummary]:
    status = await activate_system_license(
        db,
        tenant=ctx.tenant,
        actor_user_id=ctx.user.id,
        license_key=payload.license_key,
        ip_address=_client_ip(request),
    )
    return ok(status, message="离线 License 已激活并同步配额")


@tenants_router.get(
    "/members",
    response_model=ApiResponse[list[MemberResponse]],
    summary="列出当前租户成员与角色",
)
async def list_members(
    ctx: AuthContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[MemberResponse]]:
    return ok(await list_tenant_members(db, ctx.tenant))


@tenants_router.post(
    "/members",
    status_code=201,
    response_model=ApiResponse[MemberResponse],
    summary="添加租户成员（仅 OWNER / ADMIN）",
)
async def add_member(
    payload: AddMemberRequest,
    request: Request,
    ctx: AuthContext = Depends(require_roles("OWNER", "ADMIN")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[MemberResponse]:
    member = await add_tenant_member(
        db,
        tenant=ctx.tenant,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok(member, message="成员已添加")


@tenants_router.patch(
    "/members/{member_id}",
    response_model=ApiResponse[MemberResponse],
    summary="调整成员角色或启停状态（仅 OWNER / ADMIN）",
)
async def patch_member(
    member_id: uuid.UUID,
    payload: UpdateMemberRequest,
    request: Request,
    ctx: AuthContext = Depends(require_roles("OWNER", "ADMIN")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[MemberResponse]:
    member = await update_tenant_member(
        db,
        tenant=ctx.tenant,
        actor_user_id=ctx.user.id,
        actor_role=ctx.role,
        member_id=member_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok(member, message="成员已更新")


@tenants_router.delete(
    "/members/{member_id}",
    response_model=ApiResponse[RemoveMemberResponse],
    summary="将成员移出当前租户（仅 OWNER / ADMIN，保留历史审计记录）",
)
async def delete_member_route(
    member_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_roles("OWNER", "ADMIN")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[RemoveMemberResponse]:
    res = await remove_tenant_member(
        db,
        tenant=ctx.tenant,
        actor_user_id=ctx.user.id,
        actor_role=ctx.role,
        member_id=member_id,
        ip_address=_client_ip(request),
    )
    return ok(RemoveMemberResponse.model_validate(res), message="成员已移出工作区")


# ---------------- 企业账套 ----------------


@books_router.get(
    "",
    response_model=ApiResponse[list[BookResponse]],
    summary="获取当前租户下的全部企业账套",
)
async def list_books(
    _ctx: AuthContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[BookResponse]]:
    books = (
        await db.execute(select(Book).order_by(Book.created_at.desc()))
    ).scalars().all()
    return ok([_to_book_response(book) for book in books])


@books_router.post(
    "",
    status_code=201,
    summary="一键新建企业账套（支持 Idempotency-Key 幂等防重）",
)
async def create_book(
    payload: CreateBookRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    async def _op() -> tuple[int, dict]:
        created = await create_book_with_seeds(
            db,
            tenant=ctx.tenant,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=_client_ip(request),
        )
        envelope = {
            "code": "OK",
            "message": "账套初始化成功",
            "data": created.model_dump(mode="json"),
            "request_id": get_request_id(),
        }
        return 201, envelope

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"tenant:{ctx.tenant.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path="/api/v1/books",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@books_router.get(
    "/{book_id}",
    response_model=ApiResponse[BookResponse],
    summary="获取单个账套详情",
)
async def get_book(ctx: AuthContext = Depends(get_book_context)) -> ApiResponse[BookResponse]:
    assert ctx.book is not None
    return ok(_to_book_response(ctx.book))


@books_router.patch(
    "/{book_id}",
    response_model=ApiResponse[BookResponse],
    summary="更新账套基础信息",
)
async def patch_book(
    payload: UpdateBookRequest,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BookResponse]:
    assert ctx.book is not None
    updated = await update_book(
        db,
        tenant=ctx.tenant,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok(updated, message="账套已更新")


@books_router.post(
    "/{book_id}/delete",
    response_model=ApiResponse[DeleteBookResponse],
    summary="彻底删除企业账套及其全部账务数据与附件（需名称+密码二次确认，仅 OWNER / ADMIN）",
)
async def delete_book_route(
    payload: DeleteBookRequest,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[DeleteBookResponse]:
    assert ctx.book is not None
    res = await delete_book_permanently(
        db,
        tenant=ctx.tenant,
        book=ctx.book,
        actor_user=ctx.user,
        confirm_name=payload.confirm_name,
        password=payload.password,
        ip_address=_client_ip(request),
    )
    return ok(DeleteBookResponse.model_validate(res), message="企业账套已彻底删除")


# ---------------- 会计科目 ----------------


@books_router.get(
    "/{book_id}/accounts",
    response_model=ApiResponse[list[AccountResponse]],
    summary="查询账套会计科目表",
)
async def list_accounts(
    category: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    leaf_only: bool = Query(default=False),
    active_only: bool = Query(default=False),
    _ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[AccountResponse]]:
    stmt = select(Account)
    if category:
        stmt = stmt.where(Account.category == category)
    if leaf_only:
        stmt = stmt.where(Account.is_leaf.is_(True))
    if active_only:
        stmt = stmt.where(Account.is_active.is_(True))
    if keyword:
        kw = f"%{keyword.strip()}%"
        stmt = stmt.where(or_(Account.code.ilike(kw), Account.name.ilike(kw)))
    accounts = (await db.execute(stmt.order_by(Account.code.asc()))).scalars().all()
    return ok([_to_account_resp(a) for a in accounts])


@books_router.post(
    "/{book_id}/accounts",
    status_code=201,
    response_model=ApiResponse[AccountResponse],
    summary="新增自定义末级子科目",
)
async def create_account_route(
    payload: CreateAccountRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AccountResponse]:
    assert ctx.book is not None
    acct = await create_sub_account(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok(_to_account_resp(acct), message="子科目已创建")


@books_router.patch(
    "/{book_id}/accounts/{account_id}",
    response_model=ApiResponse[AccountResponse],
    summary="修改科目名称、辅助核算或启停状态",
)
async def patch_account_route(
    account_id: uuid.UUID,
    payload: UpdateAccountRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AccountResponse]:
    assert ctx.book is not None
    acct = await update_account(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        account_id=account_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok(_to_account_resp(acct), message="科目已更新")


# ---------------- 五维辅助核算 ----------------


@books_router.get(
    "/{book_id}/aux-items",
    response_model=ApiResponse[list[AuxItemResponse]],
    summary="查询五维辅助核算档案",
)
async def list_aux_items(
    aux_type: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    active_only: bool = Query(default=False),
    _ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[AuxItemResponse]]:
    stmt = select(AuxiliaryItem)
    if aux_type:
        stmt = stmt.where(AuxiliaryItem.aux_type == aux_type)
    if active_only:
        stmt = stmt.where(AuxiliaryItem.is_active.is_(True))
    if keyword:
        kw = f"%{keyword.strip()}%"
        stmt = stmt.where(or_(AuxiliaryItem.code.ilike(kw), AuxiliaryItem.name.ilike(kw)))
    items = (
        await db.execute(stmt.order_by(AuxiliaryItem.aux_type.asc(), AuxiliaryItem.code.asc()))
    ).scalars().all()
    return ok([_to_aux_resp(item) for item in items])


@books_router.post(
    "/{book_id}/aux-items",
    status_code=201,
    response_model=ApiResponse[AuxItemResponse],
    summary="新增辅助核算档案",
)
async def create_aux_item_route(
    payload: CreateAuxItemRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AuxItemResponse]:
    assert ctx.book is not None
    item = await create_aux_item(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok(_to_aux_resp(item), message="辅助核算档案已创建")


@books_router.patch(
    "/{book_id}/aux-items/{item_id}",
    response_model=ApiResponse[AuxItemResponse],
    summary="更新辅助核算档案",
)
async def patch_aux_item_route(
    item_id: uuid.UUID,
    payload: UpdateAuxItemRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AuxItemResponse]:
    assert ctx.book is not None
    item = await update_aux_item(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        item_id=item_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    return ok(_to_aux_resp(item), message="辅助核算档案已更新")


# ---------------- 期初余额与试算平衡 ----------------


@books_router.get(
    "/{book_id}/opening-balances",
    response_model=ApiResponse[OpeningBalancesResponse],
    summary="查询账套期初余额表与实时试算平衡状态",
)
async def get_opening_balances_route(
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[OpeningBalancesResponse]:
    assert ctx.book is not None
    return ok(await get_opening_balances(db, ctx.book))


@books_router.put(
    "/{book_id}/opening-balances",
    summary="批量保存期初余额并返回试算平衡结果（支持 Idempotency-Key）",
)
async def put_opening_balances_route(
    payload: BatchUpdateOpeningBalancesRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None

    async def _op() -> tuple[int, dict]:
        result = await batch_upsert_opening_balances(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=_client_ip(request),
        )
        envelope = {
            "code": "OK",
            "message": "期初余额已保存",
            "data": result.model_dump(mode="json"),
            "request_id": get_request_id(),
        }
        return 200, envelope

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="PUT",
        path=f"/api/v1/books/{ctx.book.id}/opening-balances",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@books_router.post(
    "/{book_id}/opening-balances/trial-balance",
    response_model=ApiResponse[TrialBalanceSummary],
    summary="执行期初试算平衡与会计恒等式校验",
)
async def trial_balance_route(
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TrialBalanceSummary]:
    assert ctx.book is not None
    return ok(await run_trial_balance_check(db, ctx.book))


# ---------------- 审计日志 ----------------


@audit_router.get(
    "",
    response_model=ApiResponse[AuditLogPageResponse],
    summary="分页查询租户操作审计日志（OWNER / ADMIN / CHIEF_ACCOUNTANT）",
)
async def list_audit_logs(
    book_id: uuid.UUID | None = Query(default=None),
    action: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AuditLogPageResponse]:
    filters = [AuditLog.tenant_id == ctx.tenant.id]
    if book_id is not None:
        filters.append(AuditLog.book_id == book_id)
    if action:
        filters.append(AuditLog.action == action)
    if entity_type:
        filters.append(AuditLog.entity_type == entity_type)

    total = int(
        (await db.execute(select(func.count(AuditLog.id)).where(*filters))).scalar_one()
    )
    logs = (
        await db.execute(
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()

    return ok(
        AuditLogPageResponse(
            total=total,
            limit=limit,
            offset=offset,
            items=[
                AuditLogResponse(
                    id=log.id,
                    tenant_id=log.tenant_id,
                    book_id=log.book_id,
                    actor_user_id=log.actor_user_id,
                    action=log.action,
                    entity_type=log.entity_type,
                    entity_id=log.entity_id,
                    before_data=log.before_data,
                    after_data=log.after_data,
                    ip_address=log.ip_address,
                    request_id=log.request_id,
                    created_at=log.created_at,
                )
                for log in logs
            ],
        )
    )
