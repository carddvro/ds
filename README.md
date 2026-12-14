# CW2 — daily collection of loan cohort status (UDE5014CM)

A small data-collection system: a **read-only API** over an in-house credit warehouse, a **collector** that calls it
every working day and stores the answers in a **project database**, and journals that show when every value was collected.

> **Two kinds of data are in this repository, kept apart:**
> * `sample/` — **synthetic** numbers from a toy random model (`sample/make_synthetic.py`), used only by the tests and
>   the offline demo. They are not bank data, were not copied from bank data and were not tuned to it.
> * `evidence/` — a **snapshot of the real collected data, forecasts and logs** (cohort-level aggregates only, no loan
>   keys, no personal fields), made by `tools/export_evidence.py` with in-house names replaced by neutral ones.
>   See [Evidence snapshot](#evidence-snapshot).
>
> The live project database (`data/`), raw logs (`results/`) and local settings (`local/`) stay git-ignored.

## Why daily collection

Monthly risk marts change once a month, so collecting them daily would store the same numbers again and again.
The collected series is the **daily state of loan cohorts**: for every product and monthly cohort of issued loans,
how many loans are still active today and how many are 1–30, 31–60 and 61+ days past due. This series exists nowhere
else — it is created only by collecting it day after day.

One row of the API answer (9 fields):

| field | meaning |
|---|---|
| `snapshot_date` | date of the source snapshot |
| `product_id` | loan product (4 consumer loan, 24 mortgage, 34 car loan, 51 microloan) |
| `cohort_month` | month of issue (first day) |
| `cohort_age` | months from `cohort_month` to `snapshot_date` |
| `n_issued` | loans issued in the cohort |
| `n_active` | loans still active on `snapshot_date` |
| `n_dpd_1_30`, `n_dpd_31_60`, `n_dpd_61_plus` | active loans by days past due (0 = current, not in a bucket) |

Cells with fewer than 30 loans are neither served nor stored. Only aggregates leave the warehouse — no loan keys.

The history before the start of collection is loaded **once** as a backfill of vintage shares
(ever 30/60/90 days past due by month on book) and is stored separately (`vintage_backfill`, `source = 'backfill'`).

## Architecture

```
 in-house warehouse (read-only views)          work computer only
 ┌────────────────────────────┐   SQL    ┌──────────────────────────┐  HTTP 127.0.0.1:8765  ┌────────────────────┐
 │ cohort status view          │ ◄─────── │ API (FastAPI)            │ ◄──────────────────── │ collector          │
 │ load state view             │          │  data_source: Trino      │   Bearer token        │  collect.py        │
 │ vintage view                │          │  (tests/demo: SQLite)    │                       │  08:45 Mon–Fri     │
 └────────────────────────────┘          │  -> api_request_log      │                       └─────────┬──────────┘
                                          └──────────────────────────┘                                 ▼
                                                                                  project database (SQLite, data/cw2.db)
                                                                                  collection_run · cohort_status
                                                                                  vintage_backfill · raw_response
                                                                                  api_request_log · analysis views
```

| folder | content |
|---|---|
| `api/` | `main.py` — endpoints `/health`, `/v1/ping`, `/v1/cohort-status`, `/v1/vintage`; token check; request log |
| `data_source/` | source layer: `TrinoSource` (in-house, read-only) and `SQLiteSource` (synthetic sample) |
| `collector/` | `collect.py` — daily collection, `--backfill`, `--ping`; `validate.py` — checks of answers |
| `db/` | `schema.sql` — tables, constraints, append-only triggers, analysis views; `apply_schema.py` |
| `sample/` | `make_synthetic.py`, `cw2_synthetic.db` + CSV, `demo.py` |
| `tests/` | `pytest` tests on the synthetic sample |
| `tools/` | `check_clean.py` — check that nothing private is about to be committed; `make_public_log.py` — public copy of the journal |
| `COLLECTION_LOG_public.md` | public copy of the local collection journal (in-house names replaced, dates, statuses and numbers unchanged) |

### Project database

* `products` — reference; `collection_run` — one row per collector run (`ok` / `duplicate` / `failed`,
  `daily` / `backfill`, real start and finish time); `cohort_status` — the collected series, key
  (`snapshot_date`, `product_id`, `cohort_month`); `vintage_backfill`; `api_request_log`; `raw_response` (raw JSON).
* `CHECK` constraints: non-negative counters, buckets ≤ active ≤ issued, issued ≥ 30, ISO dates, cohort ≤ snapshot.
* Journals are append-only: triggers forbid deleting rows and changing a finished run.
* Views: `v_bucket_share` (shares of buckets), `v_bucket_change` (day-to-day net change of every bucket).

### Honest journals

Every row carries the real time of the real event. Nothing is back-dated; finished runs cannot be edited.
A snapshot that is already stored gives `duplicate` and writes nothing (weekends, holidays).
If the source load is incomplete, the API answers 503 and the collector records `failed`: the database keeps the last
complete state. The collector only calls the API inside the approved collection window (default 08:00–09:00).

## Run on the synthetic sample (no bank access needed)

```
pip install -r requirements.txt
py sample/make_synthetic.py                 # (re)creates sample/cw2_synthetic.db and CSV
py -m pytest                                # tests
py sample/demo.py --days 5                  # 5 days of collection + backfill into data/demo.db, in one process
```

Real HTTP on the sample (Windows `cmd`):

```
set CW2_DB=data\demo_http.db
set CW2_API_TOKEN=demo-token-synthetic-only
set CW2_SAMPLE_ASOF=2026-01-28
py -m uvicorn api.main:app --host 127.0.0.1 --port 8765
```

second window, same `CW2_DB` and `CW2_API_TOKEN`:

```
py -m collector.collect --ping
set CW2_COLLECT_WINDOW=00:00-23:59
py -m collector.collect
py -m collector.collect                     # again: duplicate
py -m collector.collect --backfill
```

The one-off backfill waits while a daily collection is still running (at most until the end of the window), so the two
never write to the project database at the same time.

## Reproduce without bank access

Everything below runs from a fresh clone on the synthetic sample and the published `evidence/`. No connection to the
bank is needed. Windows, Python launcher `py`, run from the repository root:

```
git clone https://github.com/carddvro/ds.git
cd ds
py -m pip install -r requirements.txt
py -m db.apply_schema                       # creates the project database schema (data/cw2.db)
py -m pytest -q                             # all tests: collector/API/database (sample) and MOB6 analysis
py sample/demo.py --days 5                  # 5 days of collection + backfill on the synthetic sample
py sql/run_queries.py                       # SQL queries q1–q6 -> sql/results/*.csv
py analysis/mob6_compare.py                 # MOB6 analysis on evidence/collected/vintage_backfill.csv -> results/mob6/
```

> **Note on `analysis/mob6_compare.py`.** Each run writes a **new** prospective-forecast file
> `results/mob6/prospective_predictions_<date>_<time>.csv` stamped with the time of that run. It also rewrites the
> retrospective backtest, `metrics_mob6.json` and the figures `report/figures/mob6_*.png`, which come out the same
> apart from `created_at` (checked on a clean clone; the script hash `script_sha256_12` stays `3aa709af3559` because
> `.gitattributes` keeps `analysis/` with LF line ends). The original
> prospective forecasts made before their outcomes were known are in
> **`results/mob6/prospective_predictions_20261214_112618.csv`** (created 2026-12-14 11:26:06 +05:00). They are listed
> in `docs/PREDICTIONS_REGISTER.csv`. A file from a later run is a reproduction, not a new forecast. The tested commit and
> results of this sequence are in `docs/REPRODUCTION.md`.

## What works only inside the bank

`CW2_DATA_SOURCE=trino` reads the in-house views through the organisation's connection-profile helper
(`db_profiles.py`, not part of this repository). Names of catalog, schema and views come only from environment variables
(`CW2_SRC_SCHEMA`, `CW2_SRC_COHORT_VIEW`, `CW2_SRC_STATE_VIEW`, `CW2_SRC_VINTAGE_VIEW`, `CW2_TRINO_PROFILE`,
`CW2_PROFILES_DIR`; see `settings.py`). The daily source refresh, the views and the Windows scheduled tasks are
in-house and are not published.

## Evidence snapshot

`evidence/` is rebuilt by `py tools/export_evidence.py` (the project database is opened read-only).
`evidence/MANIFEST.csv` lists every file with its row count, SHA-256, source and export time.

| folder | content | what it is |
|---|---|---|
| `evidence/collected/cohort_status.csv` | daily cohort status: product × issue month, issued / active / 1–30 / 31–60 / 61+ days past due | **primary data**: collected by this system through the API, one snapshot per working day since 2026-12-04 |
| `evidence/collected/collection_run.csv` | every collector run: start, finish, status (ok / duplicate / failed), rows, snapshot date, reason | provenance of the primary data, failures included |
| `evidence/collected/api_request_log.csv`, `raw_response.jsonl` | every API request and every raw API answer | audit trail |
| `evidence/collected/vintage_backfill.csv` | ever 30/60/90 by month on book, loaded once on 2026-12-04 | **history before collection started — not primary data** |
| `evidence/forecast/` | latest monthly NPL forecast (ever60 at 3 months on book) and backtest, cohort level | model output (see below) |
| `evidence/logs/` | model pipeline run journal (append-only), per-query statistics, daily collector / loader / API logs, clean checks | what ran, when and with what result |

**Where the forecast comes from.** The NPL model (logistic regression and a cohort baseline) was trained on 2026-11-29
on a loan-level table built directly from the in-house warehouse, *before* this collector existed (2026-12-04). The
collector does not feed the model: its series is used to monitor the forecast while the cohorts mature. The model code
is published in [`model_pipeline/`](model_pipeline/README.md): a copy with in-house names replaced, runnable only inside the bank.

**Known gaps in the primary series** (all recorded in `collection_run.csv` and `COLLECTION_LOG_public.md`):
03.12 no API token; 05.12 computer off, nothing ran; 07.12 API not running; 08.12 public holiday (no source snapshot);
08–09.12 source database refused connections (UCP-29), so the 2026-12-07 state was never collected.

## Security

* The API listens on `127.0.0.1` only; token from `CW2_API_TOKEN` only — never printed, logged or committed.
* Without a token: 401; if the server has no token configured: 503 (fail closed).
* `tools/check_clean.py` runs before every commit: no private folders, user paths, tokens or in-house names.

## Before every commit

```
py tools/make_public_log.py     # rebuild COLLECTION_LOG_public.md from the local COLLECTION_LOG.md
py tools/export_evidence.py     # rebuild evidence/ (collected data, forecasts, logs) without in-house names
py tools/export_model_code.py   # rebuild model_pipeline/ (model code and conclusions) without in-house names
py tools/check_clean.py         # must print RESULT: CLEAN
py -m pytest
```

The journal itself (`COLLECTION_LOG.md`) stays on the work computer; only its public copy is committed.
