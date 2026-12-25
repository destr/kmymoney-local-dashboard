from __future__ import annotations

import asyncio
import json
import logging
import stat
import threading
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette import formparsers

import backend.app.api as api_module
import backend.app.importer as importer_module
import backend.app.ledger as ledger_module
import backend.app.main as main_module
from backend.app.api import AppState, create_app
from backend.app.gpg_decrypt import MAX_KMY_BYTES, KmyDecryptError


def _app(tmp_path: Path) -> TestClient:
    return TestClient(create_app(AppState(config_path=tmp_path / "config.json")))


def _import_sample(client: TestClient, sample_kmy_bytes: bytes, name: str = "sample.kmy"):
    return client.post(
        "/api/import",
        files={"file": (name, sample_kmy_bytes, "application/xml")},
    )


def _deposit_body(**overrides):
    body = {
        "rate_annual": "12",
        "start_date": "2024-01-01",
        "end_date": "2026-01-01",
        "frequency": "monthly",
        "capitalization": False,
        "note": "",
    }
    body.update(overrides)
    return body


def _assert_cache_control(response):
    assert response.headers["cache-control"] == "no-store"


def test_api_import_roles_deposits_reports_and_privacy(
    tmp_path, sample_kmy_bytes
):
    client = _app(tmp_path)
    assert client.get("/api/status").json()["loaded"] is False
    assert client.get("/api/result?scope=portfolio&preset=all").status_code == 409
    r = _import_sample(client, sample_kmy_bytes)
    assert r.status_code == 200 and r.json()["counts"]["transactions"] > 0
    assert client.get("/api/status").json()["loaded"] is True
    assert (
        client.get("/api/result?scope=portfolio&preset=all").headers["cache-control"]
        == "no-store"
    )
    assert client.put("/api/accounts/roles", json={"roles": {"A4": "deposit"}}).status_code == 200
    assert stat.S_IMODE((tmp_path / "config.json").stat().st_mode) == 0o600
    dep = {
        "rate_annual": "12",
        "start_date": "2025-01-01",
        "end_date": "2027-01-01",
        "frequency": "monthly",
        "capitalization": False,
        "note": "",
    }
    assert client.put("/api/deposits/A4", json=dep).status_code == 200
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert set(cfg["deposits"]["A4"]) == {
        "rate_annual",
        "start_date",
        "end_date",
        "frequency",
        "capitalization",
        "note",
    }
    assert all(
        word not in json.dumps(cfg, ensure_ascii=False).lower()
        for word in ["balance", "amount", "transaction", "memo"]
    )
    assert client.get("/api/passive-income?scope=deposits").status_code == 200
    assert client.post("/api/session/clear").status_code == 200
    assert client.get("/api/result?scope=portfolio&preset=all").status_code == 409
    assert (tmp_path / "config.json").exists()


def test_status_reports_import_summary_and_empty_state(tmp_path, sample_kmy_bytes):
    client = _app(tmp_path)
    empty = client.get("/api/status")
    assert empty.status_code == 200
    assert empty.json() == {
        "loaded": False,
        "report": None,
        "data_min": None,
        "data_max": None,
        "base_currency": None,
    }
    _assert_cache_control(empty)

    assert _import_sample(client, sample_kmy_bytes).status_code == 200
    status = client.get("/api/status").json()
    assert status["loaded"] is True
    assert status["base_currency"] == "RUB"
    assert status["data_min"] == "2024-01-01"
    assert status["data_max"] == "2024-06-30"
    report = status["report"]
    assert report["source_format"] == "xml"
    assert report["file_version"] == "5.2.2"
    assert report["counts"]["transactions"] == 4
    assert report["counts"]["accounts"] == 6
    assert report["action_counts"]["Buy"] == 1
    assert isinstance(report["warnings"], list)


def test_accounts_view_roles_update_and_warnings(tmp_path, sample_kmy_bytes):
    client = _app(tmp_path)
    assert client.get("/api/accounts").status_code == 409
    _import_sample(client, sample_kmy_bytes)

    r = client.get("/api/accounts")
    assert r.status_code == 200
    body = r.json()
    assert body["warnings"] == []
    accounts = {item["id"]: item for item in body["accounts"]}
    assert accounts["A4"]["name"] == "Savings Deposit"
    assert accounts["A4"]["role"] == "deposit"
    assert accounts["A4"]["hint"] == "deposit"
    assert accounts["A4"]["type_code"] == "2"
    assert accounts["A4"]["currency"] == "RUB"
    assert accounts["A4"]["parent_id"] == ""
    assert accounts["A1"]["role"] == "portfolio"
    assert accounts["A1"]["hint"] == "portfolio"

    r = client.put("/api/accounts/roles", json={"roles": {"A4": "other"}})
    assert r.status_code == 200
    assert r.json()["roles"]["A4"] == "other"
    assert r.json()["warnings"] == []
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert cfg["roles"] == {"A4": "other"}
    assert stat.S_IMODE((tmp_path / "config.json").stat().st_mode) == 0o600
    accounts = {item["id"]: item for item in client.get("/api/accounts").json()["accounts"]}
    assert accounts["A4"]["role"] == "other"
    assert accounts["A4"]["hint"] == "deposit"

    # Unknown role is rejected by schema validation.
    assert (
        client.put("/api/accounts/roles", json={"roles": {"A4": "savings"}}).status_code
        == 422
    )

    # Unknown account is ignored with a warning and not persisted.
    r = client.put("/api/accounts/roles", json={"roles": {"A_SAVINGS": "deposit"}})
    assert r.status_code == 200
    assert any("A_SAVINGS" in warning for warning in r.json()["warnings"])
    assert "A_SAVINGS" not in json.loads((tmp_path / "config.json").read_text())["roles"]

    # Category accounts can only be "other".
    r = client.put("/api/accounts/roles", json={"roles": {"A5": "portfolio"}})
    assert r.status_code == 200
    assert any("A5" in warning for warning in r.json()["warnings"])
    accounts = {item["id"]: item for item in client.get("/api/accounts").json()["accounts"]}
    assert accounts["A5"]["role"] == "other"
    assert "A5" not in json.loads((tmp_path / "config.json").read_text())["roles"]

    # Moving A4 back to deposit restores deposit listing.
    assert (
        client.put("/api/accounts/roles", json={"roles": {"A4": "deposit"}}).status_code
        == 200
    )
    deposits = client.get("/api/deposits").json()
    assert [item["account_id"] for item in deposits["items"]] == ["A4"]


def test_deposits_crud_validation_and_private_config(tmp_path, sample_kmy_bytes):
    client = _app(tmp_path)
    assert client.get("/api/deposits").status_code == 409
    _import_sample(client, sample_kmy_bytes)

    listing = client.get("/api/deposits")
    assert listing.status_code == 200
    body = listing.json()
    assert body["as_of"] == "2024-06-30"
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["account_id"] == "A4"
    assert item["name"] == "Savings Deposit"
    assert item["balance"] == "0.00"
    assert item["actual_trailing_gross"] == "0.00"
    assert item["forecast_12m_gross"] == "0.00"
    assert item["params"] is None
    assert item["status"] == "no_params"

    dep = _deposit_body(rate_annual="12.5", frequency="quarterly", note="safe note")
    r = client.put("/api/deposits/A4", json=dep)
    assert r.status_code == 200
    saved = r.json()
    assert saved["account_id"] == "A4"
    assert saved["status"] == "ok"
    assert saved["params"]["rate_annual"] == "12.5"
    assert saved["params"]["frequency"] == "quarterly"
    assert saved["params"]["capitalization"] is False
    assert saved["params"]["note"] == "safe note"

    cfg_raw = (tmp_path / "config.json").read_text()
    cfg = json.loads(cfg_raw)
    assert set(cfg) == {"version", "roles", "deposits", "settings"}
    assert set(cfg["deposits"]["A4"]) == {
        "rate_annual",
        "start_date",
        "end_date",
        "frequency",
        "capitalization",
        "note",
    }
    assert all(
        word not in cfg_raw.lower()
        for word in ["balance", "amount", "transaction", "memo"]
    )

    listing = client.get("/api/deposits").json()
    assert listing["items"][0]["params"]["rate_annual"] == "12.5"
    assert listing["items"][0]["status"] == "ok"

    # Validation failures return 422 and do not overwrite params.
    for bad in (
        _deposit_body(rate_annual="0"),
        _deposit_body(rate_annual="-5"),
        _deposit_body(rate_annual="not-a-number"),
        _deposit_body(start_date="2026-01-01", end_date="2026-01-01"),
        _deposit_body(start_date="2026-02-01", end_date="2026-01-01"),
        _deposit_body(frequency="weekly"),
    ):
        assert client.put("/api/deposits/A4", json=bad).status_code == 422
    assert client.get("/api/deposits").json()["items"][0]["status"] == "ok"

    # Non-deposit account and unknown account are rejected.
    assert client.put("/api/deposits/A1", json=dep).status_code == 409
    assert client.put("/api/deposits/NOPE", json=dep).status_code == 404
    assert client.delete("/api/deposits/NOPE").status_code == 404

    deleted = client.delete("/api/deposits/A4")
    assert deleted.status_code == 200
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert cfg["deposits"] == {}
    assert client.get("/api/deposits").json()["items"][0]["params"] is None
    # Deleting already-missing params is idempotent.
    assert client.delete("/api/deposits/A4").status_code == 200

    # Changing role away from deposit blocks saving parameters.
    assert (
        client.put("/api/accounts/roles", json={"roles": {"A4": "other"}}).status_code
        == 200
    )
    assert client.put("/api/deposits/A4", json=dep).status_code == 409


def test_deposits_view_uses_single_ledger_sweep(tmp_path, sample_kmy_bytes, monkeypatch):
    client = _app(tmp_path)
    assert _import_sample(client, sample_kmy_bytes).status_code == 200

    real = ledger_module._calculate_ledger_core
    calls: list[int] = []

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ledger_module, "_calculate_ledger_core", counting)
    r = client.get("/api/deposits")
    assert r.status_code == 200
    assert [item["account_id"] for item in r.json()["items"]] == ["A4"]
    # The deposits view must reuse the passive report's ledger rather than
    # recomputing additional full ledger passes.
    assert len(calls) == 1


def test_result_endpoint_shape_periods_and_drilldown(tmp_path, sample_kmy_bytes):
    client = _app(tmp_path)
    _import_sample(client, sample_kmy_bytes)

    r = client.get("/api/result?scope=portfolio&preset=all")
    assert r.status_code == 200
    _assert_cache_control(r)
    body = r.json()
    assert body["scope"] == "portfolio"
    assert body["start"] == "2024-01-01"
    assert body["end"] == "2024-06-30"
    assert body["window"]["end"] == "2024-06-30"
    for key in (
        "v_start",
        "v_end",
        "contributions",
        "withdrawals",
        "absolute_result",
    ):
        assert isinstance(body[key], str)
        assert "." in body[key] and len(body[key].split(".")[1]) == 2
    assert body["xirr"] is None or isinstance(body["xirr"], (int, float))
    expected_components = {
        "dividends",
        "deposit_interest",
        "realized_pnl",
        "unrealized_pnl",
        "fx_effect",
        "other_income",
        "fees",
        "taxes",
        "unexplained",
    }
    assert set(body["components"]) == expected_components
    assert all(
        value is None or (isinstance(value, str) and "." in value)
        for value in body["components"].values()
    )
    assert body["positions"]
    position = body["positions"][0]
    for key in (
        "entity_id",
        "entity_type",
        "name",
        "v_start",
        "v_end",
        "dividends",
        "deposit_interest",
        "realized_pnl",
        "unrealized_pnl",
        "fx_effect",
        "fees",
        "taxes",
        "other",
        "result",
        "share_of_result",
    ):
        assert key in position
    assert body["yearly"]
    year = body["yearly"][0]
    assert year["period_start"] == "2024-01-01"
    assert year["period_end"] == "2024-06-30"
    assert isinstance(body["warnings"], list)

    # Every component drilldown reconciles with the serialized component.
    for component, value in body["components"].items():
        d = client.get(
            "/api/result/drilldown",
            params={
                "scope": "portfolio",
                "preset": "all",
                "component": component,
            },
        )
        assert d.status_code == 200, component
        _assert_cache_control(d)
        drill = d.json()
        assert set(drill) == {"rows", "total"}
        row_sum = sum((Decimal(row["amount"]) for row in drill["rows"]), Decimal(0))
        if value is not None:
            assert abs(row_sum - Decimal(value)) <= Decimal("0.05")
            assert abs(Decimal(drill["total"]) - Decimal(value)) <= Decimal("0.05")
        else:
            assert drill["rows"] == []
            assert drill["total"] == "0.00"

    dividends = client.get(
        "/api/result/drilldown",
        params={
            "scope": "portfolio",
            "preset": "all",
            "component": "dividends",
        },
    ).json()
    assert dividends["rows"]
    row = dividends["rows"][0]
    for key in (
        "date",
        "account_id",
        "entity_type",
        "entity_id",
        "operation_type",
        "label",
        "shares",
        "price",
        "amount",
        "fee",
        "tax",
        "tx_id",
    ):
        assert key in row
    assert row["tx_id"] == "T_DIV"
    dividend_filtered = client.get(
        "/api/result/drilldown",
        params={
            "scope": "portfolio",
            "preset": "all",
            "component": "dividends",
            "entity_id": "E1",
        },
    )
    assert dividend_filtered.status_code == 200
    filtered_body = dividend_filtered.json()
    assert filtered_body["rows"]
    assert all(row["entity_id"] == "E1" for row in filtered_body["rows"])
    assert abs(
        sum(Decimal(row["amount"]) for row in filtered_body["rows"])
        - Decimal(filtered_body["total"])
    ) <= Decimal("0.05")
    assert Decimal(filtered_body["total"]) <= Decimal(dividends["total"])

    # Custom period clamping and validation.
    custom = client.get(
        "/api/result",
        params={
            "scope": "portfolio",
            "preset": "custom",
            "start": "2024-02-01",
            "end": "2025-01-01",
        },
    )
    assert custom.status_code == 200
    assert custom.json()["end"] == "2024-06-30"
    assert any("clamped" in warning for warning in custom.json()["warnings"])

    assert (
        client.get("/api/result", params={"scope": "portfolio", "preset": "custom"}).status_code
        == 422
    )
    assert (
        client.get(
            "/api/result",
            params={
                "scope": "portfolio",
                "preset": "custom",
                "start": "2024-06-01",
                "end": "2024-01-01",
            },
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/result",
            params={
                "scope": "portfolio",
                "preset": "custom",
                "start": "not-a-date",
                "end": "2024-06-01",
            },
        ).status_code
        == 422
    )
    assert client.get("/api/result?scope=assets&preset=all").status_code == 422
    assert client.get("/api/result?scope=portfolio&preset=monthly").status_code == 422
    assert (
        client.get(
            "/api/result/drilldown",
            params={"scope": "portfolio", "preset": "all", "component": "bogus"},
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/result/drilldown",
            params={"scope": "portfolio", "preset": "all"},
        ).status_code
        == 422
    )


def test_result_drilldown_and_reports_require_loaded_session(tmp_path):
    client = _app(tmp_path)
    for path in (
        "/api/result?scope=portfolio&preset=all",
        "/api/result/drilldown?scope=portfolio&preset=all&component=dividends",
        "/api/passive-income?scope=combined",
        "/api/passive-income/drilldown?scope=combined&start=2024-01-01&end=2024-06-30",
    ):
        r = client.get(path)
        assert r.status_code == 409, path
        _assert_cache_control(r)
    assert client.put("/api/accounts/roles", json={"roles": {}}).status_code == 409
    assert client.put("/api/deposits/A4", json=_deposit_body()).status_code == 409
    assert client.delete("/api/deposits/A4").status_code == 409


def test_passive_income_report_and_drilldown(tmp_path, sample_kmy_bytes):
    client = _app(tmp_path)
    _import_sample(client, sample_kmy_bytes)

    r = client.get("/api/passive-income")
    assert r.status_code == 200
    _assert_cache_control(r)
    body = r.json()
    assert body["as_of"] == "2024-06-30"
    assert body["fact_window_start"] == "2023-07-01"
    assert body["forecast_window_end"] == "2025-06-30"
    facts = body["facts"]
    assert facts["dividends_gross"] == "935.00"
    assert facts["coupons_gross"] == "500.00"
    assert facts["deposit_interest_gross"] == "0.00"
    assert facts["trailing_gross"] == "1435.00"
    assert facts["monthly_average_gross"] == "119.58"
    assert facts["monthly"]
    assert all(
        {"month", "gross", "net", "tax", "status"} <= set(row)
        for row in facts["monthly"]
    )
    forecast = body["forecast"]
    assert forecast["calendar"]
    assert all(event["status"] == "estimate" for event in forecast["calendar"])
    assert all(
        {"date", "kind", "entity_type", "entity_id", "name", "amount", "status", "source"}
        <= set(event)
        for event in forecast["calendar"]
    )
    assert forecast["monthly"]
    items = {item["entity_id"]: item for item in body["items"]}
    assert "E1" in items and "A4" in items
    assert items["E1"]["status"] == "ok"
    assert items["A4"]["status"] == "no_params"
    for item in items.values():
        assert isinstance(item["yield_on_cost"], (str, type(None)))
        assert isinstance(item["forecast_12m_gross"], str)
    assert isinstance(body["warnings"], list)

    dividend = client.get(
        "/api/passive-income/drilldown",
        params={
            "scope": "combined",
            "start": body["fact_window_start"],
            "end": body["as_of"],
            "kind": "dividend",
        },
    )
    assert dividend.status_code == 200
    _assert_cache_control(dividend)
    div_body = dividend.json()
    assert div_body["rows"]
    assert div_body["total"] == "935.00"
    assert div_body["rows"][0]["tx_id"] == "T_DIV"
    assert abs(
        sum(Decimal(row["amount"]) for row in div_body["rows"])
        - Decimal(div_body["total"])
    ) <= Decimal("0.05")

    all_income = client.get(
        "/api/passive-income/drilldown",
        params={
            "scope": "combined",
            "start": body["fact_window_start"],
            "end": body["as_of"],
        },
    ).json()
    assert abs(
        Decimal(all_income["total"])
        - (Decimal(body["facts"]["dividends_gross"]) + Decimal(body["facts"]["coupons_gross"]))
    ) <= Decimal("0.05")

    assert (
        client.get(
            "/api/passive-income/drilldown",
            params={
                "scope": "combined",
                "start": body["fact_window_start"],
                "end": body["as_of"],
                "kind": "interest",
            },
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/passive-income/drilldown",
            params={"scope": "combined", "start": "2024-01-01"},
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/passive-income/drilldown",
            params={
                "scope": "combined",
                "start": "2024-06-01",
                "end": "2024-01-01",
            },
        ).status_code
        == 422
    )
    assert client.get("/api/passive-income?scope=bad").status_code == 422


def test_import_errors_are_safe_and_preserve_previous_session(
    tmp_path, sample_kmy_bytes, monkeypatch, caplog
):
    client = _app(tmp_path)
    assert _import_sample(client, sample_kmy_bytes).status_code == 200

    # Invalid XML returns a generic 400 and leaves the current session intact.
    bad = client.post(
        "/api/import",
        files={"file": ("SECRET_FILE_NAME_XYZ.kmy", b"SECRET_BODY_PAYLOAD", "application/xml")},
    )
    assert bad.status_code == 400
    _assert_cache_control(bad)
    assert "SECRET_FILE_NAME_XYZ" not in bad.text
    assert "SECRET_BODY_PAYLOAD" not in bad.text
    assert client.get("/api/status").json()["loaded"] is True
    assert client.get("/api/result?scope=portfolio&preset=all").status_code == 200

    # Empty upload and missing file both return 400.
    empty = client.post(
        "/api/import",
        files={"file": ("empty.kmy", b"", "application/xml")},
    )
    assert empty.status_code == 400
    missing = client.post("/api/import", json={"unexpected": "body"})
    assert missing.status_code == 400
    _assert_cache_control(missing)

    # Decrypt errors never leak details (e.g. gpg stderr).
    def fail_decode(data):
        raise KmyDecryptError("SECRET_GPG_STDERR_TOKEN")

    monkeypatch.setattr(importer_module, "decode_kmy", fail_decode)
    gpg = _import_sample(client, sample_kmy_bytes, name="secret-name.kmy")
    assert gpg.status_code == 400
    assert "SECRET_GPG_STDERR_TOKEN" not in gpg.text
    assert "secret-name.kmy" not in gpg.text
    assert gpg.json()["detail"]
    monkeypatch.undo()

    # Oversized upload returns 413 (constant patched to keep the test small).
    monkeypatch.setattr(api_module, "MAX_KMY_BYTES", 10)
    big = client.post(
        "/api/import",
        files={"file": ("big.kmy", b"x" * 11, "application/xml")},
    )
    assert big.status_code == 413
    _assert_cache_control(big)
    monkeypatch.undo()

    # Request bodies and import names are never logged.
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    secret_name = "UNIQUE_SECRET_IMPORT_NAME_9271.kmy"
    client.post(
        "/api/import",
        files={"file": (secret_name, sample_kmy_bytes, "application/xml")},
    )
    client.put(
        "/api/accounts/roles",
        json={"roles": {"A4": "deposit"}, "secret_body_token": "UNIQUE_SECRET_BODY_8821"},
    )
    logs = caplog.text
    assert secret_name not in logs
    assert "UNIQUE_SECRET_BODY_8821" not in logs
    assert "Buy shares" not in logs


def test_clear_session_and_reset_config_idempotence(tmp_path, sample_kmy_bytes):
    client = _app(tmp_path)
    _import_sample(client, sample_kmy_bytes)
    assert (
        client.put("/api/accounts/roles", json={"roles": {"A4": "deposit", "A1": "other"}}).status_code
        == 200
    )
    assert client.put("/api/deposits/A4", json=_deposit_body()).status_code == 200
    assert (tmp_path / "config.json").exists()

    # Clearing the session keeps the saved config and requires a new import.
    cleared = client.post("/api/session/clear")
    assert cleared.status_code == 200
    _assert_cache_control(cleared)
    assert (tmp_path / "config.json").exists()
    assert client.get("/api/status").json()["loaded"] is False
    for path in (
        "/api/accounts",
        "/api/deposits",
        "/api/result?scope=portfolio&preset=all",
        "/api/passive-income",
    ):
        assert client.get(path).status_code == 409, path

    # Re-importing restores saved roles and deposit params.
    _import_sample(client, sample_kmy_bytes)
    accounts = {item["id"]: item for item in client.get("/api/accounts").json()["accounts"]}
    assert accounts["A1"]["role"] == "other"
    assert accounts["A4"]["role"] == "deposit"
    assert client.get("/api/deposits").json()["items"][0]["params"] is not None

    # Resetting config deletes config.json, resets roles/deposits in memory,
    # and rebuilds engines with automatic hints while keeping the session.
    assert client.delete("/api/config").status_code == 200
    assert not (tmp_path / "config.json").exists()
    assert client.get("/api/status").json()["loaded"] is True
    assert client.get("/api/result?scope=portfolio&preset=all").status_code == 200
    assert client.get("/api/passive-income").status_code == 200
    accounts = {item["id"]: item for item in client.get("/api/accounts").json()["accounts"]}
    assert accounts["A1"]["role"] == "portfolio"
    assert accounts["A4"]["role"] == "deposit"
    deposits = client.get("/api/deposits").json()
    assert deposits["items"][0]["params"] is None
    assert deposits["items"][0]["status"] == "no_params"
    # Deleting config again is idempotent.
    assert client.delete("/api/config").status_code == 200
    assert not (tmp_path / "config.json").exists()


def test_cache_control_and_no_cors_on_api_errors(tmp_path):
    client = _app(tmp_path)
    responses = [
        client.get("/api/status"),
        client.get("/api/result?scope=portfolio&preset=all"),
        client.get("/api/not-a-route"),
        client.put("/api/accounts/roles", json={"roles": {"A4": "bogus"}}),
        client.put("/api/deposits/A4", json={}),
        client.get("/api/passive-income/drilldown"),
    ]
    for response in responses:
        _assert_cache_control(response)
        assert "access-control-allow-origin" not in response.headers
    assert client.get("/api/not-a-route").status_code == 404


def test_static_spa_mount_and_fallback(tmp_path):
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id='root'>SPA</div>")
    (assets / "app.js").write_text("console.log('local');")
    app = create_app(
        AppState(config_path=tmp_path / "config.json"), static_dir=dist
    )
    client = TestClient(app)
    root = client.get("/")
    assert root.status_code == 200
    assert "SPA" in root.text
    fallback = client.get("/result")
    assert fallback.status_code == 200
    assert "SPA" in fallback.text
    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert "console.log" in asset.text
    assert "javascript" in asset.headers["content-type"]
    assert client.get("/assets/missing.js").status_code == 404
    missing_api = client.get("/api/missing")
    assert missing_api.status_code == 404
    assert "SPA" not in missing_api.text
    _assert_cache_control(missing_api)
    assert "access-control-allow-origin" not in root.headers


def test_config_path_env_and_default_and_run_environment(tmp_path, monkeypatch):
    env_config = tmp_path / "env-config.json"
    monkeypatch.setenv("KMY_DASHBOARD_CONFIG", str(env_config))
    state = AppState()
    assert state.config_store.path == env_config

    monkeypatch.delenv("KMY_DASHBOARD_CONFIG")
    monkeypatch.setenv("HOME", str(tmp_path))
    state = AppState()
    assert state.config_store.path == (
        tmp_path / ".config" / "kmymoney-local-dashboard" / "config.json"
    )

    called = {}

    def fake_run(app, host=None, port=None):
        called["app"] = app
        called["host"] = host
        called["port"] = port

    monkeypatch.setattr(main_module.uvicorn, "run", fake_run)
    monkeypatch.setenv("KMY_HOST", "0.0.0.0")
    monkeypatch.setenv("KMY_PORT", "8123")
    monkeypatch.setenv("KMY_DASHBOARD_CONFIG", str(env_config))
    main_module.run()
    assert isinstance(called["app"], FastAPI)
    assert called["host"] == "0.0.0.0"
    assert called["port"] == 8123

    monkeypatch.delenv("KMY_HOST")
    monkeypatch.delenv("KMY_PORT")
    main_module.run()
    assert called["host"] == "127.0.0.1"
    assert called["port"] == 8000


def test_no_dated_deposit_account_crud_and_atomic_failure(tmp_path):
    xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b"<KMYMONEY>"
        b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b'<CURRENCIES><CURRENCY id="RUB" name="Russian Ruble" symbol="R" type="1"/></CURRENCIES>'
        b"<ACCOUNTS>"
        b'<ACCOUNT id="A_EMPTY" parent="" type="2" name="Empty Deposit" '
        b'currency="RUB" opened="2024-01-15"/>'
        b"</ACCOUNTS>"
        b"<TRANSACTIONS/>"
        b"</KMYMONEY>"
    )
    state = AppState(config_path=tmp_path / "config.json")
    client = TestClient(create_app(state), raise_server_exceptions=False)
    imported = client.post(
        "/api/import",
        files={"file": ("no-dated.kmy", xml, "application/xml")},
    )
    assert imported.status_code == 200
    assert imported.json()["counts"]["transactions"] == 0
    status = client.get("/api/status").json()
    assert status["data_min"] is None and status["data_max"] is None

    listing = client.get("/api/deposits")
    assert listing.status_code == 200
    body = listing.json()
    assert body["as_of"] == "2024-01-15"
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["account_id"] == "A_EMPTY"
    assert item["name"] == "Empty Deposit"
    assert item["balance"] == "0.00"
    assert item["actual_trailing_gross"] == "0.00"
    assert item["forecast_12m_gross"] == "0.00"
    assert item["params"] is None
    assert item["status"] == "no_params"

    # A failure while computing the response must not mutate config/disk.
    def fail_serialize(*args, **kwargs):
        raise RuntimeError("boom")

    with pytest.MonkeyPatch.context() as scoped:
        scoped.setattr(api_module, "serialize_deposit_item", fail_serialize)
        failed = client.put(
            "/api/deposits/A_EMPTY", json=_deposit_body()
        )
    assert failed.status_code == 500
    assert not (tmp_path / "config.json").exists()
    assert state.config.deposits == {}
    assert client.get("/api/deposits").json()["items"][0]["params"] is None
    assert client.get("/api/deposits").json()["items"][0]["status"] == "no_params"

    dep = _deposit_body(
        rate_annual="10",
        start_date="2025-01-01",
        end_date="2027-01-01",
        frequency="quarterly",
        capitalization=True,
    )
    saved = client.put("/api/deposits/A_EMPTY", json=dep)
    assert saved.status_code == 200
    item = saved.json()
    assert item["account_id"] == "A_EMPTY"
    assert item["status"] == "ok"
    assert item["params"]["rate_annual"] == "10"
    assert item["params"]["frequency"] == "quarterly"
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert "A_EMPTY" in cfg["deposits"]

    persisted = client.get("/api/deposits").json()["items"][0]
    assert persisted["params"]["rate_annual"] == "10"
    assert persisted["status"] == "ok"

    assert client.delete("/api/deposits/A_EMPTY").status_code == 200
    assert json.loads((tmp_path / "config.json").read_text())["deposits"] == {}
    after_delete = client.get("/api/deposits").json()["items"][0]
    assert after_delete["params"] is None
    assert after_delete["status"] == "no_params"


def test_import_runs_blocking_work_in_worker_thread(
    tmp_path, sample_kmy_bytes, monkeypatch
):
    state = AppState(config_path=tmp_path / "config.json")
    app = create_app(state)
    real_import = state.import_bytes
    started = threading.Event()
    release = threading.Event()

    def blocking_import(data):
        started.set()
        release.wait(timeout=2.0)
        return real_import(data)

    monkeypatch.setattr(state, "import_bytes", blocking_import)

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            task = asyncio.create_task(
                client.post(
                    "/api/import",
                    files={
                        "file": (
                            "sample.kmy",
                            sample_kmy_bytes,
                            "application/xml",
                        )
                    },
                )
            )
            for _ in range(200):
                if started.is_set():
                    break
                await asyncio.sleep(0.01)
            assert started.is_set()
            status = await asyncio.wait_for(
                client.get("/api/status"), timeout=1.0
            )
            assert status.status_code == 200
            assert not task.done()
            release.set()
            response = await asyncio.wait_for(task, timeout=2.0)
            assert response.status_code == 200
            assert response.json()["counts"]["transactions"] > 0

    asyncio.run(scenario())


def test_large_upload_stays_in_memory_and_spool_threshold_above_limit(
    tmp_path, sample_kmy_bytes, monkeypatch
):
    app = create_app(AppState(config_path=tmp_path / "config.json"))
    assert api_module.MULTIPART_SPOOL_MAX_SIZE > MAX_KMY_BYTES
    assert formparsers.MultiPartParser.spool_max_size > 128 * 1024 * 1024

    created = []
    real_factory = formparsers.SpooledTemporaryFile

    def tracking_factory(*args, **kwargs):
        handle = real_factory(*args, **kwargs)
        created.append(handle)
        return handle

    big = sample_kmy_bytes.replace(
        b"<KMYMONEY-FILE>",
        b"<!--" + b"x" * (2 * 1024 * 1024) + b"--><KMYMONEY-FILE>",
        1,
    )
    assert len(big) > 1024 * 1024
    with monkeypatch.context() as scoped:
        scoped.setattr(formparsers, "SpooledTemporaryFile", tracking_factory)
        client = TestClient(app)
        response = client.post(
            "/api/import",
            files={"file": ("big.kmy", big, "application/xml")},
        )
    assert response.status_code == 200
    assert response.json()["counts"]["transactions"] > 0
    assert created
    assert all(not handle._rolled for handle in created)


def test_empty_file_import_reports_and_endpoints_do_not_crash(tmp_path):
    xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b"<KMYMONEY>"
        b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
        b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
        b"<CURRENCIES><CURRENCY id=\"RUB\" name=\"Russian Ruble\" symbol=\"R\" type=\"1\"/></CURRENCIES>"
        b"<ACCOUNTS/>"
        b"<TRANSACTIONS/>"
        b"</KMYMONEY>"
    )
    client = _app(tmp_path)
    r = client.post("/api/import", files={"file": ("empty.kmy", xml, "application/xml")})
    assert r.status_code == 200
    assert r.json()["counts"]["transactions"] == 0
    status = client.get("/api/status").json()
    assert status["loaded"] is True
    assert status["data_min"] is None
    assert status["data_max"] is None
    result = client.get("/api/result?scope=portfolio&preset=all")
    assert result.status_code == 200
    assert result.json()["positions"] == []
    assert result.json()["absolute_result"] == "0.00"
    assert result.json()["warnings"]
    passive = client.get("/api/passive-income?scope=combined")
    assert passive.status_code == 200
    assert passive.json()["items"] == []
    assert passive.json()["facts"]["trailing_gross"] == "0.00"
    assert client.get("/api/accounts").json()["accounts"] == []
    deposits = client.get("/api/deposits")
    assert deposits.status_code == 200
    assert deposits.json()["items"] == []
