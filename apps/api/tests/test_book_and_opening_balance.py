"""一键建账、双准则科目初始化、自定义子科目、辅助核算、期初余额与试算平衡测试。"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


async def test_dual_standard_init_subaccount_and_opening_balance_equation(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "cfo@finbox-test.cn",
                "password": "Password123!",
                "full_name": "财务总监",
                "tenant_name": "双准则期初测试集团",
            },
        )
    ).json()["data"]
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    # 1. 创建《小企业会计准则》账套（115 科目）
    b_small = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": "小企业测试主体",
            "credit_code": "91310000MA1OPEN01X",
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "start_period": "2026-01",
        },
    )
    assert b_small.status_code == 201
    small_data = b_small.json()["data"]
    assert small_data["seeded_accounts_count"] == 115
    assert small_data["seeded_leaf_accounts_count"] == 106
    assert small_data["seeded_tax_policies_count"] == 6
    small_id = small_data["id"]

    # 2. 创建《企业会计准则》账套（131 科目）
    b_ent = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": "一般纳税人企业主体",
            "credit_code": "91310000MA1OPEN02X",
            "accounting_standard": "ENTERPRISE",
            "taxpayer_type": "GENERAL",
            "start_period": "2026-01",
        },
    )
    assert b_ent.status_code == 201
    assert b_ent.json()["data"]["seeded_accounts_count"] == 131
    assert b_ent.json()["data"]["seeded_leaf_accounts_count"] == 122

    # 3. 为 1002 银行存款新增自定义子科目 100201 招商银行基本户
    accts_before = (
        await client.get(f"/api/v1/books/{small_id}/accounts", headers=headers)
    ).json()["data"]
    by_code = {a["code"]: a for a in accts_before}
    assert by_code["1002"]["is_leaf"] is True
    assert by_code["22210101"]["parent_id"] == by_code["222101"]["id"]

    sub_resp = await client.post(
        f"/api/v1/books/{small_id}/accounts",
        headers=headers,
        json={
            "code": "100201",
            "name": "招商银行基本户",
            "parent_id": by_code["1002"]["id"],
        },
    )
    assert sub_resp.status_code == 201
    sub_acct = sub_resp.json()["data"]
    assert sub_acct["level"] == 2
    assert sub_acct["is_leaf"] is True
    assert sub_acct["is_system"] is False

    accts_after = (
        await client.get(f"/api/v1/books/{small_id}/accounts", headers=headers)
    ).json()["data"]
    by_code_after = {a["code"]: a for a in accts_after}
    assert by_code_after["1002"]["is_leaf"] is False

    # 4. 非末级科目 1002 录入期初余额必须返回 422
    non_leaf_err = await client.put(
        f"/api/v1/books/{small_id}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": by_code_after["1002"]["id"],
                    "opening_debit": "100.00",
                    "opening_credit": "0.00",
                }
            ]
        },
    )
    assert non_leaf_err.status_code == 422

    # 5. 负数金额与 float 必须被拒绝 (422)
    neg_err = await client.put(
        f"/api/v1/books/{small_id}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": sub_acct["id"],
                    "opening_debit": "-10.00",
                    "opening_credit": "0.00",
                }
            ]
        },
    )
    assert neg_err.status_code == 422

    float_err = await client.put(
        f"/api/v1/books/{small_id}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": sub_acct["id"],
                    "opening_debit": 100.5,
                    "opening_credit": "0.00",
                }
            ]
        },
    )
    assert float_err.status_code == 422

    # 6. 不平衡期初余额应返回精确到分的差额
    unbal_resp = await client.put(
        f"/api/v1/books/{small_id}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": sub_acct["id"],
                    "opening_debit": "500000.00",
                    "opening_credit": "0.00",
                },
                {
                    "account_id": by_code_after["3001"]["id"],
                    "opening_debit": "0.00",
                    "opening_credit": "499999.85",
                },
            ]
        },
    )
    assert unbal_resp.status_code == 200
    unbal_tb = unbal_resp.json()["data"]["trial_balance"]
    assert unbal_tb["status"] == "UNBALANCED"
    assert unbal_tb["opening_diff"] == "0.15"

    # 7. 完整含备抵科目(1602 累计折旧)的平衡期初：
    #    借方：100201 银行存款 500,000.00 + 1601 固定资产 120,000.00 = 620,000.00
    #    贷方：1602 累计折旧 20,000.00 + 2202 应付账款 100,000.00 + 3001 实收资本 500,000.00
    #          = 620,000.00
    #    资产净额 = 500,000 + 120,000 - 20,000 = 600,000 = 负债 100,000 + 权益 500,000
    bal_resp = await client.put(
        f"/api/v1/books/{small_id}/opening-balances",
        headers={**headers, "Idempotency-Key": "opening-bal-001"},
        json={
            "items": [
                {
                    "account_id": sub_acct["id"],
                    "opening_debit": "500000.00",
                    "opening_credit": "0.00",
                },
                {
                    "account_id": by_code_after["1601"]["id"],
                    "opening_debit": "120000.00",
                    "opening_credit": "0.00",
                },
                {
                    "account_id": by_code_after["1602"]["id"],
                    "opening_debit": "0.00",
                    "opening_credit": "20000.00",
                },
                {
                    "account_id": by_code_after["2202"]["id"],
                    "opening_debit": "0.00",
                    "opening_credit": "100000.00",
                },
                {
                    "account_id": by_code_after["3001"]["id"],
                    "opening_debit": "0.00",
                    "opening_credit": "500000.00",
                },
            ]
        },
    )
    assert bal_resp.status_code == 200
    tb = bal_resp.json()["data"]["trial_balance"]
    assert tb["status"] == "BALANCED"
    assert tb["total_opening_debit"] == "620000.00"
    assert tb["total_opening_credit"] == "620000.00"
    assert tb["assets_net"] == "600000.00"
    assert tb["liabilities_net"] == "100000.00"
    assert tb["equity_net"] == "500000.00"
    assert tb["equation_diff"] == "0.00"

    # 显式试算平衡接口
    check = await client.post(
        f"/api/v1/books/{small_id}/opening-balances/trial-balance",
        headers=headers,
    )
    assert check.status_code == 200
    assert check.json()["data"]["status"] == "BALANCED"

    # 8. 审计日志验证
    logs = (await client.get("/api/v1/audit-logs", headers=headers)).json()["data"]
    actions = {item["action"] for item in logs["items"]}
    assert {"TENANT_REGISTERED", "BOOK_CREATED", "ACCOUNT_CREATED", "OPENING_BALANCE_UPDATED"} <= (
        actions
    )
