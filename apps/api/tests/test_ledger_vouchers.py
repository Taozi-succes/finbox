"""记账凭证全生命周期、不可变性、红字冲销、断号整理、附件、批量操作与套打 PDF 集成测试。"""

import hashlib

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


async def _bootstrap_book(
    client: AsyncClient,
    *,
    email: str = "ledger@finbox-test.cn",
    standard: str = "SMALL_ENTERPRISE",
    start_period: str = "2026-12",
    credit_code: str = "91310000MA1LED001X",
) -> tuple[dict[str, str], dict, dict[str, dict], dict[str, dict]]:
    reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "StrongPassword123!",
                "full_name": "财务主管",
                "tenant_name": f"总账测试-{email}",
            },
        )
    ).json()["data"]
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    book = (
        await client.post(
            "/api/v1/books",
            headers=headers,
            json={
                "name": "总账测试企业",
                "credit_code": credit_code,
                "accounting_standard": standard,
                "taxpayer_type": "SMALL_SCALE",
                "start_period": start_period,
            },
        )
    ).json()["data"]
    accts = (
        await client.get(f"/api/v1/books/{book['id']}/accounts", headers=headers)
    ).json()["data"]
    by_code = {a["code"]: a for a in accts}

    cust = (
        await client.post(
            f"/api/v1/books/{book['id']}/aux-items",
            headers=headers,
            json={"aux_type": "CUSTOMER", "code": "C001", "name": "星辰大客户"},
        )
    ).json()["data"]
    dept = (
        await client.post(
            f"/api/v1/books/{book['id']}/aux-items",
            headers=headers,
            json={"aux_type": "DEPARTMENT", "code": "D001", "name": "研发部"},
        )
    ).json()["data"]
    return headers, book, by_code, {"CUSTOMER": cust, "DEPARTMENT": dept}


async def test_voucher_validation_and_immutability_lifecycle(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    headers, book, accts, aux = await _bootstrap_book(client)
    bid = book["id"]

    # 1. float 金额必须被拒绝 (422)
    bad_float = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-12-05",
            "lines": [
                {"account_id": accts["1002"]["id"], "debit_amount": 100.5, "credit_amount": "0.00"},
                {
                    "account_id": accts["5001"]["id"],
                    "debit_amount": "0.00",
                    "credit_amount": "100.50",
                    "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                },
            ],
        },
    )
    assert bad_float.status_code == 422

    # 2. 借贷不平必须被拒绝 (422)
    unbal = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-12-05",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "debit_amount": "100.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": accts["5001"]["id"],
                    "debit_amount": "0.00",
                    "credit_amount": "99.99",
                    "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                },
            ],
        },
    )
    assert unbal.status_code == 422
    assert unbal.json()["code"] == "VOUCHER_UNBALANCED"

    # 3. 非末级科目入账必须被拒绝 (422)
    non_leaf = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-12-05",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "debit_amount": "100.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": accts["2221"]["id"],
                    "debit_amount": "0.00",
                    "credit_amount": "100.00",
                },
            ],
        },
    )
    assert non_leaf.status_code == 422
    assert non_leaf.json()["code"] == "NON_LEAF_ACCOUNT"

    # 4. 辅助核算必填与不支持维度校验
    missing_aux = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-12-05",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "debit_amount": "100.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": accts["5001"]["id"],
                    "debit_amount": "0.00",
                    "credit_amount": "100.00",
                },
            ],
        },
    )
    assert missing_aux.status_code == 422
    assert missing_aux.json()["code"] == "MISSING_REQUIRED_AUX"

    bad_aux = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-12-05",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "debit_amount": "100.00",
                    "credit_amount": "0.00",
                    "aux_items": {"DEPARTMENT": aux["DEPARTMENT"]["id"]},
                },
                {
                    "account_id": accts["5001"]["id"],
                    "debit_amount": "0.00",
                    "credit_amount": "100.00",
                    "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                },
            ],
        },
    )
    assert bad_aux.status_code == 422
    assert bad_aux.json()["code"] == "UNSUPPORTED_AUX_TYPE"

    # 5. 创建草稿 -> 审核 -> 反审核 -> 修改 -> 审核 -> 过账
    create_resp = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers={**headers, "Idempotency-Key": "v-create-001"},
        json={
            "voucher_date": "2026-12-05",
            "summary": "收到客户技术服务款",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "summary": "收到客户付款",
                    "debit_amount": "10000.35",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": accts["5001"]["id"],
                    "summary": "确认技术服务收入",
                    "debit_amount": "0.00",
                    "credit_amount": "10000.35",
                    "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                },
            ],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    v = create_resp.json()["data"]
    vid = v["id"]
    assert v["voucher_no_display"] == "记-0001"
    assert v["total_debit_upper"] == "壹万元叁角伍分"

    # 幂等重放
    replay = await client.post(
        f"/api/v1/books/{bid}/vouchers",
        headers={**headers, "Idempotency-Key": "v-create-001"},
        json={
            "voucher_date": "2026-12-05",
            "summary": "收到客户技术服务款",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "summary": "收到客户付款",
                    "debit_amount": "10000.35",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": accts["5001"]["id"],
                    "summary": "确认技术服务收入",
                    "debit_amount": "0.00",
                    "credit_amount": "10000.35",
                    "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                },
            ],
        },
    )
    assert replay.status_code == 201
    assert replay.headers.get("X-Idempotent-Replayed") == "true"
    assert replay.json()["data"]["id"] == vid

    # 审核 -> 反审核 -> 编辑金额
    assert (
        await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/approve", headers=headers)
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/unapprove", headers=headers)
    ).status_code == 200

    edit_resp = await client.put(
        f"/api/v1/books/{bid}/vouchers/{vid}",
        headers=headers,
        json={
            "voucher_date": "2026-12-06",
            "summary": "收到客户技术服务款（更正）",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "summary": "收到客户付款",
                    "debit_amount": "20000.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": accts["5001"]["id"],
                    "summary": "确认技术服务收入",
                    "debit_amount": "0.00",
                    "credit_amount": "20000.00",
                    "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                },
            ],
        },
    )
    assert edit_resp.status_code == 200
    assert edit_resp.json()["data"]["total_debit"] == "20000.00"

    # 草稿未审核不能直接过账
    not_app = await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/post", headers=headers)
    assert not_app.status_code == 409

    # 审核并过账
    assert (
        await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/approve", headers=headers)
    ).status_code == 200
    post_resp = await client.post(f"/api/v1/books/{bid}/vouchers/{vid}/post", headers=headers)
    assert post_resp.status_code == 200
    assert post_resp.json()["data"]["status"] == "POSTED"

    # 校验 period_account_balances 科目总余额 + 辅助维度切片均已精确更新
    bals = (
        await client.get(
            f"/api/v1/books/{bid}/periods/2026-12/balances?include_aux=true",
            headers=headers,
        )
    ).json()["data"]
    assert bals["is_period_balanced"] is True
    assert bals["is_ending_balanced"] is True
    total_5001 = [r for r in bals["rows"] if r["code"] == "5001" and r["aux_hash"] == ""]
    aux_5001 = [r for r in bals["rows"] if r["code"] == "5001" and r["aux_hash"] != ""]
    assert len(total_5001) == 1 and total_5001[0]["ending_credit"] == "20000.00"
    assert len(aux_5001) == 1 and aux_5001[0]["ending_credit"] == "20000.00"
    assert aux_5001[0]["aux_snapshot"]["CUSTOMER"]["code"] == "C001"

    # 不可变性：已过账凭证严禁修改、删除、反审核、传附件
    edit_posted = await client.put(
        f"/api/v1/books/{bid}/vouchers/{vid}",
        headers=headers,
        json={
            "voucher_date": "2026-12-06",
            "lines": [
                {
                    "account_id": accts["1002"]["id"],
                    "debit_amount": "1.00",
                    "credit_amount": "0.00",
                },
                {
                    "account_id": accts["5001"]["id"],
                    "debit_amount": "0.00",
                    "credit_amount": "1.00",
                    "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                },
            ],
        },
    )
    assert edit_posted.status_code == 409
    assert edit_posted.json()["code"] == "VOUCHER_IMMUTABLE"

    del_posted = await client.delete(f"/api/v1/books/{bid}/vouchers/{vid}", headers=headers)
    assert del_posted.status_code == 409
    assert del_posted.json()["code"] == "VOUCHER_IMMUTABLE"

    unapp_posted = await client.post(
        f"/api/v1/books/{bid}/vouchers/{vid}/unapprove", headers=headers
    )
    assert unapp_posted.status_code == 409
    assert unapp_posted.json()["code"] == "VOUCHER_IMMUTABLE"

    # 过账后禁用修改期初余额
    ob_edit = await client.put(
        f"/api/v1/books/{bid}/opening-balances",
        headers=headers,
        json={
            "items": [
                {
                    "account_id": accts["1001"]["id"],
                    "opening_debit": "100.00",
                    "opening_credit": "0.00",
                }
            ]
        },
    )
    assert ob_edit.status_code == 409
    assert ob_edit.json()["code"] == "OPENING_LOCKED"

    # 红字冲销：余额清零，且不能二次冲销
    rev_resp = await client.post(
        f"/api/v1/books/{bid}/vouchers/{vid}/reverse",
        headers=headers,
        json={"reason": "开票金额录错", "auto_post": True},
    )
    assert rev_resp.status_code == 201
    rev_data = rev_resp.json()["data"]
    assert rev_data["source_type"] == "REVERSAL"
    assert rev_data["reversal_of_id"] == vid

    rev_twice = await client.post(
        f"/api/v1/books/{bid}/vouchers/{vid}/reverse",
        headers=headers,
        json={"reason": "重复冲销测试"},
    )
    assert rev_twice.status_code == 409
    assert rev_twice.json()["code"] == "VOUCHER_ALREADY_REVERSED"

    bals_after = (
        await client.get(
            f"/api/v1/books/{bid}/periods/2026-12/balances?include_aux=true",
            headers=headers,
        )
    ).json()["data"]
    for row in bals_after["rows"]:
        assert row["ending_debit"] == "0.00"
        assert row["ending_credit"] == "0.00"


async def test_renumber_attachments_batch_and_pdf_print(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    headers, book, accts, aux = await _bootstrap_book(
        client,
        email="ops@finbox-test.cn",
        credit_code="91310000MA1LED002X",
    )
    bid = book["id"]

    # 创建 3 张凭证（日期故意交错用于断号重排测试）
    v_ids: list[str] = []
    for d in ("2026-12-20", "2026-12-10", "2026-12-05"):
        r = await client.post(
            f"/api/v1/books/{bid}/vouchers",
            headers=headers,
            json={
                "voucher_date": d,
                "summary": f"收款 {d}",
                "lines": [
                    {
                        "account_id": accts["1002"]["id"],
                        "debit_amount": "500.00",
                        "credit_amount": "0.00",
                    },
                    {
                        "account_id": accts["5001"]["id"],
                        "debit_amount": "0.00",
                        "credit_amount": "500.00",
                        "aux_items": {"CUSTOMER": aux["CUSTOMER"]["id"]},
                    },
                ],
            },
        )
        assert r.status_code == 201
        v_ids.append(r.json()["data"]["id"])

    # 上传附件到第 1 张草稿（SeaweedFS 真实读写）
    sample_pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    bad_ext = await client.post(
        f"/api/v1/books/{bid}/vouchers/{v_ids[0]}/attachments",
        headers=headers,
        files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
    )
    assert bad_ext.status_code == 422

    up_resp = await client.post(
        f"/api/v1/books/{bid}/vouchers/{v_ids[0]}/attachments",
        headers=headers,
        files={"file": ("invoice_demo.pdf", sample_pdf, "application/pdf")},
    )
    assert up_resp.status_code == 201, up_resp.text
    att = up_resp.json()["data"]
    assert att["sha256"] == hashlib.sha256(sample_pdf).hexdigest()

    dl_resp = await client.get(
        f"/api/v1/books/{bid}/vouchers/{v_ids[0]}/attachments/{att['id']}/download",
        headers=headers,
    )
    assert dl_resp.status_code == 200
    assert dl_resp.content == sample_pdf

    del_att = await client.delete(
        f"/api/v1/books/{bid}/vouchers/{v_ids[0]}/attachments/{att['id']}",
        headers=headers,
    )
    assert del_att.status_code == 200

    # 删除中间第 2 张造成断号并按日期重排
    assert (
        await client.delete(f"/api/v1/books/{bid}/vouchers/{v_ids[1]}", headers=headers)
    ).status_code == 200
    renum = await client.post(
        f"/api/v1/books/{bid}/vouchers/renumber",
        headers=headers,
        json={"period": "2026-12", "voucher_word": "记", "sort_by": "voucher_date"},
    )
    assert renum.status_code == 200
    assert renum.json()["data"]["total_vouchers"] == 2

    v_after = (await client.get(f"/api/v1/books/{bid}/vouchers", headers=headers)).json()["data"]
    nos_dates = [(i["voucher_no"], i["voucher_date"]) for i in v_after["items"]]
    assert (1, "2026-12-05") in nos_dates
    assert (2, "2026-12-20") in nos_dates

    # 批量审核（含 1 个已删除 ID 验证 SAVEPOINT 逐条失败报告）
    b_app = await client.post(
        f"/api/v1/books/{bid}/vouchers/batch-approve",
        headers={**headers, "Idempotency-Key": "batch-app-001"},
        json={"voucher_ids": [v_ids[0], v_ids[2], v_ids[1]]},
    )
    assert b_app.status_code == 200
    report = b_app.json()["data"]
    assert report["succeeded"] == 2
    assert report["failed"] == 1

    # 批量过账
    b_post = await client.post(
        f"/api/v1/books/{bid}/vouchers/batch-post",
        headers=headers,
        json={"voucher_ids": [v_ids[0], v_ids[2]]},
    )
    assert b_post.status_code == 200
    assert b_post.json()["data"]["succeeded"] == 2

    # 已过账凭证拒绝再传附件
    up_posted = await client.post(
        f"/api/v1/books/{bid}/vouchers/{v_ids[0]}/attachments",
        headers=headers,
        files={"file": ("late.pdf", sample_pdf, "application/pdf")},
    )
    assert up_posted.status_code == 409
    assert up_posted.json()["code"] == "VOUCHER_IMMUTABLE"

    # 单张 HTML 套打 & PDF 套打 & 批量 PDF 套打
    html_res = await client.get(
        f"/api/v1/books/{bid}/vouchers/{v_ids[0]}/print?format=html",
        headers=headers,
    )
    assert html_res.status_code == 200
    assert "记 账 凭 证" in html_res.text
    assert "伍佰元整" in html_res.text

    pdf_res = await client.get(
        f"/api/v1/books/{bid}/vouchers/{v_ids[0]}/print?format=pdf",
        headers=headers,
    )
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"].startswith("application/pdf")
    assert pdf_res.content.startswith(b"%PDF-")

    batch_pdf = await client.post(
        f"/api/v1/books/{bid}/vouchers/batch-print",
        headers=headers,
        json={"voucher_ids": [v_ids[0], v_ids[2]], "format": "pdf"},
    )
    assert batch_pdf.status_code == 200
    assert batch_pdf.content.startswith(b"%PDF-")


async def test_voucher_rbac_and_cross_tenant_isolation(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    h1, b1, accts1, aux1 = await _bootstrap_book(
        client,
        email="owner1@rbac-p3.cn",
        credit_code="91310000MA1RB3001X",
    )
    h2, _b2, _accts2, _aux2 = await _bootstrap_book(
        client,
        email="owner2@rbac-p3.cn",
        credit_code="91310000MA1RB3002X",
    )

    # 创建只读 VIEWER 和普通 ACCOUNTANT
    for email, role, pwd in (
        ("acct@rbac-p3.cn", "ACCOUNTANT", "AcctPass123!"),
        ("view@rbac-p3.cn", "VIEWER", "ViewPass123!"),
    ):
        await client.post(
            "/api/v1/tenants/members",
            headers=h1,
            json={"email": email, "role": role, "full_name": role, "password": pwd},
        )
    acct_tok = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "acct@rbac-p3.cn", "password": "AcctPass123!"},
        )
    ).json()["data"]["access_token"]
    view_tok = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "view@rbac-p3.cn", "password": "ViewPass123!"},
        )
    ).json()["data"]["access_token"]
    h_acct = {"Authorization": f"Bearer {acct_tok}"}
    h_view = {"Authorization": f"Bearer {view_tok}"}

    payload = {
        "voucher_date": "2026-12-01",
        "lines": [
            {"account_id": accts1["1002"]["id"], "debit_amount": "100.00", "credit_amount": "0.00"},
            {
                "account_id": accts1["5001"]["id"],
                "debit_amount": "0.00",
                "credit_amount": "100.00",
                "aux_items": {"CUSTOMER": aux1["CUSTOMER"]["id"]},
            },
        ],
    }

    # VIEWER 禁止新建凭证
    assert (
        await client.post(f"/api/v1/books/{b1['id']}/vouchers", headers=h_view, json=payload)
    ).status_code == 403

    # ACCOUNTANT 可以制单，但禁止审核与锁账
    c_res = await client.post(f"/api/v1/books/{b1['id']}/vouchers", headers=h_acct, json=payload)
    assert c_res.status_code == 201
    vid = c_res.json()["data"]["id"]
    assert (
        await client.post(f"/api/v1/books/{b1['id']}/vouchers/{vid}/approve", headers=h_acct)
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/books/{b1['id']}/locks",
            headers=h_acct,
            json={"module": "TAX", "lock_period": "2026-12", "reason": "越权锁账"},
        )
    ).status_code == 403

    # 跨租户访问必须 404
    assert (
        await client.get(f"/api/v1/books/{b1['id']}/vouchers/{vid}", headers=h2)
    ).status_code == 404
