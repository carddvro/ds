"""Тексты SQL пайплайна (T1, T2, T3), параметризованные из config.py.

T1 — переписан под Oracle-коннектор: Oracle группирует строки по «эпизоду»
(ключ кредита + статичные поля + dat_delay) и отдаёт count/min(v_date)/max(v_date);
DPD-метрики считаются в Trino из эпизодов. Результат совпадает со строчным T1:
  first60_date = dat_delay + 61, если в эпизоде был снимок с DPD > 60,
  т.е. max(v_date) − dat_delay > 60.
"""
import config

TIP_FL = "tip_cl_kod = '08'"   # заменяется на TRIM(...) если S03 покажет tip_needs_trim > 0

T1_COLUMNS = """branch_id, ld_id, client_id, client_id_max, ld_date, ld_date_max, kur, kur_max,
amt, amt_min, amt_max, n_snap, first_v, last_v, first30_date, first60_date, first90_date,
max_dpd, last_dpd, qa_delay_future, qa_delay_before_issue"""


def t1_chunk(lo: str, hi: str, tip_filter: str = TIP_FL) -> str:
    """T1 по куску v_date ∈ [lo, hi). Одна строка на кредит в куске."""
    return f"""
WITH ep AS (                     -- агрегат уходит в Oracle
  SELECT branch, ld_id, client_id, ld_date, kur, dat_delay, ld_amount_eqv,
         count(*) AS n, min(v_date) AS fv, max(v_date) AS lv
  FROM {config.SOURCE_TABLE}
  WHERE v_date >= TIMESTAMP '{lo} 00:00:00' AND v_date < TIMESTAMP '{hi} 00:00:00'
    AND ld_id <> 0
    AND {tip_filter}
  GROUP BY branch, ld_id, client_id, ld_date, kur, dat_delay, ld_amount_eqv
),
e AS (
  SELECT CAST(TRIM(branch) AS integer)          AS branch_id,
         CAST(ld_id AS integer)                 AS ld_id,
         TRIM(client_id)                        AS client_id,
         CAST(ld_date AS date)                  AS ld_date,
         CAST(dat_delay AS date)                AS dat_delay,
         TRIM(CAST(kur AS varchar))             AS kur,
         COALESCE(ld_amount_eqv, 0)             AS amt,
         n, CAST(fv AS date) AS fv, CAST(lv AS date) AS lv
  FROM ep
),
d AS (
  SELECT e.*,
         CASE WHEN dat_delay IS NOT NULL AND dat_delay <= lv
              THEN date_diff('day', dat_delay, lv) END AS dpd_at_lv   -- max DPD эпизода
  FROM e
)
SELECT branch_id, ld_id,
       min(client_id)                    AS client_id,
       max(client_id)                    AS client_id_max,
       min(ld_date)                      AS ld_date,
       max(ld_date)                      AS ld_date_max,
       min(kur)                          AS kur,
       max(kur)                          AS kur_max,
       min_by(amt, fv)                   AS amt,
       min(amt)                          AS amt_min,
       max(amt)                          AS amt_max,
       sum(n)                            AS n_snap,
       min(fv)                           AS first_v,
       max(lv)                           AS last_v,
       min(CASE WHEN dpd_at_lv > 30 THEN date_add('day', 31, dat_delay) END) AS first30_date,
       min(CASE WHEN dpd_at_lv > 60 THEN date_add('day', 61, dat_delay) END) AS first60_date,
       min(CASE WHEN dpd_at_lv > 90 THEN date_add('day', 91, dat_delay) END) AS first90_date,
       COALESCE(max(dpd_at_lv), 0)       AS max_dpd,
       COALESCE(max_by(dpd_at_lv, lv), 0) AS last_dpd,
       sum(CASE WHEN dat_delay > fv THEN n ELSE 0 END)       AS qa_delay_future,   -- >0 ⇔ был снимок с dat_delay > v_date
       sum(CASE WHEN dat_delay < ld_date THEN n ELSE 0 END)  AS qa_delay_before_issue
FROM d
GROUP BY branch_id, ld_id
"""


def t1_merge() -> str:
    """T1-B: склейка кусков без потерь."""
    return f"""
CREATE TABLE {config.T_EVENTS} WITH (format = 'PARQUET') AS
SELECT branch_id, ld_id,
       min(client_id) AS client_id, max(client_id_max) AS client_id_max,
       min(ld_date) AS ld_date, max(ld_date_max) AS ld_date_max,
       min(kur) AS kur, max(kur_max) AS kur_max,
       min_by(amt, first_v) AS amt, min(amt_min) AS amt_min, max(amt_max) AS amt_max,
       sum(n_snap) AS n_snap, min(first_v) AS first_v, max(last_v) AS last_v,
       min(first30_date) AS first30_date, min(first60_date) AS first60_date, min(first90_date) AS first90_date,
       max(max_dpd) AS max_dpd, max_by(last_dpd, last_v) AS last_dpd,
       sum(qa_delay_future) AS qa_delay_future, sum(qa_delay_before_issue) AS qa_delay_before_issue
FROM {config.T_EVENTS_PART}
GROUP BY branch_id, ld_id
"""


T2_COLUMNS = """branch_id, ld_id, ld_date, feat_v_date, kur, product_id, shifr_id, amount, dist_sum, rate,
date_close, term_months, client_age, region_id, distr, collat_sum, collat_n"""


def _guarr_sum():
    return "\n         + ".join(f"COALESCE(TRY_CAST(guarr{i} AS double), 0)" for i in range(1, 15))


def _guarr_n():
    return "\n         + ".join(f"IF(TRY_CAST(guarr{i} AS double) > 0, 1, 0)" for i in range(1, 15))


def t2_chunk(m_lo: str, m_hi: str, v_hi: str, tip_filter: str = TIP_FL) -> str:
    """T2 для выдач с ld_date ∈ [m_lo, m_hi); снимки v_date ∈ [m_lo, v_hi), v_hi = m_hi + 8 дней.
    target используется только для product_id и не сохраняется."""
    return f"""
WITH s AS (
  SELECT CAST(v_date AS date)               AS v_date,
         CAST(TRIM(branch) AS integer)      AS branch_id,
         CAST(ld_id AS integer)             AS ld_id,
         CAST(ld_date AS date)              AS ld_date,
         TRIM(CAST(kur AS varchar))         AS kur,
         CAST(target AS varchar)            AS target,
         TRIM(CAST(shifr_id AS varchar))    AS shifr_id,
         TRY_CAST(ld_amount_eqv AS double)  AS amount,
         TRY_CAST(dist_sum_eqv AS double)   AS dist_sum,
         TRY_CAST(rate AS double)           AS rate,
         TRY_CAST(date_close AS date)       AS date_close,
         date_diff('year', TRY_CAST(birthday AS date), CAST(ld_date AS date)) AS client_age,
         TRIM(CAST(region_id AS varchar))   AS region_id,
         TRIM(CAST(distr AS varchar))       AS distr,
           {_guarr_sum()} AS collat_sum,
           {_guarr_n()} AS collat_n
  FROM {config.SOURCE_TABLE}
  WHERE v_date  >= TIMESTAMP '{m_lo} 00:00:00' AND v_date  < TIMESTAMP '{v_hi} 00:00:00'
    AND ld_date >= TIMESTAMP '{m_lo} 00:00:00' AND ld_date < TIMESTAMP '{m_hi} 00:00:00'
    AND ld_id <> 0
    AND {tip_filter}
    AND kur IN (11, 19)
),
s7 AS (SELECT * FROM s WHERE v_date <= date_add('day', 7, ld_date)),
f AS (
  SELECT branch_id, ld_id,
         min(ld_date)                 AS ld_date,
         min(v_date)                  AS feat_v_date,
         min_by(kur, v_date)          AS kur,
         min_by(target, v_date)       AS target,
         min_by(shifr_id, v_date)     AS shifr_id,
         min_by(amount, v_date)       AS amount,
         min_by(dist_sum, v_date)     AS dist_sum,
         min_by(rate, v_date)         AS rate,
         min_by(date_close, v_date)   AS date_close,
         min_by(client_age, v_date)   AS client_age,
         min_by(region_id, v_date)    AS region_id,
         min_by(distr, v_date)        AS distr,
         min_by(collat_sum, v_date)   AS collat_sum,
         min_by(collat_n, v_date)     AS collat_n
  FROM s7
  GROUP BY branch_id, ld_id
)
SELECT branch_id, ld_id, ld_date, feat_v_date, kur,
       CASE
         WHEN kur = '11' THEN 24
         WHEN kur = '19' THEN
           CASE
             WHEN strpos(upper(target), 'OPEN') > 0                                 THEN 2
             WHEN strpos(target, 'СПК онлайн кредит') > 0                           THEN 3
             WHEN strpos(target, 'Online mikroqarz') > 0                            THEN 333
             WHEN strpos(upper(target), 'CONSUMER.UZ MUDDATLI TOLOV XIZMATI') > 0    THEN 41
             WHEN strpos(target, 'Consumer.uz') > 0                                  THEN 4
             WHEN strpos(target, 'Avans plyus') > 0                                 THEN 5
             WHEN strpos(target, 'Onlayn Microloan qayta rasmiylashtirish uchun') > 0 THEN 511
             WHEN strpos(target, 'Microloan') > 0                             THEN 51
             WHEN strpos(shifr_id, '60077') > 0                                     THEN 6
             WHEN strpos(shifr_id, '60003') > 0                                     THEN 34
             WHEN strpos(shifr_id, '60006') > 0                                     THEN 59
             WHEN regexp_like(shifr_id, '60019|60038|60051|60072')                  THEN 60
             WHEN regexp_like(shifr_id, '60001|60002|60007|60009|60016|60017')      THEN 30
             WHEN regexp_like(shifr_id, '60024|60075')                              THEN 32
             ELSE 0
           END
       END                                               AS product_id,
       shifr_id,
       amount, dist_sum, rate, date_close,
       date_diff('month', ld_date, date_close)           AS term_months,
       CASE WHEN client_age BETWEEN 18 AND 100 THEN client_age END AS client_age,
       region_id, distr, collat_sum, collat_n
FROM f
"""


def t3(branch_join: bool, target: str = config.T_TRAIN) -> str:
    """T3 — обучающая таблица: одна строка на выдачу продуктов 4/24/34/51."""
    bj = "AND p.branch_id = c.branch_id" if branch_join else ""
    prods = ", ".join(str(k) for k in config.PRODUCTS)
    names = " ".join(f"WHEN {k} THEN '{v}'" for k, v in config.PRODUCTS.items())
    return f"""
CREATE TABLE {target} WITH (format = 'PARQUET') AS
WITH
mx AS (SELECT max(v_date) AS max_v FROM {config.T_CALENDAR}),
f  AS (SELECT * FROM {config.T_FEATURES}
       WHERE product_id IN ({prods}) AND ld_date >= DATE '{config.COHORT_START}'),
e  AS (SELECT * FROM {config.T_EVENTS}),
hist AS (
  SELECT f.branch_id, f.ld_id,
         count(p.ld_id)                                                   AS prev_loans_cnt,
         count_if(p.last_v >= f.ld_date)                                  AS open_loans_at_issue,
         COALESCE(sum(CASE WHEN p.last_v >= f.ld_date THEN p.amt END), 0) AS open_amt_at_issue,
         count_if(p.first30_date < f.ld_date)                             AS prev_ever30_cnt,
         count_if(p.first60_date < f.ld_date)                             AS prev_ever60_cnt,
         count_if(p.first90_date < f.ld_date)                             AS prev_ever90_cnt,
         min(p.ld_date)                                                   AS first_seen_loan_date
  FROM f
  JOIN e c ON c.branch_id = f.branch_id AND c.ld_id = f.ld_id
  LEFT JOIN e p
    ON  p.client_id = c.client_id
    AND p.ld_date   < f.ld_date
    {bj}
  GROUP BY f.branch_id, f.ld_id
),
gapd AS (                                   -- дыры календаря по дате выдачи (qa_snap_gap)
  SELECT d.ld_date,
         max(CASE WHEN c.v_date > d.ld_date THEN c.missing_days_before END)  AS qa_max_gap_mob3,
         count_if(c.v_date <= date_add('day', 7, d.ld_date))                 AS snaps_7d
  FROM (SELECT DISTINCT ld_date FROM f) d
  JOIN {config.T_CALENDAR} c
    ON c.v_date >= d.ld_date
   AND c.v_date <= date_add('day', -1, date_add('month', 4, date_trunc('month', d.ld_date)))
  GROUP BY d.ld_date
),
t AS (
  SELECT f.*,
         CAST(date_trunc('month', f.ld_date) AS date) AS cohort_month,
         date_add('day', -1, date_add('month', 4, date_trunc('month', f.ld_date))) AS obs_end_mob3,
         date_add('day', -1, date_add('month', 7, date_trunc('month', f.ld_date))) AS obs_end_mob6
  FROM f
)
SELECT
  t.branch_id, t.ld_id, t.cohort_month, t.ld_date, t.product_id,
  CASE t.product_id {names} END AS product,
  t.amount, t.dist_sum, t.rate, t.term_months, t.client_age,
  t.region_id, t.distr, t.branch_id AS branch_feat,
  t.collat_sum, t.collat_n, t.collat_sum / NULLIF(t.amount, 0) AS collat_ratio,
  day(t.ld_date) AS issue_dom,
  date_diff('day', t.ld_date,
            date_add('day', 4, date_add('month', 1, date_trunc('month', t.ld_date)))) AS days_to_first_due,
  h.prev_loans_cnt, h.open_loans_at_issue, h.open_amt_at_issue,
  h.prev_ever30_cnt, h.prev_ever60_cnt, h.prev_ever90_cnt,
  IF(h.prev_loans_cnt = 0, 1, 0)                                   AS is_new_client,
  date_diff('month', h.first_seen_loan_date, t.ld_date)            AS months_since_first_loan,
  t.obs_end_mob3,
  IF(t.obs_end_mob3 <= mx.max_v, 1, 0)                             AS matured_mob3,
  IF(e.first60_date <= t.obs_end_mob3, 1, 0)                       AS ever60_mob3,
  IF(e.first30_date <= t.obs_end_mob3, 1, 0)                       AS ever30_mob3,
  IF(t.obs_end_mob6 <= mx.max_v, 1, 0)                             AS matured_mob6,
  IF(e.first60_date <= t.obs_end_mob6, 1, 0)                       AS ever60_mob6,
  IF(e.first90_date <= t.obs_end_mob6, 1, 0)                       AS ever90_mob6,
  date_diff('day', t.ld_date, t.feat_v_date)                       AS qa_feat_lag_days,
  e.n_snap, e.first_v, e.last_v, e.last_dpd,
  IF(e.last_v < mx.max_v AND e.last_v <= t.obs_end_mob3 AND e.last_dpd > 0, 1, 0) AS qa_exit_overdue,
  IF(e.ld_date <> e.ld_date_max OR e.client_id <> e.client_id_max OR e.kur <> e.kur_max, 1, 0) AS qa_unstable,
  g.qa_max_gap_mob3,
  IF(g.ld_date IS NULL OR g.snaps_7d = 0 OR g.qa_max_gap_mob3 > 5, 1, 0) AS qa_snap_gap
FROM t
JOIN e    ON e.branch_id = t.branch_id AND e.ld_id = t.ld_id
JOIN hist h ON h.branch_id = t.branch_id AND h.ld_id = t.ld_id
LEFT JOIN gapd g ON g.ld_date = t.ld_date
CROSS JOIN mx
"""


# --- T2 по дням снимка (S06d) ---------------------------------------------------------------
# Диапазон v_date шире одного дня уводит Oracle с индекса по v_date (S06c: 1 день — 1,4 с,
# месяц — дольше 10 мин). Поэтому сырые строки берутся по одному дню снимка в промежуточную
# таблицу, а признаки на дату выдачи (первый снимок в 7 днях от ld_date) считаются уже в project.
T2_STAGE = f"{config.PROJECT}.pd_t2_stage"

T2_STAGE_COLUMNS = """v_date, branch_id, ld_id, ld_date, kur, target, shifr_id, amount, dist_sum, rate,
date_close, client_age, region_id, distr, collat_sum, collat_n"""


def t2_stage_day(day: str, day_next: str, ld_lo: str, ld_hi: str, tip_filter: str = TIP_FL) -> str:
    """Строки одного дня снимка v_date ∈ [day, day_next) для выдач ld_date ∈ [ld_lo, ld_hi).
    ld_lo = day − 7 дней; ld_hi = начало следующего месяца после day — как в t2_chunk, где снимок
    мог быть раньше ld_date в том же месяце.
    Те же фильтры, что в T2; возраст считается здесь, birthday не сохраняется."""
    return f"""
SELECT * FROM (
  SELECT CAST(v_date AS date)               AS v_date,
         CAST(TRIM(branch) AS integer)      AS branch_id,
         CAST(ld_id AS integer)             AS ld_id,
         CAST(ld_date AS date)              AS ld_date,
         TRIM(CAST(kur AS varchar))         AS kur,
         CAST(target AS varchar)            AS target,
         TRIM(CAST(shifr_id AS varchar))    AS shifr_id,
         TRY_CAST(ld_amount_eqv AS double)  AS amount,
         TRY_CAST(dist_sum_eqv AS double)   AS dist_sum,
         TRY_CAST(rate AS double)           AS rate,
         TRY_CAST(date_close AS date)       AS date_close,
         date_diff('year', TRY_CAST(birthday AS date), CAST(ld_date AS date)) AS client_age,
         TRIM(CAST(region_id AS varchar))   AS region_id,
         TRIM(CAST(distr AS varchar))       AS distr,
           {_guarr_sum()} AS collat_sum,
           {_guarr_n()} AS collat_n
  FROM {config.SOURCE_TABLE}
  WHERE v_date  >= TIMESTAMP '{day} 00:00:00' AND v_date  < TIMESTAMP '{day_next} 00:00:00'
    AND ld_date >= TIMESTAMP '{ld_lo} 00:00:00' AND ld_date < TIMESTAMP '{ld_hi} 00:00:00'
    AND ld_id <> 0
    AND {tip_filter}
    AND kur IN (11, 19)
) s
WHERE v_date <= date_add('day', 7, ld_date)
"""


def t2_from_stage(stage: str = T2_STAGE) -> str:
    """Признаки на первый снимок в 7 днях от выдачи — та же логика f и product_id, что в t2_chunk."""
    q = t2_chunk("2000-01-01", "2000-01-02", "2000-01-03")
    head, tail = q.split("s7 AS (SELECT * FROM s WHERE v_date <= date_add('day', 7, ld_date)),", 1)
    return (f"WITH s7 AS (SELECT * FROM {stage} WHERE v_date <= date_add('day', 7, ld_date) "
            f"AND ld_date >= DATE '{config.COHORT_START}'),{tail}")


def t2_stage_day_agg(day: str, day_next: str, ld_lo: str, ld_hi: str, tip_filter: str = TIP_FL,
                     kur_list: str = "11, 19", max_lag: int = 7) -> str:
    """То же, что t2_stage_day, но так, чтобы запрос ушёл в Oracle целиком через агрегацию:
    GROUP BY только «голых» столбцов + count/min (как в быстром T1). Построчная выборка из Oracle
    за один день оказалась дольше 10 мин (S06d), а count(*) за тот же день — секунды (S06c).
    Преобразования (TRIM, CAST, возраст, сумма залогов) — после агрегации, уже в Trino;
    birthday остаётся внутри запроса и не сохраняется.
    kur_list / max_lag — для дозагрузки ипотек (часть 4, R01): kur 11 и окно 31 день."""
    guarr = ", ".join(f"guarr{i}" for i in range(1, 15))
    g_sum = "\n         + ".join(f"COALESCE(TRY_CAST(guarr{i} AS double), 0)" for i in range(1, 15))
    g_n = "\n         + ".join(f"IF(TRY_CAST(guarr{i} AS double) > 0, 1, 0)" for i in range(1, 15))
    return f"""
WITH o AS (
  SELECT branch, ld_id, ld_date, kur, target, shifr_id, ld_amount_eqv, dist_sum_eqv, rate, date_close,
         birthday, region_id, distr, {guarr},
         min(v_date) AS v_min, count(*) AS n
  FROM {config.SOURCE_TABLE}
  WHERE v_date  >= TIMESTAMP '{day} 00:00:00' AND v_date  < TIMESTAMP '{day_next} 00:00:00'
    AND ld_date >= TIMESTAMP '{ld_lo} 00:00:00' AND ld_date < TIMESTAMP '{ld_hi} 00:00:00'
    AND ld_id <> 0
    AND {tip_filter}
    AND kur IN ({kur_list})
  GROUP BY branch, ld_id, ld_date, kur, target, shifr_id, ld_amount_eqv, dist_sum_eqv, rate, date_close,
           birthday, region_id, distr, {guarr}
)
SELECT * FROM (
  SELECT CAST(v_min AS date)                AS v_date,
         CAST(TRIM(branch) AS integer)      AS branch_id,
         CAST(ld_id AS integer)             AS ld_id,
         CAST(ld_date AS date)              AS ld_date,
         TRIM(CAST(kur AS varchar))         AS kur,
         CAST(target AS varchar)            AS target,
         TRIM(CAST(shifr_id AS varchar))    AS shifr_id,
         TRY_CAST(ld_amount_eqv AS double)  AS amount,
         TRY_CAST(dist_sum_eqv AS double)   AS dist_sum,
         TRY_CAST(rate AS double)           AS rate,
         TRY_CAST(date_close AS date)       AS date_close,
         date_diff('year', TRY_CAST(birthday AS date), CAST(ld_date AS date)) AS client_age,
         TRIM(CAST(region_id AS varchar))   AS region_id,
         TRIM(CAST(distr AS varchar))       AS distr,
           {g_sum} AS collat_sum,
           {g_n} AS collat_n
  FROM o
) s
WHERE v_date <= date_add('day', {max_lag}, ld_date)
"""
