"""Общие функции шагов: аргументы, подключение, запросы, результаты, журнал.

Учётные данные читаются только через db_profiles.load_profile; значения
никогда не печатаются и не пишутся в логи.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
import threading
import time
import uuid
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT.parent))          # существующий db_profiles.py пользователя

from db_profiles import DEFAULT_ENV_FILE, list_profiles, load_profile  # noqa: E402
import config  # noqa: E402

RESULTS = ROOT / "results"
LOGS = ROOT / "logs"
RUN_LOG = LOGS / "run_log.csv"
QUERY_STATS = LOGS / "query_stats.csv"
STATS_COLUMNS = ["run_id", "script", "label", "query_id", "finished_at", "client_s", "state", "elapsed_ms", "queued_ms",
                 "cpu_ms", "wall_ms", "peak_memory_bytes", "processed_rows", "processed_bytes", "physical_input_bytes",
                 "nodes"]
LOG_COLUMNS = ["run_id", "script", "started_at", "finished_at", "duration_s",
               "status", "rows", "params", "note"]

_WRITE_RE = re.compile(
    r"^\s*(?:CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|DROP\s+TABLE(?:\s+IF\s+EXISTS)?"
    r"|INSERT\s+INTO|DELETE\s+FROM"
    # часть 6 (витрины дашборда): представления и комментарии — тоже только project.project.pd_*
    r"|CREATE\s+(?:OR\s+REPLACE\s+)?VIEW|DROP\s+VIEW(?:\s+IF\s+EXISTS)?|COMMENT\s+ON\s+(?:TABLE|VIEW|COLUMN))"
    r"\s+([A-Za-z0-9_.\"]+)",
    re.IGNORECASE,
)
_READ_RE = re.compile(r"^\s*(?:SELECT|WITH|SHOW|DESCRIBE|EXPLAIN)\b", re.IGNORECASE)


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def minutes_to_deadline() -> float:
    d = dt.datetime.strptime(config.DEADLINE, "%Y-%m-%d %H:%M:%S")
    return (d - dt.datetime.now()).total_seconds() / 60


def safe_error(exc: BaseException) -> str:
    """Класс исключения и безопасный текст ошибки Trino (без учётных данных)."""
    name = type(exc).__name__
    try:
        from trino.exceptions import TrinoQueryError
    except Exception:  # pragma: no cover
        TrinoQueryError = ()  # type: ignore
    if TrinoQueryError and isinstance(exc, TrinoQueryError):
        msg = (exc.message or "").replace("\n", " ")[:600]
        return f"{name}: {exc.error_name}: {msg}"
    if isinstance(exc, (GuardError, StepError)):
        return f"{name}: {exc}"
    return name


class GuardError(RuntimeError):
    pass


class StepError(RuntimeError):
    pass


def parse_args(description: str, extra=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=description)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--profile", help="имя профиля Trino (обязателен)")
    g.add_argument("--list-profiles", action="store_true", help="показать профили и выйти")
    p.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    if extra:
        extra(p)
    args = p.parse_args()
    if args.list_profiles:
        for name, db_type in list_profiles(args.env_file):
            print(f"{name}\t{db_type}")
        raise SystemExit(0)
    return args


def run_log(run_id, script, started_at, finished_at="", duration_s="", status="",
            rows="", params="", note=""):
    LOGS.mkdir(exist_ok=True)
    new = not RUN_LOG.exists()
    with RUN_LOG.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(LOG_COLUMNS)
        w.writerow([run_id, script, started_at, finished_at, duration_s, status,
                    rows, params, str(note).replace("\n", " ")[:500]])


def read_run_log():
    if not RUN_LOG.exists():
        return []
    with RUN_LOG.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


class Step:
    """Контекст шага: журнал старт/финиш, подключение, запросы."""

    def __init__(self, script: str, args: argparse.Namespace, params: dict | None = None):
        self.script = Path(script).stem
        self.args = args
        self.params = json.dumps(params or {}, ensure_ascii=False, default=str)
        self.run_id = f"{stamp()}_{uuid.uuid4().hex[:6]}"
        self.rows = 0
        self.note = ""
        self.conn = None

    # -- журнал -----------------------------------------------------------
    def __enter__(self):
        self.started = now()
        self.t0 = time.time()
        run_log(self.run_id, self.script, self.started, status="started", params=self.params)
        print(f"[{self.script}] run_id={self.run_id} старт {self.started}", flush=True)
        return self

    def __exit__(self, exc_type, exc, tb):
        dur = round(time.time() - self.t0, 1)
        status = "ok" if exc is None else "failed"
        note = self.note if exc is None else safe_error(exc)
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
        run_log(self.run_id, self.script, self.started, now(), dur, status,
                self.rows, self.params, note)
        print(f"[{self.script}] {status} за {dur} с; rows={self.rows}", flush=True)
        if exc is not None:
            print(f"[{self.script}] ОШИБКА: {note}", file=sys.stderr, flush=True)
            raise SystemExit(1)
        return False

    # -- подключение ------------------------------------------------------
    def connect(self):
        if self.conn is not None:
            return self.conn
        profile = load_profile(self.args.profile, self.args.env_file)
        if profile.database_type != config.EXPECTED_PROFILE_TYPE:
            raise StepError(f"профиль {profile.name} типа {profile.database_type}, "
                            f"нужен {config.EXPECTED_PROFILE_TYPE}")
        auth = profile.trino_auth()
        from trino.dbapi import connect
        kwargs = profile.trino_kwargs()
        if auth is not None:
            kwargs["auth"] = auth
        self.conn = connect(**kwargs, request_timeout=120, max_attempts=3)
        return self.conn

    def _execute(self, sql: str, max_minutes: float | None, label: str = ""):
        conn = self.connect()
        cur = conn.cursor()
        left = minutes_to_deadline()
        if left <= 0:
            raise StepError(f"наступил крайний срок {config.DEADLINE}")
        limit = min(max_minutes or config.MAX_QUERY_MINUTES or left, left) * 60
        cancelled = {"v": False}

        def _cancel():
            cancelled["v"] = True
            try:
                cur.cancel()
            except Exception:
                pass

        timer = threading.Timer(limit, _cancel)
        timer.daemon = True
        t0 = time.time()
        timer.start()
        try:
            cur.execute(sql)
            rows = cur.fetchall()
        except Exception as e:
            if cancelled["v"]:
                raise StepError(f"запрос отменён: дольше {limit/60:.0f} мин") from e
            raise
        finally:
            timer.cancel()
        cols = [c[0] for c in (cur.description or [])]
        sec = round(time.time() - t0, 1)
        self._log_stats(cur, label, sec)
        return cols, rows, sec

    def _log_stats(self, cur, label: str, sec: float):
        """Нагрузка на базу (часть 7, 2026-12-03): статистика Trino по каждому запросу → logs/query_stats.csv
        (только дописывается). Текст запроса и данные не пишутся. Ошибка записи статистики запрос не ломает."""
        try:
            s = cur.stats or {}
            new = not QUERY_STATS.exists()
            with QUERY_STATS.open("a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(STATS_COLUMNS)
                w.writerow([self.run_id, self.script, label, getattr(cur, "query_id", "") or "", now(), sec,
                            s.get("state", ""), s.get("elapsedTimeMillis", ""), s.get("queuedTimeMillis", ""),
                            s.get("cpuTimeMillis", ""), s.get("wallTimeMillis", ""), s.get("peakMemoryBytes", ""),
                            s.get("processedRows", ""), s.get("processedBytes", ""), s.get("physicalInputBytes", ""),
                            s.get("nodes", "")])
        except Exception:
            pass

    def run_query(self, sql: str, label: str = "", max_minutes: float | None = None):
        import pandas as pd
        if not _READ_RE.match(sql):
            raise GuardError("run_query принимает только SELECT/WITH/SHOW/DESCRIBE")
        cols, rows, sec = self._execute(sql, max_minutes, label)
        print(f"  query {label or ''} {sec} с, строк {len(rows)}", flush=True)
        self.last_seconds = sec
        return pd.DataFrame(rows, columns=cols)

    def run_statement(self, sql: str, label: str = "", max_minutes: float | None = None):
        m = _WRITE_RE.match(sql)
        if not m:
            raise GuardError("run_statement: разрешены только CREATE TABLE/DROP TABLE/"
                             "INSERT INTO/DELETE FROM")
        target = m.group(1).replace('"', "").lower()
        if not target.startswith(config.TABLE_PREFIX):
            raise GuardError(f"запись в {target} запрещена: только {config.TABLE_PREFIX}*")
        cols, rows, sec = self._execute(sql, max_minutes, label or target)
        n = rows[0][0] if rows and rows[0] and isinstance(rows[0][0], int) else None
        print(f"  stmt {label or target} {sec} с, строк {n}", flush=True)
        self.last_seconds = sec
        return n, sec

    # -- результаты -------------------------------------------------------
    def save_result(self, df, suffix: str = "", show: int = 40) -> Path:
        RESULTS.mkdir(exist_ok=True)
        name = f"{self.script}{('_' + suffix) if suffix else ''}_{stamp()}.csv"
        path = RESULTS / name
        df.to_csv(path, index=False, encoding="utf-8-sig")
        self.rows += len(df)
        import pandas as pd
        with pd.option_context("display.width", 200, "display.max_columns", 50):
            print(df.head(show).to_string(index=False))
        print(f"  -> results/{name}", flush=True)
        return path

    def save_json(self, obj, suffix: str = "") -> Path:
        RESULTS.mkdir(exist_ok=True)
        name = f"{self.script}{('_' + suffix) if suffix else ''}_{stamp()}.json"
        path = RESULTS / name
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(f"  -> results/{name}", flush=True)
        return path


def run_checks(script: str, doc: str, queries, params=None, extra=None, post=None):
    """Шаблон быстрых проверок: queries = [(suffix, sql)]; post(st, dfs) — доп. расчёт/заметка."""
    args = parse_args(doc, extra)
    with Step(script, args, params) as st:
        dfs = {}
        qs = queries(args) if callable(queries) else queries
        for suffix, sql in qs:
            dfs[suffix] = st.run_query(sql, suffix)
            st.save_result(dfs[suffix], suffix, show=80)
        if post:
            post(st, dfs)


def chunk_log(st, started: str, t0: float, status: str, rows=None, params=None, note=""):
    """Строка журнала на один кусок (script = <шаг>:chunk, run_id = run_id шага)."""
    run_log(st.run_id, f"{st.script}:chunk", started, now(), round(time.time() - t0, 1), status,
            "" if rows is None else rows, json.dumps(params or {}, ensure_ascii=False, default=str), note)


def first_start(script: str):
    """Время первого запуска script по журналу (datetime) или None."""
    rows = [r for r in read_run_log() if r["script"] == script and r["status"] == "started"]
    if not rows:
        return None
    return min(dt.datetime.strptime(r["started_at"], "%Y-%m-%d %H:%M:%S") for r in rows)


CONCLUSIONS = ROOT / "CONCLUSIONS.md"


def append_conclusion(text: str):
    with CONCLUSIONS.open("a", encoding="utf-8") as f:
        f.write("\n" + text.rstrip() + "\n")


def last_run(script: str):
    rows = [r for r in read_run_log() if r["script"] == script and r["status"] in ("ok", "failed")]
    return rows[-1] if rows else None


def drop_4a(script_file: str, table: str, doc: str, title: str):
    """Удаление одной таблицы из списка 4a после успешной проверки склейки T1 (S05c)."""
    args = parse_args(doc)
    with Step(script_file, args, {"table": table}) as st:
        if table not in config.DROP_4A:
            raise GuardError(f"{table} нет в списке 4a — удаление запрещено")
        check_script = getattr(config, "DROP_4A_CHECK", {}).get(table, "s05c_check_t1_merge")
        chk = last_run(check_script)
        if not chk or chk["status"] != "ok" or "match=True" not in chk["note"]:
            raise StepError(f"нет успешной проверки {check_script} — удаление не выполняется")
        name = table.split(".")[-1]
        exists = st.run_query(
            "SELECT count(*) AS n FROM project.information_schema.tables "
            f"WHERE table_schema = 'project' AND table_name = '{name}'", "exists")
        head = f"## {st.script} — {title}\n- Запуск: {st.run_id}, {st.started}\n"
        if int(exists.iloc[0, 0]) == 0:
            st.note = f"{table} уже нет"
            append_conclusion(head + f"- Результат: таблицы `{table}` уже нет, удалять нечего.")
            return
        n = int(st.run_query(f"SELECT count(*) AS n FROM {table}", "rows before").iloc[0, 0])
        st.run_statement(f"DROP TABLE IF EXISTS {table}", f"drop {table}")
        st.rows = n
        st.note = f"dropped {table} rows={n}; S05c run {chk['run_id']}"
        append_conclusion(
            head
            + f"- Что сделали: удалили `{table}` (раздел 4a ранбука, список подтверждён пользователем).\n"
            + f"- Основание: проверка {check_script} {chk['run_id']} — {chk['note']}\n"
            + "- Результат: удалено, строк в таблице было " + f"{n:,}".replace(",", " ") + ".")
