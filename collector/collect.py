"""Collector: calls the API and stores the answer in the project database.

  py -m collector.collect              daily cohort status -> cohort_status
  py -m collector.collect --backfill   one-off vintage history -> vintage_backfill (source = 'backfill')
  py -m collector.collect --ping       checks /health and the token; collects and stores nothing

Daily run
  1. a row in collection_run (status 'running', real start time);
  2. outside the collection window (CW2_COLLECT_WINDOW, default 08:00-09:00) -> 'failed', nothing is requested;
  3. GET /health - no answer -> 'failed' with the reason, no retry until the next scheduled day;
  4. GET /v1/cohort-status; snapshot_date already stored -> 'duplicate', nothing is written (weekends, holidays);
  5. raw JSON -> raw_response; checks: 9 fields, types, one snapshot date, products, counters >= 0,
     buckets <= active <= issued, issued >= 30; any failure -> 'failed' (the raw answer stays for analysis);
  6. rows -> cohort_status in one transaction; run -> 'ok'.
Backfill (one-off) first waits while another collector run is still 'running' (the daily collection at 08:45),
so the two never write to the project database at the same time; it waits at most until the end of the window.
Errors are stored as the exception class and a safe text; the token is never printed or stored.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

import settings  # noqa: E402
from collector.validate import ValidationError, validate_cohort_rows, validate_vintage_rows  # noqa: E402
from db import apply_schema, connect, now  # noqa: E402


class CollectError(RuntimeError):
    pass


def new_run_id() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]


def in_window(t: dt.datetime | None = None) -> bool:
    lo, hi = settings.collect_window()
    hm = (t or dt.datetime.now()).strftime("%H:%M")
    return lo <= hm < hi


def start_run(con, source: str) -> str:
    run_id = new_run_id()
    con.execute("INSERT INTO collection_run (run_id, started_at, status, source) VALUES (?, ?, 'running', ?)",
                (run_id, now(), source))
    con.commit()
    return run_id


def finish_run(con, run_id: str, status: str, rows: int = 0, note: str = "", api_version=None, snapshot_date=None):
    con.execute("UPDATE collection_run SET status = ?, finished_at = ?, rows = ?, note = ?, api_version = ?, "
                "snapshot_date = ? WHERE run_id = ? AND status = 'running'",
                (status, now(), rows, note[:500], api_version, snapshot_date, run_id))
    con.commit()


def safe(e: BaseException) -> str:
    if isinstance(e, (CollectError, ValidationError)):
        return f"{type(e).__name__}: {e}"
    return type(e).__name__


def _get(client: httpx.Client, path: str, params=None, auth: bool = True, timeout: float = 30):
    headers = {"Authorization": f"Bearer {settings.api_token()}"} if auth else {}
    return client.get(path, params=params, headers=headers, timeout=timeout)


def check_health(client: httpx.Client) -> str:
    try:
        r = _get(client, "/health", auth=False, timeout=10)
    except httpx.HTTPError as e:
        raise CollectError(f"API does not answer /health ({type(e).__name__})") from None
    if r.status_code != 200 or r.json().get("status") != "ok":
        raise CollectError(f"API /health answered {r.status_code}")
    return r.json().get("api_version", "")


def _api_error(r: httpx.Response) -> CollectError:
    try:
        detail = str(r.json().get("detail", ""))[:200]
    except Exception:
        detail = ""
    return CollectError(f"API {r.request.url.path} answered {r.status_code}" + (f": {detail}" if detail else ""))


def save_raw(con, run_id: str, endpoint: str, r: httpx.Response) -> dict:
    body = r.text
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        raise CollectError(f"{endpoint}: answer is not JSON") from None
    con.execute("INSERT INTO raw_response (run_id, received_at, endpoint, http_status, body) VALUES (?, ?, ?, ?, ?)",
                (run_id, now(), endpoint, r.status_code, body))
    con.commit()
    return data


def collect_daily(con: sqlite3.Connection, client: httpx.Client, check_window: bool = True) -> dict:
    run_id = start_run(con, "daily")
    api_version = None
    try:
        if not settings.api_token():
            raise CollectError("CW2_API_TOKEN is not set")
        if check_window and not in_window():
            lo, hi = settings.collect_window()
            raise CollectError(f"outside the collection window {lo}-{hi}")
        api_version = check_health(client)
        r = _get(client, "/v1/cohort-status", params={"cohort_from": settings.COHORT_FROM},
                 timeout=settings.QUERY_MINUTES * 60 + 30)
        if r.status_code != 200:
            raise _api_error(r)
        data = r.json()
        snap = data.get("snapshot_date")
        if snap and con.execute("SELECT 1 FROM cohort_status WHERE snapshot_date = ? LIMIT 1", (snap,)).fetchone():
            finish_run(con, run_id, "duplicate", 0, f"snapshot {snap} is already stored", api_version, snap)
            return {"run_id": run_id, "status": "duplicate", "rows": 0, "snapshot_date": snap}
        data = save_raw(con, run_id, "/v1/cohort-status", r)
        rows = validate_cohort_rows(data)
        with con:
            con.executemany(
                "INSERT INTO cohort_status (snapshot_date, product_id, cohort_month, cohort_age, n_issued, n_active, "
                "n_dpd_1_30, n_dpd_31_60, n_dpd_61_plus, run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [tuple(x[f] for f in settings.COHORT_FIELDS) + (run_id,) for x in rows])
        finish_run(con, run_id, "ok", len(rows), f"snapshot {snap}: {len(rows)} cohort rows", api_version, snap)
        return {"run_id": run_id, "status": "ok", "rows": len(rows), "snapshot_date": snap}
    except Exception as e:
        con.rollback()
        finish_run(con, run_id, "failed", 0, safe(e), api_version)
        return {"run_id": run_id, "status": "failed", "rows": 0, "note": safe(e)}


RUNNING_STALE_MIN = 30      # a 'running' row older than this is a crashed run, not a running one


def other_running(con: sqlite3.Connection) -> int:
    since = (dt.datetime.now() - dt.timedelta(minutes=RUNNING_STALE_MIN)).strftime("%Y-%m-%d %H:%M:%S")
    return con.execute("SELECT count(*) FROM collection_run WHERE status = 'running' AND started_at >= ?",
                       (since,)).fetchone()[0]


def wait_for_other_runs(con: sqlite3.Connection, check_window: bool = True, poll_s: float = 10,
                        max_wait_s: float = 15 * 60) -> str:
    """Wait while another collector run is 'running'. Returns '' when free, else the reason to give up."""
    t0 = time.time()
    while other_running(con):
        if check_window and not in_window():
            return "another collector run was still running at the end of the collection window"
        if time.time() - t0 > max_wait_s:
            return f"another collector run was still running after {max_wait_s / 60:.0f} min"
        time.sleep(poll_s)
    return ""


def collect_backfill(con: sqlite3.Connection, client: httpx.Client, check_window: bool = True) -> dict:
    busy = wait_for_other_runs(con, check_window)         # before our own row: nothing is written while waiting
    run_id = start_run(con, "backfill")
    api_version = None
    try:
        if busy:
            raise CollectError(busy)
        done = con.execute("SELECT count(*) FROM vintage_backfill").fetchone()[0]
        if done:
            finish_run(con, run_id, "duplicate", 0, f"backfill is already loaded ({done} rows); it is loaded once")
            return {"run_id": run_id, "status": "duplicate", "rows": 0}
        if not settings.api_token():
            raise CollectError("CW2_API_TOKEN is not set")
        if check_window and not in_window():
            lo, hi = settings.collect_window()
            raise CollectError(f"outside the collection window {lo}-{hi}")
        api_version = check_health(client)
        r = _get(client, "/v1/vintage", timeout=settings.QUERY_MINUTES * 60 + 30)
        if r.status_code != 200:
            raise _api_error(r)
        data = save_raw(con, run_id, "/v1/vintage", r)
        rows = validate_vintage_rows(data)
        with con:
            con.executemany(
                "INSERT INTO vintage_backfill (run_id, source, product_id, cohort_month, mob, n_loans, ever30_pct, "
                "ever60_pct, ever90_pct) VALUES (?, 'backfill', ?, ?, ?, ?, ?, ?, ?)",
                [(run_id,) + tuple(x[f] for f in settings.VINTAGE_FIELDS) for x in rows])
        finish_run(con, run_id, "ok", len(rows), f"vintage backfill: {len(rows)} rows (history before collection)",
                   api_version)
        return {"run_id": run_id, "status": "ok", "rows": len(rows)}
    except Exception as e:
        con.rollback()
        finish_run(con, run_id, "failed", 0, safe(e), api_version)
        return {"run_id": run_id, "status": "failed", "rows": 0, "note": safe(e)}


def ping(client: httpx.Client) -> dict:
    """Health and token check only: nothing is collected, nothing is written to collection_run."""
    out = {"health": "failed", "token": "not checked"}
    try:
        out["api_version"] = check_health(client)
        out["health"] = "ok"
        if not settings.api_token():
            out["token"] = "CW2_API_TOKEN is not set"
            return out
        r = _get(client, "/v1/ping")
        out["token"] = "ok" if r.status_code == 200 else f"rejected ({r.status_code})"
    except Exception as e:
        out["error"] = safe(e)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--backfill", action="store_true", help="one-off load of /v1/vintage into vintage_backfill")
    g.add_argument("--ping", action="store_true", help="check /health and the token only")
    p.add_argument("--db", default=str(settings.project_db()))
    p.add_argument("--api-url", default=settings.api_url())
    a = p.parse_args(argv)
    with httpx.Client(base_url=a.api_url) as client:
        if a.ping:
            print(json.dumps(ping(client), ensure_ascii=False))
            return 0
        con = connect(a.db)
        apply_schema(con)
        res = collect_backfill(con, client) if a.backfill else collect_daily(con, client)
        con.close()
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["status"] in ("ok", "duplicate") else 1


if __name__ == "__main__":
    raise SystemExit(main())
