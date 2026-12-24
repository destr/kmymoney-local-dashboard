from datetime import date

import pytest

from backend.app.kmy_xml import parse_kmy_xml
from backend.app.models import (
    AccountRole,
    AppConfig,
    RawAccount,
    RawFile,
)
from backend.app.roles import (
    default_role_hints,
    resolve_roles,
    scope_accounts,
)


def _account(
    account_id: str,
    type_code: str,
    name: str,
    parent_id: str = "",
) -> RawAccount:
    return RawAccount(
        id=account_id,
        parent_id=parent_id,
        type_code=type_code,
        name=name,
        currency="RUB",
        opened=date(2024, 1, 1),
    )


def _raw(accounts: tuple[RawAccount, ...]) -> RawFile:
    return RawFile(
        file_version="1",
        base_currency="RUB",
        accounts=accounts,
        securities=(),
        currencies=(),
        prices=(),
        transactions=(),
        data_min=None,
        data_max=None,
        warnings=(),
    )


@pytest.fixture
def sample_raw() -> RawFile:
    return _raw(
        (
            _account("A_INV", "7", "Brokerage"),
            _account("A_SEC", "15", "E1 Shares", parent_id="A_INV"),
            _account("A_BROKER_CASH", "1", "Брокерский счёт", parent_id="A_INV"),
            _account("A_SAVINGS", "2", "Savings Deposit"),
            _account("A_CARD", "1", "Card"),
            _account("A_CAT_INCOME", "12", "Dividend Income"),
            _account("A_CAT_EXPENSE", "13", "Tax Expense"),
        )
    )


def test_hints_cover_real_kmy_shapes_and_config_overrides(sample_raw):
    hints = default_role_hints(sample_raw)
    assert hints["A_INV"] == AccountRole.PORTFOLIO          # тип 7
    assert hints["A_SEC"] == AccountRole.PORTFOLIO          # тип 15
    assert hints["A_BROKER_CASH"] == AccountRole.PORTFOLIO  # тип 1/9, «Брокерский счёт»/«ИИС»
    assert hints["A_SAVINGS"] == AccountRole.DEPOSIT        # тип 2, кандидат
    assert hints["A_CARD"] == AccountRole.OTHER             # тип 1, без признака брокера
    cfg = AppConfig(roles={"A_SAVINGS": "other", "A_UNKNOWN": "deposit"})
    res = resolve_roles(sample_raw, cfg)
    assert res.roles["A_SAVINGS"] == AccountRole.OTHER
    assert any("A_UNKNOWN" in w for w in res.warnings)
    assert scope_accounts(res.roles, "portfolio") == frozenset(
        {"A_INV", "A_SEC", "A_BROKER_CASH"}
    )
    assert scope_accounts(res.roles, "deposits") == frozenset()
    assert scope_accounts(res.roles, "combined") == frozenset(
        {"A_INV", "A_SEC", "A_BROKER_CASH"}
    )


def test_found_deposit_enters_deposits_and_combined_is_exact_union(sample_raw):
    hints = default_role_hints(sample_raw)
    res = resolve_roles(sample_raw, AppConfig())
    assert hints["A_SAVINGS"] == AccountRole.DEPOSIT
    assert res.roles == hints
    assert res.warnings == []
    assert scope_accounts(res.roles, "portfolio") == frozenset(
        {"A_INV", "A_SEC", "A_BROKER_CASH"}
    )
    assert scope_accounts(res.roles, "deposits") == frozenset({"A_SAVINGS"})
    assert scope_accounts(res.roles, "combined") == frozenset(
        {"A_INV", "A_SEC", "A_BROKER_CASH", "A_SAVINGS"}
    )


def test_invalid_role_values_are_ignored_with_warning(sample_raw):
    cfg = AppConfig(
        roles={
            "A_SAVINGS": "unknown-role",
            "A_CARD": "portfolio",
            "A_SEC": "deposit",
            "A_BAD_ID": "other",
        }
    )
    res = resolve_roles(sample_raw, cfg)
    assert res.roles["A_SAVINGS"] == AccountRole.DEPOSIT
    assert res.roles["A_CARD"] == AccountRole.PORTFOLIO
    assert res.roles["A_SEC"] == AccountRole.DEPOSIT
    assert any("unknown-role" in w and "A_SAVINGS" in w for w in res.warnings)
    assert any("A_BAD_ID" in w for w in res.warnings)
    assert len(res.warnings) == 2


def test_security_account_explicitly_marked_other_is_excluded_from_portfolio(sample_raw):
    res = resolve_roles(sample_raw, AppConfig(roles={"A_SEC": "other"}))
    assert res.roles["A_SEC"] == AccountRole.OTHER
    assert "A_SEC" not in scope_accounts(res.roles, "portfolio")
    assert "A_SEC" not in scope_accounts(res.roles, "combined")


def test_category_accounts_are_never_included_in_any_scope(sample_raw):
    hints = default_role_hints(sample_raw)
    assert hints["A_CAT_INCOME"] == AccountRole.OTHER
    assert hints["A_CAT_EXPENSE"] == AccountRole.OTHER

    res = resolve_roles(
        sample_raw,
        AppConfig(
            roles={
                "A_CAT_INCOME": "portfolio",
                "A_CAT_EXPENSE": "deposit",
            }
        ),
    )
    assert res.roles["A_CAT_INCOME"] == AccountRole.OTHER
    assert res.roles["A_CAT_EXPENSE"] == AccountRole.OTHER
    assert len(res.warnings) == 2
    for mode in ("portfolio", "deposits", "combined"):
        assert not any(
            account_id.startswith("A_CAT_")
            for account_id in scope_accounts(res.roles, mode)
        )


def test_cash_accounts_use_ancestor_broker_marker_and_cash_types():
    raw = _raw(
        (
            _account("P_IIS", "7", "ИИС Т"),
            _account("C_IIS_CHILD", "9", "Cash RUB", parent_id="P_IIS"),
            _account("C_TRADING", "9", "Трейдинг USD"),
            _account("C_LATIN", "1", "IIS account"),
            _account("P_PLAIN", "7", "Investments"),
            _account("C_PLAIN", "1", "Wallet", parent_id="P_PLAIN"),
            _account("C_CASH", "9", "Property"),
            _account("C_TZ", "3", "Cash desk"),
        )
    )
    hints = default_role_hints(raw)
    assert hints["P_IIS"] == AccountRole.PORTFOLIO
    assert hints["C_IIS_CHILD"] == AccountRole.PORTFOLIO
    assert hints["C_TRADING"] == AccountRole.PORTFOLIO
    assert hints["C_LATIN"] == AccountRole.PORTFOLIO
    assert hints["C_PLAIN"] == AccountRole.OTHER
    assert hints["C_CASH"] == AccountRole.OTHER
    assert hints["C_TZ"] == AccountRole.OTHER


def test_invalid_role_type_is_ignored_with_warning(sample_raw):
    cfg = AppConfig(roles={"A_SAVINGS": 123})  # type: ignore[dict-item]
    res = resolve_roles(sample_raw, cfg)
    assert res.roles["A_SAVINGS"] == AccountRole.DEPOSIT
    assert any("A_SAVINGS" in w for w in res.warnings)


def test_parent_cycle_does_not_hang():
    raw = _raw(
        (
            _account("A1", "1", "Wallet", parent_id="A2"),
            _account("A2", "1", "Cash", parent_id="A1"),
        )
    )
    hints = default_role_hints(raw)
    assert hints == {"A1": AccountRole.OTHER, "A2": AccountRole.OTHER}


def test_default_hints_on_repository_sample(sample_kmy_bytes):
    raw = parse_kmy_xml(sample_kmy_bytes)
    hints = default_role_hints(raw)
    assert hints == {
        "A1": AccountRole.PORTFOLIO,
        "A2": AccountRole.PORTFOLIO,
        "A3": AccountRole.PORTFOLIO,
        "A4": AccountRole.DEPOSIT,
        "A5": AccountRole.OTHER,
        "A6": AccountRole.OTHER,
    }
    res = resolve_roles(raw, AppConfig())
    assert scope_accounts(res.roles, "portfolio") == frozenset({"A1", "A2", "A3"})
    assert scope_accounts(res.roles, "deposits") == frozenset({"A4"})
    assert scope_accounts(res.roles, "combined") == frozenset({"A1", "A2", "A3", "A4"})
