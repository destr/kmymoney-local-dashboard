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
