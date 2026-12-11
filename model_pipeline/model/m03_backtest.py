"""M03 — скользящий бэктест (раздел 4): Microloan и Consumer — логистика (без сдвига, a по 3, a по 6) и B0;
Mortgage и Carloan — только B0. Шок c — последовательно, по ошибкам на когортах ≤ t − 3.

Выход: project.project.pd_backtest и results/m03_backtest_rows_*.csv (по когортам, агрегаты);
results/m03_backtest_hist_*.csv — плохие/хорошие по узким корзинам logit(PD) для Gini и калибровки (агрегаты).
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402


def lagged(cohorts, t):
    return [c for c in cohorts if c <= t - cm.LAG]


def main():
    import numpy as np
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        t0 = time.time()
        df = cm.load_train(st)
        coh = pd.read_csv(cm.latest_result("m01_cohort_base_cohorts_*.csv"))
        coh["cohort"] = pd.PeriodIndex(coh["cohort"], freq="M")
        coh = coh[(coh.matured == 1) & (coh.cohort >= cm.FIRST_COHORT) & (coh.cohort <= cm.MATURED_LAST)]
        rows, hists = [], []
        for pid in cm.PRODUCTS:
            c_p = coh[coh.product_id == pid].set_index("cohort").sort_index()
            elig = [c for c in c_p.index if c_p.loc[c, "n"] >= cm.SMALL_N]
            b0_pool = elig if len(elig) >= cm.MIN_COHORTS else list(c_p.index)   # Carloan: все когорты маленькие
            d_p = df[(df.product_id == pid) & (df.matured_mob3 == 1)] if pid in cm.LOGIT_PRODUCTS else None
            for t in c_p.index:
                base = lagged(b0_pool, t)
                if len(lagged(elig if pid in cm.LOGIT_PRODUCTS else b0_pool, t)) < cm.MIN_COHORTS:
                    continue
                n_t, bad_t = int(c_p.loc[t, "n"]), int(c_p.loc[t, "bad"])
                r = {"product_id": pid, "product": cm.PRODUCTS[pid], "cohort": str(t),
                     "split": "dev" if t <= cm.DEV_LAST else "holdout", "n": n_t, "bad": bad_t,
                     "fact": bad_t / n_t if n_t else float("nan"), "small": n_t < cm.SMALL_N}
                w = base[-cm.B0_WINDOW:]
                p0 = c_p.loc[w, "bad"].sum() / c_p.loc[w, "n"].sum()
                r.update(pred_b0=p0, se_b0=cm.se_b0(p0, n_t), b0_window=f"{w[0]}…{w[-1]} ({len(w)})")
                if pid in cm.LOGIT_PRODUCTS:
                    train = d_p[d_p.cohort <= t - cm.LAG]
                    test = d_p[d_p.cohort == t]
                    fitted = cm.fit_model(train)
                    pd_t = cm.predict_pd(fitted, test)
                    y_t = test["ever60_mob3"].astype(int).values
                    r.update(n_train=len(train), n_cols=len(fitted[1].get_feature_names_out()),
                             dropped=",".join(fitted[0].dropped), warn=fitted[3])
                    el = lagged(elig, t)
                    for v, m in cm.SHIFT_VARIANTS.items():
                        if m is None:
                            pv, a, flag = pd_t, 0.0, ""
                        else:
                            win = el[-m:]
                            if len(win) < cm.MIN_COHORTS:
                                r.update({f"pred_{v}": float("nan"), f"se_{v}": float("nan"), f"a_{v}": float("nan"),
                                          f"flag_{v}": "мало когорт"})
                                continue
                            dw = d_p[d_p.cohort.isin(win)]
                            a, flag = cm.fit_shift(cm.predict_pd(fitted, dw), dw["ever60_mob3"].mean())
                            pv = cm.sigmoid(a + cm.logit(pd_t))
                        r.update({f"pred_{v}": float(pv.mean()), f"se_{v}": cm.se_logit(pv), f"a_{v}": a,
                                  f"flag_{v}": flag})
                        h = cm.hist_rows(pv, y_t)
                        h.insert(0, "variant", v)
                        h.insert(0, "cohort", str(t))
                        h.insert(0, "product_id", pid)
                        hists.append(h)
                rows.append(r)
            print(f"  {cm.PRODUCTS[pid]}: когорт в бэктесте {sum(1 for x in rows if x['product_id'] == pid)} "
                  f"({time.time() - t0:.0f} с)", flush=True)
        bt = pd.DataFrame(rows)
        bt["cohort_p"] = pd.PeriodIndex(bt["cohort"], freq="M")

        # шок c — последовательно, без заглядывания вперёд
        for v in cm.VARIANTS:
            pc, sc = f"pred_{v}", f"se_{v}"
            if pc not in bt:
                continue
            for i, r in bt.iterrows():
                if r[pc] != r[pc]:
                    continue
                past = bt[bt.cohort_p <= r.cohort_p - cm.LAG]
                own = past[past.product_id == r.product_id]
                c, k = cm.shock_c(own, pc, sc)
                src = "own"
                if k < cm.MIN_COHORTS:
                    c, k = cm.shock_c(past[past.product_id.isin(cm.LOGIT_PRODUCTS)], pc, sc)
                    src = "c_pooled"
                    if k < cm.MIN_COHORTS:
                        c, k, src = 0.0, 0, "no_shock"
                se_adj, lo, hi = cm.interval(r[pc], r[sc], c)
                bt.loc[i, [f"c_{v}", f"c_n_{v}", f"seadj_{v}", f"lo_{v}", f"hi_{v}"]] = [c, k, se_adj, lo, hi]
                bt.loc[i, f"c_src_{v}"] = src
                bt.loc[i, f"cov_{v}"] = float(lo <= r.fact <= hi)
        bt = bt.drop(columns=["cohort_p"])
        st.save_result(bt, "rows", show=0)
        hist = pd.concat(hists, ignore_index=True)
        st.save_result(hist, "hist", show=0)

        str_cols = [c for c in bt.columns if not pd.api.types.is_numeric_dtype(bt[c]) and c != "small"]
        types = {c: "varchar" for c in str_cols}
        types.update({c: "bigint" for c in ["product_id", "n", "bad", "n_train", "n_cols"]})
        types["small"] = "boolean"
        cm.write_table(st, cm.T_BACKTEST, bt, types)
        st.rows = len(bt)

        cnt = bt.groupby(["product", "split"]).size().unstack(fill_value=0)
        cnt_big = bt[~bt.small].groupby(["product", "split"]).size().unstack(fill_value=0)
        lines = [f"| {p} | {int(cnt.loc[p].get('dev', 0))} ({int(cnt_big.loc[p].get('dev', 0)) if p in cnt_big.index else 0}) | "
                 f"{int(cnt.loc[p].get('holdout', 0))} ({int(cnt_big.loc[p].get('holdout', 0)) if p in cnt_big.index else 0}) | "
                 f"{bt[bt['product'] == p]['cohort'].min()}…{bt[bt['product'] == p]['cohort'].max()} |" for p in cnt.index]
        warns = bt[bt.get("warn", pd.Series(dtype=str)).fillna("") != ""] if "warn" in bt else pd.DataFrame()
        fails = {v: int((bt.get(f"flag_{v}", pd.Series(dtype=str)) == "shift_failed").sum()) for v in ("a3", "a6")}
        drops = sorted(set(x for s in bt.get("dropped", pd.Series(dtype=str)).dropna() for x in s.split(",") if x))
        csrc = bt[[c for c in bt.columns if c.startswith("c_src_")]].stack().value_counts().to_dict()
        st.note = f"rows={len(bt)}; {time.time() - t0:.0f}s"
        cm.append_model_conclusion(
            f"## M03 — скользящий бэктест\n- Запуск: {st.run_id}, {st.started}, {time.time() - t0:.0f} с\n"
            "- Для каждой созревшей когорты t: обучение на когортах ≤ t − 3, признаки и корзины подбираются заново на этих "
            "данных. Для логистики — прогноз без сдвига и с a по 3 и 6 когортам; B0 — по последним 6 когортам ≤ t − 3 с n ≥ 200 "
            "(у Carloan все когорты маленькие, поэтому B0 по всем). Шок c — последовательно, по ошибкам на когортах ≤ t − 3.\n"
            f"- Результат: `{cm.T_BACKTEST}` ({len(bt)} строк), `results/m03_backtest_rows_*.csv`, "
            "гистограммы для Gini и калибровки — `results/m03_backtest_hist_*.csv` (агрегаты).\n\n"
            "| Продукт | Когорт dev (из них n ≥ 200) | Когорт holdout (n ≥ 200) | Тестовые когорты |\n|---|---|---|---|\n"
            + "\n".join(lines) + "\n"
            f"- Не вошли в модель (одна корзина на обучении): {', '.join(drops) if drops else 'нет'}.\n"
            f"- Сходимость: {'все модели сошлись с max_iter=2000' if warns.empty else f'{len(warns)} моделей потребовали max_iter=5000: ' + ', '.join(warns.warn.unique())}.\n"
            f"- Сдвиг a не найден (`shift_failed`): a3 — {fails['a3']}, a6 — {fails['a6']}.\n"
            f"- Источник c по строкам: {', '.join(f'{k} — {v}' for k, v in csrc.items())}.")


if __name__ == "__main__":
    main()
