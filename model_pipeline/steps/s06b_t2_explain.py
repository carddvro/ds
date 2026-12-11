"""S06b — EXPLAIN запроса T2 за один месяц выдачи: какие фильтры уходят в Oracle, что фильтруется в Trino.

Только EXPLAIN (без выполнения), нагрузки на Oracle нет. Сохраняются план (текст) и сводка.
"""
import datetime as dt
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import t1_chunks as tc  # noqa: E402
from common import RESULTS, Step, parse_args, stamp  # noqa: E402
from sql.queries import t2_chunk  # noqa: E402


def extra(p):
    p.add_argument("--month", default="2024-01", help="месяц выдачи YYYY-MM")
    p.add_argument("--tip-trim", action="store_true")


def main():
    args = parse_args(__doc__, extra)
    m_lo = f"{args.month}-01"
    m_hi = f"{tc.next_month(args.month)}-01"
    v_hi = (dt.date.fromisoformat(m_hi) + dt.timedelta(days=8)).isoformat()
    with Step(__file__, args, {"month": args.month}) as st:
        plan = st.run_query("EXPLAIN " + t2_chunk(m_lo, m_hi, v_hi, tc.tip_filter(args.tip_trim)), "explain")
        text = "\n".join(str(x) for x in plan.iloc[:, 0])
        RESULTS.mkdir(exist_ok=True)
        path = RESULTS / f"s06b_t2_explain_plan_{stamp()}.txt"
        path.write_text(text, encoding="utf-8")
        scans = [ln.strip() for ln in text.splitlines() if "TableScan" in ln or "ScanFilter" in ln or "ScanProject" in ln]
        filters = [ln.strip()[:300] for ln in text.splitlines() if re.search(r"filterPredicate|Filter\[|constraint", ln)]
        print("\n".join(scans[:10]))
        print("\n".join(filters[:20]))
        st.save_json({"month": args.month, "scan_nodes": scans[:10], "filter_lines": filters[:20],
                      "plan_file": path.name}, "summary")
        st.note = f"scans={len(scans)}; filters={len(filters)}"


if __name__ == "__main__":
    main()
