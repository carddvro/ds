"""S06c — замер: портит ли фильтр по ld_date план Oracle (индекс по v_date).

Два count(*) за один день снимка (агрегация уходит в Oracle, наружу только число):
  1) только v_date = день + фильтры T2 (tip, kur, ld_id);
  2) то же + ld_date в окне 8 дней до снимка (как в T2);
  3) month — весь диапазон T2 за месяц выдачи (v_date месяц + 8 дней, ld_date месяц).
Если (2) много дольше (1) — фильтр по ld_date уводит Oracle с индекса по v_date.
Каждый запрос ограничен --max-minutes (по умолчанию 10).
"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
import t1_chunks as tc  # noqa: E402
from common import Step, parse_args  # noqa: E402


def extra(p):
    p.add_argument("--day", default="2024-01-10", help="день снимка YYYY-MM-DD")
    p.add_argument("--max-minutes", type=float, default=10)
    p.add_argument("--only", choices=["v", "vld", "month"], help="выполнить только один запрос")
    p.add_argument("--month", default="2024-01", help="месяц выдачи для запроса month (диапазон как в T2)")


def main():
    args = parse_args(__doc__, extra)
    import pandas as pd
    d = dt.date.fromisoformat(args.day)
    d1, d_7 = d + dt.timedelta(days=1), d - dt.timedelta(days=7)
    base = (f"FROM {config.SOURCE_TABLE} WHERE v_date >= TIMESTAMP '{d} 00:00:00' "
            f"AND v_date < TIMESTAMP '{d1} 00:00:00' AND ld_id <> 0 AND {tc.tip_filter(False)} AND kur IN (11, 19)")
    qs = [("v", f"SELECT count(*) AS n {base}"),
          ("vld", f"SELECT count(*) AS n {base} AND ld_date >= TIMESTAMP '{d_7} 00:00:00' "
                  f"AND ld_date < TIMESTAMP '{d1} 00:00:00'")]
    m_lo = f"{args.month}-01"
    m_hi = f"{tc.next_month(args.month)}-01"
    v_hi = (dt.date.fromisoformat(m_hi) + dt.timedelta(days=8)).isoformat()
    qs.append(("month", f"SELECT count(*) AS n FROM {config.SOURCE_TABLE} WHERE v_date >= TIMESTAMP '{m_lo} 00:00:00' "
                        f"AND v_date < TIMESTAMP '{v_hi} 00:00:00' AND ld_date >= TIMESTAMP '{m_lo} 00:00:00' "
                        f"AND ld_date < TIMESTAMP '{m_hi} 00:00:00' AND ld_id <> 0 AND {tc.tip_filter(False)} "
                        f"AND kur IN (11, 19)"))
    if args.only:
        qs = [q for q in qs if q[0] == args.only]
    with Step(__file__, args, {"day": args.day, "max_minutes": args.max_minutes}) as st:
        out = []
        for name, sql in qs:
            df = st.run_query(sql, name, max_minutes=args.max_minutes)
            out.append({"query": name, "rows": int(df.iloc[0, 0]), "seconds": st.last_seconds})
        res = pd.DataFrame(out)
        st.save_result(res, "timing")
        st.note = "; ".join(f"{r['query']}: {r['rows']} строк {r['seconds']}s" for r in out)


if __name__ == "__main__":
    main()
