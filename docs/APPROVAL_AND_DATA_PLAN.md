# Approval and data plan

Recorded 2026-12-14. Times are local (UTC+05:00). Products use their public names: microloan (51), consumer loan (4),
mortgage (24), car loan (34).

## 1. Project-specific approval (Module Leader)

The text below is verbatim. The author supplied it on 2026-12-14 for this record.

> Dear Otabek,
> Approved. For your CW2 project, you may combine the existing authorised bank data with newly collected observations. Historical records may be used in the main analysis, model training and retrospective evaluation.
> You may therefore retain your MOB6 forecasting objective and the B0, M1 and M2 comparison. The historical records provide a longer sequence of completed loan-cohort outcomes for developing and evaluating the models. Measure whether the additional history improves accuracy through your model comparisons.
> Please follow these requirements:
> 1. Document both data sources clearly. Identify the historical import and the observations collected after approval. Record their coverage, source, import or collection timestamps, revisions and permissions. Continue operating your own collector and demonstrate how new observations pass through validation, storage, analysis and the dashboard.
> 2. Preserve chronological validation. At each simulated forecast date, use only features and training outcomes that would have been available then. Fit preprocessing and select model settings within the training period. Compare all three methods on the same eligible forecast origins. Where historical report versions cannot establish past availability, explain that limitation explicitly.
> 3. Separate historical backtesting from new forecasts. Label reconstructed historical predictions as retrospective. Save new predictions with their actual creation time, model version and forecast horizon before their outcomes become available. A prediction created in November must not be described as having been issued at MOB2 in July–October.
> 4. Keep the assessment calendar realistic. The deadline remains 14 December 2026. Include new outcomes available before your final analysis cutoff; leave later outcomes marked as pending. The 31 December outcomes belong to future work. The limited number of new MOB6 outcomes should be reported honestly, alongside the larger historical evaluation.
> 5. Complete the methodological and implementation corrections. Account for dependence between products and successive months, use the correct forecast horizon, and report uncertainty. Correct the SQL and snapshot-selection issues, preserve revision history, and handle zero denominators and predicted rates outside the valid range. Include at least three meaningful robustness checks.
> 6. Provide authorised, reproducible assessment evidence. Ensure bank permission covers the assessment snapshot, assessor access and any external processing. Submit the working database and pipeline, at least five useful SQL queries, five visualisations, eight meaningful tests, four runnable checkpoint states, the LO1/LO2/LO5 evidence map and AI-use record. Reproduction must work without bank credentials.
> Please record this project-specific permission and the updated data plan in your proposal and repository. You may proceed on this basis.
> A significant result or improvement over the baseline is not required to pass. Assessment will depend on the quality of your implementation, evaluation, report, reproducibility and viva.
> Kind regards,
> Sanjar Bekov

## 2. Source A: historical import

### A1. Vintage history used by the main MOB6 analysis

| item | value | evidence |
|---|---|---|
| what | ever-30+/60+/90+ rates by product × issue month × month on book (MOB) | `evidence/collected/vintage_backfill.csv` |
| how | one-off backfill through the project's own read-only API | collector run `20261204_085001_c74606` |
| when | 2026-12-04 08:50:01–08:50:10 | `evidence/collected/collection_run.csv` |
| rows | 717 | same; `evidence/MANIFEST.csv` |
| coverage | 4 products; issue months 2025-01…2026-10 (microloan from 2025-07); MOB 1–12 | the CSV itself (`product_id`, `cohort_month`, `mob`) |
| state | the latest month-end state of each cohort as of the end of November 2026 (`analysis/mob6_compare.py`, `prospective()`) | |
| use | main analysis: labels (ever-90+ at MOB6), features (ever-30+ at MOB1, MOB2), retrospective backtest | `analysis/mob6_compare.py`, `results/mob6/` |

### A2. Loan-level extract for the extension model (ever-60+ at MOB3, version 1)

The extract was built inside the bank from the in-house warehouse. Only cohort aggregates leave the bank.

| step | time | result | evidence |
|---|---|---|---|
| environment check, first query | 2026-11-28 19:49:08 | ok | `evidence/logs/pipeline_run_log.csv` (S00) |
| loan history table T1 | 2026-11-28 21:03 – 2026-11-29 02:05:31 | 2,090,766 loans | same (S05b) |
| features at issue T2 | 2026-11-29 11:13:29–14:47:47 | 861,757 issues, 0 duplicate keys | same (S06d) |
| training table T3 | 2026-11-29 14:47:47–14:47:54 | 125,788 rows | same (S07) |
| **revision R01/R02**: day-by-day reload of mortgages without features | 2026-11-29 20:34–23:29:52 | features 861,757 → 867,958; mortgages 16,794 → 22,995; T3 125,788 → 131,989 | same (R01, R02) |
| version 1 frozen | 2026-11-30 08:48:24 | T3 131,989 rows; 20 forecasts; 50 backtest rows | `model_pipeline/docs/MANIFEST_v1.md` |
| **revision**: monthly rerun with new data | 2026-12-02 19:05:56–19:08:59 (run `20261202_190556_5888c6`) | T3 132,413 rows; last matured cohort 2026-08 | `evidence/logs/pipeline_run_log.csv`; `evidence/forecast/` |

Earlier versions are kept as backup tables inside the bank. The append-only run journal records every revision.

### A3. Permissions

- **Bank (CDO):** the data may be used inside the bank. The author states this permission. The repository holds no copy of the written permission. The only reference is the collection journal entry of 2026-12-02 (`COLLECTION_LOG_public.md`, section C8: publication decided "after agreement with the CDO"). **Open:** a written record that the bank's permission covers the assessment snapshot, assessor access and external processing, as the approval's requirement 6 asks. This file does not claim that coverage.
- **Module Leader:** the email in section 1.
- What leaves the bank: cohort-level aggregates only (no loan keys, no personal fields). `tools/check_clean.py` checks this before every commit.

### A4. Limitation: past availability cannot be proven

The bank does not keep past versions of its reporting data. Every historical figure, the vintage history and the extract alike, is the value as recomputed in November–December 2026. So nobody can prove which figures existed on a past date. Late corrections in the source would be invisible. The R01/R02 mortgage reload is one known case: 6,514 mortgages had no features at issue until the reload. The backtest enforces point-in-time availability by date arithmetic: a label for issue month c′ is used for issue month c only if c′ + 6 months ends on or before the end of c + 2 (`GAP`; assertion inside `backtest()`). It cannot enforce point-in-time values. Therefore every backtest prediction is labelled **retrospective** (`docs/PREDICTIONS_REGISTER.csv`).

## 3. Source B: new observations collected after approval

The collector (`collector/`, Windows Task Scheduler, Mon–Fri 08:45) reads the project API. The API serves the latest loaded snapshot. Results are stored in the project database (`data/cw2.db`, exported to `evidence/collected/`). Each run is logged in `collection_run`. A snapshot already stored is not stored twice (`duplicate`).

### B1. All collector runs (10)

| run_id | time | source | status | snapshot | rows |
|---|---|---|---|---|---|
| 20261203_084501_3d1de6 | 2026-12-03 08:45:01 | daily | failed: API token not set | — | 0 |
| 20261203_085001_372d23 | 2026-12-03 08:50:01 | backfill | failed: API token not set | — | 0 |
| 20261204_084501_dfde66 | 2026-12-04 08:45:01–04 | daily | ok | 2026-12-03 | 88 |
| 20261204_085001_c74606 | 2026-12-04 08:50:01–10 | backfill | ok (source A1) | — | 717 |
| 20261207_084501_9238f8 | 2026-12-07 08:45:01–03 | daily | failed: API did not answer /health | — | 0 |
| 20261208_084501_1fe3b1 | 2026-12-08 08:45:01–04 | daily | ok | 2026-12-04 | 88 |
| 20261209_084500_45fd9b | 2026-12-09 08:45:00–04 | daily | duplicate | 2026-12-04 | 0 |
| 20261210_084500_1508bc | 2026-12-10 08:45:00–03 | daily | ok | 2026-12-09 | 88 |
| 20261211_084500_7bfb5e | 2026-12-11 08:45:00–04 | daily | ok | 2026-12-10 | 88 |
| 20261214_084501_ac263a | 2026-12-14 08:45:01–04 | daily | duplicate | 2026-12-10 | 0 |

Source: `evidence/collected/collection_run.csv`. Stored snapshots: 2026-12-03, 2026-12-04, 2026-12-09, 2026-12-10, 88 cohort rows each (`cohort_status.csv`, 352 rows). API requests logged: 29 (`api_request_log.csv`).

### B2. Snapshots not collected, and why

| snapshot day | why it is missing | evidence |
|---|---|---|
| 2026-12-02 | loaded on 03.12 07:30; the 03.12 collection failed because the API token was not set | `logs/daily_load_20261203.log`; run `20261203_084501_3d1de6` |
| 2026-12-07 | source outage: the daily load failed on 08.12 and 09.12 (connection pool error). On 10.12, 07.12 and 09.12 were loaded together, and the API serves only the latest snapshot | `logs/daily_load_20261208.log`, `_20261209.log`, `_20261210.log` |
| 2026-12-08 | not a working day (holiday, as reported by the author); no such snapshot in the source calendar | `COLLECTION_LOG_public.md` |
| 2026-12-11 | the 14.12 daily load failed twice with `PermissionError` on the pipeline run journal, so the 14.12 collection stored nothing new (`duplicate`) | `logs/daily_load_20261214.log`; run `20261214_084501_ac263a` |

The author decided on 2026-12-11 not to reconstruct missed snapshots (`docs/DECISIONS.md`). 2026-12-05 and 06 were a weekend. No task was scheduled then.

### B3. Path of a new observation

collector (`collector/collect.py`) → validation (`collector/validate.py`: `validate_cohort_rows`, `validate_vintage_rows` reject extra fields and small cells; database constraints in `db/schema.sql`; tested in `tests/test_cw2.py`) → storage (`data/cw2.db`, `db/schema.sql`) → analysis (SQL `sql/q1_month_end_snapshot.sql`, `sql/q6_collection_monitoring.sql`) → dashboard views D2/D4 inside the bank (`model_pipeline/`).

### B4. New MOB6 outcomes

The MOB6 label of issue month c becomes known at the end of c + 6. By the cutoff of 2026-12-14, the last labelled issue month is 2026-05 (label at 2026-11-30). The prospective MOB6 forecasts created on 2026-12-14 11:26 cover issue months 2026-06…09. Their labels arrive from 2026-12-31 onwards, so they are all **pending** and belong to future work. No new MOB6 outcome falls between approval and cutoff. Only the extension model has a resolved prospective outcome: issue month 2026-08, ever-60+ at MOB3, checked on 2026-12-02 (`docs/PREDICTIONS_REGISTER.md`).
