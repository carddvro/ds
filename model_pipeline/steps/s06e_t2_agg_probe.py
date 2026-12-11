"""S06e — проверка T2 через агрегацию в Oracle за один день снимка: EXPLAIN (ушёл ли GROUP BY в Oracle)
и замер. Наружу — только число строк и время; строки кредитов не сохраняются.
"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import t1_chunks as tc  # noqa: E402
from common import RESULTS, Step, parse_args, stamp  # noqa: E402
from sql.queries import t2_stage_day_agg  # noqa: E402


def extra(p):
    p.add_argument("--day", default="2024-01-02", help="день снимка YYYY-MM-DD")
    p.add_argument("--max-minutes", type=float, default=10)
    p.add_argument("--explain-only", action="store_true")


def main():
    args = parse_args(__doc__, extra)
    import pandas as pd
    d = dt.date.fromisoformat(args.day)
    ym = d.strftime("%Y-%m")
    sql = t2_stage_day_agg(d.isoformat(), (d + dt.timedelta(days=1)).isoformat(),
                           (d - dt.timedelta(days=7)).isoformat(), f"{tc.next_month(ym)}-01")
    with Step(__file__, args, {"day": args.day, "max_minutes": args.max_minutes}) as st:
        plan = "\n".join(str(x) for x in st.run_query("EXPLAIN " + sql, "explain").iloc[:, 0])
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / f"s06e_t2_agg_probe_plan_{stamp()}.txt").write_text(plan, encoding="utf-8")
        n_agg = sum(1 for ln in plan.splitlines() if "Aggregate" in ln)
        pushed = "GROUP BY" in plan.upper() and "Query[" in plan
        print(f"Aggregate-узлов в Trino: {n_agg}; агрегация в Oracle: {pushed}")
        out = {"day": args.day, "trino_aggregate_nodes": n_agg, "pushed_to_oracle": pushed}
        if not args.explain_only:
            df = st.run_query(f"SELECT count(*) AS n, count(DISTINCT CAST(branch_id AS varchar) || '|' || "
                              f"CAST(ld_id AS varchar)) AS loans FROM ({sql}) x", "run", max_minutes=args.max_minutes)
            out.update({"rows": int(df.iloc[0, 0]), "loans": int(df.iloc[0, 1]), "seconds": st.last_seconds})
        st.save_result(pd.DataFrame([out]), "timing")
        st.note = "; ".join(f"{k}={v}" for k, v in out.items())


if __name__ == "__main__":
    main()
