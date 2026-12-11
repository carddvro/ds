"""P01 — варианты прогноза Mortgage по когортам из T1 (как в M01): b0_6, b0_3, b0_1, ewma (α = 0,5), trend.

Для когорты t — только созревшие когорты ≤ t − 3 с n ≥ 200. Тестовые когорты — те же, что в бэктесте части 2
(минимум 3 доступные когорты). SE = sqrt(p(1−p)/n_t). Выбор — минимальный MAE на dev; при разнице < 0,1 п.п. —
более простой (b0_6 → b0_3 → b0_1 → ewma → trend). Выход: results/p01_mortgage_* (агрегаты по когортам).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

ORDER = ["b0_6", "b0_3", "b0_1", "ewma", "trend"]
ALPHA = 0.5
PID = 24


def predict(hist, t, variant):
    """hist — DataFrame созревших когорт ≤ t−3 с n ≥ 200 (index — Period, колонки n, bad), по возрастанию."""
    import numpy as np
    rate = hist["bad"] / hist["n"]
    if variant in ("b0_6", "b0_3"):
        w = hist.iloc[-int(variant[-1]):]
        return float(w["bad"].sum() / w["n"].sum())
    if variant == "b0_1":
        return float(rate.iloc[-1])
    if variant == "ewma":
        s = float(rate.iloc[0])
        for v in rate.iloc[1:]:
            s = ALPHA * float(v) + (1 - ALPHA) * s
        return s
    if variant == "trend":
        w = hist.iloc[-6:]
        x = np.array([p.ordinal for p in w.index], dtype=float)
        y = (w["bad"] / w["n"]).values
        b, a = np.polyfit(x, y, 1, w=np.sqrt(w["n"].values))       # веса n в МНК → sqrt(n) в polyfit
        p = a + b * t.ordinal
        return float(min(max(p, 0.0), 2 * rate.iloc[-1]))
    raise ValueError(variant)


def available(coh, t):
    h = coh[(coh.index <= t - cm.LAG) & (coh.n >= cm.SMALL_N) & (coh.matured == 1)]
    return h


def main():
    import numpy as np
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        c = pd.read_csv(cm.latest_result("m01_cohort_base_cohorts_*.csv"))
        c = c[c.product_id == PID].copy()
        c["cohort"] = pd.PeriodIndex(c["cohort"], freq="M")
        coh = c.set_index("cohort").sort_index()
        rows = []
        for t in coh.index:
            if coh.loc[t, "matured"] != 1 or t > cm.MATURED_LAST:
                continue
            h = available(coh, t)
            if len(h) < cm.MIN_COHORTS:
                continue
            n_t, bad_t = int(coh.loc[t, "n"]), int(coh.loc[t, "bad"])
            r = {"cohort": str(t), "split": "dev" if t <= cm.DEV_LAST else "holdout", "n": n_t, "bad": bad_t,
                 "fact": bad_t / n_t}
            for v in ORDER:
                p = predict(h, t, v)
                r[f"pred_{v}"], r[f"se_{v}"] = p, cm.se_b0(p, n_t)
            rows.append(r)
        bt = pd.DataFrame(rows)
        st.save_result(bt.round(6), "cohorts", show=0)
        met = []
        for split in ("dev", "holdout"):
            g = bt[(bt.split == split) & (bt.n >= cm.SMALL_N)]
            for v in ORDER:
                met.append({"split": split, "variant": v, "cohorts": len(g),
                            "mae_pp": 100 * float(np.mean(np.abs(g[f"pred_{v}"] - g.fact))),
                            "bias_pp": 100 * float(np.mean(g[f"pred_{v}"] - g.fact))})
        met = pd.DataFrame(met)
        st.save_result(met.round(4), "metrics", show=20)
        dev = met[met.split == "dev"].set_index("variant")["mae_pp"]
        best = dev.idxmin()
        chosen = next(v for v in ORDER if dev[v] - dev[best] < 0.1)
        st.save_json({"chosen": chosen, "best_by_mae": best, "dev_mae_pp": dev.to_dict()}, "choice")
        st.note = f"chosen={chosen}; best={best}"

        wide = met.pivot_table(index="variant", columns="split", values=["mae_pp", "bias_pp"]).reindex(ORDER)
        tab = pd.DataFrame({"вариант": ORDER,
                            "MAE dev, п.п.": [cm.fmt(wide.loc[v, ("mae_pp", "dev")]) for v in ORDER],
                            "смещение dev, п.п.": [cm.fmt(wide.loc[v, ("bias_pp", "dev")]) for v in ORDER],
                            "MAE holdout, п.п.": [cm.fmt(wide.loc[v, ("mae_pp", "holdout")]) for v in ORDER],
                            "смещение holdout, п.п.": [cm.fmt(wide.loc[v, ("bias_pp", "holdout")]) for v in ORDER]})
        ho = bt[bt.split == "holdout"]
        htab = pd.DataFrame({"когорта": ho.cohort, "n": ho.n, "факт, %": (100 * ho.fact).map(cm.fmt),
                             f"{chosen}, %": (100 * ho[f"pred_{chosen}"]).map(cm.fmt),
                             "b0_6 (было), %": (100 * ho["pred_b0_6"]).map(cm.fmt)})
        why = (f"минимальный MAE на dev ({cm.fmt(dev[best])} п.п.)" if chosen == best else
               f"MAE на dev {cm.fmt(dev[chosen])} п.п. — в пределах 0,1 п.п. от лучшего {best} "
               f"({cm.fmt(dev[best])} п.п.), выбран более простой")
        cm.append_model_conclusion(
            f"## P01 — варианты прогноза Mortgage\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Когорты Mortgage из T1 (все ипотеки). Для когорты t — только созревшие когорты ≤ t − 3 с n ≥ 200. Тестовых когорт: "
            f"dev {int((bt.split == 'dev').sum())}, holdout {int((bt.split == 'holdout').sum())}. "
            "Результаты: `results/p01_mortgage_*`.\n\n" + cm.md_table(tab) + "\n\n"
            f"- **Выбор: `{chosen}`** — {why}. Holdout в выборе не участвовал.\n\n"
            f"**Прогнозы holdout по когортам ({chosen} и прежний b0_6)**\n\n" + cm.md_table(htab))


if __name__ == "__main__":
    main()
