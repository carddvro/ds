"""S05 — сборка T1 кусками по месяцу v_date в pd_loan_events_part и склейка в pd_loan_events.

Перезапуск безопасен: загруженные месяцы (по first_v в part) пропускаются.
Упавший кусок удаляется и повторяется один раз; второе падение — остановка.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
import t1_chunks as tc  # noqa: E402
from common import Step, StepError, parse_args, safe_error  # noqa: E402
from sql.queries import t1_merge  # noqa: E402


def extra(p):
    p.add_argument("--first", required=True, help="первый месяц v_date YYYY-MM")
    p.add_argument("--last", required=True, help="последний месяц v_date YYYY-MM")
    p.add_argument("--tip-trim", action="store_true")
    p.add_argument("--skip-merge", action="store_true")
    p.add_argument("--merge-only", action="store_true")


def main():
    args = parse_args(__doc__, extra)
    import pandas as pd
    with Step(__file__, args, {"first": args.first, "last": args.last, "tip_trim": args.tip_trim,
                               "merge_only": args.merge_only}) as st:
        log = []
        if not args.merge_only:
            tc.ensure_part(st, args.tip_trim)
            loaded = tc.loaded_months(st)
            months = list(tc.month_range(args.first, args.last))
            t_all = time.time()
            for i, ym in enumerate(months, 1):
                if ym in loaded:
                    print(f"[{i}/{len(months)}] {ym}: уже загружен ({loaded[ym]}), пропуск", flush=True)
                    log.append({"month": ym, "status": "skipped", "loans": loaded[ym], "seconds": 0, "attempts": 0})
                    continue
                for attempt in (1, 2):
                    try:
                        n, sec = tc.load_month(st, ym, args.tip_trim)
                        log.append({"month": ym, "status": "ok", "loans": n, "seconds": sec, "attempts": attempt})
                        el = (time.time() - t_all) / 60
                        print(f"[{i}/{len(months)}] {ym}: {n} кредитов, {sec} с (всего {el:.1f} мин)", flush=True)
                        break
                    except Exception as e:
                        err = safe_error(e)
                        print(f"[{i}/{len(months)}] {ym}: попытка {attempt} упала: {err}", flush=True)
                        log.append({"month": ym, "status": "failed", "loans": None, "seconds": None,
                                    "attempts": attempt, "error": err})
                        tc.delete_month(st, ym)
                        if attempt == 2:
                            st.save_result(pd.DataFrame(log), "chunks", show=0)
                            raise StepError(f"кусок {ym} упал два раза подряд")
            st.save_result(pd.DataFrame(log), "chunks", show=0)

        if not args.skip_merge:
            st.run_statement(f"DROP TABLE IF EXISTS {config.T_EVENTS}", "drop events")
            n, sec = st.run_statement(t1_merge(), "merge T1-B")
            stats = st.run_query(f"""
SELECT (SELECT count(*) FROM {config.T_EVENTS_PART}) AS part_rows,
       count(*) AS loans, count_if(ld_date >= DATE '{config.COHORT_START}') AS loans_since_cohort_start,
       min(first_v) AS min_first_v, max(last_v) AS max_last_v,
       count_if(first60_date IS NOT NULL) AS ever60_any,
       count(DISTINCT client_id) AS clients
FROM {config.T_EVENTS}""", "stats")
            st.save_result(stats, "stats")
            st.note = f"merge {sec}s; " + "; ".join(f"{k}={v}" for k, v in stats.iloc[0].items())


if __name__ == "__main__":
    main()
