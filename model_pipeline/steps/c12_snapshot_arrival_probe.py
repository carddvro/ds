"""Часть 7, время прихода снимка (2026-12-03): какие колонки источника похожи на время загрузки. Только чтение.

  py steps/c12_snapshot_arrival_probe.py --profile warehouse
Печатаются только имена и типы колонок с датой/временем, число строк по v_date и календарь (личные поля не выбираются).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, parse_args  # noqa: E402


def main():
    args = parse_args(__doc__)
    cat, sch, tab = config.SOURCE_TABLE.split(".")
    with Step(__file__, args) as st:
        df = st.run_query(f"SELECT column_name, data_type FROM {cat}.information_schema.columns "
                          f"WHERE table_schema = '{sch}' AND table_name = '{tab}' "
                          "AND (data_type LIKE 'timestamp%' OR data_type = 'date') ORDER BY ordinal_position", "columns")
        print(df.to_string())
        # v_date — timestamp: есть ли в нём время суток и есть ли уже снимок за сегодня (агрегаты, без строк кредитов)
        v = st.run_query(f"SELECT v_date, count(*) AS n FROM {config.SOURCE_TABLE} "
                         "WHERE v_date >= TIMESTAMP '2026-11-25 00:00:00' GROUP BY v_date ORDER BY v_date", "v_date values")
        print(v.to_string())
        cal = st.run_query(f"SELECT v_date, rows_cnt, missing_days_before FROM {config.T_CALENDAR} "
                           "WHERE v_date >= DATE '2026-11-01' ORDER BY v_date", "calendar")
        print(cal.to_string())
        st.rows = len(df)


if __name__ == "__main__":
    main()
