"""S13 — V2.6: кредиты, ушедшие из портфеля просроченными до конца MOB3."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402

SQL = f"""
SELECT product,
       count(*)                                                     AS loans,
       sum(ever60_mob3)                                             AS bad60,
       count_if(qa_exit_overdue = 1 AND last_dpd BETWEEN 1 AND 30)  AS exit_dpd_1_30,
       count_if(qa_exit_overdue = 1 AND last_dpd BETWEEN 31 AND 60) AS exit_dpd_31_60,
       count_if(qa_exit_overdue = 1 AND last_dpd > 60)              AS exit_dpd_61p,
       round(100.0 * count_if(qa_exit_overdue = 1 AND last_dpd BETWEEN 31 AND 60)
             / NULLIF(sum(ever60_mob3), 0), 2)                      AS exit_31_60_pct_of_bad
FROM {config.T_TRAIN}
WHERE matured_mob3 = 1
GROUP BY product ORDER BY loans DESC"""


if __name__ == "__main__":
    run_checks(__file__, __doc__, [("v26", SQL)])
