"""Demo on the SYNTHETIC sample (for the viva): N days of daily collection plus the one-off backfill, in one process.

  py sample/demo.py [--days 5] [--db data/demo.db]

The API runs in-process (FastAPI TestClient) on the SQLite source; each day the source is served "as of" that day.
The second call on the same day shows idempotency (status duplicate). The demo database is created from scratch.
"""
import argparse
import os
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from fastapi.testclient import TestClient  # noqa: E402

import settings  # noqa: E402
from api.main import create_app  # noqa: E402
from collector.collect import collect_backfill, collect_daily  # noqa: E402
from data_source.sqlite_source import SQLiteSource  # noqa: E402
from db import apply_schema, connect  # noqa: E402

DEMO_TOKEN = "demo-token-synthetic-only"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--days", type=int, default=5)
    p.add_argument("--db", default=str(HERE.parent / "data" / "demo.db"))
    a = p.parse_args()
    sample = settings.sample_db()
    if not sample.exists():
        raise SystemExit("run: py sample/make_synthetic.py")
    db = Path(a.db)
    if db.resolve() == settings.project_db().resolve() and settings.data_source() != "sqlite":
        raise SystemExit("refusing to write the demo into the production project database")
    for s in ("", "-wal", "-shm"):
        Path(str(db) + s).unlink(missing_ok=True)
    os.environ["CW2_API_TOKEN"] = DEMO_TOKEN
    days = [r[0] for r in sqlite3.connect(sample).execute(
        "SELECT DISTINCT snapshot_date FROM src_cohort_status ORDER BY 1")][-a.days:]
    con = connect(db)
    apply_schema(con)
    print(f"SYNTHETIC demo -> {db}")
    for i, d in enumerate(days):
        client = TestClient(create_app(SQLiteSource(sample, d), db, token_getter=lambda: DEMO_TOKEN),
                            base_url=settings.api_url())
        r = collect_daily(con, client, check_window=False)
        print(f"  day {d}: {r['status']:<9} rows={r['rows']}")
        if i == 0:
            r = collect_daily(con, client, check_window=False)
            print(f"  day {d} again: {r['status']:<9} rows={r['rows']}   <- idempotent")
            r = collect_backfill(con, client, check_window=False)
            print(f"  backfill: {r['status']} rows={r['rows']}")
    q = lambda sql: [tuple(r) for r in con.execute(sql).fetchall()]  # noqa: E731
    print("collection_run:", q("SELECT source, status, count(*) FROM collection_run GROUP BY 1, 2"))
    print("api_request_log:", q("SELECT endpoint, status_code, count(*) FROM api_request_log GROUP BY 1, 2"))
    print("bucket shares, last day, product 4:")
    for r in q("SELECT cohort_month, n_active, round(dpd_1_30_share, 3), round(dpd_61_plus_share, 3) FROM v_bucket_share "
               "WHERE product_id = 4 AND snapshot_date = (SELECT max(snapshot_date) FROM cohort_status) LIMIT 4"):
        print("   ", tuple(r))
    print("day-to-day change, product 4:")
    for r in q("SELECT snapshot_date, cohort_month, d_active, d_dpd_1_30, d_dpd_31_60, d_dpd_61_plus FROM v_bucket_change "
               "WHERE product_id = 4 ORDER BY snapshot_date DESC, cohort_month LIMIT 4"):
        print("   ", tuple(r))
    con.close()


if __name__ == "__main__":
    main()
