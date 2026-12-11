"""R03 (часть 4) — проверки после дозагрузки ипотек и удаление промежуточных таблиц (раздел 4a).

1) Покрытие: ипотек с признаками в pd_train от числа в T1 (pd_loan_events, kur 11), по когортам; до (pd_train_v1) и после.
2) Сверка с cohort_analysis для Mortgage (как S12): выдачи и ever60@MOB3, созревшие когорты с 2025-07.
3) «Поздние» (лаг признаков 8–31) против «ранних» (≤ 7): медианы суммы, срока, ставки, возраста; ever60@MOB3 по созревшим.
4) Если R02 прошёл (match=True) и запросы 1–3 выполнены — удалить pd_t2_ipo_stage и pd_ipo_missing (проверка →
   удаление → запись). Копии _v1 не удаляются. Наружу — только агрегаты.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
from common import GuardError, Step, StepError, append_conclusion, last_run, parse_args  # noqa: E402

S = config.PROJECT
DROP = [f"{S}.pd_t2_ipo_stage", f"{S}.pd_ipo_missing"]
CONCL = ROOT / "CONCLUSIONS_model.md"
TARGET = config.THRESHOLDS["features_found_pct"]


def thn(v):
    return f"{int(v):,}".replace(",", " ")


def f1(v, nd=1):
    return "—" if v is None or v != v else f"{v:,.{nd}f}".replace(",", " ").replace(".", ",")


def md(df):
    out = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    out += ["| " + " | ".join(str(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join(out)


SQL_COV = f"""
WITH t1 AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS m, count(*) AS t1
            FROM {config.T_EVENTS} WHERE TRIM(kur) = '11' AND ld_date >= DATE '{config.COHORT_START}' GROUP BY 1),
a AS (SELECT cohort_month AS m, count(*) AS n FROM {config.T_TRAIN} WHERE product_id = 24 GROUP BY 1),
b AS (SELECT cohort_month AS m, count(*) AS n FROM {config.T_TRAIN}_v1 WHERE product_id = 24 GROUP BY 1)
SELECT t1.m AS cohort, t1.t1, COALESCE(b.n, 0) AS train_v1, COALESCE(a.n, 0) AS train_new
FROM t1 LEFT JOIN a ON a.m = t1.m LEFT JOIN b ON b.m = t1.m ORDER BY 1"""

SQL_CA = f"""
WITH n AS (SELECT cohort_month, count(*) AS loans_new, sum(ever60_mob3) AS bad_new,
                  count_if(qa_feat_lag_days <= 7) AS loans_early
           FROM {config.T_TRAIN} WHERE product_id = 24 AND matured_mob3 = 1 AND cohort_month >= DATE '{config.CA_START}'
           GROUP BY 1),
o AS (SELECT cohort_month, count(*) AS loans_v1, sum(ever60_mob3) AS bad_v1
      FROM {config.T_TRAIN}_v1 WHERE product_id = 24 AND matured_mob3 = 1 AND cohort_month >= DATE '{config.CA_START}'
      GROUP BY 1),
ca AS (SELECT CAST(cohort_date AS date) AS m, sum(loans_cnt) AS loans_ca, sum(ever60_cnt) AS bad_ca
       FROM {config.T_COHORT_ANALYSIS}
       WHERE period_type = 'month' AND entity_type = 'PHYSICAL' AND age = 3 AND product_id = 24 GROUP BY 1)
SELECT n.cohort_month AS cohort, ca.loans_ca, o.loans_v1, n.loans_new, ca.bad_ca, o.bad_v1, n.bad_new
FROM n LEFT JOIN o ON o.cohort_month = n.cohort_month LEFT JOIN ca ON ca.m = n.cohort_month ORDER BY 1"""

SQL_LATE = f"""
SELECT CASE WHEN qa_feat_lag_days <= 7 THEN 'ранние (лаг ≤ 7)' ELSE 'поздние (лаг 8–31)' END AS grp,
       count(*) AS loans, count_if(matured_mob3 = 1) AS matured,
       approx_percentile(amount, 0.5) AS amount_med, approx_percentile(term_months, 0.5) AS term_med,
       approx_percentile(rate, 0.5) AS rate_med, approx_percentile(client_age, 0.5) AS age_med,
       100.0 * sum(CASE WHEN matured_mob3 = 1 THEN ever60_mob3 END) / NULLIF(count_if(matured_mob3 = 1), 0) AS ever60_pct,
       100.0 * sum(CASE WHEN matured_mob3 = 1 THEN ever30_mob3 END) / NULLIF(count_if(matured_mob3 = 1), 0) AS ever30_pct,
       100.0 * count_if(collat_n > 0) / count(*) AS collat_pct,
       100.0 * count_if(is_new_client = 1) / count(*) AS new_client_pct
FROM {config.T_TRAIN} WHERE product_id = 24 GROUP BY 1 ORDER BY 1 DESC"""

SQL_LATE_COH = f"""
SELECT cohort_month AS cohort,
       count_if(qa_feat_lag_days <= 7) AS early_n, count_if(qa_feat_lag_days > 7) AS late_n,
       100.0 * sum(IF(qa_feat_lag_days <= 7, ever60_mob3, 0)) / NULLIF(count_if(qa_feat_lag_days <= 7), 0) AS early_bad_pct,
       100.0 * sum(IF(qa_feat_lag_days > 7, ever60_mob3, 0)) / NULLIF(count_if(qa_feat_lag_days > 7), 0) AS late_bad_pct
FROM {config.T_TRAIN} WHERE product_id = 24 AND matured_mob3 = 1 GROUP BY 1 ORDER BY 1"""


def main():
    args = parse_args(__doc__)
    with Step(__file__, args, {"drop": DROP}) as st:
        r02 = last_run("r02_ipo_features")
        if not r02 or r02["status"] != "ok" or "match=True" not in r02["note"]:
            raise StepError("нет успешного R02 с match=True — проверки и удаление не выполняются")
        cov = st.run_query(SQL_COV, "coverage")
        cov["pct_v1"] = 100 * cov.train_v1 / cov.t1
        cov["pct_new"] = 100 * cov.train_new / cov.t1
        st.save_result(cov.round(2), "coverage", show=30)
        ca = st.run_query(SQL_CA, "cohort_analysis")
        st.save_result(ca, "cohort_analysis", show=20)
        late = st.run_query(SQL_LATE, "late vs early")
        st.save_result(late.round(3), "late_early", show=5)
        lc = st.run_query(SQL_LATE_COH, "late vs early by cohort")
        st.save_result(lc.round(3), "late_early_cohorts", show=30)

        tot = cov[["t1", "train_v1", "train_new"]].sum()
        low = cov[(cov.pct_new < TARGET) & cov_mask(cov)]
        # 4) удаление промежуточных таблиц (раздел 4a)
        dropped = []
        for t in DROP:
            if t not in config.DROP_4A:
                raise GuardError(f"{t} нет в списке 4a — удаление запрещено")
            name = t.split(".")[-1]
            ex = int(st.run_query("SELECT count(*) FROM project.information_schema.tables "
                                  f"WHERE table_schema = 'project' AND table_name = '{name}'", f"exists {name}").iloc[0, 0])
            if not ex:
                dropped.append((t, None))
                continue
            n = int(st.run_query(f"SELECT count(*) FROM {t}", f"rows {name}").iloc[0, 0])
            st.run_statement(f"DROP TABLE IF EXISTS {t}", f"drop {name}")
            dropped.append((t, n))
        st.note = (f"match=True; coverage {100 * tot.train_v1 / tot.t1:.2f}->{100 * tot.train_new / tot.t1:.2f}%; "
                   f"cohorts_below_{TARGET:g}={len(low)}; dropped=" + ",".join(t.split('.')[-1] for t, _ in dropped))

        ctab = cov.assign(cohort=cov.cohort.astype(str).str[:7], pct_v1=cov.pct_v1.map(f1), pct_new=cov.pct_new.map(f1))
        ctab = ctab[["cohort", "t1", "train_v1", "pct_v1", "train_new", "pct_new"]].rename(columns={
            "cohort": "когорта", "t1": "ипотек в T1", "train_v1": "с признаками было", "pct_v1": "было, %",
            "train_new": "стало", "pct_new": "стало, %"})
        cat = ca.copy()
        cat["cohort"] = cat.cohort.astype(str).str[:7]
        cat["выдачи: разница стало, %"] = (100 * (cat.loans_new - cat.loans_ca) / cat.loans_ca).map(f1)
        cat["ever60 CA, %"] = (100 * cat.bad_ca / cat.loans_ca).map(lambda v: f1(v, 2))
        cat["ever60 было, %"] = (100 * cat.bad_v1 / cat.loans_v1).map(lambda v: f1(v, 2))
        cat["ever60 стало, %"] = (100 * cat.bad_new / cat.loans_new).map(lambda v: f1(v, 2))
        cat = cat[["cohort", "loans_ca", "loans_v1", "loans_new", "выдачи: разница стало, %", "ever60 CA, %",
                   "ever60 было, %", "ever60 стало, %"]].rename(columns={"cohort": "когорта", "loans_ca": "выдачи CA",
                                                                          "loans_v1": "было", "loans_new": "стало"})
        lt = late.copy()
        lt = pd_table(lt)
        lct = lc.assign(cohort=lc.cohort.astype(str).str[:7], early_bad_pct=lc.early_bad_pct.map(lambda v: f1(v, 2)),
                        late_bad_pct=lc.late_bad_pct.map(lambda v: f1(v, 2))).rename(columns={
            "cohort": "когорта", "early_n": "ранних", "late_n": "поздних", "early_bad_pct": "ever60 ранних, %",
            "late_bad_pct": "ever60 поздних, %"})
        e, l_ = late.set_index("grp").loc["ранние (лаг ≤ 7)"], late.set_index("grp").loc["поздние (лаг 8–31)"]
        diff_bad = l_.ever60_pct - e.ever60_pct
        drop_txt = "; ".join(f"`{t}` — " + (f"удалена, строк было {thn(n)}" if n is not None else "уже не было")
                             for t, n in dropped)
        text = (f"\n## R03 — проверки после дозагрузки\n- Запуск: {st.run_id}, {st.started}\n\n"
                f"**Покрытие: ипотек с признаками в pd_train от числа в T1** (цель ≥ {f1(TARGET, 0)}%)\n\n" + md(ctab) + "\n"
                f"- Всего: {f1(100 * tot.train_v1 / tot.t1)}% → **{f1(100 * tot.train_new / tot.t1)}%** "
                f"({thn(tot.train_v1)} → {thn(tot.train_new)} из {thn(tot.t1)}). "
                + (f"Когорт ниже {f1(TARGET, 0)}%: {len(low)} ({', '.join(str(x)[:7] for x in low.cohort)}) — **оговорка**: "
                   "это ипотеки с первым снимком позже 31 дня (R00), признаков для них нет." if len(low) else
                   f"Все когорты ≥ {f1(TARGET, 0)}%.") + "\n\n"
                "**Сверка с `cohort_analysis` (Mortgage, созревшие когорты с 2025-07; было — pd_train_v1)**\n\n" + md(cat) + "\n\n"
                "**«Поздние» (лаг признаков 8–31 дн.) против «ранних» (≤ 7)** — медианы; ever60/ever30@MOB3 — по созревшим\n\n"
                + md(lt) + "\n\n" + md(lct) + "\n"
                f"- ever60@MOB3 у поздних {f1(l_.ever60_pct, 2)}% против {f1(e.ever60_pct, 2)}% у ранних "
                f"({'+' if diff_bad >= 0 else ''}{f1(diff_bad, 2)} п.п.).\n"
                f"- Удаление по разделу 4a (основание — R02 {r02['run_id']}: match=True, проверки выше выполнены): {drop_txt}. "
                "Копии `_v1` не удалялись.\n")
        with CONCL.open("a", encoding="utf-8") as f:
            f.write(text)
        append_conclusion(
            f"## Часть 4 — дозагрузка признаков ипотек (R00–R03)\n- Запуск R03: {st.run_id}, {st.started}\n"
            f"- Признаки ипотек дозагружены с окном 31 день от выдачи (было 7): покрытие Mortgage в `pd_train` "
            f"{f1(100 * tot.train_v1 / tot.t1)}% → {f1(100 * tot.train_new / tot.t1)}% от T1. Подробности — "
            "`CONCLUSIONS_model.md`, раздел «Часть 4». Строки Microloan, Consumer, Carloan в `pd_train` не изменились (R02). "
            f"Резервные копии: `pd_loan_features_v1`, `pd_train_v1`. Промежуточные таблицы: {drop_txt}.")


def cov_mask(cov):
    return cov.t1 > 0


def pd_table(lt):
    out = lt.copy()
    out["amount_med"] = out.amount_med.map(lambda v: thn(v) if v == v else "—")
    for c, nd in [("term_med", 0), ("rate_med", 1), ("age_med", 0), ("ever60_pct", 2), ("ever30_pct", 2),
                  ("collat_pct", 1), ("new_client_pct", 1)]:
        out[c] = out[c].map(lambda v, nd=nd: f1(v, nd))
    return out.rename(columns={"grp": "группа", "loans": "выдач", "matured": "созревших", "amount_med": "сумма, мед.",
                               "term_med": "срок, мес., мед.", "rate_med": "ставка, мед.", "age_med": "возраст, мед.",
                               "ever60_pct": "ever60@MOB3, %", "ever30_pct": "ever30@MOB3, %",
                               "collat_pct": "с залогом, %", "new_client_pct": "новые клиенты, %"})


if __name__ == "__main__":
    main()
