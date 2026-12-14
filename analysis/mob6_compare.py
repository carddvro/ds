"""Approved CW2 analysis: forecast the ever-90+ rate at MOB6 of product x issue-month cohorts
at the end of MOB2, comparing B0 (product average), M1 (roll-rate) and M2 (binomial GLM).

Runs from the repository without bank access:
    py analysis/mob6_compare.py --vintage evidence/collected/vintage_backfill.csv --out results/mob6

Input: the vintage backfill collected by the project's collector (product_id, cohort_month, mob,
n_loans, ever30_pct, ever60_pct, ever90_pct). mob = k means the state at the end of month c+k.
All forecasts are RETROSPECTIVE (reconstructed backtest) except the rows written to
prospective_predictions_*.csv, which carry their real creation time.
"""
import argparse
import hashlib
import json
import os
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd
from scipy import optimize, stats

SEED = 42
MIN_N = 100            # primary analysis: cohorts with at least 100 loans
MIN_TRAIN_MONTHS = 6   # a test cohort needs at least 6 labelled issue months in training
GAP = 4                # label of c' (end of c'+6) is known at the prediction date of c (end of c+2) iff c' <= c-4
ALPHAS = [0.0, 0.01, 0.1, 1.0]
PRODUCT_NAMES = {4: "consumer loan", 24: "mortgage", 34: "car loan", 51: "microloan"}
TZ = timezone(timedelta(hours=5))


# ---------------------------------------------------------------- data
def load_cohorts(path, pred_mob=2, target_mob=6):
    v = pd.read_csv(path)
    v["cohort_month"] = pd.to_datetime(v["cohort_month"])
    for c in ["ever30_pct", "ever60_pct", "ever90_pct"]:
        v[c] = v[c] / 100.0
    base = v.groupby(["product_id", "cohort_month"])["n_loans"].max().rename("N")
    w30 = v.pivot_table(index=["product_id", "cohort_month"], columns="mob", values="ever30_pct")
    w90 = v.pivot_table(index=["product_id", "cohort_month"], columns="mob", values="ever90_pct")
    d = base.to_frame()
    d["r30_1"] = w30.get(1)
    d[f"r30_{pred_mob}"] = w30.get(pred_mob)
    if pred_mob != 2:
        d["r30_2"] = w30.get(2)
    d["y"] = w90.get(target_mob)
    d = d.reset_index()
    d["month_idx"] = (d["cohort_month"].dt.year - 2025) * 12 + d["cohort_month"].dt.month - 1
    d["label_status"] = np.where(d["y"].notna(), "observed",
                                 np.where(d[f"r30_{pred_mob}"].notna(), "pending", "not_due"))
    d["prediction_date"] = (d["cohort_month"] + pd.offsets.MonthEnd(pred_mob + 1))
    d["label_available_date"] = (d["cohort_month"] + pd.offsets.MonthEnd(target_mob + 1))
    return d


def smooth(r, n):
    """(k + 0.5) / (n + 1): keeps zero and full counts away from 0 and 1 before the logit."""
    k = np.round(r * n)
    return (k + 0.5) / (n + 1.0)


def logit(p):
    return np.log(p / (1 - p))


# ---------------------------------------------------------------- models
def b0(train, test):
    g = train.groupby("product_id").apply(lambda t: (t["N"] * t["y"]).sum() / t["N"].sum())
    return test["product_id"].map(g).to_numpy(dtype=float)


def m1(train, test, mob=2):
    col = f"r30_{mob}"
    g = train.groupby("product_id").apply(
        lambda t: (t["N"] * t["y"]).sum() / max((t["N"] * t[col]).sum(), 1e-12))
    return np.clip(test[col].to_numpy() * test["product_id"].map(g).to_numpy(dtype=float), 0, 1)


class M2:
    """Binomial GLM (logit link) on cohort counts, L2 penalty on standardised slopes,
    product effects unpenalised; quasi-binomial dispersion for prediction intervals."""

    def __init__(self, alpha=0.0, mob=2):
        self.alpha, self.mob = alpha, mob

    def _x(self, d):
        cols = {"l30_1": logit(smooth(d["r30_1"].to_numpy(), d["N"].to_numpy())),
                f"l30_{self.mob}": logit(smooth(d[f"r30_{self.mob}"].to_numpy(), d["N"].to_numpy())),
                "lnN": np.log(d["N"].to_numpy())}
        return pd.DataFrame(cols, index=d.index)

    def fit(self, d):
        self.products = sorted(d["product_id"].unique())
        x = self._x(d)
        self.mu, self.sd = x.mean(), x.std(ddof=0).replace(0, 1)
        z = ((x - self.mu) / self.sd).to_numpy()
        P = np.column_stack([(d["product_id"] == p).to_numpy(float) for p in self.products])
        X = np.column_stack([P, z])
        n = d["N"].to_numpy(float)
        k = np.round(d["y"].to_numpy() * n)
        npen = P.shape[1]

        def nll(b):
            eta = X @ b
            ll = k * eta - n * np.logaddexp(0, eta)
            return -ll.sum() + self.alpha * np.sum(b[npen:] ** 2) * n.sum() / len(n)

        def grad(b):
            p = 1 / (1 + np.exp(-(X @ b)))
            g = -X.T @ (k - n * p)
            g[npen:] += 2 * self.alpha * b[npen:] * n.sum() / len(n)
            return g

        b_init = np.zeros(X.shape[1])
        res = optimize.minimize(nll, b_init, jac=grad, method="BFGS")
        self.b = res.x
        p = 1 / (1 + np.exp(-(X @ self.b)))
        W = n * p * (1 - p)
        H = X.T @ (X * W[:, None])
        H[npen:, npen:] += np.eye(X.shape[1] - npen) * 2 * self.alpha * n.sum() / len(n)
        dof = max(len(n) - X.shape[1], 1)
        self.phi = max(float(np.sum((k - n * p) ** 2 / np.maximum(n * p * (1 - p), 1e-12)) / dof), 1.0)
        self.cov = np.linalg.pinv(H) * self.phi
        return self

    def predict(self, d, interval=False):
        z = ((self._x(d) - self.mu) / self.sd).to_numpy()
        P = np.column_stack([(d["product_id"] == p).to_numpy(float) for p in self.products])
        X = np.column_stack([P, z])
        eta = X @ self.b
        p = np.clip(1 / (1 + np.exp(-np.clip(eta, -30, 30))), 0, 1)
        if not interval:
            return p
        se_eta = np.sqrt(np.einsum("ij,jk,ik->i", X, self.cov, X))
        var = self.phi * p * (1 - p) / d["N"].to_numpy(float) + (p * (1 - p) * se_eta) ** 2
        half = 1.96 * np.sqrt(var)
        return p, np.clip(p - half, 0, 1), np.clip(p + half, 0, 1)


def choose_alpha(train, mob=2):
    """Inner chronological split: the last 2 training issue months validate the penalty."""
    months = sorted(train["month_idx"].unique())
    if len(months) < 5:
        return 0.0
    cut = months[-2]
    inner, val = train[train["month_idx"] < cut], train[train["month_idx"] >= cut]
    val = val[val["product_id"].isin(inner["product_id"].unique())]
    best, best_mae = 0.0, np.inf
    for a in ALPHAS:
        try:
            m = M2(a, mob).fit(inner)
            mae = np.mean(np.abs(m.predict(val) - val["y"].to_numpy()))
        except Exception:
            continue
        if mae < best_mae - 1e-12:
            best, best_mae = a, mae
    return best


# ---------------------------------------------------------------- backtest
def backtest(d, min_n=MIN_N, min_train=MIN_TRAIN_MONTHS, window=None, mob=2, drop_product=None):
    gap = 6 - mob  # label date c'+6 <= prediction date c+mob  =>  c' <= c-(6-mob)
    lab = d[(d["label_status"] == "observed") & (d["N"] >= min_n)].copy()
    if drop_product is not None:
        lab = lab[lab["product_id"] != drop_product]
    rows = []
    for c in sorted(lab["month_idx"].unique()):
        train = lab[lab["month_idx"] <= c - gap]
        if window is not None:
            train = train[train["month_idx"] > c - gap - window]
        if train["month_idx"].nunique() < min_train:
            continue
        test = lab[(lab["month_idx"] == c) & lab["product_id"].isin(train["product_id"].unique())]
        if test.empty:
            continue
        # leakage guard: every training label must be available at the prediction date
        assert (train["label_available_date"] <= test["prediction_date"].iloc[0]).all()
        a = choose_alpha(train, mob)
        m = M2(a, mob).fit(train)
        p2, lo, hi = m.predict(test, interval=True)
        out = test[["product_id", "cohort_month", "month_idx", "N", "y", "prediction_date"]].copy()
        out["B0"], out["M1"], out["M2"] = b0(train, test), m1(train, test, mob), p2
        out["M2_lo"], out["M2_hi"], out["alpha"] = lo, hi, a
        out["train_months"] = train["month_idx"].nunique()
        rows.append(out)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def metrics(bt):
    res = {}
    for mname in ["B0", "M1", "M2"]:
        e = bt[mname] - bt["y"]
        res[mname] = {"MAE_pp": 100 * e.abs().mean(), "RMSE_pp": 100 * np.sqrt((e ** 2).mean()),
                      "bias_pp": 100 * e.mean(),
                      "spearman": stats.spearmanr(bt[mname], bt["y"]).correlation}
    for mname in ["M1", "M2"]:
        res[mname]["skill"] = 1 - res[mname]["MAE_pp"] / res["B0"]["MAE_pp"]
    cov = ((bt["y"] >= bt["M2_lo"]) & (bt["y"] <= bt["M2_hi"]))
    k, n = int(cov.sum()), len(cov)
    lo, hi = wilson(k, n)
    res["M2"].update({"coverage": f"{k}/{n}", "coverage_wilson95": [lo, hi],
                      "mean_width_pp": 100 * (bt["M2_hi"] - bt["M2_lo"]).mean()})
    res["n_test_cohorts"], res["n_test_months"] = n, int(bt["month_idx"].nunique())
    return res


def wilson(k, n, z=1.96):
    if n == 0:
        return [np.nan, np.nan]
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [c - h, c + h]


def monthly_diff(bt, a, b):
    """d_m = mean over products in month m of |e_a| - |e_b| (positive = b better)."""
    t = bt.assign(d=(bt[a] - bt["y"]).abs() - (bt[b] - bt["y"]).abs())
    return t.groupby("month_idx")["d"].mean().sort_index()


def dm_hln(d, h, alternative="greater"):
    """Diebold-Mariano with Newey-West variance (h-1 lags) and Harvey-Leybourne-Newbold correction."""
    d = np.asarray(d, float)
    T = len(d)
    dbar = d.mean()
    g0 = np.mean((d - dbar) ** 2)
    gam = [np.mean((d[lag:] - dbar) * (d[:-lag] - dbar)) for lag in range(1, min(h, T))]
    lr = g0 + 2 * sum(gam)                      # rectangular kernel, as in Diebold-Mariano
    if lr <= 0:                                 # not positive with few months: Bartlett weights
        lr = g0 + 2 * sum((1 - (i + 1) / h) * g for i, g in enumerate(gam))
    lr = max(lr, g0 / T, 1e-18)
    dm = dbar / np.sqrt(lr / T)
    corr = np.sqrt(max((T + 1 - 2 * h + h * (h - 1) / T) / T, 1e-12))
    stat = dm * corr
    if alternative == "greater":
        p = 1 - stats.t.cdf(stat, T - 1)
    else:
        p = 2 * (1 - stats.t.cdf(abs(stat), T - 1))
    return float(stat), float(p)


def block_bootstrap(bt, a, b, B=5000, block=1, seed=SEED):
    """Resample issue months (block=1) or moving blocks of successive months; returns CI for
    MAE_a - MAE_b (pp) and skill of b vs a."""
    rng = np.random.default_rng(seed)
    months = np.array(sorted(bt["month_idx"].unique()))
    by = {m: bt[bt["month_idx"] == m] for m in months}
    T = len(months)
    dmae, skill = [], []
    for _ in range(B):
        if block == 1:
            pick = rng.choice(months, T, replace=True)
        else:
            starts = rng.integers(0, T - block + 1, size=int(np.ceil(T / block)))
            pick = np.concatenate([months[s:s + block] for s in starts])[:T]
        s = pd.concat([by[m] for m in pick])
        ma = (s[a] - s["y"]).abs().mean()
        mb = (s[b] - s["y"]).abs().mean()
        dmae.append(100 * (ma - mb))
        skill.append(1 - mb / ma)
    q = lambda x: [float(np.percentile(x, 2.5)), float(np.percentile(x, 97.5))]
    return {"dMAE_pp_ci": q(dmae), "skill_ci": q(skill)}


# ---------------------------------------------------------------- questions
def q1_pearson(d):
    lab = d[(d["label_status"] == "observed") & (d["N"] >= MIN_N)]
    out = {}
    for p, t in lab.groupby("product_id"):
        if len(t) < 4:
            continue
        x = logit(smooth(t["r30_2"].to_numpy(), t["N"].to_numpy()))
        y = logit(smooth(t["y"].to_numpy(), t["N"].to_numpy()))
        r, pv = stats.pearsonr(x, y)
        zf, se = np.arctanh(r), 1 / np.sqrt(len(t) - 3)
        out[PRODUCT_NAMES[p]] = {"n": len(t), "r": r, "p": pv,
                                 "ci95": [float(np.tanh(zf - 1.96 * se)), float(np.tanh(zf + 1.96 * se))]}
    return out


def q2_roll(d, B=5000):
    lab = d[(d["label_status"] == "observed") & (d["N"] >= MIN_N)].copy()
    lab["year"] = lab["cohort_month"].dt.year
    rng = np.random.default_rng(SEED)
    out = {}
    for p, t in lab.groupby("product_id"):
        rf = lambda s: (s["N"] * s["y"]).sum() / (s["N"] * s["r30_2"]).sum()
        a, b = t[t["year"] == 2025], t[t["year"] == 2026]
        if len(a) < 2 or len(b) < 2:
            out[PRODUCT_NAMES[p]] = {"roll_all": rf(t), "note": "too few cohorts in one year"}
            continue
        ratios = []
        for _ in range(B):
            sa = a.iloc[rng.integers(0, len(a), len(a))]
            sb = b.iloc[rng.integers(0, len(b), len(b))]
            ratios.append(rf(sb) / rf(sa))
        out[PRODUCT_NAMES[p]] = {"roll_all": rf(t), "roll_2025": rf(a), "roll_2026": rf(b),
                                 "n_2025": len(a), "n_2026": len(b),
                                 "ratio_2026_2025": rf(b) / rf(a),
                                 "ratio_ci95": [float(np.percentile(ratios, 2.5)),
                                                float(np.percentile(ratios, 97.5))]}
    return out


def q3_quarter(d):
    """Exploratory quasi-likelihood-ratio test of quarter of issue, product effects held."""
    lab = d[(d["label_status"] == "observed") & (d["N"] >= MIN_N)].copy()
    lab["q"] = lab["cohort_month"].dt.quarter
    n = lab["N"].to_numpy(float)
    k = np.round(lab["y"].to_numpy() * n)
    P = pd.get_dummies(lab["product_id"]).to_numpy(float)
    Q = pd.get_dummies(lab["q"], drop_first=True).to_numpy(float)

    def fit(X):
        f = lambda b: -(k * (X @ b) - n * np.logaddexp(0, X @ b)).sum()
        r = optimize.minimize(f, np.zeros(X.shape[1]), method="BFGS")
        return -r.fun, r.x
    ll0, _ = fit(P)
    X1 = np.column_stack([P, Q])
    ll1, b1 = fit(X1)
    p1 = 1 / (1 + np.exp(-(X1 @ b1)))
    phi = max(np.sum((k - n * p1) ** 2 / (n * p1 * (1 - p1))) / (len(n) - X1.shape[1]), 1.0)
    lr = 2 * (ll1 - ll0) / phi
    df = Q.shape[1]
    return {"n_cohorts": len(lab), "dispersion": phi, "quasi_LR": lr, "df": df,
            "p": float(1 - stats.chi2.cdf(lr, df)),
            "odds_ratio_vs_Q1": {f"Q{i + 2}": float(np.exp(b1[P.shape[1] + i])) for i in range(df)}}


# ---------------------------------------------------------------- prospective
def prospective(d, created_at, version):
    lab = d[(d["label_status"] == "observed") & (d["N"] >= MIN_N)]
    pend = d[(d["label_status"] == "pending") & (d["N"] >= MIN_N)
             & d["product_id"].isin(lab["product_id"].unique())].copy()
    a = choose_alpha(lab)
    m = M2(a).fit(lab)
    p2, lo, hi = m.predict(pend, interval=True)
    snap = pd.Timestamp("2026-11-30")  # vintage values are month-end states up to Nov 2026
    out = pend[["product_id", "cohort_month", "N", "r30_1", "r30_2", "prediction_date",
                "label_available_date"]].copy()
    out["product"] = out["product_id"].map(PRODUCT_NAMES)
    out["B0"], out["M1"], out["M2"], out["M2_lo"], out["M2_hi"] = b0(lab, pend), m1(lab, pend), p2, lo, hi
    out["created_at"] = created_at
    out["model_version"] = version
    out["horizon"] = "features MOB2 -> target ever90 MOB6"
    out["cohort_mob_at_creation"] = ((snap.year - out["cohort_month"].dt.year) * 12
                                     + snap.month - out["cohort_month"].dt.month)
    out["status"] = "pending"
    out["note"] = ("created after the cohort's MOB2 date; uses MOB2 features only; "
                   "not a forecast issued at MOB2")
    return out


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vintage", default="evidence/collected/vintage_backfill.csv")
    ap.add_argument("--out", default="results/mob6")
    ap.add_argument("--figures", default="report/figures")
    ap.add_argument("--bootstrap", type=int, default=5000)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    version = hashlib.sha256(open(__file__, "rb").read()).hexdigest()[:12]
    created_at = datetime.now(TZ).isoformat(timespec="seconds")

    d = load_cohorts(args.vintage)
    d.to_csv(os.path.join(args.out, "cohort_labels.csv"), index=False)
    bt = backtest(d)
    bt["kind"] = "retrospective"
    bt.to_csv(os.path.join(args.out, "backtest_retrospective.csv"), index=False)

    res = {"created_at": created_at, "script_sha256_12": version,
           "design": {"min_N": MIN_N, "min_train_months": MIN_TRAIN_MONTHS, "gap_months": GAP,
                      "target": "ever90 at MOB6", "features": "ever30 at MOB1, MOB2; ln N; product",
                      "horizon_months": 4},
           "availability": d.groupby("label_status").size().to_dict(),
           "labelled_N100": int(((d.label_status == "observed") & (d.N >= MIN_N)).sum()),
           "test_months": sorted(bt["cohort_month"].dt.strftime("%Y-%m").unique().tolist()),
           "per_product_test_cohorts": bt.groupby("product_id").size().rename(PRODUCT_NAMES).to_dict(),
           "alpha_chosen": bt.groupby("month_idx")["alpha"].first().tolist()}
    res["metrics"] = metrics(bt)
    res["metrics_by_product"] = {PRODUCT_NAMES[p]: {m: 100 * float((t[m] - t["y"]).abs().mean())
                                                    for m in ["B0", "M1", "M2"]}
                                 for p, t in bt.groupby("product_id")}

    d1 = monthly_diff(bt, "B0", "M1")
    d2 = monthly_diff(bt, "M1", "M2")
    s1h4, p1h4 = dm_hln(d1.values, h=4)
    s1h1, p1h1 = dm_hln(d1.values, h=1)
    w1 = stats.wilcoxon(d1.values, alternative="greater")
    s2h4, p2h4 = dm_hln(d2.values, h=4, alternative="two-sided")
    w2 = stats.wilcoxon(d2.values, alternative="two-sided")
    holm = sorted([("M1 vs B0", p1h4), ("M2 vs M1", p2h4)], key=lambda x: x[1])
    adj, prev = {}, 0
    for i, (nm, p) in enumerate(holm):
        prev = max(prev, min(1.0, p * (len(holm) - i)))
        adj[nm] = prev
    res["hypothesis"] = {
        "monthly_diff_B0_minus_M1_pp": (100 * d1).round(3).tolist(),
        "M1_vs_B0": {"T": len(d1), "DM_HLN_h4": s1h4, "p_one_sided_h4": p1h4,
                     "DM_HLN_h1_paired_t": s1h1, "p_one_sided_h1": p1h1,
                     "wilcoxon_stat": float(w1.statistic), "wilcoxon_p": float(w1.pvalue),
                     "months_M1_better": int((d1 > 0).sum())},
        "M2_vs_M1": {"DM_HLN_h4": s2h4, "p_two_sided_h4": p2h4,
                     "wilcoxon_p": float(w2.pvalue), "months_M2_better": int((d2 > 0).sum())},
        "holm_adjusted": adj,
        "bootstrap_month": {"M1_vs_B0": block_bootstrap(bt, "B0", "M1", args.bootstrap),
                            "M2_vs_B0": block_bootstrap(bt, "B0", "M2", args.bootstrap)},
        "bootstrap_moving_block3": {"M1_vs_B0": block_bootstrap(bt, "B0", "M1", args.bootstrap, block=3),
                                    "M2_vs_B0": block_bootstrap(bt, "B0", "M2", args.bootstrap, block=3)}}
    res["Q1_pearson"] = q1_pearson(d)
    res["Q2_roll_factor"] = q2_roll(d, args.bootstrap)
    res["Q3_quarter"] = q3_quarter(d)

    rob = {}
    for name, kw in {"R1_all_sizes": {"min_n": 30}, "R2_rolling_6m": {"window": 6},
                     "R3_predict_at_MOB3": {"mob": 3}, "R4_min_train_4": {"min_train": 4}}.items():
        if kw.get("mob") == 3:
            d3 = load_cohorts(args.vintage, pred_mob=3)
            b = backtest(d3, mob=3)
        else:
            b = backtest(d, **kw)
        mm = metrics(b)
        rob[name] = {"n_test": mm["n_test_cohorts"], "months": mm["n_test_months"],
                     **{m: round(mm[m]["MAE_pp"], 3) for m in ["B0", "M1", "M2"]},
                     "M2_coverage": mm["M2"]["coverage"]}
    for p in sorted(d["product_id"].unique()):
        b = backtest(d, drop_product=p)
        if b.empty:
            continue
        mm = metrics(b)
        rob[f"R5_without_{PRODUCT_NAMES[p].replace(' ', '_')}"] = {
            "n_test": mm["n_test_cohorts"], **{m: round(mm[m]["MAE_pp"], 3) for m in ["B0", "M1", "M2"]}}
    res["robustness"] = rob

    pr = prospective(d, created_at, version)
    pr.to_csv(os.path.join(args.out, f"prospective_predictions_{datetime.now(TZ):%Y%m%d_%H%M%S}.csv"),
              index=False)
    res["prospective"] = {"n": len(pr), "cohorts": sorted(pr["cohort_month"].dt.strftime("%Y-%m").unique().tolist())}

    with open(os.path.join(args.out, "metrics_mob6.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=2, default=lambda o: float(o) if isinstance(o, (np.floating, np.integer)) else str(o))
    try:
        import mob6_figures
        mob6_figures.make_all(d, bt, res, args.figures, args.vintage)
    except ImportError:
        pass
    print(json.dumps(res["metrics"], indent=1, default=float))
    return res


if __name__ == "__main__":
    main()
