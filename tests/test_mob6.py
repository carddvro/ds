"""Tests for the approved MOB6 analysis (synthetic fixtures only; no bank access)."""
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "analysis"))
import mob6_compare as mc  # noqa: E402


def synthetic_vintage(roll=0.5, months=18, n=1000, seed=0, products=(4, 24)):
    """Clearly labelled SYNTHETIC vintage: ever90@MOB6 = roll * ever30@MOB2 exactly (in counts)."""
    rng = np.random.default_rng(seed)
    rows = []
    for p in products:
        for i in range(months):
            c = pd.Timestamp("2025-01-01") + pd.DateOffset(months=i)
            r30_2 = rng.uniform(0.08, 0.20)
            k30 = round(r30_2 * n)
            k90 = round(roll * k30)
            max_mob = months - i  # younger cohorts have fewer months on book
            for mob in range(1, min(max_mob, 12) + 1):
                e30 = 0.0 if mob == 1 else k30 / n
                e90 = k90 / n if mob >= 6 else 0.0
                rows.append({"run_id": "synthetic", "source": "synthetic", "product_id": p,
                             "cohort_month": c.strftime("%Y-%m-%d"), "mob": mob, "n_loans": n,
                             "ever30_pct": 100 * e30, "ever60_pct": 100 * e90, "ever90_pct": 100 * e90})
    return pd.DataFrame(rows)


@pytest.fixture
def cohorts(tmp_path):
    f = tmp_path / "vintage.csv"
    synthetic_vintage().to_csv(f, index=False)
    return mc.load_cohorts(f)


def test_no_leakage_in_folds(cohorts):
    """T6: every training label is available on or before the prediction date of its test cohort."""
    lab = cohorts[cohorts["label_status"] == "observed"]
    for c in sorted(lab["month_idx"].unique()):
        train = lab[lab["month_idx"] <= c - mc.GAP]
        if train.empty:
            continue
        pred_date = lab[lab["month_idx"] == c]["prediction_date"].iloc[0]
        assert (train["label_available_date"] <= pred_date).all()
    bt = mc.backtest(cohorts)          # backtest also asserts this internally
    assert len(bt) > 0
    assert (bt["train_months"] >= mc.MIN_TRAIN_MONTHS).all()


def test_m1_recovers_roll_factor_and_b0_hand_computed(cohorts):
    """T7: M1 recovers a known roll factor within 1%; B0 equals a hand-computed weighted mean."""
    lab = cohorts[cohorts["label_status"] == "observed"]
    train, test = lab[lab["month_idx"] <= 5], lab[lab["month_idx"] == 9]
    pred = mc.m1(train, test)
    implied = pred / test["r30_2"].to_numpy()
    assert np.allclose(implied, 0.5, rtol=0.01)
    t4 = train[train["product_id"] == 4]
    hand = (t4["N"] * t4["y"]).sum() / t4["N"].sum()
    got = mc.b0(train, test[test["product_id"] == 4])
    assert np.allclose(got, hand)


def test_censored_cohorts_never_train_or_test(cohorts):
    """Pending and not-due cohorts never enter training or evaluation."""
    bt = mc.backtest(cohorts)
    pending = set(cohorts.loc[cohorts["label_status"] != "observed", "cohort_month"])
    assert not pending & set(bt["cohort_month"])
    assert set(cohorts["label_status"]) <= {"observed", "pending", "not_due"}


def test_predictions_within_unit_interval(cohorts):
    """Predicted rates and interval bounds stay inside [0, 1], also for extreme inputs."""
    lab = cohorts[cohorts["label_status"] == "observed"]
    m = mc.M2(0.0).fit(lab)
    extreme = lab.head(4).copy()
    extreme["r30_1"], extreme["r30_2"] = 1.0, 1.0
    p, lo, hi = m.predict(extreme, interval=True)
    for arr in (p, lo, hi):
        assert np.all((arr >= 0) & (arr <= 1))
    assert np.all(mc.m1(lab, extreme) <= 1)


def test_zero_counts_and_zero_denominator():
    """Zero events are smoothed before the logit; a zero 30+ denominator gives no inf/NaN."""
    s = mc.smooth(np.array([0.0, 1.0]), np.array([100, 100]))
    assert np.all((s > 0) & (s < 1)) and np.all(np.isfinite(mc.logit(s)))
    train = pd.DataFrame({"product_id": [4, 4], "N": [100, 100], "y": [0.0, 0.0], "r30_2": [0.0, 0.0]})
    test = pd.DataFrame({"product_id": [4], "N": [100], "r30_2": [0.1]})
    assert np.all(np.isfinite(mc.m1(train, test)))


def test_dm_and_bootstrap_are_reproducible(cohorts):
    bt = mc.backtest(cohorts)
    a = mc.block_bootstrap(bt, "B0", "M1", B=200)
    b = mc.block_bootstrap(bt, "B0", "M1", B=200)
    assert a == b
    stat, p = mc.dm_hln(np.array([0.1, 0.2, 0.15, 0.3, 0.05, 0.2]), h=4)
    assert np.isfinite(stat) and 0 <= p <= 1


def test_committed_snapshot_reproduces_metrics():
    """End to end on the committed snapshot: metrics equal the committed results (if present)."""
    root = os.path.join(os.path.dirname(__file__), "..")
    vint = os.path.join(root, "evidence", "collected", "vintage_backfill.csv")
    exp = os.path.join(root, "results", "mob6", "metrics_mob6.json")
    if not (os.path.exists(vint) and os.path.exists(exp)):
        pytest.skip("snapshot or committed metrics not present")
    import json
    expected = json.load(open(exp, encoding="utf-8"))["metrics"]
    bt = mc.backtest(mc.load_cohorts(vint))
    got = mc.metrics(bt)
    for m in ["B0", "M1", "M2"]:
        assert abs(got[m]["MAE_pp"] - expected[m]["MAE_pp"]) < 1e-9


def test_sql_queries_run_on_snapshot():
    """The project SQL queries execute on the committed snapshot without bank access."""
    root = os.path.join(os.path.dirname(__file__), "..")
    if not os.path.exists(os.path.join(root, "evidence", "collected", "vintage_backfill.csv")):
        pytest.skip("snapshot not present")
    sys.path.insert(0, os.path.join(root, "sql"))
    import glob
    import run_queries
    con = run_queries.build_memory_db()
    files = sorted(glob.glob(os.path.join(root, "sql", "q*.sql")))
    assert len(files) >= 5
    for f in files:
        q = open(f, encoding="utf-8").read()
        df = pd.read_sql_query(q, con, params=run_queries.PARAMS if ":prediction_date" in q else None)
        assert len(df) > 0, os.path.basename(f)
