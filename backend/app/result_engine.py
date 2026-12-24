"""Result identity, XIRR, decomposition residual, and drill-downs."""

from __future__ import annotations

import calendar
from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction
import math
from typing import Literal

from backend.app.ledger import calculate_ledger, calculate_yearly
from backend.app.models import (
    AccountRole,
    ComponentRow,
    LEDGER_COMPONENT_KEYS,
    LedgerResult,
    PeriodRow,
    PeriodWindow,
    PositionRow,
    RawFile,
    ResultSummary,
    ScopeMode,
)
from backend.app.price_book import PriceBook

_POSITION_COMPONENTS = (
    "dividends",
    "deposit_interest",
    "realized_pnl",
    "unrealized_pnl",
    "fx_effect",
    "other",
    "fees",
    "taxes",
)

_COMPONENT_FIELD = {
    "dividends": "dividends",
    "deposit_interest": "deposit_interest",
    "realized_pnl": "realized_pnl",
    "unrealized_pnl": "unrealized_pnl",
    "fx_effect": "fx_effect",
    "other_income": "other",
    "fees": "fees",
    "taxes": "taxes",
}

_RESIDUAL_ENTITY = ("other", "other")


def _xirr_for(
    start: date | None,
    end: date,
    v_start: Fraction | None,
    v_end: Fraction | None,
    external_flows: list,
) -> float | None:
    """Build dated cash flows from a ledger window and solve XIRR."""
    if v_start is None or v_end is None:
        return None
    flows: list[tuple[date, Fraction]] = []
    if start is not None:
        flows.append((start, -v_start))
    for flow in external_flows:
        if flow.kind == "contribution":
            flows.append((flow.date, -flow.amount))
        else:
            flows.append((flow.date, flow.amount))
    flows.append((end, v_end))
    return xirr(flows)


def resolve_period(
    data_min: date,
    data_max: date,
    preset: Literal["all", "current_year", "custom"],
    start: date | None = None,
    end: date | None = None,
) -> PeriodWindow:
    """Resolve a period preset into an exclusive-start ledger window."""
    if preset == "all":
        return PeriodWindow(
            start_exclusive=None,
            end=data_max,
            start_label=data_min,
            end_requested=None,
        )
    if preset == "current_year":
        return PeriodWindow(
            start_exclusive=date(data_max.year - 1, 12, 31),
            end=data_max,
            start_label=date(data_max.year, 1, 1),
            end_requested=None,
        )
    if preset == "custom":
        if start is None or end is None:
            raise ValueError("Custom period requires both start and end dates")
        if start > end:
            raise ValueError(
                f"Custom period start {start.isoformat()} is after end {end.isoformat()}"
            )
        clamp_requested: date | None = None
        clamped_end = end
        if end > data_max:
            clamped_end = data_max
            clamp_requested = end
        return PeriodWindow(
            start_exclusive=start - timedelta(days=1),
            end=clamped_end,
            start_label=start,
            end_requested=clamp_requested,
        )
    raise ValueError(f"Unknown period preset: {preset!r}")


def _days_in_year(year: int) -> int:
    return 366 if calendar.isleap(year) else 365


def _year_fraction(start: date, end: date) -> float:
    """Actual/Actual (ISDA) year fraction used as the XIRR exponent."""
    if end <= start:
        return 0.0
    if start.year == end.year:
        return (end - start).days / _days_in_year(start.year)
    total = (date(start.year + 1, 1, 1) - start).days / _days_in_year(start.year)
    total += float(end.year - start.year - 1)
    total += (end - date(end.year, 1, 1)).days / _days_in_year(end.year)
    return total


def _opposite_sign(left: float, right: float) -> bool:
    return (left < 0.0 < right) or (right < 0.0 < left)


def _bisect_root(lo: float, hi: float, f_lo: float, fn) -> float:
    for _ in range(200):
        mid = (lo + hi) / 2.0
        f_mid = fn(mid)
        if f_mid == 0.0 or hi - lo < 1e-13:
            return mid
        if _opposite_sign(f_lo, f_mid):
            hi = mid
        else:
            lo = mid
            f_lo = f_mid
    return (lo + hi) / 2.0


_XIRR_LOW = -0.999999
_XIRR_HIGH = 1e6
_XIRR_GRID = (
    -0.999999,
    -0.99,
    -0.95,
    -0.9,
    -0.8,
    -0.7,
    -0.6,
    -0.5,
    -0.4,
    -0.3,
    -0.25,
    -0.2,
    -0.15,
    -0.1,
    -0.05,
    -0.02,
    -0.01,
    -0.005,
    -0.001,
    0.0,
    0.001,
    0.005,
    0.01,
    0.02,
    0.05,
    0.1,
    0.15,
    0.2,
    0.3,
    0.4,
    0.5,
    0.75,
    1.0,
    1.5,
    2.0,
    3.0,
    5.0,
    7.5,
    10.0,
    20.0,
    50.0,
    100.0,
    500.0,
    1e3,
    1e4,
    1e5,
)


def xirr(flows: list[tuple[date, Fraction]]) -> float | None:
    """Solve sum(cf / (1 + r) ** year_fraction) == 0 for a finite root."""
    totals: dict[date, Fraction] = {}
    for day, amount in flows:
        totals[day] = totals.get(day, Fraction(0)) + Fraction(amount)
    clean = sorted(
        ((day, amount) for day, amount in totals.items() if amount != 0),
        key=lambda item: item[0],
    )
    if not clean:
        return None
    has_positive = any(amount > 0 for _, amount in clean)
    has_negative = any(amount < 0 for _, amount in clean)
    if not has_positive or not has_negative:
        return None

    base = clean[0][0]
    terms = [
        (_year_fraction(base, day), float(amount)) for day, amount in clean
    ]
    if all(exponent == 0.0 for exponent, _ in terms):
        return None

    def fn(rate: float) -> float:
        factor = 1.0 + rate
        total = 0.0
        for exponent, amount in terms:
            if exponent == 0.0:
                total += amount
                continue
            try:
                denominator = factor**exponent
            except OverflowError:
                denominator = math.inf if factor > 1.0 else 0.0
            if denominator == 0.0:
                total += math.copysign(math.inf, amount)
            elif math.isinf(denominator):
                continue
            else:
                total += amount / denominator
        return total

    f_zero = fn(0.0)
    if f_zero == 0.0:
        return 0.0
    f_low = fn(_XIRR_LOW)
    if f_low == 0.0:
        return _XIRR_LOW
    f_high = fn(_XIRR_HIGH)
    if f_high == 0.0:
        return _XIRR_HIGH
    if _opposite_sign(f_low, f_high):
        return _bisect_root(_XIRR_LOW, _XIRR_HIGH, f_low, fn)

    # Endpoint signs can agree when the cash flows change sign more than once.
    # Scan a grid to find any bracket rather than giving up early.
    previous_rate = _XIRR_LOW
    previous_value = f_low
    for rate in _XIRR_GRID:
        if rate <= _XIRR_LOW or rate >= _XIRR_HIGH:
            continue
        value = fn(rate)
        if value == 0.0:
            return rate
        if _opposite_sign(previous_value, value):
            return _bisect_root(previous_rate, rate, previous_value, fn)
        previous_rate = rate
        previous_value = value
    if _opposite_sign(previous_value, f_high):
        return _bisect_root(previous_rate, _XIRR_HIGH, previous_value, fn)
    return None


class ResultEngine:
    """Compute result summaries, yearly slices and drill-down component rows."""

    def __init__(
        self,
        raw: RawFile,
        roles: Mapping[str, AccountRole],
        price_book: PriceBook,
    ) -> None:
        self.raw = raw
        self.roles = roles
        self.price_book = price_book

    def _ledger(self, scope: ScopeMode, window: PeriodWindow) -> LedgerResult:
        return calculate_ledger(
            self.raw,
            self.roles,
            self.price_book,
            scope,
            window.start_exclusive,
            window.end,
        )

    def _entity_name(self, entity_type: str, entity_id: str) -> str:
        if entity_type == "security":
            security = next(
                (item for item in self.raw.securities if item.id == entity_id), None
            )
            if security is not None:
                return security.name
        elif entity_type in ("deposit", "account"):
            account = next(
                (item for item in self.raw.accounts if item.id == entity_id), None
            )
            if account is not None:
                return account.name
        if entity_type == "other":
            return "Other / unexplained"
        return entity_id

    def _positions(
        self,
        ledger: LedgerResult,
        absolute_result: Fraction | None,
    ) -> list[PositionRow]:
        entries: dict[tuple[str, str], dict[str, Fraction]] = {}
        order: list[tuple[str, str]] = []

        def ensure(key: tuple[str, str]) -> None:
            if key not in entries:
                entries[key] = {
                    field: Fraction(0) for field in _POSITION_COMPONENTS
                }
                order.append(key)

        # Enumerate all held positions even when they produced no component rows.
        held_keys: list[tuple[str, str]] = list(ledger.entity_v_start)
        held_keys.extend(
            key for key in ledger.entity_v_end if key not in ledger.entity_v_start
        )
        for key in held_keys:
            ensure(key)

        for component in LEDGER_COMPONENT_KEYS:
            field_name = _COMPONENT_FIELD[component]
            for row in ledger.component_rows.get(component, []):
                entity_type = row.entity_type or "other"
                entity_id = row.entity_id or row.account_id or "other"
                if entity_type == "other" or not entity_id:
                    entity_type = "other"
                    entity_id = "other"
                key = (entity_type, entity_id)
                ensure(key)
                entries[key][field_name] += row.amount

        positions: list[PositionRow] = []
        sum_results = Fraction(0)
        for key in order:
            entity_type, entity_id = key
            values = entries[key]
            result = sum(values.values(), Fraction(0))
            sum_results += result
            share = (
                result / absolute_result
                if absolute_result is not None and absolute_result != 0
                else None
            )
            if key in ledger.entity_v_start:
                v_start = ledger.entity_v_start[key]
            else:
                v_start = Fraction(0)
            if key in ledger.entity_v_end:
                v_end = ledger.entity_v_end[key]
            else:
                v_end = Fraction(0)
            positions.append(
                PositionRow(
                    entity_id=entity_id,
                    entity_type=entity_type,
                    name=self._entity_name(entity_type, entity_id),
                    v_start=v_start,
                    v_end=v_end,
                    dividends=values["dividends"],
                    deposit_interest=values["deposit_interest"],
                    realized_pnl=values["realized_pnl"],
                    unrealized_pnl=values["unrealized_pnl"],
                    fx_effect=values["fx_effect"],
                    fees=values["fees"],
                    taxes=values["taxes"],
                    other=values["other"],
                    result=result,
                    share_of_result=share,
                )
            )

        if absolute_result is not None:
            residual = absolute_result - sum_results
            share = residual / absolute_result if absolute_result != 0 else None
            if _RESIDUAL_ENTITY in entries:
                index = order.index(_RESIDUAL_ENTITY)
                existing = positions[index]
                positions[index] = replace(
                    existing,
                    other=existing.other + residual,
                    result=existing.result + residual,
                    share_of_result=(
                        (existing.result + residual) / absolute_result
                        if absolute_result != 0
                        else None
                    ),
                )
            else:
                positions.append(
                    PositionRow(
                        entity_id=_RESIDUAL_ENTITY[1],
                        entity_type=_RESIDUAL_ENTITY[0],
                        name=self._entity_name(*_RESIDUAL_ENTITY),
                        v_start=None,
                        v_end=None,
                        dividends=Fraction(0),
                        deposit_interest=Fraction(0),
                        realized_pnl=Fraction(0),
                        unrealized_pnl=Fraction(0),
                        fx_effect=Fraction(0),
                        fees=Fraction(0),
                        taxes=Fraction(0),
                        other=residual,
                        result=residual,
                        share_of_result=share,
                    )
                )
        return positions

    def compute(self, scope: ScopeMode, window: PeriodWindow) -> ResultSummary:
        ledger = self._ledger(scope, window)
        warnings = list(ledger.warnings)
        if window.end_requested is not None and window.end_requested > ledger.end:
            warnings.append(
                f"Requested period end {window.end_requested.isoformat()} is after "
                f"last data date {ledger.end.isoformat()}; clamped to "
                f"{ledger.end.isoformat()}"
            )

        components: dict[str, Fraction | None] = {
            key: ledger.components.get(key, Fraction(0))
            for key in LEDGER_COMPONENT_KEYS
        }
        v_start = ledger.v_start
        v_end = ledger.v_end
        contributions = ledger.contributions
        withdrawals = ledger.withdrawals

        if v_start is None:
            warnings.append(
                "Start valuation is unavailable; absolute result and XIRR "
                "cannot be computed"
            )
        if v_end is None:
            warnings.append(
                "End valuation is unavailable; absolute result and XIRR "
                "cannot be computed"
            )

        absolute_result: Fraction | None
        if v_start is not None and v_end is not None:
            absolute_result = v_end + withdrawals - v_start - contributions
            component_sum = sum(
                (
                    components[key]
                    for key in LEDGER_COMPONENT_KEYS
                    if components[key] is not None
                ),
                Fraction(0),
            )
            residual = absolute_result - component_sum
            components["unexplained"] = residual
            if residual != 0:
                warnings.append(
                    f"Unexplained result residual of {residual} does not match "
                    f"any component"
                )
        else:
            absolute_result = None
            components["unexplained"] = None

        xirr_value = _xirr_for(
            ledger.start, ledger.end, v_start, v_end, ledger.external_flows
        )

        positions = self._positions(ledger, absolute_result)
        return ResultSummary(
            scope=scope,
            window=window,
            v_start=v_start,
            v_end=v_end,
            contributions=contributions,
            withdrawals=withdrawals,
            absolute_result=absolute_result,
            xirr=xirr_value,
            components=components,
            positions=positions,
            warnings=warnings,
        )

    def yearly(self, scope: ScopeMode, window: PeriodWindow) -> list[PeriodRow]:
        start_label = window.start_label
        if start_label is not None:
            start_year = start_label.year
        elif window.start_exclusive is not None:
            start_year = (window.start_exclusive + timedelta(days=1)).year
        else:
            start_year = window.end.year

        windows: list[PeriodWindow] = []
        for year in range(start_year, window.end.year + 1):
            year_start = date(year, 1, 1)
            year_end = date(year, 12, 31)
            slice_label = year_start
            if start_label is not None and start_label > slice_label:
                slice_label = start_label
            slice_end = min(window.end, year_end)
            if slice_label > slice_end:
                continue

            if year == start_year:
                slice_start_exclusive = window.start_exclusive
            else:
                slice_start_exclusive = date(year - 1, 12, 31)

            windows.append(
                PeriodWindow(
                    start_exclusive=slice_start_exclusive,
                    end=slice_end,
                    start_label=slice_label,
                    end_requested=None,
                )
            )

        if not windows:
            return []

        ledgers = calculate_yearly(
            self.raw,
            self.roles,
            self.price_book,
            scope,
            windows[0].start_exclusive,
            [w.end for w in windows],
        )

        rows: list[PeriodRow] = []
        for slice_window, ledger in zip(windows, ledgers):
            v_start = ledger.v_start
            v_end = ledger.v_end
            absolute_result = (
                v_end + ledger.withdrawals - v_start - ledger.contributions
                if v_start is not None and v_end is not None
                else None
            )
            rows.append(
                PeriodRow(
                    period_start=slice_window.start_label,
                    period_end=slice_window.end,
                    v_start=v_start,
                    v_end=v_end,
                    contributions=ledger.contributions,
                    withdrawals=ledger.withdrawals,
                    result=absolute_result,
                    xirr=_xirr_for(
                        ledger.start,
                        ledger.end,
                        v_start,
                        v_end,
                        ledger.external_flows,
                    ),
                )
            )
        return rows

    def drilldown(
        self,
        scope: ScopeMode,
        window: PeriodWindow,
        component: str,
        entity_id: str | None = None,
    ) -> list[ComponentRow]:
        if component == "unexplained":
            summary = self.compute(scope, window)
            unexplained = summary.components.get("unexplained")
            if unexplained is None:
                return []
            if entity_id is not None and entity_id != _RESIDUAL_ENTITY[1]:
                return []
            return [
                ComponentRow(
                    date=window.end,
                    tx_id=None,
                    account_id="",
                    entity_type=_RESIDUAL_ENTITY[0],
                    entity_id=_RESIDUAL_ENTITY[1],
                    operation_type="Unexplained",
                    label=f"Unexplained result residual: {unexplained}",
                    amount=unexplained,
                )
            ]
        if component not in LEDGER_COMPONENT_KEYS:
            raise ValueError(f"Unknown component: {component!r}")
        ledger = self._ledger(scope, window)
        rows = ledger.component_rows.get(component, [])
        if entity_id is not None:
            rows = [row for row in rows if row.entity_id == entity_id]
        return list(rows)


__all__ = [
    "PeriodRow",
    "PeriodWindow",
    "PositionRow",
    "ResultEngine",
    "ResultSummary",
    "resolve_period",
    "xirr",
]
