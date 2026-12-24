"""As-of price and FX lookup with exact rational conversion."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from backend.app.models import Quote, RawFile, RawPricePair, RawSecurity


@dataclass
class _Series:
    dates: list[date]
    values: list[Fraction]
    sources: list[str]

    def at_or_before(self, on: date) -> tuple[date, Fraction, str] | None:
        index = bisect_right(self.dates, on) - 1
        if index < 0:
            return None
        return self.dates[index], self.values[index], self.sources[index]


def _build_series(pairs: tuple[RawPricePair, ...]) -> dict[tuple[str, str], _Series]:
    grouped: dict[tuple[str, str], list[tuple[date, Fraction, str]]] = {}
    for pair in pairs:
        key = (pair.from_id, pair.to_id)
        entries = grouped.setdefault(key, [])
        for price in pair.prices:
            if price.date is not None:
                entries.append((price.date, price.price, price.source))

    series: dict[tuple[str, str], _Series] = {}
    for key, entries in grouped.items():
        # Stable sort keeps XML order for equal dates, so the last record wins.
        entries.sort(key=lambda entry: entry[0])
        series[key] = _Series(
            dates=[entry[0] for entry in entries],
            values=[entry[1] for entry in entries],
            sources=[entry[2] for entry in entries],
        )
    return series


class PriceBook:
    """Point-in-time lookup over a RawFile's price pairs."""

    def __init__(
        self,
        base_currency: str,
        as_of: date,
        series: dict[tuple[str, str], _Series],
    ) -> None:
        self.base_currency = base_currency
        self.as_of = as_of
        self._series = series

    @classmethod
    def from_raw(cls, raw: RawFile, as_of: date | None = None) -> PriceBook:
        if as_of is None:
            candidates: list[date] = []
            for transaction in raw.transactions:
                if transaction.post_date is not None:
                    candidates.append(transaction.post_date)
            for pair in raw.prices:
                for price in pair.prices:
                    if price.date is not None:
                        candidates.append(price.date)
            as_of = max(candidates) if candidates else date.min
        return cls(
            base_currency=raw.base_currency,
            as_of=as_of,
            series=_build_series(raw.prices),
        )

    def _lookup(
        self, key: tuple[str, str], on: date
    ) -> tuple[date, Fraction, str] | None:
        series = self._series.get(key)
        if series is None:
            return None
        return series.at_or_before(on)

    def fx_quote(self, currency: str, on: date) -> Quote | None:
        if currency == self.base_currency:
            return Quote("fx", currency, Fraction(1), on, "identity")

        direct = self._lookup((currency, self.base_currency), on)
        if direct is not None:
            quote_date, value, source = direct
            return Quote("fx", currency, value, quote_date, source)

        inverse = self._lookup((self.base_currency, currency), on)
        if inverse is not None:
            quote_date, value, source = inverse
            if value == 0:
                return None
            return Quote("fx", currency, Fraction(1) / value, quote_date, source)
        return None

    def security_quote(self, security: RawSecurity, on: date) -> Quote | None:
        trading_currency = security.trading_currency or self.base_currency

        direct = self._lookup((security.id, trading_currency), on)
        if direct is not None:
            quote_date, value, source = direct
            return Quote("price", security.id, value, quote_date, source)

        if trading_currency == self.base_currency:
            return None

        base_pair = self._lookup((security.id, self.base_currency), on)
        if base_pair is None:
            return None
        quote_date, value, source = base_pair
        fx = self.fx_quote(trading_currency, quote_date)
        if fx is None or fx.value == 0:
            return None
        return Quote("price", security.id, value / fx.value, quote_date, source)

    def stale(self, quote: Quote) -> bool:
        if (
            quote.kind == "fx"
            and quote.key == self.base_currency
            and quote.source == "identity"
        ):
            return False
        return quote.date < self.as_of


__all__ = ["PriceBook", "Quote"]
