"""薪酬社保与个税累计预扣 API 路由。"""

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.features import ensure_feature
from finbox.core.idempotency import execute_idempotent
from finbox.core.responses import ApiResponse, ForbiddenAppError, get_request_id, ok
from finbox.modules.auth.deps import AuthContext, get_book_context, require_book_roles
from finbox.modules.payroll.schemas import (
    CreateEmployeeRequest,
    EmployeeResponse,
    EmployeeYtdLedgerResponse,
    GeneratePayrollRunRequest,
    GeneratePayrollVouchersRequest,
    PayrollRunDetailResponse,
    PayrollRunSummaryItem,
    ResignEmployeeRequest,
    UpdateEmployeeRequest,
    UpdatePayrollItemRequest,
)
from finbox.modules.payroll.service import (
    confirm_payroll_run,
    create_employee,
    export_payroll_iit_excel,
    generate_or_recalc_payroll_run,
    generate_payroll_vouchers,
    get_employee_ytd_ledger,
    get_payroll_run_detail,
    list_employees,
    list_payroll_runs,
    reopen_payroll_run,
    resign_employee,
    update_employee,
    update_payroll_item,
)

payroll_router = APIRouter(prefix="/books/{book_id}", tags=["薪酬社保与个税"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ---------------- 员工档案 ----------------


@payroll_router.get(
    "/payroll/employees",
    response_model=ApiResponse[list[EmployeeResponse]],
    summary="查询员工花名册、社保基数费率及专项附加扣除",
)
async def list_employees_route(
    status: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[EmployeeResponse]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    return ok(await list_employees(db, book=ctx.book, status=status))


@payroll_router.post(
    "/payroll/employees",
    summary="新增员工档案并自动绑定 EMPLOYEE 辅助核算档案",
)
async def create_employee_route(
    payload: CreateEmployeeRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        emp = await create_employee(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=ip,
        )
        return 201, {
            "code": "OK",
            "message": f"员工 {emp.emp_code} {emp.name} 已建档",
            "data": emp.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/payroll/employees",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@payroll_router.put(
    "/payroll/employees/{employee_id}",
    response_model=ApiResponse[EmployeeResponse],
    summary="更新员工薪资、社保公积金与专项附加扣除标准",
)
async def update_employee_route(
    employee_id: uuid.UUID,
    payload: UpdateEmployeeRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[EmployeeResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    emp = await update_employee(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        employee_id=employee_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(emp, message="员工档案已更新")


@payroll_router.post(
    "/payroll/employees/{employee_id}/resign",
    response_model=ApiResponse[EmployeeResponse],
    summary="办理员工离职并自动重算离职月及后续草稿工资表",
)
async def resign_employee_route(
    employee_id: uuid.UUID,
    payload: ResignEmployeeRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[EmployeeResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    emp = await resign_employee(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        employee_id=employee_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(emp, message=f"员工 {emp.name} 已办理离职")


@payroll_router.get(
    "/payroll/employees/{employee_id}/ytd",
    response_model=ApiResponse[EmployeeYtdLedgerResponse],
    summary="查询员工指定年度逐月累计预扣法个税明细台账",
)
async def get_employee_ytd_route(
    employee_id: uuid.UUID,
    year: int = Query(..., ge=2019, le=2100),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[EmployeeYtdLedgerResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    return ok(
        await get_employee_ytd_ledger(
            db, book=ctx.book, employee_id=employee_id, tax_year=year
        )
    )


# ---------------- 月度工资表与扣缴端导出 ----------------


@payroll_router.get(
    "/payroll/runs",
    response_model=ApiResponse[list[PayrollRunSummaryItem]],
    summary="查询历史月度工资表列表",
)
async def list_payroll_runs_route(
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[PayrollRunSummaryItem]]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    return ok(await list_payroll_runs(db, book=ctx.book))


@payroll_router.post(
    "/payroll/runs/generate",
    summary="一键生成或重算月度工资表与累计预扣个税（支持幂等键）",
)
async def generate_payroll_run_route(
    payload: GeneratePayrollRunRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await generate_or_recalc_payroll_run(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            payload=payload,
            ip_address=ip,
        )
        return 200, {
            "code": "OK",
            "message": f"{detail.period} 工资表已生成（共 {detail.employee_count} 人）",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/payroll/runs/generate",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@payroll_router.get(
    "/payroll/runs/{run_id}",
    response_model=ApiResponse[PayrollRunDetailResponse],
    summary="查询单期工资表明细与个税累计计算过程",
)
async def get_payroll_run_route(
    run_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PayrollRunDetailResponse]:
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    return ok(await get_payroll_run_detail(db, run_id=run_id))


@payroll_router.put(
    "/payroll/runs/{run_id}/items/{item_id}",
    response_model=ApiResponse[PayrollRunDetailResponse],
    summary="调整员工当月绩效/考勤/专项附加扣除并实时级联重算个税",
)
async def update_payroll_item_route(
    run_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: UpdatePayrollItemRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PayrollRunDetailResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    detail = await update_payroll_item(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        run_id=run_id,
        item_id=item_id,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="工资明细已更新并重新算税")


@payroll_router.post(
    "/payroll/runs/{run_id}/confirm",
    response_model=ApiResponse[PayrollRunDetailResponse],
    summary="确认月度工资表",
)
async def confirm_payroll_run_route(
    run_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PayrollRunDetailResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    detail = await confirm_payroll_run(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        run_id=run_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="工资表已确认")


@payroll_router.post(
    "/payroll/runs/{run_id}/reopen",
    response_model=ApiResponse[PayrollRunDetailResponse],
    summary="撤回确认月度工资表（仅未关联凭证时允许）",
)
async def reopen_payroll_run_route(
    run_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PayrollRunDetailResponse]:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    detail = await reopen_payroll_run(
        db,
        book=ctx.book,
        actor_user_id=ctx.user.id,
        run_id=run_id,
        ip_address=_client_ip(request),
    )
    await db.commit()
    return ok(detail, message="工资表已退回草稿")


@payroll_router.post(
    "/payroll/runs/{run_id}/generate-vouchers",
    summary="一键生成工资计提与发放记账凭证（严格借贷平衡）",
)
async def generate_payroll_vouchers_route(
    run_id: uuid.UUID,
    payload: GeneratePayrollVouchersRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(
        require_book_roles("OWNER", "ADMIN", "CHIEF_ACCOUNTANT", "ACCOUNTANT")
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    if payload.auto_post and ctx.role not in {"OWNER", "ADMIN", "CHIEF_ACCOUNTANT"}:
        raise ForbiddenAppError(
            "仅主管会计及以上角色允许启用自动审核过账", error_code="ROLE_FORBIDDEN"
        )
    ip = _client_ip(request)

    async def _op() -> tuple[int, dict]:
        detail = await generate_payroll_vouchers(
            db,
            book=ctx.book,
            actor_user_id=ctx.user.id,
            run_id=run_id,
            payload=payload,
            ip_address=ip,
        )
        return 200, {
            "code": "OK",
            "message": f"{detail.period} 薪酬凭证已生成",
            "data": detail.model_dump(mode="json"),
            "request_id": get_request_id(),
        }

    status_code, body, replayed = await execute_idempotent(
        db,
        scope_key=f"book:{ctx.book.id}",
        idempotency_key=idempotency_key,
        method="POST",
        path=f"/api/v1/books/{ctx.book.id}/payroll/runs/{run_id}/generate-vouchers",
        payload=payload.model_dump(mode="json"),
        handler=_op,
    )
    await db.commit()
    headers = {"X-Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status_code, content=body, headers=headers)


@payroll_router.get(
    "/payroll/runs/{run_id}/export/iit-excel",
    summary="导出自然人电子税务局（扣缴端）标准正常工资薪金所得 Excel 文件",
)
async def export_iit_excel_route(
    run_id: uuid.UUID,
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    assert ctx.book is not None
    ensure_feature(ctx.tenant, "PAYROLL_IIT")
    filename, content = await export_payroll_iit_excel(db, book=ctx.book, run_id=run_id)
    encoded = quote(filename)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )
