"""Transaction and category classification for KMyMoney records."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from backend.app.models import (
    AccountRole,
    RawAccount,
    RawTransaction,
    TxClassification,
    TxKind,
)

CategoryKind = Literal["asset", "income", "tax", "fee", "expense"]

_TAX_KEYWORDS = ("налог", "ндфл", "tax")
_FEE_KEYWORDS = ("комисс", "биржа", "fee", "commission", "exchange")

_ACTION_MAP: dict[str, TxKind] = {
    "sell": TxKind.SELL,
    "buy": TxKind.BUY,
    "dividend": TxKind.DIVIDEND,
    "intincome": TxKind.COUPON,
    "split": TxKind.CORPORATE_SPLIT,
    "add": TxKind.CORPORATE_ADD,
}

_ACTION_PRIORITY = (
    TxKind.SELL,
    TxKind.BUY,
    TxKind.DIVIDEND,
    TxKind.COUPON,
    TxKind.CORPORATE_SPLIT,
    TxKind.CORPORATE_ADD,
)

_SECURITY_ACCOUNT_TYPE = "15"
_DEPOSIT_ACCOUNT_TYPE = "2"


def classify_category(account: RawAccount) -> CategoryKind:
    """Classify an account into asset/income/tax/fee/expense."""
    if account.type_code not in ("12", "13"):
        return "asset"

    name = account.name.casefold()
    if any(keyword in name for keyword in _TAX_KEYWORDS):
        return "tax"
    if account.type_code == "12":
        return "income"
    if any(keyword in name for keyword in _FEE_KEYWORDS):
        return "fee"
    return "expense"


def _role_value(role: object) -> str | None:
    if isinstance(role, AccountRole):
        return role.value
    if isinstance(role, str):
        return role
    return None


def _is_deposit_account(
    account: RawAccount, roles: Mapping[str, AccountRole | str]
) -> bool:
    role = _role_value(roles.get(account.id))
    if role == AccountRole.DEPOSIT.value:
        return True
    if role is not None:
        return False
    return account.type_code == _DEPOSIT_ACCOUNT_TYPE


def _resolve_security_id(
    tx: RawTransaction,
    accounts: Mapping[str, RawAccount],
    selected_kind: TxKind,
    warnings: list[str],
) -> str | None:
    security_splits: list[tuple[str, RawAccount]] = []
    for split in tx.splits:
        account = accounts.get(split.account_id)
        if account is not None and account.type_code == _SECURITY_ACCOUNT_TYPE:
            security_splits.append((split.action.strip().casefold(), account))
    if not security_splits:
        return None

    preferred = [
        (action, account)
        for action, account in security_splits
        if _ACTION_MAP.get(action) is selected_kind
    ]
    chosen = preferred or security_splits
    currencies: list[str] = []
    for _, account in chosen:
        if account.currency and account.currency not in currencies:
            currencies.append(account.currency)
    if not currencies:
        return None
    if len(currencies) > 1:
        warnings.append(
            f"Transaction {tx.id} references multiple security accounts "
            f"({', '.join(currencies)}); using {currencies[0]}"
        )
    return currencies[0]


def classify_transaction(
    tx: RawTransaction,
    accounts: dict[str, RawAccount] | Mapping[str, RawAccount],
    roles: Mapping[str, AccountRole | str],
) -> TxClassification:
    """Classify a transaction by split action priority or counterpart accounts."""
    warnings: list[str] = []

    actions: list[str] = []
    unknown_actions: list[str] = []
    for split in tx.splits:
        action = split.action.strip()
        if not action:
            continue
        actions.append(action)
        if action.casefold() not in _ACTION_MAP:
            if action not in unknown_actions:
                unknown_actions.append(action)

    if unknown_actions:
        warnings.append(
            f"Transaction {tx.id} has unsupported action(s): "
            f"{', '.join(unknown_actions)}"
        )
        return TxClassification(tx.id, TxKind.UNKNOWN, None, warnings)

    if actions:
        present = {_ACTION_MAP[action.casefold()] for action in actions}
        selected = next(kind for kind in _ACTION_PRIORITY if kind in present)
        security_id = _resolve_security_id(tx, accounts, selected, warnings)
        return TxClassification(tx.id, selected, security_id, warnings)

    asset_splits: list[tuple[object, RawAccount]] = []
    category_kinds: set[CategoryKind] = set()
    missing_account_ids: list[str] = []
    for split in tx.splits:
        account = accounts.get(split.account_id)
        if account is None:
            missing_account_ids.append(split.account_id)
            continue
        category = classify_category(account)
        if category == "asset":
            asset_splits.append((split, account))
        else:
            category_kinds.add(category)

    if missing_account_ids:
        unique_missing = list(dict.fromkeys(missing_account_ids))
        warnings.append(
            f"Transaction {tx.id} references unknown account(s): "
            f"{', '.join(unique_missing)}"
        )

    if not asset_splits:
        warnings.append(f"Transaction {tx.id} has no asset account")
        return TxClassification(tx.id, TxKind.UNKNOWN, None, warnings)

    if not category_kinds:
        asset_account_ids = {account.id for _, account in asset_splits}
        if len(asset_account_ids) >= 2:
            return TxClassification(tx.id, TxKind.TRANSFER, None, warnings)
        warnings.append(
            f"Transaction {tx.id} has a single asset account and no category"
        )
        return TxClassification(tx.id, TxKind.UNKNOWN, None, warnings)

    asset_account_ids = {account.id for _, account in asset_splits}
    if len(asset_account_ids) > 1:
        warnings.append(
            f"Transaction {tx.id} mixes multiple asset accounts with categories"
        )
        return TxClassification(tx.id, TxKind.UNKNOWN, None, warnings)

    has_deposit_asset = any(
        _is_deposit_account(account, roles) for _, account in asset_splits
    )
    if has_deposit_asset and "income" in category_kinds:
        return TxClassification(tx.id, TxKind.DEPOSIT_INTEREST, None, warnings)

    if "income" in category_kinds:
        kind = TxKind.OTHER_INCOME
    elif "fee" in category_kinds:
        kind = TxKind.FEE
    elif "tax" in category_kinds:
        kind = TxKind.TAX
    elif "expense" in category_kinds:
        kind = TxKind.OTHER_INCOME
    else:
        warnings.append(f"Transaction {tx.id} could not be classified")
        kind = TxKind.UNKNOWN
    return TxClassification(tx.id, kind, None, warnings)


__all__ = ["TxKind", "TxClassification", "classify_category", "classify_transaction"]
