"""Phase 5 银行流水 5 步状态机、模板导入防重、内部互转排除与银行余额调节表测试。"""

import io
import uuid

from httpx import AsyncClient
from openpyxl import Workbook
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.models.tenant import Tenant


def _build_xlsx_statement(rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(
        ["交易日期", "收支方向", "交易金额", "余额", "对方户名", "对方账号", "摘要", "银行流水号"]
    )
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def _setup_book(
    client: AsyncClient,
    *,
    company_name: str = "上海星辰信息技术有限公司",
    credit_code: str = "91310115MA1K55667X",
) -> tuple[dict[str, str], str, str, dict[str, str]]:
    suffix = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"bank_{suffix}@finbox.cn",
            "password": "Password123!",
            "full_name": "出纳测试员",
            "tenant_name": f"银行测试_{suffix}",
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
            "name": company_name,
            "credit_code": credit_code,
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "vat_filing_frequency": "QUARTERLY",
            "start_period": "2026-12",
        },
    )
    assert book_res.status_code == 201
    book_id = book_res.json()["data"]["id"]
    accts = (await client.get(f"/api/v1/books/{book_id}/accounts", headers=headers)).json()["data"]
    acct_by_code = {a["code"]: a["id"] for a in accts}
    return headers, book_id, auth["active_tenant"]["id"], acct_by_code


async def test_banking_5_step_pipeline_and_dedup(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id, acct_ids = await _setup_book(client)

    # 录入期初银行存款 100,000.00 = 实收资本 100,000.00
    ob = await client.put(
        f"/api/v1/books/{book_id}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": acct_ids["1002"],
                    "opening_debit": "100000.00",
                    "opening_credit": "0.00",
                },
                {
                    "account_id": acct_ids["3001"],
                    "opening_debit": "0.00",
                    "opening_credit": "100000.00",
                },
            ]
        },
    )
    assert ob.status_code == 200, ob.text

    # 创建两个银行账户（基本户 & 一般户）
    ba1 = (
        await client.post(
            f"/api/v1/books/{book_id}/banking/accounts",
            headers=headers,
            json={
                "bank_name": "招商银行",
                "account_name": "招行基本户",
                "account_no": "121900000001",
                "account_code": "1002",
                "opening_bank_balance": "100000.00",
            },
        )
    ).json()["data"]
    ba2 = (
        await client.post(
            f"/api/v1/books/{book_id}/banking/accounts",
            headers=headers,
            json={
                "bank_name": "工商银行",
                "account_name": "工行一般户",
                "account_no": "100100000002",
                "account_code": "1002",
                "opening_bank_balance": "0.00",
            },
        )
    ).json()["data"]

    # 预先登记一张销项发票（10,300.00，用于 Step 3 智能匹配）
    inv_res = await client.post(
        f"/api/v1/books/{book_id}/invoices/manual",
        headers=headers,
        json={
            "direction": "OUTPUT",
            "invoice_type": "DIGITAL_NORMAL",
            "invoice_no": "26312000000055551111",
            "issue_date": "2026-12-03",
            "buyer_name": "杭州云帆科技有限公司",
            "buyer_tax_no": "91330100MA11223344",
            "seller_name": "上海星辰信息技术有限公司",
            "seller_tax_no": "91310115MA1K55667X",
            "amount_excl_tax": "10000.00",
            "tax_amount": "300.00",
        },
    )
    assert inv_res.status_code == 201

    # Step 1: 导入招行 CSV（含手续费、利息、客户回款、互转转出）
    csv_text = (
        "交易日期,收支方向,交易金额,余额,对方户名,对方账号,摘要,银行流水号\n"
        "2026-12-05,收入,10300.00,110300.00,杭州云帆科技有限公司,62220011,结算款,SN001\n"
        "2026-12-10,支出,50.00,110250.00,招商银行,,对公网银转账手续费,SN002\n"
        "2026-12-12,收入,200.00,110450.00,招商银行,,活期账户结息,SN003\n"
        "2026-12-15,支出,20000.00,90450.00,上海星辰信息技术有限公司,100100000002,资金往来,SN004\n"
    ).encode("utf-8-sig")

    imp1 = await client.post(
        f"/api/v1/books/{book_id}/banking/import",
        headers=headers,
        data={"bank_account_id": ba1["id"], "bank_preset": "CMB"},
        files={"file": ("cmb.csv", csv_text, "text/csv")},
    )
    assert imp1.status_code == 200
    assert imp1.json()["data"]["imported_count"] == 4
    assert imp1.json()["data"]["duplicate_count"] == 0

    # 重复导入同一文件 → 全部跳过（0 重复）
    imp_dup = await client.post(
        f"/api/v1/books/{book_id}/banking/import",
        headers=headers,
        data={"bank_account_id": ba1["id"], "bank_preset": "CMB"},
        files={"file": ("cmb.csv", csv_text, "text/csv")},
    )
    assert imp_dup.json()["data"]["imported_count"] == 0
    assert imp_dup.json()["data"]["duplicate_count"] == 4

    # 导入工行 XLSX（含互转转入 20,000.00）
    xlsx_bytes = _build_xlsx_statement(
        [
            [
                "2026-12-16",
                "收入",
                "20000.00",
                "20000.00",
                "上海星辰信息技术有限公司",
                "121900000001",
                "收款",
                "ICBC001",
            ]
        ]
    )
    imp2 = await client.post(
        f"/api/v1/books/{book_id}/banking/import",
        headers=headers,
        data={"bank_account_id": ba2["id"], "bank_preset": "ICBC"},
        files={
            (
                "file"
            ): (
                "icbc.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert imp2.status_code == 200
    assert imp2.json()["data"]["imported_count"] == 1

    # Step 2: 规则自动归类
    cls_res = await client.post(
        f"/api/v1/books/{book_id}/banking/pipeline/classify",
        headers=headers,
        json={"period": "2026-12"},
    )
    assert cls_res.status_code == 200
    assert cls_res.json()["data"]["updated"] >= 3

    # Step 3: 智能匹配发票（10,300.00 应命中销项发票）
    mat_res = await client.post(
        f"/api/v1/books/{book_id}/banking/pipeline/match",
        headers=headers,
        json={"period": "2026-12"},
    )
    assert mat_res.status_code == 200
    assert mat_res.json()["data"]["details"]["matched_invoices"] == 1

    # Step 4: 检测跨行内部互转（招行支出 20,000 <-> 工行收入 20,000）
    tr_res = await client.post(
        f"/api/v1/books/{book_id}/banking/pipeline/detect-transfers",
        headers=headers,
        json={"period": "2026-12"},
    )
    assert tr_res.status_code == 200
    assert tr_res.json()["data"]["details"]["paired_sets"] == 1

    all_txns = (
        await client.get(f"/api/v1/books/{book_id}/banking/transactions", headers=headers)
    ).json()["data"]["items"]
    by_sn = {t["bank_serial_no"]: t for t in all_txns}
    assert by_sn["SN001"]["status"] == "MATCHED"
    assert by_sn["SN001"]["matched_invoice_no"] == "26312000000055551111"
    assert by_sn["SN002"]["target_account_code"] == "560303"
    assert by_sn["SN003"]["target_account_code"] == "560302"
    assert by_sn["SN004"]["status"] == "INTERNAL_TRANSFER"
    assert by_sn["ICBC001"]["status"] == "INTERNAL_TRANSFER"
    assert by_sn["SN004"]["transfer_pair_id"] == by_sn["ICBC001"]["id"]

    # Step 5A: 批量生凭证（内部互转默认排除 → 3 成功，1 排除报告）
    idem_key = f"bank-batch-{uuid.uuid4().hex}"
    gen_res = await client.post(
        f"/api/v1/books/{book_id}/banking/transactions/batch-generate-vouchers",
        headers={**headers, "Idempotency-Key": idem_key},
        json={
            "txn_ids": [
                by_sn["SN001"]["id"],
                by_sn["SN002"]["id"],
                by_sn["SN003"]["id"],
                by_sn["SN004"]["id"],
            ],
            "auto_post": True,
            "auto_create_aux": True,
            "include_internal_transfers": False,
        },
    )
    assert gen_res.status_code == 200, gen_res.text
    gdata = gen_res.json()["data"]
    assert gdata["succeeded"] == 3
    assert gdata["failed"] == 1
    assert any(r["error_code"] == "INTERNAL_TRANSFER_EXCLUDED" for r in gdata["results"])

    # 幂等重放
    replay = await client.post(
        f"/api/v1/books/{book_id}/banking/transactions/batch-generate-vouchers",
        headers={**headers, "Idempotency-Key": idem_key},
        json={
            "txn_ids": [
                by_sn["SN001"]["id"],
                by_sn["SN002"]["id"],
                by_sn["SN003"]["id"],
                by_sn["SN004"]["id"],
            ],
            "auto_post": True,
            "auto_create_aux": True,
            "include_internal_transfers": False,
        },
    )
    assert replay.headers.get("X-Idempotent-Replayed") == "true"

    # BANKING 锁账阻断
    await client.post(
        f"/api/v1/books/{book_id}/locks",
        headers=headers,
        json={"module": "BANKING", "lock_period": "2026-12", "reason": "银行已对账锁账"},
    )
    lock_try = await client.post(
        f"/api/v1/books/{book_id}/banking/transactions/batch-generate-vouchers",
        headers=headers,
        json={"txn_ids": [by_sn["ICBC001"]["id"]]},
    )
    assert lock_try.json()["data"]["results"][0]["error_code"] == "TRANSACTION_LOCKED"

    # FREE 套餐 FeatureGuard 拦截
    await db.execute(update(Tenant).where(Tenant.id == uuid.UUID(tenant_id)).values(plan="FREE"))
    await db.flush()
    fg = await client.get(f"/api/v1/books/{book_id}/banking/accounts", headers=headers)
    assert fg.status_code == 403
    assert fg.json()["code"] == "FEATURE_NOT_AVAILABLE"


async def test_bank_reconciliation_four_unmatched_categories_strict_equality(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    """四类未达账项同场出现时，调节后企业余额 == 调节后银行对账单余额（0.00 差额）。"""
    client, _ = api_db_client
    headers, book_id, _, acct_ids = await _setup_book(client)

    await client.put(
        f"/api/v1/books/{book_id}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": acct_ids["1002"],
                    "opening_debit": "100000.00",
                    "opening_credit": "0.00",
                },
                {
                    "account_id": acct_ids["3001"],
                    "opening_debit": "0.00",
                    "opening_credit": "100000.00",
                },
            ]
        },
    )
    ba = (
        await client.post(
            f"/api/v1/books/{book_id}/banking/accounts",
            headers=headers,
            json={
                "bank_name": "建设银行",
                "account_name": "建行基本户",
                "account_no": "310012345678",
                "account_code": "1002",
                "opening_bank_balance": "100000.00",
            },
        )
    ).json()["data"]

    # 银行端已入账但企业未记账：银收 +3,000.00，银付 -500.00 => 银行对账单期末 102,500.00
    csv_data = (
        "交易日期,收支方向,交易金额,余额,对方户名,摘要,银行流水号\n"
        "2026-12-28,收入,3000.00,103000.00,客户A,代收款,REC01\n"
        "2026-12-29,支出,500.00,102500.00,银行,年费扣款,REC02\n"
    ).encode("utf-8-sig")
    await client.post(
        f"/api/v1/books/{book_id}/banking/import",
        headers=headers,
        data={"bank_account_id": ba["id"]},
        files={"file": ("ccb.csv", csv_data, "text/csv")},
    )

    # 企业端已过账但银行未达账：企收 +8,000.00，企付 -1,200.00 => 企业日记账期末 106,800.00
    # 5001 主营业务收入启用了 CUSTOMER/PROJECT 辅助核算，先创建客户档案
    cust = (
        await client.post(
            f"/api/v1/books/{book_id}/aux-items",
            headers=headers,
            json={"aux_type": "CUSTOMER", "code": "C001", "name": "对账测试客户"},
        )
    ).json()["data"]

    async def _post_manual(
        d_code: str,
        c_code: str,
        amount: str,
        summary: str,
        *,
        credit_aux: dict[str, str] | None = None,
    ) -> None:
        v_resp = await client.post(
            f"/api/v1/books/{book_id}/vouchers",
            headers=headers,
            json={
                "voucher_date": "2026-12-30",
                "summary": summary,
                "lines": [
                    {
                        "account_id": acct_ids[d_code],
                        "summary": summary,
                        "debit_amount": amount,
                        "credit_amount": "0.00",
                    },
                    {
                        "account_id": acct_ids[c_code],
                        "summary": summary,
                        "debit_amount": "0.00",
                        "credit_amount": amount,
                        "aux_items": credit_aux or {},
                    },
                ],
            },
        )
        assert v_resp.status_code == 201, v_resp.text
        v = v_resp.json()["data"]
        await client.post(f"/api/v1/books/{book_id}/vouchers/{v['id']}/approve", headers=headers)
        await client.post(f"/api/v1/books/{book_id}/vouchers/{v['id']}/post", headers=headers)

    await _post_manual(
        "1002", "5001", "8000.00", "月末收到支票尚未送存", credit_aux={"CUSTOMER": cust["id"]}
    )
    await _post_manual("560303", "1002", "1200.00", "开具转账支票对方未兑付")

    recon_res = await client.get(
        f"/api/v1/books/{book_id}/banking/reconciliation?bank_account_id={ba['id']}&period=2026-12",
        headers=headers,
    )
    assert recon_res.status_code == 200, recon_res.text
    r = recon_res.json()["data"]
    assert r["book_ending_balance"] == "106800.00"
    assert r["bank_ending_balance"] == "102500.00"
    assert r["bank_in_not_book_total"] == "3000.00"
    assert r["bank_out_not_book_total"] == "500.00"
    assert r["book_in_not_bank_total"] == "8000.00"
    assert r["book_out_not_bank_total"] == "1200.00"
    assert r["adjusted_book_balance"] == "109300.00"
    assert r["adjusted_bank_balance"] == "109300.00"
    assert r["diff"] == "0.00"
    assert r["is_balanced"] is True


async def test_banking_mid_month_lock_float_aux_separators_and_draft_rollback(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    headers, book_id, _, _ = await _setup_book(
        client, company_name="上海边界银行测试公司", credit_code="91310115MA1K55991X"
    )
    other_headers, other_book_id, _, _ = await _setup_book(
        client, company_name="上海对照银行测试公司", credit_code="91310115MA1K55992X"
    )
    other_aux = await client.post(
        f"/api/v1/books/{other_book_id}/aux-items",
        headers=other_headers,
        json={"aux_type": "CUSTOMER", "code": "C888", "name": "跨账套往来单位"},
    )
    assert other_aux.status_code == 201, other_aux.text
    other_aux_id = other_aux.json()["data"]["id"]

    # JSON float 金额必须返回 422
    bad_acct = await client.post(
        f"/api/v1/books/{book_id}/banking/accounts",
        headers=headers,
        json={
            "bank_name": "招商银行",
            "account_name": "浮点评测户",
            "account_no": "121999990001",
            "account_code": "1002",
            "opening_bank_balance": 1000.5,
        },
    )
    assert bad_acct.status_code == 422

    ba = (
        await client.post(
            f"/api/v1/books/{book_id}/banking/accounts",
            headers=headers,
            json={
                "bank_name": "招商银行",
                "account_name": "边界测试基本户",
                "account_no": "121999990002",
                "account_code": "1002",
                "opening_bank_balance": "50000.00",
            },
        )
    ).json()["data"]

    # 规则创建拒绝跨账套 aux_item_id
    cross_rule = await client.post(
        f"/api/v1/books/{book_id}/banking/rules",
        headers=headers,
        json={
            "name": "跨账套规则",
            "match_keyword": "测试",
            "target_account_code": "560202",
            "aux_type": "CUSTOMER",
            "aux_item_id": other_aux_id,
        },
    )
    assert cross_rule.status_code == 422
    assert cross_rule.json()["code"] == "INVALID_AUX_ITEM"

    # 设置月中锁账 2026-12-15；第 1 行 2026-12-20 放行，第 2 行 2026-12-10 必须被拦截
    lock_res = await client.post(
        f"/api/v1/books/{book_id}/locks",
        headers=headers,
        json={"module": "BANKING", "lock_date": "2026-12-15", "reason": "月中锁账测试"},
    )
    assert lock_res.status_code == 201, lock_res.text

    csv_data = (
        "交易日期,收支方向,交易金额,余额,对方户名,对方账号,摘要,银行流水号\n"
        "2026-12-20,支出,300.00,49700.00,云厂商,62220001,服务器租用费,SN-AFTER-LOCK\n"
        "2026-12-10,支出,200.00,49500.00,物业公司,62220002,物业费,SN-BEFORE-LOCK\n"
    ).encode()
    imp_res = await client.post(
        f"/api/v1/books/{book_id}/banking/import",
        headers=headers,
        data={"bank_account_id": ba["id"]},
        files={"file": ("mid_lock.csv", csv_data, "text/csv")},
    )
    assert imp_res.status_code == 200, imp_res.text
    imp = imp_res.json()["data"]
    assert imp["imported_count"] == 1
    assert imp["failed_count"] == 1

    txns = (
        await client.get(f"/api/v1/books/{book_id}/banking/transactions", headers=headers)
    ).json()["data"]["items"]
    assert len(txns) == 1
    txn_id = txns[0]["id"]

    # 更新流水拒绝跨账套 aux_item_id
    cross_txn = await client.put(
        f"/api/v1/books/{book_id}/banking/transactions/{txn_id}",
        headers=headers,
        json={"matched_aux_type": "CUSTOMER", "matched_aux_item_id": other_aux_id},
    )
    assert cross_txn.status_code == 422
    assert cross_txn.json()["code"] == "INVALID_AUX_ITEM"

    # 规则关键词支持 | 与 ; 分隔
    rule_res = await client.post(
        f"/api/v1/books/{book_id}/banking/rules",
        headers=headers,
        json={
            "name": "云资源与宽带规则",
            "priority": 10,
            "direction": "OUT",
            "match_field": "BOTH",
            "match_keyword": "云服务|服务器;宽带",
            "target_account_code": "560202",
        },
    )
    assert rule_res.status_code == 201, rule_res.text

    cls_res = await client.post(
        f"/api/v1/books/{book_id}/banking/pipeline/classify",
        headers=headers,
        json={"bank_account_id": ba["id"]},
    )
    assert cls_res.status_code == 200, cls_res.text
    assert cls_res.json()["data"]["updated"] == 1

    # 生成草稿凭证后删除凭证，验证流水自动回滚为 CLASSIFIED
    gen_res = await client.post(
        f"/api/v1/books/{book_id}/banking/transactions/batch-generate-vouchers",
        headers=headers,
        json={"txn_ids": [txn_id], "auto_post": False, "auto_create_aux": True},
    )
    assert gen_res.status_code == 200, gen_res.text
    assert gen_res.json()["data"]["succeeded"] == 1

    after_gen = (
        await client.get(f"/api/v1/books/{book_id}/banking/transactions", headers=headers)
    ).json()["data"]["items"][0]
    assert after_gen["status"] == "VOUCHERED"
    voucher_id = after_gen["voucher_id"]
    assert voucher_id is not None

    del_res = await client.delete(f"/api/v1/books/{book_id}/vouchers/{voucher_id}", headers=headers)
    assert del_res.status_code == 200, del_res.text

    after_del = (
        await client.get(f"/api/v1/books/{book_id}/banking/transactions", headers=headers)
    ).json()["data"]["items"][0]
    assert after_del["status"] == "CLASSIFIED"
    assert after_del["voucher_id"] is None
