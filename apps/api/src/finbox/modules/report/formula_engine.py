"""安全、纯 Decimal 的财务报表 AST 公式解释器（严禁 eval 与 float）。"""

import ast
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import AccountingInvariantError
from finbox.seeds.loader import ReportLineSeed

_SUM_RANGE_RE = re.compile(r"\bSUM_LINES\(\s*(\d+)\s*\.\.\s*(\d+)\s*\)")
_CF_BUCKET_RE = re.compile(r"CF\('([A-Z0-9_]+)'\)")
_ACCT_CODE_RE = re.compile(r"(?:BAL|NET_DEBIT|NET_CREDIT)\('([0-9A-Za-z]+)'\)")


def _zero() -> Decimal:
    return ZERO_MONEY


def _zero_str(_arg: str) -> Decimal:
    return ZERO_MONEY


@dataclass(slots=True)
class FormulaContext:
    """报表公式取数上下文回调集合。"""

    bal: Callable[[str], Decimal] = field(default=_zero_str)
    net_debit: Callable[[str], Decimal] = field(default=_zero_str)
    net_credit: Callable[[str], Decimal] = field(default=_zero_str)
    unclosed_pnl: Callable[[], Decimal] = field(default=_zero)
    cf: Callable[[str], Decimal] = field(default=_zero_str)
    cash_begin: Callable[[], Decimal] = field(default=_zero)
    cash_end: Callable[[], Decimal] = field(default=_zero)


def extract_cf_buckets(formula: str) -> list[str]:
    """从公式文本中提取引用的全部现金流量分类键（保持去重顺序）。"""
    return list(dict.fromkeys(_CF_BUCKET_RE.findall(formula)))


def extract_account_codes(formula: str) -> list[str]:
    """从公式文本中提取引用的全部会计科目编码（保持去重顺序）。"""
    return list(dict.fromkeys(_ACCT_CODE_RE.findall(formula)))


def _parse_formula(formula: str) -> ast.Expression:
    normalized = _SUM_RANGE_RE.sub(r"SUM_LINES(\1, \2)", formula.strip())
    if not normalized:
        raise AccountingInvariantError("报表公式不能为空", error_code="REPORT_FORMULA_ERROR")
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise AccountingInvariantError(
            f"报表公式语法错误: {formula}",
            error_code="REPORT_FORMULA_ERROR",
        ) from exc
    if not isinstance(tree, ast.Expression):
        raise AccountingInvariantError(
            f"不支持的报表公式结构: {formula}",
            error_code="REPORT_FORMULA_ERROR",
        )
    return tree


def _expect_arg_count(func_name: str, args: list[ast.expr], expected: int) -> None:
    if len(args) != expected:
        raise AccountingInvariantError(
            f"公式函数 {func_name} 需要 {expected} 个参数，实际传入 {len(args)} 个",
            error_code="REPORT_FORMULA_ERROR",
        )


def _eval_str_arg(func_name: str, node: ast.expr) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    raise AccountingInvariantError(
        f"公式函数 {func_name} 的参数必须为字符串字面量",
        error_code="REPORT_FORMULA_ERROR",
    )


def _eval_int_arg(func_name: str, node: ast.expr) -> int:
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
    ):
        return node.value
    raise AccountingInvariantError(
        f"公式函数 {func_name} 的参数必须为整数字面量",
        error_code="REPORT_FORMULA_ERROR",
    )


def evaluate_template_lines(
    lines: Sequence[ReportLineSeed],
    ctx: FormulaContext,
) -> dict[int, Decimal]:
    """按模板行定义安全解释执行全部公式，支持任意引用顺序、记忆化与环检测。"""
    line_map: dict[int, ReportLineSeed] = {line.line_no: line for line in lines}
    memo: dict[int, Decimal] = {}
    visiting: set[int] = set()

    def eval_line(line_no: int) -> Decimal:
        if line_no in memo:
            return memo[line_no]
        if line_no not in line_map:
            raise AccountingInvariantError(
                f"报表公式引用了不存在的行次: LINE({line_no})",
                error_code="REPORT_FORMULA_ERROR",
            )
        if line_no in visiting:
            raise AccountingInvariantError(
                f"报表公式存在循环引用，涉及行次: {line_no}",
                error_code="REPORT_FORMULA_CYCLE",
            )
        visiting.add(line_no)
        try:
            tree = _parse_formula(line_map[line_no].formula)
            value = to_money(eval_node(tree.body))
            memo[line_no] = value
            return value
        finally:
            visiting.discard(line_no)

    def eval_node(node: ast.expr) -> Decimal:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (bool, float)):
                raise AccountingInvariantError(
                    f"报表公式严禁使用 bool 或 float 字面量: {node.value!r}",
                    error_code="REPORT_FORMULA_ERROR",
                )
            if isinstance(node.value, int):
                return Decimal(node.value)
            raise AccountingInvariantError(
                f"报表公式不支持的常量类型: {type(node.value).__name__}",
                error_code="REPORT_FORMULA_ERROR",
            )

        if isinstance(node, ast.UnaryOp):
            operand = eval_node(node.operand)
            if isinstance(node.op, ast.UAdd):
                return operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise AccountingInvariantError(
                f"报表公式不支持的一元运算符: {type(node.op).__name__}",
                error_code="REPORT_FORMULA_ERROR",
            )

        if isinstance(node, ast.BinOp):
            left = eval_node(node.left)
            right = eval_node(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == ZERO_MONEY:
                    raise AccountingInvariantError(
                        "报表公式出现除零错误",
                        error_code="REPORT_FORMULA_DIV_ZERO",
                    )
                return left / right
            raise AccountingInvariantError(
                f"报表公式不支持的二元运算符: {type(node.op).__name__}",
                error_code="REPORT_FORMULA_ERROR",
            )

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise AccountingInvariantError(
                    "报表公式仅允许调用白名单顶层函数",
                    error_code="REPORT_FORMULA_ERROR",
                )
            if node.keywords:
                raise AccountingInvariantError(
                    f"公式函数 {node.func.id} 不支持关键字参数",
                    error_code="REPORT_FORMULA_ERROR",
                )
            fn = node.func.id
            args = node.args
            if fn == "BAL":
                _expect_arg_count(fn, args, 1)
                return to_money(ctx.bal(_eval_str_arg(fn, args[0])))
            if fn == "NET_DEBIT":
                _expect_arg_count(fn, args, 1)
                return to_money(ctx.net_debit(_eval_str_arg(fn, args[0])))
            if fn == "NET_CREDIT":
                _expect_arg_count(fn, args, 1)
                return to_money(ctx.net_credit(_eval_str_arg(fn, args[0])))
            if fn == "UNCLOSED_PNL":
                _expect_arg_count(fn, args, 0)
                return to_money(ctx.unclosed_pnl())
            if fn == "CF":
                _expect_arg_count(fn, args, 1)
                return to_money(ctx.cf(_eval_str_arg(fn, args[0])))
            if fn == "CASH_BEGIN":
                _expect_arg_count(fn, args, 0)
                return to_money(ctx.cash_begin())
            if fn == "CASH_END":
                _expect_arg_count(fn, args, 0)
                return to_money(ctx.cash_end())
            if fn == "LINE":
                _expect_arg_count(fn, args, 1)
                return eval_line(_eval_int_arg(fn, args[0]))
            if fn == "SUM_LINES":
                _expect_arg_count(fn, args, 2)
                start_no = _eval_int_arg(fn, args[0])
                end_no = _eval_int_arg(fn, args[1])
                if start_no > end_no:
                    raise AccountingInvariantError(
                        f"SUM_LINES 范围非法: {start_no}..{end_no}",
                        error_code="REPORT_FORMULA_ERROR",
                    )
                total = ZERO_MONEY
                for target_no in range(start_no, end_no + 1):
                    if target_no in line_map:
                        total += eval_line(target_no)
                return total
            raise AccountingInvariantError(
                f"报表公式调用了未授权的函数: {fn}",
                error_code="REPORT_FORMULA_ERROR",
            )

        raise AccountingInvariantError(
            f"报表公式包含禁止的语法节点: {type(node).__name__}",
            error_code="REPORT_FORMULA_ERROR",
        )

    for line in lines:
        eval_line(line.line_no)
    return memo
