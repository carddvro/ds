"""Ежедневная загрузка новых снимков (часть 7, C0, 2026-12-02): только загрузка, без модели.

  py run_daily.py --profile warehouse

Новые дни снимков → T1 (доклейка pd_loan_events) → T2 (новые ключи pd_loan_features) → календарь — тем же кодом
(monthly_lib.load_new_days) и с тем же журналом pd_load_log, что run_monthly.py. pd_train, pd_backtest, pd_forecast
не трогаются; модель пересчитывает run_monthly.py (он увидит, что загрузка новее сборки pd_train).

Крайний срок — 60 минут от старта (config.DEADLINE этого процесса подменяется; общий срок на ежедневный запуск не действует).
Остановки:
  - нет новых снимков (в 07:30 снимка за вчера ещё нет, выходные) — не ошибка, status ok, note «nothing»;
  - предыдущий запуск загрузки (run_daily.py или run_monthly.py) упал после начала записи в постоянные таблицы или
    оборвался без финиша — не грузить вслепую: status failed, разобрать по pd_load_log и копиям _bak_;
  - загрузка шла дольше 10 минут — флаг logs/run_daily_STOP: следующие запуски не грузят, пока пользователь его не уберёт.
Копии перед перезаписью — `<таблица>_bak_d_<дата>`. После успешной загрузки — хранение копий (bak_retention.py, решение
пользователя 2026-12-03): ежедневные копии старше двух последних загрузок удаляются (проверка → DROP → строка журнала);
ежемесячные и неопределённые не трогаются. Ошибка очистки не делает загрузку неуспешной.
"""
import datetime as dt
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
import bak_retention  # noqa: E402
import monthly_lib as ml  # noqa: E402
from common import LOGS, Step, StepError, chunk_log, now, parse_args, read_run_log  # noqa: E402

RUN_MINUTES = 60          # крайний срок одного запуска
LOAD_ALERT_MIN = 10       # дольше — стоп и сообщение
STOP_FILE = LOGS / "run_daily_STOP"
WRITES_MARK = "writes_begin"


def previous_load_problem(exclude=""):
    """Текст проблемы, если предыдущий запуск загрузки нельзя считать завершённым, иначе None."""
    rows = [r for r in read_run_log() if r["script"] in ("run_daily", "run_monthly", "run_daily:chunk")]
    runs = {}
    for r in rows:
        if r["run_id"] == exclude:
            continue
        d = runs.setdefault(r["run_id"], {"script": r["script"].split(":")[0], "status": set(), "mark": False,
                                          "started": r["started_at"]})
        if r["script"].endswith(":chunk"):
            d["mark"] |= r["status"] == "stage" and r["note"] == WRITES_MARK
        else:
            d["status"].add(r["status"])
    if not runs:
        return None
    rid, last = max(runs.items(), key=lambda kv: kv[1]["started"])
    if "ok" in last["status"]:
        return None
    if "failed" in last["status"]:
        if last["script"] == "run_daily" and not last["mark"]:
            return None                      # упал до записи в постоянные таблицы — состояние целое
        return f"предыдущий запуск {last['script']} {rid} упал" + (" после начала записи" if last["mark"] else "")
    return f"предыдущий запуск {last['script']} {rid} не завершён (нет строки финиша)"


def extra(p):
    p.add_argument("--run-minutes", type=float, default=RUN_MINUTES, help="крайний срок запуска, минут от старта")


def main():
    args = parse_args(__doc__, extra)
    ml.BAK_KIND = "d"
    config.DEADLINE = (dt.datetime.now() + dt.timedelta(minutes=args.run_minutes)).strftime("%Y-%m-%d %H:%M:%S")
    with Step(__file__, args, {"deadline": config.DEADLINE}) as st:
        if STOP_FILE.exists():
            raise StepError(f"флаг {STOP_FILE.name}: прошлая загрузка шла дольше {LOAD_ALERT_MIN} мин — ждёт решения "
                            "пользователя (удалить флаг после разбора)")
        prob = previous_load_problem(exclude=st.run_id)      # свой «started» уже в журнале — его не считаем
        if prob:
            raise StepError(prob + " — не грузить вслепую: разобрать по pd_load_log и копиям _bak_")

        def mark():
            chunk_log(st, now(), time.time(), "stage", None, {}, WRITES_MARK)

        load = ml.load_new_days(st, on_writes_begin=mark)
        if not load["days"]:
            st.note = (f"nothing: новых снимков нет (последний загруженный {load['last_before']}"
                       + (f"; пропущено по объёму {','.join(load['skipped'])}" if load["skipped"] else "")
                       + f"); {load['minutes']} мин")
            return
        st.rows = load["days"]
        st.note = (f"loaded {load['range']}: дней {load['days']}, T1 новых кредитов {load['t1_new_keys']}, "
                   f"T2 новых ключей {load['t2_new_keys']}; загрузка {load['minutes']} мин"
                   + (f"; пропущено по объёму {','.join(load['skipped'])}" if load["skipped"] else ""))
        if load["minutes"] > LOAD_ALERT_MIN:
            STOP_FILE.write_text(f"{now()} run {st.run_id}: загрузка {load['minutes']} мин > {LOAD_ALERT_MIN}\n",
                                 encoding="utf-8")
            st.note += f"; ВНИМАНИЕ: дольше {LOAD_ALERT_MIN} мин — флаг {STOP_FILE.name}, следующие запуски остановлены"
        st.note += "; " + bak_retention.apply_safely(st)


if __name__ == "__main__":
    main()
