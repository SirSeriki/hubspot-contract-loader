"""Reads the spreadsheet, finds every problem, and builds what will be sent to HubSpot."""

import csv
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from .terms import MONTHS, split_term

ONE_TIME = "one_time"
COLUMNS = [
    "contract_key",
    "customer",
    "billing_email",
    "currency",
    "product",
    "quantity",
    "unit_price",  # per billing period, after any discount
    "frequency",
    "start_date",
    "end_date",  # last day covered; leave empty for one-time charges
    "total",  # what the customer agreed to pay for this line over the whole term
]
SAME_ON_EVERY_LINE = ["customer", "billing_email", "currency"]


@dataclass
class Contract:
    key: str
    customer: str
    billing_email: str
    expected_total: Decimal = Decimal(0)
    body: dict = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def read_rows(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"The file needs these columns: {', '.join(missing)}")
        rows = []
        for number, raw in enumerate(reader, start=2):
            row = {c: (raw[c] or "").strip() for c in COLUMNS}
            rows.append({**row, "row": number})
        return rows


def build_contracts(rows, contacts: dict[str, str], products: dict[str, list[str]], billing: bool):
    """`contacts` maps email to HubSpot ID. `products` maps a name to every ID that has it."""
    groups = defaultdict(list)
    for row in rows:
        groups[row["contract_key"]].append(row)
    return [_build(key, group, contacts, products, billing) for key, group in groups.items()]


def _build(key, rows, contacts, products, billing) -> Contract:
    first = rows[0]
    contract = Contract(key, first["customer"], first["billing_email"].lower())
    if not key:
        contract.problems.append(f"row {first['row']}: contract_key is empty")
    for column in SAME_ON_EVERY_LINE:
        if not first[column]:
            contract.problems.append(f"row {first['row']}: {column} is empty")
        if len({r[column].lower() for r in rows}) > 1:
            contract.problems.append(f"{column} is not the same on every line")
    contact = contacts.get(contract.billing_email)
    if contract.billing_email and not contact:
        contract.problems.append(f"no HubSpot contact for {contract.billing_email}")

    lines, starts = [], []
    for row in rows:
        try:
            line_items, start, total = _lines(row, products)
        except ValueError as err:
            contract.problems.append(f"row {row['row']}: {err}")
            continue
        lines += line_items
        starts.append(start)
        contract.expected_total += total

    if not contract.problems:
        effective = min(starts)
        contract.body = {
            "name": f"{contract.customer} - {effective.isoformat()}",
            "currencyCode": first["currency"].upper(),
            "contractEffectiveDate": effective.isoformat(),
            "billingContactId": contact,
            "hubspotBillingEnabled": billing,
            "paymentEnabled": False,
            "customProperties": {"source_contract_key": key},
            "lineItems": lines,
        }
    return contract


def _lines(row, products) -> tuple[list[dict], date, Decimal]:
    ids = products.get(row["product"], [])
    if len(ids) != 1:
        found = "no HubSpot product is" if not ids else f"{len(ids)} HubSpot products are"
        raise ValueError(f"{found} called {row['product']!r}")
    quantity, price = _number(row, "quantity"), _number(row, "unit_price")
    total, start = _number(row, "total"), _day(row, "start_date")
    if quantity <= 0:
        raise ValueError("quantity must be above zero")
    currency = row["currency"].upper()
    per_period = quantity * price

    def item(price_each, count, starts, **extra):
        return {
            "quantity": int(count) if count == int(count) else float(count),
            "pricing": {
                "pricingModel": "FLAT",
                "prices": [{"currencyCode": currency, "price": str(price_each)}],
            },
            "recurringBillingStartDate": starts.isoformat(),
            **extra,
        }

    product = {"mode": "FROM_PRODUCT", "productId": ids[0]}
    if row["frequency"] == ONE_TIME:
        _must_match(per_period, total)
        return [item(price, quantity, start, **product)], start, total
    if row["frequency"] not in MONTHS:
        raise ValueError(f"frequency must be one of {', '.join([*MONTHS, ONE_TIME])}")

    end = _day(row, "end_date")
    if end < start:
        raise ValueError("end_date is before start_date")
    term = split_term(start, end, row["frequency"])
    recurring = per_period * term.payments
    lines = []
    if term.payments:
        repeat = {
            "recurringBillingFrequency": row["frequency"].upper(),
            "recurringBillingTerms": "FIXED",
            "recurringBillingPeriod": f"P{term.months}M",
        }
        lines.append(item(price, quantity, start, **product, **repeat))
    if term.part_period_from is None:
        _must_match(recurring, total)
        return lines, start, total

    # A part period goes in as a single charge for exactly what was agreed. A leftover
    # bigger than a full period means the sheet is wrong.
    leftover = total - recurring
    if not 0 <= leftover < per_period and not leftover == per_period == 0:
        raise ValueError(
            f"{term.payments} full periods come to {recurring}, which leaves {leftover} "
            f"for a part period worth less than {per_period}"
        )
    if leftover:
        name = f"{row['product']}: part period to {end.isoformat()}"
        lines.append(item(leftover, Decimal(1), term.part_period_from, mode="CUSTOM", name=name))
    if not lines:
        raise ValueError("nothing to bill")
    return lines, start, total


def _must_match(calculated: Decimal, total: Decimal) -> None:
    if calculated != total:
        raise ValueError(f"the line works out at {calculated}, but the sheet says {total}")


def _number(row, column) -> Decimal:
    try:
        value = Decimal(row[column])
    except InvalidOperation:
        raise ValueError(f"{column} is not a number: {row[column]!r}") from None
    if not value.is_finite() or value < 0:
        raise ValueError(f"{column} can't be {row[column]}")
    return value


def _day(row, column) -> date:
    try:
        return date.fromisoformat(row[column])
    except ValueError:
        raise ValueError(f"{column} must look like 2027-01-31, not {row[column]!r}") from None
