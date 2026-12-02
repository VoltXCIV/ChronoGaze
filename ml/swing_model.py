"""Swing prediction used by the app: train, save and load the price-only model.

    python -m ml.swing_model                 # train on data/*.csv, write ml/model/

Training showed the astronomy features add nothing (astro_only AUC ~0.50, and
`full` is no better than `price` or the placebo), so the model the app uses is
the `price` feature set only: the ticker's own price/volume, causal swings and
trend, and IHSG context. Every feature on bar t uses data up to the close of t.

Split (same dates as ml.train_swing):
    1. fit on < 2020, early-stop on 2020-2021  -> number of rounds
    2. refit on everything < 2022 with that many rounds  -> saved model
    3. score 2022+ (never seen in 1 or 2): reported AUC, base rate, and the
       score distribution used for the "top 10%" flag in the app.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ml.features import (DATA_DIR, INDEX_FILE, TICKER_FILE, add_labels, causal_swing_features,
                         market_features, price_features)

MODEL_DIR = Path(__file__).resolve().parent / "model"
META_FILE = MODEL_DIR / "meta.json"
TARGETS = {
    "y_sh_d3h5": "Swing High dalam 5 hari",
    "y_sl_d3h5": "Swing Low dalam 5 hari",
    "y_sh_r1h1": "Swing High besok",
    "y_sl_r1h1": "Swing Low besok",
}
MARKET_TOLERANCE = pd.Timedelta(days=5)   # IHSG bar at most this old is used for a stock bar
TOP_PCT = 10


# ---------------------------------------------------------------- features
def ticker_features(df: pd.DataFrame, market: pd.DataFrame) -> pd.DataFrame:
    """Price-only features for one ticker. `df` has Date, Open, High, Low, Close, Volume.

    Returns one row per bar (same order) with the p_/sw_/mkt_ columns plus
    `mkt_date`, the IHSG date the mkt_ columns came from."""
    df = df.reset_index(drop=True)
    feats, atr = price_features(df)
    sw = causal_swing_features(df["High"].to_numpy(float), df["Low"].to_numpy(float),
                               df["Close"].to_numpy(float), atr.to_numpy(float))
    out = pd.concat([df[["Date"]], feats, pd.DataFrame(sw, index=df.index)], axis=1)
    out["Date"] = pd.to_datetime(out["Date"])
    mkt = market.rename(columns={"Date": "mkt_date"}).sort_values("mkt_date")
    mkt["mkt_date"] = pd.to_datetime(mkt["mkt_date"])
    out = pd.merge_asof(out, mkt, left_on="Date", right_on="mkt_date", direction="backward",
                        tolerance=MARKET_TOLERANCE)
    return out


def feature_columns(cols) -> list[str]:
    return [c for c in cols if c.startswith(("p_", "sw_", "mkt_")) and c not in ("p_flat_bar", "mkt_date")]


# ---------------------------------------------------------------- training
def build_training_set(progress=print) -> pd.DataFrame:
    from shared.csv_loader import load_ohlc_csv
    market = market_features()
    files = sorted(p for p in DATA_DIR.iterdir() if TICKER_FILE.match(p.name))
    parts = []
    for k, p in enumerate(files):
        try:
            df = load_ohlc_csv(p)
            if len(df) < 200:
                continue
            df = add_labels(df)
            f = ticker_features(df, market)
            for c in [c for c in df.columns if c.startswith("y_")] + ["label_ok"]:
                f[c] = df[c].to_numpy()
            f.insert(0, "Ticker", p.stem)
            parts.append(f)
        except Exception as e:                       # noqa: BLE001
            progress(f"skip {p.name}: {e}")
        if progress and (k + 1) % 50 == 0:
            progress(f"{k + 1}/{len(files)} tickers")
    return pd.concat(parts, ignore_index=True)


def train(out: Path = MODEL_DIR, progress=print) -> dict:
    import lightgbm as lgb
    from sklearn.metrics import roc_auc_score

    from ml.train_swing import EARLY_STOP, EMBARGO_DAYS, MAX_ROUNDS, PARAMS, TRAIN_END, TRAIN_START, VALID_END

    data = build_training_set(progress)
    cols = feature_columns(data.columns)
    d = data["Date"]
    emb = pd.Timedelta(days=EMBARGO_DAYS)
    ok = data["label_ok"] & (data["p_flat_bar"] == 0) & data["p_natr14"].notna() & (d >= TRAIN_START)
    tr, va = ok & (d < TRAIN_END - emb), ok & (d >= TRAIN_END) & (d < VALID_END - emb)
    fit, te = ok & (d < VALID_END - emb), ok & (d >= VALID_END)
    X = data[cols]
    out.mkdir(parents=True, exist_ok=True)
    meta = {"features": cols, "tickers": int(data["Ticker"].nunique()),
            "test_period": [str(d[te].min().date()), str(d[te].max().date())], "targets": {}}
    for target, label in TARGETS.items():
        y = data[target].to_numpy()
        m1 = lgb.train(PARAMS, lgb.Dataset(X[tr], y[tr]), MAX_ROUNDS,
                       valid_sets=[lgb.Dataset(X[va], y[va])],
                       callbacks=[lgb.early_stopping(EARLY_STOP, verbose=False)])
        rounds = max(1, int(m1.best_iteration * 1.15))   # a bit more data than step 1
        model = lgb.train(PARAMS, lgb.Dataset(X[fit], y[fit]), rounds)
        p = model.predict(X[te])
        yt = y[te]
        thr = float(np.percentile(p, 100 - TOP_PCT))
        top = p >= thr
        meta["targets"][target] = {
            "label": label, "rounds": rounds, "test_auc": float(roc_auc_score(yt, p)),
            "base_rate": float(yt.mean()), "top_threshold": thr,
            "top_hit_rate": float(yt[top].mean()),
            "quantiles": [float(q) for q in np.percentile(p, np.arange(101))],
        }
        model.save_model(str(out / f"{target}.txt"))
        progress(f"{target}: test AUC {meta['targets'][target]['test_auc']:.4f}  "
                 f"base {yt.mean():.3f}  top10% hit {yt[top].mean():.3f}  rounds {rounds}")
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    return meta


# ---------------------------------------------------------------- predicting
class SwingModel:
    """Loaded models + meta. `predict(df)` scores every bar of one ticker."""

    def __init__(self, model_dir: Path = MODEL_DIR):
        import lightgbm as lgb
        self.meta = json.loads((model_dir / "meta.json").read_text())
        self.features = self.meta["features"]
        # read as text with CRLF -> LF: a Windows checkout (git autocrlf) breaks LightGBM's own file reader
        self.models = {t: lgb.Booster(model_str=(model_dir / f"{t}.txt").read_bytes().decode().replace("\r\n", "\n"))
                       for t in self.meta["targets"]}

    @staticmethod
    def available(model_dir: Path = MODEL_DIR) -> bool:
        return (model_dir / "meta.json").exists()

    def predict(self, df: pd.DataFrame, market: pd.DataFrame | None = None, last_n: int | None = None) -> pd.DataFrame:
        """Probabilities per bar: Date, mkt_date, flat_bar, and per target `<t>` (prob),
        `<t>_pct` (percentile vs 2022+ scores) and `<t>_top` (in the top 10%)."""
        if market is None:
            market = market_features()
        f = ticker_features(df[["Date", "Open", "High", "Low", "Close", "Volume"]], market)
        if last_n:
            f = f.iloc[-last_n:]
        out = f[["Date", "mkt_date"]].copy()
        out["flat_bar"] = f["p_flat_bar"].to_numpy() > 0
        X = f[self.features]
        for t, model in self.models.items():
            m = self.meta["targets"][t]
            p = model.predict(X)
            out[t] = p
            out[t + "_pct"] = np.interp(p, m["quantiles"], np.arange(101))
            out[t + "_top"] = p >= m["top_threshold"]
        return out.reset_index(drop=True)


def market_file() -> Path:
    return DATA_DIR / INDEX_FILE


if __name__ == "__main__":
    train()
