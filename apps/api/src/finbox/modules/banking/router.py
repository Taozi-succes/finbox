"""银行流水 5 步状态机与期末银行余额调节表 HTTP 路由。"""

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.batch import BatchActionResult, run_batch_action
from finbox.core.database import get_db
from finbox.core.features import ensure_feature
from finbox.core.idempotency import execute_idempotent
from finbox.core.responses import ApiResponse, ForbiddenAppError, get_request_id, ok
from finbox.modules.auth.deps import AuthContext, get_book_context, require_book_roles
from finbox.modules.banking.importer import build_import_template_csv, build_import_template_xlsx
from finbox.modules.banking.schemas import (
    BankAccountResponse,
    BankImportResponse,
    BankPipelineActionRequest,
    BankReconciliationResponse,
    BankRuleResponse,
    BankStepSummaryResponse,
    BankTxnItem,
    BankTxnListPageResponse,
    BatchGenerateBankVouchersRequest,
    CreateBankAccountRequest,
    CreateBankRuleRequest,
    UpdateBankAccountRequest,
    UpdateBankTxnRequest,
)
from finbox.modules.banking.service import (
    classify_transactions,
    create_bank_account,
    create_rule,
    delete_rule,
    detect_internal_transfers,
    generate_voucher_for_bank_txn,
    get_bank_reconciliation,
    get_transaction_detail,
    import_bank_statement,
    list_bank_accounts,
    list_rules,
    list_transactions,
    match_transactions,
    seed_default_rules,
    update_bank_account,
    update_transaction,
)

banking_router = APIRouter(prefix="/books/{book_id}", tags=["银行流水与余额调节表"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ---------------- 银行账户管理 ----------------


@banking_router.get(
    "/banking/accounts",
    response_model=ApiResponse[list[BankAccountResponse]],
    summary="查询企业银行账户列表",
)
async def list_bank_accounts_route(
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[BankAccountResponse]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    return ok(await list_bank_accounts(db, book=ctx.book))


@banking_router.post(
    "/banking/accounts",
    response_model=ApiResponse[BankAccountResponse],
    status_code=201,
    summary="新增企业银行账户（并自动初始化默认归类规则）",
)
async def create_bank_account_route(
    payload: CreateBankAccountRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankAccountResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    result = await create_bank_account(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(result, message="银行账户已创建")


@banking_router.put(
    "/banking/accounts/{bank_account_id}",
    response_model=ApiResponse[BankAccountResponse],
    summary="更新银行账户信息及期初对账单余额",
)
async def update_bank_account_route(
    bank_account_id: uuid.UUID,
    payload: UpdateBankAccountRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankAccountResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    result = await update_bank_account(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        bank_account_id=bank_account_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(result, message="银行账户已更新")


# ---------------- 归类规则模板 ----------------


@banking_router.get(
    "/banking/rules",
    response_model=ApiResponse[list[BankRuleResponse]],
    summary="查询银行流水自动归类规则",
)
async def list_bank_rules_route(
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[BankRuleResponse]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    return ok(await list_rules(db, book=ctx.book))


@banking_router.post(
    "/banking/rules",
    response_model=ApiResponse[BankRuleResponse],
    status_code=201,
    summary="新增银行流水自动归类规则",
)
async def create_bank_rule_route(
    payload: CreateBankRuleRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankRuleResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    result = await create_rule(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(result, message="归类规则已添加")


@banking_router.post(
    "/banking/rules/seed-defaults",
    response_model=ApiResponse[list[BankRuleResponse]],
    summary="按当前会计准则补充预置归类规则",
)
async def seed_default_rules_route(
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[BankRuleResponse]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    await seed_default_rules(db, book=ctx.book, only_if_empty=False)
    await db.commit()
    return ok(await list_rules(db, book=ctx.book), message="默认归类规则已同步")


@banking_router.delete(
    "/banking/rules/{rule_id}",
    response_model=ApiResponse[dict[str, bool]],
    summary="删除银行流水归类规则",
)
async def delete_bank_rule_route(
    rule_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    await delete_rule(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        rule_id=rule_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok({"deleted": True}, message="规则已删除")


# ---------------- 模板下载与 Step 1 导入 ----------------


@banking_router.get(
    "/banking/import-template",
    summary="下载标准银行流水导入模板（CSV / XLSX）",
)
async def download_import_template_route(
    format: str = Query(default="csv", pattern="^(csv|xlsx)$"),
    ctx: AuthContext = Depends(get_book_context),
) -> Response:
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    if format == "xlsx":
        data = build_import_template_xlsx()
        fname = quote("FinBox_银行流水导入模板.xlsx")
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{fname}"},
        )
    data = build_import_template_csv()
    fname = quote("FinBox_银行流水导入模板.csv")
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{fname}"},
    )


@banking_router.post(
    "/banking/import",
    response_model=ApiResponse[BankImportResponse],
    summary="Step 1：模板化导入银行流水（CSV / XLSX，SHA-256 防重）",
)
async def import_bank_statement_route(
    request: Request,
    bank_account_id: uuid.UUID = Form(...),
    bank_preset: str = Form(default="GENERIC"),
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankImportResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    data = await file.read()
    res = await import_bank_statement(
        db,
        tenant=ctx.tenant,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        bank_account_id=bank_account_id,
        file_name=file.filename or "statement.csv",
        content_type=file.content_type or "application/octet-stream",
        data=data,
        bank_preset=bank_preset,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(
        res,
        message=(
            f"流水导入完成：新增 {res.imported_count}，重复跳过 {res.duplicate_count}，"
            f"失败 {res.failed_count}"
        ),
    )


# ---------------- Steps 2 / 3 / 4 ----------------


@banking_router.post(
    "/banking/pipeline/classify",
    response_model=ApiResponse[BankStepSummaryResponse],
    summary="Step 2：按规则引擎批量自动归类",
)
async def classify_bank_txns_route(
    payload: BankPipelineActionRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankStepSummaryResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    res = await classify_transactions(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        bank_account_id=payload.bank_account_id,
        period=payload.period,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(res, message=f"规则归类完成：处理 {res.processed} 条，命中 {res.updated} 条")


@banking_router.post(
    "/banking/pipeline/match",
    response_model=ApiResponse[BankStepSummaryResponse],
    summary="Step 3：智能匹配已有数电票、已过账凭证与往来单位",
)
async def match_bank_txns_route(
    payload: BankPipelineActionRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankStepSummaryResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    res = await match_transactions(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        bank_account_id=payload.bank_account_id,
        period=payload.period,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(res, message=f"智能匹配完成：处理 {res.processed} 条，匹配 {res.updated} 条")


@banking_router.post(
    "/banking/pipeline/detect-transfers",
    response_model=ApiResponse[BankStepSummaryResponse],
    summary="Step 4：检测并排除跨银行账户内部互转",
)
async def detect_transfers_route(
    payload: BankPipelineActionRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankStepSummaryResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    res = await detect_internal_transfers(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        period=payload.period,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(res, message=f"互转检测完成：标记 {res.updated} 条内部互转流水")


# ---------------- 流水列表 / 详情 / 调整 ----------------


@banking_router.get(
    "/banking/transactions",
    response_model=ApiResponse[BankTxnListPageResponse],
    summary="分页查询银行流水及状态机汇总",
)
async def list_bank_txns_route(
    bank_account_id: uuid.UUID | None = Query(default=None),
    period: str | None = Query(default=None),
    status: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankTxnListPageResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    return ok(
        await list_transactions(
            db,
            book=ctx.book,
            bank_account_id=bank_account_id,
            period=period,
            status=status,
            direction=direction,
            keyword=keyword,
            limit=limit,
            offset=offset,
        )
    )


@banking_router.get(
    "/banking/transactions/{txn_id}",
    response_model=ApiResponse[BankTxnItem],
    summary="查询单条银行流水详情（供凭证源单追溯）",
)
async def get_bank_txn_route(
    txn_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankTxnItem]:
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    return ok(await get_transaction_detail(db, txn_id=txn_id))


@banking_router.put(
    "/banking/transactions/{txn_id}",
    response_model=ApiResponse[BankTxnItem],
    summary="手工调整银行流水归类科目、状态或备注",
)
async def update_bank_txn_route(
    txn_id: uuid.UUID,
    payload: UpdateBankTxnRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT", "CASHIER")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankTxnItem]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    item = await update_transaction(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        txn_id=txn_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(item, message="流水已更新")


# ---------------- Step 5: 批量生凭证与期末银行余额调节表 ----------------


@banking_router.post(
    "/banking/transactions/batch-generate-vouchers",
    summary="Step 5A：一键批量将银行流水生成平衡凭证（SAVEPOINT 逐条失败报告）",
)
async def batch_generate_bank_vouchers_route(
    payload: BatchGenerateBankVouchersRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    if payload.auto_post and ctx.role not in {"OWNER", "ADMIN", "CHIEF_ACCOUNTANT"}:
        raise ForbiddenAppError(
            "仅主管会计及以上角色允许启用自动审核过账", error_code="ROLE_FORBIDDEN"
        )
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        async def _one(tid: uuid.UUID) -> str:
            return await generate_voucher_for_bank_txn(
                db,
                book=ctx.book,
                actor_user_id=ctx.user.id,
                txn_id=tid,
                options=payload,
                ip_address=ip,
            )

        res: BatchActionResult = await run_batch_action(
            db, action="BANK_BATCH_VOUCHER", item_ids=payload.txn_ids, handler=_one
        )
        return 200, {
            "code": "OK",
            "message": f"批量生凭证完成：成功 {res.succeeded}，失败 {res.failed}",
            "data": res.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/banking/transactions/batch-generate-vouchers",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@banking_router.get(
    "/banking/reconciliation",
    response_model=ApiResponse[BankReconciliationResponse],
    summary="Step 5B：生成期末银行余额调节表（含四类未达账项明细）",
)
async def bank_reconciliation_route(
    bank_account_id: uuid.UUID = Query(...),
    period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BankReconciliationResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "BANKING_PIPELINE")
    return ok(
        await get_bank_reconciliation(
            db, book=ctx.book, bank_account_id=bank_account_id, period=period
        )
    )
