"""Загрузка и безопасная перезапись таблиц для run_monthly.py (версия 1, пользователь 2026-11-30).

Безопасная перезапись: копия текущей таблицы `<t>_bak_<d|m>_<YYYYMMDD>` (если за сегодня её ещё нет; d — run_daily.py,
m — run_monthly.py, пометку ставит скрипт через BAK_KIND; хранение — bak_retention.py) → новая версия в `<t>_new`
→ проверка числа строк и ключей → подмена (DROP `<t>`, CREATE `<t>` AS SELECT * FROM `<t>_new`, сверка строк, DROP `<t>_new`).
Журнал загрузок project.project.pd_load_log: какой диапазон снимков загружен и когда (только INSERT).
Из Oracle: агрегаты по одному дню снимка (как S02, быстрый T1 — запросы A и B, T2 — способ S06e).
"""
import datetime as dt
import time

import config
from common import StepError, chunk_log, minutes_to_deadline, now, safe_error
from sql.queries import T2_STAGE_COLUMNS, t2_from_stage, t2_stage_day, t2_stage_day_agg, t3
from sql.queries_fast import t1_append_select, t1_events_select, t1fast_a, t1fast_b
from t1_chunks import tip_filter

S = config.PROJECT
DAY_MAX_MIN = 10
BAK_KIND = None           # 'd' (run_daily.py) | 'm' (run_monthly.py); None — старое имя без пометки
T1_A_COLS = "branch, ld_id, client_id, ld_date, kur, first_v, last_v, n_snap, amt_min, amt_max"
T1_B_COLS = "branch, ld_id, dat_delay, ep_first_v, ep_last_v"


# ---------------------------------------------------------------------------------------- таблицы
def exists(st, table):
    name = table.split(".")[-1]
    return int(st.run_query("SELECT count(*) FROM project.information_schema.tables "
                            f"WHERE table_schema = 'project' AND table_name = '{name}'", f"exists {name}").iloc[0, 0]) > 0


def count(st, table, label=""):
    return int(st.run_query(f"SELECT count(*) FROM {table}", label or f"count {table.split('.')[-1]}").iloc[0, 0])


def _keyexpr(key):
    return " || '|' || ".join(f"COALESCE(CAST({k} AS varchar), '∅')" for k in key)


def safe_replace(st, table, build, key, expect_rows=None, keep_old_keys=False, tag=None):
    """build(st, target) создаёт target. Возвращает dict с числом строк. Ошибка проверки — StepError, таблица не тронута."""
    tag = tag or dt.date.today().strftime("%Y%m%d")
    new = f"{table}_new"
    bak = f"{table}_bak_{BAK_KIND}_{tag}" if BAK_KIND else f"{table}_bak_{tag}"
    had = exists(st, table)
    made_bak = False
    if had and not exists(st, bak):
        st.run_statement(f"CREATE TABLE {bak} WITH (format = 'PARQUET') AS SELECT * FROM {table}", f"bak {bak}")
        made_bak = True
    st.run_statement(f"DROP TABLE IF EXISTS {new}", f"drop {new}")
    build(st, new)
    n_new = count(st, new)
    n_old = count(st, table) if had else 0
    dup = n_new - int(st.run_query(f"SELECT count(DISTINCT {_keyexpr(key)}) FROM {new}", "keys new").iloc[0, 0])
    lost = 0
    if keep_old_keys and had:
        on = " AND ".join(f"n.{k} = o.{k}" for k in key)
        lost = int(st.run_query(f"SELECT count(*) FROM {table} o LEFT JOIN {new} n ON {on} WHERE n.{key[0]} IS NULL",
                                "old keys kept").iloc[0, 0])
    errs = []
    if expect_rows is not None and n_new != expect_rows:
        errs.append(f"строк {n_new}, ожидалось {expect_rows}")
    if dup:
        errs.append(f"дублей ключа {dup}")
    if lost:
        errs.append(f"пропало прежних ключей {lost}")
    if n_new == 0:
        errs.append("пустая таблица")
    if errs:
        raise StepError(f"{new}: " + "; ".join(errs) + f" — {table} не подменена")
    if had:
        st.run_statement(f"DROP TABLE {table}", f"drop {table}")
    st.run_statement(f"CREATE TABLE {table} WITH (format = 'PARQUET') AS SELECT * FROM {new}", f"swap {table}")
    n_fin = count(st, table)
    if n_fin != n_new:
        raise StepError(f"после подмены {table}: {n_fin} строк ≠ {n_new}; копия — {new}, до подмены — {bak}")
    st.run_statement(f"DROP TABLE {new}", f"drop {new}")
    return {"table": table, "rows_old": n_old, "rows_new": n_new, "bak": bak if had else "", "bak_made": made_bak}


# ---------------------------------------------------------------------------------------- журнал загрузок
def ensure_load_log(st):
    """Создать pd_load_log; первая строка — исходная загрузка частей 1–4 (диапазон по календарю и T1)."""
    if exists(st, config.T_LOAD_LOG):
        return
    b = st.run_query(f"""
SELECT (SELECT min(v_date) FROM {config.T_CALENDAR}) AS cal_min, (SELECT max(v_date) FROM {config.T_CALENDAR}) AS cal_max,
       (SELECT max(last_v) FROM {config.T_EVENTS}) AS t1_max, (SELECT max(feat_v_date) FROM {config.T_FEATURES}) AS t2_max""",
                     "baseline").iloc[0]
    if not (str(b.cal_max) == str(b.t1_max) == str(b.t2_max)):
        raise StepError(f"исходные данные не согласованы: календарь до {b.cal_max}, T1 до {b.t1_max}, T2 до {b.t2_max}")
    st.run_statement(f"""CREATE TABLE {config.T_LOAD_LOG} (
  run_id varchar, kind varchar, snap_from date, snap_to date, days bigint, rows_loaded bigint,
  status varchar, loaded_at varchar, note varchar) WITH (format = 'PARQUET')""", "create load log")
    for kind in ("T1", "T2", "calendar"):
        log_load(st, "baseline", kind, str(b.cal_min), str(b.cal_max), None, None, "loaded",
                 "исходная загрузка частей 1–4 (S02, S05b, S06d, R01); время загрузки — по logs/run_log.csv")


def log_load(st, run_id, kind, d_from, d_to, days, rows, status, note=""):
    def q(v):
        return "NULL" if v is None else "'" + str(v).replace("'", "''") + "'"

    def dq(v):
        return "NULL" if v is None else f"DATE '{v}'"

    def iq(v):
        return "NULL" if v is None else str(int(v))
    st.run_statement(f"INSERT INTO {config.T_LOAD_LOG} VALUES ({q(run_id)}, {q(kind)}, {dq(d_from)}, {dq(d_to)}, "
                     f"{iq(days)}, {iq(rows)}, {q(status)}, {q(now())}, {q(note)})", f"load log {kind} {status}")


def loaded_ranges(st):
    import pandas as pd
    df = st.run_query(f"SELECT kind, snap_from, snap_to FROM {config.T_LOAD_LOG} WHERE status = 'loaded'", "loaded ranges")
    df["snap_from"] = pd.to_datetime(df.snap_from).dt.date
    df["snap_to"] = pd.to_datetime(df.snap_to).dt.date
    return df


def last_loaded(st):
    """Последний загруженный день — одинаковый для T1, T2 и календаря, иначе стоп."""
    r = loaded_ranges(st)
    last = r.groupby("kind").snap_to.max().to_dict()
    if set(last) != {"T1", "T2", "calendar"} or len(set(last.values())) != 1:
        raise StepError(f"журнал загрузок не согласован: последний день по видам {last} — разобрать вручную")
    return next(iter(last.values())), r


def check_overlap(ranges, d_from, d_to):
    hit = ranges[(ranges.snap_from <= d_to) & (ranges.snap_to >= d_from)]
    if len(hit):
        raise StepError(f"диапазон {d_from}…{d_to} пересекается с уже загруженным: "
                        + "; ".join(f"{r.kind} {r.snap_from}…{r.snap_to}" for r in hit.itertuples()) + " — не гружу")


# ---------------------------------------------------------------------------------------- выбор дней
def choose_days(st, last, today=None):
    """Дни снимков новее last и не позже вчерашнего; проверка объёма ≥ 80% медианы прошлого месяца.
    Возвращает (ok_days DataFrame[v_date, rows_cnt], skipped DataFrame[v_date, rows_cnt, med_prev, share])."""
    import pandas as pd
    today = today or dt.date.today()
    lo, hi = last + dt.timedelta(days=1), today           # [lo, hi) — до вчерашнего включительно
    empty = pd.DataFrame(columns=["v_date", "rows_cnt"])
    if lo >= hi:
        return empty, empty.assign(med_prev=[], share=[])
    oc = st.run_query(f"""
SELECT CAST(v_date AS date) AS v_date, rows_cnt FROM (
  SELECT v_date, count(*) AS rows_cnt FROM {config.SOURCE_TABLE}
  WHERE v_date >= TIMESTAMP '{lo} 00:00:00' AND v_date < TIMESTAMP '{hi} 00:00:00'
  GROUP BY v_date) ORDER BY 1""", "oracle day counts")
    oc["v_date"] = pd.to_datetime(oc.v_date).dt.date
    cal = st.run_query(f"SELECT v_date, rows_cnt FROM {config.T_CALENDAR}", "calendar")
    cal["v_date"] = pd.to_datetime(cal.v_date).dt.date
    ok, skip, known = [], [], cal.copy()
    for r in oc.itertuples():
        pm = (pd.Period(r.v_date, "M") - 1)
        prev = known[[pd.Period(x, "M") == pm for x in known.v_date]]
        med = float(prev.rows_cnt.median()) if len(prev) else float("nan")
        share = r.rows_cnt / med if med == med and med > 0 else float("nan")
        if share == share and share >= config.DAY_MIN_SHARE:
            ok.append({"v_date": r.v_date, "rows_cnt": int(r.rows_cnt)})
            known = pd.concat([known, pd.DataFrame([{"v_date": r.v_date, "rows_cnt": int(r.rows_cnt)}])], ignore_index=True)
        else:
            skip.append({"v_date": r.v_date, "rows_cnt": int(r.rows_cnt), "med_prev": med, "share": share})
    return (pd.DataFrame(ok, columns=["v_date", "rows_cnt"]),
            pd.DataFrame(skip, columns=["v_date", "rows_cnt", "med_prev", "share"]))


# ---------------------------------------------------------------------------------------- загрузка по дням
def _day_insert(st, sql, label, day, kind):
    for attempt in (1, 2):
        if minutes_to_deadline() <= 0:
            raise StepError(f"наступил крайний срок {config.DEADLINE}, остановка перед {kind} {day}")
        c_started, c_t0 = now(), time.time()
        try:
            n, sec = st.run_statement(sql, label, max_minutes=DAY_MAX_MIN)
            chunk_log(st, c_started, c_t0, "ok", n or 0, {"kind": kind, "day": str(day), "attempt": attempt}, f"{sec}s")
            return n or 0
        except Exception as e:
            err = safe_error(e)
            chunk_log(st, c_started, c_t0, "failed", None, {"kind": kind, "day": str(day), "attempt": attempt}, err)
            print(f"  {kind} {day}: попытка {attempt} упала: {err}", flush=True)
            if attempt == 2:
                raise StepError(f"{kind} за {day} упал два раза подряд: {err}")


def load_t1_days(st, days):
    """Запросы A и B быстрого T1 по каждому дню в рабочие таблицы pd_t1_inc_a / pd_t1_inc_b (пересоздаются)."""
    for t, q, cols in [(config.T_T1_INC_A, t1fast_a, T1_A_COLS), (config.T_T1_INC_B, t1fast_b, T1_B_COLS)]:
        st.run_statement(f"DROP TABLE IF EXISTS {t}", f"drop {t}")
        st.run_statement(f"CREATE TABLE {t} WITH (format = 'PARQUET') AS {q('2000-01-01', '2000-01-02')} WITH NO DATA",
                         f"create {t} (no data)")
    rows = {"A": 0, "B": 0}
    for d in days:
        d1 = d + dt.timedelta(days=1)
        rows["A"] += _day_insert(st, f"INSERT INTO {config.T_T1_INC_A} ({T1_A_COLS}) {t1fast_a(str(d), str(d1))}",
                                 f"T1 A {d}", d, "T1A")
        rows["B"] += _day_insert(st, f"INSERT INTO {config.T_T1_INC_B} ({T1_B_COLS}) {t1fast_b(str(d), str(d1))}",
                                 f"T1 B {d}", d, "T1B")
    return rows


def t1_new_rel():
    return f"({t1_events_select(config.T_T1_INC_A, config.T_T1_INC_B)})"


def t1_chunk_check_sql():
    """Проверка куска T1 до доклейки. 02.12: sum(n_snap) без префикса был неоднозначен (n и o) — запуск упал."""
    return f"""
WITH n AS {t1_new_rel()}
SELECT (SELECT count(*) FROM {config.T_EVENTS}) AS old_loans,
       (SELECT sum(n_snap) FROM {config.T_EVENTS}) AS old_snap,
       count(*) AS chunk_loans, sum(n.n_snap) AS chunk_snap,
       count_if(o.ld_id IS NULL) AS new_keys,
       (SELECT sum(n_snap) FROM {config.T_T1_INC_A}) AS a_snap
FROM n LEFT JOIN {config.T_EVENTS} o ON o.branch_id = n.branch_id AND o.ld_id = n.ld_id"""


def t1_append_ctas(target):
    return f"CREATE TABLE {target} WITH (format = 'PARQUET') AS {t1_append_select(config.T_EVENTS, t1_new_rel())}"


def append_t1(st):
    """pd_loan_events ← доклейка нового куска (A/B по новым дням). Проверки: кредитов = старые + новые ключи;
    сумма n_snap = старая + новый кусок."""
    new_rel = t1_new_rel()
    chk = st.run_query(t1_chunk_check_sql(), "T1 chunk check").iloc[0]
    if int(chk.chunk_snap) != int(chk.a_snap):
        raise StepError(f"T1: n_snap куска {chk.chunk_snap} ≠ сумме A {chk.a_snap}")
    expect = int(chk.old_loans) + int(chk.new_keys)
    res = safe_replace(st, config.T_EVENTS, lambda s, t: s.run_statement(
        t1_append_ctas(t), f"create {t}"),
        key=("branch_id", "ld_id"), expect_rows=expect, keep_old_keys=True)
    snap = int(st.run_query(f"SELECT sum(n_snap) FROM {config.T_EVENTS}", "T1 n_snap").iloc[0, 0])
    if snap != int(chk.old_snap) + int(chk.chunk_snap):
        raise StepError(f"T1: сумма n_snap {snap} ≠ {chk.old_snap} + {chk.chunk_snap} (таблица уже подменена; "
                        f"прежняя — {res['bak']})")
    res.update(chunk_loans=int(chk.chunk_loans), new_keys=int(chk.new_keys), n_snap_old=int(chk.old_snap),
               n_snap_chunk=int(chk.chunk_snap), n_snap_new=snap)
    return res


def load_t2_days(st, days):
    """T2 способом S06e по каждому новому дню: kur 19 — окно 7 дней от ld_date, kur 11 — 31 день."""
    tipf = tip_filter(False)
    t = config.T_T2_INC_STAGE
    st.run_statement(f"DROP TABLE IF EXISTS {t}", f"drop {t}")
    st.run_statement(f"CREATE TABLE {t} WITH (format = 'PARQUET') AS "
                     f"{t2_stage_day('2000-01-01', '2000-01-02', '2000-01-01', '2000-01-02', tipf)} WITH NO DATA",
                     f"create {t} (no data)")
    rows = 0
    for d in days:
        d1 = d + dt.timedelta(days=1)
        ld_hi = (dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1))   # как в S06d: до начала следующего месяца
        for kur, win in config.T2_WINDOW.items():
            ld_lo = d - dt.timedelta(days=win)
            rows += _day_insert(st, f"INSERT INTO {t} ({T2_STAGE_COLUMNS.replace(chr(10), ' ')}) "
                                + t2_stage_day_agg(str(d), str(d1), str(ld_lo), str(ld_hi), tipf, kur_list=kur, max_lag=win),
                                f"T2 kur {kur} {d}", d, f"T2k{kur}")
    return rows


def new_features_sql():
    """Признаки только для ключей, которых ещё нет в pd_loan_features: первый снимок в окне (kur 19 — 7, kur 11 — 31 день),
    те же преобразования и маппинг product_id, что в T2 (sql.queries.t2_from_stage)."""
    q = t2_from_stage(config.T_T2_INC_STAGE)
    head = q.split("),", 1)[0]
    assert head.startswith("WITH s7 AS (SELECT * FROM")
    w = " OR ".join(f"(s.kur = '{k}' AND s.v_date <= date_add('day', {v}, s.ld_date))" for k, v in config.T2_WINDOW.items())
    s7 = (f"WITH s7 AS (SELECT s.* FROM {config.T_T2_INC_STAGE} s LEFT JOIN {config.T_FEATURES} fx "
          f"ON fx.branch_id = s.branch_id AND fx.ld_id = s.ld_id "
          f"WHERE fx.ld_id IS NULL AND s.ld_date >= DATE '{config.COHORT_START}' AND ({w})")
    return s7 + q[len(head):]


def append_t2(st):
    n_new = int(st.run_query(f"SELECT count(*) FROM ({new_features_sql()}) x", "T2 new keys").iloc[0, 0])
    n_old = count(st, config.T_FEATURES)
    res = safe_replace(st, config.T_FEATURES, lambda s, t: s.run_statement(
        f"CREATE TABLE {t} WITH (format = 'PARQUET') AS SELECT * FROM {config.T_FEATURES} UNION ALL "
        f"SELECT * FROM ({new_features_sql()}) x", f"create {t}"),
        key=("branch_id", "ld_id"), expect_rows=n_old + n_new, keep_old_keys=True)
    res["new_keys"] = n_new
    return res


def append_calendar(st, ok_days):
    """Новые дни → pd_snap_counts (дописать) и pd_snap_calendar (пересобрать из counts, как S02 build)."""
    vals = ", ".join(f"(DATE '{r.v_date}', CAST({int(r.rows_cnt)} AS bigint))" for r in ok_days.itertuples())
    n_c = count(st, config.T_SNAP_COUNTS)
    rc = safe_replace(st, config.T_SNAP_COUNTS, lambda s, t: s.run_statement(
        f"CREATE TABLE {t} WITH (format = 'PARQUET') AS SELECT v_date, rows_cnt FROM {config.T_SNAP_COUNTS} "
        f"UNION ALL SELECT v_date, rows_cnt FROM (VALUES {vals}) AS x(v_date, rows_cnt)", f"create {t}"),
        key=("v_date",), expect_rows=n_c + len(ok_days), keep_old_keys=True)
    n_k = count(st, config.T_CALENDAR)
    rk = safe_replace(st, config.T_CALENDAR, lambda s, t: s.run_statement(f"""
CREATE TABLE {t} WITH (format = 'PARQUET') AS
SELECT v_date, rows_cnt,
       row_number() OVER (ORDER BY v_date) AS snap_idx,
       date_diff('day', lag(v_date) OVER (ORDER BY v_date), v_date) - 1 AS missing_days_before
FROM (SELECT v_date, sum(rows_cnt) AS rows_cnt FROM {config.T_SNAP_COUNTS} GROUP BY v_date)""", f"create {t}"),
        key=("v_date",), expect_rows=n_k + len(ok_days), keep_old_keys=True)
    return rc, rk


def load_new_days(st, on_writes_begin=None):
    """Загрузка новых дней снимков (общая для run_monthly.py и run_daily.py, часть 7, C0):
    журнал → выбор дней → T1 (A/B по дням, доклейка) → T2 (новые ключи) → календарь; каждая часть — строка pd_load_log.
    on_writes_begin() вызывается перед первой записью в постоянные таблицы (pd_loan_events и далее).
    Возвращает dict: last_before, skipped, days, (range, t1_new_keys, t1_loans, t2_new_keys, features, minutes)."""
    t0 = time.time()
    ensure_load_log(st)
    last, ranges = last_loaded(st)
    ok, skip = choose_days(st, last)
    for r in skip.itertuples():
        log_load(st, st.run_id, "check", r.v_date, r.v_date, 1, r.rows_cnt, "skipped",
                 f"строк {r.rows_cnt}, медиана прошлого месяца {r.med_prev:.0f}, доля {r.share:.3f} < "
                 f"{config.DAY_MIN_SHARE}")
    load = {"last_before": str(last), "skipped": [str(x) for x in skip.v_date], "days": len(ok)}
    if len(ok):
        d_from, d_to = min(ok.v_date), max(ok.v_date)
        check_overlap(ranges, d_from, d_to)
        days = list(ok.v_date)
        rows1 = load_t1_days(st, days)                 # только рабочие таблицы pd_t1_inc_a/b
        if on_writes_begin:
            on_writes_begin()
        r1 = append_t1(st)
        log_load(st, st.run_id, "T1", d_from, d_to, len(days), rows1["A"],
                 "loaded", f"новых кредитов {r1['new_keys']}; n_snap +{r1['n_snap_chunk']}")
        rows2 = load_t2_days(st, days)
        r2 = append_t2(st)
        log_load(st, st.run_id, "T2", d_from, d_to, len(days), rows2, "loaded",
                 f"новых ключей с признаками {r2['new_keys']}")
        append_calendar(st, ok)
        log_load(st, st.run_id, "calendar", d_from, d_to, len(days), int(ok.rows_cnt.sum()), "loaded",
                 f"пропущено дней {len(skip)}")
        load.update(range=f"{d_from}…{d_to}", t1_new_keys=r1["new_keys"], t1_loans=r1["rows_new"],
                    t2_new_keys=r2["new_keys"], features=r2["rows_new"])
    load["minutes"] = round((time.time() - t0) / 60, 2)
    return load


def last_load_at(st):
    """Время (loaded_at) последней строки «loaded» в pd_load_log — для решения run_monthly.py."""
    v = st.run_query(f"SELECT max(loaded_at) FROM {config.T_LOAD_LOG} WHERE status = 'loaded'", "last loaded_at").iloc[0, 0]
    return None if v is None else dt.datetime.strptime(str(v), "%Y-%m-%d %H:%M:%S")


def model_decision(new_days, last_load, last_train):
    """Правило C0 (часть 7): есть новые дни → загрузка и модель; новых дней нет, но последняя загрузка в журнале новее
    последней сборки pd_train → модель без загрузки; иначе — нечего делать."""
    if new_days:
        return "load+model"
    if last_load is not None and (last_train is None or last_load > last_train):
        return "model"
    return "nothing"


def rebuild_t3(st, expect_rows=None):
    return safe_replace(st, config.T_TRAIN, lambda s, t: s.run_statement(t3(True, t), f"create {t}"),
                        key=("branch_id", "ld_id"), expect_rows=expect_rows, keep_old_keys=True)
