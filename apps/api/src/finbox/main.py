"""FinBox FastAPI 应用入口。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from finbox.core.config import get_settings
from finbox.core.database import dispose_engine
from finbox.core.health import router as health_router
from finbox.core.logging import RequestContextMiddleware, configure_logging
from finbox.core.responses import AppException, get_request_id
from finbox.modules.asset.router import asset_router
from finbox.modules.auth.router import router as auth_router
from finbox.modules.banking.router import banking_router
from finbox.modules.contract.router import contract_router
from finbox.modules.dashboard.router import dashboard_router
from finbox.modules.invoice.router import invoice_router
from finbox.modules.ledger.router import ledger_router
from finbox.modules.owner.router import owner_router
from finbox.modules.payroll.router import payroll_router
from finbox.modules.report.router import report_router
from finbox.modules.tax.router import tax_router
from finbox.modules.tenant.router import audit_router, books_router, tenants_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="FinBox 中国企业记账报税平台 API",
        version=settings.app_version,
        description="SaaS / 私有化双形态企业级中国财税后端服务（模块化单体）",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestContextMiddleware)

    @app.exception_handler(AppException)
    async def handle_app_exception(_request: Request, exc: AppException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": exc.error_code,
                "message": exc.message,
                "data": exc.details or None,
                "request_id": get_request_id(),
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_exception(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = jsonable_encoder(exc.errors(), custom_encoder={Exception: str})
        return JSONResponse(
            status_code=422,
            content={
                "code": "REQUEST_VALIDATION_ERROR",
                "message": "请求参数校验失败",
                "data": {"errors": safe_errors},
                "request_id": get_request_id(),
            },
        )

    app.include_router(health_router, prefix="/api/v1")
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(tenants_router, prefix="/api/v1")
    app.include_router(books_router, prefix="/api/v1")
    app.include_router(ledger_router, prefix="/api/v1")
    app.include_router(owner_router, prefix="/api/v1")
    app.include_router(report_router, prefix="/api/v1")
    app.include_router(invoice_router, prefix="/api/v1")
    app.include_router(banking_router, prefix="/api/v1")
    app.include_router(contract_router, prefix="/api/v1")
    app.include_router(asset_router, prefix="/api/v1")
    app.include_router(payroll_router, prefix="/api/v1")
    app.include_router(tax_router, prefix="/api/v1")
    app.include_router(dashboard_router, prefix="/api/v1")
    app.include_router(audit_router, prefix="/api/v1")
    return app


app = create_app()
