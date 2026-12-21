"""Phase 5 数电票（XML/PDF/OFD）解析中心、OCR/AI 适配器与双准则生凭证测试。"""

import io
import uuid
import zipfile
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.scope import bypass_scope
from finbox.models.tenant import Tenant, TenantMember
from finbox.modules.invoice.adapters import (
    NoOpOcrInvoiceAdapter,
    OcrParsedResult,
    get_ocr_adapter,
    register_ocr_adapter,
)
from finbox.modules.invoice.parser import parse_invoice_ofd, parse_invoice_pdf, parse_invoice_xml


def _build_xml_invoice(
    *,
    invoice_no: str,
    issue_date: str = "2026-12-10",
    invoice_type: str = "电子发票（增值税专用发票）",
    buyer_name: str,
    buyer_tax_no: str,
    seller_name: str,
    seller_tax_no: str,
    goods_name: str = "*办公用品*打印纸耗材",
    amount: str = "1000.00",
    tax_rate: str = "0.13",
    tax_amount: str = "130.00",
    total_amount: str = "1130.00",
) -> bytes:
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<EInvoice>
  <Header>
    <InherentLabel>
      <GeneralOrSpecialVATLabelName>{invoice_type}</GeneralOrSpecialVATLabelName>
    </InherentLabel>
  </Header>
  <TaxSupervisionInfo>
    <InvoiceNumber>{invoice_no}</InvoiceNumber>
    <IssueTime>{issue_date} 10:30:00</IssueTime>
  </TaxSupervisionInfo>
  <SellerInformation>
    <SellerName>{seller_name}</SellerName>
    <SellerIdNum>{seller_tax_no}</SellerIdNum>
  </SellerInformation>
  <BuyerInformation>
    <BuyerName>{buyer_name}</BuyerName>
    <BuyerIdNum>{buyer_tax_no}</BuyerIdNum>
  </BuyerInformation>
  <BasicInformation>
    <TotalAmWithoutTax>{amount}</TotalAmWithoutTax>
    <TotalTaxAm>{tax_amount}</TotalTaxAm>
    <TotalTax-includedAmount>{total_amount}</TotalTax-includedAmount>
    <Remark>测试数电票</Remark>
  </BasicInformation>
  <IssuItemInformation>
    <ItemName>{goods_name}</ItemName>
    <Quantity>10</Quantity>
    <UnPrice>100.00</UnPrice>
    <Amount>{amount}</Amount>
    <TaxRate>{tax_rate}</TaxRate>
    <ComTaxAm>{tax_amount}</ComTaxAm>
  </IssuItemInformation>
</EInvoice>
"""
    return xml.encode("utf-8")


def _build_ofd_with_embedded_xml(xml_bytes: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("OFD.xml", "<ofd:OFD xmlns:ofd='http://www.ofdspec.org/2016'/>")
        zf.writestr("Attachs/original_invoice.xml", xml_bytes)
    return buf.getvalue()


def _build_ofd_text_layer_only(text_lines: list[str]) -> bytes:
    buf = io.BytesIO()
    codes = "\n".join(
        f"<ofd:TextCode X='10' Y='{10 + idx * 10}'>{line}</ofd:TextCode>"
        for idx, line in enumerate(text_lines)
    )
    content = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        f"<ofd:Page xmlns:ofd='http://www.ofdspec.org/2016'><ofd:Content>{codes}</ofd:Content></ofd:Page>"
    )
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("OFD.xml", "<ofd:OFD xmlns:ofd='http://www.ofdspec.org/2016'/>")
        zf.writestr("Doc_0/Pages/Page_0/Content.xml", content.encode("utf-8"))
    return buf.getvalue()


def _build_minimal_pdf(text: str) -> bytes:
    safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 50 700 Td ({safe_text}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
            + stream
            + b"\nendstream endobj\n"
        ),
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(out.tell())
        out.write(obj)
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(
        (
            f"trailer << /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return out.getvalue()


async def _setup_tenant_book(
    client: AsyncClient,
    *,
    email_prefix: str,
    company_name: str,
    credit_code: str,
    standard: str = "SMALL_ENTERPRISE",
    taxpayer_type: str = "GENERAL",
    start_period: str = "2026-12",
) -> tuple[dict[str, str], str, str]:
    suffix = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"{email_prefix}_{suffix}@finbox.cn",
            "password": "Password123!",
            "full_name": "财务测试员",
            "tenant_name": f"{company_name}_{suffix}",
        },
    )
    assert reg.status_code == 201, reg.text
    auth_data = reg.json()["data"]
    headers = {
        "Authorization": f"Bearer {auth_data['access_token']}",
        "X-Tenant-ID": auth_data["active_tenant"]["id"],
    }
    book_res = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": company_name,
            "credit_code": credit_code,
            "accounting_standard": standard,
            "taxpayer_type": taxpayer_type,
            "vat_filing_frequency": "MONTHLY" if taxpayer_type == "GENERAL" else "QUARTERLY",
            "start_period": start_period,
        },
    )
    assert book_res.status_code == 201, book_res.text
    return headers, book_res.json()["data"]["id"], auth_data["active_tenant"]["id"]


def test_parsers_xml_ofd_pdf_and_ocr_adapter() -> None:
    xml_bytes = _build_xml_invoice(
        invoice_no="26312000000012345678",
        buyer_name="上海星辰科技有限公司",
        buyer_tax_no="91310115MA1K88001X",
        seller_name="苏州云办公用品有限公司",
        seller_tax_no="91320500MA22334455",
    )
    parsed_xml = parse_invoice_xml(xml_bytes)
    assert parsed_xml.invoice_no == "26312000000012345678"
    assert parsed_xml.amount_excl_tax == Decimal("1000.00")
    assert parsed_xml.tax_amount == Decimal("130.00")
    assert parsed_xml.total_amount == Decimal("1130.00")
    assert parsed_xml.invoice_type == "DIGITAL_SPECIAL"

    ofd_embedded = _build_ofd_with_embedded_xml(xml_bytes)
    parsed_ofd1 = parse_invoice_ofd(ofd_embedded)
    assert parsed_ofd1.file_format == "OFD"
    assert parsed_ofd1.invoice_no == "26312000000012345678"

    ofd_text = _build_ofd_text_layer_only(
        [
            "电子发票（普通发票）",
            "发票号码：26312000000088889999",
            "开票日期：2026年12月15日",
            "购买方信息 名称：上海星辰科技有限公司 统一社会信用代码：91310115MA1K88001X",
            "销售方信息 名称：杭州咨询有限公司 统一社会信用代码：91330100MA33445566",
            "不含税金额：¥500.00",
            "合计税额：¥30.00",
            "价税合计（小写）：¥530.00",
        ]
    )
    parsed_ofd2 = parse_invoice_ofd(ofd_text)
    assert parsed_ofd2.invoice_no == "26312000000088889999"
    assert parsed_ofd2.total_amount == Decimal("530.00")

    # 扫描件 PDF 无可选文本 → 触发 OCR_REQUIRED；注入自定义 OCR 适配器后可成功解析
    blank_pdf = _build_minimal_pdf("")
    with pytest.raises(Exception) as exc_info:
        parse_invoice_pdf(blank_pdf, "scan.pdf")
    assert "OCR_REQUIRED" in str(getattr(exc_info.value, "error_code", ""))

    class _FakeOcr:
        name = "fake_ocr"
        description = "测试 OCR 适配器"

        def extract(self, data: bytes, file_name: str) -> OcrParsedResult:
            return OcrParsedResult(
                text=(
                    "电子发票（增值税专用发票）\n"
                    "发票号码：26312000000077776666\n"
                    "开票日期：2026-12-18\n"
                    "不含税金额：2000.00\n"
                    "合计税额：120.00\n"
                    "价税合计（小写）：2120.00\n"
                ),
                confidence=Decimal("0.98"),
                provider="fake_ocr",
            )

    prev = get_ocr_adapter()
    register_ocr_adapter(_FakeOcr())
    try:
        ocr_parsed = parse_invoice_pdf(blank_pdf, "scan.pdf")
        assert ocr_parsed.invoice_no == "26312000000077776666"
        assert ocr_parsed.raw_summary.get("ocr_used") is True
    finally:
        register_ocr_adapter(prev if prev else NoOpOcrInvoiceAdapter())

    # XXE 防护
    with pytest.raises(Exception) as xxe_exc:
        parse_invoice_xml(b"<!DOCTYPE foo [<!ENTITY x 'y'>]><EInvoice/>")
    assert "INVOICE_UNSAFE_XML" in str(getattr(xxe_exc.value, "error_code", ""))


async def test_invoice_upload_dedup_title_check_voucher_and_isolation(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id = await _setup_tenant_book(
        client,
        email_prefix="inv_gen",
        company_name="上海星辰科技有限公司",
        credit_code="91310115MA1K88001X",
        standard="ENTERPRISE",
        taxpayer_type="GENERAL",
    )

    xml_in = _build_xml_invoice(
        invoice_no="26312000000000000001",
        buyer_name="上海星辰科技有限公司",
        buyer_tax_no="91310115MA1K88001X",
        seller_name="苏州文具供应商有限公司",
        seller_tax_no="91320500MA99887766",
        goods_name="*办公用品*文具耗材",
        amount="1000.00",
        tax_amount="130.00",
        total_amount="1130.00",
    )
    xml_out = _build_xml_invoice(
        invoice_no="26312000000000000002",
        buyer_name="杭州云帆客户有限公司",
        buyer_tax_no="91330100MA11223344",
        seller_name="上海星辰科技有限公司",
        seller_tax_no="91310115MA1K88001X",
        goods_name="*技术服务*系统开发费",
        amount="10000.00",
        tax_rate="0.06",
        tax_amount="600.00",
        total_amount="10600.00",
    )
    xml_mismatch = _build_xml_invoice(
        invoice_no="26312000000000000003",
        buyer_name="别的公司名称有限公司",
        buyer_tax_no="91110105MA00000099",
        seller_name="第三方商贸有限公司",
        seller_tax_no="91440300MA88888888",
        amount="500.00",
        tax_amount="65.00",
        total_amount="565.00",
    )
    xml_red = _build_xml_invoice(
        invoice_no="26312000000000000004",
        buyer_name="杭州云帆客户有限公司",
        buyer_tax_no="91330100MA11223344",
        seller_name="上海星辰科技有限公司",
        seller_tax_no="91310115MA1K88001X",
        goods_name="*技术服务*红字冲回",
        amount="-1000.00",
        tax_rate="0.06",
        tax_amount="-60.00",
        total_amount="-1060.00",
    )

    # 批量上传 4 张（含正常进/销、抬头不符、红字）+ 1 张重复文件
    up = await client.post(
        f"/api/v1/books/{book_id}/invoices/upload",
        headers=headers,
        files=[
            ("files", ("in.xml", xml_in, "application/xml")),
            ("files", ("in_dup.xml", xml_in, "application/xml")),
            ("files", ("out.xml", xml_out, "application/xml")),
            ("files", ("mismatch.xml", xml_mismatch, "application/xml")),
            ("files", ("red.xml", xml_red, "application/xml")),
        ],
    )
    assert up.status_code == 200, up.text
    up_data = up.json()["data"]
    assert up_data["succeeded"] == 4
    assert up_data["failed"] == 1
    assert any(r["error_code"] == "DUPLICATE_INVOICE_FILE" for r in up_data["results"])

    # 同发票号不同内容亦防重
    xml_same_no = xml_in.replace(b"1000.00", b"1001.00").replace(b"1130.00", b"1131.00")
    dup_no_res = await client.post(
        f"/api/v1/books/{book_id}/invoices/upload",
        headers=headers,
        files=[("files", ("same_no.xml", xml_same_no, "application/xml"))],
    )
    assert dup_no_res.status_code == 200
    assert dup_no_res.json()["data"]["results"][0]["error_code"] == "DUPLICATE_INVOICE_NO"

    # 下载原件字节完全一致
    lst = await client.get(f"/api/v1/books/{book_id}/invoices", headers=headers)
    assert lst.status_code == 200
    items = lst.json()["data"]["items"]
    by_no = {it["invoice_no"]: it for it in items}
    inv_in_id = by_no["26312000000000000001"]["id"]
    inv_out_id = by_no["26312000000000000002"]["id"]
    inv_mis_id = by_no["26312000000000000003"]["id"]
    inv_red_id = by_no["26312000000000000004"]["id"]

    assert by_no["26312000000000000001"]["title_check_status"] == "PASS"
    assert by_no["26312000000000000001"]["suggested_account_code"] == "660202"
    assert by_no["26312000000000000002"]["direction"] == "OUTPUT"
    assert by_no["26312000000000000002"]["suggested_account_code"] == "6001"
    assert by_no["26312000000000000003"]["title_check_status"] == "MISMATCH"
    assert by_no["26312000000000000004"]["is_red_letter"] is True

    orig = await client.get(
        f"/api/v1/books/{book_id}/invoices/{inv_in_id}/original", headers=headers
    )
    assert orig.status_code == 200
    assert orig.content == xml_in

    # 批量生凭证（含幂等重放 + 抬头不符逐条失败隔离 + 一般纳税人拆进项税额 + 红字翻转）
    idem_key = f"inv-batch-{uuid.uuid4().hex}"
    gen_body = {
        "invoice_ids": [inv_in_id, inv_out_id, inv_mis_id, inv_red_id],
        "settlement_mode": "ACCRUAL",
        "auto_post": False,
        "auto_create_aux": True,
    }
    gen = await client.post(
        f"/api/v1/books/{book_id}/invoices/batch-generate-vouchers",
        headers={**headers, "Idempotency-Key": idem_key},
        json=gen_body,
    )
    assert gen.status_code == 200, gen.text
    gen_data = gen.json()["data"]
    assert gen_data["succeeded"] == 3
    assert gen_data["failed"] == 1
    assert any(r["error_code"] == "INVOICE_TITLE_MISMATCH" for r in gen_data["results"])

    # 幂等重放返回 X-Idempotent-Replayed: true
    replay = await client.post(
        f"/api/v1/books/{book_id}/invoices/batch-generate-vouchers",
        headers={**headers, "Idempotency-Key": idem_key},
        json=gen_body,
    )
    assert replay.status_code == 200
    assert replay.headers.get("X-Idempotent-Replayed") == "true"

    # 验证进项专票拆出了 22210101 进项税额 130.00 且源单追溯字段准确
    inv_in_detail = (
        await client.get(f"/api/v1/books/{book_id}/invoices/{inv_in_id}", headers=headers)
    ).json()["data"]
    voucher_id = inv_in_detail["voucher_id"]
    assert voucher_id is not None
    v_detail = (
        await client.get(f"/api/v1/books/{book_id}/vouchers/{voucher_id}", headers=headers)
    ).json()["data"]
    assert v_detail["source_type"] == "INVOICE"
    assert v_detail["source_id"] == inv_in_id
    assert v_detail["total_debit"] == "1130.00"
    assert v_detail["total_credit"] == "1130.00"
    codes = {ln["account_code"]: ln["debit_amount"] for ln in v_detail["lines"]}
    assert codes["22210101"] == "130.00"
    assert codes["660202"] == "1000.00"

    # 删除草稿凭证 → 自动回滚发票状态为 PENDING
    del_v = await client.delete(f"/api/v1/books/{book_id}/vouchers/{voucher_id}", headers=headers)
    assert del_v.status_code == 200
    after_inv = (
        await client.get(f"/api/v1/books/{book_id}/invoices/{inv_in_id}", headers=headers)
    ).json()["data"]
    assert after_inv["status"] == "PENDING"
    assert after_inv["voucher_id"] is None

    # INVOICE 锁账阻断上传与生凭证
    lock = await client.post(
        f"/api/v1/books/{book_id}/locks",
        headers=headers,
        json={"module": "INVOICE", "lock_period": "2026-12", "reason": "已完成报税"},
    )
    assert lock.status_code == 201
    gen_locked = await client.post(
        f"/api/v1/books/{book_id}/invoices/batch-generate-vouchers",
        headers=headers,
        json={"invoice_ids": [inv_in_id]},
    )
    assert gen_locked.status_code == 200
    assert gen_locked.json()["data"]["results"][0]["error_code"] == "TRANSACTION_LOCKED"

    # 跨租户隔离检查
    other_headers, _, _ = await _setup_tenant_book(
        client,
        email_prefix="inv_other",
        company_name="另一家企业有限公司",
        credit_code="91310115MA9999999X",
    )
    cross = await client.get(
        f"/api/v1/books/{book_id}/invoices/{inv_in_id}", headers=other_headers
    )
    assert cross.status_code == 404

    # FREE 套餐 FeatureGuard 拦截
    await db.execute(
        update(Tenant).where(Tenant.id == uuid.UUID(tenant_id)).values(plan="FREE")
    )
    await db.flush()
    blocked = await client.get(f"/api/v1/books/{book_id}/invoices", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "FEATURE_NOT_AVAILABLE"


async def test_small_scale_invoice_no_input_vat_deduction(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _ = api_db_client
    headers, book_id, _ = await _setup_tenant_book(
        client,
        email_prefix="inv_small",
        company_name="上海小微咨询有限公司",
        credit_code="91310115MA1K77777X",
        standard="SMALL_ENTERPRISE",
        taxpayer_type="SMALL_SCALE",
    )
    xml_in = _build_xml_invoice(
        invoice_no="26312000000099990001",
        buyer_name="上海小微咨询有限公司",
        buyer_tax_no="91310115MA1K77777X",
        seller_name="办公供应商",
        seller_tax_no="91320500MA12345678",
        amount="1000.00",
        tax_amount="130.00",
        total_amount="1130.00",
    )
    xml_out = _build_xml_invoice(
        invoice_no="26312000000099990002",
        buyer_name="大客户有限公司",
        buyer_tax_no="91330100MA88887777",
        seller_name="上海小微咨询有限公司",
        seller_tax_no="91310115MA1K77777X",
        invoice_type="电子发票（普通发票）",
        amount="10000.00",
        tax_rate="0.01",
        tax_amount="100.00",
        total_amount="10100.00",
    )
    await client.post(
        f"/api/v1/books/{book_id}/invoices/upload",
        headers=headers,
        files=[
            ("files", ("in.xml", xml_in, "application/xml")),
            ("files", ("out.xml", xml_out, "application/xml")),
        ],
    )
    items = (await client.get(f"/api/v1/books/{book_id}/invoices", headers=headers)).json()["data"][
        "items"
    ]
    by_no = {it["invoice_no"]: it["id"] for it in items}
    gen = await client.post(
        f"/api/v1/books/{book_id}/invoices/batch-generate-vouchers",
        headers=headers,
        json={"invoice_ids": list(by_no.values()), "auto_post": True},
    )
    assert gen.status_code == 200
    assert gen.json()["data"]["succeeded"] == 2

    # 小规模进项专票不得抵扣进项税，1130.00 全额计入 560202
    in_det = (
        await client.get(
            f"/api/v1/books/{book_id}/invoices/{by_no['26312000000099990001']}", headers=headers
        )
    ).json()["data"]
    v_in = (
        await client.get(
            f"/api/v1/books/{book_id}/vouchers/{in_det['voucher_id']}", headers=headers
        )
    ).json()["data"]
    in_codes = {ln["account_code"]: ln["debit_amount"] for ln in v_in["lines"]}
    assert "22210101" not in in_codes
    assert in_codes["560202"] == "1130.00"

    # 小规模销项税额计入 222115 简易计税
    out_det = (
        await client.get(
            f"/api/v1/books/{book_id}/invoices/{by_no['26312000000099990002']}", headers=headers
        )
    ).json()["data"]
    v_out = (
        await client.get(
            f"/api/v1/books/{book_id}/vouchers/{out_det['voucher_id']}", headers=headers
        )
    ).json()["data"]
    out_codes = {ln["account_code"]: ln["credit_amount"] for ln in v_out["lines"]}
    assert out_codes["222115"] == "100.00"
    assert out_codes["5001"] == "10000.00"


async def test_invoice_validation_float_cross_book_aux_and_auto_post_rbac(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id = await _setup_tenant_book(
        client,
        email_prefix="inv_guard",
        company_name="上海校验科技公司",
        credit_code="91310115MA1K66001X",
        standard="SMALL_ENTERPRISE",
        taxpayer_type="GENERAL",
    )
    other_headers, other_book_id, _ = await _setup_tenant_book(
        client,
        email_prefix="inv_guard_other",
        company_name="上海对照科技公司",
        credit_code="91310115MA1K66002X",
    )
    other_aux = (
        await client.post(
            f"/api/v1/books/{other_book_id}/aux-items",
            headers=other_headers,
            json={"aux_type": "CUSTOMER", "code": "C999", "name": "跨账套客户"},
        )
    )
    assert other_aux.status_code == 201, other_aux.text
    other_aux_id = other_aux.json()["data"]["id"]

    # JSON float 必须被拒绝（422）
    bad_float = await client.post(
        f"/api/v1/books/{book_id}/invoices/manual",
        headers=headers,
        json={
            "direction": "INPUT",
            "invoice_no": "26312000000088000001",
            "issue_date": "2026-12-10",
            "buyer_name": "上海校验科技公司",
            "buyer_tax_no": "91310115MA1K66001X",
            "seller_name": "供应商甲",
            "seller_tax_no": "91320500MA00001111",
            "amount_excl_tax": 100.5,
            "tax_amount": "0.00",
        },
    )
    assert bad_float.status_code == 422

    # 创建时拒绝跨账套 aux_item_id
    cross_create = await client.post(
        f"/api/v1/books/{book_id}/invoices/manual",
        headers=headers,
        json={
            "direction": "INPUT",
            "invoice_no": "26312000000088000002",
            "issue_date": "2026-12-10",
            "buyer_name": "上海校验科技公司",
            "buyer_tax_no": "91310115MA1K66001X",
            "seller_name": "供应商甲",
            "seller_tax_no": "91320500MA00001111",
            "amount_excl_tax": "100.00",
            "tax_amount": "0.00",
            "aux_type": "CUSTOMER",
            "aux_item_id": other_aux_id,
        },
    )
    assert cross_create.status_code == 422
    assert cross_create.json()["code"] == "INVALID_AUX_ITEM"

    # 正常手工创建后再更新，同样拒绝跨账套 aux_item_id
    ok_inv = await client.post(
        f"/api/v1/books/{book_id}/invoices/manual",
        headers=headers,
        json={
            "direction": "INPUT",
            "invoice_no": "26312000000088000003",
            "issue_date": "2026-12-10",
            "buyer_name": "上海校验科技公司",
            "buyer_tax_no": "91310115MA1K66001X",
            "seller_name": "供应商甲",
            "seller_tax_no": "91320500MA00001111",
            "amount_excl_tax": "200.00",
            "tax_amount": "0.00",
        },
    )
    assert ok_inv.status_code == 201, ok_inv.text
    inv_id = ok_inv.json()["data"]["id"]

    cross_put = await client.put(
        f"/api/v1/books/{book_id}/invoices/{inv_id}",
        headers=headers,
        json={"aux_type": "CUSTOMER", "aux_item_id": other_aux_id},
    )
    assert cross_put.status_code == 422
    assert cross_put.json()["code"] == "INVALID_AUX_ITEM"

    # ACCOUNTANT 角色调用 auto_post=True 必须返回 403
    with bypass_scope():
        await db.execute(
            update(TenantMember)
            .where(TenantMember.tenant_id == uuid.UUID(tenant_id))
            .values(role="ACCOUNTANT")
        )
    await db.flush()

    forbidden = await client.post(
        f"/api/v1/books/{book_id}/invoices/batch-generate-vouchers",
        headers=headers,
        json={"invoice_ids": [inv_id], "auto_post": True},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "ROLE_FORBIDDEN"
