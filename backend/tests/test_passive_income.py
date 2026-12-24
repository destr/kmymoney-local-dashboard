import copy
from dataclasses import replace
from datetime import date
from fractions import Fraction
from types import SimpleNamespace

import pytest

import backend.app.ledger as ledger_module
from backend.app.ledger import deposit_principal, open_cost_basis
from backend.app.models import (
    AccountRole,
    AppConfig,
    DepositParams,
    RawAccount,
    RawCurrency,
    RawFile,
    RawPrice,
    RawPricePair,
    RawSecurity,
    RawSplit,
    RawTransaction,
)
from backend.app.passive_income import (
    PassiveIncomeEngine,
    next_12_months,
    trailing_12_months,
)
from backend.app.price_book import PriceBook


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
        opened=date(2020, 1, 1),
    )


def _security(
    security_id: str, name: str, trading_currency: str = "RUB"
) -> RawSecurity:
    return RawSecurity(
        id=security_id,
        name=name,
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
    base_currency: str = "RUB",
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
        base_currency=base_currency,
        accounts=accounts,
        securities=securities,
        currencies=(),
        prices=prices,
        transactions=transactions,
        data_min=min(dates) if dates else None,
        data_max=max(dates) if dates else None,
        warnings=(),
    )


def _build_passive_fixture() -> SimpleNamespace:
    accounts = (
        _account("A_INV", "7", "Brokerage"),
        _account("A_SEC_E1", "15", "E1 Shares", "E1", "A_INV"),
        _account("A_SEC_B1", "15", "B1 Bonds", "B1", "A_INV"),
        _account("A_SEC_E2", "15", "E2 Shares", "E2", "A_INV"),
        _account("A_SEC_E3", "15", "E3 Shares", "E3", "A_INV"),
        _account("A_CASH", "1", "Broker Cash", "RUB", "A_INV"),
        _account("A_EXT", "1", "External Bank"),
        _account("A_DEP", "2", "Term Deposit"),
        _account("A_DIV", "12", "Дивиденды"),
        _account("A_COUPON", "12", "Купоны"),
        _account("A_INT", "12", "Проценты"),
        _account("A_TAX", "13", "Налог"),
        _account("A_FEE", "13", "Комиссия"),
    )
    securities = (
        _security("E1", "Example Corp"),
        _security("B1", "Bond One"),
        _security("E2", "Old Payer"),
        _security("E3", "No Payer"),
    )
    prices = (
        _price_pair("E1", "RUB", (date(2026, 12, 23), Fraction(500))),
        _price_pair("B1", "RUB", (date(2026, 12, 23), Fraction(1200))),
        _price_pair("E2", "RUB", (date(2026, 12, 23), Fraction(400))),
        _price_pair("E3", "RUB", (date(2026, 12, 23), Fraction(120))),
    )
    transactions = (
        _tx(
            "T_CONTRIB",
            date(2020, 1, 5),
            (
                _split("S1", "A_EXT", Fraction(-20000), Fraction(-20000)),
                _split("S2", "A_CASH", Fraction(20000), Fraction(20000)),
            ),
        ),
        _tx(
            "T_BUY_E1",
            date(2020, 1, 10),
            (
                _split(
                    "S1", "A_SEC_E1", Fraction(1000), Fraction(10), Fraction(100), "Buy"
                ),
                _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
            ),
        ),
        _tx(
            "T_BUY_E2",
            date(2020, 5, 1),
            (
                _split(
                    "S1", "A_SEC_E2", Fraction(1000), Fraction(10), Fraction(100), "Buy"
                ),
                _split("S2", "A_CASH", Fraction(-1000), Fraction(-1000)),
            ),
        ),
        _tx(
            "T_BUY_E3",
            date(2023, 1, 10),
            (
                _split(
                    "S1", "A_SEC_E3", Fraction(500), Fraction(5), Fraction(100), "Buy"
                ),
                _split("S2", "A_CASH", Fraction(-500), Fraction(-500)),
            ),
        ),
        _tx(
            "T_BUY_B1",
            date(2024, 1, 10),
            (
                _split(
                    "S1",
                    "A_SEC_B1",
                    Fraction(5000),
                    Fraction(5),
                    Fraction(1000),
                    "Buy",
                ),
                _split("S2", "A_CASH", Fraction(-5000), Fraction(-5000)),
            ),
        ),
        _tx(
            "T_DIV_E1_2024",
            date(2024, 3, 15),
            (
                _split(
                    "S1", "A_SEC_E1", Fraction(0), Fraction(0), Fraction(1), "Dividend"
                ),
                _split("S2", "A_CASH", Fraction(80), Fraction(80)),
                _split("S3", "A_DIV", Fraction(-80)),
            ),
        ),
        _tx(
            "T_DIV_E1_2025",
            date(2025, 3, 15),
            (
                _split(
                    "S1", "A_SEC_E1", Fraction(0), Fraction(0), Fraction(1), "Dividend"
                ),
                _split("S2", "A_CASH", Fraction(90), Fraction(90)),
                _split("S3", "A_DIV", Fraction(-90)),
            ),
        ),
        _tx(
            "T_DIV_E1_2026",
            date(2026, 3, 15),
            (
                _split(
                    "S1", "A_SEC_E1", Fraction(0), Fraction(0), Fraction(1), "Dividend"
                ),
                _split("S2", "A_CASH", Fraction(85), Fraction(85)),
                _split("S3", "A_DIV", Fraction(-100)),
                _split("S4", "A_TAX", Fraction(13)),
                _split("S5", "A_FEE", Fraction(2)),
            ),
        ),
        _tx(
            "T_DIV_E1_REV",
            date(2026, 6, 1),
            (
                _split(
                    "S1", "A_SEC_E1", Fraction(0), Fraction(0), Fraction(1), "Dividend"
                ),
                _split("S2", "A_CASH", Fraction(-17), Fraction(-17)),
                _split("S3", "A_DIV", Fraction(20)),
                _split("S4", "A_TAX", Fraction(-3)),
            ),
        ),
        _tx(
            "T_DIV_E2_2020",
            date(2020, 6, 1),
            (
                _split(
                    "S1", "A_SEC_E2", Fraction(0), Fraction(0), Fraction(1), "Dividend"
                ),
                _split("S2", "A_CASH", Fraction(50), Fraction(50)),
                _split("S3", "A_DIV", Fraction(-50)),
            ),
        ),
        _tx(
            "T_DIV_E2_2022",
            date(2022, 6, 1),
            (
                _split(
                    "S1", "A_SEC_E2", Fraction(0), Fraction(0), Fraction(1), "Dividend"
                ),
                _split("S2", "A_CASH", Fraction(60), Fraction(60)),
                _split("S3", "A_DIV", Fraction(-60)),
            ),
        ),
        _tx(
            "T_COUPON_B1_2025",
            date(2025, 4, 15),
            (
                _split(
                    "S1", "A_SEC_B1", Fraction(0), Fraction(0), Fraction(1), "IntIncome"
                ),
                _split("S2", "A_CASH", Fraction(280), Fraction(280)),
                _split("S3", "A_COUPON", Fraction(-280)),
            ),
        ),
        _tx(
            "T_COUPON_B1_2026",
            date(2026, 4, 15),
            (
                _split(
                    "S1", "A_SEC_B1", Fraction(0), Fraction(0), Fraction(1), "IntIncome"
                ),
                _split("S2", "A_CASH", Fraction(270), Fraction(270)),
                _split("S3", "A_COUPON", Fraction(-300)),
                _split("S4", "A_TAX", Fraction(30)),
            ),
        ),
        _tx(
            "T_DEP_FUND",
            date(2025, 1, 1),
            (
                _split("S1", "A_EXT", Fraction(-100000), Fraction(-100000)),
                _split("S2", "A_DEP", Fraction(100000), Fraction(100000)),
            ),
        ),
        _tx(
            "T_DEP_WITHDRAW",
            date(2026, 7, 1),
            (
                _split("S1", "A_DEP", Fraction(-10000), Fraction(-10000)),
                _split("S2", "A_EXT", Fraction(10000), Fraction(10000)),
            ),
        ),
        _tx(
            "T_DEP_INT",
            date(2026, 2, 1),
            (
                _split("S1", "A_DEP", Fraction(870), Fraction(870)),
                _split("S2", "A_INT", Fraction(-1000)),
                _split("S3", "A_TAX", Fraction(130)),
            ),
        ),
    )
    raw = _raw(
        accounts,
        securities=securities,
        prices=prices,
        transactions=transactions,
    )
    roles = {
        "A_INV": AccountRole.PORTFOLIO,
        "A_SEC_E1": AccountRole.PORTFOLIO,
        "A_SEC_B1": AccountRole.PORTFOLIO,
        "A_SEC_E2": AccountRole.PORTFOLIO,
        "A_SEC_E3": AccountRole.PORTFOLIO,
        "A_CASH": AccountRole.PORTFOLIO,
        "A_EXT": AccountRole.OTHER,
        "A_DEP": AccountRole.DEPOSIT,
        "A_DIV": AccountRole.OTHER,
        "A_COUPON": AccountRole.OTHER,
        "A_INT": AccountRole.OTHER,
        "A_TAX": AccountRole.OTHER,
        "A_FEE": AccountRole.OTHER,
    }
    config = AppConfig(
        roles={},
        deposits={
            "A_DEP": DepositParams(
                rate_annual=Fraction(10),
                start_date=date(2026, 1, 1),
                end_date=date(2027, 6, 30),
                frequency="quarterly",
                capitalization=False,
            )
        },
    )
    price_book = PriceBook.from_raw(raw)
    engine = PassiveIncomeEngine(raw, roles, config, price_book)
    return SimpleNamespace(
        raw=raw,
        roles=roles,
        config=config,
        price_book=price_book,
        engine=engine,
    )


@pytest.fixture
def passive_fixture() -> SimpleNamespace:
    return _build_passive_fixture()


@pytest.fixture
def engine(passive_fixture) -> PassiveIncomeEngine:
    return passive_fixture.engine


def _items_by_id(report) -> dict[str, object]:
    return {item.entity_id: item for item in report.items}


def test_trailing_window_anchors_to_file_date_and_gross_is_primary(passive_fixture):
    as_of = date(2026, 12, 23)
    assert trailing_12_months(as_of) == (date(2025, 12, 24), as_of)
    assert next_12_months(as_of) == (date(2026, 12, 24), date(2027, 12, 23))
    rep = passive_fixture.engine.report("portfolio", as_of=as_of)
    assert rep.facts.trailing_gross == sum(m.gross for m in rep.facts.monthly)
    assert rep.facts.trailing_net == (
        rep.facts.trailing_gross
        - rep.facts.trailing_tax
        - rep.facts.trailing_fees
    )
    assert rep.facts.trailing_gross == (
        rep.facts.dividends_gross
        + rep.facts.coupons_gross
        + rep.facts.deposit_interest_gross
    )
    assert rep.facts.monthly_average_gross == rep.facts.trailing_gross / 12
    assert all(row.status == "fact" for row in rep.facts.monthly)
    assert all(row.status == "estimate" for row in rep.forecast.monthly)


def test_windows_clamp_day_of_month_across_leap_year():
    assert trailing_12_months(date(2024, 2, 29)) == (
        date(2023, 3, 1),
        date(2024, 2, 29),
    )
    assert next_12_months(date(2024, 2, 29)) == (
        date(2024, 3, 1),
        date(2025, 2, 28),
    )
    assert trailing_12_months(date(2025, 1, 15)) == (
        date(2024, 1, 16),
        date(2025, 1, 15),
    )
    assert next_12_months(date(2025, 1, 15)) == (
        date(2025, 1, 16),
        date(2026, 1, 15),
    )
    # Extreme dates must not raise when computing windows.
    assert trailing_12_months(date.min) == (date.min, date.min)
    assert next_12_months(date.max) == (date.max, date.max)


def test_as_of_defaults_to_max_file_date_not_today(passive_fixture, engine):
    rep = engine.report("portfolio")
    assert rep.as_of == date(2026, 12, 23) == passive_fixture.raw.data_max
    assert rep.fact_window_start == date(2025, 12, 24)
    assert rep.forecast_window_end == date(2027, 12, 23)
    assert rep.as_of != date.today()


def test_fact_components_split_dividend_coupon_deposit_and_negative_reversal(
    passive_fixture, engine
):
    rep = engine.report("combined", as_of=date(2026, 12, 23))
    facts = rep.facts
    assert facts.dividends_gross == Fraction(80)
    assert facts.coupons_gross == Fraction(300)
    assert facts.deposit_interest_gross == Fraction(1000)
    assert facts.trailing_gross == Fraction(1380)
    assert facts.trailing_tax == Fraction(170)
    assert facts.trailing_fees == Fraction(2)
    assert facts.trailing_net == Fraction(1208)
    assert facts.monthly_average_gross == Fraction(1380, 12)

    monthly = {row.month: row for row in facts.monthly}
    assert list(monthly) == [
        "2025-12",
        "2026-01",
        "2026-02",
        "2026-03",
        "2026-04",
        "2026-05",
        "2026-06",
        "2026-07",
        "2026-08",
        "2026-09",
        "2026-10",
        "2026-11",
        "2026-12",
    ]
    assert len(monthly) == 13
    assert monthly["2026-02"].gross == Fraction(1000)
    assert monthly["2026-02"].tax == Fraction(130)
    assert monthly["2026-02"].net == Fraction(870)
    assert monthly["2026-03"].gross == Fraction(100)
    assert monthly["2026-03"].tax == Fraction(13)
    assert monthly["2026-03"].net == Fraction(85)
    assert monthly["2026-04"].gross == Fraction(300)
    assert monthly["2026-04"].tax == Fraction(30)
    assert monthly["2026-04"].net == Fraction(270)
    assert monthly["2026-06"].gross == Fraction(-20)
    assert monthly["2026-06"].tax == Fraction(-3)
    assert monthly["2026-06"].net == Fraction(-17)
    assert monthly["2025-12"].gross == 0
    assert all(row.status == "fact" for row in facts.monthly)

    # The reversal subtracts from the dividend fact but is not positive history.
    e1 = _items_by_id(rep)["E1"]
    assert e1.trailing_gross == Fraction(80)
    assert e1.trailing_tax == Fraction(10)
    assert e1.trailing_net == Fraction(68)
    assert e1.last_payment_date == date(2026, 3, 15)
    assert e1.last_payment_gross == Fraction(100)


def test_forecast_from_full_history_including_old_payments_and_no_history(
    passive_fixture, engine
):
    rep = engine.report("portfolio", as_of=date(2026, 12, 23))
    items = _items_by_id(rep)
    assert set(items) == {"E1", "E2", "E3", "B1"}
    assert items["E1"].kind == "dividend"
    assert items["E1"].status == "ok"
    assert items["E1"].payments_per_year == 1
    assert items["E1"].next_expected_date == date(2027, 3, 15)
    assert items["E1"].next_expected_gross == Fraction(100)
    assert items["E1"].forecast_12m_gross == Fraction(100)

    # E2 only paid in 2020 and 2022, outside the trailing 12 months.
    assert items["E2"].kind == "dividend"
    assert items["E2"].status == "estimate_by_history"
    assert items["E2"].payments_per_year == 1
    assert items["E2"].last_payment_date == date(2022, 6, 1)
    assert items["E2"].last_payment_gross == Fraction(60)
    assert items["E2"].next_expected_date == date(2027, 6, 1)
    assert items["E2"].next_expected_gross == Fraction(60)
    assert items["E2"].forecast_12m_gross == Fraction(60)

    # B1 pays coupons, not dividends.
    assert items["B1"].kind == "coupon"
    assert items["B1"].status == "ok"
    assert items["B1"].payments_per_year == 1
    assert items["B1"].last_payment_date == date(2026, 4, 15)
    assert items["B1"].last_payment_gross == Fraction(300)
    assert items["B1"].next_expected_date == date(2027, 4, 15)
    assert items["B1"].next_expected_gross == Fraction(300)

    # E3 has no payment history at all.
    assert items["E3"].kind == "none"
    assert items["E3"].status == "no_history"
    assert items["E3"].payments_per_year is None
    assert items["E3"].last_payment_date is None
    assert items["E3"].last_payment_gross is None
    assert items["E3"].next_expected_date is None
    assert items["E3"].next_expected_gross is None
    assert items["E3"].forecast_12m_gross == 0

    calendar = rep.forecast.calendar
    by_entity = {}
    for event in calendar:
        by_entity.setdefault(event.entity_id, []).append(event)
    assert "E3" not in by_entity
    assert [
        (event.date, event.kind, event.amount, event.status, event.source)
        for event in by_entity["E1"]
    ] == [
        (
            date(2027, 3, 15),
            "dividend",
            Fraction(100),
            "estimate",
            "history",
        )
    ]
    assert [
        (event.date, event.kind, event.amount, event.status, event.source)
        for event in by_entity["E2"]
    ] == [
        (
            date(2027, 6, 1),
            "dividend",
            Fraction(60),
            "estimate",
            "history",
        )
    ]
    assert by_entity["B1"][0].kind == "coupon"
    assert by_entity["B1"][0].date == date(2027, 4, 15)
    assert by_entity["B1"][0].amount == Fraction(300)
    assert all(event.entity_type == "security" for event in calendar)


def test_yield_on_cost_uses_actual_purchase_cost_not_current_price(
    passive_fixture, engine
):
    rep = engine.report("combined", as_of=date(2026, 12, 23))
    items = _items_by_id(rep)
    # E1 was bought in 2020 for 1000; its 2026 market price implies 5000.
    assert items["E1"].yield_on_cost == Fraction(80, 1000)
    assert items["B1"].yield_on_cost == Fraction(300, 5000)
    assert items["E2"].yield_on_cost == 0
    assert items["E3"].yield_on_cost == 0
    # Deposit yield uses net external principal (100000 - 10000), not balance.
    assert items["A_DEP"].yield_on_cost == Fraction(1000, 90000)
    assert items["A_DEP"].yield_on_cost != Fraction(1000, 90870)


def test_forecast_monthly_buckets_cover_window_and_never_mix_fact(
    passive_fixture, engine
):
    rep = engine.report("combined", as_of=date(2026, 12, 23))
    forecast = rep.forecast
    assert [row.month for row in forecast.monthly] == [
        "2026-12",
        "2027-01",
        "2027-02",
        "2027-03",
        "2027-04",
        "2027-05",
        "2027-06",
        "2027-07",
        "2027-08",
        "2027-09",
        "2027-10",
        "2027-11",
        "2027-12",
    ]
    assert len(forecast.monthly) == 13
    assert all(row.status == "estimate" for row in forecast.monthly)
    assert all(row.net is None for row in forecast.monthly)
    assert all(row.tax == 0 for row in forecast.monthly)
    gross_by_month = {row.month: row.gross for row in forecast.monthly}
    assert gross_by_month["2027-01"] == Fraction(90870) * Fraction(10, 100) * Fraction(
        92, 365
    )
    assert gross_by_month["2027-03"] == Fraction(100)
    assert gross_by_month["2027-04"] == (
        Fraction(90870) * Fraction(10, 100) * Fraction(90, 365) + Fraction(300)
    )
    assert gross_by_month["2027-06"] == Fraction(60)
    assert gross_by_month["2026-12"] == 0
    assert forecast.gross_total == sum(row.gross for row in forecast.monthly)
    assert forecast.gross_total == (
        Fraction(90870) * Fraction(10, 100) * Fraction(182, 365)
        + Fraction(100)
        + Fraction(300)
        + Fraction(60)
    )

    # Calendar includes deposit_end but it contributes no passive income gross.
    deposit_end = [e for e in forecast.calendar if e.kind == "deposit_end"]
    assert len(deposit_end) == 1
    assert deposit_end[0].date == date(2027, 6, 30)
    assert deposit_end[0].entity_type == "deposit"
    assert deposit_end[0].entity_id == "A_DEP"
    assert deposit_end[0].amount == Fraction(90870)
    assert deposit_end[0].status == "estimate"
    assert deposit_end[0].source == "params"

    # Facts only contain actual rows and are unchanged by forecast.
    assert all(row.status == "fact" for row in rep.facts.monthly)
    assert rep.facts.trailing_gross == Fraction(1380)


def test_deposit_simple_vs_capitalized_exact_and_params_affect_only_forecast(
    passive_fixture,
):
    as_of = date(2026, 12, 23)
    base_rep = passive_fixture.engine.report("deposits", as_of=as_of)
    params = passive_fixture.config.deposits["A_DEP"]
    capitalized_config = AppConfig(
        roles={},
        deposits={"A_DEP": replace(params, capitalization=True)},
    )
    cap_engine = PassiveIncomeEngine(
        passive_fixture.raw,
        passive_fixture.roles,
        capitalized_config,
        passive_fixture.price_book,
    )
    cap_rep = cap_engine.report("deposits", as_of=as_of)

    balance = Fraction(90870)
    rate = Fraction(10, 100)
    simple_a1 = balance * rate * Fraction(92, 365)
    simple_a2 = balance * rate * Fraction(90, 365)
    cap_a1 = balance * rate * Fraction(92, 365)
    cap_balance_1 = balance + cap_a1
    cap_a2 = cap_balance_1 * rate * Fraction(90, 365)
    cap_balance_2 = cap_balance_1 + cap_a2

    assert base_rep.forecast.gross_total == simple_a1 + simple_a2
    assert cap_rep.forecast.gross_total == cap_a1 + cap_a2
    assert cap_rep.forecast.gross_total > base_rep.forecast.gross_total
    base_dep = _items_by_id(base_rep)["A_DEP"]
    cap_dep = _items_by_id(cap_rep)["A_DEP"]
    assert base_dep.next_expected_gross == simple_a1
    assert cap_dep.next_expected_gross == cap_a1
    base_end = next(
        e for e in base_rep.forecast.calendar if e.kind == "deposit_end"
    )
    cap_end = next(
        e for e in cap_rep.forecast.calendar if e.kind == "deposit_end"
    )
    assert base_end.amount == balance
    assert cap_end.amount == cap_balance_2

    # Changing rate/params must never change actual KMyMoney facts.
    high_rate_config = AppConfig(
        roles={},
        deposits={"A_DEP": replace(params, rate_annual=Fraction(20))},
    )
    high_engine = PassiveIncomeEngine(
        passive_fixture.raw,
        passive_fixture.roles,
        high_rate_config,
        passive_fixture.price_book,
    )
    high_rep = high_engine.report("deposits", as_of=as_of)
    assert high_rep.facts == base_rep.facts
    assert high_rep.forecast.gross_total == 2 * base_rep.forecast.gross_total
    assert _items_by_id(high_rep)["A_DEP"].trailing_gross == Fraction(1000)
    assert _items_by_id(high_rep)["A_DEP"].last_payment_date == date(2026, 2, 1)
    assert _items_by_id(high_rep)["A_DEP"].yield_on_cost == Fraction(1000, 90000)


def test_deposit_frequency_end_and_maturity_events(passive_fixture):
    as_of = date(2026, 12, 23)
    params = passive_fixture.config.deposits["A_DEP"]
    end_params = replace(params, frequency="end")
    config = AppConfig(roles={}, deposits={"A_DEP": end_params})
    engine = PassiveIncomeEngine(
        passive_fixture.raw, passive_fixture.roles, config, passive_fixture.price_book
    )
    rep = engine.report("deposits", as_of=as_of)
    item = _items_by_id(rep)["A_DEP"]
    days = (end_params.end_date - end_params.start_date).days
    accrual = Fraction(90870) * Fraction(10, 100) * Fraction(days, 365)
    assert item.status == "ok"
    assert item.payments_per_year == 1
    assert item.next_expected_date == end_params.end_date
    assert item.next_expected_gross == accrual
    assert item.forecast_12m_gross == accrual
    assert rep.forecast.gross_total == accrual
    events = [e for e in rep.forecast.calendar if e.entity_id == "A_DEP"]
    assert [(e.kind, e.date, e.amount, e.source) for e in events] == [
        (
            "deposit_end",
            end_params.end_date,
            Fraction(90870),
            "params",
        ),
        (
            "deposit_interest",
            end_params.end_date,
            accrual,
            "params",
        ),
    ]


def test_deposit_no_params_and_matured_statuses(passive_fixture):
    as_of = date(2026, 12, 23)
    params = passive_fixture.config.deposits["A_DEP"]

    no_params_config = AppConfig(roles={}, deposits={})
    no_params_engine = PassiveIncomeEngine(
        passive_fixture.raw,
        passive_fixture.roles,
        no_params_config,
        passive_fixture.price_book,
    )
    no_params_rep = no_params_engine.report("deposits", as_of=as_of)
    no_params_item = _items_by_id(no_params_rep)["A_DEP"]
    assert no_params_item.status == "no_params"
    assert no_params_item.kind == "deposit_interest"
    assert no_params_item.payments_per_year is None
    assert no_params_item.next_expected_date is None
    assert no_params_item.next_expected_gross is None
    assert no_params_item.forecast_12m_gross == 0
    assert no_params_item.trailing_gross == Fraction(1000)
    assert no_params_item.yield_on_cost == Fraction(1000, 90000)
    assert no_params_item.last_payment_date == date(2026, 2, 1)
    assert no_params_rep.forecast.gross_total == 0
    assert [
        e for e in no_params_rep.forecast.calendar if e.entity_id == "A_DEP"
    ] == []

    matured_config = AppConfig(
        roles={},
        deposits={"A_DEP": replace(params, end_date=date(2026, 12, 23))},
    )
    matured_engine = PassiveIncomeEngine(
        passive_fixture.raw,
        passive_fixture.roles,
        matured_config,
        passive_fixture.price_book,
    )
    matured_rep = matured_engine.report("deposits", as_of=as_of)
    matured_item = _items_by_id(matured_rep)["A_DEP"]
    assert matured_item.status == "matured"
    assert matured_item.next_expected_date is None
    assert matured_item.next_expected_gross is None
    assert matured_item.forecast_12m_gross == 0
    assert matured_rep.forecast.gross_total == 0
    assert [
        e for e in matured_rep.forecast.calendar if e.entity_id == "A_DEP"
    ] == []
    assert matured_rep.facts == no_params_rep.facts


def test_scope_filters_portfolio_deposits_and_combined(passive_fixture, engine):
    as_of = date(2026, 12, 23)
    portfolio = engine.report("portfolio", as_of=as_of)
    deposits = engine.report("deposits", as_of=as_of)
    combined = engine.report("combined", as_of=as_of)

    assert set(_items_by_id(portfolio)) == {"E1", "E2", "E3", "B1"}
    assert set(_items_by_id(deposits)) == {"A_DEP"}
    assert set(_items_by_id(combined)) == {"E1", "E2", "E3", "B1", "A_DEP"}

    assert portfolio.facts.deposit_interest_gross == 0
    assert portfolio.facts.dividends_gross == Fraction(80)
    assert portfolio.facts.coupons_gross == Fraction(300)
    assert deposits.facts.dividends_gross == 0
    assert deposits.facts.coupons_gross == 0
    assert deposits.facts.deposit_interest_gross == Fraction(1000)
    assert combined.facts.trailing_gross == (
        portfolio.facts.trailing_gross + deposits.facts.trailing_gross
    )
    assert combined.facts.trailing_net == (
        portfolio.facts.trailing_net + deposits.facts.trailing_net
    )

    assert all(e.entity_type == "security" for e in portfolio.forecast.calendar)
    assert all(e.entity_type == "deposit" for e in deposits.forecast.calendar)
    assert {e.entity_id for e in combined.forecast.calendar} == {
        e.entity_id for e in portfolio.forecast.calendar
    } | {e.entity_id for e in deposits.forecast.calendar}
    assert combined.forecast.gross_total == (
        portfolio.forecast.gross_total + deposits.forecast.gross_total
    )
    for month_row in combined.forecast.monthly:
        p = next(
            row for row in portfolio.forecast.monthly if row.month == month_row.month
        )
        d = next(
            row for row in deposits.forecast.monthly if row.month == month_row.month
        )
        assert month_row.gross == p.gross + d.gross


def test_drilldown_sums_match_fact_and_filters_by_kind_and_entity(
    passive_fixture, engine
):
    start, end = trailing_12_months(date(2026, 12, 23))
    combined = engine.report("combined", as_of=end)
    all_rows = engine.drilldown("combined", start, end)
    assert sum(row.amount for row in all_rows) == combined.facts.trailing_gross
    assert len(all_rows) == 4

    dividends = engine.drilldown("combined", start, end, kind="dividend")
    coupons = engine.drilldown("combined", start, end, kind="coupon")
    deposit = engine.drilldown("combined", start, end, kind="deposit_interest")
    assert sum(row.amount for row in dividends) == combined.facts.dividends_gross
    assert sum(row.amount for row in coupons) == combined.facts.coupons_gross
    assert (
        sum(row.amount for row in deposit)
        == combined.facts.deposit_interest_gross
    )
    assert len(dividends) == 2
    assert len(coupons) == 1
    assert len(deposit) == 1
    assert {row.entity_id for row in dividends} == {"E1"}
    assert {row.entity_id for row in coupons} == {"B1"}
    assert {row.entity_id for row in deposit} == {"A_DEP"}

    e1_rows = engine.drilldown(
        "combined", start, end, kind="dividend", entity_id="E1"
    )
    assert [row.amount for row in e1_rows] == [Fraction(100), Fraction(-20)]
    assert sum(row.tax for row in e1_rows) == Fraction(10)
    assert engine.drilldown("combined", start, end, entity_id="missing") == []

    portfolio_deposit = engine.drilldown(
        "portfolio", start, end, kind="deposit_interest"
    )
    assert portfolio_deposit == []


def test_ledger_helpers_open_cost_basis_and_deposit_principal(
    passive_fixture,
):
    raw = passive_fixture.raw
    roles = passive_fixture.roles
    price_book = passive_fixture.price_book

    assert open_cost_basis(raw, roles, price_book, "portfolio") == {
        "E1": Fraction(1000),
        "B1": Fraction(5000),
        "E2": Fraction(1000),
        "E3": Fraction(500),
    }
    assert open_cost_basis(raw, roles, price_book, "deposits") == {}
    assert open_cost_basis(raw, roles, price_book, "combined") == {
        "E1": Fraction(1000),
        "B1": Fraction(5000),
        "E2": Fraction(1000),
        "E3": Fraction(500),
    }
    assert open_cost_basis(
        raw, roles, price_book, "portfolio", date(2022, 12, 31)
    ) == {"E1": Fraction(1000), "E2": Fraction(1000)}

    assert deposit_principal(raw, roles, price_book, "portfolio") == {}
    assert deposit_principal(raw, roles, price_book, "deposits") == {
        "A_DEP": Fraction(90000)
    }
    assert deposit_principal(raw, roles, price_book, "combined") == {
        "A_DEP": Fraction(90000)
    }
    assert deposit_principal(
        raw, roles, price_book, "deposits", date(2026, 6, 30)
    ) == {"A_DEP": Fraction(100000)}


def test_report_uses_single_ledger_sweep(passive_fixture, monkeypatch):
    real = ledger_module._calculate_ledger_core
    calls: list[int] = []

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ledger_module, "_calculate_ledger_core", counting)
    rep = passive_fixture.engine.report("combined", as_of=date(2026, 12, 23))
    # report() must derive open_cost_basis and deposit_principal from the single
    # ledger pass instead of recomputing them with additional sweeps.
    assert len(calls) == 1
    assert rep.facts.trailing_gross == Fraction(1380)


def test_report_with_ledger_shares_a_single_ledger_for_balances(passive_fixture):
    report, ledger = passive_fixture.engine.report_with_ledger(
        "deposits", as_of=date(2026, 12, 23)
    )
    assert ledger is not None
    # The deposit balance driving the forecast is the same ledger entity value
    # that /api/deposits would reuse for its balance column.
    assert ledger.entity_v_end[("deposit", "A_DEP")] == Fraction(90870)
    assert report.facts.deposit_interest_gross == Fraction(1000)


def test_engine_does_not_mutate_config_or_raw(passive_fixture, engine):
    before_config = copy.deepcopy(passive_fixture.config)
    before_raw = copy.deepcopy(passive_fixture.raw)
    engine.report("combined", as_of=date(2026, 12, 23))
    engine.drilldown(
        "combined",
        date(2025, 12, 24),
        date(2026, 12, 23),
    )
    assert passive_fixture.config == before_config
    assert passive_fixture.raw == before_raw


def test_yield_on_cost_is_none_without_deposit_principal():
    accounts = (
        _account("A_DEP", "2", "Deposit"),
        _account("A_INT", "12", "Проценты"),
        _account("A_TAX", "13", "Налог"),
    )
    raw = _raw(
        accounts,
        transactions=(
            _tx(
                "T_DEP_INT",
                date(2026, 2, 1),
                (
                    _split("S1", "A_DEP", Fraction(870), Fraction(870)),
                    _split("S2", "A_INT", Fraction(-1000)),
                    _split("S3", "A_TAX", Fraction(130)),
                ),
            ),
        ),
    )
    roles = {
        "A_DEP": AccountRole.DEPOSIT,
        "A_INT": AccountRole.OTHER,
        "A_TAX": AccountRole.OTHER,
    }
    price_book = PriceBook.from_raw(raw)
    engine = PassiveIncomeEngine(raw, roles, AppConfig(), price_book)
    rep = engine.report("deposits", as_of=date(2026, 2, 1))
    item = _items_by_id(rep)["A_DEP"]
    assert item.trailing_gross == Fraction(1000)
    assert item.yield_on_cost is None
    assert item.status == "no_params"
    assert deposit_principal(raw, roles, price_book, "deposits") == {
        "A_DEP": Fraction(0)
    }


def test_empty_raw_file_default_report_is_empty_with_warning():
    raw = _raw((), securities=(), prices=(), transactions=())
    assert raw.data_min is None and raw.data_max is None
    price_book = PriceBook.from_raw(raw)
    engine = PassiveIncomeEngine(raw, {}, AppConfig(), price_book)

    rep = engine.report("combined")

    assert rep.warnings
    assert "no dated" in rep.warnings[0].lower()
    assert rep.as_of == date(1970, 1, 1)
    assert rep.fact_window_start == date(1969, 1, 2)
    assert rep.forecast_window_end == date(1971, 1, 1)
    assert rep.facts.trailing_gross == 0
    assert rep.facts.trailing_net == 0
    assert rep.facts.trailing_tax == 0
    assert rep.facts.trailing_fees == 0
    assert rep.facts.dividends_gross == 0
    assert rep.facts.coupons_gross == 0
    assert rep.facts.deposit_interest_gross == 0
    assert rep.facts.monthly_average_gross == 0
    assert rep.facts.monthly == []
    assert rep.forecast.gross_total == 0
    assert rep.forecast.monthly == []
    assert rep.forecast.calendar == []
    assert rep.items == []
    assert rep.facts.trailing_gross == sum(
        (row.gross for row in rep.facts.monthly), Fraction(0)
    )
    assert rep.forecast.gross_total == sum(
        (row.gross for row in rep.forecast.monthly), Fraction(0)
    )


def test_no_dated_raw_with_accounts_uses_opening_anchor_and_stays_empty():
    accounts = (
        _account("A_DEP", "2", "Deposit"),
        _account("A_SEC", "15", "Shares", "E1"),
    )
    raw = _raw(
        accounts,
        securities=(_security("E1", "Example Corp"),),
        prices=(),
        transactions=(),
    )
    assert raw.data_min is None and raw.data_max is None
    roles = {
        "A_DEP": AccountRole.DEPOSIT,
        "A_SEC": AccountRole.PORTFOLIO,
    }
    config = AppConfig(
        deposits={
            "A_DEP": DepositParams(
                rate_annual=Fraction(10),
                start_date=date(2026, 1, 1),
                end_date=date(2027, 1, 1),
                frequency="monthly",
                capitalization=False,
            )
        }
    )
    price_book = PriceBook.from_raw(raw)
    engine = PassiveIncomeEngine(raw, roles, config, price_book)

    rep = engine.report("combined")

    assert rep.warnings
    assert rep.as_of == date(2020, 1, 1)
    assert rep.facts.trailing_gross == 0
    assert rep.facts.monthly == []
    assert rep.forecast.gross_total == 0
    assert rep.forecast.monthly == []
    assert rep.forecast.calendar == []
    assert rep.items == []
    assert open_cost_basis(raw, roles, price_book, "combined") == {}
    assert deposit_principal(raw, roles, price_book, "combined") == {
        "A_DEP": Fraction(0)
    }
