"""S09 — V2.2: дыры и дубли в ежедневной истории кредита (n_snap против числа снимков календаря)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402

EXP = "(c2.snap_idx - c1.snap_idx + 1)"
BASE = f"""
FROM {config.T_EVENTS} e
JOIN {config.T_CALENDAR} c1 ON c1.v_date = e.first_v
JOIN {config.T_CALENDAR} c2 ON c2.v_date = e.last_v
WHERE e.ld_date >= DATE '{config.COHORT_START}'"""

SQL = f"""
SELECT count(*) AS loans,
       count_if(e.n_snap < {EXP}) AS loans_with_holes,
       count_if(e.n_snap > {EXP}) AS loans_with_dup_rows,
       round(100.0 * count_if(e.n_snap < {EXP}) / count(*), 3) AS holes_pct,
       round(100.0 * count_if(e.n_snap > {EXP}) / count(*), 3) AS dup_pct,
       approx_percentile(CASE WHEN e.n_snap < {EXP} THEN {EXP} - e.n_snap END, 0.5) AS median_missing_snaps
{BASE}"""

SQL_BY_KUR = f"""
SELECT e.kur, count(*) AS loans,
       round(100.0 * count_if(e.n_snap < {EXP}) / count(*), 3) AS holes_pct,
       round(100.0 * count_if(e.n_snap > {EXP}) / count(*), 3) AS dup_pct
{BASE}
GROUP BY e.kur ORDER BY loans DESC"""


def post(st, dfs):
    r = dfs["v22"].iloc[0]
    st.note = f"holes_pct={r['holes_pct']} dup_pct={r['dup_pct']}"


if __name__ == "__main__":
    run_checks(__file__, __doc__, [("v22", SQL), ("by_kur", SQL_BY_KUR)], post=post)
