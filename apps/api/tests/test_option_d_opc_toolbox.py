"""选项 D 集成测试：5 年实缴资本追踪、老板拿钱税负模拟器与月底 5 分钟一键月结向导。"""

import uuid
from decimal import Decimal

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
            "email": f"optd_{tag}@finbox.cn",
            "password": "StrongPassword123!",
            "full_name": "OPC老板",
            "tenant_name": f"OPTD-{tag}",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['data']['access_token']}"}
    book_res = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": f"实缴测试{tag}",
            "credit_code": f"91310115OD{tag[:6].upper()}88",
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


async def test_owner_capital_lifecycle_stamp_duty_unlink_and_rbac(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    ctx = await _register_and_create_book(client, accounting_standard="SMALL_ENTERPRISE")
    h = ctx["headers"]
    bid = ctx["book_id"]

    # 1. 配置认缴资本 10 万 + 成立日 2026-12-15 -> 自动推算 5 年截止 2031-12-15
    prof = await client.put(
        f"/api/v1/books/{bid}/owner/capital/profile",
        headers=h,
        json={
            "subscribed_capital": "100000.00",
            "established_date": "2026-12-15",
            "shareholder_name": "张三",
        },
    )
    assert prof.status_code == 200, prof.text
    assert prof.json()["data"]["profile"]["paid_in_deadline"] == "2031-12-15"

    # 2. 拒绝浮点金额
    bad = await client.post(
        f"/api/v1/books/{bid}/owner/capital/contributions",
        headers=h,
        json={"contribution_date": "2026-12-20", "amount": 20000.0},
    )
    assert bad.status_code == 422

    # 3. 登记实缴 2 万，联动生成草稿凭证（贷 3001）+ 营业账簿印花税
    c1 = await client.post(
        f"/api/v1/books/{bid}/owner/capital/contributions",
        headers=h,
        json={
            "contribution_date": "2026-12-20",
            "amount": "20000.00",
            "shareholder_name": "张三",
            "method": "MONETARY",
            "bank_receipt_no": "RCB-001",
            "summary": "首期货币实缴",
            "generate_voucher": True,
            "auto_post": False,
            "record_stamp_duty": True,
        },
    )
    assert c1.status_code == 201, c1.text
    c1_data = c1.json()["data"]
    assert c1_data["status"] == "VOUCHERED"
    assert c1_data["voucher_id"]
    assert c1_data["stamp_duty_entry_id"]

    cap = (await client.get(f"/api/v1/books/{bid}/owner/capital", headers=h)).json()["data"]
    assert cap["summary"]["paid_in_total"] == "20000.00"
    assert cap["summary"]["remaining_capital"] == "80000.00"
    assert cap["summary"]["completion_ratio_pct"] == "20.00"
    assert cap["summary"]["equity_account_code"] == "3001"

    # 4. 已生凭证不可直接删除；删除草稿凭证后应回退 DRAFT 并允许删除
    blocked = await client.delete(
        f"/api/v1/books/{bid}/owner/capital/contributions/{c1_data['id']}",
        headers=h,
    )
    assert blocked.status_code == 409

    del_v = await client.delete(
        f"/api/v1/books/{bid}/vouchers/{c1_data['voucher_id']}", headers=h
    )
    assert del_v.status_code == 200, del_v.text

    del_c = await client.delete(
        f"/api/v1/books/{bid}/owner/capital/contributions/{c1_data['id']}",
        headers=h,
    )
    assert del_c.status_code == 200, del_c.text

    # 删除草稿出资应同步清理未生凭证的关联印花税台账，防止孤儿计税
    stamp_after_del = (
        await client.get(f"/api/v1/books/{bid}/tax/stamp-duty", headers=h)
    ).json()["data"]["items"]
    assert all(item["id"] != c1_data["stamp_duty_entry_id"] for item in stamp_after_del)

    # 关联印花税已生凭证时，禁止删除出资记录（409）
    c2 = await client.post(
        f"/api/v1/books/{bid}/owner/capital/contributions",
        headers=h,
        json={
            "contribution_date": "2026-12-21",
            "amount": "10000.00",
            "generate_voucher": False,
            "record_stamp_duty": True,
        },
    )
    assert c2.status_code == 201, c2.text
    c2_data = c2.json()["data"]
    assert c2_data["stamp_duty_entry_id"]
    sd_v = await client.post(
        f"/api/v1/books/{bid}/tax/stamp-duty/generate-voucher",
        headers=h,
        json={"entry_ids": [c2_data["stamp_duty_entry_id"]], "auto_post": False},
    )
    assert sd_v.status_code == 200, sd_v.text
    blocked_sd = await client.delete(
        f"/api/v1/books/{bid}/owner/capital/contributions/{c2_data['id']}",
        headers=h,
    )
    assert blocked_sd.status_code == 409
    assert blocked_sd.json()["code"] == "CAPITAL_STAMP_DUTY_VOUCHERED"

    # 5. CASHIER 越权 generate_voucher=true 或 record_stamp_duty=true 返回 403
    cashier_email = f"cap_cashier_{ctx['tag']}@finbox.cn"
    assert (
        await client.post(
            "/api/v1/tenants/members",
            headers=h,
            json={
                "email": cashier_email,
                "role": "CASHIER",
                "full_name": "出纳",
                "password": "StrongPassword123!",
            },
        )
    ).status_code == 201
    c_tok = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": cashier_email, "password": "StrongPassword123!"},
        )
    ).json()["data"]["access_token"]
    forbid = await client.post(
        f"/api/v1/books/{bid}/owner/capital/contributions",
        headers={"Authorization": f"Bearer {c_tok}"},
        json={
            "contribution_date": "2026-12-20",
            "amount": "1000.00",
            "generate_voucher": True,
            "record_stamp_duty": False,
        },
    )
    assert forbid.status_code == 403
    forbid_tax = await client.post(
        f"/api/v1/books/{bid}/owner/capital/contributions",
        headers={"Authorization": f"Bearer {c_tok}"},
        json={
            "contribution_date": "2026-12-20",
            "amount": "1000.00",
            "generate_voucher": False,
            "record_stamp_duty": True,
        },
    )
    assert forbid_tax.status_code == 403
    assert forbid_tax.json()["code"] == "FORBIDDEN_TAX_ROLE"

    # 6. 企业会计准则账套应使用科目 4001 并支持彻底删账级联清理
    ent = await _register_and_create_book(client, accounting_standard="ENTERPRISE")
    ent_cap = (
        await client.get(f"/api/v1/books/{ent['book_id']}/owner/capital", headers=ent["headers"])
    ).json()["data"]
    assert ent_cap["summary"]["equity_account_code"] == "4001"
    ent_c = await client.post(
        f"/api/v1/books/{ent['book_id']}/owner/capital/contributions",
        headers=ent["headers"],
        json={
            "contribution_date": "2026-12-20",
            "amount": "50000.00",
            "generate_voucher": True,
            "record_stamp_duty": True,
        },
    )
    assert ent_c.status_code == 201, ent_c.text
    del_book = await client.post(
        f"/api/v1/books/{ent['book_id']}/delete",
        headers=ent["headers"],
        json={"confirm_name": ent["book_name"], "password": "StrongPassword123!"},
    )
    assert del_book.status_code == 200, del_book.text


async def test_owner_compensation_simulator_decimal_and_cliff(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    ctx = await _register_and_create_book(client)
    h = ctx["headers"]
    bid = ctx["book_id"]

    bad = await client.post(
        f"/api/v1/books/{bid}/tax/owner-compensation-sim",
        headers=h,
        json={"pre_tax_profit_before_salary": 300000.0},
    )
    assert bad.status_code == 422

    # 0 利润
    z = (
        await client.post(
            f"/api/v1/books/{bid}/tax/owner-compensation-sim",
            headers=h,
            json={"pre_tax_profit_before_salary": "0.00"},
        )
    ).json()["data"]
    assert z["plans"][0]["total_tax"] == "0.00"

    # 30 万利润 + 自定义方案
    res = await client.post(
        f"/api/v1/books/{bid}/tax/owner-compensation-sim",
        headers=h,
        json={
            "pre_tax_profit_before_salary": "300000.00",
            "custom_monthly_salary": "8000.00",
            "custom_annual_bonus": "36000.00",
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert len(data["plans"]) == 5
    rec = next(p for p in data["plans"] if p["is_recommended"])
    assert rec["plan_code"] == "OPTIMAL_MIX"
    assert Decimal(rec["saved_vs_all_dividend"]) > Decimal("0.00")

    # 20 万利润：固定年终奖临界点 + 剩余发工资（年薪 16.4 万 + 年终奖 3.6 万，税负 ¥8,960.00）
    p20 = (
        await client.post(
            f"/api/v1/books/{bid}/tax/owner-compensation-sim",
            headers=h,
            json={"pre_tax_profit_before_salary": "200000.00"},
        )
    ).json()["data"]
    p20_opt = next(p for p in p20["plans"] if p["plan_code"] == "OPTIMAL_MIX")
    assert p20_opt["annual_salary"] == "164000.00"
    assert p20_opt["annual_bonus"] == "36000.00"
    assert p20_opt["total_tax"] == "8960.00"

    # 40 万利润：年薪 25.6 万 + 年终奖 14.4 万，税负 ¥36,470.00
    p40 = (
        await client.post(
            f"/api/v1/books/{bid}/tax/owner-compensation-sim",
            headers=h,
            json={"pre_tax_profit_before_salary": "400000.00"},
        )
    ).json()["data"]
    p40_opt = next(p for p in p40["plans"] if p["plan_code"] == "OPTIMAL_MIX")
    assert p40_opt["annual_salary"] == "256000.00"
    assert p40_opt["annual_bonus"] == "144000.00"
    assert p40_opt["total_tax"] == "36470.00"

    # 150 万利润且非小微（25% 企税）：利用 35% 档位，最优税负 ¥376,420.00
    p150 = (
        await client.post(
            f"/api/v1/books/{bid}/tax/owner-compensation-sim",
            headers=h,
            json={
                "pre_tax_profit_before_salary": "1500000.00",
                "cit_small_low_profit_eligible": False,
            },
        )
    ).json()["data"]
    p150_opt = next(p for p in p150["plans"] if p["plan_code"] == "OPTIMAL_MIX")
    assert p150_opt["total_tax"] == "376420.00"

    # 自定义方案合计超过税前利润应返回 422 CUSTOM_COMP_EXCEEDS_PROFIT
    over = await client.post(
        f"/api/v1/books/{bid}/tax/owner-compensation-sim",
        headers=h,
        json={
            "pre_tax_profit_before_salary": "300000.00",
            "custom_monthly_salary": "50000.00",
        },
    )
    assert over.status_code == 422
    assert over.json()["code"] == "CUSTOM_COMP_EXCEEDS_PROFIT"

    # 320 万利润：验证跨越 300 万企税临界点时最优组合显著省税
    cliff = (
        await client.post(
            f"/api/v1/books/{bid}/tax/owner-compensation-sim",
            headers=h,
            json={"pre_tax_profit_before_salary": "3200000.00"},
        )
    ).json()["data"]
    cliff_div = next(p for p in cliff["plans"] if p["plan_code"] == "ALL_DIVIDEND")
    cliff_opt = next(p for p in cliff["plans"] if p["plan_code"] == "OPTIMAL_MIX")
    assert cliff_div["cit_tax"] == "800000.00"
    assert cliff_opt["cit_tax"] != "800000.00"


async def test_month_end_checklist_aggregates_all_five_steps(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    ctx = await _register_and_create_book(client, period="2026-12")
    h = ctx["headers"]
    bid = ctx["book_id"]

    initial = (
        await client.get(f"/api/v1/books/{bid}/periods/2026-12/month-end-checklist", headers=h)
    ).json()["data"]
    assert initial["total_steps"] == 5
    assert len(initial["steps"]) == 5

    # 登记一笔未生凭证且无发票的股东垫付 -> 第 1 步应变为 ACTION_NEEDED
    await client.post(
        f"/api/v1/books/{bid}/owner/transactions",
        headers=h,
        json={
            "tx_type": "ADVANCE_EXPENSE",
            "tx_date": "2026-12-16",
            "amount": "200.00",
            "has_invoice": False,
            "generate_voucher": False,
        },
    )
    after_adv = (
        await client.get(f"/api/v1/books/{bid}/periods/2026-12/month-end-checklist", headers=h)
    ).json()["data"]
    step1 = next(s for s in after_adv["steps"] if s["code"] == "OWNER_LEDGER")
    assert step1["status"] == "ACTION_NEEDED"
    assert "待生凭证 1 笔" in step1["metric_text"]
