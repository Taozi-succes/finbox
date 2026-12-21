"""六大账簿（序时账、科目余额表、总账、明细账、多栏账、辅助账）与跨租户隔离/导出测试。"""

import io
from decimal import Decimal

from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession


async def _init_book_with_data(
    client: AsyncClient,
    *,
    email: str,
    credit_code: str,
) -> tuple[dict[str, str], str, dict[str, dict], dict[str, dict], list[str]]:
    reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword123!",
                "full_name": "账簿主管",
                "tenant_name": f"账簿测试-{email}",
            },
        )
    ).json()["data"]
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    book = (
        await client.post(
            "/api/v1/books",
            headers=headers,
            json={
                "name": "上海六大账簿测试公司",
                "credit_code": credit_code,
                "accounting_standard": "SMALL_ENTERPRISE",
                "taxpayer_type": "SMALL_SCALE",
                "start_period": "2026-01",
            },
        )
    ).json()["data"]
    bid = book["id"]
    accts = {
        a["code"]: a
        for a in (await client.get(f"/api/v1/books/{bid}/accounts", headers=headers)).json()["data"]
    }
    cust = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "CUSTOMER", "code": "C001", "name": "甲客户"},
        )
    ).json()["data"]
    dept = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "DEPARTMENT", "code": "D001", "name": "行政部"},
        )
    ).json()["data"]

    ob = await client.put(
        f"/api/v1/books/{bid}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": accts["1002"]["id"],
                    "opening_debit": "200000.00",
                    "opening_credit": "0.00",
                },
                {
                    "account_id": accts["3001"]["id"],
                    "opening_debit": "0.00",
                    "opening_credit": "200000.00",
                },
            ]
        },
    )
    assert ob.status_code == 200

    async def post_v(v_date: str, summary: str, lines: list[dict]) -> str:
        c = await client.post(
            f"/api/v1/books/{bid}/vouchers",
            headers=headers,
            json={"voucher_date": v_date, "summary": summary, "lines": lines},
        )
        assert c.status_code == 201, c.text
        vid = c.json()["data"]["id"]
        assert (
            await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/approve", headers=headers)
        ).status_code == 200
        assert (
            await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/post", headers=headers)
        ).status_code == 200
        return vid

    v1 = await post_v(
        "2026-01-10",
        "销售收入",
        [
            {
                "account_id": accts["1002"]["id"],
                "summary": "收甲客户货款",
                "debit_amount": "50000.00",
                "credit_amount": "0.00",
            },
            {
                "account_id": accts["5001"]["id"],
                "summary": "主营业务收入",
                "debit_amount": "0.00",
                "credit_amount": "50000.00",
                "aux_items": {"CUSTOMER": cust["id"]},
            },
        ],
    )
    v2 = await post_v(
        "2026-01-15",
        "办公费",
        [
            {
                "account_id": accts["560202"]["id"],
                "summary": "购买办公用品",
                "debit_amount": "3000.00",
                "credit_amount": "0.00",
                "aux_items": {"DEPARTMENT": dept["id"]},
            },
            {
                "account_id": accts["1002"]["id"],
                "summary": "付办公用品",
                "debit_amount": "0.00",
                "credit_amount": "3000.00",
            },
        ],
    )
    v3 = await post_v(
        "2026-01-20",
        "差旅费",
        [
            {
                "account_id": accts["560203"]["id"],
                "summary": "出差报销",
                "debit_amount": "2000.00",
                "credit_amount": "0.00",
                "aux_items": {"DEPARTMENT": dept["id"]},
            },
            {
                "account_id": accts["1002"]["id"],
                "summary": "付差旅费",
                "debit_amount": "0.00",
                "credit_amount": "2000.00",
            },
        ],
    )
    # 留一张草稿验证序时账默认排除未过账
    draft_resp = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-01-25",
            "summary": "未过账草稿",
            "lines": [
                {
                    "account_id": accts["560202"]["id"],
                    "summary": "草稿费用",
                    "debit_amount": "999.00",
                    "credit_amount": "0.00",
                    "aux_items": {"DEPARTMENT": dept["id"]},
                },
                {
                    "account_id": accts["1002"]["id"],
                    "summary": "草稿付款",
                    "debit_amount": "0.00",
                    "credit_amount": "999.00",
                },
            ],
        },
    )
    assert draft_resp.status_code == 201
    return headers, bid, accts, {"CUSTOMER": cust, "DEPARTMENT": dept}, [v1, v2, v3]


async def test_six_ledgers_rollup_aux_and_exports(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    headers, bid, _accts, aux, _vids = await _init_book_with_data(
        client, email="ledgers@finbox-test.cn", credit_code="91310000MA1LDG001X"
    )

    # 1. 科目余额表：父级 5602 实时汇总 3000 + 2000 = 5000，且总计仅加末级不重复计算
    tb_resp = await client.get(
        f"/api/v1/books/{bid}/ledgers/trial-balance?period_from=2026-01&period_to=2026-01",
        headers=headers,
    )
    assert tb_resp.status_code == 200
    tb = tb_resp.json()["data"]
    assert tb["is_opening_balanced"] is True
    assert tb["is_period_balanced"] is True
    assert tb["is_ending_balanced"] is True
    assert tb["total_period_debit"] == "55000.00"
    assert tb["total_period_credit"] == "55000.00"
    row_5602 = next(r for r in tb["rows"] if r["code"] == "5602")
    assert row_5602["is_leaf"] is False
    assert row_5602["period_debit"] == "5000.00"
    assert row_5602["ending_debit"] == "5000.00"

    # 2. 报表穿透 account_codes 过滤
    tb_f = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/trial-balance"
            "?period_from=2026-01&period_to=2026-01&account_codes=1001,1002&show_zero=true",
            headers=headers,
        )
    ).json()["data"]
    assert {r["code"] for r in tb_f["rows"]} == {"1001", "1002"}

    # 3. 序时账默认排除草稿，include_unposted=true 可包含
    ch_posted = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/chronological?period_from=2026-01&period_to=2026-01",
            headers=headers,
        )
    ).json()["data"]
    assert ch_posted["total"] == 6
    ch_all = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/chronological"
            "?period_from=2026-01&period_to=2026-01&include_unposted=true",
            headers=headers,
        )
    ).json()["data"]
    assert ch_all["total"] == 8

    # 4. 总账按一级科目输出期初/本期/累计
    gl = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/general?period_from=2026-01&period_to=2026-01",
            headers=headers,
        )
    ).json()["data"]
    gl_1002 = next(a for a in gl["accounts"] if a["code"] == "1002")
    assert gl_1002["rows"][-1]["balance"] == "245000.00"
    assert gl_1002["rows"][-1]["direction"] == "借"

    # 5. 明细账支持末级(1002)及父级(5602)
    sub_1002 = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/subsidiary"
            "?period_from=2026-01&period_to=2026-01&account_code=1002",
            headers=headers,
        )
    ).json()["data"]
    assert sub_1002["opening_balance"] == "200000.00"
    assert sub_1002["ending_balance"] == "245000.00"
    assert len([r for r in sub_1002["rows"] if r["row_type"] == "ENTRY"]) == 3

    sub_5602 = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/subsidiary"
            "?period_from=2026-01&period_to=2026-01&account_code=5602",
            headers=headers,
        )
    ).json()["data"]
    assert sub_5602["ending_balance"] == "5000.00"

    # 6. 多栏账自动选中 5602 并展开 560202、560203 两栏
    mc = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/multi-column?period_from=2026-01&period_to=2026-01",
            headers=headers,
        )
    ).json()["data"]
    assert mc["account_code"] == "5602"
    assert {c["code"] for c in mc["columns"]} == {"560202", "560203"}
    sub_row = next(r for r in mc["rows"] if r["row_type"] == "PERIOD_SUBTOTAL")
    assert sub_row["column_amounts"]["560202"] == "3000.00"
    assert sub_row["column_amounts"]["560203"] == "2000.00"

    # 7. 辅助核算余额表与辅助明细账
    ab = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/auxiliary-balance"
            "?aux_type=DEPARTMENT&period_from=2026-01&period_to=2026-01",
            headers=headers,
        )
    ).json()["data"]
    assert len(ab["rows"]) == 2
    assert Decimal(ab["total_ending_debit"]) == Decimal("5000.00")

    ad = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/auxiliary-detail"
            f"?aux_type=DEPARTMENT&aux_item_id={aux['DEPARTMENT']['id']}"
            "&period_from=2026-01&period_to=2026-01",
            headers=headers,
        )
    ).json()["data"]
    assert ad["ending_balance"] == "5000.00"

    # 8. 六大账簿全部导出有效 xlsx
    for ltype in (
        "trial-balance",
        "chronological",
        "general",
        "subsidiary",
        "multi-column",
        "auxiliary-balance",
    ):
        extra = "&account_code=1002" if ltype == "subsidiary" else ""
        if ltype == "auxiliary-balance":
            extra = "&aux_type=DEPARTMENT"
        exp = await client.get(
            f"/api/v1/books/{bid}/ledgers/export"
            f"?ledger_type={ltype}&period_from=2026-01&period_to=2026-01{extra}",
            headers=headers,
        )
        assert exp.status_code == 200, f"{ltype} export failed: {exp.text}"
        wb = load_workbook(io.BytesIO(exp.content))
        assert len(wb.sheetnames) == 1

    # 9. 非法期间校验与跨租户隔离
    bad_p = await client.get(
        f"/api/v1/books/{bid}/ledgers/trial-balance?period_from=2026-13&period_to=2026-13",
        headers=headers,
    )
    assert bad_p.status_code == 422

    other_reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "other-tenant-p4@finbox-test.cn",
                "password": "StrongPassword123!",
                "full_name": "外部租户",
                "tenant_name": "外部隔离公司",
            },
        )
    ).json()["data"]
    other_headers = {"Authorization": f"Bearer {other_reg['access_token']}"}
    leak = await client.get(
        f"/api/v1/books/{bid}/ledgers/trial-balance?period_from=2026-01&period_to=2026-01",
        headers=other_headers,
    )
    assert leak.status_code in (403, 404)

    # 10. 回归：多期多栏账 YTD_SUBTOTAL 逐期递进，及序时账 keyword 导出与合计行
    bad_aux = await client.get(
        f"/api/v1/books/{bid}/ledgers/subsidiary"
        "?period_from=2026-01&period_to=2026-01&account_code=1002&aux_type=INVALID",
        headers=headers,
    )
    assert bad_aux.status_code == 422

    # 结账 2026-01 前先删除草稿凭证
    vlist = (
        await client.get(
            f"/api/v1/books/{bid}/vouchers?period=2026-01&status=DRAFT", headers=headers
        )
    ).json()["data"]["items"]
    for dv in vlist:
        assert (
            await client.delete(f"/api/v1/books/{bid}/vouchers/{dv['id']}", headers=headers)
        ).status_code == 200
    assert (
        await client.post(f"/api/v1/books/{bid}/periods/2026-01/close", headers=headers, json={})
    ).status_code == 200

    # 在 2026-02 记一笔办公费 1,500.00 并过账
    c2 = (
        await client.post(
            f"/api/v1/books/{bid}/vouchers",
            headers=headers,
            json={
                "voucher_date": "2026-02-08",
                "summary": "2月办公费",
                "lines": [
                    {
                        "account_id": _accts["560202"]["id"],
                        "summary": "2月打印纸",
                        "debit_amount": "1500.00",
                        "credit_amount": "0.00",
                        "aux_items": {"DEPARTMENT": aux["DEPARTMENT"]["id"]},
                    },
                    {
                        "account_id": _accts["1002"]["id"],
                        "summary": "2月付款",
                        "debit_amount": "0.00",
                        "credit_amount": "1500.00",
                    },
                ],
            },
        )
    ).json()["data"]
    assert (
        await client.post(f"/api/v1/books/{bid}/vouchers/{c2['id']}/approve", headers=headers)
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/books/{bid}/vouchers/{c2['id']}/post", headers=headers)
    ).status_code == 200

    mc_multi = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/multi-column"
            "?period_from=2026-01&period_to=2026-02&account_code=5602",
            headers=headers,
        )
    ).json()["data"]
    ytd_rows = [r for r in mc_multi["rows"] if r["row_type"] == "YTD_SUBTOTAL"]
    assert len(ytd_rows) == 2
    assert ytd_rows[0]["period"] == "2026-01"
    assert ytd_rows[0]["debit_amount"] == "5000.00"
    assert ytd_rows[0]["credit_amount"] == "5000.00"
    assert ytd_rows[0]["column_amounts"]["560202"] == "0.00"
    assert ytd_rows[1]["period"] == "2026-02"
    assert ytd_rows[1]["debit_amount"] == "6500.00"
    assert ytd_rows[1]["credit_amount"] == "5000.00"
    assert ytd_rows[1]["column_amounts"]["560202"] == "1500.00"

    # keyword 筛选导出序时账并验证合计行
    ch_exp = await client.get(
        f"/api/v1/books/{bid}/ledgers/export"
        "?ledger_type=chronological&period_from=2026-01&period_to=2026-02&keyword=打印纸",
        headers=headers,
    )
    assert ch_exp.status_code == 200
    ws_ch = load_workbook(io.BytesIO(ch_exp.content)).active
    assert ws_ch.cell(row=ws_ch.max_row, column=1).value == "合计（共 1 条分录）"
    assert Decimal(str(ws_ch.cell(row=ws_ch.max_row, column=7).value)) == Decimal("1500.00")

    ab_exp = await client.get(
        f"/api/v1/books/{bid}/ledgers/export"
        "?ledger_type=auxiliary-balance&aux_type=DEPARTMENT&period_from=2026-01&period_to=2026-02",
        headers=headers,
    )
    assert ab_exp.status_code == 200
    ws_ab = load_workbook(io.BytesIO(ab_exp.content)).active
    assert str(ws_ab.cell(row=ws_ab.max_row, column=1).value).startswith("合计")
