"""Data source layer of the API: the API talks to a Source, never to a database driver directly.

  TrinoSource  - in-house warehouse (read-only views), connection through db_profiles.py; used in production.
  SQLiteSource - synthetic sample database (sample/cw2_synthetic.db); used in tests and in the public demo.
"""
from __future__ import annotations

from typing import Protocol

import settings


class SourceError(RuntimeError):
    """Error of the data source with a safe message (no credentials, no connection details)."""


class Source(Protocol):
    kind: str

    def load_state(self) -> dict: ...            # {"snapshot_date": "YYYY-MM-DD", "consistent": bool}

    def cohort_status(self, product_id: int | None, cohort_from: str | None) -> list[dict]: ...

    def vintage(self, product_id: int | None) -> list[dict]: ...


def make_source() -> Source:
    kind = settings.data_source()
    if kind == "trino":
        from data_source.trino_source import TrinoSource
        return TrinoSource()
    if kind == "sqlite":
        from data_source.sqlite_source import SQLiteSource
        return SQLiteSource(settings.sample_db(), settings.sample_asof() or None)
    raise SourceError(f"unknown CW2_DATA_SOURCE: {kind!r}")
