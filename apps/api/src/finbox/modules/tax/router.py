"""Phase 7 全税种核算、纳税调整、印花税、风控体检与电子税局导出 API 路由。"""

import uuid
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.features import ensure_feature
from finbox.core.idempotency import execute_idempotent
from finbox.core.responses import ApiResponse, ForbiddenAppError, get_request_id, ok
from finbox.modules.auth.deps import AuthContext, get_book_context, require_book_roles
from finbox.modules.tax.adapters import get_tax_adapter_status
from finbox.modules.tax.compensation_engine import simulate_owner_compensation
from finbox.modules.tax.schemas import (
    BookTaxProfileResponse,
    CitAdjustmentResponse,
    CitCalculateRequest,
    CreateCitAdjustmentRequest,
    CreateStampDutyEntryRequest,
    GenerateStampDutyVoucherRequest,
    GenerateTaxVouchersRequest,
    MarkTaxFilingFiledRequest,
    OwnerCompensationSimRequest,
    OwnerCompensationSimResponse,
    StampDutyListResponse,
    TaxCalendarResponse,
    TaxFilingDetailResponse,
    TaxFilingGuideResponse,
    TaxFilingSummaryItem,
    TaxHealthScanDetailResponse,
    TaxHealthScanRequest,
    TaxHealthScanSummaryItem,
    TaxVoucherSourceSummary,
    UpdateBookTaxProfileRequest,
    UpdateTaxChecklistRequest,
    VatCalculateRequest,
)
from finbox.modules.tax.service import (
    calculate_and_save_cit_filing,
    calculate_and_save_vat_filing,
    confirm_tax_filing,
    create_cit_adjustment,
    create_stamp_duty_entry,
    delete_cit_adjustment,
    delete_stamp_duty_entry,
    execute_tax_health_scan,
    export_stamp_duty_excel,
    export_tax_filing_excel,
    generate_stamp_duty_voucher,
    generate_tax_filing_vouchers,
    get_tax_calendar,
    get_tax_filing_detail,
    get_tax_filing_guide,
    get_tax_health_scan,
    get_tax_profile,
    get_tax_voucher_source_summary,
    list_cit_adjustments,
    list_stamp_duty_entries,
    list_tax_filings,
    list_tax_health_scans,
    mark_tax_filing_filed,
    reopen_tax_filing,
    update_tax_profile,
    upsert_tax_checklist_item,
)

tax_router = APIRouter(prefix="/books/{book_id}", tags=["全税种核算与申报"])

_CHIEF_ROLES = {"OWNER", "ADMIN", "CHIEF_ACCOUNTANT"}


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _ensure_chief_for_flag(role: str | None, *, flag: bool, action_label: str) -> None:
    if flag and role not in _CHIEF_ROLES:
        raise ForbiddenAppError(
            f"仅主管会计、管理员或拥有者可执行：{action_label}",
            error_code="ROLE_FORBIDDEN",
        )


def _xlsx_response(filename: str, content: bytes) -> Response:
    encoded = quote(filename)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


# ---------------- 适配器 / 税务档案 / 征期日历 ----------------


@tax_router.get(
    "/tax/adapters",
    response_model=ApiResponse[dict[str, object]],
    summary="查询乐企/第三方税务开放平台直连适配器状态",
)
async def get_tax_adapters_route(
    ctx: AuthContext = Depends(get_book_context),
) -> ApiResponse[dict[str, object]]:
    ensure_feature(ctx.tenant, "TAX_PREP")
    return ok(get_tax_adapter_status())


@tax_router.get(
    "/tax/profile",
    response_model=ApiResponse[BookTaxProfileResponse],
    summary="查询当前账套税务档案与风控阈值配置",
)
async def get_tax_profile_route(
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BookTaxProfileResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    data = await get_tax_profile(db, book=ctx.book)
    await db.commit()
    return ok(data)


@tax_router.put(
    "/tax/profile",
    response_model=ApiResponse[BookTaxProfileResponse],
    summary="更新当前账套税务档案（城建地区档次、优惠模式、风控阈值等）",
)
async def update_tax_profile_route(
    payload: UpdateBookTaxProfileRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BookTaxProfileResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    data = await update_tax_profile(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(data, message="税务档案已更新")


@tax_router.get(
    "/tax/calendar",
    response_model=ApiResponse[TaxCalendarResponse],
    summary="查询年度征期日历及各税种申报进度",
)
async def get_tax_calendar_route(
    year: int | None = Query(default=None, ge=2000, le=2100),
    as_of: date | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxCalendarResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    data = await get_tax_calendar(db, book=ctx.book, year=year, as_of=as_of)
    await db.commit()
    return ok(data)


# ---------------- 增值税 / 企税核算与申报底稿 ----------------


@tax_router.post(
    "/tax/vat/calculate",
    summary="自动取数并测算保存增值税及附加税费申报底稿（支持幂等键）",
)
async def calc_vat_route(
    payload: VatCalculateRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await calculate_and_save_vat_filing(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=ip,
        )
        return 200, {
            "code": "OK",
            "message": f"{detail.period_key} 增值税及附加税费底稿已计算",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/tax/vat/calculate",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@tax_router.post(
    "/tax/cit/calculate",
    summary="自动取数并测算保存企业所得税月季预缴（A类）申报底稿",
)
async def calc_cit_route(
    payload: CitCalculateRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await calculate_and_save_cit_filing(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=ip,
        )
        return 200, {
            "code": "OK",
            "message": f"{detail.period_key} 企业所得税预缴底稿已计算",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/tax/cit/calculate",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@tax_router.get(
    "/tax/filings",
    response_model=ApiResponse[list[TaxFilingSummaryItem]],
    summary="查询税务申报底稿列表",
)
async def list_filings_route(
    tax_type: str | None = Query(default=None),
    tax_year: int | None = Query(default=None, ge=2000, le=2100),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[TaxFilingSummaryItem]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    return ok(await list_tax_filings(db, book=ctx.book, tax_type=tax_type, tax_year=tax_year))


@tax_router.get(
    "/tax/filings/{filing_id}",
    response_model=ApiResponse[TaxFilingDetailResponse],
    summary="查询单个税务申报底稿详情",
)
async def get_filing_route(
    filing_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxFilingDetailResponse]:
    ensure_feature(ctx.tenant, "TAX_PREP")
    return ok(await get_tax_filing_detail(db, filing_id=filing_id))


@tax_router.post(
    "/tax/filings/{filing_id}/confirm",
    response_model=ApiResponse[TaxFilingDetailResponse],
    summary="确认申报底稿（锁定测算结果以备生凭证与导出）",
)
async def confirm_filing_route(
    filing_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxFilingDetailResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    data = await confirm_tax_filing(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        filing_id=filing_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(data, message="申报底稿已确认")


@tax_router.post(
    "/tax/filings/{filing_id}/reopen",
    response_model=ApiResponse[TaxFilingDetailResponse],
    summary="撤回已确认申报底稿至草稿（仅主管会计及以上）",
)
async def reopen_filing_route(
    filing_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxFilingDetailResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    data = await reopen_tax_filing(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        filing_id=filing_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(data, message="申报底稿已退回草稿")


@tax_router.post(
    "/tax/filings/{filing_id}/mark-filed",
    response_model=ApiResponse[TaxFilingDetailResponse],
    summary="登记已申报及电子税局回执号（可选自动启用 TAX 税期锁账）",
)
async def mark_filed_route(
    filing_id: uuid.UUID,
    payload: MarkTaxFilingFiledRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxFilingDetailResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    _ensure_chief_for_flag(
        ctx.role, flag=payload.lock_tax_period, action_label="启用申报税期自动锁账"
    )
    data = await mark_tax_filing_filed(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        filing_id=filing_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(data, message="已登记完成申报")


@tax_router.post(
    "/tax/filings/{filing_id}/generate-vouchers",
    summary="基于已确认底稿生成计提/缴税记账凭证",
)
async def generate_filing_vouchers_route(
    filing_id: uuid.UUID,
    payload: GenerateTaxVouchersRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    _ensure_chief_for_flag(ctx.role, flag=payload.auto_post, action_label="自动审核过账税务凭证")
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await generate_tax_filing_vouchers(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            filing_id=filing_id,
            payload=payload,
            ip_address=ip,
        )
        return 200, {
            "code": "OK",
            "message": f"{detail.period_key} 税务凭证已生成",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/tax/filings/{filing_id}/generate-vouchers",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@tax_router.get(
    "/tax/filings/{filing_id}/export/excel",
    summary="导出电子税务局同口径 Excel 申报底稿与填报核对指引包",
)
async def export_filing_excel_route(
    filing_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    filename, content = await export_tax_filing_excel(db, book=ctx.book, filing_id=filing_id)
    return _xlsx_response(filename, content)


# ---------------- 企业所得税纳税调整台账 ----------------


@tax_router.get(
    "/tax/cit/adjustments",
    response_model=ApiResponse[list[CitAdjustmentResponse]],
    summary="查询企业所得税纳税调整台账",
)
async def list_cit_adj_route(
    tax_year: int | None = Query(default=None, ge=2000, le=2100),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[CitAdjustmentResponse]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    return ok(await list_cit_adjustments(db, book=ctx.book, tax_year=tax_year))


@tax_router.post(
    "/tax/cit/adjustments",
    status_code=201,
    response_model=ApiResponse[CitAdjustmentResponse],
    summary="新增企业所得税纳税调增/调减/弥补亏损记录",
)
async def create_cit_adj_route(
    payload: CreateCitAdjustmentRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CitAdjustmentResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    data = await create_cit_adjustment(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(data, message="纳税调整记录已添加")


@tax_router.delete(
    "/tax/cit/adjustments/{adj_id}",
    response_model=ApiResponse[dict[str, str]],
    summary="删除企业所得税纳税调整记录",
)
async def delete_cit_adj_route(
    adj_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, str]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    await delete_cit_adjustment(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        adj_id=adj_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok({"deleted": str(adj_id)}, message="纳税调整记录已删除")


# ---------------- 印花税与财产行为税 ----------------


@tax_router.get(
    "/tax/stamp-duty",
    response_model=ApiResponse[StampDutyListResponse],
    summary="查询印花税及财产和行为税税源台账",
)
async def list_stamp_duty_route(
    period: str | None = Query(default=None),
    tax_kind: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[StampDutyListResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    return ok(await list_stamp_duty_entries(db, book=ctx.book, period=period, tax_kind=tax_kind))


@tax_router.post(
    "/tax/stamp-duty",
    summary="登记印花税或财产行为税税源明细（自动套用税率与六税两费减半）",
)
async def create_stamp_duty_route(
    payload: CreateStampDutyEntryRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        entry = await create_stamp_duty_entry(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=ip,
        )
        return 201, {
            "code": "OK",
            "message": f"税源明细「{entry.tax_item_name}」已登记",
            "data": entry.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/tax/stamp-duty",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@tax_router.delete(
    "/tax/stamp-duty/{entry_id}",
    response_model=ApiResponse[dict[str, str]],
    summary="删除未生凭证的印花税/财产行为税税源记录",
)
async def delete_stamp_duty_route(
    entry_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, str]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    await delete_stamp_duty_entry(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        entry_id=entry_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok({"deleted": str(entry_id)}, message="税源记录已删除")


@tax_router.post(
    "/tax/stamp-duty/generate-voucher",
    summary="汇总选中的税源记录生成计提凭证",
)
async def generate_stamp_duty_voucher_route(
    payload: GenerateStampDutyVoucherRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    _ensure_chief_for_flag(ctx.role, flag=payload.auto_post, action_label="自动审核过账税务凭证")
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        data = await generate_stamp_duty_voucher(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=ip,
        )
        return 200, {
            "code": "OK",
            "message": "印花税及财产行为税计提凭证已生成",
            "data": data.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/tax/stamp-duty/generate-voucher",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@tax_router.get(
    "/tax/stamp-duty/export/excel",
    summary="导出电子税局财产和行为税税源明细 Excel",
)
async def export_stamp_duty_excel_route(
    period: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    filename, content = await export_stamp_duty_excel(db, book=ctx.book, period=period)
    return _xlsx_response(filename, content)


# ---------------- 税务风控体检（PRO+） ----------------


@tax_router.post(
    "/tax/health-scan",
    response_model=ApiResponse[TaxHealthScanDetailResponse],
    summary="执行 8 项定量税务风险体检（PRO 及以上套餐）",
)
async def run_health_scan_route(
    payload: TaxHealthScanRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxHealthScanDetailResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_HEALTH_SCAN")
    data = await execute_tax_health_scan(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        period=payload.period,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(data, message=f"{payload.period} 税务风控体检完成（得分 {data.score}）")


@tax_router.get(
    "/tax/health-scans",
    response_model=ApiResponse[list[TaxHealthScanSummaryItem]],
    summary="查询历史税务风控体检报告列表",
)
async def list_health_scans_route(
    period: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[TaxHealthScanSummaryItem]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_HEALTH_SCAN")
    return ok(await list_tax_health_scans(db, book=ctx.book, period=period))


@tax_router.get(
    "/tax/health-scans/{scan_id}",
    response_model=ApiResponse[TaxHealthScanDetailResponse],
    summary="查询单份税务风控体检详情",
)
async def get_health_scan_route(
    scan_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxHealthScanDetailResponse]:
    ensure_feature(ctx.tenant, "TAX_HEALTH_SCAN")
    return ok(await get_tax_health_scan(db, scan_id=scan_id))


# ---------------- 凭证源单追溯 ----------------


@tax_router.get(
    "/tax/source-summary/{source_id}",
    response_model=ApiResponse[TaxVoucherSourceSummary],
    summary="查询税务凭证对应的申报底稿或印花税源单摘要",
)
async def get_tax_source_summary_route(
    source_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxVoucherSourceSummary]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    return ok(await get_tax_voucher_source_summary(db, book=ctx.book, source_id=source_id))


# ---------------- 报税待办清单与电子税局栏次照抄表 ----------------


@tax_router.get(
    "/tax/filing-guide",
    response_model=ApiResponse[TaxFilingGuideResponse],
    summary="查询月/季报税待办清单及电子税局栏次照抄数据",
)
async def get_tax_filing_guide_route(
    period: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxFilingGuideResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    data = await get_tax_filing_guide(db, book=ctx.book, period=period)
    await db.commit()
    return ok(data)


@tax_router.put(
    "/tax/filing-guide/checklist",
    response_model=ApiResponse[TaxFilingGuideResponse],
    summary="更新报税待办清单完成状态与电子税局回执号",
)
async def update_tax_checklist_route(
    payload: UpdateTaxChecklistRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TaxFilingGuideResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    data = await upsert_tax_checklist_item(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(data, message="报税待办状态已保存")


# ---------------- 老板拿钱最优税负模拟器 ----------------


@tax_router.post(
    "/tax/owner-compensation-sim",
    response_model=ApiResponse[OwnerCompensationSimResponse],
    summary="对比工资、年终奖与分红组合的企税+个税综合税负（纯 Decimal 只读测算）",
)
async def simulate_owner_comp_route(
    payload: OwnerCompensationSimRequest,
    ctx: AuthContext = Depends(get_book_context),
) -> ApiResponse[OwnerCompensationSimResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "TAX_PREP")
    result = simulate_owner_compensation(
        pre_tax_profit_before_salary=payload.pre_tax_profit_before_salary,
        annual_social_security_personal=payload.annual_social_security_personal,
        annual_social_security_company=payload.annual_social_security_company,
        annual_special_additional_deduction=payload.annual_special_additional_deduction,
        annual_basic_deduction=payload.annual_basic_deduction,
        cit_small_low_profit_eligible=payload.cit_small_low_profit_eligible,
        custom_monthly_salary=payload.custom_monthly_salary,
        custom_annual_bonus=payload.custom_annual_bonus,
    )
    return ok(OwnerCompensationSimResponse.model_validate(result))
