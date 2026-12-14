# AI use record

**How this file was made.** It was compiled on **2026-12-14** from the project's own source logs:

- the Claude Code session journals on the author's PC (`.claude/projects/…/*.jsonl`: 4 sessions with project work, 2026-11-02 to 2026-12-14; session 95565b8a continues 5a818055). For this file only the author's requests and the assistant's final replies were read: their timestamps and the gist of each;
- the runbook files the author gave Claude Code (copies in `docs/ai_runbooks/`);
- the run journals the work left behind (`evidence/logs/pipeline_run_log.csv`, `evidence/collected/collection_run.csv`, `COLLECTION_LOG_public.md`, git history).

It is a **representative** record, not a full transcript. It covers each date on which the AI did project work, with:

- the task;
- the gist of the request;
- what the AI did;
- how the result was checked;
- what was corrected or rejected.

Nothing in it was reconstructed from memory. A request or reply that is not in a journal is not listed. Times are local (UTC+5).

Internal names (warehouse catalogue and tables, product names, paths) are replaced by the rule used in the repository: products are Microloan, Consumer, Mortgage and Carloan; project tables use the `pd_` prefix; the source is "the warehouse snapshot table". The record contains no loan-level data, personal fields or credentials. Short quotes are the author's words, translated from Russian where marked (RU).

## 1. Tools and division of work

| tool | used for |
|---|---|
| **Claude Code** (desktop app, model Claude Opus) on the author's PC | Running the runbooks: Python scripts against the warehouse (aggregates only), the collector, API, database, tests, journals, the sanitised export, git. |
| **Claude (claude.ai chat)**, as stated by the author | Planning the method, writing the runbooks Claude Code then followed (`docs/ai_runbooks/`), reviewing results between runs, writing the MOB6 analysis script and its tests (`analysis/mob6_compare.py`, `tests/test_mob6.py`, delivered as an archive on 14.12), and drafting the report. These chats are not in the Claude Code journals. The record of them is the files they produced: the runbooks and the MOB6 archive. |

**What stayed with the author:**

- every decision recorded in `docs/DECISIONS.md`;
- the choice of what may leave the bank;
- the approvals: the Module Leader and the bank;
- the token, the credentials and all GitHub account actions. The AI never saw credential values: connections went through a profile loader that reads them inside Python.

## 2. Dated record

### 2026-11-02: data access and the revised proposal (session 708184f4)

- **Request:** analyse the Module Leader's reply about the proposal and find the needed columns of the warehouse snapshot table.
- **AI did:**
  - read the table's column list (160 columns) and profiled volumes and snapshot dates with aggregate queries;
  - drafted the revised proposal (`revised_proposal.md`, kept locally) and a short English message to the data owner with questions on delinquency fields, products and snapshot gaps.
- **Checked:** the volumes and snapshot gaps came from queries, not assumptions. The draft marked figures as "not verified on bank data" until profiling was done.
- **Corrected:** the volume estimate. Profiling showed about 11 thousand loans a month, twice the figure first assumed. It also showed that closed loans vanish from the latest snapshot, so the cohort denominator must come from a snapshot near issue.

### 2026-11-28 to 29: building the dataset (session 5a818055, data runbook)

- **Request:** "выполни ранбук" (RU, "run the runbook") with the data runbook and a reference SQL file. Overnight: "лимит для T1 — 6 часов" (RU, "6-hour limit for T1").
- **AI did:**
  - wrote steps S00–S17 with a write guard: only project tables in the project schema;
  - measured snapshot bounds (2022-11-30 … 2026-11-27);
  - built T1/T2/T3 in monthly chunks with progress in `logs/run_log.csv`;
  - ran the data checks S08–S17 and wrote `CONCLUSIONS_data.md`.
- **Checked:**
  - every chunk has its own journal row;
  - the merged T1 loan count was compared with the sum of the chunks before the work tables were dropped (runbook §4a);
  - the fast T1 method matched the old version with zero target differences on 2025-03.
- **Corrected:**
  - **Chunk size.** The AI noticed that cold-cache speed was about 7× slower than the cached test. It switched to monthly chunks so as not to exceed the per-query limit.
  - **Time limits.** It stopped and asked twice, at 06:03 and 10:26, instead of extending them by itself.
  - **Cohort start.** It proposed `COHORT_START = 2025-01-01` because daily snapshots start in 2025-01; the author decided (D2).
  - **Mortgage coverage.** It flagged that about 29 % of mortgages had no features within 7 days and gave the author three options; the author chose the 31-day window (D4).

### 2026-11-29 afternoon: model runbook, parts 1–3

- **Request:** the model runbook (M00–M09), then part 3 (P00–P04). In between came three checks on aggregates (one region, a stability check, one cohort).
- **AI did:**
  - ran the rolling backtest and the choice on development cohorts only;
  - evaluated the hold-out cohorts;
  - answered the checks in `CONCLUSIONS_model.md` (M12, M13).
- **Checked:**
  - the hold-out cohorts were not used for any choice;
  - the region check was decided on the numbers: overdue spells there are short, not missing, so the model was **not** retrained;
  - the 60-minute read limit was respected (66 of 111 days read, completeness reported).
- **Reported honestly:**
  - in part 3 the mortgage choice `b0_3` was worse on hold-out (MAE 2.10 vs 1.82). It was kept because "hold-out cohorts are only for showing results";
  - no interval variant reached 90 % coverage on development data, so `c_p90` was taken by rule (D5, D6).

### 2026-11-29 evening: part 4 (mortgage reload R01–R07)

- **Request:** the part 4 runbook, then repeated "check R01 progress … run run_p4.sh".
- **AI did:** loaded 463 snapshot days for mortgages without features and rebuilt the mortgage rows.
- **Checked:**
  - other products' rows in train and forecast were compared by product and cohort before and after;
  - coverage went from 72.1 % to 98.7 %.
- **Corrected:**
  - R07 first failed on a wrong file pattern and was rerun after the fix;
  - the dry-run rows in the journal are explained as the AI's own trial runs.

### 2026-11-30: version 1 frozen

- **Request:** "Зафиксируй версию 1 модели" (RU, "freeze model version 1"), plus a rule for the "uncertain" light. Later the same morning came a correction of that rule and a reproducibility check.
- **AI did:**
  - wrote `v01_freeze.py`: project-schema copies with a checksummed manifest, refusing to overwrite;
  - checked that `run_monthly.py --no-load` reproduces v1.
- **Checked:** train tables were identical row by row, and forecast differences were below 1e-6.
- **Rejected/changed:** the first "uncertain" rule (interval wider than ±100 %) was replaced by the author the same morning. The AI had shown it turned honest green signals into "uncertain".

### 2026-12-02: monthly load, collector runbook (part 7)

- **Request:** run the monthly load with a 23:00 deadline, then "Выполни CLAUDE_CODE_RUNBOOK_cw2_p7_collector.md" (RU, "run the collector runbook").
- **AI did:** built the daily load, API, collector, SQLite schema with append-only triggers and tests, and scheduled tasks (C0–C8).
- **Checked:**
  - the first load stopped on `Column 'n_snap' is ambiguous`. The AI found from the load log and backup copies that the main tables were untouched, and did not restart it, by the author's rule;
  - after the fix, the T1 append check matched exactly: the sum of `n_snap` equals the backup plus the new chunk.
- **Corrected:** its own bug (missing table prefix), reported as "a bug in my code".

### 2026-12-03 to 04: first collection

- **Request:** read-only checks of the scheduled runs.
- **AI did:**
  - reported that 03.12 failed because the API token was not set. It checked only that the variable was absent, without reading any value;
  - after the author set the token, it made the backfill wait for the daily run;
  - confirmed the first successful collection on 04.12 08:45 (88 rows) and the backfill (717 rows).
- **Checked:** `collection_run` rows; failed rows were left as they are.
- **Corrected:** its rule for backup-copy retention, which had misclassified the 03.12 copies.

### 2026-12-07: missed runs, API autostart, and a rejected framing

- **Request:** fix the retention rule; later "где записываются логи коллектора?" (RU, "where are the collector logs written?").
- **AI did:**
  - found that the API had stopped, so the 07.12 collection failed;
  - with the author's "Да, оба" (RU, "yes, both"), started the API and added a weekday 07:00 trigger;
  - committed locally (`7b06d2b`).
- **Error in the AI's journal entry:** it wrote "05.12 (пятница)" ("Friday"). 05.12 was a Saturday with no tasks scheduled. The correction is appended to `COLLECTION_LOG.md` on 14.12; the old entry is not edited.
- **Rejected:** the author asked to explain to the professor that all data marts had been collected through the API. The AI declined: the journals show the model was trained on 29.11 from a direct warehouse read, and the API's first collection was 04.12. On "Описать как было" (RU, "describe it as it was"), it wrote `FOR_PROFESSOR_how_it_was.md` (local), with every date checked against the run journal, the database and git.

### 2026-12-11: source outage, repository, sanitised export

- **Request:**
  - "как обстоят дела" (RU, "how are things");
  - then a request to collect the 07.12 snapshot through the API;
  - then "загружать не нужно, в репорте напишем…" (RU, "no need to load it; we'll say in the report…").
- **AI did:**
  - reported the warehouse outage (UCP-29, 08–09.12) and the 09.12 `duplicate`;
  - explained that the API serves only the latest snapshot, so 07.12 cannot be collected after the fact;
  - recorded the decision not to reconstruct it (D9; commit `8de0f8c`).
- **Brief check:** after reading the assessment brief, the AI pointed out that the model had been trained before the collector existed and that there was no repository with checkpoints. It refused to write the report "as if the requirements were met".
- **Repository:**
  - built `evidence/` (aggregates and logs with a SHA-256 manifest) and `tools/export_model_code.py`, which writes a sanitised, still-runnable copy of the pipeline;
  - ran `check_clean` and 16 tests before the push.
  - The author created the private repository; the pushes were at 20:35 and 20:39 (`5ff19dc`, `a6afee8`).
- **Report:** a first report draft was written locally and not committed.

### 2026-12-14: history file, MOB6 analysis, submission package (session 4e5d5070)

- **Requests:**
  - a project history file and a file on GitHub publication facts (read only);
  - unpack the MOB6 analysis archive (written with Claude in the chat), add its dependencies, run it once, and run the SQL queries and tests;
  - then this day's submission task: these docs, journal entries, history rewrite, checkpoints, reproduction.
- **AI did:**
  - ran `analysis/mob6_compare.py` once at 11:26. The MAE values matched those delivered with the archive (B0 5.278, M1 2.047, M2 3.148);
  - ran `sql/run_queries.py` and `pytest` (24 passed);
  - regenerated `evidence/` and wrote the docs.
- **Checked:**
  - forbidden-name scans and `check_clean.py` on every new file;
  - the prospective file is not rerun or edited.
- **Reported, not hidden:**
  - the reason for the education-loan exclusion is not recorded anywhere (D1);
  - `c_p90` was not an independent test (D5);
  - M2 interval coverage is 13/25.

## 3. Runbooks given to Claude Code (`docs/ai_runbooks/`)

| file | given | content |
|---|---|---|
| `CLAUDE_CODE_RUNBOOK_pd_data.md` | 2026-11-28 19:39 | Data build S00–S17, T1/T2/T3, stop rules, project-schema-only writes, excluded personal fields. |
| `CLAUDE_CODE_RUNBOOK_pd_model.md` | 2026-11-29 15:39 | Model M00–M09: cohort base, univariate, backtest, choice on development cohorts, hold-out. |
| `CLAUDE_CODE_RUNBOOK_pd_model_p3.md` | 2026-11-29 17:48 | Part 3: mortgage benchmark variants, interval variants. |
| `CLAUDE_CODE_RUNBOOK_pd_model_p4.md` | 2026-11-29 20:31 | Part 4: mortgage reload with the 31-day window (R01–R07). |
| `CLAUDE_CODE_RUNBOOK_pd_p6_dashboard.md` | 2026-12-02 18:51 | Part 6: monthly load and dashboard views. |
| `CLAUDE_CODE_RUNBOOK_cw2_p7_collector.md` | 2026-12-02 19:32 | Part 7: daily load, API, collector, database, tests, collection window. |

The copies are the original files with internal names replaced by the repository rule (`tools/export_model_code.py`, same replacement list). Nothing else was changed.
