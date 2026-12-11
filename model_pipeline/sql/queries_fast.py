"""Быстрый T1 по pd_t1_fast.sql: A — сводка по кредиту, B — эпизоды просрочки, склейка.

В A и B только простые колонки в GROUP BY и count/min/max, чтобы агрегат ушёл в Oracle.
Результат склейки — project.project.pd_loan_events со схемой старого T1.
"""
import config

T_SUMMARY_PART = f"{config.PROJECT}.pd_t1_summary_part"
T_EPISODES_PART = f"{config.PROJECT}.pd_t1_episodes_part"


def _branch_filter(branch):
    """Фильтр одного филиала (тест доклейки, п. 4): равенство по char(5) уходит в Oracle."""
    return f" AND branch = '{branch}'" if branch else ""


def t1fast_a(lo: str, hi: str, branch: str | None = None) -> str:
    bf = _branch_filter(branch)
    return f"""SELECT branch, ld_id, client_id, ld_date, kur,
       min(v_date) AS first_v, max(v_date) AS last_v, count(*) AS n_snap,
       min(ld_amount_eqv) AS amt_min, max(ld_amount_eqv) AS amt_max
FROM {config.SOURCE_TABLE}
WHERE v_date >= TIMESTAMP '{lo} 00:00:00'
  AND v_date <  TIMESTAMP '{hi} 00:00:00'
  AND tip_cl_kod = '08'
  AND ld_id <> 0{bf}
GROUP BY branch, ld_id, client_id, ld_date, kur"""


def t1fast_b(lo: str, hi: str, branch: str | None = None) -> str:
    bf = _branch_filter(branch)
    return f"""SELECT branch, ld_id, dat_delay,
       min(v_date) AS ep_first_v, max(v_date) AS ep_last_v
FROM {config.SOURCE_TABLE}
WHERE v_date >= TIMESTAMP '{lo} 00:00:00'
  AND v_date <  TIMESTAMP '{hi} 00:00:00'
  AND tip_cl_kod = '08'
  AND ld_id <> 0
  AND dat_delay IS NOT NULL{bf}
GROUP BY branch, ld_id, dat_delay"""


def t1fast_merge(summary: str = T_SUMMARY_PART, episodes: str = T_EPISODES_PART,
                 target: str = config.T_EVENTS) -> str:
    return f"CREATE TABLE {target} WITH (format = 'PARQUET') AS " + t1_events_select(summary, episodes)


def t1_events_select(summary: str, episodes: str) -> str:
    """T1 (схема pd_loan_events) из строк запросов A (summary) и B (episodes): имя таблицы или «(подзапрос)»."""
    return f"""
WITH
s AS (
  SELECT CAST(TRIM(branch) AS integer)    AS branch_id,
         CAST(ld_id AS integer)           AS ld_id,
         CAST(TRIM(client_id) AS integer) AS client_id,
         CAST(ld_date AS date)            AS ld_date,
         TRIM(CAST(kur AS varchar))       AS kur,
         CAST(first_v AS date)            AS first_v,
         CAST(last_v AS date)             AS last_v,
         n_snap, amt_min, amt_max
  FROM {summary}
),
loan AS (
  SELECT branch_id, ld_id,
         min(client_id) AS client_id, max(client_id) AS client_id_max,
         min(ld_date) AS ld_date, max(ld_date) AS ld_date_max,
         min(kur) AS kur, max(kur) AS kur_max,
         min_by(amt_min, first_v) AS amt, min(amt_min) AS amt_min, max(amt_max) AS amt_max,
         sum(n_snap) AS n_snap, min(first_v) AS first_v, max(last_v) AS last_v
  FROM s
  GROUP BY branch_id, ld_id
),
ep AS (
  SELECT CAST(TRIM(branch) AS integer) AS branch_id,
         CAST(ld_id AS integer)        AS ld_id,
         CAST(dat_delay AS date)       AS dat_delay,
         CAST(min(ep_first_v) AS date) AS ep_first_v,
         CAST(max(ep_last_v) AS date)  AS ep_last_v
  FROM {episodes}
  GROUP BY 1, 2, 3
),
ep2 AS (
  SELECT e.branch_id, e.ld_id, e.dat_delay, e.ep_last_v,
         l.ld_date, l.last_v AS loan_last_v,
         date_diff('day', e.dat_delay, e.ep_last_v) AS ep_max_dpd
  FROM ep e
  JOIN loan l ON l.branch_id = e.branch_id AND l.ld_id = e.ld_id
),
agg AS (
  SELECT branch_id, ld_id,
         min(CASE WHEN ep_max_dpd > 30 THEN date_add('day', 31, dat_delay) END) AS first30_date,
         min(CASE WHEN ep_max_dpd > 60 THEN date_add('day', 61, dat_delay) END) AS first60_date,
         min(CASE WHEN ep_max_dpd > 90 THEN date_add('day', 91, dat_delay) END) AS first90_date,
         max(CASE WHEN ep_max_dpd >= 0 THEN ep_max_dpd END)                      AS max_dpd,
         max(CASE WHEN ep_last_v = loan_last_v AND ep_max_dpd >= 0
                  THEN ep_max_dpd END)                                          AS last_dpd,
         count_if(dat_delay > ep_last_v)                                         AS qa_delay_future,
         count_if(dat_delay < ld_date)                                           AS qa_delay_before_issue
  FROM ep2
  GROUP BY branch_id, ld_id
)
SELECT l.branch_id, l.ld_id,
       l.client_id, l.client_id_max, l.ld_date, l.ld_date_max, l.kur, l.kur_max,
       l.amt, l.amt_min, l.amt_max,
       l.n_snap, l.first_v, l.last_v,
       a.first30_date, a.first60_date, a.first90_date,
       COALESCE(a.max_dpd, 0)               AS max_dpd,
       COALESCE(a.last_dpd, 0)              AS last_dpd,
       COALESCE(a.qa_delay_future, 0)       AS qa_delay_future,
       COALESCE(a.qa_delay_before_issue, 0) AS qa_delay_before_issue
FROM loan l
LEFT JOIN agg a ON a.branch_id = l.branch_id AND a.ld_id = l.ld_id
"""


def _mn(c):
    return f"COALESCE(least(o.{c}, n.{c}), o.{c}, n.{c}) AS {c}"


def _mx(c):
    return f"COALESCE(greatest(o.{c}, n.{c}), o.{c}, n.{c}) AS {c}"


def _sm(c):
    return f"COALESCE(o.{c}, 0) + COALESCE(n.{c}, 0) AS {c}"


def t1_append_select(old: str, new: str) -> str:
    """Доклейка T1 нового куска снимков к прежнему T1 без part-таблиц (run_monthly.py, п. 2).
    old, new — отношения со схемой pd_loan_events (имя таблицы или «(подзапрос)»); new — T1 только по новым дням.
    first_v, first30/60/90_date, client_id, ld_date, kur, amt_min — min; last_v, max_dpd, *_max, amt_max — max;
    n_snap и QA-счётчики — сумма; last_dpd — из нового куска, если кредит в нём есть, иначе прежний;
    amt (сумма на первом снимке) — прежняя, если кредит был; новые кредиты — целиком из нового куска."""
    cols = ["COALESCE(o.branch_id, n.branch_id) AS branch_id", "COALESCE(o.ld_id, n.ld_id) AS ld_id",
            _mn("client_id"), _mx("client_id_max"), _mn("ld_date"), _mx("ld_date_max"), _mn("kur"), _mx("kur_max"),
            "CASE WHEN o.ld_id IS NOT NULL THEN o.amt ELSE n.amt END AS amt", _mn("amt_min"), _mx("amt_max"),
            _sm("n_snap"), _mn("first_v"), _mx("last_v"),
            _mn("first30_date"), _mn("first60_date"), _mn("first90_date"), _mx("max_dpd"),
            "CASE WHEN n.ld_id IS NOT NULL THEN n.last_dpd ELSE o.last_dpd END AS last_dpd",
            _sm("qa_delay_future"), _sm("qa_delay_before_issue")]
    return ("SELECT " + ", ".join(cols) + f" FROM {old} o FULL JOIN {new} n "
            "ON n.branch_id = o.branch_id AND n.ld_id = o.ld_id")
