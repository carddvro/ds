"""S08 — V2.1: неизменность ld_date/client/kur/суммы и странная просрочка (pd_loan_events)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import run_checks  # noqa: E402

SQL = f"""
SELECT count(*) AS loans,
       count_if(ld_date <> ld_date_max)           AS ld_date_changed,
       count_if(client_id <> client_id_max)       AS client_changed,
       count_if(kur <> kur_max)                   AS kur_changed,
       count_if(amt_max > amt_min * 1.01)         AS amount_changed,
       count_if(qa_delay_future > 0)              AS delay_in_future,
       count_if(qa_delay_before_issue > 0)        AS delay_before_issue,
       round(100.0 * count_if(ld_date = ld_date_max AND client_id = client_id_max AND kur = kur_max)
             / count(*), 3)                       AS stable_pct
FROM {config.T_EVENTS}
WHERE ld_date >= DATE '{config.COHORT_START}'"""


def post(st, dfs):
    r = dfs["v21"].iloc[0]
    st.note = f"stable_pct={r['stable_pct']} (порог {config.THRESHOLDS['stable_pct']})"


if __name__ == "__main__":
    run_checks(__file__, __doc__, [("v21", SQL)], post=post)
