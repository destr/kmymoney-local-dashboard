"""Import KMyMoney bytes into a normalized session and build a report."""

from __future__ import annotations

from collections import Counter

from backend.app.gpg_decrypt import decode_kmy
from backend.app.kmy_xml import parse_kmy_xml
from backend.app.models import ImportReport
from backend.app.session_store import SessionStore

SUPPORTED_ACTIONS = frozenset({"", "Buy", "Sell", "Dividend", "IntIncome", "Split", "Add"})
SUPPORTED_FILE_VERSION = "5.2.2"


class ImportService:
    def __init__(self, store: SessionStore) -> None:
        self.store = store

    def import_bytes(self, data: bytes) -> ImportReport:
        xml_bytes, source_format = decode_kmy(data)
        raw = parse_kmy_xml(xml_bytes)

        warnings = list(raw.warnings)
        if raw.file_version != SUPPORTED_FILE_VERSION:
            warnings.append(
                f"Unsupported file version: {raw.file_version or 'missing'}"
            )
        if not raw.base_currency and not any(
            "base currency" in warning.lower() for warning in warnings
        ):
            warnings.append("Missing base currency in KEYVALUEPAIRS")
        if not raw.transactions:
            warnings.append("No transactions found in file")
        if raw.data_min is None and raw.data_max is None:
            warnings.append("No dated transactions or prices found in file")

        action_counts: Counter[str] = Counter()
        unknown_actions: Counter[str] = Counter()
        for transaction in raw.transactions:
            for split in transaction.splits:
                if not split.action:
                    continue
                action_counts[split.action] += 1
                if split.action not in SUPPORTED_ACTIONS:
                    unknown_actions[split.action] += 1
        for action in sorted(unknown_actions):
            warnings.append(f"UnknownAction: {action} ({unknown_actions[action]})")

        self.store.load(raw)
        return ImportReport(
            source_format=source_format,
            file_version=raw.file_version,
            base_currency=raw.base_currency,
            data_min=raw.data_min,
            data_max=raw.data_max,
            counts=self.store.counts(),
            action_counts=dict(action_counts),
            warnings=tuple(warnings),
        )
