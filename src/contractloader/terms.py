"""Splits a contract term into whole billing periods and whatever is left at the end."""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

MONTHS = {"monthly": 1, "quarterly": 3, "annually": 12}


def add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class Term:
    payments: int  # whole billing periods
    months: int  # how long those cover
    part_period_from: date | None  # set when the term ends partway through a period


def split_term(start: date, end: date, frequency: str) -> Term:
    """`end` is the last day covered, so 1 January to 31 December is one full year."""
    size = MONTHS[frequency]
    after = end + timedelta(days=1)
    payments = 0
    # Always counted from the start date. Stepping month by month would drift from
    # the 31st to the 28th and never come back.
    while add_months(start, (payments + 1) * size) <= after:
        payments += 1
    reached = add_months(start, payments * size)
    return Term(payments, payments * size, reached if reached < after else None)
