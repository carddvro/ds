"""M12 — устойчивость прогноза Consumer на 2026-08…11 к окну сдвига Ф14 (только сравнение, модель не меняется).

Финальная модель Consumer (как в M06/M07). Варианты окна для a:
  current — как в pd_forecast (последние 3 когорты ≤ min(t − 3, 2026-07));
  w_04_06 — когорты 2026-04…06 (без аномальной 2026-07);
  w_05_07 — когорты 2026-05…07 для всех прогнозных когорт.
SE_adj и интервал — с тем же c, что в M06. Только агрегаты.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

PID = 4


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        df = cm.load_train(st)
        fc = st.run_query(f"SELECT cohort, n, pred, lo, hi, light, window FROM {cm.T_FORECAST} WHERE product_id = {PID} ORDER BY cohort",
                          "forecast")
        fin = json.loads(cm.latest_result("m06_final_fit_final_*.json").read_text(encoding="utf-8"))
        c = fin["c"][str(PID)]["c"]
        th = float(st.run_query(f"SELECT max(th) AS th FROM {cm.T_FORECAST} WHERE product_id = {PID}", "th").iloc[0, 0])
        d = df[df.product_id == PID]
        tr = d[(d.matured_mob3 == 1) & (d.cohort <= cm.MATURED_LAST)]
        fitted = cm.fit_model(tr)
        windows = {"w_04_06": pd.period_range("2026-04", "2026-06", freq="M"),
                   "w_05_07": pd.period_range("2026-05", "2026-07", freq="M")}
        shifts = {}
        for k, w in windows.items():
            dw = d[d.cohort.isin(w)]
            shifts[k] = cm.fit_shift(cm.predict_pd(fitted, dw), dw["ever60_mob3"].mean())
        rows = []
        for r in fc.itertuples():
            t = pd.Period(r.cohort, "M")
            pd_t = cm.predict_pd(fitted, d[d.cohort == t])
            row = {"cohort": r.cohort, "n": int(r.n), "current_window": r.window, "current_pred": r.pred,
                   "current_lo": r.lo, "current_hi": r.hi, "current_light": r.light}
            for k, (a, flag) in shifts.items():
                pv = cm.sigmoid(a + cm.logit(pd_t))
                pred, se = float(pv.mean()), cm.se_logit(pv)
                se_adj, lo, hi = cm.interval(pred, se, c)
                p, light = cm.traffic(pred, se_adj, th)
                row.update({f"{k}_a": a, f"{k}_pred": pred, f"{k}_lo": lo, f"{k}_hi": hi,
                            f"{k}_light": "мало данных" if r.n < cm.SMALL_N else light})
            rows.append(row)
        out = pd.DataFrame(rows)
        out["diff_04_06_vs_current_pp"] = 100 * (out["w_04_06_pred"] - out["current_pred"])
        st.save_result(out.round(5), "compare", show=10)
        st.note = "; ".join(f"{k}: a={v[0]:.3f}" for k, v in shifts.items())
        tab = pd.DataFrame({
            "когорта": out.cohort, "n": out.n,
            "текущий (окно)": out.apply(lambda r: f"{cm.fmt(100 * r.current_pred)}% ({r.current_window})", axis=1),
            "интервал текущий": out.apply(lambda r: f"{cm.fmt(100 * r.current_lo)}–{cm.fmt(100 * r.current_hi)}", axis=1),
            "окно 2026-04…06": (100 * out.w_04_06_pred).map(lambda v: cm.fmt(v) + "%"),
            "интервал 04…06": out.apply(lambda r: f"{cm.fmt(100 * r.w_04_06_lo)}–{cm.fmt(100 * r.w_04_06_hi)}", axis=1),
            "разница, п.п.": out.diff_04_06_vs_current_pp.map(lambda v: ("+" if v > 0 else "") + cm.fmt(v)),
            "окно 2026-05…07": (100 * out.w_05_07_pred).map(lambda v: cm.fmt(v) + "%"),
            "светофор текущий / 04…06": out.apply(lambda r: f"{r.current_light} / {r.w_04_06_light}", axis=1)})
        cm.append_model_conclusion(
            f"## M12 — устойчивость прогноза Consumer к окну сдвига Ф14\n- Запуск: {st.run_id}, {st.started}. "
            "Только сравнение, модель и `pd_forecast` не менялись. Результат: `results/m12_consumer_shift_window_compare_*.csv`.\n"
            f"- Сдвиг a: окно 2026-04…06 — {cm.fmt(shifts['w_04_06'][0], 3)}, окно 2026-05…07 — {cm.fmt(shifts['w_05_07'][0], 3)}. "
            f"Шок c = {cm.fmt(c, 3)} (M06), порог th = {cm.fmt(100 * th)}%.\n"
            "- В текущем прогнозе окно по правилу «≤ t − 3»: для 2026-08 — 2026-03…05, для 2026-09 — 2026-04…06, "
            "для 2026-10 и 2026-11 — 2026-05…07.\n\n" + cm.md_table(tab))


if __name__ == "__main__":
    main()
