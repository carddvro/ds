"""Settings of the CW2 data collection project.

Every name of the upstream warehouse (catalog, schema, views, connection profile) comes from environment variables.
Defaults are neutral placeholders, so the code works out of the box only against the synthetic SQLite sample.

Environment variables
  CW2_DATA_SOURCE       "sqlite" (default, synthetic sample) or "trino" (in-house warehouse)
  CW2_SAMPLE_DB         path to the synthetic source database (default: sample/cw2_synthetic.db)
  CW2_SAMPLE_ASOF       optional YYYY-MM-DD: serve the sample as it was on that day (demo of daily collection)
  CW2_DB                path to the project database (default: data/cw2.db)
  CW2_API_TOKEN         bearer token of the API (never printed, never logged, never committed)
  CW2_API_PORT          API port on 127.0.0.1 (default 8765)
  CW2_COLLECT_WINDOW    local time window in which the collector may call the API, "HH:MM-HH:MM" (default 08:00-09:00)
  CW2_SRC_SCHEMA        catalog.schema of the source views (trino only)
  CW2_SRC_COHORT_VIEW   view with the daily cohort status
  CW2_SRC_STATE_VIEW    one-row view with the load state (snapshot_date, consistent)
  CW2_SRC_VINTAGE_VIEW  view with vintage shares by month on book (backfill)
  CW2_TRINO_PROFILE     connection profile name for db_profiles.py
  CW2_PROFILES_DIR      folder that contains db_profiles.py
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API_VERSION = "1.0.0"
API_HOST = "127.0.0.1"                      # the API never listens on an external address
PRODUCTS = (4, 24, 34, 51)
MIN_CELL = 30                               # cells with fewer loans are neither served nor stored
COHORT_FROM = "2025-01-01"
QUERY_MINUTES = 5                           # one API request may run at most 5 minutes
COHORT_FIELDS = ("snapshot_date", "product_id", "cohort_month", "cohort_age", "n_issued", "n_active",
                 "n_dpd_1_30", "n_dpd_31_60", "n_dpd_61_plus")
VINTAGE_FIELDS = ("product_id", "cohort_month", "mob", "n_loans", "ever30_pct", "ever60_pct", "ever90_pct")

_IDENT = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def ident(name: str) -> str:
    """Validate an SQL identifier taken from the environment (no quoting, no injection)."""
    if not _IDENT.match(name):
        raise ValueError(f"invalid identifier in environment: {name!r}")
    return name


def data_source() -> str:
    return env("CW2_DATA_SOURCE", "sqlite")


def sample_db() -> Path:
    return Path(env("CW2_SAMPLE_DB", str(ROOT / "sample" / "cw2_synthetic.db")))


def sample_asof() -> str:
    return env("CW2_SAMPLE_ASOF", "")


def project_db() -> Path:
    return Path(env("CW2_DB", str(ROOT / "data" / "cw2.db")))


def api_port() -> int:
    return int(env("CW2_API_PORT", "8765"))


def api_url() -> str:
    return f"http://{API_HOST}:{api_port()}"


def api_token() -> str:
    return env("CW2_API_TOKEN", "")


def collect_window() -> tuple[str, str]:
    lo, hi = env("CW2_COLLECT_WINDOW", "08:00-09:00").split("-")
    return lo.strip(), hi.strip()


def src(name: str, default: str) -> str:
    """Fully qualified source object: CW2_SRC_SCHEMA + view name from CW2_SRC_<name>."""
    return ident(env("CW2_SRC_SCHEMA", "catalog.schema")) + "." + ident(env(f"CW2_SRC_{name}", default))


def trino_profile() -> str:
    return env("CW2_TRINO_PROFILE", "")


def profiles_dir() -> str:
    return env("CW2_PROFILES_DIR", "")


RESULTS = ROOT / "results"
