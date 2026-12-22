"""FinBox MCP Server 单元测试与真实 stdio 协议握手测试（分级授权 L0/L1/L2）。"""

from __future__ import annotations

import json
import os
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
from finbox_mcp.money import (
    parse_non_negative_money,
    parse_positive_money,
    validate_balanced_lines,
)
from finbox_mcp.server import (
    approve_and_post_voucher,
    classify_bank_transaction,
    create_aux_item,
    create_owner_transaction_draft,
    create_voucher_draft,
    generate_bank_vouchers_draft,
    generate_invoice_vouchers_draft,
    get_closing_preview,
    get_voucher_detail,
    set_client_override,
    update_tax_checklist,
)

DEFAULT_EXPECTED_TOOLS = {
    # L0 只读（15）
    "get_workspace_info",
    "list_accounts",
    "list_aux_items",
    "get_dashboard_overview",
    "get_trial_balance",
    "get_financial_statements",
    "list_vouchers",
    "get_voucher_detail",
    "get_closing_preview",
    "list_invoices",
    "list_bank_accounts",
    "list_bank_transactions",
    "get_tax_calendar",
    "get_owner_ledger",
    "get_tax_filing_guide",
    # L1 草稿 / 可逆写入（10）
    "create_voucher_draft",
    "create_owner_transaction_draft",
    "create_aux_item",
    "classify_bank_transaction",
    "generate_invoice_vouchers_draft",
    "generate_bank_vouchers_draft",
    "upload_local_invoices",
    "update_tax_checklist",
    "calculate_tax_preview",
    "run_tax_health_scan",
}

EXPECTED_PROMPTS = {
    "finbox_opc_assistant",
    "monthly_close_check",
    "pre_filing_audit",
    "record_owner_expense",
}


def _ok(data: object, *, message: str = "ok") -> httpx.Response:
    return httpx.Response(
        200,
        json={"code": "OK", "message": message, "data": data, "request_id": "test-req"},
    )


def test_money_rejects_float_bool_negative_and_extra_precision() -> None:
    assert parse_non_negative_money("123.45") == Decimal("123.45")
    assert parse_non_negative_money("1,000") == Decimal("1000.00")
    assert parse_non_negative_money("") == Decimal("0.00")
    assert parse_positive_money("0.01") == Decimal("0.01")

    with pytest.raises(ValueError, match="float"):
        parse_non_negative_money(12.34)
    with pytest.raises(ValueError, match="bool"):
        parse_non_negative_money(True)
    with pytest.raises(ValueError, match="负数"):
        parse_non_negative_money("-1.00")
    with pytest.raises(ValueError, match="两位小数"):
        parse_non_negative_money("1.234")
    with pytest.raises(ValueError, match="大于 0"):
        parse_positive_money("0.00")
    with pytest.raises(ValueError, match="负数"):
        parse_positive_money("-5.00")
    with pytest.raises(ValueError, match="float"):
        parse_positive_money(9.99)
    with pytest.raises(ValueError, match="bool"):
        parse_positive_money(False)


def test_config_bool_env_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FINBOX_MCP_ALLOW_POST", raising=False)
    assert FinBoxMcpConfig.from_env().allow_l2_post is False
    for val in ("true", "1", "YES", " on "):
        monkeypatch.setenv("FINBOX_MCP_ALLOW_POST", val)
        assert FinBoxMcpConfig.from_env().allow_l2_post is True
    monkeypatch.setenv("FINBOX_MCP_ALLOW_POST", "false")
    assert FinBoxMcpConfig.from_env().allow_l2_post is False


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
            idempotency_key="mcp-idem-v1",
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
        assert res["tier"] == "L1"
        assert "草稿凭证" in res["notice"]
        assert captured_idem == ["mcp-idem-v1"]
        assert captured_payload["lines"][0]["account_id"] == "acct-560201"
        assert captured_payload["lines"][1]["aux_items"] == {"SUPPLIER": "aux-owner"}
    finally:
        set_client_override(None)
        await client.aclose()


async def test_l1_draft_write_tools_and_l0_new_tools() -> None:
    recorded: list[tuple[str, str, dict[str, object] | None, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        recorded.append(
            (request.method, request.url.path, body, request.headers.get("Idempotency-Key"))
        )
        if request.url.path == "/api/v1/books":
            return _ok([{"id": "book-1", "name": "星辰OPC", "status": "ACTIVE"}])
        if request.url.path == "/api/v1/books/book-1/owner/transactions":
            return _ok({"id": "otx-1", "status": "VOUCHERED", "voucher_id": "v-2"})
        if request.url.path == "/api/v1/books/book-1/tax/filing-guide/checklist":
            return _ok({"period": "2026-12", "completed_count": 1})
        if request.url.path == "/api/v1/books/book-1/aux-items":
            return _ok({"id": "aux-1", "code": "C001", "name": "星河客户"})
        if request.url.path == "/api/v1/books/book-1/banking/transactions/txn-1":
            return _ok({"id": "txn-1", "status": "CLASSIFIED"})
        if request.url.path == "/api/v1/books/book-1/invoices/batch-generate-vouchers":
            return _ok({"succeeded": 1, "failed": 0})
        if request.url.path == "/api/v1/books/book-1/banking/transactions/batch-generate-vouchers":
            return _ok({"succeeded": 1, "failed": 0})
        if request.url.path == "/api/v1/books/book-1/vouchers/v-9":
            return _ok({"id": "v-9", "status": "DRAFT", "voucher_no_display": "记-009"})
        if request.url.path == "/api/v1/books/book-1/periods/2026-12/closing-preview":
            return _ok({"period": "2026-12", "ready": True})
        return httpx.Response(404)

    client = FinBoxApiClient(
        FinBoxMcpConfig(access_token="tok-static"),
        transport=httpx.MockTransport(handler),
    )
    set_client_override(client)
    try:
        # 拒绝浮点与非法类型
        bad_float = await create_owner_transaction_draft(
            tx_type="ADVANCE_EXPENSE",
            tx_date="2026-12-20",
            amount=100.5,  # type: ignore[arg-type]
        )
        assert bad_float["error_code"] == "VALIDATION_ERROR"

        bad_type = await create_owner_transaction_draft(
            tx_type="BAD_TYPE",
            tx_date="2026-12-20",
            amount="100.00",
        )
        assert bad_type["error_code"] == "VALIDATION_ERROR"

        owner_res = await create_owner_transaction_draft(
            tx_type="ADVANCE_EXPENSE",
            tx_date="2026-12-20",
            amount="380.00",
            summary="刻章费",
            has_invoice=True,
            invoice_no="26120009",
            idempotency_key="owner-idem-1",
        )
        assert owner_res["tier"] == "L1"
        owner_call = next(r for r in recorded if r[1].endswith("/owner/transactions"))
        assert owner_call[2] is not None and owner_call[2]["auto_post"] is False
        assert owner_call[3] == "owner-idem-1"

        bad_ck = await update_tax_checklist(period="2026-12", item_code="NO_SUCH_ITEM")
        assert bad_ck["error_code"] == "VALIDATION_ERROR"
        ck_res = await update_tax_checklist(
            period="2026-12",
            item_code="IIT_MONTHLY",
            is_completed=True,
            is_zero_filing=True,
            receipt_no="IIT-202612-001",
        )
        assert ck_res["completed_count"] == 1

        aux_res = await create_aux_item(aux_type="customer", code="C001", name="星河客户")
        assert aux_res["id"] == "aux-1"

        cls_res = await classify_bank_transaction(
            txn_id="txn-1",
            target_account_code="560202",
            status="classified",
        )
        assert cls_res["status"] == "CLASSIFIED"

        inv_res = await generate_invoice_vouchers_draft(invoice_ids=["inv-1"])
        assert inv_res["tier"] == "L1"
        inv_call = next(r for r in recorded if r[1].endswith("/invoices/batch-generate-vouchers"))
        assert inv_call[2] is not None
        assert inv_call[2]["auto_post"] is False
        assert inv_call[2]["allow_title_mismatch"] is False

        bank_res = await generate_bank_vouchers_draft(txn_ids=["txn-1"])
        assert bank_res["tier"] == "L1"
        bank_call = next(r for r in recorded if "banking/transactions/batch" in r[1])
        assert bank_call[2] is not None and bank_call[2]["auto_post"] is False

        v_detail = await get_voucher_detail("v-9")
        assert v_detail["voucher_no_display"] == "记-009"

        close_prev = await get_closing_preview("2026-12")
        assert close_prev["ready"] is True
    finally:
        set_client_override(None)
        await client.aclose()


async def test_l2_approve_and_post_double_gate() -> None:
    calls: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.headers.get("Idempotency-Key")))
        if request.url.path == "/api/v1/books":
            return _ok([{"id": "book-1", "name": "星辰OPC", "status": "ACTIVE"}])
        if request.method == "GET" and request.url.path == "/api/v1/books/book-1/vouchers/v-10":
            return _ok(
                {
                    "id": "v-10",
                    "status": "DRAFT",
                    "voucher_no_display": "记-010",
                    "voucher_date": "2026-12-20",
                    "summary": "刻章费",
                    "total_debit": "380.00",
                    "lines": [],
                }
            )
        if request.url.path == "/api/v1/books/book-1/vouchers/v-10/approve":
            return _ok({"id": "v-10", "status": "APPROVED"})
        if request.url.path == "/api/v1/books/book-1/vouchers/v-10/post":
            return _ok({"id": "v-10", "status": "POSTED", "voucher_no_display": "记-010"})
        return httpx.Response(404)

    # Gate 1: 默认关闭时直接拒绝
    disabled_client = FinBoxApiClient(
        FinBoxMcpConfig(access_token="tok-static", allow_l2_post=False),
        transport=httpx.MockTransport(handler),
    )
    set_client_override(disabled_client)
    try:
        denied = await approve_and_post_voucher(
            "v-10",
            confirm_voucher_no="记-010",
            confirm_total_debit="380.00",
            confirm_user_approved=True,
        )
        assert denied["error"] is True
        assert denied["error_code"] == "L2_POST_DISABLED"
        assert denied["status_code"] == 403
        assert calls == []
    finally:
        set_client_override(None)
        await disabled_client.aclose()

    # Gate 2: 开启后仍须精确匹配凭证号、金额和用户确认
    enabled_client = FinBoxApiClient(
        FinBoxMcpConfig(access_token="tok-static", allow_l2_post=True),
        transport=httpx.MockTransport(handler),
    )
    set_client_override(enabled_client)
    try:
        preview_only = await approve_and_post_voucher("v-10")
        assert preview_only["error_code"] == "CONFIRMATION_REQUIRED"
        assert preview_only["preview"]["voucher_no_display"] == "记-010"
        assert not any(path.endswith(("/approve", "/post")) for _, path, _ in calls)

        mismatch = await approve_and_post_voucher(
            "v-10",
            confirm_voucher_no="记-010",
            confirm_total_debit="399.00",
            confirm_user_approved=True,
        )
        assert mismatch["error_code"] == "CONFIRMATION_REQUIRED"
        assert not any(path.endswith(("/approve", "/post")) for _, path, _ in calls)

        posted = await approve_and_post_voucher(
            "v-10",
            confirm_voucher_no="记-010",
            confirm_total_debit="380.00",
            confirm_user_approved=True,
            idempotency_key="post-idem-10",
        )
        assert posted["tier"] == "L2"
        assert posted["voucher"]["status"] == "POSTED"
        assert any(
            method == "POST"
            and path == "/api/v1/books/book-1/vouchers/v-10/approve"
            and bool(idem)
            for method, path, idem in calls
        )
        assert ("POST", "/api/v1/books/book-1/vouchers/v-10/post", "post-idem-10") in calls
    finally:
        set_client_override(None)
        await enabled_client.aclose()


async def test_live_stdio_mcp_default_mode_25_tools_and_4_prompts() -> None:
    env = dict(os.environ)
    env.pop("FINBOX_MCP_ALLOW_POST", None)
    params = StdioServerParameters(command=sys.executable, args=["-m", "finbox_mcp"], env=env)
    async with (
        stdio_client(params) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        tools_res = await session.list_tools()
        by_name = {t.name: t for t in tools_res.tools}
        assert set(by_name.keys()) == DEFAULT_EXPECTED_TOOLS
        assert "approve_and_post_voucher" not in by_name
        assert by_name["get_owner_ledger"].annotations is not None
        assert by_name["get_owner_ledger"].annotations.read_only_hint is True
        assert by_name["create_owner_transaction_draft"].annotations is not None
        assert by_name["create_owner_transaction_draft"].annotations.read_only_hint is False
        assert by_name["create_owner_transaction_draft"].annotations.destructive_hint is False

        prompts_res = await session.list_prompts()
        assert {p.name for p in prompts_res.prompts} == EXPECTED_PROMPTS


async def test_live_stdio_mcp_l2_opt_in_26_tools() -> None:
    env = dict(os.environ)
    env["FINBOX_MCP_ALLOW_POST"] = "true"
    params = StdioServerParameters(command=sys.executable, args=["-m", "finbox_mcp"], env=env)
    async with (
        stdio_client(params) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        tools_res = await session.list_tools()
        by_name = {t.name: t for t in tools_res.tools}
        assert set(by_name.keys()) == DEFAULT_EXPECTED_TOOLS | {"approve_and_post_voucher"}
        l2_ann = by_name["approve_and_post_voucher"].annotations
        assert l2_ann is not None
        assert l2_ann.destructive_hint is True
        assert l2_ann.read_only_hint is False
