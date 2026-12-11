"""M00 — окружение: пакеты (scikit-learn, scipy ставятся при отсутствии — разрешено ранбуком) и объём pd_train."""
import importlib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def ensure_packages():
    out = {}
    for mod, pkg in [("sklearn", "scikit-learn"), ("scipy", "scipy")]:
        try:
            importlib.import_module(mod)
        except ImportError:
            subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", pkg],
                           check=True, capture_output=True)
            out[pkg] = "установлен"
    return out


def main():
    installed = ensure_packages()
    import common_model as cm
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        vers = {m: importlib.import_module(m).__version__ for m in ["sklearn", "scipy", "pandas", "numpy", "matplotlib"]}
        df = cm.load_train(st)
        g = (df.groupby("product_id")
               .agg(rows=("cohort", "size"), cohorts=("cohort", "nunique"), matured=("matured_mob3", "sum"),
                    first=("cohort", "min"), last=("cohort", "max")).reset_index())
        g["product"] = g["product_id"].map(cm.PRODUCTS)
        g["matured_pct"] = (100 * g["matured"] / g["rows"]).round(1)
        st.save_result(g, "volume")
        st.rows = len(df)
        st.note = f"rows={len(df)}; installed={installed}; " + "; ".join(f"{k}={v}" for k, v in vers.items())
        cm.append_model_conclusion(
            "# Выводы по моделированию NPL (ранбук, часть 2)\n\n"
            f"## M00 — окружение\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Пакеты: " + ", ".join(f"{k} {v}" for k, v in vers.items())
            + (f"; поставлены по разрешению ранбука: {', '.join(installed)}" if installed else "") + "\n"
            f"- `pd_train` прочитана в память: {cm.thn(len(df))} строк, на диск не сохранялась.\n\n"
            + cm.md_table(g[["product", "rows", "cohorts", "matured", "matured_pct", "first", "last"]]) + "\n"
            "- Критерий: пакеты есть, данные читаются → ВЫПОЛНЕН")


if __name__ == "__main__":
    main()
