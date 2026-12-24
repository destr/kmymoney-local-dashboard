from datetime import date
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app.models import (
    AccountRole,
    RawAccount,
    RawCurrency,
    RawFile,
    RawPrice,
    RawPricePair,
    RawSecurity,
    RawSplit,
    RawTransaction,
)
from backend.app.price_book import PriceBook
from backend.app.roles import default_role_hints

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_kmy_bytes() -> bytes:
    return (FIXTURES_DIR / "sample.kmy").read_bytes()


def _split(
    split_id: str,
    account_id: str,
    value: Fraction,
    shares: Fraction = Fraction(0),
    price: Fraction = Fraction(1),
    action: str = "",
    memo: str = "",
) -> RawSplit:
    return RawSplit(
        id=split_id,
        account_id=account_id,
        value=value,
        shares=shares,
        price=price,
        action=action,
        memo=memo,
    )


def _tx(
    tx_id: str,
    day: date,
    splits: tuple[RawSplit, ...],
    memo: str = "",
    commodity: str = "RUB",
) -> RawTransaction:
    return RawTransaction(
        id=tx_id,
        post_date=day,
        entry_date=day,
        commodity=commodity,
        memo=memo,
        splits=splits,
    )


@pytest.fixture
def ledger_fixture() -> SimpleNamespace:
    """Portfolio + deposit fixture with buy, multi-split dividend, reversal, transfer."""
    accounts = (
        RawAccount("A_INV", "", "7", "Brokerage", "RUB", date(2026, 1, 1)),
        RawAccount("A_SEC", "A_INV", "15", "E1 Shares", "E1", date(2026, 1, 1)),
        RawAccount("A_CASH", "A_INV", "1", "Broker Cash RUB", "RUB", date(2026, 1, 1)),
        RawAccount("A_DEP", "", "2", "Savings Deposit", "RUB", date(2026, 1, 1)),
        RawAccount("A_DIV", "", "12", "Дивиденды", "RUB", date(2026, 1, 1)),
        RawAccount("A_TAX", "", "13", "Налог", "RUB", date(2026, 1, 1)),
        RawAccount("A_FEE", "", "13", "Комиссия", "RUB", date(2026, 1, 1)),
    )
    securities = (
        RawSecurity("E1", "Example Corp", "EXMP", "1", "RUB"),
    )
    currencies = (RawCurrency("RUB", "Russian Ruble", "₽", "1"),)
    prices = (
        RawPricePair(
            "E1",
            "RUB",
            (RawPrice(date(2026, 12, 23), Fraction(110), "Manual"),),
        ),
    )
    transactions = (
        _tx(
            "T_BUY",
            date(2026, 1, 10),
            (
                _split("S_BUY_1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"),
                _split("S_BUY_2", "A_CASH", Fraction(-1000), Fraction(-1000)),
            ),
            memo="Buy E1",
        ),
        _tx(
            "T_DIV",
            date(2026, 3, 1),
            (
                _split("S_DIV_1", "A_SEC", Fraction(0), Fraction(0), Fraction(1), "Dividend"),
                _split("S_DIV_2", "A_CASH", Fraction(809), Fraction(809)),
                _split("S_DIV_3", "A_DIV", Fraction(-935)),
                _split("S_DIV_4", "A_TAX", Fraction(121)),
                _split("S_DIV_5", "A_FEE", Fraction(5)),
            ),
            memo="Dividend",
        ),
        _tx(
            "T_DIV_REV",
            date(2026, 6, 1),
            (
                _split("S_REV_1", "A_SEC", Fraction(0), Fraction(0), Fraction(1), "Dividend"),
                _split("S_REV_2", "A_CASH", Fraction(-35), Fraction(-35)),
                _split("S_REV_3", "A_DIV", Fraction(40)),
                _split("S_REV_4", "A_TAX", Fraction(-5)),
            ),
            memo="Dividend reversal",
        ),
        _tx(
            "T_TRANSFER",
            date(2026, 9, 1),
            (
                _split("S_TR_1", "A_CASH", Fraction(-10000), Fraction(-10000)),
                _split("S_TR_2", "A_DEP", Fraction(10000), Fraction(10000)),
            ),
            memo="Transfer to deposit",
        ),
    )
    raw = RawFile(
        file_version="5.2.2",
        base_currency="RUB",
        accounts=accounts,
        securities=securities,
        currencies=currencies,
        prices=prices,
        transactions=transactions,
        data_min=date(2026, 1, 10),
        data_max=date(2026, 12, 23),
        warnings=(),
    )
    return SimpleNamespace(
        raw=raw,
        roles=default_role_hints(raw),
        price_book=PriceBook.from_raw(raw),
    )


@pytest.fixture
def transfer_fixture() -> SimpleNamespace:
    """Single cross-scope transfer: portfolio cash -> deposit."""
    raw = RawFile(
        file_version="5.2.2",
        base_currency="RUB",
        accounts=(
            RawAccount("A_CASH", "", "1", "Portfolio Cash", "RUB", date(2026, 1, 1)),
            RawAccount("A_DEP", "", "2", "Deposit", "RUB", date(2026, 1, 1)),
        ),
        securities=(),
        currencies=(RawCurrency("RUB", "Russian Ruble", "₽", "1"),),
        prices=(),
        transactions=(
            _tx(
                "T_XFER",
                date(2026, 6, 1),
                (
                    _split("S_XFER_1", "A_CASH", Fraction(-10000), Fraction(-10000)),
                    _split("S_XFER_2", "A_DEP", Fraction(10000), Fraction(10000)),
                ),
                memo="Transfer to deposit",
            ),
        ),
        data_min=date(2026, 6, 1),
        data_max=date(2026, 6, 1),
        warnings=(),
    )
    return SimpleNamespace(
        raw=raw,
        roles={
            "A_CASH": AccountRole.PORTFOLIO,
            "A_DEP": AccountRole.DEPOSIT,
        },
        price_book=PriceBook.from_raw(raw),
    )
