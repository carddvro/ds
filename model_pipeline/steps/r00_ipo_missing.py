"""R00 (часть 4) — ипотеки (kur 11, ld_date ≥ COHORT_START) из pd_loan_events, которых нет в pd_loan_features.
Ключи → project.project.pd_ipo_missing (branch_id, ld_id, ld_date, first_v, lag = first_v − ld_date).
Наружу — только агрегаты: число по когортам, распределение лага, сколько дней снимков нужно прочитать.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, parse_args  # noqa: E402

T_MISSING = f"{config.PROJECT}.pd_ipo_missing"
CONCL = Path(__file__).resolve().parents[1] / "CONCLUSIONS_model.md"


def thn(v):
    return f"{int(v):,}".replace(",", " ")


def md(df):
    out = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    out += ["| " + " | ".join(str(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join(out)


def main():
    args = parse_args(__doc__)
    with Step(__file__, args, {"cohort_start": config.COHORT_START}) as st:
        st.run_statement(f"DROP TABLE IF EXISTS {T_MISSING}", "drop missing")
        n, _ = st.run_statement(f"""
CREATE TABLE {T_MISSING} WITH (format = 'PARQUET') AS
SELECT e.branch_id, e.ld_id, e.ld_date, e.first_v, date_diff('day', e.ld_date, e.first_v) AS lag
FROM {config.T_EVENTS} e
LEFT JOIN {config.T_FEATURES} f ON f.branch_id = e.branch_id AND f.ld_id = e.ld_id
WHERE TRIM(e.kur) = '11' AND e.ld_date >= DATE '{config.COHORT_START}' AND f.ld_id IS NULL""", "create missing")
        coh = st.run_query(f"""
WITH t1 AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS m, count(*) AS t1_mortgage
            FROM {config.T_EVENTS} WHERE TRIM(kur) = '11' AND ld_date >= DATE '{config.COHORT_START}' GROUP BY 1),
m AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS m, count(*) AS missing,
             count_if(lag < 0) AS lag_neg, count_if(lag BETWEEN 0 AND 7) AS lag_0_7,
             count_if(lag BETWEEN 8 AND 14) AS lag_8_14, count_if(lag BETWEEN 15 AND 31) AS lag_15_31,
             count_if(lag > 31) AS lag_gt_31
      FROM {T_MISSING} GROUP BY 1)
SELECT t1.m AS cohort, t1.t1_mortgage, COALESCE(m.missing, 0) AS missing,
       COALESCE(m.lag_neg, 0) AS lag_neg, COALESCE(m.lag_0_7, 0) AS lag_0_7, COALESCE(m.lag_8_14, 0) AS lag_8_14,
       COALESCE(m.lag_15_31, 0) AS lag_15_31, COALESCE(m.lag_gt_31, 0) AS lag_gt_31
FROM t1 LEFT JOIN m ON m.m = t1.m ORDER BY 1""", "by cohort")
        st.save_result(coh, "by_cohort", show=40)
        days = st.run_query(f"""
SELECT count(DISTINCT first_v) AS days_to_read, min(first_v) AS first_day, max(first_v) AS last_day,
       count(*) AS loans_8_31,
       (SELECT count(*) FROM {T_MISSING}) - count(*) - (SELECT count(*) FROM {T_MISSING} WHERE lag > 31) AS other
FROM {T_MISSING} WHERE lag BETWEEN 8 AND 31""", "days")
        st.save_result(days, "days", show=5)
        cal = st.run_query(f"""
SELECT count(*) AS not_in_calendar FROM (SELECT DISTINCT first_v FROM {T_MISSING} WHERE lag BETWEEN 8 AND 31) d
LEFT JOIN {config.T_CALENDAR} c ON CAST(c.v_date AS date) = d.first_v WHERE c.v_date IS NULL""", "calendar check")
        tot = coh[["t1_mortgage", "missing", "lag_neg", "lag_0_7", "lag_8_14", "lag_15_31", "lag_gt_31"]].sum()
        d = days.iloc[0]
        st.rows = int(n or 0)
        st.note = (f"missing={int(tot.missing)}; lag8_14={int(tot.lag_8_14)}; lag15_31={int(tot.lag_15_31)}; "
                   f"lag_gt31={int(tot.lag_gt_31)}; days={int(d.days_to_read)}")
        tab = coh.copy()
        tab["cohort"] = tab["cohort"].astype(str).str[:7]
        tab["доля без признаков, %"] = (100 * tab.missing / tab.t1_mortgage).round(1).astype(str).str.replace(".", ",")
        tab = tab.rename(columns={"cohort": "когорта", "t1_mortgage": "ипотек в T1", "missing": "без признаков",
                                  "lag_neg": "лаг < 0", "lag_0_7": "лаг 0–7", "lag_8_14": "лаг 8–14",
                                  "lag_15_31": "лаг 15–31", "lag_gt_31": "лаг > 31"})
        text = (f"\n---\n\n# Часть 4 — признаки и модель Mortgage (рабочие разделы)\n\n"
                f"## R00 — какие ипотеки без признаков\n- Запуск: {st.run_id}, {st.started}\n"
                f"- Ипотеки (kur 11, выдача ≥ {config.COHORT_START}) из `pd_loan_events`, которых нет в `pd_loan_features`; "
                f"ключи — в `{T_MISSING}` ({thn(n or 0)} строк). Лаг = первый снимок − дата выдачи, дней.\n\n"
                + md(tab) + "\n\n"
                f"- Всего: ипотек в T1 {thn(tot.t1_mortgage)}, без признаков {thn(tot.missing)} "
                "(" + f"{100 * tot.missing / tot.t1_mortgage:.1f}".replace(".", ",") + "%). " f"Лаг 8–14: {thn(tot.lag_8_14)}, 15–31: {thn(tot.lag_15_31)}, "
                f"> 31: {thn(tot.lag_gt_31)} (признаков не будет); лаг 0–7 без признаков: {thn(tot.lag_0_7)}, "
                f"лаг < 0: {thn(tot.lag_neg)}.\n"
                f"- Дней снимков прочитать (разные first_v с лагом 8–31): **{int(d.days_to_read)}** "
                f"({d.first_day} … {d.last_day}); из них нет в календаре: {int(cal.iloc[0, 0])}.\n")
        with CONCL.open("a", encoding="utf-8") as f:
            f.write(text)


if __name__ == "__main__":
    main()
