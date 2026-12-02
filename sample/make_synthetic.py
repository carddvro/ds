"""Synthetic sample: random but plausible data with the same schema as the real collection.

  py sample/make_synthetic.py [--seed 7]

THIS IS SYNTHETIC DATA, NOT BANK DATA. Every number is drawn from a toy Markov model with made-up parameters;
nothing is copied from or tuned to real data.

Model: 4 products x 12 monthly cohorts (2025-01 ... 2025-12). Each cohort starts with a random number of loans and moves
day by day (working days) between the states current / 1-30 / 31-60 / 61+ days past due / closed with made-up daily
probabilities. The last 20 working days are the "collected" snapshots.

Output (all in sample/):
  cw2_synthetic.db   - project schema (db/schema.sql) filled as if collected, plus src_cohort_status and src_vintage
                       that the SQLite data source of the API serves;
  cohort_status.csv, vintage_backfill.csv, collection_run.csv.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import random
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import settings  # noqa: E402
from db import apply_schema  # noqa: E402

COHORTS = [dt.date(2025, m, 1) for m in range(1, 13)]
LAST_DAY = dt.date(2026, 1, 30)
N_DAYS = 20
SCALE = {4: (300, 900), 24: (150, 500), 34: (40, 160), 51: (600, 1800)}      # made-up issue volumes per cohort
RISK = {4: 1.3, 24: 0.6, 34: 0.9, 51: 1.0}                                    # made-up relative risk
STATES = ("current", "b1", "b2", "b3", "closed")


def working_days(lo: dt.date, hi: dt.date):
    d = lo
    while d <= hi:
        if d.weekday() < 5:
            yield d
        d += dt.timedelta(days=1)


def binom(rng: random.Random, n: int, p: float) -> int:
    return rng.binomialvariate(n, p) if n > 0 else 0


def step(rng: random.Random, s: dict, risk: float, age_days: int) -> dict:
    """One working day of the toy Markov chain (aggregate counts)."""
    seasoning = min(1.0, age_days / 120)                     # new loans cannot be late before the first instalment
    c_late = binom(rng, s["current"], 0.0025 * risk * seasoning)
    c_close = binom(rng, s["current"] - c_late, 0.0018)
    b1_cure = binom(rng, s["b1"], 0.035)
    b1_roll = binom(rng, s["b1"] - b1_cure, 0.022 * risk)
    b2_cure = binom(rng, s["b2"], 0.012)
    b2_roll = binom(rng, s["b2"] - b2_cure, 0.03)
    b3_out = binom(rng, s["b3"], 0.004)
    return {"current": s["current"] - c_late - c_close + b1_cure + b2_cure,
            "b1": s["b1"] + c_late - b1_cure - b1_roll,
            "b2": s["b2"] + b1_roll - b2_cure - b2_roll,
            "b3": s["b3"] + b2_roll - b3_out,
            "closed": s["closed"] + c_close + b3_out}


def month_end(cohort: dt.date, k: int) -> dt.date:
    y, m = divmod(cohort.month - 1 + k + 1, 12)
    return dt.date(cohort.year + y, m + 1, 1) - dt.timedelta(days=1)


def simulate(seed: int):
    rng = random.Random(seed)
    all_days = list(working_days(COHORTS[0], LAST_DAY))
    snap_days = all_days[-N_DAYS:]
    status, vintage = [], []
    for p in settings.PRODUCTS:
        lo, hi = SCALE[p]
        for c in COHORTS:
            n = rng.randint(lo, hi)
            s = {"current": n, "b1": 0, "b2": 0, "b3": 0, "closed": 0}
            ever = {30: 0, 60: 0, 90: 0}
            seen_b = {"b1": 0, "b2": 0, "b3": 0}
            mob_marks = {k: month_end(c, k) for k in range(1, 13)}
            for d in all_days:
                if d < c:
                    continue
                prev = dict(s)
                s = step(rng, s, RISK[p], (d - c).days)
                # first entries into a bucket approximate "ever 30/60/90" (aggregate model: inflow to the bucket)
                seen_b["b1"] += max(0, s["b1"] - prev["b1"])
                seen_b["b2"] += max(0, s["b2"] - prev["b2"])
                seen_b["b3"] += max(0, s["b3"] - prev["b3"])
                ever = {30: min(n, seen_b["b1"] // 2), 60: min(n, seen_b["b2"] // 2), 90: min(n, seen_b["b3"] // 2)}
                for k, me in mob_marks.items():
                    if d == max(x for x in all_days if x <= me) and me <= LAST_DAY:
                        e30, e60, e90 = ever[30], min(ever[60], ever[30]), min(ever[90], ever[60], ever[30])
                        vintage.append({"product_id": p, "cohort_month": c.isoformat(), "mob": k, "n_loans": n,
                                        "ever30_pct": round(100 * e30 / n, 4), "ever60_pct": round(100 * e60 / n, 4),
                                        "ever90_pct": round(100 * e90 / n, 4)})
                if d in snap_days:
                    active = n - s["closed"]
                    status.append({"snapshot_date": d.isoformat(), "product_id": p, "cohort_month": c.isoformat(),
                                   "cohort_age": (d.year - c.year) * 12 + d.month - c.month, "n_issued": n,
                                   "n_active": active, "n_dpd_1_30": s["b1"], "n_dpd_31_60": s["b2"],
                                   "n_dpd_61_plus": s["b3"]})
    return snap_days, status, vintage


def write_csv(path: Path, rows: list[dict]):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--out", default=str(HERE / "cw2_synthetic.db"))
    a = p.parse_args()
    build(Path(a.out), a.seed, csv_dir=HERE)


def build(out: Path, seed: int = 7, csv_dir: Path | None = None) -> Path:
    snap_days, status, vintage = simulate(seed)
    for suffix in ("", "-wal", "-shm"):
        Path(str(out) + suffix).unlink(missing_ok=True)
    con = sqlite3.connect(out)
    con.execute("PRAGMA foreign_keys = ON")
    apply_schema(con)
    cols = ", ".join(settings.COHORT_FIELDS)
    con.execute(f"CREATE TABLE src_cohort_status ({cols}, PRIMARY KEY (snapshot_date, product_id, cohort_month))")
    con.execute(f"CREATE TABLE src_vintage ({', '.join(settings.VINTAGE_FIELDS)}, "
                "PRIMARY KEY (product_id, cohort_month, mob))")
    con.executemany(f"INSERT INTO src_cohort_status VALUES ({', '.join('?' * 9)})",
                    [tuple(r[f] for f in settings.COHORT_FIELDS) for r in status])
    con.executemany(f"INSERT INTO src_vintage VALUES ({', '.join('?' * 7)})",
                    [tuple(r[f] for f in settings.VINTAGE_FIELDS) for r in vintage])
    # project tables, filled as if collected (synthetic runs are marked SYNTHETIC in the note)
    runs = []
    bf = "synthetic_backfill"
    runs.append({"run_id": bf, "started_at": f"{snap_days[0]} 08:40:00", "finished_at": f"{snap_days[0]} 08:40:05",
                 "status": "ok", "source": "backfill", "rows": len(vintage), "api_version": settings.API_VERSION,
                 "snapshot_date": None, "note": "SYNTHETIC sample"})
    for d in snap_days:
        nxt = d + dt.timedelta(days=3 if d.weekday() == 4 else 1)
        rows = [r for r in status if r["snapshot_date"] == d.isoformat()]
        runs.append({"run_id": f"synthetic_{d:%Y%m%d}", "started_at": f"{nxt} 08:45:00",
                     "finished_at": f"{nxt} 08:45:03", "status": "ok", "source": "daily", "rows": len(rows),
                     "api_version": settings.API_VERSION, "snapshot_date": d.isoformat(), "note": "SYNTHETIC sample"})
    con.executemany("INSERT INTO collection_run (run_id, started_at, finished_at, status, source, rows, api_version, "
                    "snapshot_date, note) VALUES (:run_id, :started_at, :finished_at, :status, :source, :rows, "
                    ":api_version, :snapshot_date, :note)", runs)
    con.executemany(f"INSERT INTO cohort_status ({cols}, run_id) VALUES ({', '.join('?' * 10)})",
                    [tuple(r[f] for f in settings.COHORT_FIELDS) + (f"synthetic_{r['snapshot_date'].replace('-', '')}",)
                     for r in status])
    con.executemany("INSERT INTO vintage_backfill (run_id, source, product_id, cohort_month, mob, n_loans, ever30_pct, "
                    "ever60_pct, ever90_pct) VALUES (?, 'backfill', ?, ?, ?, ?, ?, ?, ?)",
                    [(bf,) + tuple(r[f] for f in settings.VINTAGE_FIELDS) for r in vintage])
    con.commit()
    con.close()
    if csv_dir is not None:
        write_csv(csv_dir / "cohort_status.csv", status)
        write_csv(csv_dir / "vintage_backfill.csv", vintage)
        write_csv(csv_dir / "collection_run.csv", runs)
    print(f"SYNTHETIC sample written: {out.name}; cohort_status {len(status)} rows "
          f"({len(settings.PRODUCTS)} products x {len(COHORTS)} cohorts x {len(snap_days)} days), "
          f"vintage {len(vintage)} rows, runs {len(runs)}")
    return out


if __name__ == "__main__":
    main()
