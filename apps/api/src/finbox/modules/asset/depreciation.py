"""固定资产折旧纯 Decimal 计算引擎（支持年限平均法及加速折旧）。"""

from decimal import Decimal

from finbox.core.money import ZERO_MONEY, to_money
from finbox.models.asset import DepreciationMethod, FixedAssetStatus

DEFAULT_USEFUL_LIFE_MONTHS: dict[str, int] = {
    "BUILDING": 240,
    "MACHINERY": 120,
    "FURNITURE": 60,
    "VEHICLE": 48,
    "ELECTRONICS": 36,
    "OTHER": 60,
}


def compute_salvage_value(original_value: Decimal, salvage_rate: Decimal) -> Decimal:
    """计算预计净残值（保留 2 位小数且严格小于原值）。"""
    orig = to_money(original_value)
    val = to_money(orig * salvage_rate)
    if val >= orig:
        return ZERO_MONEY
    return val


def remaining_depreciable_amount(
    *,
    original_value: Decimal,
    salvage_value: Decimal,
    accumulated_depreciation: Decimal,
    impairment_reserve: Decimal = ZERO_MONEY,
) -> Decimal:
    """计算尚可计提折旧总额（净值扣除预计净残值与减值准备）。"""
    rem = (
        to_money(original_value)
        - to_money(salvage_value)
        - to_money(impairment_reserve)
        - to_money(accumulated_depreciation)
    )
    return rem if rem > ZERO_MONEY else ZERO_MONEY


def is_asset_eligible_for_period(
    *,
    status: str,
    depreciation_method: str,
    start_depreciation_period: str,
    disposal_period: str | None,
    original_value: Decimal,
    salvage_value: Decimal,
    accumulated_depreciation: Decimal,
    impairment_reserve: Decimal,
    period: str,
) -> bool:
    """判断固定资产卡片在指定会计期间是否应计提折旧（当月增加次月起提，当月减少当月照提）。"""
    if depreciation_method == DepreciationMethod.NONE.value:
        return False
    if start_depreciation_period > period:
        return False
    if not (
        status == FixedAssetStatus.ACTIVE.value
        or (
            status in {FixedAssetStatus.DISPOSED.value, FixedAssetStatus.SCRAPPED.value}
            and disposal_period == period
        )
    ):
        return False
    rem = remaining_depreciable_amount(
        original_value=original_value,
        salvage_value=salvage_value,
        accumulated_depreciation=accumulated_depreciation,
        impairment_reserve=impairment_reserve,
    )
    return rem > ZERO_MONEY


def compute_monthly_depreciation(
    *,
    method: str,
    original_value: Decimal,
    salvage_value: Decimal,
    accumulated_depreciation: Decimal,
    impairment_reserve: Decimal = ZERO_MONEY,
    useful_life_months: int,
    depreciated_months: int,
) -> Decimal:
    """按未来适用法计算当月应提折旧额，末月自动抹平尾差至预计净残值。"""
    rem = remaining_depreciable_amount(
        original_value=original_value,
        salvage_value=salvage_value,
        accumulated_depreciation=accumulated_depreciation,
        impairment_reserve=impairment_reserve,
    )
    if method == DepreciationMethod.NONE.value or rem <= ZERO_MONEY:
        return ZERO_MONEY

    remaining_months = useful_life_months - depreciated_months
    if remaining_months <= 1:
        return rem

    if method == DepreciationMethod.STRAIGHT_LINE.value:
        raw = to_money(rem / Decimal(remaining_months))
    elif method == DepreciationMethod.DOUBLE_DECLINING.value:
        if remaining_months <= 24:
            raw = to_money(rem / Decimal(remaining_months))
        else:
            net_value = (
                to_money(original_value)
                - to_money(accumulated_depreciation)
                - to_money(impairment_reserve)
            )
            years = Decimal(useful_life_months) / Decimal("12")
            raw = to_money(net_value * Decimal("2") / years / Decimal("12"))
    elif method == DepreciationMethod.SUM_OF_YEARS.value:
        total_years = max(1, (useful_life_months + 11) // 12)
        sum_years = Decimal(total_years * (total_years + 1) // 2)
        current_year_idx = min(total_years - 1, max(0, depreciated_months // 12))
        weight = Decimal(total_years - current_year_idx)
        base = max(
            ZERO_MONEY,
            to_money(original_value) - to_money(salvage_value) - to_money(impairment_reserve),
        )
        raw = to_money(base * weight / sum_years / Decimal("12"))
    else:
        return ZERO_MONEY

    if raw < ZERO_MONEY:
        return ZERO_MONEY
    return min(rem, raw)
