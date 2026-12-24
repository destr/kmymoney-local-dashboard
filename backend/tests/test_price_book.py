from datetime import date
from fractions import Fraction

import pytest

from backend.app.models import (
    RawFile,
    RawPrice,
    RawPricePair,
    RawSecurity,
    RawSplit,
    RawTransaction,
)
from backend.app.price_book import PriceBook, Quote


def _security(security_id: str, trading_currency: str) -> RawSecurity:
    return RawSecurity(
        id=security_id,
        name=f"Security {security_id}",
        symbol=security_id,
        type_code="1",
        trading_currency=trading_currency,
    )


def _pair(from_id: str, to_id: str, *prices: tuple[date | None, Fraction, str]) -> RawPricePair:
    return RawPricePair(
        from_id=from_id,
        to_id=to_id,
        prices=tuple(
            RawPrice(date=d, price=p, source=source) for d, p, source in prices
        ),
    )


def _transaction(post_date: date) -> RawTransaction:
    return RawTransaction(
        id="T1",
        post_date=post_date,
        entry_date=post_date,
        commodity="RUB",
        memo="",
        splits=(
            RawSplit(
                id="S1",
                account_id="A1",
                value=Fraction(100),
                shares=Fraction(1),
                price=Fraction(100),
                action="Buy",
                memo="",
            ),
        ),
    )


def _raw(
    *pairs: RawPricePair,
    securities: tuple[RawSecurity, ...] = (),
    transactions: tuple[RawTransaction, ...] = (),
    base_currency: str = "RUB",
) -> RawFile:
    return RawFile(
        file_version="1",
        base_currency=base_currency,
        accounts=(),
        securities=securities,
        currencies=(),
        prices=tuple(pairs),
        transactions=transactions,
        data_min=None,
        data_max=None,
        warnings=(),
    )


SEC = _security("E1", "RUB")
FOREIGN_SEC = _security("E2", "USD")
FALLBACK_SEC = _security("E3", "USD")


@pytest.fixture
def raw_with_prices() -> RawFile:
    return _raw(
        _pair(
            "E1",
            "RUB",
            (date(2026, 1, 1), Fraction(100), "Manual"),
            (date(2026, 3, 1), Fraction(110), "Manual"),
        ),
        _pair(
            "E2",
            "USD",
            (date(2026, 1, 10), Fraction(2), "Yahoo"),
        ),
        _pair(
            "E3",
            "RUB",
            (date(2026, 2, 1), Fraction(250), "Manual"),
        ),
        # Inverse FX: RUB -> USD, so USD -> RUB is its exact reciprocal.
        _pair(
            "RUB",
            "USD",
            (date(2025, 12, 15), Fraction(121, 10000), "CB"),
            (date(2026, 1, 15), Fraction(130, 10000), "CB"),
        ),
        securities=(SEC, FOREIGN_SEC, FALLBACK_SEC),
        transactions=(_transaction(date(2026, 2, 15)),),
    )


def test_as_of_never_uses_future_quote(raw_with_prices: RawFile) -> None:
    book = PriceBook.from_raw(raw_with_prices, as_of=date(2026, 12, 23))
    q = book.security_quote(SEC, date(2026, 2, 1))
    assert q is not None
    assert q.kind == "price"
    assert q.key == "E1"
    assert q.value == Fraction(100)
    assert q.date == date(2026, 1, 1)
    assert q.source == "Manual"
    assert book.security_quote(SEC, date(2025, 12, 31)) is None
    assert book.stale(q) is True
    latest = book.security_quote(SEC, date(2026, 12, 23))
    assert latest is not None and latest.date == date(2026, 3, 1)
    assert book.stale(latest) is True


def test_fx_inverse_and_security_value_split_are_exact(
    raw_with_prices: RawFile,
) -> None:
    book = PriceBook.from_raw(raw_with_prices)
    usd = book.fx_quote("USD", date(2026, 1, 10))
    assert usd is not None
    assert usd.kind == "fx"
    assert usd.key == "USD"
    assert usd.value == Fraction(1) / Fraction(121, 10000)
    assert usd.value == Fraction(10000, 121)
    assert usd.date == date(2025, 12, 15)
    assert usd.source == "CB"

    later = book.fx_quote("USD", date(2026, 2, 1))
    assert later is not None and later.value == Fraction(10000, 130)

    q = book.security_quote(FOREIGN_SEC, date(2026, 2, 1))
    assert q is not None
    assert q.value == Fraction(2)  # quote stays in the trading currency USD
    assert q.date == date(2026, 1, 10)
    assert q.source == "Yahoo"


def test_stale_boundary_matches_as_of(raw_with_prices: RawFile) -> None:
    book = PriceBook.from_raw(raw_with_prices, as_of=date(2026, 1, 1))
    q = book.security_quote(SEC, date(2026, 1, 1))
    assert q is not None and q.date == date(2026, 1, 1)
    assert book.stale(q) is False
    earlier = PriceBook.from_raw(raw_with_prices, as_of=date(2026, 1, 2))
    assert earlier.stale(q) is True


def test_missing_fx_before_first_quote_is_none(raw_with_prices: RawFile) -> None:
    book = PriceBook.from_raw(raw_with_prices)
    assert book.fx_quote("USD", date(2025, 12, 14)) is None
    assert book.fx_quote("EUR", date(2026, 2, 1)) is None


def test_base_currency_identity_is_never_stale() -> None:
    raw = _raw(transactions=(_transaction(date(2026, 5, 1)),))
    book = PriceBook.from_raw(raw)
    q = book.fx_quote("RUB", date(2026, 1, 1))
    assert q == Quote("fx", "RUB", Fraction(1), date(2026, 1, 1), "identity")
    assert q is not None and book.stale(q) is False


def test_direct_fx_preferred_over_inverse() -> None:
    raw = _raw(
        _pair("EUR", "RUB", (date(2026, 1, 1), Fraction(90), "Direct")),
        _pair("RUB", "EUR", (date(2026, 1, 1), Fraction(1, 80), "Inverse")),
    )
    book = PriceBook.from_raw(raw)
    q = book.fx_quote("EUR", date(2026, 1, 5))
    assert q is not None
    assert q.value == Fraction(90)
    assert q.source == "Direct"
    # Inverse source is used when only the base -> currency pair exists.
    only_inverse = PriceBook.from_raw(
        _raw(_pair("RUB", "EUR", (date(2026, 1, 1), Fraction(1, 80), "Inv")))
    )
    inv = only_inverse.fx_quote("EUR", date(2026, 1, 5))
    assert inv is not None
    assert inv.value == Fraction(80)
    assert inv.source == "Inv"


def test_duplicate_dates_use_last_xml_record() -> None:
    raw = _raw(
        _pair(
            "E1",
            "RUB",
            (date(2026, 1, 1), Fraction(100), "First"),
            (date(2026, 1, 1), Fraction(120), "Second"),
            (date(2026, 1, 2), Fraction(130), "NextDay"),
        )
    )
    book = PriceBook.from_raw(raw)
    q = book.security_quote(SEC, date(2026, 1, 1))
    assert q is not None
    assert q.value == Fraction(120)
    assert q.source == "Second"
    q_next = book.security_quote(SEC, date(2026, 1, 2))
    assert q_next is not None and q_next.value == Fraction(130)


def test_security_fallback_to_base_currency_uses_fx_at_quote_date(
    raw_with_prices: RawFile,
) -> None:
    book = PriceBook.from_raw(raw_with_prices)
    q = book.security_quote(FALLBACK_SEC, date(2026, 2, 1))
    assert q is not None
    assert q.date == date(2026, 2, 1)
    assert q.source == "Manual"
    # Quote date 2026-02-01 -> latest USD in RUB is from 2026-01-15: 10000/130.
    # 250 RUB / (10000/130 RUB per USD) = 13/4 USD.
    assert q.value == Fraction(250) / Fraction(10000, 130)
    assert q.value == Fraction(13, 4)


def test_fallback_missing_fx_at_quote_date_is_none() -> None:
    raw = _raw(
        _pair("E3", "RUB", (date(2026, 1, 1), Fraction(250), "Manual")),
        _pair("RUB", "USD", (date(2026, 2, 1), Fraction(130, 10000), "CB")),
        securities=(FALLBACK_SEC,),
    )
    book = PriceBook.from_raw(raw)
    assert book.security_quote(FALLBACK_SEC, date(2026, 1, 15)) is None


def test_as_of_defaults_to_max_transaction_and_price_date() -> None:
    raw = _raw(
        _pair("E1", "RUB", (date(2026, 3, 1), Fraction(100), "Manual")),
        transactions=(_transaction(date(2026, 4, 1)),),
    )
    assert PriceBook.from_raw(raw).as_of == date(2026, 4, 1)

    price_later = _raw(
        _pair("E1", "RUB", (date(2026, 5, 1), Fraction(100), "Manual")),
        transactions=(_transaction(date(2026, 4, 1)),),
    )
    assert PriceBook.from_raw(price_later).as_of == date(2026, 5, 1)

    explicit = PriceBook.from_raw(raw, as_of=date(2026, 1, 1))
    assert explicit.as_of == date(2026, 1, 1)


def test_dated_missing_prices_are_ignored() -> None:
    raw = _raw(
        _pair(
            "E1",
            "RUB",
            (None, Fraction(999), "NoDate"),
            (date(2026, 1, 1), Fraction(100), "Manual"),
        )
    )
    book = PriceBook.from_raw(raw)
    assert book.as_of == date(2026, 1, 1)
    assert book.security_quote(SEC, date(2026, 1, 1)).value == Fraction(100)  # type: ignore[union-attr]
