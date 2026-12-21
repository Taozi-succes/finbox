"""报表公式 AST 解释器安全性、精度与环检测单元测试。"""

from decimal import Decimal

import pytest

from finbox.core.responses import AccountingInvariantError
from finbox.modules.report.formula_engine import (
    FormulaContext,
    evaluate_template_lines,
    extract_account_codes,
    extract_cf_buckets,
)
from finbox.seeds.loader import ReportLineSeed, load_report_templates


def test_formula_engine_basic_and_out_of_order_lines() -> None:
    lines = [
        ReportLineSeed(
            line_no=10,
            section="TOTAL",
            label="总计",
            formula="LINE(1) + SUM_LINES(2..3) - LINE(4)",
        ),
        ReportLineSeed(
            line_no=1, section="A", label="货币资金", formula="BAL('1001') + BAL('1002')"
        ),
        ReportLineSeed(line_no=2, section="A", label="收入", formula="NET_CREDIT('5001')"),
        ReportLineSeed(line_no=3, section="A", label="未结损益", formula="UNCLOSED_PNL()"),
        ReportLineSeed(line_no=4, section="A", label="费用", formula="NET_DEBIT('5602')"),
        ReportLineSeed(line_no=5, section="C", label="现金净额", formula="CF('OP_IN_SALES')"),
        ReportLineSeed(line_no=6, section="C", label="期初现金", formula="CASH_BEGIN()"),
        ReportLineSeed(line_no=7, section="C", label="期末现金", formula="CASH_END()"),
    ]
    ctx = FormulaContext(
        bal=lambda code: {"1001": Decimal("100.01"), "1002": Decimal("200.02")}.get(
            code, Decimal("0.00")
        ),
        net_credit=lambda code: Decimal("50.10") if code == "5001" else Decimal("0.00"),
        net_debit=lambda code: Decimal("20.03") if code == "5602" else Decimal("0.00"),
        unclosed_pnl=lambda: Decimal("10.00"),
        cf=lambda b: Decimal("99.99") if b == "OP_IN_SALES" else Decimal("0.00"),
        cash_begin=lambda: Decimal("10.00"),
        cash_end=lambda: Decimal("109.99"),
    )
    values = evaluate_template_lines(lines, ctx)
    assert values[1] == Decimal("300.03")
    assert values[10] == Decimal("340.10")
    assert values[5] == Decimal("99.99")
    assert values[6] == Decimal("10.00")
    assert values[7] == Decimal("109.99")


def test_formula_engine_rejects_unsafe_ast_and_cycles() -> None:
    ctx = FormulaContext()

    for bad_formula in (
        "__import__('os').system('echo hi')",
        "1.5 + 2.5",
        "True + 1",
        "UNKNOWN('1001')",
        "BAL(code='1001')",
        "1 / 0",
        "LINE(999)",
        "SUM_LINES(5..1)",
    ):
        with pytest.raises(AccountingInvariantError):
            evaluate_template_lines(
                [ReportLineSeed(line_no=1, section="S", label="bad", formula=bad_formula)],
                ctx,
            )

    cyclic_lines = [
        ReportLineSeed(line_no=1, section="S", label="a", formula="LINE(2)"),
        ReportLineSeed(line_no=2, section="S", label="b", formula="LINE(1)"),
    ]
    with pytest.raises(AccountingInvariantError, match="循环引用"):
        evaluate_template_lines(cyclic_lines, ctx)


def test_all_seed_templates_parse_and_evaluate() -> None:
    bundle = load_report_templates()
    ctx = FormulaContext()
    for tmpl in bundle.templates:
        vals = evaluate_template_lines(tmpl.lines, ctx)
        assert len(vals) == len(tmpl.lines)
        for v in vals.values():
            assert v == Decimal("0.00")
    assert extract_account_codes("BAL('1001') + BAL('1002') + BAL('1001')") == ["1001", "1002"]
    assert extract_cf_buckets("CF('FIN_OUT_INTEREST') + CF('FIN_OUT_DIVIDEND')") == [
        "FIN_OUT_INTEREST",
        "FIN_OUT_DIVIDEND",
    ]
