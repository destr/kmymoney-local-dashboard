"""In-memory SQLite session store for normalized KMyMoney data."""

from __future__ import annotations

from datetime import date
from fractions import Fraction
import json
import sqlite3
import threading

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

_TABLES = (
    "accounts",
    "securities",
    "currencies",
    "price_pairs",
    "prices",
    "transactions",
    "splits",
)

_SCHEMA = """
CREATE TABLE file_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE accounts (
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL,
    parent_id TEXT NOT NULL,
    type_code TEXT NOT NULL,
    name TEXT NOT NULL,
    currency TEXT NOT NULL,
    opened TEXT
);
CREATE TABLE securities (
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    symbol TEXT NOT NULL,
    type_code TEXT NOT NULL,
    trading_currency TEXT NOT NULL
);
CREATE TABLE currencies (
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    symbol TEXT NOT NULL,
    type_code TEXT NOT NULL
);
CREATE TABLE price_pairs (
    ordinal INTEGER PRIMARY KEY,
    from_id TEXT NOT NULL,
    to_id TEXT NOT NULL
);
CREATE TABLE prices (
    pair_ordinal INTEGER NOT NULL,
    ordinal INTEGER NOT NULL,
    date TEXT,
    price_num INTEGER NOT NULL,
    price_den INTEGER NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (pair_ordinal, ordinal)
);
CREATE TABLE transactions (
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL,
    post_date TEXT,
    entry_date TEXT,
    commodity TEXT NOT NULL,
    memo TEXT NOT NULL
);
CREATE TABLE splits (
    tx_ordinal INTEGER NOT NULL,
    tx_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    id TEXT NOT NULL,
    account_id TEXT NOT NULL,
    value_num INTEGER NOT NULL,
    value_den INTEGER NOT NULL,
    shares_num INTEGER NOT NULL,
    shares_den INTEGER NOT NULL,
    price_num INTEGER NOT NULL,
    price_den INTEGER NOT NULL,
    action TEXT NOT NULL,
    memo TEXT NOT NULL,
    PRIMARY KEY (tx_ordinal, ordinal)
);
"""


def _rational_parts(value: Fraction) -> tuple[int, int]:
    fraction = Fraction(value)
    return fraction.numerator, fraction.denominator


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value is not None else None


class SessionStore:
    """Single-process in-memory store protected by a reentrant lock."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self.lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.executescript(_SCHEMA)
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        with self.lock:
            return self._loaded

    def load(self, raw: RawFile) -> None:
        with self.lock:
            with self._conn:
                self._clear_rows()
                self._insert(raw)
            self._loaded = True

    def clear(self) -> None:
        with self.lock:
            with self._conn:
                self._clear_rows()
            self._loaded = False

    def _clear_rows(self) -> None:
        for table in (
            "splits",
            "prices",
            "transactions",
            "price_pairs",
            "accounts",
            "securities",
            "currencies",
            "file_meta",
        ):
            self._conn.execute(f"DELETE FROM {table}")

    def _insert(self, raw: RawFile) -> None:
        self._conn.executemany(
            "INSERT INTO file_meta (key, value) VALUES (?, ?)",
            [
                ("file_version", raw.file_version),
                ("base_currency", raw.base_currency),
                ("data_min", _iso(raw.data_min)),
                ("data_max", _iso(raw.data_max)),
                ("warnings", json.dumps(list(raw.warnings), ensure_ascii=False)),
            ],
        )
        self._conn.executemany(
            "INSERT INTO accounts "
            "(ordinal, id, parent_id, type_code, name, currency, opened) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    ordinal,
                    account.id,
                    account.parent_id,
                    account.type_code,
                    account.name,
                    account.currency,
                    _iso(account.opened),
                )
                for ordinal, account in enumerate(raw.accounts)
            ],
        )
        self._conn.executemany(
            "INSERT INTO securities "
            "(ordinal, id, name, symbol, type_code, trading_currency) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    ordinal,
                    security.id,
                    security.name,
                    security.symbol,
                    security.type_code,
                    security.trading_currency,
                )
                for ordinal, security in enumerate(raw.securities)
            ],
        )
        self._conn.executemany(
            "INSERT INTO currencies "
            "(ordinal, id, name, symbol, type_code) VALUES (?, ?, ?, ?, ?)",
            [
                (ordinal, currency.id, currency.name, currency.symbol, currency.type_code)
                for ordinal, currency in enumerate(raw.currencies)
            ],
        )
        pair_rows = []
        price_rows = []
        for pair_ordinal, pair in enumerate(raw.prices):
            pair_rows.append((pair_ordinal, pair.from_id, pair.to_id))
            for price_ordinal, price in enumerate(pair.prices):
                numerator, denominator = _rational_parts(price.price)
                price_rows.append(
                    (
                        pair_ordinal,
                        price_ordinal,
                        _iso(price.date),
                        numerator,
                        denominator,
                        price.source,
                    )
                )
        self._conn.executemany(
            "INSERT INTO price_pairs (ordinal, from_id, to_id) VALUES (?, ?, ?)",
            pair_rows,
        )
        self._conn.executemany(
            "INSERT INTO prices "
            "(pair_ordinal, ordinal, date, price_num, price_den, source) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            price_rows,
        )

        tx_rows = []
        split_rows = []
        for tx_ordinal, tx in enumerate(raw.transactions):
            tx_rows.append(
                (
                    tx_ordinal,
                    tx.id,
                    _iso(tx.post_date),
                    _iso(tx.entry_date),
                    tx.commodity,
                    tx.memo,
                )
            )
            for split_ordinal, split in enumerate(tx.splits):
                value_num, value_den = _rational_parts(split.value)
                shares_num, shares_den = _rational_parts(split.shares)
                price_num, price_den = _rational_parts(split.price)
                split_rows.append(
                    (
                        tx_ordinal,
                        tx.id,
                        split_ordinal,
                        split.id,
                        split.account_id,
                        value_num,
                        value_den,
                        shares_num,
                        shares_den,
                        price_num,
                        price_den,
                        split.action,
                        split.memo,
                    )
                )
        self._conn.executemany(
            "INSERT INTO transactions "
            "(ordinal, id, post_date, entry_date, commodity, memo) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            tx_rows,
        )
        self._conn.executemany(
            "INSERT INTO splits "
            "(tx_ordinal, tx_id, ordinal, id, account_id, value_num, value_den, "
            "shares_num, shares_den, price_num, price_den, action, memo) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            split_rows,
        )

    def accounts(self) -> list[RawAccount]:
        with self.lock:
            rows = self._conn.execute(
                "SELECT id, parent_id, type_code, name, currency, opened "
                "FROM accounts ORDER BY ordinal"
            ).fetchall()
        return [
            RawAccount(
                id=row[0],
                parent_id=row[1],
                type_code=row[2],
                name=row[3],
                currency=row[4],
                opened=_date(row[5]),
            )
            for row in rows
        ]

    def securities(self) -> list[RawSecurity]:
        with self.lock:
            rows = self._conn.execute(
                "SELECT id, name, symbol, type_code, trading_currency "
                "FROM securities ORDER BY ordinal"
            ).fetchall()
        return [
            RawSecurity(
                id=row[0],
                name=row[1],
                symbol=row[2],
                type_code=row[3],
                trading_currency=row[4],
            )
            for row in rows
        ]

    def currencies(self) -> list[RawCurrency]:
        with self.lock:
            rows = self._conn.execute(
                "SELECT id, name, symbol, type_code FROM currencies ORDER BY ordinal"
            ).fetchall()
        return [
            RawCurrency(id=row[0], name=row[1], symbol=row[2], type_code=row[3])
            for row in rows
        ]

    def price_pairs(self) -> list[RawPricePair]:
        with self.lock:
            pairs = self._conn.execute(
                "SELECT ordinal, from_id, to_id FROM price_pairs ORDER BY ordinal"
            ).fetchall()
            price_rows = self._conn.execute(
                "SELECT pair_ordinal, date, price_num, price_den, source "
                "FROM prices ORDER BY pair_ordinal, ordinal"
            ).fetchall()
        prices_by_pair: dict[int, list[RawPrice]] = {pair[0]: [] for pair in pairs}
        for pair_ordinal, price_date, numerator, denominator, source in price_rows:
            prices_by_pair[pair_ordinal].append(
                RawPrice(
                    date=_date(price_date),
                    price=Fraction(numerator, denominator),
                    source=source,
                )
            )
        return [
            RawPricePair(
                from_id=pair[1],
                to_id=pair[2],
                prices=tuple(prices_by_pair.get(pair[0], ())),
            )
            for pair in pairs
        ]

    def transactions(self) -> list[RawTransaction]:
        with self.lock:
            tx_rows = self._conn.execute(
                "SELECT ordinal, id, post_date, entry_date, commodity, memo "
                "FROM transactions ORDER BY ordinal"
            ).fetchall()
            split_rows = self._conn.execute(
                "SELECT tx_ordinal, id, account_id, value_num, value_den, "
                "shares_num, shares_den, price_num, price_den, action, memo "
                "FROM splits ORDER BY tx_ordinal, ordinal"
            ).fetchall()
        splits_by_tx: dict[int, list[RawSplit]] = {row[0]: [] for row in tx_rows}
        for row in split_rows:
            (
                tx_ordinal,
                split_id,
                account_id,
                value_num,
                value_den,
                shares_num,
                shares_den,
                price_num,
                price_den,
                action,
                memo,
            ) = row
            splits_by_tx[tx_ordinal].append(
                RawSplit(
                    id=split_id,
                    account_id=account_id,
                    value=Fraction(value_num, value_den),
                    shares=Fraction(shares_num, shares_den),
                    price=Fraction(price_num, price_den),
                    action=action,
                    memo=memo,
                )
            )
        return [
            RawTransaction(
                id=row[1],
                post_date=_date(row[2]),
                entry_date=_date(row[3]),
                commodity=row[4],
                memo=row[5],
                splits=tuple(splits_by_tx.get(row[0], ())),
            )
            for row in tx_rows
        ]

    def raw_file(self) -> RawFile:
        """Reconstruct the original RawFile from SQLite with exact values and order."""
        with self.lock:
            meta = dict(
                self._conn.execute("SELECT key, value FROM file_meta").fetchall()
            )
            warnings_raw = meta.get("warnings") or "[]"
            try:
                warnings = tuple(json.loads(warnings_raw))
            except (TypeError, ValueError):
                warnings = ()
            return RawFile(
                file_version=meta.get("file_version") or "",
                base_currency=meta.get("base_currency") or "",
                accounts=tuple(self.accounts()),
                securities=tuple(self.securities()),
                currencies=tuple(self.currencies()),
                prices=tuple(self.price_pairs()),
                transactions=tuple(self.transactions()),
                data_min=_date(meta.get("data_min")),
                data_max=_date(meta.get("data_max")),
                warnings=warnings,
            )

    def counts(self) -> dict[str, int]:
        with self.lock:
            return {
                table: self._conn.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
                for table in _TABLES
            }
