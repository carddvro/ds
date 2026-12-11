"""M11 — Consumer 2026-07 против 2026-04…06: как ведут себя просрочки у кредитов с ever30@MOB3.

Только project, агрегаты. Таблица эпизодов (`pd_t1_episodes_part`) удалена по разделу 4a, поэтому число эпизодов
на кредит напрямую не считается. Используются поля T1 на уровне кредита:
  max_dpd  — максимум DPD по всем эпизодам (эпизод = один dat_delay);
  last_dpd — DPD эпизода, видного в последнем снимке кредита (0 — в последнем снимке просрочки нет);
  first30/60_date — дата первого перехода через 30/60 дней.
Признаки:
  «оборвалось на 31–60» — ever30, но max_dpd ≤ 60: эпизод дошёл до 31–60 дней и прекратился (погашение или сброс);
  «новый эпизод» — last_dpd > 0 и last_dpd < max_dpd: в последнем снимке другой, более короткий эпизод, то есть
    после худшего эпизода появился новый dat_delay (возможный сброс или новая просрочка после погашения).
Оговорка: у 2026-07 на 27.11 меньше времени жизни (≈ 4 мес.), чем у 2026-04 (≈ 7 мес.).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

SQL = f"""
WITH mx AS (SELECT max(v_date) AS max_v FROM {cm.config.T_CALENDAR}),
x AS (
  SELECT format_datetime(CAST(t.cohort_month AS timestamp), 'yyyy-MM') AS cohort,
         t.ever30_mob3, t.ever60_mob3, t.obs_end_mob3,
         e.max_dpd, e.last_dpd, e.first30_date, e.first60_date, e.last_v, e.n_snap,
         IF(e.last_v < mx.max_v, 1, 0) AS closed
  FROM {cm.config.T_TRAIN} t
  JOIN {cm.config.T_EVENTS} e ON e.branch_id = t.branch_id AND e.ld_id = t.ld_id
  CROSS JOIN mx
  WHERE t.product_id = 4 AND t.cohort_month BETWEEN DATE '2026-04-01' AND DATE '2026-07-01'
)
SELECT cohort,
       count(*)                                                     AS loans,
       count_if(max_dpd > 0)                                        AS any_delay,
       round(100.0 * count_if(max_dpd > 0) / count(*), 2)           AS any_delay_pct,
       sum(ever30_mob3)                                             AS ever30,
       round(100.0 * sum(ever30_mob3) / count(*), 2)                AS ever30_pct,
       sum(ever60_mob3)                                             AS ever60,
       round(100.0 * sum(ever60_mob3) / NULLIF(sum(ever30_mob3), 0), 2) AS ever30_to_60_pct,
       count_if(ever30_mob3 = 1 AND max_dpd <= 60)                  AS e30_stopped_31_60,
       round(100.0 * count_if(ever30_mob3 = 1 AND max_dpd <= 60) / NULLIF(sum(ever30_mob3), 0), 2) AS e30_stopped_31_60_pct,
       count_if(ever30_mob3 = 1 AND max_dpd <= 60 AND last_dpd = 0 AND closed = 0) AS e30_stopped_now_current,
       count_if(ever30_mob3 = 1 AND max_dpd <= 60 AND closed = 1)   AS e30_stopped_closed,
       count_if(ever30_mob3 = 1 AND last_dpd > 0 AND last_dpd < max_dpd) AS e30_new_episode,
       round(100.0 * count_if(ever30_mob3 = 1 AND last_dpd > 0 AND last_dpd < max_dpd) / NULLIF(sum(ever30_mob3), 0), 2) AS e30_new_episode_pct,
       count_if(ever30_mob3 = 1 AND max_dpd <= 60 AND last_dpd > 0 AND last_dpd < max_dpd) AS e30_stopped_and_new,
       approx_percentile(IF(ever30_mob3 = 1, date_diff('day', first30_date, obs_end_mob3)), 0.5) AS days_from_30_to_obs_end_med,
       round(100.0 * count_if(ever30_mob3 = 1 AND date_diff('day', first30_date, obs_end_mob3) < 30)
             / NULLIF(sum(ever30_mob3), 0), 2)                      AS e30_less_30d_left_pct,
       approx_percentile(IF(ever30_mob3 = 1, max_dpd), 0.5)         AS e30_max_dpd_median
FROM x GROUP BY cohort ORDER BY cohort"""


def main():
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        df = st.run_query(SQL, "consumer")
        st.save_result(df.T.reset_index(), "consumer", show=40)
        st.note = "consumer 2026-04..07"


if __name__ == "__main__":
    main()
