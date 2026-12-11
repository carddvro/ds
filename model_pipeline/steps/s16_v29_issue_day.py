"""S16 — V2.9: ever30 и ever60 по корзинам дня выдачи (ложная просрочка от поздней выдачи)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402

SQL = f"""
SELECT product,
       CASE WHEN issue_dom <= 5 THEN '01-05' WHEN issue_dom <= 15 THEN '06-15'
            WHEN issue_dom <= 25 THEN '16-25' ELSE '26-31' END AS issue_days,
       count(*)                                                 AS loans,
       round(100.0 * avg(ever30_mob3), 2)                       AS ever30_pct,
       round(100.0 * avg(ever60_mob3), 2)                       AS ever60_pct
FROM {config.T_TRAIN}
WHERE matured_mob3 = 1
GROUP BY 1, 2 ORDER BY 1, 2"""


if __name__ == "__main__":
    run_checks(__file__, __doc__, [("v29", SQL)])
