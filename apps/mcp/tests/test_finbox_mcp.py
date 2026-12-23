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
    validate_bank_statement_file,
)
from finbox_mcp.money import (
    parse_non_negative_money,
    parse_positive_money,
    parse_signed_money,
    validate_balanced_lines,
)
from finbox_mcp.server import (
    approve_and_post_voucher,
    classify_bank_transaction,
    create_aux_item,
    create_bank_account,
    create_bank_rule,
    create_contract_draft,
    create_owner_transaction_draft,
    create_voucher_draft,
    extract_local_contract,
    generate_bank_vouchers_draft,
    generate_invoice_vouchers_draft,
    get_bank_reconciliation,
    get_closing_preview,
    get_contract_detail,
    get_month_end_checklist,
    get_owner_capital,
    get_voucher_detail,
    list_bank_rules,
    list_contracts,
    run_bank_pipeline,
    set_client_override,
    simulate_owner_compensation,
    update_tax_checklist,
    upload_local_bank_statement,
)

DEFAULT_EXPECTED_TOOLS = {
    # L0 只读（23）
    "get_workspace_info",
    "list_accounts",
    "list_aux_items",
    "get_dashboard_overview",
    "get_trial_balance",
    "get_financial_statements",
    "list_vouchers",
    "get_voucher_detail",
    "get_closing_preview",
    "get_month_end_checklist",
    "list_invoices",
    "list_bank_accounts",
    "list_bank_rules",
    "list_bank_transactions",
    "get_bank_reconciliation",
    "get_tax_calendar",
    "get_owner_ledger",
    "get_owner_capital",
    "get_tax_filing_guide",
    "simulate_owner_compensation",
    "list_contracts",
    "get_contract_detail",
    "extract_local_contract",
    # L1 草稿 / 可逆写入（15）
    "create_voucher_draft",
    "create_owner_transaction_draft",
    "create_aux_item",
    "create_bank_account",
    "create_bank_rule",
    "upload_local_bank_statement",
    "classify_bank_transaction",
    "run_bank_pipeline",
    "generate_invoice_vouchers_draft",
    "generate_bank_vouchers_draft",
    "upload_local_invoices",
    "update_tax_checklist",
    "calculate_tax_preview",
    "run_tax_health_scan",
    "create_contract_draft",
}

EXPECTED_PROMPTS = {
    "finbox_opc_assistant",
    "monthly_close_check",
    "pre_filing_audit",
    "record_owner_expense",
    "import_and_reconcile_bank",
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

    assert parse_signed_money("-120.50") == Decimal("-120.50")
    assert parse_signed_money("0") == Decimal("0.00")
    assert parse_signed_money("88.9") == Decimal("88.90")
    with pytest.raises(ValueError, match="float"):
        parse_signed_money(1.5)
    with pytest.raises(ValueError, match="bool"):
        parse_signed_money(True)
    with pytest.raises(ValueError, match="两位小数"):
        parse_signed_money("-1.234")


def test_validate_bank_statement_file(tmp_path: Path) -> None:
    csv_file = tmp_path / "stmt.csv"
    csv_file.write_text("日期,金额\n2026-12-01,100.00\n", encoding="utf-8")
    xlsx_file = tmp_path / "stmt.xlsx"
    xlsx_file.write_bytes(b"PK\x03\x04dummy")
    pdf_file = tmp_path / "inv.pdf"
    pdf_file.write_bytes(b"%PDF-1.4")
    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_bytes(b"")

    assert validate_bank_statement_file(str(csv_file)) == csv_file.resolve()
    assert validate_bank_statement_file(str(xlsx_file)) == xlsx_file.resolve()

    with pytest.raises(FinBoxApiError) as exc_pdf:
        validate_bank_statement_file(str(pdf_file))
    assert exc_pdf.value.error_code == "UNSUPPORTED_FILE_TYPE"

    with pytest.raises(FinBoxApiError) as exc_dir:
        validate_bank_statement_file(str(tmp_path))
    assert exc_dir.value.error_code == "INVALID_PATH"

    with pytest.raises(FinBoxApiError) as exc_miss:
        validate_bank_statement_file(str(tmp_path / "missing.csv"))
    assert exc_miss.value.error_code == "FILE_NOT_FOUND"

    with pytest.raises(FinBoxApiError) as exc_empty:
        validate_bank_statement_file(str(empty_csv))
    assert exc_empty.value.error_code == "EMPTY_FILE"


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


async def test_resolve_bank_account_id_cases() -> None:
    state = {"accounts": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/books/book-1/banking/accounts":
            return _ok(state["accounts"])
        return httpx.Response(404)

    client = FinBoxApiClient(
        FinBoxMcpConfig(access_token="tok-static"),
        transport=httpx.MockTransport(handler),
    )
    try:
        # 0 个启用账户
        with pytest.raises(FinBoxApiError) as e0:
            await client.resolve_bank_account_id("book-1")
        assert e0.value.error_code == "NO_ACTIVE_BANK_ACCOUNT"

        # 唯一启用账户自动选中
        state["accounts"] = [
            {"id": "ba-1", "bank_name": "招行", "account_name": "基本户", "is_active": True},
            {"id": "ba-old", "bank_name": "工行", "account_name": "停用", "is_active": False},
        ]
        assert await client.resolve_bank_account_id("book-1") == "ba-1"

        # 多个启用账户要求显式指定
        state["accounts"].append(
            {"id": "ba-2", "bank_name": "建行", "account_name": "一般户", "is_active": True}
        )
        with pytest.raises(FinBoxApiError) as e2:
            await client.resolve_bank_account_id("book-1")
        assert e2.value.error_code == "MULTIPLE_BANK_ACCOUNTS"
        assert await client.resolve_bank_account_id("book-1", "ba-2") == "ba-2"
    finally:
        await client.aclose()


async def test_banking_full_lifecycle_mcp_tools(tmp_path: Path) -> None:
    csv_file = tmp_path / "cmb_202612.csv"
    csv_file.write_text("交易日期,摘要,金额\n2026-12-10,银行手续费,-15.00\n", encoding="utf-8")
    calls: list[tuple[str, str, dict[str, object] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        is_json = (request.headers.get("content-type") or "").startswith("application/json")
        body = json.loads(request.content.decode("utf-8")) if is_json and request.content else None
        calls.append((request.method, request.url.path, body))
        if request.url.path == "/api/v1/books":
            return _ok([{"id": "book-1", "name": "星辰OPC", "status": "ACTIVE"}])
        if request.method == "GET" and request.url.path == "/api/v1/books/book-1/banking/accounts":
            return _ok(
                [{"id": "ba-1", "bank_name": "招行", "account_name": "基本户", "is_active": True}]
            )
        if request.method == "POST" and request.url.path == "/api/v1/books/book-1/banking/accounts":
            return _ok({"id": "ba-new", "bank_name": "招行", "account_name": "基本户"})
        if request.method == "GET" and request.url.path == "/api/v1/books/book-1/banking/rules":
            return _ok([{"id": "r-1", "name": "银行手续费"}])
        if request.method == "POST" and request.url.path == "/api/v1/books/book-1/banking/rules":
            return _ok({"id": "r-2", "name": "阿里云"})
        if request.method == "POST" and request.url.path == "/api/v1/books/book-1/banking/import":
            assert request.url.path.endswith("/banking/import")
            assert b"cmb_202612.csv" in request.content
            assert b"ba-1" in request.content
            return _ok({"imported_count": 1, "duplicate_count": 0, "failed_count": 0})
        if request.url.path.endswith("/banking/pipeline/classify"):
            return _ok({"step": "CLASSIFY", "processed": 1, "updated": 1})
        if request.url.path.endswith("/banking/pipeline/match"):
            return _ok({"step": "MATCH", "processed": 1, "updated": 0})
        if request.url.path.endswith("/banking/pipeline/detect-transfers"):
            return _ok({"step": "DETECT_TRANSFERS", "processed": 1, "updated": 0})
        if request.url.path == "/api/v1/books/book-1/banking/reconciliation":
            assert request.url.params.get("bank_account_id") == "ba-1"
            assert request.url.params.get("period") == "2026-12"
            return _ok({"period": "2026-12", "is_balanced": True, "diff": "0.00"})
        return httpx.Response(404)

    client = FinBoxApiClient(
        FinBoxMcpConfig(access_token="tok-static"),
        transport=httpx.MockTransport(handler),
    )
    set_client_override(client)
    try:
        bad_acct = await create_bank_account(
            "招行", "基本户", "622588001", opening_bank_balance=10.5  # type: ignore[arg-type]
        )
        assert bad_acct["error_code"] == "VALIDATION_ERROR"
        acct_res = await create_bank_account(
            "招行", "基本户", "622588001", opening_bank_balance="-100.00"
        )
        assert acct_res["id"] == "ba-new"

        rules_res = await list_bank_rules()
        assert rules_res["count"] == 1

        bad_rule = await create_bank_rule("阿里云", "阿里云", target_account_code="")
        assert bad_rule["error_code"] == "VALIDATION_ERROR"
        bad_dir = await create_bank_rule(
            "阿里云", "阿里云", target_account_code="560202", direction="UP"
        )
        assert bad_dir["error_code"] == "VALIDATION_ERROR"
        rule_res = await create_bank_rule(
            "阿里云", "阿里云", target_account_code="560202", direction="out", priority=50
        )
        assert rule_res["id"] == "r-2"

        imp_res = await upload_local_bank_statement(
            str(csv_file), run_pipeline=True, period="2026-12"
        )
        assert imp_res["tier"] == "L1"
        assert imp_res["bank_account_id"] == "ba-1"
        assert imp_res["import_result"]["imported_count"] == 1
        assert imp_res["pipeline"]["steps_executed"] == [
            "CLASSIFY",
            "MATCH",
            "DETECT_TRANSFERS",
        ]

        bad_step = await run_bank_pipeline(steps=["DROP_ALL"])
        assert bad_step["error_code"] == "VALIDATION_ERROR"

        pipe_res = await run_bank_pipeline(steps=["classify"], period="2026-12")
        assert pipe_res["steps_executed"] == ["CLASSIFY"]

        rec_res = await get_bank_reconciliation(period="2026-12")
        assert rec_res["is_balanced"] is True
    finally:
        set_client_override(None)
        await client.aclose()


async def test_option_d_read_only_mcp_tools() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/books":
            return _ok(
                [
                    {
                        "id": "book-1",
                        "name": "星辰OPC",
                        "status": "ACTIVE",
                        "current_period": "2026-12",
                    }
                ]
            )
        if request.url.path == "/api/v1/books/book-1/owner/capital":
            return _ok(
                {"summary": {"subscribed_capital": "100000.00", "paid_in_total": "20000.00"}}
            )
        if request.url.path == "/api/v1/books/book-1/tax/owner-compensation-sim":
            body = json.loads(request.content.decode("utf-8"))
            assert body["pre_tax_profit_before_salary"] == "300000.00"
            return _ok({"recommended_plan_code": "OPTIMAL_MIX"})
        if request.url.path == "/api/v1/books/book-1/periods/2026-12/month-end-checklist":
            return _ok({"period": "2026-12", "completed_steps": 3, "total_steps": 5})
        return httpx.Response(404)

    client = FinBoxApiClient(
        FinBoxMcpConfig(access_token="tok-static"),
        transport=httpx.MockTransport(handler),
    )
    set_client_override(client)
    try:
        cap = await get_owner_capital()
        assert cap["summary"]["paid_in_total"] == "20000.00"

        bad_sim = await simulate_owner_compensation(300000.0)  # type: ignore[arg-type]
        assert bad_sim["error_code"] == "VALIDATION_ERROR"
        sim = await simulate_owner_compensation("300000.00")
        assert sim["recommended_plan_code"] == "OPTIMAL_MIX"

        me = await get_month_end_checklist()
        assert me["completed_steps"] == 3
    finally:
        set_client_override(None)
        await client.aclose()


async def test_contract_mcp_tools(tmp_path: Path) -> None:
    sample = tmp_path / "tech_contract.txt"
    sample.write_text("技术开发合同\n甲方：测试客户\n合同总金额：10000.00元", encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/books":
            return _ok(
                [
                    {
                        "id": "book-1",
                        "name": "星辰OPC",
                        "status": "ACTIVE",
                        "current_period": "2026-12",
                    }
                ]
            )
        if request.url.path == "/api/v1/books/book-1/contracts" and request.method == "GET":
            return _ok({"summary": {"sales_total": "10000.00"}, "items": []})
        if request.url.path == "/api/v1/books/book-1/contracts/c-1":
            return _ok({"id": "c-1", "contract_no": "HT-202612-0001"})
        if request.url.path == "/api/v1/books/book-1/contracts/extract":
            return _ok({"engine": "RULES", "title": "技术开发合同", "total_amount": "10000.00"})
        if request.url.path == "/api/v1/books/book-1/contracts" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            assert body["total_amount"] == "10000.00"
            assert body["record_stamp_duty"] is False
            return _ok({"id": "c-1", "contract_no": "HT-202612-0001"})
        return httpx.Response(404)

    client = FinBoxApiClient(
        FinBoxMcpConfig(access_token="tok-static"),
        transport=httpx.MockTransport(handler),
    )
    set_client_override(client)
    try:
        listed = await list_contracts()
        assert listed["summary"]["sales_total"] == "10000.00"

        detail = await get_contract_detail("c-1")
        assert detail["contract_no"] == "HT-202612-0001"

        ext = await extract_local_contract(str(sample))
        assert ext["engine"] == "RULES"

        bad = await create_contract_draft(
            "技术开发合同", "测试客户", "2026-12-20", 10000.0  # type: ignore[arg-type]
        )
        assert bad["error_code"] == "VALIDATION_ERROR"

        created = await create_contract_draft(
            "技术开发合同",
            "测试客户",
            "2026-12-20",
            "10000.00",
            stamp_duty_item_code="TECH_CONTRACT",
        )
        assert created["id"] == "c-1"
    finally:
        set_client_override(None)
        await client.aclose()


async def test_live_stdio_mcp_default_mode_38_tools_and_5_prompts() -> None:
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
        assert by_name["get_bank_reconciliation"].annotations is not None
        assert by_name["get_bank_reconciliation"].annotations.read_only_hint is True
        assert by_name["upload_local_bank_statement"].annotations is not None
        assert by_name["upload_local_bank_statement"].annotations.read_only_hint is False
        assert by_name["upload_local_bank_statement"].annotations.destructive_hint is False
        assert by_name["run_bank_pipeline"].annotations is not None
        assert by_name["run_bank_pipeline"].annotations.idempotent_hint is True

        prompts_res = await session.list_prompts()
        assert {p.name for p in prompts_res.prompts} == EXPECTED_PROMPTS


async def test_live_stdio_mcp_l2_opt_in_39_tools() -> None:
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
