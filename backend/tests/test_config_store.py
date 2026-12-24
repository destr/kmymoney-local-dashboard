import dataclasses
import json
import stat
from datetime import date
from fractions import Fraction

import pytest

from backend.app.config_store import ConfigStore
from backend.app.models import AccountRole, AppConfig, DepositParams


def _deposit(**overrides):
    values = dict(
        rate_annual=Fraction(16),
        start_date=date(2025, 1, 1),
        end_date=date(2027, 1, 1),
        frequency="monthly",
        capitalization=False,
        note="",
    )
    values.update(overrides)
    return DepositParams(**values)


def test_config_roundtrip_is_private_and_0600(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    params = DepositParams(rate_annual=Fraction(16), start_date=date(2025, 1, 1),
                           end_date=date(2027, 1, 1), frequency="monthly",
                           capitalization=False, note="")
    cfg = AppConfig(roles={"A000073": AccountRole.DEPOSIT.value},
                    deposits={"A000073": params})
    store.save(cfg)
    mode = stat.S_IMODE((tmp_path / "config.json").stat().st_mode)
    assert mode == 0o600
    assert store.load() == cfg
    raw = json.loads((tmp_path / "config.json").read_text())
    assert set(raw) == {"version", "roles", "deposits", "settings"}
    assert "amount" not in json.dumps(raw).lower()


def test_missing_file_loads_as_empty_config(tmp_path):
    assert ConfigStore(tmp_path / "config.json").load() == AppConfig()


def test_reset_deletes_file_and_is_idempotent(tmp_path):
    path = tmp_path / "config.json"
    store = ConfigStore(path)
    store.save(AppConfig(roles={"A1": AccountRole.PORTFOLIO.value}))
    assert path.exists()

    store.reset()
    assert not path.exists()
    assert store.load() == AppConfig()

    store.reset()
    assert not path.exists()


def test_roundtrip_preserves_schema_fields_and_formats_fraction(tmp_path):
    path = tmp_path / "config.json"
    store = ConfigStore(path)
    cfg = AppConfig(
        roles={
            "A1": AccountRole.PORTFOLIO.value,
            "A2": AccountRole.OTHER.value,
        },
        deposits={
            "A3": _deposit(
                rate_annual=Fraction("12.5"),
                frequency="quarterly",
                capitalization=True,
                note="вклад",
            )
        },
        settings={"theme": "light", "default_scope": "combined"},
    )
    store.save(cfg)

    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["version"] == 1
    assert raw["roles"] == {"A1": "portfolio", "A2": "other"}
    assert raw["deposits"]["A3"] == {
        "rate_annual": "12.5",
        "start_date": "2025-01-01",
        "end_date": "2027-01-01",
        "frequency": "quarterly",
        "capitalization": True,
        "note": "вклад",
    }
    assert raw["settings"] == {"theme": "light", "default_scope": "combined"}
    assert store.load() == cfg


def test_public_config_types_do_not_contain_amounts_or_descriptions():
    assert {f.name for f in dataclasses.fields(AppConfig)} == {
        "roles",
        "deposits",
        "settings",
    }
    assert {f.name for f in dataclasses.fields(DepositParams)} == {
        "rate_annual",
        "start_date",
        "end_date",
        "frequency",
        "capitalization",
        "note",
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"version": 1, "roles": {}, "deposits": {}, "settings": {}, "unknown": 1},
        {"version": 1, "roles": {}, "deposits": {}},
        {"version": 2, "roles": {}, "deposits": {}, "settings": {}},
        {"version": True, "roles": {}, "deposits": {}, "settings": {}},
        {"version": "1", "roles": {}, "deposits": {}, "settings": {}},
        {"version": 1, "roles": {}, "deposits": {}, "settings": [], "extra": 1},
        {"version": 1, "roles": {"A1": "secret-invalid-role"}, "deposits": {}, "settings": {}},
        {"version": 1, "roles": {"": "other"}, "deposits": {}, "settings": {}},
        {"version": 1, "roles": {"A1": "portfolio"}, "deposits": {}, "settings": []},
        {
            "version": 1,
            "roles": {},
            "deposits": {
                "A1": {
                    "rate_annual": "16",
                    "start_date": "2025-01-01",
                    "end_date": "2027-01-01",
                    "frequency": "monthly",
                    "capitalization": False,
                    "note": "",
                    "extra": "no",
                }
            },
            "settings": {},
        },
        {
            "version": 1,
            "roles": {},
            "deposits": {"A1": {"rate_annual": "not-a-number"}},
            "settings": {},
        },
        {
            "version": 1,
            "roles": {},
            "deposits": {
                "A1": {
                    "rate_annual": "16",
                    "start_date": "2025-01-01",
                    "end_date": "2027-01-01",
                    "frequency": "weekly",
                    "capitalization": False,
                    "note": "",
                }
            },
            "settings": {},
        },
        {
            "version": 1,
            "roles": {},
            "deposits": {
                "A1": {
                    "rate_annual": "16",
                    "start_date": "2025-01-01",
                    "end_date": "2027-01-01",
                    "frequency": "monthly",
                    "capitalization": "false",
                    "note": "",
                }
            },
            "settings": {},
        },
        {
            "version": 1,
            "roles": {},
            "deposits": {
                "A1": {
                    "rate_annual": "16",
                    "start_date": "2025-13-01",
                    "end_date": "2027-01-01",
                    "frequency": "monthly",
                    "capitalization": False,
                    "note": "",
                }
            },
            "settings": {},
        },
    ],
)
def test_load_rejects_invalid_schema(tmp_path, payload):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        ConfigStore(path).load()
    assert "secret-invalid-role" not in str(excinfo.value)


def test_load_rejects_invalid_json_without_leaking_content(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"version": 1, "secret":', encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        ConfigStore(path).load()
    assert "secret" not in str(excinfo.value)


def test_save_rejects_invalid_config(tmp_path):
    path = tmp_path / "config.json"
    store = ConfigStore(path)
    with pytest.raises(ValueError):
        store.save(AppConfig(roles={"A1": "invalid"}))
    with pytest.raises(ValueError):
        store.save(AppConfig(deposits={"A1": _deposit(frequency="weekly")}))
    with pytest.raises(ValueError):
        store.save(AppConfig(deposits={"A1": _deposit(rate_annual=Fraction(-1))}))
    with pytest.raises(ValueError):
        store.save(AppConfig(deposits={"A1": _deposit(end_date=date(2024, 1, 1))}))
    with pytest.raises(ValueError):
        store.save(AppConfig(settings={"bad": object()}))
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


def test_failed_replace_preserves_previous_file_and_cleans_temp(tmp_path, monkeypatch):
    import backend.app.config_store as config_store_module

    path = tmp_path / "config.json"
    store = ConfigStore(path)
    original = AppConfig(roles={"A1": AccountRole.PORTFOLIO.value})
    store.save(original)

    def failing_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(config_store_module.os, "replace", failing_replace)
    with pytest.raises(OSError):
        store.save(AppConfig(roles={"A1": AccountRole.OTHER.value}))

    assert store.load() == original
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_overwrite_keeps_private_mode_and_uses_atomic_temp_files(tmp_path):
    path = tmp_path / "config.json"
    store = ConfigStore(path)
    store.save(AppConfig(roles={"A1": AccountRole.PORTFOLIO.value}))
    store.save(AppConfig(roles={"A1": AccountRole.DEPOSIT.value}))

    assert store.load().roles == {"A1": "deposit"}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]
