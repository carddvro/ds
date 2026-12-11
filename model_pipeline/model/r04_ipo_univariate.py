"""R04 (часть 4) — однофакторный анализ Mortgage на dev (созревшие когорты ≤ 2026-01) по новой pd_train.
Как M02: признаки и корзины раздела 2 части 2; AUC признака по отдельности (оценка корзины = её доля плохих на dev).
term_months, rate, collat_ratio должны дать содержательные корзины; одна корзина у term_months/rate — признак не
используется (записать). AUC > 0,80 у одного признака — подозрение на утечку, стоп.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

LEAK_AUC = 0.80
PID = 24


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        df = cm.load_train(st)
        d = df[(df.matured_mob3 == 1) & (df.cohort <= cm.DEV_LAST) & (df.product_id == PID)]
        b = cm.Binner().fit(d)
        X = b.transform(d, fitted=False)
        y = d["ever60_mob3"].astype(int).values
        bins_rows, auc_rows = [], []
        for f in cm.FEATURES:
            t = pd.DataFrame({"cat": X[f].values, "y": y})
            g = t.groupby("cat")["y"].agg(["size", "sum"]).reset_index()
            g["bad_pct"] = 100 * g["sum"] / g["size"]
            for _, r in g.iterrows():
                bins_rows.append({"feature": f, "bin": r["cat"], "n": int(r["size"]), "bad": int(r["sum"]),
                                  "bad_pct": round(r["bad_pct"], 2)})
            score = t["cat"].map(dict(zip(g["cat"], g["sum"] / g["size"]))).values
            auc = cm.auc_scores(score, y)
            auc_rows.append({"feature": f, "bins": len(g), "auc": round(auc, 4), "gini": round(2 * auc - 1, 4),
                             "used": f in b.used, "bad_pct_min": round(g["bad_pct"].min(), 2),
                             "bad_pct_max": round(g["bad_pct"].max(), 2)})
        bins = pd.DataFrame(bins_rows)
        aucs = pd.DataFrame(auc_rows).sort_values("auc", ascending=False)
        st.save_result(bins, "bins", show=0)
        st.save_result(aucs, "auc", show=20)
        leak = aucs[aucs["auc"] > LEAK_AUC]
        st.note = f"max_auc={aucs['auc'].max()}; leak={len(leak)}; used={len(b.used)}; dropped={','.join(b.dropped)}"

        edges = {k: (None if v is None else [float(x) for x in v[1:-1]]) for k, v in b.edges.items()}
        a = aucs.copy()
        a["AUC"] = a["auc"].map(lambda v: cm.fmt(v, 3))
        a["доля плохих по корзинам, %"] = a.apply(lambda r: f"{cm.fmt(r.bad_pct_min)}–{cm.fmt(r.bad_pct_max)}", axis=1)
        a["в модели"] = a["used"].map({True: "да", False: "нет (одна корзина)"})
        key = bins[bins.feature.isin(["term_months", "rate", "collat_ratio", "amount"])].copy()
        key["доля плохих, %"] = key.bad_pct.map(cm.fmt)
        lab = {"amount": "границы суммы, млн", "term_months": "границы срока, мес.", "rate": "границы ставки"}
        conv = {"amount": lambda x: math.exp(x) / 1e6}
        edge_txt = "; ".join(f"{lab[k]}: {', '.join(cm.fmt(conv.get(k, lambda z: z)(x), 1) for x in v) if v else 'одна корзина'}"
                             for k, v in edges.items())
        one = [f for f in ("term_months", "rate") if f not in b.used]
        cm.append_model_conclusion(
            f"\n## R04 — признаки Mortgage по одному (dev)\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Dev: созревшие когорты Mortgage ≤ 2026-01 из новой `pd_train` — {cm.thn(len(d))} выдач, "
            f"{int(y.sum())} плохих ({cm.fmt(100 * y.mean())}%). Корзины — раздел 2 части 2, по dev. "
            "Результат: `results/r04_ipo_univariate_auc_*.csv`, корзины — `…_bins_*.csv`.\n\n"
            + cm.md_table(a[["feature", "bins", "AUC", "доля плохих по корзинам, %", "в модели"]]
                          .rename(columns={"feature": "признак", "bins": "корзин"}))
            + "\n\n**Корзины суммы, срока, ставки и залога**\n\n"
            + cm.md_table(key[["feature", "bin", "n", "bad", "доля плохих, %"]].rename(
                columns={"feature": "признак", "bin": "корзина", "n": "выдач", "bad": "плохих"}))
            + f"\n- {edge_txt}.\n"
            + (f"- **Одна корзина у {', '.join(one)}** — признак не используется.\n" if one else
               "- У term_months и rate корзины содержательные (больше одной), признаки используются.\n")
            + f"- Максимальный AUC одного признака: {cm.fmt(aucs['auc'].max(), 3)}. Критерий «нет признака с AUC > 0,80» → "
            + ("ВЫПОЛНЕН." if leak.empty else "**НЕ ВЫПОЛНЕН — подозрение на утечку, стоп.**"))
        if not leak.empty:
            raise cm.StepError("признак с AUC > 0,80 — подозрение на утечку: " +
                               ", ".join(f"{r.feature}={r.auc}" for r in leak.itertuples()))


if __name__ == "__main__":
    main()
