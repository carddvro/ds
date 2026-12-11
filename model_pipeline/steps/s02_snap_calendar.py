"""S02 — календарь снимков (V0.2): границы, тест одного месяца, загрузка, пропуски.

Стадии (--stage):
  bounds  — min/max(v_date) и число строк источника (агрегат уходит в Oracle);
  month   — загрузить в pd_snap_counts один или несколько месяцев (--months 2025-03,2025-04 | all);
  full    — загрузить всю историю одним запросом (если оценка ≤ 30 мин);
  build   — собрать pd_snap_calendar из pd_snap_counts и отчёт по пропускам/провалам.
GROUP BY идёт по исходной колонке v_date, чтобы агрегат выполнялся в Oracle.
"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, parse_args  # noqa: E402

COUNTS = f"{config.PROJECT}.pd_snap_counts"


def extra(p):
    p.add_argument("--stage", required=True, choices=["bounds", "month", "full", "build"])
    p.add_argument("--months", default="", help="YYYY-MM[,YYYY-MM...] или all (для --stage month)")
    p.add_argument("--first", default="", help="первый месяц истории YYYY-MM (для month all / full)")
    p.add_argument("--last", default="", help="последний месяц YYYY-MM (для month all / full)")
    p.add_argument("--max-minutes", type=float, default=config.MAX_QUERY_MINUTES)


def month_range(first: str, last: str):
    y, m = map(int, first.split("-"))
    ly, lm = map(int, last.split("-"))
    while (y, m) <= (ly, lm):
        yield f"{y:04d}-{m:02d}"
        m += 1
        if m == 13:
            y, m = y + 1, 1


def next_month(ym: str) -> str:
    y, m = map(int, ym.split("-"))
    return f"{y + (m == 12):04d}-{(m % 12) + 1:02d}"


def ensure_counts(st):
    st.run_statement(
        f"CREATE TABLE IF NOT EXISTS {COUNTS} (v_date date, rows_cnt bigint) WITH (format = 'PARQUET')",
        "create counts")


def loaded_months(st):
    df = st.run_query(f"SELECT DISTINCT format_datetime(CAST(v_date AS timestamp), 'yyyy-MM') AS ym "
                      f"FROM {COUNTS}", "loaded")
    return set(df["ym"])


def insert_range(st, lo: str, hi: str, max_minutes):
    sql = f"""
INSERT INTO {COUNTS}
SELECT CAST(v_date AS date), rows_cnt FROM (
  SELECT v_date, count(*) AS rows_cnt
  FROM {config.SOURCE_TABLE}
  WHERE v_date >= TIMESTAMP '{lo} 00:00:00' AND v_date < TIMESTAMP '{hi} 00:00:00'
  GROUP BY v_date
)"""
    return st.run_statement(sql, f"counts {lo}..{hi}", max_minutes)


def main():
    args = parse_args(__doc__, extra)
    with Step(__file__, args, {"stage": args.stage, "months": args.months,
                               "first": args.first, "last": args.last}) as st:
        if args.stage == "bounds":
            df = st.run_query(f"SELECT min(v_date) AS min_v, max(v_date) AS max_v, count(*) AS rows_total "
                              f"FROM {config.SOURCE_TABLE}", "bounds", args.max_minutes)
            st.save_result(df, "bounds")
            st.note = f"bounds {df.iloc[0, 0]}..{df.iloc[0, 1]} in {st.last_seconds}s"

        elif args.stage == "month":
            ensure_counts(st)
            done = loaded_months(st)
            if args.months == "all":
                months = list(month_range(args.first, args.last))
            else:
                months = [m for m in args.months.split(",") if m]
            timings = []
            for ym in months:
                if ym in done:
                    print(f"  {ym}: уже загружен, пропуск")
                    continue
                n, sec = insert_range(st, f"{ym}-01", f"{next_month(ym)}-01", args.max_minutes)
                timings.append({"month": ym, "rows_inserted": n, "seconds": sec})
                print(f"  {ym}: {n} дней, {sec} с", flush=True)
            if timings:
                import pandas as pd
                st.save_result(pd.DataFrame(timings), "timings")
            st.note = f"months={len(timings)}"

        elif args.stage == "full":
            ensure_counts(st)
            st.run_statement(f"DELETE FROM {COUNTS}", "clear counts")
            n, sec = insert_range(st, f"{args.first}-01", f"{next_month(args.last)}-01", args.max_minutes)
            st.note = f"full insert {n} days {sec}s"

        elif args.stage == "build":
            st.run_statement(f"DROP TABLE IF EXISTS {config.T_CALENDAR}", "drop calendar")
            st.run_statement(f"""
CREATE TABLE {config.T_CALENDAR} WITH (format = 'PARQUET') AS
SELECT v_date, rows_cnt,
       row_number() OVER (ORDER BY v_date) AS snap_idx,
       date_diff('day', lag(v_date) OVER (ORDER BY v_date), v_date) - 1 AS missing_days_before
FROM (SELECT v_date, sum(rows_cnt) AS rows_cnt, count(*) AS dup_parts FROM {COUNTS} GROUP BY v_date)
""", "create calendar")
            summary = st.run_query(f"""
SELECT min(v_date) AS first_snap, max(v_date) AS last_snap, count(*) AS snaps,
       date_diff('day', min(v_date), max(v_date)) + 1 AS calendar_days,
       sum(missing_days_before) AS missing_days_total,
       max(missing_days_before) AS max_gap,
       count_if(missing_days_before > 0) AS gaps,
       min(rows_cnt) AS min_rows, approx_percentile(rows_cnt, 0.5) AS med_rows, max(rows_cnt) AS max_rows
FROM {config.T_CALENDAR}""", "summary")
            st.save_result(summary, "summary")
            issues = st.run_query(f"""
SELECT c.v_date, c.rows_cnt, c.missing_days_before,
       round(CAST(c.rows_cnt AS double) / m.med_rows, 3) AS rows_vs_month_median
FROM {config.T_CALENDAR} c
JOIN (SELECT date_trunc('month', v_date) AS mon, approx_percentile(rows_cnt, 0.5) AS med_rows
      FROM {config.T_CALENDAR} GROUP BY 1) m ON m.mon = date_trunc('month', c.v_date)
WHERE c.missing_days_before > 0 OR c.rows_cnt < 0.8 * m.med_rows
ORDER BY c.v_date""", "issues")
            st.save_result(issues, "issues", show=80)
            monthly = st.run_query(f"""
SELECT CAST(date_trunc('month', v_date) AS date) AS mon, count(*) AS snaps,
       min(rows_cnt) AS min_rows, approx_percentile(rows_cnt, 0.5) AS med_rows, max(rows_cnt) AS max_rows
FROM {config.T_CALENDAR} GROUP BY 1 ORDER BY 1""", "monthly")
            st.save_result(monthly, "monthly", show=80)
            st.note = f"snaps={summary.iloc[0]['snaps']} issues={len(issues)}"


if __name__ == "__main__":
    main()
