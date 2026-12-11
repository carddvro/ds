"""P04 — график «факт и прогноз по когортам» с новыми интервалами и раздел «Часть 3» в CONCLUSIONS_model.md.
Сверху итогового раздела части 2 добавляется строка «Обновлено в части 3, см. ниже». Только агрегаты.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402
from common import stamp  # noqa: E402

OLD_V = {51: "a3", 4: "a3", 24: "b0", 34: "b0"}


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        bt = st.run_query(f"SELECT * FROM {cm.T_BACKTEST}", "backtest")
        fc = st.run_query(f"SELECT * FROM {cm.T_FORECAST}", "forecast")
        fc1 = st.run_query(f"SELECT * FROM {cm.T_FORECAST}_v1", "forecast v1")
        coh = pd.read_csv(cm.latest_result("m01_cohort_base_cohorts_*.csv"))
        ch = json.loads(cm.latest_result("p02_shock_c_choice_*.json").read_text(encoding="utf-8"))
        p01 = pd.read_csv(cm.latest_result("p01_mortgage_metrics_*.csv"))
        ipv, cvar = ch["mortgage_variant"], ch["chosen"]

        # график
        fig, axes = plt.subplots(2, 2, figsize=(15, 10))
        for ax, pid in zip(axes.ravel(), cm.PRODUCTS):
            c = coh[(coh.product_id == pid) & (coh.matured == 1)]
            ax.plot(pd.PeriodIndex(c.cohort, freq="M").to_timestamp(), 100 * c.fact, color="black", marker="o", ms=4, label="факт")
            for split, mk, col in [("dev", "s", "#1f77b4"), ("holdout", "D", "#d62728")]:
                b = bt[(bt.product_id == pid) & (bt.split == split) & bt.p3_pred.notna()]
                if b.empty:
                    continue
                x = pd.PeriodIndex(b.cohort, freq="M").to_timestamp()
                ax.errorbar(x, 100 * b.p3_pred, yerr=[100 * (b.p3_pred - b.p3_lo), 100 * (b.p3_hi - b.p3_pred)], fmt=mk,
                            color=col, ms=5, capsize=3, alpha=0.85, label=f"прогноз {split}")
            f = fc[fc.product_id == pid]
            x = pd.PeriodIndex(f.cohort, freq="M").to_timestamp()
            ax.errorbar(x, 100 * f.pred, yerr=[100 * (f.pred - f.lo), 100 * (f.hi - f.pred)], fmt="^", color="#2ca02c", ms=7,
                        capsize=3, label="прогноз 2026-08…11")
            if len(f):
                ax.axhline(100 * f.th.iloc[0], color="grey", ls="--", lw=1, label="порог th (временный)")
            model = {"a3": "логистика, a по 3"}.get(bt[bt.product_id == pid].p3_model.dropna().iloc[0],
                                                   bt[bt.product_id == pid].p3_model.dropna().iloc[0])
            ax.set_title(f"{cm.PRODUCTS[pid]} — {model}, 95% интервал, {cvar}")
            ax.set_ylabel("ever60@MOB3, %")
            ax.set_ylim(bottom=0)
            ax.grid(alpha=0.3)
            ax.legend(fontsize=8)
        fig.tight_layout()
        png = cm.RESULTS / f"p04_charts_cohorts_{stamp()}.png"
        fig.savefig(png, dpi=110)
        plt.close(fig)
        print(f"  -> results/{png.name}")

        # покрытие и ширина на holdout: до (часть 2) и после (часть 3)
        ho = bt[(bt.split == "holdout") & (bt.n >= cm.SMALL_N) & (bt.bad > 0)]
        cov = []
        for pid in cm.PRODUCTS:
            g = ho[ho.product_id == pid]
            v = OLD_V[pid]
            if g.empty:
                cov.append([cm.PRODUCTS[pid], "—", "—", "—", "—"])
                continue
            cov.append([cm.PRODUCTS[pid], f"{int(g[f'cov_{v}'].sum())} из {len(g)}",
                        cm.fmt(100 * (g[f"hi_{v}"] - g[f"lo_{v}"]).mean()),
                        f"{int(g.p3_cov.sum())} из {len(g)}", cm.fmt(100 * (g.p3_hi - g.p3_lo).mean())])
        cov.append(["Все продукты", f"{int(sum(ho[ho.product_id == p][f'cov_{OLD_V[p]}'].sum() for p in cm.PRODUCTS))} из {len(ho)}",
                    "—", f"{int(ho.p3_cov.sum())} из {len(ho)}", "—"])
        cov = pd.DataFrame(cov, columns=["продукт", "покрытие было", "ширина было, п.п.", "покрытие стало", "ширина стало, п.п."])
        h = p01[p01.split == "holdout"].set_index("variant")
        m = fc1.merge(fc, on=["product_id", "cohort"], suffixes=("_old", "_new"))
        m = m.sort_values(["product_id", "cohort"], key=lambda s: s.replace({0: 99}) if s.name == "product_id" else s)
        was = pd.DataFrame({
            "продукт": m.product_old, "когорта": m.cohort,
            "прогноз, %": m.apply(lambda r: f"{cm.fmt(100 * r.pred_old)} → {cm.fmt(100 * r.pred_new)}", axis=1),
            "интервал, %": m.apply(lambda r: f"{cm.fmt(100 * r.lo_old)}–{cm.fmt(100 * r.hi_old)} → "
                                              f"{cm.fmt(100 * r.lo_new)}–{cm.fmt(100 * r.hi_new)}", axis=1),
            "светофор": m.apply(lambda r: f"{r.light_old} → {r.light_new}" + (" **(изменился)**" if r.light_old != r.light_new else ""), axis=1)})
        th = fc[fc.product_id != 0].groupby("product_id").th.first()
        fin = ch["final_c"]
        conf = pd.DataFrame([[cm.PRODUCTS[p], "логистика + Ф14" if p in cm.LOGIT_PRODUCTS else "по когортам",
                              "a по 3" if p in cm.LOGIT_PRODUCTS else (ipv if p == 24 else "b0_6"),
                              f"{cm.fmt(fin[str(p)]['c'], 3)} ({cvar}, {fin[str(p)]['src']})", f"{cm.fmt(100 * th[p])}%"]
                             for p in cm.PRODUCTS] + [["Итого", "сумма продуктов", "—", "—",
                                                      f"{cm.fmt(100 * fc[fc.product_id == 0].th.iloc[0])}%"]],
                            columns=["продукт", "модель", "вариант", "c", "порог th (временный)"])
        changed = m[m.light_old != m.light_new]
        text = f"""
---

# Часть 3 — доработка интервалов и Mortgage

## 1. Что меняли и почему
- Интервалы были слишком узкими (Consumer: факт в 95% интервале 2 раза из 6 на holdout) — выбран новый способ считать шок c.
- Прогноз Mortgage отставал от растущего уровня (смещение −1,23 п.п. на holdout) — выбран новый вариант прогноза по когортам. Модели Microloan и Consumer не переобучались; все выборы — только на dev.

## 2. Mortgage
- Выбран **`{ipv}`** (доля плохих по последним 3 созревшим когортам, взвешенная по n): минимальный MAE на dev, 2,23 п.п. против 2,37 у прежнего b0_6.
- На holdout: MAE {cm.fmt(h.loc['b0_6', 'mae_pp'])} → {cm.fmt(h.loc[ipv, 'mae_pp'])} п.п., смещение {cm.fmt(h.loc['b0_6', 'bias_pp'])} → {cm.fmt(h.loc[ipv, 'bias_pp'])} п.п. Смещение почти ушло, но MAE на holdout вырос: b0_3 быстрее догоняет рост, зато сильнее качается от когорты к когорте. По правилам выбор не пересматривается — holdout только показывается.

## 3. Интервалы
- Выбран **`{cvar}`**. Цель «покрытие ≥ 90% на dev» **не достигнута**: все три варианта покрывают на dev 12 из 19 когорт (63%), поэтому по правилу взят c_p90.
- Покрытие и средняя ширина 95% интервала на holdout (когорты с n ≥ 200 и bad > 0):

{cm.md_table(cov)}

## 4. Прогнозы 2026-08…11: было → стало

{cm.md_table(was)}

- Светофор изменился: """ + ("; ".join(f"{r.product_old} {r.cohort}: {r.light_old} → {r.light_new}" for r in changed.itertuples())
                                if len(changed) else "нигде") + f""".
- График: `results/{png.name}`.

## 5. Выбранная конфигурация (обновлено)

{cm.md_table(conf)}

## 6. Оговорки
- **Цель покрытия 90% на dev не достигнута:** на dev все варианты c дают 63%. Ранние когорты dev почти не имеют прошлых ошибок (`no_shock` или `c_pooled`), и их интервалы узкие при любом варианте. На holdout c_p90 даёт 17 из 18.
- **Интервалы стали шире:** у Consumer нижняя граница теперь 0. У Mortgage c = {cm.fmt(fin['24']['c'], 3)}, интервал до 21–27%, то есть практически неинформативен: относительные ошибки 2025 г. были огромны, когда доля плохих росла с 1–4% до 8–9%.
- **Mortgage `{ipv}`:** смещение на holdout почти нулевое, но MAE хуже, чем у b0_6. Прогноз на 2026-10…11 (7,46%) опирается на когорты 2026-05…07.
- **Светофор Microloan** для 2026-08 и 2026-11 стал «жёлтым» только из-за более широкого интервала: прогноз не менялся (2,7%), P(D > th) вырос до 0,2+.
- Прочие оговорки части 2 (временный порог th, маленькие когорты, независимость продуктов в итоге, сдвиг признаков с 2026-08, калибровка b = 0,76) остаются в силе.
"""
        cm.append_model_conclusion(text)
        p = cm.CONCLUSIONS_MODEL
        s = p.read_text(encoding="utf-8")
        mark = "# ИТОГ МОДЕЛИРОВАНИЯ (2026-11-29)\n"
        if mark in s and "Обновлено в части 3, см. ниже" not in s:
            s = s.replace(mark, mark + "\n> Обновлено в части 3, см. ниже.\n", 1)
            p.write_text(s, encoding="utf-8")
        st.note = f"png={png.name}; changed={len(changed)}"


if __name__ == "__main__":
    main()
