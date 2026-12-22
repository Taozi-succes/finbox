"""一人公司股东往来台账与报税待办清单集成测试。"""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


async def _register_and_create_book(
    client: AsyncClient,
    *,
    period: str = "2026-12",
    accounting_standard: str = "SMALL_ENTERPRISE",
) -> dict:
    tag = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"opc_{tag}@finbox.cn",
            "password": "StrongPassword123!",
            "full_name": "OPC老板",
            "tenant_name": f"OPC测试公司-{tag}",
        },
    )
    assert reg.status_code == 201, reg.text
    token = reg.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    book_res = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": f"星辰OPC{tag}",
            "credit_code": f"91310115OP{tag[:6].upper()}88",
            "accounting_standard": accounting_standard,
            "taxpayer_type": "SMALL_SCALE",
            "start_period": period,
        },
    )
    assert book_res.status_code == 201, book_res.text
    return {
        "headers": headers,
        "book_id": book_res.json()["data"]["id"],
        "book_name": book_res.json()["data"]["name"],
        "tag": tag,
    }


async def test_owner_ledger_full_lifecycle(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    ctx = await _register_and_create_book(client, period="2026-12")
    h = ctx["headers"]
    bid = ctx["book_id"]

    # 1. 登记一笔股东个人垫付费用（不立即生凭证）
    adv = await client.post(
        f"/api/v1/books/{bid}/owner/transactions",
        headers=h,
        json={
            "tx_type": "ADVANCE_EXPENSE",
            "tx_date": "2026-12-16",
            "amount": "500.00",
            "payment_channel": "PERSONAL_WECHAT",
            "has_invoice": True,
            "invoice_no": "26120001",
            "summary": "刻制公章财务章",
        },
    )
    assert adv.status_code == 201, adv.text
    adv_id = adv.json()["data"]["id"]
    assert adv.json()["data"]["status"] == "DRAFT"

    # 2. 拒绝浮点金额
    bad = await client.post(
        f"/api/v1/books/{bid}/owner/transactions",
        headers=h,
        json={
            "tx_type": "ADVANCE_EXPENSE",
            "tx_date": "2026-12-16",
            "amount": 12.34,
            "payment_channel": "PERSONAL_WECHAT",
        },
    )
    assert bad.status_code == 422

    # 3. 一键生成草稿凭证并校验不可直接删除
    gv = await client.post(
        f"/api/v1/books/{bid}/owner/transactions/{adv_id}/generate-voucher",
        headers=h,
        json={"auto_post": True},
    )
    assert gv.status_code == 200, gv.text
    assert gv.json()["data"]["status"] == "VOUCHERED"
    assert gv.json()["data"]["voucher_id"]

    del_blocked = await client.delete(
        f"/api/v1/books/{bid}/owner/transactions/{adv_id}",
        headers=h,
    )
    assert del_blocked.status_code == 409

    # 4. 登记一笔股东临时借款 -> 触发 12 月年底视同分红风险预警
    loan = await client.post(
        f"/api/v1/books/{bid}/owner/transactions",
        headers=h,
        json={
            "tx_type": "OWNER_LOAN_OUT",
            "tx_date": "2026-12-18",
            "amount": "10000.00",
            "payment_channel": "CORPORATE_BANK",
            "summary": "临时周转借款",
            "generate_voucher": True,
        },
    )
    assert loan.status_code == 201, loan.text

    ledger = await client.get(f"/api/v1/books/{bid}/owner/transactions", headers=h)
    assert ledger.status_code == 200, ledger.text
    summary = ledger.json()["data"]["summary"]
    assert summary["company_owes_owner"] == "500.00"
    assert summary["owner_owes_company"] == "10000.00"
    assert summary["net_balance"] == "-9500.00"
    assert summary["year_end_dividend_risk"] is True
    assert "20%" in summary["risk_message"]

    # 5. 偿还垫付 + 归还借款 -> 净额清零且风险解除
    reimb = await client.post(
        f"/api/v1/books/{bid}/owner/transactions",
        headers=h,
        json={
            "tx_type": "REIMBURSEMENT",
            "tx_date": "2026-12-20",
            "amount": "500.00",
            "payment_channel": "CORPORATE_BANK",
            "summary": "报销刻章费",
        },
    )
    assert reimb.status_code == 201
    repay = await client.post(
        f"/api/v1/books/{bid}/owner/transactions",
        headers=h,
        json={
            "tx_type": "OWNER_REPAY_IN",
            "tx_date": "2026-12-21",
            "amount": "10000.00",
            "payment_channel": "CORPORATE_BANK",
            "summary": "归还临时借款",
        },
    )
    assert repay.status_code == 201

    cleared = (
        await client.get(f"/api/v1/books/{bid}/owner/transactions", headers=h)
    ).json()["data"]["summary"]
    assert cleared["company_owes_owner"] == "0.00"
    assert cleared["owner_owes_company"] == "0.00"
    assert cleared["year_end_dividend_risk"] is False

    # 6. 彻底删除账套应级联清理 owner_transactions 无外键报错
    del_book = await client.post(
        f"/api/v1/books/{bid}/delete",
        headers=h,
        json={"confirm_name": ctx["book_name"], "password": "StrongPassword123!"},
    )
    assert del_book.status_code == 200, del_book.text


async def test_tax_filing_guide_zero_filing_and_checklist(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    ctx = await _register_and_create_book(client, period="2026-12")
    h = ctx["headers"]
    bid = ctx["book_id"]

    res = await client.get(
        f"/api/v1/books/{bid}/tax/filing-guide",
        headers=h,
        params={"period": "2026-12"},
    )
    assert res.status_code == 200, res.text
    guide = res.json()["data"]
    assert guide["period"] == "2026-12"
    assert guide["quarter_key"] == "2026-Q4"
    assert guide["all_zero_recommended"] is True
    assert guide["estimated_total_tax"] == "0.00"
    codes = {it["item_code"] for it in guide["items"]}
    assert {
        "IIT_MONTHLY",
        "VAT_PERIOD",
        "CIT_PERIOD",
        "FIN_STATEMENTS",
        "STAMP_DUTY",
        "ANNUAL_AIC_REPORT",
        "ANNUAL_CIT_RECON",
    }.issubset(codes)

    # 标记个税已零申报并保存回执号
    upd = await client.put(
        f"/api/v1/books/{bid}/tax/filing-guide/checklist",
        headers=h,
        json={
            "period": "2026-12",
            "item_code": "IIT_MONTHLY",
            "is_completed": True,
            "is_zero_filing": True,
            "receipt_no": "IIT-202612-001",
            "note": "零申报完成",
        },
    )
    assert upd.status_code == 200, upd.text
    after = upd.json()["data"]
    assert after["completed_count"] == 1
    iit_item = next(it for it in after["items"] if it["item_code"] == "IIT_MONTHLY")
    assert iit_item["is_completed"] is True
    assert iit_item["receipt_no"] == "IIT-202612-001"

    # 季度参数归一化：2026-Q4 -> 2026-12（避免 HTTP 500）
    q_res = await client.get(
        f"/api/v1/books/{bid}/tax/filing-guide",
        headers=h,
        params={"period": "2026-Q4"},
    )
    assert q_res.status_code == 200, q_res.text
    assert q_res.json()["data"]["period"] == "2026-12"

    # 非法 item_code 应返回 422
    bad_ck = await client.put(
        f"/api/v1/books/{bid}/tax/filing-guide/checklist",
        headers=h,
        json={
            "period": "2026-12",
            "item_code": "INVALID_CODE",
            "is_completed": True,
        },
    )
    assert bad_ck.status_code == 422, bad_ck.text


async def test_owner_voucher_unlink_and_cashier_rbac(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    ctx = await _register_and_create_book(client, period="2026-12")
    h = ctx["headers"]
    bid = ctx["book_id"]

    # 1. 创建垫付并同步生成草稿凭证 -> 删除草稿凭证后应重置往来状态并允许删除
    adv = await client.post(
        f"/api/v1/books/{bid}/owner/transactions",
        headers=h,
        json={
            "tx_type": "ADVANCE_EXPENSE",
            "tx_date": "2026-12-17",
            "amount": "320.00",
            "payment_channel": "PERSONAL_ALIPAY",
            "summary": "测试草稿凭证联动",
            "generate_voucher": True,
            "auto_post": False,
        },
    )
    assert adv.status_code == 201, adv.text
    adv_id = adv.json()["data"]["id"]
    voucher_id = adv.json()["data"]["voucher_id"]
    assert voucher_id

    del_v = await client.delete(f"/api/v1/books/{bid}/vouchers/{voucher_id}", headers=h)
    assert del_v.status_code == 200, del_v.text

    ledger = (
        await client.get(f"/api/v1/books/{bid}/owner/transactions", headers=h)
    ).json()["data"]["items"]
    row = next(it for it in ledger if it["id"] == adv_id)
    assert row["status"] == "DRAFT"
    assert row["voucher_id"] is None

    del_tx = await client.delete(f"/api/v1/books/{bid}/owner/transactions/{adv_id}", headers=h)
    assert del_tx.status_code == 200, del_tx.text

    # 2. CASHIER 不可在新建往来时越权生成凭证，但不生凭证可正常保存
    cashier_email = f"cashier_{ctx['tag']}@finbox.cn"
    add_m = await client.post(
        "/api/v1/tenants/members",
        headers=h,
        json={
            "email": cashier_email,
            "role": "CASHIER",
            "full_name": "出纳测试",
            "password": "StrongPassword123!",
        },
    )
    assert add_m.status_code == 201, add_m.text
    login_c = await client.post(
        "/api/v1/auth/login",
        json={"email": cashier_email, "password": "StrongPassword123!"},
    )
    assert login_c.status_code == 200, login_c.text
    ch = {"Authorization": f"Bearer {login_c.json()['data']['access_token']}"}

    forbid = await client.post(
        f"/api/v1/books/{bid}/owner/transactions",
        headers=ch,
        json={
            "tx_type": "ADVANCE_EXPENSE",
            "tx_date": "2026-12-18",
            "amount": "100.00",
            "payment_channel": "PERSONAL_WECHAT",
            "generate_voucher": True,
        },
    )
    assert forbid.status_code == 403, forbid.text

    allow = await client.post(
        f"/api/v1/books/{bid}/owner/transactions",
        headers=ch,
        json={
            "tx_type": "ADVANCE_EXPENSE",
            "tx_date": "2026-12-18",
            "amount": "100.00",
            "payment_channel": "PERSONAL_WECHAT",
            "generate_voucher": False,
        },
    )
    assert allow.status_code == 201, allow.text


async def test_filing_guide_liability_exact_match_and_enterprise_rows(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    ctx = await _register_and_create_book(client, period="2026-12")
    h = ctx["headers"]
    bid = ctx["book_id"]

    accts = (await client.get(f"/api/v1/books/{bid}/accounts", headers=h)).json()["data"]
    by_code = {a["code"]: a["id"] for a in accts}

    # 借：1002 银行存款 50000.00；贷：2501 长期借款 50000.00（非流动负债）
    v = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=h,
        json={
            "voucher_date": "2026-12-19",
            "voucher_word": "记",
            "summary": "取得长期借款",
            "lines": [
                {
                    "account_id": by_code["1002"],
                    "summary": "取得长期借款",
                    "debit_amount": "50000.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": by_code["2501"],
                    "summary": "取得长期借款",
                    "debit_amount": "0.00",
                    "credit_amount": "50000.00",
                },
            ],
        },
    )
    assert v.status_code == 201, v.text
    vid = v.json()["data"]["id"]
    assert (
        await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/approve", headers=h)
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/post", headers=h)
    ).status_code == 200

    guide = (
        await client.get(
            f"/api/v1/books/{bid}/tax/filing-guide", headers=h, params={"period": "2026-12"}
        )
    ).json()["data"]
    aic = next(it for it in guide["items"] if it["item_code"] == "ANNUAL_AIC_REPORT")
    liab_row = next(r for r in aic["copy_rows"] if r["label"] == "负债总额")
    assert liab_row["value"] == "50000.00"

    # 企业会计准则账套应动态输出 BS-6（其他应收款）和 BS-38（其他应付款）
    ent = await _register_and_create_book(
        client, period="2026-12", accounting_standard="ENTERPRISE"
    )
    ent_guide = (
        await client.get(
            f"/api/v1/books/{ent['book_id']}/tax/filing-guide",
            headers=ent["headers"],
            params={"period": "2026-12"},
        )
    ).json()["data"]
    ent_fin = next(it for it in ent_guide["items"] if it["item_code"] == "FIN_STATEMENTS")
    oar = next(r for r in ent_fin["copy_rows"] if "其他应收款" in r["label"])
    oap = next(r for r in ent_fin["copy_rows"] if "其他应付款" in r["label"])
    assert oar["row_no"] == "BS-6"
    assert oap["row_no"] == "BS-38"
