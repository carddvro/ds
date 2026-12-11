"""Куски быстрого T1: pd_t1_summary_part (A) и pd_t1_episodes_part (B)."""
import datetime as dt

from sql.queries_fast import T_EPISODES_PART, T_SUMMARY_PART, t1fast_a, t1fast_b


def ensure_parts(st):
    st.run_statement(f"CREATE TABLE IF NOT EXISTS {T_SUMMARY_PART} WITH (format = 'PARQUET') AS "
                     f"{t1fast_a('2000-01-01', '2000-01-02')} WITH NO DATA", "create A part")
    st.run_statement(f"CREATE TABLE IF NOT EXISTS {T_EPISODES_PART} WITH (format = 'PARQUET') AS "
                     f"{t1fast_b('2000-01-01', '2000-01-02')} WITH NO DATA", "create B part")


def rows_in_chunk(st, table: str, col: str, lo: str, hi: str) -> int:
    df = st.run_query(f"SELECT count(*) AS n FROM {table} WHERE {col} >= TIMESTAMP '{lo} 00:00:00' "
                      f"AND {col} < TIMESTAMP '{hi} 00:00:00'", f"check {table.split('.')[-1]} {lo}")
    return int(df.iloc[0, 0])


def load_chunk(st, lo: str, hi: str, max_minutes=None):
    """Кусок [lo, hi) в A и B. Уже записанная часть не повторяется (иначе задвоится n_snap).
    INSERT в Trino пишется целиком в конце, поэтому упавший кусок строк не оставляет."""
    out = {}
    for name, table, col, sql in (("A", T_SUMMARY_PART, "first_v", t1fast_a(lo, hi)),
                                  ("B", T_EPISODES_PART, "ep_first_v", t1fast_b(lo, hi))):
        have = rows_in_chunk(st, table, col, lo, hi)
        if have:
            print(f"  {name} {lo}..{hi}: уже есть {have} строк, пропуск", flush=True)
            out[name] = {"rows": have, "seconds": 0, "skipped": True}
            continue
        n, sec = st.run_statement(f"INSERT INTO {table} {sql}", f"{name} {lo}..{hi}", max_minutes)
        out[name] = {"rows": n, "seconds": sec, "skipped": False}
    return out


def add_months(d: dt.date, k: int) -> dt.date:
    m = d.month - 1 + k
    return dt.date(d.year + m // 12, m % 12 + 1, 1)


def chunks(first: str, last: str, months_per_chunk: int):
    """Куски по months_per_chunk месяцев: от 1-го числа first (YYYY-MM) до конца last (YYYY-MM)."""
    lo = dt.date.fromisoformat(first + "-01")
    end = add_months(dt.date.fromisoformat(last + "-01"), 1)
    while lo < end:
        hi = min(add_months(lo, months_per_chunk), end)
        yield lo.isoformat(), hi.isoformat()
        lo = hi
