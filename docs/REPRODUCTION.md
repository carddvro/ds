# Reproduction from a clean clone (no bank access)

**Tested commit:** `95283dc3cfeec098ae17a2d800649a631ab0045c` (`main`, pushed 2026-12-14 12:02:47 +05:00)
**When:** 2026-12-14 12:02:53 – 12:03:23 +05:00
**Where:** a new empty temporary folder on the author's PC (Windows 11, Git 2.55.0, `core.autocrlf=true`), cloned
from GitHub over HTTPS. No project database, no `local/` settings, no API token and no bank connection were present.
**Software:** Python 3.14.7; pandas 3.1.1, numpy 2.5.5, scipy 1.18.1, matplotlib 3.11.2, pytest 9.2.0.

The only later change to the files used here is the addition of this file and `docs/CHECKPOINTS.md`. The final check of
the last commit is reported to the author outside the repository.

## Commands and results

These are the commands of `README.md`, section "Reproduce without bank access", run in order:

| # | command | result |
|---|---|---|
| 1 | `git clone https://github.com/carddvro/ds.git` | HEAD = `95283dc3cfeec098ae17a2d800649a631ab0045c` |
| 2 | `py -m pip install -r requirements.txt` | exit code 0 (all requirements already satisfied) |
| 3 | `py -m db.apply_schema` | `schema applied: index 7, table 6, trigger 10, view 2` (new `data/cw2.db`) |
| 4 | `py -m pytest -q` | **24 passed**, 3 warnings (deprecation warnings of the test client) in 6.4 s |
| 5 | `py sample/demo.py --days 5` | exit code 0; 5 days of collection and backfill on the synthetic sample |
| 6 | `py sql/run_queries.py` | q1 88, q2 81, q3 48, q4 22, q5 24, q6 10 rows; same counts as `sql/results/` in the commit |
| 7 | `py analysis/mob6_compare.py` | exit code 0; see below |

**MOB6 rerun compared with the committed outputs:**

| output | comparison |
|---|---|
| `results/mob6/metrics_mob6.json` | identical except `created_at` (2026-12-14T12:03:08+05:00 instead of 11:26:06). `script_sha256_12` = `3aa709af3559`, as in the commit. MAE: B0 5.278, M1 2.047, M2 3.148 percentage points. |
| `results/mob6/backtest_retrospective.csv`, `cohort_labels.csv` | identical content; only line ends differ (CRLF written on Windows, LF in git) |
| `report/figures/mob6_fig1…fig5*.png` | identical pixels (fig1 differs in bytes only: the committed copy was re-saved losslessly on 2026-12-14) |
| new `results/mob6/prospective_predictions_20261214_120320.csv` | 12 rows; identical to the original `prospective_predictions_20261214_112618.csv` in every column except `created_at` |

The new prospective file is a reproduction. The registered prospective forecasts are the original file
(`docs/PREDICTIONS_REGISTER.csv`).

## A fix found by this check

The first clean-clone run, on `00eb43e`, produced the same numbers, but `script_sha256_12` was `4bace313077a`. On
Windows, git had checked `analysis/mob6_compare.py` out with CRLF line ends, and the script hashes its own bytes.
Commit `95283dc` adds `analysis/** text eol=lf` and `results/mob6/** text eol=lf` to `.gitattributes`. The code is
unchanged, and the second clean-clone run above gives `3aa709af3559`.

## What this does not cover

- The bank-side parts: daily source refresh, API over the warehouse views, scheduled tasks and the model pipeline
  against the warehouse. They need the in-house warehouse and are documented in `README.md` ("What works only inside the
  bank"), `COLLECTION_LOG_public.md` and `evidence/`.
- The HTTP run of API and collector (`uvicorn`, second window). It is covered by the tests through the test client.
