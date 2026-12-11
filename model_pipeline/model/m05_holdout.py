"""M05 — выбранные варианты на holdout (2026-02…2026-07, n ≥ 200, bad > 0): MAE, смещение, покрытие 95% интервала,
Gini; калибровка по децилям PD и наклон b (объединённо Microloan + Consumer); сравнение с B0.
MAE показывается дважды: со всеми когортами и без Consumer 2026-07 (аномально низкая когорта).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402


def calib(h):
    """Децили PD по гистограмме (объединённо) и наклон b логистической регрессии y на logit(PD)."""
    import numpy as np
    import pandas as pd
    from sklearn.linear_model import LogisticRegression
    g = h.groupby("bin")[["bad", "good", "pd_sum"]].sum().sort_index()
    g["n"] = g["bad"] + g["good"]
    g = g[g["n"] > 0]
    cum = g["n"].cumsum() / g["n"].sum()
    g["dec"] = np.minimum((cum.shift(fill_value=0) * 10).astype(int) + 1, 10)
    d = g.groupby("dec").agg(n=("n", "sum"), bad=("bad", "sum"), pd_sum=("pd_sum", "sum")).reset_index()
    d["pd_mean_pct"] = 100 * d["pd_sum"] / d["n"]
    d["fact_pct"] = 100 * d["bad"] / d["n"]
    x = cm.logit(g["pd_sum"] / g["n"]).reshape(-1, 1)
    X = np.vstack([x, x])
    y = np.r_[np.ones(len(g)), np.zeros(len(g))]
    w = np.r_[g["bad"].values, g["good"].values]
    lr = LogisticRegression(C=np.inf, solver="lbfgs", max_iter=5000).fit(X, y, sample_weight=w)
    return d[["dec", "n", "bad", "pd_mean_pct", "fact_pct"]], float(lr.coef_[0][0]), float(lr.intercept_[0])


def main():
    import numpy as np
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        bt = st.run_query(f"SELECT * FROM {cm.T_BACKTEST}", "backtest")
        hist = pd.read_csv(cm.latest_result("m03_backtest_hist_*.csv"))
        choice = json.loads(cm.latest_result("m04_choose_choice_*.json").read_text(encoding="utf-8"))["choice"]
        bt["key"] = bt["product_id"].astype(str) + "|" + bt["cohort"]
        hist["key"] = hist["product_id"].astype(str) + "|" + hist["cohort"]
        ho_all = bt[bt.split == "holdout"]
        ho = ho_all[(ho_all.n >= cm.SMALL_N) & (ho_all.bad > 0)]

        rows = []
        for pid in cm.PRODUCTS:
            v = choice[str(pid)]["variant"]
            g = ho[ho.product_id == pid]
            for label, gg in [("все когорты", g)] + ([("без 2026-07", g[g.cohort != "2026-07"])] if pid == 4 else []):
                if gg.empty:
                    rows.append({"product": cm.PRODUCTS[pid], "set": label, "cohorts": 0})
                    continue
                r = {"product": cm.PRODUCTS[pid], "set": label, "variant": v, "cohorts": len(gg),
                     "mae_pp": 100 * np.mean(np.abs(gg[f"pred_{v}"] - gg["fact"])),
                     "bias_pp": 100 * np.mean(gg[f"pred_{v}"] - gg["fact"]),
                     "covered": int(gg[f"cov_{v}"].sum()),
                     "mae_b0_pp": 100 * np.mean(np.abs(gg["pred_b0"] - gg["fact"])),
                     "bias_b0_pp": 100 * np.mean(gg["pred_b0"] - gg["fact"]),
                     "covered_b0": int(gg["cov_b0"].sum()), "gini": float("nan")}
                if v != "b0":
                    h = hist[(hist.variant == v) & hist.key.isin(set(gg.key))]
                    r["gini"] = 2 * cm.auc_from_hist(h) - 1
                rows.append(r)
        res = pd.DataFrame(rows)
        st.save_result(res.round(4), "metrics", show=20)

        lp = [p for p in cm.LOGIT_PRODUCTS if choice[str(p)]["model"] == "logit"]
        calib_txt, b = "", float("nan")
        if lp:
            v = choice[str(lp[0])]["variant"]
            h = hist[(hist.variant == v) & hist.key.isin(set(ho[ho.product_id.isin(lp)].key))]
            dec, b, a0 = calib(h)
            st.save_result(dec.round(3), "calibration", show=10)
            calib_txt = ("\n**Калибровка по децилям PD (holdout, Microloan + Consumer объединённо)**\n\n" + cm.md_table(
                dec.assign(pd_mean_pct=dec.pd_mean_pct.map(cm.fmt), fact_pct=dec.fact_pct.map(cm.fmt))
                   .rename(columns={"dec": "дециль", "n": "выдач", "bad": "плохих", "pd_mean_pct": "средний PD, %",
                                    "fact_pct": "факт, %"})) +
                f"\n- Наклон калибровки b = {cm.fmt(b, 3)} (норма 0,8–1,2) → "
                + ("в норме." if 0.8 <= b <= 1.2 else "**вне нормы — сигнал к переобучению** (ранбук: записать, не останавливаться).") + "\n")
        detail = ho_all.copy()
        for p in cm.PRODUCTS:
            v = choice[str(p)]["variant"]
            m = detail.product_id == p
            detail.loc[m, "pred_sel"] = detail.loc[m, f"pred_{v}"]
            detail.loc[m, "lo_sel"] = detail.loc[m, f"lo_{v}"]
            detail.loc[m, "hi_sel"] = detail.loc[m, f"hi_{v}"]
            detail.loc[m, "c_sel"] = detail.loc[m, f"c_{v}"]
            detail.loc[m, "c_src_sel"] = detail.loc[m, f"c_src_{v}"]
        det = detail[["product", "cohort", "n", "fact", "pred_sel", "lo_sel", "hi_sel", "c_sel", "c_src_sel", "pred_b0"]]
        st.save_result(det.round(5), "cohorts", show=30)
        st.note = "; ".join(f"{r.product}/{r.set}: mae={r.mae_pp:.2f} b0={r.mae_b0_pp:.2f}" for r in res.itertuples()
                            if r.cohorts) + f"; b={b:.3f}"

        tbl = res.copy()
        for c in ("mae_pp", "bias_pp", "mae_b0_pp", "bias_b0_pp"):
            tbl[c] = tbl[c].map(cm.fmt)
        tbl["gini"] = tbl["gini"].map(lambda x: cm.fmt(x, 3))
        tbl["покрытие"] = tbl.apply(lambda r: f"{int(r.covered)} из {int(r.cohorts)}" if r.cohorts else "—", axis=1)
        tbl["покрытие B0"] = tbl.apply(lambda r: f"{int(r.covered_b0)} из {int(r.cohorts)}" if r.cohorts else "—", axis=1)
        dd = det.copy()
        dd["факт, %"] = (100 * dd.fact).map(cm.fmt)
        dd["прогноз, %"] = (100 * dd.pred_sel).map(cm.fmt)
        dd["95% интервал, %"] = dd.apply(lambda r: f"{cm.fmt(100 * r.lo_sel)}–{cm.fmt(100 * r.hi_sel)}", axis=1)
        dd["в интервале"] = dd.apply(lambda r: "да" if r.lo_sel <= r.fact <= r.hi_sel else "нет", axis=1)
        dd["B0, %"] = (100 * dd.pred_b0).map(cm.fmt)
        dd["c"] = dd.apply(lambda r: f"{cm.fmt(r.c_sel, 3)} ({r.c_src_sel})", axis=1)
        low_cov = [r for r in res.itertuples() if r.cohorts and r.set == "все когорты" and r.covered < 4 and r.cohorts >= 4]
        cm.append_model_conclusion(
            f"## M05 — точность на holdout (2026-02…2026-07)\n- Запуск: {st.run_id}, {st.started}\n"
            "- Варианты выбраны в M04 на dev; holdout для выбора не использовался. Метрики — по когортам с n ≥ 200 и bad > 0.\n\n"
            + cm.md_table(tbl[["product", "set", "variant", "cohorts", "mae_pp", "mae_b0_pp", "bias_pp", "bias_b0_pp",
                               "покрытие", "покрытие B0", "gini"]].rename(columns={
                "product": "продукт", "set": "когорты", "variant": "вариант", "cohorts": "n когорт", "mae_pp": "MAE, п.п.",
                "mae_b0_pp": "MAE B0, п.п.", "bias_pp": "смещение, п.п.", "bias_b0_pp": "смещение B0, п.п.", "gini": "Gini"}))
            + "\n\n**По когортам holdout (выбранная модель)**\n\n"
            + cm.md_table(dd[["product", "cohort", "n", "факт, %", "прогноз, %", "95% интервал, %", "в интервале", "B0, %", "c"]])
            + "\n" + calib_txt
            + ("- **Покрытие 95% интервала ниже 4 из 6** у: " + ", ".join(r.product for r in low_cov)
               + ". Интервал узок, c недооценён; на будущее — брать c по верхней границе (например, 80-й перцентиль "
                 "относительных ошибок).\n" if low_cov else "- Покрытие 95% интервала — не ниже 4 из 6 у всех продуктов.\n")
            + "- Consumer 2026-07 показана отдельной строкой выше: факт аномально низкий (2,13% при ever30 12,62%); "
              "MAE Consumer приведён со всеми когортами и без 2026-07.")


if __name__ == "__main__":
    main()
