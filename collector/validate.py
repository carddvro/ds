"""Checks of API answers before they are written (the same rules as the CHECK constraints of db/schema.sql)."""
from __future__ import annotations

import datetime as dt

import settings


class ValidationError(ValueError):
    pass


def _date(v, what: str, first_of_month: bool = False) -> str:
    if not isinstance(v, str):
        raise ValidationError(f"{what} is not a date string")
    try:
        d = dt.date.fromisoformat(v)
    except ValueError:
        raise ValidationError(f"{what} is not an ISO date") from None
    if d.isoformat() != v or (first_of_month and d.day != 1):
        raise ValidationError(f"{what} has a wrong format")
    return v


def _int(v, what: str, lo: int = 0) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValidationError(f"{what} is not an integer")
    if v < lo:
        raise ValidationError(f"{what} is below {lo}")
    return v


def _pct(v, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValidationError(f"{what} is not a number")
    if not 0 <= v <= 100:
        raise ValidationError(f"{what} is outside 0-100")
    return float(v)


def validate_cohort_rows(data: dict) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise ValidationError("answer has no list 'rows'")
    snap = _date(data.get("snapshot_date"), "snapshot_date")
    if not data["rows"]:
        raise ValidationError("answer has no rows")
    out, keys = [], set()
    for i, r in enumerate(data["rows"]):
        if not isinstance(r, dict) or set(r) != set(settings.COHORT_FIELDS):
            raise ValidationError(f"row {i}: expected exactly the 9 fields {list(settings.COHORT_FIELDS)}")
        if _date(r["snapshot_date"], f"row {i} snapshot_date") != snap:
            raise ValidationError(f"row {i}: snapshot_date differs from the answer")
        if r["product_id"] not in settings.PRODUCTS:
            raise ValidationError(f"row {i}: unknown product_id")
        cm = _date(r["cohort_month"], f"row {i} cohort_month", first_of_month=True)
        if cm > snap:
            raise ValidationError(f"row {i}: cohort_month after snapshot_date")
        age = _int(r["cohort_age"], f"row {i} cohort_age")
        n = {f: _int(r[f], f"row {i} {f}") for f in settings.COHORT_FIELDS[4:]}
        if n["n_issued"] < settings.MIN_CELL:
            raise ValidationError(f"row {i}: cell below {settings.MIN_CELL} loans")
        if not n["n_dpd_1_30"] + n["n_dpd_31_60"] + n["n_dpd_61_plus"] <= n["n_active"] <= n["n_issued"]:
            raise ValidationError(f"row {i}: buckets <= active <= issued is violated")
        key = (r["product_id"], cm)
        if key in keys:
            raise ValidationError(f"row {i}: duplicate product_id and cohort_month")
        keys.add(key)
        out.append({"snapshot_date": snap, "product_id": r["product_id"], "cohort_month": cm, "cohort_age": age, **n})
    return out


def validate_vintage_rows(data: dict) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list) or not data["rows"]:
        raise ValidationError("answer has no rows")
    out, keys = [], set()
    for i, r in enumerate(data["rows"]):
        if not isinstance(r, dict) or set(r) != set(settings.VINTAGE_FIELDS):
            raise ValidationError(f"row {i}: expected exactly the fields {list(settings.VINTAGE_FIELDS)}")
        if r["product_id"] not in settings.PRODUCTS:
            raise ValidationError(f"row {i}: unknown product_id")
        cm = _date(r["cohort_month"], f"row {i} cohort_month", first_of_month=True)
        mob = _int(r["mob"], f"row {i} mob", 1)
        if mob > 12:
            raise ValidationError(f"row {i}: mob above 12")
        n = _int(r["n_loans"], f"row {i} n_loans")
        if n < settings.MIN_CELL:
            raise ValidationError(f"row {i}: cell below {settings.MIN_CELL} loans")
        e30, e60, e90 = (_pct(r[f], f"row {i} {f}") for f in ("ever30_pct", "ever60_pct", "ever90_pct"))
        if not e90 <= e60 + 1e-9 <= e30 + 2e-9:
            raise ValidationError(f"row {i}: ever90 <= ever60 <= ever30 is violated")
        if (r["product_id"], cm, mob) in keys:
            raise ValidationError(f"row {i}: duplicate key")
        keys.add((r["product_id"], cm, mob))
        out.append({"product_id": r["product_id"], "cohort_month": cm, "mob": mob, "n_loans": n,
                    "ever30_pct": e30, "ever60_pct": e60, "ever90_pct": e90})
    return out
