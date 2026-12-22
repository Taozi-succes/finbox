"""Phase 8 老板经营驾驶舱 API 路由。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.responses import ApiResponse, ok
from finbox.modules.auth.deps import AuthContext, get_book_context
from finbox.modules.dashboard.schemas import DashboardOverviewResponse
from finbox.modules.dashboard.service import get_dashboard_overview

dashboard_router = APIRouter(prefix="/books/{book_id}", tags=["老板经营驾驶舱"])


@dashboard_router.get(
    "/dashboard/overview",
    response_model=ApiResponse[DashboardOverviewResponse],
    summary="查询老板经营驾驶舱全维度聚合指标（KPI、收支趋势、现金流、FIFO 账龄、税负与待办）",
)
async def get_dashboard_overview_route(
    period: str | None = Query(default=None, description="目标会计期间 YYYY-MM，默认当前期间"),
    months: int = Query(default=6, ge=3, le=12, description="趋势图月份窗口（3~12）"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[DashboardOverviewResponse]:
    assert ctx.book is not None
    data = await get_dashboard_overview(
        db,
        tenant=ctx.tenant,
        book=ctx.book,
        period=period,
        months=months,
    )
    return ok(data)
