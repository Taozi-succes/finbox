"""Phase 7 税务风控体检（PRO 门控）、征期日历、电子税局 Excel 导出包与适配器测试。"""

import io
import uuid
from datetime import date
from decimal import Decimal

from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.scope import bypass_scope
from finbox.models.invoice import Invoice
from finbox.models.ledger import Account
from finbox.models.tenant import Tenant


async def _setup_book(
    client: AsyncClient, *, start_period: str = "2026-12"
) -> tuple[dict[str, str], str, str]:
    suffix = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"taxh_{suffix}@finbox.cn",
            "password": "Password123!",
            "full_name": "风控测试主管",
            "tenant_name": f"风控测试_{suffix}",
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
            "name": f"风控导出测试_{suffix}",
            "credit_code": "91310115MA1K99111X",
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "vat_filing_frequency": "QUARTERLY",
            "start_period": start_period,
        },
    )
    assert book_res.status_code == 201, book_res.text
    return headers, book_res.json()["data"]["id"], auth["active_tenant"]["id"]


async def test_tax_health_scan_calendar_adapters_and_excel_exports(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id = await _setup_book(client)

    # 1. 适配器状态接口
    adapters = await client.get(f"/api/v1/books/{book_id}/tax/adapters", headers=headers)
    assert adapters.status_code == 200, adapters.text
    assert adapters.json()["data"]["direct_filing"]["mode"] == "EXCEL_ASSIST"

    # 2. STARTER 套餐调用风控体检必须 403 FEATURE_NOT_AVAILABLE
    starter_deny = await client.post(
        f"/api/v1/books/{book_id}/tax/health-scan",
        headers=headers,
        json={"period": "2026-12"},
    )
    assert starter_deny.status_code == 403
    assert starter_deny.json()["code"] == "FEATURE_NOT_AVAILABLE"

    # 3. 升级为 PRO 套餐，构造多维风险数据（大额 1221 > 50万、连号、作废、抬头不匹配、草稿凭证）
    await db.execute(
        update(Tenant).where(Tenant.id == uuid.UUID(tenant_id)).values(plan="PRO")
    )
    await db.flush()

    accts = (
        await db.execute(
            select(Account).where(Account.book_id == uuid.UUID(book_id))
        )
    ).scalars().all()
    acct_by_code = {a.code: a for a in accts}
    emp_aux = (
        await client.post(
            f"/api/v1/books/{book_id}/aux-items",
            headers=headers,
            json={"aux_type": "EMPLOYEE", "code": "E01", "name": "张总"},
        )
    ).json()["data"]["id"]

    # 期初其他应收款 600,000.00（大于 50 万阈值）
    ob_res = await client.put(
        f"/api/v1/books/{book_id}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": str(acct_by_code["1221"].id),
                    "aux_items": {"EMPLOYEE": emp_aux},
                    "opening_debit": "600000.00",
                    "opening_credit": "0.00",
                },
                {
                    "account_id": str(acct_by_code["3001"].id),
                    "opening_debit": "0.00",
                    "opening_credit": "600000.00",
                },
            ]
        },
    )
    assert ob_res.status_code == 200, ob_res.text

    # 录入 1 张未过账草稿凭证
    v_draft = await client.post(
        f"/api/v1/books/{book_id}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-12-05",
            "summary": "待过账测试凭证",
            "lines": [
                {
                    "account_id": str(acct_by_code["1002"].id),
                    "summary": "收款",
                    "debit_amount": "1000.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": str(acct_by_code["3001"].id),
                    "summary": "增资",
                    "debit_amount": "0.00",
                    "credit_amount": "1000.00",
                },
            ],
        },
    )
    assert v_draft.status_code == 201, v_draft.text

    # 插入 3 张连号销项票 + 1 张作废抬头不匹配进项票
    with bypass_scope():
        db.add_all(
            [
                Invoice(
                    tenant_id=uuid.UUID(tenant_id),
                    book_id=uuid.UUID(book_id),
                    direction="OUTPUT",
                    invoice_type="DIGITAL_NORMAL",
                    invoice_no="260001",
                    issue_date=date(2026, 12, 1),
                    period="2026-12",
                    amount_excl_tax=Decimal("100000.00"),
                    tax_rate=Decimal("0.01"),
                    tax_amount=Decimal("1000.00"),
                    total_amount=Decimal("101000.00"),
                    status="PENDING",
                    title_check_status="PASS",
                    file_format="MANUAL",
                ),
                Invoice(
                    tenant_id=uuid.UUID(tenant_id),
                    book_id=uuid.UUID(book_id),
                    direction="OUTPUT",
                    invoice_type="DIGITAL_NORMAL",
                    invoice_no="260002",
                    issue_date=date(2026, 12, 2),
                    period="2026-12",
                    amount_excl_tax=Decimal("100000.00"),
                    tax_rate=Decimal("0.01"),
                    tax_amount=Decimal("1000.00"),
                    total_amount=Decimal("101000.00"),
                    status="PENDING",
                    title_check_status="PASS",
                    file_format="MANUAL",
                ),
                Invoice(
                    tenant_id=uuid.UUID(tenant_id),
                    book_id=uuid.UUID(book_id),
                    direction="OUTPUT",
                    invoice_type="DIGITAL_NORMAL",
                    invoice_no="260003",
                    issue_date=date(2026, 12, 3),
                    period="2026-12",
                    amount_excl_tax=Decimal("100000.00"),
                    tax_rate=Decimal("0.01"),
                    tax_amount=Decimal("1000.00"),
                    total_amount=Decimal("101000.00"),
                    status="PENDING",
                    title_check_status="PASS",
                    file_format="MANUAL",
                ),
                Invoice(
                    tenant_id=uuid.UUID(tenant_id),
                    book_id=uuid.UUID(book_id),
                    direction="INPUT",
                    invoice_type="DIGITAL_SPECIAL",
                    invoice_no="260099",
                    issue_date=date(2026, 12, 4),
                    period="2026-12",
                    amount_excl_tax=Decimal("5000.00"),
                    tax_rate=Decimal("0.13"),
                    tax_amount=Decimal("650.00"),
                    total_amount=Decimal("5650.00"),
                    status="VOIDED",
                    title_check_status="MISMATCH",
                    file_format="MANUAL",
                ),
            ]
        )
    await db.flush()

    scan_res = await client.post(
        f"/api/v1/books/{book_id}/tax/health-scan",
        headers=headers,
        json={"period": "2026-12"},
    )
    assert scan_res.status_code == 200, scan_res.text
    scan = scan_res.json()["data"]
    assert scan["score"] < 60
    assert scan["risk_level"] == "HIGH"
    by_code = {f["check_code"]: f for f in scan["findings"]}
    assert by_code["LARGE_RELATED_BALANCES"]["severity"] == "HIGH"
    assert by_code["INVOICE_VOID_AND_RED_RATIO"]["severity"] == "HIGH"
    assert by_code["INVOICE_CONSECUTIVE_AND_TITLE"]["severity"] == "HIGH"
    assert by_code["UNPOSTED_AND_UNVOUCHERED_CHECK"]["severity"] in {"WARN", "HIGH"}

    # 历史列表查询
    scans_list = await client.get(f"/api/v1/books/{book_id}/tax/health-scans", headers=headers)
    assert scans_list.status_code == 200
    assert len(scans_list.json()["data"]) == 1

    # 4. 算税 + 征期日历联动 + 源单追溯 + 3 类电子税局 Excel 导出验证
    vat = (
        await client.post(
            f"/api/v1/books/{book_id}/tax/vat/calculate",
            headers=headers,
            json={"period_key": "2026-Q4"},
        )
    ).json()["data"]
    cit = (
        await client.post(
            f"/api/v1/books/{book_id}/tax/cit/calculate",
            headers=headers,
            json={"period_key": "2026-Q4", "ytd_book_profit": "200000.00"},
        )
    ).json()["data"]
    await client.post(
        f"/api/v1/books/{book_id}/tax/stamp-duty",
        headers=headers,
        json={
            "tax_kind": "STAMP_DUTY",
            "tax_item_code": "LEASE_CONTRACT",
            "contract_no": "ZL-2026-01",
            "sign_date": "2026-12-08",
            "taxable_amount": "120000.00",
        },
    )

    cal_res = await client.get(
        f"/api/v1/books/{book_id}/tax/calendar?year=2026&as_of=2027-01-10",
        headers=headers,
    )
    assert cal_res.status_code == 200, cal_res.text
    cal = cal_res.json()["data"]
    assert cal["upcoming_count"] >= 1
    q4_vat_node = next(
        i for i in cal["items"] if i["tax_type"] == "VAT_SURTAX" and i["period_key"] == "2026-Q4"
    )
    assert q4_vat_node["status"] == "DRAFT"

    src_sum = await client.get(
        f"/api/v1/books/{book_id}/tax/source-summary/{vat['id']}", headers=headers
    )
    assert src_sum.status_code == 200
    assert src_sum.json()["data"]["source_kind"] == "TAX_FILING"

    # Excel 1: 增值税
    vat_xls = await client.get(
        f"/api/v1/books/{book_id}/tax/filings/{vat['id']}/export/excel", headers=headers
    )
    assert vat_xls.status_code == 200
    wb_vat = load_workbook(io.BytesIO(vat_xls.content))
    assert wb_vat.sheetnames == [
        "增值税及附加税费申报表",
        "附加税费与六税两费减免表",
        "电子税局逐栏填报核对指引",
    ]

    # Excel 2: 企业所得税
    cit_xls = await client.get(
        f"/api/v1/books/{book_id}/tax/filings/{cit['id']}/export/excel", headers=headers
    )
    assert cit_xls.status_code == 200
    wb_cit = load_workbook(io.BytesIO(cit_xls.content))
    assert wb_cit.sheetnames == [
        "企业所得税月季预缴申报表A类",
        "纳税调整明细台账",
        "电子税局逐栏填报核对指引",
    ]

    # Excel 3: 印花税
    sd_xls = await client.get(
        f"/api/v1/books/{book_id}/tax/stamp-duty/export/excel?period=2026-12", headers=headers
    )
    assert sd_xls.status_code == 200
    wb_sd = load_workbook(io.BytesIO(sd_xls.content))
    assert wb_sd.sheetnames == ["财产和行为税税源明细表", "电子税局填报核对指引"]
    ws_sd = wb_sd["财产和行为税税源明细表"]
    assert Decimal(str(ws_sd.cell(row=2, column=12).value)) == Decimal("60.00")


async def test_tax_health_scan_exempt_vat_negative_balance_and_period_cutoff(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id = await _setup_book(client, start_period="2026-01")
    await db.execute(
        update(Tenant).where(Tenant.id == uuid.UUID(tenant_id)).values(plan="PRO")
    )
    await db.flush()

    accts = (
        await db.execute(select(Account).where(Account.book_id == uuid.UUID(book_id)))
    ).scalars().all()
    acct_by_code = {a.code: a for a in accts}
    emp_aux = (
        await client.post(
            f"/api/v1/books/{book_id}/aux-items",
            headers=headers,
            json={"aux_type": "EMPLOYEE", "code": "E02", "name": "李总"},
        )
    ).json()["data"]["id"]

    # 1221 反向大额贷方余额（-600,000.00）
    ob_res = await client.put(
        f"/api/v1/books/{book_id}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": str(acct_by_code["1002"].id),
                    "opening_debit": "600000.00",
                    "opening_credit": "0.00",
                },
                {
                    "account_id": str(acct_by_code["1221"].id),
                    "aux_items": {"EMPLOYEE": emp_aux},
                    "opening_debit": "0.00",
                    "opening_credit": "600000.00",
                },
            ]
        },
    )
    assert ob_res.status_code == 200, ob_res.text

    # 2026-Q1 小规模免征额内零应纳增值税底稿
    q1_vat = await client.post(
        f"/api/v1/books/{book_id}/tax/vat/calculate",
        headers=headers,
        json={"period_key": "2026-Q1", "normal_invoice_sales": "250000.00"},
    )
    assert q1_vat.status_code == 200, q1_vat.text
    assert q1_vat.json()["data"]["tax_payable"] == "0.00"
    assert q1_vat.json()["data"]["calc_breakdown"]["exemption_applied"] is True

    # 2026-Q4 录入大额企税调增（不应泄漏进 2026-03 体检）
    q4_adj = await client.post(
        f"/api/v1/books/{book_id}/tax/cit/adjustments",
        headers=headers,
        json={
            "tax_year": 2026,
            "period_key": "2026-Q4",
            "category": "ADD_BACK",
            "item_code": "FUTURE_ADJ",
            "item_name": "四季度调增项",
            "book_amount": "3500000.00",
        },
    )
    assert q4_adj.status_code == 201, q4_adj.text

    scan_res = await client.post(
        f"/api/v1/books/{book_id}/tax/health-scan",
        headers=headers,
        json={"period": "2026-03"},
    )
    assert scan_res.status_code == 200, scan_res.text
    by_code = {f["check_code"]: f for f in scan_res.json()["data"]["findings"]}
    assert by_code["VAT_BURDEN_DEVIATION"]["severity"] == "PASS"
    assert by_code["LARGE_RELATED_BALANCES"]["severity"] == "HIGH"
    assert by_code["SMALL_LOW_PROFIT_3M_THRESHOLD"]["severity"] == "PASS"
