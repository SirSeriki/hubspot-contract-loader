# HubSpot contract loader

Moving contracts into HubSpot is less forgiving than moving contacts. A contract made twice can bill a customer twice, and some of its details can't be changed once it exists. This loads contracts from a spreadsheet, and proves every total matches.

## See it run

No account needed. It moves 60 made-up contracts, with four mistakes in the sheet and one dropped connection.

    pip install -e ".[dev]"
    contractloader demo

    1. Check. 56 ready, 4 held back
    2. Create one. Total 2116.50, matches the sheet.
    3. Create the rest. 28 created, then it stopped:
         C-033 may or may not exist: the connection dropped
    4. Run again. 0 created. It won't guess
    5. A person confirms it exists. 26 more created.

    Created twice: 0. Left to do: 0.
    Sheet total 72809.94. HubSpot total 72809.94. Difference 0.00.

## The choices that matter

| Problem | What this does |
| --- | --- |
| The connection drops mid-create | Marks the contract as unsure and stops. It never tries again until a person has looked |
| One line of a contract is wrong | Holds back the whole contract, and lists every problem at once |
| A term ends partway through a billing period | Loads the full periods, then one charge for the exact remainder |
| HubSpot's total differs from the sheet by a cent | Stops the run at that contract, before the mistake repeats |
| Two products share a name | Holds the contract back instead of picking one |
| Both systems could bill the customer | Makes you choose billing on or off, because it can't be changed later |

## The spreadsheet

One row per line, saved as a CSV. Rows with the same `contract_key` become one contract.

| Column | What goes in it |
| --- | --- |
| `contract_key` | The contract's ID in the old system |
| `customer`, `billing_email`, `currency` | The same on every line of a contract |
| `product` | The exact name in HubSpot's product library |
| `quantity`, `unit_price` | Price for one billing period, after discount |
| `frequency` | `monthly`, `quarterly`, `annually` or `one_time` |
| `start_date`, `end_date` | Like `2027-01-31`. The end date is the last day covered |
| `total` | What the customer agreed to pay for the line over the whole term |

`total` looks like repetition, but it's the proof. The loader works out the total from the price and term, and holds the contract back if the two disagree.

## Use it on a HubSpot account

1. In HubSpot, create a text property on contracts called `source_contract_key`.
2. Check the sheet. Nothing is created:

       contractloader load contracts.csv --hubspot-billing off

3. Create one, and look at it in HubSpot:

       contractloader load contracts.csv --hubspot-billing off --create 1

4. Create the rest, then compare the totals:

       contractloader load contracts.csv --hubspot-billing off --create 500
       contractloader report

Keep `ledger.db`. It's how the loader knows what already exists.

## Limits

- It uses HubSpot's Contracts API, which is in beta (version 2027-03-beta) and may change.
- Billing contacts and products must already be in HubSpot.
- It creates contracts. Later changes, such as added users, need to be made in HubSpot.

Contains no employer or client code or data.
