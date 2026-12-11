"""S06d — сборка T2 (признаки на дату выдачи) по дням снимка, кусками по месяцу, затем pd_loan_features.

Почему не S06: запрос за месяц выдачи (v_date ≈ 39 дней) дольше 30 мин, а за один день снимка —
секунды (S06c). Фильтры те же, что в T2 (WHERE из конца pd_t1_fast.sql): ld_id<>0, tip_cl_kod='08',
kur IN (11,19), v_date ≤ ld_date + 7. Для дня d берутся выдачи ld_date ∈ [d − 7, начало след. месяца).
1) строки по дням (запрос уходит в Oracle целиком через GROUP BY, см. S06e) → project.project.pd_t2_stage (кусок = месяц снимков, строка журнала на кусок);
2) pd_loan_features = первый снимок в 7 днях от выдачи на кредит (min_by), product_id как в T2.
Перезапуск безопасен: месяц, уже записанный в журнал как ok, пропускается; незаконченный — перезаливается.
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
from sql.queries import T2_STAGE, T2_STAGE_COLUMNS, t2_from_stage, t2_stage_day, t2_stage_day_agg  # noqa: E402

class MonthTooLong(StepError):
    pass


def extra(p):
    p.add_argument("--first-day", default=config.COHORT_START, help="первый день снимка YYYY-MM-DD")
    p.add_argument("--last-day", help="последний день снимка (по умолчанию — последний в календаре)")
    p.add_argument("--final-only", action="store_true", help="только построить pd_loan_features из stage")
    p.add_argument("--tip-trim", action="store_true")


def done_months(script: str):
    out = set()
    for r in read_run_log():
        if r["script"] == f"{script}:chunk" and r["status"] == "ok":
            out.add(json.loads(r["params"]).get("month"))
    return out


def main():
    args = parse_args(__doc__, extra)
    import pandas as pd
    params = {"first_day": args.first_day, "last_day": args.last_day, "deadline": config.DEADLINE, "month_max_min": config.MONTH_MAX_MINUTES,
              "final_only": args.final_only, "tip_trim": args.tip_trim}
    with Step(__file__, args, params) as st:
        tipf = tc.tip_filter(args.tip_trim)
        st.run_statement(f"CREATE TABLE IF NOT EXISTS {T2_STAGE} WITH (format = 'PARQUET') AS "
                         f"{t2_stage_day('2000-01-01', '2000-01-02', '2000-01-01', '2000-01-02', tipf)} WITH NO DATA",
                         "create stage (no data)")
        log = []
        if not args.final_only:
            cal = st.run_query(f"SELECT CAST(v_date AS date) AS d FROM {config.T_CALENDAR} "
                               f"WHERE v_date >= DATE '{args.first_day}'"
                               + (f" AND v_date <= DATE '{args.last_day}'" if args.last_day else "")
                               + " ORDER BY 1", "calendar")
            days = [pd.Timestamp(x).date() for x in cal["d"]]
            months = sorted({d.strftime("%Y-%m") for d in days})
            done = done_months(st.script)
            t_all = time.time()
            for i, ym in enumerate(months, 1):
                if ym in done:
                    print(f"[{i}/{len(months)}] {ym}: уже загружен, пропуск", flush=True)
                    continue
                if minutes_to_deadline() <= 0:
                    raise StepError(f"наступил крайний срок {config.DEADLINE}, остановка перед {ym}")
                m_lo, m_hi = f"{ym}-01", f"{tc.next_month(ym)}-01"
                mdays = [d for d in days if d.strftime("%Y-%m") == ym]
                for attempt in (1, 2):
                    c_started, c_t0 = now(), time.time()
                    try:
                        st.run_statement(f"DELETE FROM {T2_STAGE} WHERE v_date >= DATE '{m_lo}' "
                                         f"AND v_date < DATE '{m_hi}'", f"clean {ym}")
                        n_rows, secs = 0, []
                        for d in mdays:
                            left = config.MONTH_MAX_MINUTES - (time.time() - c_t0) / 60
                            if left <= 0:
                                raise MonthTooLong(f"месяц {ym} грузится дольше {config.MONTH_MAX_MINUTES} мин")
                            d1 = d + dt.timedelta(days=1)
                            ld_lo = d - dt.timedelta(days=7)
                            n, sec = st.run_statement(
                                f"INSERT INTO {T2_STAGE} ({T2_STAGE_COLUMNS.replace(chr(10), ' ')}) "
                                + t2_stage_day_agg(d.isoformat(), d1.isoformat(), ld_lo.isoformat(), m_hi, tipf),
                                f"T2 day {d}", max_minutes=left)
                            n_rows += n or 0
                            secs.append(sec)
                        note = (f"{len(mdays)} дней, {n_rows} строк; день: макс {max(secs) if secs else 0}s, "
                                f"сумма {round(sum(secs), 1)}s")
                        chunk_log(st, c_started, c_t0, "ok", n_rows, {"month": ym, "attempt": attempt}, note)
                        log.append({"month": ym, "status": "ok", "attempt": attempt, "days": len(mdays),
                                    "rows": n_rows, "max_day_s": max(secs) if secs else 0,
                                    "seconds": round(time.time() - c_t0, 1)})
                        print(f"[{i}/{len(months)}] {ym}: {note} (всего {(time.time() - t_all) / 60:.1f} мин)",
                              flush=True)
                        break
                    except Exception as e:
                        err = safe_error(e)
                        chunk_log(st, c_started, c_t0, "failed", None, {"month": ym, "attempt": attempt}, err)
                        log.append({"month": ym, "status": "failed", "attempt": attempt, "error": err})
                        if (time.time() - c_t0) / 60 >= config.MONTH_MAX_MINUTES or isinstance(e, MonthTooLong):
                            st.save_result(pd.DataFrame(log), "chunks", show=0)
                            raise MonthTooLong(f"месяц {ym} грузится дольше {config.MONTH_MAX_MINUTES} мин — стоп по правилу")
                        print(f"[{i}/{len(months)}] {ym}: попытка {attempt} упала: {err}", flush=True)
                        if attempt == 2:
                            st.save_result(pd.DataFrame(log), "chunks", show=0)
                            raise StepError(f"кусок {ym} упал два раза подряд")
            st.save_result(pd.DataFrame(log), "chunks", show=0)

        # pd_loan_features из stage (только project)
        st.run_statement(f"DROP TABLE IF EXISTS {config.T_FEATURES}", "drop features")
        n, _ = st.run_statement(f"CREATE TABLE {config.T_FEATURES} WITH (format = 'PARQUET') AS {t2_from_stage()}",
                                "features from stage")
        by_month = st.run_query(f"""
WITH f AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS m, count(*) AS loans_kur_11_19,
                  count_if(product_id IN (4, 24, 34, 51)) AS loans_our_products,
                  count(*) - count(DISTINCT CAST(branch_id AS varchar) || '|' || CAST(ld_id AS varchar)) AS dup_keys
           FROM {config.T_FEATURES} GROUP BY 1),
e AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS m, count(*) AS t1_loans_kur_11_19
      FROM {config.T_EVENTS} WHERE ld_date >= DATE '{config.COHORT_START}' AND TRIM(kur) IN ('11', '19') GROUP BY 1)
SELECT COALESCE(f.m, e.m) AS cohort_month, f.loans_kur_11_19, e.t1_loans_kur_11_19,
       f.loans_our_products, f.dup_keys
FROM f FULL JOIN e ON f.m = e.m ORDER BY 1""", "by month")
        st.save_result(by_month, "by_month", show=60)
        st.rows = int(n or 0)
        st.note = (f"features={n}; months={len(by_month)}; "
                   f"dup_keys={int(by_month['dup_keys'].fillna(0).sum())}")


if __name__ == "__main__":
    main()
