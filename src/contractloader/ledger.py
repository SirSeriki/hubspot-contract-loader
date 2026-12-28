"""What was created, so a contract can never be created twice."""

import sqlite3

CREATED, UNSURE = "created", "unsure"


class Ledger:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS contracts "
            "(key TEXT PRIMARY KEY, state TEXT, hubspot_id TEXT, expected TEXT, actual TEXT)"
        )

    def states(self) -> dict[str, str]:
        return dict(self.db.execute("SELECT key, state FROM contracts"))

    def rows(self) -> list[tuple]:
        return self.db.execute(
            "SELECT key, state, hubspot_id, expected, actual FROM contracts ORDER BY rowid"
        ).fetchall()

    def save(self, key, state, hubspot_id="", expected="", actual="") -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO contracts VALUES (?, ?, ?, ?, ?)",
                (key, state, hubspot_id, str(expected), str(actual)),
            )

    def forget(self, key) -> None:
        with self.db:
            self.db.execute("DELETE FROM contracts WHERE key = ?", (key,))
