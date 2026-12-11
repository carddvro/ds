"""M06 — финальные модели на всех созревших когортах (≤ 2026-07): коэффициенты (агрегат) → results/;
шок c по всем когортам dev + holdout с n ≥ 200 (выбранный вариант); ориентир безубыточности (раздел 3a, сценарии).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

SCEN = {"unsecured": [0.5, 0.8], "mortgage": [0.2, 0.4]}
FUNDING = [0.14, 0.18, 0.22]


def main():
    import numpy as np
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        df = cm.load_train(st)
        bt = st.run_query(f"SELECT * FROM {cm.T_BACKTEST}", "backtest")
        choice = json.loads(cm.latest_result("m04_choose_choice_*.json").read_text(encoding="utf-8"))["choice"]
        coefs, top_txt, final = [], [], {}
        for pid in cm.LOGIT_PRODUCTS:
            if choice[str(pid)]["model"] != "logit":
                continue
            tr = df[(df.product_id == pid) & (df.matured_mob3 == 1) & (df.cohort <= cm.MATURED_LAST)]
            fitted = cm.fit_model(tr)
            names = fitted[1].get_feature_names_out()
            c = pd.DataFrame({"product": cm.PRODUCTS[pid], "term": names, "coef": fitted[2].coef_[0]})
            c = pd.concat([pd.DataFrame({"product": [cm.PRODUCTS[pid]], "term": ["intercept"],
                                         "coef": [fitted[2].intercept_[0]]}), c])
            coefs.append(c)
            final[pid] = {"rows": len(tr), "cohorts": tr.cohort.nunique(), "terms": len(names),
                          "dropped": fitted[0].dropped, "warn": fitted[3]}
            t10 = c[c.term != "intercept"].reindex(c[c.term != "intercept"].coef.abs().sort_values(ascending=False).index).head(10)
            top_txt.append(f"\n**{cm.PRODUCTS[pid]}** — обучено на {cm.thn(len(tr))} выдачах, {tr.cohort.nunique()} когорт, "
                           f"{len(names)} дамми; не вошли: {', '.join(fitted[0].dropped) or 'нет'}"
                           f"{'; ' + fitted[3] if fitted[3] else ''}.\n\n"
                           + cm.md_table(t10.assign(coef=t10.coef.map(lambda v: cm.fmt(v, 3)),
                                                    OR=np.exp(t10.coef).map(lambda v: cm.fmt(v, 2)))
                                         [["term", "coef", "OR"]].rename(columns={"term": "признак = категория",
                                                                                   "coef": "коэф.", "OR": "отношение шансов"})))
        coef_df = pd.concat(coefs, ignore_index=True)
        st.save_result(coef_df.round(6), "coefficients", show=0)

        # c по всем когортам dev + holdout (n ≥ 200, bad > 0), выбранный вариант; при < 3 — объединённо Microloan + Consumer
        cres = {}
        for pid in cm.PRODUCTS:
            v = choice[str(pid)]["variant"]
            c, k = cm.shock_c(bt[bt.product_id == pid], f"pred_{v}", f"se_{v}")
            src = "own"
            if k < cm.MIN_COHORTS:
                c, k = cm.shock_c(bt[bt.product_id.isin(cm.LOGIT_PRODUCTS)], f"pred_{v}", f"se_{v}")
                src = "c_pooled"
                if k < cm.MIN_COHORTS:
                    c, k, src = 0.0, 0, "no_shock"
            cres[str(pid)] = {"variant": v, "c": c, "cohorts": k, "src": src}

        # ориентир безубыточности (сценарии, не данные банка)
        be = []
        for pid in cm.PRODUCTS:
            d = df[df.product_id == pid]
            m6 = d[d.matured_mob6 == 1]
            k = m6["ever60_mob6"].sum() / m6["ever60_mob3"].sum() if m6["ever60_mob3"].sum() else float("nan")
            rate = d.loc[d.rate > 0, "rate"].median() / 100
            term = d["term_months"].median()
            for f in FUNDING:
                for lgd in SCEN["mortgage" if pid == 24 else "unsecured"]:
                    margin = (rate - f) * (term / 12) * 0.5
                    be.append({"product": cm.PRODUCTS[pid], "k_mob6_mob3": k, "rate_median": rate, "term_median": term,
                               "funding": f, "lgd": lgd, "margin_term": margin,
                               "breakeven_mob3_pct": 100 * margin / (lgd * k) if k == k and k > 0 else float("nan")})
        be = pd.DataFrame(be)
        st.save_result(be.round(4), "breakeven", show=0)
        st.save_json({"choice": choice, "c": cres, "final": {str(k): v for k, v in final.items()}}, "final")
        st.rows = len(coef_df)
        st.note = "; ".join(f"{cm.PRODUCTS[int(p)]}: c={v['c']:.3f} ({v['src']}, {v['cohorts']})" for p, v in cres.items())

        ctab = "\n".join(f"| {cm.PRODUCTS[int(p)]} | {v['variant']} | {cm.fmt(v['c'], 3)} | {v['src']} | {v['cohorts']} |"
                         for p, v in cres.items())
        bt_tab = be.pivot_table(index=["product", "lgd"], columns="funding", values="breakeven_mob3_pct").reset_index()
        bt_tab.columns = ["продукт", "LGD"] + [f"funding {int(100 * c)}%" for c in bt_tab.columns[2:]]
        for c in bt_tab.columns[2:]:
            bt_tab[c] = bt_tab[c].map(lambda v: "убыточен при любой доле" if v <= 0 else cm.fmt(v, 1) + "%")
        kk = be.groupby("product")[["k_mob6_mob3", "rate_median", "term_median"]].first().reset_index()
        cm.append_model_conclusion(
            f"## M06 — финальные модели\n- Запуск: {st.run_id}, {st.started}\n"
            "- Логистика (выбор M04) обучена на всех созревших когортах ≤ 2026-07. Коэффициенты — "
            "`results/m06_final_fit_coefficients_*.csv`. Топ-10 по модулю (категория против базовой, отброшенной в one-hot):\n"
            + "\n".join(top_txt) + "\n\n"
            "- Как читать: положительный коэффициент — риск выше базовой категории. Сильнее всего на риск влияют регион, "
            "возраст и стаж клиента в банке (`months_since_first_loan`); новые клиенты и клиенты с прошлыми 60+ рискованнее.\n\n"
            "**Шок c для прогноза** (все когорты dev + holdout с n ≥ 200 и bad > 0):\n\n"
            "| Продукт | Вариант | c | Источник | Когорт |\n|---|---|---|---|---|\n" + ctab + "\n\n"
            "**Ориентир безубыточности ever60@MOB3 (раздел 3a) — сценарии, не данные банка.** "
            "Funding rate и LGD неизвестны и взяты условно.\n\n"
            + cm.md_table(kk.assign(k_mob6_mob3=kk.k_mob6_mob3.map(lambda v: cm.fmt(v, 2)),
                                    rate_median=(100 * kk.rate_median).map(lambda v: cm.fmt(v, 1)),
                                    term_median=kk.term_median.map(lambda v: cm.fmt(v, 0)))
                          .rename(columns={"product": "продукт", "k_mob6_mob3": "k = ever60@MOB6 / ever60@MOB3",
                                           "rate_median": "медианная ставка, %", "term_median": "медианный срок, мес."}))
            + "\n\n" + cm.md_table(bt_tab) + "\n"
            "- Ставка Mortgage взята из `pd_train`, а он смещён (S12b). У Carloan 26% ставок равны 0, медиана берётся по ставкам > 0. "
            "Срок Mortgage около 20 лет, поэтому её «маржа за срок» и порог очень большие — для ипотеки грубая формула мало осмысленна.")


if __name__ == "__main__":
    main()
