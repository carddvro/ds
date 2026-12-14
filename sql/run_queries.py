"""Run the project SQL queries on the committed evidence snapshot (no bank access needed).

    py sql/run_queries.py [--db data/cw2.db]

Without --db, an in-memory SQLite database is built from evidence/collected/*.csv and
results/mob6/backtest_retrospective.csv. Results go to sql/results/<query>.csv.
"""
import argparse
import glob
import os
import sqlite3

import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PARAMS = {"prediction_date": "2026-03-31"}


def build_memory_db():
    con = sqlite3.connect(":memory:")
    for name in ["cohort_status", "vintage_backfill", "collection_run", "products", "api_request_log"]:
        f = os.path.join(ROOT, "evidence", "collected", f"{name}.csv")
        if os.path.exists(f):
            pd.read_csv(f).to_sql(name, con, index=False)
    bt = os.path.join(ROOT, "results", "mob6", "backtest_retrospective.csv")
    if os.path.exists(bt):
        b = pd.read_csv(bt)
        long = b.melt(id_vars=["product_id", "cohort_month", "y"], value_vars=["B0", "M1", "M2"],
                      var_name="model", value_name="predicted").rename(columns={"y": "actual"})
        long.to_sql("prediction_retro", con, index=False)
    return con


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db")
    args = ap.parse_args()
    con = sqlite3.connect(args.db) if args.db else build_memory_db()
    out = os.path.join(ROOT, "sql", "results")
    os.makedirs(out, exist_ok=True)
    for f in sorted(glob.glob(os.path.join(ROOT, "sql", "q*.sql"))):
        q = open(f, encoding="utf-8").read()
        df = pd.read_sql_query(q, con, params=PARAMS if ":prediction_date" in q else None)
        name = os.path.splitext(os.path.basename(f))[0]
        df.to_csv(os.path.join(out, f"{name}.csv"), index=False)
        print(f"{name}: {len(df)} rows")


if __name__ == "__main__":
    main()
