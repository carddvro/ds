# LO1 / LO2 / LO5 evidence map

**Main analysis:** the approved MOB6 design. It forecasts ever-90+ at MOB6 from MOB2 features and compares B0 (product
average), M1 (roll rate) and M2 (binomial GLM) on chronological forecast origins. The code is `analysis/mob6_compare.py`,
`sql/` and `tests/test_mob6.py`.
**Extension:** the loan-level ever-60+ at MOB3 model, version 1 (`model_pipeline/`).
Checkpoint states cp1–cp4 are listed in `docs/CHECKPOINTS.md`. Learning-outcome wording follows the assignment brief.

## LO1: data-mining lifecycle applied to a real problem

| lifecycle stage / component | evidence (file or commit) |
|---|---|
| Business understanding: early-warning forecast of cohort default for the bank's retail products | `docs/APPROVAL_AND_DATA_PLAN.md` §1 (approval); report §1 |
| Data understanding: vintage curves, data availability, early vs late arrears | `sql/q3_vintage_curves.sql`; `report/figures/mob6_fig1_vintage_curves.png`, `mob6_fig2_availability.png`, `mob6_fig3_early_vs_late.png`; extension: `model_pipeline/docs/CONCLUSIONS_data.md` (S00–S17) |
| Original data collection (primary data) | `collector/collect.py`, `collector/validate.py`; `evidence/collected/collection_run.csv` (10 runs), `cohort_status.csv` (4 snapshots × 88 rows), `api_request_log.csv` (29 requests); `COLLECTION_LOG_public.md` |
| Data preparation: labels, censoring, point-in-time training sets | `analysis/mob6_compare.py` (`load_cohorts`, label status observed/pending/not due); `sql/q2_cohort_label.sql`, `sql/q4_training_set_at_date.sql` |
| Modelling: B0, M1, M2 | `analysis/mob6_compare.py` (`b0`, `m1`, `M2`, `choose_alpha`) |
| Evaluation: chronological backtest, prospective forecasts | `results/mob6/backtest_retrospective.csv`, `metrics_mob6.json`; `docs/PREDICTIONS_REGISTER.csv` / `.md` |
| Deployment and monitoring: daily load, API, dashboard views | `api/main.py`; `model_pipeline/run_daily.py`, `run_monthly.py`; `sql/q6_collection_monitoring.sql`; first prospective check of the extension (V03, `docs/PREDICTIONS_REGISTER.md`) |
| Iteration, with recorded decisions | `docs/DECISIONS.md` (D1–D12); git history (`docs/HISTORY_REWRITE.md`) |
| Checkpoints | cp1, cp4 (`docs/CHECKPOINTS.md`) |

## LO2: database solution

| component | evidence |
|---|---|
| Design: schema with constraints, append-only journals | `db/schema.sql`, `db/apply_schema.py` |
| Implementation: project database, collector writes, idempotent runs | `collector/collect.py`; `data/cw2.db` (inside the bank) → `evidence/collected/*.csv`; synthetic copy `sample/cw2_synthetic.db` |
| Management: provenance per run, raw responses kept, revision history | `collection_run`, `raw_response` (`evidence/collected/raw_response.jsonl`); `evidence/MANIFEST.csv` (SHA-256); `evidence/logs/pipeline_run_log.csv` |
| SQL analysis: six queries | `sql/q1_month_end_snapshot.sql` (one snapshot per month), `q2_cohort_label.sql` (zero denominators give NULL), `q3_vintage_curves.sql`, `q4_training_set_at_date.sql` (point in time), `q5_errors_by_model_month.sql`, `q6_collection_monitoring.sql`; results in `sql/results/`; runner `sql/run_queries.py` |
| Data quality: validation, small-cell suppression, failures recorded | `collector/validate.py`, `settings.py` (`MIN_CELL`); `tests/test_cw2.py` (16 test cases) |
| Critical evaluation: gaps, outages, limits of historical data | `docs/APPROVAL_AND_DATA_PLAN.md` §2 A4 and §3 B2; `COLLECTION_LOG_public.md` |
| Reproduction without bank access | `README.md` ("Reproduce without bank access"); `docs/REPRODUCTION.md` |
| Checkpoints | cp1, cp2, cp4 |

## LO5: statistical analysis

| component | evidence (`results/mob6/metrics_mob6.json` key unless stated) |
|---|---|
| Method choice and justification: baseline, roll rate, binomial GLM with L2 penalty chosen inside training | `analysis/mob6_compare.py` (docstrings); `choose_alpha` (inner chronological split) |
| Experimental design: chronological origins, gap of 4 months, same origins for all models | `backtest()` (leakage assertion); `design`, `test_months`; `tests/test_mob6.py::test_no_leakage_in_folds` |
| Accuracy and skill | `metrics` (MAE, RMSE, bias, Spearman, skill vs B0); `metrics_by_product`; `report/figures/mob6_fig4_forecast_vs_actual.png`, `mob6_fig5_model_comparison.png` |
| Hypothesis tests, dependence between products and months | `hypothesis`: Diebold–Mariano with Harvey–Leybourne–Newbold correction (h = 4) on monthly mean differences, Wilcoxon, Holm adjustment, month-block and moving-block bootstrap |
| Uncertainty | M2 95 % intervals with quasi-binomial dispersion; `metrics.M2.coverage` with Wilson interval |
| Pearson correlation, categorical effect, ratio | `Q1_pearson` (logit ever-30+ at MOB2 vs ever-90+ at MOB6, Fisher-z CI); `Q3_quarter` (quasi-LR test of issue quarter); `Q2_roll_factor` (2026 vs 2025, bootstrap CI) |
| Robustness checks | `robustness`: R1 all cohort sizes, R2 rolling 6-month window, R3 forecast at MOB3, R4 minimum 4 training months, R5 leave one product out |
| Edge cases | `tests/test_mob6.py` (zero counts and denominators, predictions inside [0, 1], censored cohorts, reproducibility) |
| Extension (loan level) | `model_pipeline/docs/CONCLUSIONS_model.md` (univariate AUC, calibration, holdout, shock term); version 1 `model_pipeline/docs/MANIFEST_v1.md` |
| Checkpoints | cp3, cp4 |
