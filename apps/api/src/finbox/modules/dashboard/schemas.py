"""Phase 8 老板经营驾驶舱响应模型。"""

from typing import Literal

from pydantic import BaseModel, Field


class DashboardKpis(BaseModel):
    cash_balance: str
    month_revenue: str
    month_cost: str
    month_net_profit: str
    ytd_revenue: str
    ytd_cost: str
    ytd_net_profit: str
    ytd_gross_margin_pct: str
    ar_total: str
    ap_total: str
    ytd_total_tax: str


class PnlTrendPoint(BaseModel):
    period: str
    revenue: str
    cost: str
    expenses: str
    net_profit: str


class CashFlowTrendPoint(BaseModel):
    period: str
    inflow: str
    outflow: str
    net_flow: str
    ending_cash: str


class AgingBucketItem(BaseModel):
    bucket: str
    label: str
    amount: str
    ratio_pct: str


class AgingCounterpartyRow(BaseModel):
    counterparty_id: str
    counterparty_name: str
    total: str
    days_0_30: str
    days_31_60: str
    days_61_90: str
    days_90_plus: str


class AgingSummary(BaseModel):
    account_code: str
    title: str
    as_of_date: str
    total_balance: str
    advance_balance: str
    overdue_90_plus: str
    buckets: list[AgingBucketItem]
    top_counterparties: list[AgingCounterpartyRow] = Field(default_factory=list)


class TaxHealthSnapshot(BaseModel):
    scan_id: str
    period: str
    score: int
    risk_level: str
    high_risk_count: int
    warn_count: int


class DashboardTaxSummary(BaseModel):
    tax_year: int
    vat_payable_ytd: str
    surtax_payable_ytd: str
    cit_payable_ytd: str
    stamp_duty_ytd: str
    iit_withheld_ytd: str
    total_tax_ytd: str
    total_reduction_ytd: str
    latest_health_scan: TaxHealthSnapshot | None = None


class DashboardTodoItem(BaseModel):
    code: str
    severity: Literal["INFO", "WARN", "HIGH"]
    title: str
    count: int
    detail: str
    href: str


class DashboardSubscriptionSummary(BaseModel):
    plan: str
    status: str
    expires_at: str | None = None
    subscription_expired: bool
    days_until_expiry: int | None = None
    books_used: int
    max_books: int
    members_used: int
    max_members: int
    storage_used_mb: str
    storage_quota_mb: int


class DashboardOverviewResponse(BaseModel):
    book_id: str
    book_name: str
    period: str
    months: int
    kpis: DashboardKpis
    pnl_trend: list[PnlTrendPoint]
    cashflow_trend: list[CashFlowTrendPoint]
    ar_aging: AgingSummary
    ap_aging: AgingSummary
    tax_summary: DashboardTaxSummary
    todos: list[DashboardTodoItem]
    subscription: DashboardSubscriptionSummary
