"""C1 (часть 7, курсовая): представления для API коллектора — ежедневное состояние когорт и состояние загрузки.

project.project.pd_api_cohort_status — на дату последнего снимка (max v_date календаря), одна строка = продукт × когорта:
  snapshot_date, product_id, cohort_month, cohort_age (месяцев от когорты до snapshot_date), n_issued, n_active (last_v =
  последний снимок), n_dpd_1_30, n_dpd_31_60, n_dpd_61_plus (по last_dpd активных; 0 — без просрочки, не в корзинах).
  Выдачи — как в pd_train: pd_loan_features (продукты 4/24/34/51, ld_date ≥ 2025-01-01) ⋈ pd_loan_events.
  Ячейки n_issued < 30 не отдаются. Только агрегаты.
project.project.pd_api_load_state — одна строка: последний снимок календаря, max last_v T1, последний загруженный день
  по журналу pd_load_log для T1/T2/календаря и признак consistent (всё совпадает). API отдаёт данные только при consistent = 1
  (если ежедневная загрузка упала посередине — коллектор в этот день ничего не пишет, в базе проекта остаётся последнее
  целое состояние).
Проверки: сумма корзин ≤ n_active ≤ n_issued во всех строках; n_issued = число выдач pd_train по созревшим когортам;
нет ячеек < 30; одна дата снимка = max календаря; consistent = 1.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, StepError, parse_args  # noqa: E402

S = config.PROJECT
V_STATUS = f"{S}.pd_api_cohort_status"
V_STATE = f"{S}.pd_api_load_state"
MIN_CELL = 30
COLLECTION_LOG = Path(__file__).resolve().parents[1] / "cw2" / "COLLECTION_LOG.md"


def status_sql():
    prods = ", ".join(str(k) for k in config.PRODUCTS)
    return f"""CREATE OR REPLACE VIEW {V_STATUS} AS
WITH mx AS (SELECT max(v_date) AS s FROM {config.T_CALENDAR}),
b AS (
  SELECT f.product_id, CAST(date_trunc('month', f.ld_date) AS date) AS cohort_month,
         count(*)                                                            AS n_issued,
         count_if(e.last_v = mx.s)                                           AS n_active,
         count_if(e.last_v = mx.s AND e.last_dpd BETWEEN 1 AND 30)           AS n_dpd_1_30,
         count_if(e.last_v = mx.s AND e.last_dpd BETWEEN 31 AND 60)          AS n_dpd_31_60,
         count_if(e.last_v = mx.s AND e.last_dpd > 60)                       AS n_dpd_61_plus
  FROM {config.T_FEATURES} f
  JOIN {config.T_EVENTS} e ON e.branch_id = f.branch_id AND e.ld_id = f.ld_id
  CROSS JOIN mx
  WHERE f.product_id IN ({prods}) AND f.ld_date >= DATE '{config.COHORT_START}' AND f.ld_date <= mx.s
  GROUP BY 1, 2)
SELECT mx.s AS snapshot_date, b.product_id, b.cohort_month,
       CAST(date_diff('month', b.cohort_month, mx.s) AS integer) AS cohort_age,
       b.n_issued, b.n_active, b.n_dpd_1_30, b.n_dpd_31_60, b.n_dpd_61_plus
FROM b CROSS JOIN mx
WHERE b.n_issued >= {MIN_CELL}"""


def state_sql():
    return f"""CREATE OR REPLACE VIEW {V_STATE} AS
WITH l AS (SELECT kind, max(snap_to) AS d FROM {config.T_LOAD_LOG} WHERE status = 'loaded' GROUP BY kind),
x AS (SELECT (SELECT max(v_date) FROM {config.T_CALENDAR}) AS snapshot_date,
             (SELECT max(last_v) FROM {config.T_EVENTS}) AS t1_last_v,
             (SELECT d FROM l WHERE kind = 'T1') AS log_t1,
             (SELECT d FROM l WHERE kind = 'T2') AS log_t2,
             (SELECT d FROM l WHERE kind = 'calendar') AS log_calendar,
             (SELECT max(loaded_at) FROM {config.T_LOAD_LOG} WHERE status = 'loaded') AS last_loaded_at)
SELECT snapshot_date, t1_last_v, log_t1, log_t2, log_calendar, last_loaded_at,
       IF(snapshot_date = t1_last_v AND snapshot_date = log_t1 AND snapshot_date = log_t2
          AND snapshot_date = log_calendar, 1, 0) AS consistent
FROM x"""


def main():
    args = parse_args(__doc__)
    with Step(__file__, args, {"views": [V_STATUS, V_STATE]}) as st:
        st.run_statement(status_sql(), "view cohort_status")
        st.run_statement(state_sql(), "view load_state")
        v = st.run_query(f"SELECT * FROM {V_STATUS} ORDER BY product_id, cohort_month", "status")
        state = st.run_query(f"SELECT * FROM {V_STATE}", "state").iloc[0]
        tr = st.run_query(f"""SELECT product_id, cohort_month, count(*) AS n_train FROM {config.T_TRAIN}
WHERE matured_mob3 = 1 GROUP BY 1, 2""", "train counts")
        import pandas as pd
        cols = ["snapshot_date", "product_id", "cohort_month", "cohort_age", "n_issued", "n_active", "n_dpd_1_30",
                "n_dpd_31_60", "n_dpd_61_plus"]
        bsum = v.n_dpd_1_30 + v.n_dpd_31_60 + v.n_dpd_61_plus
        bad_order = int(((bsum > v.n_active) | (v.n_active > v.n_issued) | (v[cols[3:]] < 0).any(axis=1)).sum())
        v["cohort_month"] = pd.to_datetime(v.cohort_month).dt.date
        tr["cohort_month"] = pd.to_datetime(tr.cohort_month).dt.date
        tr_big = tr[tr.n_train >= MIN_CELL]
        m = tr_big.merge(v[["product_id", "cohort_month", "n_issued"]], on=["product_id", "cohort_month"], how="outer",
                         indicator=True)
        m_mat = m[m._merge != "right_only"]                       # созревшие когорты (есть в pd_train с matured_mob3=1)
        missing = int((m_mat._merge == "left_only").sum())
        diff = int((m_mat[m_mat._merge == "both"].n_train != m_mat[m_mat._merge == "both"].n_issued).sum())
        small = int((v.n_issued < MIN_CELL).sum())
        dates = sorted(set(str(x) for x in v.snapshot_date))
        one_date = len(dates) == 1 and dates[0] == str(state.snapshot_date)
        ok = (list(v.columns) == cols and bad_order == 0 and missing == 0 and diff == 0 and small == 0 and one_date
              and int(state.consistent) == 1)
        st.rows = len(v)
        agg = (v.groupby("product_id").agg(cohorts=("cohort_month", "count"), n_issued=("n_issued", "sum"),
                                            n_active=("n_active", "sum"), dpd_1_30=("n_dpd_1_30", "sum"),
                                            dpd_31_60=("n_dpd_31_60", "sum"), dpd_61_plus=("n_dpd_61_plus", "sum"))
               .reset_index())
        st.save_result(agg, "by_product", show=10)
        st.note = (f"ok={ok}; rows={len(v)}; snapshot={dates}; order_bad={bad_order}; train_cells={len(m_mat)}; "
                   f"missing={missing}; diff={diff}; small={small}; consistent={state.consistent}")
        COLLECTION_LOG.parent.mkdir(exist_ok=True)
        tab = "\n".join(f"| {config.PRODUCTS[int(r.product_id)]} ({r.product_id}) | {r.cohorts} | {r.n_issued} | "
                        f"{r.n_active} | {r.dpd_1_30} | {r.dpd_31_60} | {r.dpd_61_plus} |" for r in agg.itertuples())
        with COLLECTION_LOG.open("a", encoding="utf-8") as f:
            f.write(
                f"\n## C1 — представления для API: `pd_api_cohort_status`, `pd_api_load_state`\n"
                f"- Запуск: {st.run_id}, {st.started} (`steps/c1_api_cohort_status.py`)\n"
                f"- `{V_STATUS}`: {len(v)} строк, дата снимка {', '.join(dates)}; 9 полей: {', '.join(cols)}. "
                f"Выдачи — как в `pd_train` (T2 ⋈ T1, продукты 4/24/34/51, когорты с 2025-01); активный — `last_v` = "
                f"последний снимок; корзины — по `last_dpd` (1–30, 31–60, 61+); ячейки < {MIN_CELL} выдач не отдаются.\n"
                f"- `{V_STATE}`: последний снимок {state.snapshot_date}, T1 до {state.t1_last_v}, журнал: T1 {state.log_t1}, "
                f"T2 {state.log_t2}, календарь {state.log_calendar}; consistent = {state.consistent}. API отдаёт данные "
                f"только при consistent = 1.\n\n"
                "| продукт | когорт | выдач | активных | 1–30 | 31–60 | 61+ |\n|---|---|---|---|---|---|---|\n" + tab + "\n\n"
                f"**Проверки:** сумма корзин ≤ n_active ≤ n_issued, счётчики ≥ 0 — нарушений {bad_order}; n_issued = "
                f"выдачи `pd_train` по созревшим когортам (ячейки ≥ {MIN_CELL}): ячеек {len(m_mat)}, нет в представлении "
                f"{missing}, расхождений {diff}; ячеек < {MIN_CELL}: {small}; одна дата = последний снимок: "
                f"{'да' if one_date else 'нет'} → **{'совпадает' if ok else 'НЕ СОВПАДАЕТ'}**.\n")
        if not ok:
            raise StepError("проверки C1 не сошлись: " + st.note)


if __name__ == "__main__":
    main()
