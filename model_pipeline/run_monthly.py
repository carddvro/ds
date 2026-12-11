"""Ежемесячный запуск версии 1 модели NPL (ever60@MOB3), пользователь 2026-11-30.

  py run_monthly.py --profile warehouse            # загрузка новых снимков + T3 + бэктест + обучение + прогноз
  py run_monthly.py --profile warehouse --no-load  # без загрузки T1/T2 (на текущих данных)
  --deadline "YYYY-MM-DD HH:MM:SS" — крайний срок запуска (иначе config.DEADLINE)
  py run_monthly.py --profile warehouse --check-decision   # только решение, без записи в базу (часть 7, C0)

Часть 7, C0 (2026-12-02): загрузка вынесена в monthly_lib.load_new_days (её же вызывает run_daily.py). Если новых снимков
нет, но последняя загрузка в pd_load_log новее последней сборки pd_train (окончание последнего успешного run_monthly.py),
загрузка пропускается и делается T3 → бэктест → модель → прогноз; если и этого нет — запись «нечего делать» и выход.

Загрузка (без --no-load):
  1) журнал project.project.pd_load_log: последний загруженный день (одинаковый для T1, T2, календаря, иначе стоп);
  2) дни снимков новее последнего загруженного и не позже вчерашнего; объём дня ≥ 80% медианы прошлого месяца,
     иначе день пропускается и записывается в журнал (status = skipped); диапазон, пересекающийся с загруженным, — стоп;
  3) T1: запросы A и B быстрого T1 по каждому дню → доклейка к pd_loan_events (min/max/сумма, last_dpd из нового куска,
     новые кредиты — добавить); проверки: кредитов = старые + новые ключи, сумма n_snap = старая + кусок;
  4) T2 способом S06e по каждому дню: kur 19 — окно 7 дней, kur 11 — 31 день; только ключи, которых нет в pd_loan_features;
  5) новые дни — в pd_snap_counts и pd_snap_calendar.
Дальше всегда: T3 целиком → бэктест (для c_p90) → обучение на всех созревших когортах → прогноз (model/monthly_model.py).
Конфигурация версии 1 фиксирована (config.MODEL_V1, TH_V1, C_QUANTILE_V1); правило «неопределённо» — cm.uncertain_rule.
Каждая таблица перезаписывается безопасно (monthly_lib.safe_replace: _bak_m_<дата> → _new → проверка → подмена).
Данные по кредитам — только в памяти и в project; в results/ и CONCLUSIONS_model.md — агрегаты по когортам.
"""
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "model"))
import config  # noqa: E402
import monthly_lib as ml  # noqa: E402
import common_model as cm  # noqa: E402
import monthly_model as mm  # noqa: E402
from common import Step, parse_args, read_run_log  # noqa: E402
import datetime as _dt  # noqa: E402


def extra(p):
    p.add_argument("--no-load", action="store_true", help="не загружать T1 и T2 (модель на текущих данных)")
    p.add_argument("--deadline", default="", help="крайний срок этого запуска 'YYYY-MM-DD HH:MM:SS' (вместо config.DEADLINE)")
    p.add_argument("--check-decision", action="store_true",
                   help="только показать решение (загрузка+модель / модель / нечего делать), ничего не писать в базу")


def last_train_at():
    """Время последней сборки pd_train = окончание последнего успешного run_monthly.py (logs/run_log.csv)."""
    rows = [r for r in read_run_log() if r["script"] == "run_monthly" and r["status"] == "ok"
            and r["note"].startswith(("load;", "no_load;"))]        # запуски, собравшие модель (не check-decision/nothing)
    return max((_dt.datetime.strptime(r["finished_at"], "%Y-%m-%d %H:%M:%S") for r in rows), default=None)


def check_decision(st):
    """Режим проверки C0 без записи в базу: только SELECT. Решение для текущего состояния и для двух модельных случаев:
    (а) есть загрузка после модели (время сборки сдвинуто на минуту раньше последней загрузки) и
    (б) нет ничего нового (время сборки — на минуту позже последней загрузки)."""
    last, _ = ml.last_loaded(st)
    ok, skip = ml.choose_days(st, last)
    ll, lt = ml.last_load_at(st), last_train_at()
    one = _dt.timedelta(minutes=1)
    cases = [("текущее состояние", len(ok) > 0, ll, lt),
             ("(а) загрузка после модели, новых снимков нет", False, ll, ll - one),
             ("(б) нет ничего нового", False, ll, ll + one),
             ("(в) есть новые снимки", True, ll, ll + one)]
    out = []
    for name, nd, a, b in cases:
        dec = ml.model_decision(nd, a, b)
        out.append(f"{name}: новых дней {len(ok) if name == 'текущее состояние' else int(nd)}, последняя загрузка {a}, "
                   f"сборка pd_train {b} → {dec}")
        print(out[-1], flush=True)
    st.note = "check-decision (без записи): " + " | ".join(out)


def main():
    ml.BAK_KIND = "m"                       # копии перед перезаписью — <таблица>_bak_m_<дата>, хранятся все
    import datetime as _dt
    import pandas as pd
    args = parse_args(__doc__, extra)
    if args.deadline:
        _dt.datetime.strptime(args.deadline, "%Y-%m-%d %H:%M:%S")
        config.DEADLINE = args.deadline          # common.minutes_to_deadline читает config.DEADLINE при каждом запросе
    with Step(__file__, args, {"no_load": args.no_load, "model": "v1"}) as st:
        if args.check_decision:
            check_decision(st)
            return
        ml.ensure_load_log(st)
        load = {"mode": "без загрузки (--no-load)" if args.no_load else "с загрузкой"}
        if not args.no_load:
            load.update(ml.load_new_days(st))
            if not load["days"]:
                # часть 7, C0: после ежедневных загрузок (run_daily.py) новые снимки уже в T1/T2 — модель всё равно нужна
                ll, lt = ml.last_load_at(st), last_train_at()
                dec = ml.model_decision(False, ll, lt)
                load["decision"] = dec
                print(f"новых дней снимков нет; последняя загрузка {ll}, последняя сборка pd_train {lt} → {dec}", flush=True)
                if dec == "nothing":
                    st.note = f"nothing: новых снимков нет, последняя загрузка {ll} не новее сборки pd_train {lt}"
                    cm.append_model_conclusion(
                        f"## Ежемесячный запуск версии 1 — {st.started[:10]}\n- Запуск: {st.run_id}, {st.started} "
                        f"(`run_monthly.py`)\n- Нечего делать: новых снимков нет (последний загруженный день "
                        f"{load['last_before']}), последняя загрузка в `pd_load_log` ({ll}) не новее последней сборки "
                        f"`pd_train` ({lt}). Модель не пересчитывалась.\n")
                    return
                load["mode"] = (f"без новой загрузки — снимки по {load['last_before']} загружены ежедневными запусками "
                                f"`run_daily.py` после последней сборки модели ({lt})")

        max_v = pd.Timestamp(st.run_query(f"SELECT max(v_date) FROM {config.T_CALENDAR}", "max v_date").iloc[0, 0]).date()
        P = mm.periods(max_v)
        print(f"последний снимок {max_v}; созревшие ≤ {P['matured_last']}; holdout {P['holdout'][0]}…{P['holdout'][-1]}; "
              f"прогноз {P['forecast'][0]}…{P['forecast'][-1]}", flush=True)
        rt3 = ml.rebuild_t3(st)

        df = cm.load_train(st)
        coh = mm.cohort_table(st, df)
        bt = mm.backtest(df, coh, P, log=lambda s: print(s, flush=True))
        cfin = mm.final_c(bt)
        fc, ps = mm.forecast(df, coh, P, cfin)
        del df

        btw = bt[mm.BT_COLS].copy()
        btw["cohort"] = btw.cohort.astype(str)
        ml.safe_replace(st, cm.T_BACKTEST, lambda s, t: cm.write_table(s, t, btw, mm.BT_TYPES),
                        key=("product_id", "cohort"), expect_rows=len(btw))
        ml.safe_replace(st, cm.T_FORECAST, lambda s, t: cm.write_table(s, t, fc, mm.FC_TYPES),
                        key=("product_id", "cohort"), expect_rows=len(fc))
        st.save_result(fc.round(6), "forecast", show=30)
        st.save_result(btw.round(6), "backtest", show=0)
        if not ps.empty:
            st.save_result(ps.round(4), "psi", show=0)
        st.rows = len(fc)
        st.note = (f"{'no_load' if args.no_load else 'load'}; max_v={max_v}; matured_last={P['matured_last']}; "
                   f"train={rt3['rows_new']}; forecast_rows={len(fc)}; "
                   + "; ".join(f"c{p}={v['c']:.4f}" for p, v in cfin.items()))

        show = fc.copy()
        show["прогноз, %"] = (100 * show.pred).map(cm.fmt)
        show["95% интервал, %"] = [f"{cm.fmt(100 * a)}–{cm.fmt(100 * b)}" for a, b in zip(show.lo, show.hi)]
        show["th, %"] = (100 * show.th).map(cm.fmt)
        show["P(D > th)"] = show.p_above_th.map(cm.fmt)
        show["с признаками"] = [f"{cm.fmt(100 * s, 1)}%" if s == s else "" for s in show.feat_share]
        show["флаги"] = [", ".join(x for x in [("мало данных" if sm else ""), ("неполный месяц" if inc else ""), fl,
                                              ("сильный сдвиг: " + pz) if pz else ""] if x)
                         for sm, inc, fl, pz in zip(show.small, show.incomplete, show.interval_flag, show.psi_strong)]
        ctab = "\n".join(f"| {cm.PRODUCTS[p]} | {config.MODEL_V1[p]} | {cm.fmt(v['c'], 3)} ({v['src']}, {v['cohorts']} когорт) | "
                         f"{cm.fmt(100 * config.TH_V1[p])}% |" for p, v in cfin.items())
        ld = (f"- Загрузка: {load['mode']}." + (
            f" Последний загруженный день был {load.get('last_before')}; загружено дней {load.get('days', 0)}"
            + (f" ({load['range']}): новых кредитов в T1 {cm.thn(load['t1_new_keys'])}, новых ключей с признаками "
               f"{cm.thn(load['t2_new_keys'])}" if load.get("range") else "")
            + (f"; пропущено по объёму: {', '.join(load['skipped'])}" if load.get("skipped") else "") + "."
            if not args.no_load else "") + "\n")
        cm.append_model_conclusion(
            f"## Ежемесячный запуск версии 1 — {st.started[:10]}\n- Запуск: {st.run_id}, {st.started} (`run_monthly.py"
            f"{' --no-load' if args.no_load else ''}`)\n" + ld
            + f"- Последний снимок {max_v}: созревшие когорты ≤ {P['matured_last']}, holdout {P['holdout'][0]}…"
              f"{P['holdout'][-1]}, dev ≤ {P['dev_last']}, прогноз {P['forecast'][0]}…{P['forecast'][-1]}"
              + (f" ({P['incomplete']} — неполный месяц)" if P["incomplete"] is not None else "") + ".\n"
            f"- `pd_train` пересобрана: {cm.thn(rt3['rows_new'])} строк (было {cm.thn(rt3['rows_old'])}). "
            f"Бэктест — `{cm.T_BACKTEST}` ({len(btw)} строк), прогноз — `{cm.T_FORECAST}` ({len(fc)} строк).\n\n"
            "| продукт | модель | c_p90 | th (версия 1) |\n|---|---|---|---|\n" + ctab + "\n\n"
            + cm.md_table(show[["product", "cohort", "n", "с признаками", "прогноз, %", "95% интервал, %", "th, %",
                                "P(D > th)", "light", "флаги"]].rename(columns={"product": "продукт", "cohort": "когорта",
                                                                               "light": "светофор"}))
            + "\n\n- «с признаками» — доля выдач Mortgage с признаками от T1: у свежих ипотек признаки появятся в следующих "
              "запусках (первый снимок может прийти до 31 дня после выдачи).\n")


if __name__ == "__main__":
    main()
