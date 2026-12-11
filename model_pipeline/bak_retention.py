"""Хранение копий `_bak_` (часть 7, решения пользователя 2026-12-03 и 2026-12-07).

Правило:
  - копии от двух последних ежедневных загрузок (run_daily.py) хранятся, более старые ежедневные удаляются;
  - все копии перед ежемесячными запусками (run_monthly.py) хранятся;
  - копии называются `<таблица>_bak_d_<YYYYMMDD>` (ежедневные) и `<таблица>_bak_m_<YYYYMMDD>` (ежемесячные);
  - старая копия без пометки (`<таблица>_bak_<YYYYMMDD>`) относится к запуску по времени создания: время первого
    снимка Iceberg копии (`"<копия>$snapshots"`, committed_at) должно попасть в интервал [старт, финиш] ровно одного
    запуска из logs/run_log.csv (время сервера переводится на часы ПК по измеренному расхождению, допуск 30 с;
    запуск без строки финиша идёт до своей последней строки в журнале), и этот запуск — run_daily (→ ежедневная) или run_monthly (→ ежемесячная); дата в имени
    должна совпасть с датой запуска. Иначе (ни одного запуска, несколько, другой скрипт) — «не определена»:
    не трогается, записывается в журнал;
  - таблицы версий (`*_v1`, `*_v2`, `*_model_v1`) не трогаются никогда.
Удаление — в конце run_daily.py, только после успешной загрузки: проверка → DROP → строка журнала на каждую копию.

  py bak_retention.py --profile warehouse --inventory            только чтение: список копий, класс, причина, план
  py bak_retention.py --profile warehouse --inventory --next-load 2026-12-08
                                                           то же + что удалит следующий run_daily.py (ничего не удаляет)
  py bak_retention.py --profile warehouse --fix-legacy           копии без пометки: отнесённые — переименовать
                                                           (CREATE AS SELECT → сверка строк → DROP старой), затем
                                                           удалить ежедневные старше двух последних загрузок
"""
import datetime as dt
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
from common import Step, StepError, chunk_log, now, parse_args, read_run_log, safe_error  # noqa: E402

KEEP_DAILY = 2
NAME_RE = re.compile(r"^(?P<base>pd_[a-z0-9_]+?)_bak_(?:(?P<kind>[dm])_)?(?P<date>\d{8})$")
VERSION_RE = re.compile(r"_v\d+(_|$)")
CREATORS = {"run_daily": "daily", "run_monthly": "monthly"}
TS = "%Y-%m-%d %H:%M:%S"


def list_baks(st):
    """[(name, base, kind 'd'|'m'|None, date)] — все копии `_bak_` в project, кроме таблиц версий."""
    df = st.run_query("SELECT table_name FROM project.information_schema.tables "
                      "WHERE table_schema = 'project' AND table_name LIKE 'npl%bak%'", "list _bak_")
    out = []
    for name in sorted(df.table_name):
        m = NAME_RE.match(name)
        if not m or VERSION_RE.search(m["base"]):
            continue
        out.append((name, m["base"], m["kind"], dt.datetime.strptime(m["date"], "%Y%m%d").date()))
    return out


def created_at(st, name):
    """Время создания копии (локальное): первый снимок Iceberg."""
    v = st.run_query(f'SELECT to_unixtime(min(committed_at)) FROM {config.PROJECT}."{name}$snapshots"',
                     f"created {name}").iloc[0, 0]
    return None if v is None else dt.datetime.fromtimestamp(float(v)).replace(microsecond=0)


def run_windows(rows=None):
    """{run_id: (script, start, end, finished)} по журналу. Запуск без строки финиша (оборвался) считается идущим
    до своей последней строки в журнале (включая строки кусков)."""
    out = {}
    for r in rows if rows is not None else read_run_log():
        if not r["started_at"]:
            continue
        rid = r["run_id"]
        start = dt.datetime.strptime(r["started_at"], TS)
        last = dt.datetime.strptime(r["finished_at"], TS) if r.get("finished_at") else start
        script, a, b, fin = out.get(rid, (r["script"].split(":")[0], start, start, False))
        if r["script"].endswith(":chunk"):
            out[rid] = (script, a, max(b, last), fin)
        else:
            out[rid] = (script, min(a, start), max(b, last), fin or bool(r.get("finished_at")))
    return out


def clock_skew(st):
    """Часы сервера Trino минус часы ПК, секунд (2026-12-07: −99,8 с)."""
    t0 = time.time()
    srv = float(st.run_query("SELECT to_unixtime(now())", "server now").iloc[0, 0])
    return srv - (t0 + time.time()) / 2


SKEW_TOL = dt.timedelta(seconds=30)


def attribute(created, name_date, windows):
    """(класс, причина) для копии без пометки; created — уже по часам ПК."""
    if created is None:
        return "unknown", "нет снимков Iceberg — время создания неизвестно"
    hits = [(rid, s, a, b) for rid, (s, a, b, _) in windows.items() if a - SKEW_TOL <= created <= b + SKEW_TOL]
    if len(hits) != 1:
        who = ", ".join(f"{s} {rid}" for rid, s, *_ in hits) or "ни одного запуска"
        return "unknown", f"создана {created:%Y-%m-%d %H:%M:%S}; в это время: {who} — однозначно не отнести"
    rid, script, a, _ = hits[0]
    if script not in CREATORS:
        return "unknown", f"создана {created:%Y-%m-%d %H:%M:%S} во время {script} {rid} — не загрузка и не модель"
    if a.date() != name_date:
        return "unknown", f"создана во время {script} {rid}, но дата в имени {name_date} ≠ дате запуска"
    return CREATORS[script], f"создана {created:%Y-%m-%d %H:%M:%S} во время {script} {rid}"


def classify(st, baks, rows=None):
    """[(name, base, date, класс daily|monthly|unknown, причина)]."""
    windows = run_windows(rows)
    skew = None
    out = []
    for name, base, kind, d in baks:
        if kind:
            out.append((name, base, d, {"d": "daily", "m": "monthly"}[kind], f"пометка _bak_{kind}_"))
            continue
        if skew is None:
            skew = dt.timedelta(seconds=round(clock_skew(st)))
        c = created_at(st, name)
        out.append((name, base, d) + attribute(None if c is None else c - skew, d, windows))
    return out


def plan(classified, keep=KEEP_DAILY, extra_dates=()):
    """(keep_dates, drop): даты ежедневных копий, которые хранятся, и ежедневные копии к удалению."""
    dates = sorted({d for _, _, d, c, _ in classified if c == "daily"} | set(extra_dates), reverse=True)
    keep_dates = set(dates[:keep])
    return keep_dates, [x for x in classified if x[3] == "daily" and x[2] not in keep_dates]


def drop_old_daily(st, cl):
    """Проверка → DROP → строка журнала на каждую копию. Возвращает (keep_dates, dropped, refused)."""
    keep_dates, drop = plan(cl)
    kept_bases = {b for _, b, d, c, _ in cl if c == "daily" and d in keep_dates}
    dropped, refused = [], []
    for name, base, d, _, why in drop:
        t0, started = time.time(), now()
        params = {"table": name, "date": str(d), "keep_dates": sorted(str(x) for x in keep_dates)}
        problem, n_bak = "", None
        if base not in kept_bases:
            problem = "нет хранимой ежедневной копии этой таблицы"
        else:
            n_base = int(st.run_query(f"SELECT count(*) FROM {config.PROJECT}.{base}", f"count {base}").iloc[0, 0])
            n_bak = int(st.run_query(f"SELECT count(*) FROM {config.PROJECT}.{name}", f"count {name}").iloc[0, 0])
            if n_base < n_bak:
                problem = f"в {base} строк {n_base} < {n_bak} в копии"
        if problem:
            refused.append(name)
            chunk_log(st, started, t0, "bak_kept", None, params, f"не удалена: {problem}")
            continue
        st.run_statement(f"DROP TABLE {config.PROJECT}.{name}", f"drop {name}")
        dropped.append(name)
        chunk_log(st, started, t0, "bak_dropped", n_bak, params, f"удалена ежедневная копия ({why})")
    return keep_dates, dropped, refused


def apply(st):
    """Вызывается из run_daily.py после успешной загрузки. Возвращает короткий текст для note."""
    cl = classify(st, list_baks(st))
    keep_dates, dropped, refused = drop_old_daily(st, cl)
    unknown = sum(1 for x in cl if x[3] == "unknown")
    return (f"копии _bak_: удалено {len(dropped)}, не удалено по проверке {len(refused)}, хранятся ежедневные за "
            f"{', '.join(sorted(str(x) for x in keep_dates))}; не определено {unknown}")


def apply_safely(st):
    """Ошибка очистки не делает загрузку неуспешной: записывается отдельной строкой журнала."""
    t0, started = time.time(), now()
    try:
        return apply(st)
    except Exception as e:                                    # noqa: BLE001
        chunk_log(st, started, t0, "bak_failed", None, {}, safe_error(e))
        return f"очистка копий _bak_ не выполнена: {safe_error(e)}"


def rename_legacy(st, cl):
    """Отнесённые копии без пометки → `_bak_d_`/`_bak_m_`: CREATE AS SELECT → сверка строк → DROP старой → журнал.
    Ежедневные, которые всё равно будут удалены, не переименовываются. Возвращает новый список классов."""
    keep_dates, _ = plan(cl)
    out = []
    for name, base, d, c, why in cl:
        if NAME_RE.match(name)["kind"] or c == "unknown" or (c == "daily" and d not in keep_dates):
            out.append((name, base, d, c, why))
            continue
        new = f"{base}_bak_{c[0]}_{d:%Y%m%d}"
        t0, started = time.time(), now()
        params = {"from": name, "to": new, "class": c}
        if int(st.run_query("SELECT count(*) FROM project.information_schema.tables WHERE table_schema = 'project' "
                            f"AND table_name = '{new}'", f"exists {new}").iloc[0, 0]):
            chunk_log(st, started, t0, "bak_kept", None, params, f"не переименована: {new} уже есть")
            out.append((name, base, d, c, why + f"; не переименована: {new} уже есть"))
            continue
        n_old = int(st.run_query(f"SELECT count(*) FROM {config.PROJECT}.{name}", f"count {name}").iloc[0, 0])
        st.run_statement(f"CREATE TABLE {config.PROJECT}.{new} WITH (format = 'PARQUET') AS "
                         f"SELECT * FROM {config.PROJECT}.{name}", f"create {new}")
        n_new = int(st.run_query(f"SELECT count(*) FROM {config.PROJECT}.{new}", f"count {new}").iloc[0, 0])
        if n_new != n_old:
            chunk_log(st, started, t0, "bak_rename_failed", n_new, params, f"строк {n_new} ≠ {n_old}; старая не удалена")
            raise StepError(f"{new}: строк {n_new} ≠ {n_old} в {name} — старая копия оставлена")
        st.run_statement(f"DROP TABLE {config.PROJECT}.{name}", f"drop {name}")
        chunk_log(st, started, t0, "bak_renamed", n_new, params, why)
        out.append((new, base, d, c, why + f"; переименована из {name}"))
    return out


def report(cl, keep_dates, drop):
    for name, base, d, c, why in cl:
        mark = " -> к удалению" if any(x[0] == name for x in drop) else ""
        print(f"{name}\t{c}\t{why}{mark}", flush=True)
    print("хранятся ежедневные за:", ", ".join(sorted(str(x) for x in keep_dates)), flush=True)


def extra(p):
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--inventory", action="store_true", help="только список, классы и план, без изменений")
    g.add_argument("--fix-legacy", action="store_true", help="переименовать отнесённые копии и удалить старые ежедневные")
    p.add_argument("--next-load", help="с --inventory: показать, что удалит загрузка этой даты (YYYY-MM-DD)")


def main():
    args = parse_args(__doc__, extra)
    # свой крайний срок — 60 минут от старта (общий config.DEADLINE на обслуживание копий не действует)
    config.DEADLINE = (dt.datetime.now() + dt.timedelta(minutes=60)).strftime(TS)
    mode = "fix-legacy" if args.fix_legacy else "inventory"
    with Step(__file__, args, {"mode": mode, "next_load": args.next_load}) as st:
        cl = classify(st, list_baks(st))
        if args.fix_legacy:
            cl = rename_legacy(st, cl)
            renamed = sum("переименована из" in x[4] for x in cl)
            keep_dates, dropped, refused = drop_old_daily(st, cl)
            cl = [x for x in cl if x[0] not in dropped]
            report(cl, keep_dates, [])
            st.note = (f"fix-legacy: переименовано {renamed}, удалено {len(dropped)} "
                       f"({', '.join(dropped)}), не удалено по проверке {len(refused)}; "
                       f"не определено {sum(x[3] == 'unknown' for x in cl)}")
        else:
            extra_dates = [dt.date.fromisoformat(args.next_load)] if args.next_load else []
            keep_dates, drop = plan(cl, extra_dates=extra_dates)
            report(cl, keep_dates, drop)
            st.note = (f"inventory{' next-load ' + args.next_load if args.next_load else ''}: копий {len(cl)}; "
                       + ", ".join(f"{k} {sum(x[3] == k for x in cl)}" for k in ("daily", "monthly", "unknown"))
                       + f"; к удалению {len(drop)}: {', '.join(x[0] for x in drop)}")[:500]
        st.rows = len(cl)


if __name__ == "__main__":
    main()
