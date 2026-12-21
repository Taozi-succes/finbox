"""双准则标准科目表、中国税收政策与报表公式模板完整性测试。"""

from decimal import Decimal

import pytest

from finbox.seeds.loader import (
    AccountSeed,
    ChartOfAccountsSeed,
    TaxPoliciesBundle,
    get_standards_summary,
    load_chart_of_accounts,
    load_report_templates,
    load_tax_policies,
    validate_all_seeds,
)


def test_validate_all_seeds_passes() -> None:
    bundle = validate_all_seeds()
    small = bundle["small"]
    enterprise = bundle["enterprise"]
    policies = bundle["policies"]
    reports = bundle["reports"]

    assert small.standard == "SMALL_ENTERPRISE"
    assert enterprise.standard == "ENTERPRISE"
    assert len(small.accounts) >= 85
    assert len(enterprise.accounts) >= 95

    small_codes = {a.code for a in small.accounts}
    assert {"1001", "1002", "2211", "2221", "22210101", "22210105", "310415", "5001", "5801"} <= (
        small_codes
    )

    ent_codes = {a.code for a in enterprise.accounts}
    assert {
        "1231",
        "1471",
        "1811",
        "1901",
        "2205",
        "2702",
        "2901",
        "4001",
        "410415",
        "6001",
        "6115",
        "6117",
        "6604",
        "6701",
        "6702",
        "6801",
        "6901",
    } <= ent_codes

    policy_codes = {p.policy_code for p in policies.policies}
    assert policy_codes == {
        "VAT_SMALL_SCALE",
        "VAT_GENERAL",
        "SURTAXES",
        "CIT_CORPORATE",
        "IIT_SALARY",
        "STAMP_DUTY",
    }

    report_keys = {(t.standard, t.report_type) for t in reports.templates}
    assert report_keys == {
        ("SMALL_ENTERPRISE", "BALANCE_SHEET"),
        ("SMALL_ENTERPRISE", "INCOME_STATEMENT"),
        ("SMALL_ENTERPRISE", "CASH_FLOW"),
        ("ENTERPRISE", "BALANCE_SHEET"),
        ("ENTERPRISE", "INCOME_STATEMENT"),
        ("ENTERPRISE", "CASH_FLOW"),
    }


def test_parent_is_leaf_accuracy_and_iit_brackets() -> None:
    for standard in ("SMALL_ENTERPRISE", "ENTERPRISE"):
        coa = load_chart_of_accounts(standard)  # type: ignore[arg-type]
        by_code = {a.code: a for a in coa.accounts}
        for acct in ("2211", "2221", "222101"):
            assert by_code[acct].is_leaf is False
        for acct in ("221101", "22210101", "22210105"):
            assert by_code[acct].is_leaf is True

    policies = load_tax_policies()
    iit = next(p for p in policies.policies if p.policy_code == "IIT_SALARY")
    brackets = iit.rules["brackets"]
    assert len(brackets) == 7
    assert [Decimal(b["quick_deduction"]) for b in brackets] == [
        Decimal("0.00"),
        Decimal("2520.00"),
        Decimal("16920.00"),
        Decimal("31920.00"),
        Decimal("52920.00"),
        Decimal("85920.00"),
        Decimal("181920.00"),
    ]
    assert brackets[-1]["max_income"] is None


def test_reject_invalid_leaf_flag_and_float_policy() -> None:
    with pytest.raises(ValueError, match="is_leaf"):
        ChartOfAccountsSeed(
            standard="SMALL_ENTERPRISE",
            name="bad",
            version="1",
            description="bad",
            accounts=[
                AccountSeed(
                    code="2211",
                    name="应付职工薪酬",
                    parent_code=None,
                    level=1,
                    category="LIABILITY",
                    normal_balance="CREDIT",
                    is_leaf=True,
                ),
                AccountSeed(
                    code="221101",
                    name="工资",
                    parent_code="2211",
                    level=2,
                    category="LIABILITY",
                    normal_balance="CREDIT",
                    is_leaf=True,
                ),
            ],
        )

    with pytest.raises(ValueError, match="float"):
        TaxPoliciesBundle(
            schema_version="1.0",
            description="bad",
            policies=[
                {  # type: ignore[list-item]
                    "policy_code": "VAT_SMALL_SCALE",
                    "version": 1,
                    "name": "bad",
                    "effective_from": "2023-01-01",
                    "rules": {"preferential_rate": 0.01},
                }
            ],
        )


def test_standards_summary_matches_seed_counts() -> None:
    get_standards_summary.cache_clear()
    summary = get_standards_summary()
    small_actual = len(load_chart_of_accounts("SMALL_ENTERPRISE").accounts)
    ent_actual = len(load_chart_of_accounts("ENTERPRISE").accounts)
    standards = {item["code"]: item for item in summary["accounting_standards"]}
    assert standards["SMALL_ENTERPRISE"]["total_accounts"] == small_actual
    assert standards["ENTERPRISE"]["total_accounts"] == ent_actual
    assert len(summary["report_templates"]) == len(load_report_templates().templates)
