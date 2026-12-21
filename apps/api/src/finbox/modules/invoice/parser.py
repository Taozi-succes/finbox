"""数电票 XML / OFD / PDF 解析器与抬头税号核验引擎（全 Decimal 零浮点）。"""

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from finbox.core.money import ZERO_MONEY, to_money, to_quantity, to_rate
from finbox.core.responses import ValidationAppError
from finbox.models.book import Book
from finbox.models.invoice import (
    InvoiceDirection,
    InvoiceFileFormat,
    InvoiceTitleCheckStatus,
    InvoiceType,
)
from finbox.modules.invoice.adapters import get_ocr_adapter

MAX_INVOICE_FILE_BYTES = 20 * 1024 * 1024
MAX_OFD_ENTRIES = 100
MAX_OFD_UNCOMPRESSED_BYTES = 20 * 1024 * 1024

_XXE_PATTERN = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"[\s\u3000]+")
_DATE_RE = re.compile(r"(\d{4})\s*[-年/.]\s*(\d{1,2})\s*[-月/.]\s*(\d{1,2})\s*日?")
_NUMBER_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_PERCENT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*%")
_TAX_NO_RE = re.compile(r"[0-9A-Z]{15,20}")


@dataclass(slots=True)
class ParsedInvoiceLine:
    line_no: int
    goods_name: str
    specification: str = ""
    unit: str = ""
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal = ZERO_MONEY
    tax_rate: Decimal | None = None
    tax_amount: Decimal = ZERO_MONEY


@dataclass(slots=True)
class ParsedInvoiceData:
    file_format: str
    invoice_no: str
    invoice_code: str
    issue_date: date
    invoice_type: str
    buyer_name: str
    buyer_tax_no: str
    seller_name: str
    seller_tax_no: str
    amount_excl_tax: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    tax_rate: Decimal | None = None
    is_red_letter: bool = False
    remark: str = ""
    items: list[ParsedInvoiceLine] = field(default_factory=list)
    raw_summary: dict[str, Any] = field(default_factory=dict)


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return _WHITESPACE_RE.sub(" ", value).strip()


def _normalize_company_name(name: str) -> str:
    return (
        name.replace("（", "(")
        .replace("）", ")")
        .replace(" ", "")
        .replace("\u3000", "")
        .strip()
        .upper()
    )


def _normalize_tax_no(tax_no: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", (tax_no or "").upper())


def _parse_decimal(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    cleaned = raw.strip().replace(",", "").replace("¥", "").replace("￥", "").replace("元", "")
    if not cleaned:
        return None
    if cleaned in ("*", "***", "-", "--", "免税", "不征税"):
        return None
    match = _NUMBER_RE.search(cleaned)
    if not match:
        return None
    try:
        return Decimal(match.group(0).replace(",", ""))
    except InvalidOperation:
        return None


def _parse_tax_rate(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned in ("*", "***", "免税", "不征税"):
        return Decimal("0.000000") if cleaned in ("免税", "不征税") else None
    pct = _PERCENT_RE.search(cleaned)
    if pct:
        try:
            return to_rate(Decimal(pct.group(1)) / Decimal("100"))
        except InvalidOperation:
            return None
    val = _parse_decimal(cleaned)
    if val is None:
        return None
    if val > Decimal("1"):
        return to_rate(val / Decimal("100"))
    return to_rate(val)


def _parse_date_str(raw: str | None) -> date | None:
    if not raw:
        return None
    match = _DATE_RE.search(raw)
    if not match:
        compact = re.search(r"\b(\d{4})(\d{2})(\d{2})\b", raw)
        if not compact:
            return None
        year, month, day = int(compact.group(1)), int(compact.group(2)), int(compact.group(3))
    else:
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _classify_invoice_type(raw_type: str, invoice_no: str) -> str:
    txt = (raw_type or "").lower()
    is_digital = len(invoice_no) >= 18 or "电子发票" in txt or "数电" in txt or "digital" in txt
    is_special = "专用" in txt or "专票" in txt or "special" in txt or txt in ("01", "81", "31")
    if is_digital:
        return InvoiceType.DIGITAL_SPECIAL.value if is_special else InvoiceType.DIGITAL_NORMAL.value
    return InvoiceType.VAT_SPECIAL.value if is_special else InvoiceType.VAT_NORMAL.value


def _reconcile_amounts(
    amount_excl_tax: Decimal | None,
    tax_amount: Decimal | None,
    total_amount: Decimal | None,
    items: list[ParsedInvoiceLine],
) -> tuple[Decimal, Decimal, Decimal]:
    if amount_excl_tax is None and items:
        amount_excl_tax = sum((ln.amount for ln in items), ZERO_MONEY)
    if tax_amount is None and items:
        tax_amount = sum((ln.tax_amount for ln in items), ZERO_MONEY)

    if total_amount is None and amount_excl_tax is not None and tax_amount is not None:
        total_amount = amount_excl_tax + tax_amount
    elif amount_excl_tax is None and total_amount is not None and tax_amount is not None:
        amount_excl_tax = total_amount - tax_amount
    elif tax_amount is None and total_amount is not None and amount_excl_tax is not None:
        tax_amount = total_amount - amount_excl_tax

    if amount_excl_tax is None and tax_amount is None and total_amount is not None:
        amount_excl_tax = total_amount
        tax_amount = ZERO_MONEY

    if amount_excl_tax is None or tax_amount is None or total_amount is None:
        raise ValidationAppError(
            "未能完整提取发票金额、税额或价税合计，请检查原件格式或改用手工录入",
            error_code="INVOICE_PARSE_FAILED",
        )

    amt = to_money(amount_excl_tax)
    tax = to_money(tax_amount)
    total = to_money(total_amount)
    if amt + tax != total:
        raise ValidationAppError(
            f"发票价税勾稽校验失败：不含税金额 {amt} + 税额 {tax} ≠ 价税合计 {total}",
            error_code="INVOICE_AMOUNT_MISMATCH",
        )
    return amt, tax, total


def _safe_parse_xml_root(data: bytes) -> ET.Element:
    if _XXE_PATTERN.search(data):
        raise ValidationAppError(
            "XML 包含不安全的 DTD/ENTITY 声明，已拒绝解析",
            error_code="INVOICE_UNSAFE_XML",
        )
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValidationAppError("无法识别 XML 文件编码", error_code="INVOICE_PARSE_FAILED")
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValidationAppError(
            f"XML 结构解析失败：{exc}",
            error_code="INVOICE_PARSE_FAILED",
        ) from exc


def _first_text(node: ET.Element, *names: str) -> str:
    lower_set = {n.lower() for n in names}
    for elem in node.iter():
        if _strip_ns(elem.tag).lower() in lower_set and elem.text:
            val = _clean_text(elem.text)
            if val:
                return val
    return ""


def _find_child(node: ET.Element, *names: str) -> ET.Element | None:
    lower_set = {n.lower() for n in names}
    for elem in node.iter():
        if _strip_ns(elem.tag).lower() in lower_set:
            return elem
    return None


def _parse_xml_element(root: ET.Element, file_format: str) -> ParsedInvoiceData:
    found_sup = _find_child(root, "TaxSupervisionInfo", "SupervisionInfo")
    supervision = found_sup if found_sup is not None else root
    found_hdr = _find_child(root, "Header", "EIid")
    header = found_hdr if found_hdr is not None else root
    seller_node = _find_child(root, "SellerInformation", "Seller", "XfInfo")
    buyer_node = _find_child(root, "BuyerInformation", "Buyer", "GfInfo")
    found_basic = _find_child(root, "BasicInformation", "BasicInfo", "SummaryInfo")
    basic_node = found_basic if found_basic is not None else root

    invoice_no = _first_text(
        supervision, "InvoiceNumber", "Fphm", "InvoiceNo", "EIid", "发票号码"
    ) or _first_text(root, "InvoiceNumber", "Fphm", "InvoiceNo", "发票号码")
    if not invoice_no:
        raise ValidationAppError(
            "XML 中未找到发票号码（InvoiceNumber / Fphm）",
            error_code="INVOICE_PARSE_FAILED",
        )
    invoice_code = _first_text(
        supervision, "InvoiceCode", "Fpdm", "发票代码"
    ) or _first_text(root, "InvoiceCode", "Fpdm", "发票代码")

    issue_raw = _first_text(
        supervision, "IssueTime", "IssueDate", "Kprq", "开票日期"
    ) or _first_text(root, "IssueTime", "IssueDate", "Kprq", "开票日期")
    issue_date = _parse_date_str(issue_raw)
    if issue_date is None:
        raise ValidationAppError(
            f"XML 中开票日期无法识别：{issue_raw or '缺失'}",
            error_code="INVOICE_PARSE_FAILED",
        )

    type_raw = _first_text(
        header,
        "GeneralOrSpecialVATLabelName",
        "GeneralOrSpecialVAT",
        "InvoiceType",
        "Fplx",
        "发票类型",
    ) or _first_text(
        root,
        "InherentLabelName",
        "GeneralOrSpecialVATLabelName",
        "EInvoiceType",
        "InvoiceType",
        "Fplx",
        "发票类型",
    )
    invoice_type = _classify_invoice_type(type_raw, invoice_no)

    if seller_node is not None:
        seller_name = _first_text(seller_node, "SellerName", "Name", "XsfMc", "销方名称")
        seller_tax_no = _first_text(
            seller_node, "SellerIdNum", "SellerTaxNo", "TaxNo", "XsfNsrsbh", "销方税号"
        )
    else:
        seller_name = _first_text(root, "SellerName", "XsfMc", "销方名称")
        seller_tax_no = _first_text(root, "SellerIdNum", "SellerTaxNo", "XsfNsrsbh", "销方税号")

    if buyer_node is not None:
        buyer_name = _first_text(buyer_node, "BuyerName", "Name", "GmfMc", "购方名称")
        buyer_tax_no = _first_text(
            buyer_node, "BuyerIdNum", "BuyerTaxNo", "TaxNo", "GmfNsrsbh", "购方税号"
        )
    else:
        buyer_name = _first_text(root, "BuyerName", "GmfMc", "购方名称")
        buyer_tax_no = _first_text(root, "BuyerIdNum", "BuyerTaxNo", "GmfNsrsbh", "购方税号")

    item_tags = {"issuiteminformation", "item", "invoiceitem", "goods", "fpmx", "明细"}
    items: list[ParsedInvoiceLine] = []
    idx = 0
    for elem in root.iter():
        if _strip_ns(elem.tag).lower() not in item_tags:
            continue
        goods_name = _first_text(
            elem, "ItemName", "GoodsName", "Hwxmmc", "SpMc", "Name", "货物或应税劳务名称"
        )
        amt_raw = _first_text(elem, "Amount", "Je", "Xmje", "金额")
        tax_raw = _first_text(elem, "ComTaxAm", "TaxAmount", "Se", "税额")
        if not goods_name and not amt_raw:
            continue
        idx += 1
        qty_val = _parse_decimal(_first_text(elem, "Quantity", "Sl", "数量"))
        price_val = _parse_decimal(_first_text(elem, "UnPrice", "UnitPrice", "Dj", "单价"))
        rate_val = _parse_tax_rate(_first_text(elem, "TaxRate", "Slv", "税率"))
        amt_val = _parse_decimal(amt_raw) or ZERO_MONEY
        tax_val = _parse_decimal(tax_raw) or ZERO_MONEY
        items.append(
            ParsedInvoiceLine(
                line_no=idx,
                goods_name=goods_name or "货物或应税劳务",
                specification=_first_text(elem, "SpecMod", "Specification", "Ggxh", "规格型号"),
                unit=_first_text(elem, "MeaUnits", "Unit", "Dw", "单位"),
                quantity=to_quantity(qty_val) if qty_val is not None else None,
                unit_price=to_rate(price_val) if price_val is not None else None,
                amount=to_money(amt_val),
                tax_rate=rate_val,
                tax_amount=to_money(tax_val),
            )
        )

    amt_total = _parse_decimal(
        _first_text(
            basic_node,
            "TotalAmWithoutTax",
            "AmountExclTax",
            "Hjje",
            "Amount",
            "合计金额",
        )
    )
    tax_total = _parse_decimal(
        _first_text(basic_node, "TotalTaxAm", "TaxAmount", "Hjse", "合计税额")
    )
    grand_total = _parse_decimal(
        _first_text(
            basic_node,
            "TotalTax-includedAmount",
            "TotalTaxIncludedAmount",
            "TotalAmount",
            "Jshj",
            "价税合计",
        )
    )
    amt, tax, total = _reconcile_amounts(amt_total, tax_total, grand_total, items)
    remark = _first_text(basic_node, "Remark", "Bz", "备注")
    is_red = total < ZERO_MONEY or "红字" in remark or "红字" in type_raw
    first_rate = next((ln.tax_rate for ln in items if ln.tax_rate is not None), None)
    if first_rate is None and amt != ZERO_MONEY and tax != ZERO_MONEY:
        first_rate = to_rate(abs(tax / amt))

    return ParsedInvoiceData(
        file_format=file_format,
        invoice_no=invoice_no[:32],
        invoice_code=invoice_code[:32],
        issue_date=issue_date,
        invoice_type=invoice_type,
        buyer_name=buyer_name[:255],
        buyer_tax_no=_normalize_tax_no(buyer_tax_no)[:32],
        seller_name=seller_name[:255],
        seller_tax_no=_normalize_tax_no(seller_tax_no)[:32],
        amount_excl_tax=amt,
        tax_amount=tax,
        total_amount=total,
        tax_rate=first_rate,
        is_red_letter=is_red,
        remark=remark[:500],
        items=items,
        raw_summary={"parser": "xml", "source_tag": _strip_ns(root.tag), "item_count": len(items)},
    )


def parse_invoice_xml(data: bytes) -> ParsedInvoiceData:
    root = _safe_parse_xml_root(data)
    return _parse_xml_element(root, InvoiceFileFormat.XML.value)


def _extract_labeled_value(text: str, patterns: tuple[str, ...]) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            val = _clean_text(match.group(1))
            if val:
                return val
    return ""


def _parse_invoice_text(
    text: str,
    file_format: str,
    extra_meta: dict[str, Any] | None = None,
) -> ParsedInvoiceData:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    flat = re.sub(r"[ \t\u3000]+", " ", normalized)

    invoice_no = _extract_labeled_value(
        flat,
        (
            r"发票号码[：:\s]*([0-9]{8,24})",
            r"Invoice\s*No\.?[：:\s]*([0-9]{8,24})",
        ),
    )
    if not invoice_no:
        long_no = re.search(r"\b(2[0-9]{19})\b", flat)
        if long_no:
            invoice_no = long_no.group(1)
    if not invoice_no:
        raise ValidationAppError(
            "未能从文档文本中识别发票号码",
            error_code="INVOICE_PARSE_FAILED",
        )

    invoice_code = _extract_labeled_value(
        flat,
        (r"发票代码[：:\s]*([0-9]{10,12})",),
    )

    date_raw = _extract_labeled_value(
        flat,
        (
            r"开票日期[：:\s]*(\d{4}\s*[-年/.]\s*\d{1,2}\s*[-月/.]\s*\d{1,2}\s*日?)",
            r"(\d{4}年\d{1,2}月\d{1,2}日)",
        ),
    )
    issue_date = _parse_date_str(date_raw)
    if issue_date is None:
        raise ValidationAppError(
            "未能从文档文本中识别开票日期",
            error_code="INVOICE_PARSE_FAILED",
        )

    type_hint = ""
    if "专用发票" in flat:
        is_dig = "电子发票" in flat or len(invoice_no) >= 18
        type_hint = "电子发票专用发票" if is_dig else "专用发票"
    elif "普通发票" in flat:
        is_dig = "电子发票" in flat or len(invoice_no) >= 18
        type_hint = "电子发票普通发票" if is_dig else "普通发票"
    invoice_type = _classify_invoice_type(type_hint, invoice_no)

    buyer_name = _extract_labeled_value(
        flat,
        (
            r"购买方(?:信息)?\s*名\s*称[：:\s]*([^\n]+?)(?:\s+统一社会信用代码|\s+纳税人识别号|\n|$)",
            r"购方名称[：:\s]*([^\n]+)",
        ),
    )
    seller_name = _extract_labeled_value(
        flat,
        (
            r"销售方(?:信息)?\s*名\s*称[：:\s]*([^\n]+?)(?:\s+统一社会信用代码|\s+纳税人识别号|\n|$)",
            r"销方名称[：:\s]*([^\n]+)",
        ),
    )
    if not buyer_name or not seller_name:
        names = re.findall(
            r"名\s*称[：:\s]*([^\n\s]+(?:有限公司|股份公司|事务所|中心|店|厂)?)", flat
        )
        if not buyer_name and len(names) >= 1:
            buyer_name = _clean_text(names[0])
        if not seller_name and len(names) >= 2:
            seller_name = _clean_text(names[1])

    buyer_tax_no = _extract_labeled_value(
        flat,
        (
            r"购(?:买)?方[^。\n]{0,40}(?:统一社会信用代码|纳税人识别号)[/／纳税人识别号]*[：:\s]*([0-9A-Z]{15,20})",
        ),
    )
    seller_tax_no = _extract_labeled_value(
        flat,
        (
            r"销(?:售)?方[^。\n]{0,40}(?:统一社会信用代码|纳税人识别号)[/／纳税人识别号]*[：:\s]*([0-9A-Z]{15,20})",
        ),
    )
    if not buyer_tax_no or not seller_tax_no:
        all_tax_nos = re.findall(
            r"(?:统一社会信用代码|纳税人识别号)[^0-9A-Z]{0,12}([0-9A-Z]{15,20})", flat
        )
        if not all_tax_nos:
            all_tax_nos = [m for m in _TAX_NO_RE.findall(flat) if m != invoice_no]
        if not buyer_tax_no and len(all_tax_nos) >= 1:
            buyer_tax_no = all_tax_nos[0]
        if not seller_tax_no and len(all_tax_nos) >= 2:
            seller_tax_no = all_tax_nos[1]

    amt_raw = _extract_labeled_value(
        flat,
        (
            r"不含税金额[：:\s]*[¥￥]?\s*(-?[\d,]+\.\d{2})",
            r"合\s*计(?:\s*金额)?[：:\s]*[¥￥]?\s*(-?[\d,]+\.\d{2})",
        ),
    )
    tax_raw = _extract_labeled_value(
        flat,
        (
            r"合计税额[：:\s]*[¥￥]?\s*(-?[\d,]+\.\d{2})",
            r"税\s*额[：:\s]*[¥￥]?\s*(-?[\d,]+\.\d{2})",
        ),
    )
    total_raw = _extract_labeled_value(
        flat,
        (
            r"价税合计[^0-9\-¥￥]{0,20}[（(]?小\s*写[）)]?[：:\s]*[¥￥]?\s*(-?[\d,]+\.\d{2})",
            r"（小写）[：:\s]*[¥￥]?\s*(-?[\d,]+\.\d{2})",
            r"\(小写\)[：:\s]*[¥￥]?\s*(-?[\d,]+\.\d{2})",
            r"价税合计[：:\s]*[¥￥]?\s*(-?[\d,]+\.\d{2})",
        ),
    )
    # 处理“合计 ¥1000.00 ¥60.00”双列格式
    if not tax_raw:
        pair = re.search(
            r"合\s*计[：:\s]*[¥￥]\s*(-?[\d,]+\.\d{2})\s+[¥￥]\s*(-?[\d,]+\.\d{2})",
            flat,
        )
        if pair:
            amt_raw = amt_raw or pair.group(1)
            tax_raw = pair.group(2)

    amt_dec = _parse_decimal(amt_raw)
    tax_dec = _parse_decimal(tax_raw)
    total_dec = _parse_decimal(total_raw)
    amt, tax, total = _reconcile_amounts(amt_dec, tax_dec, total_dec, [])

    goods_name = _extract_labeled_value(
        flat,
        (
            r"(?:项目名称|货物或应税劳务)[：:\s]*(\*[^*\n]+\*[^\n\s]+)",
            r"(\*[^*\n]{2,20}\*[^\n\s¥￥]{1,60})",
        ),
    )
    rate_raw = _extract_labeled_value(flat, (r"税\s*率[：:\s]*(\d+(?:\.\d+)?%)",))
    tax_rate = _parse_tax_rate(rate_raw)
    if tax_rate is None and amt != ZERO_MONEY and tax != ZERO_MONEY:
        tax_rate = to_rate(abs(tax / amt))

    items = [
        ParsedInvoiceLine(
            line_no=1,
            goods_name=goods_name[:255] if goods_name else "电子发票明细",
            amount=amt,
            tax_rate=tax_rate,
            tax_amount=tax,
        )
    ]
    is_red = total < ZERO_MONEY or "红字" in flat
    meta: dict[str, Any] = {"parser": "text", "text_length": len(flat)}
    if extra_meta:
        meta.update(extra_meta)

    return ParsedInvoiceData(
        file_format=file_format,
        invoice_no=invoice_no[:32],
        invoice_code=invoice_code[:32],
        issue_date=issue_date,
        invoice_type=invoice_type,
        buyer_name=buyer_name[:255],
        buyer_tax_no=_normalize_tax_no(buyer_tax_no)[:32],
        seller_name=seller_name[:255],
        seller_tax_no=_normalize_tax_no(seller_tax_no)[:32],
        amount_excl_tax=amt,
        tax_amount=tax,
        total_amount=total,
        tax_rate=tax_rate,
        is_red_letter=is_red,
        items=items,
        raw_summary=meta,
    )


def parse_invoice_ofd(data: bytes) -> ParsedInvoiceData:
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise ValidationAppError(
            "OFD 文件结构非法（非有效 ZIP 容器）", error_code="INVOICE_PARSE_FAILED"
        )
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_OFD_ENTRIES:
            raise ValidationAppError(
                "OFD 内嵌文件数超限，已拒绝解析", error_code="INVOICE_UNSAFE_OFD"
            )
        total_size = sum(info.file_size for info in infos)
        if total_size > MAX_OFD_UNCOMPRESSED_BYTES:
            raise ValidationAppError(
                "OFD 解压总大小超过 20 MB 上限，已拒绝解析",
                error_code="INVOICE_UNSAFE_OFD",
            )

        # 优先提取内嵌数电票 XML
        xml_candidates = sorted(
            (info.filename for info in infos if info.filename.lower().endswith(".xml")),
            key=lambda name: (
                0 if "attach" in name.lower() else 1,
                0 if ("invoice" in name.lower() or "einvoice" in name.lower()) else 1,
                name,
            ),
        )
        for name in xml_candidates:
            if name.lower().endswith("ofd.xml"):
                continue
            raw_xml = zf.read(name)
            try:
                root = _safe_parse_xml_root(raw_xml)
            except ValidationAppError:
                continue
            root_tag = _strip_ns(root.tag).lower()
            if root_tag in ("einvoice", "invoice", "vat_invoice", "root") and _first_text(
                root, "InvoiceNumber", "Fphm", "InvoiceNo", "发票号码"
            ):
                parsed = _parse_xml_element(root, InvoiceFileFormat.OFD.value)
                parsed.raw_summary["ofd_source"] = name
                return parsed

        # 兜底提取 OFD.xml CustomData 及页面 Content.xml <TextCode> 文本
        text_chunks: list[str] = []
        for info in infos:
            lname = info.filename.lower()
            if lname.endswith("ofd.xml"):
                try:
                    root = _safe_parse_xml_root(zf.read(info.filename))
                    for elem in root.iter():
                        tag = _strip_ns(elem.tag).lower()
                        if tag in ("customdata", "data"):
                            key = elem.attrib.get("Name") or elem.attrib.get("name") or ""
                            val = _clean_text(elem.text)
                            if val:
                                text_chunks.append(f"{key}: {val}" if key else val)
                except ValidationAppError:
                    continue
            elif lname.endswith("content.xml"):
                try:
                    root = _safe_parse_xml_root(zf.read(info.filename))
                    for elem in root.iter():
                        if _strip_ns(elem.tag).lower() == "textcode" and elem.text:
                            text_chunks.append(elem.text.strip())
                except ValidationAppError:
                    continue

        combined = "\n".join(chunk for chunk in text_chunks if chunk)
        if not combined.strip():
            raise ValidationAppError(
                "OFD 文件中未找到内嵌数电票 XML 或可读文本层",
                error_code="INVOICE_PARSE_FAILED",
            )
        return _parse_invoice_text(
            combined,
            InvoiceFileFormat.OFD.value,
            extra_meta={"ofd_source": "text_layer"},
        )


def parse_invoice_pdf(data: bytes, file_name: str = "invoice.pdf") -> ParsedInvoiceData:
    if not data.startswith(b"%PDF"):
        raise ValidationAppError("PDF 文件头非法", error_code="INVOICE_PARSE_FAILED")
    try:
        reader = PdfReader(io.BytesIO(data))
        pages_text = [page.extract_text() or "" for page in reader.pages]
        combined = "\n".join(pages_text).strip()
    except Exception as exc:
        raise ValidationAppError(
            f"PDF 文本提取失败：{type(exc).__name__}",
            error_code="INVOICE_PARSE_FAILED",
        ) from exc

    extra_meta: dict[str, Any] = {"pdf_pages": len(reader.pages), "ocr_used": False}
    if len(combined) < 15:
        ocr_adapter = get_ocr_adapter()
        ocr_result = ocr_adapter.extract(data, file_name)
        if ocr_result is None or not ocr_result.text.strip():
            raise ValidationAppError(
                "该 PDF 为扫描件或无可选文本层，当前未接入外部 OCR 引擎；"
                "请上传 XML/OFD 原件、配置 OCR 适配器或改用手工录票",
                error_code="OCR_REQUIRED",
            )
        combined = ocr_result.text
        extra_meta["ocr_used"] = True
        extra_meta["ocr_provider"] = ocr_result.provider
        extra_meta["ocr_confidence"] = str(ocr_result.confidence)

    return _parse_invoice_text(combined, InvoiceFileFormat.PDF.value, extra_meta=extra_meta)


def parse_invoice_file(file_name: str, data: bytes) -> ParsedInvoiceData:
    if not data:
        raise ValidationAppError("上传文件为空", error_code="INVOICE_EMPTY_FILE")
    if len(data) > MAX_INVOICE_FILE_BYTES:
        raise ValidationAppError(
            "单个发票文件不能超过 20 MB",
            error_code="INVOICE_FILE_TOO_LARGE",
        )

    ext = Path(file_name or "").suffix.lower()
    if ext == ".xml" or (
        ext not in (".pdf", ".ofd") and data.lstrip().startswith((b"<?xml", b"<"))
    ):
        return parse_invoice_xml(data)
    if ext == ".ofd" or (ext != ".pdf" and data.startswith(b"PK\x03\x04")):
        return parse_invoice_ofd(data)
    if ext == ".pdf" or data.startswith(b"%PDF"):
        return parse_invoice_pdf(data, file_name=file_name)

    raise ValidationAppError(
        f"不支持的数电票文件格式：{ext or '未知'}（仅支持 XML / PDF / OFD）",
        error_code="UNSUPPORTED_INVOICE_FORMAT",
    )


def verify_invoice_title(
    book: Book,
    *,
    buyer_name: str,
    buyer_tax_no: str,
    seller_name: str,
    seller_tax_no: str,
    direction_hint: str = "AUTO",
) -> tuple[str, str, str]:
    """根据当前账套企业名称与税号核验发票抬头，返回 (direction, status, message)。"""
    book_name_norm = _normalize_company_name(book.name)
    book_tax_norm = _normalize_tax_no(book.credit_code)
    b_name = _normalize_company_name(buyer_name)
    b_tax = _normalize_tax_no(buyer_tax_no)
    s_name = _normalize_company_name(seller_name)
    s_tax = _normalize_tax_no(seller_tax_no)

    buyer_tax_match = bool(b_tax and b_tax == book_tax_norm)
    seller_tax_match = bool(s_tax and s_tax == book_tax_norm)
    buyer_name_match = bool(b_name and b_name == book_name_norm)
    seller_name_match = bool(s_name and s_name == book_name_norm)

    if direction_hint in (InvoiceDirection.INPUT.value, InvoiceDirection.OUTPUT.value):
        direction = direction_hint
    elif seller_tax_match or (seller_name_match and not buyer_tax_match):
        direction = InvoiceDirection.OUTPUT.value
    elif buyer_tax_match or buyer_name_match:
        direction = InvoiceDirection.INPUT.value
    else:
        direction = InvoiceDirection.INPUT.value

    if direction == InvoiceDirection.INPUT.value:
        target_name_label = "购买方"
        tax_match, name_match = buyer_tax_match, buyer_name_match
        actual_name, actual_tax = buyer_name, buyer_tax_no
    else:
        target_name_label = "销售方"
        tax_match, name_match = seller_tax_match, seller_name_match
        actual_name, actual_tax = seller_name, seller_tax_no

    if tax_match and name_match:
        return (
            direction,
            InvoiceTitleCheckStatus.PASS.value,
            f"{target_name_label}抬头与税号均与当前账套一致",
        )
    if tax_match and not actual_name:
        return (
            direction,
            InvoiceTitleCheckStatus.PASS.value,
            f"{target_name_label}税号与当前账套一致（名称未提取）",
        )
    if tax_match and not name_match:
        return (
            direction,
            InvoiceTitleCheckStatus.WARN.value,
            f"{target_name_label}税号一致，但抬头名称存在差异（票面：{actual_name}）",
        )
    if not actual_tax and name_match:
        return (
            direction,
            InvoiceTitleCheckStatus.WARN.value,
            f"{target_name_label}抬头名称一致，但未提取到税号，请人工复核",
        )
    return (
        direction,
        InvoiceTitleCheckStatus.MISMATCH.value,
        f"{target_name_label}抬头或税号不匹配（票面：{actual_name or '-'} / {actual_tax or '-'}，"
        f"账套：{book.name} / {book.credit_code}）",
    )
