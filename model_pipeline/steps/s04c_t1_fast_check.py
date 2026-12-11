"""S04c — сверка быстрого T1 (A+B → склейка) со старым T1 на одном месяце (шаг 4 pd_t1_fast.sql).

Старый T1 за месяц лежит в pd_loan_events_part (S04), быстрый — в pd_t1_summary_part/pd_t1_episodes_part
(S04b). Скрипт склеивает быстрый вариант только за этот месяц в pd_loan_events_fast_check и сравнивает.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
import t1_chunks as tc  # noqa: E402
from common import Step, parse_args  # noqa: E402
from sql.queries_fast import T_EPISODES_PART, T_SUMMARY_PART, t1fast_merge  # noqa: E402

CHECK = f"{config.PROJECT}.pd_loan_events_fast_check"
OLD = config.T_EVENTS_PART


def extra(p):
    p.add_argument("--month", required=True, help="месяц сверки YYYY-MM")


def main():
    args = parse_args(__doc__, extra)
    ym = args.month
    lo, hi = f"{ym}-01", f"{tc.next_month(ym)}-01"
    with Step(__file__, args, {"month": ym}) as st:
        st.run_statement(f"DROP TABLE IF EXISTS {CHECK}", "drop check")
        st.run_statement(t1fast_merge(
            summary=f"(SELECT * FROM {T_SUMMARY_PART} WHERE first_v >= TIMESTAMP '{lo} 00:00:00' "
                    f"AND first_v < TIMESTAMP '{hi} 00:00:00')",
            episodes=f"(SELECT * FROM {T_EPISODES_PART} WHERE ep_first_v >= TIMESTAMP '{lo} 00:00:00' "
                     f"AND ep_first_v < TIMESTAMP '{hi} 00:00:00')",
            target=CHECK), "merge fast check")
        df = st.run_query(f"""
SELECT count(*)                                                    AS loans,
       count_if(o.ld_id IS NULL)                                   AS only_fast,
       count_if(n.ld_id IS NULL)                                   AS only_old,
       count_if(o.first30_date IS DISTINCT FROM n.first30_date)    AS diff_first30,
       count_if(o.first60_date IS DISTINCT FROM n.first60_date)    AS diff_first60,
       count_if(o.first90_date IS DISTINCT FROM n.first90_date)    AS diff_first90,
       count_if(o.max_dpd <> n.max_dpd)                            AS diff_max_dpd,
       count_if(o.last_dpd <> n.last_dpd)                          AS diff_last_dpd,
       count_if(o.n_snap <> n.n_snap)                              AS diff_n_snap,
       count_if(o.first_v <> n.first_v OR o.last_v <> n.last_v)    AS diff_first_last_v,
       count_if(o.ld_date <> n.ld_date)                            AS diff_ld_date,
       count_if(o.client_id <> CAST(n.client_id AS varchar))       AS diff_client,
       count_if(o.amt <> n.amt)                                    AS diff_amt,
       count_if((o.qa_delay_future > 0) <> (n.qa_delay_future > 0)) AS diff_flag_delay_future,
       count_if((o.qa_delay_before_issue > 0) <> (n.qa_delay_before_issue > 0)) AS diff_flag_delay_before_issue,
       count_if(n.first60_date IS NOT NULL)                        AS fast_ever60
FROM {OLD} o
FULL JOIN {CHECK} n ON n.branch_id = o.branch_id AND n.ld_id = o.ld_id
WHERE o.ld_id IS NULL OR (o.first_v >= DATE '{lo}' AND o.first_v < DATE '{hi}')""", "compare")
        st.save_result(df.T.reset_index().rename(columns={"index": "metric", 0: "value"}), "compare")
        st.note = "; ".join(f"{k}={v}" for k, v in df.iloc[0].items())


if __name__ == "__main__":
    main()
