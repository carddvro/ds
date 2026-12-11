"""S05c — проверка склейки T1 перед удалением промежуточных таблиц (раздел 4a).

Совпадать должны: число кредитов в pd_loan_events и число разных ключей (branch, ld_id) в
pd_t1_summary_part; сумма n_snap; все эпизоды из pd_t1_episodes_part должны найти свой кредит.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, StepError, append_conclusion, parse_args  # noqa: E402
from sql.queries_fast import T_EPISODES_PART, T_SUMMARY_PART  # noqa: E402


def main():
    args = parse_args(__doc__)
    with Step(__file__, args, {}) as st:
        df = st.run_query(f"""
SELECT
  (SELECT count(*) FROM {config.T_EVENTS})                                         AS events_loans,
  (SELECT count(*) FROM (SELECT DISTINCT CAST(TRIM(branch) AS integer) AS b, CAST(ld_id AS integer) AS l
                         FROM {T_SUMMARY_PART}))                                    AS summary_distinct_loans,
  (SELECT sum(n_snap) FROM {config.T_EVENTS})                                       AS events_n_snap,
  (SELECT sum(n_snap) FROM {T_SUMMARY_PART})                                        AS summary_n_snap,
  (SELECT count(*) FROM (SELECT DISTINCT CAST(TRIM(branch) AS integer) AS b, CAST(ld_id AS integer) AS l
                         FROM {T_EPISODES_PART}) ep
   LEFT JOIN {config.T_EVENTS} e ON e.branch_id = ep.b AND e.ld_id = ep.l
   WHERE e.ld_id IS NULL)                                                           AS episode_loans_without_event,
  (SELECT count(*) FROM {config.T_EVENTS} WHERE first60_date IS NOT NULL)          AS events_ever60""", "check")
        r = {k: int(v) for k, v in df.iloc[0].items()}
        match = (r["events_loans"] == r["summary_distinct_loans"] and r["events_n_snap"] == r["summary_n_snap"]
                 and r["episode_loans_without_event"] == 0)
        st.save_result(df.T.reset_index().rename(columns={"index": "metric", 0: "value"}), "check")
        st.note = f"match={match}; " + "; ".join(f"{k}={v}" for k, v in r.items())
        append_conclusion(
            f"## S05c — проверка склейки T1 перед удалением промежуточных таблиц\n"
            f"- Запуск: {st.run_id}, {st.started}\n"
            f"- Что проверяли: кредитов в `pd_loan_events` = разных ключей в `pd_t1_summary_part`; "
            f"сумма `n_snap` совпадает; у всех эпизодов есть кредит.\n"
            f"- Результат: кредитов {r['events_loans']:,} против {r['summary_distinct_loans']:,}; "
            f"n_snap {r['events_n_snap']:,} против {r['summary_n_snap']:,}; эпизодов без кредита "
            f"{r['episode_loans_without_event']}; кредитов с 60+ {r['events_ever60']:,}.".replace(",", " ") + "\n"
            f"- Критерий: полное совпадение → {'ВЫПОЛНЕН' if match else 'НЕ ВЫПОЛНЕН'}\n"
            f"- Действие: {'удаление таблиц из списка 4a (S05d–S05g)' if match else 'удаление НЕ выполняется, разобраться утром'}.")
        if not match:
            raise StepError("склейка T1 не сошлась — промежуточные таблицы не удаляются")


if __name__ == "__main__":
    main()
