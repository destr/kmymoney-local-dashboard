from datetime import date
from fractions import Fraction
import sqlite3
import threading

import pytest

from backend.app.kmy_xml import parse_kmy_xml
from backend.app.models import (
    RawAccount,
    RawCurrency,
    RawFile,
    RawPrice,
    RawPricePair,
    RawSecurity,
    RawSplit,
    RawTransaction,
)
from backend.app.session_store import SessionStore


def _raw_from_fixture(sample_kmy_bytes):
    return parse_kmy_xml(sample_kmy_bytes)


def test_load_roundtrips_raw_file_and_exact_rationals(sample_kmy_bytes):
    raw = _raw_from_fixture(sample_kmy_bytes)
    store = SessionStore()
    store.load(raw)

    assert store.is_loaded
    assert store.accounts() == list(raw.accounts)
    assert store.securities() == list(raw.securities)
    assert store.currencies() == list(raw.currencies)
    assert store.price_pairs() == list(raw.prices)
    assert store.transactions() == list(raw.transactions)
    assert store.counts() == {
        "accounts": 6,
        "securities": 1,
        "currencies": 1,
        "price_pairs": 1,
        "prices": 2,
        "transactions": 4,
        "splits": 10,
    }

    tx = next(t for t in store.transactions() if t.id == "T_DIV")
    assert tx.splits[1].value == Fraction(-935, 1)
    assert tx.splits[1].account_id == "A5"
    assert tx.splits[3].action == "Dividend"


def test_rationals_and_dates_are_stored_as_integer_num_den_and_iso(sample_kmy_bytes):
    raw = _raw_from_fixture(sample_kmy_bytes)
    store = SessionStore()
    store.load(raw)

    row = store._conn.execute(
        "SELECT value_num, value_den, typeof(value_num), typeof(value_den) "
        "FROM splits WHERE id = ? AND action = ?",
        ("S_DIV_2", ""),
    ).fetchone()
    assert row == (-935, 1, "integer", "integer")

    row = store._conn.execute(
        "SELECT price_num, price_den, typeof(price_num), typeof(price_den) "
        "FROM prices WHERE ordinal = 1"
    ).fetchone()
    assert row == (105, 1, "integer", "integer")

    row = store._conn.execute(
        "SELECT post_date, entry_date FROM transactions WHERE id = 'T_DIV'"
    ).fetchone()
    assert row == ("2024-03-15", "2024-03-14")


def test_roundtrips_non_normalized_fraction_literals_and_missing_optional_values():
    raw = RawFile(
        file_version="5.2.2",
        base_currency="RUB",
        accounts=(
            RawAccount(
                id="A1",
                parent_id="",
                type_code="1",
                name="Cash",
                currency="RUB",
                opened=None,
            ),
        ),
        securities=(
            RawSecurity(
                id="E1",
                name="Stock",
                symbol="STK",
                type_code="1",
                trading_currency="RUB",
            ),
        ),
        currencies=(RawCurrency(id="RUB", name="Ruble", symbol="R", type_code="1"),),
        prices=(
            RawPricePair(
                from_id="E1",
                to_id="RUB",
                prices=(RawPrice(date=None, price=Fraction(-6, 4), source=""),),
            ),
        ),
        transactions=(
            RawTransaction(
                id="T1",
                post_date=None,
                entry_date=date(2024, 1, 2),
                commodity="RUB",
                memo="",
                splits=(
                    RawSplit(
                        id="S1",
                        account_id="A1",
                        value=Fraction(6, 4),
                        shares=Fraction(-7, 4),
                        price=Fraction(11, 3),
                        action="Buy",
                        memo="",
                    ),
                ),
            ),
        ),
        data_min=None,
        data_max=None,
        warnings=(),
    )
    store = SessionStore()
    store.load(raw)

    assert store.accounts() == list(raw.accounts)
    assert store.securities() == list(raw.securities)
    assert store.currencies() == list(raw.currencies)
    assert store.price_pairs() == list(raw.prices)
    assert store.transactions() == list(raw.transactions)
    restored = store.transactions()[0].splits[0]
    assert restored.value == Fraction(3, 2)
    assert restored.shares == Fraction(-7, 4)
    assert restored.price == Fraction(11, 3)
    assert store.price_pairs()[0].prices[0].date is None

    row = store._conn.execute(
        "SELECT value_num, value_den, shares_num, shares_den, price_num, price_den "
        "FROM splits"
    ).fetchone()
    assert row == (3, 2, -7, 4, 11, 3)


def test_duplicate_ids_and_ordering_are_preserved():
    base = dict(
        file_version="5.2.2",
        base_currency="RUB",
        accounts=(),
        securities=(),
        currencies=(),
        prices=(),
        data_min=None,
        data_max=None,
        warnings=(),
    )
    splits = (
        RawSplit("S2", "A1", Fraction(-1, 2), Fraction(-3, 1), Fraction(1, 1), "Buy", ""),
        RawSplit("S1", "A1", Fraction(1, 2), Fraction(0, 1), Fraction(1, 1), "Sell", ""),
        RawSplit("S2", "A1", Fraction(0, 1), Fraction(0, 1), Fraction(1, 1), "Dividend", ""),
    )
    raw = RawFile(
        transactions=(
            RawTransaction("T1", date(2024, 1, 1), None, "RUB", "first", splits),
            RawTransaction("T1", date(2024, 2, 1), None, "RUB", "second", ()),
        ),
        **base,
    )
    store = SessionStore()
    store.load(raw)

    txs = store.transactions()
    assert [t.memo for t in txs] == ["first", "second"]
    assert [t.id for t in txs] == ["T1", "T1"]
    assert [s.id for s in txs[0].splits] == ["S2", "S1", "S2"]
    assert [s.action for s in txs[0].splits] == ["Buy", "Sell", "Dividend"]
    assert txs[0].splits[0].value == Fraction(-1, 2)


def test_reload_replaces_rows_instead_of_accumulating(sample_kmy_bytes):
    store = SessionStore()
    store.load(_raw_from_fixture(sample_kmy_bytes))
    first_counts = store.counts()

    smaller = RawFile(
        file_version="5.2.2",
        base_currency="RUB",
        accounts=(RawAccount("A1", "", "1", "Only", "RUB", None),),
        securities=(),
        currencies=(),
        prices=(),
        transactions=(
            RawTransaction("T_ONLY", date(2024, 1, 1), None, "RUB", "", ()),
        ),
        data_min=date(2024, 1, 1),
        data_max=date(2024, 1, 1),
        warnings=(),
    )
    store.load(smaller)

    assert store.counts() == {
        "accounts": 1,
        "securities": 0,
        "currencies": 0,
        "price_pairs": 0,
        "prices": 0,
        "transactions": 1,
        "splits": 0,
    }
    assert first_counts["transactions"] == 4
    assert [a.id for a in store.accounts()] == ["A1"]
    assert [t.id for t in store.transactions()] == ["T_ONLY"]
    assert store.price_pairs() == []


def test_clear_empties_every_table_and_unloads(sample_kmy_bytes):
    store = SessionStore()
    store.load(_raw_from_fixture(sample_kmy_bytes))
    store.clear()

    assert not store.is_loaded
    assert store.accounts() == []
    assert store.securities() == []
    assert store.currencies() == []
    assert store.price_pairs() == []
    assert store.transactions() == []
    assert all(count == 0 for count in store.counts().values())
    for table in (
        "accounts",
        "securities",
        "currencies",
        "price_pairs",
        "prices",
        "transactions",
        "splits",
    ):
        assert store._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0

    store.clear()
    assert not store.is_loaded


def test_default_store_is_in_memory_without_disk_file():
    store = SessionStore()
    rows = store._conn.execute("PRAGMA database_list").fetchall()
    assert len(rows) == 1
    assert rows[0][1] == "main"
    assert rows[0][2] == ""


def test_failed_load_rolls_back_and_preserves_previous_session(sample_kmy_bytes):
    store = SessionStore()
    store.load(_raw_from_fixture(sample_kmy_bytes))
    before_counts = store.counts()
    before_transactions = store.transactions()

    invalid = RawFile(
        file_version="5.2.2",
        base_currency="RUB",
        accounts=(RawAccount(None, "", "1", "Bad", "RUB", None),),
        securities=(),
        currencies=(),
        prices=(),
        transactions=(),
        data_min=None,
        data_max=None,
        warnings=(),
    )
    with pytest.raises(sqlite3.IntegrityError):
        store.load(invalid)

    assert store.is_loaded
    assert store.counts() == before_counts
    assert store.transactions() == before_transactions


def test_store_lock_is_reentrant_and_guards_operations(sample_kmy_bytes):
    store = SessionStore()
    assert isinstance(store.lock, type(threading.RLock()))
    with store.lock:
        with store.lock:
            store.load(_raw_from_fixture(sample_kmy_bytes))
            assert store.is_loaded
            assert store.counts()["transactions"] == 4


def test_raw_file_roundtrips_exact_sample_raw_file(sample_kmy_bytes):
    raw = _raw_from_fixture(sample_kmy_bytes)
    store = SessionStore()
    store.load(raw)

    restored = store.raw_file()
    assert isinstance(restored, RawFile)
    assert restored == raw
    assert restored.transactions == raw.transactions
    assert [s.id for s in restored.transactions[1].splits] == [
        s.id for s in raw.transactions[1].splits
    ]
    assert restored.prices == raw.prices
    assert restored.data_min == raw.data_min
    assert restored.data_max == raw.data_max
    assert restored.warnings == raw.warnings


def test_raw_file_roundtrips_optional_values_warnings_and_empty_after_clear():
    raw = RawFile(
        file_version="5.2.2",
        base_currency="USD",
        accounts=(
            RawAccount("A1", "", "1", "Cash", "USD", None),
        ),
        securities=(
            RawSecurity("E1", "Stock", "STK", "1", "USD"),
        ),
        currencies=(RawCurrency("USD", "US Dollar", "$", "1"),),
        prices=(
            RawPricePair(
                "E1",
                "USD",
                prices=(
                    RawPrice(date=None, price=Fraction(5, 3), source="Manual"),
                    RawPrice(date=date(2024, 2, 3), price=Fraction(-7, 2), source=""),
                ),
            ),
        ),
        transactions=(
            RawTransaction(
                id="T1",
                post_date=None,
                entry_date=None,
                commodity="USD",
                memo="memo with юникод",
                splits=(
                    RawSplit(
                        "S2",
                        "A1",
                        Fraction(1, 3),
                        Fraction(-2, 5),
                        Fraction(7, 4),
                        "",
                        "split memo",
                    ),
                    RawSplit(
                        "S1",
                        "A1",
                        Fraction(0),
                        Fraction(0),
                        Fraction(1),
                        "Buy",
                        "",
                    ),
                ),
            ),
        ),
        data_min=None,
        data_max=date(2024, 2, 3),
        warnings=("warning one", "предупреждение два"),
    )
    store = SessionStore()
    store.load(raw)

    assert store.raw_file() == raw
    restored = store.raw_file()
    assert restored.warnings == ("warning one", "предупреждение два")
    assert restored.transactions[0].post_date is None
    assert restored.transactions[0].entry_date is None
    assert restored.transactions[0].splits[0].value == Fraction(1, 3)
    assert restored.prices[0].prices[0].date is None

    store.clear()
    empty = store.raw_file()
    assert empty == RawFile(
        file_version="",
        base_currency="",
        accounts=(),
        securities=(),
        currencies=(),
        prices=(),
        transactions=(),
        data_min=None,
        data_max=None,
        warnings=(),
    )
