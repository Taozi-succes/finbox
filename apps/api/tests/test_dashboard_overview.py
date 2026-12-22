"""Phase 8 老板经营驾驶舱 KPI、收支/现金流趋势、FIFO 账龄、税负汇总与待办测试。"""

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.models.ledger import Account


async def _register_owner(client: AsyncClient, tag: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"dash_{tag}_{suffix}@finbox.cn",
            "password": "Password123!",
            "full_name": "驾驶舱测试老板",
            "tenant_name": f"驾驶舱_{tag}_{suffix}",
        },
    )
    assert reg.status_code == 201, reg.text
    auth = reg.json()["data"]
    headers = {
        "Authorization": f"Bearer {auth['access_token']}",
        "X-Tenant-ID": auth["active_tenant"]["id"],
    }
    return headers, auth["active_tenant"]["id"]


async def _post_voucher(
    client: AsyncClient,
    headers: dict[str, str],
    book_id: str,
    voucher_date: str,
    summary: str,
    lines: list[dict],
    *,
    post: bool = True,
) -> str:
    res = await client.post(
        f"/api/v1/books/{book_id}/vouchers",
        headers=headers,
        json={"voucher_date": voucher_date, "summary": summary, "lines": lines},
    )
    assert res.status_code == 201, res.text
    vid = res.json()["data"]["id"]
    if post:
        a = await client.post(f"/api/v1/books/{book_id}/vouchers/{vid}/approve", headers=headers)
        assert a.status_code == 200, a.text
        p = await client.post(f"/api/v1/books/{book_id}/vouchers/{vid}/post", headers=headers)
        assert p.status_code == 200, p.text
    return vid


async def test_dashboard_overview_exact_kpis_cashflow_and_fifo_aging(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, _tenant_id = await _register_owner(client, "main")
    other_headers, _ = await _register_owner(client, "other")

    # 添加 VIEWER 老板角色验证只读可访问驾驶舱
    viewer_email = f"boss_view_{uuid.uuid4().hex[:6]}@finbox.cn"
    add_v = await client.post(
        "/api/v1/tenants/members",
        headers=headers,
        json={
            "email": viewer_email,
            "role": "VIEWER",
            "full_name": "只读股东",
            "password": "ViewerPassword123!",
        },
    )
    assert add_v.status_code == 201, add_v.text
    viewer_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": viewer_email, "password": "ViewerPassword123!"},
        )
    ).json()["data"]
    viewer_headers = {"Authorization": f"Bearer {viewer_login['access_token']}"}

    # 创建 2026-01 小规模企业账套
    book_res = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": "驾驶舱核对公司",
            "credit_code": "91310115MA8DASH01X",
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "vat_filing_frequency": "QUARTERLY",
            "start_period": "2026-01",
        },
    )
    assert book_res.status_code == 201, book_res.text
    book_id = book_res.json()["data"]["id"]

    accts = (
        await db.execute(select(Account).where(Account.book_id == uuid.UUID(book_id)))
    ).scalars().all()
    amap = {a.code: str(a.id) for a in accts}

    cust_id = (
        await client.post(
            f"/api/v1/books/{book_id}/aux-items",
            headers=headers,
            json={"aux_type": "CUSTOMER", "code": "C01", "name": "星辰客户"},
        )
    ).json()["data"]["id"]
    supp_id = (
        await client.post(
            f"/api/v1/books/{book_id}/aux-items",
            headers=headers,
            json={"aux_type": "SUPPLIER", "code": "S01", "name": "云帆供应商"},
        )
    ).json()["data"]["id"]
    proj_id = (
        await client.post(
            f"/api/v1/books/{book_id}/aux-items",
            headers=headers,
            json={"aux_type": "PROJECT", "code": "P01", "name": "核心项目"},
        )
    ).json()["data"]["id"]
    dept_id = (
        await client.post(
            f"/api/v1/books/{book_id}/aux-items",
            headers=headers,
            json={"aux_type": "DEPARTMENT", "code": "D01", "name": "综合部"},
        )
    ).json()["data"]["id"]

    # 期初余额（2025-12-31）：银行 100,000 + 应收 C01 20,000 = 实收资本 120,000
    ob = await client.put(
        f"/api/v1/books/{book_id}/opening-balances",
        headers=headers,
        json={
            "items": [
                {"account_id": amap["1002"], "opening_debit": "100000.00"},
                {
                    "account_id": amap["1122"],
                    "aux_items": {"CUSTOMER": cust_id},
                    "opening_debit": "20000.00",
                },
                {"account_id": amap["3001"], "opening_credit": "120000.00"},
            ]
        },
    )
    assert ob.status_code == 200, ob.text

    # 2026-01: 赊销 30,000 -> 结账
    await _post_voucher(
        client,
        headers,
        book_id,
        "2026-01-15",
        "1月赊销",
        [
            {
                "account_id": amap["1122"],
                "summary": "应收",
                "debit_amount": "30000.00",
                "aux_items": {"CUSTOMER": cust_id},
            },
            {
                "account_id": amap["5001"],
                "summary": "收入",
                "credit_amount": "30000.00",
                "aux_items": {"CUSTOMER": cust_id},
            },
        ],
    )
    assert (
        await client.post(
            f"/api/v1/books/{book_id}/periods/2026-01/close", headers=headers, json={}
        )
    ).status_code == 200

    # 2026-02: 收回 C01 25,000（FIFO 核销期初20,000 + 1月5,000，余25,000在90+天）
    # + 赊购成本 15,000（61-90天） + 提现互转 5,000（应排除现金流收支）
    await _post_voucher(
        client,
        headers,
        book_id,
        "2026-02-10",
        "收到客户货款",
        [
            {"account_id": amap["1002"], "summary": "收款", "debit_amount": "25000.00"},
            {
                "account_id": amap["1122"],
                "summary": "冲减应收",
                "credit_amount": "25000.00",
                "aux_items": {"CUSTOMER": cust_id},
            },
        ],
    )
    await _post_voucher(
        client,
        headers,
        book_id,
        "2026-02-15",
        "赊购成本",
        [
            {
                "account_id": amap["5401"],
                "summary": "主营成本",
                "debit_amount": "15000.00",
                "aux_items": {"PROJECT": proj_id},
            },
            {
                "account_id": amap["2202"],
                "summary": "应付货款",
                "credit_amount": "15000.00",
                "aux_items": {"SUPPLIER": supp_id},
            },
        ],
    )
    await _post_voucher(
        client,
        headers,
        book_id,
        "2026-02-20",
        "银行提现互转",
        [
            {"account_id": amap["1001"], "summary": "现金入库", "debit_amount": "5000.00"},
            {"account_id": amap["1002"], "summary": "银行转出", "credit_amount": "5000.00"},
        ],
    )
    assert (
        await client.post(
            f"/api/v1/books/{book_id}/periods/2026-02/close", headers=headers, json={}
        )
    ).status_code == 200

    # 2026-03: 赊销 12,000（31-60天） -> 结账
    await _post_voucher(
        client,
        headers,
        book_id,
        "2026-03-10",
        "3月赊销",
        [
            {
                "account_id": amap["1122"],
                "summary": "应收",
                "debit_amount": "12000.00",
                "aux_items": {"CUSTOMER": cust_id},
            },
            {
                "account_id": amap["5001"],
                "summary": "收入",
                "credit_amount": "12000.00",
                "aux_items": {"CUSTOMER": cust_id},
            },
        ],
    )
    assert (
        await client.post(
            f"/api/v1/books/{book_id}/periods/2026-03/close", headers=headers, json={}
        )
    ).status_code == 200

    # 2026-04: 赊销 8,000（0-30天） + 管理费用 3,000 + 草稿凭证 1,000
    await _post_voucher(
        client,
        headers,
        book_id,
        "2026-04-15",
        "4月赊销",
        [
            {
                "account_id": amap["1122"],
                "summary": "应收",
                "debit_amount": "8000.00",
                "aux_items": {"CUSTOMER": cust_id},
            },
            {
                "account_id": amap["5001"],
                "summary": "收入",
                "credit_amount": "8000.00",
                "aux_items": {"CUSTOMER": cust_id},
            },
        ],
    )
    await _post_voucher(
        client,
        headers,
        book_id,
        "2026-04-20",
        "办公费",
        [
            {
                "account_id": amap["560202"],
                "summary": "管理费用",
                "debit_amount": "3000.00",
                "aux_items": {"DEPARTMENT": dept_id},
            },
            {"account_id": amap["1002"], "summary": "银行付款", "credit_amount": "3000.00"},
        ],
    )
    await _post_voucher(
        client,
        headers,
        book_id,
        "2026-04-25",
        "待审草稿",
        [
            {"account_id": amap["1002"], "summary": "草稿", "debit_amount": "1000.00"},
            {"account_id": amap["3001"], "summary": "增资", "credit_amount": "1000.00"},
        ],
        post=False,
    )

    # 登记印花税（买卖合同 500,000 -> 减半实纳 75.00）
    sd = await client.post(
        f"/api/v1/books/{book_id}/tax/stamp-duty",
        headers=headers,
        json={
            "tax_kind": "STAMP_DUTY",
            "tax_item_code": "SALES_PURCHASE",
            "sign_date": "2026-04-10",
            "taxable_amount": "500000.00",
        },
    )
    assert sd.status_code == 201, sd.text

    # 跨租户隔离 404
    cross = await client.get(
        f"/api/v1/books/{book_id}/dashboard/overview?period=2026-04", headers=other_headers
    )
    assert cross.status_code == 404

    # VIEWER 只读老板可正常查询
    v_res = await client.get(
        f"/api/v1/books/{book_id}/dashboard/overview?period=2026-04&months=6",
        headers=viewer_headers,
    )
    assert v_res.status_code == 200, v_res.text
    ov = v_res.json()["data"]

    kpis = ov["kpis"]
    assert kpis["cash_balance"] == "122000.00"
    assert kpis["month_revenue"] == "8000.00"
    assert kpis["ytd_revenue"] == "50000.00"
    assert kpis["ytd_cost"] == "15000.00"
    assert kpis["ytd_net_profit"] == "32000.00"
    assert kpis["ytd_gross_margin_pct"] == "70.00%"
    assert kpis["ar_total"] == "45000.00"
    assert kpis["ap_total"] == "15000.00"

    # 验证现金流趋势：2026-02 排除内部提现互转 5,000；末月余额精确对齐 KPI
    cf_by_p = {pt["period"]: pt for pt in ov["cashflow_trend"]}
    assert cf_by_p["2026-02"]["inflow"] == "25000.00"
    assert cf_by_p["2026-02"]["outflow"] == "0.00"
    assert ov["cashflow_trend"][-1]["ending_cash"] == "122000.00"

    # 验证 FIFO 应收账龄分档精确
    ar_b = {b["bucket"]: b["amount"] for b in ov["ar_aging"]["buckets"]}
    assert ar_b["0_30"] == "8000.00"
    assert ar_b["31_60"] == "12000.00"
    assert ar_b["61_90"] == "0.00"
    assert ar_b["90_plus"] == "25000.00"
    assert ov["ar_aging"]["total_balance"] == "45000.00"

    # 验证应付账龄
    ap_b = {b["bucket"]: b["amount"] for b in ov["ap_aging"]["buckets"]}
    assert ap_b["61_90"] == "15000.00"

    # 验证税负汇总与待办提醒
    assert ov["tax_summary"]["stamp_duty_ytd"] == "75.00"
    todo_codes = {t["code"] for t in ov["todos"]}
    assert "UNPOSTED_VOUCHERS" in todo_codes
    assert "TAX_DEADLINE_ALERT" in todo_codes
