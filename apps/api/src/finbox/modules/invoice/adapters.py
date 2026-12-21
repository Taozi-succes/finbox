"""数电票 OCR 识别与 AI 智能科目推荐可插拔适配器接口。"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol


@dataclass(slots=True)
class OcrParsedResult:
    """OCR 适配器识别返回的原始结构化文本或字段。"""

    text: str
    confidence: Decimal = Decimal("0.00")
    provider: str = "external"
    metadata: dict[str, str] = field(default_factory=dict)


class OcrInvoiceAdapter(Protocol):
    """扫描件 PDF / 图片发票 OCR 识别适配器协议。"""

    name: str
    description: str

    def extract(self, data: bytes, file_name: str) -> OcrParsedResult | None: ...


class NoOpOcrInvoiceAdapter:
    """默认占位 OCR 适配器（不发起外部网络调用）。"""

    name = "noop"
    description = "未配置外部 OCR 引擎（仅解析电子文本型 XML/OFD/PDF）"

    def extract(self, data: bytes, file_name: str) -> OcrParsedResult | None:
        return None


@dataclass(frozen=True, slots=True)
class AccountRecommendation:
    """科目推荐结果。"""

    account_code: str
    reason: str
    confidence: Decimal


class AiAccountRecommender(Protocol):
    """发票智能科目推荐适配器协议。"""

    name: str
    description: str

    def recommend(
        self,
        *,
        accounting_standard: str,
        direction: str,
        goods_names: list[str],
        counterparty_name: str,
        total_amount: Decimal,
    ) -> AccountRecommendation: ...


_INPUT_RULES: tuple[tuple[tuple[str, ...], str, str, str, Decimal], ...] = (
    (
        ("办公", "文具", "耗材", "打印", "硒鼓", "纸张", "电脑配件", "键鼠"),
        "560202",
        "660202",
        "命中办公/耗材关键词",
        Decimal("0.92"),
    ),
    (
        ("房租", "租赁", "租金", "物业", "水电", "供暖", "宽带", "电信", "移动", "联通"),
        "560206",
        "660206",
        "命中租赁/物业/水电关键词",
        Decimal("0.92"),
    ),
    (
        ("差旅", "机票", "火车", "高铁", "铁路", "酒店", "住宿", "客票", "打车", "滴滴", "出行"),
        "560203",
        "660203",
        "命中差旅/交通/住宿关键词",
        Decimal("0.91"),
    ),
    (
        (
            "咨询",
            "审计",
            "律师",
            "法务",
            "代理记账",
            "财税",
            "中介",
            "技术服务",
            "软件服务",
            "云服务",
            "SaaS",
        ),
        "560207",
        "660207",
        "命中中介咨询/技术服务关键词",
        Decimal("0.88"),
    ),
    (
        ("餐饮", "餐费", "招待", "宴请", "酒水", "咖啡", "食品"),
        "560204",
        "660204",
        "命中业务招待/餐饮关键词",
        Decimal("0.90"),
    ),
    (
        ("广告", "推广", "宣传", "投流", "营销", "会展", "展览"),
        "560102",
        "660102",
        "命中广告及业务宣传关键词",
        Decimal("0.89"),
    ),
    (
        ("运输", "快递", "物流", "货运", "配送", "顺丰", "京东物流", "运费"),
        "560105",
        "660105",
        "命中运输/快递物流关键词",
        Decimal("0.89"),
    ),
    (
        ("原材料", "原料", "材料", "钢材", "面料", "元器件", "配件"),
        "1403",
        "1403",
        "命中原材料采购关键词",
        Decimal("0.85"),
    ),
    (
        ("商品", "货品", "库存", "批发", "零售", "成品", "采购"),
        "1405",
        "1405",
        "命中库存商品采购关键词",
        Decimal("0.84"),
    ),
)

_FIXED_ASSET_KEYWORDS: tuple[str, ...] = (
    "设备",
    "电脑",
    "笔记本",
    "服务器",
    "机器",
    "仪器",
    "车辆",
)


class RuleBasedAccountRecommender:
    """内置确定性规则科目推荐器（兼容双会计准则）。"""

    name = "rule_based_builtin"
    description = "内置双准则关键词与金额阈值规则引擎（支持替换为外部 AI 模型）"

    def recommend(
        self,
        *,
        accounting_standard: str,
        direction: str,
        goods_names: list[str],
        counterparty_name: str,
        total_amount: Decimal,
    ) -> AccountRecommendation:
        is_ent = accounting_standard == "ENTERPRISE"
        if direction == "OUTPUT":
            return AccountRecommendation(
                account_code="6001" if is_ent else "5001",
                reason="销项发票默认归集至主营业务收入",
                confidence=Decimal("0.95"),
            )

        corpus = " ".join([*goods_names, counterparty_name]).lower()
        abs_total = abs(total_amount)
        if abs_total >= Decimal("5000.00") and any(
            kw.lower() in corpus for kw in _FIXED_ASSET_KEYWORDS
        ):
            return AccountRecommendation(
                account_code="1601",
                reason="命中设备/电脑类关键词且价税合计≥5,000元，建议评估固定资产",
                confidence=Decimal("0.87"),
            )

        for keywords, small_code, ent_code, reason, confidence in _INPUT_RULES:
            if any(kw.lower() in corpus for kw in keywords):
                return AccountRecommendation(
                    account_code=ent_code if is_ent else small_code,
                    reason=reason,
                    confidence=confidence,
                )

        return AccountRecommendation(
            account_code="660219" if is_ent else "560219",
            reason="未命中专项关键词，默认归集至其他管理费用",
            confidence=Decimal("0.60"),
        )


_ocr_adapter: OcrInvoiceAdapter = NoOpOcrInvoiceAdapter()
_account_recommender: AiAccountRecommender = RuleBasedAccountRecommender()


def get_ocr_adapter() -> OcrInvoiceAdapter:
    return _ocr_adapter


def register_ocr_adapter(adapter: OcrInvoiceAdapter) -> None:
    global _ocr_adapter
    _ocr_adapter = adapter


def get_account_recommender() -> AiAccountRecommender:
    return _account_recommender


def register_account_recommender(recommender: AiAccountRecommender) -> None:
    global _account_recommender
    _account_recommender = recommender


def get_adapter_status() -> dict[str, dict[str, object]]:
    return {
        "ocr": {
            "name": _ocr_adapter.name,
            "configured": _ocr_adapter.name != "noop",
            "description": _ocr_adapter.description,
        },
        "ai_recommender": {
            "name": _account_recommender.name,
            "configured": True,
            "description": _account_recommender.description,
        },
    }
