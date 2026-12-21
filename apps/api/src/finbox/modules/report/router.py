"""六大账簿穿透查询与公式驱动三大财务报表 HTTP 路由。"""

import uuid
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.database import get_db
from finbox.core.money import to_money
from finbox.core.responses import ApiResponse, ok
from finbox.modules.auth.deps import AuthContext, get_book_context
from finbox.modules.ledger.printing import html_to_pdf_bytes
from finbox.modules.report.exporters import (
    export_ledger_xlsx,
    export_reports_xlsx,
    render_reports_html,
)
from finbox.modules.report.ledger_books_service import (
    load_account_tree,
    query_aux_balance_ledger,
    query_chronological_ledger,
    query_general_ledger,
    query_multi_column_ledger,
    query_subsidiary_ledger,
    query_trial_balance_ledger,
)
from finbox.modules.report.schemas import (
    AuxBalanceLedgerResponse,
    BalanceSheetResponse,
    CashFlowDrilldownResponse,
    CashFlowStatementResponse,
    ChronologicalLedgerResponse,
    GeneralLedgerResponse,
    IncomeStatementResponse,
    MultiColumnLedgerResponse,
    ReportPeriodType,
    ReportReconciliationResponse,
    SubsidiaryLedgerResponse,
    TrialBalanceLedgerResponse,
)
from finbox.modules.report.statement_service import (
    compute_report_reconciliation,
    generate_balance_sheet,
    generate_cash_flow_statement,
    generate_income_statement,
    get_cash_flow_drilldown,
)

_PERIOD_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"
_AUX_TYPE_PATTERN = r"^(CUSTOMER|SUPPLIER|DEPARTMENT|PROJECT|EMPLOYEE)$"
_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

report_router = APIRouter(prefix="/books/{book_id}", tags=["账簿查询与财务报表"])


def _parse_codes(raw: str | None) -> list[str] | None:
    if not raw or not raw.strip():
        return None
    codes = [c.strip() for c in raw.split(",") if c.strip()]
    return codes or None


# ---------------- 六大账簿 ----------------


@report_router.get(
    "/ledgers/chronological",
    response_model=ApiResponse[ChronologicalLedgerResponse],
    summary="序时账查询（支持凭证字/科目/关键词筛选）",
)
async def chronological_ledger_route(
    period_from: str = Query(..., pattern=_PERIOD_PATTERN),
    period_to: str = Query(..., pattern=_PERIOD_PATTERN),
    include_unposted: bool = Query(default=False),
    account_code: str | None = Query(default=None),
    voucher_word: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ChronologicalLedgerResponse]:
    assert ctx.book is not None
    return ok(
        await query_chronological_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            include_unposted=include_unposted,
            account_code=account_code,
            voucher_word=voucher_word,
            keyword=keyword,
            limit=limit,
            offset=offset,
        )
    )


@report_router.get(
    "/ledgers/trial-balance",
    response_model=ApiResponse[TrialBalanceLedgerResponse],
    summary="科目余额表查询（父级实时汇总，支持报表穿透筛选）",
)
async def trial_balance_ledger_route(
    period_from: str = Query(..., pattern=_PERIOD_PATTERN),
    period_to: str = Query(..., pattern=_PERIOD_PATTERN),
    level_max: int | None = Query(default=None, ge=1, le=6),
    category: str | None = Query(default=None),
    account_codes: str | None = Query(default=None),
    show_zero: bool = Query(default=False),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TrialBalanceLedgerResponse]:
    assert ctx.book is not None
    return ok(
        await query_trial_balance_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            level_max=level_max,
            category=category,
            account_codes=_parse_codes(account_codes),
            show_zero=show_zero,
        )
    )


@report_router.get(
    "/ledgers/general",
    response_model=ApiResponse[GeneralLedgerResponse],
    summary="总账查询（按一级科目与期间输出期初/本期/累计）",
)
async def general_ledger_route(
    period_from: str = Query(..., pattern=_PERIOD_PATTERN),
    period_to: str = Query(..., pattern=_PERIOD_PATTERN),
    account_code: str | None = Query(default=None),
    show_zero: bool = Query(default=False),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[GeneralLedgerResponse]:
    assert ctx.book is not None
    return ok(
        await query_general_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            account_code=account_code,
            show_zero=show_zero,
        )
    )


@report_router.get(
    "/ledgers/subsidiary",
    response_model=ApiResponse[SubsidiaryLedgerResponse],
    summary="明细账查询（支持末级/父级科目与辅助维度过滤）",
)
async def subsidiary_ledger_route(
    period_from: str = Query(..., pattern=_PERIOD_PATTERN),
    period_to: str = Query(..., pattern=_PERIOD_PATTERN),
    account_id: uuid.UUID | None = Query(default=None),
    account_code: str | None = Query(default=None),
    aux_type: str | None = Query(default=None, pattern=_AUX_TYPE_PATTERN),
    aux_item_id: uuid.UUID | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SubsidiaryLedgerResponse]:
    assert ctx.book is not None
    return ok(
        await query_subsidiary_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            account_id=account_id,
            account_code=account_code,
            aux_type=aux_type,
            aux_item_id=aux_item_id,
        )
    )


@report_router.get(
    "/ledgers/multi-column",
    response_model=ApiResponse[MultiColumnLedgerResponse],
    summary="多栏账查询（动态展开直接下级明细专栏）",
)
async def multi_column_ledger_route(
    period_from: str = Query(..., pattern=_PERIOD_PATTERN),
    period_to: str = Query(..., pattern=_PERIOD_PATTERN),
    account_id: uuid.UUID | None = Query(default=None),
    account_code: str | None = Query(default=None),
    show_all_columns: bool = Query(default=False),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[MultiColumnLedgerResponse]:
    assert ctx.book is not None
    return ok(
        await query_multi_column_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            account_id=account_id,
            account_code=account_code,
            show_all_columns=show_all_columns,
        )
    )


@report_router.get(
    "/ledgers/auxiliary-balance",
    response_model=ApiResponse[AuxBalanceLedgerResponse],
    summary="辅助核算余额表查询（支持五维辅助核算聚合）",
)
async def aux_balance_ledger_route(
    aux_type: str = Query(..., pattern=_AUX_TYPE_PATTERN),
    period_from: str = Query(..., pattern=_PERIOD_PATTERN),
    period_to: str = Query(..., pattern=_PERIOD_PATTERN),
    account_code: str | None = Query(default=None),
    aux_item_id: uuid.UUID | None = Query(default=None),
    show_zero: bool = Query(default=False),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[AuxBalanceLedgerResponse]:
    assert ctx.book is not None
    return ok(
        await query_aux_balance_ledger(
            db,
            book=ctx.book,
            aux_type=aux_type,
            period_from=period_from,
            period_to=period_to,
            account_code=account_code,
            aux_item_id=aux_item_id,
            show_zero=show_zero,
        )
    )


@report_router.get(
    "/ledgers/auxiliary-detail",
    response_model=ApiResponse[SubsidiaryLedgerResponse],
    summary="辅助核算明细账查询（穿透至原始记账凭证）",
)
async def aux_detail_ledger_route(
    aux_type: str = Query(..., pattern=_AUX_TYPE_PATTERN),
    aux_item_id: uuid.UUID = Query(...),
    period_from: str = Query(..., pattern=_PERIOD_PATTERN),
    period_to: str = Query(..., pattern=_PERIOD_PATTERN),
    account_code: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SubsidiaryLedgerResponse]:
    assert ctx.book is not None
    return ok(
        await query_subsidiary_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            account_code=account_code,
            aux_type=aux_type,
            aux_item_id=aux_item_id,
        )
    )


@report_router.get(
    "/ledgers/export",
    summary="导出六大账簿 Excel (.xlsx)",
)
async def export_ledger_route(
    ledger_type: Literal[
        "trial-balance",
        "chronological",
        "general",
        "subsidiary",
        "multi-column",
        "auxiliary-balance",
    ] = Query(...),
    period_from: str = Query(..., pattern=_PERIOD_PATTERN),
    period_to: str = Query(..., pattern=_PERIOD_PATTERN),
    account_code: str | None = Query(default=None),
    account_codes: str | None = Query(default=None),
    aux_type: str | None = Query(default=None, pattern=_AUX_TYPE_PATTERN),
    aux_item_id: uuid.UUID | None = Query(default=None),
    keyword: str | None = Query(default=None),
    include_unposted: bool = Query(default=False),
    show_zero: bool = Query(default=False),
    show_all_columns: bool = Query(default=False),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    assert ctx.book is not None
    if ledger_type == "trial-balance":
        data = await query_trial_balance_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            account_codes=_parse_codes(account_codes),
            show_zero=show_zero,
        )
    elif ledger_type == "chronological":
        data = await query_chronological_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            include_unposted=include_unposted,
            account_code=account_code,
            keyword=keyword,
            limit=10000,
            offset=0,
        )
    elif ledger_type == "general":
        data = await query_general_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            account_code=account_code,
            show_zero=show_zero,
        )
    elif ledger_type == "subsidiary":
        data = await query_subsidiary_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            account_code=account_code,
            aux_type=aux_type,
            aux_item_id=aux_item_id,
        )
    elif ledger_type == "multi-column":
        data = await query_multi_column_ledger(
            db,
            book=ctx.book,
            period_from=period_from,
            period_to=period_to,
            account_code=account_code,
            show_all_columns=show_all_columns,
        )
    else:
        data = await query_aux_balance_ledger(
            db,
            book=ctx.book,
            aux_type=aux_type or "CUSTOMER",
            period_from=period_from,
            period_to=period_to,
            account_code=account_code,
            aux_item_id=aux_item_id,
            show_zero=show_zero,
        )
    xlsx_bytes = export_ledger_xlsx(ctx.book, ledger_type, data)
    filename = quote(f"{ctx.book.name}_{ledger_type}_{period_from}_{period_to}.xlsx")
    return Response(
        content=xlsx_bytes,
        media_type=_XLSX_MIME,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


# ---------------- 三大财务报表与勾稽 ----------------


@report_router.get(
    "/reports/balance-sheet",
    response_model=ApiResponse[BalanceSheetResponse],
    summary="生成资产负债表（公式引擎驱动）",
)
async def balance_sheet_route(
    period: str = Query(..., pattern=_PERIOD_PATTERN),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[BalanceSheetResponse]:
    assert ctx.book is not None
    return ok(await generate_balance_sheet(db, book=ctx.book, period=period))


@report_router.get(
    "/reports/income-statement",
    response_model=ApiResponse[IncomeStatementResponse],
    summary="生成利润表（月报/季报/累计，结账后仍准确还原）",
)
async def income_statement_route(
    period: str = Query(..., pattern=_PERIOD_PATTERN),
    period_type: ReportPeriodType = Query(default="MONTH"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[IncomeStatementResponse]:
    assert ctx.book is not None
    return ok(
        await generate_income_statement(
            db, book=ctx.book, period=period, period_type=period_type
        )
    )


@report_router.get(
    "/reports/cash-flow",
    response_model=ApiResponse[CashFlowStatementResponse],
    summary="生成直接法现金流量表（与货币资金严格勾稽）",
)
async def cash_flow_route(
    period: str = Query(..., pattern=_PERIOD_PATTERN),
    period_type: ReportPeriodType = Query(default="MONTH"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CashFlowStatementResponse]:
    assert ctx.book is not None
    tree = await load_account_tree(db, ctx.book)
    bs = await generate_balance_sheet(db, book=ctx.book, period=period, tree=tree)
    monetary = next((ln for ln in bs.assets_lines if ln.line_no == 1), None)
    bs_cash = to_money(monetary.ending_amount) if monetary else None
    return ok(
        await generate_cash_flow_statement(
            db,
            book=ctx.book,
            period=period,
            period_type=period_type,
            tree=tree,
            bs_monetary_funds_ending=bs_cash,
        )
    )


@report_router.get(
    "/reports/cash-flow/drilldown",
    response_model=ApiResponse[CashFlowDrilldownResponse],
    summary="现金流量表行次穿透至关联记账凭证分录",
)
async def cash_flow_drilldown_route(
    period: str = Query(..., pattern=_PERIOD_PATTERN),
    line_no: int = Query(..., ge=1),
    period_type: ReportPeriodType = Query(default="YTD"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CashFlowDrilldownResponse]:
    assert ctx.book is not None
    return ok(
        await get_cash_flow_drilldown(
            db, book=ctx.book, period=period, line_no=line_no, period_type=period_type
        )
    )


@report_router.get(
    "/reports/reconciliation",
    response_model=ApiResponse[ReportReconciliationResponse],
    summary="财务报表四项表内/表间勾稽校验",
)
async def report_reconciliation_route(
    period: str = Query(..., pattern=_PERIOD_PATTERN),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ReportReconciliationResponse]:
    assert ctx.book is not None
    return ok(await compute_report_reconciliation(db, book=ctx.book, period=period))


@report_router.get(
    "/reports/export",
    summary="导出电子税局同口径三大财务报表 Excel / HTML / PDF",
)
async def export_reports_route(
    period: str = Query(..., pattern=_PERIOD_PATTERN),
    report_type: Literal["ALL", "BALANCE_SHEET", "INCOME_STATEMENT", "CASH_FLOW"] = Query(
        default="ALL"
    ),
    period_type: ReportPeriodType = Query(default="MONTH"),
    format: Literal["xlsx", "pdf", "html"] = Query(default="xlsx"),
    ctx: AuthContext = Depends(get_book_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    assert ctx.book is not None
    tree = await load_account_tree(db, ctx.book)
    bs = (
        await generate_balance_sheet(db, book=ctx.book, period=period, tree=tree)
        if report_type in ("ALL", "BALANCE_SHEET", "CASH_FLOW")
        else None
    )
    inc = (
        await generate_income_statement(
            db, book=ctx.book, period=period, period_type=period_type, tree=tree
        )
        if report_type in ("ALL", "INCOME_STATEMENT")
        else None
    )
    bs_cash = None
    if bs is not None:
        monetary = next((ln for ln in bs.assets_lines if ln.line_no == 1), None)
        bs_cash = to_money(monetary.ending_amount) if monetary else None
    cf = (
        await generate_cash_flow_statement(
            db,
            book=ctx.book,
            period=period,
            period_type=period_type,
            tree=tree,
            bs_monetary_funds_ending=bs_cash,
        )
        if report_type in ("ALL", "CASH_FLOW")
        else None
    )
    recon = (
        await compute_report_reconciliation(
            db,
            book=ctx.book,
            period=period,
            tree=tree,
            bs=bs,
            inc_ytd=inc if period_type == "YTD" else None,
            cf_ytd=cf if period_type == "YTD" else None,
        )
        if report_type == "ALL"
        else None
    )

    if format == "xlsx":
        xlsx_bytes = export_reports_xlsx(
            ctx.book, bs=bs, inc=inc, cf=cf, recon=recon, report_type=report_type
        )
        fname = quote(f"{ctx.book.name}_财务报表_{period}_{report_type}.xlsx")
        return Response(
            content=xlsx_bytes,
            media_type=_XLSX_MIME,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{fname}"},
        )

    html_content = render_reports_html(
        ctx.book, bs=bs, inc=inc, cf=cf, recon=recon, report_type=report_type
    )
    if format == "html":
        return HTMLResponse(content=html_content)

    pdf_bytes = await html_to_pdf_bytes(html_content)
    fname = quote(f"{ctx.book.name}_财务报表_{period}_{report_type}.pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{fname}"},
    )
