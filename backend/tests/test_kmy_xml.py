from datetime import date
from fractions import Fraction

import pytest

from backend.app.kmy_xml import KmyParseError, parse_kmy_xml
from backend.app.models import RawFile


def test_parse_realistic_multisplit_and_exact_values(sample_kmy_bytes):
    raw = parse_kmy_xml(sample_kmy_bytes)
    assert raw.base_currency == "RUB"
    assert raw.accounts[0].id == "A1"
    tx = next(t for t in raw.transactions if t.id == "T_DIV")
    assert [s.action for s in tx.splits] == ["", "", "", "Dividend"]
    assert tx.splits[1].value == Fraction(-935, 1)
    assert tx.splits[2].value == Fraction(121, 1)
    assert raw.data_min == date(2024, 1, 1)
    assert raw.data_max == date(2024, 6, 30)


def test_parse_fixture_sections_and_preserves_order(sample_kmy_bytes):
    raw = parse_kmy_xml(sample_kmy_bytes)
    assert isinstance(raw, RawFile)
    assert raw.file_version == "5.2.2"
    assert raw.warnings == ()
    assert [a.type_code for a in raw.accounts] == ["7", "15", "1", "2", "12", "13"]
    assert raw.accounts[1].parent_id == "A1"
    assert raw.accounts[0].opened == date(2024, 1, 1)
    assert raw.securities[0].id == "E1"
    assert raw.securities[0].trading_currency == "RUB"
    assert raw.currencies[0].id == "RUB"
    assert len(raw.prices) == 1
    pair = raw.prices[0]
    assert (pair.from_id, pair.to_id) == ("E1", "RUB")
    assert [p.date for p in pair.prices] == [date(2024, 2, 1), date(2024, 6, 30)]
    assert [p.price for p in pair.prices] == [Fraction(100), Fraction(105)]
    assert all(p.source == "Manual" for p in pair.prices)
    actions = [s.action for t in raw.transactions for s in t.splits]
    assert "Buy" in actions
    assert "IntIncome" in actions
    assert "Split" in actions
    div = next(t for t in raw.transactions if t.id == "T_DIV")
    assert [s.id for s in div.splits] == ["S_DIV_1", "S_DIV_2", "S_DIV_3", "S_DIV_4"]
    assert div.post_date == date(2024, 3, 15)
    assert div.entry_date == date(2024, 3, 14)
    assert div.commodity == "RUB"
    assert div.memo == "Dividend"


def test_file_version_prefers_appversion_over_version():
    xml = (
        b'<KMYMONEY>'
        b'<FILEINFO><VERSION id="1"/><APPVERSION id="5.2.2"/></FILEINFO>'
        b"<ACCOUNTS/><TRANSACTIONS/>"
        b"</KMYMONEY>"
    )
    raw = parse_kmy_xml(xml)
    assert raw.file_version == "5.2.2"
    assert not any("VERSION" in w for w in raw.warnings)


def test_file_version_falls_back_to_version_when_appversion_absent():
    xml = (
        b'<KMYMONEY>'
        b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
        b"<ACCOUNTS/><TRANSACTIONS/>"
        b"</KMYMONEY>"
    )
    raw = parse_kmy_xml(xml)
    assert raw.file_version == "5.2.2"
    assert not any("VERSION" in w for w in raw.warnings)


def test_missing_fileinfo_version_and_appversion_warns():
    xml = (
        b'<KMYMONEY>'
        b"<FILEINFO/>"
        b"<ACCOUNTS/><TRANSACTIONS/>"
        b"</KMYMONEY>"
    )
    raw = parse_kmy_xml(xml)
    assert raw.file_version == ""
    assert any("VERSION" in w for w in raw.warnings)


def test_missing_base_currency_warns_and_falls_back_only_with_rub():
    xml = (
        b'<KMYMONEY>'
        b'<FILEINFO><VERSION id="1"/></FILEINFO>'
        b'<CURRENCIES><CURRENCY id="RUB" name="Russian Ruble" symbol="R"/></CURRENCIES>'
        b"<ACCOUNTS/><TRANSACTIONS/>"
        b"</KMYMONEY>"
    )
    raw = parse_kmy_xml(xml)
    assert raw.base_currency == "RUB"
    assert any("base" in w.lower() or "currency" in w.lower() for w in raw.warnings)
    assert any("KEYVALUEPAIRS" in w for w in raw.warnings)

    no_rub = (
        b'<KMYMONEY>'
        b'<FILEINFO><VERSION id="1"/></FILEINFO>'
        b'<KEYVALUEPAIRS/>'
        b'<CURRENCIES><CURRENCY id="USD" name="US Dollar" symbol="$"/></CURRENCIES>'
        b"<ACCOUNTS/><TRANSACTIONS/>"
        b"</KMYMONEY>"
    )
    raw_no_rub = parse_kmy_xml(no_rub)
    assert raw_no_rub.base_currency == ""
    assert any("base" in w.lower() or "currency" in w.lower() for w in raw_no_rub.warnings)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"not xml at all",
        b"<KMYMONEY><ACCOUNTS></KMYMONEY>",
        b'<!ENTITY x "y"><KMYMONEY><ACCOUNTS/><TRANSACTIONS/></KMYMONEY>',
        b"<!DOCTYPE OTHER><KMYMONEY><ACCOUNTS/><TRANSACTIONS/></KMYMONEY>",
        b'<!DOCTYPE KMYMONEY SYSTEM "http://evil.dtd"><KMYMONEY><ACCOUNTS/><TRANSACTIONS/></KMYMONEY>',
        b'<!DOCTYPE KMYMONEY PUBLIC "-//x" "http://evil.dtd"><KMYMONEY><ACCOUNTS/><TRANSACTIONS/></KMYMONEY>',
        b"<!DOCTYPE KMYMONEY [<!ENTITY x 'y'>]><KMYMONEY><ACCOUNTS/><TRANSACTIONS/></KMYMONEY>",
        b"<!DOCTYPE KMYMONEY-FILE SYSTEM 'x'><KMYMONEY-FILE><ACCOUNTS/><TRANSACTIONS/></KMYMONEY-FILE>",
        b"<NOTKMYMONEY><ACCOUNTS/><TRANSACTIONS/></NOTKMYMONEY>",
    ],
)
def test_malformed_unsafe_or_wrong_root_xml_raises(payload):
    with pytest.raises(KmyParseError):
        parse_kmy_xml(payload)


def test_parse_kmymoney_file_root_with_real_header_and_doctype():
    xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b"<!DOCTYPE KMYMONEY-FILE>\n"
        b"<KMYMONEY-FILE>"
        b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b"<ACCOUNTS/><SECURITIES/><CURRENCIES/><PRICES/><TRANSACTIONS/>"
        b"</KMYMONEY-FILE>"
    )
    raw = parse_kmy_xml(xml)
    assert raw.file_version == "5.2.2"
    assert raw.base_currency == "RUB"
    assert raw.warnings == ()


def test_parse_legacy_doctype_kmymoney_is_allowed():
    xml = (
        b"<!DOCTYPE KMYMONEY>"
        b"<KMYMONEY><ACCOUNTS/><TRANSACTIONS/></KMYMONEY>"
    )
    raw = parse_kmy_xml(xml)
    assert raw.accounts == ()
    assert raw.transactions == ()


def test_parse_parentaccount_attribute_with_legacy_parent_fallback():
    xml = (
        b"<KMYMONEY>"
        b'<FILEINFO><VERSION id="1"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b"<ACCOUNTS>"
        b'<ACCOUNT id="A1" parentaccount="" type="7" name="Brokerage"/>'
        b'<ACCOUNT id="A2" parentaccount="A1" type="1" name="Cash"/>'
        b'<ACCOUNT id="A3" parent="A1" type="15" name="Shares"/>'
        b"</ACCOUNTS>"
        b"<TRANSACTIONS/>"
        b"</KMYMONEY>"
    )
    raw = parse_kmy_xml(xml)
    assert [a.parent_id for a in raw.accounts] == ["", "A1", "A1"]


def test_parse_trading_currency_attribute_variants():
    def build(attr: bytes) -> bytes:
        return (
            b"<KMYMONEY>"
            b'<FILEINFO><VERSION id="1"/></FILEINFO>'
            b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
            b"<ACCOUNTS/>"
            b'<SECURITIES><SECURITY id="E1" name="X" symbol="X" type="1" '
            + attr
            + b"/></SECURITIES>"
            b"<TRANSACTIONS/>"
            b"</KMYMONEY>"
        )

    assert (
        parse_kmy_xml(build(b'trading-currency="USD"')).securities[0].trading_currency
        == "USD"
    )
    assert (
        parse_kmy_xml(build(b'tradingcurrency="USD"')).securities[0].trading_currency
        == "USD"
    )
    assert (
        parse_kmy_xml(build(b'tradingCurrency="USD"')).securities[0].trading_currency
        == "USD"
    )


def test_missing_required_sections_raise_but_empty_ones_are_accepted():
    with pytest.raises(KmyParseError):
        parse_kmy_xml(b"<KMYMONEY><TRANSACTIONS/></KMYMONEY>")
    with pytest.raises(KmyParseError):
        parse_kmy_xml(b"<KMYMONEY><ACCOUNTS/></KMYMONEY>")

    raw = parse_kmy_xml(b"<KMYMONEY><ACCOUNTS/><TRANSACTIONS/></KMYMONEY>")
    assert raw.accounts == ()
    assert raw.transactions == ()
    assert raw.data_min is None
    assert raw.data_max is None
    assert any("FILEINFO" in w for w in raw.warnings)
    assert any("PRICES" in w for w in raw.warnings)
    assert any("base" in w.lower() or "currency" in w.lower() for w in raw.warnings)


def test_missing_optional_attributes_use_defaults():
    xml = (
        b'<KMYMONEY>'
        b'<FILEINFO><VERSION id="1"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b'<ACCOUNTS><ACCOUNT id="A1"/></ACCOUNTS>'
        b'<TRANSACTIONS><TRANSACTION id="T1" postdate="2024-01-01">'
        b'<SPLITS><SPLIT id="S1" account="A1"/></SPLITS>'
        b"</TRANSACTION></TRANSACTIONS>"
        b"<UNKNOWN_TOP_LEVEL><IGNORED/></UNKNOWN_TOP_LEVEL>"
        b"</KMYMONEY>"
    )
    raw = parse_kmy_xml(xml)
    account = raw.accounts[0]
    assert (account.parent_id, account.type_code, account.name, account.currency) == ("", "", "", "")
    assert account.opened is None
    tx = raw.transactions[0]
    assert tx.post_date == date(2024, 1, 1)
    assert tx.entry_date is None
    assert (tx.commodity, tx.memo) == ("", "")
    split = tx.splits[0]
    assert (split.id, split.account_id) == ("S1", "A1")
    assert split.value == Fraction(0)
    assert split.shares == Fraction(0)
    assert split.price == Fraction(1)
    assert (split.action, split.memo) == ("", "")
    # Missing optional sections warn, but unknown top-level tags are silently ignored.
    assert any("SECURITIES" in w for w in raw.warnings)
    assert any("CURRENCIES" in w for w in raw.warnings)
    assert any("PRICES" in w for w in raw.warnings)


def test_preserves_duplicates_negative_fractions_and_split_order():
    xml = (
        b'<KMYMONEY>'
        b'<FILEINFO><VERSION id="1"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b'<ACCOUNTS><ACCOUNT id="A1" type="1"/></ACCOUNTS>'
        b"<SECURITIES/>"
        b"<CURRENCIES/>"
        b'<PRICES><PRICEPAIR from="E1" to="RUB">'
        b'<PRICE date="2024-02-01" price="100/3" source="s1"/>'
        b'<PRICE date="2024-06-30" price="205/2" source="s2"/>'
        b'<PRICE date="2024-02-01" price="100/3" source="dup"/>'
        b"</PRICEPAIR></PRICES>"
        b"<TRANSACTIONS>"
        b'<TRANSACTION id="T1" postdate="2024-03-01" entrydate="2024-01-01">'
        b"<SPLITS>"
        b'<SPLIT id="S2" account="A1" value="-3/2" shares="-7/4" price="11/3" action="Buy"/>'
        b'<SPLIT id="S1" account="A1" value="-3/2" shares="0/1" price="1/1" action="Sell"/>'
        b'<SPLIT id="S2" account="A1" value="3/2" shares="0/1" price="1/1" action="Dividend"/>'
        b"</SPLITS></TRANSACTION>"
        b'<TRANSACTION id="T1" postdate="2024-05-01" entrydate="2024-05-02">'
        b"<SPLITS/></TRANSACTION>"
        b"</TRANSACTIONS>"
        b"</KMYMONEY>"
    )
    raw = parse_kmy_xml(xml)
    pair = raw.prices[0]
    assert [p.source for p in pair.prices] == ["s1", "s2", "dup"]
    assert pair.prices[0].price == Fraction(100, 3)
    assert pair.prices[1].price == Fraction(205, 2)
    assert len(raw.transactions) == 2
    assert [t.id for t in raw.transactions] == ["T1", "T1"]
    splits = raw.transactions[0].splits
    assert [s.id for s in splits] == ["S2", "S1", "S2"]
    assert [s.action for s in splits] == ["Buy", "Sell", "Dividend"]
    assert splits[0].value == Fraction(-3, 2)
    assert splits[0].shares == Fraction(-7, 4)
    assert splits[0].price == Fraction(11, 3)
    # Price dates and transaction postdates both participate; entrydate is not used.
    assert raw.data_min == date(2024, 2, 1)
    assert raw.data_max == date(2024, 6, 30)


def test_price_only_and_transaction_only_data_range():
    base = (
        b'<KMYMONEY><FILEINFO><VERSION id="1"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b'<ACCOUNTS><ACCOUNT id="A1" type="1"/></ACCOUNTS>'
        b"<SECURITIES/><CURRENCIES/>"
    )
    price_only = base + (
        b'<PRICES><PRICEPAIR from="E1" to="RUB">'
        b'<PRICE date="2023-12-31" price="1/1"/>'
        b"</PRICEPAIR></PRICES>"
        b"<TRANSACTIONS/></KMYMONEY>"
    )
    raw = parse_kmy_xml(price_only)
    assert (raw.data_min, raw.data_max) == (date(2023, 12, 31), date(2023, 12, 31))

    tx_only = base + (
        b"<PRICES/>"
        b'<TRANSACTIONS><TRANSACTION id="T1" postdate="2024-07-04"><SPLITS/></TRANSACTION></TRANSACTIONS>'
        b"</KMYMONEY>"
    )
    raw2 = parse_kmy_xml(tx_only)
    assert (raw2.data_min, raw2.data_max) == (date(2024, 7, 4), date(2024, 7, 4))


def test_invalid_rational_or_date_raises_parse_error():
    bad_rational = (
        b'<KMYMONEY><FILEINFO><VERSION id="1"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b'<ACCOUNTS><ACCOUNT id="A1"/></ACCOUNTS>'
        b'<TRANSACTIONS><TRANSACTION id="T1" postdate="2024-01-01"><SPLITS>'
        b'<SPLIT id="S1" account="A1" value="1/0"/>'
        b"</SPLITS></TRANSACTION></TRANSACTIONS></KMYMONEY>"
    )
    with pytest.raises(KmyParseError):
        parse_kmy_xml(bad_rational)

    bad_date = (
        b'<KMYMONEY><FILEINFO><VERSION id="1"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b'<ACCOUNTS><ACCOUNT id="A1"/></ACCOUNTS>'
        b'<TRANSACTIONS><TRANSACTION id="T1" postdate="not-a-date"><SPLITS/>'
        b"</TRANSACTION></TRANSACTIONS></KMYMONEY>"
    )
    with pytest.raises(KmyParseError):
        parse_kmy_xml(bad_date)


def test_parse_does_not_mutate_input_bytes(sample_kmy_bytes):
    original = bytes(sample_kmy_bytes)
    parse_kmy_xml(sample_kmy_bytes)
    assert sample_kmy_bytes == original

    mutable = bytearray(sample_kmy_bytes)
    snapshot = bytes(mutable)
    parse_kmy_xml(mutable)
    assert mutable == snapshot
