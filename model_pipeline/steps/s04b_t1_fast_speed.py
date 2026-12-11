"""S04b — быстрый T1 (pd_t1_fast.sql): EXPLAIN запросов A и B и замер на одном месяце.

Если агрегация осталась в Trino (есть узел Aggregate или GROUP BY не ушёл в Oracle),
скрипт ничего не грузит и сообщает о переходе на запасной путь (oracledb напрямую).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import t1_chunks as tc  # noqa: E402
import t1fast_chunks as fc  # noqa: E402
from common import Step, parse_args  # noqa: E402
from sql.queries_fast import t1fast_a, t1fast_b  # noqa: E402


def extra(p):
    p.add_argument("--month", required=True, help="тестовый месяц v_date YYYY-MM")


def check_plan(st, name, sql):
    plan = st.run_query("EXPLAIN " + sql, f"explain {name}")
    text = "\n".join(plan.iloc[:, 0])
    st.save_json({"plan": text}, f"plan_{name}")
    lines = text.splitlines()
    scan = [ln.strip() for ln in lines if "warehouse:" in ln]
    trino_aggs = [ln.strip() for ln in lines if "Aggregate[" in ln]
    pushed_sql = any("group by" in ln.lower() for ln in scan)
    print(f"---- {name}: узел чтения ----")
    for ln in scan:
        print("   ", ln[:600])
    print(f"---- {name}: Aggregate-узлов в Trino: {len(trino_aggs)}")
    for ln in trino_aggs:
        print("   ", ln[:200])
    return {"group_by_in_oracle": pushed_sql, "trino_aggregate_nodes": len(trino_aggs),
            "pushdown_ok": pushed_sql and not trino_aggs}


def main():
    args = parse_args(__doc__, extra)
    ym = args.month
    lo, hi = f"{ym}-01", f"{tc.next_month(ym)}-01"
    with Step(__file__, args, {"month": ym}) as st:
        pa = check_plan(st, "A", t1fast_a(lo, hi))
        pb = check_plan(st, "B", t1fast_b(lo, hi))
        res = {"month": ym, "plan_A": pa, "plan_B": pb}
        if not (pa["pushdown_ok"] and pb["pushdown_ok"]):
            res["decision"] = "агрегация осталась в Trino — запасной путь (oracledb)"
            print(res)
            st.save_json(res, "timing")
            st.note = res["decision"]
            return
        fc.ensure_parts(st)
        out = fc.load_chunk(st, lo, hi)
        res.update({"A": out["A"], "B": out["B"],
                    "seconds_total": round(sum(v["seconds"] for v in out.values()), 1)})
        print(res)
        st.save_json(res, "timing")
        st.rows = (out["A"]["rows"] or 0) + (out["B"]["rows"] or 0)
        st.note = (f"{ym}: A {out['A']['seconds']}s/{out['A']['rows']}; "
                   f"B {out['B']['seconds']}s/{out['B']['rows']}")


if __name__ == "__main__":
    main()
