"""Phase 6 薪酬社保拆算、累计预扣七级跳档、入离职边界与自然人扣缴端导出测试。"""

import io
import uuid
from datetime import date
from decimal import Decimal

from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.scope import bypass_scope
from finbox.models.tenant import Tenant, TenantMember
from finbox.modules.payroll.exporter import BUREAU_HEADERS
from finbox.modules.payroll.iit_engine import (
    calculate_cumulative_iit,
    compute_social_security_and_hf,
    compute_ytd_months,
)


async def _setup_book(
    client: AsyncClient, *, credit_code: str = "91310115MA1K77001X"
) -> tuple[dict[str, str], str, str]:
    suffix = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"pay_{suffix}@finbox.cn",
            "password": "Password123!",
            "full_name": "薪酬测试主管",
            "tenant_name": f"薪酬测试_{suffix}",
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
            "name": f"薪酬个税测试公司_{suffix}",
            "credit_code": credit_code,
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "vat_filing_frequency": "QUARTERLY",
            "start_period": "2026-01",
        },
    )
    assert book_res.status_code == 201, book_res.text
    return headers, book_res.json()["data"]["id"], auth["active_tenant"]["id"]


def test_iit_cumulative_brackets_and_mid_year_boundaries() -> None:
    ss = compute_social_security_and_hf(
        social_security_base=Decimal("10000.00"),
        housing_fund_base=Decimal("10000.00"),
        pension_emp_rate=Decimal("0.08"),
        medical_emp_rate=Decimal("0.02"),
        unemployment_emp_rate=Decimal("0.005"),
        housing_fund_emp_rate=Decimal("0.07"),
        pension_co_rate=Decimal("0.16"),
        medical_co_rate=Decimal("0.09"),
        unemployment_co_rate=Decimal("0.005"),
        injury_co_rate=Decimal("0.002"),
        housing_fund_co_rate=Decimal("0.07"),
    )
    assert ss.personal_social_security == Decimal("1050.00")
    assert ss.personal_housing_fund == Decimal("700.00")
    assert ss.company_social_security == Decimal("2570.00")
    assert ss.company_housing_fund == Decimal("700.00")

    # 跨月跳档：每月应税所得 25,000（35000 - 5000 - 5000）
    r1 = calculate_cumulative_iit(
        ytd_months=1,
        prev_gross_pay=Decimal("0"),
        prev_special_deduction=Decimal("0"),
        prev_special_additional_deduction=Decimal("0"),
        prev_other_deduction=Decimal("0"),
        prev_tax_withheld=Decimal("0"),
        current_gross_pay=Decimal("35000"),
        current_special_deduction=Decimal("5000"),
        current_special_additional_deduction=Decimal("0"),
    )
    assert (r1.tax_bracket_level, r1.ytd_tax_payable, r1.current_iit) == (
        1,
        Decimal("750.00"),
        Decimal("750.00"),
    )

    r2 = calculate_cumulative_iit(
        ytd_months=2,
        prev_gross_pay=Decimal("35000"),
        prev_special_deduction=Decimal("5000"),
        prev_special_additional_deduction=Decimal("0"),
        prev_other_deduction=Decimal("0"),
        prev_tax_withheld=Decimal("750"),
        current_gross_pay=Decimal("35000"),
        current_special_deduction=Decimal("5000"),
        current_special_additional_deduction=Decimal("0"),
    )
    assert (r2.tax_bracket_level, r2.ytd_tax_payable, r2.current_iit) == (
        2,
        Decimal("2480.00"),
        Decimal("1730.00"),
    )

    # 年末跳入第 3 档（20%）
    r6 = calculate_cumulative_iit(
        ytd_months=6,
        prev_gross_pay=Decimal("175000"),
        prev_special_deduction=Decimal("25000"),
        prev_special_additional_deduction=Decimal("0"),
        prev_other_deduction=Decimal("0"),
        prev_tax_withheld=Decimal("9980.00"),
        current_gross_pay=Decimal("35000"),
        current_special_deduction=Decimal("5000"),
        current_special_additional_deduction=Decimal("0"),
    )
    assert (r6.tax_bracket_level, r6.ytd_tax_payable, r6.current_iit) == (
        3,
        Decimal("13080.00"),
        Decimal("3100.00"),
    )

    # 离职/低薪当月累计应纳税额 < 前期已扣时，本期不退税（0.00）
    r_neg = calculate_cumulative_iit(
        ytd_months=2,
        prev_gross_pay=Decimal("35000"),
        prev_special_deduction=Decimal("5000"),
        prev_special_additional_deduction=Decimal("0"),
        prev_other_deduction=Decimal("0"),
        prev_tax_withheld=Decimal("750"),
        current_gross_pay=Decimal("0"),
        current_special_deduction=Decimal("0"),
        current_special_additional_deduction=Decimal("0"),
    )
    assert r_neg.current_iit == Decimal("0.00")

    # 年中入职边界
    assert (
        compute_ytd_months(
            hire_date=date(2026, 6, 15), leave_date=None, tax_year=2026, tax_month=6
        )
        == 1
    )
    assert (
        compute_ytd_months(
            hire_date=date(2026, 6, 15), leave_date=None, tax_year=2026, tax_month=8
        )
        == 3
    )
    assert (
        compute_ytd_months(
            hire_date=date(2025, 1, 1), leave_date=date(2026, 4, 20), tax_year=2026, tax_month=4
        )
        == 4
    )


async def test_payroll_full_lifecycle_bracket_jump_excel_and_vouchers(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id = await _setup_book(client)
    other_headers, _, _ = await _setup_book(client, credit_code="91310115MA1K77002X")

    # JSON float 拒绝
    bad_float = await client.post(
        f"/api/v1/books/{book_id}/payroll/employees",
        headers=headers,
        json={
            "name": "浮点测试",
            "id_number": "310115199001019999",
            "hire_date": "2026-01-01",
            "base_salary": 10000.5,
        },
    )
    assert bad_float.status_code == 422

    # 员工 A：高薪跳档核验
    emp_a_res = await client.post(
        f"/api/v1/books/{book_id}/payroll/employees",
        headers={**headers, "Idempotency-Key": f"emp-{uuid.uuid4().hex}"},
        json={
            "name": "张伟",
            "id_number": "310115199001011234",
            "hire_date": "2025-05-01",
            "base_salary": "35000.00",
            "social_security_base": "10000.00",
            "housing_fund_base": "10000.00",
            "ded_child_edu": "2000.00",
        },
    )
    assert emp_a_res.status_code == 201, emp_a_res.text
    emp_a = emp_a_res.json()["data"]
    assert emp_a["employee_aux_id"] is not None

    # 2026-01：应税所得 = 35000 - 5000 - 1750 - 2000 = 26250 -> 3% -> 787.50
    run1_res = await client.post(
        f"/api/v1/books/{book_id}/payroll/runs/generate",
        headers=headers,
        json={"period": "2026-01"},
    )
    assert run1_res.status_code == 200, run1_res.text
    run1 = run1_res.json()["data"]
    assert run1["items"][0]["current_iit"] == "787.50"
    assert run1["items"][0]["tax_bracket_level"] == 1
    await client.post(f"/api/v1/books/{book_id}/payroll/runs/{run1['id']}/confirm", headers=headers)
    c_jan = await client.post(
        f"/api/v1/books/{book_id}/periods/2026-01/close", headers=headers, json={}
    )
    assert c_jan.status_code == 200, c_jan.text

    # 2026-02：累计应税所得 52500 -> 10% 速算 2520 -> 累计税 2730.00，本期 1942.50
    run2_res = await client.post(
        f"/api/v1/books/{book_id}/payroll/runs/generate",
        headers=headers,
        json={"period": "2026-02"},
    )
    assert run2_res.status_code == 200, run2_res.text
    run2 = run2_res.json()["data"]
    assert run2["items"][0]["tax_bracket_level"] == 2
    assert run2["items"][0]["ytd_tax_payable"] == "2730.00"
    assert run2["items"][0]["current_iit"] == "1942.50"
    await client.post(f"/api/v1/books/{book_id}/payroll/runs/{run2['id']}/confirm", headers=headers)

    # 验证年度累计台账接口
    ytd = (
        await client.get(
            f"/api/v1/books/{book_id}/payroll/employees/{emp_a['id']}/ytd?year=2026",
            headers=headers,
        )
    ).json()["data"]
    assert [m["tax_bracket_level"] for m in ytd["months"]] == [1, 2]

    # 生成 2026-02 计提与发放双凭证（草稿）并校验借贷平衡与 221101 对冲清零
    gen_v = await client.post(
        f"/api/v1/books/{book_id}/payroll/runs/{run2['id']}/generate-vouchers",
        headers=headers,
        json={"mode": "BOTH", "bank_account_code": "1002", "auto_post": False},
    )
    assert gen_v.status_code == 200, gen_v.text
    r2_v = gen_v.json()["data"]
    assert r2_v["status"] == "PAID"
    v_acc = (
        await client.get(
            f"/api/v1/books/{book_id}/vouchers/{r2_v['accrual_voucher_id']}", headers=headers
        )
    ).json()["data"]
    v_pay = (
        await client.get(
            f"/api/v1/books/{book_id}/vouchers/{r2_v['payment_voucher_id']}", headers=headers
        )
    ).json()["data"]
    assert v_acc["total_debit"] == v_acc["total_credit"] == "38270.00"
    assert v_pay["total_debit"] == v_pay["total_credit"] == "35000.00"

    # 删除草稿发放凭证 -> 状态自动回滚 CONFIRMED
    del_pay = await client.delete(
        f"/api/v1/books/{book_id}/vouchers/{r2_v['payment_voucher_id']}", headers=headers
    )
    assert del_pay.status_code == 200
    after_del = (
        await client.get(f"/api/v1/books/{book_id}/payroll/runs/{run2['id']}", headers=headers)
    ).json()["data"]
    assert after_del["status"] == "CONFIRMED"
    assert after_del["payment_voucher_id"] is None

    # 校验自然人电子税务局（扣缴端）标准 Excel 导出
    xls_res = await client.get(
        f"/api/v1/books/{book_id}/payroll/runs/{run2['id']}/export/iit-excel",
        headers=headers,
    )
    assert xls_res.status_code == 200
    wb = load_workbook(io.BytesIO(xls_res.content))
    assert wb.sheetnames == ["正常工资薪金所得", "个税算税核对表"]
    ws1 = wb["正常工资薪金所得"]
    hdrs = tuple(ws1.cell(row=1, column=c).value for c in range(1, len(BUREAU_HEADERS) + 1))
    assert hdrs == BUREAU_HEADERS
    id_cell = ws1.cell(row=2, column=4)
    assert id_cell.value == "310115199001011234"
    assert id_cell.number_format == "@"
    assert Decimal(str(ws1.cell(row=2, column=11).value)) == Decimal("4000.00")

    # 员工 B 年中入职 & 离职级联重算草稿工资表
    emp_b = (
        await client.post(
            f"/api/v1/books/{book_id}/payroll/employees",
            headers=headers,
            json={
                "name": "陈晨",
                "id_number": "310115199506061234",
                "hire_date": "2026-03-01",
                "base_salary": "12000.00",
            },
        )
    ).json()["data"]
    run3 = (
        await client.post(
            f"/api/v1/books/{book_id}/payroll/runs/generate",
            headers=headers,
            json={"period": "2026-03"},
        )
    ).json()["data"]
    assert run3["employee_count"] == 2
    run4 = (
        await client.post(
            f"/api/v1/books/{book_id}/payroll/runs/generate",
            headers=headers,
            json={"period": "2026-04"},
        )
    ).json()["data"]
    assert run4["employee_count"] == 2
    await client.post(
        f"/api/v1/books/{book_id}/payroll/employees/{emp_b['id']}/resign",
        headers=headers,
        json={"leave_date": "2026-03-20"},
    )
    run4_after = (
        await client.get(f"/api/v1/books/{book_id}/payroll/runs/{run4['id']}", headers=headers)
    ).json()["data"]
    assert run4_after["employee_count"] == 1

    # PAYROLL 锁账阻断
    await client.post(
        f"/api/v1/books/{book_id}/locks",
        headers=headers,
        json={"module": "PAYROLL", "lock_period": "2026-05", "reason": "发薪锁账"},
    )
    locked = await client.post(
        f"/api/v1/books/{book_id}/payroll/runs/generate",
        headers=headers,
        json={"period": "2026-05"},
    )
    assert locked.status_code == 409
    assert locked.json()["code"] == "TRANSACTION_LOCKED"

    # ACCOUNTANT 启用 auto_post=True 必须 403
    with bypass_scope():
        await db.execute(
            update(TenantMember)
            .where(TenantMember.tenant_id == uuid.UUID(tenant_id))
            .values(role="ACCOUNTANT")
        )
    await db.flush()
    rbac_deny = await client.post(
        f"/api/v1/books/{book_id}/payroll/runs/{run2['id']}/generate-vouchers",
        headers=headers,
        json={"mode": "PAYMENT", "auto_post": True},
    )
    assert rbac_deny.status_code == 403
    assert rbac_deny.json()["code"] == "ROLE_FORBIDDEN"

    # 跨租户隔离 404
    cross = await client.get(
        f"/api/v1/books/{book_id}/payroll/runs/{run2['id']}", headers=other_headers
    )
    assert cross.status_code == 404

    # FREE 套餐 FeatureGuard 403
    await db.execute(
        update(Tenant).where(Tenant.id == uuid.UUID(tenant_id)).values(plan="FREE")
    )
    await db.flush()
    blocked = await client.get(f"/api/v1/books/{book_id}/payroll/employees", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "FEATURE_NOT_AVAILABLE"


async def test_payroll_negative_net_pay_voucher_and_resign_lock_guard(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    headers, book_id, _ = await _setup_book(client, credit_code="91310115MA1K77003X")

    # 低薪员工：应发 1000，个人社保公积金 1750 => 实发 -750.00（需由 1221 其他应收款借方承接）
    low_res = await client.post(
        f"/api/v1/books/{book_id}/payroll/employees",
        headers=headers,
        json={
            "name": "赵小周",
            "id_number": "310115199801011111",
            "hire_date": "2025-01-01",
            "base_salary": "1000.00",
            "social_security_base": "10000.00",
            "housing_fund_base": "10000.00",
        },
    )
    assert low_res.status_code == 201, low_res.text
    low_emp = low_res.json()["data"]

    # 正常员工：应发 10000，个人社保公积金 1750，应税所得 3250，个税 97.50 => 实发 8152.50
    norm_res = await client.post(
        f"/api/v1/books/{book_id}/payroll/employees",
        headers=headers,
        json={
            "name": "孙敏",
            "id_number": "310115199202022222",
            "hire_date": "2025-01-01",
            "base_salary": "10000.00",
            "social_security_base": "10000.00",
            "housing_fund_base": "10000.00",
        },
    )
    assert norm_res.status_code == 201, norm_res.text

    run_res = await client.post(
        f"/api/v1/books/{book_id}/payroll/runs/generate",
        headers=headers,
        json={"period": "2026-01"},
    )
    assert run_res.status_code == 200, run_res.text
    run = run_res.json()["data"]
    by_name = {it["employee_name"]: it for it in run["items"]}
    assert by_name["赵小周"]["net_pay"] == "-750.00"
    assert by_name["孙敏"]["current_iit"] == "97.50"
    assert by_name["孙敏"]["net_pay"] == "8152.50"

    c_res = await client.post(
        f"/api/v1/books/{book_id}/payroll/runs/{run['id']}/confirm", headers=headers
    )
    assert c_res.status_code == 200, c_res.text

    v_res = await client.post(
        f"/api/v1/books/{book_id}/payroll/runs/{run['id']}/generate-vouchers",
        headers=headers,
        json={"mode": "BOTH", "bank_account_code": "1002", "auto_post": False},
    )
    assert v_res.status_code == 200, v_res.text
    v_pay_id = v_res.json()["data"]["payment_voucher_id"]
    v_pay = (
        await client.get(f"/api/v1/books/{book_id}/vouchers/{v_pay_id}", headers=headers)
    ).json()["data"]
    assert v_pay["total_debit"] == v_pay["total_credit"] == "11750.00"
    assert any(
        ln["account_code"] == "1221" and ln["debit_amount"] == "750.00"
        for ln in v_pay["lines"]
    )
    assert any(
        ln["account_code"] == "1002" and ln["credit_amount"] == "8152.50"
        for ln in v_pay["lines"]
    )

    # PAYROLL 锁账阻断离职登记
    lock_res = await client.post(
        f"/api/v1/books/{book_id}/locks",
        headers=headers,
        json={"module": "PAYROLL", "lock_period": "2026-02", "reason": "发薪期间锁账"},
    )
    assert lock_res.status_code == 201 or lock_res.status_code == 200, lock_res.text
    resign_blocked = await client.post(
        f"/api/v1/books/{book_id}/payroll/employees/{low_emp['id']}/resign",
        headers=headers,
        json={"leave_date": "2026-02-15"},
    )
    assert resign_blocked.status_code == 409, resign_blocked.text
    assert resign_blocked.json()["code"] == "TRANSACTION_LOCKED"
