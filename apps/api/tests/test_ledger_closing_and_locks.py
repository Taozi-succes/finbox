"""期末结转、反结账、双准则年末结转勾稽与独立模块/税期锁账测试。"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


async def _setup_book(
    client: AsyncClient,
    *,
    email: str,
    standard: str,
    start_period: str,
    credit_code: str,
) -> tuple[dict[str, str], dict, dict[str, dict], dict[str, dict]]:
    reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword123!",
                "full_name": "财务总监",
                "tenant_name": f"结转测试-{email}",
            },
        )
    ).json()["data"]
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    book = (
        await client.post(
            "/api/v1/books",
            headers=headers,
            json={
                "name": f"结转测试企业-{standard}",
                "credit_code": credit_code,
                "accounting_standard": standard,
                "taxpayer_type": "GENERAL" if standard == "ENTERPRISE" else "SMALL_SCALE",
                "start_period": start_period,
            },
        )
    ).json()["data"]
    accts = {
        a["code"]: a
        for a in (await client.get(f"/api/v1/books/{book['id']}/accounts", headers=headers)).json()[
            "data"
        ]
    }
    cust = (
        await client.post(
            f"/api/v1/books/{book['id']}/aux-items",
            headers=headers,
            json={"aux_type": "CUSTOMER", "code": "C001", "name": "核心客户"},
        )
    ).json()["data"]
    dept = (
        await client.post(
            f"/api/v1/books/{book['id']}/aux-items",
            headers=headers,
            json={"aux_type": "DEPARTMENT", "code": "D001", "name": "综合部"},
        )
    ).json()["data"]
    return headers, book, accts, {"CUSTOMER": cust, "DEPARTMENT": dept}


async def _create_approve_post(
    client: AsyncClient,
    headers: dict[str, str],
    bid: str,
    voucher_date: str,
    summary: str,
    lines: list[dict],
) -> str:
    c = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={"voucher_date": voucher_date, "summary": summary, "lines": lines},
    )
    assert c.status_code == 201, c.text
    vid = c.json()["data"]["id"]
    a = await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/approve", headers=headers)
    assert a.status_code == 200, a.text
    p = await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/post", headers=headers)
    assert p.status_code == 200, p.text
    return vid


async def test_small_enterprise_monthly_reopen_yearend_and_tax_locks(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    headers, book, accts, aux = await _setup_book(
        client,
        email="ye-small@finbox-test.cn",
        standard="SMALL_ENTERPRISE",
        start_period="2026-11",
        credit_code="91310000MA1CLS001X",
    )
    bid = book["id"]

    # 期初平衡：银行存款 100,000.00 / 实收资本 100,000.00
    ob = await client.put(
        f"/api/v1/books/{bid}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": accts["1002"]["id"],
                    "opening_debit": "100000.00",
                    "opening_credit": "0.00",
                },
                {
                    "account_id": accts["3001"]["id"],
                    "opening_debit": "0.00",
                    "opening_credit": "100000.00",
                },
            ]
        },
    )
    assert ob.status_code == 200

    # 2026-11 存在草稿凭证时结账预检必须阻断
    draft = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-11-15",
            "summary": "11月收入",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "debit_amount": "30000.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": accts["5001"]["id"],
                    "debit_amount": "0.00",
                    "credit_amount": "30000.00",
                    "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                },
            ],
        },
    )
    assert draft.status_code == 201
    draft_id = draft.json()["data"]["id"]

    prev_blocked = (
        await client.get(f"/api/v1/books/{bid}/periods/2026-11/closing-preview", headers=headers)
    ).json()["data"]
    assert prev_blocked["can_close"] is False

    # 审核过账收入与费用（净利润 20,000.00）
    assert (
        await client.post(f"/api/v1/books/{bid}/vouchers/{draft_id}/approve", headers=headers)
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/books/{bid}/vouchers/{draft_id}/post", headers=headers)
    ).status_code == 200
    await _create_approve_post(
        client,
        headers,
        bid,
        "2026-11-20",
        "11月办公费",
        [
            {
                "account_id": accts["560202"]["id"],
                "debit_amount": "10000.00",
                "credit_amount": "0.00",
                "aux_items": {"DEPARTMENT": aux["DEPARTMENT"]["id"]},
            },
            {
                "account_id": accts["1002"]["id"],
                "debit_amount": "0.00",
                "credit_amount": "10000.00",
            },
        ],
    )

    # 结账 2026-11
    close_11 = await client.post(
        f"/api/v1/books/{bid}/periods/2026-11/close",
        headers={**headers, "Idempotency-Key": "close-2026-11"},
        json={"note": "11月结账"},
    )
    assert close_11.status_code == 200, close_11.text
    c11 = close_11.json()["data"]
    assert c11["next_period"] == "2026-12"
    assert c11["net_profit"] == "20000.00"

    # 验证 11 月损益（含辅助核算切片）全部清零，3103 本年利润 = 20,000.00 贷方
    b11 = (
        await client.get(
            f"/api/v1/books/{bid}/periods/2026-11/balances?include_aux=true",
            headers=headers,
        )
    ).json()["data"]
    for row in b11["rows"]:
        if row["category"] == "PROFIT_LOSS":
            assert row["ending_debit"] == "0.00"
            assert row["ending_credit"] == "0.00"
    p3103_11 = [r for r in b11["rows"] if r["code"] == "3103" and r["aux_hash"] == ""][0]
    assert p3103_11["ending_credit"] == "20000.00"

    # 测试税期锁账（TAX）保护 2026-11
    lock_resp = await client.post(
        f"/api/v1/books/{bid}/locks",
        headers=headers,
        json={"module": "TAX", "lock_period": "2026-11", "reason": "11月申报归档"},
    )
    assert lock_resp.status_code == 201
    lock_id = lock_resp.json()["data"]["id"]

    # 反结账 2026-11 必须被锁账拦截
    reopen_blocked = await client.post(
        f"/api/v1/books/{bid}/periods/2026-11/reopen",
        headers=headers,
        json={"reason": "尝试越锁反结账"},
    )
    assert reopen_blocked.status_code == 409
    assert reopen_blocked.json()["code"] == "TRANSACTION_LOCKED"

    # 解锁后允许反结账并重新结账
    unlock_resp = await client.post(
        f"/api/v1/books/{bid}/locks/{lock_id}/unlock",
        headers=headers,
        json={"unlock_reason": "更正申报重新处理"},
    )
    assert unlock_resp.status_code == 200

    reopen_ok = await client.post(
        f"/api/v1/books/{bid}/periods/2026-11/reopen",
        headers=headers,
        json={"reason": "核对数据反结账"},
    )
    assert reopen_ok.status_code == 200
    assert reopen_ok.json()["data"]["reopened_period"] == "2026-11"

    close_11_again = await client.post(
        f"/api/v1/books/{bid}/periods/2026-11/close",
        headers=headers,
        json={"note": "重新结账"},
    )
    assert close_11_again.status_code == 200

    # 2026-12 确认收入 50,000，费用 20,000（本期净利润 30,000），并提取盈余公积 5,000
    await _create_approve_post(
        client,
        headers,
        bid,
        "2026-12-10",
        "12月收入",
        [
            {
                "account_id": accts["1002"]["id"],
                "debit_amount": "50000.00",
                "credit_amount": "0.00",
            },
            {
                "account_id": accts["5001"]["id"],
                "debit_amount": "0.00",
                "credit_amount": "50000.00",
                "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
            },
        ],
    )
    await _create_approve_post(
        client,
        headers,
        bid,
        "2026-12-15",
        "12月费用",
        [
            {
                "account_id": accts["560202"]["id"],
                "debit_amount": "20000.00",
                "credit_amount": "0.00",
                "aux_items": {"DEPARTMENT": aux["DEPARTMENT"]["id"]},
            },
            {
                "account_id": accts["1002"]["id"],
                "debit_amount": "0.00",
                "credit_amount": "20000.00",
            },
        ],
    )
    await _create_approve_post(
        client,
        headers,
        bid,
        "2026-12-28",
        "提取法定盈余公积",
        [
            {
                "account_id": accts["310401"]["id"],
                "debit_amount": "5000.00",
                "credit_amount": "0.00",
            },
            {
                "account_id": accts["310101"]["id"],
                "debit_amount": "0.00",
                "credit_amount": "5000.00",
            },
        ],
    )

    # 年末结账 2026-12 -> 2027-01
    close_12 = await client.post(
        f"/api/v1/books/{bid}/periods/2026-12/close",
        headers=headers,
        json={"note": "2026年末决算"},
    )
    assert close_12.status_code == 200, close_12.text
    c12 = close_12.json()["data"]
    assert c12["next_period"] == "2027-01"
    assert c12["net_profit"] == "30000.00"
    assert c12["year_end_transferred"] == "50000.00"

    # 验证 2026-12 与 2027-01 勾稽一致：
    # 本年利润 3103 = 0.00，310401 = 0.00，盈余公积 310101 = 5,000.00
    # 未分配利润 310415 = 50,000 - 5,000 = 45,000.00
    # 银行存款 1002 = 150,000.00 = 实收资本 100,000 + 盈余 5,000 + 未分配 45,000
    b27 = (
        await client.get(f"/api/v1/books/{bid}/periods/2027-01/balances", headers=headers)
    ).json()["data"]
    assert b27["is_opening_balanced"] is True
    by_code_27 = {r["code"]: r for r in b27["rows"]}
    assert "3103" not in by_code_27
    assert "310401" not in by_code_27
    assert by_code_27["1002"]["opening_debit"] == "150000.00"
    assert by_code_27["310101"]["opening_credit"] == "5000.00"
    assert by_code_27["310415"]["opening_credit"] == "45000.00"
    for row in b27["rows"]:
        assert row["ytd_debit"] == "0.00"
        assert row["ytd_credit"] == "0.00"


async def test_enterprise_yearend_closing_with_6901_prior_year_adjustment(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    headers, book, accts, aux = await _setup_book(
        client,
        email="ye-ent@finbox-test.cn",
        standard="ENTERPRISE",
        start_period="2026-12",
        credit_code="91310000MA1CLS002X",
    )
    bid = book["id"]

    # 收入 40,000，费用 15,000 -> 本年利润 25,000
    await _create_approve_post(
        client,
        headers,
        bid,
        "2026-12-08",
        "销售收入",
        [
            {
                "account_id": accts["1002"]["id"],
                "debit_amount": "40000.00",
                "credit_amount": "0.00",
            },
            {
                "account_id": accts["6001"]["id"],
                "debit_amount": "0.00",
                "credit_amount": "40000.00",
                "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
            },
        ],
    )
    await _create_approve_post(
        client,
        headers,
        bid,
        "2026-12-12",
        "办公费",
        [
            {
                "account_id": accts["660202"]["id"],
                "debit_amount": "15000.00",
                "credit_amount": "0.00",
                "aux_items": {"DEPARTMENT": aux["DEPARTMENT"]["id"]},
            },
            {
                "account_id": accts["1002"]["id"],
                "debit_amount": "0.00",
                "credit_amount": "15000.00",
            },
        ],
    )
    # 6901 以前年度损益调整（调增 3,000 贷方余额，直接转入 410415 未分配利润）
    await _create_approve_post(
        client,
        headers,
        bid,
        "2026-12-20",
        "以前年度多提费用冲回",
        [
            {
                "account_id": accts["1002"]["id"],
                "debit_amount": "3000.00",
                "credit_amount": "0.00",
            },
            {
                "account_id": accts["6901"]["id"],
                "debit_amount": "0.00",
                "credit_amount": "3000.00",
            },
        ],
    )

    close_res = await client.post(
        f"/api/v1/books/{bid}/periods/2026-12/close",
        headers=headers,
        json={"note": "企业准则年末结账"},
    )
    assert close_res.status_code == 200, close_res.text

    b27 = (
        await client.get(f"/api/v1/books/{bid}/periods/2027-01/balances", headers=headers)
    ).json()["data"]
    assert b27["is_opening_balanced"] is True
    by_code = {r["code"]: r for r in b27["rows"]}
    assert "4103" not in by_code
    assert "6901" not in by_code
    assert by_code["1002"]["opening_debit"] == "28000.00"
    assert by_code["410415"]["opening_credit"] == "28000.00"


async def test_invalid_period_path_and_attachment_lock_guards(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    headers, book, accts, aux = await _setup_book(
        client,
        email="guards@finbox-test.cn",
        standard="SMALL_ENTERPRISE",
        start_period="2026-12",
        credit_code="91310000MA1CLS003X",
    )
    bid = book["id"]

    # 非法 period 路径参数应返回 422 而非 500
    assert (
        await client.get(f"/api/v1/books/{bid}/periods/2026-13/closing-preview", headers=headers)
    ).status_code == 422
    assert (
        await client.get(f"/api/v1/books/{bid}/periods/abc/balances", headers=headers)
    ).status_code == 422

    # 创建草稿凭证并在期间锁账后拦截附件上传
    draft = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-12-05",
            "summary": "锁账前草稿",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "debit_amount": "100.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": accts["5001"]["id"],
                    "debit_amount": "0.00",
                    "credit_amount": "100.00",
                    "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                },
            ],
        },
    )
    assert draft.status_code == 201
    vid = draft.json()["data"]["id"]

    lock_resp = await client.post(
        f"/api/v1/books/{bid}/locks",
        headers=headers,
        json={"module": "TAX", "lock_period": "2026-12", "reason": "税期归档锁账"},
    )
    assert lock_resp.status_code == 201

    locked_upload = await client.post(
        f"/api/v1/books/{bid}/vouchers/{vid}/attachments",
        headers=headers,
        files={"file": ("locked.txt", b"hello", "text/plain")},
    )
    assert locked_upload.status_code == 409
    assert locked_upload.json()["code"] == "TRANSACTION_LOCKED"
