"""Source backed by the synthetic sample database (sample/cw2_synthetic.db, tables src_cohort_status and src_vintage).

asof (YYYY-MM-DD) makes the sample behave like the live source on that day: the latest snapshot on or before asof is served.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import settings
from data_source import SourceError


class SQLiteSource:
    kind = "sqlite"

    def __init__(self, path: Path, asof: str | None = None):
        self.path = Path(path)
        self.asof = asof
        if not self.path.exists():
            raise SourceError("sample database not found: run sample/make_synthetic.py first")

    def _rows(self, sql: str, params=()) -> list[dict]:
        con = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, params).fetchall()]
        finally:
            con.close()

    def _snapshot(self) -> str | None:
        sql = "SELECT max(snapshot_date) AS d FROM src_cohort_status"
        params = ()
        if self.asof:
            sql += " WHERE snapshot_date <= ?"
            params = (self.asof,)
        return self._rows(sql, params)[0]["d"]

    def load_state(self) -> dict:
        d = self._snapshot()
        return {"snapshot_date": d, "consistent": d is not None}

    def cohort_status(self, product_id: int | None, cohort_from: str | None) -> list[dict]:
        sql = (f"SELECT {', '.join(settings.COHORT_FIELDS)} FROM src_cohort_status "
               "WHERE snapshot_date = ? AND n_issued >= ?")
        params: list = [self._snapshot(), settings.MIN_CELL]
        if product_id is not None:
            sql += " AND product_id = ?"
            params.append(int(product_id))
        if cohort_from is not None:
            sql += " AND cohort_month >= ?"
            params.append(cohort_from)
        return self._rows(sql + " ORDER BY product_id, cohort_month", params)

    def vintage(self, product_id: int | None) -> list[dict]:
        sql = f"SELECT {', '.join(settings.VINTAGE_FIELDS)} FROM src_vintage WHERE n_loans >= ?"
        params: list = [settings.MIN_CELL]
        if product_id is not None:
            sql += " AND product_id = ?"
            params.append(int(product_id))
        return self._rows(sql + " ORDER BY product_id, cohort_month, mob", params)
