"""Private JSON config store for persistent, non-sensitive settings."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from fractions import Fraction
from pathlib import Path
from typing import Any

from backend.app.models import AccountRole, AppConfig, DepositParams

SCHEMA_VERSION = 1
_CONFIG_KEYS = {"version", "roles", "deposits", "settings"}
_DEPOSIT_KEYS = {
    "rate_annual",
    "start_date",
    "end_date",
    "frequency",
    "capitalization",
    "note",
}
_FREQUENCIES = {"monthly", "quarterly", "semiannual", "end"}
_ROLES = {role.value for role in AccountRole}


def _fraction_to_text(value: Fraction) -> str:
    """Serialize a Fraction exactly as an integer or finite decimal when possible."""
    if value.denominator == 1:
        return str(value.numerator)

    remainder = value.denominator
    twos = 0
    fives = 0
    while remainder % 2 == 0:
        remainder //= 2
        twos += 1
    while remainder % 5 == 0:
        remainder //= 5
        fives += 1
    if remainder != 1:
        return f"{value.numerator}/{value.denominator}"

    digits = max(twos, fives)
    scaled = abs(value.numerator) * (10**digits) // value.denominator
    whole, fractional = divmod(scaled, 10**digits)
    sign = "-" if value.numerator < 0 else ""
    text = f"{sign}{whole}.{fractional:0{digits}d}".rstrip("0")
    return text.rstrip(".") if text.endswith(".") else text


def _parse_rate(value: object) -> Fraction:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("invalid config: deposit rate_annual must be a numeric string")
    try:
        rate = Fraction(value.strip())
    except (ValueError, ZeroDivisionError):
        raise ValueError("invalid config: deposit rate_annual must be a numeric string") from None
    if rate <= 0:
        raise ValueError("invalid config: deposit rate_annual must be positive")
    return rate


def _parse_iso_date(value: object) -> date:
    if not isinstance(value, str):
        raise ValueError("invalid config: deposit dates must be ISO date strings")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError("invalid config: deposit dates must be ISO date strings") from None
    if parsed.isoformat() != value:
        raise ValueError("invalid config: deposit dates must be ISO date strings")
    return parsed


def _validate_deposit(params: object) -> DepositParams:
    if not isinstance(params, DepositParams):
        raise ValueError("invalid config: deposit parameters must be DepositParams")
    if type(params.rate_annual) is not Fraction:
        raise ValueError("invalid config: deposit rate_annual must be a Fraction")
    if params.rate_annual <= 0:
        raise ValueError("invalid config: deposit rate_annual must be positive")
    if type(params.start_date) is not date or type(params.end_date) is not date:
        raise ValueError("invalid config: deposit dates must be date values")
    if params.end_date <= params.start_date:
        raise ValueError("invalid config: deposit end_date must be after start_date")
    if params.frequency not in _FREQUENCIES:
        raise ValueError("invalid config: unknown deposit frequency")
    if type(params.capitalization) is not bool:
        raise ValueError("invalid config: deposit capitalization must be boolean")
    if not isinstance(params.note, str):
        raise ValueError("invalid config: deposit note must be a string")
    return params


def _serialize_deposit(params: DepositParams) -> dict[str, Any]:
    validated = _validate_deposit(params)
    return {
        "rate_annual": _fraction_to_text(validated.rate_annual),
        "start_date": validated.start_date.isoformat(),
        "end_date": validated.end_date.isoformat(),
        "frequency": validated.frequency,
        "capitalization": validated.capitalization,
        "note": validated.note,
    }


def _parse_deposit(raw: object) -> DepositParams:
    if not isinstance(raw, dict):
        raise ValueError("invalid config: deposit entry must be an object")
    if set(raw) != _DEPOSIT_KEYS:
        raise ValueError("invalid config: deposit entry has missing or unknown fields")
    rate = _parse_rate(raw["rate_annual"])
    start_date = _parse_iso_date(raw["start_date"])
    end_date = _parse_iso_date(raw["end_date"])
    frequency = raw["frequency"]
    if not isinstance(frequency, str) or frequency not in _FREQUENCIES:
        raise ValueError("invalid config: unknown deposit frequency")
    capitalization = raw["capitalization"]
    if type(capitalization) is not bool:
        raise ValueError("invalid config: deposit capitalization must be boolean")
    note = raw["note"]
    if not isinstance(note, str):
        raise ValueError("invalid config: deposit note must be a string")
    if end_date <= start_date:
        raise ValueError("invalid config: deposit end_date must be after start_date")
    return DepositParams(
        rate_annual=rate,
        start_date=start_date,
        end_date=end_date,
        frequency=frequency,
        capitalization=capitalization,
        note=note,
    )


def _validate_roles(roles: object) -> dict[str, str]:
    if not isinstance(roles, dict):
        raise ValueError("invalid config: roles must be an object")
    result: dict[str, str] = {}
    for account_id, role in roles.items():
        if not isinstance(account_id, str) or not account_id:
            raise ValueError("invalid config: role account IDs must be non-empty strings")
        if isinstance(role, AccountRole):
            role = role.value
        if not isinstance(role, str) or role not in _ROLES:
            raise ValueError("invalid config: unknown account role")
        result[account_id] = role
    return result


def _serialize_config(config: AppConfig) -> dict[str, Any]:
    if not isinstance(config, AppConfig):
        raise ValueError("invalid config: expected AppConfig")
    roles = _validate_roles(config.roles)
    if not isinstance(config.deposits, dict):
        raise ValueError("invalid config: deposits must be an object")
    deposits: dict[str, dict[str, Any]] = {}
    for account_id, params in config.deposits.items():
        if not isinstance(account_id, str) or not account_id:
            raise ValueError("invalid config: deposit account IDs must be non-empty strings")
        deposits[account_id] = _serialize_deposit(params)
    if not isinstance(config.settings, dict):
        raise ValueError("invalid config: settings must be an object")
    if any(not isinstance(key, str) for key in config.settings):
        raise ValueError("invalid config: settings keys must be strings")
    return {
        "version": SCHEMA_VERSION,
        "roles": roles,
        "deposits": deposits,
        "settings": config.settings,
    }


def _parse_config(raw: object) -> AppConfig:
    if not isinstance(raw, dict):
        raise ValueError("invalid config: root must be an object")
    if set(raw) != _CONFIG_KEYS:
        raise ValueError("invalid config: root has missing or unknown fields")
    version = raw["version"]
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError("unsupported config schema version")
    roles = _validate_roles(raw["roles"])
    if not isinstance(raw["deposits"], dict):
        raise ValueError("invalid config: deposits must be an object")
    deposits: dict[str, DepositParams] = {}
    for account_id, params in raw["deposits"].items():
        if not isinstance(account_id, str) or not account_id:
            raise ValueError("invalid config: deposit account IDs must be non-empty strings")
        deposits[account_id] = _parse_deposit(params)
    settings = raw["settings"]
    if not isinstance(settings, dict):
        raise ValueError("invalid config: settings must be an object")
    return AppConfig(roles=roles, deposits=deposits, settings=settings)


class ConfigStore:
    """Read and write ``config.json`` atomically with owner-only permissions."""

    def __init__(self, path: Path | str):
        self.path = Path(path)

    def load(self) -> AppConfig:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return AppConfig()
        try:
            raw = json.loads(text)
        except json.JSONDecodeError:
            raise ValueError("invalid config: malformed JSON") from None
        return _parse_config(raw)

    def save(self, config: AppConfig) -> None:
        payload = _serialize_config(config)
        try:
            text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        except (TypeError, ValueError):
            raise ValueError("invalid config: settings must be JSON-serializable") from None

        parent = self.path.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=parent
        )
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                fd = -1
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self.path)
        except BaseException:
            if fd != -1:
                os.close(fd)
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
            raise

    def reset(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
