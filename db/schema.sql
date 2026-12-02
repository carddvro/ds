-- CW2 project database (SQLite >= 3.37). Applies to an empty database in one command:
--   py -m db.apply_schema            (or: sqlite3 data/cw2.db < db/schema.sql)
-- Idempotent: every object is created with IF NOT EXISTS.
-- Journals are append-only: triggers forbid deleting rows and rewriting finished collection runs.

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- reference
CREATE TABLE IF NOT EXISTS products (
    product_id  INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL
) STRICT;

INSERT OR IGNORE INTO products (product_id, name) VALUES
    (4,  'consumer loan'),
    (24, 'mortgage'),
    (34, 'car loan'),
    (51, 'microloan');

-- ---------------------------------------------------------------- collection runs
CREATE TABLE IF NOT EXISTS collection_run (
    run_id         TEXT    PRIMARY KEY,
    started_at     TEXT    NOT NULL CHECK (datetime(started_at) IS NOT NULL),
    finished_at    TEXT             CHECK (finished_at IS NULL OR finished_at >= started_at),
    status         TEXT    NOT NULL CHECK (status IN ('running', 'ok', 'duplicate', 'failed')),
    source         TEXT    NOT NULL CHECK (source IN ('daily', 'backfill')),
    rows           INTEGER NOT NULL DEFAULT 0 CHECK (rows >= 0),
    api_version    TEXT,
    snapshot_date  TEXT             CHECK (snapshot_date IS NULL OR date(snapshot_date) IS snapshot_date),
    note           TEXT,
    CHECK ((status = 'running') = (finished_at IS NULL))
) STRICT;

CREATE INDEX IF NOT EXISTS ix_run_started ON collection_run (started_at);

-- a run may only move from 'running' to a final status, once; nothing is deleted
CREATE TRIGGER IF NOT EXISTS trg_run_final_only
BEFORE UPDATE ON collection_run
WHEN OLD.status <> 'running' OR NEW.run_id <> OLD.run_id OR NEW.started_at <> OLD.started_at
     OR NEW.source <> OLD.source
BEGIN
    SELECT RAISE(ABORT, 'collection_run is append-only: a finished run cannot be changed');
END;

CREATE TRIGGER IF NOT EXISTS trg_run_no_delete
BEFORE DELETE ON collection_run
BEGIN
    SELECT RAISE(ABORT, 'collection_run is append-only');
END;

-- ---------------------------------------------------------------- daily cohort status (primary data)
CREATE TABLE IF NOT EXISTS cohort_status (
    snapshot_date  TEXT    NOT NULL CHECK (date(snapshot_date) IS snapshot_date),
    product_id     INTEGER NOT NULL REFERENCES products (product_id),
    cohort_month   TEXT    NOT NULL CHECK (date(cohort_month) IS cohort_month AND substr(cohort_month, 9, 2) = '01'),
    cohort_age     INTEGER NOT NULL CHECK (cohort_age >= 0),
    n_issued       INTEGER NOT NULL CHECK (n_issued >= 30),
    n_active       INTEGER NOT NULL CHECK (n_active >= 0 AND n_active <= n_issued),
    n_dpd_1_30     INTEGER NOT NULL CHECK (n_dpd_1_30 >= 0),
    n_dpd_31_60    INTEGER NOT NULL CHECK (n_dpd_31_60 >= 0),
    n_dpd_61_plus  INTEGER NOT NULL CHECK (n_dpd_61_plus >= 0),
    run_id         TEXT    NOT NULL REFERENCES collection_run (run_id),
    CHECK (n_dpd_1_30 + n_dpd_31_60 + n_dpd_61_plus <= n_active),
    CHECK (cohort_month <= snapshot_date),
    PRIMARY KEY (snapshot_date, product_id, cohort_month)
) STRICT;

CREATE INDEX IF NOT EXISTS ix_cs_snapshot ON cohort_status (snapshot_date);
CREATE INDEX IF NOT EXISTS ix_cs_product  ON cohort_status (product_id);
CREATE INDEX IF NOT EXISTS ix_cs_run      ON cohort_status (run_id);

-- ---------------------------------------------------------------- one-off backfill (history before collection)
CREATE TABLE IF NOT EXISTS vintage_backfill (
    run_id        TEXT    NOT NULL REFERENCES collection_run (run_id),
    source        TEXT    NOT NULL DEFAULT 'backfill' CHECK (source = 'backfill'),
    product_id    INTEGER NOT NULL REFERENCES products (product_id),
    cohort_month  TEXT    NOT NULL CHECK (date(cohort_month) IS cohort_month AND substr(cohort_month, 9, 2) = '01'),
    mob           INTEGER NOT NULL CHECK (mob BETWEEN 1 AND 12),
    n_loans       INTEGER NOT NULL CHECK (n_loans >= 30),
    ever30_pct    REAL    NOT NULL CHECK (ever30_pct BETWEEN 0 AND 100),
    ever60_pct    REAL    NOT NULL CHECK (ever60_pct BETWEEN 0 AND 100),
    ever90_pct    REAL    NOT NULL CHECK (ever90_pct BETWEEN 0 AND 100),
    CHECK (ever90_pct <= ever60_pct + 1e-9 AND ever60_pct <= ever30_pct + 1e-9),
    PRIMARY KEY (product_id, cohort_month, mob)
) STRICT;

CREATE INDEX IF NOT EXISTS ix_vb_product ON vintage_backfill (product_id);

-- ---------------------------------------------------------------- API request log (written by the API)
CREATE TABLE IF NOT EXISTS api_request_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT    NOT NULL CHECK (datetime(ts) IS NOT NULL),
    method       TEXT    NOT NULL,
    endpoint     TEXT    NOT NULL,
    params       TEXT,                       -- query string only; the Authorization header is never stored
    rows         INTEGER CHECK (rows IS NULL OR rows >= 0),
    status_code  INTEGER NOT NULL,
    duration_ms  REAL    NOT NULL CHECK (duration_ms >= 0),
    api_version  TEXT
) STRICT;

CREATE INDEX IF NOT EXISTS ix_req_ts ON api_request_log (ts);

-- ---------------------------------------------------------------- raw API responses
CREATE TABLE IF NOT EXISTS raw_response (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       TEXT    NOT NULL REFERENCES collection_run (run_id),
    received_at  TEXT    NOT NULL CHECK (datetime(received_at) IS NOT NULL),
    endpoint     TEXT    NOT NULL,
    http_status  INTEGER NOT NULL,
    body         TEXT    NOT NULL CHECK (json_valid(body))
) STRICT;

CREATE INDEX IF NOT EXISTS ix_raw_run ON raw_response (run_id);

-- append-only data and journals
CREATE TRIGGER IF NOT EXISTS trg_cs_no_update  BEFORE UPDATE ON cohort_status    BEGIN SELECT RAISE(ABORT, 'cohort_status is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_cs_no_delete  BEFORE DELETE ON cohort_status    BEGIN SELECT RAISE(ABORT, 'cohort_status is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_vb_no_update  BEFORE UPDATE ON vintage_backfill BEGIN SELECT RAISE(ABORT, 'vintage_backfill is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_vb_no_delete  BEFORE DELETE ON vintage_backfill BEGIN SELECT RAISE(ABORT, 'vintage_backfill is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_req_no_update BEFORE UPDATE ON api_request_log  BEGIN SELECT RAISE(ABORT, 'api_request_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_req_no_delete BEFORE DELETE ON api_request_log  BEGIN SELECT RAISE(ABORT, 'api_request_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_raw_no_update BEFORE UPDATE ON raw_response     BEGIN SELECT RAISE(ABORT, 'raw_response is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_raw_no_delete BEFORE DELETE ON raw_response     BEGIN SELECT RAISE(ABORT, 'raw_response is append-only'); END;

-- ---------------------------------------------------------------- analysis views
-- shares of delinquency buckets: of active loans, and active share of issued loans
CREATE VIEW IF NOT EXISTS v_bucket_share AS
SELECT snapshot_date, product_id, cohort_month, cohort_age, n_issued, n_active,
       1.0 * n_active / n_issued                                              AS active_share,
       CASE WHEN n_active > 0 THEN 1.0 * (n_active - n_dpd_1_30 - n_dpd_31_60 - n_dpd_61_plus) / n_active END
                                                                              AS current_share,
       CASE WHEN n_active > 0 THEN 1.0 * n_dpd_1_30    / n_active END         AS dpd_1_30_share,
       CASE WHEN n_active > 0 THEN 1.0 * n_dpd_31_60   / n_active END         AS dpd_31_60_share,
       CASE WHEN n_active > 0 THEN 1.0 * n_dpd_61_plus / n_active END         AS dpd_61_plus_share
FROM cohort_status;

-- day-to-day movement between buckets: change of each bucket since the previous collected snapshot of the same cohort.
-- The data are aggregates, so these are net flows (inflow minus outflow), not loan-level transitions.
CREATE VIEW IF NOT EXISTS v_bucket_change AS
WITH s AS (
    SELECT c.*,
           n_active - n_dpd_1_30 - n_dpd_31_60 - n_dpd_61_plus AS n_current,
           LAG(snapshot_date) OVER w  AS prev_snapshot_date,
           LAG(n_active)      OVER w  AS prev_active,
           LAG(n_active - n_dpd_1_30 - n_dpd_31_60 - n_dpd_61_plus) OVER w AS prev_current,
           LAG(n_dpd_1_30)    OVER w  AS prev_dpd_1_30,
           LAG(n_dpd_31_60)   OVER w  AS prev_dpd_31_60,
           LAG(n_dpd_61_plus) OVER w  AS prev_dpd_61_plus
    FROM cohort_status c
    WINDOW w AS (PARTITION BY product_id, cohort_month ORDER BY snapshot_date)
)
SELECT snapshot_date, prev_snapshot_date, product_id, cohort_month, cohort_age,
       CAST(julianday(snapshot_date) - julianday(prev_snapshot_date) AS INTEGER) AS days_between,
       n_active      - prev_active        AS d_active,
       n_current     - prev_current       AS d_current,
       n_dpd_1_30    - prev_dpd_1_30      AS d_dpd_1_30,
       n_dpd_31_60   - prev_dpd_31_60     AS d_dpd_31_60,
       n_dpd_61_plus - prev_dpd_61_plus   AS d_dpd_61_plus
FROM s
WHERE prev_snapshot_date IS NOT NULL;
