"""Which chart candles a backtest detail table talks about, so the chart can highlight them.

The backtest works in WIB, the chart in the data's own clock time (e.g. MetaTrader server time).
Every span is therefore looked up on the bars in WIB and returned as the chart's own bar times:
[first bar, last bar] as "YYYY-MM-DD HH:MM:SS". The chart turns those into candles, also when it shows
merged D / W / M candles.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FMT = "%Y-%m-%d %H:%M:%S"


def bar_spans(dates: pd.Series, wib: pd.Series, start, end) -> list[list[str] | None]:
    """One [first, last] per (start, end) pair (WIB, both inclusive); None when no bar lies in it.
    `dates` are the chart's bar times, `wib` the same bars in WIB."""
    shown = pd.DatetimeIndex(dates)
    t = pd.DatetimeIndex(wib).values
    i0 = np.searchsorted(t, pd.DatetimeIndex(start).values, side="left")
    i1 = np.searchsorted(t, pd.DatetimeIndex(end).values, side="right") - 1
    return [[shown[a].strftime(FMT), shown[b].strftime(FMT)] if b >= a else None for a, b in zip(i0, i1)]


def event_spans(dates: pd.Series, wib: pd.Series, times, window: int, tf: pd.Timedelta) -> list[list[str] | None]:
    """The candles tested around each event: its own candle +/- `window` candles of length `tf`."""
    t = pd.DatetimeIndex(times)
    # a candle that starts at b holds the event when b <= t < b + tf
    start = t - (window + 1) * tf + pd.Timedelta(1, "ns")
    return bar_spans(dates, wib, start, t + window * tf)
