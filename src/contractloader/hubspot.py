from .http import request

OBJECTS = "/crm/objects/2026-09"
CONTRACTS = "/commerce/contracts/2027-03-beta/contracts"


class HubSpot:
    def __init__(self, token: str, base: str = "https://api.hubapi.com"):
        self.base, self.headers = base, {"Authorization": f"Bearer {token}"}

    def contacts(self, emails: list[str]) -> dict[str, str]:
        found = {}
        for start in range(0, len(emails), 100):
            body = {
                "idProperty": "email",
                "properties": ["email"],
                "inputs": [{"id": e} for e in emails[start : start + 100]],
            }
            url = f"{self.base}{OBJECTS}/contacts/batch/read"
            # Emails that don't exist are left out of the results.
            for record in request("POST", url, self.headers, body)["results"]:
                found[record["properties"]["email"].lower()] = record["id"]
        return found

    def products(self) -> dict[str, list[str]]:
        found, after = {}, ""
        while True:
            url = f"{self.base}{OBJECTS}/products?limit=100&properties=name{after}"
            page = request("GET", url, self.headers)
            for record in page["results"]:
                found.setdefault(record["properties"]["name"], []).append(record["id"])
            cursor = page.get("paging", {}).get("next", {}).get("after")
            if not cursor:
                return found
            after = f"&after={cursor}"

    def create_contract(self, body: dict) -> dict:
        # Not repeatable: after an unclear failure the contract may already exist.
        return request("POST", self.base + CONTRACTS, self.headers, body, repeatable=False)
