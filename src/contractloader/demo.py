"""A made-up migration: some rows are wrong, and the connection drops once."""

import random
from datetime import date, timedelta
from decimal import Decimal

from .build import build_contracts
from .ledger import CREATED, Ledger
from .load import load, waiting
from .terms import MONTHS, add_months

PRODUCTS = {
    "Platform": ["p1"],
    "Extra users": ["p2"],
    "Training": ["p3"],
    "Support": ["p4", "p5"],  # two products share a name, so it can't be matched safely
}


class FakeHubSpot:
    """Works out totals from the request alone, the way HubSpot would."""

    def __init__(self, drop_on=None):
        self.contracts, self.totals, self.drop_on = {}, {}, drop_on

    def create_contract(self, body):
        new_id = str(9000 + len(self.contracts))
        lines = []
        for li in body["lineItems"]:
            total = Decimal(li["pricing"]["prices"][0]["price"]) * Decimal(str(li["quantity"]))
            if "recurringBillingPeriod" in li:
                months = int(li["recurringBillingPeriod"][1:-1])
                total *= months // MONTHS[li["recurringBillingFrequency"].lower()]
            lines.append({"tcv": float(total)})
        self.contracts[new_id] = body
        self.totals[new_id] = sum(Decimal(str(li["tcv"])) for li in lines)
        if len(self.contracts) == self.drop_on:
            raise TimeoutError("the connection dropped")
        return {"id": new_id, "status": "ACTIVE", "lineItems": lines}


def make_rows(count=60, seed=4):
    rng, rows = random.Random(seed), []

    def add(n, product, quantity, price, frequency, start, end, total):
        rows.append(
            {
                "contract_key": f"C-{n:03}",
                "customer": f"Example Clinic {n}",
                "billing_email": f"billing{n}@example.com",
                "currency": "USD",
                "product": product,
                "quantity": str(quantity),
                "unit_price": str(price),
                "frequency": frequency,
                "start_date": start.isoformat(),
                "end_date": end.isoformat() if end else "",
                "total": str(total),
                "row": len(rows) + 2,
            }
        )

    for n in range(1, count + 1):
        start = date(2026, rng.randint(1, 12), rng.randint(1, 28))
        frequency = rng.choice(list(MONTHS))
        periods, price = rng.randint(1, 3), Decimal(rng.randint(200, 900)) + Decimal("0.50")
        end = add_months(start, periods * MONTHS[frequency]) - timedelta(days=1)
        total = price * periods
        if n % 5 == 0:  # the term runs a few days past the last full period
            end += timedelta(days=9)
            total += Decimal("41.37")
        add(n, "Platform", 1, price, frequency, start, end, total)
        add(n, "Training", 2, Decimal(150), "one_time", start, None, Decimal(300))
    rows[20]["total"] = "1.00"  # a total that doesn't match the price and term
    rows[41]["product"] = "Support"
    rows[62]["end_date"] = "31/12/2026"
    return rows


def run():
    rows = make_rows()
    emails = {r["billing_email"] for r in rows} - {"billing44@example.com"}
    contracts = build_contracts(rows, {e: f"id-{e}" for e in emails}, PRODUCTS, billing=False)
    ledger, hubspot = Ledger(":memory:"), FakeHubSpot(drop_on=30)
    held = [c for c in contracts if c.problems]
    print(f"Made-up data: {len(contracts)} contracts, {len(rows)} lines.\n")
    print(f"1. Check. {len(contracts) - len(held)} ready, {len(held)} held back:")
    for c in held:
        print(f"     {c.key}  {'; '.join(c.problems)}")

    first = load(hubspot, contracts, ledger, 1)
    print(f"\n2. Create one. Total {first.created[0][2]:.2f}, matches the sheet.")
    second = load(hubspot, contracts, ledger, 100)
    print(f"\n3. Create the rest. {len(second.created)} created, then it stopped:")
    print(f"     {second.stopped}")
    blocked = load(hubspot, contracts, ledger, 100)
    print(f"\n4. Run again. {len(blocked.created)} created. It won't guess:")
    print(f"     {blocked.stopped}")

    key = second.stopped.split()[0]
    made = next(
        i
        for i, b in hubspot.contracts.items()
        if b["customProperties"]["source_contract_key"] == key
    )
    expected = next(c.expected_total for c in contracts if c.key == key)
    ledger.save(key, CREATED, made, expected, hubspot.totals[made])
    third = load(hubspot, contracts, ledger, 100)
    print(f"\n5. A person confirms it exists. {len(third.created)} more created.")

    keys = [b["customProperties"]["source_contract_key"] for b in hubspot.contracts.values()]
    sheet = sum(c.expected_total for c in contracts if not c.problems)
    loaded = sum(Decimal(r[4]) for r in ledger.rows())
    print(f"\nCreated twice: {len(keys) - len(set(keys))}. Left to do: ", end="")
    print(f"{len(waiting(contracts, ledger))}.")
    print(f"Sheet total {sheet:.2f}. HubSpot total {loaded:.2f}. Difference {sheet - loaded:.2f}.")
    return contracts, hubspot, ledger
