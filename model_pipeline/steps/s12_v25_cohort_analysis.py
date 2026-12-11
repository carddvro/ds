"""S12 — V2.5: сверка числа кредитов и ever60@MOB3 с project.project.cohort_analysis (когорты с 2025-07)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402

SQL_CA_META = f"""
SELECT period_type, entity_type, count(*) AS rows_cnt, min(cohort_date) AS min_cohort,
       max(cohort_date) AS max_cohort, min(age) AS min_age, max(age) AS max_age
FROM {config.T_COHORT_ANALYSIS} GROUP BY 1, 2 ORDER BY 1, 2"""

SQL = f"""
WITH n AS (
  SELECT cohort_month, product_id, product, count(*) AS loans_new, sum(ever60_mob3) AS bad60_new
  FROM {config.T_TRAIN}
  WHERE matured_mob3 = 1 AND cohort_month >= DATE '{config.CA_START}'
  GROUP BY 1, 2, 3
),
ca AS (
  SELECT CAST(cohort_date AS date) AS cohort_date, product_id,
         sum(loans_cnt) AS loans_ca, sum(ever60_cnt) AS bad60_ca, count(*) AS ca_rows
  FROM {config.T_COHORT_ANALYSIS}
  WHERE period_type = 'month' AND entity_type = 'PHYSICAL' AND age = 3
  GROUP BY 1, 2
)
SELECT n.cohort_month, n.product, n.loans_new, ca.loans_ca,
       round(100.0 * (n.loans_new - ca.loans_ca) / NULLIF(ca.loans_ca, 0), 2) AS loans_diff_pct,
       n.bad60_new, ca.bad60_ca,
       round(100.0 * n.bad60_new / n.loans_new, 2)            AS rate_new_pct,
       round(100.0 * ca.bad60_ca / NULLIF(ca.loans_ca, 0), 2) AS rate_ca_pct,
       round(100.0 * n.bad60_new / n.loans_new
             - 100.0 * ca.bad60_ca / NULLIF(ca.loans_ca, 0), 2) AS rate_diff_pp,
       ca.ca_rows
FROM n LEFT JOIN ca ON ca.cohort_date = n.cohort_month AND ca.product_id = n.product_id
ORDER BY n.product, n.cohort_month"""


if __name__ == "__main__":
    run_checks(__file__, __doc__, [("ca_meta", SQL_CA_META), ("v25", SQL)])
