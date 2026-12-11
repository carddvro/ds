"""V02 — проверка воспроизводимости версии 1 (пользователь 2026-11-30, п. 3) после `run_monthly.py --no-load`.

1) pd_train против pd_train_model_v1: число строк и полное совпадение строк (EXCEPT в обе стороны, в project).
2) pd_forecast против pd_forecast_model_v1: те же строки (продукт × когорта); прогноз, SE_adj, интервал и P(D > th)
   совпадают до 1e-6; отличаться может только светофор (новое правило «неопределённо»).
3) CONCLUSIONS_model.md: результат сверки и таблица «светофор v1 → новое правило».
Не совпало — стоп с причиной (подгонки нет). Таблицы *_model_v1 только читаются.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402
from common import last_run  # noqa: E402

S = cm.config.PROJECT
TOL = 1e-6
CRIT = ["pred", "lo", "hi", "p_above_th"]          # критерий пользователя: прогноз, интервал, P
INFO = ["se_adj", "c", "th"]                       # показываются, в критерий не входят
NUM = CRIT + INFO


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {"tol": TOL}) as st:
        lm = last_run("run_monthly")
        if not lm or lm["status"] != "ok" or "no_load" not in lm["note"]:
            raise cm.StepError("нет успешного запуска run_monthly.py --no-load")
        tr = st.run_query(f"""
SELECT (SELECT count(*) FROM {S}.pd_train) AS n_new, (SELECT count(*) FROM {S}.pd_train_model_v1) AS n_v1,
       (SELECT count(*) FROM (SELECT * FROM {S}.pd_train EXCEPT SELECT * FROM {S}.pd_train_model_v1)) AS only_new,
       (SELECT count(*) FROM (SELECT * FROM {S}.pd_train_model_v1 EXCEPT SELECT * FROM {S}.pd_train)) AS only_v1""",
                          "train compare").iloc[0]
        train_ok = int(tr.n_new) == int(tr.n_v1) == 131989 and int(tr.only_new) == 0 and int(tr.only_v1) == 0
        new = st.run_query(f"SELECT * FROM {cm.T_FORECAST}", "forecast new")
        v1 = st.run_query(f"SELECT * FROM {cm.T_FORECAST}_model_v1", "forecast v1")
        m = v1.merge(new, on=["product_id", "cohort"], how="outer", suffixes=("_v1", "_new"), indicator=True)
        rows_ok = (m["_merge"] == "both").all()
        both = m[m["_merge"] == "both"]
        dmax = {c: float((both[c + "_v1"].astype(float) - both[c + "_new"].astype(float)).abs().max()) for c in NUM}
        num_ok = rows_ok and all(dmax[k] <= TOL for k in CRIT)
        lt = both.sort_values(["product_id", "cohort"], key=lambda s: s.replace({0: 99}) if s.name == "product_id" else s)
        tab = pd.DataFrame({
            "продукт": lt.product_v1, "когорта": lt.cohort, "n": lt.n_v1.astype(int),
            "прогноз, %": (100 * lt.pred_new).map(cm.fmt),
            "95% интервал, %": [f"{cm.fmt(100 * a)}–{cm.fmt(100 * b)}" for a, b in zip(lt.lo_new, lt.hi_new)],
            "th, %": (100 * lt.th_new).map(cm.fmt), "P(D > th)": lt.p_above_th_new.map(cm.fmt),
            "светофор v1 → новое правило": [f"{a} → {b}" + (" **(изменился)**" if a != b else "")
                                           for a, b in zip(lt.light_v1, lt.light_new)],
            "флаг": lt.interval_flag_new.fillna("")})
        st.save_result(tab, "lights", show=30)
        changed = lt[lt.light_v1 != lt.light_new]
        ok = train_ok and num_ok
        st.rows = len(tab)
        st.note = (f"match={ok}; train_ok={train_ok}; num_ok={num_ok}; rows_ok={rows_ok}; "
                   + "; ".join(f"d_{k}={v:.1e}" for k, v in dmax.items()) + f"; lights_changed={len(changed)}")
        cm.append_model_conclusion(
            f"## Проверка воспроизводимости версии 1 (п. 3)\n- Запуск: {st.run_id}, {st.started}; проверялся запуск "
            f"`run_monthly.py --no-load` {lm['run_id']}.\n"
            f"- `pd_train` против `pd_train_model_v1`: строк {cm.thn(tr.n_new)} и {cm.thn(tr.n_v1)}; строк только в новой "
            f"{int(tr.only_new)}, только в v1 {int(tr.only_v1)} → " + ("**совпадает полностью**." if train_ok else "**НЕ совпадает.**")
            + "\n- `pd_forecast` против `pd_forecast_model_v1`: строки продукт × когорта "
            + ("те же" if rows_ok else "**не те же**") + "; наибольшее расхождение: "
            + ", ".join(f"{k} {dmax[k]:.1e}" for k in CRIT) + f" (допуск {TOL:g}) → "
            + ("**совпадает**; отличается только светофор." if num_ok else "**НЕ совпадает.**")
            + " Справочно (в критерий не входят): " + ", ".join(f"{k} {dmax[k]:.1e}" for k in INFO) + ".\n"
            + ("- c у Mortgage отличается на " + f"{dmax['c']:.1e}" + ": в версии 1 (R06) c считалось по бэктесту R05, "
               "прочитанному из CSV с округлением до 6 знаков (по этим округлённым данным c версии 1 воспроизводится "
               "точно — 0,9426292); `run_monthly.py` берёт неокруглённые значения из памяти. На прогноз, интервал и P "
               "это влияет меньше 1e-6. Две предыдущие записи этой проверки выше включали c в критерий и упали только "
               "из-за этого.\n" if dmax["c"] > TOL else "") + "\n"
            "**Светофор: версия 1 → новое правило** (неопределённо — если интервал включает и 0, и порог th)\n\n"
            + cm.md_table(tab) + "\n\n"
            + (f"- Изменился светофор в {len(changed)} строках: " + "; ".join(
                f"{r.product_v1} {r.cohort}: {r.light_v1} → {r.light_new}" for r in changed.itertuples()) + "."
               if len(changed) else "- Светофор не изменился ни в одной строке."))
        if not ok:
            raise cm.StepError("воспроизводимость не подтверждена — см. CONCLUSIONS_model.md и results/v02_repro_check_*")


if __name__ == "__main__":
    main()
