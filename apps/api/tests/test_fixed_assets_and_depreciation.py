"""Phase 6 固定资产卡片、折旧方法、尾差抹平、变动重算、处置清理与锁账隔离测试。"""

import uuid
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.scope import bypass_scope
from finbox.models.ledger import Account
from finbox.models.tenant import Tenant
from finbox.modules.asset.depreciation import compute_monthly_depreciation


async def _setup_book(
    client: AsyncClient,
    *,
    standard: str = "SMALL_ENTERPRISE",
    start_period: str = "2026-10",
    credit_code: str = "91310115MA1K99001X",
) -> tuple[dict[str, str], str, str]:
    suffix = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"asset_{suffix}@finbox.cn",
            "password": "Password123!",
            "full_name": "资产测试主管",
            "tenant_name": f"资产测试_{suffix}",
        },
    )
    assert reg.status_code == 201, reg.text
    auth = reg.json()["data"]
    headers = {
        "Authorization": f"Bearer {auth['access_token']}",
        "X-Tenant-ID": auth["active_tenant"]["id"],
    }
    book_res = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": f"固定资产测试公司_{suffix}",
            "credit_code": credit_code,
            "accounting_standard": standard,
            "taxpayer_type": "GENERAL" if standard == "ENTERPRISE" else "SMALL_SCALE",
            "vat_filing_frequency": "MONTHLY" if standard == "ENTERPRISE" else "QUARTERLY",
            "start_period": start_period,
        },
    )
    assert book_res.status_code == 201, book_res.text
    return headers, book_res.json()["data"]["id"], auth["active_tenant"]["id"]


def test_depreciation_methods_unit() -> None:
    # 年限平均法末期自动抹平尾差
    m1 = compute_monthly_depreciation(
        method="STRAIGHT_LINE",
        original_value=Decimal("1000.00"),
        salvage_value=Decimal("50.00"),
        accumulated_depreciation=Decimal("0.00"),
        useful_life_months=3,
        depreciated_months=0,
    )
    m2 = compute_monthly_depreciation(
        method="STRAIGHT_LINE",
        original_value=Decimal("1000.00"),
        salvage_value=Decimal("50.00"),
        accumulated_depreciation=m1,
        useful_life_months=3,
        depreciated_months=1,
    )
    m3 = compute_monthly_depreciation(
        method="STRAIGHT_LINE",
        original_value=Decimal("1000.00"),
        salvage_value=Decimal("50.00"),
        accumulated_depreciation=m1 + m2,
        useful_life_months=3,
        depreciated_months=2,
    )
    assert (m1, m2, m3) == (Decimal("316.67"), Decimal("316.67"), Decimal("316.66"))

    # 双倍余额递减法（5年=60月）：首月 = 12000 * 2 / 5 / 12 = 400.00；最后24月切直线法
    dd1 = compute_monthly_depreciation(
        method="DOUBLE_DECLINING",
        original_value=Decimal("12000.00"),
        salvage_value=Decimal("600.00"),
        accumulated_depreciation=Decimal("0.00"),
        useful_life_months=60,
        depreciated_months=0,
    )
    assert dd1 == Decimal("400.00")
    dd_last24 = compute_monthly_depreciation(
        method="DOUBLE_DECLINING",
        original_value=Decimal("12000.00"),
        salvage_value=Decimal("600.00"),
        accumulated_depreciation=Decimal("9000.00"),
        useful_life_months=60,
        depreciated_months=36,
    )
    assert dd_last24 == Decimal("100.00")

    # 年数总和法（5年，年数和15）：首年每月 = (15500 - 500) * 5 / 15 / 12 = 416.67
    sy1 = compute_monthly_depreciation(
        method="SUM_OF_YEARS",
        original_value=Decimal("15500.00"),
        salvage_value=Decimal("500.00"),
        accumulated_depreciation=Decimal("0.00"),
        useful_life_months=60,
        depreciated_months=0,
    )
    assert sy1 == Decimal("416.67")


async def test_fixed_asset_lifecycle_depreciation_rollback_and_disposal_small(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id = await _setup_book(client, start_period="2026-10")
    other_headers, other_book_id, _ = await _setup_book(
        client, start_period="2026-10", credit_code="91310115MA1K99002X"
    )
    other_dept = (
        await client.post(
            f"/api/v1/books/{other_book_id}/aux-items",
            headers=other_headers,
            json={"aux_type": "DEPARTMENT", "code": "D99", "name": "跨账套部门"},
        )
    ).json()["data"]["id"]

    # JSON float 拒绝
    bad_float = await client.post(
        f"/api/v1/books/{book_id}/assets",
        headers=headers,
        json={
            "name": "浮点测试设备",
            "category": "ELECTRONICS",
            "purchase_date": "2026-10-15",
            "original_value": 1000.5,
        },
    )
    assert bad_float.status_code == 422

    # 跨账套部门辅助拒绝
    bad_aux = await client.post(
        f"/api/v1/books/{book_id}/assets",
        headers=headers,
        json={
            "name": "越权部门设备",
            "category": "ELECTRONICS",
            "purchase_date": "2026-10-15",
            "original_value": "1000.00",
            "department_aux_id": other_dept,
        },
    )
    assert bad_aux.status_code == 422
    assert bad_aux.json()["code"] == "INVALID_AUX_ITEM"

    # 创建资产（10 月购置，默认 11 月起提，3 个月寿命）
    create_res = await client.post(
        f"/api/v1/books/{book_id}/assets",
        headers={**headers, "Idempotency-Key": f"fa-{uuid.uuid4().hex}"},
        json={
            "name": "测试笔记本",
            "category": "ELECTRONICS",
            "purchase_date": "2026-10-15",
            "original_value": "1000.00",
            "salvage_rate": "0.05",
            "useful_life_months": 3,
        },
    )
    assert create_res.status_code == 201, create_res.text
    asset = create_res.json()["data"]
    asset_id = asset["id"]
    assert asset["start_depreciation_period"] == "2026-11"
    assert asset["salvage_value"] == "50.00"

    # 当月增加次月起提：2026-10 预览为 0
    prev_oct = (
        await client.get(
            f"/api/v1/books/{book_id}/assets/depreciation/preview?period=2026-10",
            headers=headers,
        )
    ).json()["data"]
    assert prev_oct["eligible_count"] == 0

    # 结账 2026-10 以启用 2026-11 会计期间
    c_oct = await client.post(
        f"/api/v1/books/{book_id}/periods/2026-10/close", headers=headers, json={}
    )
    assert c_oct.status_code == 200, c_oct.text

    # 执行 2026-11 折旧（草稿凭证）
    run_nov = await client.post(
        f"/api/v1/books/{book_id}/assets/depreciation/run",
        headers=headers,
        json={"period": "2026-11", "generate_voucher": True, "auto_post": False},
    )
    assert run_nov.status_code == 200, run_nov.text
    nov = run_nov.json()["data"]
    assert nov["processed_count"] == 1
    assert nov["total_depreciation"] == "316.67"
    draft_vid = nov["voucher_id"]

    # 重复计提被跳过（防重）
    dup_nov = (
        await client.post(
            f"/api/v1/books/{book_id}/assets/depreciation/run",
            headers=headers,
            json={"period": "2026-11"},
        )
    ).json()["data"]
    assert dup_nov["processed_count"] == 0
    assert dup_nov["skipped_count"] == 1

    # 删除草稿折旧凭证 -> 回滚累计折旧与已提月数
    del_v = await client.delete(f"/api/v1/books/{book_id}/vouchers/{draft_vid}", headers=headers)
    assert del_v.status_code == 200, del_v.text
    rolled = (
        await client.get(f"/api/v1/books/{book_id}/assets/{asset_id}", headers=headers)
    ).json()["data"]
    assert rolled["accumulated_depreciation"] == "0.00"
    assert rolled["depreciated_months"] == 0

    # 连续计提 3 个月并自动过账，末月抹平尾差至 50.00 净残值，状态转 FULLY_DEPRECIATED
    for per, expected in [("2026-11", "316.67"), ("2026-12", "316.67"), ("2027-01", "316.66")]:
        res = await client.post(
            f"/api/v1/books/{book_id}/assets/depreciation/run",
            headers=headers,
            json={"period": per, "generate_voucher": True, "auto_post": True},
        )
        assert res.status_code == 200, res.text
        assert res.json()["data"]["total_depreciation"] == expected
        c_res = await client.post(
            f"/api/v1/books/{book_id}/periods/{per}/close", headers=headers, json={}
        )
        assert c_res.status_code == 200, c_res.text

    full_asset = (
        await client.get(f"/api/v1/books/{book_id}/assets/{asset_id}", headers=headers)
    ).json()["data"]
    assert full_asset["status"] == "FULLY_DEPRECIATED"
    assert full_asset["accumulated_depreciation"] == "950.00"
    assert full_asset["net_value"] == "50.00"

    # 校验 ASSET 来源追溯接口
    first_rec_id = full_asset["depreciation_records"][0]["id"]
    src_sum = (
        await client.get(
            f"/api/v1/books/{book_id}/assets/source-summary/{first_rec_id}", headers=headers
        )
    ).json()["data"]
    assert src_sum["source_kind"] == "DEPRECIATION"

    # 处置转让（净值 50，收入 200，费用 20 => 净收益 130 计入 5301 营业外收入）
    disp = await client.post(
        f"/api/v1/books/{book_id}/assets/{asset_id}/dispose",
        headers=headers,
        json={
            "disposal_type": "DISPOSAL",
            "disposal_date": "2027-02-15",
            "disposal_income": "200.00",
            "disposal_expense": "20.00",
            "generate_voucher": True,
            "auto_post": True,
        },
    )
    assert disp.status_code == 200, disp.text
    disp_data = disp.json()["data"]
    assert disp_data["status"] == "DISPOSED"
    v_disp = (
        await client.get(
            f"/api/v1/books/{book_id}/vouchers/{disp_data['disposal_voucher_id']}",
            headers=headers,
        )
    ).json()["data"]
    assert v_disp["total_debit"] == v_disp["total_credit"]
    assert any(
        ln["account_code"] == "5301" and ln["credit_amount"] == "130.00"
        for ln in v_disp["lines"]
    )

    # ASSET 模块锁账阻断新增卡片
    await client.post(
        f"/api/v1/books/{book_id}/locks",
        headers=headers,
        json={"module": "ASSET", "lock_period": "2027-03", "reason": "资产盘点锁账"},
    )
    blocked_lock = await client.post(
        f"/api/v1/books/{book_id}/assets",
        headers=headers,
        json={
            "name": "锁账期资产",
            "category": "FURNITURE",
            "purchase_date": "2027-03-10",
            "original_value": "500.00",
        },
    )
    assert blocked_lock.status_code == 409
    assert blocked_lock.json()["code"] == "TRANSACTION_LOCKED"

    # 跨租户隔离 404
    cross = await client.get(f"/api/v1/books/{book_id}/assets/{asset_id}", headers=other_headers)
    assert cross.status_code == 404

    # FREE 套餐 FeatureGuard 403
    await db.execute(
        update(Tenant).where(Tenant.id == uuid.UUID(tenant_id)).values(plan="FREE")
    )
    await db.flush()
    blocked_plan = await client.get(f"/api/v1/books/{book_id}/assets", headers=headers)
    assert blocked_plan.status_code == 403
    assert blocked_plan.json()["code"] == "FEATURE_NOT_AVAILABLE"


async def test_enterprise_change_and_disposal_uses_6115(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    headers, book_id, _ = await _setup_book(
        client, standard="ENTERPRISE", start_period="2026-12", credit_code="91310115MA1K99003X"
    )
    asset = (
        await client.post(
            f"/api/v1/books/{book_id}/assets",
            headers=headers,
            json={
                "name": "服务器机柜",
                "category": "MACHINERY",
                "purchase_date": "2026-11-20",
                "start_depreciation_period": "2026-12",
                "original_value": "12000.00",
                "salvage_rate": "0.00",
                "useful_life_months": 12,
            },
        )
    ).json()["data"]
    aid = asset["id"]

    # 调整原值至 15000，年限至 15 个月 => 当月折旧 = 1000.00
    await client.post(
        f"/api/v1/books/{book_id}/assets/{aid}/changes",
        headers=headers,
        json={
            "change_date": "2026-12-05",
            "change_type": "ORIGINAL_VALUE",
            "new_original_value": "15000.00",
            "reason": "增配内存模块",
        },
    )
    await client.post(
        f"/api/v1/books/{book_id}/assets/{aid}/changes",
        headers=headers,
        json={
            "change_date": "2026-12-05",
            "change_type": "USEFUL_LIFE",
            "new_useful_life_months": 15,
            "reason": "延长使用寿命",
        },
    )
    run = await client.post(
        f"/api/v1/books/{book_id}/assets/depreciation/run",
        headers=headers,
        json={"period": "2026-12", "generate_voucher": True, "auto_post": True},
    )
    assert run.status_code == 200
    assert run.json()["data"]["total_depreciation"] == "1000.00"

    # 出售转让：净值 14000，收入 16000 => 利得 2000 计入企业准则 6115 资产处置损益
    disp = await client.post(
        f"/api/v1/books/{book_id}/assets/{aid}/dispose",
        headers=headers,
        json={
            "disposal_type": "DISPOSAL",
            "disposal_date": "2026-12-28",
            "disposal_income": "16000.00",
            "generate_voucher": True,
            "auto_post": True,
        },
    )
    assert disp.status_code == 200, disp.text
    vid = disp.json()["data"]["disposal_voucher_id"]
    v = (await client.get(f"/api/v1/books/{book_id}/vouchers/{vid}", headers=headers)).json()[
        "data"
    ]
    assert v["total_debit"] == v["total_credit"]
    assert any(
        ln["account_code"] == "6115" and ln["credit_amount"] == "2000.00" for ln in v["lines"]
    )


async def test_asset_impairment_disposal_and_salvage_status_sync(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id = await _setup_book(
        client,
        standard="SMALL_ENTERPRISE",
        start_period="2026-12",
        credit_code="91310115MA1K99004X",
    )
    created = await client.post(
        f"/api/v1/books/{book_id}/assets",
        headers=headers,
        json={
            "name": "减值测试设备",
            "category": "MACHINERY",
            "purchase_date": "2025-01-10",
            "start_depreciation_period": "2025-02",
            "original_value": "10000.00",
            "salvage_rate": "0.05",
            "useful_life_months": 12,
            "initial_accumulated_depreciation": "8000.00",
            "impairment_reserve": "1000.00",
            "depreciated_months": 10,
        },
    )
    assert created.status_code == 201, created.text
    asset = created.json()["data"]
    aid = asset["id"]
    assert asset["status"] == "ACTIVE"

    # 提高残值率至 0.10：8000 + 1000 + 1000 == 10000 => 同步为 FULLY_DEPRECIATED
    to_full = await client.post(
        f"/api/v1/books/{book_id}/assets/{aid}/changes",
        headers=headers,
        json={
            "change_date": "2026-12-10",
            "change_type": "SALVAGE_RATE",
            "new_salvage_rate": "0.10",
            "reason": "重估净残值率",
        },
    )
    assert to_full.status_code == 200, to_full.text
    assert to_full.json()["data"]["status"] == "FULLY_DEPRECIATED"

    # 降回残值率至 0.05：8000 + 1000 + 500 < 10000 => 同步回 ACTIVE
    to_active = await client.post(
        f"/api/v1/books/{book_id}/assets/{aid}/changes",
        headers=headers,
        json={
            "change_date": "2026-12-11",
            "change_type": "SALVAGE_RATE",
            "new_salvage_rate": "0.05",
            "reason": "回调净残值率",
        },
    )
    assert to_active.status_code == 200, to_active.text
    assert to_active.json()["data"]["status"] == "ACTIVE"

    # 缺少 1603 科目时拒绝生成含减值准备的处置凭证
    missing_acct = await client.post(
        f"/api/v1/books/{book_id}/assets/{aid}/dispose",
        headers=headers,
        json={
            "disposal_type": "DISPOSAL",
            "disposal_date": "2026-12-20",
            "disposal_income": "1500.00",
            "generate_voucher": True,
            "auto_post": True,
        },
    )
    assert missing_acct.status_code == 422, missing_acct.text
    assert missing_acct.json()["code"] == "MISSING_IMPAIRMENT_ACCOUNT"

    # 补齐 1603 固定资产减值准备末级科目后，处置凭证应借记 1603=1000.00 且借贷平衡
    with bypass_scope():
        db.add(
            Account(
                tenant_id=uuid.UUID(tenant_id),
                book_id=uuid.UUID(book_id),
                code="1603",
                name="固定资产减值准备",
                level=1,
                category="ASSET",
                normal_balance="CREDIT",
                is_leaf=True,
                aux_types=[],
                cash_flow_flag="NON_CASH",
                is_active=True,
                is_system=False,
            )
        )
    await db.flush()

    disp = await client.post(
        f"/api/v1/books/{book_id}/assets/{aid}/dispose",
        headers=headers,
        json={
            "disposal_type": "DISPOSAL",
            "disposal_date": "2026-12-20",
            "disposal_income": "1500.00",
            "generate_voucher": True,
            "auto_post": True,
        },
    )
    assert disp.status_code == 200, disp.text
    vid = disp.json()["data"]["disposal_voucher_id"]
    voucher = (
        await client.get(f"/api/v1/books/{book_id}/vouchers/{vid}", headers=headers)
    ).json()["data"]
    assert voucher["total_debit"] == voucher["total_credit"] == "12000.00"
    assert any(
        ln["account_code"] == "1603" and ln["debit_amount"] == "1000.00"
        for ln in voucher["lines"]
    )
    assert any(
        ln["account_code"] == "1606" and ln["debit_amount"] == "1000.00"
        for ln in voucher["lines"]
    )
