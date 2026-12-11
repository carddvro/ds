"""S20 — проверка перед удалением рабочих таблиц доклейки T1 pd_t1_inc_a / pd_t1_inc_b (правило 4a, пользователь 2026-12-02).

Условия (все): последний запуск run_monthly.py — ok и с загрузкой; в pd_load_log есть строка T1 «loaded» этого запуска,
и её диапазон покрывает дни снимков в pd_t1_inc_a; сумма n_snap в pd_loan_events = сумма в копии до доклейки
(pd_loan_events_bak_<дата запуска>) + сумма n_snap в pd_t1_inc_a; все кредиты куска есть в pd_loan_events.
Результат — строка журнала с match=True/False; удаление — шагами s20a/s20b (common.drop_4a).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from common import Step, StepError, append_conclusion, last_run, parse_args  # noqa: E402


def main():
    import pandas as pd
    args = parse_args(__doc__)
    with Step(__file__, args, {}) as st:
        lm = last_run("run_monthly")
        if not lm or lm["status"] != "ok" or not lm["note"].startswith("load"):
            raise StepError("последний run_monthly.py не успешен или без загрузки — рабочие таблицы не удаляются")
        tag = lm["run_id"][:8]
        log = st.run_query(f"SELECT snap_from, snap_to, rows_loaded FROM {config.T_LOAD_LOG} "
                           f"WHERE run_id = '{lm['run_id']}' AND kind = 'T1' AND status = 'loaded'", "load log T1")
        c = st.run_query(f"""
SELECT (SELECT min(first_v) FROM {config.T_T1_INC_A}) AS inc_from, (SELECT max(last_v) FROM {config.T_T1_INC_A}) AS inc_to,
       (SELECT sum(n_snap) FROM {config.T_T1_INC_A}) AS inc_snap, (SELECT count(*) FROM {config.T_T1_INC_A}) AS inc_a_rows,
       (SELECT count(*) FROM {config.T_T1_INC_B}) AS inc_b_rows,
       (SELECT sum(n_snap) FROM {config.T_EVENTS}) AS ev_snap,
       (SELECT sum(n_snap) FROM {config.T_EVENTS}_bak_{tag}) AS bak_snap,
       (SELECT count(*) FROM (SELECT DISTINCT TRIM(branch) AS b, ld_id FROM {config.T_T1_INC_A}) a
         LEFT JOIN {config.T_EVENTS} e ON e.branch_id = CAST(a.b AS integer) AND e.ld_id = CAST(a.ld_id AS integer)
         WHERE e.ld_id IS NULL) AS missing""", "check").iloc[0]
        inc_from, inc_to = pd.Timestamp(c.inc_from).date(), pd.Timestamp(c.inc_to).date()
        cover = len(log) == 1 and pd.Timestamp(log.snap_from[0]).date() <= inc_from and pd.Timestamp(log.snap_to[0]).date() >= inc_to
        snap_ok = int(c.ev_snap) == int(c.bak_snap) + int(c.inc_snap)
        match = cover and snap_ok and int(c.missing) == 0
        st.note = (f"match={match}; run={lm['run_id']}; inc {inc_from}…{inc_to}; log_cover={cover}; "
                   f"n_snap {c.ev_snap} = {c.bak_snap} + {c.inc_snap}: {snap_ok}; missing_loans={c.missing}; "
                   f"inc_a={c.inc_a_rows}; inc_b={c.inc_b_rows}")
        append_conclusion(
            f"## s20_t1_inc_check — проверка перед удалением рабочих таблиц доклейки T1\n- Запуск: {st.run_id}, {st.started}\n"
            f"- Запуск `run_monthly.py` {lm['run_id']}: ok, с загрузкой. Рабочие таблицы: `{config.T_T1_INC_A}` "
            f"{int(c.inc_a_rows):,} строк, `{config.T_T1_INC_B}` {int(c.inc_b_rows):,} строк; снимки {inc_from}…{inc_to}.".replace(",", " ")
            + f"\n- Журнал загрузок покрывает эти дни: {'да' if cover else '**нет**'}; сумма n_snap в `pd_loan_events` "
            f"= копия до доклейки + кусок ({int(c.ev_snap)} = {int(c.bak_snap)} + {int(c.inc_snap)}): {'да' if snap_ok else '**нет**'}; "
            f"кредитов куска нет в T1: {int(c.missing)}.\n- Итог: " + ("match=True — удаление разрешено." if match else
                                                                      "**match=False — удаление не выполняется.**"))
        if not match:
            raise StepError("проверка рабочих таблиц T1 не сошлась")


if __name__ == "__main__":
    main()
