"""Часть 6 (пользователь 2026-12-02): витрины дашборда DataLens D2 и D4 — представления в project, только агрегаты.

D2 project.project.pd_dash_history — продукт × когорта: факт и прогноз рабочей конфигурации версии 1.
   Созревшие когорты: факт и прогноз скользящего бэктеста (pd_backtest, run_monthly.py: Microloan, Consumer, Mortgage —
   логистика + a по 3; Carloan — b0_6; интервал c_p90); созревшие когорты без бэктеста (мало истории) — только факт.
   Прогнозные — из pd_forecast. naive_pct — B0: доля плохих по 6 последним созревшим когортам ≤ min(t − 3, последняя
   созревшая) с n ≥ 200 (у продукта меньше 3 таких когорт — по всем), не меньше 3 когорт, по pd_train.
   segment: dev ≤ 2026-01; holdout_v1 2026-02…07; live — созревшие с 2026-08; forecast — не созревшие.
D4 project.project.pd_dash_vintage — продукт × когорта × MOB 1…12: доли ever30/60/90 на последний день месяца
   (когорта + MOB), только если этот день ≤ последнего снимка. Источник — pd_train + pd_loan_events (в SQL).
Ячейки с n < 30 — small_cell = 1, доли пустые. Ключей кредитов в витринах нет.
Проверки: D2 на 2026-02…07 против pd_backtest_model_v1 (Microloan, Consumer, Carloan) и бэктеста R05 версии 1 (Mortgage)
до 1e-6, MAE holdout против таблицы версии 1 до 0,01 п.п.; D4 ever60 MOB3 = факт D2 по всем созревшим когортам.
Не совпало — стоп (подгонки нет). Представления обновляются сами при перезаписи таблиц run_monthly.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

S = cm.config.PROJECT
D2, D4 = f"{S}.pd_dash_history", f"{S}.pd_dash_vintage"
MIN_CELL = 30
TOL = 1e-6
TOL_R05 = 1e-5                                   # Mortgage: файл R05 округлён до 6 знаков (пользователь, 02.12)
MAE_TOL = 0.01
MAE_V1 = {51: 0.52, 4: 2.75, 24: 2.63}          # таблица «Версия 1», раздел 1 (holdout, n ≥ 200), п.п.
R05_ROWS = "r05_ipo_backtest_rows_20261129_233006.csv"   # бэктест Mortgage версии 1 (a3, c_p90), округлён до 6 знаков

PROD = " ".join(f"WHEN {k} THEN '{v}'" for k, v in cm.PRODUCTS.items())
TH = ", ".join(f"({k}, {v!r})" for k, v in cm.config.TH_V1.items() if k)


def pct(x, n="n_loans"):
    return f"CASE WHEN {n} >= {MIN_CELL} THEN 100 * ({x}) END"


D2_SQL = f"""
CREATE OR REPLACE VIEW {D2} AS
WITH
base AS (
  SELECT product_id, cohort_month, count(*) AS n, sum(ever60_mob3) AS bad, max(matured_mob3) AS matured
  FROM {S}.pd_train GROUP BY 1, 2),
ml AS (SELECT max(cohort_month) AS matured_last FROM base WHERE matured = 1),
pe AS (SELECT product_id, count_if(matured = 1 AND n >= 200) >= 3 AS use_big FROM base GROUP BY 1),
elig AS (SELECT b.* FROM base b JOIN pe ON pe.product_id = b.product_id
         WHERE b.matured = 1 AND (NOT pe.use_big OR b.n >= 200)),
pairs AS (
  SELECT t.product_id, t.cohort_month, e.n, e.bad,
         row_number() OVER (PARTITION BY t.product_id, t.cohort_month ORDER BY e.cohort_month DESC) AS rk
  FROM base t CROSS JOIN ml
  JOIN elig e ON e.product_id = t.product_id
             AND e.cohort_month <= least(date_add('month', -3, t.cohort_month), ml.matured_last)),
naive AS (
  SELECT product_id, cohort_month, CAST(sum(bad) AS double) / sum(n) AS naive, count(*) AS k
  FROM pairs WHERE rk <= 6 GROUP BY 1, 2),
bt AS (
  SELECT product_id, CAST(cohort || '-01' AS date) AS cohort_month, pred, lo, hi, cov
  FROM {S}.pd_backtest),
fc AS (
  SELECT product_id, CAST(cohort || '-01' AS date) AS cohort_month, n, pred, lo, hi
  FROM {S}.pd_forecast WHERE product_id <> 0),
th AS (SELECT * FROM (VALUES {TH}) AS x(product_id, th)),
r AS (
  SELECT b.product_id, b.cohort_month,
         CASE WHEN b.matured = 1 THEN b.n ELSE COALESCE(f.n, b.n) END AS n_loans,
         b.matured,
         CASE WHEN b.matured = 1 THEN CAST(b.bad AS double) / b.n END AS fact,
         CASE WHEN b.matured = 1 THEN bt.pred ELSE f.pred END AS pred,
         CASE WHEN b.matured = 1 THEN bt.lo ELSE f.lo END AS lo,
         CASE WHEN b.matured = 1 THEN bt.hi ELSE f.hi END AS hi,
         CASE WHEN b.matured = 1 THEN bt.cov END AS cov,
         CASE WHEN nv.k >= 3 THEN nv.naive END AS naive
  FROM base b
  LEFT JOIN bt ON bt.product_id = b.product_id AND bt.cohort_month = b.cohort_month
  LEFT JOIN fc f ON f.product_id = b.product_id AND f.cohort_month = b.cohort_month
  LEFT JOIN naive nv ON nv.product_id = b.product_id AND nv.cohort_month = b.cohort_month
  WHERE b.matured = 1 OR f.product_id IS NOT NULL)
SELECT CASE r.product_id {PROD} END AS product,
       r.product_id,
       r.cohort_month,
       r.n_loans,
       IF(r.n_loans < {MIN_CELL}, 1, 0) AS small_cell,
       {pct('r.fact', 'r.n_loans')} AS fact_pct,
       {pct('r.pred', 'r.n_loans')} AS forecast_pct,
       {pct('r.lo', 'r.n_loans')} AS lo_pct,
       {pct('r.hi', 'r.n_loans')} AS hi_pct,
       {pct('r.naive', 'r.n_loans')} AS naive_pct,
       CASE WHEN r.matured = 0 THEN 'forecast'
            WHEN r.cohort_month <= DATE '2026-01-01' THEN 'dev'
            WHEN r.cohort_month <= DATE '2026-07-01' THEN 'holdout_v1'
            ELSE 'live' END AS segment,
       CASE WHEN r.matured = 1 AND r.n_loans >= {MIN_CELL} AND r.cov IS NOT NULL THEN CAST(r.cov AS integer) END AS in_interval,
       100 * th.th AS th_pct,
       'v1' AS model_version
FROM r JOIN th ON th.product_id = r.product_id
"""

D4_SQL = f"""
CREATE OR REPLACE VIEW {D4} AS
WITH
cal AS (SELECT max(v_date) AS max_v FROM {S}.pd_snap_calendar),
t AS (
  SELECT tr.product_id, tr.cohort_month, e.first30_date, e.first60_date, e.first90_date
  FROM {S}.pd_train tr
  JOIN {S}.pd_loan_events e ON e.branch_id = tr.branch_id AND e.ld_id = tr.ld_id),
g AS (
  SELECT t.product_id, t.cohort_month, m.mob,
         date_add('day', -1, date_add('month', m.mob + 1, t.cohort_month)) AS mob_end,
         count(*) AS n_loans,
         count_if(t.first30_date <= date_add('day', -1, date_add('month', m.mob + 1, t.cohort_month))) AS b30,
         count_if(t.first60_date <= date_add('day', -1, date_add('month', m.mob + 1, t.cohort_month))) AS b60,
         count_if(t.first90_date <= date_add('day', -1, date_add('month', m.mob + 1, t.cohort_month))) AS b90
  FROM t CROSS JOIN UNNEST(sequence(1, 12)) AS m(mob)
  GROUP BY 1, 2, 3)
SELECT CASE g.product_id {PROD} END AS product,
       g.product_id, g.cohort_month, g.mob, g.mob_end, g.n_loans,
       IF(g.n_loans < {MIN_CELL}, 1, 0) AS small_cell,
       {pct('CAST(g.b30 AS double) / g.n_loans', 'g.n_loans')} AS ever30_pct,
       {pct('CAST(g.b60 AS double) / g.n_loans', 'g.n_loans')} AS ever60_pct,
       {pct('CAST(g.b90 AS double) / g.n_loans', 'g.n_loans')} AS ever90_pct
FROM g CROSS JOIN cal
WHERE g.mob_end <= cal.max_v
"""


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {"min_cell": MIN_CELL}) as st:
        st.run_statement(D2_SQL, "view D2")
        st.run_statement(D4_SQL, "view D4")
        d2 = st.run_query(f"SELECT * FROM {D2}", "D2")
        d4 = st.run_query(f"SELECT * FROM {D4}", "D4")
        d2["cohort"] = pd.to_datetime(d2.cohort_month).dt.strftime("%Y-%m")
        d4["cohort"] = pd.to_datetime(d4.cohort_month).dt.strftime("%Y-%m")
        # уникальность ключей витрин
        dup2 = int(d2.duplicated(["product_id", "cohort"]).sum())
        dup4 = int(d4.duplicated(["product_id", "cohort", "mob"]).sum())

        # 1) D2 на 2026-02…07 против версии 1
        hv = d2[d2.segment == "holdout_v1"].copy()
        v1 = st.run_query(f"SELECT product_id, cohort, p3_pred, p3_lo, p3_hi FROM {cm.T_BACKTEST}_model_v1 "
                          "WHERE cohort BETWEEN '2026-02' AND '2026-07' AND product_id IN (51, 4, 34)", "bt v1")
        v1 = v1.rename(columns={"p3_pred": "pred_v1", "p3_lo": "lo_v1", "p3_hi": "hi_v1"})
        r05 = pd.read_csv(cm.RESULTS / R05_ROWS)
        r05 = r05[(r05.cohort >= "2026-02") & (r05.cohort <= "2026-07")]
        r05 = pd.DataFrame({"product_id": 24, "cohort": r05.cohort, "pred_v1": r05.pred_a3, "lo_v1": r05.lo_a3,
                            "hi_v1": r05.hi_a3})
        ref = pd.concat([v1, r05], ignore_index=True)
        cmp = hv.merge(ref, on=["product_id", "cohort"], how="outer", indicator=True)
        cmp_rows = []
        for pid, g in cmp.groupby("product_id"):
            both = g[g["_merge"] == "both"]
            sm = both.small_cell == 1
            d = {k: float((both[f"{c}_pct"] / 100 - both[f"{k}_v1"]).abs()[~sm].max()) if (~sm).any() else float("nan")
                 for k, c in [("pred", "forecast"), ("lo", "lo"), ("hi", "hi")]}
            cmp_rows.append({"product_id": pid, "product": cm.PRODUCTS[pid], "rows": len(g), "both": len(both),
                             "small": int(sm.sum()), "src": "R05 (версия 1, CSV)" if pid == 24 else "pd_backtest_model_v1",
                             **{f"d_{k}": v for k, v in d.items()}})
        cmpd = pd.DataFrame(cmp_rows)
        st.save_result(cmpd, "check_v1", show=10)
        cmpd["tol"] = [TOL_R05 if p == 24 else TOL for p in cmpd.product_id]
        cmpd["ok"] = (cmpd.rows == cmpd.both) & (cmpd[["d_pred", "d_lo", "d_hi"]].fillna(0).max(axis=1) <= cmpd.tol)
        num_ok = bool(cmpd.ok.all())
        # 2) MAE holdout (n ≥ 200) против таблицы версии 1
        mae = []
        for pid, ref_mae in MAE_V1.items():
            g = hv[(hv.product_id == pid) & (hv.n_loans >= cm.SMALL_N)]
            v = float((g.forecast_pct - g.fact_pct).abs().mean())
            mae.append({"product": cm.PRODUCTS[pid], "cohorts": len(g), "mae_d2_pp": v, "mae_v1_pp": ref_mae,
                        "diff": abs(v - ref_mae), "ok": abs(v - ref_mae) <= MAE_TOL})
        mae = pd.DataFrame(mae)
        st.save_result(mae.round(4), "check_mae", show=10)
        mae_ok = bool(mae.ok.all())
        # 3) D4 ever60 MOB3 = факт D2 по всем созревшим когортам
        mat = d2[d2.segment != "forecast"][["product_id", "cohort", "n_loans", "fact_pct", "small_cell"]]
        m3 = d4[d4.mob == 3][["product_id", "cohort", "n_loans", "ever60_pct"]]
        v = mat.merge(m3, on=["product_id", "cohort"], how="left", suffixes=("_d2", "_d4"))
        miss4 = int(v.ever60_pct.isna().sum() - (v.small_cell == 1).sum())
        dv = float((v.fact_pct - v.ever60_pct).abs().max())
        dn = int((v.n_loans_d2 != v.n_loans_d4).sum())
        vint_ok = miss4 == 0 and dn == 0 and dv <= TOL
        # агрегаты витрин
        seg = d2.groupby(["product", "segment"]).size().unstack(fill_value=0)
        st.save_result(seg.reset_index(), "d2_segments", show=10)
        ok = num_ok and mae_ok and vint_ok and dup2 == 0 and dup4 == 0
        st.rows = len(d2) + len(d4)
        st.note = (f"match={ok}; d2_rows={len(d2)}; d4_rows={len(d4)}; num_ok={num_ok}; mae_ok={mae_ok}; vint_ok={vint_ok}; "
                   f"dup2={dup2}; dup4={dup4}; d4_mob3_maxdiff={dv:.1e}; "
                   + "; ".join(f"{r.product}: d_pred={r.d_pred:.1e} d_lo={r.d_lo:.1e} d_hi={r.d_hi:.1e}" for r in cmpd.itertuples()))
        segt = seg.reset_index().rename(columns={"product": "продукт"})
        ctab = pd.DataFrame({"продукт": cmpd["product"], "сверка с": cmpd.src,
                             "когорт": [f"{b} из {a}" for a, b in zip(cmpd.rows, cmpd.both)],
                             "Δ прогноз": cmpd.d_pred.map(lambda x: f"{x:.1e}"), "Δ низ": cmpd.d_lo.map(lambda x: f"{x:.1e}"),
                             "Δ верх": cmpd.d_hi.map(lambda x: f"{x:.1e}")})
        mtab = pd.DataFrame({"продукт": mae["product"], "когорт": mae.cohorts, "MAE из D2, п.п.": mae.mae_d2_pp.map(cm.fmt),
                             "MAE версии 1, п.п.": mae.mae_v1_pp.map(cm.fmt), "совпадает (0,01)": mae.ok.map({True: "да", False: "**нет**"})})
        cm.append_model_conclusion(
            f"## Часть 6 — витрины дашборда (D2, D4)\n- Запуск: {st.run_id}, {st.started}. Скрипт `model/p6_dash_views.py`. "
            "D1, D3, D5 не делались (по решению пользователя: DataLens берёт `pd_forecast` и `pd_load_log` напрямую, "
            "точность — из D2).\n"
            "- Каталог `project` поддерживает `CREATE VIEW` → **витрины — представления**; обновляются сами: при каждой "
            "перезаписи `pd_train`, `pd_backtest`, `pd_forecast`, `pd_loan_events`, `pd_snap_calendar` шагом "
            "`run_monthly.py`. Шаг пересборки в `run_monthly.py` не нужен. `COMMENT` на представления и их колонки — "
            "запрещён правами (PERMISSION_DENIED), поэтому описания колонок — здесь.\n"
            f"- Ячейки с числом выдач < {MIN_CELL}: `small_cell = 1`, доли пустые. Ключей кредитов нет.\n\n"
            f"**D2 `{D2}`** — {len(d2)} строк, одна строка = продукт × когорта:\n"
            "`product` (название), `product_id`, `cohort_month` (дата 1-го числа), `n_loans` (выдач; для прогнозных "
            "Mortgage — из T1), `small_cell`, `fact_pct` (факт ever60@MOB3, %, только созревшие), `forecast_pct`, `lo_pct`, "
            "`hi_pct` (прогноз и 95% интервал рабочей конфигурации v1: для созревших — скользящий бэктест, для "
            "прогнозных — `pd_forecast`), `naive_pct` (B0 по 6 когортам), `segment` (dev / holdout_v1 / live / "
            "forecast), `in_interval` (факт в интервале, 0/1, только созревшие с бэктестом), `th_pct` (порог v1), "
            "`model_version`.\n- Созревшие когорты без бэктеста (первые когорты продукта, мало истории) — только факт.\n\n"
            + cm.md_table(segt) + "\n\n"
            f"**D4 `{D4}`** — {len(d4)} строк, одна строка = продукт × когорта × MOB: `product`, `product_id`, "
            "`cohort_month`, `mob` (1…12), `mob_end` (последний день месяца когорта + MOB), `n_loans`, `small_cell`, "
            "`ever30_pct`, `ever60_pct`, `ever90_pct` (доля кредитов с первой датой 30+/60+/90+ ≤ `mob_end`, %). Строки "
            "только для `mob_end` ≤ последнего снимка.\n\n"
            "**Проверка 1 — D2 на 2026-02…07 против версии 1** (доли; Microloan, Consumer, Carloan — колонки `p3_*` "
            "(c_p90) `pd_backtest_model_v1`, допуск 1e-6; Mortgage — допуск 1e-5). Mortgage сверяется с бэктестом R05 "
            "(`results/" + R05_ROWS + "`): в `pd_backtest_model_v1` у Mortgage строки модели части 3 (b0_3), а не логистики "
            "a по 3, зафиксированной в версии 1; CSV R05 округлён до 6 знаков.\n\n" + cm.md_table(ctab) + "\n\n→ "
            + ("**совпадает**." if num_ok else "**НЕ совпадает.**") + "\n\n"
            "**Проверка 2 — MAE holdout (n ≥ 200) против таблицы «Версия 1»**\n\n" + cm.md_table(mtab) + "\n\n→ "
            + ("**совпадает**." if mae_ok else "**НЕ совпадает.**") + "\n\n"
            f"**Проверка 3 — D4 ever60 MOB3 = факт D2** по всем созревшим когортам: наибольшее расхождение {dv:.1e} п.п., "
            f"расхождений числа выдач {dn}, когорт без MOB3 в D4 {max(miss4, 0)} → "
            + ("**совпадает**." if vint_ok else "**НЕ совпадает.**")
            + f"\n- Дублей ключа: D2 {dup2}, D4 {dup4}.")
        if not ok:
            raise cm.StepError("проверки витрин не сошлись — см. CONCLUSIONS_model.md и results/p6_dash_views_*")


if __name__ == "__main__":
    main()
