"""S05b — сборка T1 по pd_t1_fast.sql: куски A/B (по умолчанию квартал v_date) и склейка в pd_loan_events.

Заменяет s05_t1_build.py. Перезапуск безопасен: кусок, строки которого уже есть в part-таблице,
не повторяется (иначе задвоится n_snap). Упавший INSERT строк не оставляет — его повторяем один раз;
второе падение подряд — остановка.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
import t1fast_chunks as fc  # noqa: E402
import datetime as dt  # noqa: E402
from common import Step, StepError, chunk_log, first_start, now, parse_args, safe_error  # noqa: E402
from sql.queries_fast import T_EPISODES_PART, T_SUMMARY_PART, t1fast_merge  # noqa: E402


def extra(p):
    p.add_argument("--first", required=True, help="первый месяц v_date YYYY-MM")
    p.add_argument("--last", required=True, help="последний месяц v_date YYYY-MM")
    p.add_argument("--months-per-chunk", type=int, default=1)
    p.add_argument("--max-hours", type=float, default=6.0, help="лимит всего T1 от первого запуска S05b")
    p.add_argument("--merge-only", action="store_true")
    p.add_argument("--skip-merge", action="store_true")


def main():
    args = parse_args(__doc__, extra)
    import pandas as pd
    with Step(__file__, args, {"first": args.first, "last": args.last,
                               "months_per_chunk": args.months_per_chunk, "merge_only": args.merge_only}) as st:
        if not args.merge_only:
            fc.ensure_parts(st)
            parts = list(fc.chunks(args.first, args.last, args.months_per_chunk))
            log, t_all = [], time.time()
            t1_start = first_start(st.script) or dt.datetime.now()
            for i, (lo, hi) in enumerate(parts, 1):
                spent_h = (dt.datetime.now() - t1_start).total_seconds() / 3600
                if spent_h > args.max_hours:
                    st.save_result(pd.DataFrame(log), "chunks", show=0)
                    raise StepError(f"лимит T1 {args.max_hours} ч исчерпан ({spent_h:.1f} ч с {t1_start}); "
                                    f"остановка перед куском {lo}..{hi}")
                for attempt in (1, 2):
                    c_started, c_t0 = now(), time.time()
                    try:
                        out = fc.load_chunk(st, lo, hi)
                        chunk_log(st, c_started, c_t0, "ok", (out["A"]["rows"] or 0),
                                  {"lo": lo, "hi": hi, "attempt": attempt},
                                  f"A {out['A']['rows']} строк {out['A']['seconds']}s skip={out['A']['skipped']}; "
                                  f"B {out['B']['rows']} строк {out['B']['seconds']}s skip={out['B']['skipped']}")
                        log.append({"lo": lo, "hi": hi, "attempt": attempt, "status": "ok",
                                    "A_rows": out["A"]["rows"], "A_s": out["A"]["seconds"], "A_skipped": out["A"]["skipped"],
                                    "B_rows": out["B"]["rows"], "B_s": out["B"]["seconds"], "B_skipped": out["B"]["skipped"]})
                        print(f"[{i}/{len(parts)}] {lo}..{hi}: A {out['A']['rows']} ({out['A']['seconds']} с), "
                              f"B {out['B']['rows']} ({out['B']['seconds']} с); всего {(time.time() - t_all) / 60:.1f} мин",
                              flush=True)
                        break
                    except Exception as e:
                        err = safe_error(e)
                        chunk_log(st, c_started, c_t0, "failed", None, {"lo": lo, "hi": hi, "attempt": attempt}, err)
                        print(f"[{i}/{len(parts)}] {lo}..{hi}: попытка {attempt} упала: {err}", flush=True)
                        log.append({"lo": lo, "hi": hi, "attempt": attempt, "status": "failed", "error": err})
                        if attempt == 2:
                            st.save_result(pd.DataFrame(log), "chunks", show=0)
                            raise StepError(f"кусок {lo}..{hi} упал два раза подряд")
            st.save_result(pd.DataFrame(log), "chunks", show=0)

        if args.skip_merge:
            return
        st.run_statement(f"DROP TABLE IF EXISTS {config.T_EVENTS}", "drop events")
        n, sec = st.run_statement(t1fast_merge(), "merge")
        stats = st.run_query(f"""
SELECT (SELECT count(*) FROM {T_SUMMARY_PART})  AS summary_part_rows,
       (SELECT count(*) FROM {T_EPISODES_PART}) AS episodes_part_rows,
       count(*) AS loans,
       count_if(ld_date >= DATE '{config.COHORT_START}') AS loans_since_cohort_start,
       min(first_v) AS min_first_v, max(last_v) AS max_last_v,
       count_if(first60_date IS NOT NULL) AS ever60_any,
       count(DISTINCT client_id) AS client_ids,
       sum(n_snap) AS snap_rows_total
FROM {config.T_EVENTS}""", "stats")
        st.save_result(stats.T.reset_index().rename(columns={"index": "metric", 0: "value"}), "stats")
        st.rows = n or 0
        st.note = f"merge {sec}s; " + "; ".join(f"{k}={v}" for k, v in stats.iloc[0].items())


if __name__ == "__main__":
    main()
