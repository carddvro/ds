"""M02 — однофакторный анализ на dev (созревшие когорты ≤ 2026-01), Microloan и Consumer.

Для каждого признака раздела 2: доля плохих по корзинам и AUC признака по отдельности
(оценка корзины = её доля плохих на dev). AUC > 0,80 у одного признака — подозрение на утечку, стоп.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

LEAK_AUC = 0.80


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        df = cm.load_train(st)
        dev = df[(df.matured_mob3 == 1) & (df.cohort <= cm.DEV_LAST) & df.product_id.isin(cm.LOGIT_PRODUCTS)]
        bins_rows, auc_rows = [], []
        for pid in cm.LOGIT_PRODUCTS:
            d = dev[dev.product_id == pid]
            b = cm.Binner().fit(d)
            X = b.transform(d, fitted=False)
            y = d["ever60_mob3"].astype(int).values
            for f in cm.FEATURES:
                t = pd.DataFrame({"cat": X[f].values, "y": y})
                g = t.groupby("cat")["y"].agg(["size", "sum"]).reset_index()
                g["bad_pct"] = 100 * g["sum"] / g["size"]
                for _, r in g.iterrows():
                    bins_rows.append({"product": cm.PRODUCTS[pid], "feature": f, "bin": r["cat"], "n": int(r["size"]),
                                      "bad": int(r["sum"]), "bad_pct": round(r["bad_pct"], 2)})
                score = t["cat"].map(dict(zip(g["cat"], g["sum"] / g["size"]))).values
                auc = cm.auc_scores(score, y)
                auc_rows.append({"product": cm.PRODUCTS[pid], "feature": f, "bins": len(g), "auc": round(auc, 4),
                                 "gini": round(2 * auc - 1, 4), "used": f in b.used,
                                 "bad_pct_min": round(g["bad_pct"].min(), 2), "bad_pct_max": round(g["bad_pct"].max(), 2)})
        bins = pd.DataFrame(bins_rows)
        aucs = pd.DataFrame(auc_rows).sort_values(["product", "auc"], ascending=[True, False])
        st.save_result(bins, "bins", show=0)
        st.save_result(aucs, "auc", show=30)
        leak = aucs[aucs["auc"] > LEAK_AUC]
        st.note = f"max_auc={aucs['auc'].max()}; leak={len(leak)}"

        parts = [f"## M02 — однофакторный анализ (dev)\n- Запуск: {st.run_id}, {st.started}\n"
                 f"- Dev: созревшие когорты ≤ 2026-01. Microloan — {cm.thn((dev.product_id == 51).sum())} выдач, "
                 f"Consumer — {cm.thn((dev.product_id == 4).sum())}. "
                 "Результат: `results/m02_univariate_auc_*.csv`, корзины — `…_bins_*.csv`."]
        for pid in cm.LOGIT_PRODUCTS:
            a = aucs[aucs["product"] == cm.PRODUCTS[pid]].copy()
            a["AUC"] = a["auc"].map(lambda v: cm.fmt(v, 3))
            a["доля плохих по корзинам, %"] = a.apply(lambda r: f"{cm.fmt(r.bad_pct_min)}–{cm.fmt(r.bad_pct_max)}", axis=1)
            parts.append(f"\n**{cm.PRODUCTS[pid]}**\n\n" + cm.md_table(
                a[["feature", "bins", "AUC", "доля плохих по корзинам, %"]].rename(columns={"feature": "признак", "bins": "корзин"})))
        top = aucs.groupby("product").head(3)
        parts.append("\n- Сильнее всего разделяют: " + "; ".join(
            f"{p}: " + ", ".join(f"{r.feature} ({cm.fmt(r.auc, 3)})" for r in g.itertuples())
            for p, g in top.groupby("product")) + ".")
        parts.append(f"- Максимальный AUC одного признака: {cm.fmt(aucs['auc'].max(), 3)}. "
                     f"Критерий: нет признака с AUC > 0,80 → {'ВЫПОЛНЕН' if leak.empty else 'НЕ ВЫПОЛНЕН — подозрение на утечку'}.")
        one_bin = aucs[~aucs["used"]]
        if not one_bin.empty:
            parts.append("- Признаки с одной корзиной на dev (в модель не идут): "
                         + ", ".join(f"{r.product}: {r.feature}" for r in one_bin.itertuples()) + ".")
        cm.append_model_conclusion("\n".join(parts))
        if not leak.empty:
            raise cm.StepError("признак с AUC > 0,80 — подозрение на утечку: " +
                               ", ".join(f"{r.product}/{r.feature}={r.auc}" for r in leak.itertuples()))


if __name__ == "__main__":
    main()
