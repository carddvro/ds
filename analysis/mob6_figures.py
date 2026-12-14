"""Five figures for the approved MOB6 analysis (called from mob6_compare.py)."""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

NAMES = {4: "consumer loan", 24: "mortgage", 34: "car loan", 51: "microloan"}
COL = {4: "#0072B2", 24: "#E69F00", 34: "#009E73", 51: "#CC79A7"}       # fixed order, CVD-safe
MCOL = {"B0": "#8C8C8C", "M1": "#0072B2", "M2": "#D55E00"}
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "axes.axisbelow": True, "grid.color": "#E6E6E6", "grid.linewidth": 0.6})


def _save(fig, out, name, tight=True):
    os.makedirs(out, exist_ok=True)
    if tight:
        fig.tight_layout(rect=(0, 0.08, 1, 1) if fig.legends else (0, 0, 1, 1))
    fig.savefig(os.path.join(out, name), dpi=160)
    plt.close(fig)


def fig1_vintage(vintage_csv, out):
    v = pd.read_csv(vintage_csv)
    fig, ax = plt.subplots(1, 2, figsize=(8.5, 3.2), sharex=True)
    for p, t in v.groupby("product_id"):
        w = t.groupby("mob").apply(lambda s: pd.Series({
            "e30": np.average(s["ever30_pct"], weights=s["n_loans"]),
            "e90": np.average(s["ever90_pct"], weights=s["n_loans"])}))
        ax[0].plot(w.index, w["e30"], marker="o", ms=3, lw=2, color=COL[p], label=NAMES[p])
        ax[1].plot(w.index, w["e90"], marker="o", ms=3, lw=2, color=COL[p], label=NAMES[p])
    ax[0].set_title("Ever 30+ by month on book")
    ax[1].set_title("Ever 90+ by month on book")
    for a in ax:
        a.set_xlabel("months on book (MOB)")
        a.set_ylabel("% of loans (loan-weighted mean of cohorts)")
        a.axvline(2, color="#999", ls=":", lw=1)
        a.axvline(6, color="#999", ls=":", lw=1)
    ax[1].legend(frameon=False, fontsize=8)
    _save(fig, out, "mob6_fig1_vintage_curves.png")


def fig2_availability(d, out):
    st = {"observed": 2, "pending": 1, "not_due": 0}
    piv = d.assign(s=d["label_status"].map(st)).pivot_table(
        index="cohort_month", columns="product_id", values="s")
    fig, ax = plt.subplots(figsize=(5.2, 5.2))
    cmap = matplotlib.colors.ListedColormap(["#F0F0F0", "#FDD49E", "#4A90C2"])
    ax.imshow(piv.to_numpy(), aspect="auto", cmap=cmap, vmin=0, vmax=2)
    ax.set_yticks(range(len(piv)), [c.strftime("%Y-%m") for c in piv.index], fontsize=7)
    ax.set_xticks(range(piv.shape[1]), [NAMES[p] for p in piv.columns], rotation=20)
    ax.grid(False)
    for i in range(piv.shape[0]):
        for j in range(piv.shape[1]):
            if np.isnan(piv.iat[i, j]):
                ax.text(j, i, "n<30", ha="center", va="center", fontsize=6, color="#777")
    h = [matplotlib.patches.Patch(color=c, label=l) for c, l in
         zip(["#4A90C2", "#FDD49E", "#F0F0F0"], ["observed (MOB6 known)", "pending (MOB2 known)", "not due"])]
    ax.legend(handles=h, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=3, frameon=False, fontsize=7)
    ax.set_title("Outcome availability, vintage as of end of November 2026")
    _save(fig, out, "mob6_fig2_availability.png")


def fig3_early_late(d, out):
    lab = d[(d["label_status"] == "observed") & (d["N"] >= 100)]
    fig, ax = plt.subplots(figsize=(5.4, 4))
    for p, t in lab.groupby("product_id"):
        ax.scatter(100 * t["r30_2"], 100 * t["y"], s=np.clip(t["N"] / 40, 12, 120), color=COL[p],
                   alpha=0.8, edgecolor="white", linewidth=0.8, label=NAMES[p])
        rf = (t["N"] * t["y"]).sum() / (t["N"] * t["r30_2"]).sum()
        xs = np.linspace(0, 100 * t["r30_2"].max() * 1.05, 20)
        ax.plot(xs, rf * xs, color=COL[p], lw=1.2, ls="--")
    ax.set_xlabel("ever 30+ at MOB2, %")
    ax.set_ylabel("ever 90+ at MOB6, %")
    ax.set_title("Early signal vs outcome (dashed: product roll factor)")
    ax.legend(frameon=False, fontsize=8)
    _save(fig, out, "mob6_fig3_early_vs_late.png")


def fig4_forecast(bt, out):
    prods = [p for p in [4, 24, 51] if p in bt["product_id"].unique()]
    fig, ax = plt.subplots(1, len(prods), figsize=(10, 3.2))
    for a, p in zip(np.atleast_1d(ax), prods):
        t = bt[bt["product_id"] == p].sort_values("cohort_month")
        x = t["cohort_month"].dt.strftime("%y-%m")
        a.fill_between(x, 100 * t["M2_lo"], 100 * t["M2_hi"], color=MCOL["M2"], alpha=0.12, lw=0,
                       label="M2 95% PI")
        for m in ["B0", "M1", "M2"]:
            a.plot(x, 100 * t[m], color=MCOL[m], lw=2, marker="o", ms=3, label=m)
        a.plot(x, 100 * t["y"], color="black", lw=0, marker="s", ms=5, label="actual")
        a.set_title(NAMES[p])
        a.set_ylabel("ever 90+ at MOB6, %")
        a.tick_params(axis="x", rotation=45, labelsize=7)
    h, l = np.atleast_1d(ax)[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=5, frameon=False, fontsize=8)
    fig.subplots_adjust(bottom=0.25)
    fig.suptitle("Retrospective forecasts made at MOB2, test cohorts 2025-10 to 2026-05", fontsize=9)
    _save(fig, out, "mob6_fig4_forecast_vs_actual.png")


def fig5_compare(bt, out, B=5000, seed=42):
    rng = np.random.default_rng(seed)
    months = np.array(sorted(bt["month_idx"].unique()))
    by = {m: bt[bt["month_idx"] == m] for m in months}
    boot = {m: [] for m in ["B0", "M1", "M2"]}
    for _ in range(B):
        s = pd.concat([by[m] for m in rng.choice(months, len(months))])
        for m in boot:
            boot[m].append(100 * (s[m] - s["y"]).abs().mean())
    fig, ax = plt.subplots(figsize=(4.6, 3.2))
    for i, m in enumerate(["B0", "M1", "M2"]):
        mae = 100 * (bt[m] - bt["y"]).abs().mean()
        lo, hi = np.percentile(boot[m], [2.5, 97.5])
        ax.bar(i, mae, color=MCOL[m], width=0.6)
        ax.errorbar(i, mae, yerr=[[mae - lo], [hi - mae]], color="black", capsize=4, lw=1)
        ax.text(i, hi + 0.2, f"{mae:.2f}", ha="center", fontsize=8)
    ax.set_xticks([0, 1, 2], ["B0 baseline", "M1 roll-rate", "M2 binomial GLM"])
    ax.set_ylabel("MAE, percentage points")
    ax.set_title(f"Test MAE, 95% month-block bootstrap CI\n(n={len(bt)} cohorts, {len(months)} issue months)")
    _save(fig, out, "mob6_fig5_model_comparison.png")


def make_all(d, bt, res, out, vintage_csv="evidence/collected/vintage_backfill.csv"):
    fig1_vintage(vintage_csv, out)
    fig2_availability(d, out)
    fig3_early_late(d, out)
    fig4_forecast(bt, out)
    fig5_compare(bt, out)
