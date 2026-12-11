"""S10 — V2.3: нашлись ли признаки на дату выдачи (≤ 7 дней), по когортам; распределение лага."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402

LAG = "date_diff('day', e.ld_date, f.feat_v_date)"
SQL = f"""
SELECT CAST(date_trunc('month', e.ld_date) AS date)               AS cohort_month,
       count(*)                                                    AS loans_kur_11_19,
       count_if(f.ld_id IS NULL)                                   AS no_features,
       round(100.0 * count_if(f.ld_id IS NOT NULL) / count(*), 2)  AS found_pct,
       count_if({LAG} = 0)                                         AS lag_0d,
       count_if({LAG} = 1)                                         AS lag_1d,
       count_if({LAG} BETWEEN 2 AND 7)                             AS lag_2_7d,
       count_if(f.ld_id IS NULL AND e.first_v > date_add('day', 7, e.ld_date))  AS nf_first_seen_late,
       count_if(f.ld_id IS NULL AND e.first_v <= date_add('day', 7, e.ld_date)) AS nf_other
FROM {config.T_EVENTS} e
LEFT JOIN {config.T_FEATURES} f ON f.branch_id = e.branch_id AND f.ld_id = e.ld_id
WHERE e.ld_date >= DATE '{config.COHORT_START}' AND e.kur IN ('11', '19')
GROUP BY 1 ORDER BY 1"""


def post(st, dfs):
    d = dfs["v23"]
    tot = d["loans_kur_11_19"].sum()
    st.note = (f"found_pct_total={100 * (tot - d['no_features'].sum()) / tot:.2f}; "
               f"min_cohort_found={d['found_pct'].min()}")
    print(st.note)


if __name__ == "__main__":
    run_checks(__file__, __doc__, [("v23", SQL)], post=post)
