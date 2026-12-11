# NPL model pipeline — published copy

This folder is a **copy of the model pipeline that runs inside the bank**, made by `tools/export_model_code.py`.
The code, SQL, parameters and comments are the ones that produced the forecasts in `../evidence/forecast/`;
only in-house identifiers were replaced by neutral, valid ones:

| in this copy | meaning |
|---|---|
| `warehouse.loans.daily_snapshot` | the warehouse table with one row per loan per working day (read-only source) |
| `project.project.pd_*` | tables the pipeline writes in its own project schema |
| `Microloan`, `Consumer`, `Mortgage`, `Carloan` | the four loan products (product ids 51, 4, 24, 34) |
| `--profile warehouse` | the connection profile (credentials come from a local profile helper, not in this repository) |

`MANIFEST.csv` lists every file with its line count and SHA-256. Comments and the written conclusions
(`docs/`) are in Russian, as they were written during the work.

> **Runs only inside the bank.** Every script connects to the in-house warehouse through Trino using the bank's
> connection-profile helper (`db_profiles.py`, not published). The tests and the offline demo of this repository
> run the collector and API on synthetic data (`../sample/`); the model pipeline itself cannot be reproduced
> outside the bank. Its outputs are in `../evidence/`.

## What the model predicts

For each **cohort** (loans of one product issued in one month): the share of loans that are at least once more than
60 days past due within three months on book — **ever60@MOB3**. The answer is known only three months after issue;
the model gives it at issue time, with a 95% interval and a traffic light against a statistical threshold.

## Stages and scripts

| stage | scripts | what it does | written up in |
|---|---|---|---|
| S — data | `steps/s00`–`s17`, `t1_chunks.py`, `t1fast_chunks.py`, `sql/` | checks the source; builds T1 (loan history and past-due episodes), T2 (features at issue) and T3 `pd_train` (one row per loan, target ever60@MOB3); data-quality checks V2.1–V2.9 | `docs/CONCLUSIONS_data.md` |
| M — model | `model/m00`–`m09`, `model/common_model.py` | cohort table, univariate analysis, rolling backtest, model choice on development cohorts only, holdout check (2026-02…07), final fit, forecast, charts, summary | `docs/CONCLUSIONS_model.md` |
| M10–M13 | `model/m10`–`m13` | robustness checks: region effect, the 2026-07 consumer cohort, shift window, cure of 31–60 days past due | `docs/CONCLUSIONS_model.md` |
| P, R | `model/p00`–`p04`, `steps/r00`–`r03`, `model/r04`–`r07` | intervals (shock c) and the mortgage model after reloading missing mortgage features | `docs/CONCLUSIONS_model.md` |
| V | `model/v01`–`v03` | freezes version v1 with SHA-256 of the code, reproducibility check | `docs/MANIFEST_v1.md` |
| operation | `run_daily.py`, `run_monthly.py`, `monthly_lib.py`, `model/monthly_model.py`, `bak_retention.py` | daily refresh of the source snapshot (07:30), monthly refit and forecast, safe table replacement with backup copies | `docs/CONCLUSIONS_model.md` |
| collector support | `steps/c1`, `steps/c10`–`c12` | views the collector API reads; load measurements | `../COLLECTION_LOG_public.md` |

Every run appends to the journal `logs/run_log.csv` (published as `../evidence/logs/pipeline_run_log.csv`) with real
start and finish times, status and row counts; failed runs stay in the journal.

## Methods in one paragraph

Baseline **B0**: weighted share of bad loans in the last 6 matured cohorts. Model: **logistic regression** on
features at issue (region, client age, time with the bank, past delinquency, collateral, term, rate), with a level
shift **Ф14** fitted on the last 3 matured cohorts. Uncertainty: binomial standard error widened by a shock term **c**
estimated from past errors (**Ф13**). The model and the shift variant were chosen on development cohorts only and then
checked once on six unseen holdout cohorts. Mortgage and car loans use B0 + Ф13.

## Where the data came from (important)

The training table was built on **2026-11-28/29 directly from the warehouse**, before the daily collector of this
repository started (first collection 2026-12-04). The collector does not feed the model; its daily cohort series is
used to monitor the forecast while cohorts mature.
