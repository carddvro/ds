"""V01 — фиксация версии 1 модели (решение пользователя 2026-11-30).

1) pd_forecast: для Mortgage светофор = «неопределённо», флаг interval_flag = «интервал шире ±100% прогноза»
   (правило cm.apply_wide_rule: 1,96·SE_adj > прогноз); прогноз, интервал и P(D > th) не меняются. Остальные
   продукты и итог не трогаются (правило для них — в M07 со следующего запуска); здесь только отчёт, кого бы оно задело.
2) Копии в project: pd_forecast_model_v1, pd_backtest_model_v1, pd_train_model_v1. Если копия версии 1 уже есть —
   стоп, ничего не меняется (версия не перезаписывается).
3) versions/v1/: код (model, steps, sql, config.py, common.py, run_*.sh) и файлы выбора/коэффициентов из results/
   (только агрегаты), MANIFEST.md с SHA-256.
4) CONCLUSIONS_model.md: итог версии 1 — точность на holdout по продуктам, неустойчивость выбора у Mortgage.
"""
import hashlib
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

S = cm.config.PROJECT
PID = 24
SNAP = {cm.T_FORECAST: f"{cm.T_FORECAST}_model_v1", cm.T_BACKTEST: f"{cm.T_BACKTEST}_model_v1",
        f"{S}.pd_train": f"{S}.pd_train_model_v1"}
VDIR = cm.ROOT / "versions" / "v1"
RESULT_FILES = ["m01_cohort_base_cohorts_*.csv", "m04_choose_metrics_*.csv", "m05_holdout_metrics_*.csv",
                "m06_final_fit_final_*.json", "m06_final_fit_coefficients_*.csv", "p01_mortgage_choice_*.json",
                "p01_mortgage_metrics_*.csv", "p02_shock_c_choice_*.json", "p02_shock_c_coverage_*.csv",
                "r05_ipo_backtest_choice_*.json", "r05_ipo_backtest_metrics_*.csv", "r06_ipo_forecast_final_*.json",
                "r06_ipo_forecast_coefficients_*.csv"]
VARIANT_RU = {"raw": "логистика без сдвига", "a3": "логистика, a по 3", "a6": "логистика, a по 6",
              "b0_3": "по когортам, 3", "b0_6": "по когортам, 6"}


def exists(st, table):
    name = table.split(".")[-1]
    return int(st.run_query("SELECT count(*) FROM project.information_schema.tables "
                            f"WHERE table_schema = 'project' AND table_name = '{name}'", f"exists {name}").iloc[0, 0]) > 0


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    import pandas as pd
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {"version": "v1"}) as st:
        done = [t for t in SNAP.values() if exists(st, t)]
        if done:
            raise cm.StepError(f"версия 1 уже зафиксирована ({', '.join(done)}) — не перезаписываю")

        if VDIR.exists():
            raise cm.StepError(f"{VDIR} уже есть — не перезаписываю")
        # точность на holdout по продуктам
        m05 = pd.read_csv(cm.latest_result("m05_holdout_metrics_*.csv"))
        cov = pd.read_csv(cm.latest_result("p02_shock_c_coverage_*.csv"))
        cov = cov[(cov.split == "holdout") & (cov.variant == "c_p90")].set_index("product")
        r05 = pd.read_csv(cm.latest_result("r05_ipo_backtest_metrics_*.csv"))
        r05h = r05[r05.split == "holdout"].set_index("variant")
        r05d = r05[r05.split == "dev"].set_index("variant")

        def cv(prod):
            return f"{int(cov.loc[prod, 'covered'])} из {int(cov.loc[prod, 'cohorts'])}" if prod in cov.index else "—"

        acc = []
        for prod, s in [("Microloan", "все когорты"), ("Consumer", "все когорты")]:
            r = m05[(m05["product"] == prod) & (m05["set"] == s)].iloc[0]
            acc.append([prod, "логистика + Ф14, a по 3", int(r.cohorts), cm.fmt(r.mae_pp), cm.fmt(r.bias_pp),
                        cm.fmt(r.mae_b0_pp), cv(prod), cm.fmt(cov.loc[prod, "width_pp"]), cm.fmt(r.gini, 3)])
        ra, rb = r05h.loc["a3"], r05h.loc["b0_3"]
        acc.append(["Mortgage", "логистика + Ф14, a по 3 (часть 4)", int(ra.cohorts), cm.fmt(ra.mae_pp), cm.fmt(ra.bias_pp),
                    cm.fmt(rb.mae_pp), f"{int(ra.covered)} из {int(ra.cov_cohorts)}", cm.fmt(ra.width_pp), cm.fmt(ra.gini, 3)])
        acc.append(["Carloan", "по когортам, b0_6", 0, "—", "—", "—", "—", "—", "—"])
        acc = pd.DataFrame(acc, columns=["продукт", "модель v1", "когорт", "MAE, п.п.", "смещение, п.п.",
                                         "MAE B0, п.п.", "покрытие 95% (c_p90)", "ширина, п.п.", "Gini"])
        ch = m05[(m05["product"] == "Consumer") & (m05["set"] == "без 2026-07")].iloc[0]

        # неустойчивость выбора Mortgage: dev против holdout
        var = [v for v in VARIANT_RU if v in r05d.index and v in r05h.index]
        rk = pd.DataFrame({"вариант": [VARIANT_RU[v] for v in var], "dev": [r05d.loc[v, "mae_pp"] for v in var],
                           "holdout": [r05h.loc[v, "mae_pp"] for v in var]})
        rk["место dev"] = rk.dev.rank().astype(int)
        rk["место holdout"] = rk.holdout.rank().astype(int)
        rho = float(rk["место dev"].corr(rk["место holdout"]))
        rk_show = rk.assign(dev=rk.dev.map(cm.fmt), holdout=rk.holdout.map(cm.fmt)).rename(
            columns={"dev": "MAE dev, п.п.", "holdout": "MAE holdout, п.п."})
        p01 = pd.read_csv(cm.latest_result("p01_mortgage_metrics_*.csv"))
        p01h = p01[p01.split == "holdout"].set_index("variant").mae_pp
        best_h = rk.loc[rk.holdout.idxmin()]

        # 1) правило широкого интервала для Mortgage
        fc = st.run_query(f"SELECT * FROM {cm.T_FORECAST}", "forecast")
        ty = st.run_query("SELECT column_name, data_type FROM project.information_schema.columns WHERE table_schema = "
                          "'project' AND table_name = 'pd_forecast' ORDER BY ordinal_position", "forecast types")
        types = dict(zip(ty.column_name, ty.data_type))
        if "interval_flag" not in fc.columns:
            fc["interval_flag"] = ""
            types["interval_flag"] = "varchar"
        fc["interval_flag"] = fc["interval_flag"].fillna("")
        before = fc.copy()
        would = []
        for i, r in fc.iterrows():
            light, flag = cm.apply_wide_rule(r.light, float(r.pred), float(r.se_adj))
            if int(r.product_id) == PID:
                fc.loc[i, ["light", "interval_flag"]] = [light, flag]
            elif flag:
                would.append(f"{r['product']} {r.cohort} ({r.light}{' → ' + light if light != r.light else ''})")
        cm.write_table(st, cm.T_FORECAST, fc, types)
        after = st.run_query(f"SELECT * FROM {cm.T_FORECAST}", "forecast after")
        key = ["product_id", "cohort"]
        m = before.merge(after, on=key, suffixes=("_b", "_a"))
        keep = [c for c in before.columns if c not in key + ["light", "interval_flag"]]
        num = [c for c in keep if pd.api.types.is_numeric_dtype(before[c]) and not pd.api.types.is_bool_dtype(before[c])]
        bad = [c for c in keep if c in num and ((m[c + "_b"] - m[c + "_a"]).abs().fillna(0) > 1e-12).any()
               or c not in num and (m[c + "_b"].astype(str) != m[c + "_a"].astype(str)).any()]
        oth_light = (m.product_id != PID) & (m.light_b != m.light_a)
        if len(m) != len(before) or len(after) != len(before) or bad or oth_light.any():
            raise cm.StepError(f"pd_forecast после правки: строк {len(after)} из {len(before)}, изменились поля {bad}, "
                               f"светофор не-Mortgage изменился в {int(oth_light.sum())} строках")
        ipo = m[m.product_id == PID].sort_values("cohort")

        # 2) копии версии 1 в project
        counts = {}
        for src, dst in SNAP.items():
            st.run_statement(f"CREATE TABLE {dst} WITH (format = 'PARQUET') AS SELECT * FROM {src}", f"snapshot {dst}")
            n_src = int(st.run_query(f"SELECT count(*) FROM {src}", "n src").iloc[0, 0])
            n_dst = int(st.run_query(f"SELECT count(*) FROM {dst}", "n dst").iloc[0, 0])
            if n_src != n_dst:
                raise cm.StepError(f"копия {dst}: {n_dst} строк ≠ {n_src}")
            counts[dst] = n_dst

        # 3) код и файлы выбора
        files = []
        for pat in ["model/*.py", "steps/*.py", "sql/*.py", "config.py", "common.py", "run_*.sh"]:
            for p in sorted(cm.ROOT.glob(pat)):
                dst = VDIR / "code" / p.relative_to(cm.ROOT)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
                files.append(dst)
        for pat in RESULT_FILES:
            p = cm.latest_result(pat)
            dst = VDIR / "results" / p.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            files.append(dst)

        # MANIFEST
        lines = ["# Версия 1 модели NPL — состав", "", f"Зафиксирована: {st.started}, запуск `{st.run_id}`.", "",
                 "## Таблицы project", "", "| таблица | строк |", "|---|---|"]
        lines += [f"| `{t}` | {cm.thn(n)} |" for t, n in counts.items()]
        lines += ["", "Данные по кредитам лежат только в `pd_train_model_v1` (project); в этой папке — код и агрегаты.",
                  "", "## Файлы (SHA-256)", "", "| файл | sha256 |", "|---|---|"]
        lines += [f"| `{p.relative_to(VDIR).as_posix()}` | `{sha(p)}` |" for p in files]
        (VDIR / "MANIFEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

        st.rows = len(files)
        st.note = (f"mortgage_uncertain={int((ipo.light_a == cm.UNCERTAIN).sum())}/{len(ipo)}; "
                   f"would_flag_others={len(would)}; snapshots={','.join(f'{k.split('.')[-1]}={v}' for k, v in counts.items())}; "
                   f"files={len(files)}; rho_ipo={rho:.2f}")

        ipo_tab = pd.DataFrame({"когорта": ipo.cohort, "прогноз, %": (100 * ipo.pred_b).map(cm.fmt),
                                "95% интервал, %": [f"{cm.fmt(100 * a)}–{cm.fmt(100 * b)}" for a, b in zip(ipo.lo_b, ipo.hi_b)],
                                "полуширина / прогноз": (1.96 * ipo.se_adj_b / ipo.pred_b).map(lambda x: cm.fmt(x, 2)),
                                "светофор": [f"{a} → {b}" for a, b in zip(ipo.light_b, ipo.light_a)]})
        cm.append_model_conclusion(
            f"# Версия 1 модели (зафиксирована {st.started[:10]})\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Копии в project: " + ", ".join(f"`{k}` ({cm.thn(v)} строк)" for k, v in counts.items())
            + f". Код и файлы выбора — `versions/v1/` (состав и SHA-256 — `versions/v1/MANIFEST.md`). "
              "Конфигурация — «Часть 4», раздел 4.\n\n"
            "## 1. Точность на отложенных когортах (holdout 2026-02…07, когорты с n ≥ 200)\n\n"
            + cm.md_table(acc)
            + f"\n\n- Consumer без когорты 2026-07: MAE {cm.fmt(ch.mae_pp)} п.п., смещение {cm.fmt(ch.bias_pp)} п.п. "
              "Смещение > 0 — модель завышает долю плохих.\n"
              "- Carloan: на holdout нет когорт с n ≥ 200, точность не оценена.\n\n"
            "## 2. Mortgage: выбор неустойчив\n\n" + cm.md_table(rk_show)
            + f"\n\n- Порядок вариантов на dev и на holdout почти обратный (ранговая корреляция {cm.fmt(rho, 2)}): "
              f"выбранная на dev `a3` — худшая на holdout ({cm.fmt(r05h.loc['a3', 'mae_pp'])} п.п.), лучшая на holdout — "
              f"{best_h['вариант']} ({cm.fmt(best_h.holdout)} п.п.). В части 3 было так же: на dev выбран b0_3 "
              f"(holdout {cm.fmt(p01h['b0_3'])} п.п.), а лучшим на holdout оказался b0_6 ({cm.fmt(p01h['b0_6'])} п.п.).\n"
              f"- Разброс MAE между вариантами на dev — {cm.fmt(rk.dev.max() - rk.dev.min())} п.п. на 8 когортах. "
              "Это меньше ошибки одной когорты, так что выбор между вариантами определяет шум, а не качество.\n"
              "- В версии 1 Mortgage остаётся на `a3` (выбор по правилам, только по dev). Прогнозы Mortgage использовать "
              "как ориентир уровня, а не как сигнал.\n\n"
            "## 3. Светофор при широком интервале\n\n"
            f"- Новое правило: если 95% интервал шире ±100% прогноза (1,96·SE_adj > прогноз), светофор = «{cm.UNCERTAIN}», "
            f"флаг `interval_flag` = «{cm.WIDE_FLAG}»; прогноз и интервал остаются. «мало данных» главнее. Правило "
            "включено в M07 для всех продуктов и итога со следующего запуска.\n"
            "- Применено сейчас к Mortgage в `pd_forecast`:\n\n" + cm.md_table(ipo_tab) + "\n\n"
            + ("- Остальные строки `pd_forecast` сейчас не менялись. При следующем запуске M07 правило затронет: "
               + "; ".join(would) + ".\n" if would else "- У других продуктов интервалы не шире ±100% прогноза — правило их не затронет.\n"))


if __name__ == "__main__":
    main()
