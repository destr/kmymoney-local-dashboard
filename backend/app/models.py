"""Domain configuration types without I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from fractions import Fraction
from typing import Any, Literal


class AccountRole(StrEnum):
    PORTFOLIO = "portfolio"
    DEPOSIT = "deposit"
    OTHER = "other"


DepositFrequency = Literal["monthly", "quarterly", "semiannual", "end"]
SourceFormat = Literal["xml", "pgp"]
ScopeMode = Literal["portfolio", "deposits", "combined"]


@dataclass
class RoleResolution:
    roles: dict[str, AccountRole] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class DepositParams:
    rate_annual: Fraction
    start_date: date
    end_date: date
    frequency: DepositFrequency
    capitalization: bool
    note: str = ""


@dataclass
class AppConfig:
    roles: dict[str, str] = field(default_factory=dict)
    deposits: dict[str, DepositParams] = field(default_factory=dict)
    settings: dict[str, Any] = field(default_factory=dict)


@dataclass
class RawAccount:
    id: str
    parent_id: str
    type_code: str
    name: str
    currency: str
    opened: date | None


@dataclass
class RawSecurity:
    id: str
    name: str
    symbol: str
    type_code: str
    trading_currency: str


@dataclass
class RawCurrency:
    id: str
    name: str
    symbol: str
    type_code: str = ""


@dataclass
class RawPrice:
    date: date | None
    price: Fraction
    source: str


@dataclass
class RawPricePair:
    from_id: str
    to_id: str
    prices: tuple[RawPrice, ...]


@dataclass
class RawSplit:
    id: str
    account_id: str
    value: Fraction
    shares: Fraction
    price: Fraction
    action: str
    memo: str


@dataclass
class RawTransaction:
    id: str
    post_date: date | None
    entry_date: date | None
    commodity: str
    memo: str
    splits: tuple[RawSplit, ...]


@dataclass
class RawFile:
    file_version: str
    base_currency: str
    accounts: tuple[RawAccount, ...]
    securities: tuple[RawSecurity, ...]
    currencies: tuple[RawCurrency, ...]
    prices: tuple[RawPricePair, ...]
    transactions: tuple[RawTransaction, ...]
    data_min: date | None
    data_max: date | None
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class Quote:
    kind: Literal["price", "fx"]
    key: str
    value: Fraction
    date: date
    source: str


@dataclass
class ImportReport:
    source_format: SourceFormat
    file_version: str
    base_currency: str
    data_min: date | None
    data_max: date | None
    counts: dict[str, int]
    action_counts: dict[str, int]
    warnings: tuple[str, ...] = ()


class TxKind(StrEnum):
    BUY = "buy"
    SELL = "sell"
    DIVIDEND = "dividend"
    COUPON = "coupon"
    DEPOSIT_INTEREST = "deposit_interest"
    TRANSFER = "transfer"
    CORPORATE_SPLIT = "corporate_split"
    CORPORATE_ADD = "corporate_add"
    OTHER_INCOME = "other_income"
    FEE = "fee"
    TAX = "tax"
    UNKNOWN = "unknown"


@dataclass
class TxClassification:
    tx_id: str
    kind: TxKind
    security_id: str | None
    warnings: list[str] = field(default_factory=list)


@dataclass
class FlowRow:
    date: date
    tx_id: str
    amount: Fraction
    kind: Literal["contribution", "withdrawal"]


@dataclass
class ComponentRow:
    date: date | None
    tx_id: str | None
    account_id: str
    entity_type: str
    entity_id: str
    operation_type: str
    label: str
    amount: Fraction
    tax: Fraction = Fraction(0)
    fee: Fraction = Fraction(0)
    shares: Fraction | None = None
    price: Fraction | None = None


LEDGER_COMPONENT_KEYS = (
    "dividends",
    "deposit_interest",
    "realized_pnl",
    "unrealized_pnl",
    "fx_effect",
    "other_income",
    "fees",
    "taxes",
)


@dataclass
class LedgerResult:
    start: date | None
    end: date
    v_start: Fraction | None
    v_end: Fraction | None
    contributions: Fraction
    withdrawals: Fraction
    external_flows: list[FlowRow]
    components: dict[str, Fraction]
    component_rows: dict[str, list[ComponentRow]]
    warnings: list[str]
    entity_v_start: dict[tuple[str, str], Fraction | None] = field(
        default_factory=dict
    )
    entity_v_end: dict[tuple[str, str], Fraction | None] = field(
        default_factory=dict
    )
    open_cost_basis: dict[str, Fraction] = field(default_factory=dict)
    deposit_principal: dict[str, Fraction] = field(default_factory=dict)


@dataclass(frozen=True)
class PeriodWindow:
    start_exclusive: date | None
    end: date
    start_label: date | None
    end_requested: date | None


@dataclass
class PositionRow:
    entity_id: str
    entity_type: str
    name: str
    v_start: Fraction | None
    v_end: Fraction | None
    dividends: Fraction
    deposit_interest: Fraction
    realized_pnl: Fraction
    unrealized_pnl: Fraction
    fx_effect: Fraction
    fees: Fraction
    taxes: Fraction
    other: Fraction
    result: Fraction
    share_of_result: Fraction | None


@dataclass
class ResultSummary:
    scope: ScopeMode
    window: PeriodWindow
    v_start: Fraction | None
    v_end: Fraction | None
    contributions: Fraction
    withdrawals: Fraction
    absolute_result: Fraction | None
    xirr: float | None
    components: dict[str, Fraction | None]
    positions: list[PositionRow]
    warnings: list[str]


@dataclass
class PeriodRow:
    period_start: date
    period_end: date
    v_start: Fraction | None
    v_end: Fraction | None
    contributions: Fraction
    withdrawals: Fraction
    result: Fraction | None
    xirr: float | None


@dataclass
class MonthlyPassiveRow:
    month: str
    gross: Fraction
    net: Fraction | None
    tax: Fraction
    status: Literal["fact", "estimate"]


@dataclass
class CalendarEvent:
    date: date
    kind: Literal["dividend", "coupon", "deposit_interest", "deposit_end"]
    entity_type: Literal["security", "deposit"]
    entity_id: str
    name: str
    amount: Fraction
    status: Literal["estimate"]
    source: Literal["history", "params"]


@dataclass
class PassiveFacts:
    trailing_gross: Fraction
    trailing_net: Fraction
    trailing_tax: Fraction
    trailing_fees: Fraction
    dividends_gross: Fraction
    coupons_gross: Fraction
    deposit_interest_gross: Fraction
    monthly_average_gross: Fraction
    monthly: list[MonthlyPassiveRow]


@dataclass
class PassiveForecast:
    gross_total: Fraction
    monthly: list[MonthlyPassiveRow]
    calendar: list[CalendarEvent]


@dataclass
class PassiveItemRow:
    entity_type: Literal["security", "deposit"]
    entity_id: str
    name: str
    kind: Literal["dividend", "coupon", "deposit_interest", "none"]
    payments_per_year: int | None
    last_payment_date: date | None
    last_payment_gross: Fraction | None
    trailing_gross: Fraction
    trailing_net: Fraction
    trailing_tax: Fraction
    yield_on_cost: Fraction | None
    next_expected_date: date | None
    next_expected_gross: Fraction | None
    forecast_12m_gross: Fraction
    status: Literal[
        "ok", "estimate_by_history", "no_history", "matured", "no_params"
    ]


@dataclass
class PassiveIncomeReport:
    as_of: date
    fact_window_start: date
    forecast_window_end: date
    facts: PassiveFacts
    forecast: PassiveForecast
    items: list[PassiveItemRow]
    warnings: list[str]
