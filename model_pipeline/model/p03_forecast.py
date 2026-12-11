"""P03 — обновлённые прогнозы 2026-08…11: Microloan и Consumer — те же PD и сдвиг (M07), новое c; Mortgage — вариант P01
и новое c; Carloan — прежний прогноз, новое c; итог — как в M07. Пороги th, флаги — как в M07.
Перезаписывает project.project.pd_forecast и pd_backtest (v1 + колонки нового варианта). Только агрегаты.
**Устарел (2026-11-30):** прогноз версии 1 считает `run_monthly.py`; шаг остановлен проверкой в начале main, чтобы не перезаписать pd_forecast. Правило «неопределённо» — cm.uncertain_rule.
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402
from p01_mortgage import predict  # noqa: E402


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        raise cm.StepError("шаг устарел (2026-11-30): прогноз версии 1 — run_monthly.py")
        v1 = st.run_query(f"SELECT * FROM {cm.T_FORECAST}_v1", "forecast v1")
        bt1 = st.run_query(f"SELECT * FROM {cm.T_BACKTEST}_v1", "backtest v1")
        ch = json.loads(cm.latest_result("p02_shock_c_choice_*.json").read_text(encoding="utf-8"))
        rows_p02 = pd.read_csv(cm.latest_result("p02_shock_c_rows_*.csv"))
        coh = pd.read_csv(cm.latest_result("m01_cohort_base_cohorts_*.csv"))
        coh = coh[coh.product_id == 24].copy()
        coh["cohort"] = pd.PeriodIndex(coh.cohort, freq="M")
        coh = coh.set_index("cohort").sort_index()
        ipv, cvar, final = ch["mortgage_variant"], ch["chosen"], ch["final_c"]

        new = v1[v1.product_id != 0].copy()
        new["interval_flag"] = ""
        for i, r in new.iterrows():
            pid = int(r.product_id)
            pred, se = r.pred, r.se
            if pid == 24:
                t = pd.Period(r.cohort, "M")
                lim = min(t - cm.LAG, cm.MATURED_LAST)
                h = coh[(coh.index <= lim) & (coh.n >= cm.SMALL_N) & (coh.matured == 1)]
                pred = predict(h, t, ipv)
                se = cm.se_b0(pred, int(r.n))
                k = int(ipv.split("_")[1]) if ipv.startswith("b0_") else len(h)
                new.loc[i, "window"] = f"{h.index[-k]}…{h.index[-1]}"
                new.loc[i, "model"] = ipv
            c = final[str(pid)]["c"]
            se_adj, lo, hi = cm.interval(pred, se, c)
            p, light = cm.traffic(pred, se_adj, r.th)
            new.loc[i, ["pred", "se", "c", "se_adj", "lo", "hi", "p_above_th"]] = [pred, se, c, se_adj, lo, hi, p]
            new.loc[i, ["light", "interval_flag"]] = list(cm.uncertain_rule("мало данных" if r.small else light, pred, se_adj, r.th))
        th_total = float(v1[v1.product_id == 0].th.iloc[0])
        tot = []
        for t, g in new.groupby("cohort"):
            N = g.n.sum()
            d = float((g.n * g.pred).sum() / N)
            s = float(math.sqrt(((g.n * g.se_adj) ** 2).sum()) / N)
            p, light = cm.traffic(d, s, th_total)
            base = v1[(v1.product_id == 0) & (v1.cohort == t)].iloc[0].to_dict()
            light, iflag = cm.uncertain_rule(light, d, s, th_total)
            base.update(pred=d, se_adj=s, lo=max(0.0, d - 1.96 * s), hi=d + 1.96 * s, p_above_th=p, light=light,
                        interval_flag=iflag)
            tot.append(base)
        fc = pd.concat([new, pd.DataFrame(tot)], ignore_index=True)[list(v1.columns) + ["interval_flag"]]
        fc["c_variant"] = cvar
        types = {c: "varchar" for c in fc.columns if not pd.api.types.is_numeric_dtype(fc[c])}
        types.update({"product_id": "bigint", "n": "bigint", "small": "boolean", "incomplete": "boolean", "unreliable": "boolean"})
        cm.write_table(st, cm.T_FORECAST, fc, types)
        st.save_result(fc.round(6), "forecast", show=0)

        # pd_backtest: v1 + колонки нового варианта
        keep = ["product_id", "cohort", "work", "pred", "se", cvar, f"{cvar}_src", f"lo_{cvar}", f"hi_{cvar}", f"cov_{cvar}"]
        add = rows_p02[keep].rename(columns={"work": "p3_model", "pred": "p3_pred", "se": "p3_se", cvar: "p3_c",
                                             f"{cvar}_src": "p3_c_src", f"lo_{cvar}": "p3_lo", f"hi_{cvar}": "p3_hi",
                                             f"cov_{cvar}": "p3_cov"})
        add["p3_c_variant"] = cvar
        add["cohort"] = add["cohort"].astype(str)
        bt = bt1.merge(add, on=["product_id", "cohort"], how="left")
        btypes = {c: "varchar" for c in bt.columns if not pd.api.types.is_numeric_dtype(bt[c]) and c != "small"}
        btypes.update({c: "bigint" for c in ["product_id", "n", "bad", "n_train", "n_cols"]})
        btypes["small"] = "boolean"
        cm.write_table(st, cm.T_BACKTEST, bt, btypes)

        # было → стало
        m = v1.merge(fc, on=["product_id", "cohort"], suffixes=("_old", "_new"))
        m = m.sort_values(["product_id", "cohort"], key=lambda s: s.replace({0: 99}) if s.name == "product_id" else s)
        tab = pd.DataFrame({
            "продукт": m.product_old, "когорта": m.cohort, "n": m.n_old,
            "прогноз было → стало, %": m.apply(lambda r: f"{cm.fmt(100 * r.pred_old)} → {cm.fmt(100 * r.pred_new)}", axis=1),
            "интервал было, %": m.apply(lambda r: f"{cm.fmt(100 * r.lo_old)}–{cm.fmt(100 * r.hi_old)}", axis=1),
            "интервал стало, %": m.apply(lambda r: f"{cm.fmt(100 * r.lo_new)}–{cm.fmt(100 * r.hi_new)}", axis=1),
            "светофор было → стало": m.apply(lambda r: f"{r.light_old} → {r.light_new}" + (" **(изменился)**" if r.light_old != r.light_new else ""), axis=1)})
        changed = m[m.light_old != m.light_new]
        st.save_result(tab, "was_now", show=0)
        st.rows = len(fc)
        st.note = f"changed_lights={len(changed)}"
        cm.append_model_conclusion(
            f"## P03 — обновлённые прогнозы 2026-08…11\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Microloan и Consumer — прежние PD и сдвиг (M07), новое c ({cvar}); Mortgage — `{ipv}` и новое c; Carloan — прежний "
            f"прогноз, новое c; итог — как в M07. Пороги th и флаги не менялись. `{cm.T_FORECAST}` и `{cm.T_BACKTEST}` "
            "перезаписаны (в бэктесте добавлены колонки `p3_*`); прежние версии — `_v1`.\n\n" + cm.md_table(tab) + "\n\n"
            + ("- Светофор изменился: " + "; ".join(f"{r.product_old} {r.cohort}: {r.light_old} → {r.light_new}"
                                                   for r in changed.itertuples()) + "." if len(changed) else
               "- Светофор не изменился ни в одной строке."))


if __name__ == "__main__":
    main()
