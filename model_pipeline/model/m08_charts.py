"""M08 — графики в results/: по продукту факт и прогноз с 95% интервалом по когортам (dev, holdout, прогноз —
разными маркерами); калибровка по децилям PD на holdout. Только агрегаты из project и results/.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        bt = st.run_query(f"SELECT * FROM {cm.T_BACKTEST}", "backtest")
        fc = st.run_query(f"SELECT * FROM {cm.T_FORECAST}", "forecast")
        coh = pd.read_csv(cm.latest_result("m01_cohort_base_cohorts_*.csv"))
        choice = json.loads(cm.latest_result("m04_choose_choice_*.json").read_text(encoding="utf-8"))["choice"]
        cal = pd.read_csv(cm.latest_result("m05_holdout_calibration_*.csv"))
        stamp = cm.stamp() if hasattr(cm, "stamp") else __import__("common").stamp()
        paths = []

        fig, axes = plt.subplots(2, 2, figsize=(15, 10))
        for ax, pid in zip(axes.ravel(), cm.PRODUCTS):
            v = choice[str(pid)]["variant"]
            c = coh[(coh.product_id == pid) & (coh.matured == 1)]
            x = pd.PeriodIndex(c.cohort, freq="M").to_timestamp()
            ax.plot(x, 100 * c.fact, color="black", lw=1.5, marker="o", ms=4, label="факт")
            for split, mk, col in [("dev", "s", "#1f77b4"), ("holdout", "D", "#d62728")]:
                b = bt[(bt.product_id == pid) & (bt.split == split)]
                if b.empty:
                    continue
                xb = pd.PeriodIndex(b.cohort, freq="M").to_timestamp()
                ax.errorbar(xb, 100 * b[f"pred_{v}"], yerr=[100 * (b[f"pred_{v}"] - b[f"lo_{v}"]), 100 * (b[f"hi_{v}"] - b[f"pred_{v}"])],
                            fmt=mk, color=col, ms=5, capsize=3, alpha=0.85, label=f"прогноз {split}")
            f = fc[fc.product_id == pid]
            xf = pd.PeriodIndex(f.cohort, freq="M").to_timestamp()
            ax.errorbar(xf, 100 * f.pred, yerr=[100 * (f.pred - f.lo), 100 * (f.hi - f.pred)], fmt="^", color="#2ca02c",
                        ms=7, capsize=3, label="прогноз 2026-08…11")
            if len(f):
                ax.axhline(100 * f.th.iloc[0], color="grey", ls="--", lw=1, label="порог th (временный)")
            name = {"a3": "логистика, a по 3", "a6": "логистика, a по 6", "raw": "логистика", "b0": "B0"}[v]
            ax.set_title(f"{cm.PRODUCTS[pid]} — {name}, 95% интервал с шоком c")
            ax.set_ylabel("ever60@MOB3, %")
            ax.set_ylim(bottom=0)
            ax.grid(alpha=0.3)
            ax.legend(fontsize=8)
        fig.tight_layout()
        p1 = cm.RESULTS / f"m08_charts_cohorts_{stamp}.png"
        fig.savefig(p1, dpi=110)
        plt.close(fig)
        paths.append(p1)

        fig, ax = plt.subplots(figsize=(6.5, 6))
        ax.plot(cal.pd_mean_pct, cal.fact_pct, "o-", color="#d62728", label="децили PD (holdout)")
        m = max(cal.pd_mean_pct.max(), cal.fact_pct.max()) * 1.05
        ax.plot([0, m], [0, m], "--", color="grey", label="идеальная калибровка")
        ax.set_xlabel("средний прогноз PD, %")
        ax.set_ylabel("факт ever60@MOB3, %")
        ax.set_title("Калибровка: Microloan + Consumer, holdout 2026-02…07")
        ax.grid(alpha=0.3)
        ax.legend()
        fig.tight_layout()
        p2 = cm.RESULTS / f"m08_charts_calibration_{stamp}.png"
        fig.savefig(p2, dpi=110)
        plt.close(fig)
        paths.append(p2)
        for p in paths:
            print(f"  -> results/{p.name}")
        st.rows = len(paths)
        st.note = "; ".join(p.name for p in paths)
        cm.append_model_conclusion(
            f"## M08 — графики\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Факт и прогноз по когортам, по продуктам: `results/{p1.name}` (квадраты — dev, ромбы — holdout, "
            "треугольники — прогноз 2026-08…11; пунктир — порог th).\n"
            f"- Калибровка по децилям PD на holdout: `results/{p2.name}`.")


if __name__ == "__main__":
    main()
