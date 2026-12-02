"""Train and compare swing prediction models (LightGBM) on the ChronoGaze dataset.

    python -m ml.train_swing --data dataset.parquet --out results/

Time-based split with an embargo around each boundary (labels look up to a
few bars ahead, so rows right before a boundary are dropped):
    train  < 2020-01-01
    valid  2020-01-01 .. 2021-12-31   (early stopping only)
    test   >= 2022-01-01              (reported)

Feature sets compared on the same rows:
    price         ticker price/volume + causal swings/trend + IHSG context
    price_cal     + calendar (dow, month, day of year)
    price_sec     + sector tags
    full          price + calendar + sector + astro + sector-astro matches
    placebo       like full, but astro/match computed for a sky 777 days off
    astro_only    sector + astro + matches, no price at all
    placebo_only  sector + placebo astro + matches
If `full` does not beat `placebo`, the astro features add nothing beyond what
any equally rich time-varying noise would add.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score

TRAIN_END = pd.Timestamp("2020-01-01")
VALID_END = pd.Timestamp("2022-01-01")
TRAIN_START = pd.Timestamp("2005-01-01")
EMBARGO_DAYS = 30
TARGETS = ["y_sh_d3h5", "y_sl_d3h5", "y_sh_r1h1", "y_sl_r1h1"]

PARAMS = dict(objective="binary", learning_rate=0.05, num_leaves=63, min_data_in_leaf=500,
              feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1, lambda_l2=10.0,
              verbose=-1, seed=7, deterministic=True, num_threads=4)
MAX_ROUNDS = 1500
EARLY_STOP = 100


def feature_sets(cols: list[str]) -> dict[str, list[str]]:
    g = lambda *pfx: [c for c in cols if c.startswith(pfx)]
    price = g("p_", "sw_", "mkt_")
    cal, sec = g("cal_"), g("sec_")
    astro, plc = g("astro_", "match_"), g("plc_")
    return {
        "price": price,
        "price_cal": price + cal,
        "price_sec": price + sec,
        "full": price + cal + sec + astro,
        "placebo": price + cal + sec + plc,
        "astro_only": sec + astro,
        "placebo_only": sec + plc,
    }


def split(df: pd.DataFrame):
    d = df["Date"]
    emb = pd.Timedelta(days=EMBARGO_DAYS)
    ok = df["label_ok"] & (df["p_flat_bar"] == 0) & df["p_natr14"].notna() & (d >= TRAIN_START)
    tr = ok & (d < TRAIN_END - emb)
    va = ok & (d >= TRAIN_END) & (d < VALID_END - emb)
    te = ok & (d >= VALID_END)
    return tr.to_numpy(), va.to_numpy(), te.to_numpy()


def metrics(y: np.ndarray, p: np.ndarray) -> dict:
    k = max(1, int(len(p) * 0.10))
    top = np.argsort(-p)[:k]
    return {"auc": roc_auc_score(y, p), "pr_auc": average_precision_score(y, p),
            "logloss": log_loss(y, np.clip(p, 1e-6, 1 - 1e-6)), "base_rate": float(y.mean()),
            "prec_top10": float(y[top].mean()), "lift_top10": float(y[top].mean() / y.mean())}


def block_bootstrap_auc_diff(y, pa, pb, months, n=200, seed=0) -> dict:
    """AUC(a) - AUC(b) with months resampled as blocks (rows within a month are correlated)."""
    rng = np.random.default_rng(seed)
    uniq = np.unique(months)
    idx_by = {m: np.flatnonzero(months == m) for m in uniq}
    diffs = []
    for _ in range(n):
        pick = np.concatenate([idx_by[m] for m in rng.choice(uniq, len(uniq))])
        diffs.append(roc_auc_score(y[pick], pa[pick]) - roc_auc_score(y[pick], pb[pick]))
    diffs = np.array(diffs)
    return {"diff": float(roc_auc_score(y, pa) - roc_auc_score(y, pb)),
            "ci95": [float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))],
            "p_le_0": float((diffs <= 0).mean())}


def run(data, out: Path, targets=TARGETS, sets: list[str] | None = None) -> dict:
    """`data` is a parquet path or a DataFrame built by ml.features (or adapted to its prefixes)."""
    out.mkdir(parents=True, exist_ok=True)
    df = data if isinstance(data, pd.DataFrame) else pd.read_parquet(data)
    tr, va, te = split(df)
    fsets = feature_sets(list(df.columns))
    if sets:
        fsets = {k: v for k, v in fsets.items() if k in sets}
    months = df.loc[te, "Date"].dt.to_period("M").astype(str).to_numpy()
    years = df.loc[te, "Date"].dt.year.to_numpy()
    report = {"rows": {"train": int(tr.sum()), "valid": int(va.sum()), "test": int(te.sum())},
              "tickers": int(df["Ticker"].nunique()),
              "test_period": [str(df.loc[te, "Date"].min().date()), str(df.loc[te, "Date"].max().date())],
              "results": {}, "bootstrap": {}, "yearly_auc": {}, "importance": {}}
    preds = {}
    for target in targets:
        y = df[target].to_numpy()
        report["results"][target] = {}
        for name, cols in fsets.items():
            X = df[cols]
            dtr = lgb.Dataset(X[tr], y[tr], free_raw_data=False)
            dva = lgb.Dataset(X[va], y[va], reference=dtr)
            model = lgb.train(PARAMS, dtr, MAX_ROUNDS, valid_sets=[dva],
                              callbacks=[lgb.early_stopping(EARLY_STOP, verbose=False)])
            p = model.predict(X[te], num_iteration=model.best_iteration)
            m = metrics(y[te], p)
            m["valid_auc"] = roc_auc_score(y[va], model.predict(X[va], num_iteration=model.best_iteration))
            m["rounds"], m["n_features"] = model.best_iteration, len(cols)
            report["results"][target][name] = m
            preds[(target, name)] = p
            print(f"{target:10s} {name:13s} test AUC {m['auc']:.4f}  PR-AUC {m['pr_auc']:.4f}  "
                  f"lift@10% {m['lift_top10']:.2f}  rounds {m['rounds']}", flush=True)
            if name in ("price", "full"):
                report["yearly_auc"].setdefault(target, {})[name] = {
                    int(yr): float(roc_auc_score(y[te][years == yr], p[years == yr])) for yr in np.unique(years)}
            if name == "full":
                imp = pd.Series(model.feature_importance("gain"), index=cols)
                imp = (imp / imp.sum()).sort_values(ascending=False)
                report["importance"][target] = {
                    "top25": {k: float(v) for k, v in imp.head(25).items()},
                    "group_share": {grp: float(imp[[c for c in cols if c.startswith(pf)]].sum())
                                    for grp, pf in [("price", ("p_",)), ("swing", ("sw_",)), ("market", ("mkt_",)),
                                                    ("calendar", ("cal_",)), ("sector", ("sec_",)),
                                                    ("astro", ("astro_",)), ("match", ("match_",))]}}
        yt = y[te]
        pairs = [("full", "price"), ("full", "placebo"), ("price_cal", "price"), ("astro_only", "placebo_only")]
        report["bootstrap"][target] = {
            f"{a}-{b}": block_bootstrap_auc_diff(yt, preds[(target, a)], preds[(target, b)], months)
            for a, b in pairs if (target, a) in preds and (target, b) in preds}
    (out / "metrics.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("ml_results"))
    ap.add_argument("--targets", nargs="*", default=TARGETS)
    ap.add_argument("--sets", nargs="*")
    a = ap.parse_args()
    run(a.data, a.out, a.targets, a.sets)
