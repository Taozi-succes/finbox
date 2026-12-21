"""双会计准则（小规模/一般纳税人）完整一季度业务仿真与三表零误差勾稽测试。"""

import io
from decimal import Decimal

from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession


def _ln(
    acct_id: str,
    summary: str,
    debit: str = "0.00",
    credit: str = "0.00",
    aux: dict[str, str] | None = None,
) -> dict:
    row: dict = {
        "account_id": acct_id,
        "summary": summary,
        "debit_amount": debit,
        "credit_amount": credit,
    }
    if aux:
        row["aux_items"] = aux
    return row


def _ob_row(acct_id: str, debit: str = "0.00", credit: str = "0.00") -> dict:
    return {"account_id": acct_id, "opening_debit": debit, "opening_credit": credit}


async def _bootstrap_book(
    client: AsyncClient,
    *,
    email: str,
    standard: str,
    taxpayer_type: str,
    credit_code: str,
) -> tuple[dict[str, str], str, dict[str, dict]]:
    reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword123!",
                "full_name": "总账会计",
                "tenant_name": f"Q1仿真-{standard}",
            },
        )
    ).json()["data"]
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    book = (
        await client.post(
            "/api/v1/books",
            headers=headers,
            json={
                "name": f"Q1仿真企业-{standard}",
                "credit_code": credit_code,
                "accounting_standard": standard,
                "taxpayer_type": taxpayer_type,
                "start_period": "2026-01",
            },
        )
    ).json()["data"]
    bid = book["id"]
    accts = {
        a["code"]: a
        for a in (await client.get(f"/api/v1/books/{bid}/accounts", headers=headers)).json()["data"]
    }
    return headers, bid, accts


async def _post(
    client: AsyncClient,
    headers: dict[str, str],
    bid: str,
    v_date: str,
    summary: str,
    lines: list[dict],
) -> str:
    c = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={"voucher_date": v_date, "summary": summary, "lines": lines},
    )
    assert c.status_code == 201, c.text
    vid = c.json()["data"]["id"]
    a = await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/approve", headers=headers)
    assert a.status_code == 200, a.text
    p = await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/post", headers=headers)
    assert p.status_code == 200, p.text
    return vid


async def _assert_all_recon_pass(
    client: AsyncClient, headers: dict[str, str], bid: str, period: str
) -> dict:
    resp = await client.get(
        f"/api/v1/books/{bid}/reports/reconciliation?period={period}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["all_passed"] is True, f"Reconciliation failed at {period}: {data}"
    assert len(data["checks"]) == 4
    for ck in data["checks"]:
        assert ck["passed"] is True, ck
        assert Decimal(ck["diff"]) == Decimal("0.00"), ck
    return data


async def test_small_scale_q1_full_cycle_and_exports(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    headers, bid, accts = await _bootstrap_book(
        client,
        email="q1-small@finbox-test.cn",
        standard="SMALL_ENTERPRISE",
        taxpayer_type="SMALL_SCALE",
        credit_code="91310000MA1Q1S001X",
    )

    cust = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "CUSTOMER", "code": "C01", "name": "云端客户"},
        )
    ).json()["data"]
    dept = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "DEPARTMENT", "code": "D01", "name": "研发部"},
        )
    ).json()["data"]
    emp = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "EMPLOYEE", "code": "E01", "name": "王小明"},
        )
    ).json()["data"]

    # 期初平衡：银行存款 300k + 固定资产 100k - 累计折旧 20k = 实收资本 380k
    ob = await client.put(
        f"/api/v1/books/{bid}/opening-balances",
        headers=headers,
        json={
            "items": [
                _ob_row(accts["1002"]["id"], debit="300000.00"),
                _ob_row(accts["1601"]["id"], debit="100000.00"),
                _ob_row(accts["1602"]["id"], credit="20000.00"),
                _ob_row(accts["3001"]["id"], credit="380000.00"),
            ]
        },
    )
    assert ob.status_code == 200, ob.text

    # --- 2026-01 ---
    await _post(
        client,
        headers,
        bid,
        "2026-01-08",
        "开票销售收款",
        [
            _ln(accts["1002"]["id"], "收款", debit="50500.00"),
            _ln(accts["5001"]["id"], "销售收入", credit="50000.00", aux={"CUSTOMER": cust["id"]}),
            _ln(accts["222115"]["id"], "简易计税1%", credit="500.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-01-12",
        "支付办公费",
        [
            _ln(accts["560202"]["id"], "办公费", debit="4000.00", aux={"DEPARTMENT": dept["id"]}),
            _ln(accts["1002"]["id"], "付款", credit="4000.00"),
        ],
    )
    # 现金内部互转（提现），不得计入现金流量表经营收支
    await _post(
        client,
        headers,
        bid,
        "2026-01-15",
        "提取备用金",
        [
            _ln(accts["1001"]["id"], "提现", debit="10000.00"),
            _ln(accts["1002"]["id"], "银行取现", credit="10000.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-01-28",
        "计提工资",
        [
            _ln(
                accts["560201"]["id"],
                "计提薪酬",
                debit="15000.00",
                aux={"DEPARTMENT": dept["id"]},
            ),
            _ln(
                accts["221101"]["id"],
                "应付工资",
                credit="15000.00",
                aux={"EMPLOYEE": emp["id"], "DEPARTMENT": dept["id"]},
            ),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-01-30",
        "发放工资",
        [
            _ln(
                accts["221101"]["id"],
                "发工资",
                debit="15000.00",
                aux={"EMPLOYEE": emp["id"], "DEPARTMENT": dept["id"]},
            ),
            _ln(accts["1002"]["id"], "银行代发", credit="15000.00"),
        ],
    )
    await _assert_all_recon_pass(client, headers, bid, "2026-01")
    c1 = await client.post(f"/api/v1/books/{bid}/periods/2026-01/close", headers=headers, json={})
    assert c1.status_code == 200, c1.text
    await _assert_all_recon_pass(client, headers, bid, "2026-01")
    inc_jan = (
        await client.get(
            f"/api/v1/books/{bid}/reports/income-statement?period=2026-01&period_type=MONTH",
            headers=headers,
        )
    ).json()["data"]
    assert inc_jan["current_net_profit"] == "31000.00"

    # --- 2026-02 ---
    await _post(
        client,
        headers,
        bid,
        "2026-02-05",
        "赊销收入",
        [
            _ln(accts["1122"]["id"], "应收账款", debit="20000.00", aux={"CUSTOMER": cust["id"]}),
            _ln(accts["5001"]["id"], "销售收入", credit="20000.00", aux={"CUSTOMER": cust["id"]}),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-02-12",
        "收回部分应收",
        [
            _ln(accts["1002"]["id"], "收款", debit="12000.00"),
            _ln(accts["1122"]["id"], "冲应收", credit="12000.00", aux={"CUSTOMER": cust["id"]}),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-02-18",
        "购置设备",
        [
            _ln(accts["1601"]["id"], "购置设备", debit="30000.00", aux={"DEPARTMENT": dept["id"]}),
            _ln(accts["1002"]["id"], "付款", credit="30000.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-02-20",
        "短期借款",
        [
            _ln(accts["1002"]["id"], "借款到账", debit="50000.00"),
            _ln(accts["2001"]["id"], "短期借款", credit="50000.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-02-25",
        "缴纳税款",
        [
            _ln(accts["222115"]["id"], "缴增值税", debit="500.00"),
            _ln(accts["1002"]["id"], "划税", credit="500.00"),
        ],
    )
    await _assert_all_recon_pass(client, headers, bid, "2026-02")
    assert (
        await client.post(f"/api/v1/books/{bid}/periods/2026-02/close", headers=headers, json={})
    ).status_code == 200
    await _assert_all_recon_pass(client, headers, bid, "2026-02")

    # --- 2026-03（含利润分配与还款付息）---
    await _post(
        client,
        headers,
        bid,
        "2026-03-10",
        "宣告分红",
        [
            _ln(accts["310402"]["id"], "分配利润", debit="5000.00"),
            _ln(accts["2232"]["id"], "应付利润", credit="5000.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-03-15",
        "支付分红",
        [
            _ln(accts["2232"]["id"], "付利润", debit="5000.00"),
            _ln(accts["1002"]["id"], "银行付款", credit="5000.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-03-22",
        "还款及利息",
        [
            _ln(accts["2001"]["id"], "归还本金", debit="20000.00"),
            _ln(accts["560301"]["id"], "支付利息", debit="600.00"),
            _ln(accts["1002"]["id"], "银行扣款", credit="20600.00"),
        ],
    )
    await _assert_all_recon_pass(client, headers, bid, "2026-03")
    assert (
        await client.post(f"/api/v1/books/{bid}/periods/2026-03/close", headers=headers, json={})
    ).status_code == 200
    await _assert_all_recon_pass(client, headers, bid, "2026-03")

    # 校验 Q1 季报净利润 = (50000 - 4000 - 15000) + 20000 - 600 = 50400.00
    inc_q1 = (
        await client.get(
            f"/api/v1/books/{bid}/reports/income-statement?period=2026-03&period_type=QUARTER",
            headers=headers,
        )
    ).json()["data"]
    assert inc_q1["current_net_profit"] == "50400.00"
    assert inc_q1["ytd_net_profit"] == "50400.00"

    # 期末货币资金 = 300k+50.5k-4k-15k+12k-30k+50k-0.5k-5k-20.6k = 337400.00
    cf_q1 = (
        await client.get(
            f"/api/v1/books/{bid}/reports/cash-flow?period=2026-03&period_type=QUARTER",
            headers=headers,
        )
    ).json()["data"]
    assert cf_q1["is_cash_tied"] is True
    assert cf_q1["ytd_cash_end"] == "337400.00"
    assert cf_q1["ytd_net_increase"] == "37400.00"
    cf_lines = {ln["line_no"]: ln for ln in cf_q1["lines"]}
    assert cf_lines[1]["ytd_amount"] == "62500.00"
    assert cf_lines[12]["ytd_amount"] == "30000.00"

    # 穿透行次 1（销售收现）
    drill = (
        await client.get(
            f"/api/v1/books/{bid}/reports/cash-flow/drilldown"
            "?period=2026-03&line_no=1&period_type=YTD",
            headers=headers,
        )
    ).json()["data"]
    assert drill["total_amount"] == "62500.00"
    assert len(drill["items"]) >= 3

    # 导出三表 Excel 并用 openpyxl 校验 4 个 sheet
    xlsx_resp = await client.get(
        f"/api/v1/books/{bid}/reports/export"
        "?period=2026-03&report_type=ALL&period_type=QUARTER&format=xlsx",
        headers=headers,
    )
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content))
    assert wb.sheetnames == ["资产负债表", "利润表", "现金流量表", "勾稽校验"]

    html_resp = await client.get(
        f"/api/v1/books/{bid}/reports/export?period=2026-03&report_type=ALL&format=html",
        headers=headers,
    )
    assert html_resp.status_code == 200
    assert "资产负债表" in html_resp.text

    pdf_resp = await client.get(
        f"/api/v1/books/{bid}/reports/export?period=2026-03&report_type=BALANCE_SHEET&format=pdf",
        headers=headers,
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF-")


async def test_general_enterprise_q1_full_cycle(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    headers, bid, accts = await _bootstrap_book(
        client,
        email="q1-ent@finbox-test.cn",
        standard="ENTERPRISE",
        taxpayer_type="GENERAL",
        credit_code="91310000MA1Q1E002X",
    )
    cust = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "CUSTOMER", "code": "EC01", "name": "大企业客户"},
        )
    ).json()["data"]
    proj = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "PROJECT", "code": "P01", "name": "AI研发项目"},
        )
    ).json()["data"]
    dept = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "DEPARTMENT", "code": "ED01", "name": "研发中心"},
        )
    ).json()["data"]

    # 期初平衡：银行 500k + 应收 100k - 坏账准备 5k = 实收资本 595k
    ob = await client.put(
        f"/api/v1/books/{bid}/opening-balances",
        headers=headers,
        json={
            "items": [
                _ob_row(accts["1002"]["id"], debit="500000.00"),
                _ob_row(accts["1122"]["id"], debit="100000.00"),
                _ob_row(accts["1231"]["id"], credit="5000.00"),
                _ob_row(accts["4001"]["id"], credit="595000.00"),
            ]
        },
    )
    assert ob.status_code == 200, ob.text

    # --- 2026-01（一般纳税人销项/进项/研发/以前年度损益调整 6901）---
    await _post(
        client,
        headers,
        bid,
        "2026-01-06",
        "销售商品收款",
        [
            _ln(accts["1002"]["id"], "收货款", debit="113000.00"),
            _ln(accts["6001"]["id"], "销售收入", credit="100000.00", aux={"CUSTOMER": cust["id"]}),
            _ln(accts["22210105"]["id"], "销项税13%", credit="13000.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-01-10",
        "采购存货",
        [
            _ln(accts["1405"]["id"], "入库商品", debit="40000.00"),
            _ln(accts["22210101"]["id"], "进项税13%", debit="5200.00"),
            _ln(accts["1002"]["id"], "付货款", credit="45200.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-01-25",
        "结转主营成本",
        [
            _ln(accts["6401"]["id"], "营业成本", debit="30000.00", aux={"PROJECT": proj["id"]}),
            _ln(accts["1405"]["id"], "出库商品", credit="30000.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-01-28",
        "研发费用",
        [
            _ln(
                accts["6604"]["id"],
                "研发投入",
                debit="12000.00",
                aux={"PROJECT": proj["id"], "DEPARTMENT": dept["id"]},
            ),
            _ln(accts["1002"]["id"], "付研发费", credit="12000.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-01-29",
        "以前年度损益调整",
        [
            _ln(accts["1002"]["id"], "退回上年费用", debit="2000.00"),
            _ln(accts["6901"]["id"], "损益调整", credit="2000.00"),
        ],
    )
    await _assert_all_recon_pass(client, headers, bid, "2026-01")
    assert (
        await client.post(f"/api/v1/books/{bid}/periods/2026-01/close", headers=headers, json={})
    ).status_code == 200
    await _assert_all_recon_pass(client, headers, bid, "2026-01")

    # --- 2026-02（购置固定资产带进项税 + 租赁负债还款）---
    await _post(
        client,
        headers,
        bid,
        "2026-02-10",
        "购置生产设备",
        [
            _ln(accts["1601"]["id"], "设备原值", debit="50000.00", aux={"DEPARTMENT": dept["id"]}),
            _ln(accts["22210101"]["id"], "设备进项税", debit="6500.00"),
            _ln(accts["1002"]["id"], "付款", credit="56500.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-02-20",
        "偿还租赁负债",
        [
            _ln(accts["2702"]["id"], "付租金本息", debit="4000.00"),
            _ln(accts["1002"]["id"], "银行付款", credit="4000.00"),
        ],
    )
    await _assert_all_recon_pass(client, headers, bid, "2026-02")
    assert (
        await client.post(f"/api/v1/books/{bid}/periods/2026-02/close", headers=headers, json={})
    ).status_code == 200
    await _assert_all_recon_pass(client, headers, bid, "2026-02")

    # --- 2026-03（增资 + 缴税）---
    await _post(
        client,
        headers,
        bid,
        "2026-03-05",
        "股东增资",
        [
            _ln(accts["1002"]["id"], "增资款", debit="100000.00"),
            _ln(accts["4001"]["id"], "实收资本", credit="100000.00"),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-03-15",
        "缴纳增值税",
        [
            _ln(accts["22210102"]["id"], "已交增值税", debit="1300.00"),
            _ln(accts["1002"]["id"], "银行划缴", credit="1300.00"),
        ],
    )
    await _assert_all_recon_pass(client, headers, bid, "2026-03")
    assert (
        await client.post(f"/api/v1/books/{bid}/periods/2026-03/close", headers=headers, json={})
    ).status_code == 200
    await _assert_all_recon_pass(client, headers, bid, "2026-03")

    # 企业准则利润表净利润 = 100000 - 30000 - 12000 = 58000.00（不含 6901）
    inc_q1 = (
        await client.get(
            f"/api/v1/books/{bid}/reports/income-statement?period=2026-03&period_type=QUARTER",
            headers=headers,
        )
    ).json()["data"]
    assert inc_q1["ytd_net_profit"] == "58000.00"

    # 设备购置含进项税归入 INV_OUT_CAPEX (line 15 = 56500.00)，增资归入 line 19 = 100000.00
    cf_q1 = (
        await client.get(
            f"/api/v1/books/{bid}/reports/cash-flow?period=2026-03&period_type=QUARTER",
            headers=headers,
        )
    ).json()["data"]
    assert cf_q1["is_cash_tied"] is True
    cf_lines = {ln["line_no"]: ln for ln in cf_q1["lines"]}
    assert cf_lines[1]["ytd_amount"] == "113000.00"
    assert cf_lines[5]["ytd_amount"] == "45200.00"
    assert cf_lines[15]["ytd_amount"] == "56500.00"
    assert cf_lines[19]["ytd_amount"] == "100000.00"


async def test_mid_year_start_book_reconciliation_and_quarter_cash_flow(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    """回归：年中/年末启用账套（2026-12）在三表、季报现金流与跨期余额表中的期初与勾稽。"""
    client, _db = api_db_client
    headers, bid, accts = await _bootstrap_book(
        client,
        email="midyear-202612@finbox-test.cn",
        standard="SMALL_ENTERPRISE",
        taxpayer_type="SMALL_SCALE",
        credit_code="91310000MA1MY1201X",
    )
    # 重新建一个 2026-12 启用账套
    book12 = (
        await client.post(
            "/api/v1/books",
            headers=headers,
            json={
                "name": "年末启用测试企业",
                "credit_code": "91310000MA1MY1202X",
                "accounting_standard": "SMALL_ENTERPRISE",
                "taxpayer_type": "SMALL_SCALE",
                "start_period": "2026-12",
            },
        )
    ).json()["data"]
    bid = book12["id"]
    accts = {
        a["code"]: a
        for a in (await client.get(f"/api/v1/books/{bid}/accounts", headers=headers)).json()["data"]
    }
    cust = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "CUSTOMER", "code": "MC01", "name": "年末客户"},
        )
    ).json()["data"]
    dept = (
        await client.post(
            f"/api/v1/books/{bid}/aux-items",
            headers=headers,
            json={"aux_type": "DEPARTMENT", "code": "MD01", "name": "综合部"},
        )
    ).json()["data"]

    ob = await client.put(
        f"/api/v1/books/{bid}/opening-balances",
        headers=headers,
        json={
            "items": [
                _ob_row(accts["1002"]["id"], debit="500000.00"),
                _ob_row(accts["3001"]["id"], credit="500000.00"),
            ]
        },
    )
    assert ob.status_code == 200, ob.text

    await _post(
        client,
        headers,
        bid,
        "2026-12-10",
        "收到服务费",
        [
            _ln(accts["1002"]["id"], "收款", debit="80000.00"),
            _ln(accts["5001"]["id"], "收入", credit="80000.00", aux={"CUSTOMER": cust["id"]}),
        ],
    )
    await _post(
        client,
        headers,
        bid,
        "2026-12-15",
        "支付租金办公费",
        [
            _ln(accts["560202"]["id"], "办公费", debit="12000.00", aux={"DEPARTMENT": dept["id"]}),
            _ln(accts["1002"]["id"], "付款", credit="12000.00"),
        ],
    )

    # 结账前：四项勾稽全零误差，月报/季报现金流期初=500000、期末=568000
    await _assert_all_recon_pass(client, headers, bid, "2026-12")
    for ptype in ("MONTH", "QUARTER"):
        cf = (
            await client.get(
                f"/api/v1/books/{bid}/reports/cash-flow?period=2026-12&period_type={ptype}",
                headers=headers,
            )
        ).json()["data"]
        assert cf["current_cash_begin"] == "500000.00"
        assert cf["current_cash_end"] == "568000.00"
        assert cf["ytd_cash_begin"] == "500000.00"
        assert cf["ytd_cash_end"] == "568000.00"
        assert cf["is_cash_tied"] is True

    # 跨期查 2026-01..2026-12 科目余额表：期初 500000.00，结账前借方合计含未结损益 12000
    tb = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/trial-balance"
            "?period_from=2026-01&period_to=2026-12",
            headers=headers,
        )
    ).json()["data"]
    assert tb["total_opening_debit"] == "500000.00"
    assert tb["total_ending_debit"] == "580000.00"
    row_1002 = next(r for r in tb["rows"] if r["code"] == "1002")
    assert row_1002["ending_debit"] == "568000.00"

    # 结账后：四项勾稽依然严格 0.00 误差，且科目余额表期末借方合计回归 568000.00
    close_resp = await client.post(
        f"/api/v1/books/{bid}/periods/2026-12/close", headers=headers, json={}
    )
    assert close_resp.status_code == 200, close_resp.text
    await _assert_all_recon_pass(client, headers, bid, "2026-12")
    tb_after = (
        await client.get(
            f"/api/v1/books/{bid}/ledgers/trial-balance"
            "?period_from=2026-01&period_to=2026-12",
            headers=headers,
        )
    ).json()["data"]
    assert tb_after["total_ending_debit"] == "568000.00"

    # 校验导出三表 ALL (YTD) 成功且含 4 个工作表
    exp = await client.get(
        f"/api/v1/books/{bid}/reports/export"
        "?period=2026-12&report_type=ALL&period_type=YTD&format=xlsx",
        headers=headers,
    )
    assert exp.status_code == 200
    assert load_workbook(io.BytesIO(exp.content)).sheetnames == [
        "资产负债表",
        "利润表",
        "现金流量表",
        "勾稽校验",
    ]
