"""M01 — таблица когорт продукт × когорта: n, bad, доля ever60@MOB3, ever30; Mortgage из T1 (все ипотеки kur 11).

Метки: split = dev (≤ 2026-01) / holdout (2026-02…07) / forecast (2026-08…11, не созрели); small = n < 200.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402


def split_of(p):
    if p <= cm.DEV_LAST:
        return "dev"
    if p in cm.HOLDOUT:
        return "holdout"
    return "forecast"


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        df = cm.load_train(st)
        g = (df.groupby(["product_id", "cohort"])
               .agg(n=("ever60_mob3", "size"), bad=("ever60_mob3", "sum"), bad30=("ever30_mob3", "sum"),
                    matured=("matured_mob3", "max")).reset_index())
        g = g[g["product_id"] != 24]
        ip = cm.mortgage_cohorts(st)
        ip = pd.DataFrame({"product_id": 24, "cohort": pd.to_datetime(ip["cohort_month"]).dt.to_period("M"),
                           "n": ip["n"].astype(int), "bad": ip["bad"].astype(int), "bad30": float("nan"),
                           "matured": ip["matured"].astype(int)})
        g = pd.concat([g, ip], ignore_index=True)
        g["product"] = g["product_id"].map(cm.PRODUCTS)
        g["fact"] = g["bad"] / g["n"]
        g["ever30"] = g["bad30"] / g["n"]
        g["small"] = g["n"] < cm.SMALL_N
        g["split"] = g["cohort"].map(split_of)
        g.loc[g["matured"] == 0, "fact"] = float("nan")
        g.loc[g["matured"] == 0, "ever30"] = float("nan")
        g = g.sort_values(["product_id", "cohort"])
        out = g[["product_id", "product", "cohort", "split", "n", "bad", "fact", "ever30", "matured", "small"]].copy()
        out["cohort"] = out["cohort"].astype(str)
        st.save_result(out, "cohorts", show=0)
        st.rows = len(out)

        lines = []
        for pid, name in cm.PRODUCTS.items():
            s = out[out["product_id"] == pid]
            m = s[s["matured"] == 1]
            small = s[s["small"]]["cohort"].tolist()
            lines.append(f"| {name} | {len(s)} | {len(m)} | {len(m[m.split == 'dev'])} | {len(m[m.split == 'holdout'])} | "
                         f"{cm.thn(s['n'].sum())} | {cm.fmt(100 * m['bad'].sum() / m['n'].sum())} | "
                         + (", ".join(small) if small else "нет") + " |")
        chak = out[(out.product_id == 4) & (out.cohort == "2026-07")].iloc[0]
        ip_tr = df[df.product_id == 24]
        cm.append_model_conclusion(
            f"## M01 — таблица когорт\n- Запуск: {st.run_id}, {st.started}\n"
            "- Mortgage — из T1 (`pd_loan_events`, kur 11, выдача ≥ 2025-01-01), то есть все ипотеки без смещения T2. "
            f"В T1 ипотек {cm.thn(ip['n'].sum())}, в `pd_train` — {cm.thn(len(ip_tr))}.\n"
            f"- Результат: `results/m01_cohort_base_cohorts_*.csv`.\n\n"
            "| Продукт | Когорт | Созревших | dev | holdout | Выдач | ever60@MOB3 созревших, % | Маленькие (n < 200) |\n"
            "|---|---|---|---|---|---|---|---|\n" + "\n".join(lines) + "\n"
            f"- Consumer 2026-07: n = {int(chak.n)}, ever60 {cm.fmt(100 * chak.fact)}%, ever30 {cm.fmt(100 * chak.ever30)}%. "
            "Это аномально низкий ever60 при обычном ever30 — по ранбуку когорта не исключается и в M05 показывается отдельно.\n"
            "- Маленькие когорты в метрики, c и светофор не идут; прогноз для них помечается «мало данных».")


if __name__ == "__main__":
    main()
