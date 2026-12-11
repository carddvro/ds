"""Evidence snapshot for the repository: collected data, forecasts and logs -> evidence/ (committed).

  py tools/export_evidence.py

What is exported (aggregates only: no loan keys, no personal fields exist in any of these sources):
  evidence/collected/  every table of the project database data/cw2.db, opened read-only:
                       collection_run, cohort_status (primary data), vintage_backfill (one-off history, NOT primary),
                       api_request_log, products, raw_response (raw API answers, one JSON line each)
  evidence/forecast/   the latest monthly forecast and backtest of the NPL model (cohort level)
  evidence/logs/       pipeline run journal, per-query Trino statistics, collector / loader / API logs, clean checks
  evidence/MANIFEST.csv  file, rows, sha256, source, exported_at

In-house names are replaced by the same rules as tools/make_public_log.py (local/public_aliases.txt +
local/forbidden.txt). The script refuses to write anything if a hidden name would remain. Run tools/check_clean.py
afterwards, as before every commit.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_public_log as mpl  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PIPE = ROOT.parent                                   # the model pipeline folder that contains cw2/
OUT = ROOT / "evidence"
DB = ROOT / "data" / "cw2.db"
TABLES = {                                            # table -> description for the manifest
    "collection_run": "collector runs (primary-data provenance)",
    "cohort_status": "PRIMARY DATA: daily cohort status collected through the API",
    "vintage_backfill": "one-off history loaded on 2026-12-04, NOT primary data",
    "api_request_log": "every API request",
    "products": "product dictionary",
}
LOG_PATTERNS = ("collect_*.log", "daily_load_*.log", "backfill_*.log", "api_*.log", "ping_*.log", "clean_check_*.txt")


def latest(folder: Path, pattern: str) -> Path:
    files = sorted(folder.glob(pattern))
    if not files:
        raise SystemExit(f"nothing matches {pattern}")
    return files[-1]


class Writer:
    def __init__(self, rules, words):
        self.rules, self.words, self.files = rules, words, []

    def put(self, rel: str, text: str, rows: int | None, source: str):
        clean = mpl.replace_all(text, self.rules)
        left = mpl.leftovers(clean, self.words)
        if left:
            raise SystemExit(f"refused: {rel} still contains hidden name(s) number "
                             f"{', '.join(str(self.words.index(w) + 1) for w in left)} of local/forbidden.txt")
        self.files.append((rel, clean, rows, source))

    def commit(self):
        if OUT.exists():
            shutil.rmtree(OUT)
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        man = io.StringIO()
        w = csv.writer(man, lineterminator="\n")
        w.writerow(["file", "rows", "sha256", "source", "exported_at"])
        for rel, text, rows, source in self.files:
            p = OUT / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="")
            w.writerow([rel, "" if rows is None else rows, hashlib.sha256(text.encode("utf-8")).hexdigest(), source,
                        stamp])
        (OUT / "MANIFEST.csv").write_text(man.getvalue(), encoding="utf-8", newline="")
        print(f"-> {OUT.name}/: {len(self.files)} files, hidden names left 0 (checked {len(self.words)})")


def table_csv(con: sqlite3.Connection, table: str) -> tuple[str, int]:
    cur = con.execute(f"SELECT * FROM {table} ORDER BY 1")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([d[0] for d in cur.description])
    rows = cur.fetchall()
    w.writerows(rows)
    return buf.getvalue(), len(rows)


def main() -> int:
    words = [w.strip() for w in mpl.read_list("forbidden.txt")]
    if not words:
        print("local/forbidden.txt is empty or missing: refusing to export without the list")
        return 1
    wr = Writer(mpl.rules(), words)

    con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    for t, desc in TABLES.items():
        text, n = table_csv(con, t)
        wr.put(f"collected/{t}.csv", text, n, f"data/cw2.db:{t} - {desc}")
    lines = [json.dumps({"id": i, "run_id": r, "received_at": at, "endpoint": ep, "http_status": st,
                         "body": json.loads(body)}, ensure_ascii=False)
             for i, r, at, ep, st, body in con.execute("SELECT id, run_id, received_at, endpoint, http_status, body "
                                                       "FROM raw_response ORDER BY id")]
    wr.put("collected/raw_response.jsonl", "\n".join(lines) + "\n", len(lines), "data/cw2.db:raw_response")
    con.close()

    for kind in ("forecast", "backtest"):
        f = latest(PIPE / "results", f"run_monthly_{kind}_*.csv")
        text = f.read_text(encoding="utf-8-sig")
        wr.put(f"forecast/{f.name}", text, len(text.splitlines()) - 1, f"model pipeline results/{f.name}")

    for name in ("run_log.csv", "query_stats.csv"):
        text = (PIPE / "logs" / name).read_text(encoding="utf-8-sig")
        wr.put(f"logs/pipeline_{name}", text, len(text.splitlines()) - 1, f"model pipeline logs/{name} (append-only)")
    for pat in LOG_PATTERNS:
        for f in sorted((ROOT / "results").glob(pat)):
            wr.put(f"logs/{f.name}", f.read_text(encoding="utf-8", errors="replace"), None, f"results/{f.name}")

    wr.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
