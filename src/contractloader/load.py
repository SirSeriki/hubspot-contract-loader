from dataclasses import dataclass, field
from decimal import Decimal

from .http import ApiError
from .ledger import CREATED, UNSURE


@dataclass
class Result:
    created: list[tuple[str, str, Decimal]] = field(default_factory=list)
    refused: list[tuple[str, str]] = field(default_factory=list)
    stopped: str = ""


def waiting(contracts, ledger):
    done = ledger.states()
    return [c for c in contracts if not c.problems and c.key not in done]


def load(hubspot, contracts, ledger, limit: int) -> Result:
    """Create up to `limit` contracts, checking each total before moving to the next."""
    result = Result()
    unsure = [key for key, state in ledger.states().items() if state == UNSURE]
    if unsure:
        result.stopped = f"check these in HubSpot first, then use 'resolve': {', '.join(unsure)}"
        return result

    for contract in waiting(contracts, ledger)[:limit]:
        # Written before the call. If anything goes wrong, the record says to go and look.
        ledger.save(contract.key, UNSURE, expected=contract.expected_total)
        try:
            made = hubspot.create_contract(contract.body)
        except ApiError as err:
            if err.status < 500:  # HubSpot said no, so nothing was created
                ledger.forget(contract.key)
                result.refused.append((contract.key, str(err)))
                continue
            result.stopped = f"{contract.key} may or may not exist: {err}"
            return result
        except OSError as err:
            result.stopped = f"{contract.key} may or may not exist: {err}"
            return result

        actual = sum((Decimal(str(li.get("tcv") or 0)) for li in made["lineItems"]), Decimal(0))
        ledger.save(contract.key, CREATED, made["id"], contract.expected_total, actual)
        result.created.append((contract.key, made["id"], actual))
        if actual != contract.expected_total:
            result.stopped = (
                f"{contract.key} came out at {actual}, expected {contract.expected_total}"
            )
            return result
    return result
