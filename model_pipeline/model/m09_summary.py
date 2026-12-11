"""M09 — итог в CONCLUSIONS_model.md (раздел 6 ранбука) из project и results/: вердикт, точность на holdout,
конфигурация, прогнозы со светофором, оговорки, ежемесячный запуск, открытые вопросы.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

NAMES = {"a3": "логистика + Ф14 (a по 3 когортам)", "a6": "логистика + Ф14 (a по 6)", "raw": "логистика без сдвига",
         "b0": "B0 + Ф13"}


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        fc = st.run_query(f"SELECT * FROM {cm.T_FORECAST} ORDER BY product_id = 0, product_id, cohort", "forecast")
        ho = pd.read_csv(cm.latest_result("m05_holdout_metrics_*.csv"))
        fin = json.loads(cm.latest_result("m06_final_fit_final_*.json").read_text(encoding="utf-8"))
        dev = pd.read_csv(cm.latest_result("m04_choose_metrics_*.csv"))
        cal_b = None
        for line in cm.CONCLUSIONS_MODEL.read_text(encoding="utf-8").splitlines():
            if line.startswith("- Наклон калибровки b ="):
                cal_b = line.split("=")[1].split("(")[0].strip()
        choice, cres = fin["choice"], fin["c"]
        th = fc[fc.product_id != 0].groupby("product_id")["th"].first().to_dict()
        th_total = fc[fc.product_id == 0]["th"].iloc[0]

        verdict = []
        hrows = []
        for pid in cm.PRODUCTS:
            r = ho[(ho["product"] == cm.PRODUCTS[pid]) & (ho["set"] == "все когорты")].iloc[0]
            if not r.cohorts:
                verdict.append(f"- **{cm.PRODUCTS[pid]}:** в holdout нет когорт с n ≥ 200 — точность оценить нельзя, "
                               "прогноз B0 + Ф13 справочный.")
                hrows.append([cm.PRODUCTS[pid], "B0 + Ф13", "—", "—", "—", "—", "—", "нет когорт с n ≥ 200"])
                continue
            is_logit = choice[str(pid)]["model"] == "logit"
            if is_logit:
                win = r.mae_pp < r.mae_b0_pp
                verdict.append(f"- **{cm.PRODUCTS[pid]}:** модель {'обгоняет' if win else 'не обгоняет'} B0 на holdout — "
                               f"MAE {cm.fmt(r.mae_pp)} против {cm.fmt(r.mae_b0_pp)} п.п."
                               + (" (разница мала)." if win and r.mae_b0_pp - r.mae_pp < 0.1 else ""))
            else:
                verdict.append(f"- **{cm.PRODUCTS[pid]}:** только B0 + Ф13 по постановке; MAE на holdout {cm.fmt(r.mae_pp)} п.п.")
            hrows.append([cm.PRODUCTS[pid], NAMES[choice[str(pid)]["variant"]], cm.fmt(r.mae_pp),
                          cm.fmt(r.mae_b0_pp), cm.fmt(r.bias_pp), f"{int(r.covered)} из {int(r.cohorts)}",
                          cm.fmt(r.gini, 3) if is_logit else "—", ""])
        r7 = ho[(ho["product"] == "Consumer") & (ho["set"] == "без 2026-07")]
        if len(r7):
            r7 = r7.iloc[0]
            hrows.append(["Consumer без 2026-07", NAMES[choice["4"]["variant"]], cm.fmt(r7.mae_pp), cm.fmt(r7.mae_b0_pp),
                          cm.fmt(r7.bias_pp), f"{int(r7.covered)} из {int(r7.cohorts)}", cm.fmt(r7.gini, 3), ""])
        htab = pd.DataFrame(hrows, columns=["продукт", "модель", "MAE, п.п.", "MAE B0, п.п.", "смещение, п.п.",
                                            "покрытие 95%", "Gini", "примечание"])
        conf = pd.DataFrame([[cm.PRODUCTS[p], NAMES[choice[str(p)]["variant"]],
                              f"{cm.fmt(cres[str(p)]['c'], 3)} ({cres[str(p)]['src']}, {cres[str(p)]['cohorts']} когорт)",
                              f"{cm.fmt(100 * th[p])}%"] for p in cm.PRODUCTS] +
                            [["Итого", "сумма продуктов", "—", f"{cm.fmt(100 * th_total)}%"]],
                            columns=["продукт", "модель", "c", "порог th (временный)"])
        f = fc.copy()
        f["прогноз, %"] = (100 * f.pred).map(cm.fmt)
        f["95% интервал, %"] = f.apply(lambda r: f"{cm.fmt(100 * r.lo)}–{cm.fmt(100 * r.hi)}", axis=1)
        f["P(D > th)"] = f.p_above_th.map(cm.fmt)
        f["флаги"] = f.apply(lambda r: ", ".join(x for x in ["мало данных" if r.small else "", "неполный месяц" if r.incomplete else "",
                                                            "ненадёжен: сильный сдвиг (PSI > 0,25)" if r.unreliable else ""] if x), axis=1)
        ftab = f[["product", "cohort", "n", "прогноз, %", "95% интервал, %", "P(D > th)", "light", "флаги"]].rename(
            columns={"product": "продукт", "cohort": "когорта", "light": "светофор"})
        devp = dev[dev.group == "Microloan + Consumer"].set_index("variant")

        text = f"""
---

# ИТОГ МОДЕЛИРОВАНИЯ (2026-11-29)

## 1. Вердикт
""" + "\n".join(verdict) + f"""
- В целом: для Microloan и Consumer принята логистическая регрессия со сдвигом Ф14 по последним 3 когортам. На dev её MAE {cm.fmt(devp.loc['a3', 'mae_pp'])} п.п. против {cm.fmt(devp.loc['b0', 'mae_pp'])} у B0; на holdout она тоже не хуже B0. Mortgage и Carloan — B0 + Ф13.
- Главные слабые места: интервал Consumer на holdout узок (покрытие 2 из 6); наклон калибровки b = {cal_b}, вне нормы 0,8–1,2 — модель переоценивает верхние децили PD; у прогнозов на 2026-08…11 сильный сдвиг признаков (PSI > 0,25).

## 2. Точность на holdout (2026-02…2026-07, когорты с n ≥ 200)

{cm.md_table(htab)}

## 3. Выбранная конфигурация

{cm.md_table(conf)}

- Выбор модели и варианта Ф14 сделан в M04 только на dev, общий для Microloan и Consumer. По отдельности оба продукта дают тот же выбор (a по 3).
- Порог th — статистический («хуже 4 из 5 прошлых когорт dev»), не утверждённый риск-аппетит банка; заменить, когда риск-подразделение даст свой. Ориентир безубыточности (сценарии) — в разделе M06.

## 4. Прогнозы на 2026-08…2026-11

{cm.md_table(ftab)}

## 5. Оговорки
- **Mortgage пока без модели по кредитам:** ждёт дозагрузки признаков с окном 31 день (часть 1, S12b). Прогноз — B0 + Ф13 по всем ипотекам из T1. Шок c = {cm.fmt(cres['24']['c'], 3)} очень большой: доля плохих Mortgage в 2025 г. росла с 1–4% до 8–9%. Поэтому интервал Mortgage практически от 0 до ~19%, а светофор «красный» означает лишь, что B0 (7,0–7,1%) выше временного порога 6,0%. Сам порог считан по ранним, более «чистым» когортам.
- **Временный порог th:** см. раздел 3.
- **Маленькие когорты:** Consumer 2026-08 (10 выдач) и все когорты Carloan — светофор «мало данных», в итог входят. У Carloan на holdout нет ни одной когорты с n ≥ 200, точность не измерена.
- **Независимость продуктов в итоге:** интервал итога может быть узковат.
- **Consumer 2026-07:** аномально низкая (2,13% при ever30 12,62%), не исключалась; на holdout MAE Consumer показан с ней и без неё. CA показывает ту же цифру — вероятно, особенность окна наблюдения или отбора.
- **Смена состава с 2026-08:** банк сократил выдачи, у новых когорт сильный сдвиг признаков. У Microloan — срок и ставка (новые условия продукта), у Consumer — регион, возраст и стаж клиента. Прогнозы на 2026-08…11 помечены как ненадёжные и могут быть завышены, если одобрение ужесточили. Сокращение выдач реальное (подтвердил пользователь 2026-11-29); смена маппинга продуктов исключена, версия из части 1 (S14) снята.
- **Калибровка:** b = {cal_b} < 0,8, в верхнем дециле модель даёт 18,4% при факте 10,8%. Это сигнал к переобучению или к калибровке наклона (Ф14 с b ≠ 1). На прогноз когорты (средний PD) влияет мало: среднее выравнивает сдвиг a.
- **Интервал Consumer узок** (покрытие 2 из 6 на holdout): c недооценён. На будущее — брать c по верхней границе, например 80-й перцентиль относительных ошибок.
- **Microloan:** выдачи только с 2025-07, в dev всего 2 тестовые когорты; выбор держится на Consumer. Выигрыш у B0 на holdout мал (0,52 против 0,55 п.п.).
- `term_months` и `rate` не работали на dev (одна корзина — фиксированные условия), а в 2026-08…11 они изменились, отсюда PSI.

## 6. Как запускать ежемесячно
1. После того как в `daily_snapshot` появятся снимки нового месяца, дозагрузить данные по части 1: T1 и T2 за новый месяц снимков (`steps/s05b_t1_fast_build.py --first/--last` с последующей склейкой; `steps/s06d_t2_daily_build.py` — готовые месяцы пропускаются), затем `steps/s07_t3_train.py --branch-join` и проверки S08–S17.
2. Части 2 по порядку: `py model/m00_env.py --profile WAREHOUSE` → `m01_cohort_base.py` → `m02_univariate.py` → `m03_backtest.py` → `m04_choose.py` → `m05_holdout.py` → `m06_final_fit.py` → `m07_forecast.py` → `m08_charts.py` → `m09_summary.py`. Каждый шаг пишет раздел в `CONCLUSIONS_model.md`; при новом цикле начать с нового файла или раздела.
3. Holdout сдвигается: последние 6 созревших когорт, dev — всё, что раньше (константы в `model/common_model.py`: `DEV_LAST`, `HOLDOUT`, `MATURED_LAST`, `FORECAST`).
4. Что проверять: M02 — нет AUC > 0,80; M03 — модели сходятся, нет `shift_failed`; M05 — MAE против B0, покрытие ≥ 4 из 6, наклон b в 0,8–1,2; M07 — PSI (> 0,25 — ненадёжно), маленькие когорты.
5. Когда созреет следующая когорта: когорта t созревает по MOB3 в конце месяца t + 3. **2026-08 созреет 30.11.2026** — проверить по снимку начала декабря 2026; 2026-09 — 31.12.2026; 2026-10 — 31.01.2027; 2026-11 — 28.02.2027.

## 7. Открытые вопросы пользователю
1. **Mortgage:** дозагрузить признаки с окном 31 день для kur 11, чтобы построить модель по кредитам? Сейчас только B0 по T1.
2. **Порог th:** даст ли риск-подразделение утверждённый порог (риск-аппетит) по продуктам вместо статистического?
3. **Смена условий с 2026-08** (срок и ставка Microloan, состав Consumer): что изменилось в политике одобрения или в продуктах? От этого зависит, доверять ли прогнозам 2026-08…11.
4. **Калибровка:** добавить подбор наклона b в Ф14 (сейчас b = 1) или ограничиться переобучением?
5. **Carloan:** оставить только в итоге (выдач ~75 в месяц) или объединить с другим продуктом?
"""
        cm.append_model_conclusion(text)
        st.note = "summary written"


if __name__ == "__main__":
    main()
