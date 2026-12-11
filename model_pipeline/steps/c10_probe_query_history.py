"""Часть 7, нагрузка (2026-12-03): что есть в истории запросов Trino. Только чтение.

  py steps/c10_probe_query_history.py --profile warehouse
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import Step, parse_args  # noqa: E402


def main():
    args = parse_args(__doc__)
    with Step(__file__, args) as st:
        print(st.run_query("SHOW CATALOGS", "catalogs").to_string())
        # DESCRIBE запрещён правами (2026-12-03 11:39) — пробуем сразу SELECT стандартных колонок
        q = st.run_query("SELECT min(created) AS oldest, max(created) AS newest, count(*) AS n, "
                         "count_if(\"user\" = current_user) AS mine FROM system.runtime.queries", "range")
        print(q.to_string())
        one = st.run_query("SELECT * FROM system.runtime.queries LIMIT 1", "columns")
        print("columns:", ", ".join(one.columns))
        st.note = f"oldest {q.oldest[0]}, n {q.n[0]}, mine {q.mine[0]}"


if __name__ == "__main__":
    main()
