"""S12b — причина расхождения Mortgage/Carloan с cohort_analysis (S12): чем добрать разницу.

Только project, наружу — агрегаты. По когортам 2025-07…2026-07 сравнивает разницу (CA − наши) по продуктам 24 и 34
с числом выдач в pd_loan_features по (kur, product_id) и с числом выдач kur=10 и прочих kur в pd_loan_events; лаг от выдачи до первого снимка (first_v − ld_date) по kur.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402

CA = f"""SELECT CAST(cohort_date AS date) AS m, product_id, sum(loans_cnt) AS loans_ca
         FROM {config.T_COHORT_ANALYSIS}
         WHERE period_type = 'month' AND entity_type = 'PHYSICAL' AND age = 3 AND product_id IN (24, 34)
         GROUP BY 1, 2"""

SQL_GAP = f"""
WITH ca AS ({CA}),
n AS (SELECT cohort_month AS m, product_id, count(*) AS loans_new FROM {config.T_TRAIN}
      WHERE cohort_month >= DATE '{config.CA_START}' AND matured_mob3 = 1 AND product_id IN (24, 34) GROUP BY 1, 2),
f AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS m,
             count_if(kur = '19' AND product_id = 0) AS k19_prod0,
             count_if(kur = '19' AND product_id IN (30, 32, 60, 59, 6)) AS k19_other_shifr,
             count_if(kur = '11') AS k11_all
      FROM {config.T_FEATURES} WHERE ld_date >= DATE '{config.CA_START}' GROUP BY 1),
e AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS m,
             count_if(TRIM(kur) = '10') AS ev_kur10, count_if(TRIM(kur) NOT IN ('10', '11', '19')) AS ev_kur_other,
             count_if(TRIM(kur) = '11') AS ev_kur11
      FROM {config.T_EVENTS} WHERE ld_date >= DATE '{config.CA_START}' GROUP BY 1)
SELECT ca.m, ca.product_id, ca.loans_ca, n.loans_new, ca.loans_ca - COALESCE(n.loans_new, 0) AS gap,
       f.k11_all, e.ev_kur11, f.k19_prod0, f.k19_other_shifr, e.ev_kur10, e.ev_kur_other
FROM ca LEFT JOIN n ON n.m = ca.m AND n.product_id = ca.product_id
LEFT JOIN f ON f.m = ca.m LEFT JOIN e ON e.m = ca.m
WHERE ca.m <= DATE '2026-07-01'
ORDER BY ca.product_id, ca.m"""

SQL_COLS = f"SELECT column_name, data_type FROM project.information_schema.columns WHERE table_schema = 'project' AND table_name = 'cohort_analysis' ORDER BY ordinal_position"

SQL_LAG = f"""
SELECT TRIM(kur) AS kur,
       count(*) AS loans,
       count_if(date_diff('day', ld_date, first_v) <= 7)                 AS lag_le_7d,
       count_if(date_diff('day', ld_date, first_v) BETWEEN 8 AND 31)     AS lag_8_31d,
       count_if(date_diff('day', ld_date, first_v) BETWEEN 32 AND 92)    AS lag_32_92d,
       count_if(date_diff('day', ld_date, first_v) > 92)                 AS lag_gt_92d,
       approx_percentile(date_diff('day', ld_date, first_v), 0.5)        AS lag_median_d,
       approx_percentile(date_diff('day', ld_date, first_v), 0.9)        AS lag_p90_d
FROM {config.T_EVENTS}
WHERE ld_date >= DATE '{config.CA_START}' AND ld_date < DATE '2026-08-01' AND TRIM(kur) IN ('11', '19')
GROUP BY 1 ORDER BY 1"""

if __name__ == "__main__":
    run_checks(__file__, __doc__, [("ca_columns", SQL_COLS), ("gap", SQL_GAP), ("lag", SQL_LAG)])
