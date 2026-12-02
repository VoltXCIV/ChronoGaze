"""Cross-check: run the same training on the merged dataset built by ml/build_dataset.py.

    python -m ml.train_on_merged --data chronogaze_dataset.parquet --out results_merged/

Only stocks are used. Labels are recomputed here with ml.features.add_labels so
both datasets are scored on identical targets. Its feature columns are mapped
onto the prefixes train_swing expects:
    px_, swing_, trend_, mkt_  -> price group      px_weekday, px_month -> cal_
    sector_                    -> sec_             astro_               -> astro_
Placebo: every astro_ column replaced by the value of the same column 777
calendar days earlier (taken from the date-level sky), so `full` vs `placebo`
tests whether the real sky adds anything.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from ml.features import add_labels
from ml.train_swing import TARGETS, run

PLACEBO_SHIFT_DAYS = 777


def adapt(df: pd.DataFrame) -> pd.DataFrame:
    df = df[df["asset_type"] == "stock"].sort_values(["Ticker", "Date"]).reset_index(drop=True)
    df["Date"] = pd.to_datetime(df["Date"])
    parts = []
    for _, g in df.groupby("Ticker", sort=False):
        parts.append(add_labels(g.copy()))
    df = pd.concat(parts, ignore_index=True)

    ren = {}
    for c in df.columns:
        if c in ("px_weekday", "px_month"):
            ren[c] = "cal_" + c[3:]
        elif c.startswith(("px_", "swing_", "trend_", "mkt_")) and c != "trend_state":
            ren[c] = "p_" + c if not c.startswith("mkt_") else c
            if c.startswith("px_"):
                ren[c] = "p_" + c[3:]
            elif c.startswith(("swing_", "trend_")):
                ren[c] = "sw_" + c
        elif c.startswith("sector_"):
            ren[c] = "sec_" + c[7:]
    df = df.rename(columns=ren)
    for c in df.columns:
        if df[c].dtype == bool:
            df[c] = df[c].astype(np.int8)
    obj = [c for c in df.columns if c.startswith(("p_", "sw_", "mkt_", "cal_", "sec_", "astro_"))
           and not pd.api.types.is_numeric_dtype(df[c])]
    df = df.drop(columns=obj)

    # columns train_swing.split needs
    h, l, v = df["High"], df["Low"], df["Volume"]
    df["p_flat_bar"] = ((h == l) | (v == 0)).astype(float)
    pc = df.groupby("Ticker")["Close"].shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    df["p_natr14"] = tr.groupby(df["Ticker"]).transform(lambda s: s.rolling(14, min_periods=5).mean()) / df["Close"]

    # placebo sky: date-level astro table shifted back PLACEBO_SHIFT_DAYS
    astro_cols = [c for c in df.columns if c.startswith("astro_")]
    sky = df.groupby("Date")[astro_cols].first().sort_index()
    shifted = sky.reindex(sky.index - pd.Timedelta(days=PLACEBO_SHIFT_DAYS), method="nearest")
    shifted.index = sky.index
    shifted.columns = ["plc_" + c for c in astro_cols]
    df = df.merge(shifted, left_on="Date", right_index=True, how="left")
    return df


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("ml_results_merged"))
    ap.add_argument("--targets", nargs="*", default=TARGETS)
    ap.add_argument("--sets", nargs="*")
    a = ap.parse_args()
    run(adapt(pd.read_parquet(a.data)), a.out, a.targets, a.sets)
