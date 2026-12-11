"""M04 — выбор модели и варианта Ф14 только на dev (когорты ≤ 2026-01, n ≥ 200, bad > 0).

Метрики: MAE (п.п.), смещение (п.п., прогноз − факт), Gini (AUC по кредитам, объединённым по тестовым когортам).
Выбор общий для Microloan и Consumer по объединённым когортам dev: вариант Ф14 с минимальным MAE;
логистика, если её MAE меньше B0, иначе B0. Mortgage и Carloan — B0 + Ф13.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402


def metrics(rows, hist, v):
    import numpy as np
    pc = f"pred_{v}"
    r = rows[rows[pc].notna()]
    out = {"cohorts": len(r), "mae_pp": 100 * float(np.mean(np.abs(r[pc] - r["fact"]))) if len(r) else float("nan"),
           "bias_pp": 100 * float(np.mean(r[pc] - r["fact"])) if len(r) else float("nan"), "gini": float("nan")}
    if v != "b0" and hist is not None:
        h = hist[(hist.variant == v) & hist.key.isin(set(r["key"]))]
        out["gini"] = 2 * cm.auc_from_hist(h) - 1 if len(h) else float("nan")
    return out


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        bt = st.run_query(f"SELECT * FROM {cm.T_BACKTEST}", "backtest")
        hist = pd.read_csv(cm.latest_result("m03_backtest_hist_*.csv"))
        bt["key"] = bt["product_id"].astype(str) + "|" + bt["cohort"]
        hist["key"] = hist["product_id"].astype(str) + "|" + hist["cohort"]
        dev = bt[(bt.split == "dev") & (bt.n >= cm.SMALL_N) & (bt.bad > 0)]
        res = []
        groups = [(cm.PRODUCTS[p], dev[dev.product_id == p]) for p in cm.PRODUCTS] + \
                 [("Microloan + Consumer", dev[dev.product_id.isin(cm.LOGIT_PRODUCTS)])]
        for name, g in groups:
            for v in cm.VARIANTS:
                if g.empty or f"pred_{v}" not in g or g[f"pred_{v}"].isna().all():
                    continue
                res.append({"group": name, "variant": v, **metrics(g, hist, v)})
        m = pd.DataFrame(res)
        st.save_result(m.round(4), "metrics", show=40)

        pooled = m[m.group == "Microloan + Consumer"].set_index("variant")
        logit_v = pooled.loc[[v for v in ("raw", "a3", "a6") if v in pooled.index], "mae_pp"].idxmin()
        use_logit = pooled.loc[logit_v, "mae_pp"] < pooled.loc["b0", "mae_pp"]
        choice = {str(p): ({"model": "logit", "variant": logit_v} if use_logit else {"model": "b0", "variant": "b0"})
                  for p in cm.LOGIT_PRODUCTS}
        choice.update({str(p): {"model": "b0", "variant": "b0"} for p in cm.B0_ONLY})
        st.save_json({"choice": choice, "pooled_dev_cohorts": int(pooled.loc["b0", "cohorts"]),
                      "pooled_mae_pp": pooled["mae_pp"].to_dict()}, "choice")
        st.note = f"choice={choice}"

        # совпадает ли выбор по продуктам по отдельности
        sep = []
        for p in cm.LOGIT_PRODUCTS:
            q = m[m.group == cm.PRODUCTS[p]].set_index("variant")
            if q.empty:
                continue
            lv = q.loc[[v for v in ("raw", "a3", "a6") if v in q.index], "mae_pp"].idxmin()
            sep.append(f"{cm.PRODUCTS[p]} ({int(q.loc['b0', 'cohorts'])} когорт): лучший вариант логистики — {lv} "
                       f"(MAE {cm.fmt(q.loc[lv, 'mae_pp'])} п.п.), B0 — {cm.fmt(q.loc['b0', 'mae_pp'])} п.п. → "
                       + ("логистика" if q.loc[lv, "mae_pp"] < q.loc["b0", "mae_pp"] else "B0"))
        tbl = m.copy()
        for c in ("mae_pp", "bias_pp"):
            tbl[c] = tbl[c].map(cm.fmt)
        tbl["gini"] = tbl["gini"].map(lambda v: cm.fmt(v, 3))
        names = {"raw": "логистика без сдвига", "a3": "логистика, a по 3", "a6": "логистика, a по 6", "b0": "B0"}
        tbl["variant"] = tbl["variant"].map(names)
        cm.append_model_conclusion(
            f"## M04 — выбор модели на dev\n- Запуск: {st.run_id}, {st.started}\n"
            "- Только когорты dev (≤ 2026-01) с n ≥ 200 и хотя бы одним плохим. Gini — по кредитам, объединённым по "
            "тестовым когортам (через гистограммы PD). У B0 Gini нет: прогноз одинаков для всех кредитов когорты.\n\n"
            + cm.md_table(tbl.rename(columns={"group": "группа", "variant": "вариант", "cohorts": "когорт",
                                               "mae_pp": "MAE, п.п.", "bias_pp": "смещение, п.п.", "gini": "Gini"})) + "\n"
            f"- **Выбор для Microloan и Consumer (общий, по объединённым когортам dev): "
            + (f"логистическая регрессия, вариант Ф14 «{names[logit_v]}»** — MAE {cm.fmt(pooled.loc[logit_v, 'mae_pp'])} п.п. "
               f"против {cm.fmt(pooled.loc['b0', 'mae_pp'])} п.п. у B0." if use_logit else
               f"B0 + Ф13** — логистика (лучший вариант {names[logit_v]}, MAE {cm.fmt(pooled.loc[logit_v, 'mae_pp'])} п.п.) "
               f"не обогнала B0 ({cm.fmt(pooled.loc['b0', 'mae_pp'])} п.п.).") + "\n"
            "- По продуктам по отдельности: " + "; ".join(sep) + ".\n"
            "- Mortgage и Carloan — B0 + Ф13 по постановке.\n"
            "- Оговорка: у Microloan в dev всего 2 тестовые когорты (2025-12, 2026-01), поэтому выбор держится в основном на Consumer. "
            "Выбор сделан только на dev, holdout не использовался.")


if __name__ == "__main__":
    main()
