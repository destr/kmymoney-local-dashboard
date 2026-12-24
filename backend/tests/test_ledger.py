from datetime import date
from fractions import Fraction

import pytest

from backend.app.classifier import classify_category, classify_transaction
from backend.app.importer import ImportService
from backend.app.kmy_xml import parse_kmy_xml
from backend.app.ledger import (
    calculate_ledger,
    calculate_yearly,
    deposit_principal,
    open_cost_basis,
)
from backend.app.session_store import SessionStore
from backend.app.models import (
    AccountRole,
    RawAccount,
    RawFile,
    RawPrice,
    RawPricePair,
    RawSecurity,
    RawSplit,
    RawTransaction,
    TxKind,
)
from backend.app.price_book import PriceBook
from backend.app.roles import default_role_hints, scope_accounts

COMPONENT_KEYS = {
    "dividends",
    "deposit_interest",
    "realized_pnl",
    "unrealized_pnl",
    "fx_effect",
    "other_income",
    "fees",
    "taxes",
}


def calc(fx, scope):
    return calculate_ledger(
        fx.raw, fx.roles, fx.price_book, scope, None, date(2026, 12, 23)
    )


def _account(
    account_id: str,
    type_code: str,
    name: str,
    currency: str = "RUB",
    parent_id: str = "",
) -> RawAccount:
    return RawAccount(
        id=account_id,
        parent_id=parent_id,
        type_code=type_code,
        name=name,
        currency=currency,
        opened=date(2026, 1, 1),
    )


def _security(security_id: str, trading_currency: str = "RUB") -> RawSecurity:
    return RawSecurity(
        id=security_id,
        name=f"Security {security_id}",
        symbol=security_id,
        type_code="1",
        trading_currency=trading_currency,
    )


def _price_pair(
    from_id: str, to_id: str, *prices: tuple[date, Fraction]
) -> RawPricePair:
    return RawPricePair(
        from_id=from_id,
        to_id=to_id,
        prices=tuple(
            RawPrice(date=day, price=value, source="Manual") for day, value in prices
        ),
    )


def _split(
    split_id: str,
    account_id: str,
    value: Fraction,
    shares: Fraction = Fraction(0),
    price: Fraction = Fraction(1),
    action: str = "",
    memo: str = "",
) -> RawSplit:
    return RawSplit(
        id=split_id,
        account_id=account_id,
        value=value,
        shares=shares,
        price=price,
        action=action,
        memo=memo,
    )


def _tx(
    tx_id: str,
    day: date,
    splits: tuple[RawSplit, ...],
    memo: str = "",
    commodity: str = "RUB",
) -> RawTransaction:
    return RawTransaction(
        id=tx_id,
        post_date=day,
        entry_date=day,
        commodity=commodity,
        memo=memo,
        splits=splits,
    )


def _raw(
    accounts: tuple[RawAccount, ...],
    *,
    securities: tuple[RawSecurity, ...] = (),
    prices: tuple[RawPricePair, ...] = (),
    transactions: tuple[RawTransaction, ...] = (),
) -> RawFile:
    dates = [
        tx.post_date for tx in transactions if tx.post_date is not None
    ] + [
        price.date
        for pair in prices
        for price in pair.prices
        if price.date is not None
    ]
    return RawFile(
        file_version="5.2.2",
        base_currency="RUB",
        accounts=accounts,
        securities=securities,
        currencies=(),
        prices=prices,
        transactions=transactions,
        data_min=min(dates) if dates else None,
        data_max=max(dates) if dates else None,
        warnings=(),
    )


def _run(
    raw: RawFile,
    roles: dict[str, AccountRole],
    *,
    scope: str = "portfolio",
    start_exclusive: date | None = None,
    end: date = date(2026, 12, 23),
):
    return calculate_ledger(
        raw, roles, PriceBook.from_raw(raw), scope, start_exclusive, end
    )


def _portfolio_roles(*account_ids: str) -> dict[str, AccountRole]:
    return {account_id: AccountRole.PORTFOLIO for account_id in account_ids}


def test_dividend_tax_fee_and_negative_correction_reconcile(ledger_fixture):
    res = calc(ledger_fixture, "portfolio")
    assert res.components["dividends"] == Fraction(935) - Fraction(40)
    assert res.components["taxes"] == Fraction(-121) + Fraction(5)
    assert res.components["fees"] == Fraction(-5)
    assert (
        res.v_end + res.withdrawals - res.v_start - res.contributions
        == sum(res.components.values())
    )
    assert set(res.components) == COMPONENT_KEYS
    for name, amount in res.components.items():
        rows = res.component_rows[name]
        assert sum((row.amount for row in rows), Fraction(0)) == amount

    dividend_rows = res.component_rows["dividends"]
    assert [row.amount for row in dividend_rows] == [Fraction(935), Fraction(-40)]
    assert [row.tax for row in dividend_rows] == [Fraction(121), Fraction(-5)]
    assert [row.fee for row in dividend_rows] == [Fraction(5), Fraction(0)]
    assert all(row.operation_type == "Dividend" for row in dividend_rows)
    assert all(row.entity_type == "security" for row in dividend_rows)
    assert all(row.entity_id == "E1" for row in dividend_rows)
    assert all(row.tx_id == "T_DIV" for row in dividend_rows[:1])
    assert all(row.tx_id == "T_DIV_REV" for row in dividend_rows[1:])

    tax_rows = res.component_rows["taxes"]
    assert [row.amount for row in tax_rows] == [Fraction(-121), Fraction(5)]
    assert [row.tax for row in tax_rows] == [Fraction(121), Fraction(-5)]
    fee_rows = res.component_rows["fees"]
    assert [row.amount for row in fee_rows] == [Fraction(-5)]
    assert [row.fee for row in fee_rows] == [Fraction(5)]


def test_internal_transfer_is_not_flow_but_cross_scope_transfer_is(transfer_fixture):
    p = calc(transfer_fixture, "portfolio")
    d = calc(transfer_fixture, "deposits")
    c = calc(transfer_fixture, "combined")
    assert p.withdrawals == 10000 and d.contributions == 10000
    assert c.contributions == 0 and c.withdrawals == 0
    assert p.v_end + p.withdrawals - p.v_start - p.contributions == 0
    assert d.v_end + d.withdrawals - d.v_start - d.contributions == 0
    assert c.v_end + c.withdrawals - c.v_start - c.contributions == 0
    assert len(p.external_flows) == 1
    assert p.external_flows[0].kind == "withdrawal"
    assert p.external_flows[0].amount == 10000
    assert len(d.external_flows) == 1
    assert d.external_flows[0].kind == "contribution"
    assert d.external_flows[0].amount == 10000
    assert c.external_flows == []


def test_combined_matches_portfolio_plus_deposits_and_excludes_internal_flow(
    ledger_fixture,
):
    p = calc(ledger_fixture, "portfolio")
    d = calc(ledger_fixture, "deposits")
    c = calc(ledger_fixture, "combined")
    assert p.withdrawals == 10000
    assert p.contributions == 0
    assert d.contributions == 10000
    assert d.withdrawals == 0
    assert c.contributions == 0
    assert c.withdrawals == 0
    r_p = p.v_end + p.withdrawals - p.v_start - p.contributions
    r_d = d.v_end + d.withdrawals - d.v_start - d.contributions
    r_c = c.v_end + c.withdrawals - c.v_start - c.contributions
    assert r_c == r_p + r_d
    assert c.components["dividends"] == p.components["dividends"]
    assert c.components["deposit_interest"] == d.components["deposit_interest"]
    assert sum(c.components.values()) == r_c


def test_classify_category_exact_keywords_and_english_names():
    assert classify_category(_account("A", "12", "Проценты")) == "income"
    assert classify_category(_account("A", "12", "Interest income")) == "income"
    assert classify_category(_account("A", "13", "Налог")) == "tax"
    assert classify_category(_account("A", "13", "Налоги")) == "tax"
    assert classify_category(_account("A", "13", "Tax Expense")) == "tax"
    assert classify_category(_account("A", "13", "Taxes")) == "tax"
    assert classify_category(_account("A", "13", "Комиссия")) == "fee"
    assert classify_category(_account("A", "13", "Биржа")) == "fee"
    assert classify_category(_account("A", "13", "Fee")) == "fee"
    assert classify_category(_account("A", "13", "Commission")) == "fee"
    assert classify_category(_account("A", "13", "Прочие расходы")) == "expense"
    assert classify_category(_account("A", "13", "Expenses")) == "expense"
    assert classify_category(_account("A", "1", "Cash")) == "asset"
    assert classify_category(_account("A", "15", "Shares")) == "asset"


def test_classify_transaction_priority_security_id_and_no_action_rules():
    accounts = {
        "A_SEC": _account("A_SEC", "15", "E1 Shares", currency="E1"),
        "A_CASH": _account("A_CASH", "1", "Cash"),
        "A_DEP": _account("A_DEP", "2", "Deposit"),
        "A_INC": _account("A_INC", "12", "Дивиденды"),
        "A_TAX": _account("A_TAX", "13", "Налог"),
        "A_FEE": _account("A_FEE", "13", "Комиссия"),
    }
    roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
        "A_DEP": AccountRole.DEPOSIT,
        "A_INC": AccountRole.OTHER,
        "A_TAX": AccountRole.OTHER,
        "A_FEE": AccountRole.OTHER,
    }

    def classify(splits, tx_id="T"):
        tx = _tx(tx_id, date(2026, 1, 1), tuple(splits))
        return classify_transaction(tx, accounts, roles)

    buy = classify([_split("S1", "A_SEC", Fraction(100), Fraction(1), action="Buy")])
    assert buy.kind is TxKind.BUY
    assert buy.security_id == "E1"
    assert buy.warnings == []

    assert classify([_split("S1", "A_SEC", Fraction(0), action="Sell")]).kind is TxKind.SELL
    div = classify([
        _split("S1", "A_SEC", Fraction(0), action="Dividend"),
        _split("S2", "A_INC", Fraction(-10)),
    ])
    assert div.kind is TxKind.DIVIDEND and div.security_id == "E1"
    coupon = classify([_split("S1", "A_SEC", Fraction(0), action="IntIncome")])
    assert coupon.kind is TxKind.COUPON and coupon.security_id == "E1"
    assert classify([_split("S1", "A_SEC", Fraction(0), action="Split")]).kind is TxKind.CORPORATE_SPLIT
    assert classify([_split("S1", "A_SEC", Fraction(0), action="Add")]).kind is TxKind.CORPORATE_ADD
    # Priority order: Sell before Buy before Dividend before IntIncome before Split before Add.
    priority = classify([
        _split("S1", "A_SEC", Fraction(0), action="Add"),
        _split("S2", "A_SEC", Fraction(0), action="Sell"),
        _split("S3", "A_SEC", Fraction(0), action="Buy"),
    ])
    assert priority.kind is TxKind.SELL

    transfer = classify([
        _split("S1", "A_CASH", Fraction(-100)),
        _split("S2", "A_DEP", Fraction(100)),
    ])
    assert transfer.kind is TxKind.TRANSFER

    deposit_interest = classify([
        _split("S1", "A_DEP", Fraction(100)),
        _split("S2", "A_INC", Fraction(-100)),
        _split("S3", "A_TAX", Fraction(30)),
    ])
    assert deposit_interest.kind is TxKind.DEPOSIT_INTEREST

    assert classify([
        _split("S1", "A_CASH", Fraction(100)),
        _split("S2", "A_INC", Fraction(-100)),
    ]).kind is TxKind.OTHER_INCOME
    assert classify([
        _split("S1", "A_CASH", Fraction(-100)),
        _split("S2", "A_TAX", Fraction(100)),
    ]).kind is TxKind.TAX
    assert classify([
        _split("S1", "A_CASH", Fraction(-100)),
        _split("S2", "A_FEE", Fraction(100)),
    ]).kind is TxKind.FEE

    unsupported = classify([
        _split("S1", "A_SEC", Fraction(0), action="Reinvest"),
    ])
    assert unsupported.kind is TxKind.UNKNOWN
    assert unsupported.warnings

    mixed_action = classify([
        _split("S1", "A_SEC", Fraction(0), action="Buy"),
        _split("S2", "A_SEC", Fraction(0), action="Unsupported"),
    ])
    assert mixed_action.kind is TxKind.UNKNOWN
    assert mixed_action.warnings

    mixed_accounts = classify([
        _split("S1", "A_CASH", Fraction(-100)),
        _split("S2", "A_DEP", Fraction(100)),
        _split("S3", "A_INC", Fraction(-100)),
    ])
    assert mixed_accounts.kind is TxKind.UNKNOWN
    assert mixed_accounts.warnings


def test_split_preserves_total_cost_and_adjusts_per_share_price():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
        ),
        securities=(_security("E1"),),
        prices=(_price_pair("E1", "RUB", (date(2026, 12, 23), Fraction(55))),),
        transactions=(
            _tx(
                "T_BUY",
                date(2026, 1, 10),
                (
                    _split("S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
                ),
            ),
            _tx(
                "T_SPLIT",
                date(2026, 6, 1),
                (_split("S1", "A_SEC", Fraction(0), Fraction(10), Fraction(100), "Split", "2-for-1"),),
            ),
        ),
    )
    res = _run(raw, _portfolio_roles("A_SEC", "A_CASH"))
    assert res.v_end == Fraction(100)
    assert res.components["unrealized_pnl"] == Fraction(100)
    assert res.components["realized_pnl"] == Fraction(0)
    rows = [r for r in res.component_rows["unrealized_pnl"] if r.amount != 0]
    assert len(rows) == 1
    assert rows[0].shares == 20
    assert rows[0].price == 55
    assert res.v_end == sum(res.components.values())


def test_negative_add_consolidation_writeoff_and_ambiguous_cases():
    base_accounts = (
        _account("A_SEC", "15", "E1 Shares", currency="E1"),
        _account("A_CASH", "1", "Cash"),
    )
    roles = _portfolio_roles("A_SEC", "A_CASH")

    def make_raw(add_shares: Fraction, add_memo: str, end_price: Fraction) -> RawFile:
        return _raw(
            base_accounts,
            securities=(_security("E1"),),
            prices=(_price_pair("E1", "RUB", (date(2026, 12, 23), end_price)),),
            transactions=(
                _tx(
                    "T_BUY",
                    date(2026, 1, 10),
                    (
                        _split("S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"),
                        _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
                    ),
                ),
                _tx(
                    "T_ADD",
                    date(2026, 6, 1),
                    (
                        _split(
                            "S1",
                            "A_SEC",
                            Fraction(0),
                            add_shares,
                            Fraction(100),
                            "Add",
                            add_memo,
                        ),
                    ),
                ),
            ),
        )

    consolidated = _run(make_raw(Fraction(-5), "Обратный сплит", Fraction(250)), roles)
    assert consolidated.components["realized_pnl"] == 0
    assert consolidated.components["unrealized_pnl"] == 250
    assert consolidated.v_end == 250
    assert not any("ambiguous" in w.lower() for w in consolidated.warnings)

    written_off = _run(make_raw(Fraction(-10), "Списание", Fraction(250)), roles)
    assert written_off.components["realized_pnl"] == Fraction(-1000)
    assert written_off.components["unrealized_pnl"] == 0
    assert written_off.v_end == Fraction(-1000)
    assert written_off.v_end == sum(written_off.components.values())
    realized_rows = written_off.component_rows["realized_pnl"]
    assert len(realized_rows) == 1
    assert realized_rows[0].amount == -1000
    assert realized_rows[0].shares == 10
    assert realized_rows[0].price == 0

    ambiguous = _run(make_raw(Fraction(-5), "", Fraction(250)), roles)
    assert any("ambiguous" in w.lower() and "add" in w.lower() for w in ambiguous.warnings)
    assert ambiguous.components["realized_pnl"] == 0
    assert ambiguous.components["unrealized_pnl"] == 250
    assert ambiguous.v_end == 250
    assert ambiguous.v_end == sum(ambiguous.components.values())


def test_positive_add_uses_value_as_cost_and_zero_value_is_ambiguous():
    accounts = (
        _account("A_SEC", "15", "E1 Shares", currency="E1"),
        _account("A_CASH", "1", "Cash"),
    )
    roles = _portfolio_roles("A_SEC", "A_CASH")
    positive = _raw(
        accounts,
        securities=(_security("E1"),),
        prices=(_price_pair("E1", "RUB", (date(2026, 12, 23), Fraction(120))),),
        transactions=(
            _tx(
                "T_ADD",
                date(2026, 6, 1),
                (
                    _split("S1", "A_SEC", Fraction(500), Fraction(5), Fraction(100), "Add"),
                    _split("S2", "A_CASH", Fraction(-500), Fraction(-500)),
                ),
            ),
        ),
    )
    res = _run(positive, roles)
    assert res.components["unrealized_pnl"] == 100
    assert res.components["realized_pnl"] == 0
    assert res.v_end == 100
    assert res.v_end == sum(res.components.values())

    ambiguous = _raw(
        accounts,
        securities=(_security("E1"),),
        prices=(_price_pair("E1", "RUB", (date(2026, 12, 23), Fraction(60))),),
        transactions=(
            _tx(
                "T_BUY",
                date(2026, 1, 10),
                (
                    _split("S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
                ),
            ),
            _tx(
                "T_ADD",
                date(2026, 6, 1),
                (_split("S1", "A_SEC", Fraction(0), Fraction(10), Fraction(100), "Add"),),
            ),
        ),
    )
    res = _run(ambiguous, roles)
    assert any("ambiguous" in w.lower() and "add" in w.lower() for w in res.warnings)
    assert res.components["unrealized_pnl"] == 200
    assert res.components["realized_pnl"] == 0
    assert res.v_end == 200
    assert res.v_end == sum(res.components.values())


def _fifo_raw() -> tuple[RawFile, dict[str, AccountRole]]:
    raw = _raw(
        (
            _account("A_SEC", "15", "E2 Shares", currency="E2"),
            _account("A_CASH", "1", "Cash RUB"),
        ),
        securities=(_security("E2", "USD"),),
        prices=(
            _price_pair(
                "E2",
                "USD",
                (date(2026, 2, 20), Fraction(115)),
                (date(2026, 12, 23), Fraction(140)),
            ),
            _price_pair(
                "USD",
                "RUB",
                (date(2026, 1, 10), Fraction(60)),
                (date(2026, 2, 10), Fraction(65)),
                (date(2026, 6, 10), Fraction(70)),
                (date(2026, 12, 23), Fraction(75)),
            ),
        ),
        transactions=(
            _tx(
                "T_BUY1",
                date(2026, 1, 10),
                (
                    _split("S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-60000)),
                ),
                commodity="USD",
            ),
            _tx(
                "T_BUY2",
                date(2026, 2, 10),
                (
                    _split("S1", "A_SEC", Fraction(550), Fraction(5), Fraction(110), "Buy"),
                    _split("S2", "A_CASH", Fraction(-550), Fraction(-35750)),
                ),
                commodity="USD",
            ),
            _tx(
                "T_SELL",
                date(2026, 6, 10),
                (
                    _split("S1", "A_SEC", Fraction(-1560), Fraction(-12), Fraction(130), "Sell"),
                    _split("S2", "A_CASH", Fraction(1560), Fraction(109200)),
                ),
                commodity="USD",
            ),
        ),
    )
    return raw, _portfolio_roles("A_SEC", "A_CASH")


def test_fifo_sale_two_lots_splits_exact_price_and_fx():
    raw, roles = _fifo_raw()
    res = _run(raw, roles)
    assert res.v_start == 0
    assert res.v_end == 44950
    assert res.contributions == 0 and res.withdrawals == 0
    assert res.components["realized_pnl"] == 20600
    assert res.components["fx_effect"] == 18500
    assert res.components["unrealized_pnl"] == 5850
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(
        res.components.values()
    )
    realized_rows = res.component_rows["realized_pnl"]
    assert sum(r.amount for r in realized_rows) == 20600
    assert {r.tx_id for r in realized_rows} == {"T_SELL"}
    assert sorted(r.shares for r in realized_rows) == [2, 10]
    assert all(r.price == 130 for r in realized_rows)
    fx_rows = res.component_rows["fx_effect"]
    assert sum(r.amount for r in fx_rows) == 18500
    unrealized_rows = res.component_rows["unrealized_pnl"]
    assert sum(r.amount for r in unrealized_rows) == 5850
    assert any(r.tx_id == "T_BUY2" and r.shares == 3 for r in unrealized_rows)


def test_fifo_subperiod_uses_start_snapshot_and_interval_realized():
    raw, roles = _fifo_raw()
    res = _run(raw, roles, start_exclusive=date(2026, 2, 28))
    assert res.start == date(2026, 2, 28)
    assert res.v_start == 16375
    assert res.v_end == 44950
    assert res.components["realized_pnl"] == 20600
    assert res.components["unrealized_pnl"] == -4775
    assert res.components["fx_effect"] == 12750
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(
        res.components.values()
    )
    for name, amount in res.components.items():
        assert sum((r.amount for r in res.component_rows[name]), Fraction(0)) == amount


def test_entity_snapshots_expose_per_entity_start_and_end_values():
    raw, roles = _fifo_raw()
    res = _run(raw, roles, start_exclusive=date(2026, 2, 28))
    assert res.entity_v_start == {
        ("security", "E2"): Fraction(112125),
        ("account", "A_CASH"): Fraction(-95750),
    }
    assert res.entity_v_end == {
        ("security", "E2"): Fraction(31500),
        ("account", "A_CASH"): Fraction(13450),
    }
    assert (
        sum(v for v in res.entity_v_start.values() if v is not None)
        == res.v_start
    )
    assert sum(v for v in res.entity_v_end.values() if v is not None) == res.v_end


def test_entity_snapshot_marks_unvalued_entity_none():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
        ),
        securities=(_security("E1"),),
        transactions=(
            _tx(
                "T_BUY",
                date(2026, 1, 10),
                (
                    _split(
                        "S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"
                    ),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
                ),
            ),
        ),
    )
    res = _run(raw, _portfolio_roles("A_SEC", "A_CASH"))
    assert res.v_end is None
    assert res.entity_v_end[("security", "E1")] is None
    assert res.entity_v_end[("account", "A_CASH")] == Fraction(-1000)


def test_missing_price_at_end_gives_none_and_warning_without_future_price():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
        ),
        securities=(_security("E1"),),
        prices=(
            _price_pair("E1", "RUB", (date(2026, 12, 24), Fraction(999))),
        ),
        transactions=(
            _tx(
                "T_BUY",
                date(2026, 1, 10),
                (
                    _split("S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
                ),
            ),
        ),
    )
    res = _run(raw, _portfolio_roles("A_SEC", "A_CASH"))
    assert res.v_start == 0
    assert res.v_end is None
    assert any(
        "A_SEC" in w and "E1" in w and "2026-12-23" in w for w in res.warnings
    )
    assert any("Security E1" in w or "security E1" in w for w in res.warnings)
    assert res.components["unrealized_pnl"] == 0


def test_missing_fx_for_transaction_warns_and_does_not_use_future_rate():
    raw = _raw(
        (
            _account("A_SEC", "15", "E2 Shares", currency="E2"),
            _account("A_CASH", "1", "Cash RUB"),
        ),
        securities=(_security("E2", "USD"),),
        prices=(
            _price_pair("E2", "USD", (date(2026, 1, 1), Fraction(100))),
            _price_pair("USD", "RUB", (date(2026, 12, 24), Fraction(80))),
        ),
        transactions=(
            _tx(
                "T_BUY",
                date(2026, 1, 10),
                (
                    _split("S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-60000)),
                ),
                commodity="USD",
            ),
        ),
    )
    res = _run(raw, _portfolio_roles("A_SEC", "A_CASH"))
    assert res.v_end is None
    assert any(
        "USD" in w and "2026-01-10" in w and "T_BUY" in w for w in res.warnings
    )
    assert res.components["unrealized_pnl"] == 0
    assert res.components["fx_effect"] == 0


def test_foreign_cash_fifo_realizes_and_accrues_fx_while_base_is_zero():
    raw = _raw(
        (
            _account("A_USD", "1", "USD Cash", currency="USD"),
            _account("A_RUB", "1", "RUB Cash", currency="RUB"),
        ),
        prices=(
            _price_pair(
                "USD",
                "RUB",
                (date(2026, 1, 10), Fraction(60)),
                (date(2026, 3, 10), Fraction(70)),
                (date(2026, 12, 23), Fraction(80)),
            ),
        ),
        transactions=(
            _tx(
                "T_IN",
                date(2026, 1, 10),
                (
                    _split("S1", "A_USD", Fraction(100), Fraction(100)),
                    _split("S2", "A_RUB", Fraction(-100), Fraction(-6000)),
                ),
                commodity="USD",
            ),
            _tx(
                "T_OUT",
                date(2026, 3, 10),
                (
                    _split("S1", "A_USD", Fraction(-50), Fraction(-50)),
                    _split("S2", "A_RUB", Fraction(50), Fraction(3500)),
                ),
                commodity="USD",
            ),
        ),
    )
    res = _run(raw, _portfolio_roles("A_USD", "A_RUB"))
    assert res.v_end == 1500
    assert res.components["fx_effect"] == 1500
    assert res.components["unrealized_pnl"] == 0
    assert res.components["realized_pnl"] == 0
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(
        res.components.values()
    )
    fx_rows = res.component_rows["fx_effect"]
    assert sum(r.amount for r in fx_rows) == 1500
    assert any(r.amount == 500 for r in fx_rows)
    assert all(r.entity_id != "A_RUB" for r in fx_rows)


def test_coupon_uses_dividend_component_with_intincome_operation_type():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
            _account("A_INC", "12", "Купоны"),
        ),
        securities=(_security("E1"),),
        transactions=(
            _tx(
                "T_COUPON",
                date(2026, 4, 15),
                (
                    _split("S1", "A_SEC", Fraction(0), Fraction(0), Fraction(1), "IntIncome"),
                    _split("S2", "A_CASH", Fraction(500), Fraction(500)),
                    _split("S3", "A_INC", Fraction(-500)),
                ),
            ),
        ),
    )
    roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
        "A_INC": AccountRole.OTHER,
    }
    res = _run(raw, roles)
    assert res.components["dividends"] == 500
    assert res.components["other_income"] == 0
    rows = res.component_rows["dividends"]
    assert len(rows) == 1
    assert rows[0].operation_type == "IntIncome"
    assert rows[0].entity_type == "security"
    assert rows[0].entity_id == "E1"
    assert res.v_end == sum(res.components.values())


def test_deposit_interest_no_action_gross_tax_and_deposit_entity():
    raw = _raw(
        (
            _account("A_DEP", "2", "Savings Deposit"),
            _account("A_INC", "12", "Проценты"),
            _account("A_TAX", "13", "Налог"),
        ),
        transactions=(
            _tx(
                "T_DEP_INT",
                date(2026, 5, 1),
                (
                    _split("S1", "A_DEP", Fraction(870), Fraction(870)),
                    _split("S2", "A_INC", Fraction(-1000)),
                    _split("S3", "A_TAX", Fraction(130)),
                ),
            ),
        ),
    )
    roles = {
        "A_DEP": AccountRole.DEPOSIT,
        "A_INC": AccountRole.OTHER,
        "A_TAX": AccountRole.OTHER,
    }
    res = _run(raw, roles, scope="deposits")
    assert res.v_end == 870
    assert res.components["deposit_interest"] == 1000
    assert res.components["taxes"] == -130
    assert res.v_end == sum(res.components.values())
    rows = res.component_rows["deposit_interest"]
    assert len(rows) == 1
    assert rows[0].entity_type == "deposit"
    assert rows[0].entity_id == "A_DEP"
    assert rows[0].amount == 1000
    assert rows[0].tax == 130
    assert rows[0].fee == 0
    assert res.component_rows["taxes"][0].amount == -130
    assert res.component_rows["taxes"][0].tax == 130


def test_external_flows_require_non_category_outside_account():
    raw = _raw(
        (
            _account("A_CASH", "1", "Cash"),
            _account("A_EXT", "1", "External Bank"),
            _account("A_INC", "12", "Прочий доход"),
            _account("A_TAX", "13", "Налог"),
        ),
        transactions=(
            _tx(
                "T_IN",
                date(2026, 1, 10),
                (
                    _split("S1", "A_EXT", Fraction(-1000), Fraction(-1000)),
                    _split("S2", "A_CASH", Fraction(1000), Fraction(1000)),
                ),
            ),
            _tx(
                "T_OUT",
                date(2026, 2, 10),
                (
                    _split("S1", "A_CASH", Fraction(-200), Fraction(-200)),
                    _split("S2", "A_EXT", Fraction(200), Fraction(200)),
                ),
            ),
            _tx(
                "T_INC",
                date(2026, 3, 10),
                (
                    _split("S1", "A_CASH", Fraction(500), Fraction(500)),
                    _split("S2", "A_INC", Fraction(-500)),
                ),
            ),
            _tx(
                "T_TAX",
                date(2026, 4, 10),
                (
                    _split("S1", "A_CASH", Fraction(-100), Fraction(-100)),
                    _split("S2", "A_TAX", Fraction(100)),
                ),
            ),
        ),
    )
    roles = {
        "A_CASH": AccountRole.PORTFOLIO,
        "A_EXT": AccountRole.OTHER,
        "A_INC": AccountRole.OTHER,
        "A_TAX": AccountRole.OTHER,
    }
    res = _run(raw, roles)
    assert res.v_start == 0
    assert res.v_end == 1200
    assert res.contributions == 1000
    assert res.withdrawals == 200
    assert [(f.tx_id, f.kind, f.amount) for f in res.external_flows] == [
        ("T_IN", "contribution", 1000),
        ("T_OUT", "withdrawal", 200),
    ]
    assert res.components["other_income"] == 500
    assert res.components["taxes"] == -100
    assert res.components["fees"] == 0
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(
        res.components.values()
    )
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == 400


def test_external_flow_with_fee_and_tax_reconciles():
    raw = _raw(
        (
            _account("A_CASH", "1", "Cash"),
            _account("A_EXT", "1", "External Bank"),
            _account("A_FEE", "13", "Комиссия"),
            _account("A_TAX", "13", "Tax"),
        ),
        transactions=(
            _tx(
                "T_WITHDRAW_FEE",
                date(2026, 2, 1),
                (
                    _split("S1", "A_CASH", Fraction(-1000), Fraction(-1000)),
                    _split("S2", "A_EXT", Fraction(990), Fraction(990)),
                    _split("S3", "A_FEE", Fraction(10)),
                ),
            ),
            _tx(
                "T_CONTRIB_TAX",
                date(2026, 3, 1),
                (
                    _split("S1", "A_EXT", Fraction(-1000), Fraction(-1000)),
                    _split("S2", "A_CASH", Fraction(990), Fraction(990)),
                    _split("S3", "A_TAX", Fraction(10)),
                ),
            ),
        ),
    )
    roles = {
        "A_CASH": AccountRole.PORTFOLIO,
        "A_EXT": AccountRole.OTHER,
        "A_FEE": AccountRole.OTHER,
        "A_TAX": AccountRole.OTHER,
    }
    res = _run(raw, roles)
    assert res.v_end == -10
    assert res.contributions == 1000
    assert res.withdrawals == 990
    assert [(f.tx_id, f.kind, f.amount) for f in res.external_flows] == [
        ("T_WITHDRAW_FEE", "withdrawal", 990),
        ("T_CONTRIB_TAX", "contribution", 1000),
    ]
    assert res.components["fees"] == -10
    assert res.components["taxes"] == -10
    assert res.components["other_income"] == 0
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(
        res.components.values()
    )


def test_dividend_paid_to_outside_cash_is_withdrawal_and_reconciles():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_EXT", "1", "External Cash"),
            _account("A_INC", "12", "Дивиденды"),
            _account("A_TAX", "13", "Налог"),
        ),
        securities=(_security("E1"),),
        transactions=(
            _tx(
                "T_DIV_OUT",
                date(2026, 4, 1),
                (
                    _split("S1", "A_SEC", Fraction(0), Fraction(0), Fraction(1), "Dividend"),
                    _split("S2", "A_EXT", Fraction(80), Fraction(80)),
                    _split("S3", "A_INC", Fraction(-100)),
                    _split("S4", "A_TAX", Fraction(20)),
                ),
            ),
        ),
    )
    roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_EXT": AccountRole.OTHER,
        "A_INC": AccountRole.OTHER,
        "A_TAX": AccountRole.OTHER,
    }
    res = _run(raw, roles)
    assert res.v_end == 0
    assert res.withdrawals == 80
    assert res.contributions == 0
    assert [(f.tx_id, f.kind, f.amount) for f in res.external_flows] == [
        ("T_DIV_OUT", "withdrawal", 80)
    ]
    assert res.components["dividends"] == 100
    assert res.components["taxes"] == -20
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(
        res.components.values()
    )


def test_repository_sample_ledger_reconciles_without_unvalued_warnings(sample_kmy_bytes):
    raw = parse_kmy_xml(sample_kmy_bytes)
    roles = default_role_hints(raw)
    res = calculate_ledger(
        raw,
        roles,
        PriceBook.from_raw(raw),
        "portfolio",
        None,
        date(2026, 12, 23),
    )
    # The fixture encodes the real KMyMoney sign convention (positive value on the
    # Buy security split, negative on cash). Buying 10 shares at 100, a 2-for-1
    # split, and a final price of 105 leave 25 shares at cost basis 40/share, so
    # the unrealized gain is exactly 25 * (105 - 40) = 1625.
    assert res.v_start == 0
    assert res.v_end == 2939
    assert res.components["unrealized_pnl"] == Fraction(1625)
    assert res.components["dividends"] == Fraction(1435)
    assert res.components["taxes"] == Fraction(-121)
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(
        res.components.values()
    )
    assert not any("unvalued" in warning.lower() for warning in res.warnings)


def test_repository_sample_importer_to_ledger_financial_values(sample_kmy_bytes):
    """Financial assertion through parser -> importer -> ledger, not just identity."""
    store = SessionStore()
    report = ImportService(store).import_bytes(sample_kmy_bytes)
    raw = store.raw_file()
    roles = default_role_hints(raw)
    res = calculate_ledger(
        raw,
        roles,
        PriceBook.from_raw(raw),
        "portfolio",
        None,
        report.data_max,
    )
    assert res.v_end == 2939
    assert res.components["unrealized_pnl"] == Fraction(1625)
    assert res.components["dividends"] == Fraction(1435)
    assert res.components["taxes"] == Fraction(-121)
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(
        res.components.values()
    )
    assert not any("unvalued" in warning.lower() for warning in res.warnings)


def test_scope_excludes_category_accounts_even_if_role_config_mentions_them():
    raw = _raw(
        (
            _account("A_CASH", "1", "Cash"),
            _account("A_INC", "12", "Income"),
        ),
        transactions=(),
    )
    roles = {
        "A_CASH": AccountRole.PORTFOLIO,
        "A_INC": AccountRole.PORTFOLIO,
    }
    assert scope_accounts(roles, "portfolio") == frozenset({"A_CASH", "A_INC"})
    res = _run(raw, roles)
    assert res.v_start == 0
    assert res.v_end == 0
    assert res.components["other_income"] == 0


def test_calculate_yearly_matches_independent_ledger_passes():
    raw, roles = _fifo_raw()
    price_book = PriceBook.from_raw(raw)
    ends = [date(2026, 2, 28), date(2026, 6, 30), date(2026, 12, 23)]
    series = calculate_yearly(raw, roles, price_book, "portfolio", None, ends)

    boundaries = [None, *ends]
    for k, end in enumerate(ends):
        expected = calculate_ledger(
            raw, roles, price_book, "portfolio", boundaries[k], end
        )
        got = series[k]
        assert got.v_start == expected.v_start
        assert got.v_end == expected.v_end
        assert got.contributions == expected.contributions
        assert got.withdrawals == expected.withdrawals
        assert got.components == expected.components
        assert got.open_cost_basis == expected.open_cost_basis
        assert got.external_flows == expected.external_flows


def test_calculate_yearly_single_sweep_count(monkeypatch):
    import backend.app.ledger as ledger_module

    raw, roles = _fifo_raw()
    price_book = PriceBook.from_raw(raw)
    real = ledger_module._calculate_ledger_core
    calls: list[int] = []

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ledger_module, "_calculate_ledger_core", counting)
    series = calculate_yearly(
        raw,
        roles,
        price_book,
        "portfolio",
        None,
        [date(2026, 2, 28), date(2026, 6, 30), date(2026, 12, 23)],
    )
    assert len(series) == 3
    assert len(calls) == 1


def test_empty_raw_file_ledger_and_helpers_do_not_crash():
    raw = _raw(())
    assert raw.data_min is None and raw.data_max is None
    roles: dict[str, AccountRole] = {}
    price_book = PriceBook.from_raw(raw)
    res = calculate_ledger(
        raw, roles, price_book, "combined", None, date(1970, 1, 1)
    )
    assert res.v_start == 0
    assert res.v_end == 0
    assert res.components["dividends"] == 0
    assert res.components["deposit_interest"] == 0
    assert all(rows == [] for rows in res.component_rows.values())
    assert res.external_flows == []
    assert res.warnings == []
    assert res.open_cost_basis == {}
    assert open_cost_basis(raw, roles, price_book, "combined") == {}
    assert deposit_principal(raw, roles, price_book, "combined") == {}
