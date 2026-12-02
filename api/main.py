"""Read-only API over the cohort status source (FastAPI).

  uvicorn api.main:app --host 127.0.0.1 --port 8765        (run from the cw2 folder)

Endpoints
  GET /health                                   no token; liveness and API version
  GET /v1/ping                                  token; checks authorisation, returns no data
  GET /v1/cohort-status?product_id=&cohort_from=  token; daily status of loan cohorts (9 fields, cells >= 30 loans)
  GET /v1/vintage?product_id=                   token; vintage shares by month on book (one-off backfill)

Authorisation: header "Authorization: Bearer <CW2_API_TOKEN>"; missing or wrong token -> 401. If the server has no
token configured, every protected endpoint answers 503 (fail closed).
Every request is written to api_request_log of the project database (time, endpoint, query string, rows, status code,
duration) - never the Authorization header.
"""
from __future__ import annotations

import datetime as dt
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import Depends, FastAPI, HTTPException, Query, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

import settings  # noqa: E402
from data_source import Source, SourceError, make_source  # noqa: E402
from db import apply_schema, connect, now  # noqa: E402


def create_app(source: Source | None = None, db_path: Path | str | None = None, token_getter=None) -> FastAPI:
    app = FastAPI(title="CW2 cohort status API", version=settings.API_VERSION, docs_url=None, redoc_url=None,
                  openapi_url=None)
    state = {"source": source}
    db_file = Path(db_path) if db_path else settings.project_db()
    get_token = token_getter or settings.api_token
    con = connect(db_file)
    apply_schema(con)
    con.close()

    def src() -> Source:
        if state["source"] is None:
            state["source"] = make_source()
        return state["source"]

    def log_request(request: Request, status: int, ms: float, rows):
        c = connect(db_file)
        try:
            c.execute("INSERT INTO api_request_log (ts, method, endpoint, params, rows, status_code, duration_ms, "
                      "api_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                      (now(), request.method, request.url.path, str(request.url.query)[:500], rows, status,
                       round(ms, 1), settings.API_VERSION))
            c.commit()
        finally:
            c.close()

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        t0 = time.perf_counter()
        request.state.rows = None
        try:
            response = await call_next(request)
        except Exception:
            log_request(request, 500, (time.perf_counter() - t0) * 1000, None)
            return JSONResponse({"detail": "internal error"}, status_code=500)
        log_request(request, response.status_code, (time.perf_counter() - t0) * 1000, request.state.rows)
        return response

    def auth(request: Request):
        expected = get_token()
        if not expected:
            raise HTTPException(503, "API token is not configured on the server")
        header = request.headers.get("authorization", "")
        scheme, _, given = header.partition(" ")
        if scheme.lower() != "bearer" or not given or not secrets.compare_digest(given.encode(), expected.encode()):
            raise HTTPException(401, "missing or invalid bearer token", headers={"WWW-Authenticate": "Bearer"})

    def run_source(fn, *a):
        try:
            return fn(*a)
        except SourceError as e:
            raise HTTPException(502, f"data source error: {e}") from None

    @app.get("/health")
    def health():
        return {"status": "ok", "api_version": settings.API_VERSION, "time": now()}

    @app.get("/v1/ping", dependencies=[Depends(auth)])
    def ping():
        return {"status": "ok", "api_version": settings.API_VERSION, "data_source": settings.data_source()}

    @app.get("/v1/cohort-status", dependencies=[Depends(auth)])
    def cohort_status(request: Request, product_id: int | None = Query(None),
                      cohort_from: dt.date | None = Query(None)):
        if product_id is not None and product_id not in settings.PRODUCTS:
            raise HTTPException(422, f"product_id must be one of {list(settings.PRODUCTS)}")
        s = src()
        st = run_source(s.load_state)
        if not st["consistent"] or not st["snapshot_date"]:
            raise HTTPException(503, "source load is incomplete; the last complete state is already collected")
        rows = run_source(s.cohort_status, product_id, cohort_from.isoformat() if cohort_from else None)
        rows = [r for r in rows if r["n_issued"] >= settings.MIN_CELL]
        bad = [r for r in rows if r["snapshot_date"] != st["snapshot_date"]]
        if bad:
            raise HTTPException(503, "source changed during the request; try again tomorrow")
        request.state.rows = len(rows)
        return {"api_version": settings.API_VERSION, "snapshot_date": st["snapshot_date"],
                "fields": list(settings.COHORT_FIELDS), "rows": rows}

    @app.get("/v1/vintage", dependencies=[Depends(auth)])
    def vintage(request: Request, product_id: int | None = Query(None)):
        if product_id is not None and product_id not in settings.PRODUCTS:
            raise HTTPException(422, f"product_id must be one of {list(settings.PRODUCTS)}")
        rows = [r for r in run_source(src().vintage, product_id) if r["n_loans"] >= settings.MIN_CELL]
        request.state.rows = len(rows)
        return {"api_version": settings.API_VERSION, "fields": list(settings.VINTAGE_FIELDS), "rows": rows}

    return app


_app = None


def __getattr__(name):            # "api.main:app" is built on first use, so importing create_app has no side effects
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)
