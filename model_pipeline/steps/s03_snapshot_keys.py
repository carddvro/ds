"""S03 — один снимок (V0.3): дубли ключа, нужен ли TRIM, смысл client_id.

Снимок читается один раз; pinfl используется только внутри запроса для подсчёта,
наружу выходят только числа.
"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, parse_args  # noqa: E402


def extra(p):
    p.add_argument("--date", required=True, help="дата снимка YYYY-MM-DD (последний полный)")


def main():
    args = parse_args(__doc__, extra)
    d = dt.date.fromisoformat(args.date)
    lo, hi = d.isoformat(), (d + dt.timedelta(days=1)).isoformat()
    with Step(__file__, args, {"date": args.date}) as st:
        sql = f"""
WITH g AS (
  SELECT branch AS b_raw, ld_id, client_id AS c_raw, pinfl AS p, tip_cl_kod AS tip, count(*) AS cnt
  FROM {config.SOURCE_TABLE}
  WHERE v_date >= TIMESTAMP '{lo} 00:00:00' AND v_date < TIMESTAMP '{hi} 00:00:00'
    AND ld_id <> 0
  GROUP BY branch, ld_id, client_id, pinfl, tip_cl_kod
),
w AS (
  SELECT g.*, TRIM(b_raw) AS b, TRIM(c_raw) AS c,
         TRIM(tip) = '08' AS fl,
         sum(cnt) OVER (PARTITION BY TRIM(b_raw), ld_id) AS key_cnt
  FROM g
),
w2 AS (
  SELECT w.*,
         min(CASE WHEN fl THEN p END) OVER (PARTITION BY c)    AS p_min_c,
         max(CASE WHEN fl THEN p END) OVER (PARTITION BY c)    AS p_max_c,
         min(CASE WHEN fl THEN p END) OVER (PARTITION BY b, c) AS p_min_bc,
         max(CASE WHEN fl THEN p END) OVER (PARTITION BY b, c) AS p_max_bc,
         min(CASE WHEN fl THEN b END) OVER (PARTITION BY c)    AS b_min_c,
         max(CASE WHEN fl THEN b END) OVER (PARTITION BY c)    AS b_max_c,
         min(CASE WHEN fl THEN c END) OVER (PARTITION BY p)    AS c_min_p,
         max(CASE WHEN fl THEN c END) OVER (PARTITION BY p)    AS c_max_p
  FROM w
)
SELECT
  sum(cnt)                                                                   AS rows_cnt,
  count(DISTINCT b || '|' || CAST(ld_id AS varchar))                          AS distinct_loans,
  count(DISTINCT CASE WHEN key_cnt > 1 THEN b || '|' || CAST(ld_id AS varchar) END) AS dup_key_loans,
  sum(CASE WHEN key_cnt > 1 THEN cnt ELSE 0 END)                             AS dup_key_rows,
  sum(CASE WHEN length(CAST(tip AS varchar)) <> length(TRIM(CAST(tip AS varchar))) THEN cnt ELSE 0 END) AS tip_needs_trim,
  sum(CASE WHEN fl THEN cnt ELSE 0 END)                                      AS fl_rows,
  count(DISTINCT CASE WHEN fl THEN c END)                                    AS fl_clients,
  sum(CASE WHEN fl AND p IS NULL THEN cnt ELSE 0 END)                        AS fl_pinfl_null_rows,
  count(DISTINCT CASE WHEN fl AND p_min_c <> p_max_c THEN c END)             AS client_to_many_persons,
  count(DISTINCT CASE WHEN fl AND p_min_bc <> p_max_bc THEN b || '|' || c END) AS client_to_many_persons_in_branch,
  count(DISTINCT CASE WHEN fl AND b_min_c <> b_max_c THEN c END)             AS client_in_many_branches,
  count(DISTINCT CASE WHEN fl AND p IS NOT NULL AND c_min_p <> c_max_p THEN p END) AS person_to_many_clients
FROM w2
"""
        df = st.run_query(sql, "v0.3")
        st.save_result(df.T.reset_index().rename(columns={"index": "metric", 0: "value"}), "keys")
        tip = st.run_query(f"""
SELECT to_hex(to_utf8(CAST(tip_cl_kod AS varchar))) AS tip_hex, CAST(tip_cl_kod AS varchar) AS tip, count(*) AS rows_cnt
FROM {config.SOURCE_TABLE}
WHERE v_date >= TIMESTAMP '{lo} 00:00:00' AND v_date < TIMESTAMP '{hi} 00:00:00' AND ld_id <> 0
GROUP BY tip_cl_kod ORDER BY 3 DESC""", "tip values")
        st.save_result(tip, "tip_values")
        st.note = "; ".join(f"{k}={v}" for k, v in df.iloc[0].items())


if __name__ == "__main__":
    main()
