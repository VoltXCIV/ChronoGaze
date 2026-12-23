"""Backtest of the Time Geometry Calculator's settings on one chart's swings.

The projections are the Calculator's:
  * Same-type intervals: every pair of the last HISTORY swings of one type
    (SH1->SH2, SH1->SH3, ...), d bars apart. d x F, rounded half up, is the
    projected distance, counted from the pair's later swing.
  * Cross interval: from the latest swing of the target's type to the latest
    swing overall (the anchor), projected from the anchor.
  * Only dates after the anchor count. Old and new intervals count the same.

Walk forward from the earliest swing to the latest. At every swing (the anchor)
only swings that had formed by then are used, and the target is the next swing,
which is always of the opposite type. Distances are counted in bars of the data,
so holidays and weekends are handled by the data itself.

Three +-1 bar settings are tested, as the Calculator scores them: OFF, 0.5x and
1x the F Var's weight (a projection's exact bar gets the F Var's weight, the bars
one before and after it get the weight x 0.5 or x 1).
For every setting:
  * F weights: every projection (one interval x one F) is checked on its own. It
    lands on the target bar: 1 point; one bar before or after it: 0.5 or 1 point
    (none with OFF). Points / projections of that F, divided by the best F's, so
    the best F = 1.
  * Cross factor: the same rate for the cross interval's projections / the rate
    for the same-type intervals' projections, at most 1.
  * Then, with those weights, the Calculator's scores are computed at every step:
    per interval each bar takes the highest points of the ratios landing on it,
    the intervals add up, and the bars are ranked by score (the earlier bar first
    on a tie), as in its Top 5. The setting whose Top 5 holds the next swing most
    often wins (then the most #1; on a full tie the simpler setting).
Weights are 0..1, rounded to 3 decimals.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from shared.swing_detector import TAG_SWING_HIGH, TAG_SWING_LOW

RATIOS = (0.5, 0.618, 0.786, 1.0, 1.272, 1.5, 1.618, 2.0, 2.24, 2.618)
HISTORY = 10          # swings per type, as many as the chart sends to the Calculator
TOL_OPTIONS = (0.0, 0.5, 1.0)   # +-1 bar: OFF, 0.5x and 1x the F Var's weight
TOP_N = 5             # the Calculator's Top 5
SAME, CROSS = 0, 1
_F = np.array(RATIOS)


def _walk_steps(tagged: pd.DataFrame, history: int) -> tuple[list, list]:
    """Swing points and the walk-forward steps.

    A step is (anchor, target, target type, same-type swings so far (last `history`),
    latest swing of the target's type): at the anchor swing, forecast the target,
    which is the next swing.
    """
    tags = tagged["Tag"].to_numpy()
    pts = [(i, t) for i, t in enumerate(tags) if t in (TAG_SWING_HIGH, TAG_SWING_LOW)]
    seen: dict[str, list[int]] = {TAG_SWING_HIGH: [], TAG_SWING_LOW: []}
    steps = []
    for s in range(len(pts) - 1):
        seen[pts[s][1]].append(pts[s][0])
        if s == 0:
            continue
        kind = pts[s + 1][1]
        same = seen[kind][-history:]
        if len(same) >= 2:
            steps.append((pts[s][0], pts[s + 1][0], kind, np.array(same), pts[s - 1][0]))
    if not steps:
        raise ValueError("Swing terlalu sedikit untuk backtest (butuh minimal 2 swing high dan 2 swing low).")
    return pts, steps


def step_projections(anchor: int, same: np.ndarray, prev: int) -> dict[str, np.ndarray]:
    """Every projection of one step, one entry per interval x F: source (SAME or CROSS),
    the interval (its index in the step, its first and last swing bar), the ratio index
    and the projected bar."""
    a, b = np.triu_indices(len(same), 1)
    start = np.append(same[a], prev)
    end = np.append(same[b], anchor)
    source = np.append(np.full(len(a), SAME), CROSS)
    bars = np.floor((end - start)[:, None] * _F[None, :] + 0.5).astype(np.int64)   # like JS Math.round
    n = len(RATIOS)
    return {"source": np.repeat(source, n), "interval": np.repeat(np.arange(len(end)), n),
            "start": np.repeat(start, n), "end": np.repeat(end, n),
            "ratio": np.tile(np.arange(n), len(end)), "land": (end[:, None] + bars).ravel()}


def _rate(hits: float, n: float) -> float:
    return float(hits / n) if n > 0 else 0.0


BATCH = 40            # steps per block of array work: small blocks stay in the processor's cache


def _blocks(steps: list, batch: int = BATCH):
    """The projections of `batch` steps at a time, as arrays (steps x intervals x ratios):
    the same-type pairs of each step (left-aligned, `valid` marks the real ones), then the
    cross interval in the last column. Same projections as step_projections()."""
    for b0 in range(0, len(steps), batch):
        chunk = steps[b0:b0 + batch]
        k = np.array([len(s[3]) for s in chunk])
        same = np.zeros((len(chunk), int(k.max())), dtype=np.int64)
        for j, s in enumerate(chunk):
            same[j, :k[j]] = s[3]
        a, b = np.triu_indices(same.shape[1], 1)
        anchor = np.array([s[0] for s in chunk], dtype=np.int64)
        prev = np.array([s[4] for s in chunk], dtype=np.int64)
        start = np.concatenate([same[:, a], prev[:, None]], axis=1)
        end = np.concatenate([same[:, b], anchor[:, None]], axis=1)
        valid = np.concatenate([b[None, :] < k[:, None], np.ones((len(chunk), 1), bool)], axis=1)
        bars = np.floor((end - start)[..., None] * _F + 0.5).astype(np.int64)    # like JS Math.round
        yield {"anchor": anchor, "target": np.array([s[1] for s in chunk], dtype=np.int64),
               "land": end[..., None] + bars, "valid": valid}


def _counts(steps: list) -> dict[str, np.ndarray]:
    """Per source x ratio: projected dates after the anchor and hits, exact and one bar beside.
    Also swing_exact / swing_near: per F (then the cross interval), the swings where a projection
    of it lands exactly on the swing / within 1 bar of it."""
    n = len(RATIOS)
    c = {k: np.zeros(2 * n) for k in ("exact_dates", "exact_hits", "near_dates", "near_hits", "window")}
    c |= {"swing_exact": np.zeros(n + 1), "swing_near": np.zeros(n + 1)}   # per F, then the cross interval
    for blk in _blocks(steps):
        land, valid = blk["land"], np.broadcast_to(blk["valid"][..., None], blk["land"].shape)
        anchor, target = blk["anchor"][:, None, None], blk["target"][:, None, None]
        source = np.zeros(land.shape[1], dtype=np.int64)
        source[-1] = CROSS
        idx = np.broadcast_to(source[None, :, None] * n + np.arange(n), land.shape)[valid]
        for key, val in (("exact_dates", land > anchor), ("exact_hits", land == target),
                         ("near_dates", (land - 1 > anchor).astype(int) + (land + 1 > anchor)),
                         ("near_hits", np.abs(land - target) == 1),
                         ("window", land + 1 > anchor)):        # a date within +-1 after the anchor
            c[key] += np.bincount(idx, weights=val[valid].astype(float), minlength=2 * n)
        # swings (steps) where at least one projection of the F lands on the swing: exact, or within 1 bar;
        # F rows count every interval (same-type and cross), the cross row only the cross interval
        exact, near = (land == target) & valid, (np.abs(land - target) <= 1) & valid
        c["swing_exact"][:n] += exact.any(axis=1).sum(axis=0)
        c["swing_near"][:n] += near.any(axis=1).sum(axis=0)
        c["swing_exact"][n] += exact[:, -1, :].any(axis=1).sum()
        c["swing_near"][n] += near[:, -1, :].any(axis=1).sum()
    out = {k: v.reshape(2, n) for k, v in c.items() if not k.startswith("swing_")}
    return out | {k: v for k, v in c.items() if k.startswith("swing_")}


def setting_weights(steps: list, tw: float, counts: dict | None = None) -> dict | None:
    """F weights and the cross factor for one +-1 setting (tw: 0 = OFF, 0.5 or 1 = the points
    a hit one bar beside the target gets). None when no projection gets a point."""
    c = counts or _counts(steps)
    hits = c["exact_hits"] + tw * c["near_hits"]
    projections = c["window"] if tw > 0 else c["exact_dates"]
    f_hits, f_n = hits.sum(axis=0), projections.sum(axis=0)
    f_rate = np.divide(f_hits, f_n, out=np.zeros(len(RATIOS)), where=f_n > 0)
    if f_rate.max() <= 0:
        return None
    same_rate = _rate(hits[SAME].sum(), projections[SAME].sum())
    cross_rate = _rate(hits[CROSS].sum(), projections[CROSS].sum())
    cross = min(1.0, cross_rate / same_rate) if same_rate > 0 else float(cross_rate > 0)
    return {"weights": f_rate / f_rate.max(), "cross": cross, "f_hits": f_hits, "f_n": f_n, "f_rate": f_rate,
            "cross_hits": float(hits[CROSS].sum()), "cross_n": float(projections[CROSS].sum()),
            "cross_rate": cross_rate, "same_rate": same_rate}


_PTS_BITS = 22                       # points fit in 22 bits: 1000 x 1000 x 2 < 2^22
_PTS_MASK = (1 << _PTS_BITS) - 1
_NO_BAR = 1 << 40                    # sorts after every real bar


def rank_hits(steps: list, weights: np.ndarray, cross: float, tw: float,
              top_n: int = TOP_N, batch: int = BATCH) -> tuple[int, int]:
    """(steps whose target is the Calculator's #1, steps whose target is in its Top `top_n`)
    with these F weights, cross factor and +-1 setting. Scored like the Calculator: a
    projection's exact bar gets weight x mult (mult = 1, or the cross factor for the cross
    interval), the bars one beside it weight x mult x tw; within one interval a bar takes the
    highest points of the ratios landing on it; intervals add up; bars after the anchor are
    ranked by score, the earlier bar first on a tie.
    Weights and the cross factor count to 3 decimals, as the Calculator gets them; the points
    are kept as whole numbers (x 1000 x 1000 x 2), so equal scores tie exactly."""
    w = np.rint(np.asarray(weights, dtype=float) * 1000).astype(np.int64)
    tw2 = int(round(tw * 2))                         # 0, 1 (0.5x) or 2 (1x); an exact hit counts 2
    offsets = ((0, 2),) if tw2 <= 0 else ((0, 2), (-1, tw2), (1, tw2))
    top1 = topn = 0
    for blk in _blocks(steps, batch):
        land, anchor = blk["land"], blk["anchor"]
        n_steps, n_iv, _ = land.shape
        mult = np.full(n_iv, 1000, dtype=np.int64)
        mult[-1] = int(round(cross * 1000))
        base = w[None, None, :] * mult[None, :, None]
        rel0 = land - anchor[:, None, None]
        invalid = ~blk["valid"][..., None]
        # one sort key per candidate bar: bar (from the anchor), then points high to low
        key = np.empty(land.shape + (len(offsets),), dtype=np.int64)
        for j, (o, t) in enumerate(offsets):
            rel, pts = rel0 + o, np.broadcast_to(base * t, land.shape)
            key[..., j] = np.where((rel > 0) & (pts > 0) & ~invalid, (rel << _PTS_BITS) | (_PTS_MASK - pts),
                                   _NO_BAR << _PTS_BITS)
        key = key.reshape(n_steps, n_iv, -1)
        # within one interval: per bar the highest points (the first after sorting)
        key.sort(axis=2)
        bar = key >> _PTS_BITS
        keep = bar < _NO_BAR
        keep[..., 1:] &= bar[..., 1:] != bar[..., :-1]
        # intervals add up: sort each step's bars (now bar, then points), then sum the runs of one bar
        key = np.where(keep, key ^ _PTS_MASK, _NO_BAR << _PTS_BITS).reshape(n_steps, -1)
        key.sort(axis=1)
        key = key[:, :max(1, int(keep.reshape(n_steps, -1).sum(axis=1).max()))]   # drop the empty tail
        bar, pts = key >> _PTS_BITS, key & _PTS_MASK
        total = np.cumsum(pts, axis=1)
        end = np.ones(bar.shape, bool)
        end[:, :-1] = bar[:, :-1] != bar[:, 1:]
        end &= bar < _NO_BAR
        before = np.maximum.accumulate(np.concatenate([np.zeros((n_steps, 1), np.int64),
                                                       np.where(end, total, 0)[:, :-1]], axis=1), axis=1)
        score = total - before                       # a bar's score, on its last row
        # the target's rank: bars with a higher score, or the same score on an earlier bar
        t_rel = (blk["target"] - anchor)[:, None]
        is_t = end & (bar == t_rel)
        found = is_t.any(axis=1)
        t_score = np.where(is_t, score, 0).sum(axis=1)[:, None]
        ahead = (end & ((score > t_score) | ((score == t_score) & (bar < t_rel)))).sum(axis=1)
        top1 += int((found & (ahead == 0)).sum())
        topn += int((found & (ahead < top_n)).sum())
    return top1, topn


def run_tg_backtest(tagged: pd.DataFrame, history: int = HISTORY) -> dict:
    """Walk-forward backtest of the Calculator's settings on `tagged` (needs Date and Tag).

    Returns {"meta", "rows" (one per F, then the cross factor: weight, hits, projections, rate;
    for the chosen +-1 setting), "tolerance" (on, tw = the chosen setting, "options": Top 1 / Top 5
    hits of every setting, and the hits per date exact vs one bar beside),
    "setting" (the form the Calculator takes: ratios, tolOn, tolW, cross)}.
    """
    pts, steps = _walk_steps(tagged, history)
    counts = _counts(steps)
    options, fits = [], {}
    for tw in TOL_OPTIONS:
        fits[tw] = setting_weights(steps, tw, counts)

    def ranked(tw: float) -> tuple[int, int]:
        fit = fits[tw]
        return rank_hits(steps, fit["weights"], fit["cross"], tw) if fit else (0, 0)
    with ThreadPoolExecutor(len(TOL_OPTIONS)) as pool:     # numpy works outside Python's lock
        hits = list(pool.map(ranked, TOL_OPTIONS))
    for tw, (top1, topn) in zip(TOL_OPTIONS, hits):
        options.append({"tw": tw, "top1": top1, "topn": topn, "steps": len(steps)})
    usable = [o for o in options if fits[o["tw"]]]
    if not usable:
        raise ValueError("Belum ada proyeksi yang kena swing berikutnya; swing terlalu sedikit untuk backtest.")
    tw = max(usable, key=lambda o: (o["topn"], o["top1"], -TOL_OPTIONS.index(o["tw"])))["tw"]
    fit = fits[tw]

    weights = fit["weights"]
    n_steps = len(steps)
    sw_e, sw_n = counts["swing_exact"], counts["swing_near"]
    rows = [{"variable": f"F {f:g}", "weight": round(float(w), 3), "hits": round(float(h), 1),
             "projections": int(n), "rate": float(r),
             "swing_exact": float(e / n_steps), "swing_near": float(x / n_steps)}
            for f, w, h, n, r, e, x in zip(RATIOS, weights, fit["f_hits"], fit["f_n"], fit["f_rate"],
                                           sw_e[:-1], sw_n[:-1])]
    rows.append({"variable": "Faktor silang", "weight": round(fit["cross"], 3), "hits": round(fit["cross_hits"], 1),
                 "projections": int(fit["cross_n"]), "rate": fit["cross_rate"],
                 "swing_exact": float(sw_e[-1] / n_steps), "swing_near": float(sw_n[-1] / n_steps)})
    exact_hits, exact_dates = counts["exact_hits"].sum(), counts["exact_dates"].sum()
    near_hits, near_dates = counts["near_hits"].sum(), counts["near_dates"].sum()
    tolerance = {"on": tw > 0, "tw": tw, "options": options, "top_n": TOP_N,
                 "exact_hits": int(exact_hits), "exact_dates": int(exact_dates),
                 "exact_rate": _rate(exact_hits, exact_dates),
                 "near_hits": int(near_hits), "near_dates": int(near_dates), "near_rate": _rate(near_hits, near_dates)}
    setting = {"ratios": {f"{f:g}": round(float(w), 3) for f, w in zip(RATIOS, weights)},
               "tolOn": tw > 0, "tolW": tw if tw > 0 else None, "cross": round(fit["cross"], 3)}
    dates = tagged["Date"]
    meta = {"bars": len(tagged), "swings": len(pts), "steps": len(steps), "history": history,
            "first": dates.iloc[0], "last": dates.iloc[-1], "same_rate": fit["same_rate"]}
    return {"meta": meta, "rows": rows, "tolerance": tolerance, "setting": setting}
