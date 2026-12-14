# Predictions register

`docs/PREDICTIONS_REGISTER.csv` holds 131 rows, one per prediction × model. It was built on 2026-12-14 from files already
written. No model was rerun to build it.

| kind | target | rows | status | source |
|---|---|---|---|---|
| prospective | ever-90+ at MOB6 | 36 (12 product cohorts × B0, M1, M2) | all pending | `results/mob6/prospective_predictions_20261214_112618.csv` |
| prospective | ever-60+ at MOB3 (extension model, version 1) | 20 (4 products + total × issue months 2026-08…11) | 2026-08 resolved (5), others pending (15) | `model_pipeline` run journal; version-1 manifest; first check V03 |
| retrospective | ever-90+ at MOB6 | 75 (25 product cohorts × B0, M1, M2) | resolved | `results/mob6/backtest_retrospective.csv` |

Rules:
- **created_at** is the real time the prediction was written:
  - MOB6: 2026-12-14T11:26:06+05:00, from the file's `created_at`. The file name carries the save time, 11:26:18.
  - Version 1, mortgage and total: 2026-11-29T23:30:12 (run R06).
  - Version 1, other products: 2026-11-29T17:50:21 (run P03), carried unchanged into R06.
  - Version 1 was frozen on 2026-11-30 at 08:48:32.
- **Prospective MOB6 forecasts were created after each cohort's MOB2 date.** They use MOB2 features only. They are *not* forecasts issued at MOB2 (the `note` column keeps the file's wording). Labels become available from 2026-12-31 (issue month 2026-06) to 2027-04-30 (2026-09). All are pending at the 2026-12-14 cutoff.
- **Version-1 forecasts were created after the cohorts' issue months.** For issue month 2026-08 the label (end of MOB3, 2026-11-30) was not yet available at creation, a day earlier. It was checked on 2026-12-02 19:10 (V03): all products inside the 95 % interval. Consumer loans were excluded from that check (n = 10).
- **Retrospective** rows are a reconstructed backtest. `created_at` is the time of reconstruction. The simulated forecast origin (end of MOB2) is in `note`. These rows must not be read as forecasts made at that origin (`docs/APPROVAL_AND_DATA_PLAN.md`, section A4).
- `lo`/`hi` are 95 % intervals. Only M2 and version 1 have them.
- Rates are fractions (0.05 = 5 %).
