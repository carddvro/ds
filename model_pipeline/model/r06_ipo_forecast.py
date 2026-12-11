"""R06 (часть 4) — прогноз Mortgage 2026-08…11 по выбору R05; Microloan, Consumer, Carloan не меняются.

pd_forecast → pd_forecast_v2 (копия создаётся только если её нет; _v1 не трогается).
Логистика: финальная модель на всех созревших когортах ≤ 2026-07 (как M06); c — c_p90 по всем когортам dev + holdout
бэктеста R05; прогноз, интервал, P и светофор по порогу th Mortgage (из pd_forecast); флаги и PSI — как в M07.
b0_3: прогноз b0_3 по новой pd_train, c — c_p90 по R05, светофор «в разработке» и флаг
«прогноз грубый: признаки при выдаче не улучшили прогноз, интервал неинформативен».
Строки «Итого» пересчитываются (как в M07). Остальные продукты сверяются с pd_forecast_v2; pd_forecast
перезаписывается только после сверки в памяти и проверяется чтением. Только агрегаты.
**Устарел (2026-11-30):** прогноз версии 1 считает `run_monthly.py`; шаг остановлен проверкой в начале main, чтобы не перезаписать pd_forecast. Правило «неопределённо» — cm.uncertain_rule.
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402
from m07_forecast import psi  # noqa: E402
from p01_mortgage import predict as b0_predict  # noqa: E402
from p02_shock_c import c_with_fallback  # noqa: E402

PID = 24
Q = 0.90
FLAG_B0 = "прогноз грубый: признаки при выдаче не улучшили прогноз, интервал неинформативен"


def main():
    import numpy as np
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        raise cm.StepError("шаг устарел (2026-11-30): прогноз версии 1 — run_monthly.py")
        name = cm.T_FORECAST.split(".")[-1] + "_v2"
        ex = int(st.run_query("SELECT count(*) FROM project.information_schema.tables "
                              f"WHERE table_schema = 'project' AND table_name = '{name}'", "v2 exists").iloc[0, 0])
        if not ex:
            st.run_statement(f"CREATE TABLE {cm.T_FORECAST}_v2 WITH (format = 'PARQUET') AS SELECT * FROM {cm.T_FORECAST}",
                             "backup v2")
        v2 = st.run_query(f"SELECT * FROM {cm.T_FORECAST}_v2", "forecast v2")
        ch = json.loads(cm.latest_result("r05_ipo_backtest_choice_*.json").read_text(encoding="utf-8"))
        bt = pd.read_csv(cm.latest_result("r05_ipo_backtest_rows_*.csv"))
        chosen, model = ch["chosen"], ch["model"]
        df = cm.load_train(st)
        d_p = df[df.product_id == PID]
        mat = d_p[(d_p.matured_mob3 == 1) & (d_p.cohort >= cm.FIRST_COHORT) & (d_p.cohort <= cm.MATURED_LAST)]
        coh = mat.groupby("cohort").agg(n=("ever60_mob3", "size"), bad=("ever60_mob3", "sum")).sort_index()
        elig = [c for c in coh.index if coh.loc[c, "n"] >= cm.SMALL_N]

        # c — c_p90 по всем когортам бэктеста R05 (dev + holdout), запасной — Microloan + Consumer (P02)
        own = bt.rename(columns={f"pred_{chosen}": "pred", f"se_{chosen}": "se"})[["n", "bad", "fact", "pred", "se"]]
        p02 = pd.read_csv(cm.latest_result("p02_shock_c_rows_*.csv"))
        pool = p02[p02.product_id.isin(cm.LOGIT_PRODUCTS)][["n", "bad", "fact", "pred", "se"]]
        c, k, src = c_with_fallback(own, pool, Q)

        old = v2[v2.product_id == PID].set_index("cohort")
        th = float(old.th.iloc[0])
        fitted, coefs, psi_rows = None, None, []
        if model == "logit":
            fitted = cm.fit_model(mat)
            names = fitted[1].get_feature_names_out()
            coefs = pd.concat([pd.DataFrame({"term": ["intercept"], "coef": [fitted[2].intercept_[0]]}),
                               pd.DataFrame({"term": names, "coef": fitted[2].coef_[0]})], ignore_index=True)
            st.save_result(coefs.round(6), "coefficients", show=0)
            Xdev = fitted[0].transform(d_p[(d_p.cohort <= cm.DEV_LAST) & (d_p.matured_mob3 == 1)])
            for t in list(cm.FORECAST) + ["все новые"]:
                sel = d_p[d_p.cohort.isin(cm.FORECAST)] if t == "все новые" else d_p[d_p.cohort == t]
                Xn = fitted[0].transform(sel)
                for f in fitted[0].used:
                    psi_rows.append({"product": cm.PRODUCTS[PID], "cohort": str(t), "feature": f,
                                     "psi": psi(Xdev[f].value_counts(), Xn[f].value_counts())})
        ps = pd.DataFrame(psi_rows)
        strong = {}
        if not ps.empty:
            ps["level"] = np.select([ps.psi > 0.25, ps.psi >= 0.10], ["сильный", "умеренный"], "нет")
            st.save_result(ps.round(4), "psi", show=0)
            strong = ps[(ps.level == "сильный") & (ps.cohort != "все новые")].groupby("cohort")["feature"] \
                .apply(lambda s: ",".join(s)).to_dict()

        new = v2[v2.product_id != 0].copy()
        if "ipo_flag" not in new.columns:
            new["ipo_flag"] = ""
        new["ipo_flag"] = new["ipo_flag"].fillna("")
        new["interval_flag"] = ""
        n_feat = {}                     # выдач с признаками в pd_train; n в прогнозе — из T1 (как в M07)
        for i, r in new[new.product_id == PID].iterrows():
            t = pd.Period(r.cohort, "M")
            n_t = int(r.n)
            lim = min(t - cm.LAG, cm.MATURED_LAST)
            el = [x for x in elig if x <= lim]
            if model == "logit":
                test = d_p[d_p.cohort == t]
                pd_t = cm.predict_pd(fitted, test)
                m = cm.SHIFT_VARIANTS[chosen]
                win = el[-m:] if m else []
                if win:
                    dw = d_p[d_p.cohort.isin(win)]
                    a, flag = cm.fit_shift(cm.predict_pd(fitted, dw), dw["ever60_mob3"].mean())
                else:
                    a, flag = 0.0, ""
                pv = cm.sigmoid(a + cm.logit(pd_t))
                pred, se = float(pv.mean()), cm.se_logit(pv)
                window = f"{win[0]}…{win[-1]}" if win else ""
                n_feat[str(t)] = len(test)
            else:
                a, flag = float("nan"), ""
                pred = b0_predict(coh.loc[el], t, "b0_3")
                n_feat[str(t)] = int((d_p.cohort == t).sum())
                se = cm.se_b0(pred, n_t)
                window = f"{el[-3]}…{el[-1]}"
            se_adj, lo, hi = cm.interval(pred, se, c)
            p, light = cm.traffic(pred, se_adj, th)
            small = n_t < cm.SMALL_N
            if model != "logit":
                light, ipo_flag = "в разработке", FLAG_B0
            else:
                light, ipo_flag = ("мало данных" if small else light), ""
                light, iflag = cm.uncertain_rule(light, pred, se_adj, th)
                new.loc[i, "interval_flag"] = iflag
            ps_s = strong.get(str(t), "")
            new.loc[i, ["n", "pred", "se", "c", "se_adj", "lo", "hi", "p_above_th", "a"]] = [n_t, pred, se, c, se_adj, lo, hi, p, a]
            new.loc[i, ["model", "window", "light", "shift_flag", "psi_strong", "ipo_flag"]] = \
                [chosen, window, light, flag, ps_s, ipo_flag]
            new.loc[i, "small"] = small
            new.loc[i, "unreliable"] = ps_s != ""
        th_total = float(v2[v2.product_id == 0].th.iloc[0])
        tot = []
        for t, g in new.groupby("cohort"):
            N = g.n.sum()
            dtot = float((g.n * g.pred).sum() / N)
            s = float(math.sqrt(((g.n * g.se_adj) ** 2).sum()) / N)
            p, light = cm.traffic(dtot, s, th_total)
            light, iflag = cm.uncertain_rule(light, dtot, s, th_total)
            base = v2[(v2.product_id == 0) & (v2.cohort == t)].iloc[0].to_dict()
            base.update(n=int(N), pred=dtot, se_adj=s, lo=max(0.0, dtot - 1.96 * s), hi=dtot + 1.96 * s, p_above_th=p,
                        light=light, unreliable=bool(g.unreliable.astype(bool).any()), interval_flag=iflag,
                        ipo_flag=("Mortgage: " + FLAG_B0) if model != "logit" else "")
            tot.append(base)
        fc = pd.concat([new, pd.DataFrame(tot)], ignore_index=True)[list(v2.columns) + [c for c in ("ipo_flag", "interval_flag") if c not in v2.columns]]
        fc["n"] = fc["n"].astype(int)
        # сверка: остальные продукты — те же значения, что в v2
        cols = [c_ for c_ in v2.columns]
        a_ = v2[~v2.product_id.isin([PID, 0])].sort_values(["product_id", "cohort"])[cols].reset_index(drop=True)
        b_ = fc[~fc.product_id.isin([PID, 0])].sort_values(["product_id", "cohort"])[cols].reset_index(drop=True)
        same = len(a_) == len(b_)
        for col in cols if same else []:
            x, y = a_[col], b_[col]
            if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
                ok = np.allclose(x.astype(float), y.astype(float), rtol=0, atol=1e-12, equal_nan=True)
            else:
                ok = (x.astype(str).fillna("") == y.astype(str).fillna("")).all()
            same = same and bool(ok)
        if not same:
            raise cm.StepError("строки Microloan/Consumer/Carloan отличаются от pd_forecast_v2 — запись не выполняется")
        types = {c_: "varchar" for c_ in fc.columns if not pd.api.types.is_numeric_dtype(fc[c_])}
        types.update({"product_id": "bigint", "n": "bigint", "small": "boolean", "incomplete": "boolean", "unreliable": "boolean"})
        cm.write_table(st, cm.T_FORECAST, fc, types)
        back = st.run_query(f"SELECT * FROM {cm.T_FORECAST}", "read back")
        chk = st.run_query(f"""
SELECT count(*) AS diff FROM (
  SELECT product_id, cohort, n, pred, lo, hi, light FROM {cm.T_FORECAST}_v2 WHERE product_id NOT IN (0, {PID})
  EXCEPT
  SELECT product_id, cohort, n, pred, lo, hi, light FROM {cm.T_FORECAST} WHERE product_id NOT IN (0, {PID}))""", "sql check")
        if len(back) != len(fc) or int(chk.iloc[0, 0]) != 0:
            raise cm.StepError(f"после записи: строк {len(back)} ≠ {len(fc)} или отличий в других продуктах {int(chk.iloc[0, 0])}")
        st.save_result(fc.round(6), "forecast", show=30)
        st.save_json({"chosen": chosen, "model": model, "c": c, "c_cohorts": k, "c_src": src, "th": th, "n_feat": n_feat}, "final")

        m = v2.merge(fc, on=["product_id", "cohort"], suffixes=("_old", "_new"))
        m = m[m.product_id.isin([PID, 0])].sort_values(["product_id", "cohort"], ascending=[False, True])
        was = pd.DataFrame({
            "продукт": m.product_old, "когорта": m.cohort, "n": [f"{a} → {b}" if a != b else str(a) for a, b in zip(m.n_old, m.n_new)],
            "прогноз, %": [f"{cm.fmt(100 * a)} → {cm.fmt(100 * b)}" for a, b in zip(m.pred_old, m.pred_new)],
            "интервал, %": [f"{cm.fmt(100 * a)}–{cm.fmt(100 * b)} → {cm.fmt(100 * c_)}–{cm.fmt(100 * d_)}"
                            for a, b, c_, d_ in zip(m.lo_old, m.hi_old, m.lo_new, m.hi_new)],
            "P(D > th)": [f"{cm.fmt(a)} → {cm.fmt(b)}" for a, b in zip(m.p_above_th_old, m.p_above_th_new)],
            "светофор": [f"{a} → {b}" + (" **(изменился)**" if a != b else "") for a, b in zip(m.light_old, m.light_new)]})
        st.save_result(was, "was_now", show=10)
        st.rows = len(fc)
        st.note = f"chosen={chosen}; c={c:.3f} ({src}, {k}); others_same={same}"
        coef_txt = ""
        if coefs is not None:
            t10 = coefs[coefs.term != "intercept"].copy()
            t10 = t10.reindex(t10.coef.abs().sort_values(ascending=False).index).head(10)
            coef_txt = (f"\n**Финальная модель Mortgage** — обучена на {cm.thn(len(mat))} выдачах, {mat.cohort.nunique()} когорт, "
                        f"{len(fitted[1].get_feature_names_out())} дамми; не вошли: {', '.join(fitted[0].dropped) or 'нет'}"
                        f"{'; ' + fitted[3] if fitted[3] else ''}. Топ-10 коэффициентов по модулю:\n\n"
                        + cm.md_table(t10.assign(coef=t10.coef.map(lambda v: cm.fmt(v, 3)),
                                                 OR=np.exp(t10.coef).map(lambda v: cm.fmt(v, 2)))
                                      [["term", "coef", "OR"]].rename(columns={"term": "признак = категория", "coef": "коэф.",
                                                                               "OR": "отношение шансов"})) + "\n")
            if not ps.empty:
                pv = ps[ps.cohort == "все новые"].sort_values("psi", ascending=False)
                coef_txt += ("\n**PSI признаков Mortgage: новые когорты 2026-08…11 против dev**\n\n"
                             + cm.md_table(pv.assign(psi=pv.psi.map(lambda x: cm.fmt(x, 3)))[["feature", "psi", "level"]]
                                           .rename(columns={"feature": "признак", "psi": "PSI", "level": "сдвиг"})) + "\n")
        cm.append_model_conclusion(
            f"\n## R06 — прогноз Mortgage 2026-08…11\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Копия до изменений — `{cm.T_FORECAST}_v2`" + (" (создана сейчас)" if not ex else " (уже была, не перезаписана)")
            + f"; `_v1` не трогалась. Модель Mortgage — **`{chosen}`**"
            + (" (логистика + Ф14)" if model == "logit" else f"; светофор «в разработке», флаг «{FLAG_B0}»")
            + f". c = {cm.fmt(c, 3)} (c_p90, {src}, {k} когорт бэктеста R05). Порог th Mortgage {cm.fmt(100 * th)}% (без изменений).\n"
            f"- Строки Microloan, Consumer, Carloan совпадают с `_v2` (сверка в памяти и запросом после записи). "
            "«Итого» пересчитано (продукты независимы, как в M07)." + (" Во «Итого» добавлен флаг про Mortgage." if model != "logit" else "")
            + "\n" + coef_txt + "\n**Было → стало (Mortgage и итог)**\n\n" + cm.md_table(was))


if __name__ == "__main__":
    main()
