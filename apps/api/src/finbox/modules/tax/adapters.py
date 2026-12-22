"""乐企 / 第三方税务开放平台直连可插拔适配器协议。"""

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class TaxSubmissionReceipt:
    """外部税务直连平台申报回执。"""

    accepted: bool
    provider: str
    receipt_no: str
    message: str
    submitted_at: str | None = None


class TaxDirectFilingAdapter(Protocol):
    """电子税局直连 / 乐企 / 第三方财税开放平台适配器协议。"""

    name: str
    description: str

    def submit_filing(
        self,
        *,
        credit_code: str,
        tax_type: str,
        period_key: str,
        payload: dict[str, Any],
    ) -> TaxSubmissionReceipt: ...


class NoOpTaxDirectFilingAdapter:
    """默认占位适配器（不发起任何外部网络请求）。"""

    name = "noop"
    description = (
        "未配置乐企或第三方税务直连凭证；当前默认输出与电子税局完全同口径的"
        " Excel 申报底稿与逐栏填报核对指引包。"
    )

    def submit_filing(
        self,
        *,
        credit_code: str,
        tax_type: str,
        period_key: str,
        payload: dict[str, Any],
    ) -> TaxSubmissionReceipt:
        _ = (credit_code, tax_type, period_key, payload)
        return TaxSubmissionReceipt(
            accepted=False,
            provider=self.name,
            receipt_no="",
            message=(
                "当前环境未接入乐企/税务开放平台直连资质，请下载电子税局同口径 Excel "
                "申报包完成核对与提交后在系统登记申报回执。"
            ),
        )


_tax_adapter: TaxDirectFilingAdapter = NoOpTaxDirectFilingAdapter()


def get_tax_filing_adapter() -> TaxDirectFilingAdapter:
    return _tax_adapter


def register_tax_filing_adapter(adapter: TaxDirectFilingAdapter) -> None:
    global _tax_adapter
    _tax_adapter = adapter


def get_tax_adapter_status() -> dict[str, object]:
    return {
        "direct_filing": {
            "name": _tax_adapter.name,
            "configured": _tax_adapter.name != "noop",
            "mode": "DIRECT_API" if _tax_adapter.name != "noop" else "EXCEL_ASSIST",
            "description": _tax_adapter.description,
        },
        "supported_platforms": [
            "国家税务总局乐企直连平台（预留）",
            "第三方合规税务开放平台（预留）",
            "电子税务局同口径 Excel 预填申报包（内置）",
        ],
    }
