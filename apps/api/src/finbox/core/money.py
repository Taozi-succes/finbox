"""财务金额与税率定点数工具。

铁律：全链路严禁使用 float 表示金额、税额、单价、数量或税率，统一使用 Decimal。
"""

from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MoneyInput = Decimal | int | str

MONEY_QUANT = Decimal("0.01")
QUANTITY_QUANT = Decimal("0.0001")
RATE_QUANT = Decimal("0.000001")
ZERO_MONEY = Decimal("0.00")


def _coerce_decimal(value: MoneyInput, *, field_name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{field_name} 不允许使用 bool 类型")
    if isinstance(value, float):
        raise TypeError(f"{field_name} 严禁使用 float 类型，请使用 Decimal、str 或 int")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        raw = value.strip() if isinstance(value, str) else str(value)
        if not raw:
            raise ValueError(f"{field_name} 不能为空字符串")
        try:
            result = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError(f"{field_name} 不是合法的十进制数值: {value!r}") from exc
    else:
        raise TypeError(f"{field_name} 不支持的类型: {type(value).__name__}")

    if not result.is_finite():
        raise ValueError(f"{field_name} 必须为有限数值，收到: {value!r}")
    return result


def to_money(value: MoneyInput) -> Decimal:
    """转换为人民币金额（保留 2 位小数，ROUND_HALF_UP）。"""
    dec = _coerce_decimal(value, field_name="金额")
    return dec.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def to_rate(value: MoneyInput) -> Decimal:
    """转换为税率/汇率（保留 6 位小数，ROUND_HALF_UP）。"""
    dec = _coerce_decimal(value, field_name="税率")
    return dec.quantize(RATE_QUANT, rounding=ROUND_HALF_UP)


def to_quantity(value: MoneyInput) -> Decimal:
    """转换为数量（保留 4 位小数，ROUND_HALF_UP）。"""
    dec = _coerce_decimal(value, field_name="数量")
    return dec.quantize(QUANTITY_QUANT, rounding=ROUND_HALF_UP)


def sum_money(values: Iterable[MoneyInput]) -> Decimal:
    """精确累加金额序列并返回量化后的 Decimal。"""
    total = ZERO_MONEY
    for item in values:
        total += to_money(item)
    return total.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def format_cny(value: MoneyInput) -> str:
    """格式化人民币显示字符串，例如 ¥1,234.56 或 -¥1,234.56。"""
    amount = to_money(value)
    if amount < ZERO_MONEY:
        return f"-¥{abs(amount):,.2f}"
    return f"¥{amount:,.2f}"


_CN_DIGITS = ("零", "壹", "贰", "叁", "肆", "伍", "陆", "柒", "捌", "玖")
_CN_INT_UNITS = ("", "拾", "佰", "仟")
_CN_SECTION_UNITS = ("", "万", "亿", "兆")


def _section_to_cn(section: int) -> str:
    """将 1~9999 的整数节转换为中文大写（不含万/亿单位）。"""
    chars: list[str] = []
    zero_pending = False
    for pos in range(3, -1, -1):
        divisor = 10**pos
        digit = (section // divisor) % 10
        if digit == 0:
            if chars:
                zero_pending = True
        else:
            if zero_pending:
                chars.append("零")
                zero_pending = False
            chars.append(_CN_DIGITS[digit] + _CN_INT_UNITS[pos])
    return "".join(chars)


def money_to_chinese_upper(value: MoneyInput) -> str:
    """将人民币金额转换为中国会计规范大写字符串（全整数分计算，零浮点误差）。"""
    amount = to_money(value)
    if amount == ZERO_MONEY:
        return "零元整"

    negative = amount < ZERO_MONEY
    total_cents = int((abs(amount) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    yuan = total_cents // 100
    jiao = (total_cents % 100) // 10
    fen = total_cents % 10

    result_parts: list[str] = []
    if yuan > 0:
        sections: list[int] = []
        rem = yuan
        while rem > 0:
            sections.append(rem % 10000)
            rem //= 10000
        if len(sections) > len(_CN_SECTION_UNITS):
            raise ValueError("金额超出人民币大写支持范围")

        int_str_parts: list[str] = []
        need_zero_between = False
        for idx in range(len(sections) - 1, -1, -1):
            sec = sections[idx]
            if sec == 0:
                if int_str_parts:
                    need_zero_between = True
                continue
            if int_str_parts and (need_zero_between or sec < 1000):
                int_str_parts.append("零")
            int_str_parts.append(_section_to_cn(sec) + _CN_SECTION_UNITS[idx])
            need_zero_between = False
        result_parts.append("".join(int_str_parts) + "元")

    if jiao == 0 and fen == 0:
        result_parts.append("整")
    elif jiao > 0 and fen == 0:
        result_parts.append(_CN_DIGITS[jiao] + "角整")
    elif jiao == 0 and fen > 0:
        if yuan > 0:
            result_parts.append("零")
        result_parts.append(_CN_DIGITS[fen] + "分")
    else:
        result_parts.append(_CN_DIGITS[jiao] + "角" + _CN_DIGITS[fen] + "分")

    prefix = "负" if negative else ""
    return prefix + "".join(result_parts)
