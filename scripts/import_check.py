#!/usr/bin/env python3
"""Print a safe local summary of a KMyMoney .kmy file.

The file is read into memory only. No decrypted bytes, XML, transactions,
or configuration are written to disk, and secret payloads are never logged.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
from typing import Any, Mapping

from backend.app.gpg_decrypt import KmyDecryptError
from backend.app.importer import ImportService
from backend.app.kmy_xml import KmyParseError
from backend.app.ledger import EMPTY_DATA_ANCHOR
from backend.app.models import RawFile
from backend.app.price_book import PriceBook
from backend.app.result_engine import ResultEngine, resolve_period
from backend.app.roles import default_role_hints
from backend.app.schemas import serialize_result
from backend.app.session_store import SessionStore

_DASH = "—"


def _empty_data_anchor(raw: RawFile) -> date:
    opened = [
        account.opened for account in raw.accounts if account.opened is not None
    ]
    return max(opened) if opened else EMPTY_DATA_ANCHOR


def _period_bounds(raw: RawFile) -> tuple[date, date]:
    if raw.data_min is not None and raw.data_max is not None:
        return raw.data_min, raw.data_max
    if raw.data_max is not None:
        return raw.data_min or raw.data_max, raw.data_max
    if raw.data_min is not None:
        return raw.data_min, raw.data_min
    anchor = _empty_data_anchor(raw)
    return anchor, anchor


def _text(value: Any) -> str:
    return _DASH if value is None else str(value)


def _format_period(raw: RawFile) -> str:
    if raw.data_min is None and raw.data_max is None:
        return _DASH
    if raw.data_min is not None and raw.data_max is not None:
        return f"{raw.data_min.isoformat()} .. {raw.data_max.isoformat()}"
    if raw.data_min is not None:
        return f"{raw.data_min.isoformat()} .. {_DASH}"
    return f"{_DASH} .. {raw.data_max.isoformat()}"


def _append_mapping(
    lines: list[str], title: str, values: Mapping[str, Any]
) -> None:
    lines.append(f"{title}:")
    if not values:
        lines.append("  (none)")
        return
    for key in sorted(values):
        lines.append(f"  {key}: {_text(values[key])}")


def _result_lines(raw: RawFile) -> tuple[list[str], list[str]]:
    roles = default_role_hints(raw)
    price_book = PriceBook.from_raw(raw)
    data_min, data_max = _period_bounds(raw)
    window = resolve_period(data_min, data_max, "all")
    summary = ResultEngine(raw, roles, price_book).compute("portfolio", window)
    serialized = serialize_result(summary, [])
    lines = ["result (portfolio, all):"]
    for key in (
        "v_start",
        "v_end",
        "contributions",
        "withdrawals",
        "absolute_result",
    ):
        lines.append(f"  {key}: {_text(serialized.get(key))}")
    xirr = serialized.get("xirr")
    lines.append(f"  xirr: {_DASH if xirr is None else f'{xirr:.6f}'}")
    lines.append("  components:")
    for key, value in serialized["components"].items():
        lines.append(f"    {key}: {_text(value)}")
    return lines, list(serialized.get("warnings", []))


def build_summary(data: bytes) -> str:
    store = SessionStore()
    report = ImportService(store).import_bytes(data)
    raw = store.raw_file()
    hints = default_role_hints(raw)

    lines = [
        f"format: {report.source_format}",
        f"base_currency: {raw.base_currency or report.base_currency or _DASH}",
        f"period: {_format_period(raw)}",
    ]
    _append_mapping(lines, "counts", report.counts)
    _append_mapping(lines, "actions", report.action_counts)
    _append_mapping(
        lines,
        "roles",
        {account.id: hints.get(account.id, "other") for account in raw.accounts},
    )

    warnings = list(report.warnings)
    try:
        result_lines, result_warnings = _result_lines(raw)
    except Exception:
        result_lines = ["result (portfolio, all):", f"  {_DASH}"]
        result_warnings = []
    lines.extend(result_lines)
    for warning in result_warnings:
        if warning not in warnings:
            warnings.append(warning)

    lines.append("warnings:")
    if not warnings:
        lines.append("  (none)")
    else:
        for warning in warnings:
            lines.append(f"  - {warning}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(
            "Usage: python scripts/import_check.py <path-to-kmy>",
            file=sys.stderr,
        )
        return 2
    try:
        data = Path(args[0]).read_bytes()
    except OSError:
        print("Ошибка: не удалось прочитать файл.", file=sys.stderr)
        return 1
    try:
        summary = build_summary(data)
    except (KmyDecryptError, KmyParseError):
        print(
            "Ошибка: не удалось прочитать корректный файл KMyMoney (.kmy).",
            file=sys.stderr,
        )
        return 1
    except Exception:
        print("Ошибка: не удалось построить сводку.", file=sys.stderr)
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
