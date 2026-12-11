"""P00 — резервные копии: pd_forecast → pd_forecast_v1, pd_backtest → pd_backtest_v1 (CTAS), сверка числа строк."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_model as cm  # noqa: E402

PAIRS = [(cm.T_FORECAST, cm.T_FORECAST + "_v1"), (cm.T_BACKTEST, cm.T_BACKTEST + "_v1")]


def main():
    args = cm.parse_args(__doc__)
    with cm.Step(__file__, args, {}) as st:
        lines = []
        for src, dst in PAIRS:
            name = dst.split(".")[-1]
            ex = st.run_query("SELECT count(*) AS n FROM project.information_schema.tables "
                              f"WHERE table_schema = 'project' AND table_name = '{name}'", "exists")
            if int(ex.iloc[0, 0]):
                raise cm.StepError(f"{dst} уже есть — копия не перезаписывается")
            st.run_statement(f"CREATE TABLE {dst} WITH (format = 'PARQUET') AS SELECT * FROM {src}", f"copy {src}")
            n_src = int(st.run_query(f"SELECT count(*) FROM {src}", "src").iloc[0, 0])
            n_dst = int(st.run_query(f"SELECT count(*) FROM {dst}", "dst").iloc[0, 0])
            if n_src != n_dst:
                raise cm.StepError(f"{dst}: {n_dst} строк против {n_src}")
            lines.append(f"`{src}` → `{dst}`: {n_src} = {n_dst} строк")
        st.note = "; ".join(lines)
        cm.append_model_conclusion(
            "\n---\n\n# Часть 3 — доработка интервалов и Mortgage (рабочие разделы)\n\n"
            f"## P00 — резервные копии\n- Запуск: {st.run_id}, {st.started}\n- " + "\n- ".join(lines)
            + "\n- Критерий: число строк совпадает → ВЫПОЛНЕН. Копии `_v1` не удаляются.")


if __name__ == "__main__":
    main()
