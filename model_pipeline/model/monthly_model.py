"""Модель версии 1 для run_monthly.py: бэктест (для c) → обучение на всех созревших когортах → прогноз.

Конфигурация фиксированная (config.MODEL_V1), модели заново не выбираются:
  Microloan, Consumer, Mortgage — логистика + сдвиг Ф14 a по 3 последним созревшим когортам с n ≥ 200;
  Carloan — B0 по 6 когортам (b0_6); шок c — c_p90; пороги th — значения версии 1 (config.TH_V1).
Повторяет процедуры M01/M03/M07 (Microloan, Consumer, Carloan), R05/R06 (Mortgage), P02 (c) — те же функции common_model.
Границы когорт — по последнему снимку календаря: созревшая — конец месяца t + 3 ≤ последнего снимка; holdout — 6 последних
созревших; dev — раньше; прогнозные — после последней созревшей до месяца последнего снимка.
Данные по кредитам — только в памяти; наружу — агрегаты по когортам.
"""
import datetime as dt
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402
from m07_forecast import psi  # noqa: E402
from p02_shock_c import c_with_fallback  # noqa: E402

LOGIT = (51, 4, 24)
POOL = cm.LOGIT_PRODUCTS            # запасной c — объединённые ошибки Microloan + Consumer
SHIFT_M = 3
B0_M = 6


def periods(max_v: dt.date) -> dict:
    import pandas as pd
    last_m = pd.Period(max_v, "M")
    m = last_m
    while (m + 3).end_time.date() > max_v:
        m -= 1
    return {"max_v": max_v, "matured_last": m, "holdout": list(pd.period_range(m - 5, m, freq="M")),
            "dev_last": m - 6, "forecast": list(pd.period_range(m + 1, last_m, freq="M")),
            "incomplete": last_m if max_v < last_m.end_time.date() else None, "first": cm.FIRST_COHORT}


def cohort_table(st, df):
    """Как M01: продукт × когорта по pd_train; Mortgage — из T1 (все ипотеки kur 11)."""
    import pandas as pd
    g = (df.groupby(["product_id", "cohort"]).agg(n=("ever60_mob3", "size"), bad=("ever60_mob3", "sum"),
                                                  matured=("matured_mob3", "max")).reset_index())
    g = g[g.product_id != 24]
    ip = cm.mortgage_cohorts(st)
    ip = pd.DataFrame({"product_id": 24, "cohort": pd.to_datetime(ip["cohort_month"]).dt.to_period("M"),
                       "n": ip["n"].astype(int), "bad": ip["bad"].astype(int), "matured": ip["matured"].astype(int)})
    g = pd.concat([g, ip], ignore_index=True)
    g["fact"] = g.bad / g.n
    return g


def _shift(fitted, d_win):
    return cm.fit_shift(cm.predict_pd(fitted, d_win), d_win["ever60_mob3"].mean())


def backtest(df, coh, P, log=print):
    """Скользящий бэктест рабочих моделей версии 1 (M03 для Microloan/Consumer/Carloan, R05 для Mortgage)."""
    import pandas as pd
    rows = []
    for pid in cm.PRODUCTS:
        if pid in LOGIT:
            d = df[(df.product_id == pid) & (df.matured_mob3 == 1) & (df.cohort >= P["first"])
                   & (df.cohort <= P["matured_last"])]
            c_p = d.groupby("cohort").agg(n=("ever60_mob3", "size"), bad=("ever60_mob3", "sum")).sort_index()
            elig = [c for c in c_p.index if c_p.loc[c, "n"] >= cm.SMALL_N]
            for t in c_p.index:
                el = [c for c in elig if c <= t - cm.LAG]
                if len(el) < cm.MIN_COHORTS:
                    continue
                fitted = cm.fit_model(d[d.cohort <= t - cm.LAG])
                pd_t = cm.predict_pd(fitted, d[d.cohort == t])
                win = el[-SHIFT_M:]
                a, flag = _shift(fitted, d[d.cohort.isin(win)])
                pv = cm.sigmoid(a + cm.logit(pd_t))
                n_t, bad_t = int(c_p.loc[t, "n"]), int(c_p.loc[t, "bad"])
                rows.append({"product_id": pid, "cohort": t, "n": n_t, "bad": bad_t, "fact": bad_t / n_t,
                             "model": "a3", "pred": float(pv.mean()), "se": cm.se_logit(pv), "a": a, "shift_flag": flag,
                             "window": f"{win[0]}…{win[-1]}", "warn": fitted[3]})
        else:
            c_p = coh[(coh.product_id == pid) & (coh.matured == 1) & (coh.cohort >= P["first"])
                      & (coh.cohort <= P["matured_last"])].set_index("cohort").sort_index()
            elig = [c for c in c_p.index if c_p.loc[c, "n"] >= cm.SMALL_N]
            pool = elig if len(elig) >= cm.MIN_COHORTS else list(c_p.index)
            for t in c_p.index:
                base = [c for c in pool if c <= t - cm.LAG]
                if len(base) < cm.MIN_COHORTS:
                    continue
                w = base[-B0_M:]
                p0 = c_p.loc[w, "bad"].sum() / c_p.loc[w, "n"].sum()
                n_t, bad_t = int(c_p.loc[t, "n"]), int(c_p.loc[t, "bad"])
                rows.append({"product_id": pid, "cohort": t, "n": n_t, "bad": bad_t, "fact": bad_t / n_t,
                             "model": "b0_6", "pred": float(p0), "se": cm.se_b0(p0, n_t), "a": float("nan"),
                             "shift_flag": "", "window": f"{w[0]}…{w[-1]}", "warn": ""})
        log(f"  бэктест {cm.PRODUCTS[pid]}: {sum(1 for r in rows if r['product_id'] == pid)} когорт")
    bt = pd.DataFrame(rows)
    # c_p90 последовательно (≤ t − 3): свои ошибки, запасной — Microloan + Consumer, иначе no_shock (как P02)
    for i, r in bt.iterrows():
        past = bt[bt.cohort <= r.cohort - cm.LAG]
        c, k, src = c_with_fallback(past[past.product_id == r.product_id], past[past.product_id.isin(POOL)],
                                    config_q())
        se_adj, lo, hi = cm.interval(r.pred, r.se, c)
        bt.loc[i, ["c", "c_n", "se_adj", "lo", "hi", "cov"]] = [c, k, se_adj, lo, hi, float(lo <= r.fact <= hi)]
        bt.loc[i, "c_src"] = src
    bt["split"] = ["dev" if t <= P["dev_last"] else "holdout" for t in bt.cohort]
    bt["small"] = bt.n < cm.SMALL_N
    bt["product"] = bt.product_id.map(cm.PRODUCTS)
    return bt


def config_q():
    return cm.config.C_QUANTILE_V1


def final_c(bt):
    out = {}
    for pid in cm.PRODUCTS:
        c, k, src = c_with_fallback(bt[bt.product_id == pid], bt[bt.product_id.isin(POOL)], config_q())
        out[pid] = {"c": c, "cohorts": k, "src": src}
    return out


def forecast(df, coh, P, cfin):
    """Обучение на всех созревших когортах и прогноз прогнозных когорт; итог; PSI; правило «неопределённо»."""
    import numpy as np
    import pandas as pd
    th = cm.config.TH_V1
    rows, psi_rows = [], []
    for pid in cm.PRODUCTS:
        d_p = df[df.product_id == pid]
        c = cfin[pid]["c"]
        if pid in LOGIT:
            mat = d_p[(d_p.matured_mob3 == 1) & (d_p.cohort >= P["first"]) & (d_p.cohort <= P["matured_last"])]
            cn = mat.groupby("cohort").size().sort_index()
            elig = [x for x in cn.index if cn[x] >= cm.SMALL_N]
            fitted = cm.fit_model(mat)
            Xdev = fitted[0].transform(d_p[(d_p.cohort <= P["dev_last"]) & (d_p.matured_mob3 == 1)])
            for t in list(P["forecast"]) + ["все новые"]:
                sel = d_p[d_p.cohort.isin(P["forecast"])] if t == "все новые" else d_p[d_p.cohort == t]
                if len(sel) == 0:
                    continue
                Xn = fitted[0].transform(sel)
                for f in fitted[0].used:
                    psi_rows.append({"product_id": pid, "cohort": str(t), "feature": f,
                                     "psi": psi(Xdev[f].value_counts(), Xn[f].value_counts())})
        c_p = coh[coh.product_id == pid].set_index("cohort").sort_index()
        matc = c_p[(c_p.matured == 1) & (c_p.index <= P["matured_last"])]
        for t in P["forecast"]:
            if t not in c_p.index:
                continue
            n_t = int(c_p.loc[t, "n"])
            lim = min(t - cm.LAG, P["matured_last"])
            r = {"product_id": pid, "product": cm.PRODUCTS[pid], "cohort": str(t), "n": n_t, "model": cm.config.MODEL_V1[pid]}
            if pid in LOGIT:
                test = d_p[d_p.cohort == t]
                win = [x for x in elig if x <= lim][-SHIFT_M:]
                r["n_feat"] = len(test)
                if len(test) == 0 or not win:
                    pred, se, a, flag = float("nan"), float("nan"), float("nan"), "нет выдач с признаками"
                else:
                    a, flag = _shift(fitted, d_p[d_p.cohort.isin(win)])
                    pv = cm.sigmoid(a + cm.logit(cm.predict_pd(fitted, test)))
                    pred, se = float(pv.mean()), cm.se_logit(pv)
                r.update(a=a, shift_flag=flag, window=f"{win[0]}…{win[-1]}" if win else "")
            else:
                el = [x for x in matc.index if matc.loc[x, "n"] >= cm.SMALL_N]
                pool = el if len(el) >= cm.MIN_COHORTS else list(matc.index)
                w = [x for x in pool if x <= lim][-B0_M:]
                pred = float(matc.loc[w, "bad"].sum() / matc.loc[w, "n"].sum())
                se = cm.se_b0(pred, n_t)
                r.update(a=float("nan"), shift_flag="", window=f"{w[0]}…{w[-1]}", n_feat=n_t)
            se_adj, lo, hi = cm.interval(pred, se, c)
            p, light = cm.traffic(pred, se_adj, th[pid])
            small = n_t < cm.SMALL_N
            light, iflag = cm.uncertain_rule("мало данных" if small else light, pred, se_adj, th[pid])
            r.update(pred=pred, se=se, c=c, se_adj=se_adj, lo=lo, hi=hi, th=th[pid], p_above_th=p, light=light,
                     small=small, incomplete=(P["incomplete"] is not None and t == P["incomplete"]), interval_flag=iflag)
            rows.append(r)
    fc = pd.DataFrame(rows)
    ps = pd.DataFrame(psi_rows)
    strong = {}
    if not ps.empty:
        ps["level"] = np.select([ps.psi > 0.25, ps.psi >= 0.10], ["сильный", "умеренный"], "нет")
        strong = ps[(ps.level == "сильный") & (ps.cohort != "все новые")].groupby(["product_id", "cohort"])["feature"] \
            .apply(lambda s: ",".join(s)).to_dict()
    fc["psi_strong"] = [strong.get((p, t), "") for p, t in zip(fc.product_id, fc.cohort)]
    fc["unreliable"] = fc.psi_strong != ""
    fc["feat_share"] = np.where(fc.product_id == 24, fc.n_feat / fc.n, np.nan)
    tot = []
    for t, g in fc.groupby("cohort"):
        g = g[g.pred.notna()]
        N = int(g.n.sum())
        dtot = float((g.n * g.pred).sum() / N)
        s = float(math.sqrt(((g.n * g.se_adj) ** 2).sum()) / N)
        p, light = cm.traffic(dtot, s, th[0])
        light, iflag = cm.uncertain_rule(light, dtot, s, th[0])
        tot.append({"product_id": 0, "product": "Итого", "cohort": t, "n": N, "model": "сумма", "a": float("nan"),
                    "shift_flag": "", "window": "", "pred": dtot, "se": float("nan"), "c": float("nan"), "se_adj": s,
                    "lo": max(0.0, dtot - 1.96 * s), "hi": dtot + 1.96 * s, "th": th[0], "p_above_th": p, "light": light,
                    "small": False, "incomplete": bool(g.incomplete.any()), "interval_flag": iflag, "psi_strong": "",
                    "unreliable": bool(g.unreliable.any()), "n_feat": int(g.n_feat.sum()), "feat_share": float("nan")})
    fc = pd.concat([fc, pd.DataFrame(tot)], ignore_index=True)
    fc["c_variant"] = "c_p90"
    fc["n_feat"] = fc["n_feat"].astype(int)
    cols = ["product_id", "product", "cohort", "n", "n_feat", "feat_share", "model", "a", "shift_flag", "window", "pred",
            "se", "c", "se_adj", "lo", "hi", "th", "p_above_th", "light", "interval_flag", "small", "incomplete",
            "psi_strong", "unreliable", "c_variant"]
    return fc[cols], ps


FC_TYPES = {"product_id": "bigint", "product": "varchar", "cohort": "varchar", "n": "bigint", "n_feat": "bigint",
            "model": "varchar", "shift_flag": "varchar", "window": "varchar", "light": "varchar", "interval_flag": "varchar",
            "small": "boolean", "incomplete": "boolean", "psi_strong": "varchar", "unreliable": "boolean",
            "c_variant": "varchar"}
BT_TYPES = {"product_id": "bigint", "product": "varchar", "cohort": "varchar", "split": "varchar", "n": "bigint",
            "bad": "bigint", "model": "varchar", "shift_flag": "varchar", "window": "varchar", "warn": "varchar",
            "c_src": "varchar", "c_n": "bigint", "small": "boolean"}
BT_COLS = ["product_id", "product", "cohort", "split", "n", "bad", "fact", "small", "model", "pred", "se", "a",
           "shift_flag", "window", "warn", "c", "c_n", "c_src", "se_adj", "lo", "hi", "cov"]
