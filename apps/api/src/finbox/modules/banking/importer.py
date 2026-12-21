"""银行流水模板化 CSV / Excel (.xlsx) 解析与防重指纹生成器（全 Decimal 零浮点）。"""

import csv
import hashlib
import io
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openpyxl import Workbook, load_workbook

from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import ValidationAppError
from finbox.models.banking import BankTxnDirection

MAX_STATEMENT_FILE_BYTES = 20 * 1024 * 1024
MAX_STATEMENT_ROWS = 5000

_DATE_RE = re.compile(r"(\d{4})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})")

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "txn_date": (
        "交易日期",
        "记账日期",
        "交易时间",
        "日期",
        "发生日期",
        "创建时间",
        "date",
        "txn_date",
        "transaction date",
    ),
    "direction": ("收支方向", "借贷标志", "借贷", "方向", "收/支", "direction", "d/c"),
    "amount": ("发生额", "交易金额", "金额", "金额(元)", "金额（元）", "amount"),
    "in_amount": (
        "收入",
        "收入金额",
        "贷方发生额",
        "贷方金额",
        "存入金额",
        "转入金额",
        "收入(元)",
        "credit",
        "in_amount",
    ),
    "out_amount": (
        "支出",
        "支出金额",
        "借方发生额",
        "借方金额",
        "支取金额",
        "转出金额",
        "支出(元)",
        "debit",
        "out_amount",
    ),
    "balance_after": (
        "余额",
        "账户余额",
        "联机余额",
        "当前余额",
        "余额(元)",
        "余额（元）",
        "balance",
        "balance_after",
    ),
    "counterparty_name": (
        "对方户名",
        "对方名称",
        "交易对方",
        "收/付款人名称",
        "收付款人名称",
        "对方单位",
        "counterparty",
        "counterparty_name",
    ),
    "counterparty_account": (
        "对方账号",
        "对方账户",
        "交易对方账号",
        "counterparty_account",
    ),
    "summary": (
        "摘要",
        "用途",
        "附言",
        "备注",
        "交易附言",
        "商品说明",
        "交易摘要",
        "业务摘要",
        "summary",
        "memo",
    ),
    "bank_serial_no": (
        "流水号",
        "交易流水号",
        "银行流水号",
        "凭证号",
        "交易订单号",
        "订单号",
        "serial",
        "bank_serial_no",
    ),
}

_IN_FLAGS = {"in", "收", "收入", "转入", "存入", "贷", "cr", "credit", "c", "1", "收款"}
_OUT_FLAGS = {"out", "支", "支出", "转出", "支取", "借", "dr", "debit", "d", "-1", "付款"}


@dataclass(slots=True)
class ParsedBankRow:
    row_no: int
    txn_date: date
    direction: str
    amount: Decimal
    balance_after: Decimal | None
    counterparty_name: str
    counterparty_account: str
    summary: str
    bank_serial_no: str
    dedup_hash: str


@dataclass(slots=True)
class ParsedStatementResult:
    rows: list[ParsedBankRow]
    errors: list[dict[str, object]]
    bank_preset: str
    detected_columns: dict[str, str]


def _normalize_header(raw: object) -> str:
    txt = str(raw or "").strip().lower()
    txt = re.sub(r"[\s_\-]+", "", txt)
    txt = txt.replace("（", "(").replace("）", ")")
    return txt


def _parse_money_cell(raw: object) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        return to_money(raw)
    if isinstance(raw, int):
        return to_money(Decimal(raw))
    if isinstance(raw, float):
        # 严格经由 str() 避免二进制浮点尾差放大
        return to_money(Decimal(str(raw)))
    txt = (
        str(raw)
        .strip()
        .replace(",", "")
        .replace("¥", "")
        .replace("￥", "")
        .replace("元", "")
        .replace(" ", "")
    )
    if not txt or txt in ("-", "--", "—"):
        return None
    try:
        return to_money(Decimal(txt))
    except InvalidOperation:
        return None


def _parse_date_cell(raw: object) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    txt = str(raw).strip()
    if not txt:
        return None
    match = _DATE_RE.search(txt)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    compact = re.search(r"\b(\d{4})(\d{2})(\d{2})\b", txt)
    if compact:
        try:
            return date(int(compact.group(1)), int(compact.group(2)), int(compact.group(3)))
        except ValueError:
            return None
    return None


def _detect_columns(header_row: list[object]) -> tuple[dict[str, int], dict[str, str]]:
    alias_lookup: dict[str, str] = {}
    for canonical, aliases in _HEADER_ALIASES.items():
        for alias in aliases:
            alias_lookup[_normalize_header(alias)] = canonical

    mapping: dict[str, int] = {}
    labels: dict[str, str] = {}
    for idx, cell in enumerate(header_row):
        norm = _normalize_header(cell)
        if not norm:
            continue
        canonical = alias_lookup.get(norm)
        if canonical and canonical not in mapping:
            mapping[canonical] = idx
            labels[canonical] = str(cell).strip()
            continue
        for alias_norm, target in alias_lookup.items():
            if target not in mapping and len(alias_norm) >= 2 and alias_norm in norm:
                mapping[target] = idx
                labels[target] = str(cell).strip()
                break
    return mapping, labels


def _load_matrix(file_name: str, data: bytes) -> list[list[object]]:
    if not data:
        raise ValidationAppError("上传的银行流水文件为空", error_code="BANK_EMPTY_FILE")
    if len(data) > MAX_STATEMENT_FILE_BYTES:
        raise ValidationAppError("银行流水文件不能超过 20 MB", error_code="BANK_FILE_TOO_LARGE")

    ext = Path(file_name or "").suffix.lower()
    if ext == ".xlsx" or (ext != ".csv" and data.startswith(b"PK\x03\x04")):
        try:
            wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
            ws = wb.active
            if ws is None:
                return []
            matrix = [list(row) for row in ws.iter_rows(values_only=True)]
            wb.close()
            return matrix
        except Exception as exc:
            raise ValidationAppError(
                f"Excel 银行流水读取失败：{type(exc).__name__}",
                error_code="BANK_PARSE_FAILED",
            ) from exc

    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValidationAppError(
            "无法识别 CSV 编码（仅支持 UTF-8 / GB18030 / GBK）",
            error_code="BANK_PARSE_FAILED",
        )
    sample = text[:2048]
    delimiter = "\t" if sample.count("\t") > sample.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [list(row) for row in reader]


def _compute_dedup_hash(
    *,
    bank_serial_no: str,
    txn_date: date,
    direction: str,
    amount: Decimal,
    balance_after: Decimal | None,
    counterparty_name: str,
    summary: str,
    occurrence_seq: int,
) -> str:
    if bank_serial_no:
        canonical = (
            f"SERIAL|{bank_serial_no.strip().upper()}|{txn_date.isoformat()}"
            f"|{direction}|{amount:.2f}"
        )
    else:
        bal_str = f"{balance_after:.2f}" if balance_after is not None else "NA"
        canonical = (
            f"ROW|{txn_date.isoformat()}|{direction}|{amount:.2f}|{bal_str}|"
            f"{counterparty_name.strip()}|{summary.strip()}|{occurrence_seq}"
        )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_bank_statement(
    file_name: str,
    data: bytes,
    *,
    bank_preset: str = "GENERIC",
) -> ParsedStatementResult:
    matrix = _load_matrix(file_name, data)
    if not matrix:
        raise ValidationAppError("银行流水文件中无有效数据行", error_code="BANK_EMPTY_FILE")

    header_idx: int | None = None
    col_map: dict[str, int] = {}
    col_labels: dict[str, str] = {}
    for idx, row in enumerate(matrix[:25]):
        candidate_map, candidate_labels = _detect_columns(row)
        has_date = "txn_date" in candidate_map
        has_money = (
            "amount" in candidate_map
            or "in_amount" in candidate_map
            or "out_amount" in candidate_map
        )
        if has_date and has_money:
            header_idx = idx
            col_map = candidate_map
            col_labels = candidate_labels
            break

    if header_idx is None:
        raise ValidationAppError(
            "未识别到标准银行流水表头（需至少包含“交易日期”与“金额”或“收入/支出”列），"
            "请下载标准导入模板后重试",
            error_code="BANK_HEADER_NOT_FOUND",
        )

    data_rows = matrix[header_idx + 1 :]
    if len(data_rows) > MAX_STATEMENT_ROWS:
        raise ValidationAppError(
            f"单次最多导入 {MAX_STATEMENT_ROWS} 条流水记录",
            error_code="BANK_ROW_LIMIT_EXCEEDED",
        )

    rows: list[ParsedBankRow] = []
    errors: list[dict[str, object]] = []
    occurrence_counter: Counter[str] = Counter()

    def _cell(row: list[object], key: str) -> object:
        i = col_map.get(key)
        if i is None or i >= len(row):
            return None
        return row[i]

    for offset, raw_row in enumerate(data_rows, start=header_idx + 2):
        if not any(str(c or "").strip() for c in raw_row):
            continue
        first_txt = str(raw_row[0] or "").strip()
        if any(mark in first_txt for mark in ("合计", "总计", "小计", "打印时间")):
            continue

        txn_date = _parse_date_cell(_cell(raw_row, "txn_date"))
        if txn_date is None:
            errors.append({"row_no": offset, "message": "交易日期无法识别"})
            continue

        direction: str | None = None
        amount: Decimal | None = None

        in_amt = _parse_money_cell(_cell(raw_row, "in_amount"))
        out_amt = _parse_money_cell(_cell(raw_row, "out_amount"))
        if in_amt is not None and in_amt > ZERO_MONEY:
            direction = BankTxnDirection.IN.value
            amount = in_amt
        elif out_amt is not None and abs(out_amt) > ZERO_MONEY:
            direction = BankTxnDirection.OUT.value
            amount = abs(out_amt)
        elif "amount" in col_map:
            raw_amt = _parse_money_cell(_cell(raw_row, "amount"))
            dir_raw = str(_cell(raw_row, "direction") or "").strip().lower()
            if raw_amt is None or raw_amt == ZERO_MONEY:
                errors.append({"row_no": offset, "message": "发生额为空或为 0"})
                continue
            if dir_raw in _IN_FLAGS:
                direction = BankTxnDirection.IN.value
                amount = abs(raw_amt)
            elif dir_raw in _OUT_FLAGS:
                direction = BankTxnDirection.OUT.value
                amount = abs(raw_amt)
            elif raw_amt > ZERO_MONEY:
                direction = BankTxnDirection.IN.value
                amount = raw_amt
            else:
                direction = BankTxnDirection.OUT.value
                amount = abs(raw_amt)

        if direction is None or amount is None or amount <= ZERO_MONEY:
            errors.append({"row_no": offset, "message": "无法解析收支方向或有效金额"})
            continue

        balance_after = _parse_money_cell(_cell(raw_row, "balance_after"))
        counterparty_name = str(_cell(raw_row, "counterparty_name") or "").strip()[:255]
        counterparty_account = str(_cell(raw_row, "counterparty_account") or "").strip()[:64]
        summary = str(_cell(raw_row, "summary") or "").strip()[:500]
        bank_serial_no = str(_cell(raw_row, "bank_serial_no") or "").strip()[:128]

        bal_key = f"{balance_after:.2f}" if balance_after is not None else "NA"
        base_sig = (
            f"{txn_date.isoformat()}|{direction}|{amount:.2f}|{bal_key}|"
            f"{counterparty_name}|{summary}"
        )
        occurrence_counter[base_sig] += 1
        seq = occurrence_counter[base_sig]

        dedup_hash = _compute_dedup_hash(
            bank_serial_no=bank_serial_no,
            txn_date=txn_date,
            direction=direction,
            amount=amount,
            balance_after=balance_after,
            counterparty_name=counterparty_name,
            summary=summary,
            occurrence_seq=seq,
        )
        rows.append(
            ParsedBankRow(
                row_no=offset,
                txn_date=txn_date,
                direction=direction,
                amount=to_money(amount),
                balance_after=balance_after,
                counterparty_name=counterparty_name,
                counterparty_account=counterparty_account,
                summary=summary,
                bank_serial_no=bank_serial_no,
                dedup_hash=dedup_hash,
            )
        )

    return ParsedStatementResult(
        rows=rows,
        errors=errors,
        bank_preset=bank_preset,
        detected_columns=col_labels,
    )


TEMPLATE_HEADERS = [
    "交易日期",
    "收支方向",
    "交易金额",
    "余额",
    "对方户名",
    "对方账号",
    "摘要",
    "银行流水号",
]

TEMPLATE_SAMPLES = [
    [
        "2026-12-05",
        "收入",
        "10300.00",
        "510300.00",
        "杭州云帆科技有限公司",
        "6222020000112233",
        "收到客户货款",
        "SN202612050001",
    ],
    [
        "2026-12-10",
        "支出",
        "50.00",
        "510250.00",
        "招商银行",
        "",
        "对公网银转账手续费",
        "SN202612100002",
    ],
    [
        "2026-12-20",
        "收入",
        "125.60",
        "510375.60",
        "招商银行",
        "",
        "活期账户季度结息",
        "SN202612200003",
    ],
]


def build_import_template_csv() -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(TEMPLATE_HEADERS)
    writer.writerows(TEMPLATE_SAMPLES)
    return buf.getvalue().encode("utf-8-sig")


def build_import_template_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "银行流水导入模板"
    ws.append(TEMPLATE_HEADERS)
    for row in TEMPLATE_SAMPLES:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
