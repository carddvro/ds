"""Работа с кусками T1 (pd_loan_events_part): создание, учёт загруженных месяцев, загрузка, удаление."""
import config
from sql.queries import T1_COLUMNS, TIP_FL, t1_chunk


def next_month(ym: str) -> str:
    y, m = map(int, ym.split("-"))
    return f"{y + (m == 12):04d}-{(m % 12) + 1:02d}"


def month_range(first: str, last: str):
    ym = first
    while ym <= last:
        yield ym
        ym = next_month(ym)


def tip_filter(trim: bool) -> str:
    return "TRIM(tip_cl_kod) = '08'" if trim else TIP_FL


def ensure_part(st, trim: bool):
    st.run_statement(
        f"CREATE TABLE IF NOT EXISTS {config.T_EVENTS_PART} WITH (format = 'PARQUET') AS "
        f"{t1_chunk('2000-01-01', '2000-01-02', tip_filter(trim))} WITH NO DATA",
        "create part (no data)")


def loaded_months(st) -> dict:
    """Месяц куска = месяц first_v (first_v куска всегда внутри его диапазона)."""
    df = st.run_query(
        f"SELECT format_datetime(CAST(first_v AS timestamp), 'yyyy-MM') AS ym, count(*) AS loans "
        f"FROM {config.T_EVENTS_PART} GROUP BY 1", "loaded months")
    return dict(zip(df["ym"], df["loans"]))


def delete_month(st, ym: str):
    st.run_statement(
        f"DELETE FROM {config.T_EVENTS_PART} WHERE first_v >= DATE '{ym}-01' "
        f"AND first_v < DATE '{next_month(ym)}-01'", f"delete {ym}")


def load_month(st, ym: str, trim: bool, max_minutes=None):
    sql = (f"INSERT INTO {config.T_EVENTS_PART} ({T1_COLUMNS.replace(chr(10), ' ')}) "
           f"{t1_chunk(f'{ym}-01', f'{next_month(ym)}-01', tip_filter(trim))}")
    return st.run_statement(sql, f"T1 {ym}", max_minutes)
