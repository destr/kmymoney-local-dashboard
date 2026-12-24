"""Account role auto-hints, config override resolution, and scope selection."""

from __future__ import annotations

from collections.abc import Mapping

from backend.app.models import (
    AccountRole,
    AppConfig,
    RawAccount,
    RawFile,
    RoleResolution,
    ScopeMode,
)

_PROJECT_TYPES = frozenset({"7", "15"})
_DEPOSIT_TYPES = frozenset({"2"})
_CASH_TYPES = frozenset({"1", "9"})
_CATEGORY_TYPES = frozenset({"12", "13"})
_BROKER_MARKERS = ("брокер", "иис", "трейдинг", "broker", "iis")


def _has_broker_marker(
    account: RawAccount, accounts_by_id: Mapping[str, RawAccount]
) -> bool:
    seen: set[str] = set()
    current: RawAccount | None = account
    while current is not None and current.id not in seen:
        seen.add(current.id)
        name = current.name.lower()
        if any(marker in name for marker in _BROKER_MARKERS):
            return True
        current = accounts_by_id.get(current.parent_id) if current.parent_id else None
    return False


def default_role_hints(raw: RawFile) -> dict[str, AccountRole]:
    """Infer a default account role from KMyMoney account types and names."""
    accounts_by_id: dict[str, RawAccount] = {}
    for account in raw.accounts:
        accounts_by_id[account.id] = account

    hints: dict[str, AccountRole] = {}
    for account in raw.accounts:
        if account.type_code in _PROJECT_TYPES:
            role = AccountRole.PORTFOLIO
        elif account.type_code in _DEPOSIT_TYPES:
            role = AccountRole.DEPOSIT
        elif account.type_code in _CASH_TYPES:
            role = (
                AccountRole.PORTFOLIO
                if _has_broker_marker(account, accounts_by_id)
                else AccountRole.OTHER
            )
        else:
            role = AccountRole.OTHER
        hints[account.id] = role
    return hints


def _parse_role(value: object) -> AccountRole | None:
    if isinstance(value, AccountRole):
        return value
    if isinstance(value, str):
        try:
            return AccountRole(value.strip())
        except ValueError:
            return None
    return None


def resolve_roles(raw: RawFile, config: AppConfig) -> RoleResolution:
    """Merge auto-hints with explicit config roles, reporting ignored entries."""
    roles = default_role_hints(raw)
    warnings: list[str] = []
    category_ids = {
        account.id for account in raw.accounts if account.type_code in _CATEGORY_TYPES
    }

    for account_id, raw_role in config.roles.items():
        role = _parse_role(raw_role)
        if role is None:
            warnings.append(
                f"Unknown account role {raw_role!r} for account {account_id!r}; ignored"
            )
            continue
        if account_id not in roles:
            warnings.append(
                f"Config role references unknown account {account_id!r}; ignored"
            )
            continue
        if account_id in category_ids and role is not AccountRole.OTHER:
            warnings.append(
                f"Category account {account_id!r} cannot have role {role.value!r}; ignored"
            )
            continue
        roles[account_id] = role

    return RoleResolution(roles=roles, warnings=warnings)


def scope_accounts(
    roles: Mapping[str, AccountRole | str], mode: ScopeMode
) -> frozenset[str]:
    """Return account IDs belonging to the requested report scope."""
    portfolio = {
        account_id for account_id, role in roles.items() if role == AccountRole.PORTFOLIO
    }
    deposits = {
        account_id for account_id, role in roles.items() if role == AccountRole.DEPOSIT
    }
    if mode == "portfolio":
        return frozenset(portfolio)
    if mode == "deposits":
        return frozenset(deposits)
    if mode == "combined":
        return frozenset(portfolio | deposits)
    raise ValueError(f"Unknown scope mode: {mode!r}")
