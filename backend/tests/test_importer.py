from datetime import date
from fractions import Fraction

import pytest

import backend.app.importer as importer_module
from backend.app.gpg_decrypt import KmyDecryptError
from backend.app.importer import ImportService
from backend.app.kmy_xml import KmyParseError
from backend.app.models import ImportReport
from backend.app.session_store import SessionStore


def test_import_roundtrips_exact_rationals_and_builds_report(sample_kmy_bytes):
    store = SessionStore()
    report = ImportService(store).import_bytes(sample_kmy_bytes)

    assert isinstance(report, ImportReport)
    assert store.is_loaded
    assert report.source_format == "xml"
    assert report.file_version == "5.2.2"
    assert report.base_currency == "RUB"
    assert report.counts["transactions"] == 4
    assert report.counts["splits"] == 10
    tx = next(t for t in store.transactions() if t.id == "T_DIV")
    assert tx.splits[1].value == Fraction(-935, 1)
    assert report.action_counts == {
        "Buy": 1,
        "Dividend": 1,
        "IntIncome": 1,
        "Split": 1,
    }
    assert report.data_min == date(2024, 1, 1)
    assert report.data_max == date(2024, 6, 30)
    assert report.data_min <= report.data_max
    assert not any("version" in warning.lower() for warning in report.warnings)


def test_reimport_replaces_session_and_unknown_action_warns(sample_kmy_bytes):
    store = SessionStore()
    svc = ImportService(store)
    svc.import_bytes(sample_kmy_bytes)
    assert store.counts()["transactions"] == 4

    unknown = sample_kmy_bytes.replace(b'action="Buy"', b'action="MysteryAction"')
    report = svc.import_bytes(unknown)

    assert store.counts()["transactions"] == 4
    assert store.counts()["splits"] == 10
    assert report.counts["transactions"] == 4
    assert report.action_counts == {
        "MysteryAction": 1,
        "Dividend": 1,
        "IntIncome": 1,
        "Split": 1,
    }
    assert "UnknownAction: MysteryAction (1)" in report.warnings
    assert any("MysteryAction" in w for w in report.warnings)
    store.clear()
    assert not store.is_loaded


def test_import_failure_preserves_previous_session(sample_kmy_bytes):
    store = SessionStore()
    svc = ImportService(store)
    svc.import_bytes(sample_kmy_bytes)
    before_transactions = store.transactions()
    before_counts = store.counts()

    with pytest.raises(KmyParseError):
        svc.import_bytes(b"<KMYMONEY><ACCOUNTS></KMYMONEY>")
    assert store.is_loaded
    assert store.counts() == before_counts
    assert store.transactions() == before_transactions

    with pytest.raises(KmyDecryptError):
        svc.import_bytes(b"")
    assert store.is_loaded
    assert store.counts() == before_counts
    assert store.transactions() == before_transactions


def test_unknown_actions_are_aggregated_into_one_warning_per_action(sample_kmy_bytes):
    data = sample_kmy_bytes.replace(b'action="Buy"', b'action="MysteryAction"')
    data = data.replace(b'action="Split"', b'action="MysteryAction"')

    store = SessionStore()
    report = ImportService(store).import_bytes(data)

    assert report.action_counts == {
        "MysteryAction": 2,
        "Dividend": 1,
        "IntIncome": 1,
    }
    assert [w for w in report.warnings if "UnknownAction" in w] == [
        "UnknownAction: MysteryAction (2)"
    ]


def test_version_and_missing_base_currency_warnings():
    xml = (
        b'<KMYMONEY>'
        b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b"<ACCOUNTS/><SECURITIES/><CURRENCIES/><PRICES/><TRANSACTIONS/>"
        b"</KMYMONEY>"
    )
    store = SessionStore()
    report = ImportService(store).import_bytes(xml)
    assert report.file_version == "5.2.2"
    assert not any("version" in w.lower() for w in report.warnings)
    assert not any("base currency" in w.lower() for w in report.warnings)
    assert report.counts["transactions"] == 0
    assert report.action_counts == {}
    assert store.is_loaded

    no_base = (
        b'<KMYMONEY>'
        b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
        b'<KEYVALUEPAIRS/>'
        b'<ACCOUNTS/><SECURITIES/><CURRENCIES/><PRICES/><TRANSACTIONS/>'
        b"</KMYMONEY>"
    )
    report = ImportService(store).import_bytes(no_base)
    assert report.base_currency == ""
    assert any("base currency" in w.lower() for w in report.warnings)


def test_unsupported_appversion_warns_and_missing_appversion_falls_back(sample_kmy_bytes):
    # APPVERSION present but unsupported -> version warning.
    unsupported = sample_kmy_bytes.replace(
        b'<APPVERSION id="5.2.2"/>', b'<APPVERSION id="5.1.0"/>'
    )
    report = ImportService(SessionStore()).import_bytes(unsupported)
    assert report.file_version == "5.1.0"
    assert any("Unsupported file version" in w for w in report.warnings)

    # APPVERSION absent -> fall back to legacy VERSION id="1" -> version warning.
    no_appversion = sample_kmy_bytes.replace(b'<APPVERSION id="5.2.2"/>', b"")
    report2 = ImportService(SessionStore()).import_bytes(no_appversion)
    assert report2.file_version == "1"
    assert any("Unsupported file version" in w for w in report2.warnings)


def test_import_reports_pgp_source_format(monkeypatch, sample_kmy_bytes):
    monkeypatch.setattr(
        importer_module,
        "decode_kmy",
        lambda data: (sample_kmy_bytes, "pgp"),
    )
    store = SessionStore()
    report = ImportService(store).import_bytes(b"encrypted-bytes")
    assert report.source_format == "pgp"
    assert report.counts["transactions"] == 4
    assert store.is_loaded
