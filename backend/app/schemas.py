"""Pydantic request/response schemas and exact JSON boundary serializers."""

from __future__ import annotations

from datetime import date
from fractions import Fraction
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from backend.app.models import (
    LEDGER_COMPONENT_KEYS,
    CalendarEvent,
    ComponentRow,
    DepositParams,
    ImportReport,
    MonthlyPassiveRow,
    PassiveIncomeReport,
    PassiveItemRow,
    PeriodRow,
    PositionRow,
    ResultSummary,
)
from backend.app.rational import format_money

ScopeMode = Literal["portfolio", "deposits", "combined"]
PeriodPreset = Literal["all", "current_year", "custom"]
RoleName = Literal["portfolio", "deposit", "other"]
DepositFrequency = Literal["monthly", "quarterly", "semiannual", "end"]
PassiveKind = Literal["dividend", "coupon", "deposit_interest"]
ResultComponent = Literal[
    "dividends",
    "deposit_interest",
    "realized_pnl",
    "unrealized_pnl",
    "fx_effect",
    "other_income",
    "fees",
    "taxes",
    "unexplained",
]


def money(value: Fraction | None) -> str | None:
    """Serialize an exact amount as a 2-decimal-place half-up string."""
    if value is None:
        return None
    return format_money(Fraction(value), 2)


def _finite_decimal(value: Fraction) -> str | None:
    """Exact decimal text for denominators made only of factors 2 and 5."""
    sign = "-" if value < 0 else ""
    numerator = abs(value.numerator)
    denominator = value.denominator
    remainder = denominator
    twos = 0
    fives = 0
    while remainder % 2 == 0:
        remainder //= 2
        twos += 1
    while remainder % 5 == 0:
        remainder //= 5
        fives += 1
    if remainder != 1:
        return None
    digits = max(twos, fives)
    scaled = numerator * (10**digits) // denominator
    whole, fractional = divmod(scaled, 10**digits)
    if digits == 0:
        return f"{sign}{whole}"
    text = f"{sign}{whole}.{fractional:0{digits}d}".rstrip("0")
    return text.rstrip(".") if text.endswith(".") else text


def fraction_text(value: Fraction) -> str:
    """Exact decimal when finite, otherwise ``num/den`` (for rates/config)."""
    text = _finite_decimal(value)
    if text is not None:
        return text
    return f"{value.numerator}/{value.denominator}"


def ratio_text(value: Fraction | None) -> str | None:
    """Serialize a ratio (share/yield) as a decimal string, never as a slash."""
    if value is None:
        return None
    finite = _finite_decimal(value)
    if finite is not None:
        return finite
    text = format_money(Fraction(value), 8).rstrip("0").rstrip(".")
    return text or "0"


def quantity_text(value: Fraction | None) -> str | None:
    """Serialize quantities/prices without losing meaningful fractional digits."""
    if value is None:
        return None
    finite = _finite_decimal(value)
    if finite is not None:
        return finite
    text = format_money(Fraction(value), 8).rstrip("0").rstrip(".")
    return text or "0"


class RolesUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: dict[str, RoleName]


class DepositParamsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rate_annual: str
    start_date: date
    end_date: date
    frequency: DepositFrequency
    capitalization: bool
    note: str = ""

    @field_validator("rate_annual")
    @classmethod
    def _validate_rate(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("rate_annual must be a numeric string")
        try:
            rate = Fraction(text)
        except (ValueError, ZeroDivisionError):
            raise ValueError("rate_annual must be a numeric string") from None
        if rate <= 0:
            raise ValueError("rate_annual must be positive")
        return text

    @model_validator(mode="after")
    def _validate_dates(self) -> DepositParamsRequest:
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date")
        return self

    def to_params(self) -> DepositParams:
        return DepositParams(
            rate_annual=Fraction(self.rate_annual),
            start_date=self.start_date,
            end_date=self.end_date,
            frequency=self.frequency,
            capitalization=self.capitalization,
            note=self.note,
        )


class ImportReportResponse(BaseModel):
    source_format: str
    file_version: str
    base_currency: str
    data_min: str | None
    data_max: str | None
    counts: dict[str, int]
    action_counts: dict[str, int]
    warnings: list[str]


class StatusResponse(BaseModel):
    loaded: bool
    report: ImportReportResponse | None
    data_min: str | None
    data_max: str | None
    base_currency: str | None


class AccountItemResponse(BaseModel):
    id: str
    name: str
    parent_id: str
    type_code: str
    currency: str
    opened: str | None
    role: str
    hint: str


class AccountsResponse(BaseModel):
    accounts: list[AccountItemResponse]
    warnings: list[str]


class RolesUpdateResponse(BaseModel):
    roles: dict[str, str]
    warnings: list[str]


class DepositParamsResponse(BaseModel):
    rate_annual: str
    start_date: str
    end_date: str
    frequency: str
    capitalization: bool
    note: str


class DepositItemResponse(BaseModel):
    account_id: str
    name: str
    balance: str | None
    actual_trailing_gross: str
    forecast_12m_gross: str
    params: DepositParamsResponse | None
    status: str


class DepositsResponse(BaseModel):
    as_of: str
    items: list[DepositItemResponse]


class OkResponse(BaseModel):
    ok: bool


class ConfigResetResponse(BaseModel):
    ok: bool
    roles: dict[str, str]
    warnings: list[str]


class WindowResponse(BaseModel):
    start_exclusive: str | None
    end: str
    start_label: str | None
    end_requested: str | None


class PositionResponse(BaseModel):
    entity_id: str
    entity_type: str
    name: str
    v_start: str | None
    v_end: str | None
    dividends: str
    deposit_interest: str
    realized_pnl: str
    unrealized_pnl: str
    fx_effect: str
    fees: str
    taxes: str
    other: str
    result: str
    share_of_result: str | None


class PeriodResponse(BaseModel):
    period_start: str
    period_end: str
    v_start: str | None
    v_end: str | None
    contributions: str
    withdrawals: str
    result: str | None
    xirr: float | None


class ResultResponse(BaseModel):
    scope: str
    start: str | None
    end: str
    window: WindowResponse
    v_start: str | None
    v_end: str | None
    contributions: str
    withdrawals: str
    absolute_result: str | None
    xirr: float | None
    components: dict[str, str | None]
    positions: list[PositionResponse]
    yearly: list[PeriodResponse]
    warnings: list[str]


class ComponentRowResponse(BaseModel):
    date: str | None
    account_id: str
    entity_type: str
    entity_id: str
    operation_type: str
    label: str
    shares: str | None
    price: str | None
    amount: str
    fee: str
    tax: str
    tx_id: str | None


class DrilldownResponse(BaseModel):
    rows: list[ComponentRowResponse]
    total: str


class MonthlyPassiveRowResponse(BaseModel):
    month: str
    gross: str
    net: str | None
    tax: str
    status: str


class PassiveFactsResponse(BaseModel):
    trailing_gross: str
    trailing_net: str
    trailing_tax: str
    trailing_fees: str
    dividends_gross: str
    coupons_gross: str
    deposit_interest_gross: str
    monthly_average_gross: str
    monthly: list[MonthlyPassiveRowResponse]


class CalendarEventResponse(BaseModel):
    date: str
    kind: str
    entity_type: str
    entity_id: str
    name: str
    amount: str
    status: str
    source: str


class PassiveForecastResponse(BaseModel):
    gross_total: str
    monthly: list[MonthlyPassiveRowResponse]
    calendar: list[CalendarEventResponse]


class PassiveItemResponse(BaseModel):
    entity_type: str
    entity_id: str
    name: str
    kind: str
    payments_per_year: int | None
    last_payment_date: str | None
    last_payment_gross: str | None
    trailing_gross: str
    trailing_net: str
    trailing_tax: str
    yield_on_cost: str | None
    next_expected_date: str | None
    next_expected_gross: str | None
    forecast_12m_gross: str
    status: str


class PassiveIncomeResponse(BaseModel):
    as_of: str
    fact_window_start: str
    forecast_window_end: str
    facts: PassiveFactsResponse
    forecast: PassiveForecastResponse
    items: list[PassiveItemResponse]
    warnings: list[str]


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def serialize_import_report(report: ImportReport) -> dict[str, Any]:
    return {
        "source_format": report.source_format,
        "file_version": report.file_version,
        "base_currency": report.base_currency,
        "data_min": _iso(report.data_min),
        "data_max": _iso(report.data_max),
        "counts": dict(report.counts),
        "action_counts": dict(report.action_counts),
        "warnings": list(report.warnings),
    }


def serialize_deposit_params(params: DepositParams) -> dict[str, Any]:
    return {
        "rate_annual": fraction_text(params.rate_annual),
        "start_date": params.start_date.isoformat(),
        "end_date": params.end_date.isoformat(),
        "frequency": params.frequency,
        "capitalization": params.capitalization,
        "note": params.note,
    }


def serialize_deposit_item(
    item: PassiveItemRow,
    balance: Fraction | None,
    params: DepositParams | None,
) -> dict[str, Any]:
    return {
        "account_id": item.entity_id,
        "name": item.name,
        "balance": money(balance),
        "actual_trailing_gross": money(item.trailing_gross),
        "forecast_12m_gross": money(item.forecast_12m_gross),
        "params": serialize_deposit_params(params) if params is not None else None,
        "status": item.status,
    }


def _serialize_position(row: PositionRow) -> dict[str, Any]:
    return {
        "entity_id": row.entity_id,
        "entity_type": row.entity_type,
        "name": row.name,
        "v_start": money(row.v_start),
        "v_end": money(row.v_end),
        "dividends": money(row.dividends),
        "deposit_interest": money(row.deposit_interest),
        "realized_pnl": money(row.realized_pnl),
        "unrealized_pnl": money(row.unrealized_pnl),
        "fx_effect": money(row.fx_effect),
        "fees": money(row.fees),
        "taxes": money(row.taxes),
        "other": money(row.other),
        "result": money(row.result),
        "share_of_result": ratio_text(row.share_of_result),
    }


def _serialize_period(row: PeriodRow) -> dict[str, Any]:
    return {
        "period_start": row.period_start.isoformat(),
        "period_end": row.period_end.isoformat(),
        "v_start": money(row.v_start),
        "v_end": money(row.v_end),
        "contributions": money(row.contributions),
        "withdrawals": money(row.withdrawals),
        "result": money(row.result),
        "xirr": row.xirr,
    }


def serialize_result(
    summary: ResultSummary,
    yearly: list[PeriodRow],
    extra_warnings: list[str] | None = None,
) -> dict[str, Any]:
    component_keys = list(LEDGER_COMPONENT_KEYS)
    for key in ("unexplained", *summary.components.keys()):
        if key not in component_keys:
            component_keys.append(key)
    components = {
        key: money(summary.components.get(key)) for key in component_keys
    }
    window = summary.window
    warnings = list(summary.warnings)
    if extra_warnings:
        warnings.extend(extra_warnings)
    positions = [
        row
        for row in summary.positions
        if not (
            row.entity_type == "other"
            and row.entity_id == "other"
            and row.result == 0
            and row.v_start is None
            and row.v_end is None
            and row.dividends == 0
            and row.deposit_interest == 0
            and row.realized_pnl == 0
            and row.unrealized_pnl == 0
            and row.fx_effect == 0
            and row.other == 0
            and row.fees == 0
            and row.taxes == 0
        )
    ]
    return {
        "scope": str(summary.scope),
        "start": _iso(window.start_label),
        "end": window.end.isoformat(),
        "window": {
            "start_exclusive": _iso(window.start_exclusive),
            "end": window.end.isoformat(),
            "start_label": _iso(window.start_label),
            "end_requested": _iso(window.end_requested),
        },
        "v_start": money(summary.v_start),
        "v_end": money(summary.v_end),
        "contributions": money(summary.contributions),
        "withdrawals": money(summary.withdrawals),
        "absolute_result": money(summary.absolute_result),
        "xirr": summary.xirr,
        "components": components,
        "positions": [_serialize_position(row) for row in positions],
        "yearly": [_serialize_period(row) for row in yearly],
        "warnings": warnings,
    }


def _serialize_component_row(row: ComponentRow) -> dict[str, Any]:
    return {
        "date": _iso(row.date),
        "account_id": row.account_id,
        "entity_type": row.entity_type,
        "entity_id": row.entity_id,
        "operation_type": row.operation_type,
        "label": row.label,
        "shares": quantity_text(row.shares),
        "price": money(row.price),
        "amount": money(row.amount),
        "fee": money(row.fee),
        "tax": money(row.tax),
        "tx_id": row.tx_id,
    }


def serialize_drilldown(rows: list[ComponentRow]) -> dict[str, Any]:
    total = sum((row.amount for row in rows), Fraction(0))
    return {
        "rows": [_serialize_component_row(row) for row in rows],
        "total": money(total),
    }


def _serialize_monthly(row: MonthlyPassiveRow) -> dict[str, Any]:
    return {
        "month": row.month,
        "gross": money(row.gross),
        "net": money(row.net),
        "tax": money(row.tax),
        "status": row.status,
    }


def _serialize_calendar_event(event: CalendarEvent) -> dict[str, Any]:
    return {
        "date": event.date.isoformat(),
        "kind": event.kind,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "name": event.name,
        "amount": money(event.amount),
        "status": event.status,
        "source": event.source,
    }


def _serialize_passive_item(item: PassiveItemRow) -> dict[str, Any]:
    return {
        "entity_type": item.entity_type,
        "entity_id": item.entity_id,
        "name": item.name,
        "kind": item.kind,
        "payments_per_year": item.payments_per_year,
        "last_payment_date": _iso(item.last_payment_date),
        "last_payment_gross": money(item.last_payment_gross),
        "trailing_gross": money(item.trailing_gross),
        "trailing_net": money(item.trailing_net),
        "trailing_tax": money(item.trailing_tax),
        "yield_on_cost": ratio_text(item.yield_on_cost),
        "next_expected_date": _iso(item.next_expected_date),
        "next_expected_gross": money(item.next_expected_gross),
        "forecast_12m_gross": money(item.forecast_12m_gross),
        "status": item.status,
    }


def serialize_passive_report(report: PassiveIncomeReport) -> dict[str, Any]:
    facts = report.facts
    forecast = report.forecast
    return {
        "as_of": report.as_of.isoformat(),
        "fact_window_start": report.fact_window_start.isoformat(),
        "forecast_window_end": report.forecast_window_end.isoformat(),
        "facts": {
            "trailing_gross": money(facts.trailing_gross),
            "trailing_net": money(facts.trailing_net),
            "trailing_tax": money(facts.trailing_tax),
            "trailing_fees": money(facts.trailing_fees),
            "dividends_gross": money(facts.dividends_gross),
            "coupons_gross": money(facts.coupons_gross),
            "deposit_interest_gross": money(facts.deposit_interest_gross),
            "monthly_average_gross": money(facts.monthly_average_gross),
            "monthly": [_serialize_monthly(row) for row in facts.monthly],
        },
        "forecast": {
            "gross_total": money(forecast.gross_total),
            "monthly": [_serialize_monthly(row) for row in forecast.monthly],
            "calendar": [
                _serialize_calendar_event(event) for event in forecast.calendar
            ],
        },
        "items": [_serialize_passive_item(item) for item in report.items],
        "warnings": list(report.warnings),
    }


__all__ = [
    "AccountItemResponse",
    "AccountsResponse",
    "CalendarEventResponse",
    "ComponentRowResponse",
    "ConfigResetResponse",
    "DepositItemResponse",
    "DepositParamsRequest",
    "DepositParamsResponse",
    "DepositsResponse",
    "DrilldownResponse",
    "ImportReportResponse",
    "MonthlyPassiveRowResponse",
    "OkResponse",
    "PassiveFactsResponse",
    "PassiveForecastResponse",
    "PassiveIncomeResponse",
    "PassiveItemResponse",
    "PeriodResponse",
    "PositionResponse",
    "ResultResponse",
    "RolesUpdateRequest",
    "RolesUpdateResponse",
    "StatusResponse",
    "WindowResponse",
    "fraction_text",
    "money",
    "quantity_text",
    "ratio_text",
    "serialize_deposit_item",
    "serialize_deposit_params",
    "serialize_drilldown",
    "serialize_import_report",
    "serialize_passive_report",
    "serialize_result",
]
