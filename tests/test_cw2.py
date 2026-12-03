"""Tests on the synthetic sample only (no access to the bank is needed)."""
import sqlite3

import pytest

from conftest import TOKEN, make_client
from db import apply_schema, connect

GOOD = {"snapshot_date": "2026-01-30", "product_id": 4, "cohort_month": "2025-06-01", "cohort_age": 7,
        "n_issued": 100, "n_active": 80, "n_dpd_1_30": 5, "n_dpd_31_60": 3, "n_dpd_61_plus": 2}


def _run(con, run_id="r1"):
    con.execute("INSERT INTO collection_run (run_id, started_at, status, source) VALUES (?, '2026-01-31 08:45:00', "
                "'running', 'daily')", (run_id,))


def _insert(con, row, run_id="r1"):
    cols = list(row) + ["run_id"]
    con.execute(f"INSERT INTO cohort_status ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                list(row.values()) + [run_id])


# ------------------------------------------------------------------ schema
def test_schema_applies_to_empty_db_and_is_idempotent(project_db):
    con = connect(project_db)
    apply_schema(con)
    apply_schema(con)
    names = {r[0] for r in con.execute("SELECT name FROM sqlite_master")}
    for t in ("products", "collection_run", "cohort_status", "vintage_backfill", "api_request_log", "raw_response",
              "v_bucket_share", "v_bucket_change"):
        assert t in names
    assert con.execute("SELECT count(*) FROM products").fetchone()[0] == 4


# ------------------------------------------------------------------ constraints
@pytest.mark.parametrize("change", [
    {"n_active": 120},                                   # active > issued
    {"n_dpd_1_30": 50, "n_dpd_31_60": 40},               # buckets > active
    {"n_dpd_61_plus": -1},                               # negative counter
    {"n_issued": 29, "n_active": 20},                    # small cell
    {"product_id": 99},                                  # unknown product (foreign key)
    {"cohort_month": "2025-06-15"},                      # not the first day of a month
    {"cohort_month": "2026-02-01"},                      # cohort after the snapshot
    {"snapshot_date": "30.01.2026"},                     # not an ISO date
])
def test_constraints_reject_bad_rows(project_db, change):
    con = connect(project_db)
    apply_schema(con)
    _run(con)
    _insert(con, GOOD)
    with pytest.raises(sqlite3.IntegrityError):
        _insert(con, {**GOOD, "cohort_month": "2025-05-01", **change})


def test_journals_are_append_only(project_db):
    con = connect(project_db)
    apply_schema(con)
    _run(con)
    _insert(con, GOOD)
    con.execute("UPDATE collection_run SET status = 'ok', finished_at = '2026-01-31 08:45:05' WHERE run_id = 'r1'")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE collection_run SET started_at = '2026-01-01 00:00:00' WHERE run_id = 'r1'")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("DELETE FROM cohort_status")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("DELETE FROM collection_run")


def test_validator_rejects_extra_field_and_small_cell():
    from collector.validate import ValidationError, validate_cohort_rows
    with pytest.raises(ValidationError):
        validate_cohort_rows({"snapshot_date": GOOD["snapshot_date"], "rows": [{**GOOD, "extra": 1}]})
    with pytest.raises(ValidationError):
        validate_cohort_rows({"snapshot_date": GOOD["snapshot_date"], "rows": [{**GOOD, "n_issued": 10,
                                                                                "n_active": 5}]})
    assert len(validate_cohort_rows({"snapshot_date": GOOD["snapshot_date"], "rows": [GOOD]})) == 1


# ------------------------------------------------------------------ API
def test_api_without_token_is_401(sample_db, project_db):
    c = make_client(sample_db, project_db)
    assert c.get("/health").status_code == 200
    for path in ("/v1/cohort-status", "/v1/vintage", "/v1/ping"):
        assert c.get(path).status_code == 401
        assert c.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    ok = c.get("/v1/cohort-status", headers={"Authorization": f"Bearer {TOKEN}"})
    assert ok.status_code == 200
    assert all(r["n_issued"] >= 30 and len(r) == 9 for r in ok.json()["rows"])
    log = sqlite3.connect(project_db).execute("SELECT count(*), sum(status_code = 401) FROM api_request_log").fetchone()
    assert log == (8, 6)                                  # every request is logged
    text = " ".join(str(r) for r in sqlite3.connect(project_db).execute("SELECT * FROM api_request_log"))
    assert TOKEN not in text and "wrong" not in text      # the token is never stored


def test_api_without_server_token_fails_closed(sample_db, project_db):
    c = make_client(sample_db, project_db, token="")
    assert c.get("/v1/cohort-status", headers={"Authorization": "Bearer anything"}).status_code == 503


# ------------------------------------------------------------------ collector
def test_collector_is_idempotent(sample_db, project_db, env_token):
    from collector.collect import collect_backfill, collect_daily
    con = connect(project_db)
    apply_schema(con)
    c1 = make_client(sample_db, project_db, asof="2026-01-28")
    r1 = collect_daily(con, c1, check_window=False)
    r2 = collect_daily(con, c1, check_window=False)                     # same snapshot again
    c2 = make_client(sample_db, project_db, asof="2026-01-29")
    r3 = collect_daily(con, c2, check_window=False)                     # next day
    assert (r1["status"], r2["status"], r3["status"]) == ("ok", "duplicate", "ok")
    assert r2["rows"] == 0 and r1["rows"] == r3["rows"] == 48
    assert con.execute("SELECT count(*) FROM cohort_status").fetchone()[0] == 96
    assert con.execute("SELECT count(*) FROM raw_response").fetchone()[0] == 2      # nothing stored for the duplicate
    b1, b2 = collect_backfill(con, c2, check_window=False), collect_backfill(con, c2, check_window=False)
    assert (b1["status"], b2["status"]) == ("ok", "duplicate")
    assert con.execute("SELECT count(DISTINCT source) FROM vintage_backfill").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM v_bucket_change").fetchone()[0] == 48


def test_collector_failures_are_recorded(sample_db, project_db, env_token, monkeypatch):
    import datetime as dt

    import httpx

    from collector import collect
    con = connect(project_db)
    apply_schema(con)
    down = httpx.Client(base_url="http://127.0.0.1:9", timeout=1)          # nothing listens there
    r = collect.collect_daily(con, down, check_window=False)
    assert r["status"] == "failed" and "health" in r["note"]
    assert not collect.in_window(dt.datetime(2026, 1, 5, 12, 0))
    assert collect.in_window(dt.datetime(2026, 1, 5, 8, 45))
    monkeypatch.delenv("CW2_API_TOKEN")
    r = collect.collect_daily(con, make_client(sample_db, project_db), check_window=False)
    assert r["status"] == "failed" and "CW2_API_TOKEN" in r["note"]
    st = [x[0] for x in con.execute("SELECT status FROM collection_run")]
    assert st == ["failed", "failed"]


def test_backfill_waits_for_a_running_daily_collection(sample_db, project_db, env_token, monkeypatch):
    import threading

    from collector import collect
    con = connect(project_db)
    apply_schema(con)
    daily = collect.start_run(con, "daily")                              # the 08:45 run is still running
    assert collect.wait_for_other_runs(con, check_window=False, poll_s=0.02, max_wait_s=0.1) != ""
    threading.Timer(0.2, lambda: collect.finish_run(connect(project_db), daily, "ok", 0, "done")).start()
    assert collect.wait_for_other_runs(con, check_window=False, poll_s=0.02, max_wait_s=5) == ""   # free after it ends
    daily2 = collect.start_run(con, "daily")
    monkeypatch.setattr(collect, "wait_for_other_runs",
                        lambda c, w=True: "another collector run was still running after 0 min")
    r = collect.collect_backfill(con, make_client(sample_db, project_db), check_window=False)
    assert r["status"] == "failed" and "still running" in r["note"]
    assert con.execute("SELECT count(*) FROM vintage_backfill").fetchone()[0] == 0
    collect.finish_run(con, daily2, "ok")
