"""R01 (часть 4) — дозагрузка строк ипотек по дням снимка из Oracle способом S06e → project.project.pd_t2_ipo_stage.

Дни d — разные first_v с лагом 8–31 из pd_ipo_missing (R00). Один запрос на день: v_date ∈ [d, d+1),
tip_cl_kod = '08', ld_id <> 0, kur = 11, ld_date ∈ [d − 31, d − 7); GROUP BY по «голым» колонкам с min(v_date),
преобразования — в Trino (sql.queries.t2_stage_day_agg, как в S06d). birthday не сохраняется.
Каждый день — строка журнала r01_ipo_daily:chunk; готовые дни (ok) пропускаются. Стоп: день дольше 10 мин
два дня подряд; день упал два раза подряд; крайний срок.
"""
import datetime as dt
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
import t1_chunks as tc  # noqa: E402
from common import Step, StepError, chunk_log, minutes_to_deadline, now, parse_args, read_run_log, safe_error  # noqa: E402
from sql.queries import T2_STAGE_COLUMNS, t2_stage_day, t2_stage_day_agg  # noqa: E402

T_STAGE = f"{config.PROJECT}.pd_t2_ipo_stage"
T_MISSING = f"{config.PROJECT}.pd_ipo_missing"
DAY_MAX_MIN = 10
WIN = 31


def extra(p):
    p.add_argument("--limit-days", type=int, help="прочитать не больше N дней (проба)")


def done_days(script):
    out = set()
    for r in read_run_log():
        if r["script"] == f"{script}:chunk" and r["status"] == "ok":
            out.add(json.loads(r["params"]).get("day"))
    return out


def main():
    args = parse_args(__doc__, extra)
    import pandas as pd
    with Step(__file__, args, {"day_max_min": DAY_MAX_MIN, "window": WIN, "limit_days": args.limit_days}) as st:
        tipf = tc.tip_filter(False)
        st.run_statement(f"CREATE TABLE IF NOT EXISTS {T_STAGE} WITH (format = 'PARQUET') AS "
                         f"{t2_stage_day('2000-01-01', '2000-01-02', '2000-01-01', '2000-01-02', tipf)} WITH NO DATA",
                         "create stage (no data)")
        dl = st.run_query(f"SELECT DISTINCT first_v AS d FROM {T_MISSING} WHERE lag BETWEEN 8 AND {WIN} ORDER BY 1", "days")
        days = [pd.Timestamp(x).date() for x in dl["d"]]
        done = done_days(st.script)
        todo = [d for d in days if d.isoformat() not in done]
        if args.limit_days:
            todo = todo[:args.limit_days]
        print(f"дней всего {len(days)}, готово {len(days) - len([d for d in days if d.isoformat() not in done])}, "
              f"к загрузке {len(todo)}", flush=True)
        log, long_prev, t_all = [], False, time.time()
        for i, d in enumerate(todo, 1):
            if minutes_to_deadline() <= 0:
                raise StepError(f"наступил крайний срок {config.DEADLINE}, остановка перед {d}")
            d1 = d + dt.timedelta(days=1)
            ld_lo, ld_hi = d - dt.timedelta(days=WIN), d - dt.timedelta(days=7)
            for attempt in (1, 2):
                c_started, c_t0 = now(), time.time()
                try:
                    st.run_statement(f"DELETE FROM {T_STAGE} WHERE v_date = DATE '{d}'", f"clean {d}")
                    n, sec = st.run_statement(
                        f"INSERT INTO {T_STAGE} ({T2_STAGE_COLUMNS.replace(chr(10), ' ')}) "
                        + t2_stage_day_agg(d.isoformat(), d1.isoformat(), ld_lo.isoformat(), ld_hi.isoformat(), tipf,
                                           kur_list="11", max_lag=WIN),
                        f"ipo day {d}", max_minutes=DAY_MAX_MIN)
                    chunk_log(st, c_started, c_t0, "ok", n or 0, {"day": d.isoformat(), "attempt": attempt}, f"{sec}s")
                    log.append({"day": d.isoformat(), "status": "ok", "attempt": attempt, "rows": n or 0, "seconds": sec})
                    long_prev = False
                    if i % 20 == 0 or i == len(todo):
                        print(f"[{i}/{len(todo)}] {d}: {n} строк, {sec}s (всего {(time.time() - t_all) / 60:.1f} мин)",
                              flush=True)
                    break
                except Exception as e:
                    err = safe_error(e)
                    took = (time.time() - c_t0) / 60
                    chunk_log(st, c_started, c_t0, "failed", None, {"day": d.isoformat(), "attempt": attempt}, err)
                    log.append({"day": d.isoformat(), "status": "failed", "attempt": attempt, "error": err,
                                "seconds": round(took * 60, 1)})
                    if took >= DAY_MAX_MIN:
                        if long_prev:
                            st.save_result(pd.DataFrame(log), "days", show=0)
                            raise StepError(f"день загрузки дольше {DAY_MAX_MIN} мин два дня подряд ({d}) — стоп по правилу")
                        long_prev = True
                        print(f"[{i}/{len(todo)}] {d}: дольше {DAY_MAX_MIN} мин, пропуск (перезапуск догрузит)", flush=True)
                        break
                    print(f"[{i}/{len(todo)}] {d}: попытка {attempt} упала: {err}", flush=True)
                    if attempt == 2:
                        st.save_result(pd.DataFrame(log), "days", show=0)
                        raise StepError(f"день {d} упал два раза подряд")
        lg = pd.DataFrame(log)
        st.save_result(lg, "days", show=0)
        tot = st.run_query(f"SELECT count(*) AS rows_stage, count(DISTINCT v_date) AS days_stage FROM {T_STAGE}", "stage")
        left = [d for d in days if d.isoformat() not in done_days(st.script)]
        ok = lg[lg.status == "ok"] if len(lg) else lg
        st.rows = int(tot.iloc[0, 0])
        st.note = (f"days_run={len(ok)}; days_left={len(left)}; stage_rows={int(tot.iloc[0, 0])}; "
                   f"max_day_s={ok.seconds.max() if len(ok) else 0}; total_min={(time.time() - t_all) / 60:.1f}")
        if left:
            raise StepError(f"не загружено дней: {len(left)} — нужен перезапуск")


if __name__ == "__main__":
    main()
