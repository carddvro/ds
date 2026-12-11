"""S06 — сборка T2 (признаки на дату выдачи) кусками по месяцу выдачи в pd_loan_features.

Для месяца M: ld_date ∈ M, v_date ∈ [начало M, конец M + 8 дней), v_date ≤ ld_date + 7 дней.
Перезапуск безопасен: месяцы, уже лежащие в таблице (по ld_date), пропускаются.
"""
import datetime as dt
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
import t1_chunks as tc  # noqa: E402
from common import Step, StepError, chunk_log, now, parse_args, safe_error  # noqa: E402
from sql.queries import T2_COLUMNS, t2_chunk  # noqa: E402


def extra(p):
    p.add_argument("--first", default=config.COHORT_START[:7], help="первый месяц выдачи YYYY-MM")
    p.add_argument("--last", required=True, help="последний месяц выдачи YYYY-MM")
    p.add_argument("--tip-trim", action="store_true")


def main():
    args = parse_args(__doc__, extra)
    import pandas as pd
    T = config.T_FEATURES
    with Step(__file__, args, {"first": args.first, "last": args.last, "tip_trim": args.tip_trim}) as st:
        tipf = tc.tip_filter(args.tip_trim)
        st.run_statement(f"CREATE TABLE IF NOT EXISTS {T} WITH (format = 'PARQUET') AS "
                         f"{t2_chunk('2000-01-01', '2000-01-02', '2000-01-03', tipf)} WITH NO DATA",
                         "create features (no data)")
        df = st.run_query(f"SELECT format_datetime(CAST(ld_date AS timestamp), 'yyyy-MM') AS ym, count(*) AS n "
                          f"FROM {T} GROUP BY 1", "loaded")
        loaded = dict(zip(df["ym"], df["n"]))
        months = list(tc.month_range(args.first, args.last))
        log, t_all = [], time.time()
        for i, ym in enumerate(months, 1):
            if ym in loaded:
                print(f"[{i}/{len(months)}] {ym}: уже загружен ({loaded[ym]}), пропуск", flush=True)
                log.append({"month": ym, "status": "skipped", "loans": loaded[ym], "seconds": 0})
                continue
            m_lo, m_hi = f"{ym}-01", f"{tc.next_month(ym)}-01"
            v_hi = (dt.date.fromisoformat(m_hi) + dt.timedelta(days=8)).isoformat()
            sql = f"INSERT INTO {T} ({T2_COLUMNS.replace(chr(10), ' ')}) {t2_chunk(m_lo, m_hi, v_hi, tipf)}"
            for attempt in (1, 2):
                c_started, c_t0 = now(), time.time()
                try:
                    n, sec = st.run_statement(sql, f"T2 {ym}")
                    chunk_log(st, c_started, c_t0, "ok", n, {"month": ym, "attempt": attempt}, f"{n} кредитов {sec}s")
                    log.append({"month": ym, "status": "ok", "loans": n, "seconds": sec, "attempts": attempt})
                    print(f"[{i}/{len(months)}] {ym}: {n} кредитов, {sec} с "
                          f"(всего {(time.time() - t_all) / 60:.1f} мин)", flush=True)
                    break
                except Exception as e:
                    err = safe_error(e)
                    chunk_log(st, c_started, c_t0, "failed", None, {"month": ym, "attempt": attempt}, err)
                    print(f"[{i}/{len(months)}] {ym}: попытка {attempt} упала: {err}", flush=True)
                    log.append({"month": ym, "status": "failed", "attempts": attempt, "error": err})
                    st.run_statement(f"DELETE FROM {T} WHERE ld_date >= DATE '{m_lo}' AND ld_date < DATE '{m_hi}'",
                                     f"delete {ym}")
                    if attempt == 2:
                        st.save_result(pd.DataFrame(log), "chunks", show=0)
                        raise StepError(f"кусок {ym} упал два раза подряд")
        st.save_result(pd.DataFrame(log), "chunks", show=0)
        by_month = st.run_query(f"""
SELECT CAST(date_trunc('month', ld_date) AS date) AS cohort_month, count(*) AS loans_kur_11_19,
       count_if(product_id IN (4, 24, 34, 51)) AS loans_our_products,
       count(*) - count(DISTINCT CAST(branch_id AS varchar) || '|' || CAST(ld_id AS varchar)) AS dup_keys
FROM {T} GROUP BY 1 ORDER BY 1""", "by month")
        st.save_result(by_month, "by_month", show=60)
        st.note = f"months={len(months)} loans={int(by_month['loans_kur_11_19'].sum())}"


if __name__ == "__main__":
    main()
