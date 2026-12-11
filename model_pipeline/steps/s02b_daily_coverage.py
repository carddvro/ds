"""S02b — с какого месяца снимки ежедневные (по рабочим дням). Только project, без нагрузки на Oracle.

Источники: календарь pd_snap_calendar (S02) и, для сверки, max(n_snap) по кредиту в каждом куске
pd_t1_summary_part (кредит, живший весь кусок, виден во всех его снимках).
Месяц «ежедневный»: внутри месяца и на стыке со следующим нет разрыва > 5 дней
(5 — самый длинный праздничный разрыв 2025–2026) и снимков ≥ 80% будних дней.
"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, parse_args  # noqa: E402
from sql.queries_fast import T_SUMMARY_PART  # noqa: E402

MAX_GAP = 5


def weekdays(y: int, m: int) -> int:
    d = dt.date(y, m, 1)
    n = 0
    while d.month == m:
        n += d.weekday() < 5
        d += dt.timedelta(days=1)
    return n


def main():
    args = parse_args(__doc__)
    import pandas as pd
    with Step(__file__, args, {}) as st:
        cal = st.run_query(f"SELECT v_date, rows_cnt, missing_days_before FROM {config.T_CALENDAR} ORDER BY v_date",
                           "calendar")
        cal["v_date"] = pd.to_datetime(cal["v_date"])
        cal["next_gap"] = cal["missing_days_before"].shift(-1)          # разрыв после снимка
        cal["mon"] = cal["v_date"].dt.to_period("M")
        months = pd.period_range("2022-11", "2026-11", freq="M")
        rows = []
        for mon in months:
            g = cal[cal["mon"] == mon]
            wd = weekdays(mon.year, mon.month)
            if g.empty:
                rows.append({"month": str(mon), "snaps": 0, "weekdays": wd, "coverage_pct": 0.0,
                             "first_snap": None, "last_snap": None, "max_gap_days": None, "daily": False})
                continue
            gaps = list(g["missing_days_before"].iloc[1:]) + [g["next_gap"].iloc[-1]]
            start_gap = (g["v_date"].iloc[0] - mon.start_time).days        # дней до первого снимка
            end_gap = (mon.end_time.normalize() - g["v_date"].iloc[-1]).days
            max_gap = max([x for x in gaps if x == x] + [start_gap, end_gap])
            cov = 100 * len(g) / wd
            rows.append({"month": str(mon), "snaps": len(g), "weekdays": wd, "coverage_pct": round(cov, 1),
                         "first_snap": g["v_date"].iloc[0].date(), "last_snap": g["v_date"].iloc[-1].date(),
                         "max_gap_days": int(max_gap), "daily": bool(max_gap <= MAX_GAP and cov >= 80)})
        mon_df = pd.DataFrame(rows)
        # первый месяц, начиная с которого все месяцы до конца ежедневные
        daily_from = None
        for i in range(len(mon_df)):
            if mon_df["daily"].iloc[i:].all():
                daily_from = mon_df["month"].iloc[i]
                break
        st.save_result(mon_df, "months", show=60)

        # сверка с pd_t1_summary_part: max(n_snap) в куске = число снимков календаря в куске
        chk = st.run_query(f"""
WITH p AS (SELECT CAST(first_v AS date) AS fv, n_snap FROM {T_SUMMARY_PART}),
c AS (SELECT v_date FROM {config.T_CALENDAR})
SELECT format_datetime(CAST(date_trunc('month', fv) AS timestamp), 'yyyy-MM') AS first_v_month,
       count(*) AS loan_chunk_rows, max(n_snap) AS max_n_snap
FROM p GROUP BY 1 ORDER BY 1""", "summary part")
        st.save_result(chk, "summary_part_check", show=60)

        res = {"daily_from_month": daily_from, "max_gap_rule_days": MAX_GAP,
               "non_daily_months": [r["month"] for r in rows if not r["daily"]],
               "window_2023_11_2024_04": [r for r in rows if "2023-11" <= r["month"] <= "2024-04"]}
        st.save_json(res, "summary")
        print({k: v for k, v in res.items() if k != "window_2023_11_2024_04"})
        st.note = f"daily_from={daily_from}"


if __name__ == "__main__":
    main()
