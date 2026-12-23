"""合同原件文本抽取与三层条款提取引擎（零强依赖规则兜底 + 可选 LLM）。"""

import io
import json
import re
import zipfile
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from xml.etree import ElementTree

import httpx
from pypdf import PdfReader

from finbox.core.config import get_settings
from finbox.core.money import ZERO_MONEY, to_money, to_rate
from finbox.core.responses import ValidationAppError

_TWO = Decimal("0.01")
_HUNDRED = Decimal("100")
_TEN_THOUSAND = Decimal("10000")

_CONTRACT_NO_RE = re.compile(
    r"(?:合同编号|编号|协议编号|Contract\s*No\.?)\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{3,40})",
    re.IGNORECASE,
)
_PARTY_A_RE = re.compile(
    r"(?:甲\s*方|委托方|买\s*方|采购方|发包方|出租方)\s*[:：]\s*([^\n\r（(]{2,60})"
)
_PARTY_B_RE = re.compile(
    r"(?:乙\s*方|受托方|卖\s*方|供应方|承包方|承租方)\s*[:：]\s*([^\n\r（(]{2,60})"
)
_CREDIT_CODE_RE = re.compile(r"\b([0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10})\b")
_DATE_CN_RE = re.compile(
    r"(20\d{2})\s*[年\-/\.]\s*(0?[1-9]|1[0-2])\s*[月\-/\.]\s*(0?[1-9]|[12]\d|3[01])\s*日?"
)
_SIGN_DATE_RE = re.compile(
    r"(?:签订日期|签约日期|签署日期|签订时间)\s*[:：]?\s*"
    r"(20\d{2})\s*[年\-/\.]\s*(0?[1-9]|1[0-2])\s*[月\-/\.]\s*(0?[1-9]|[12]\d|3[01])\s*日?"
)
_DATE_RANGE_RE = re.compile(
    r"(20\d{2})\s*[年\-/\.]\s*(0?[1-9]|1[0-2])\s*[月\-/\.]\s*(0?[1-9]|[12]\d|3[01])\s*日?"
    r"\s*(?:至|到|~|—|－|-)\s*"
    r"(20\d{2})\s*[年\-/\.]\s*(0?[1-9]|1[0-2])\s*[月\-/\.]\s*(0?[1-9]|[12]\d|3[01])\s*日?"
)
_TOTAL_AMOUNT_RE = re.compile(
    r"(?:合同总金额|合同总额|合同总价|含税总金额|含税总价|服务费总额|价款总额|总金额|总价|合计金额)"
    r"\s*(?:为|[:：])?\s*(?:人民币|RMB|￥|¥)?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(万元|万|元)?",
    re.IGNORECASE,
)
_FALLBACK_AMOUNT_RE = re.compile(
    r"(?:人民币|RMB|￥|¥)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(万元|万|元)?",
    re.IGNORECASE,
)
_EXCL_TAX_RE = re.compile(
    r"(?:不含税金额|未税金额|不含税价款|不含税总价)\s*(?:为|[:：])?\s*"
    r"(?:人民币|RMB|￥|¥)?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(万元|万|元)?",
    re.IGNORECASE,
)
_TAX_RATE_RE = re.compile(r"(?:增值税)?税率\s*(?:为|[:：])?\s*(13|9|6|3|1)\s*[%％]")
_FALLBACK_RATE_RE = re.compile(r"\b(13|9|6|3|1)\s*[%％]\s*(?:的)?\s*(?:增值税|专票|普票|发票)")
_MILESTONE_RE = re.compile(
    r"(首付款|预付款|定金|启动款|第一期|进度款|中期款|第二期|验收款|交付款|第三期|尾款|质保金)"
    r"[^。\n\r]{0,36}?(\d{1,3}(?:\.\d{1,2})?)\s*[%％]"
)

_PARTY_CLEAN_RE = re.compile(r"[\s，,。；;：:]+$")
_VALID_STAMP_CODES = {
    "SALES_PURCHASE",
    "TECH_CONTRACT",
    "PROCESSING",
    "LEASE_CONTRACT",
    "LOAN_CONTRACT",
    "NONE",
}


def _clean_party(raw: str) -> str:
    cleaned = _PARTY_CLEAN_RE.sub("", raw.strip())
    for suffix in ("（以下", "(以下", "以下", "统一社会"):
        idx = cleaned.find(suffix)
        if idx > 0:
            cleaned = cleaned[:idx].strip()
    return cleaned[:128]


def _parse_amount_match(num_str: str, unit: str | None) -> Decimal | None:
    try:
        val = Decimal(num_str.replace(",", ""))
    except InvalidOperation:
        return None
    if unit and "万" in unit:
        val *= _TEN_THOUSAND
    val = val.quantize(_TWO, rounding=ROUND_HALF_UP)
    return val if val > ZERO_MONEY else None


def _safe_date(y: str, m: str, d: str) -> date | None:
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def _clean_iso_date(val: Any) -> str | None:
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        try:
            return date.fromisoformat(s).isoformat()
        except ValueError:
            return None
    m = _DATE_CN_RE.search(s)
    if m:
        parsed = _safe_date(m.group(1), m.group(2), m.group(3))
        return parsed.isoformat() if parsed else None
    return None


def _normalize_company(name: str) -> str:
    s = re.sub(r"[\s（）()有限公司责任股份]", "", (name or "").strip())
    return s.lower()


def _companies_match(a: str, b: str) -> bool:
    na = _normalize_company(a)
    nb = _normalize_company(b)
    if not na or not nb:
        return False
    return na in nb or nb in na


def _detect_stamp_duty(text: str, title: str) -> str:
    hay = f"{title}\n{text[:1500]}"
    if any(k in hay for k in ("技术开发", "软件开发", "技术转让", "技术服务合同", "技术咨询合同")):
        return "TECH_CONTRACT"
    if any(k in hay for k in ("承揽", "加工", "定作", "定制开发", "平面设计", "UI设计", "装修")):
        return "PROCESSING"
    if any(k in hay for k in ("租赁合同", "房屋租赁", "设备租赁", "场地租赁")):
        return "LEASE_CONTRACT"
    if any(k in hay for k in ("借款合同", "贷款合同")):
        return "LOAN_CONTRACT"
    if any(k in hay for k in ("买卖合同", "购销合同", "采购合同", "销售合同", "供货合同")):
        return "SALES_PURCHASE"
    if any(k in hay for k in ("管理咨询", "顾问协议", "代理协议", "培训协议", "推广协议")):
        return "NONE"
    return "NONE"


def _compute_tax_split(
    total: Decimal | None,
    tax_rate: Decimal | None,
    excl_tax_explicit: Decimal | None,
) -> tuple[str | None, str | None, str | None, str | None]:
    if total is None or total <= ZERO_MONEY:
        return None, None, None, None
    t = to_money(total)
    if excl_tax_explicit is not None and ZERO_MONEY <= excl_tax_explicit <= t:
        ex = to_money(excl_tax_explicit)
        tx = t - ex
        r_str = f"{to_rate(tax_rate):.6f}" if tax_rate is not None else None
        return f"{t:.2f}", r_str, f"{ex:.2f}", f"{tx:.2f}"
    if tax_rate is not None and tax_rate > Decimal("0"):
        r = to_rate(tax_rate)
        ex = (t / (Decimal("1") + r)).quantize(_TWO, rounding=ROUND_HALF_UP)
        tx = t - ex
        return f"{t:.2f}", f"{r:.6f}", f"{ex:.2f}", f"{tx:.2f}"
    return f"{t:.2f}", None, f"{t:.2f}", "0.00"


def _build_risk_notes(
    *,
    text: str,
    taxpayer_type: str,
    stamp_code: str,
    tax_rate: Decimal | None,
    tax_included_explicitly: bool,
) -> list[str]:
    notes: list[str] = []
    if stamp_code != "NONE" and not tax_included_explicitly:
        notes.append(
            "合同未单独列明不含税金额与增值税额，按《印花税法》第五条将按含税全额计征印花税。"
        )
    if taxpayer_type == "SMALL_SCALE" and (
        "专用发票" in text or "专票" in text
    ):
        if tax_rate is not None and tax_rate > Decimal("0.03"):
            notes.append("当前为小规模纳税人，合同约定较高税率专票，签约前请核对开票税率与税负。")
        else:
            notes.append("小规模纳税人开具增值税专用发票部分不享受季 30 万免征，请确认税额承担方。")
    if stamp_code != "NONE":
        notes.append("该合同属于印花税应税凭证，签订即发生纳税义务，建议勾选同步登记印花税。")
    return notes[:3]


def _extract_docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        raw_xml = zf.read("word/document.xml")
    root = ElementTree.fromstring(raw_xml)
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    for p in root.iter(f"{ns}p"):
        parts = [t.text for t in p.iter(f"{ns}t") if t.text]
        if parts:
            line = "".join(parts).strip()
            if line:
                paragraphs.append(line)
    return "\n".join(paragraphs)


def extract_text_from_bytes(filename: str, data: bytes) -> tuple[str, str]:
    """返回 (file_format, extracted_text)。支持 PDF / DOCX / TXT。"""
    lower = (filename or "").lower()
    if lower.endswith(".pdf"):
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ValueError("encrypted pdf")
            pages = [(page.extract_text() or "").strip() for page in reader.pages]
        except Exception as exc:
            raise ValidationAppError(
                "无法读取合同文件内容，请检查文件是否加密或损坏",
                error_code="CONTRACT_FILE_CORRUPTED",
            ) from exc
        return "PDF", "\n".join(p for p in pages if p)
    if lower.endswith(".docx"):
        try:
            return "DOCX", _extract_docx_text(data)
        except Exception as exc:
            raise ValidationAppError(
                "无法读取合同文件内容，请检查文件是否加密或损坏",
                error_code="CONTRACT_FILE_CORRUPTED",
            ) from exc
    if lower.endswith(".txt") or lower.endswith(".md"):
        for enc in ("utf-8", "utf-8-sig", "gb18030"):
            try:
                return "TXT", data.decode(enc)
            except UnicodeDecodeError:
                continue
        return "TXT", data.decode("utf-8", errors="ignore")
    return "OTHER", ""


def extract_contract_terms_rules(
    text: str,
    *,
    file_name: str,
    file_format: str,
    book_name: str,
    taxpayer_type: str,
) -> dict[str, Any]:
    """基于确定性规则的中文合同条款提取器（纯 Decimal）。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    stem = file_name.rsplit(".", 1)[0] if "." in file_name else file_name
    title = stem[:120]
    for ln in lines[:8]:
        if any(k in ln for k in ("合同", "协议")) and 3 <= len(ln) <= 60:
            title = ln
            break

    no_m = _CONTRACT_NO_RE.search(text)
    contract_no = no_m.group(1).strip()[:64] if no_m else ""

    party_a_m = _PARTY_A_RE.search(text)
    party_b_m = _PARTY_B_RE.search(text)
    party_a = _clean_party(party_a_m.group(1)) if party_a_m else ""
    party_b = _clean_party(party_b_m.group(1)) if party_b_m else ""

    direction = "SALES"
    counterparty = party_a or party_b
    if book_name and party_a and _companies_match(party_a, book_name):
        direction = "PURCHASE"
        counterparty = party_b
    elif book_name and party_b and _companies_match(party_b, book_name):
        direction = "SALES"
        counterparty = party_a
    elif any(k in title for k in ("采购", "租赁", "外包采购")) and party_b:
        direction = "PURCHASE"
        counterparty = party_b

    tax_nos = _CREDIT_CODE_RE.findall(text)
    counterparty_tax_no = tax_nos[0] if tax_nos else ""

    sign_date: date | None = None
    sd_m = _SIGN_DATE_RE.search(text)
    if sd_m:
        sign_date = _safe_date(sd_m.group(1), sd_m.group(2), sd_m.group(3))
    else:
        any_d = _DATE_CN_RE.search(text)
        if any_d:
            sign_date = _safe_date(any_d.group(1), any_d.group(2), any_d.group(3))

    start_date: date | None = None
    end_date: date | None = None
    dr_m = _DATE_RANGE_RE.search(text)
    if dr_m:
        start_date = _safe_date(dr_m.group(1), dr_m.group(2), dr_m.group(3))
        end_date = _safe_date(dr_m.group(4), dr_m.group(5), dr_m.group(6))

    total_val: Decimal | None = None
    amt_m = _TOTAL_AMOUNT_RE.search(text)
    if amt_m:
        total_val = _parse_amount_match(amt_m.group(1), amt_m.group(2))
    if total_val is None:
        fb_m = _FALLBACK_AMOUNT_RE.search(text)
        if fb_m:
            total_val = _parse_amount_match(fb_m.group(1), fb_m.group(2))

    excl_val: Decimal | None = None
    ex_m = _EXCL_TAX_RE.search(text)
    if ex_m:
        excl_val = _parse_amount_match(ex_m.group(1), ex_m.group(2))

    tax_rate: Decimal | None = None
    tr_m = _TAX_RATE_RE.search(text) or _FALLBACK_RATE_RE.search(text)
    if tr_m:
        tax_rate = (Decimal(tr_m.group(1)) / _HUNDRED).quantize(Decimal("0.000001"))

    tax_explicit = excl_val is not None or ("不含税" in text and "税额" in text)
    total_str, rate_str, excl_str, tax_str = _compute_tax_split(total_val, tax_rate, excl_val)

    milestones: list[dict[str, Any]] = []
    if total_val is not None:
        seen_names: set[str] = set()
        raw_hits: list[tuple[str, Decimal]] = []
        for mm in _MILESTONE_RE.finditer(text):
            label = mm.group(1).strip()
            pct = Decimal(mm.group(2))
            if label in seen_names or pct <= Decimal("0") or pct > _HUNDRED:
                continue
            seen_names.add(label)
            raw_hits.append((label, pct))
        pct_sum = sum((p for _, p in raw_hits), Decimal("0"))
        if raw_hits and pct_sum == _HUNDRED:
            allocated = ZERO_MONEY
            for idx, (label, pct) in enumerate(raw_hits, start=1):
                if idx == len(raw_hits):
                    amt = total_val - allocated
                else:
                    amt = (total_val * pct / _HUNDRED).quantize(_TWO, rounding=ROUND_HALF_UP)
                    allocated += amt
                if amt > ZERO_MONEY:
                    milestones.append(
                        {
                            "stage_no": idx,
                            "name": label,
                            "ratio_pct": f"{to_money(pct):.2f}",
                            "planned_amount": f"{amt:.2f}",
                            "due_date": None,
                            "trigger_condition": "",
                        }
                    )

    stamp_code = _detect_stamp_duty(text, title)
    risk_notes = _build_risk_notes(
        text=text,
        taxpayer_type=taxpayer_type,
        stamp_code=stamp_code,
        tax_rate=tax_rate,
        tax_included_explicitly=tax_explicit,
    )
    excerpt = "\n".join(lines[:10])[:800]
    return {
        "engine": "RULES",
        "file_name": file_name,
        "file_format": file_format,
        "title": title,
        "contract_no": contract_no,
        "direction": direction,
        "counterparty_name": counterparty,
        "counterparty_tax_no": counterparty_tax_no,
        "sign_date": sign_date.isoformat() if sign_date else None,
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "total_amount": total_str,
        "tax_rate": rate_str,
        "amount_excl_tax": excl_str,
        "tax_amount": tax_str,
        "tax_included_explicitly": tax_explicit,
        "stamp_duty_item_code": stamp_code,
        "milestones": milestones,
        "risk_notes": risk_notes,
        "excerpt": excerpt,
        "warning_message": None,
    }


async def _extract_with_llm(
    text: str,
    *,
    file_name: str,
    file_format: str,
    book_name: str,
    taxpayer_type: str,
) -> dict[str, Any]:
    settings = get_settings()
    endpoint = f"{settings.finbox_llm_base_url.rstrip('/')}/chat/completions"
    system_prompt = (
        "你是中国小微企业财税合同提取助手。"
        "请从合同文本中提取字段并严格返回 JSON 对象，金额必须是两位小数字符串（如 \"10000.00\"），"
        "税率是小数字符串（如 \"0.010000\" 表示 1%）。字段："
        "title, contract_no, direction(SALES|PURCHASE), counterparty_name, counterparty_tax_no, "
        "sign_date(YYYY-MM-DD|null), start_date(YYYY-MM-DD|null), end_date(YYYY-MM-DD|null), "
        "total_amount, tax_rate, amount_excl_tax, tax_included_explicitly(bool), "
        "stamp_duty_item_code("
        "SALES_PURCHASE|TECH_CONTRACT|PROCESSING|LEASE_CONTRACT|LOAN_CONTRACT|NONE), "
        "milestones([{name, ratio_pct, planned_amount}]), risk_notes([最多3条客观风险])."
    )
    user_prompt = (
        f"本企业名称：{book_name}\n纳税人身份：{taxpayer_type}\n合同原文：\n{text[:12000]}"
    )
    async with httpx.AsyncClient(timeout=settings.finbox_llm_timeout_seconds) as client:
        resp = await client.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {settings.finbox_llm_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.finbox_llm_model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
    raw = json.loads(content)

    def _opt_dec(v: Any) -> Decimal | None:
        if v is None or v == "" or isinstance(v, bool):
            return None
        try:
            return Decimal(str(v).replace(",", ""))
        except InvalidOperation:
            return None

    total_val = _opt_dec(raw.get("total_amount"))
    rate_val = _opt_dec(raw.get("tax_rate"))
    excl_val = _opt_dec(raw.get("amount_excl_tax"))
    total_str, rate_str, excl_str, tax_str = _compute_tax_split(total_val, rate_val, excl_val)

    stamp_code = str(raw.get("stamp_duty_item_code") or "NONE").upper()
    if stamp_code not in _VALID_STAMP_CODES:
        stamp_code = "NONE"

    direction = str(raw.get("direction") or "SALES").upper()
    if direction not in ("SALES", "PURCHASE"):
        direction = "SALES"

    milestones: list[dict[str, Any]] = []
    for idx, m in enumerate(raw.get("milestones") or [], start=1):
        amt = _opt_dec(m.get("planned_amount"))
        if amt is None or amt <= ZERO_MONEY:
            continue
        ratio = _opt_dec(m.get("ratio_pct"))
        if ratio is not None and (ratio < Decimal("0") or ratio > _HUNDRED):
            ratio = None
        milestones.append(
            {
                "stage_no": idx,
                "name": str(m.get("name") or f"第{idx}期")[:128],
                "ratio_pct": f"{to_money(ratio):.2f}" if ratio is not None else None,
                "planned_amount": f"{to_money(amt):.2f}",
                "due_date": None,
                "trigger_condition": "",
            }
        )

    risk_notes = [str(n)[:200] for n in (raw.get("risk_notes") or [])][:3]
    return {
        "engine": "LLM",
        "file_name": file_name,
        "file_format": file_format,
        "title": str(raw.get("title") or file_name)[:200],
        "contract_no": str(raw.get("contract_no") or "")[:64],
        "direction": direction,
        "counterparty_name": str(raw.get("counterparty_name") or "")[:128],
        "counterparty_tax_no": str(raw.get("counterparty_tax_no") or "")[:32],
        "sign_date": _clean_iso_date(raw.get("sign_date")),
        "start_date": _clean_iso_date(raw.get("start_date")),
        "end_date": _clean_iso_date(raw.get("end_date")),
        "total_amount": total_str,
        "tax_rate": rate_str,
        "amount_excl_tax": excl_str,
        "tax_amount": tax_str,
        "tax_included_explicitly": bool(raw.get("tax_included_explicitly")),
        "stamp_duty_item_code": stamp_code,
        "milestones": milestones,
        "risk_notes": risk_notes,
        "excerpt": text.strip()[:800],
        "warning_message": None,
    }


async def extract_contract_terms(
    filename: str,
    data: bytes,
    *,
    book_name: str,
    taxpayer_type: str,
) -> dict[str, Any]:
    """统一入口：抽文本 -> 空文本提示 -> 可选 LLM（失败自动降级规则引擎）。"""
    file_format, text = extract_text_from_bytes(filename, data)
    if not text.strip():
        return {
            "engine": "EMPTY",
            "file_name": filename,
            "file_format": file_format,
            "title": filename.rsplit(".", 1)[0][:120],
            "contract_no": "",
            "direction": "SALES",
            "counterparty_name": "",
            "counterparty_tax_no": "",
            "sign_date": None,
            "start_date": None,
            "end_date": None,
            "total_amount": None,
            "tax_rate": None,
            "amount_excl_tax": None,
            "tax_amount": None,
            "tax_included_explicitly": False,
            "stamp_duty_item_code": "NONE",
            "milestones": [],
            "risk_notes": [],
            "excerpt": "",
            "warning_message": (
                "未检测到可读文字层（可能为纯图片扫描件），请手工补充或交给 DeepSeek Harness 识别。"
            ),
        }

    settings = get_settings()
    if settings.finbox_llm_api_key.strip():
        try:
            return await _extract_with_llm(
                text,
                file_name=filename,
                file_format=file_format,
                book_name=book_name,
                taxpayer_type=taxpayer_type,
            )
        except Exception:
            fallback = extract_contract_terms_rules(
                text,
                file_name=filename,
                file_format=file_format,
                book_name=book_name,
                taxpayer_type=taxpayer_type,
            )
            fallback["warning_message"] = "LLM 提取暂不可用，已自动切换为内置规则引擎提取。"
            return fallback

    return extract_contract_terms_rules(
        text,
        file_name=filename,
        file_format=file_format,
        book_name=book_name,
        taxpayer_type=taxpayer_type,
    )
