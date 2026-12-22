"""Candle timelines for the Time Geometry Calculator.

The Calculator counts distances in candles of the loaded data, for any
timeframe (1D, 4H, 15m, weekly ...). Past candles are the data itself. Future
candles follow the data's own pattern over its last PATTERN_DAYS trading days:
  * which weekdays trade (crypto: every day; most markets: Monday to Friday);
  * which times of day have a candle on each weekday (sessions, lunch breaks,
    a shorter Friday), taken from that weekday's fullest day in the window;
  * IHSG: the BEI holidays from the database are skipped.
Weekly and monthly data step by a week or a month.

Times are wall-clock times of the data (the CSV's own time zone), sent to the
page as minutes since 1970 with the wall-clock time read as UTC.
"""
from __future__ import annotations

import math
from collections.abc import Iterable

import numpy as np
import pandas as pd

PATTERN_DAYS = 20
MIN_FUTURE = 120          # future candles at least, so manual swings have room
MAX_FUTURE = 20000
MAX_PAST = 20000          # data candles sent at most; longer data starts near the oldest swing
PAST_MARGIN = 2000        # candles kept before the oldest swing when the data is cut
MAX_RATIO = 2.618         # the largest Fibonacci ratio the Calculator projects with


def _times(dates) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(pd.Series(dates))).sort_values().unique()


def is_intraday(dates) -> bool:
    t = _times(dates)
    return bool(len(t)) and bool((t != t.normalize()).any())


def candle_step(dates) -> pd.Timedelta:
    """Typical distance between candles (median of the last 500)."""
    t = _times(dates)
    if len(t) < 2:
        return pd.Timedelta(days=1)
    seconds = np.diff(t[-501:].values) / np.timedelta64(1, "s")
    return pd.Timedelta(seconds=float(np.median(seconds)))


def timeframe_label(dates) -> str:
    step = candle_step(dates)
    minutes = int(round(step.total_seconds() / 60))
    if minutes < 60:
        return f"{max(minutes, 1)}m"
    if minutes < 1440:
        return f"{minutes // 60}H" if minutes % 60 == 0 else f"{minutes}m"
    days = step.total_seconds() / 86400
    if days >= 25:
        return "1M"
    if days >= 6:
        return "1W"
    return f"{int(round(days))}D"


def _day_pattern(t: pd.DatetimeIndex, pattern_days: int) -> dict[int, list[pd.Timedelta]]:
    """{weekday: times of day with a candle} over the last `pattern_days` trading days.
    Each weekday takes the slots of its fullest day in the window (latest on a tie)."""
    days = t.normalize()
    recent_days = days.unique()[-pattern_days:]
    keep = days >= recent_days[0]
    t, days = t[keep], days[keep]
    best: dict[int, tuple[int, pd.Timestamp]] = {}
    for d in recent_days:
        n = int((days == d).sum())
        w = d.day_of_week
        if w not in best or n >= best[w][0]:
            best[w] = (n, d)
    return {w: list(t[days == d] - d) for w, (_, d) in best.items()}


def market_days(days) -> frozenset[int] | None:
    """Trading weekdays (0 = Monday ... 6 = Sunday) from a set, or from a bool: True = every day,
    False = Monday-Friday. None stays None (follow the data)."""
    if days is None:
        return None
    if isinstance(days, bool):
        return frozenset(range(7) if days else range(5))
    return frozenset(int(d) for d in days)


def market_pattern(pattern: dict[int, list[pd.Timedelta]], days) -> dict[int, list[pd.Timedelta]]:
    """Apply the market's current trading days to a day pattern: days it no longer trades are
    dropped, days it trades but the recent data has no candles for get the slots of the fullest
    day. `days`: see market_days; None keeps the data's own days."""
    days = market_days(days)
    if days is None:
        return pattern
    out = {w: v for w, v in pattern.items() if w in days}
    full = max(pattern.values(), key=len) if pattern else []
    for w in days:
        out.setdefault(w, list(full))
    return out


def future_candles(dates, count: int, holidays: Iterable[str] = (),
                   pattern_days: int = PATTERN_DAYS, weekend=None) -> pd.DatetimeIndex:
    """The next `count` candle times after the last one in `dates`. `weekend`: the market's current
    trading days (a set of weekdays, or a bool, see market_days); None follows the data."""
    t = _times(dates)
    if count <= 0 or not len(t):
        return pd.DatetimeIndex([])
    last = t[-1]
    step = candle_step(t)
    if step >= pd.Timedelta(days=6):                      # weekly / monthly data
        offset = pd.DateOffset(months=1) if step >= pd.Timedelta(days=25) else pd.DateOffset(weeks=1)
        return pd.DatetimeIndex([last + offset * (k + 1) for k in range(count)])

    pattern = market_pattern(_day_pattern(t, pattern_days), weekend)
    skip = {pd.Timestamp(h).normalize() for h in holidays}
    out: list[pd.Timestamp] = []
    day = last.normalize()
    # the rest of the last day's session first, then the following trading days
    for slot in pattern.get(day.day_of_week, []):
        if day + slot > last:
            out.append(day + slot)
    for _ in range(count * 7 + 400):                      # bound: a week has at least one trading day
        if len(out) >= count:
            break
        day += pd.Timedelta(days=1)
        if day in skip:
            continue
        out.extend(day + slot for slot in pattern.get(day.day_of_week, []))
    return pd.DatetimeIndex(out[:count])


def _minutes(t: pd.DatetimeIndex) -> np.ndarray:
    return t.values.astype("datetime64[m]").astype(np.int64)


def future_count(n_bars: int, swing_bars: Iterable[int]) -> int:
    """Future candles needed for the farthest projection of these swings: the
    oldest one's distance to the last candle x the largest ratio, within bounds."""
    bars = [int(b) for b in swing_bars]
    span = max(1, n_bars - 1 - (min(bars) if bars else n_bars - 1))
    return min(MAX_FUTURE, max(MIN_FUTURE, math.ceil(span * MAX_RATIO) + 2))


def timeline(dates, swing_bars: Iterable[int], holidays: Iterable[str] = (), weekend=None) -> dict:
    """The candle timeline sent to the Calculator.

    `swing_bars`: bar indexes (into `dates`) of every swing the page may show.
    Returns {"t0": first candle in minutes, "d": minutes from the previous candle
    (0 for the first), "last": index of the last data candle, "tf", "intraday"}.
    The past starts at the first candle, or near the oldest swing when the data
    is long; the future reaches past the farthest projection of those swings.
    """
    t = _times(dates)
    n = len(t)
    bars = [int(b) for b in swing_bars]
    oldest = min(bars) if bars else n - 1
    start = 0 if n <= MAX_PAST else max(0, min(oldest - PAST_MARGIN, n - MAX_PAST))
    allt = t[start:].append(future_candles(t, future_count(n, bars), holidays, weekend=weekend))
    m = _minutes(allt)
    d = np.diff(m, prepend=m[0])
    return {"t0": int(m[0]), "d": d.tolist(), "last": n - 1 - start,
            "tf": timeframe_label(t), "intraday": is_intraday(t)}
