"""R07 (часть 4) — раздел «Часть 4 — признаки и модель Mortgage» в CONCLUSIONS_model.md и график
results/r07_charts_mortgage_*.png. Только агрегаты из results/ и project (pd_forecast, pd_forecast_v2).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402
from common import stamp  # noqa: E402

PID = 24
NAMES = {"raw": "логистика без сдвига", "a3": "логистика, a по 3", "a6": "логистика, a по 6", "b0_3": "b0_3", "b0_6": "b0_6"}


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        fc = st.run_query(f"SELECT * FROM {cm.T_FORECAST}", "forecast")
        fc2 = st.run_query(f"SELECT * FROM {cm.T_FORECAST}_v2", "forecast v2")
        bt = pd.read_csv(cm.latest_result("r05_ipo_backtest_rows_*.csv"))
        met = pd.read_csv(cm.latest_result("r05_ipo_backtest_metrics_*.csv"))
        ch = json.loads(cm.latest_result("r05_ipo_backtest_choice_*.json").read_text(encoding="utf-8"))
        fin = json.loads(cm.latest_result("r06_ipo_forecast_final_*.json").read_text(encoding="utf-8"))
        cov = pd.read_csv(cm.latest_result("r03_ipo_checks_coverage_*.csv"))
        le = pd.read_csv(cm.latest_result("r03_ipo_checks_late_early_2*.csv"))
        r00 = pd.read_csv(cm.latest_result("r00_ipo_missing_by_cohort_*.csv"))
        p02 = json.loads(cm.latest_result("p02_shock_c_choice_*.json").read_text(encoding="utf-8"))
        chosen, model = ch["chosen"], ch["model"]
        prev = ch["part3_holdout"]

        # ---------- график
        fig, axes = plt.subplots(1, 2, figsize=(16, 6), gridspec_kw={"width_ratios": [2, 1]})
        ax = axes[0]
        x = pd.PeriodIndex(bt.cohort, freq="M").to_timestamp()
        ax.plot(x, 100 * bt.fact, color="black", marker="o", ms=4, label="факт (новая pd_train)")
        for split, mk, col in [("dev", "s", "#1f77b4"), ("holdout", "D", "#d62728")]:
            b = bt[bt.split == split]
            xb = pd.PeriodIndex(b.cohort, freq="M").to_timestamp()
            ax.errorbar(xb, 100 * b[f"pred_{chosen}"], yerr=[100 * (b[f"pred_{chosen}"] - b[f"lo_{chosen}"]),
                                                              100 * (b[f"hi_{chosen}"] - b[f"pred_{chosen}"])],
                        fmt=mk, color=col, ms=5, capsize=3, alpha=0.85, label=f"{NAMES[chosen]}, {split}")
        if chosen != "b0_3":
            ax.plot(x, 100 * bt.pred_b0_3, color="grey", ls=":", marker=".", label="b0_3 (сравнение)")
        f_new, f_old = fc[fc.product_id == PID].sort_values("cohort"), fc2[fc2.product_id == PID].sort_values("cohort")
        xf = pd.PeriodIndex(f_new.cohort, freq="M").to_timestamp()
        ax.errorbar(xf + pd.Timedelta(days=5), 100 * f_new.pred, yerr=[100 * (f_new.pred - f_new.lo), 100 * (f_new.hi - f_new.pred)],
                    fmt="^", color="#2ca02c", ms=7, capsize=3, label="прогноз 2026-08…11 (часть 4)")
        ax.errorbar(xf - pd.Timedelta(days=5), 100 * f_old.pred, yerr=[100 * (f_old.pred - f_old.lo), 100 * (f_old.hi - f_old.pred)],
                    fmt="v", color="#9467bd", ms=6, capsize=3, alpha=0.6, label="прогноз части 3 (b0_3 по T1)")
        ax.axhline(100 * fin["th"], color="grey", ls="--", lw=1, label="порог th (временный)")
        ax.set_title(f"Mortgage — {NAMES[chosen]}, 95% интервал (c_p90)")
        ax.set_ylabel("ever60@MOB3, %")
        ax.set_ylim(bottom=0)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
        ax = axes[1]
        xc = pd.PeriodIndex(pd.to_datetime(cov.cohort).dt.to_period("M"), freq="M").to_timestamp()
        ax.plot(xc, cov.pct_v1, marker="o", color="#ff7f0e", label="до (окно 7 дней)")
        ax.plot(xc, cov.pct_new, marker="o", color="#2ca02c", label="после (окно 31 день)")
        ax.axhline(98, color="grey", ls="--", lw=1, label="цель 98%")
        ax.set_title("Mortgage: доля выдач с признаками от T1, %")
        ax.set_ylim(0, 102)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
        fig.autofmt_xdate()
        fig.tight_layout()
        png = cm.RESULTS / f"r07_charts_mortgage_{stamp()}.png"
        fig.savefig(png, dpi=110)
        plt.close(fig)
        print(f"  -> results/{png.name}")

        # ---------- текст
        tot = cov[["t1", "train_v1", "train_new"]].sum()
        low = cov[cov.pct_new < 98]
        gt31 = int(r00.lag_gt_31.sum())
        e = le.set_index("grp").loc["ранние (лаг ≤ 7)"]
        l_ = le.set_index("grp").loc["поздние (лаг 8–31)"]
        hm = met[met.split == "holdout"].set_index("variant")
        dm = met[met.split == "dev"].set_index("variant")
        best = ch["best_logit"]
        acc = pd.DataFrame([
            ["часть 3: b0_3 по T1", cm.fmt(prev["mae_pp"]), cm.fmt(prev["bias_pp"]), f"{prev['covered']} из {prev['cohorts']}",
             cm.fmt(prev["width_pp"]), "—", "—"]] + [
            [f"часть 4: {NAMES[v]}" + (" **(выбран)**" if v == chosen else ""), cm.fmt(hm.loc[v, "mae_pp"]),
             cm.fmt(hm.loc[v, "bias_pp"]), f"{int(hm.loc[v, 'covered'])} из {int(hm.loc[v, 'cov_cohorts'])}",
             cm.fmt(hm.loc[v, "width_pp"]), cm.fmt(hm.loc[v, "gini"], 3), cm.fmt(hm.loc[v, "calib_b"], 3)]
            for v in dict.fromkeys([chosen, best, "b0_3"])],
            columns=["вариант", "MAE, п.п.", "смещение, п.п.", "покрытие 95%", "ширина, п.п.", "Gini", "наклон b"])
        coef_txt = ""
        if model == "logit":
            co = pd.read_csv(cm.latest_result("r06_ipo_forecast_coefficients_*.csv"))
            t10 = co[co.term != "intercept"].copy()
            t10 = t10.reindex(t10.coef.abs().sort_values(ascending=False).index).head(10)
            import numpy as np
            coef_txt = ("\n**Топ-10 коэффициентов финальной модели Mortgage** (категория против базовой)\n\n"
                        + cm.md_table(t10.assign(coef=t10.coef.map(lambda v: cm.fmt(v, 3)),
                                                 OR=np.exp(t10.coef).map(lambda v: cm.fmt(v, 2)))[["term", "coef", "OR"]]
                                      .rename(columns={"term": "признак = категория", "coef": "коэф.", "OR": "отношение шансов"}))
                        + "\n")
        m = fc2.merge(fc, on=["product_id", "cohort"], suffixes=("_old", "_new"))
        m = m[m.product_id.isin([PID, 0])].sort_values(["product_id", "cohort"], ascending=[False, True])
        was = pd.DataFrame({
            "продукт": m.product_old, "когорта": m.cohort,
            "прогноз, %": [f"{cm.fmt(100 * a)} → {cm.fmt(100 * b)}" for a, b in zip(m.pred_old, m.pred_new)],
            "интервал, %": [f"{cm.fmt(100 * a)}–{cm.fmt(100 * b)} → {cm.fmt(100 * c)}–{cm.fmt(100 * d)}"
                            for a, b, c, d in zip(m.lo_old, m.hi_old, m.lo_new, m.hi_new)],
            "светофор": [f"{a} → {b}" + (" **(изменился)**" if a != b else "") for a, b in zip(m.light_old, m.light_new)]})
        changed = m[m.light_old != m.light_new]
        th = fc[fc.product_id != 0].groupby("product_id").th.first()
        fc_c = fc[fc.product_id != 0].groupby("product_id").c.first()
        conf = pd.DataFrame([
            [cm.PRODUCTS[p],
             ("логистика + Ф14" if (p in cm.LOGIT_PRODUCTS or (p == PID and model == "logit")) else "по когортам"),
             ("a по 3" if p in cm.LOGIT_PRODUCTS else (NAMES[chosen] if p == PID else "b0_6")),
             f"{cm.fmt(fc_c[p], 3)} (c_p90" + (", R05" if p == PID else f", {p02['final_c'][str(p)]['src']}") + ")",
             f"{cm.fmt(100 * th[p])}%",
             ("новая pd_train (окно 31 день)" if p == PID else "pd_train (не менялась)")]
            for p in cm.PRODUCTS] + [["Итого", "сумма продуктов", "—", "—",
                                      f"{cm.fmt(100 * fc[fc.product_id == 0].th.iloc[0])}%", "—"]],
            columns=["продукт", "модель", "вариант", "c", "порог th (временный)", "данные"])
        f_ip = fc[fc.product_id == PID].sort_values("cohort")
        cav = [
            f"- **Покрытие:** после дозагрузки {cm.fmt(100 * tot.train_new / tot.t1, 1)}% ипотек имеют признаки "
            f"(было {cm.fmt(100 * tot.train_v1 / tot.t1, 1)}%). "
            + (f"Ниже цели 98% — {len(low)} когорт ({', '.join(str(x)[:7] for x in low.cohort)}): у {cm.thn(gt31)} ипотек "
               "первый снимок позже 31 дня после выдачи, признаков нет." if len(low) else
               f"Все когорты ≥ 98%; без признаков остались {cm.thn(gt31)} ипотек с первым снимком позже 31 дня."),
            "- **Признаки «поздних» ипотек сняты на 8–31 день после выдачи**, а не в первую неделю: сумма и ставка обычно не "
            "меняются, но остаток долга (`dist_sum`) и залог могли обновиться. В модели используется сумма выдачи, не остаток.",
            "- **Интервал Mortgage остаётся широким** (" + ", ".join(f"{t}: {cm.fmt(100 * a)}–{cm.fmt(100 * b)}%"
                                                         for t, a, b in zip(f_ip.cohort, f_ip.lo, f_ip.hi))
            + "): c_p90 = " + f"{cm.fmt(fin['c'], 3)}; ошибки 2025 г. были большими, пока доля плохих росла с 1–4% до 8–9%.",
            f"- **Мало когорт для выбора:** dev — {int(dm.loc[chosen, 'cohorts'])} тестовых когорт Mortgage (2025-06…2026-01); "
            "разница MAE между вариантами — доли п.п., выбор неустойчив.",
        ]
        if model == "logit":
            cav.append(f"- **Holdout:** выбранная `{chosen}` — MAE {cm.fmt(hm.loc[chosen, 'mae_pp'])} п.п. против "
                       f"{cm.fmt(hm.loc['b0_3', 'mae_pp'])} у b0_3 на тех же когортах"
                       + (" — **на holdout логистика хуже b0_3**; выбор по правилам не пересматривается." if
                          hm.loc[chosen, "mae_pp"] > hm.loc["b0_3", "mae_pp"] else ".")
                       + f" Наклон калибровки b = {cm.fmt(hm.loc[chosen, 'calib_b'], 3)} (норма 0,8–1,2"
                       + ("" if 0.8 <= hm.loc[chosen, "calib_b"] <= 1.2 else ", **вне нормы**") + ").")
        else:
            cav.append("- **Логистика не обогнала b0_3 на dev:** светофор Mortgage — «в разработке», флаг «прогноз грубый».")
        cav.append("- Прочие оговорки частей 2–3 (временный порог th, маленькие когорты, независимость продуктов в итоге, "
                   "сдвиг признаков с 2026-08, цель покрытия 90% на dev не достигнута) остаются в силе.")
        text = f"""
---

# Часть 4 — признаки и модель Mortgage

## 1. Дозагрузка признаков
- У {cm.thn(r00.missing.sum())} ипотек (с 2025-01) не было признаков: первый снимок позже 7 дней после выдачи. Для лага 8–31 день дозагружены снимки из Oracle (R01, по одному дню) — признаки получили **{cm.thn(tot.train_new - tot.train_v1)}** ипотек; у {cm.thn(gt31)} первый снимок позже 31 дня, признаков нет.
- Покрытие Mortgage в `pd_train` от T1: **{cm.fmt(100 * tot.train_v1 / tot.t1, 1)}% → {cm.fmt(100 * tot.train_new / tot.t1, 1)}%** ({cm.thn(tot.train_v1)} → {cm.thn(tot.train_new)} из {cm.thn(tot.t1)}). Строки Microloan, Consumer и Carloan не изменились (R02).
- «Поздние» против «ранних»: медиана суммы {cm.thn(l_.amount_med)} против {cm.thn(e.amount_med)}, срок {cm.fmt(l_.term_med, 0)} против {cm.fmt(e.term_med, 0)} мес., ставка {cm.fmt(l_.rate_med, 1)} против {cm.fmt(e.rate_med, 1)}, возраст {cm.fmt(l_.age_med, 0)} против {cm.fmt(e.age_med, 0)}; ever60@MOB3 **{cm.fmt(l_.ever60_pct)}% против {cm.fmt(e.ever60_pct)}%** (созревшие). Таблицы — R03 выше.

## 2. Модель Mortgage
- Выбрана **`{chosen}`** ({NAMES[chosen]}) — минимальный MAE на dev: {cm.fmt(dm.loc[chosen, 'mae_pp'])} п.п. (b0_3 — {cm.fmt(dm.loc['b0_3', 'mae_pp'])}, лучшая логистика `{best}` — {cm.fmt(dm.loc[best, 'mae_pp'])}). Логистика берётся, только если её MAE на dev меньше b0_3. Holdout в выборе не участвовал.
- Точность на holdout (2026-02…07, 6 когорт):

{cm.md_table(acc)}
{coef_txt}
## 3. Прогнозы Mortgage и итога 2026-08…11: было (часть 3) → стало

{cm.md_table(was)}

- Светофор изменился: """ + ("; ".join(f"{r.product_old} {r.cohort}: {r.light_old} → {r.light_new}" for r in changed.itertuples())
                                if len(changed) else "нигде") + f""".
- Microloan, Consumer и Carloan — без изменений (сверка с `pd_forecast_v2`). Копии: `pd_forecast_v1` (до части 3), `pd_forecast_v2` (до части 4).
- График: `results/{png.name}`.

## 4. Выбранная конфигурация (обновлено)

{cm.md_table(conf)}

## 5. Оговорки
""" + "\n".join(cav) + "\n"
        cm.append_model_conclusion(text)
        p = cm.CONCLUSIONS_MODEL
        s = p.read_text(encoding="utf-8")
        if "> Обновлено в части 3, см. ниже." in s and "Обновлено в частях 3 и 4" not in s:
            s = s.replace("> Обновлено в части 3, см. ниже.", "> Обновлено в частях 3 и 4, см. ниже.", 1)
            p.write_text(s, encoding="utf-8")
        st.note = f"png={png.name}; chosen={chosen}; changed={len(changed)}"


if __name__ == "__main__":
    main()
