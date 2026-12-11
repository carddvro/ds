"""Общий модуль шагов моделирования (ранбук, часть 2).

Данные по кредитам читаются из pd_train прямо в память и на диск не пишутся.
В results/ и в project — только агрегаты.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from common import RESULTS, Step, StepError, parse_args, run_log  # noqa: E402,F401

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

CONCLUSIONS_MODEL = ROOT / "CONCLUSIONS_model.md"

T_BACKTEST = f"{config.PROJECT}.pd_backtest"
T_FORECAST = f"{config.PROJECT}.pd_forecast"

PRODUCTS = {51: "Microloan", 4: "Consumer", 24: "Mortgage", 34: "Carloan"}
LOGIT_PRODUCTS = (51, 4)
B0_ONLY = (24, 34)

FIRST_COHORT = pd.Period("2025-01", "M")
DEV_LAST = pd.Period("2026-01", "M")
HOLDOUT = pd.period_range("2026-02", "2026-07", freq="M")
MATURED_LAST = pd.Period("2026-07", "M")
FORECAST = pd.period_range("2026-08", "2026-11", freq="M")
SMALL_N = 200
LAG = 3                      # обучение на когортах ≤ t − 3
B0_WINDOW = 6
MIN_COHORTS = 3
SHIFT_VARIANTS = {"raw": None, "a3": 3, "a6": 6}
VARIANTS = ["raw", "a3", "a6", "b0"]
CLIP = 1e-6

LR_PARAMS = dict(penalty="l2", C=1.0, solver="lbfgs", max_iter=2000)

TRAIN_COLS = ["cohort_month", "product_id", "amount", "term_months", "rate", "collat_ratio", "client_age",
              "region_id", "issue_dom", "is_new_client", "prev_ever60_cnt", "prev_ever30_cnt",
              "open_loans_at_issue", "months_since_first_loan", "matured_mob3", "ever60_mob3",
              "ever30_mob3", "matured_mob6", "ever60_mob6"]


# ---------------------------------------------------------------------------------------- вывод
def append_model_conclusion(text: str):
    with CONCLUSIONS_MODEL.open("a", encoding="utf-8") as f:
        f.write("\n" + text.rstrip() + "\n")


def fmt(v, nd=2):
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "—"
    return f"{v:,.{nd}f}".replace(",", " ").replace(".", ",")


def thn(v) -> str:
    """Целое с пробелом между тысячами."""
    return f"{int(v):,}".replace(",", " ")


def md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    out = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        out.append("| " + " | ".join("" if (isinstance(v, float) and not math.isfinite(v)) else str(v)
                                     for v in r.values) + " |")
    return "\n".join(out)


def latest_result(pattern: str) -> Path:
    files = sorted(RESULTS.glob(pattern))
    if not files:
        raise StepError(f"нет файла results/{pattern} — сначала запустите предыдущий шаг")
    return files[-1]


# ---------------------------------------------------------------------------------------- данные
def load_train(st) -> pd.DataFrame:
    """pd_train → DataFrame в памяти (без идентификаторов кредитов и клиентов)."""
    df = st.run_query(f"SELECT {', '.join(TRAIN_COLS)} FROM {config.T_TRAIN}", "pd_train")
    df["cohort"] = pd.to_datetime(df["cohort_month"]).dt.to_period("M")
    for c in ["amount", "term_months", "rate", "collat_ratio", "client_age", "issue_dom",
              "is_new_client", "prev_ever60_cnt", "prev_ever30_cnt", "open_loans_at_issue",
              "months_since_first_loan", "matured_mob3", "ever60_mob3", "ever30_mob3",
              "matured_mob6", "ever60_mob6"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["product_id"] = df["product_id"].astype(int)
    df["region_id"] = df["region_id"].astype("string")
    return df


def mortgage_cohorts(st) -> pd.DataFrame:
    """Mortgage из T1 (все ипотеки kur 11, без смещения T2): когорта → n, bad, matured. Агрегаты в SQL."""
    return st.run_query(f"""
WITH mx AS (SELECT max(v_date) AS max_v FROM {config.T_CALENDAR}),
e AS (SELECT CAST(date_trunc('month', ld_date) AS date) AS cohort_month, first60_date,
             date_add('day', -1, date_add('month', 4, date_trunc('month', ld_date))) AS obs_end_mob3
      FROM {config.T_EVENTS}
      WHERE TRIM(kur) = '11' AND ld_date >= DATE '{config.COHORT_START}')
SELECT e.cohort_month, count(*) AS n,
       count_if(e.first60_date <= e.obs_end_mob3) AS bad,
       max(IF(e.obs_end_mob3 <= mx.max_v, 1, 0)) AS matured
FROM e CROSS JOIN mx GROUP BY e.cohort_month ORDER BY 1""", "mortgage T1")


# ---------------------------------------------------------------------------------------- признаки
FEATURES = ["amount", "term_months", "rate", "collat_ratio", "client_age", "region_id", "issue_dom",
            "is_new_client", "prev_ever60_cnt", "prev_ever30_cnt", "open_loans_at_issue",
            "months_since_first_loan"]
ND = "нет данных"


def _qedges(x: pd.Series, q: int = 5):
    x = x.dropna()
    if x.empty:
        return None
    edges = np.unique(np.quantile(x, np.linspace(0, 1, q + 1)))
    if len(edges) < 3:                     # одна корзина
        return None
    inner = edges[1:-1]
    return np.concatenate([[-np.inf], inner, [np.inf]])


def _cut(x: pd.Series, edges) -> pd.Series:
    out = pd.cut(x, edges, labels=[f"b{i}" for i in range(len(edges) - 1)]).astype("string")
    return out.fillna(ND)


class Binner:
    """Корзины раздела 2: границы и категории — только по обучающим данным."""

    def __init__(self):
        self.edges = {}
        self.regions = None
        self.dropped = []
        self.used = []

    def fit(self, df: pd.DataFrame):
        self.edges["amount"] = _qedges(np.log(df["amount"].where(df["amount"] > 0)))
        self.edges["term_months"] = _qedges(df["term_months"])
        self.edges["rate"] = _qedges(df["rate"].where(df["rate"] > 0))
        share = df["region_id"].fillna(ND).value_counts(normalize=True)
        self.regions = set(share[share >= 0.01].index)
        cats = self.transform(df, fitted=False)
        self.used = [c for c in FEATURES if cats[c].nunique() > 1]
        self.dropped = [c for c in FEATURES if c not in self.used]
        return self

    def transform(self, df: pd.DataFrame, fitted: bool = True) -> pd.DataFrame:
        o = pd.DataFrame(index=df.index)
        e = self.edges
        o["amount"] = _cut(np.log(df["amount"].where(df["amount"] > 0)), e["amount"]) if e["amount"] is not None \
            else pd.Series("one", index=df.index)
        o["term_months"] = _cut(df["term_months"], e["term_months"]) if e["term_months"] is not None \
            else pd.Series("one", index=df.index)
        r = _cut(df["rate"].where(df["rate"] > 0), e["rate"]) if e["rate"] is not None \
            else pd.Series("pos", index=df.index).where(df["rate"] > 0, ND)
        o["rate"] = r.where(df["rate"] > 0, "0 или пусто")
        cr = df["collat_ratio"].clip(0, 5)
        o["collat_ratio"] = np.select([cr.isna(), cr == 0, cr <= 1, cr <= 2], [ND, "0", "(0,1]", "(1,2]"], ">2")
        a = df["client_age"]
        o["client_age"] = np.select([a.isna(), a < 25, a < 35, a < 45, a < 55], [ND, "18-24", "25-34", "35-44", "45-54"],
                                    "55+")
        reg = df["region_id"].fillna(ND)
        o["region_id"] = reg.where(reg.isin(self.regions), "прочие") if self.regions is not None else reg
        d = df["issue_dom"]
        o["issue_dom"] = np.select([d.isna(), d <= 5, d <= 15, d <= 25], [ND, "01-05", "06-15", "16-25"], "26-31")
        o["is_new_client"] = df["is_new_client"].map({0: "0", 1: "1"}).fillna(ND)
        for c in ["prev_ever60_cnt", "prev_ever30_cnt"]:
            o[c] = np.select([df[c].isna(), df[c] >= 1], [ND, ">=1"], "0")
        ol = df["open_loans_at_issue"]
        o["open_loans_at_issue"] = np.select([ol.isna(), ol >= 2, ol == 1], [ND, ">=2", "1"], "0")
        m = df["months_since_first_loan"]
        o["months_since_first_loan"] = np.select(
            [df["is_new_client"] == 1, m.isna(), m <= 6, m <= 12], ["новый", ND, "0-6", "7-12"], "13+")
        o = o.astype(str)
        return o[self.used] if fitted else o


def fit_model(train: pd.DataFrame):
    """Binner + OneHot(drop first, ignore unknown) + LogisticRegression. Возвращает (binner, enc, model, warn)."""
    import warnings
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import OneHotEncoder
    b = Binner().fit(train)
    X = b.transform(train)
    enc = OneHotEncoder(drop="first", handle_unknown="ignore", sparse_output=True)
    Xe = enc.fit_transform(X)
    y = train["ever60_mob3"].astype(int).values
    warn = ""
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always", ConvergenceWarning)
        m = LogisticRegression(**LR_PARAMS).fit(Xe, y)
    if any(issubclass(x.category, ConvergenceWarning) for x in w):
        with warnings.catch_warnings(record=True) as w2:
            warnings.simplefilter("always", ConvergenceWarning)
            m = LogisticRegression(**{**LR_PARAMS, "max_iter": 5000}).fit(Xe, y)
        warn = "max_iter=5000" + (" (не сошлась)" if any(issubclass(x.category, ConvergenceWarning) for x in w2) else "")
    return b, enc, m, warn


def predict_pd(fitted, df: pd.DataFrame) -> np.ndarray:
    import warnings
    b, enc, m, _ = fitted
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")              # неизвестные категории → нули (handle_unknown)
        return m.predict_proba(enc.transform(b.transform(df)))[:, 1]


# ---------------------------------------------------------------------------------------- формулы
def logit(p):
    p = np.clip(np.asarray(p, dtype=float), CLIP, 1 - CLIP)
    return np.log(p / (1 - p))


def sigmoid(x):
    return 1 / (1 + np.exp(-np.asarray(x, dtype=float)))


def fit_shift(pd_win: np.ndarray, actual_rate: float):
    """Ф14: a такое, что mean(sigmoid(a + logit(PD))) = фактической доле. (a, flag)."""
    from scipy.optimize import brentq
    lg = logit(pd_win)
    f = lambda a: sigmoid(a + lg).mean() - actual_rate  # noqa: E731
    if not (0 < actual_rate < 1) or f(-5) * f(5) > 0:
        return 0.0, "shift_failed"
    return float(brentq(f, -5, 5, xtol=1e-10)), ""


def se_logit(pdv: np.ndarray) -> float:
    return float(np.sqrt(np.sum(pdv * (1 - pdv))) / len(pdv)) if len(pdv) else float("nan")


def se_b0(p: float, n: int) -> float:
    return float(math.sqrt(p * (1 - p) / n)) if n > 0 and 0 <= p <= 1 else float("nan")


def shock_c(rows: pd.DataFrame, pred_col: str, se_col: str) -> tuple[float, int]:
    """Ф13 по строкам (D, D̂, SE): c² = max(0, mean(((D−D̂)/D̂)² − (SE/D̂)²)). Только n ≥ 200, D̂ > 0, bad > 0."""
    r = rows[(rows["n"] >= SMALL_N) & (rows[pred_col] > 0) & (rows["bad"] > 0)
             & rows[pred_col].notna() & rows[se_col].notna()]
    if len(r) == 0:
        return float("nan"), 0
    d, dh, se = r["fact"].values, r[pred_col].values, r[se_col].values
    c2 = max(0.0, float(np.mean(((d - dh) / dh) ** 2 - (se / dh) ** 2)))
    return math.sqrt(c2), len(r)


def interval(dh: float, se: float, c: float):
    se_adj = math.sqrt(se ** 2 + ((c if c == c else 0.0) * dh) ** 2)
    return se_adj, max(0.0, dh - 1.96 * se_adj), dh + 1.96 * se_adj


def traffic(dh: float, se_adj: float, th: float):
    from scipy.stats import norm
    if not (se_adj > 0) or th != th:
        return float("nan"), "—"
    p = 1 - norm.cdf((th - dh) / se_adj)
    return float(p), ("зелёный" if p < 0.2 else "жёлтый" if p < 0.5 else "красный")


# Правило «неопределённо» (пользователь, 2026-11-30; заменяет правило «интервал шире ±100% прогноза»):
# светофор = «неопределённо», если D̂ − 1,96·SE_adj ≤ 0 и D̂ + 1,96·SE_adj ≥ th (интервал включает и 0, и порог).
# «мало данных» главнее; P(D > th) считается как раньше (traffic). Единственная функция — её вызывают все шаги,
# которые пишут pd_forecast (M07, P03, R06, run_monthly.py).
UNCERTAIN = "неопределённо"
UNCERTAIN_FLAG = "интервал включает и 0, и порог"


def uncertain_rule(light: str, dh: float, se_adj: float, th: float):
    """(светофор, interval_flag) после правила «неопределённо»."""
    if not (se_adj == se_adj and dh == dh and th == th):
        return light, ""
    if dh - 1.96 * se_adj <= 0 and dh + 1.96 * se_adj >= th:
        return (light if light == "мало данных" else UNCERTAIN), UNCERTAIN_FLAG
    return light, ""


# ---------------------------------------------------------------------------------------- AUC по гистограмме
LOGIT_BINS = np.round(np.arange(-12, 6.0001, 0.02), 2)


def hist_rows(pdv: np.ndarray, y: np.ndarray) -> pd.DataFrame:
    """Агрегат для AUC и калибровки: число плохих/хороших по узким корзинам logit(PD)."""
    idx = np.clip(np.digitize(logit(pdv), LOGIT_BINS), 0, len(LOGIT_BINS))
    h = pd.DataFrame({"bin": idx, "bad": y, "good": 1 - y, "pd_sum": pdv})
    return h.groupby("bin", as_index=False).sum()


def auc_from_hist(h: pd.DataFrame) -> float:
    g = h.groupby("bin")[["bad", "good"]].sum().sort_index()
    nb, ng = g["bad"].sum(), g["good"].sum()
    if nb == 0 or ng == 0:
        return float("nan")
    cum_good_below = g["good"].cumsum() - g["good"]
    return float((g["bad"] * (cum_good_below + 0.5 * g["good"])).sum() / (nb * ng))


def auc_scores(score: np.ndarray, y: np.ndarray) -> float:
    from sklearn.metrics import roc_auc_score
    return float(roc_auc_score(y, score)) if 0 < y.sum() < len(y) else float("nan")


# ---------------------------------------------------------------------------------------- project
def sql_literal(v):
    if v is None or (isinstance(v, float) and not math.isfinite(v)) or (v is pd.NA):
        return "NULL"
    if isinstance(v, (bool, np.bool_)):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, (float, np.floating)):
        return repr(float(v))
    return "'" + str(v).replace("'", "''") + "'"


def write_table(st, table: str, df: pd.DataFrame, types: dict):
    """DROP + CREATE TABLE AS SELECT из VALUES (только агрегаты, только pd_*)."""
    cols = list(df.columns)
    rows = ",\n".join("(" + ", ".join(sql_literal(v) for v in r) + ")" for r in df.itertuples(index=False))
    sel = ", ".join(f"CAST({c} AS {types.get(c, 'double')}) AS {c}" for c in cols)
    st.run_statement(f"DROP TABLE IF EXISTS {table}", f"drop {table}")
    st.run_statement(f"CREATE TABLE {table} WITH (format = 'PARQUET') AS SELECT {sel} FROM (VALUES\n{rows}\n) "
                     f"AS t({', '.join(cols)})", f"create {table}")
