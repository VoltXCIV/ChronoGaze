"""Backtests of IHSG stocks leave out the bars on which nobody traded.

A bar is empty when Open = High = Low = Close and its volume is 0 (a suspended stock, or a day without
any trade). Both must hold: a flat bar with volume, or a bar that moved, is kept. The price files and
the chart keep every bar; only the data a backtest reads is filtered, and its swings are found again on
the bars that are left.

Only IHSG stocks: an index, forex, crypto or commodity series may simply have no volume. A file whose
volume is 0 on every bar has no volume data at all, so nothing is dropped from it.
"""
from __future__ import annotations

import re

import pandas as pd

from shared.swing_detector import tag_bars


def is_idx_stock(symbol: str) -> bool:
    """"IDX:BBCA" or "BBCA.JK"; not the composite or another index of the exchange."""
    s = str(symbol or "").strip().upper()
    return s not in ("IDX:COMPOSITE", "IDX:LQ45") and bool(re.fullmatch(r"IDX:[A-Z0-9]+|[A-Z0-9]+\.JK", s))


def empty_bars(df: pd.DataFrame) -> pd.Series:
    """True for the bars with Open = High = Low = Close and volume 0."""
    if "Volume" not in df.columns or not (df["Volume"] > 0).any():
        return pd.Series(False, index=df.index)
    o = df["Open"]
    return (df["Volume"] == 0) & (o == df["High"]) & (o == df["Low"]) & (o == df["Close"])


def traded_bars(tagged: pd.DataFrame) -> pd.DataFrame:
    """`tagged` (output of tag_bars) without its empty bars and with the swings of the bars left;
    the same object when there is nothing to drop."""
    empty = empty_bars(tagged)
    if not empty.any():
        return tagged
    return tag_bars(tagged[~empty].drop(columns="Tag", errors="ignore").reset_index(drop=True))
