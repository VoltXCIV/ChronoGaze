"""Put a price file on the same split / rights-issue basis as TradingView.

Old rows of a file are only right as long as no split, reverse split, bonus share or rights issue
happened after they were saved. Where one is missing, close(file) / close(TradingView) is flat on both
sides of a date and steps at that date. Each lasting step of MIN_STEP or more is judged on its own:

  * TradingView moves more than LIMIT that day and the file does not: TradingView's old history is the
    unadjusted one (it happens before ~2012), the file is left as it is.
  * otherwise the file's rows before the step are multiplied so the ratio is flat (volume divided).

A difference that is still there on the latest shared bar (a split since the last update) moves the
whole file.

Frozen bars: Yahoo repeats an old price with volume 0 for months or years while the stock did trade.
A row with volume 0 and one single price, on a day TradingView has volume or another price, takes TradingView's bar
(on the file's local basis). The same kind of row on a day TradingView has no bar (nobody traded)
repeats the close before it, as a no-trade day should. Rows are never added or dropped.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_STEP = 0.03        # smallest step in the ratio that counts (3%)
MIN_RUN = 10           # shared bars a ratio must last; shorter runs are data noise
LIMIT = 0.36           # IDX daily price limit is 35%: a larger move is a missing adjustment
PRICES = ["Open", "High", "Low", "Close"]


def ratio_runs(ratio: np.ndarray) -> list[tuple[int, int, float]]:
    """[(first, last, median ratio)] of the lasting levels of file / TradingView."""
    n = len(ratio)
    if n == 0:
        return []
    level = pd.Series(ratio).rolling(5, center=True, min_periods=1).median().to_numpy()
    cuts = [0] + [i for i in range(1, n) if abs(level[i] / level[i - 1] - 1) >= MIN_STEP] + [n]
    runs = [[a, b - 1] for a, b in zip(cuts, cuts[1:])]
    # the last run counts even when short (a split days ago); other short ones join their neighbour
    kept: list[list[int]] = []
    for k, (a, b) in enumerate(runs):
        if kept and b - a + 1 < MIN_RUN and k < len(runs) - 1:
            kept[-1][1] = b
        else:
            kept.append([a, b])
    med = lambda a, b: float(np.median(ratio[a:b + 1]))
    out: list[tuple[int, int, float]] = []
    for a, b in kept:
        m = med(a, b)
        if out and abs(m / out[-1][2] - 1) < MIN_STEP:
            a = out.pop()[0]
            m = med(a, b)
        out.append((a, b, m))
    return out


def realign(old: pd.DataFrame, tv: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """(old on TradingView's basis, what was changed). Same rows and dates; `old` itself is not modified."""
    both = old.reset_index(names="_i").merge(tv, on="Date", suffixes=("", "_tv"))
    both = both[(both["Close"] > 0) & (both["Close_tv"] > 0)]
    dead = ((both["Volume"] == 0) & (both["High"] == both["Low"])
            & ((both["Volume_tv"] > 0) | ((both["Close"] / both["Close_tv"] - 1).abs() >= MIN_STEP)))
    frozen, m = both[dead], both[~dead].reset_index(drop=True)
    runs = ratio_runs((m["Close"] / m["Close_tv"]).to_numpy())
    if not runs:
        return old, []
    factor = pd.Series(1.0, index=old.index)
    notes: list[str] = []
    last = runs[-1][2]
    if abs(last - 1) >= MIN_STEP:
        factor /= last
        notes.append(f"seluruh file ×{1 / last:.4g}")
    move = lambda col, i: abs(m[col].iloc[i] / m[col].iloc[i - 1] - 1)
    for (_, _, before), (a, _, after) in zip(reversed(runs[:-1]), reversed(runs[1:])):
        near = range(max(1, a - 2), min(len(m), a + 3))    # the rolling median can place the step 1-2 bars off
        at = max(near, key=lambda i: abs((m["Close"].iloc[i] / m["Close_tv"].iloc[i])
                                         / (m["Close"].iloc[i - 1] / m["Close_tv"].iloc[i - 1]) - 1))
        if move("Close_tv", at) > LIMIT >= move("Close", at):
            continue                                       # TradingView is the unadjusted side
        # rows only the file has (a suspension) may lie between the two shared bars: the step is where
        # the file itself moves most
        gap = old[(old["Date"] >= m["Date"].iloc[at - 1]) & (old["Date"] <= m["Date"].iloc[at])]
        moves = gap["Close"].pct_change().abs()
        day = gap["Date"].loc[moves.idxmax()] if moves.max() > 0 else m["Date"].iloc[at]
        i = int(old["Date"].searchsorted(day))
        if i:
            a_close, b_close, f = old["Close"].iloc[i - 1], old["Close"].iloc[i], after / before
            if abs(b_close / (a_close * f) - 1) > LIMIT >= abs(b_close / a_close - 1):
                continue                                   # the correction would create an impossible move
        factor[old["Date"] < day] *= after / before
        notes.append(f"before {day:%Y-%m-%d} ×{after / before:.4g}")
    if not notes and frozen.empty:
        return old, []
    out = old.copy()
    if notes:
        for c in PRICES:
            out[c] = (out[c] * factor).round(6)
        out["Volume"] = (out["Volume"] / factor).round()
    if len(frozen):
        # file / TradingView around each frozen bar: 1, except where TradingView is the unadjusted side
        starts = m["Date"].iloc[[a for a, _, _ in runs]]
        level = [float(np.median(out["Close"].loc[m["_i"].iloc[a:b + 1]].to_numpy() / m["Close_tv"].iloc[a:b + 1]))
                 for a, b, _ in runs]
        local = np.array([1.0 if abs(x - 1) < MIN_STEP else x for x in level])
        k = np.clip(np.searchsorted(starts.to_numpy(), frozen["Date"].to_numpy(), side="right") - 1, 0, None)
        for c in PRICES:
            out.loc[frozen["_i"], c] = (frozen[c + "_tv"].to_numpy() * local[k]).round(6)
        out.loc[frozen["_i"], "Volume"] = (frozen["Volume_tv"].to_numpy() / local[k]).round()
        notes.append(f"{len(frozen)} missing days filled from TradingView")
        idle = ((old["Volume"] == 0) & (old["High"] == old["Low"]) & ~old["Date"].isin(tv["Date"])
                & (old["Date"] > tv["Date"].min()))
        before = out["Close"].mask(idle).ffill()
        idle &= before.notna()
        for c in PRICES:
            out.loc[idle, c] = before[idle]
    return out, notes
