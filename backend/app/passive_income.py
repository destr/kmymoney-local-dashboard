"""Passive income facts, yield on cost, forecasts, and event calendar."""

from __future__ import annotations

import calendar
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Literal

from backend.app.ledger import (
    EMPTY_DATA_ANCHOR,
    calculate_ledger,
)
from backend.app.models import (
    AccountRole,
    AppConfig,
    CalendarEvent,
    ComponentRow,
    DepositParams,
    LedgerResult,
    MonthlyPassiveRow,
    PassiveFacts,
    PassiveForecast,
    PassiveIncomeReport,
    PassiveItemRow,
    RawAccount,
    RawFile,
    ScopeMode,
)
from backend.app.price_book import PriceBook
from backend.app.roles import scope_accounts

PassiveKind = Literal["dividend", "coupon", "deposit_interest"]
ItemKind = Literal["dividend", "coupon", "deposit_interest", "none"]

_DEPOSIT_FREQUENCY_MONTHS = {
    "monthly": 1,
    "quarterly": 3,
    "semiannual": 6,
}
_DEPOSIT_PAYMENTS_PER_YEAR = {
    "monthly": 12,
    "quarterly": 4,
    "semiannual": 2,
    "end": 1,
}


@dataclass
class _IncomeEvent:
    date: date
    kind: PassiveKind
    gross: Fraction
    tax: Fraction
    fee: Fraction
    entity_type: str
    entity_id: str


def _shift_years(day: date, years: int) -> date:
    year = day.year + years
    if year < 1:
        return date.min
    if year > 9999:
        return date.max
    last_day = calendar.monthrange(year, day.month)[1]
    return date(year, day.month, min(day.day, last_day))


def _add_months(day: date, months: int) -> date:
    total = day.year * 12 + (day.month - 1) + months
    year, month_index = divmod(total, 12)
    month = month_index + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def trailing_12_months(as_of: date) -> tuple[date, date]:
    """Inclusive 12-month window ending at ``as_of``."""
    shifted = _shift_years(as_of, -1)
    start = shifted + timedelta(days=1)
    if start > as_of:
        start = as_of
    return start, as_of


def next_12_months(as_of: date) -> tuple[date, date]:
    """Inclusive next 12-month forecast window starting after ``as_of``."""
    start = as_of + timedelta(days=1) if as_of < date.max else date.max
    end = _shift_years(as_of, 1)
    if end < start:
        end = start
    return start, end


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _month_keys(start: date, end: date) -> list[str]:
    keys: list[str] = []
    total = start.year * 12 + (start.month - 1)
    last = end.year * 12 + (end.month - 1)
    while total <= last:
        year, month_index = divmod(total, 12)
        keys.append(f"{year:04d}-{month_index + 1:02d}")
        total += 1
    return keys


def _dated_as_of(raw: RawFile) -> date | None:
    candidates = [
        tx.post_date for tx in raw.transactions if tx.post_date is not None
    ]
    for pair in raw.prices:
        for price in pair.prices:
            if price.date is not None:
                candidates.append(price.date)
    if candidates:
        return max(candidates)
    if raw.data_max is not None:
        return raw.data_max
    return None


def _empty_data_anchor(raw: RawFile) -> date:
    opened = [
        account.opened for account in raw.accounts if account.opened is not None
    ]
    return max(opened) if opened else EMPTY_DATA_ANCHOR


def _is_deposit_account(
    account: RawAccount, roles: Mapping[str, AccountRole | str]
) -> bool:
    role = roles.get(account.id)
    value = role.value if isinstance(role, AccountRole) else role
    if value == AccountRole.DEPOSIT.value:
        return True
    if value is not None:
        return False
    return account.type_code == "2"


def _deposit_schedule(params: DepositParams) -> list[date]:
    if params.frequency == "end":
        return [params.end_date] if params.end_date > params.start_date else []
    step = _DEPOSIT_FREQUENCY_MONTHS[params.frequency]
    dates: list[date] = []
    multiplier = 1
    while True:
        candidate = _add_months(params.start_date, step * multiplier)
        if candidate > params.end_date:
            break
        dates.append(candidate)
        multiplier += 1
    return dates


class PassiveIncomeEngine:
    """Compute trailing facts, yield on cost, forecasts and drill-downs."""

    def __init__(
        self,
        raw: RawFile,
        roles: Mapping[str, AccountRole],
        config: AppConfig,
        price_book: PriceBook,
    ) -> None:
        self.raw = raw
        self.roles = roles
        self.config = config
        self.price_book = price_book

    def _entity_name(self, entity_type: str, entity_id: str) -> str:
        if entity_type == "security":
            security = next(
                (item for item in self.raw.securities if item.id == entity_id), None
            )
            if security is not None:
                return security.name
        else:
            account = next(
                (item for item in self.raw.accounts if item.id == entity_id), None
            )
            if account is not None:
                return account.name
        return entity_id

    def _report(
        self, scope: ScopeMode, as_of: date | None = None
    ) -> tuple[PassiveIncomeReport, LedgerResult | None]:
        if as_of is None:
            detected_as_of = _dated_as_of(self.raw)
            if detected_as_of is None:
                anchor = _empty_data_anchor(self.raw)
                fact_start, _ = trailing_12_months(anchor)
                _, forecast_end = next_12_months(anchor)
                zero = Fraction(0)
                return PassiveIncomeReport(
                    as_of=anchor,
                    fact_window_start=fact_start,
                    forecast_window_end=forecast_end,
                    facts=PassiveFacts(
                        trailing_gross=zero,
                        trailing_net=zero,
                        trailing_tax=zero,
                        trailing_fees=zero,
                        dividends_gross=zero,
                        coupons_gross=zero,
                        deposit_interest_gross=zero,
                        monthly_average_gross=zero,
                        monthly=[],
                    ),
                    forecast=PassiveForecast(
                        gross_total=zero,
                        monthly=[],
                        calendar=[],
                    ),
                    items=[],
                    warnings=[
                        "No dated transactions or prices found in file; "
                        f"empty passive income report anchored at "
                        f"{anchor.isoformat()}"
                    ],
                ), None
            as_of = detected_as_of
        fact_start, _ = trailing_12_months(as_of)
        forecast_start, forecast_end = next_12_months(as_of)

        ledger = calculate_ledger(
            self.raw, self.roles, self.price_book, scope, None, as_of
        )
        warnings = list(ledger.warnings)

        events: list[_IncomeEvent] = []
        for row in ledger.component_rows.get("dividends", []):
            if row.date is None:
                continue
            if row.operation_type == "Dividend":
                kind: PassiveKind = "dividend"
            elif row.operation_type == "IntIncome":
                kind = "coupon"
            else:
                continue
            events.append(
                _IncomeEvent(
                    date=row.date,
                    kind=kind,
                    gross=row.amount,
                    tax=row.tax,
                    fee=row.fee,
                    entity_type="security",
                    entity_id=row.entity_id,
                )
            )
        for row in ledger.component_rows.get("deposit_interest", []):
            if row.date is None:
                continue
            events.append(
                _IncomeEvent(
                    date=row.date,
                    kind="deposit_interest",
                    gross=row.amount,
                    tax=row.tax,
                    fee=row.fee,
                    entity_type="deposit",
                    entity_id=row.entity_id,
                )
            )

        fact_events = [
            event for event in events if fact_start <= event.date <= as_of
        ]

        trailing_gross = sum(
            (event.gross for event in fact_events), Fraction(0)
        )
        trailing_tax = sum((event.tax for event in fact_events), Fraction(0))
        trailing_fees = sum((event.fee for event in fact_events), Fraction(0))
        trailing_net = trailing_gross - trailing_tax - trailing_fees
        dividends_gross = sum(
            (event.gross for event in fact_events if event.kind == "dividend"),
            Fraction(0),
        )
        coupons_gross = sum(
            (event.gross for event in fact_events if event.kind == "coupon"),
            Fraction(0),
        )
        deposit_interest_gross = sum(
            (
                event.gross
                for event in fact_events
                if event.kind == "deposit_interest"
            ),
            Fraction(0),
        )

        fact_buckets: dict[str, list[Fraction]] = {
            key: [Fraction(0), Fraction(0), Fraction(0)]
            for key in _month_keys(fact_start, as_of)
        }
        for event in fact_events:
            bucket = fact_buckets.get(_month_key(event.date))
            if bucket is None:
                continue
            bucket[0] += event.gross
            bucket[1] += event.tax
            bucket[2] += event.fee
        fact_monthly = [
            MonthlyPassiveRow(
                month=month,
                gross=values[0],
                net=values[0] - values[1] - values[2],
                tax=values[1],
                status="fact",
            )
            for month, values in fact_buckets.items()
        ]
        facts = PassiveFacts(
            trailing_gross=trailing_gross,
            trailing_net=trailing_net,
            trailing_tax=trailing_tax,
            trailing_fees=trailing_fees,
            dividends_gross=dividends_gross,
            coupons_gross=coupons_gross,
            deposit_interest_gross=deposit_interest_gross,
            monthly_average_gross=trailing_gross / 12,
            monthly=fact_monthly,
        )

        entity_facts: dict[tuple[str, str], list[Fraction]] = {}
        for event in fact_events:
            key = (event.entity_type, event.entity_id)
            stats = entity_facts.setdefault(
                key, [Fraction(0), Fraction(0), Fraction(0)]
            )
            stats[0] += event.gross
            stats[1] += event.tax
            stats[2] += event.fee

        def _entity_stats(entity_type: str, entity_id: str) -> tuple[
            Fraction, Fraction, Fraction, Fraction
        ]:
            stats = entity_facts.get((entity_type, entity_id))
            if stats is None:
                return Fraction(0), Fraction(0), Fraction(0), Fraction(0)
            gross, tax, fee = stats
            return gross, gross - tax - fee, tax, fee

        calendar_events: list[CalendarEvent] = []
        items: list[PassiveItemRow] = []

        security_events: dict[str, list[_IncomeEvent]] = {}
        for event in events:
            if event.entity_type == "security":
                security_events.setdefault(event.entity_id, []).append(event)
        cost_basis = ledger.open_cost_basis
        security_ids = set(cost_basis) | set(security_events)
        for key in ledger.entity_v_start:
            if key[0] == "security":
                security_ids.add(key[1])
        for key in ledger.entity_v_end:
            if key[0] == "security":
                security_ids.add(key[1])

        recent_start = _shift_years(as_of, -3) + timedelta(days=1)
        for security_id in sorted(security_ids):
            name = self._entity_name("security", security_id)
            all_events = sorted(
                security_events.get(security_id, []),
                key=lambda event: event.date,
            )
            positive = [event for event in all_events if event.gross > 0]
            trailing_gross_item, trailing_net_item, trailing_tax_item, _ = (
                _entity_stats("security", security_id)
            )
            cost = cost_basis.get(security_id)
            yield_on_cost = (
                trailing_gross_item / cost
                if cost is not None and cost > 0
                else None
            )
            item_events: list[tuple[date, Fraction]] = []

            if not positive:
                kind: ItemKind = all_events[-1].kind if all_events else "none"
                status: Literal[
                    "ok", "estimate_by_history", "no_history", "matured", "no_params"
                ] = "no_history"
                payments_per_year: int | None = None
                last_payment_date: date | None = None
                last_payment_gross: Fraction | None = None
            else:
                last_payment = positive[-1]
                kind = last_payment.kind
                recent = [
                    event
                    for event in positive
                    if recent_start <= event.date <= as_of
                ]
                basis = recent if recent else positive
                expected_months = sorted(
                    {event.date.month for event in basis}
                )
                payments_per_year = len(expected_months)
                last_payment_date = last_payment.date
                last_payment_gross = last_payment.gross
                for month_key in _month_keys(forecast_start, forecast_end):
                    year_text, month_text = month_key.split("-")
                    year = int(year_text)
                    month = int(month_text)
                    if month not in expected_months:
                        continue
                    last_day = calendar.monthrange(year, month)[1]
                    event_date = date(
                        year, month, min(last_payment.date.day, last_day)
                    )
                    if not (forecast_start <= event_date <= forecast_end):
                        continue
                    calendar_events.append(
                        CalendarEvent(
                            date=event_date,
                            kind=kind,
                            entity_type="security",
                            entity_id=security_id,
                            name=name,
                            amount=last_payment.gross,
                            status="estimate",
                            source="history",
                        )
                    )
                    item_events.append((event_date, last_payment.gross))
                status = (
                    "ok"
                    if any(
                        fact_start <= event.date <= as_of
                        for event in positive
                    )
                    else "estimate_by_history"
                )

            forecast_gross = sum(
                (amount for _, amount in item_events), Fraction(0)
            )
            next_date, next_gross = (
                item_events[0] if item_events else (None, None)
            )
            items.append(
                PassiveItemRow(
                    entity_type="security",
                    entity_id=security_id,
                    name=name,
                    kind=kind,
                    payments_per_year=payments_per_year,
                    last_payment_date=last_payment_date,
                    last_payment_gross=last_payment_gross,
                    trailing_gross=trailing_gross_item,
                    trailing_net=trailing_net_item,
                    trailing_tax=trailing_tax_item,
                    yield_on_cost=yield_on_cost,
                    next_expected_date=next_date,
                    next_expected_gross=next_gross,
                    forecast_12m_gross=forecast_gross,
                    status=status,
                )
            )

        deposit_ids: list[str] = []
        scope_ids = scope_accounts(self.roles, scope)
        accounts_by_id = {account.id: account for account in self.raw.accounts}
        for account_id in sorted(scope_ids):
            account = accounts_by_id.get(account_id)
            if account is not None and _is_deposit_account(account, self.roles):
                deposit_ids.append(account_id)
        principals = ledger.deposit_principal
        deposit_events: dict[str, list[_IncomeEvent]] = {}
        for event in events:
            if event.entity_type == "deposit":
                deposit_events.setdefault(event.entity_id, []).append(event)

        for account_id in deposit_ids:
            account = accounts_by_id.get(account_id)
            name = account.name if account is not None else account_id
            all_events = sorted(
                deposit_events.get(account_id, []),
                key=lambda event: event.date,
            )
            positive = [event for event in all_events if event.gross > 0]
            trailing_gross_item, trailing_net_item, trailing_tax_item, _ = (
                _entity_stats("deposit", account_id)
            )
            principal = principals.get(account_id, Fraction(0))
            yield_on_cost = (
                trailing_gross_item / principal if principal > 0 else None
            )
            last_payment_date = positive[-1].date if positive else None
            last_payment_gross = positive[-1].gross if positive else None
            params = self.config.deposits.get(account_id)
            item_events = []

            if params is None:
                status = "no_params"
                payments_per_year = None
            elif params.end_date <= as_of:
                status = "matured"
                payments_per_year = _DEPOSIT_PAYMENTS_PER_YEAR.get(
                    params.frequency
                )
            else:
                status = "ok"
                payments_per_year = _DEPOSIT_PAYMENTS_PER_YEAR.get(
                    params.frequency
                )
                raw_balance = ledger.entity_v_end.get(
                    ("deposit", account_id), Fraction(0)
                )
                balance = (
                    raw_balance if raw_balance is not None else Fraction(0)
                )
                rate = params.rate_annual / 100
                window_cap = min(params.end_date, forecast_end)
                previous = params.start_date
                for payment_date in _deposit_schedule(params):
                    if payment_date <= as_of:
                        previous = payment_date
                        continue
                    if payment_date > window_cap:
                        break
                    days = (payment_date - previous).days
                    accrual = balance * rate * Fraction(days, 365)
                    item_events.append((payment_date, accrual))
                    calendar_events.append(
                        CalendarEvent(
                            date=payment_date,
                            kind="deposit_interest",
                            entity_type="deposit",
                            entity_id=account_id,
                            name=name,
                            amount=accrual,
                            status="estimate",
                            source="params",
                        )
                    )
                    if params.capitalization:
                        balance += accrual
                    previous = payment_date
                if forecast_start <= params.end_date <= forecast_end:
                    calendar_events.append(
                        CalendarEvent(
                            date=params.end_date,
                            kind="deposit_end",
                            entity_type="deposit",
                            entity_id=account_id,
                            name=name,
                            amount=balance,
                            status="estimate",
                            source="params",
                        )
                    )

            forecast_gross = sum(
                (amount for _, amount in item_events), Fraction(0)
            )
            next_date, next_gross = (
                item_events[0] if item_events else (None, None)
            )
            items.append(
                PassiveItemRow(
                    entity_type="deposit",
                    entity_id=account_id,
                    name=name,
                    kind="deposit_interest",
                    payments_per_year=payments_per_year,
                    last_payment_date=last_payment_date,
                    last_payment_gross=last_payment_gross,
                    trailing_gross=trailing_gross_item,
                    trailing_net=trailing_net_item,
                    trailing_tax=trailing_tax_item,
                    yield_on_cost=yield_on_cost,
                    next_expected_date=next_date,
                    next_expected_gross=next_gross,
                    forecast_12m_gross=forecast_gross,
                    status=status,
                )
            )

        calendar_events.sort(
            key=lambda event: (
                event.date,
                event.entity_type,
                event.entity_id,
                event.kind,
            )
        )
        forecast_buckets: dict[str, Fraction] = {
            key: Fraction(0)
            for key in _month_keys(forecast_start, forecast_end)
        }
        for event in calendar_events:
            if event.kind == "deposit_end":
                continue
            key = _month_key(event.date)
            if key in forecast_buckets:
                forecast_buckets[key] += event.amount
        forecast_monthly = [
            MonthlyPassiveRow(
                month=month,
                gross=gross,
                net=None,
                tax=Fraction(0),
                status="estimate",
            )
            for month, gross in forecast_buckets.items()
        ]
        forecast = PassiveForecast(
            gross_total=sum(forecast_buckets.values(), Fraction(0)),
            monthly=forecast_monthly,
            calendar=calendar_events,
        )
        return (
            PassiveIncomeReport(
                as_of=as_of,
                fact_window_start=fact_start,
                forecast_window_end=forecast_end,
                facts=facts,
                forecast=forecast,
                items=items,
                warnings=warnings,
            ),
            ledger,
        )

    def report(
        self, scope: ScopeMode, as_of: date | None = None
    ) -> PassiveIncomeReport:
        return self._report(scope, as_of)[0]

    def report_with_ledger(
        self, scope: ScopeMode, as_of: date | None = None
    ) -> tuple[PassiveIncomeReport, LedgerResult | None]:
        return self._report(scope, as_of)

    def drilldown(
        self,
        scope: ScopeMode,
        start_inclusive: date,
        end_inclusive: date,
        kind: PassiveKind | None = None,
        entity_id: str | None = None,
    ) -> list[ComponentRow]:
        if kind not in (None, "dividend", "coupon", "deposit_interest"):
            raise ValueError(f"Unknown passive income kind: {kind!r}")
        ledger = calculate_ledger(
            self.raw, self.roles, self.price_book, scope, None, end_inclusive
        )
        selected: list[ComponentRow] = []
        if kind in (None, "dividend"):
            selected.extend(
                row
                for row in ledger.component_rows.get("dividends", [])
                if row.operation_type == "Dividend"
            )
        if kind in (None, "coupon"):
            selected.extend(
                row
                for row in ledger.component_rows.get("dividends", [])
                if row.operation_type == "IntIncome"
            )
        if kind in (None, "deposit_interest"):
            selected.extend(ledger.component_rows.get("deposit_interest", []))
        rows = [
            row
            for row in selected
            if row.date is not None
            and start_inclusive <= row.date <= end_inclusive
        ]
        if entity_id is not None:
            rows = [row for row in rows if row.entity_id == entity_id]
        rows.sort(
            key=lambda row: (
                row.date or date.min,
                row.tx_id or "",
                row.account_id or "",
            )
        )
        return rows


__all__ = [
    "PassiveIncomeEngine",
    "next_12_months",
    "trailing_12_months",
]
