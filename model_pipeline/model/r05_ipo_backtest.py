"""R05 (часть 4) — скользящий бэктест логистики для Mortgage той же процедурой, что M03, и выбор на dev.

Для каждой созревшей когорты t (≥ 3 когорт с n ≥ 200 на ≤ t − 3): обучение на когортах ≤ t − 3 новой pd_train,
корзины заново; варианты Ф14 — без сдвига (raw), a по 3 (a3), a по 6 (a6). Для сравнения на тех же когортах:
b0_3 и b0_6 (доля плохих по последним 3 / 6 созревшим когортам ≤ t − 3 с n ≥ 200 из новой pd_train).
Шок c — c_p90 (выбран в части 3), последовательно: ошибки своих тестовых когорт ≤ t − 3 с n ≥ 200; меньше 3 —
объединённо Microloan + Consumer (рабочие модели, P02); меньше 3 и там — no_shock.
Выбор на dev (≤ 2026-01): минимальный MAE среди raw, a3, a6 и b0_3; логистика — только если её MAE меньше b0_3.
Holdout (2026-02…07) только показывается: MAE, смещение, покрытие, ширина, Gini, наклон калибровки b.
Выход: results/r05_ipo_backtest_* (агрегаты по когортам и гистограммы logit(PD)).
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402
from m05_holdout import calib  # noqa: E402
from p01_mortgage import predict as b0_predict  # noqa: E402
from p02_shock_c import c_with_fallback  # noqa: E402

PID = 24
LOGIT_V = ["raw", "a3", "a6"]
ALL_V = LOGIT_V + ["b0_3", "b0_6"]
Q = 0.90


def main():
    import numpy as np
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {"c_variant": "c_p90"}) as st:
        t0 = time.time()
        df = cm.load_train(st)
        d = df[(df.product_id == PID) & (df.matured_mob3 == 1) & (df.cohort >= cm.FIRST_COHORT)
               & (df.cohort <= cm.MATURED_LAST)]
        coh = d.groupby("cohort").agg(n=("ever60_mob3", "size"), bad=("ever60_mob3", "sum")).sort_index()
        coh["matured"] = 1
        elig = [c for c in coh.index if coh.loc[c, "n"] >= cm.SMALL_N]
        rows, hists = [], []
        for t in coh.index:
            el = [c for c in elig if c <= t - cm.LAG]
            if len(el) < cm.MIN_COHORTS:
                continue
            n_t, bad_t = int(coh.loc[t, "n"]), int(coh.loc[t, "bad"])
            r = {"cohort": str(t), "split": "dev" if t <= cm.DEV_LAST else "holdout", "n": n_t, "bad": bad_t,
                 "fact": bad_t / n_t}
            train, test = d[d.cohort <= t - cm.LAG], d[d.cohort == t]
            fitted = cm.fit_model(train)
            pd_t = cm.predict_pd(fitted, test)
            y_t = test["ever60_mob3"].astype(int).values
            r.update(n_train=len(train), n_cols=len(fitted[1].get_feature_names_out()),
                     dropped=",".join(fitted[0].dropped), warn=fitted[3])
            for v in LOGIT_V:
                m = cm.SHIFT_VARIANTS[v]
                if m is None:
                    pv, a, flag = pd_t, 0.0, ""
                else:
                    win = el[-m:]
                    dw = d[d.cohort.isin(win)]
                    a, flag = cm.fit_shift(cm.predict_pd(fitted, dw), dw["ever60_mob3"].mean())
                    pv = cm.sigmoid(a + cm.logit(pd_t))
                r.update({f"pred_{v}": float(pv.mean()), f"se_{v}": cm.se_logit(pv), f"a_{v}": a, f"flag_{v}": flag})
                h = cm.hist_rows(pv, y_t)
                h.insert(0, "variant", v)
                h.insert(0, "cohort", str(t))
                hists.append(h)
            hist_c = coh.loc[el]
            for v in ("b0_3", "b0_6"):
                p = b0_predict(hist_c, t, v)
                r.update({f"pred_{v}": p, f"se_{v}": cm.se_b0(p, n_t)})
            rows.append(r)
            print(f"  {t}: n_train={len(train)} ({time.time() - t0:.0f} с)", flush=True)
        bt = pd.DataFrame(rows)
        bt["cp"] = pd.PeriodIndex(bt.cohort, freq="M")

        # c_p90 последовательно; запасной — объединённые ошибки Microloan + Consumer (рабочие модели P02)
        p02 = pd.read_csv(cm.latest_result("p02_shock_c_rows_*.csv"))
        pool = p02[p02.product_id.isin(cm.LOGIT_PRODUCTS)][["cohort", "n", "bad", "fact", "pred", "se"]].copy()
        pool["cp"] = pd.PeriodIndex(pool.cohort, freq="M")
        for v in ALL_V:
            own_all = bt.rename(columns={f"pred_{v}": "pred", f"se_{v}": "se"})[["cp", "n", "bad", "fact", "pred", "se"]]
            for i, r in bt.iterrows():
                c, k, src = c_with_fallback(own_all[own_all.cp <= r.cp - cm.LAG], pool[pool.cp <= r.cp - cm.LAG], Q)
                se_adj, lo, hi = cm.interval(r[f"pred_{v}"], r[f"se_{v}"], c)
                bt.loc[i, [f"c_{v}", f"lo_{v}", f"hi_{v}"]] = [c, lo, hi]
                bt.loc[i, f"c_src_{v}"] = src
                bt.loc[i, f"cov_{v}"] = float(lo <= r.fact <= hi)
        bt = bt.drop(columns=["cp"])
        st.save_result(bt.round(6), "rows", show=0)
        hist = pd.concat(hists, ignore_index=True)
        st.save_result(hist, "hist", show=0)

        # метрики
        met = []
        for split in ("dev", "holdout"):
            g = bt[(bt.split == split) & (bt.n >= cm.SMALL_N)]
            ge = g[g.bad > 0]
            for v in ALL_V:
                r = {"split": split, "variant": v, "cohorts": len(g),
                     "mae_pp": 100 * float(np.mean(np.abs(g[f"pred_{v}"] - g.fact))),
                     "bias_pp": 100 * float(np.mean(g[f"pred_{v}"] - g.fact)),
                     "covered": int(ge[f"cov_{v}"].sum()), "cov_cohorts": len(ge),
                     "width_pp": 100 * float((ge[f"hi_{v}"] - ge[f"lo_{v}"]).mean()),
                     "gini": float("nan"), "calib_b": float("nan")}
                if v in LOGIT_V:
                    h = hist[(hist.variant == v) & hist.cohort.isin(set(g.cohort))]
                    r["gini"] = 2 * cm.auc_from_hist(h) - 1
                    if split == "holdout":
                        _, b, _ = calib(h)
                        r["calib_b"] = b
                met.append(r)
        met = pd.DataFrame(met)
        st.save_result(met.round(4), "metrics", show=20)
        dev = met[met.split == "dev"].set_index("variant")
        best_logit = dev.loc[LOGIT_V, "mae_pp"].idxmin()
        chosen = best_logit if dev.loc[best_logit, "mae_pp"] < dev.loc["b0_3", "mae_pp"] else "b0_3"
        model = "logit" if chosen in LOGIT_V else "b0"
        # прежний результат части 3 (b0_3 по когортам T1, c_p90)
        p01m = pd.read_csv(cm.latest_result("p01_mortgage_metrics_*.csv"))
        p02c = pd.read_csv(cm.latest_result("p02_shock_c_coverage_*.csv"))
        old = p01m[(p01m.split == "holdout") & (p01m.variant == "b0_3")].iloc[0]
        oldc = p02c[(p02c["product"] == cm.PRODUCTS[PID]) & (p02c.split == "holdout") & (p02c.variant == "c_p90")].iloc[0]
        prev = {"mae_pp": float(old.mae_pp), "bias_pp": float(old.bias_pp), "covered": int(oldc.covered),
                "cohorts": int(oldc.cohorts), "width_pp": float(oldc.width_pp)}
        st.save_json({"chosen": chosen, "model": model, "best_logit": best_logit,
                      "dev_mae_pp": dev["mae_pp"].to_dict(), "part3_holdout": prev}, "choice")
        st.rows = len(bt)
        st.note = f"chosen={chosen}; best_logit={best_logit}; dev_mae " + ", ".join(
            f"{v}={dev.loc[v, 'mae_pp']:.2f}" for v in ALL_V)

        def tab(split):
            g = met[met.split == split].set_index("variant").loc[ALL_V].reset_index()
            return pd.DataFrame({
                "вариант": g.variant, "когорт": g.cohorts, "MAE, п.п.": g.mae_pp.map(cm.fmt),
                "смещение, п.п.": g.bias_pp.map(cm.fmt),
                "покрытие 95%": [f"{a} из {b}" for a, b in zip(g.covered, g.cov_cohorts)],
                "ширина, п.п.": g.width_pp.map(cm.fmt), "Gini": g.gini.map(lambda x: cm.fmt(x, 3)),
                **({"наклон b": g.calib_b.map(lambda x: cm.fmt(x, 3))} if split == "holdout" else {})})
        ho = bt[bt.split == "holdout"]
        htab = pd.DataFrame({"когорта": ho.cohort, "n": ho.n, "факт, %": (100 * ho.fact).map(cm.fmt),
                             f"{chosen}, %": (100 * ho[f"pred_{chosen}"]).map(cm.fmt),
                             "интервал, %": [f"{cm.fmt(100 * a)}–{cm.fmt(100 * b)}" for a, b in
                                             zip(ho[f"lo_{chosen}"], ho[f"hi_{chosen}"])],
                             "b0_3, %": (100 * ho["pred_b0_3"]).map(cm.fmt)}
                            | ({f"{best_logit}, %": (100 * ho[f"pred_{best_logit}"]).map(cm.fmt)} if chosen != best_logit else {}))
        hm = met[met.split == "holdout"].set_index("variant")
        cmp_tab = pd.DataFrame([
            ["часть 3: b0_3 по T1, c_p90", cm.fmt(prev["mae_pp"]), cm.fmt(prev["bias_pp"]),
             f"{prev['covered']} из {prev['cohorts']}", cm.fmt(prev["width_pp"]), "—"],
            ["часть 4: b0_3 по новой pd_train", cm.fmt(hm.loc["b0_3", "mae_pp"]), cm.fmt(hm.loc["b0_3", "bias_pp"]),
             f"{int(hm.loc['b0_3', 'covered'])} из {int(hm.loc['b0_3', 'cov_cohorts'])}", cm.fmt(hm.loc["b0_3", "width_pp"]), "—"],
            [f"часть 4: логистика {best_logit}", cm.fmt(hm.loc[best_logit, "mae_pp"]), cm.fmt(hm.loc[best_logit, "bias_pp"]),
             f"{int(hm.loc[best_logit, 'covered'])} из {int(hm.loc[best_logit, 'cov_cohorts'])}",
             cm.fmt(hm.loc[best_logit, "width_pp"]), cm.fmt(hm.loc[best_logit, "gini"], 3)]],
            columns=["вариант", "MAE, п.п.", "смещение, п.п.", "покрытие", "ширина, п.п.", "Gini"])
        why = (f"MAE логистики `{best_logit}` на dev {cm.fmt(dev.loc[best_logit, 'mae_pp'])} п.п. меньше, чем у b0_3 "
               f"({cm.fmt(dev.loc['b0_3', 'mae_pp'])} п.п.)" if model == "logit" else
               f"лучшая логистика `{best_logit}` на dev — MAE {cm.fmt(dev.loc[best_logit, 'mae_pp'])} п.п., не меньше b0_3 "
               f"({cm.fmt(dev.loc['b0_3', 'mae_pp'])} п.п.); по правилу остаётся b0_3")
        drops = sorted(set(x for s in bt.dropped.dropna() for x in str(s).split(",") if x))
        warns = bt[bt.warn.fillna("") != ""]
        csrc = bt[[f"c_src_{chosen}"]].stack().value_counts().to_dict()
        cm.append_model_conclusion(
            f"\n## R05 — бэктест Mortgage и выбор\n- Запуск: {st.run_id}, {st.started}, {time.time() - t0:.0f} с\n"
            f"- Процедура M03 на новой `pd_train`: обучение на когортах ≤ t − 3, корзины заново; тестовых когорт — dev "
            f"{int((bt.split == 'dev').sum())}, holdout {int((bt.split == 'holdout').sum())} ({bt.cohort.min()}…{bt.cohort.max()}). "
            "Шок c — c_p90, последовательно. Покрытие и ширина — по когортам с n ≥ 200 и bad > 0. "
            f"Не вошли в модель (одна корзина на обучении): {', '.join(drops) if drops else 'нет'}. "
            f"Сходимость: {'все модели сошлись' if warns.empty else f'{len(warns)} моделей — ' + ', '.join(warns.warn.unique())}. "
            f"Источник c у выбранного варианта: {', '.join(f'{k} — {v}' for k, v in csrc.items())}.\n\n"
            "**Dev (≤ 2026-01)**\n\n" + cm.md_table(tab("dev")) + "\n\n"
            f"- **Выбор: `{chosen}`** — {why}. Holdout в выборе не участвовал.\n\n"
            "**Holdout (2026-02…07) — только показывается**\n\n" + cm.md_table(tab("holdout")) + "\n\n"
            "**Сравнение с частью 3 (holdout)**\n\n" + cm.md_table(cmp_tab) + "\n\n"
            "**По когортам holdout**\n\n" + cm.md_table(htab))


if __name__ == "__main__":
    main()
