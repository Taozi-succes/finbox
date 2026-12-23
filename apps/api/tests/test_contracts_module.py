"""业务合同模块集成测试：CRUD、印花税联动、AI/规则提取、核销与对账单导出。"""

import io
import uuid
import zipfile
from decimal import Decimal

from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession


async def _setup_book(
    client: AsyncClient, *, taxpayer_type: str = "SMALL_SCALE", period: str = "2026-12"
) -> dict:
    tag = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"contract_{tag}@finbox.cn",
            "password": "StrongPassword123!",
            "full_name": "合同老板",
            "tenant_name": f"CT-{tag}",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['data']['access_token']}"}
    name = f"星辰科技{tag}有限公司"
    book_res = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": name,
            "credit_code": f"91310115CT{tag[:6].upper()}99",
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": taxpayer_type,
            "start_period": period,
        },
    )
    assert book_res.status_code == 201, book_res.text
    return {
        "headers": headers,
        "book_id": book_res.json()["data"]["id"],
        "book_name": name,
        "tag": tag,
    }


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    buf = io.BytesIO()
    body = "".join(
        f'<w:p><w:r><w:t>{p}</w:t></w:r></w:p>' for p in paragraphs
    )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


async def test_contract_lifecycle_stamp_duty_rbac_and_purge(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    ctx = await _setup_book(client)
    h = ctx["headers"]
    bid = ctx["book_id"]

    # 1. 拒绝浮点金额
    bad = await client.post(
        f"/api/v1/books/{bid}/contracts",
        headers=h,
        json={
            "title": "浮点测试",
            "direction": "SALES",
            "counterparty_name": "客户A",
            "sign_date": "2026-12-10",
            "total_amount": 10000.0,
        },
    )
    assert bad.status_code == 422

    # 1b. 拒绝重复的分期节点期次号
    dup_ms = await client.post(
        f"/api/v1/books/{bid}/contracts",
        headers=h,
        json={
            "title": "重复期次测试",
            "direction": "SALES",
            "counterparty_name": "客户A",
            "sign_date": "2026-12-10",
            "total_amount": "10000.00",
            "milestones": [
                {"stage_no": 1, "name": "首付款", "planned_amount": "5000.00"},
                {"stage_no": 1, "name": "尾款", "planned_amount": "5000.00"},
            ],
        },
    )
    assert dup_ms.status_code == 422, dup_ms.text
    assert dup_ms.json()["code"] == "DUPLICATE_MILESTONE_STAGE"

    # 2. 创建承揽合同（列明 1% 增值税，按不含税金额计万三减半印花税）
    created = await client.post(
        f"/api/v1/books/{bid}/contracts",
        headers=h,
        json={
            "title": "官网定制承揽合同",
            "direction": "SALES",
            "counterparty_name": "远航贸易有限公司",
            "counterparty_tax_no": "91310115MA1K998877",
            "sign_date": "2026-12-10",
            "total_amount": "101000.00",
            "tax_rate": "0.010000",
            "amount_excl_tax": "100000.00",
            "tax_amount": "1000.00",
            "stamp_duty_item_code": "PROCESSING",
            "record_stamp_duty": True,
            "milestones": [
                {
                    "stage_no": 1,
                    "name": "首付款",
                    "ratio_pct": "30.00",
                    "planned_amount": "30300.00",
                },
                {
                    "stage_no": 2,
                    "name": "尾款",
                    "ratio_pct": "70.00",
                    "planned_amount": "70700.00",
                },
            ],
        },
    )
    assert created.status_code == 201, created.text
    c_data = created.json()["data"]
    assert c_data["amount_excl_tax"] == "100000.00"
    assert c_data["tax_amount"] == "1000.00"
    assert c_data["stamp_duty_entry_id"]

    # 印花税台账应按 100000.00 * 0.0003 * 0.5 = 15.00 计税
    stamps = (
        await client.get(f"/api/v1/books/{bid}/tax/stamp-duty", headers=h)
    ).json()["data"]["items"]
    sd = next(x for x in stamps if x["id"] == c_data["stamp_duty_entry_id"])
    assert sd["tax_item_code"] == "PROCESSING"
    assert sd["taxable_amount"] == "100000.00"
    assert sd["net_tax"] == "15.00"

    # 3. 非应税合同（NONE）不写印花税
    none_c = await client.post(
        f"/api/v1/books/{bid}/contracts",
        headers=h,
        json={
            "title": "管理咨询协议",
            "direction": "SALES",
            "counterparty_name": "蓝海咨询",
            "sign_date": "2026-12-12",
            "total_amount": "50000.00",
            "stamp_duty_item_code": "NONE",
            "record_stamp_duty": True,
        },
    )
    assert none_c.status_code == 201, none_c.text
    assert none_c.json()["data"]["stamp_duty_entry_id"] is None

    # 3b. 修改对方单位名称应同步更新 aux_item_id
    old_aux_id = none_c.json()["data"]["aux_item_id"]
    upd_party = await client.patch(
        f"/api/v1/books/{bid}/contracts/{none_c.json()['data']['id']}",
        headers=h,
        json={"counterparty_name": "蓝海战略咨询有限公司"},
    )
    assert upd_party.status_code == 200, upd_party.text
    assert upd_party.json()["data"]["aux_item_id"] != old_aux_id

    # 4. 删除未生凭证印花税关联的合同应级联清理印花税记录
    del_ok = await client.delete(f"/api/v1/books/{bid}/contracts/{c_data['id']}", headers=h)
    assert del_ok.status_code == 200, del_ok.text
    stamps_after = (
        await client.get(f"/api/v1/books/{bid}/tax/stamp-duty", headers=h)
    ).json()["data"]["items"]
    assert all(x["id"] != c_data["stamp_duty_entry_id"] for x in stamps_after)

    # 5. 关联印花税已生凭证时，删除和修改金额应返回 409
    c2 = (
        await client.post(
            f"/api/v1/books/{bid}/contracts",
            headers=h,
            json={
                "title": "技术开发合同",
                "direction": "SALES",
                "counterparty_name": "青云科技",
                "sign_date": "2026-12-15",
                "total_amount": "200000.00",
                "stamp_duty_item_code": "TECH_CONTRACT",
                "record_stamp_duty": True,
            },
        )
    ).json()["data"]
    sd_v = await client.post(
        f"/api/v1/books/{bid}/tax/stamp-duty/generate-voucher",
        headers=h,
        json={"entry_ids": [c2["stamp_duty_entry_id"]], "auto_post": False},
    )
    assert sd_v.status_code == 200, sd_v.text
    blocked_del = await client.delete(f"/api/v1/books/{bid}/contracts/{c2['id']}", headers=h)
    assert blocked_del.status_code == 409
    assert blocked_del.json()["code"] == "CONTRACT_STAMP_DUTY_VOUCHERED"
    blocked_upd = await client.patch(
        f"/api/v1/books/{bid}/contracts/{c2['id']}",
        headers=h,
        json={"total_amount": "250000.00"},
    )
    assert blocked_upd.status_code == 409

    # 6. CASHIER 越权联动印花税返回 403
    c_email = f"ct_cashier_{ctx['tag']}@finbox.cn"
    assert (
        await client.post(
            "/api/v1/tenants/members",
            headers=h,
            json={
                "email": c_email,
                "role": "CASHIER",
                "full_name": "出纳",
                "password": "StrongPassword123!",
            },
        )
    ).status_code == 201
    c_tok = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": c_email, "password": "StrongPassword123!"},
        )
    ).json()["data"]["access_token"]
    forbid = await client.post(
        f"/api/v1/books/{bid}/contracts",
        headers={"Authorization": f"Bearer {c_tok}"},
        json={
            "title": "越权测试",
            "direction": "SALES",
            "counterparty_name": "某公司",
            "sign_date": "2026-12-16",
            "total_amount": "10000.00",
            "stamp_duty_item_code": "TECH_CONTRACT",
            "record_stamp_duty": True,
        },
    )
    assert forbid.status_code == 403
    assert forbid.json()["code"] == "FORBIDDEN_TAX_ROLE"

    # 6b. CASHIER 删除关联了未生凭证印花税的合同也返回 403
    c_unv = (
        await client.post(
            f"/api/v1/books/{bid}/contracts",
            headers=h,
            json={
                "title": "未生凭证印花税合同",
                "direction": "SALES",
                "counterparty_name": "某乙公司",
                "sign_date": "2026-12-16",
                "total_amount": "10000.00",
                "stamp_duty_item_code": "TECH_CONTRACT",
                "record_stamp_duty": True,
            },
        )
    ).json()["data"]
    forbid_del = await client.delete(
        f"/api/v1/books/{bid}/contracts/{c_unv['id']}",
        headers={"Authorization": f"Bearer {c_tok}"},
    )
    assert forbid_del.status_code == 403, forbid_del.text
    assert forbid_del.json()["code"] == "FORBIDDEN_TAX_ROLE"
    assert (
        await client.delete(f"/api/v1/books/{bid}/contracts/{c_unv['id']}", headers=h)
    ).status_code == 200

    # 7. 原件上传下载与彻底删账级联清理
    up = await client.post(
        f"/api/v1/books/{bid}/contracts/{c2['id']}/file",
        headers=h,
        files={"file": ("signed_contract.txt", b"signed contract content", "text/plain")},
    )
    assert up.status_code == 200, up.text
    assert up.json()["data"]["has_file"] is True
    dl = await client.get(f"/api/v1/books/{bid}/contracts/{c2['id']}/file", headers=h)
    assert dl.status_code == 200
    assert dl.content == b"signed contract content"

    purge = await client.post(
        f"/api/v1/books/{bid}/delete",
        headers=h,
        json={"confirm_name": ctx["book_name"], "password": "StrongPassword123!"},
    )
    assert purge.status_code == 200, purge.text


async def test_contract_extract_docx_and_linking_and_excel(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    ctx = await _setup_book(client)
    h = ctx["headers"]
    bid = ctx["book_id"]

    # 1. DOCX 自动提取（乙方为本企业 -> 自动识别为销售合同 SALES）
    docx_bytes = _make_docx_bytes(
        [
            "软件技术开发合同",
            "合同编号：SW-2026-0088",
            "甲方：华东数据有限公司",
            "统一社会信用代码：91310115MA1K123456",
            f"乙方：{ctx['book_name']}",
            "签订日期：2026年12月18日",
            "合同期限：2026年12月20日至2027年06月30日",
            "合同总金额：人民币 100,000.00 元（含增值税，税率 1%）",
            "付款方式：首付款 30%，验收款 50%，尾款 20%。",
        ]
    )
    ext_res = await client.post(
        f"/api/v1/books/{bid}/contracts/extract",
        headers=h,
        files={
            "file": (
                "software.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert ext_res.status_code == 200, ext_res.text

    # 1b. 损坏的 DOCX 应返回 422 而非 500
    bad_docx = await client.post(
        f"/api/v1/books/{bid}/contracts/extract",
        headers=h,
        files={
            "file": (
                "corrupted.docx",
                b"not-a-valid-zip-docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert bad_docx.status_code == 422, bad_docx.text
    assert bad_docx.json()["code"] == "CONTRACT_FILE_CORRUPTED"

    ex = ext_res.json()["data"]
    assert ex["engine"] == "RULES"
    assert ex["direction"] == "SALES"
    assert ex["contract_no"] == "SW-2026-0088"
    assert ex["counterparty_name"] == "华东数据有限公司"
    assert ex["total_amount"] == "100000.00"
    assert ex["stamp_duty_item_code"] == "TECH_CONTRACT"
    assert len(ex["milestones"]) == 3
    assert len(ex["risk_notes"]) >= 1

    # 2. 创建两份合同，验证发票/流水核销、超额拦截、红字冲销、小规模 30 万预警与 Excel 导出
    c1 = (
        await client.post(
            f"/api/v1/books/{bid}/contracts",
            headers=h,
            json={
                "title": "软件开发A",
                "direction": "SALES",
                "counterparty_name": "华东数据有限公司",
                "sign_date": "2026-12-18",
                "total_amount": "100000.00",
                "milestones": ex["milestones"],
            },
        )
    ).json()["data"]
    c2 = (
        await client.post(
            f"/api/v1/books/{bid}/contracts",
            headers=h,
            json={
                "title": "软件开发B",
                "direction": "SALES",
                "counterparty_name": "华东数据有限公司",
                "sign_date": "2026-12-19",
                "total_amount": "260000.00",
            },
        )
    ).json()["data"]

    # 创建一张 60000 销项蓝票 + 一张 -10000 红票 + 一张 5000 进项票
    inv_blue_res = await client.post(
        f"/api/v1/books/{bid}/invoices/manual",
        headers=h,
        json={
            "direction": "OUTPUT",
            "invoice_type": "DIGITAL_NORMAL",
            "invoice_no": "26310000000000000011",
            "issue_date": "2026-12-20",
            "buyer_name": "华东数据有限公司",
            "buyer_tax_no": "91310115MA1K123456",
            "seller_name": ctx["book_name"],
            "seller_tax_no": f"91310115CT{ctx['tag'][:6].upper()}99",
            "amount_excl_tax": "59405.94",
            "tax_amount": "594.06",
        },
    )
    assert inv_blue_res.status_code == 201, inv_blue_res.text
    inv_blue = inv_blue_res.json()["data"]

    inv_red_res = await client.post(
        f"/api/v1/books/{bid}/invoices/manual",
        headers=h,
        json={
            "direction": "OUTPUT",
            "invoice_type": "DIGITAL_NORMAL",
            "invoice_no": "26310000000000000012",
            "issue_date": "2026-12-21",
            "buyer_name": "华东数据有限公司",
            "buyer_tax_no": "91310115MA1K123456",
            "seller_name": ctx["book_name"],
            "seller_tax_no": f"91310115CT{ctx['tag'][:6].upper()}99",
            "amount_excl_tax": "-9900.99",
            "tax_amount": "-99.01",
            "is_red_letter": True,
        },
    )
    assert inv_red_res.status_code == 201, inv_red_res.text
    inv_red = inv_red_res.json()["data"]

    inv_in_res = await client.post(
        f"/api/v1/books/{bid}/invoices/manual",
        headers=h,
        json={
            "direction": "INPUT",
            "invoice_type": "DIGITAL_NORMAL",
            "invoice_no": "26310000000000000013",
            "issue_date": "2026-12-21",
            "buyer_name": ctx["book_name"],
            "buyer_tax_no": f"91310115CT{ctx['tag'][:6].upper()}99",
            "seller_name": "云服务商",
            "seller_tax_no": "91310115MA1K888800",
            "amount_excl_tax": "4950.50",
            "tax_amount": "49.50",
        },
    )
    assert inv_in_res.status_code == 201, inv_in_res.text
    inv_in = inv_in_res.json()["data"]

    # 销售合同绑定进项票 -> 422 方向不匹配
    bad_dir = await client.post(
        f"/api/v1/books/{bid}/contracts/{c1['id']}/invoices",
        headers=h,
        json={"invoice_id": inv_in["id"]},
    )
    assert bad_dir.status_code == 422

    # 蓝票分 40000 到 c1，尝试再分 30000 到 c2（超额）-> 422
    lk1 = await client.post(
        f"/api/v1/books/{bid}/contracts/{c1['id']}/invoices",
        headers=h,
        json={"invoice_id": inv_blue["id"], "allocated_amount": "40000.00"},
    )
    assert lk1.status_code == 201, lk1.text
    c1_cands = (
        await client.get(f"/api/v1/books/{bid}/contracts/{c1['id']}/candidates", headers=h)
    ).json()["data"]["invoices"]
    c2_cands = (
        await client.get(f"/api/v1/books/{bid}/contracts/{c2['id']}/candidates", headers=h)
    ).json()["data"]["invoices"]
    assert all(x["invoice_id"] != inv_blue["id"] for x in c1_cands)
    assert any(x["invoice_id"] == inv_blue["id"] for x in c2_cands)
    over = await client.post(
        f"/api/v1/books/{bid}/contracts/{c2['id']}/invoices",
        headers=h,
        json={"invoice_id": inv_blue["id"], "allocated_amount": "30000.00"},
    )
    assert over.status_code == 422
    assert over.json()["code"] == "INVOICE_OVER_ALLOCATED"

    # 红字票冲减 c1 -10000 -> c1 已开票变为 30000
    lk_red = await client.post(
        f"/api/v1/books/{bid}/contracts/{c1['id']}/invoices",
        headers=h,
        json={"invoice_id": inv_red["id"]},
    )
    assert lk_red.status_code == 201, lk_red.text
    assert lk_red.json()["data"]["invoiced_amount"] == "30000.00"

    # 创建银行账户并导入一笔 50000 收款流水，核销 40000 给 c1（首付款 PAID + 验收款 PARTIAL）
    ba_res = await client.post(
        f"/api/v1/books/{bid}/banking/accounts",
        headers=h,
        json={
            "bank_name": "招商银行",
            "account_name": "基本户",
            "account_no": f"6225{ctx['tag']}",
            "account_code": "1002",
            "opening_bank_balance": "0.00",
        },
    )
    assert ba_res.status_code == 201, ba_res.text
    ba = ba_res.json()["data"]
    csv_data = (
        "交易日期,收支方向,交易金额,余额,对方户名,对方账号,摘要,银行流水号\n"
        "2026-12-22,收入,50000.00,50000.00,华东数据有限公司,62220011,项目款,SNCT01\n"
        "2026-12-23,收入,1000.00,51000.00,测试退款,62220012,忽略测试,SNCT02\n"
    ).encode("utf-8-sig")
    imp = await client.post(
        f"/api/v1/books/{bid}/banking/import",
        headers=h,
        files={"file": ("stmt.csv", csv_data, "text/csv")},
        data={"bank_account_id": ba["id"], "bank_preset": "CMB"},
    )
    assert imp.status_code == 200, imp.text
    txns = (
        await client.get(f"/api/v1/books/{bid}/banking/transactions", headers=h)
    ).json()["data"]["items"]
    txn_id = next(t["id"] for t in txns if t["bank_serial_no"] == "SNCT01")
    txn_ignored_id = next(t["id"] for t in txns if t["bank_serial_no"] == "SNCT02")

    mark_ign = await client.put(
        f"/api/v1/books/{bid}/banking/transactions/{txn_ignored_id}",
        headers=h,
        json={"status": "IGNORED"},
    )
    assert mark_ign.status_code == 200, mark_ign.text
    pay_ignored = await client.post(
        f"/api/v1/books/{bid}/contracts/{c1['id']}/payments",
        headers=h,
        json={"bank_transaction_id": txn_ignored_id, "amount": "1000.00"},
    )
    assert pay_ignored.status_code == 422, pay_ignored.text
    assert pay_ignored.json()["code"] == "BANK_TXN_INVALID_STATUS"

    pay1 = await client.post(
        f"/api/v1/books/{bid}/contracts/{c1['id']}/payments",
        headers=h,
        json={"bank_transaction_id": txn_id, "amount": "40000.00"},
    )
    assert pay1.status_code == 201, pay1.text
    d1 = pay1.json()["data"]
    assert d1["paid_amount"] == "40000.00"
    assert d1["milestones"][0]["status"] == "PAID"
    assert d1["milestones"][1]["status"] == "PARTIAL"

    # 流水超额核销 -> 422
    pay_over = await client.post(
        f"/api/v1/books/{bid}/contracts/{c2['id']}/payments",
        headers=h,
        json={"bank_transaction_id": txn_id, "amount": "20000.00"},
    )
    assert pay_over.status_code == 422
    assert pay_over.json()["code"] == "BANK_TXN_OVER_ALLOCATED"

    # 小规模 30 万免税预警：本季已开 49504.95 + 在手待开 330000 > 300000 -> warning True
    listed = (await client.get(f"/api/v1/books/{bid}/contracts", headers=h)).json()["data"]
    assert listed["summary"]["small_scale_quarter_key"] == "2026-Q4"
    assert listed["summary"]["small_scale_exceed_warning"] is True
    assert Decimal(listed["summary"]["small_scale_quarter_remaining_exempt"]) < Decimal("300000.00")

    # 导出客户对账单 Excel（3 Sheet）
    xlsx = await client.get(
        f"/api/v1/books/{bid}/contracts/{c1['id']}/statement/excel", headers=h
    )
    assert xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx.content))
    assert wb.sheetnames == ["合同对账单总览", "关联发票明细", "收付款核销明细"]
