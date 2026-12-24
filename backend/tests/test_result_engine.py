from datetime import date
from fractions import Fraction

import pytest

import backend.app.ledger as ledger_module
from backend.app.models import (
    AccountRole,
    RawAccount,
    RawFile,
    RawPrice,
    RawPricePair,
    RawSecurity,
    RawSplit,
    RawTransaction,
)
from backend.app.price_book import PriceBook
from backend.app.result_engine import (
    ResultEngine,
    resolve_period,
    xirr,
)


def _engine(fixture) -> ResultEngine:
    return ResultEngine(fixture.raw, fixture.roles, fixture.price_book)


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


def _yearly_fixture():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
            _account("A_EXT", "1", "External Bank"),
            _account("A_DIV", "12", "Дивиденды"),
        ),
        securities=(_security("E1"),),
        prices=(
            _price_pair(
                "E1",
                "RUB",
                (date(2024, 12, 31), Fraction(110)),
                (date(2025, 12, 31), Fraction(120)),
                (date(2026, 12, 23), Fraction(130)),
            ),
        ),
        transactions=(
            _tx(
                "T_CONTRIB",
                date(2024, 3, 1),
                (
                    _split("S1", "A_EXT", Fraction(-1000), Fraction(-1000)),
                    _split("S2", "A_CASH", Fraction(1000), Fraction(1000)),
                ),
            ),
            _tx(
                "T_BUY",
                date(2024, 3, 2),
                (
                    _split(
                        "S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"
                    ),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
                ),
            ),
            _tx(
                "T_DIV_2024",
                date(2024, 9, 1),
                (
                    _split("S1", "A_SEC", Fraction(0), Fraction(0), Fraction(1), "Dividend"),
                    _split("S2", "A_CASH", Fraction(50), Fraction(50)),
                    _split("S3", "A_DIV", Fraction(-50)),
                ),
            ),
            _tx(
                "T_DIV_2025",
                date(2025, 6, 1),
                (
                    _split("S1", "A_SEC", Fraction(0), Fraction(0), Fraction(1), "Dividend"),
                    _split("S2", "A_CASH", Fraction(100), Fraction(100)),
                    _split("S3", "A_DIV", Fraction(-100)),
                ),
            ),
            _tx(
                "T_DIV_2026",
                date(2026, 4, 1),
                (
                    _split("S1", "A_SEC", Fraction(0), Fraction(0), Fraction(1), "Dividend"),
                    _split("S2", "A_CASH", Fraction(200), Fraction(200)),
                    _split("S3", "A_DIV", Fraction(-200)),
                ),
            ),
        ),
    )
    roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
        "A_EXT": AccountRole.OTHER,
        "A_DIV": AccountRole.OTHER,
    }
    return ResultEngine(raw, roles, PriceBook.from_raw(raw))


def test_absolute_result_decomposition_and_drilldown_reconcile(ledger_fixture):
    eng = _engine(ledger_fixture)
    win = resolve_period(
        ledger_fixture.raw.data_min, ledger_fixture.raw.data_max, "all"
    )
    res = eng.compute("portfolio", win)
    expected = res.v_end + res.withdrawals - res.v_start - res.contributions
    assert res.absolute_result == expected
    assert sum(res.components.values()) == expected
    assert res.components["unexplained"] == 0
    for name, amount in res.components.items():
        assert sum(r.amount for r in eng.drilldown("portfolio", win, name)) == amount
    assert sum(p.result for p in res.positions) == expected

    assert set(res.components) == {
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
    assert res.components["dividends"] == 935 - 40
    assert res.components["taxes"] == -121 + 5
    assert res.components["fees"] == -5
    assert res.components["unrealized_pnl"] == 100
    assert res.absolute_result == 874

    position = next(p for p in res.positions if p.entity_id == "E1")
    assert position.entity_type == "security"
    assert position.name == "Example Corp"
    assert position.dividends == 895
    assert position.taxes == -116
    assert position.fees == -5
    assert position.unrealized_pnl == 100
    assert position.result == 874
    assert position.share_of_result == 1
    assert position.v_start == 0
    assert position.v_end == 1100
    residual = next(p for p in res.positions if p.entity_id == "other")
    assert residual.entity_type == "other"
    assert residual.result == 0
    assert residual.share_of_result == 0
    assert residual.v_start is None
    assert residual.v_end is None


def test_held_security_without_component_rows_appears_with_exact_valuations():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
            _account("A_EXT", "1", "External Bank"),
        ),
        securities=(_security("E1"),),
        prices=(
            _price_pair(
                "E1",
                "RUB",
                (date(2026, 1, 10), Fraction(100)),
                (date(2026, 12, 23), Fraction(100)),
            ),
        ),
        transactions=(
            _tx(
                "T_CONTRIB",
                date(2026, 1, 5),
                (
                    _split("S1", "A_EXT", Fraction(-1000), Fraction(-1000)),
                    _split("S2", "A_CASH", Fraction(1000), Fraction(1000)),
                ),
            ),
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
    roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
        "A_EXT": AccountRole.OTHER,
    }
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))

    win_all = resolve_period(raw.data_min, raw.data_max, "all")
    all_res = eng.compute("portfolio", win_all)
    assert all_res.absolute_result == 0
    assert all(all_res.components[key] == 0 for key in all_res.components)
    assert all(
        eng.drilldown("portfolio", win_all, key) == []
        for key in (
            "dividends",
            "deposit_interest",
            "realized_pnl",
            "unrealized_pnl",
            "fx_effect",
            "other_income",
            "fees",
            "taxes",
        )
    )
    sec = next(p for p in all_res.positions if p.entity_id == "E1")
    assert sec.entity_type == "security"
    assert sec.v_start == 0
    assert sec.v_end == 1000
    assert sec.result == 0

    win_custom = resolve_period(
        raw.data_min,
        raw.data_max,
        "custom",
        start=date(2026, 2, 1),
        end=date(2026, 12, 23),
    )
    custom = eng.compute("portfolio", win_custom)
    sec_custom = next(p for p in custom.positions if p.entity_id == "E1")
    assert sec_custom.v_start == 1000
    assert sec_custom.v_end == 1000
    assert custom.v_start == 1000
    assert custom.v_end == 1000
    assert sum(
        p.v_start for p in custom.positions if p.v_start is not None
    ) == custom.v_start
    assert sum(
        p.v_end for p in custom.positions if p.v_end is not None
    ) == custom.v_end
    assert sum(p.result for p in custom.positions) == custom.absolute_result


def test_position_valuations_match_holdings_and_total(ledger_fixture):
    eng = _engine(ledger_fixture)
    win = resolve_period(
        ledger_fixture.raw.data_min, ledger_fixture.raw.data_max, "all"
    )
    res = eng.compute("portfolio", win)
    by_key = {(p.entity_type, p.entity_id): p for p in res.positions}
    security = by_key[("security", "E1")]
    cash = by_key[("account", "A_CASH")]
    assert security.v_start == 0
    assert security.v_end == 1100
    assert cash.v_start == 0
    assert cash.v_end == -10226
    assert security.v_end + cash.v_end == res.v_end
    assert sum(p.v_start for p in res.positions if p.v_start is not None) == res.v_start
    assert sum(p.v_end for p in res.positions if p.v_end is not None) == res.v_end
    assert sum(p.result for p in res.positions) == res.absolute_result


def test_combined_result_equals_portfolio_plus_deposits(transfer_fixture):
    fx = transfer_fixture
    eng = ResultEngine(fx.raw, fx.roles, fx.price_book)
    win = resolve_period(fx.raw.data_min, fx.raw.data_max, "all")
    p = eng.compute("portfolio", win).absolute_result
    d = eng.compute("deposits", win).absolute_result
    c = eng.compute("combined", win).absolute_result
    assert c == p + d
    assert p == 0 and d == 0 and c == 0


def test_combined_matches_portfolio_plus_deposits_on_ledger_fixture(ledger_fixture):
    eng = _engine(ledger_fixture)
    win = resolve_period(
        ledger_fixture.raw.data_min, ledger_fixture.raw.data_max, "all"
    )
    p = eng.compute("portfolio", win)
    d = eng.compute("deposits", win)
    c = eng.compute("combined", win)
    assert c.absolute_result == p.absolute_result + d.absolute_result
    assert c.contributions == 0
    assert c.withdrawals == 0
    assert c.components["dividends"] == p.components["dividends"]
    assert c.components["deposit_interest"] == d.components["deposit_interest"]


def test_xirr_exact_known_and_undefined():
    assert round(xirr([(date(2024, 1, 1), -100), (date(2025, 1, 1), 110)]), 4) == 0.1
    assert xirr([(date(2024, 1, 1), -100)]) is None
    assert xirr([(date(2024, 1, 1), 100), (date(2025, 1, 1), 90)]) is None
    assert xirr([]) is None
    # Same-date zero net value / zero flows have no meaningful finite root.
    assert xirr([(date(2024, 1, 1), Fraction(0))]) is None
    # Negative return with a sign change does have a root.
    negative = xirr([(date(2025, 1, 1), -100), (date(2026, 1, 1), 90)])
    assert negative is not None and round(negative, 4) == -0.1
    # Two sign changes can have more than one root; a finite root is still found.
    multiple = xirr(
        [
            (date(2025, 1, 1), -100),
            (date(2026, 1, 1), 230),
            (date(2027, 1, 1), -132),
        ]
    )
    assert multiple is not None


def test_resolve_period_presets_and_custom_boundaries():
    all_win = resolve_period(date(2024, 5, 1), date(2026, 12, 23), "all")
    assert all_win.start_exclusive is None
    assert all_win.end == date(2026, 12, 23)
    assert all_win.start_label == date(2024, 5, 1)
    assert all_win.end_requested is None

    current = resolve_period(date(2020, 1, 1), date(2026, 12, 23), "current_year")
    assert current.start_exclusive == date(2025, 12, 31)
    assert current.end == date(2026, 12, 23)
    assert current.start_label == date(2026, 1, 1)
    assert current.end_requested is None

    custom = resolve_period(
        date(2020, 1, 1),
        date(2026, 12, 23),
        "custom",
        start=date(2024, 3, 1),
        end=date(2025, 6, 30),
    )
    assert custom.start_exclusive == date(2024, 2, 29)
    assert custom.end == date(2025, 6, 30)
    assert custom.start_label == date(2024, 3, 1)
    assert custom.end_requested is None

    clamped = resolve_period(
        date(2020, 1, 1),
        date(2026, 12, 23),
        "custom",
        start=date(2026, 1, 1),
        end=date(2027, 1, 1),
    )
    assert clamped.start_exclusive == date(2025, 12, 31)
    assert clamped.end == date(2026, 12, 23)
    assert clamped.end_requested == date(2027, 1, 1)

    with pytest.raises(ValueError):
        resolve_period(date(2020, 1, 1), date(2026, 1, 1), "custom", start=date(2025, 1, 1))
    with pytest.raises(ValueError):
        resolve_period(date(2020, 1, 1), date(2026, 1, 1), "custom", end=date(2025, 1, 1))
    with pytest.raises(ValueError):
        resolve_period(date(2020, 1, 1), date(2026, 1, 1), "custom", start=date(2025, 2, 1), end=date(2025, 1, 1))
    with pytest.raises(ValueError):
        resolve_period(date(2020, 1, 1), date(2026, 1, 1), "bogus")  # type: ignore[arg-type]


def test_custom_clamped_period_emits_warning(ledger_fixture):
    eng = _engine(ledger_fixture)
    win = resolve_period(
        ledger_fixture.raw.data_min,
        ledger_fixture.raw.data_max,
        "custom",
        start=date(2026, 1, 1),
        end=date(2027, 1, 1),
    )
    res = eng.compute("portfolio", win)
    assert res.absolute_result == 874
    assert res.window.end == date(2026, 12, 23)
    assert any(
        "2027-01-01" in w and "2026-12-23" in w and "clamp" in w.lower()
        for w in res.warnings
    )


def test_missing_valuation_returns_none_with_warning():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
        ),
        securities=(_security("E1"),),
        prices=(_price_pair("E1", "RUB", (date(2026, 12, 24), Fraction(999))),),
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
    roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
    }
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))
    win = resolve_period(
        raw.data_min, raw.data_max, "custom", start=date(2026, 1, 1), end=date(2026, 12, 23)
    )
    res = eng.compute("portfolio", win)
    assert res.v_start == 0
    assert res.v_end is None
    assert res.absolute_result is None
    assert res.xirr is None
    assert res.components["unexplained"] is None
    assert any("valuation" in w.lower() or "unvalued" in w.lower() for w in res.warnings)
    assert eng.drilldown("portfolio", win, "unexplained") == []
    assert eng.drilldown("portfolio", win, "unrealized_pnl") == []
    by_key = {(p.entity_type, p.entity_id): p for p in res.positions}
    security = by_key[("security", "E1")]
    assert security.v_start == 0
    assert security.v_end is None
    assert security.share_of_result is None
    cash = by_key[("account", "A_CASH")]
    assert cash.v_end == -1000


def test_stale_price_warning_is_propagated():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
        ),
        securities=(_security("E1"),),
        prices=(_price_pair("E1", "RUB", (date(2026, 1, 10), Fraction(110))),),
        transactions=(
            _tx(
                "T_BUY",
                date(2026, 6, 1),
                (
                    _split(
                        "S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"
                    ),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
                ),
            ),
        ),
    )
    roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
    }
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))
    win = resolve_period(raw.data_min, raw.data_max, "all")
    res = eng.compute("portfolio", win)
    assert res.absolute_result == 100
    assert any(
        "stale" in w.lower() and "2026-01-10" in w for w in res.warnings
    )


def test_zero_flows_are_safe_and_zero_result_has_no_share():
    raw = _raw(
        (
            _account("A_CASH", "1", "Cash"),
            _account("A_EXT", "1", "External Bank"),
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
                    _split("S1", "A_CASH", Fraction(-1000), Fraction(-1000)),
                    _split("S2", "A_EXT", Fraction(1000), Fraction(1000)),
                ),
            ),
        ),
    )
    roles = {"A_CASH": AccountRole.PORTFOLIO, "A_EXT": AccountRole.OTHER}
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))
    win = resolve_period(raw.data_min, raw.data_max, "all")
    res = eng.compute("portfolio", win)
    assert res.absolute_result == 0
    assert res.contributions == 1000
    assert res.withdrawals == 1000
    assert res.xirr is not None
    assert all(p.share_of_result is None for p in res.positions)
    assert sum(p.result for p in res.positions) == 0


def test_negative_position_share_and_negative_total_result():
    # Two securities: one gains, one loses. R is positive, losing share is negative.
    raw = _raw(
        (
            _account("A_WIN", "15", "W1 Shares", currency="W1"),
            _account("A_LOSE", "15", "L1 Shares", currency="L1"),
            _account("A_CASH", "1", "Cash"),
            _account("A_EXT", "1", "External Bank"),
        ),
        securities=(_security("W1"), _security("L1")),
        prices=(
            _price_pair("W1", "RUB", (date(2026, 12, 23), Fraction(130))),
            _price_pair("L1", "RUB", (date(2026, 12, 23), Fraction(90))),
        ),
        transactions=(
            _tx(
                "T_CONTRIB",
                date(2026, 1, 10),
                (
                    _split("S1", "A_EXT", Fraction(-2000), Fraction(-2000)),
                    _split("S2", "A_CASH", Fraction(2000), Fraction(2000)),
                ),
            ),
            _tx(
                "T_BUY",
                date(2026, 1, 11),
                (
                    _split(
                        "S1", "A_WIN", Fraction(1000), Fraction(10), Fraction(100), "Buy"
                    ),
                    _split(
                        "S2", "A_LOSE", Fraction(1000), Fraction(10), Fraction(100), "Buy"
                    ),
                    _split("S3", "A_CASH", Fraction(-2000), Fraction(-2000)),
                ),
            ),
        ),
    )
    roles = {
        "A_WIN": AccountRole.PORTFOLIO,
        "A_LOSE": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
        "A_EXT": AccountRole.OTHER,
    }
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))
    win = resolve_period(raw.data_min, raw.data_max, "all")
    res = eng.compute("portfolio", win)
    assert res.absolute_result == 200
    assert sum(p.result for p in res.positions) == 200
    win_pos = next(p for p in res.positions if p.entity_id == "W1")
    lose_pos = next(p for p in res.positions if p.entity_id == "L1")
    assert win_pos.result == 300
    assert win_pos.share_of_result == Fraction(3, 2)
    assert lose_pos.result == -100
    assert lose_pos.share_of_result == Fraction(-1, 2)

    # Entirely losing portfolio: negative R is handled and shares are finite.
    losing_raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
            _account("A_EXT", "1", "External Bank"),
        ),
        securities=(_security("E1"),),
        prices=(_price_pair("E1", "RUB", (date(2026, 12, 23), Fraction(50))),),
        transactions=(
            _tx(
                "T_CONTRIB",
                date(2026, 1, 10),
                (
                    _split("S1", "A_EXT", Fraction(-1000), Fraction(-1000)),
                    _split("S2", "A_CASH", Fraction(1000), Fraction(1000)),
                ),
            ),
            _tx(
                "T_BUY",
                date(2026, 1, 11),
                (
                    _split(
                        "S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"
                    ),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
                ),
            ),
        ),
    )
    losing_roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
        "A_EXT": AccountRole.OTHER,
    }
    losing_eng = ResultEngine(
        losing_raw, losing_roles, PriceBook.from_raw(losing_raw)
    )
    losing_win = resolve_period(
        losing_raw.data_min, losing_raw.data_max, "all"
    )
    losing = losing_eng.compute("portfolio", losing_win)
    assert losing.absolute_result == -500
    assert sum(p.result for p in losing.positions) == -500
    sec = next(p for p in losing.positions if p.entity_id == "E1")
    assert sec.result == -500
    assert sec.share_of_result == 1


def test_unexplained_residual_is_explicit_and_drillable():
    raw = _raw(
        (_account("A_CASH", "1", "Cash"),),
        transactions=(
            _tx(
                "T_UNKNOWN",
                date(2026, 1, 10),
                (_split("S1", "A_CASH", Fraction(10), Fraction(10)),),
            ),
        ),
    )
    roles = {"A_CASH": AccountRole.PORTFOLIO}
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))
    win = resolve_period(raw.data_min, raw.data_max, "all")
    res = eng.compute("portfolio", win)
    assert res.absolute_result == 10
    assert sum(res.components.values()) == 10
    assert res.components["unexplained"] == 10
    assert any("unexplained" in w.lower() for w in res.warnings)

    residual_rows = eng.drilldown("portfolio", win, "unexplained")
    assert len(residual_rows) == 1
    assert residual_rows[0].tx_id is None
    assert residual_rows[0].amount == 10
    assert sum(r.amount for r in residual_rows) == 10
    assert eng.drilldown("portfolio", win, "unexplained", entity_id="E1") == []

    by_key = {(p.entity_type, p.entity_id): p for p in res.positions}
    assert set(by_key) == {("account", "A_CASH"), ("other", "other")}
    cash = by_key[("account", "A_CASH")]
    assert cash.v_start == 0
    assert cash.v_end == 10
    assert cash.result == 0
    other = by_key[("other", "other")]
    assert other.other == 10
    assert other.v_start is None
    assert other.v_end is None
    assert other.result == 10
    assert sum(p.result for p in res.positions) == 10

    with pytest.raises(ValueError):
        eng.drilldown("portfolio", win, "not_a_component")


def test_drilldown_filters_by_entity_and_sums_to_component(ledger_fixture):
    eng = _engine(ledger_fixture)
    win = resolve_period(
        ledger_fixture.raw.data_min, ledger_fixture.raw.data_max, "all"
    )
    res = eng.compute("portfolio", win)
    dividends = eng.drilldown("portfolio", win, "dividends", entity_id="E1")
    assert len(dividends) == 2
    assert sum(r.amount for r in dividends) == res.components["dividends"]
    assert eng.drilldown("portfolio", win, "dividends", entity_id="missing") == []
    assert [r.tx_id for r in dividends] == ["T_DIV", "T_DIV_REV"]


def test_deposit_interest_attributed_to_deposit_position():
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
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))
    win = resolve_period(raw.data_min, raw.data_max, "all")
    res = eng.compute("deposits", win)
    assert res.absolute_result == 870
    position = next(p for p in res.positions if p.entity_id == "A_DEP")
    assert position.entity_type == "deposit"
    assert position.name == "Savings Deposit"
    assert position.deposit_interest == 1000
    assert position.taxes == -130
    assert position.result == 870
    assert sum(p.result for p in res.positions) == 870


def test_yearly_slices_reconcile_and_include_empty_years():
    eng = _yearly_fixture()
    raw = eng.raw
    win = resolve_period(raw.data_min, raw.data_max, "all")
    res = eng.compute("portfolio", win)
    rows = eng.yearly("portfolio", win)
    assert [row.period_start for row in rows] == [
        date(2024, 3, 1),
        date(2025, 1, 1),
        date(2026, 1, 1),
    ]
    assert [row.period_end for row in rows] == [
        date(2024, 12, 31),
        date(2025, 12, 31),
        date(2026, 12, 23),
    ]
    assert [row.result for row in rows] == [150, 200, 300]
    assert sum(row.result for row in rows) == res.absolute_result == 650
    assert all(row.result is not None and row.xirr is not None for row in rows)
    # History older than 12 months is included in the all-time calculation.
    assert res.components["dividends"] == 50 + 100 + 200
    assert any(row.period_start.year == 2024 for row in rows)

    # Current-year preset yields a single current-year slice.
    current_win = resolve_period(raw.data_min, raw.data_max, "current_year")
    current_rows = eng.yearly("portfolio", current_win)
    assert len(current_rows) == 1
    assert current_rows[0].period_start == date(2026, 1, 1)
    assert current_rows[0].period_end == date(2026, 12, 23)
    assert current_rows[0].result == 300

    # Custom mid-year window clips the first and last slices.
    custom_win = resolve_period(
        raw.data_min,
        raw.data_max,
        "custom",
        start=date(2025, 7, 1),
        end=date(2026, 6, 30),
    )
    custom_rows = eng.yearly("portfolio", custom_win)
    assert [(row.period_start, row.period_end) for row in custom_rows] == [
        (date(2025, 7, 1), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 6, 30)),
    ]


def test_yearly_includes_empty_calendar_year():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
        ),
        securities=(_security("E1"),),
        prices=(
            _price_pair("E1", "RUB", (date(2024, 12, 31), Fraction(110))),
            _price_pair("E1", "RUB", (date(2026, 12, 23), Fraction(130))),
        ),
        transactions=(
            _tx(
                "T_BUY",
                date(2024, 1, 10),
                (
                    _split(
                        "S1", "A_SEC", Fraction(1000), Fraction(10), Fraction(100), "Buy"
                    ),
                    _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
                ),
            ),
        ),
    )
    roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
    }
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))
    win = resolve_period(raw.data_min, raw.data_max, "all")
    rows = eng.yearly("portfolio", win)
    assert [row.period_start.year for row in rows] == [2024, 2025, 2026]
    empty = rows[1]
    assert empty.period_start == date(2025, 1, 1)
    assert empty.period_end == date(2025, 12, 31)
    assert empty.result == 0
    assert empty.xirr == 0
    assert rows[0].result == 100
    assert rows[2].result == 200


def test_yearly_runs_a_single_ledger_sweep_for_multiple_years(monkeypatch):
    eng = _yearly_fixture()
    win = resolve_period(eng.raw.data_min, eng.raw.data_max, "all")
    real = ledger_module._calculate_ledger_core
    calls: list[int] = []

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ledger_module, "_calculate_ledger_core", counting)
    rows = eng.yearly("portfolio", win)
    assert [row.period_start.year for row in rows] == [2024, 2025, 2026]
    assert len(calls) == 1
    # Equivalence: the single sweep produces the same per-year results as the
    # previous per-year compute() would have (asserted in the yearly tests above).
    assert [row.result for row in rows] == [150, 200, 300]


def test_compute_xirr_uses_dated_external_flows():
    raw = _raw(
        (
            _account("A_CASH", "1", "Cash"),
            _account("A_EXT", "1", "External Bank"),
            _account("A_INC", "12", "Прочий доход"),
        ),
        transactions=(
            _tx(
                "T_CONTRIB",
                date(2026, 1, 1),
                (
                    _split("S1", "A_EXT", Fraction(-1000), Fraction(-1000)),
                    _split("S2", "A_CASH", Fraction(1000), Fraction(1000)),
                ),
            ),
            _tx(
                "T_INC",
                date(2027, 1, 1),
                (
                    _split("S1", "A_CASH", Fraction(100), Fraction(100)),
                    _split("S2", "A_INC", Fraction(-100)),
                ),
            ),
        ),
    )
    roles = {
        "A_CASH": AccountRole.PORTFOLIO,
        "A_EXT": AccountRole.OTHER,
        "A_INC": AccountRole.OTHER,
    }
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))
    win = resolve_period(raw.data_min, raw.data_max, "all")
    res = eng.compute("portfolio", win)
    assert res.absolute_result == 100
    assert res.components["other_income"] == 100
    assert res.components["unexplained"] == 0
    assert res.xirr is not None
    assert round(res.xirr, 6) == 0.1
    pos = next(p for p in res.positions if p.entity_id == "A_CASH")
    assert pos.other == 100
    assert pos.result == 100


def test_custom_period_uses_start_snapshot_for_result_and_xirr(ledger_fixture):
    eng = _engine(ledger_fixture)
    win = resolve_period(
        ledger_fixture.raw.data_min,
        ledger_fixture.raw.data_max,
        "custom",
        start=date(2026, 1, 1),
        end=date(2026, 12, 23),
    )
    assert win.start_exclusive == date(2025, 12, 31)
    res = eng.compute("portfolio", win)
    expected = res.v_end + res.withdrawals - res.v_start - res.contributions
    assert res.absolute_result == expected
    assert sum(res.components.values()) == expected
    for name, amount in res.components.items():
        assert sum(r.amount for r in eng.drilldown("portfolio", win, name)) == amount
    assert sum(p.result for p in res.positions) == expected
    assert res.v_start == 0


def test_missing_start_valuation_returns_none_with_warning():
    raw = _raw(
        (
            _account("A_SEC", "15", "E1 Shares", currency="E1"),
            _account("A_CASH", "1", "Cash"),
        ),
        securities=(_security("E1"),),
        prices=(
            _price_pair("E1", "RUB", (date(2026, 6, 1), Fraction(110))),
            _price_pair("E1", "RUB", (date(2026, 12, 23), Fraction(120))),
        ),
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
    roles = {
        "A_SEC": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
    }
    eng = ResultEngine(raw, roles, PriceBook.from_raw(raw))
    win = resolve_period(
        raw.data_min, raw.data_max, "custom", start=date(2026, 3, 1), end=date(2026, 12, 23)
    )
    res = eng.compute("portfolio", win)
    assert res.v_start is None
    assert res.v_end == 200
    assert res.absolute_result is None
    assert res.xirr is None
    assert any("valuation" in w.lower() or "unvalued" in w.lower() for w in res.warnings)
    security = next(p for p in res.positions if p.entity_id == "E1")
    assert security.v_start is None
    assert security.v_end == 1200
    assert security.share_of_result is None
