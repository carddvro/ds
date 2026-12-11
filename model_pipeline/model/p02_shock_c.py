"""P02 — варианты шока c (все продукты): c_mean (Ф13, текущий), c_p80, c_p90.

Рабочие модели: Microloan и Consumer — логистика + a по 3 (pd_backtest_v1); Mortgage — вариант P01; Carloan — b0_6.
e = r² − (SE/D̂)², r = (D − D̂)/D̂; c = sqrt(max(0, mean(e) | quantile(e, .8) | quantile(e, .9))).
Последовательно: для когорты t — ошибки тестовых когорт ≤ t − 3 с n ≥ 200 (bad > 0); меньше 3 — объединённо
Microloan + Consumer (c_pooled); меньше 3 и там — no_shock. Интервал D̂ ± 1,96·sqrt(SE² + (c·D̂)²), низ ≥ 0.
Выбор, один для всех продуктов, по объединённым когортам dev с n ≥ 200: самый узкий вариант с покрытием ≥ 90%;
если такого нет — c_p90 с пометкой. Итоговое c — по выбранному варианту на всех когортах dev + holdout (как M06).
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

CVARS = {"c_mean": None, "c_p80": 0.80, "c_p90": 0.90}
TARGET_COV = 0.90


def c_value(rows, q):
    import numpy as np
    r = rows[(rows.n >= cm.SMALL_N) & (rows.pred > 0) & (rows.bad > 0)]
    if len(r) == 0:
        return float("nan"), 0
    e = ((r.fact - r.pred) / r.pred) ** 2 - (r.se / r.pred) ** 2
    v = float(np.mean(e)) if q is None else float(np.quantile(e, q))
    return math.sqrt(max(0.0, v)), len(r)


def c_with_fallback(own, pooled, q):
    c, k = c_value(own, q)
    if k >= cm.MIN_COHORTS:
        return c, k, "own"
    c, k = c_value(pooled, q)
    if k >= cm.MIN_COHORTS:
        return c, k, "c_pooled"
    return 0.0, 0, "no_shock"


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        bt = st.run_query(f"SELECT * FROM {cm.T_BACKTEST}_v1", "backtest v1")
        ip = pd.read_csv(cm.latest_result("p01_mortgage_cohorts_*.csv"))
        ipv = json.loads(cm.latest_result("p01_mortgage_choice_*.json").read_text(encoding="utf-8"))["chosen"]
        parts = []
        for pid, col in [(51, "a3"), (4, "a3"), (34, "b0")]:
            b = bt[bt.product_id == pid]
            parts.append(pd.DataFrame({"product_id": pid, "product": cm.PRODUCTS[pid], "cohort": b.cohort, "split": b.split,
                                       "n": b.n, "bad": b.bad, "fact": b.fact, "work": "a3" if col == "a3" else "b0_6",
                                       "pred": b[f"pred_{col}"], "se": b[f"se_{col}"]}))
        parts.append(pd.DataFrame({"product_id": 24, "product": cm.PRODUCTS[24], "cohort": ip.cohort, "split": ip.split,
                                   "n": ip.n, "bad": ip.bad, "fact": ip.fact, "work": ipv,
                                   "pred": ip[f"pred_{ipv}"], "se": ip[f"se_{ipv}"]}))
        w = pd.concat(parts, ignore_index=True)
        w["cp"] = pd.PeriodIndex(w.cohort, freq="M")
        for name, q in CVARS.items():
            for i, r in w.iterrows():
                past = w[w.cp <= r.cp - cm.LAG]
                c, k, src = c_with_fallback(past[past.product_id == r.product_id],
                                            past[past.product_id.isin(cm.LOGIT_PRODUCTS)], q)
                se_adj, lo, hi = cm.interval(r.pred, r.se, c)
                w.loc[i, [f"{name}", f"{name}_n", f"lo_{name}", f"hi_{name}"]] = [c, k, lo, hi]
                w.loc[i, f"{name}_src"] = src
                w.loc[i, f"cov_{name}"] = float(lo <= r.fact <= hi)
                w.loc[i, f"width_{name}_pp"] = 100 * (hi - lo)
        w = w.drop(columns=["cp"])
        st.save_result(w.round(6), "rows", show=0)

        ev = w[(w.n >= cm.SMALL_N) & (w.bad > 0)]
        stats = []
        for (prod, split), g in list(ev.groupby(["product", "split"])) + \
                [(("Все продукты", s), ev[ev.split == s]) for s in ("dev", "holdout")]:
            for name in CVARS:
                stats.append({"product": prod, "split": split, "variant": name, "cohorts": len(g),
                              "covered": int(g[f"cov_{name}"].sum()),
                              "cov_pct": 100 * g[f"cov_{name}"].mean() if len(g) else float("nan"),
                              "width_pp": g[f"width_{name}_pp"].mean() if len(g) else float("nan")})
        s = pd.DataFrame(stats)
        st.save_result(s.round(3), "coverage", show=40)
        pooled_dev = s[(s["product"] == "Все продукты") & (s.split == "dev")].set_index("variant")
        ok = pooled_dev[pooled_dev.cov_pct >= 100 * TARGET_COV]
        if len(ok):
            chosen, reached = ok.width_pp.idxmin(), True
        else:
            chosen, reached = "c_p90", False

        final = {}
        for pid in cm.PRODUCTS:
            c, k, src = c_with_fallback(w[w.product_id == pid], w[w.product_id.isin(cm.LOGIT_PRODUCTS)], CVARS[chosen])
            final[str(pid)] = {"c": c, "cohorts": k, "src": src, "work": w[w.product_id == pid].work.iloc[0]}
        old = json.loads(cm.latest_result("m06_final_fit_final_*.json").read_text(encoding="utf-8"))["c"]
        st.save_json({"chosen": chosen, "target_reached": reached, "final_c": final, "old_c": old, "mortgage_variant": ipv}, "choice")
        st.note = f"chosen={chosen}; reached={reached}"

        tab = s.pivot_table(index=["product", "variant"], columns="split", values=["covered", "cohorts", "width_pp"]).reset_index()
        out = pd.DataFrame({
            "продукт": tab["product"], "вариант c": tab["variant"],
            "покрытие dev": [f"{int(a)} из {int(b)}" if b == b else "—" for a, b in zip(tab[("covered", "dev")], tab[("cohorts", "dev")])],
            "ширина dev, п.п.": tab[("width_pp", "dev")].map(cm.fmt),
            "покрытие holdout": [f"{int(a)} из {int(b)}" if b == b else "—" for a, b in zip(tab[("covered", "holdout")], tab[("cohorts", "holdout")])],
            "ширина holdout, п.п.": tab[("width_pp", "holdout")].map(cm.fmt)})
        pd_ = pooled_dev
        why = (f"самый узкий из вариантов с покрытием на dev ≥ 90% (объединённо: {int(pd_.loc[chosen, 'covered'])} из "
               f"{int(pd_.loc[chosen, 'cohorts'])}, ширина {cm.fmt(pd_.loc[chosen, 'width_pp'])} п.п.)" if reached else
               "ни один вариант не дал покрытия 90% на dev — по правилу взят c_p90; **цель не достигнута**")
        ctab = "\n".join(f"| {cm.PRODUCTS[int(p)]} | {cm.fmt(old[p]['c'], 3)} ({old[p]['src']}) | "
                         f"{cm.fmt(v['c'], 3)} ({v['src']}, {v['cohorts']} когорт) |" for p, v in final.items())
        cm.append_model_conclusion(
            f"## P02 — варианты шока c\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Рабочие модели: Microloan и Consumer — логистика + a по 3 (`pd_backtest_v1`); Mortgage — `{ipv}` (P01); "
            "Carloan — b0_6. Ошибки последовательно, ≤ t − 3, n ≥ 200; запасной вариант — объединённые ошибки "
            "Microloan + Consumer (рабочие модели). Покрытие и ширина — по когортам с n ≥ 200 и bad > 0. "
            "Результаты: `results/p02_shock_c_*`.\n\n" + cm.md_table(out) + "\n\n"
            f"- **Выбор: `{chosen}`** — {why}. Holdout в выборе не участвовал.\n\n"
            "**Итоговое c для прогноза** (все когорты dev + holdout с n ≥ 200)\n\n"
            "| Продукт | Старое c (M06, c_mean) | Новое c |\n|---|---|---|\n" + ctab)


if __name__ == "__main__":
    main()
