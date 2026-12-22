"""严格 Decimal 财务金额校验工具（严禁浮点数参与计算）。"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

ZERO = Decimal("0.00")
_CENT = Decimal("0.01")


def parse_non_negative_money(value: Any, *, field_name: str = "金额") -> Decimal:
    """将字符串或整数金额解析为非负 Decimal（两位小数），拒绝 float/bool。"""
    if isinstance(value, (bool, float)):
        raise ValueError(f"{field_name}严禁传入 float 或 bool，请使用字符串（如 \"123.45\"）")
    if value is None:
        return ZERO
    raw = str(value).strip().replace(",", "")
    if not raw:
        return ZERO
    try:
        dec = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{field_name}格式非法：{value!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"{field_name}必须是有限数值：{value!r}")
    if dec < Decimal("0"):
        raise ValueError(f"{field_name}不能为负数：{value!r}")
    quantized = dec.quantize(_CENT, rounding=ROUND_HALF_UP)
    if dec != quantized:
        raise ValueError(f"{field_name}最多支持两位小数：{value!r}")
    return quantized


def parse_positive_money(value: Any, *, field_name: str = "金额") -> Decimal:
    """将字符串或整数金额解析为严格大于 0 的 Decimal（两位小数），拒绝 float/bool/<=0。"""
    dec = parse_non_negative_money(value, field_name=field_name)
    if dec <= ZERO:
        raise ValueError(f"{field_name}必须大于 0：{value!r}")
    return dec


def parse_signed_money(value: Any, *, field_name: str = "金额") -> Decimal:
    """将字符串或整数金额解析为可正可负 Decimal（两位小数），拒绝 float/bool。"""
    if isinstance(value, (bool, float)):
        raise ValueError(f"{field_name}严禁传入 float 或 bool，请使用字符串（如 \"123.45\"）")
    if value is None:
        return ZERO
    raw = str(value).strip().replace(",", "")
    if not raw:
        return ZERO
    try:
        dec = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{field_name}格式非法：{value!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"{field_name}必须是有限数值：{value!r}")
    quantized = dec.quantize(_CENT, rounding=ROUND_HALF_UP)
    if dec != quantized:
        raise ValueError(f"{field_name}最多支持两位小数：{value!r}")
    return quantized


def format_money(value: Decimal) -> str:
    return f"{value.quantize(_CENT, rounding=ROUND_HALF_UP):.2f}"


def validate_balanced_lines(lines: Sequence[dict[str, Any]]) -> tuple[Decimal, Decimal]:
    """校验凭证分录：至少两行、单行单向为正、借贷合计严格相等且大于 0。"""
    if len(lines) < 2:
        raise ValueError("记账凭证至少需要 2 条分录")

    total_debit = ZERO
    total_credit = ZERO
    for idx, line in enumerate(lines, start=1):
        dr = parse_non_negative_money(line.get("debit_amount", "0.00"), field_name=f"第{idx}行借方")
        cr = parse_non_negative_money(
            line.get("credit_amount", "0.00"), field_name=f"第{idx}行贷方"
        )
        if dr > ZERO and cr > ZERO:
            raise ValueError(f"第 {idx} 行不能同时填写借方和贷方金额")
        if dr == ZERO and cr == ZERO:
            raise ValueError(f"第 {idx} 行借方和贷方不能同时为 0")
        total_debit += dr
        total_credit += cr

    if total_debit <= ZERO:
        raise ValueError("凭证借贷合计必须大于 0")
    if total_debit != total_credit:
        raise ValueError(
            f"借贷不平衡：借方合计 {format_money(total_debit)} "
            f"!= 贷方合计 {format_money(total_credit)}"
        )
    return total_debit, total_credit
