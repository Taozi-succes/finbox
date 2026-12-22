"""Phase 7 增值税/附加税/六税两费、企业所得税小微优惠与调账、印花税及锁账隔离测试。"""

import io
import uuid
from decimal import Decimal

from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.scope import bypass_scope
from finbox.models.tenant import Tenant, TenantMember
from finbox.modules.tax.engines import (
    calculate_cit_prepayment,
    calculate_stamp_duty_item,
    calculate_vat_and_surtax,
)
from finbox.seeds.loader import load_tax_policies


def _policy_rules(code: str) -> dict:
    for p in load_tax_policies().policies:
        if p.policy_code == code:
            return dict(p.rules)
    raise AssertionError(f"missing policy {code}")


async def _setup_book(
    client: AsyncClient,
    *,
    standard: str = "SMALL_ENTERPRISE",
    taxpayer_type: str = "SMALL_SCALE",
    vat_freq: str = "QUARTERLY",
    start_period: str = "2026-10",
    credit_code: str = "91310115MA1K88001X",
) -> tuple[dict[str, str], str, str]:
    suffix = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"tax_{suffix}@finbox.cn",
            "password": "Password123!",
            "full_name": "税务测试主管",
            "tenant_name": f"税务测试_{suffix}",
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
            "name": f"税务测试公司_{suffix}",
            "credit_code": credit_code,
            "accounting_standard": standard,
            "taxpayer_type": taxpayer_type,
            "vat_filing_frequency": vat_freq,
            "start_period": start_period,
        },
    )
    assert book_res.status_code == 201, book_res.text
    return headers, book_res.json()["data"]["id"], auth["active_tenant"]["id"]


def test_tax_engines_exact_cents_scenarios() -> None:
    vat_small = _policy_rules("VAT_SMALL_SCALE")
    surtax = _policy_rules("SURTAXES")
    cit_rules = _policy_rules("CIT_CORPORATE")
    stamp_rules = _policy_rules("STAMP_DUTY")

    # 1. 小规模季报免征（25万普票）-> 增值税 0，免征省税 2500，附加 0
    r_exempt = calculate_vat_and_surtax(
        taxpayer_type="SMALL_SCALE",
        filing_frequency="QUARTERLY",
        city_tier="URBAN",
        use_preferential_vat_rate=True,
        surtax_reduction_eligible=True,
        special_invoice_sales=Decimal("0"),
        normal_invoice_sales=Decimal("250000.00"),
        uninvoiced_sales=Decimal("0"),
        output_vat=Decimal("0"),
        input_vat=Decimal("0"),
        input_tax_transfer_out=Decimal("0"),
        simplified_vat=Decimal("0"),
        prior_credit_carryforward=Decimal("0"),
        vat_tax_reduction=Decimal("0"),
        vat_prepaid=Decimal("0"),
        vat_small_rules=vat_small,
        surtax_rules=surtax,
    )
    assert r_exempt.tax_payable == Decimal("0.00")
    assert r_exempt.surtax_payable == Decimal("0.00")
    assert r_exempt.breakdown["vat_exempt_saved"] == "2500.00"
    assert r_exempt.total_tax_due == Decimal("0.00")

    # 2. 小规模免征额内含专票（20万普票 + 5万专票）-> 专票交 500，城建减半 17.50，教附/地附免征 0
    r_spec = calculate_vat_and_surtax(
        taxpayer_type="SMALL_SCALE",
        filing_frequency="QUARTERLY",
        city_tier="URBAN",
        use_preferential_vat_rate=True,
        surtax_reduction_eligible=True,
        special_invoice_sales=Decimal("50000.00"),
        normal_invoice_sales=Decimal("200000.00"),
        uninvoiced_sales=Decimal("0"),
        output_vat=Decimal("0"),
        input_vat=Decimal("0"),
        input_tax_transfer_out=Decimal("0"),
        simplified_vat=Decimal("0"),
        prior_credit_carryforward=Decimal("0"),
        vat_tax_reduction=Decimal("0"),
        vat_prepaid=Decimal("0"),
        vat_small_rules=vat_small,
        surtax_rules=surtax,
    )
    assert r_spec.tax_payable == Decimal("500.00")
    assert r_spec.surtax_payable == Decimal("17.50")
    assert r_spec.total_tax_due == Decimal("517.50")
    assert r_spec.breakdown["surtaxes"]["education_surcharge"]["gross"] == "15.00"
    assert r_spec.breakdown["surtaxes"]["education_surcharge"]["reduction"] == "15.00"
    assert r_spec.breakdown["surtaxes"]["education_surcharge"]["payable"] == "0.00"
    assert r_spec.breakdown["surtaxes"]["local_education_surcharge"]["reduction"] == "10.00"

    # 3. 小规模超起征点（35万普票）-> 全额 3500，附加六税两费减半 210，合计 3710
    r_over = calculate_vat_and_surtax(
        taxpayer_type="SMALL_SCALE",
        filing_frequency="QUARTERLY",
        city_tier="URBAN",
        use_preferential_vat_rate=True,
        surtax_reduction_eligible=True,
        special_invoice_sales=Decimal("0"),
        normal_invoice_sales=Decimal("350000.00"),
        uninvoiced_sales=Decimal("0"),
        output_vat=Decimal("0"),
        input_vat=Decimal("0"),
        input_tax_transfer_out=Decimal("0"),
        simplified_vat=Decimal("0"),
        prior_credit_carryforward=Decimal("0"),
        vat_tax_reduction=Decimal("0"),
        vat_prepaid=Decimal("0"),
        vat_small_rules=vat_small,
        surtax_rules=surtax,
    )
    assert r_over.tax_payable == Decimal("3500.00")
    assert r_over.surtax_payable == Decimal("210.00")
    assert r_over.total_tax_due == Decimal("3710.00")

    # 4. 一般纳税人留抵结转（M1 留抵 7000 -> M2 销项26000+转出1000-进项10000-期初7000=10000）
    g1 = calculate_vat_and_surtax(
        taxpayer_type="GENERAL",
        filing_frequency="MONTHLY",
        city_tier="URBAN",
        use_preferential_vat_rate=False,
        surtax_reduction_eligible=False,
        special_invoice_sales=Decimal("0"),
        normal_invoice_sales=Decimal("100000.00"),
        uninvoiced_sales=Decimal("0"),
        output_vat=Decimal("13000.00"),
        input_vat=Decimal("20000.00"),
        input_tax_transfer_out=Decimal("0"),
        simplified_vat=Decimal("0"),
        prior_credit_carryforward=Decimal("0"),
        vat_tax_reduction=Decimal("0"),
        vat_prepaid=Decimal("0"),
        vat_small_rules=vat_small,
        surtax_rules=surtax,
    )
    assert g1.tax_payable == Decimal("0.00")
    assert g1.credit_carryforward == Decimal("7000.00")

    g2 = calculate_vat_and_surtax(
        taxpayer_type="GENERAL",
        filing_frequency="MONTHLY",
        city_tier="URBAN",
        use_preferential_vat_rate=False,
        surtax_reduction_eligible=False,
        special_invoice_sales=Decimal("200000.00"),
        normal_invoice_sales=Decimal("0"),
        uninvoiced_sales=Decimal("0"),
        output_vat=Decimal("26000.00"),
        input_vat=Decimal("10000.00"),
        input_tax_transfer_out=Decimal("1000.00"),
        simplified_vat=Decimal("0"),
        prior_credit_carryforward=g1.credit_carryforward,
        vat_tax_reduction=Decimal("0"),
        vat_prepaid=Decimal("0"),
        vat_small_rules=vat_small,
        surtax_rules=surtax,
    )
    assert g2.tax_payable == Decimal("10000.00")
    assert g2.credit_carryforward == Decimal("0.00")
    assert g2.surtax_payable == Decimal("1200.00")
    assert g2.total_tax_due == Decimal("11200.00")

    # 5. 企业所得税小微优惠与 300 万临界跳档
    c_slp = calculate_cit_prepayment(
        cit_rate_mode="SMALL_LOW_PROFIT",
        ytd_revenue=Decimal("5000000.00"),
        ytd_cost=Decimal("4000000.00"),
        ytd_book_profit=Decimal("1000000.00"),
        total_add_back=Decimal("100000.00"),
        total_deduction=Decimal("50000.00"),
        total_loss_carryforward=Decimal("50000.00"),
        ytd_prior_prepaid=Decimal("0"),
        employee_count=20,
        total_assets=Decimal("5000000.00"),
        cit_rules=cit_rules,
    )
    assert c_slp.taxable_base == Decimal("1000000.00")
    assert c_slp.tax_payable == Decimal("50000.00")
    assert c_slp.tax_reduction == Decimal("200000.00")
    assert c_slp.breakdown["small_low_profit_eligible"] is True

    c_jump = calculate_cit_prepayment(
        cit_rate_mode="SMALL_LOW_PROFIT",
        ytd_revenue=Decimal("10000000.00"),
        ytd_cost=Decimal("6999999.99"),
        ytd_book_profit=Decimal("3000000.01"),
        total_add_back=Decimal("0"),
        total_deduction=Decimal("0"),
        total_loss_carryforward=Decimal("0"),
        ytd_prior_prepaid=Decimal("0"),
        employee_count=50,
        total_assets=Decimal("10000000.00"),
        cit_rules=cit_rules,
    )
    assert c_jump.breakdown["small_low_profit_eligible"] is False
    assert c_jump.breakdown["applied_mode"] == "STANDARD"
    assert c_jump.tax_payable == Decimal("750000.00")

    # 6. 印花税买卖合同 0.03% + 六税两费减半
    name, rate, gross, red_rate, red_amt, net = calculate_stamp_duty_item(
        tax_kind="STAMP_DUTY",
        tax_item_code="SALES_PURCHASE",
        tax_item_name=None,
        taxable_amount=Decimal("1000000.00"),
        tax_rate_override=None,
        apply_six_taxes_reduction=True,
        stamp_rules=stamp_rules,
    )
    assert name == "买卖合同"
    assert rate == Decimal("0.000300")
    assert gross == Decimal("300.00")
    assert red_rate == Decimal("0.500000")
    assert red_amt == Decimal("150.00")
    assert net == Decimal("150.00")


async def test_tax_small_scale_full_cycle_lock_rollback_and_guards(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id = await _setup_book(
        client,
        standard="SMALL_ENTERPRISE",
        taxpayer_type="SMALL_SCALE",
        vat_freq="QUARTERLY",
        start_period="2026-12",
        credit_code="91310115MA1K88002X",
    )
    other_headers, _, _ = await _setup_book(
        client, start_period="2026-12", credit_code="91310115MA1K88003X"
    )

    # JSON float 拒绝
    bad_float = await client.post(
        f"/api/v1/books/{book_id}/tax/vat/calculate",
        headers=headers,
        json={"period_key": "2026-Q4", "normal_invoice_sales": 350000.5},
    )
    assert bad_float.status_code == 422

    # 录入 2026-Q4 增值税及附加（超起征点 35万，产生应纳 3500 + 附加 210 = 3710）
    vat_res = await client.post(
        f"/api/v1/books/{book_id}/tax/vat/calculate",
        headers={**headers, "Idempotency-Key": f"vat-{uuid.uuid4().hex}"},
        json={"period_key": "2026-Q4", "normal_invoice_sales": "350000.00"},
    )
    assert vat_res.status_code == 200, vat_res.text
    vat_filing = vat_res.json()["data"]
    assert vat_filing["tax_payable"] == "3500.00"
    assert vat_filing["surtax_payable"] == "210.00"
    assert vat_filing["total_tax_due"] == "3710.00"

    fid = vat_filing["id"]
    c_res = await client.post(f"/api/v1/books/{book_id}/tax/filings/{fid}/confirm", headers=headers)
    assert c_res.status_code == 200, c_res.text

    # 生成计提与缴税双凭证（草稿）并校验平衡
    v_res = await client.post(
        f"/api/v1/books/{book_id}/tax/filings/{fid}/generate-vouchers",
        headers=headers,
        json={"mode": "BOTH", "bank_account_code": "1002", "auto_post": False},
    )
    assert v_res.status_code == 200, v_res.text
    vf = v_res.json()["data"]
    assert vf["accrual_voucher_id"] is not None
    assert vf["payment_voucher_id"] is not None
    v_pay = (
        await client.get(
            f"/api/v1/books/{book_id}/vouchers/{vf['payment_voucher_id']}", headers=headers
        )
    ).json()["data"]
    assert v_pay["total_debit"] == v_pay["total_credit"] == "3710.00"

    # 删除草稿凭证回滚外键
    del_v = await client.delete(
        f"/api/v1/books/{book_id}/vouchers/{vf['payment_voucher_id']}", headers=headers
    )
    assert del_v.status_code == 200, del_v.text
    vf_after = (
        await client.get(f"/api/v1/books/{book_id}/tax/filings/{fid}", headers=headers)
    ).json()["data"]
    assert vf_after["payment_voucher_id"] is None

    # 企税调账年份与期间一致性校验 + 跨月/季精确比较
    bad_year_adj = await client.post(
        f"/api/v1/books/{book_id}/tax/cit/adjustments",
        headers=headers,
        json={
            "tax_year": 2025,
            "period_key": "2026-Q4",
            "category": "ADD_BACK",
            "item_code": "MISMATCH",
            "item_name": "年份不一致测试",
            "book_amount": "1000.00",
        },
    )
    assert bad_year_adj.status_code == 422
    assert bad_year_adj.json()["code"] == "TAX_YEAR_PERIOD_MISMATCH"

    # 企税调账台账 + 预缴测算 + 生凭证
    adj = await client.post(
        f"/api/v1/books/{book_id}/tax/cit/adjustments",
        headers=headers,
        json={
            "tax_year": 2026,
            "period_key": "2026-Q4",
            "category": "ADD_BACK",
            "item_code": "ENTERTAIN",
            "item_name": "业务招待费超标",
            "book_amount": "50000.00",
            "tax_allowed_amount": "30000.00",
            "legal_basis": "企业所得税法实施条例第43条",
        },
    )
    assert adj.status_code == 201, adj.text
    adj_m10 = await client.post(
        f"/api/v1/books/{book_id}/tax/cit/adjustments",
        headers=headers,
        json={
            "tax_year": 2026,
            "period_key": "2026-10",
            "category": "ADD_BACK",
            "item_code": "FINE",
            "item_name": "行政罚款",
            "book_amount": "30000.00",
        },
    )
    assert adj_m10.status_code == 201, adj_m10.text
    cit_q1 = (
        await client.post(
            f"/api/v1/books/{book_id}/tax/cit/calculate",
            headers=headers,
            json={
                "period_key": "2026-Q1",
                "ytd_revenue": "200000.00",
                "ytd_cost": "100000.00",
                "ytd_book_profit": "100000.00",
                "employee_count": 5,
                "total_assets": "500000.00",
            },
        )
    ).json()["data"]
    assert cit_q1["taxable_base"] == "100000.00"
    cit_q4_with_m10 = (
        await client.post(
            f"/api/v1/books/{book_id}/tax/cit/calculate",
            headers=headers,
            json={
                "period_key": "2026-Q4",
                "ytd_revenue": "350000.00",
                "ytd_cost": "150000.00",
                "ytd_book_profit": "180000.00",
                "employee_count": 5,
                "total_assets": "500000.00",
            },
        )
    ).json()["data"]
    assert cit_q4_with_m10["taxable_base"] == "230000.00"
    await client.delete(
        f"/api/v1/books/{book_id}/tax/cit/adjustments/{adj_m10.json()['data']['id']}",
        headers=headers,
    )
    cit_res = await client.post(
        f"/api/v1/books/{book_id}/tax/cit/calculate",
        headers=headers,
        json={
            "period_key": "2026-Q4",
            "ytd_revenue": "350000.00",
            "ytd_cost": "150000.00",
            "ytd_book_profit": "180000.00",
            "employee_count": 5,
            "total_assets": "500000.00",
        },
    )
    assert cit_res.status_code == 200, cit_res.text
    cit = cit_res.json()["data"]
    assert cit["taxable_base"] == "200000.00"
    assert cit["tax_payable"] == "10000.00"
    assert cit["tax_reduction"] == "40000.00"

    await client.post(f"/api/v1/books/{book_id}/tax/filings/{cit['id']}/confirm", headers=headers)
    cit_v = await client.post(
        f"/api/v1/books/{book_id}/tax/filings/{cit['id']}/generate-vouchers",
        headers=headers,
        json={"mode": "ACCRUAL", "auto_post": True},
    )
    assert cit_v.status_code == 200, cit_v.text
    assert cit_v.json()["data"]["accrual_voucher_id"] is not None

    # 印花税登记 + 汇总生凭证 + 删除回滚
    sd1 = await client.post(
        f"/api/v1/books/{book_id}/tax/stamp-duty",
        headers=headers,
        json={
            "tax_kind": "STAMP_DUTY",
            "tax_item_code": "SALES_PURCHASE",
            "contract_no": "HT-2026-001",
            "counterparty_name": "星辰客户有限公司",
            "sign_date": "2026-12-10",
            "taxable_amount": "500000.00",
        },
    )
    assert sd1.status_code == 201, sd1.text
    assert sd1.json()["data"]["net_tax"] == "75.00"
    sd_v = await client.post(
        f"/api/v1/books/{book_id}/tax/stamp-duty/generate-voucher",
        headers=headers,
        json={"entry_ids": [sd1.json()["data"]["id"]], "auto_post": False},
    )
    assert sd_v.status_code == 200, sd_v.text
    sd_vid = sd_v.json()["data"]["items"][0]["voucher_id"]
    assert sd_vid is not None
    del_sd_v = await client.delete(f"/api/v1/books/{book_id}/vouchers/{sd_vid}", headers=headers)
    assert del_sd_v.status_code == 200, del_sd_v.text
    sd_list = (await client.get(f"/api/v1/books/{book_id}/tax/stamp-duty", headers=headers)).json()[
        "data"
    ]
    assert sd_list["items"][0]["voucher_id"] is None

    # 房产税计提借方科目应入 540305（其他税费）且批量生单校验无效 ID 返回 404
    pt_res = await client.post(
        f"/api/v1/books/{book_id}/tax/stamp-duty",
        headers=headers,
        json={
            "tax_kind": "PROPERTY_TAX",
            "tax_item_code": "PROPERTY_VALUE",
            "tax_item_name": "房产税从价计征",
            "sign_date": "2026-12-12",
            "taxable_amount": "100000.00",
            "tax_rate": "0.012",
        },
    )
    assert pt_res.status_code == 201, pt_res.text
    pt_id = pt_res.json()["data"]["id"]
    bad_sd_v = await client.post(
        f"/api/v1/books/{book_id}/tax/stamp-duty/generate-voucher",
        headers=headers,
        json={"entry_ids": [pt_id, str(uuid.uuid4())], "auto_post": False},
    )
    assert bad_sd_v.status_code == 404
    assert bad_sd_v.json()["code"] == "STAMP_DUTY_NOT_FOUND"

    pt_v_res = await client.post(
        f"/api/v1/books/{book_id}/tax/stamp-duty/generate-voucher",
        headers=headers,
        json={"entry_ids": [pt_id], "auto_post": False},
    )
    assert pt_v_res.status_code == 200, pt_v_res.text
    pt_item = next(i for i in pt_v_res.json()["data"]["items"] if i["id"] == pt_id)
    pt_voucher = (
        await client.get(
            f"/api/v1/books/{book_id}/vouchers/{pt_item['voucher_id']}", headers=headers
        )
    ).json()["data"]
    assert any(
        ln["account_code"] == "540305" and ln["debit_amount"] == "600.00"
        for ln in pt_voucher["lines"]
    )
    assert any(
        ln["account_code"] == "222110" and ln["credit_amount"] == "600.00"
        for ln in pt_voucher["lines"]
    )
    assert not any(ln["account_code"] == "540304" for ln in pt_voucher["lines"])

    # ACCOUNTANT 启用 auto_post=True 必须 403
    with bypass_scope():
        await db.execute(
            update(TenantMember)
            .where(TenantMember.tenant_id == uuid.UUID(tenant_id))
            .values(role="ACCOUNTANT")
        )
    await db.flush()
    rbac_deny = await client.post(
        f"/api/v1/books/{book_id}/tax/filings/{fid}/generate-vouchers",
        headers=headers,
        json={"mode": "PAYMENT", "auto_post": True},
    )
    assert rbac_deny.status_code == 403
    assert rbac_deny.json()["code"] == "ROLE_FORBIDDEN"

    # 恢复 OWNER 后标记已申报并自动启用 TAX 锁账，校验重算税与新录凭证被 409 拦截
    with bypass_scope():
        await db.execute(
            update(TenantMember)
            .where(TenantMember.tenant_id == uuid.UUID(tenant_id))
            .values(role="OWNER")
        )
    await db.flush()
    filed_res = await client.post(
        f"/api/v1/books/{book_id}/tax/filings/{fid}/mark-filed",
        headers=headers,
        json={"receipt_no": "ETAX-2026Q4-0001", "lock_tax_period": True},
    )
    assert filed_res.status_code == 200, filed_res.text
    assert filed_res.json()["data"]["status"] == "FILED"

    blocked_recalc = await client.post(
        f"/api/v1/books/{book_id}/tax/vat/calculate",
        headers=headers,
        json={"period_key": "2026-Q4", "normal_invoice_sales": "360000.00"},
    )
    assert blocked_recalc.status_code == 409
    assert blocked_recalc.json()["code"] == "TRANSACTION_LOCKED"

    blocked_cit = await client.post(
        f"/api/v1/books/{book_id}/tax/cit/adjustments",
        headers=headers,
        json={
            "tax_year": 2026,
            "period_key": "2026-Q4",
            "category": "DEDUCTION",
            "item_code": "RD",
            "item_name": "加计扣除",
            "tax_allowed_amount": "10000.00",
        },
    )
    assert blocked_cit.status_code == 409
    assert blocked_cit.json()["code"] == "TRANSACTION_LOCKED"

    # 跨租户隔离 404
    cross = await client.get(f"/api/v1/books/{book_id}/tax/filings/{fid}", headers=other_headers)
    assert cross.status_code == 404

    # FREE 套餐 FeatureGuard 403
    await db.execute(
        update(Tenant).where(Tenant.id == uuid.UUID(tenant_id)).values(plan="FREE")
    )
    await db.flush()
    free_deny = await client.get(f"/api/v1/books/{book_id}/tax/filings", headers=headers)
    assert free_deny.status_code == 403
    assert free_deny.json()["code"] == "FEATURE_NOT_AVAILABLE"


async def test_tax_general_enterprise_credit_carryforward_voucher(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    headers, book_id, _ = await _setup_book(
        client,
        standard="ENTERPRISE",
        taxpayer_type="GENERAL",
        vat_freq="MONTHLY",
        start_period="2026-10",
        credit_code="91310115MA1K88004X",
    )
    # 取消六税两费减免以校验标准附加税
    await client.put(
        f"/api/v1/books/{book_id}/tax/profile",
        headers=headers,
        json={"surtax_reduction_eligible": False},
    )
    m1 = await client.post(
        f"/api/v1/books/{book_id}/tax/vat/calculate",
        headers=headers,
        json={
            "period_key": "2026-10",
            "normal_invoice_sales": "100000.00",
            "output_vat": "13000.00",
            "input_vat": "20000.00",
        },
    )
    assert m1.status_code == 200, m1.text
    assert m1.json()["data"]["credit_carryforward"] == "7000.00"
    assert m1.json()["data"]["tax_payable"] == "0.00"

    m2 = await client.post(
        f"/api/v1/books/{book_id}/tax/vat/calculate",
        headers=headers,
        json={
            "period_key": "2026-11",
            "special_invoice_sales": "200000.00",
            "output_vat": "26000.00",
            "input_vat": "10000.00",
            "input_tax_transfer_out": "1000.00",
        },
    )
    assert m2.status_code == 200, m2.text
    m2_data = m2.json()["data"]
    assert m2_data["tax_payable"] == "10000.00"
    assert m2_data["surtax_payable"] == "1200.00"
    assert m2_data["credit_carryforward"] == "0.00"
    assert m2_data["calc_breakdown"]["prior_credit_carryforward"] == "7000.00"

    await client.post(
        f"/api/v1/books/{book_id}/periods/2026-10/close", headers=headers, json={}
    )
    await client.post(
        f"/api/v1/books/{book_id}/tax/filings/{m2_data['id']}/confirm", headers=headers
    )
    gv = await client.post(
        f"/api/v1/books/{book_id}/tax/filings/{m2_data['id']}/generate-vouchers",
        headers=headers,
        json={"mode": "ACCRUAL", "auto_post": True},
    )
    assert gv.status_code == 200, gv.text
    vid = gv.json()["data"]["accrual_voucher_id"]
    v = (await client.get(f"/api/v1/books/{book_id}/vouchers/{vid}", headers=headers)).json()[
        "data"
    ]
    assert v["total_debit"] == v["total_credit"] == "11200.00"
    assert any(
        ln["account_code"] == "222102" and ln["credit_amount"] == "10000.00" for ln in v["lines"]
    )
    assert any(
        ln["account_code"] == "640301" and ln["debit_amount"] == "700.00" for ln in v["lines"]
    )

    # 校验无六税两费减免时 Excel Sheet 2 备注准确性
    xls_res = await client.get(
        f"/api/v1/books/{book_id}/tax/filings/{m2_data['id']}/export/excel", headers=headers
    )
    assert xls_res.status_code == 200, xls_res.text
    wb = load_workbook(io.BytesIO(xls_res.content))
    ws2 = wb["附加税费与六税两费减免表"]
    remarks = [str(ws2.cell(row=r, column=7).value) for r in (2, 3, 4)]
    assert all("超免征额减半" not in r for r in remarks)
    assert remarks[0] == "按地区档次法定税率征收"
    assert remarks[1] == "按法定税率全额征收"
    assert remarks[2] == "按法定税率全额征收"
