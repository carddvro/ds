"""S17 — винтажи и шок c: агрегаты по когорте × продукту из pd_train, c по Ф13 с наивным прогнозом B0.

B0: D̂_t = среднее ever60@MOB3 прошлых созревших когорт продукта (расширяющееся окно).
c² = max(0, mean(((D − D̂)/D̂)² − (SE/D̂)²)), SE = √(D̂(1−D̂)/n).
Carloan (34) входит только в общий итог; в таблице по продуктам помечен.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import RESULTS, Step, parse_args, stamp  # noqa: E402

SQL_COHORTS = f"""
SELECT product, cohort_month, count(*) AS n, sum(ever60_mob3) AS bad
FROM {config.T_TRAIN}
WHERE matured_mob3 = 1
GROUP BY 1, 2
UNION ALL
SELECT 'Итого', cohort_month, count(*), sum(ever60_mob3)
FROM {config.T_TRAIN}
WHERE matured_mob3 = 1
GROUP BY 2
ORDER BY 1, 2"""

SQL_CURVES = f"""
WITH mx AS (SELECT max(v_date) AS max_v FROM {config.T_CALENDAR}),
x AS (
  SELECT t.product, t.cohort_month, k AS mob,
         date_add('day', -1, date_add('month', k + 1, t.cohort_month)) AS obs_end,
         e.first60_date
  FROM {config.T_TRAIN} t
  JOIN {config.T_EVENTS} e ON e.branch_id = t.branch_id AND e.ld_id = t.ld_id
  CROSS JOIN UNNEST(sequence(1, 12)) AS u(k)
)
SELECT product, cohort_month, mob, count(*) AS n, count_if(first60_date <= obs_end) AS bad
FROM x CROSS JOIN mx
WHERE obs_end <= mx.max_v
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"""


def shock_c(g):
    """g — когорты одного продукта по порядку: n, rate. Возвращает (c, число прогнозов)."""
    terms, prev = [], []
    for n, d in zip(g["n"], g["rate"]):
        if prev:
            dh = sum(prev) / len(prev)
            if 0 < dh < 1 and n > 0:
                se = math.sqrt(dh * (1 - dh) / n)
                terms.append(((d - dh) / dh) ** 2 - (se / dh) ** 2)
        prev.append(d)
    if not terms:
        return float("nan"), 0
    return math.sqrt(max(0.0, sum(terms) / len(terms))), len(terms)


def main():
    args = parse_args(__doc__)
    import pandas as pd
    with Step(__file__, args, {}) as st:
        coh = st.run_query(SQL_COHORTS, "cohorts")
        coh["rate"] = coh["bad"] / coh["n"]
        st.save_result(coh, "cohorts", show=0)
        curves = st.run_query(SQL_CURVES, "curves")
        curves["rate"] = curves["bad"] / curves["n"]
        st.save_result(curves, "curves", show=0)

        rows = []
        for prod, g in coh.sort_values("cohort_month").groupby("product", sort=False):
            c, k = shock_c(g)
            rows.append({
                "product": prod,
                "note": "только в итоге" if prod == "Carloan" else "",
                "matured_cohorts": len(g),
                "first_cohort": g["cohort_month"].min(), "last_cohort": g["cohort_month"].max(),
                "loans_per_month": round(g["n"].mean(), 1),
                "ever60_mob3_mean_pct": round(100 * g["rate"].mean(), 3),
                "ever60_mob3_pooled_pct": round(100 * g["bad"].sum() / g["n"].sum(), 3),
                "ever60_mob3_sd_pp": round(100 * g["rate"].std(ddof=1), 3) if len(g) > 1 else None,
                "min_pct": round(100 * g["rate"].min(), 3), "max_pct": round(100 * g["rate"].max(), 3),
                "c": round(c, 4) if c == c else None, "c_terms": k,
                "enough_history": len(g) >= config.THRESHOLDS["min_matured_cohorts"],
            })
        summary = pd.DataFrame(rows)
        st.save_result(summary, "summary")

        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        prods = [p for p in summary["product"] if p != "Итого"] + ["Итого"]
        fig, axes = plt.subplots(2, 1, figsize=(12, 10))
        ax = axes[0]
        for p in prods:
            g = coh[coh["product"] == p].sort_values("cohort_month")
            ax.plot(pd.to_datetime(g["cohort_month"]), 100 * g["rate"], marker="o", ms=3, label=p,
                    lw=2.5 if p == "Итого" else 1.5, color="black" if p == "Итого" else None)
        ax.set_title("ever60@MOB3 по когортам выдачи (созревшие)")
        ax.set_ylabel("%")
        ax.grid(alpha=0.3)
        ax.legend()
        ax = axes[1]
        tot = curves.groupby(["product", "mob"], as_index=False)[["n", "bad"]].sum()
        for p in [p for p in prods if p != "Итого"]:
            g = tot[tot["product"] == p]
            ax.plot(g["mob"], 100 * g["bad"] / g["n"], marker="o", ms=3, label=p)
        ax.set_title("Средняя кривая винтажа: доля ever60 к MOB k (взвешено по кредитам)")
        ax.set_xlabel("MOB")
        ax.set_ylabel("%")
        ax.grid(alpha=0.3)
        ax.legend()
        fig.tight_layout()
        png = RESULTS / f"s17_vintages_{stamp()}.png"
        fig.savefig(png, dpi=120)
        print(f"  -> results/{png.name}")
        st.note = "; ".join(f"{r['product']}: {r['matured_cohorts']} ког., c={r['c']}" for r in rows)


if __name__ == "__main__":
    main()
