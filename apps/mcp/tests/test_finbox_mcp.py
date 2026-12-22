"""FinBox MCP Server 单元测试与真实 stdio 协议握手测试。"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from finbox_mcp.client import (
    FinBoxApiClient,
    FinBoxApiError,
    FinBoxMcpConfig,
    collect_invoice_files,
)
from finbox_mcp.money import parse_non_negative_money, validate_balanced_lines
from finbox_mcp.server import create_voucher_draft, set_client_override


def _ok(data: object, *, message: str = "ok") -> httpx.Response:
    return httpx.Response(
        200,
        json={"code": "OK", "message": message, "data": data, "request_id": "test-req"},
    )


def test_money_rejects_float_bool_negative_and_extra_precision() -> None:
    assert parse_non_negative_money("123.45") == Decimal("123.45")
    assert parse_non_negative_money("1,000") == Decimal("1000.00")
    assert parse_non_negative_money("") == Decimal("0.00")

    with pytest.raises(ValueError, match="float"):
        parse_non_negative_money(12.34)
    with pytest.raises(ValueError, match="bool"):
        parse_non_negative_money(True)
    with pytest.raises(ValueError, match="负数"):
        parse_non_negative_money("-1.00")
    with pytest.raises(ValueError, match="两位小数"):
        parse_non_negative_money("1.234")


def test_validate_balanced_lines() -> None:
    dr, cr = validate_balanced_lines(
        [
            {"debit_amount": "500.00", "credit_amount": "0.00"},
            {"debit_amount": "0.00", "credit_amount": "500.00"},
        ]
    )
    assert dr == Decimal("500.00")
    assert cr == Decimal("500.00")

    with pytest.raises(ValueError, match="至少需要 2 条"):
        validate_balanced_lines([{"debit_amount": "10.00", "credit_amount": "0.00"}])

    with pytest.raises(ValueError, match="借贷不平衡"):
        validate_balanced_lines(
            [
                {"debit_amount": "500.00", "credit_amount": "0.00"},
                {"debit_amount": "0.00", "credit_amount": "499.99"},
            ]
        )


def test_collect_invoice_files_validates_dir_and_extension(tmp_path: Path) -> None:
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "b.xml").write_bytes(b"<Invoice/>")
    (tmp_path / "ignore.txt").write_text("hi", encoding="utf-8")

    found = collect_invoice_files([str(tmp_path)])
    assert [p.name for p in found] == ["a.pdf", "b.xml"]

    with pytest.raises(FinBoxApiError) as exc_info:
        collect_invoice_files([str(tmp_path / "ignore.txt")])
    assert exc_info.value.error_code == "UNSUPPORTED_FILE_TYPE"


async def test_client_login_refresh_and_book_resolution() -> None:
    calls: list[tuple[str, str, str | None]] = []
    attempt = {"books": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.headers.get("Authorization")))
        if request.url.path == "/api/v1/auth/login":
            return _ok(
                {
                    "access_token": "tok-1",
                    "refresh_token": "ref-1",
                    "active_tenant": {"id": "tenant-1"},
                }
            )
        if request.url.path == "/api/v1/auth/refresh":
            return _ok({"access_token": "tok-2", "refresh_token": "ref-2"})
        if request.url.path == "/api/v1/books":
            attempt["books"] += 1
            if attempt["books"] == 1:
                return httpx.Response(401, json={"code": "UNAUTHORIZED", "message": "expired"})
            return _ok(
                [
                    {"id": "book-1", "name": "星辰科技", "status": "ACTIVE"},
                    {"id": "book-old", "name": "已归档", "status": "ARCHIVED"},
                ]
            )
        return httpx.Response(404)

    client = FinBoxApiClient(
        FinBoxMcpConfig(email="boss@test.cn", password="StrongPassword123!"),
        transport=httpx.MockTransport(handler),
    )
    try:
        bid = await client.resolve_book_id()
        assert bid == "book-1"
        assert ("POST", "/api/v1/auth/login", None) in calls
        assert ("POST", "/api/v1/auth/refresh", None) in calls
        assert ("GET", "/api/v1/books", "Bearer tok-2") in calls
    finally:
        await client.aclose()


async def test_client_multi_book_requires_explicit_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/books":
            return _ok(
                [
                    {"id": "b1", "name": "公司A", "status": "ACTIVE"},
                    {"id": "b2", "name": "公司B", "status": "ACTIVE"},
                ]
            )
        return httpx.Response(404)

    client = FinBoxApiClient(
        FinBoxMcpConfig(access_token="tok-static"),
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(FinBoxApiError) as exc_info:
            await client.resolve_book_id()
        assert exc_info.value.error_code == "MULTIPLE_BOOKS"
    finally:
        await client.aclose()


async def test_create_voucher_draft_resolves_account_code_and_aux() -> None:
    captured_payload: dict[str, object] = {}
    captured_idem: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/books":
            return _ok([{"id": "book-1", "name": "测试公司", "status": "ACTIVE"}])
        if request.url.path == "/api/v1/books/book-1/accounts":
            return _ok(
                [
                    {
                        "id": "acct-parent",
                        "code": "5602",
                        "name": "管理费用",
                        "category": "PROFIT_LOSS",
                        "normal_balance": "DEBIT",
                        "is_leaf": False,
                        "is_active": True,
                        "aux_types": [],
                    },
                    {
                        "id": "acct-560201",
                        "code": "560201",
                        "name": "办公费",
                        "category": "PROFIT_LOSS",
                        "normal_balance": "DEBIT",
                        "is_leaf": True,
                        "is_active": True,
                        "aux_types": [],
                    },
                    {
                        "id": "acct-2241",
                        "code": "2241",
                        "name": "其他应付款",
                        "category": "LIABILITY",
                        "normal_balance": "CREDIT",
                        "is_leaf": True,
                        "is_active": True,
                        "aux_types": ["SUPPLIER"],
                    },
                ]
            )
        if request.url.path == "/api/v1/books/book-1/aux-items":
            return _ok(
                [{"id": "aux-owner", "aux_type": "SUPPLIER", "code": "OWNER", "name": "股东垫付"}]
            )
        if request.method == "POST" and request.url.path == "/api/v1/books/book-1/vouchers":
            captured_idem.append(request.headers.get("Idempotency-Key", ""))
            captured_payload.update(json.loads(request.content.decode("utf-8")))
            return _ok({"id": "v-1", "status": "DRAFT", "voucher_no_display": "记-001"})
        return httpx.Response(404)

    client = FinBoxApiClient(
        FinBoxMcpConfig(access_token="tok-static"),
        transport=httpx.MockTransport(handler),
    )
    set_client_override(client)
    try:
        # 父级汇总科目必须被拒绝
        parent_err = await create_voucher_draft(
            voucher_date="2026-12-20",
            summary="刻章费",
            lines=[
                {"account_code": "5602", "debit_amount": "500.00", "credit_amount": "0.00"},
                {"account_code": "2241", "debit_amount": "0.00", "credit_amount": "500.00"},
            ],
        )
        assert parent_err["error"] is True
        assert "父级汇总科目" in parent_err["message"]

        res = await create_voucher_draft(
            voucher_date="2026-12-20",
            summary="股东垫付刻章费",
            lines=[
                {
                    "account_code": "560201",
                    "summary": "刻章费",
                    "debit_amount": "500.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_code": "2241",
                    "summary": "股东垫付",
                    "debit_amount": "0.00",
                    "credit_amount": "500.00",
                    "aux_items": {"SUPPLIER": "OWNER"},
                },
            ],
        )
        assert res["voucher"]["status"] == "DRAFT"
        assert "草稿凭证" in res["notice"]
        assert captured_idem and captured_idem[0]
        assert captured_payload["lines"][0]["account_id"] == "acct-560201"
        assert captured_payload["lines"][1]["aux_items"] == {"SUPPLIER": "aux-owner"}
    finally:
        set_client_override(None)
        await client.aclose()


async def test_live_stdio_mcp_handshake_and_tool_listing() -> None:
    expected_tools = {
        "get_workspace_info",
        "list_accounts",
        "list_aux_items",
        "get_dashboard_overview",
        "get_trial_balance",
        "get_financial_statements",
        "list_vouchers",
        "create_voucher_draft",
        "list_invoices",
        "upload_local_invoices",
        "list_bank_accounts",
        "list_bank_transactions",
        "get_tax_calendar",
        "calculate_tax_preview",
        "run_tax_health_scan",
        "get_owner_ledger",
        "get_tax_filing_guide",
    }
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "finbox_mcp"],
    )
    async with (
        stdio_client(params) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        tools_res = await session.list_tools()
        tool_names = {t.name for t in tools_res.tools}
        assert tool_names == expected_tools

        prompts_res = await session.list_prompts()
        prompt_names = {p.name for p in prompts_res.prompts}
        assert "finbox_opc_assistant" in prompt_names
