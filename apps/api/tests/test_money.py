"""Decimal 定点数财务精度工具单元测试。"""

from decimal import Decimal

import pytest

from finbox.core.money import ZERO_MONEY, format_cny, sum_money, to_money, to_quantity, to_rate


def test_to_money_round_half_up() -> None:
    assert to_money("10.005") == Decimal("10.01")
    assert to_money("10.015") == Decimal("10.02")
    assert to_money("10.004") == Decimal("10.00")
    assert to_money(100) == Decimal("100.00")
    assert to_money(Decimal("1234.5")) == Decimal("1234.50")
    assert to_money("-0.005") == Decimal("-0.01")


def test_reject_float_and_bool_strictly() -> None:
    with pytest.raises(TypeError, match="float"):
        to_money(0.1)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="float"):
        to_rate(0.13)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="float"):
        to_quantity(1.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="bool"):
        to_money(True)  # type: ignore[arg-type]


def test_reject_invalid_values() -> None:
    for bad in ("", "   ", "abc", "NaN", "Infinity", Decimal("NaN"), Decimal("Infinity")):
        with pytest.raises(ValueError):
            to_money(bad)  # type: ignore[arg-type]


def test_sum_money_no_binary_drift() -> None:
    assert sum_money(["0.1", "0.2"]) == Decimal("0.30")
    assert sum_money(["19.99", "0.01", "-20.00"]) == ZERO_MONEY
    assert sum_money([]) == ZERO_MONEY


def test_to_rate_and_quantity_precision() -> None:
    assert to_rate("0.00005") == Decimal("0.000050")
    assert to_rate("0.0002555") == Decimal("0.000256")
    assert to_quantity("12.34565") == Decimal("12.3457")


def test_format_cny() -> None:
    assert format_cny("1234567.8") == "¥1,234,567.80"
    assert format_cny("-98.5") == "-¥98.50"
    assert format_cny(0) == "¥0.00"
