"""Часть 7, нагрузка на базу банка (2026-12-03): замер чтений источника одной ежедневной загрузки. Только чтение.

  py steps/c11_load_replay.py --profile warehouse [--day 2026-12-02]

История запросов Trino (system.runtime.queries) хранит ~10 минут и не имеет CPU/памяти, поэтому запросы загрузки 07:30
из неё не достать. Здесь те же пять запросов к источнику, что сделал run_daily.py в 07:30 для дня --day (объёмы дня,
T1 A, T1 B, T2 kur 19, T2 kur 11), выполняются через EXPLAIN ANALYZE: запрос исполняется целиком, строки клиенту не
возвращаются, ничего не пишется. CPU, пиковая память и прочитанные строки — из статистики Trino (logs/query_stats.csv).
"""
import datetime as dt
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, StepError, parse_args  # noqa: E402
from sql.queries import t2_stage_day_agg  # noqa: E402
from sql.queries_fast import t1fast_a, t1fast_b  # noqa: E402
from t1_chunks import tip_filter  # noqa: E402

SELECT_RE = re.compile(r"^\s*(SELECT|WITH)\b", re.I)


def queries(d):
    d1 = d + dt.timedelta(days=1)
    yield "oracle day counts", (f"SELECT CAST(v_date AS date) AS v_date, rows_cnt FROM (SELECT v_date, count(*) AS rows_cnt "
                                f"FROM {config.SOURCE_TABLE} WHERE v_date >= TIMESTAMP '{d} 00:00:00' AND "
                                f"v_date < TIMESTAMP '{d1} 00:00:00' GROUP BY v_date)")
    yield f"T1 A {d}", t1fast_a(str(d), str(d1))
    yield f"T1 B {d}", t1fast_b(str(d), str(d1))
    tipf = tip_filter(False)
    ld_hi = dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    for kur, win in config.T2_WINDOW.items():
        yield f"T2 kur {kur} {d}", t2_stage_day_agg(str(d), str(d1), str(d - dt.timedelta(days=win)), str(ld_hi), tipf,
                                                    kur_list=kur, max_lag=win)


def main():
    args = parse_args(__doc__, lambda p: p.add_argument("--day", default="2026-12-02"))
    with Step(__file__, args, {"day": args.day}) as st:
        conn = st.connect()
        out = []
        for label, sql in queries(dt.date.fromisoformat(args.day)):
            if not SELECT_RE.match(sql):
                raise StepError(f"{label}: не SELECT — не исполняю")
            cur = conn.cursor()
            t0 = time.time()
            cur.execute("EXPLAIN ANALYZE " + sql)
            plan = "\n".join(r[0] for r in cur.fetchall())
            sec = round(time.time() - t0, 1)
            st._log_stats(cur, "explain analyze " + label, sec)
            s = cur.stats or {}
            m = re.search(r"Input:\s*([\d.,]+[KMB]?) rows", plan)
            out.append((label, sec, s.get("cpuTimeMillis"), s.get("peakMemoryBytes"), s.get("processedRows"),
                        s.get("physicalInputBytes")))
            print(f"  {label}: {sec} с, cpu {s.get('cpuTimeMillis')} мс, peak {s.get('peakMemoryBytes')} B, "
                  f"processed rows {s.get('processedRows')}, physical input {s.get('physicalInputBytes')} B", flush=True)
            for line in plan.splitlines():
                if re.match(r"\s*(Queued|CPU|Peak Memory|Input|Fragment \d)", line) and "Fragment" not in line[:0]:
                    pass
            top = [x.strip() for x in plan.splitlines() if re.search(r"^\s*(CPU:|Peak Memory:|Queued:|Input:)", x)][:4]
            print("    " + " | ".join(top)[:400], flush=True)
        st.rows = len(out)
        st.note = "; ".join(f"{a}: {b}s cpu {c}ms peak {d}B rows {e}" for a, b, c, d, e, _ in out)[:500]


if __name__ == "__main__":
    main()
