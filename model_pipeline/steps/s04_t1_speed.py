"""S04 — тест скорости T1 на одном месяце v_date: план (проверка pushdown), время, строки, оценка полного прогона.

Тестовый месяц пишется сразу в pd_loan_events_part и в S05 повторно не считается.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
import t1_chunks as tc  # noqa: E402
from common import Step, parse_args  # noqa: E402
from sql.queries import t1_chunk  # noqa: E402


def extra(p):
    p.add_argument("--month", required=True, help="тестовый месяц v_date YYYY-MM")
    p.add_argument("--first", required=True, help="первый месяц истории YYYY-MM (для оценки)")
    p.add_argument("--last", required=True, help="последний месяц истории YYYY-MM (для оценки)")
    p.add_argument("--tip-trim", action="store_true", help="фильтр TRIM(tip_cl_kod) = '08'")


def main():
    args = parse_args(__doc__, extra)
    ym = args.month
    with Step(__file__, args, vars(args) | {"env_file": None}) as st:
        plan = st.run_query("EXPLAIN " + t1_chunk(f"{ym}-01", f"{tc.next_month(ym)}-01",
                                                   tc.tip_filter(args.tip_trim)), "explain")
        text = "\n".join(plan.iloc[:, 0])
        (st.save_json({"plan": text}, "plan"))
        scan_lines = [ln.strip() for ln in text.splitlines()
                      if "TableScan" in ln or "ScanFilter" in ln or "ScanProject" in ln or "daily_snapshot" in ln.lower()]
        print("---- scan nodes ----")
        for ln in scan_lines:
            print(ln[:400])
        pushed = any("daily_snapshot" in ln.lower() and ("group by" in ln.lower() or "count(" in ln.lower())
                     for ln in scan_lines)
        print(f"aggregation pushdown: {pushed}")

        tc.ensure_part(st, args.tip_trim)
        loaded = tc.loaded_months(st)
        if ym in loaded:
            print(f"{ym} уже загружен ({loaded[ym]} кредитов) — удаляю для чистого замера")
            tc.delete_month(st, ym)
        n, sec = tc.load_month(st, ym, args.tip_trim)
        n_months = len(list(tc.month_range(args.first, args.last)))
        est_h = sec * n_months / 3600
        res = {"month": ym, "seconds": sec, "loans_inserted": n, "n_months": n_months,
               "estimate_full_hours": round(est_h, 2), "aggregation_pushdown": pushed}
        print(res)
        st.save_json(res, "timing")
        st.rows = n or 0
        st.note = f"{ym}: {sec}s, {n} loans, est {est_h:.2f}h, pushdown={pushed}"


if __name__ == "__main__":
    main()
