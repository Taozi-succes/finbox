"""FinBox MCP Server（MCPServer）：面向 DeepSeek Harness 等智能体的安全财税工具层。"""

from __future__ import annotations

import argparse
import logging
import sys
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver import MCPServer

from finbox_mcp.client import FinBoxApiClient, FinBoxApiError, FinBoxMcpConfig
from finbox_mcp.money import format_money, parse_non_negative_money, validate_balanced_lines

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("finbox_mcp.server")

_INSTRUCTIONS = (
    "FinBox 中国企业记账报税平台 MCP 服务。"
    "安全红线：1) 严禁大模型自行心算金额或税额，一律调用工具由后端 Decimal 引擎计算；"
    "2) 本服务仅开放查询、发票上传、税负试算与草稿凭证创建，不支持自动过账/结账/红冲/删账；"
    "3) 创建凭证前务必先调用 list_accounts 确认末级科目与辅助核算要求。"
)

mcp = MCPServer("finbox", instructions=_INSTRUCTIONS)

_client_override: FinBoxApiClient | None = None


def set_client_override(client: FinBoxApiClient | None) -> None:
    """仅供自动化测试注入 MockTransport 客户端使用。"""
    global _client_override
    _client_override = client


def _get_client() -> FinBoxApiClient:
    if _client_override is not None:
        return _client_override
    return FinBoxApiClient(FinBoxMcpConfig.from_env())


async def _run_with_client(fn: Callable[[FinBoxApiClient], Awaitable[Any]]) -> dict[str, Any]:
    client = _get_client()
    owns_client = _client_override is None
    try:
        result = await fn(client)
        return result if isinstance(result, dict) else {"data": result}
    except FinBoxApiError as exc:
        return exc.to_dict()
    except ValueError as exc:
        return {"error": True, "error_code": "VALIDATION_ERROR", "message": str(exc)}
    except Exception as exc:  # pragma: no cover - 兜底保护 MCP 会话
        logger.exception("Unexpected error in MCP tool")
        return {"error": True, "error_code": "INTERNAL_ERROR", "message": str(exc)}
    finally:
        if owns_client:
            await client.aclose()


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


async def _create_voucher_draft_impl(
    client: FinBoxApiClient,
    *,
    voucher_date: str,
    lines: list[dict[str, Any]],
    summary: str = "",
    voucher_word: str = "记",
    attachment_count: int = 0,
    book_id: str = "",
) -> dict[str, Any]:
    total_debit, total_credit = validate_balanced_lines(lines)
    bid = await client.resolve_book_id(book_id)

    accounts_raw = await client.request("GET", f"/api/v1/books/{bid}/accounts")
    accounts = list(accounts_raw) if isinstance(accounts_raw, list) else []
    by_code = {str(a["code"]): a for a in accounts}
    by_id = {str(a["id"]): a for a in accounts}

    # 如任意分录传入了非 UUID 编码，按需一次性加载辅助核算档案
    need_aux_lookup = any(
        isinstance(ln.get("aux_items"), dict)
        and any(not _is_uuid(str(v)) for v in ln["aux_items"].values())
        for ln in lines
    )
    aux_by_key: dict[tuple[str, str], str] = {}
    if need_aux_lookup:
        aux_raw = await client.request("GET", f"/api/v1/books/{bid}/aux-items")
        for item in (aux_raw if isinstance(aux_raw, list) else []):
            aux_by_key[(str(item["aux_type"]).upper(), str(item["code"]))] = str(item["id"])

    payload_lines: list[dict[str, Any]] = []
    for idx, line in enumerate(lines, start=1):
        acct_id_raw = str(line.get("account_id") or "").strip()
        acct_code_raw = str(line.get("account_code") or "").strip()
        acct: dict[str, Any] | None = None
        if acct_id_raw:
            acct = by_id.get(acct_id_raw)
        elif acct_code_raw:
            acct = by_code.get(acct_code_raw)
        if acct is None:
            raise ValueError(
                f"第 {idx} 行未找到对应会计科目（account_code={acct_code_raw!r}, "
                f"account_id={acct_id_raw!r}），请先调用 list_accounts 查询有效科目编码"
            )
        if not acct.get("is_leaf"):
            raise ValueError(
                f"第 {idx} 行科目 {acct.get('code')} {acct.get('name')} 为父级汇总科目，"
                "记账凭证必须选择末级明细科目"
            )
        if not acct.get("is_active", True):
            raise ValueError(f"第 {idx} 行科目 {acct.get('code')} {acct.get('name')} 已停用")

        resolved_aux: dict[str, str] = {}
        raw_aux = line.get("aux_items") or {}
        if not isinstance(raw_aux, dict):
            raise ValueError(f"第 {idx} 行 aux_items 必须为对象（如 {{\"CUSTOMER\": \"C001\"}}）")
        for k, v in raw_aux.items():
            aux_type = str(k).strip().upper()
            aux_val = str(v).strip()
            if _is_uuid(aux_val):
                resolved_aux[aux_type] = aux_val
            else:
                matched_id = aux_by_key.get((aux_type, aux_val))
                if not matched_id:
                    raise ValueError(
                        f"第 {idx} 行未找到辅助核算档案 {aux_type}={aux_val!r}，"
                        "请先调用 list_aux_items 查询"
                    )
                resolved_aux[aux_type] = matched_id

        dr = parse_non_negative_money(line.get("debit_amount", "0.00"), field_name=f"第{idx}行借方")
        cr = parse_non_negative_money(
            line.get("credit_amount", "0.00"), field_name=f"第{idx}行贷方"
        )
        payload_lines.append(
            {
                "account_id": str(acct["id"]),
                "summary": str(line.get("summary") or summary).strip(),
                "debit_amount": format_money(dr),
                "credit_amount": format_money(cr),
                "aux_items": resolved_aux,
            }
        )

    voucher = await client.request(
        "POST",
        f"/api/v1/books/{bid}/vouchers",
        json_body={
            "voucher_date": voucher_date.strip(),
            "voucher_word": voucher_word.strip() or "记",
            "summary": summary.strip(),
            "attachment_count": max(0, int(attachment_count)),
            "lines": payload_lines,
        },
    )
    return {
        "voucher": voucher,
        "total_debit": format_money(total_debit),
        "total_credit": format_money(total_credit),
        "notice": "已保存为草稿凭证（DRAFT），请前往 FinBox 网页端审核并过账。",
    }


@mcp.tool()
async def get_workspace_info() -> dict[str, Any]:
    """查询当前登录用户、租户套餐及所有企业账套列表。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        me = await client.request("GET", "/api/v1/auth/me")
        books = await client.list_books()
        return {"me": me, "books": books}

    return await _run_with_client(_op)


@mcp.tool()
async def list_accounts(
    book_id: str = "",
    category: str = "",
    keyword: str = "",
    leaf_only: bool = True,
) -> dict[str, Any]:
    """查询账套会计科目表（写凭证前用于确认末级科目编码与辅助核算维度）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        data = await client.request("GET", f"/api/v1/books/{bid}/accounts")
        items = list(data) if isinstance(data, list) else []
        cat_upper = category.strip().upper()
        kw = keyword.strip().lower()
        filtered = []
        for a in items:
            if leaf_only and not a.get("is_leaf"):
                continue
            if not a.get("is_active", True):
                continue
            if cat_upper and str(a.get("category", "")).upper() != cat_upper:
                continue
            if kw and kw not in str(a.get("code", "")).lower() and kw not in str(
                a.get("name", "")
            ).lower():
                continue
            filtered.append(
                {
                    "id": a.get("id"),
                    "code": a.get("code"),
                    "name": a.get("name"),
                    "category": a.get("category"),
                    "normal_balance": a.get("normal_balance"),
                    "is_leaf": a.get("is_leaf"),
                    "aux_types": a.get("aux_types") or [],
                }
            )
        return {"book_id": bid, "count": len(filtered), "accounts": filtered}

    return await _run_with_client(_op)


@mcp.tool()
async def list_aux_items(book_id: str = "", aux_type: str = "") -> dict[str, Any]:
    """查询五维辅助核算档案（CUSTOMER/SUPPLIER/DEPARTMENT/PROJECT/EMPLOYEE）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        items = await client.request(
            "GET",
            f"/api/v1/books/{bid}/aux-items",
            params={"aux_type": aux_type.strip().upper() or None, "active_only": "true"},
        )
        rows = list(items) if isinstance(items, list) else []
        return {"book_id": bid, "count": len(rows), "aux_items": rows}

    return await _run_with_client(_op)


@mcp.tool()
async def get_dashboard_overview(
    book_id: str = "",
    period: str = "",
    months: int = 6,
) -> dict[str, Any]:
    """查询经营总览聚合指标（货币资金、营收、净利润、税负、账龄与待办提醒）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        safe_months = min(12, max(3, int(months)))
        return await client.request(
            "GET",
            f"/api/v1/books/{bid}/dashboard/overview",
            params={"period": period.strip() or None, "months": safe_months},
        )

    return await _run_with_client(_op)


@mcp.tool()
async def get_trial_balance(
    period_from: str,
    period_to: str,
    book_id: str = "",
    show_zero: bool = False,
) -> dict[str, Any]:
    """查询科目余额表（期初/本期/期末/本年累计，期间格式 YYYY-MM）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        return await client.request(
            "GET",
            f"/api/v1/books/{bid}/ledgers/trial-balance",
            params={
                "period_from": period_from.strip(),
                "period_to": period_to.strip(),
                "show_zero": str(bool(show_zero)).lower(),
            },
        )

    return await _run_with_client(_op)


@mcp.tool()
async def get_financial_statements(
    period: str,
    book_id: str = "",
    report_type: str = "ALL",
    period_type: str = "MONTH",
) -> dict[str, Any]:
    """查询三大财务报表与四项勾稽校验。

    report_type 可选：ALL / BALANCE_SHEET / INCOME_STATEMENT / CASH_FLOW / RECONCILIATION。
    """

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        p = period.strip()
        rt = report_type.strip().upper() or "ALL"
        pt = period_type.strip().upper() or "MONTH"
        if pt not in ("MONTH", "QUARTER", "YTD"):
            raise ValueError("period_type 仅支持 MONTH / QUARTER / YTD")

        out: dict[str, Any] = {"book_id": bid, "period": p, "period_type": pt}
        if rt in ("ALL", "BALANCE_SHEET"):
            out["balance_sheet"] = await client.request(
                "GET", f"/api/v1/books/{bid}/reports/balance-sheet", params={"period": p}
            )
        if rt in ("ALL", "INCOME_STATEMENT"):
            out["income_statement"] = await client.request(
                "GET",
                f"/api/v1/books/{bid}/reports/income-statement",
                params={"period": p, "period_type": pt},
            )
        if rt in ("ALL", "CASH_FLOW"):
            out["cash_flow"] = await client.request(
                "GET",
                f"/api/v1/books/{bid}/reports/cash-flow",
                params={"period": p, "period_type": pt},
            )
        if rt in ("ALL", "RECONCILIATION"):
            out["reconciliation"] = await client.request(
                "GET", f"/api/v1/books/{bid}/reports/reconciliation", params={"period": p}
            )
        if rt not in ("ALL", "BALANCE_SHEET", "INCOME_STATEMENT", "CASH_FLOW", "RECONCILIATION"):
            raise ValueError(
                "report_type 仅支持 ALL / BALANCE_SHEET / INCOME_STATEMENT / "
                "CASH_FLOW / RECONCILIATION"
            )
        return out

    return await _run_with_client(_op)


@mcp.tool()
async def list_vouchers(
    book_id: str = "",
    period: str = "",
    status: str = "",
    keyword: str = "",
    limit: int = 30,
) -> dict[str, Any]:
    """查询记账凭证列表（支持按期间 YYYY-MM、状态 DRAFT/APPROVED/POSTED、关键词筛选）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        safe_limit = min(200, max(1, int(limit)))
        return await client.request(
            "GET",
            f"/api/v1/books/{bid}/vouchers",
            params={
                "period": period.strip() or None,
                "status": status.strip().upper() or None,
                "keyword": keyword.strip() or None,
                "limit": safe_limit,
            },
        )

    return await _run_with_client(_op)


@mcp.tool()
async def create_voucher_draft(
    voucher_date: str,
    lines: list[dict[str, Any]],
    summary: str = "",
    voucher_word: str = "记",
    attachment_count: int = 0,
    book_id: str = "",
) -> dict[str, Any]:
    """创建记账凭证草稿（DRAFT，严禁自动过账；金额必须为字符串且借贷严格平衡）。

    lines 每项格式示例：
    {"account_code": "5602", "summary": "刻章费",
     "debit_amount": "500.00", "credit_amount": "0.00", "aux_items": {}}
    """

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        return await _create_voucher_draft_impl(
            client,
            voucher_date=voucher_date,
            lines=lines,
            summary=summary,
            voucher_word=voucher_word,
            attachment_count=attachment_count,
            book_id=book_id,
        )

    return await _run_with_client(_op)


@mcp.tool()
async def list_invoices(
    book_id: str = "",
    direction: str = "",
    status: str = "",
    period: str = "",
    keyword: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """查询数电票进销项台账（direction: INPUT/OUTPUT, status: PENDING/VOUCHERED/VOIDED）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        safe_limit = min(200, max(1, int(limit)))
        return await client.request(
            "GET",
            f"/api/v1/books/{bid}/invoices",
            params={
                "direction": direction.strip().upper() or None,
                "status": status.strip().upper() or None,
                "period": period.strip() or None,
                "keyword": keyword.strip() or None,
                "limit": safe_limit,
            },
        )

    return await _run_with_client(_op)


@mcp.tool()
async def upload_local_invoices(
    paths: list[str],
    direction: str = "AUTO",
    book_id: str = "",
) -> dict[str, Any]:
    """批量上传本地数电票文件或文件夹（.xml/.ofd/.pdf，单批<=50张，自动防重与抬头核验）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        return await client.upload_files(bid, paths, direction=direction)

    return await _run_with_client(_op)


@mcp.tool()
async def list_bank_accounts(book_id: str = "") -> dict[str, Any]:
    """查询企业银行账户列表。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        data = await client.request("GET", f"/api/v1/books/{bid}/banking/accounts")
        rows = list(data) if isinstance(data, list) else []
        return {"book_id": bid, "count": len(rows), "accounts": rows}

    return await _run_with_client(_op)


@mcp.tool()
async def list_bank_transactions(
    bank_account_id: str = "",
    period: str = "",
    status: str = "",
    book_id: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """查询银行流水与状态机汇总。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        safe_limit = min(200, max(1, int(limit)))
        return await client.request(
            "GET",
            f"/api/v1/books/{bid}/banking/transactions",
            params={
                "bank_account_id": bank_account_id.strip() or None,
                "period": period.strip() or None,
                "status": status.strip().upper() or None,
                "limit": safe_limit,
            },
        )

    return await _run_with_client(_op)


@mcp.tool()
async def get_tax_calendar(year: int | None = None, book_id: str = "") -> dict[str, Any]:
    """查询年度征期日历与各税种申报进度。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        return await client.request(
            "GET",
            f"/api/v1/books/{bid}/tax/calendar",
            params={"year": year} if year is not None else None,
        )

    return await _run_with_client(_op)


@mcp.tool()
async def calculate_tax_preview(
    tax_type: str,
    period_key: str,
    book_id: str = "",
    remark: str = "",
) -> dict[str, Any]:
    """自动取数测算增值税（VAT）或企税预缴（CIT）底稿（如 2026-Q4 / 2026-12）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        kind = tax_type.strip().upper()
        if kind == "VAT":
            endpoint = f"/api/v1/books/{bid}/tax/vat/calculate"
        elif kind == "CIT":
            endpoint = f"/api/v1/books/{bid}/tax/cit/calculate"
        else:
            raise ValueError("tax_type 仅支持 VAT 或 CIT")
        return await client.request(
            "POST",
            endpoint,
            json_body={"period_key": period_key.strip(), "remark": remark.strip()},
        )

    return await _run_with_client(_op)


@mcp.tool()
async def run_tax_health_scan(
    period: str = "",
    run_new: bool = False,
    book_id: str = "",
) -> dict[str, Any]:
    """查询历史税务风控体检报告，或执行 8 项定量风险扫描（run_new=True 需 PRO 及以上套餐）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        p = period.strip()
        if run_new:
            if not p:
                raise ValueError("执行新扫描时必须指定 period（格式 YYYY-MM，如 2026-12）")
            return await client.request(
                "POST",
                f"/api/v1/books/{bid}/tax/health-scan",
                json_body={"period": p},
            )
        rows = await client.request(
            "GET",
            f"/api/v1/books/{bid}/tax/health-scans",
            params={"period": p or None},
        )
        items = list(rows) if isinstance(rows, list) else []
        return {"book_id": bid, "count": len(items), "scans": items}

    return await _run_with_client(_op)


@mcp.tool()
async def get_owner_ledger(
    period: str = "",
    tx_type: str = "",
    book_id: str = "",
) -> dict[str, Any]:
    """查询一人公司股东往来与个人垫付报销台账（含 2241/1221 双向余额与年底风险提醒）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        return await client.request(
            "GET",
            f"/api/v1/books/{bid}/owner/transactions",
            params={
                "period": period.strip() or None,
                "tx_type": tx_type.strip().upper() or None,
            },
        )

    return await _run_with_client(_op)


@mcp.tool()
async def get_tax_filing_guide(
    period: str = "",
    book_id: str = "",
) -> dict[str, Any]:
    """查询月/季报税待办清单及电子税局栏次照抄表（含零申报建议与完成进度）。"""

    async def _op(client: FinBoxApiClient) -> dict[str, Any]:
        bid = await client.resolve_book_id(book_id)
        return await client.request(
            "GET",
            f"/api/v1/books/{bid}/tax/filing-guide",
            params={"period": period.strip() or None},
        )

    return await _run_with_client(_op)


@mcp.prompt("finbox_opc_assistant")
def finbox_opc_assistant() -> str:
    """一人公司 / 小微企业 FinBox 财税助手系统指令。"""
    return (
        "你是用户的 FinBox 一人公司与小微企业财税助手。\n"
        "请严格遵守以下准则：\n"
        "1. 金额与税额一律通过工具调用由 FinBox 后端 Decimal 引擎计算，禁止自行心算。\n"
        "2. 录入任何凭证草稿前，先调用 list_accounts 确认末级科目编码与辅助核算维度；"
        "股东个人垫付费用建议挂入其他应付款（股东往来），避免公私混同。\n"
        "3. 所有凭证写入仅保存为 DRAFT 草稿，并在回复中提醒用户到 FinBox 网页端审核与过账。\n"
        "4. 查询经营或税务情况时，主动关注单季 30 万普票免税线与连续 12 个月 500 万红线，"
        "以及年底 1221 其他应收款（股东借款）跨年税务风险。\n"
        "5. 上传本地发票文件夹时，先汇报识别结果（成功/失败/抬头预警/重复拦截），再按需生成草稿。"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="FinBox MCP Server")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="传输模式（DeepSeek Harness 本地挂载默认使用 stdio）",
    )
    parser.add_argument("--host", default="127.0.0.1", help="streamable-http 监听地址")
    parser.add_argument("--port", type=int, default=8110, help="streamable-http 监听端口")
    args = parser.parse_args()

    if args.transport == "streamable-http":
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")
