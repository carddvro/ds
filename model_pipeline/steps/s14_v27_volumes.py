"""S14 — V2.7: объёмы выдач по месяцам и продуктам, стабильность маппинга (доля boshqa_b2c)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402

PIDS = [("microloan", 51), ("microloan_qayta", 511), ("consumer", 4), ("consumer_muddatli", 41), ("mortgage", 24),
        ("carloan", 34), ("talim", 59), ("online_mikroqarz", 333), ("boshqa_b2c", 0)]
COLS = ",\n       ".join(f"count_if(product_id = {pid}) AS {name}" for name, pid in PIDS)

SQL = f"""
SELECT CAST(date_trunc('month', ld_date) AS date) AS cohort_month,
       {COLS},
       count(*) AS all_kur_11_19,
       round(100.0 * count_if(product_id = 0) / count(*), 2) AS boshqa_pct
FROM {config.T_FEATURES}
WHERE ld_date >= DATE '{config.COHORT_START}'
GROUP BY 1 ORDER BY 1"""


if __name__ == "__main__":
    run_checks(__file__, __doc__, [("v27", SQL)])
