"""M07 — прогноз ever60@MOB3 для несозревших когорт 2026-08…2026-11 по продуктам и итогу.

n, прогноз, SE_adj, 95% интервал, P = P(D > th), светофор, флаги «мало данных» (n < 200) и «неполный месяц» (2026-11,
выдачи до 27.11). th — 80-й перцентиль доли плохих продукта по когортам dev с n ≥ 200 (порог «хуже обычного»).
PSI признаков новых когорт против dev (Microloan, Consumer): 0,10–0,25 — умеренный сдвиг, > 0,25 — сильный, прогноз ненадёжен.
Правило «неопределённо» (все продукты и итог): D̂ − 1,96·SE_adj ≤ 0 и D̂ + 1,96·SE_adj ≥ th → светофор «неопределённо»,
флаг interval_flag = «интервал включает и 0, и порог»; «мало данных» главнее (cm.uncertain_rule).
Выход: project.project.pd_forecast и results/m07_forecast_*.csv (агрегаты).
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402


def psi(e, a, eps=1e-4):
    import numpy as np
    cats = sorted(set(e.index) | set(a.index))
    pe = np.array([e.get(c, 0) for c in cats], dtype=float)
    pa = np.array([a.get(c, 0) for c in cats], dtype=float)
    pe, pa = np.maximum(pe / pe.sum(), eps), np.maximum(pa / pa.sum(), eps)
    return float(np.sum((pa - pe) * np.log(pa / pe)))


def main():
    import numpy as np
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        df = cm.load_train(st)
        coh = pd.read_csv(cm.latest_result("m01_cohort_base_cohorts_*.csv"))
        coh["cohort"] = pd.PeriodIndex(coh["cohort"], freq="M")
        fin = json.loads(cm.latest_result("m06_final_fit_final_*.json").read_text(encoding="utf-8"))
        coef_saved = pd.read_csv(cm.latest_result("m06_final_fit_coefficients_*.csv"))
        choice, cres = fin["choice"], fin["c"]

        # порог th: 80-й перцентиль доли плохих по когортам dev с n ≥ 200
        devc = coh[(coh.split == "dev") & (coh.matured == 1)]
        th = {}
        for pid in cm.PRODUCTS:
            d = devc[(devc.product_id == pid) & (devc.n >= cm.SMALL_N)]
            th[pid] = (float(np.percentile(d["fact"], 80)), "n ≥ 200", len(d)) if len(d) >= 3 else \
                      (float(np.percentile(devc[devc.product_id == pid]["fact"], 80)), "все когорты dev (n < 200)",
                       int((devc.product_id == pid).sum()))
        tot = devc.groupby("cohort")[["n", "bad"]].sum()
        tot = tot[tot.n >= cm.SMALL_N]
        th_total = float(np.percentile(tot["bad"] / tot["n"], 80))

        rows, psi_rows, check = [], [], []
        for pid in cm.PRODUCTS:
            c_p = coh[coh.product_id == pid].set_index("cohort").sort_index()
            mat = c_p[(c_p.matured == 1) & (c_p.index <= cm.MATURED_LAST)]
            elig = [c for c in mat.index if mat.loc[c, "n"] >= cm.SMALL_N]
            b0_pool = elig if len(elig) >= cm.MIN_COHORTS else list(mat.index)
            v = choice[str(pid)]["variant"]
            c = cres[str(pid)]["c"]
            fitted = None
            if choice[str(pid)]["model"] == "logit":
                d_p = df[df.product_id == pid]
                tr = d_p[(d_p.matured_mob3 == 1) & (d_p.cohort <= cm.MATURED_LAST)]
                fitted = cm.fit_model(tr)
                cs = coef_saved[coef_saved["product"] == cm.PRODUCTS[pid]].set_index("term")["coef"]
                now = pd.Series(fitted[2].coef_[0], index=fitted[1].get_feature_names_out())
                check.append(float((now - cs.drop("intercept")).abs().max()))
                # PSI: dev против новых когорт (категории финальной модели)
                Xdev = fitted[0].transform(d_p[(d_p.cohort <= cm.DEV_LAST) & (d_p.matured_mob3 == 1)])
                for t in list(cm.FORECAST) + ["все новые"]:
                    sel = d_p[d_p.cohort.isin(cm.FORECAST)] if t == "все новые" else d_p[d_p.cohort == t]
                    Xn = fitted[0].transform(sel)
                    for f in fitted[0].used:
                        psi_rows.append({"product": cm.PRODUCTS[pid], "cohort": str(t), "feature": f,
                                         "psi": psi(Xdev[f].value_counts(), Xn[f].value_counts())})
            for t in cm.FORECAST:
                if t not in c_p.index:
                    continue
                n_t = int(c_p.loc[t, "n"])
                lim = min(t - cm.LAG, cm.MATURED_LAST)
                r = {"product_id": pid, "product": cm.PRODUCTS[pid], "cohort": str(t), "n": n_t, "model": v}
                if fitted is not None:
                    test = df[(df.product_id == pid) & (df.cohort == t)]
                    pd_t = cm.predict_pd(fitted, test)
                    win = [x for x in elig if x <= lim][-cm.SHIFT_VARIANTS[v]:] if cm.SHIFT_VARIANTS.get(v) else []
                    if win:
                        dw = df[(df.product_id == pid) & df.cohort.isin(win)]
                        a, flag = cm.fit_shift(cm.predict_pd(fitted, dw), dw["ever60_mob3"].mean())
                    else:
                        a, flag = 0.0, ""
                    pv = cm.sigmoid(a + cm.logit(pd_t))
                    pred, se = float(pv.mean()), cm.se_logit(pv)
                    r.update(a=a, shift_flag=flag, window=f"{win[0]}…{win[-1]}" if win else "")
                else:
                    w = [x for x in b0_pool if x <= lim][-cm.B0_WINDOW:]
                    pred = mat.loc[w, "bad"].sum() / mat.loc[w, "n"].sum()
                    se = cm.se_b0(pred, n_t)
                    r.update(a=float("nan"), shift_flag="", window=f"{w[0]}…{w[-1]}")
                se_adj, lo, hi = cm.interval(pred, se, c)
                p, light = cm.traffic(pred, se_adj, th[pid][0])
                small = n_t < cm.SMALL_N
                light, iflag = cm.uncertain_rule("мало данных" if small else light, pred, se_adj, th[pid][0])
                r.update(pred=pred, se=se, c=c, se_adj=se_adj, lo=lo, hi=hi, th=th[pid][0], p_above_th=p,
                         light=light, small=small, incomplete=str(t) == "2026-11", interval_flag=iflag)
                rows.append(r)
        fc = pd.DataFrame(rows)
        ps = pd.DataFrame(psi_rows)
        if not ps.empty:
            ps["level"] = np.select([ps.psi > 0.25, ps.psi >= 0.10], ["сильный", "умеренный"], "нет")
            st.save_result(ps.round(4), "psi", show=0)
            strong = ps[(ps.level == "сильный") & (ps.cohort != "все новые")].groupby(["product", "cohort"])["feature"] \
                .apply(lambda s: ",".join(s)).to_dict()
        else:
            strong = {}
        fc["psi_strong"] = fc.apply(lambda r: strong.get((r["product"], r["cohort"]), ""), axis=1)
        fc["unreliable"] = fc["psi_strong"] != ""

        # итог по когортам: D_total = Σ n·D / Σ n; SE_total = sqrt(Σ (n·SE_adj)²) / Σ n
        tot_rows = []
        for t, g in fc.groupby("cohort"):
            N = g.n.sum()
            dtot = float((g.n * g.pred).sum() / N)
            setot = float(math.sqrt(((g.n * g.se_adj) ** 2).sum()) / N)
            p, light = cm.traffic(dtot, setot, th_total)
            light, iflag = cm.uncertain_rule(light, dtot, setot, th_total)
            tot_rows.append({"product_id": 0, "product": "Итого", "cohort": t, "n": int(N), "model": "сумма", "a": float("nan"),
                             "shift_flag": "", "window": "", "pred": dtot, "se": float("nan"), "c": float("nan"),
                             "se_adj": setot, "lo": max(0.0, dtot - 1.96 * setot), "hi": dtot + 1.96 * setot,
                             "th": th_total, "p_above_th": p, "light": light, "small": False,
                             "incomplete": t == "2026-11", "psi_strong": "", "unreliable": bool(g.unreliable.any()),
                             "interval_flag": iflag})
        fc = pd.concat([fc, pd.DataFrame(tot_rows)], ignore_index=True)
        st.save_result(fc.round(6), "forecast", show=30)
        types = {c: "varchar" for c in fc.columns if not pd.api.types.is_numeric_dtype(fc[c])}
        types.update({"product_id": "bigint", "n": "bigint", "small": "boolean", "incomplete": "boolean", "unreliable": "boolean"})
        cm.write_table(st, cm.T_FORECAST, fc, types)
        st.rows = len(fc)
        st.note = f"rows={len(fc)}; coef_check_maxdiff={max(check) if check else 0:.2e}"

        show = fc.copy()
        show["прогноз, %"] = (100 * show.pred).map(cm.fmt)
        show["95% интервал, %"] = show.apply(lambda r: f"{cm.fmt(100 * r.lo)}–{cm.fmt(100 * r.hi)}", axis=1)
        show["th, %"] = (100 * show.th).map(cm.fmt)
        show["P(D > th)"] = show.p_above_th.map(cm.fmt)
        show["флаги"] = show.apply(lambda r: ", ".join(x for x in [
            "мало данных" if r.small else "", "неполный месяц" if r.incomplete else "", r.interval_flag,
            ("сильный сдвиг: " + r.psi_strong) if r.psi_strong else ("ненадёжен (сдвиг в продукте)" if r.unreliable and r["product"] == "Итого" else "")] if x), axis=1)
        tht = "\n".join(f"| {cm.PRODUCTS[p]} | {cm.fmt(100 * v[0])}% | {v[1]}, {v[2]} когорт |" for p, v in th.items())
        psi_txt = ""
        if not ps.empty:
            pv = ps[ps.cohort == "все новые"].sort_values(["product", "psi"], ascending=[True, False])
            pv2 = pv.assign(psi=pv.psi.map(lambda x: cm.fmt(x, 3)))[["product", "feature", "psi", "level"]]
            by_coh = ps[ps.cohort != "все новые"].groupby(["product", "cohort"])["psi"].max().unstack()
            psi_txt = ("\n**PSI признаков: новые когорты 2026-08…11 против dev**\n\n" + cm.md_table(
                pv2.rename(columns={"product": "продукт", "feature": "признак", "psi": "PSI", "level": "сдвиг"}))
                + "\n\nМаксимальный PSI по признакам в каждой новой когорте:\n\n" + cm.md_table(
                by_coh.map(lambda x: cm.fmt(x, 3)).reset_index().rename(columns={"product": "продукт"})) + "\n")
        cm.append_model_conclusion(
            f"## M07 — прогноз на 2026-08…2026-11\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Финальная логистика переобучена тем же кодом на тех же данных; расхождение коэффициентов с M06 — "
            f"{max(check) if check else 0:.1e}. Сдвиг a и окно B0 — по созревшим когортам ≤ min(t − 3, 2026-07).\n"
            f"- Результат: `{cm.T_FORECAST}`, `results/m07_forecast_forecast_*.csv`.\n\n"
            + cm.md_table(show[["product", "cohort", "n", "model", "прогноз, %", "95% интервал, %", "th, %", "P(D > th)",
                                "light", "флаги"]].rename(columns={"product": "продукт", "cohort": "когорта", "model": "модель",
                                                                   "light": "светофор"}))
            + "\n\n**Порог th (временный, статистический: «хуже 4 из 5 прошлых когорт dev»)** — это порог отклонения от нормы, "
              "а не утверждённый риск-аппетит банка; его можно заменить, когда риск-подразделение даст свой.\n\n"
              "| Продукт | th | По чему |\n|---|---|---|\n" + tht +
            f"\n| Итого | {cm.fmt(100 * th_total)}% | итог по когортам dev с n ≥ 200 |\n"
            + psi_txt +
            "\n- **Оговорка о сокращении выдач с 2026-08:** сокращение выдач реальное — банк сократил выдачи, это подтвердил пользователь 2026-11-29; смена маппинга продуктов исключена. Новые когорты маленькие, состав клиентов мог смениться. "
            "Если одобрение ужесточили, прогнозы на 2026-08…11 могут быть завышены: модель не видит ужесточения отбора, "
            "если оно не отражено в признаках.\n"
            "- 2026-11 — неполный месяц (выдачи до 27.11).\n"
            f"- Правило: интервал включает и 0, и порог th → светофор «{cm.UNCERTAIN}» (флаг «{cm.UNCERTAIN_FLAG}»); "
            "прогноз и интервал остаются.\n"
            "- Итог: продукты считаются независимыми, поэтому интервал итога может быть узковат.")


if __name__ == "__main__":
    main()
