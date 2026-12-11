"""S15 — V2.8: покрытие историей клиента (новые, с прошлыми 60+, с открытым кредитом на дату выдачи)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402

SQL = f"""
SELECT product,
       count(*)                                                       AS loans,
       round(100.0 * avg(is_new_client), 1)                           AS new_client_pct,
       round(100.0 * count_if(prev_ever60_cnt > 0) / count(*), 2)     AS prev_bad60_pct,
       round(100.0 * count_if(open_loans_at_issue > 0) / count(*), 1) AS has_open_loan_pct
FROM {config.T_TRAIN}
GROUP BY product ORDER BY loans DESC"""

SQL_BY_YEAR = f"""
SELECT product, year(cohort_month) AS yr, count(*) AS loans,
       round(100.0 * avg(is_new_client), 1)                       AS new_client_pct,
       round(100.0 * count_if(prev_ever60_cnt > 0) / count(*), 2) AS prev_bad60_pct
FROM {config.T_TRAIN} GROUP BY 1, 2 ORDER BY 1, 2"""


if __name__ == "__main__":
    run_checks(__file__, __doc__, [("v28", SQL), ("by_year", SQL_BY_YEAR)])
