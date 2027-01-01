"""The free-question ledger (SPEC INV-18): how much of the owner's credits visitors have used.

    budget.reserve(visitor, day) -> Reservation, or None when the reserve doesn't fit a cap
    budget.settle(reservation, usd)     # swap the reserve for the real cost
    budget.visitor_used(visitor) -> 0-1

SQLite in one file, so the caps survive a restart and hold for parallel requests. It stores a
hashed session id, a day and an amount: never a question, a key or anything about the person.
"""

from __future__ import annotations

import hashlib
import math
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple

from kaizen.spec import invariant_params

_KEEP_DAYS = 30


class Reservation(NamedTuple):
    row_id: int


def _micro(usd: float) -> int:
    return math.ceil(round(usd * 1e6, 3))            # whole micro-dollars, so sums are exact


class Budget:
    def __init__(self, path: Path):
        rules = invariant_params("INV-18")
        self._path = Path(path)
        self._visitor_cap = _micro(rules["free_usd_per_visitor"])
        self._day_cap = _micro(rules["free_usd_per_day"])
        self._reserve = _micro(rules["reserve_usd_per_question"])

    def _connect(self) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self._path, timeout=10, isolation_level=None)
        con.execute("CREATE TABLE IF NOT EXISTS spend (id INTEGER PRIMARY KEY, visitor TEXT, day TEXT, micro_usd INTEGER)")
        return con

    @staticmethod
    def _hash(visitor: str) -> str:
        return hashlib.sha256(visitor.encode()).hexdigest()

    @staticmethod
    def _sum(con: sqlite3.Connection, column: str, value: str) -> int:
        return con.execute(f"SELECT coalesce(sum(micro_usd), 0) FROM spend WHERE {column} = ?", (value,)).fetchone()[0]

    def _fits(self, con: sqlite3.Connection, visitor: str, day: date) -> bool:
        return (self._sum(con, "visitor", self._hash(visitor)) + self._reserve <= self._visitor_cap
                and self._sum(con, "day", day.isoformat()) + self._reserve <= self._day_cap)

    def reserve(self, visitor: str, day: date) -> Reservation | None:
        with closing(self._connect()) as con:
            con.execute("BEGIN IMMEDIATE")           # one at a time: check and write can't be split
            con.execute("DELETE FROM spend WHERE day < ?", ((day - timedelta(days=_KEEP_DAYS)).isoformat(),))
            row_id = None
            if self._fits(con, visitor, day):
                row_id = con.execute("INSERT INTO spend (visitor, day, micro_usd) VALUES (?, ?, ?)",
                                     (self._hash(visitor), day.isoformat(), self._reserve)).lastrowid
            con.execute("COMMIT")
        return None if row_id is None else Reservation(row_id)

    def settle(self, reservation: Reservation, usd: float) -> None:
        with closing(self._connect()) as con:
            con.execute("UPDATE spend SET micro_usd = ? WHERE id = ?", (_micro(usd), reservation.row_id))

    def available(self, visitor: str, day: date) -> bool:
        with closing(self._connect()) as con:
            return self._fits(con, visitor, day)

    def visitor_used(self, visitor: str) -> float:
        with closing(self._connect()) as con:
            return min(1.0, self._sum(con, "visitor", self._hash(visitor)) / self._visitor_cap)
