"""Safe parser for KMyMoney XML files into raw domain records."""

from __future__ import annotations

from datetime import date
from fractions import Fraction
import re
import xml.etree.ElementTree as ET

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
from backend.app.rational import parse_date, parse_fraction


class KmyParseError(Exception):
    """Raised when KMyMoney input is malformed or unsafe to parse."""


_BENIGN_DOCTYPE_RE = re.compile(
    rb"<!DOCTYPE\s+KMYMONEY(?:-FILE)?\s*>", re.IGNORECASE
)


def _payload(data: bytes) -> bytes:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise KmyParseError("KMyMoney XML input must be bytes")
    payload = bytes(data)
    upper = payload.upper()
    if b"<!ENTITY" in upper:
        raise KmyParseError("XML DOCTYPE and ENTITY declarations are not allowed")
    if b"<!DOCTYPE" in upper:
        # Only the benign, internal-free KMyMoney DOCTYPE is allowed; strip it
        # so ElementTree never has to process an external/internal subset.
        stripped = _BENIGN_DOCTYPE_RE.sub(b"", payload)
        if b"<!DOCTYPE" in stripped.upper():
            raise KmyParseError("XML DOCTYPE and ENTITY declarations are not allowed")
        payload = stripped
    return payload


def _attr(element: ET.Element, name: str, default: str = "") -> str:
    value = element.get(name)
    return default if value is None else value


def _attr_any(element: ET.Element, names: tuple[str, ...], default: str = "") -> str:
    for name in names:
        value = element.get(name)
        if value is not None:
            return value
    return default


def _rational(element: ET.Element, name: str, default: str) -> Fraction:
    raw = element.get(name)
    if raw is None or not raw.strip():
        raw = default
    try:
        return parse_fraction(raw)
    except (ValueError, ZeroDivisionError):
        raise KmyParseError(f"Invalid rational attribute {name!r} on {element.tag}") from None


def _optional_date(element: ET.Element, name: str) -> date | None:
    raw = element.get(name)
    if raw is None or not raw.strip():
        return None
    try:
        return parse_date(raw)
    except ValueError:
        raise KmyParseError(f"Invalid date attribute {name!r} on {element.tag}") from None


def _iter_items(root: ET.Element, section_tag: str, item_tag: str):
    for section in root.findall(section_tag):
        for child in section:
            if child.tag == item_tag:
                yield child


def _optional_section(root: ET.Element, tag: str, warnings: list[str]) -> None:
    if root.find(tag) is None:
        warnings.append(f"Missing optional {tag} section")


def _parse_accounts(root: ET.Element) -> tuple[RawAccount, ...]:
    return tuple(
        RawAccount(
            id=_attr(account, "id"),
            parent_id=_attr_any(account, ("parentaccount", "parent")),
            type_code=_attr(account, "type"),
            name=_attr(account, "name"),
            currency=_attr(account, "currency"),
            opened=_optional_date(account, "opened"),
        )
        for account in _iter_items(root, "ACCOUNTS", "ACCOUNT")
    )


def _parse_securities(root: ET.Element) -> tuple[RawSecurity, ...]:
    securities = []
    for security in _iter_items(root, "SECURITIES", "SECURITY"):
        trading_currency = _attr_any(
            security, ("trading-currency", "tradingcurrency", "tradingCurrency")
        )
        securities.append(
            RawSecurity(
                id=_attr(security, "id"),
                name=_attr(security, "name"),
                symbol=_attr(security, "symbol"),
                type_code=_attr(security, "type"),
                trading_currency=trading_currency,
            )
        )
    return tuple(securities)


def _parse_currencies(root: ET.Element) -> tuple[RawCurrency, ...]:
    return tuple(
        RawCurrency(
            id=_attr(currency, "id"),
            name=_attr(currency, "name"),
            symbol=_attr(currency, "symbol"),
            type_code=_attr(currency, "type"),
        )
        for currency in _iter_items(root, "CURRENCIES", "CURRENCY")
    )


def _parse_prices(root: ET.Element) -> tuple[RawPricePair, ...]:
    pairs = []
    for pair in _iter_items(root, "PRICES", "PRICEPAIR"):
        prices = tuple(
            RawPrice(
                date=_optional_date(price, "date"),
                price=_rational(price, "price", "1/1"),
                source=_attr(price, "source"),
            )
            for price in pair
            if price.tag == "PRICE"
        )
        pairs.append(
            RawPricePair(
                from_id=_attr(pair, "from"),
                to_id=_attr(pair, "to"),
                prices=prices,
            )
        )
    return tuple(pairs)


def _parse_transactions(root: ET.Element) -> tuple[RawTransaction, ...]:
    transactions = []
    for transaction in _iter_items(root, "TRANSACTIONS", "TRANSACTION"):
        post_date = _optional_date(transaction, "postdate")
        if post_date is None:
            post_date = _optional_date(transaction, "entrydate")
        splits = []
        for splits_element in transaction:
            if splits_element.tag != "SPLITS":
                continue
            for split in splits_element:
                if split.tag != "SPLIT":
                    continue
                splits.append(
                    RawSplit(
                        id=_attr(split, "id"),
                        account_id=_attr(split, "account"),
                        value=_rational(split, "value", "0/1"),
                        shares=_rational(split, "shares", "0/1"),
                        price=_rational(split, "price", "1/1"),
                        action=_attr(split, "action"),
                        memo=_attr(split, "memo"),
                    )
                )
        transactions.append(
            RawTransaction(
                id=_attr(transaction, "id"),
                post_date=post_date,
                entry_date=_optional_date(transaction, "entrydate"),
                commodity=_attr(transaction, "commodity"),
                memo=_attr(transaction, "memo"),
                splits=tuple(splits),
            )
        )
    return tuple(transactions)


def parse_kmy_xml(data: bytes) -> RawFile:
    """Parse KMyMoney XML bytes without modifying the input or touching disk."""
    payload = _payload(data)
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        raise KmyParseError("Invalid KMyMoney XML") from None

    if root.tag not in ("KMYMONEY", "KMYMONEY-FILE"):
        raise KmyParseError("Root element is not KMYMONEY")
    if root.find("ACCOUNTS") is None:
        raise KmyParseError("Missing required ACCOUNTS section")
    if root.find("TRANSACTIONS") is None:
        raise KmyParseError("Missing required TRANSACTIONS section")

    warnings: list[str] = []

    file_version = ""
    fileinfo = root.find("FILEINFO")
    if fileinfo is None:
        warnings.append("Missing optional FILEINFO section")
    else:
        app_version = fileinfo.find("APPVERSION")
        version = fileinfo.find("VERSION")
        if app_version is not None:
            file_version = _attr(app_version, "id")
        elif version is not None:
            file_version = _attr(version, "id")
        else:
            warnings.append("Missing FILEINFO/VERSION element")

    base_currency = ""
    key_value_pairs = root.find("KEYVALUEPAIRS")
    if key_value_pairs is None:
        warnings.append("Missing optional KEYVALUEPAIRS section")
    else:
        for pair in key_value_pairs:
            if pair.tag == "PAIR" and pair.get("key") == "kmm-baseCurrency":
                base_currency = _attr(pair, "value").strip()

    _optional_section(root, "SECURITIES", warnings)
    _optional_section(root, "CURRENCIES", warnings)
    _optional_section(root, "PRICES", warnings)

    accounts = _parse_accounts(root)
    securities = _parse_securities(root)
    currencies = _parse_currencies(root)
    prices = _parse_prices(root)
    transactions = _parse_transactions(root)

    if not base_currency:
        if any(currency.id == "RUB" for currency in currencies):
            base_currency = "RUB"
            warnings.append("Missing base currency in KEYVALUEPAIRS; falling back to RUB")
        else:
            warnings.append(
                "Missing base currency in KEYVALUEPAIRS; no RUB currency for fallback"
            )

    dates: list[date] = []
    for transaction in transactions:
        if transaction.post_date is not None:
            dates.append(transaction.post_date)
    for pair in prices:
        for price in pair.prices:
            if price.date is not None:
                dates.append(price.date)

    data_min = min(dates) if dates else None
    data_max = max(dates) if dates else None

    return RawFile(
        file_version=file_version,
        base_currency=base_currency,
        accounts=accounts,
        securities=securities,
        currencies=currencies,
        prices=prices,
        transactions=transactions,
        data_min=data_min,
        data_max=data_max,
        warnings=tuple(warnings),
    )
