"""End-to-end acceptance tests for the local KMyMoney dashboard."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import textwrap

from fastapi.testclient import TestClient
import pytest

from backend.app.api import AppState, create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
TOLERANCE = Decimal("0.05")

ACCEPTANCE_KMY = textwrap.dedent(
    """\
    <?xml version="1.0" encoding="UTF-8"?>
    <KMYMONEY>
      <FILEINFO>
        <VERSION id="5.2.2"/>
        <CREATION_DATE date="2025-01-01"/>
      </FILEINFO>
      <KEYVALUEPAIRS>
        <PAIR key="kmm-baseCurrency" value="RUB"/>
      </KEYVALUEPAIRS>
      <ACCOUNTS>
        <ACCOUNT id="A_INV" parent="" type="7" name="Brokerage" currency="RUB" opened="2025-01-01"/>
        <ACCOUNT id="A_SEC" parent="A_INV" type="15" name="E1 Shares" currency="E1" opened="2025-01-01"/>
        <ACCOUNT id="A_BOND" parent="A_INV" type="15" name="B1 Bonds" currency="B1" opened="2025-01-01"/>
        <ACCOUNT id="A_CASH" parent="A_INV" type="1" name="Broker Cash RUB" currency="RUB" opened="2025-01-01"/>
        <ACCOUNT id="A_BANK" parent="" type="1" name="Checking" currency="RUB" opened="2025-01-01"/>
        <ACCOUNT id="A_DEP" parent="" type="2" name="Term Deposit" currency="RUB" opened="2025-01-01"/>
        <ACCOUNT id="A_DIV" parent="" type="12" name="Dividends" currency="RUB" opened="2025-01-01"/>
        <ACCOUNT id="A_COUPON" parent="" type="12" name="Coupons" currency="RUB" opened="2025-01-01"/>
        <ACCOUNT id="A_INT" parent="" type="12" name="Interest" currency="RUB" opened="2025-01-01"/>
        <ACCOUNT id="A_TAX" parent="" type="13" name="Tax" currency="RUB" opened="2025-01-01"/>
        <ACCOUNT id="A_FEE" parent="" type="13" name="Fee" currency="RUB" opened="2025-01-01"/>
      </ACCOUNTS>
      <SECURITIES>
        <SECURITY id="E1" name="Example Corp" symbol="EXMP" type="1" tradingcurrency="RUB"/>
        <SECURITY id="B1" name="Example Bond" symbol="BOND1" type="1" tradingcurrency="RUB"/>
      </SECURITIES>
      <CURRENCIES>
        <CURRENCY id="RUB" name="Russian Ruble" symbol="&#8381;" type="1"/>
      </CURRENCIES>
      <PRICES>
        <PRICEPAIR from="E1" to="RUB">
          <PRICE price="100/1" date="2025-01-10" source="Manual"/>
          <PRICE price="110/1" date="2025-06-30" source="Manual"/>
        </PRICEPAIR>
        <PRICEPAIR from="B1" to="RUB">
          <PRICE price="1000/1" date="2025-01-10" source="Manual"/>
          <PRICE price="1050/1" date="2025-06-30" source="Manual"/>
        </PRICEPAIR>
      </PRICES>
      <TRANSACTIONS>
        <TRANSACTION id="T_OPEN" postdate="2025-01-02" entrydate="2025-01-02" commodity="RUB" memo="Opening">
          <SPLITS>
            <SPLIT id="S_OPEN_1" account="A_BANK" value="-60000/1" shares="-60000/1" price="1/1" action="" memo="Bank"/>
            <SPLIT id="S_OPEN_2" account="A_CASH" value="60000/1" shares="60000/1" price="1/1" action="" memo="Cash"/>
          </SPLITS>
        </TRANSACTION>
        <TRANSACTION id="T_BUY_E1" postdate="2025-01-10" entrydate="2025-01-10" commodity="RUB" memo="Buy E1">
          <SPLITS>
            <SPLIT id="S_BUY_E1_1" account="A_SEC" value="10000/1" shares="100/1" price="100/1" action="Buy" memo="Buy E1"/>
            <SPLIT id="S_BUY_E1_2" account="A_CASH" value="-10000/1" shares="-10000/1" price="1/1" action="" memo="Cash"/>
          </SPLITS>
        </TRANSACTION>
        <TRANSACTION id="T_BUY_B1" postdate="2025-01-10" entrydate="2025-01-10" commodity="RUB" memo="Buy B1">
          <SPLITS>
            <SPLIT id="S_BUY_B1_1" account="A_BOND" value="5000/1" shares="5/1" price="1000/1" action="Buy" memo="Buy B1"/>
            <SPLIT id="S_BUY_B1_2" account="A_CASH" value="-5000/1" shares="-5000/1" price="1/1" action="" memo="Cash"/>
          </SPLITS>
        </TRANSACTION>
        <TRANSACTION id="T_DEP_TRANSFER" postdate="2025-02-01" entrydate="2025-02-01" commodity="RUB" memo="Transfer to deposit">
          <SPLITS>
            <SPLIT id="S_TR_1" account="A_CASH" value="-20000/1" shares="-20000/1" price="1/1" action="" memo="Cash out"/>
            <SPLIT id="S_TR_2" account="A_DEP" value="20000/1" shares="20000/1" price="1/1" action="" memo="Deposit in"/>
          </SPLITS>
        </TRANSACTION>
        <TRANSACTION id="T_DIV" postdate="2025-03-15" entrydate="2025-03-15" commodity="RUB" memo="Dividend SECRET_MEMO_DIV_9f3c">
          <SPLITS>
            <SPLIT id="S_DIV_1" account="A_SEC" value="0/1" shares="0/1" price="1/1" action="Dividend" memo="Dividend action"/>
            <SPLIT id="S_DIV_2" account="A_CASH" value="809/1" shares="809/1" price="1/1" action="" memo="Net cash"/>
            <SPLIT id="S_DIV_3" account="A_DIV" value="-935/1" shares="0/1" price="1/1" action="" memo="Gross"/>
            <SPLIT id="S_DIV_4" account="A_TAX" value="121/1" shares="0/1" price="1/1" action="" memo="Tax"/>
            <SPLIT id="S_DIV_5" account="A_FEE" value="5/1" shares="0/1" price="1/1" action="" memo="Fee"/>
          </SPLITS>
        </TRANSACTION>
        <TRANSACTION id="T_COUPON" postdate="2025-04-15" entrydate="2025-04-15" commodity="RUB" memo="Coupon">
          <SPLITS>
            <SPLIT id="S_COUPON_1" account="A_BOND" value="0/1" shares="0/1" price="1/1" action="IntIncome" memo="Coupon action"/>
            <SPLIT id="S_COUPON_2" account="A_CASH" value="300/1" shares="300/1" price="1/1" action="" memo="Cash"/>
            <SPLIT id="S_COUPON_3" account="A_COUPON" value="-300/1" shares="0/1" price="1/1" action="" memo="Gross"/>
          </SPLITS>
        </TRANSACTION>
        <TRANSACTION id="T_DEP_INT" postdate="2025-05-01" entrydate="2025-05-01" commodity="RUB" memo="Deposit interest">
          <SPLITS>
            <SPLIT id="S_INT_1" account="A_DEP" value="870/1" shares="870/1" price="1/1" action="" memo="Net"/>
            <SPLIT id="S_INT_2" account="A_INT" value="-1000/1" shares="0/1" price="1/1" action="" memo="Gross"/>
            <SPLIT id="S_INT_3" account="A_TAX" value="130/1" shares="0/1" price="1/1" action="" memo="Tax"/>
          </SPLITS>
        </TRANSACTION>
      </TRANSACTIONS>
    </KMYMONEY>
    """
).encode("utf-8")

EMPTY_KMY = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b"<KMYMONEY>"
    b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
    b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
    b'<CURRENCIES><CURRENCY id="RUB" name="Russian Ruble" symbol="R" type="1"/></CURRENCIES>'
    b"<ACCOUNTS/>"
    b"<TRANSACTIONS/>"
    b"</KMYMONEY>"
)

ACCOUNTS_NO_TX_KMY = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b"<KMYMONEY>"
    b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
    b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
    b"<ACCOUNTS>"
    b'<ACCOUNT id="A_INV" parent="" type="7" name="Brokerage" currency="RUB" opened="2025-01-01"/>'
    b'<ACCOUNT id="A_CASH" parent="A_INV" type="1" name="Broker Cash RUB" currency="RUB" opened="2025-01-01"/>'
    b'<ACCOUNT id="A_DEP" parent="" type="2" name="Term Deposit" currency="RUB" opened="2025-01-01"/>'
    b"</ACCOUNTS>"
    b"<TRANSACTIONS/>"
    b"</KMYMONEY>"
)

CASH_ONLY_KMY = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b"<KMYMONEY>"
    b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
    b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
    b"<ACCOUNTS>"
    b'<ACCOUNT id="A_CASH" parent="" type="7" name="Brokerage" currency="RUB" opened="2025-01-01"/>'
    b'<ACCOUNT id="A_BANK" parent="" type="1" name="Checking" currency="RUB" opened="2025-01-01"/>'
    b"</ACCOUNTS>"
    b"<TRANSACTIONS>"
    b'<TRANSACTION id="T_OPEN" postdate="2025-01-02" entrydate="2025-01-02" commodity="RUB" memo="Opening">'
    b"<SPLITS>"
    b'<SPLIT id="S1" account="A_BANK" value="-1000/1" shares="-1000/1" price="1/1" action=""/>'
    b'<SPLIT id="S2" account="A_CASH" value="1000/1" shares="1000/1" price="1/1" action=""/>'
    b"</SPLITS>"
    b"</TRANSACTION>"
    b"</TRANSACTIONS>"
    b"</KMYMONEY>"
)

UNVALUED_KMY = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b"<KMYMONEY>"
    b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
    b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
    b"<ACCOUNTS>"
    b'<ACCOUNT id="A_INV" parent="" type="7" name="Brokerage" currency="RUB" opened="2025-01-01"/>'
    b'<ACCOUNT id="A_SEC" parent="A_INV" type="15" name="E1 Shares" currency="E1" opened="2025-01-01"/>'
    b'<ACCOUNT id="A_CASH" parent="A_INV" type="1" name="Broker Cash RUB" currency="RUB" opened="2025-01-01"/>'
    b"</ACCOUNTS>"
    b'<SECURITIES><SECURITY id="E1" name="Example Corp" symbol="EXMP" type="1" tradingcurrency="RUB"/></SECURITIES>'
    b'<CURRENCIES><CURRENCY id="RUB" name="Russian Ruble" symbol="R" type="1"/></CURRENCIES>'
    b"<PRICES/>"
    b"<TRANSACTIONS>"
    b'<TRANSACTION id="T_BUY" postdate="2025-01-10" entrydate="2025-01-10" commodity="RUB" memo="Buy">'
    b"<SPLITS>"
    b'<SPLIT id="S1" account="A_SEC" value="1000/1" shares="10/1" price="100/1" action="Buy"/>'
    b'<SPLIT id="S2" account="A_CASH" value="-1000/1" shares="-1000/1" price="1/1" action=""/>'
    b"</SPLITS>"
    b"</TRANSACTION>"
    b"</TRANSACTIONS>"
    b"</KMYMONEY>"
)

UNDATED_TX_KMY = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b"<KMYMONEY>"
    b'<FILEINFO><VERSION id="5.2.2"/></FILEINFO>'
    b'<KEYVALUEPAIRS><PAIR key="kmm-baseCurrency" value="RUB"/></KEYVALUEPAIRS>'
    b"<ACCOUNTS>"
    b'<ACCOUNT id="A_BANK" parent="" type="1" name="Checking" currency="RUB" opened="2025-01-01"/>'
    b'<ACCOUNT id="A_CAT" parent="" type="12" name="Income" currency="RUB" opened="2025-01-01"/>'
    b"</ACCOUNTS>"
    b"<TRANSACTIONS>"
    b'<TRANSACTION id="T_UNDATED" commodity="RUB" memo="Undated">'
    b"<SPLITS>"
    b'<SPLIT id="S1" account="A_BANK" value="100/1" shares="100/1" price="1/1" action=""/>'
    b'<SPLIT id="S2" account="A_CAT" value="-100/1" shares="0/1" price="1/1" action=""/>'
    b"</SPLITS>"
    b"</TRANSACTION>"
    b"</TRANSACTIONS>"
    b"</KMYMONEY>"
)


@pytest.fixture
def acceptance_kmy_bytes() -> bytes:
    return ACCEPTANCE_KMY


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(AppState(config_path=tmp_path / "config.json")))


def _import(client: TestClient, data: bytes, name: str = "input.kmy"):
    return client.post(
        "/api/import",
        files={"file": (name, data, "application/xml")},
    )


def _dec(value: str | None) -> Decimal:
    assert value is not None
    return Decimal(value)


def _close(left: Decimal, right: Decimal, tolerance: Decimal = TOLERANCE) -> bool:
    return abs(left - right) <= tolerance


def test_end_to_end_import_result_passive_params_privacy(
    tmp_path, acceptance_kmy_bytes
):
    before = hashlib.sha256(acceptance_kmy_bytes).hexdigest()
    config_path = tmp_path / "config.json"
    c = _client(tmp_path)

    r = _import(c, acceptance_kmy_bytes, "a.kmy")
    assert r.status_code == 200
    report = r.json()
    assert report["source_format"] == "xml"
    assert report["file_version"] == "5.2.2"
    assert report["base_currency"] == "RUB"
    assert report["data_min"] == "2025-01-02"
    assert report["data_max"] == "2025-06-30"
    assert report["counts"] == {
        "accounts": 11,
        "securities": 2,
        "currencies": 1,
        "price_pairs": 2,
        "prices": 4,
        "transactions": 7,
        "splits": 19,
    }
    assert report["action_counts"] == {
        "Buy": 2,
        "Dividend": 1,
        "IntIncome": 1,
    }
    assert report["warnings"] == []
    assert hashlib.sha256(acceptance_kmy_bytes).hexdigest() == before

    roles_response = c.put(
        "/api/accounts/roles",
        json={
            "roles": {
                "A_SEC": "portfolio",
                "A_CASH": "portfolio",
                "A_BANK": "other",
                "A_DEP": "deposit",
            }
        },
    )
    assert roles_response.status_code == 200
    accounts = {
        item["id"]: item
        for item in c.get("/api/accounts").json()["accounts"]
    }
    assert accounts["A_SEC"]["role"] == "portfolio"
    assert accounts["A_BANK"]["role"] == "other"
    assert accounts["A_DEP"]["role"] == "deposit"
    assert stat.S_IMODE(config_path.stat().st_mode) == 0o600

    res = c.get("/api/result?scope=portfolio&preset=all").json()
    assert _dec(res["components"]["dividends"]) != 0
    assert _dec(res["components"]["dividends"]) == Decimal("1235.00")
    assert _dec(res["components"]["unrealized_pnl"]) == Decimal("1250.00")
    assert _close(
        sum((_dec(v) for v in res["components"].values()), Decimal(0)),
        _dec(res["absolute_result"]),
    )
    assert _close(
        _dec(res["v_end"])
        + _dec(res["withdrawals"])
        - _dec(res["v_start"])
        - _dec(res["contributions"]),
        _dec(res["absolute_result"]),
    )

    res_dep = c.get("/api/result?scope=deposits&preset=all").json()
    res_combined = c.get("/api/result?scope=combined&preset=all").json()
    assert _dec(res_dep["components"]["deposit_interest"]) == Decimal("1000.00")
    assert _dec(res["components"]["deposit_interest"]) == Decimal("0.00")
    assert _close(
        _dec(res_combined["absolute_result"]),
        _dec(res["absolute_result"]) + _dec(res_dep["absolute_result"]),
    )
    for scope, body in (
        ("portfolio", res),
        ("deposits", res_dep),
        ("combined", res_combined),
    ):
        assert _close(
            sum((_dec(v) for v in body["components"].values()), Decimal(0)),
            _dec(body["absolute_result"]),
        )
        assert _close(
            _dec(body["v_end"])
            + _dec(body["withdrawals"])
            - _dec(body["v_start"])
            - _dec(body["contributions"]),
            _dec(body["absolute_result"]),
        )
        for component, value in body["components"].items():
            drilldown = c.get(
                "/api/result/drilldown",
                params={
                    "scope": scope,
                    "preset": "all",
                    "component": component,
                },
            )
            assert drilldown.status_code == 200, (scope, component)
            drill_body = drilldown.json()
            row_sum = sum(
                (Decimal(row["amount"]) for row in drill_body["rows"]),
                Decimal(0),
            )
            if value is None:
                assert drill_body["rows"] == []
                assert drill_body["total"] == "0.00"
            else:
                assert _close(row_sum, Decimal(value)), (scope, component)
                assert _close(Decimal(drill_body["total"]), Decimal(value))

    dividend_rows = c.get(
        "/api/result/drilldown",
        params={
            "scope": "portfolio",
            "preset": "all",
            "component": "dividends",
        },
    ).json()["rows"]
    by_operation: defaultdict[str, Decimal] = defaultdict(Decimal)
    for row in dividend_rows:
        by_operation[row["operation_type"]] += Decimal(row["amount"])
    assert _close(by_operation["Dividend"], Decimal("935.00"))
    assert _close(by_operation["IntIncome"], Decimal("300.00"))

    p = c.get("/api/passive-income?scope=portfolio").json()
    assert p["as_of"] == "2025-06-30"
    assert p["fact_window_start"] == "2024-07-01"
    assert p["forecast_window_end"] == "2026-06-30"
    facts = p["facts"]
    assert _dec(facts["trailing_gross"]) == (
        _dec(facts["dividends_gross"])
        + _dec(facts["coupons_gross"])
        + _dec(facts["deposit_interest_gross"])
    )
    assert _dec(facts["trailing_net"]) == (
        _dec(facts["trailing_gross"])
        - _dec(facts["trailing_tax"])
        - _dec(facts["trailing_fees"])
    )
    assert _dec(facts["dividends_gross"]) == Decimal("935.00")
    assert _dec(facts["coupons_gross"]) == Decimal("300.00")
    assert _dec(facts["deposit_interest_gross"]) == Decimal("0.00")
    assert facts["monthly"]
    assert all(row["status"] == "fact" for row in facts["monthly"])
    assert p["forecast"]["calendar"]
    assert all(event["status"] == "estimate" for event in p["forecast"]["calendar"])
    assert p["forecast"]["monthly"]
    assert all(
        row["status"] == "estimate" and row["net"] is None
        for row in p["forecast"]["monthly"]
    )
    assert _dec(p["forecast"]["gross_total"]) == _dec(facts["trailing_gross"])

    p_dep = c.get("/api/passive-income?scope=deposits").json()
    p_combined = c.get("/api/passive-income?scope=combined").json()
    assert _dec(p_dep["facts"]["deposit_interest_gross"]) == Decimal("1000.00")
    assert _dec(p_dep["facts"]["dividends_gross"]) == Decimal("0.00")
    assert _dec(p_combined["facts"]["trailing_gross"]) == (
        _dec(p["facts"]["trailing_gross"])
        + _dec(p_dep["facts"]["trailing_gross"])
    )
    for scope, report_body in (
        ("portfolio", p),
        ("deposits", p_dep),
        ("combined", p_combined),
    ):
        reconcile = c.get(
            "/api/passive-income/drilldown",
            params={
                "scope": scope,
                "start": report_body["fact_window_start"],
                "end": report_body["as_of"],
            },
        )
        assert reconcile.status_code == 200
        assert _close(
            Decimal(reconcile.json()["total"]),
            _dec(report_body["facts"]["trailing_gross"]),
        )
        for kind, field in (
            ("dividend", "dividends_gross"),
            ("coupon", "coupons_gross"),
            ("deposit_interest", "deposit_interest_gross"),
        ):
            kind_body = c.get(
                "/api/passive-income/drilldown",
                params={
                    "scope": scope,
                    "start": report_body["fact_window_start"],
                    "end": report_body["as_of"],
                    "kind": kind,
                },
            )
            assert kind_body.status_code == 200
            assert _close(
                Decimal(kind_body.json()["total"]),
                _dec(report_body["facts"][field]),
            )

    res_dep_before = c.get("/api/result?scope=deposits&preset=all").json()
    res_combined_before = c.get(
        "/api/result?scope=combined&preset=all"
    ).json()
    pass_before = c.get("/api/passive-income?scope=deposits").json()
    pass_combined_before = c.get(
        "/api/passive-income?scope=combined"
    ).json()
    assert pass_before["forecast"]["gross_total"] == "0.00"
    assert pass_before["forecast"]["calendar"] == []
    deposit_item_before = next(
        item for item in pass_before["items"] if item["entity_id"] == "A_DEP"
    )
    assert deposit_item_before["status"] == "no_params"

    saved = c.put(
        "/api/deposits/A_DEP",
        json={
            "rate_annual": "20",
            "start_date": "2025-01-01",
            "end_date": "2027-01-01",
            "frequency": "quarterly",
            "capitalization": True,
            "note": "test",
        },
    )
    assert saved.status_code == 200
    assert saved.json()["status"] == "ok"

    res_dep_after = c.get("/api/result?scope=deposits&preset=all").json()
    res_combined_after = c.get(
        "/api/result?scope=combined&preset=all"
    ).json()
    pass_after = c.get("/api/passive-income?scope=deposits").json()
    pass_combined_after = c.get(
        "/api/passive-income?scope=combined"
    ).json()
    assert res_dep_after["absolute_result"] == res_dep_before["absolute_result"]
    assert res_dep_after["components"] == res_dep_before["components"]
    assert res_combined_after["absolute_result"] == res_combined_before["absolute_result"]
    assert pass_after["facts"] == pass_before["facts"]
    assert pass_combined_after["facts"] == pass_combined_before["facts"]
    assert pass_after["forecast"]["gross_total"] != pass_before["forecast"]["gross_total"]
    assert _dec(pass_after["forecast"]["gross_total"]) > 0
    assert pass_after["forecast"]["calendar"]
    assert all(
        event["status"] == "estimate"
        and event["kind"] == "deposit_interest"
        and event["source"] == "params"
        for event in pass_after["forecast"]["calendar"]
    )
    deposit_item_after = next(
        item for item in pass_after["items"] if item["entity_id"] == "A_DEP"
    )
    assert deposit_item_after["status"] == "ok"
    assert deposit_item_after["forecast_12m_gross"] == pass_after["forecast"]["gross_total"]

    config_text = config_path.read_text(encoding="utf-8")
    config = json.loads(config_text)
    assert set(config) <= {"version", "roles", "deposits", "settings"}
    assert config["roles"]["A_DEP"] == "deposit"
    assert config["roles"]["A_BANK"] == "other"
    assert config["deposits"]["A_DEP"]["rate_annual"] == "20"
    assert set(config["deposits"]["A_DEP"]) == {
        "rate_annual",
        "start_date",
        "end_date",
        "frequency",
        "capitalization",
        "note",
    }
    for forbidden in (
        "SECRET_MEMO_DIV_9f3c",
        "Example Corp",
        "Example Bond",
        "935",
        "1235",
        "2025-06-30",
    ):
        assert forbidden not in config_text
    assert stat.S_IMODE(config_path.stat().st_mode) == 0o600
    assert list(tmp_path.glob("*")) == [config_path]
    assert hashlib.sha256(acceptance_kmy_bytes).hexdigest() == before

    assert c.post("/api/session/clear").status_code == 200
    assert c.get("/api/result?scope=portfolio&preset=all").status_code == 409
    assert c.get("/api/passive-income?scope=portfolio").status_code == 409
    assert config_path.exists()
    assert list(tmp_path.glob("*")) == [config_path]

    assert _import(c, acceptance_kmy_bytes, "a.kmy").status_code == 200
    restored_accounts = {
        item["id"]: item["role"]
        for item in c.get("/api/accounts").json()["accounts"]
    }
    assert restored_accounts["A_DEP"] == "deposit"
    assert restored_accounts["A_BANK"] == "other"
    restored_dep = next(
        item
        for item in c.get("/api/deposits").json()["items"]
        if item["account_id"] == "A_DEP"
    )
    assert restored_dep["params"]["rate_annual"] == "20"
    assert restored_dep["status"] == "ok"

    assert c.delete("/api/config").status_code == 200
    assert not config_path.exists()
    assert list(tmp_path.glob("*")) == []
    assert c.get("/api/result?scope=portfolio&preset=all").status_code == 200


def test_combined_result_equals_portfolio_plus_deposits_and_fact_separation(
    tmp_path, acceptance_kmy_bytes
):
    c = _client(tmp_path)
    assert _import(c, acceptance_kmy_bytes).status_code == 200
    assert (
        c.put(
            "/api/accounts/roles",
            json={
                "roles": {
                    "A_SEC": "portfolio",
                    "A_CASH": "portfolio",
                    "A_BANK": "other",
                    "A_DEP": "deposit",
                }
            },
        ).status_code
        == 200
    )

    portfolio = c.get("/api/result?scope=portfolio&preset=all").json()
    deposits = c.get("/api/result?scope=deposits&preset=all").json()
    combined = c.get("/api/result?scope=combined&preset=all").json()
    assert _close(
        _dec(combined["absolute_result"]),
        _dec(portfolio["absolute_result"]) + _dec(deposits["absolute_result"]),
    )
    assert _dec(combined["components"]["dividends"]) == _dec(
        portfolio["components"]["dividends"]
    )
    assert _dec(combined["components"]["deposit_interest"]) == _dec(
        deposits["components"]["deposit_interest"]
    )
    # Internal portfolio -> deposit transfer is excluded from combined flows.
    assert _dec(combined["contributions"]) == _dec(portfolio["contributions"])
    assert _dec(combined["withdrawals"]) == Decimal("0.00")
    assert _dec(portfolio["withdrawals"]) == Decimal("20000.00")
    assert _dec(deposits["contributions"]) == Decimal("20000.00")

    passive = c.get("/api/passive-income?scope=combined").json()
    assert _dec(passive["facts"]["deposit_interest_gross"]) == Decimal("1000.00")
    assert _dec(passive["facts"]["dividends_gross"]) == Decimal("935.00")
    assert _dec(passive["facts"]["coupons_gross"]) == Decimal("300.00")
    # Forecast (estimates) never changes the factual result totals.
    result_dividends = _dec(portfolio["components"]["dividends"])
    assert _dec(passive["facts"]["dividends_gross"]) + _dec(
        passive["facts"]["coupons_gross"]
    ) == result_dividends
    assert all(event["status"] == "estimate" for event in passive["forecast"]["calendar"])


def test_import_check_script_prints_safe_summary_and_writes_nothing(
    tmp_path, acceptance_kmy_bytes
):
    script = REPO_ROOT / "scripts" / "import_check.py"
    assert script.is_file()
    input_path = tmp_path / "input.kmy"
    input_path.write_bytes(acceptance_kmy_bytes)
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT)

    result = subprocess.run(
        [sys.executable, str(script), str(input_path)],
        cwd=work_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    output = result.stdout
    assert "format: xml" in output
    assert "base_currency: RUB" in output
    assert "period: 2025-01-02 .. 2025-06-30" in output
    assert "transactions: 7" in output
    assert "splits: 19" in output
    assert "Buy: 2" in output
    assert "A_SEC: portfolio" in output
    assert "A_BANK: other" in output
    assert "A_DEP: deposit" in output
    assert "dividends: 1235.00" in output
    assert "absolute_result: 2359.00" in output
    assert "SECRET_MEMO_DIV_9f3c" not in output
    assert list(work_dir.iterdir()) == []
    assert {path.name for path in tmp_path.iterdir()} == {"input.kmy", "work"}

    bad_path = tmp_path / "bad.kmy"
    bad_path.write_bytes(b"<NOTKMYMONEY>SECRET_BAD_BODY</NOTKMYMONEY>")
    bad = subprocess.run(
        [sys.executable, str(script), str(bad_path)],
        cwd=work_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert bad.returncode != 0
    assert "SECRET_BAD_BODY" not in bad.stdout + bad.stderr
    assert "Traceback" not in bad.stderr
    assert list(work_dir.iterdir()) == []


def test_compose_app_healthcheck_uses_python_urllib():
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    app_block = compose.split("  app:", 1)[1]
    assert "healthcheck:" in app_block
    assert "urllib" in app_block
    assert "/api/status" in app_block


def test_empty_file_import_reports_and_endpoints_do_not_crash(tmp_path):
    c = _client(tmp_path)
    r = _import(c, EMPTY_KMY, "empty.kmy")
    assert r.status_code == 200
    report = r.json()
    assert report["base_currency"] == "RUB"
    assert report["data_min"] is None
    assert report["data_max"] is None
    assert report["counts"]["transactions"] == 0
    assert any("No transactions" in warning for warning in report["warnings"])
    assert any(
        "No dated transactions or prices" in warning
        for warning in report["warnings"]
    )

    status = c.get("/api/status").json()
    assert status["loaded"] is True
    assert status["data_min"] is None
    assert status["data_max"] is None
    assert c.get("/api/accounts").json()["accounts"] == []
    assert c.get("/api/deposits").json()["items"] == []

    for scope in ("portfolio", "deposits", "combined"):
        result_response = c.get(
            "/api/result", params={"scope": scope, "preset": "all"}
        )
        assert result_response.status_code == 200
        result = result_response.json()
        assert result["positions"] == []
        assert result["absolute_result"] == "0.00"
        assert all(value == "0.00" for value in result["components"].values())
        assert result["warnings"]
        for component in ("dividends", "unexplained", "taxes"):
            drill = c.get(
                "/api/result/drilldown",
                params={
                    "scope": scope,
                    "preset": "all",
                    "component": component,
                },
            )
            assert drill.status_code == 200
            assert drill.json()["total"] == "0.00"

        passive_response = c.get(
            "/api/passive-income", params={"scope": scope}
        )
        assert passive_response.status_code == 200
        passive = passive_response.json()
        assert passive["items"] == []
        assert passive["facts"]["trailing_gross"] == "0.00"
        assert passive["facts"]["monthly"] == []
        assert passive["forecast"]["gross_total"] == "0.00"
        assert passive["forecast"]["calendar"] == []
        assert passive["warnings"]


def test_file_without_transactions_or_dated_records_is_valid(tmp_path):
    c = _client(tmp_path)
    r = _import(c, ACCOUNTS_NO_TX_KMY, "no_tx.kmy")
    assert r.status_code == 200
    report = r.json()
    assert report["counts"]["transactions"] == 0
    assert report["counts"]["accounts"] == 3
    assert report["data_min"] is None and report["data_max"] is None
    assert any("No transactions" in warning for warning in report["warnings"])
    assert any(
        "No dated transactions or prices" in warning
        for warning in report["warnings"]
    )

    for scope in ("portfolio", "deposits", "combined"):
        result = c.get("/api/result", params={"scope": scope, "preset": "all"})
        assert result.status_code == 200
        assert result.json()["positions"] == []
        assert result.json()["absolute_result"] == "0.00"
        passive = c.get("/api/passive-income", params={"scope": scope})
        assert passive.status_code == 200
        assert passive.json()["items"] == []
        assert passive.json()["facts"]["trailing_gross"] == "0.00"
        assert passive.json()["warnings"]

    deposits = c.get("/api/deposits")
    assert deposits.status_code == 200
    items = deposits.json()["items"]
    assert [item["account_id"] for item in items] == ["A_DEP"]
    assert items[0]["params"] is None
    assert items[0]["status"] == "no_params"


def test_file_without_deposits_or_dividends_returns_zero_income(tmp_path):
    c = _client(tmp_path)
    r = _import(c, CASH_ONLY_KMY, "cash_only.kmy")
    assert r.status_code == 200

    result = c.get("/api/result?scope=portfolio&preset=all").json()
    assert result["positions"]
    assert result["absolute_result"] == "0.00"
    assert all(value == "0.00" for value in result["components"].values())

    passive = c.get("/api/passive-income?scope=portfolio").json()
    assert passive["items"] == []
    assert passive["facts"]["trailing_gross"] == "0.00"
    assert passive["forecast"]["gross_total"] == "0.00"
    assert passive["forecast"]["calendar"] == []


def test_unvalued_security_returns_null_valuation_without_crashing(tmp_path):
    c = _client(tmp_path)
    r = _import(c, UNVALUED_KMY, "unvalued.kmy")
    assert r.status_code == 200

    result_response = c.get("/api/result?scope=portfolio&preset=all")
    assert result_response.status_code == 200
    result = result_response.json()
    assert result["v_end"] is None
    assert result["absolute_result"] is None
    assert result["components"]["unexplained"] is None
    assert any(
        "price" in warning.lower() or "unvalued" in warning.lower()
        for warning in result["warnings"]
    )
    drill = c.get(
        "/api/result/drilldown",
        params={"scope": "portfolio", "preset": "all", "component": "unexplained"},
    )
    assert drill.status_code == 200
    assert drill.json()["rows"] == []

    passive = c.get("/api/passive-income?scope=portfolio")
    assert passive.status_code == 200
    assert passive.json()["items"]
    assert passive.json()["warnings"]


def test_undated_transactions_return_warnings_not_errors(tmp_path):
    c = _client(tmp_path)
    r = _import(c, UNDATED_TX_KMY, "undated.kmy")
    assert r.status_code == 200
    report = r.json()
    assert report["counts"]["transactions"] == 1
    assert report["data_min"] is None and report["data_max"] is None
    assert any(
        "No dated transactions or prices" in warning
        for warning in report["warnings"]
    )

    result_response = c.get("/api/result?scope=portfolio&preset=all")
    assert result_response.status_code == 200
    result = result_response.json()
    assert result["warnings"]
    assert any(
        "post date" in warning.lower() or "no dated" in warning.lower()
        for warning in result["warnings"]
    )
    passive = c.get("/api/passive-income?scope=portfolio")
    assert passive.status_code == 200
    assert passive.json()["warnings"]
