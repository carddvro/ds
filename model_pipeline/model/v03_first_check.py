"""V03 — первая проверка версии 1 на новых данных (пользователь 2026-12-02): когорта 2026-08.

Прогноз версии 1 (pd_forecast_model_v1, только чтение) по 2026-08 против факта ever60@MOB3 из новой pd_train
(после run_monthly.py с загрузкой) — по продуктам и итогу. Попал ли факт в 95% интервал; светофор и был ли он прав:
зелёный прав, если факт ≤ th; красный прав, если факт > th; жёлтый, «неопределённо» и «мало данных» не оцениваются.
Светофор — как записан в версии 1 и по правилу 30.11 («неопределённо», если интервал включает и 0, и порог).
Consumer 2026-08 (10 выдач) показывается, но в выводах не учитывается. Только агрегаты.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

COHORT = "2026-08"
EXCLUDE = {4}          # Consumer 2026-08 — 10 выдач


def verdict(light, fact, th):
    if light == "зелёный":
        return "да" if fact <= th else "нет"
    if light == "красный":
        return "да" if fact > th else "нет"
    return "не оценивается"


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {"cohort": COHORT}) as st:
        v1 = st.run_query(f"SELECT * FROM {cm.T_FORECAST}_model_v1 WHERE cohort = '{COHORT}'", "v1 forecast")
        fact = st.run_query(f"""
SELECT product_id, count(*) AS n, sum(ever60_mob3) AS bad, max(matured_mob3) AS matured
FROM {cm.config.T_TRAIN} WHERE cohort_month = DATE '{COHORT}-01' GROUP BY 1""", "fact 2026-08")
        if fact.empty or int(fact.matured.min()) != 1:
            raise cm.StepError(f"когорта {COHORT} ещё не созрела в pd_train")
        tot = pd.DataFrame([{"product_id": 0, "n": int(fact.n.sum()), "bad": int(fact.bad.sum()), "matured": 1}])
        fact = pd.concat([fact, tot], ignore_index=True)
        m = v1.merge(fact, on="product_id", how="left", suffixes=("", "_fact"))
        m["fact"] = m.bad / m.n_fact
        rows = []
        for r in m.itertuples():
            new_light, _ = cm.uncertain_rule("мало данных" if r.small else cm.traffic(r.pred, r.se_adj, r.th)[1],
                                             r.pred, r.se_adj, r.th)
            rows.append({"product_id": r.product_id, "product": r.product, "n_v1": int(r.n), "n_fact": int(r.n_fact),
                         "bad": int(r.bad), "pred": r.pred, "lo": r.lo, "hi": r.hi, "fact": r.fact,
                         "in_interval": bool(r.lo <= r.fact <= r.hi), "th": r.th,
                         "light_v1": r.light, "right_v1": verdict(r.light, r.fact, r.th),
                         "light_new": new_light, "right_new": verdict(new_light, r.fact, r.th),
                         "excluded": r.product_id in EXCLUDE})
        res = pd.DataFrame(rows).sort_values("product_id", key=lambda s: s.replace({0: 99}))
        st.save_result(res.round(6), "check", show=10)
        use = res[~res.excluded & (res.product_id != 0)]
        hit = int(use.in_interval.sum())
        tot_r = res[res.product_id == 0].iloc[0]
        ev = [(r["product"], r.light_new, r.right_new) for _, r in res[~res.excluded].iterrows()
              if r.right_new != "не оценивается"]
        st.rows = len(res)
        st.note = (f"in_interval={hit}/{len(use)} (без Consumer); total_in={bool(tot_r.in_interval)}; "
                   f"evaluated_new={len(ev)}; right_new={sum(1 for x in ev if x[2] == 'да')}; "
                   + "; ".join(f"{r['product']}: {cm.fmt(100 * r.pred)}→{cm.fmt(100 * r.fact)}" for _, r in res.iterrows()))
        tab = pd.DataFrame({
            "продукт": res["product"] + [" (не учитывается: 10 выдач)" if e else "" for e in res.excluded],
            "выдач (прогноз / факт)": [f"{a} / {b}" for a, b in zip(res.n_v1, res.n_fact)],
            "прогноз, %": (100 * res.pred).map(cm.fmt),
            "95% интервал, %": [f"{cm.fmt(100 * a)}–{cm.fmt(100 * b)}" for a, b in zip(res.lo, res.hi)],
            "факт ever60@MOB3, %": (100 * res.fact).map(cm.fmt),
            "в интервале": res.in_interval.map({True: "да", False: "**нет**"}),
            "th, %": (100 * res.th).map(cm.fmt),
            "светофор v1": res.light_v1, "прав?": res.right_v1,
            "светофор по правилу 30.11": res.light_new, "прав? ": res.right_new})
        err = use.assign(e=100 * (use.pred - use.fact))
        concl = []
        for _, r in err.iterrows():
            concl.append(f"{r['product']}: прогноз {cm.fmt(100 * r.pred)}%, факт {cm.fmt(100 * r.fact)}% "
                         f"({'+' if r.e > 0 else ''}{cm.fmt(r.e)} п.п.)")
        cm.append_model_conclusion(
            f"## Первая проверка на новых данных — когорта {COHORT}\n- Запуск: {st.run_id}, {st.started}. Прогноз — "
            f"`pd_forecast_model_v1` (зафиксирован 30.11), факт ever60@MOB3 — новая `pd_train` (MOB3 = 30.11.2026). "
            "Итого — по продуктам (факт Mortgage по выдачам с признаками; n прогноза Mortgage — из T1).\n"
            "- Светофор: зелёный прав, если факт ≤ th; красный прав, если факт > th; жёлтый, «неопределённо», «мало данных» "
            "не оцениваются.\n\n" + cm.md_table(tab) + "\n\n"
            f"- Факт попал в 95% интервал у {hit} из {len(use)} продуктов (без Consumer); итог — "
            + ("в интервале" if tot_r.in_interval else "**вне интервала**") + ".\n"
            "- Ошибка прогноза (прогноз − факт): " + "; ".join(concl) + f"; итог: прогноз {cm.fmt(100 * tot_r.pred)}%, "
            f"факт {cm.fmt(100 * tot_r.fact)}%.\n"
            "- Оцениваемые светофоры (правило 30.11, без Consumer): "
            + ("; ".join(f"{p} — {lt}, {'прав' if ok == 'да' else '**не прав**'}" for p, lt, ok in ev) if ev else "нет")
            + ".\n- Одна когорта — это ещё не оценка точности: вывод о модели делать после нескольких живых когорт.")


if __name__ == "__main__":
    main()
