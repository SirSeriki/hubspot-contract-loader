import argparse
import os
import sys

from . import demo
from .build import build_contracts, read_rows
from .http import ApiError
from .hubspot import HubSpot
from .ledger import CREATED, Ledger
from .load import load, waiting


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="contractloader", description="Move contracts into HubSpot."
    )
    parser.add_argument("--ledger", default="ledger.db")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="a full migration on made-up data, offline")
    run = sub.add_parser("load", help="check the sheet; add --create to create contracts")
    run.add_argument("csv_file")
    run.add_argument(
        "--hubspot-billing",
        choices=["on", "off"],
        required=True,
        help="should HubSpot bill these customers? It can't be changed after a contract is made",
    )
    run.add_argument("--create", type=int, default=0, metavar="N", help="create at most N")
    sub.add_parser("report", help="list what was created, with both totals")
    fix = sub.add_parser("resolve", help="settle a contract after an unclear failure")
    fix.add_argument("contract_key")
    answer = fix.add_mutually_exclusive_group(required=True)
    answer.add_argument("--exists", metavar="HUBSPOT_ID")
    answer.add_argument("--not-created", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "demo":
        demo.run()
        return
    ledger = Ledger(args.ledger)
    if args.command == "report":
        for key, state, hubspot_id, expected, actual in ledger.rows():
            print(f"{key}  {state}  {hubspot_id}  sheet {expected}  HubSpot {actual or '?'}")
        return
    if args.command == "resolve":
        if ledger.states().get(args.contract_key) != "unsure":
            sys.exit(f"{args.contract_key} isn't waiting to be resolved.")
        if args.not_created:
            ledger.forget(args.contract_key)
        else:
            expected = next(r[3] for r in ledger.rows() if r[0] == args.contract_key)
            ledger.save(args.contract_key, CREATED, args.exists, expected)
        return

    token = os.environ.get("HUBSPOT_TOKEN", "").strip()
    if not token:
        sys.exit("Set HUBSPOT_TOKEN first. See .env.example.")
    hubspot = HubSpot(token)
    try:
        rows = read_rows(args.csv_file)
        emails = sorted({r["billing_email"].lower() for r in rows if r["billing_email"]})
        billing = args.hubspot_billing == "on"
        contracts = build_contracts(rows, hubspot.contacts(emails), hubspot.products(), billing)
    except (ApiError, ValueError) as err:
        sys.exit(f"Stopped: {err}")
    for c in contracts:
        if c.problems:
            print(f"Held back {c.key}: {'; '.join(c.problems)}")
    print(f"{len(waiting(contracts, ledger))} ready to create.")
    if not args.create:
        print("Nothing was created. Start with --create 1, and look at it in HubSpot.")
        return
    result = load(hubspot, contracts, ledger, args.create)
    for key, hubspot_id, total in result.created:
        print(f"Created {key} as {hubspot_id}, total {total}")
    for key, reason in result.refused:
        print(f"HubSpot refused {key}: {reason}")
    if result.stopped:
        sys.exit(f"Stopped: {result.stopped}")


if __name__ == "__main__":
    main()
