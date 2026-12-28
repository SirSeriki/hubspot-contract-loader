import csv
from datetime import date
from decimal import Decimal

import pytest

from contractloader import cli, demo
from contractloader import hubspot as hubspot_module
from contractloader.build import COLUMNS, build_contracts
from contractloader.http import ApiError
from contractloader.ledger import CREATED, UNSURE, Ledger
from contractloader.load import load
from contractloader.terms import Term, split_term

D = date.fromisoformat


@pytest.mark.parametrize(
    ("start", "end", "frequency", "expected"),
    [
        ("2026-01-01", "2026-12-31", "annually", Term(1, 12, None)),
        ("2026-01-01", "2026-12-31", "monthly", Term(12, 12, None)),
        ("2026-01-31", "2026-04-28", "monthly", Term(2, 2, D("2026-03-31"))),
        ("2026-01-31", "2026-04-29", "monthly", Term(3, 3, None)),
        ("2026-01-31", "2026-04-30", "monthly", Term(3, 3, D("2026-04-30"))),
        ("2024-02-29", "2025-02-27", "annually", Term(1, 12, None)),
        ("2026-01-01", "2027-01-10", "annually", Term(1, 12, D("2027-01-01"))),
        ("2026-01-01", "2026-01-10", "monthly", Term(0, 0, D("2026-01-01"))),
        ("2026-01-01", "2026-08-31", "quarterly", Term(2, 6, D("2026-07-01"))),
    ],
)
def test_split_term(start, end, frequency, expected):
    assert split_term(D(start), D(end), frequency) == expected


def row(**changes):
    base = {
        "contract_key": "C1",
        "customer": "Example Clinic",
        "billing_email": "a@example.com",
        "currency": "usd",
        "product": "Platform",
        "quantity": "2",
        "unit_price": "100.10",
        "frequency": "annually",
        "start_date": "2026-01-01",
        "end_date": "2027-12-31",
        "total": "400.40",
        "row": 2,
    }
    return {**base, **changes}


def build(*rows):
    return build_contracts(rows, {"a@example.com": "77"}, demo.PRODUCTS, billing=False)[0]


def test_payload():
    body = build(row()).body
    assert body["billingContactId"] == "77" and body["hubspotBillingEnabled"] is False
    assert body["customProperties"] == {"source_contract_key": "C1"}
    assert body["lineItems"] == [
        {
            "mode": "FROM_PRODUCT",
            "productId": "p1",
            "quantity": 2,
            "pricing": {
                "pricingModel": "FLAT",
                "prices": [{"currencyCode": "USD", "price": "100.10"}],
            },
            "recurringBillingStartDate": "2026-01-01",
            "recurringBillingFrequency": "ANNUALLY",
            "recurringBillingTerms": "FIXED",
            "recurringBillingPeriod": "P24M",
        }
    ]


def test_part_period_becomes_one_charge_for_the_exact_remainder():
    lines = build(row(end_date="2028-01-10", total="405.88")).body["lineItems"]
    assert lines[0]["recurringBillingPeriod"] == "P24M"
    assert lines[1]["pricing"]["prices"][0]["price"] == "5.48"
    assert lines[1]["recurringBillingStartDate"] == "2028-01-01"
    assert "recurringBillingFrequency" not in lines[1]


def test_effective_date_is_the_earliest_line():
    later = row(start_date="2027-01-01", total="200.20", row=3)
    assert build(later, row()).body["contractEffectiveDate"] == "2026-01-01"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"total": "400.41"}, "works out at"),
        ({"end_date": "2028-01-10", "total": "900"}, "leaves"),
        ({"end_date": "2028-01-10", "total": "399"}, "leaves"),
        ({"product": "Support"}, "2 HubSpot products"),
        ({"product": "Nope"}, "no HubSpot product"),
        ({"frequency": "weekly"}, "frequency must be"),
        ({"end_date": "2025-01-01"}, "before start_date"),
        ({"start_date": "01/02/2026"}, "must look like"),
        ({"quantity": "0"}, "above zero"),
        ({"unit_price": "NaN"}, "can't be"),
        ({"unit_price": "ten"}, "not a number"),
        ({"billing_email": "x@example.com"}, "no HubSpot contact"),
        ({"contract_key": ""}, "contract_key is empty"),
    ],
)
def test_problems_hold_the_contract_back(change, message):
    contract = build(row(**change))
    assert message in "; ".join(contract.problems) and contract.body == {}


def test_one_bad_line_holds_the_whole_contract():
    contract = build(row(), row(total="1", row=3))
    assert contract.body == {} and len(contract.problems) == 1


def test_lines_that_disagree_on_currency():
    assert "currency is not the same" in build(row(), row(currency="eur", row=3)).problems[0]


class Api:
    def __init__(self, error=None, tcv=400.4):
        self.error, self.tcv, self.calls = error, tcv, 0

    def create_contract(self, _body):
        self.calls += 1
        if self.error:
            raise self.error
        return {"id": "1", "lineItems": [{"tcv": self.tcv}]}


@pytest.mark.parametrize("error", [ApiError(500, "x"), TimeoutError("x")])
def test_unclear_failure_is_never_retried(error):
    api, ledger = Api(error), Ledger(":memory:")
    assert "may or may not exist" in load(api, [build(row())], ledger, 5).stopped
    assert ledger.states() == {"C1": UNSURE}
    load(api, [build(row())], ledger, 5)
    assert api.calls == 1


def test_clear_refusal_can_be_tried_again():
    api, ledger = Api(ApiError(400, "bad")), Ledger(":memory:")
    assert load(api, [build(row())], ledger, 5).refused[0][0] == "C1"
    api.error = None
    assert len(load(api, [build(row())], ledger, 5).created) == 1


def test_wrong_total_stops_the_run():
    api, ledger = Api(tcv=400.39), Ledger(":memory:")
    contracts = [build(row()), build(row(contract_key="C2"))]
    assert "came out at 400.39" in load(api, contracts, ledger, 5).stopped
    assert api.calls == 1 and ledger.states() == {"C1": CREATED}


def test_demo_has_no_duplicates_and_totals_match():
    contracts, hubspot, ledger = demo.run()
    ready = [c for c in contracts if not c.problems]
    assert len(contracts) - len(ready) == 4
    assert len(hubspot.contracts) == len(ready) == len(ledger.rows())
    assert sum(Decimal(r[4]) for r in ledger.rows()) == sum(c.expected_total for c in ready)


def test_command_line(tmp_path, monkeypatch, capsys):
    path, db = tmp_path / "c.csv", str(tmp_path / "l.db")
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerow(row())
    asked = []

    def fake(method, url, headers, body=None, **options):
        asked.append((url, options))
        if "contacts" in url:
            return {"results": [{"id": "77", "properties": {"email": "A@example.com"}}]}
        if "products" in url:
            record = {"id": "p1", "properties": {"name": "Platform"}}
            more = {"paging": {"next": {"after": "2"}}, "results": [record]}
            return {"results": []} if "after" in url else more
        return {"id": "5", "lineItems": [{"tcv": 400.4}]}

    monkeypatch.setattr(hubspot_module, "request", fake)
    monkeypatch.setenv("HUBSPOT_TOKEN", "t")
    base = ["--ledger", db, "load", str(path), "--hubspot-billing", "off"]
    cli.main(base)
    assert not any("commerce" in url for url, _ in asked)
    cli.main([*base, "--create", "1"])
    cli.main([*base, "--create", "1"])
    creates = [options for url, options in asked if "commerce" in url]
    assert creates == [{"repeatable": False}]
    cli.main(["--ledger", db, "report"])
    assert "C1  created  5  sheet 400.40  HubSpot 400.4" in capsys.readouterr().out
