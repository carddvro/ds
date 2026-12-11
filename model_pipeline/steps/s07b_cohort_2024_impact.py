"""S07b — почему когорты 2024 не идут в обучение: снимки по месяцам и сколько когорт затронуто.

Только project (pd_snap_calendar, pd_loan_events, pd_t2_stage), нагрузки на Oracle нет, наружу — агрегаты.
Для каждой когорты 2024-01…2025-01 (2025-01 — для сравнения):
  - выдач kur 11/19 по T1; из них с признаками на дату выдачи (снимок ≤ 7 дней) по pd_t2_stage;
  - снимков в месяце выдачи; минимум снимков в месяц и макс. разрыв в окне MOB3 (месяц выдачи + 3).
Когорта «затронута», если в её окне MOB3 есть месяц с одним снимком или разрыв > 5 дней.
Оговорка: доля «с признаками» считается к числу кредитов T1 с kur 11/19, а kur в T1 — min(kur) по
истории кредита; кредит, у которого kur позже сменился на меньший по строке, в знаменатель не попадает,
поэтому доля может быть > 100%.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, parse_args  # noqa: E402
from sql.queries import T2_STAGE  # noqa: E402

MAX_GAP = 5


def main():
    args = parse_args(__doc__)
    import pandas as pd
    with Step(__file__, args, {}) as st:
        cal = st.run_query(f"SELECT v_date, missing_days_before FROM {config.T_CALENDAR} ORDER BY 1", "calendar")
        cal["v_date"] = pd.to_datetime(cal["v_date"])
        cal["m"] = cal["v_date"].dt.to_period("M")
        snaps = cal.groupby("m").size()
        loans = st.run_query(f"""
WITH e AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS m, count(*) AS loans_t1
           FROM {config.T_EVENTS}
           WHERE ld_date >= DATE '2024-01-01' AND ld_date < DATE '2025-02-01' AND TRIM(kur) IN ('11', '19')
           GROUP BY 1),
s AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS m,
             count(DISTINCT CAST(branch_id AS varchar) || '|' || CAST(ld_id AS varchar)) AS loans_with_feat
      FROM {T2_STAGE}
      WHERE ld_date >= DATE '2024-01-01' AND ld_date < DATE '2025-02-01' AND v_date <= date_add('day', 7, ld_date)
      GROUP BY 1)
SELECT e.m, e.loans_t1, COALESCE(s.loans_with_feat, 0) AS loans_with_feat
FROM e LEFT JOIN s ON s.m = e.m ORDER BY 1""", "loans")
        rows = []
        for mon in pd.period_range("2024-01", "2025-01", freq="M"):
            win = pd.period_range(mon, mon + 3, freq="M")
            per = [int(snaps.get(w, 0)) for w in win]
            w_lo, w_hi = win[0].start_time, win[-1].end_time
            g = cal[(cal["v_date"] > w_lo) & (cal["v_date"] <= w_hi)]
            # разрывы только между снимками внутри окна (разрыв перед первым снимком окна — из прошлого месяца)
            gap = int(g["missing_days_before"].iloc[1:].max()) if len(g) > 1 else None
            lr = loans[pd.to_datetime(loans["m"]).dt.to_period("M") == mon]
            lt = int(lr["loans_t1"].iloc[0]) if len(lr) else 0
            lf = int(lr["loans_with_feat"].iloc[0]) if len(lr) else 0
            one_snap = [str(w) for w, n in zip(win, per) if n <= 1]
            rows.append({"cohort": str(mon), "snaps_issue_month": per[0],
                         "snaps_mob0_3": "/".join(map(str, per)), "months_with_le1_snap": ",".join(one_snap),
                         "max_gap_mob3_days": gap, "loans_kur_11_19": lt, "loans_with_features": lf,
                         "features_found_pct": round(100 * lf / lt, 1) if lt else None,
                         "affected": bool(one_snap) or (gap is not None and gap > MAX_GAP)})
        df = pd.DataFrame(rows)
        st.save_result(df, "cohorts", show=20)
        one = [str(m) for m in pd.period_range("2023-12", "2025-01", freq="M") if int(snaps.get(m, 0)) <= 1]
        aff = df[(df["cohort"] < "2025-01") & df["affected"]]["cohort"].tolist()
        st.save_json({"months_with_le1_snapshot": one, "affected_2024_cohorts": aff,
                      "n_affected_2024": len(aff), "loans_2024_kur_11_19": int(df[df.cohort < "2025-01"].loans_kur_11_19.sum()),
                      "loans_2024_with_features": int(df[df.cohort < "2025-01"].loans_with_features.sum())}, "summary")
        st.note = f"one_snap_months={one}; affected_2024={len(aff)}/12"


if __name__ == "__main__":
    main()
