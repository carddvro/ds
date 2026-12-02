"""Read-only source in the in-house Trino warehouse.

Object names come from CW2_SRC_* environment variables, the connection from db_profiles.py (profile CW2_TRINO_PROFILE).
Credentials are never read here directly, printed or logged. Each query is cancelled after settings.QUERY_MINUTES.
Only SELECT statements are issued.
"""
from __future__ import annotations

import datetime as dt
import sys
import threading
from decimal import Decimal

import settings
from data_source import SourceError


def _plain(v):
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()[:10]
    if isinstance(v, Decimal):
        return float(v)
    return v


class TrinoSource:
    kind = "trino"

    def __init__(self):
        self.cohort_view = settings.src("COHORT_VIEW", "api_cohort_status")
        self.state_view = settings.src("STATE_VIEW", "api_load_state")
        self.vintage_view = settings.src("VINTAGE_VIEW", "dash_vintage")
        if not settings.trino_profile() or not settings.profiles_dir():
            raise SourceError("CW2_TRINO_PROFILE and CW2_PROFILES_DIR must be set for CW2_DATA_SOURCE=trino")

    def _connect(self):
        if settings.profiles_dir() not in sys.path:
            sys.path.insert(0, settings.profiles_dir())
        try:
            from db_profiles import DEFAULT_ENV_FILE, load_profile
            from trino.dbapi import connect
            profile = load_profile(settings.trino_profile(), DEFAULT_ENV_FILE)
            if profile.database_type != "trino":
                raise SourceError("connection profile is not a Trino profile")
            kwargs = profile.trino_kwargs()
            auth = profile.trino_auth()
            if auth is not None:
                kwargs["auth"] = auth
            return connect(**kwargs, request_timeout=120, max_attempts=2)
        except SourceError:
            raise
        except Exception as e:                      # never pass the original text: it may contain connection details
            raise SourceError(f"connection failed: {type(e).__name__}") from None

    def _query(self, sql: str) -> list[dict]:
        if not sql.lstrip().upper().startswith("SELECT"):
            raise SourceError("only SELECT is allowed")
        conn = self._connect()
        cur = conn.cursor()
        cancelled = {"v": False}

        def cancel():
            cancelled["v"] = True
            try:
                cur.cancel()
            except Exception:
                pass

        timer = threading.Timer(settings.QUERY_MINUTES * 60, cancel)
        timer.daemon = True
        timer.start()
        try:
            cur.execute(sql)
            rows = cur.fetchall()
            cols = [c[0] for c in cur.description]
        except Exception as e:
            if cancelled["v"]:
                raise SourceError(f"query cancelled after {settings.QUERY_MINUTES} min") from None
            name = getattr(e, "error_name", "") or ""
            raise SourceError(f"query failed: {type(e).__name__} {name}".strip()) from None
        finally:
            timer.cancel()
            try:
                conn.close()
            except Exception:
                pass
        return [{c: _plain(v) for c, v in zip(cols, r)} for r in rows]

    def load_state(self) -> dict:
        r = self._query(f"SELECT snapshot_date, consistent FROM {self.state_view}")
        if len(r) != 1:
            raise SourceError("load state view must return one row")
        return {"snapshot_date": r[0]["snapshot_date"], "consistent": int(r[0]["consistent"]) == 1}

    def cohort_status(self, product_id: int | None, cohort_from: str | None) -> list[dict]:
        where = [f"n_issued >= {settings.MIN_CELL}"]
        if product_id is not None:
            where.append(f"product_id = {int(product_id)}")
        if cohort_from is not None:
            where.append(f"cohort_month >= DATE '{dt.date.fromisoformat(cohort_from).isoformat()}'")
        return self._query(f"SELECT {', '.join(settings.COHORT_FIELDS)} FROM {self.cohort_view} "
                           f"WHERE {' AND '.join(where)} ORDER BY product_id, cohort_month")

    def vintage(self, product_id: int | None) -> list[dict]:
        where = [f"n_loans >= {settings.MIN_CELL}", "small_cell = 0",
                 f"product_id IN ({', '.join(str(p) for p in settings.PRODUCTS)})"]
        if product_id is not None:
            where.append(f"product_id = {int(product_id)}")
        return self._query(f"SELECT {', '.join(settings.VINTAGE_FIELDS)} FROM {self.vintage_view} "
                           f"WHERE {' AND '.join(where)} ORDER BY product_id, cohort_month, mob")
