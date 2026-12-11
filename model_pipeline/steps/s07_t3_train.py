"""S07 — сборка T3 project.project.pd_train из pd_loan_features, pd_loan_events и календаря."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, parse_args  # noqa: E402
from sql.queries import t3  # noqa: E402


def extra(p):
    p.add_argument("--branch-join", action="store_true",
                   help="история клиента по branch_id + client_id (если S03: client_to_many_persons > 0)")


def main():
    args = parse_args(__doc__, extra)
    with Step(__file__, args, {"branch_join": args.branch_join}) as st:
        st.run_statement(f"DROP TABLE IF EXISTS {config.T_TRAIN}", "drop train")
        n, sec = st.run_statement(t3(args.branch_join), "create train")
        by_prod = st.run_query(f"""
SELECT product, count(*) AS loans, count_if(matured_mob3 = 1) AS matured_mob3,
       sum(CASE WHEN matured_mob3 = 1 THEN ever60_mob3 ELSE 0 END) AS bad60_matured,
       count(DISTINCT cohort_month) AS cohorts,
       count(DISTINCT CASE WHEN matured_mob3 = 1 THEN cohort_month END) AS matured_cohorts,
       min(cohort_month) AS first_cohort, max(cohort_month) AS last_cohort
FROM {config.T_TRAIN} GROUP BY product ORDER BY loans DESC""", "by product")
        st.save_result(by_prod, "by_product")
        tot = st.run_query(f"""
SELECT count(*) AS rows_total, count_if(matured_mob3 = 1) AS matured_mob3,
       count(*) - count(DISTINCT CAST(branch_id AS varchar) || '|' || CAST(ld_id AS varchar)) AS dup_keys,
       (SELECT count(*) FROM {config.T_FEATURES}
        WHERE product_id IN ({', '.join(map(str, config.PRODUCTS))}) AND ld_date >= DATE '{config.COHORT_START}') AS features_rows
FROM {config.T_TRAIN}""", "total")
        st.save_result(tot, "total")
        st.rows = n or 0
        st.note = f"{sec}s; " + "; ".join(f"{k}={v}" for k, v in tot.iloc[0].items())


if __name__ == "__main__":
    main()
