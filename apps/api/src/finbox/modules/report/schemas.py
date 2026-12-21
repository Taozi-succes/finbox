"""账簿穿透查询与公式驱动三大财务报表响应 Schema。"""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from finbox.modules.ledger.schemas import VoucherAuxDisplay

BalanceDirection = Literal["借", "贷", "平"]
ReportPeriodType = Literal["MONTH", "QUARTER", "YTD"]


# ---------------- 六大账簿 ----------------


class ChronologicalLedgerRow(BaseModel):
    voucher_id: uuid.UUID
    line_id: uuid.UUID
    period: str
    voucher_date: date
    voucher_word: str
    voucher_no: int
    voucher_no_display: str
    line_no: int
    status: str
    source_type: str
    account_id: uuid.UUID
    account_code: str
    account_name: str
    summary: str
    aux_display: list[VoucherAuxDisplay] = Field(default_factory=list)
    debit_amount: str
    credit_amount: str


class ChronologicalLedgerResponse(BaseModel):
    period_from: str
    period_to: str
    include_unposted: bool
    total: int
    limit: int
    offset: int
    sum_debit: str
    sum_credit: str
    items: list[ChronologicalLedgerRow]


class TrialBalanceLedgerRow(BaseModel):
    account_id: uuid.UUID
    code: str
    name: str
    parent_id: uuid.UUID | None
    level: int
    category: str
    normal_balance: str
    is_leaf: bool
    opening_debit: str
    opening_credit: str
    period_debit: str
    period_credit: str
    ending_debit: str
    ending_credit: str
    ytd_debit: str
    ytd_credit: str


class TrialBalanceLedgerResponse(BaseModel):
    period_from: str
    period_to: str
    total_opening_debit: str
    total_opening_credit: str
    total_period_debit: str
    total_period_credit: str
    total_ending_debit: str
    total_ending_credit: str
    total_ytd_debit: str
    total_ytd_credit: str
    is_opening_balanced: bool
    is_period_balanced: bool
    is_ending_balanced: bool
    rows: list[TrialBalanceLedgerRow]


class GeneralLedgerRow(BaseModel):
    row_type: Literal["OPENING", "PERIOD_SUBTOTAL", "YTD_SUBTOTAL"]
    period: str
    label: str
    debit_amount: str
    credit_amount: str
    direction: BalanceDirection
    balance: str


class GeneralLedgerAccountBlock(BaseModel):
    account_id: uuid.UUID
    code: str
    name: str
    category: str
    normal_balance: str
    rows: list[GeneralLedgerRow]


class GeneralLedgerResponse(BaseModel):
    period_from: str
    period_to: str
    accounts: list[GeneralLedgerAccountBlock]


class SubsidiaryLedgerRow(BaseModel):
    row_type: Literal["OPENING", "ENTRY", "PERIOD_SUBTOTAL", "YTD_SUBTOTAL"]
    period: str
    voucher_id: uuid.UUID | None = None
    voucher_date: date | None = None
    voucher_no_display: str | None = None
    source_type: str | None = None
    account_code: str | None = None
    account_name: str | None = None
    summary: str
    aux_display: list[VoucherAuxDisplay] = Field(default_factory=list)
    debit_amount: str
    credit_amount: str
    direction: BalanceDirection
    balance: str


class SubsidiaryLedgerResponse(BaseModel):
    account_id: uuid.UUID | None
    account_code: str
    account_name: str
    normal_balance: str
    is_leaf: bool
    period_from: str
    period_to: str
    aux_type: str | None = None
    aux_item_id: uuid.UUID | None = None
    aux_item_name: str | None = None
    opening_direction: BalanceDirection
    opening_balance: str
    total_debit: str
    total_credit: str
    ending_direction: BalanceDirection
    ending_balance: str
    rows: list[SubsidiaryLedgerRow]


class MultiColumnMeta(BaseModel):
    code: str
    name: str
    account_id: uuid.UUID


class MultiColumnParentOption(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    normal_balance: str


class MultiColumnLedgerRow(BaseModel):
    row_type: Literal["OPENING", "ENTRY", "PERIOD_SUBTOTAL", "YTD_SUBTOTAL"]
    period: str
    voucher_id: uuid.UUID | None = None
    voucher_date: date | None = None
    voucher_no_display: str | None = None
    summary: str
    debit_amount: str
    credit_amount: str
    direction: BalanceDirection
    balance: str
    column_amounts: dict[str, str] = Field(default_factory=dict)


class MultiColumnLedgerResponse(BaseModel):
    account_id: uuid.UUID
    account_code: str
    account_name: str
    normal_balance: str
    period_from: str
    period_to: str
    columns: list[MultiColumnMeta]
    available_parents: list[MultiColumnParentOption]
    rows: list[MultiColumnLedgerRow]


class AuxBalanceLedgerRow(BaseModel):
    aux_type: str
    aux_item_id: uuid.UUID
    aux_code: str
    aux_name: str
    account_id: uuid.UUID
    account_code: str
    account_name: str
    normal_balance: str
    opening_debit: str
    opening_credit: str
    period_debit: str
    period_credit: str
    ending_debit: str
    ending_credit: str
    ytd_debit: str
    ytd_credit: str


class AuxBalanceLedgerResponse(BaseModel):
    aux_type: str
    period_from: str
    period_to: str
    total_opening_debit: str
    total_opening_credit: str
    total_period_debit: str
    total_period_credit: str
    total_ending_debit: str
    total_ending_credit: str
    rows: list[AuxBalanceLedgerRow]


# ---------------- 三大财务报表与勾稽 ----------------


class BalanceSheetLine(BaseModel):
    line_no: int
    section: str
    label: str
    formula: str
    account_codes: list[str]
    ending_amount: str
    beginning_amount: str
    is_subtotal: bool = False
    is_total: bool = False


class BalanceSheetResponse(BaseModel):
    standard: str
    report_name: str
    period: str
    year_start_period: str
    assets_lines: list[BalanceSheetLine]
    liabilities_equity_lines: list[BalanceSheetLine]
    assets_ending_total: str
    liabilities_equity_ending_total: str
    assets_beginning_total: str
    liabilities_equity_beginning_total: str
    ending_diff: str
    beginning_diff: str
    is_ending_balanced: bool
    is_beginning_balanced: bool
    unclosed_pnl_ending: str


class StatementPeriodLine(BaseModel):
    line_no: int
    section: str
    label: str
    formula: str
    account_codes: list[str] = Field(default_factory=list)
    cf_buckets: list[str] = Field(default_factory=list)
    current_amount: str
    ytd_amount: str
    is_subtotal: bool = False
    is_total: bool = False


class IncomeStatementResponse(BaseModel):
    standard: str
    report_name: str
    period: str
    period_type: ReportPeriodType
    current_period_label: str
    lines: list[StatementPeriodLine]
    current_net_profit: str
    ytd_net_profit: str


class CashFlowStatementResponse(BaseModel):
    standard: str
    report_name: str
    period: str
    period_type: ReportPeriodType
    current_period_label: str
    lines: list[StatementPeriodLine]
    current_net_increase: str
    ytd_net_increase: str
    current_cash_begin: str
    current_cash_end: str
    ytd_cash_begin: str
    ytd_cash_end: str
    bs_monetary_funds_ending: str
    cash_tie_diff: str
    is_cash_tied: bool


class CashFlowDrilldownItem(BaseModel):
    voucher_id: uuid.UUID
    voucher_line_id: uuid.UUID
    period: str
    voucher_date: date
    voucher_no_display: str
    summary: str
    account_code: str
    account_name: str
    bucket: str
    debit_amount: str
    credit_amount: str
    cash_impact: str


class CashFlowDrilldownResponse(BaseModel):
    period: str
    period_type: ReportPeriodType
    line_no: int
    label: str
    buckets: list[str]
    total_amount: str
    items: list[CashFlowDrilldownItem]


class ReconciliationCheckItem(BaseModel):
    code: str
    label: str
    lhs_label: str
    lhs_amount: str
    rhs_label: str
    rhs_amount: str
    diff: str
    passed: bool
    message: str


class ReportReconciliationResponse(BaseModel):
    period: str
    all_passed: bool
    checks: list[ReconciliationCheckItem]
