# Checkpoints

> Теги поставлены 14.12 на существующие коммиты; по разрешению Module Leader проект опубликован целиком.
> (The tags were set on 14.12 on existing commits. With the Module Leader's permission, the whole project is published.)

The tags `cp1`–`cp4` are annotated tags on commits that already existed. They were not created at the dates below; the
dates are the commits' own author dates, unchanged by the history rewrite (`docs/HISTORY_REWRITE.md`).
The hashes are the post-rewrite ones; the old hashes are in brackets.

Tests for cp1–cp3 were run on 2026-12-14 at about 12:01 +05:00. Each ran in a temporary `git worktree` of that commit,
with Python 3.14.7, `py -m pytest -q`. `py -m db.apply_schema` and `py sample/demo.py --days 5` were also run there; both
finished without error at every checkpoint.

| tag | commit | date | brief checkpoint (LO) |
|---|---|---|---|
| `cp1` | `35ea29fc5c250e5c7786924abd5af15d38c1c3f2` (old `54b0ef9`) | 2026-12-02 19:48 | 1: lifecycle and collection MVP (LO1, LO2) |
| `cp2` | `c51ea0581be77758c48b16f2252c72d33c18b0bf` (old `7b06d2b`) | 2026-12-07 14:01 | 2: database, reliable collection, data quality (LO2) |
| `cp3` | `fe67b8db61a23bba6223117fd36c04c4784fb7c6` (old `a6afee8`) | 2026-12-11 20:39 | 3: statistical analysis (LO5) |
| `cp4` | the last commit of `main` that contains this file | 2026-12-14 | 4: integrated system (LO1, LO2, LO5) |

## cp1: collection MVP (`35ea29f`)

- **What it can do:**
  - a read-only API over the warehouse views (aggregates only, cells under 30 suppressed);
  - a collector with a collection window, duplicate detection and raw-response storage;
  - the SQLite project database with constraints and append-only triggers;
  - a synthetic sample and an offline demo.
- **Not yet:** live collection (it started on 2026-12-04), the public journal, evidence and analysis.
- **Run:** `py -m pip install -r requirements.txt`, `py -m db.apply_schema`, `py -m pytest -q`,
  `py sample/demo.py --days 5`
- **Test result:** **15 passed**, 3 warnings.

## cp2: reliable collection (`c51ea05`)

- **What it can do:** everything in cp1, plus:
  - the backfill waits for a running daily collection;
  - the clean check also looks for the API token;
  - the public collection journal (`COLLECTION_LOG_public.md`) covers the first collection of 04.12, the missed runs and
    the API autostart on weekdays at 07:00.
- **Collected by then** (5 runs):
  - one daily snapshot, 2026-12-03, collected on 04.12 at 08:45 (88 rows);
  - the backfill, 717 rows;
  - failed runs on 03.12 (token not set) and 07.12 (API down).
  - `evidence/collected/collection_run.csv` in later commits holds the full run list.
- **Run:** as cp1.
- **Test result:** **16 passed**, 3 warnings.

## cp3: model and evidence (`fe67b8d`)

- **What it can do:** everything in cp2, plus:
  - `evidence/`: collected data, forecasts and logs as cohort aggregates, with a SHA-256 manifest;
  - `model_pipeline/`: the sanitised copy of the loan-level ever-60+@MOB3 model, version 1. It contains the data build,
    backtest, model choice, intervals and the written conclusions (`model_pipeline/docs/`).
- **Statistical work at this point:** the version 1 model and its hold-out evaluation (`CONCLUSIONS_model.md`). The
  approved MOB6 comparison (B0/M1/M2, hypothesis tests, robustness) was added after this checkpoint, on 2026-12-14
  (cp4).
- **Run:** as cp1. `model_pipeline/` runs only inside the bank.
- **Test result:** **16 passed**, 3 warnings.

## cp4: integrated system (last commit of `main` containing this file)

- **What it can do:** everything in cp3, plus:
  - the MOB6 analysis: `analysis/mob6_compare.py`, `sql/q1–q6`, `tests/test_mob6.py`, `results/mob6/`,
    `report/figures/mob6_*`;
  - evidence up to 2026-12-14;
  - `docs/` (approval and data plan, predictions register, decisions, LO evidence map, AI use record, history rewrite,
    reproduction).
- **Run and check:** `docs/REPRODUCTION.md` gives the full command sequence from a clean clone and its results:
  24 tests passed, and the MOB6 outputs were reproduced.
