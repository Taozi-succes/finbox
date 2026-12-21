"""双准则标准科目表、中国税收政策与报表公式模板校验加载器。"""

import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from finbox.core.config import get_settings

StandardCode = Literal["SMALL_ENTERPRISE", "ENTERPRISE"]
AccountCategoryCode = Literal["ASSET", "LIABILITY", "EQUITY", "COST", "PROFIT_LOSS"]
NormalBalanceCode = Literal["DEBIT", "CREDIT"]
CashFlowFlagCode = Literal["CASH", "NON_CASH"]
AuxTypeCode = Literal["CUSTOMER", "SUPPLIER", "DEPARTMENT", "PROJECT", "EMPLOYEE"]

_FORMULA_CODE_RE = re.compile(r"(?:BAL|NET_DEBIT|NET_CREDIT)\('([0-9A-Za-z]+)'\)")
_CF_BUCKET_RE = re.compile(r"CF\('([A-Z0-9_]+)'\)")

VALID_CASH_FLOW_BUCKETS: frozenset[str] = frozenset(
    {
        "OP_IN_SALES",
        "OP_IN_TAX_REFUND",
        "OP_IN_OTHER",
        "OP_OUT_PURCHASE",
        "OP_OUT_PAYROLL",
        "OP_OUT_TAX",
        "OP_OUT_OTHER",
        "INV_IN_DISPOSAL",
        "INV_IN_RETURN",
        "INV_IN_ASSET",
        "INV_OUT_CAPEX",
        "INV_OUT_INVEST",
        "FIN_IN_EQUITY",
        "FIN_IN_BORROW",
        "FIN_OUT_REPAY",
        "FIN_OUT_INTEREST",
        "FIN_OUT_DIVIDEND",
        "FIN_OUT_OTHER",
    }
)


class AccountSeed(BaseModel):
    code: str
    name: str
    parent_code: str | None = None
    level: int = Field(ge=1)
    category: AccountCategoryCode
    normal_balance: NormalBalanceCode
    is_leaf: bool
    aux_types: list[AuxTypeCode] = Field(default_factory=list)
    cash_flow_flag: CashFlowFlagCode = "NON_CASH"


class ChartOfAccountsSeed(BaseModel):
    standard: StandardCode
    name: str
    version: str
    description: str
    accounts: list[AccountSeed]

    @model_validator(mode="after")
    def _validate_tree(self) -> "ChartOfAccountsSeed":
        by_code: dict[str, AccountSeed] = {}
        for acct in self.accounts:
            if acct.code in by_code:
                raise ValueError(f"科目表 {self.standard} 存在重复编码: {acct.code}")
            by_code[acct.code] = acct

        parent_codes: set[str] = set()
        for acct in self.accounts:
            if acct.parent_code is None:
                if acct.level != 1:
                    raise ValueError(f"顶级科目 {acct.code} 的 level 必须为 1，实际为 {acct.level}")
            else:
                parent = by_code.get(acct.parent_code)
                if parent is None:
                    raise ValueError(f"科目 {acct.code} 的上级科目 {acct.parent_code} 不存在")
                if parent.level != acct.level - 1:
                    raise ValueError(
                        f"科目 {acct.code} 层级({acct.level})与上级 {parent.code}"
                        f" 层级({parent.level})不连续"
                    )
                parent_codes.add(parent.code)

        for acct in self.accounts:
            expected_leaf = acct.code not in parent_codes
            if acct.is_leaf != expected_leaf:
                raise ValueError(
                    f"科目 {acct.code} 的 is_leaf={acct.is_leaf} 与树结构不一致，"
                    f"应为 {expected_leaf}"
                )
        return self


def _assert_no_floats(obj: Any, path: str = "rules") -> None:
    if isinstance(obj, float):
        raise ValueError(f"税收政策参数严禁使用 float，位置: {path} (值={obj!r})")
    if isinstance(obj, dict):
        for key, value in obj.items():
            _assert_no_floats(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_floats(item, f"{path}[{idx}]")


def _assert_numeric_strings_valid(obj: Any, path: str = "rules") -> None:
    if isinstance(obj, str) and re.fullmatch(r"-?\d+(\.\d+)?", obj):
        try:
            Decimal(obj)
        except InvalidOperation as exc:
            raise ValueError(f"非法 Decimal 字符串 {obj!r}，位置: {path}") from exc
    elif isinstance(obj, dict):
        for key, value in obj.items():
            _assert_numeric_strings_valid(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_numeric_strings_valid(item, f"{path}[{idx}]")


class TaxPolicySeed(BaseModel):
    policy_code: str
    version: int = Field(ge=1)
    name: str
    effective_from: date
    effective_to: date | None = None
    is_active: bool = True
    rules: dict[str, Any]

    @model_validator(mode="after")
    def _validate_policy(self) -> "TaxPolicySeed":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError(
                f"政策 {self.policy_code} v{self.version} 失效日期早于生效日期"
            )
        _assert_no_floats(self.rules, f"{self.policy_code}.rules")
        _assert_numeric_strings_valid(self.rules, f"{self.policy_code}.rules")
        return self


class TaxPoliciesBundle(BaseModel):
    schema_version: str
    description: str
    policies: list[TaxPolicySeed]

    @model_validator(mode="after")
    def _validate_unique(self) -> "TaxPoliciesBundle":
        seen: set[tuple[str, int]] = set()
        for policy in self.policies:
            key = (policy.policy_code, policy.version)
            if key in seen:
                raise ValueError(f"税收政策存在重复版本: {key}")
            seen.add(key)
        return self


class ReportLineSeed(BaseModel):
    line_no: int = Field(ge=1)
    section: str
    label: str
    formula: str
    account_codes: list[str] = Field(default_factory=list)


class ReportTemplateSeed(BaseModel):
    standard: StandardCode
    report_type: Literal["BALANCE_SHEET", "INCOME_STATEMENT", "CASH_FLOW"]
    name: str
    lines: list[ReportLineSeed]

    @model_validator(mode="after")
    def _validate_lines(self) -> "ReportTemplateSeed":
        seen_lines: set[int] = set()
        for line in self.lines:
            if line.line_no in seen_lines:
                raise ValueError(f"报表模板 {self.name} 存在重复行号: {line.line_no}")
            seen_lines.add(line.line_no)
        return self


class ReportTemplatesBundle(BaseModel):
    schema_version: str
    description: str
    templates: list[ReportTemplateSeed]


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_chart_of_accounts(
    standard: StandardCode, rules_dir: Path | None = None
) -> ChartOfAccountsSeed:
    base_dir = rules_dir or get_settings().tax_rules_dir
    filename = (
        "chart_of_accounts_small_enterprise.json"
        if standard == "SMALL_ENTERPRISE"
        else "chart_of_accounts_enterprise.json"
    )
    return ChartOfAccountsSeed.model_validate(_read_json(base_dir / filename))


def load_tax_policies(rules_dir: Path | None = None) -> TaxPoliciesBundle:
    base_dir = rules_dir or get_settings().tax_rules_dir
    return TaxPoliciesBundle.model_validate(
        _read_json(base_dir / "china_tax_policies_default.json")
    )


def load_report_templates(rules_dir: Path | None = None) -> ReportTemplatesBundle:
    base_dir = rules_dir or get_settings().tax_rules_dir
    return ReportTemplatesBundle.model_validate(
        _read_json(base_dir / "report_templates_default.json")
    )


def validate_all_seeds(rules_dir: Path | None = None) -> dict[str, Any]:
    """完整校验全部双准则科目表、税收政策及报表公式引用关系。"""
    base_dir = rules_dir or get_settings().tax_rules_dir
    small = load_chart_of_accounts("SMALL_ENTERPRISE", base_dir)
    enterprise = load_chart_of_accounts("ENTERPRISE", base_dir)
    policies = load_tax_policies(base_dir)
    reports = load_report_templates(base_dir)

    coa_codes: dict[str, set[str]] = {
        "SMALL_ENTERPRISE": {a.code for a in small.accounts},
        "ENTERPRISE": {a.code for a in enterprise.accounts},
    }

    for tmpl in reports.templates:
        valid_codes = coa_codes[tmpl.standard]
        for line in tmpl.lines:
            for code in line.account_codes:
                if code not in valid_codes:
                    raise ValueError(
                        f"报表模板 {tmpl.name} 第 {line.line_no} 行引用了不存在的科目: {code}"
                    )
            for code in _FORMULA_CODE_RE.findall(line.formula):
                if code not in valid_codes:
                    raise ValueError(
                        f"报表模板 {tmpl.name} 第 {line.line_no} 行公式引用了不存在的科目: {code}"
                    )
            for bucket in _CF_BUCKET_RE.findall(line.formula):
                if bucket not in VALID_CASH_FLOW_BUCKETS:
                    raise ValueError(
                        f"报表模板 {tmpl.name} 第 {line.line_no} 行引用了无效现金流分类: {bucket}"
                    )

    return {
        "small": small,
        "enterprise": enterprise,
        "policies": policies,
        "reports": reports,
    }


@lru_cache
def get_standards_summary() -> dict[str, Any]:
    """返回供元数据接口展示的准则与税规摘要。"""
    bundle = validate_all_seeds()
    small: ChartOfAccountsSeed = bundle["small"]
    enterprise: ChartOfAccountsSeed = bundle["enterprise"]
    policies: TaxPoliciesBundle = bundle["policies"]
    reports: ReportTemplatesBundle = bundle["reports"]

    return {
        "accounting_standards": [
            {
                "code": coa.standard,
                "name": coa.name,
                "version": coa.version,
                "description": coa.description,
                "total_accounts": len(coa.accounts),
                "leaf_accounts": sum(1 for a in coa.accounts if a.is_leaf),
                "max_level": max(a.level for a in coa.accounts),
            }
            for coa in (small, enterprise)
        ],
        "tax_policies": [
            {
                "policy_code": p.policy_code,
                "version": p.version,
                "name": p.name,
                "effective_from": p.effective_from.isoformat(),
                "effective_to": p.effective_to.isoformat() if p.effective_to else None,
                "is_active": p.is_active,
            }
            for p in policies.policies
        ],
        "report_templates": [
            {
                "standard": t.standard,
                "report_type": t.report_type,
                "name": t.name,
                "line_count": len(t.lines),
            }
            for t in reports.templates
        ],
    }
