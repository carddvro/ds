"""M10 — проверка региона 33 (самый сильный отрицательный коэффициент, OR ≈ 0,04): артефакт или реальный низкий риск.

Только project, агрегаты. По продуктам: регион 33 против остальных — выдачи, доля кредитов хоть с одной просрочкой
(`max_dpd > 0` в T1: был снимок с непустым dat_delay и DPD > 0; эпизоды с нулём дней в T1 неотличимы от отсутствия
dat_delay — оговорка), ever30@MOB3 и ever60@MOB3 по созревшим, а также доля по филиалам региона.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

SQL = f"""
SELECT t.product, IF(TRIM(t.region_id) = '33', 'регион 33', 'остальные') AS grp,
       count(*)                                         AS loans,
       count(DISTINCT t.branch_id)                      AS branches,
       count_if(e.max_dpd > 0)                          AS loans_any_delay,
       round(100.0 * count_if(e.max_dpd > 0) / count(*), 2) AS any_delay_pct,
       count_if(e.first30_date IS NOT NULL)             AS loans_ever30_life,
       count_if(t.matured_mob3 = 1)                     AS matured,
       round(100.0 * sum(IF(t.matured_mob3 = 1, t.ever30_mob3, 0)) / NULLIF(count_if(t.matured_mob3 = 1), 0), 2) AS ever30_mob3_pct,
       round(100.0 * sum(IF(t.matured_mob3 = 1, t.ever60_mob3, 0)) / NULLIF(count_if(t.matured_mob3 = 1), 0), 2) AS ever60_mob3_pct,
       round(avg(e.n_snap), 1)                          AS avg_snaps,
       round(100.0 * count_if(e.last_v < (SELECT max(v_date) FROM {cm.config.T_CALENDAR})) / count(*), 2) AS closed_pct
FROM {cm.config.T_TRAIN} t
JOIN {cm.config.T_EVENTS} e ON e.branch_id = t.branch_id AND e.ld_id = t.ld_id
WHERE t.product_id IN (4, 51)
GROUP BY 1, 2 ORDER BY 1, 2"""

SQL_BRANCH = f"""
SELECT t.product, count(DISTINCT t.branch_id) AS branches_r33,
       max(c) AS max_loans_one_branch, min(c) AS min_loans_one_branch,
       count_if(d = 0) AS branches_zero_delay
FROM (SELECT t.product, t.branch_id, count(*) AS c, count_if(e.max_dpd > 0) AS d
      FROM {cm.config.T_TRAIN} t JOIN {cm.config.T_EVENTS} e ON e.branch_id = t.branch_id AND e.ld_id = t.ld_id
      WHERE t.product_id IN (4, 51) AND TRIM(t.region_id) = '33'
      GROUP BY 1, 2) t
GROUP BY 1 ORDER BY 1"""

SQL_ALLKUR = f"""
SELECT IF(TRIM(f.region_id) = '33', 'регион 33', 'остальные') AS grp, count(*) AS loans_kur_11_19,
       round(100.0 * count_if(e.max_dpd > 0) / count(*), 2) AS any_delay_pct
FROM {cm.config.T_FEATURES} f
JOIN {cm.config.T_EVENTS} e ON e.branch_id = f.branch_id AND e.ld_id = f.ld_id
GROUP BY 1 ORDER BY 1"""

SQL_MONTH = f"""
SELECT format_datetime(CAST(t.cohort_month AS timestamp), 'yyyy-MM') AS cohort, t.product,
       count(*) AS loans, round(100.0 * count_if(e.max_dpd > 0) / count(*), 2) AS any_delay_pct
FROM {cm.config.T_TRAIN} t
JOIN {cm.config.T_EVENTS} e ON e.branch_id = t.branch_id AND e.ld_id = t.ld_id
WHERE t.product_id IN (4, 51) AND TRIM(t.region_id) = '33'
GROUP BY 1, 2 ORDER BY 2, 1"""


SQL_DPD = f"""
SELECT t.product, IF(TRIM(t.region_id) = '33', 'регион 33', 'остальные') AS grp,
       count_if(e.max_dpd > 0) AS loans_any_delay,
       round(100.0 * count_if(e.max_dpd BETWEEN 1 AND 7)   / count_if(e.max_dpd > 0), 2) AS dpd_1_7_pct,
       round(100.0 * count_if(e.max_dpd BETWEEN 8 AND 20)  / count_if(e.max_dpd > 0), 2) AS dpd_8_20_pct,
       round(100.0 * count_if(e.max_dpd BETWEEN 21 AND 30) / count_if(e.max_dpd > 0), 2) AS dpd_21_30_pct,
       round(100.0 * count_if(e.max_dpd BETWEEN 31 AND 60) / count_if(e.max_dpd > 0), 2) AS dpd_31_60_pct,
       round(100.0 * count_if(e.max_dpd > 60)              / count_if(e.max_dpd > 0), 2) AS dpd_61p_pct,
       approx_percentile(IF(e.max_dpd > 0, e.max_dpd), 0.5)  AS max_dpd_median,
       approx_percentile(IF(e.max_dpd > 0, e.max_dpd), 0.99) AS max_dpd_p99,
       max(e.max_dpd) AS max_dpd_max
FROM {cm.config.T_TRAIN} t
JOIN {cm.config.T_EVENTS} e ON e.branch_id = t.branch_id AND e.ld_id = t.ld_id
WHERE t.product_id IN (4, 51) AND t.matured_mob3 = 1
GROUP BY 1, 2 ORDER BY 1, 2"""


def main():
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        out = {}
        for k, q in [("by_group", SQL), ("branches", SQL_BRANCH), ("all_kur", SQL_ALLKUR), ("by_month", SQL_MONTH), ("max_dpd", SQL_DPD)]:
            out[k] = st.run_query(q, k)
            st.save_result(out[k], k, show=60)
        st.note = "diagnostic"


if __name__ == "__main__":
    main()
