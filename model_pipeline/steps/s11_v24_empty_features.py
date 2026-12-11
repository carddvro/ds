"""S11 — V2.4: пустые и подозрительные признаки по продукту (ставка 0, срок 0, возраст вне 18–80)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402


def pct(cond):
    return f"round(100.0 * count_if({cond}) / count(*), 2)"


SQL = f"""
SELECT product,
       count(*)                                              AS loans,
       {pct("amount IS NULL OR amount <= 0")}                AS amount_bad_pct,
       {pct("rate IS NULL OR rate <= 0")}                    AS rate_bad_pct,
       {pct("rate = 0")}                                     AS rate_zero_pct,
       {pct("term_months IS NULL OR term_months <= 0")}      AS term_bad_pct,
       {pct("term_months = 0")}                              AS term_zero_pct,
       {pct("client_age IS NULL")}                           AS age_null_pct,
       {pct("client_age < 18 OR client_age > 80")}           AS age_out_18_80_pct,
       {pct("region_id IS NULL OR region_id = ''")}          AS region_null_pct,
       {pct("distr IS NULL OR distr = ''")}                  AS distr_null_pct,
       {pct("collat_sum = 0")}                               AS no_collat_pct,
       approx_percentile(rate, 0.5)                          AS rate_median,
       approx_percentile(term_months, 0.5)                   AS term_median,
       approx_percentile(amount, 0.5)                        AS amount_median,
       approx_percentile(client_age, 0.5)                    AS age_median,
       approx_percentile(collat_ratio, 0.5)                  AS collat_ratio_median
FROM {config.T_TRAIN}
GROUP BY product ORDER BY loans DESC"""


if __name__ == "__main__":
    run_checks(__file__, __doc__, [("v24", SQL)])
