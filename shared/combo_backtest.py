"""Backtest of astrological conditions that are active at the same time.

"Moon in Sagittarius + Sun in Taurus", "New Moon + Mercury retrograde + Mercury Sextile Venus" ...

  1. Every condition becomes a list of periods in which it is active (WIB):
       planet in sign   from ingress to ingress
       retrograde       from station to station
       aspect           while the angle is within `orb` degrees of exact
       Moon phase       the exact moment +/- `phase_days`
  2. A combination is the overlap of all its conditions. One unbroken overlap = one sample.
  3. A sample covers the candle slots it touches (see backtest._Calendar), widened by +/- `window` slots.
     Counted in it: is there a swing, a swing high, a swing low. Over the slots without the widening:
     Open of the first bar -> Close of the last, and whether the trend changed.
  4. Longer stretches hold a swing more often, so every rate is compared with stretches of the same
     lengths: placed anywhere in the data (`expected`, giving Lift), and placed where one condition is active
     but the combination is not (`components`). Beating the best single condition is the added value.
  5. Chance: the whole set of samples is shifted along the data many times, keeping its spacing and lengths;
     p is the share of shifts that do at least as well.
"""
from __future__ import annotations

from functools import lru_cache
from itertools import combinations

import numpy as np
import pandas as pd

from shared.backtest import (ASPECTS, PHASES, SIGNS, _Calendar, _crossings, _zero_crossings)
from shared.ephemeris import BODIES, STEP, ut_to_wib
from shared.swing_detector import TAG_SWING_HIGH, TAG_SWING_LOW
from shared.trend import trend_states

KIND_SIGN, KIND_RETRO, KIND_PHASE, KIND_ASPECT = "Planet in Sign", "Retrograde", "Fase bulan", "Aspek"
RETRO_PLANETS = [b for b in BODIES if b not in ("Sun", "Moon")]
SHIFTS = 2000
P_MAX = 0.05            # chance level a combination has to beat
SATURATED = 0.95        # stretches this likely to hold a swing by chance say nothing

Intervals = np.ndarray  # shape (n, 2): start, end in grid index units, sorted, not overlapping


# ---------------------------------------------------------------- conditions
def condition_kinds() -> dict[str, str]:
    """{condition name: kind}, every condition that can be combined."""
    out = {f"{b} in {s}": KIND_SIGN for b in BODIES for s in SIGNS}
    out |= {f"{b} retrograde": KIND_RETRO for b in RETRO_PLANETS}
    out |= {p: KIND_PHASE for p in PHASES}
    out |= {f"{a} {asp} {b}": KIND_ASPECT for a, b in combinations(BODIES, 2) for asp in ASPECTS}
    return out


def possible_conditions(eph: dict) -> dict[str, str]:
    """condition_kinds() without the ones that never happen in the ephemeris (e.g. Sun Trine Venus)."""
    return {n: k for n, k in condition_kinds().items() if len(active(eph, n, orb=0.5))}


def _within(angle: np.ndarray, lo: float, hi: float) -> Intervals:
    """Where the unwrapped `angle` lies in [lo, hi] (mod 360)."""
    cuts = np.unique(np.concatenate([[0.0, len(angle) - 1.0], _crossings(angle, lo), _crossings(angle, hi)]))
    mid = np.interp((cuts[:-1] + cuts[1:]) / 2, np.arange(len(angle)), angle)
    return _merge(np.column_stack([cuts[:-1], cuts[1:]])[(mid - lo) % 360 <= hi - lo])


def _merge(iv: Intervals) -> Intervals:
    """Sorted, with touching or overlapping periods joined."""
    out: list[list[float]] = []
    for a, b in iv[np.argsort(iv[:, 0])] if len(iv) else ():
        if out and a <= out[-1][1] + 1e-9:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return np.array(out, float).reshape(-1, 2)


def intersect(x: Intervals, y: Intervals) -> Intervals:
    """Overlaps of two sorted lists of periods."""
    if not len(x) or not len(y):
        return np.empty((0, 2))
    j0 = np.searchsorted(y[:, 1], x[:, 0], side="right")        # first y that ends after x starts
    j1 = np.searchsorted(y[:, 0], x[:, 1], side="left")         # first y that starts after x ends
    n = np.maximum(j1 - j0, 0)
    i = np.repeat(np.arange(len(x)), n)
    j = np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n) + np.repeat(j0, n)
    return np.column_stack([np.maximum(x[i, 0], y[j, 0]), np.minimum(x[i, 1], y[j, 1])])


def active(eph: dict, name: str, orb: float = 3.0, phase_days: float = 1.0) -> Intervals:
    """Periods in which condition `name` is active, over the whole ephemeris (grid index units)."""
    w = name.split(" ")
    if name in PHASES:
        exact = _crossings(eph["Moon"] - eph["Sun"], PHASES[name])
        return _merge(np.column_stack([exact - phase_days / STEP, exact + phase_days / STEP]))
    if w[1] == "in":
        k = 30.0 * SIGNS.index(w[2])
        return _within(eph[w[0]], k, k + 30.0)
    if w[1] == "retrograde":
        speed = np.gradient(eph[w[0]], STEP)
        fi, direction = _zero_crossings(speed)
        cuts = np.r_[0.0, fi, len(speed) - 1.0]
        back = np.r_[speed[0] < 0, direction < 0]
        return np.column_stack([cuts[:-1], cuts[1:]])[back]
    a, asp, b = w
    ang, d = ASPECTS[asp], eph[a] - eph[b]
    parts = [_within(d, t - orb, t + orb) for t in ([ang] if ang in (0, 180) else [ang, -ang])]
    return _merge(np.concatenate(parts))


def _to_wib(eph: dict, iv: Intervals) -> pd.DataFrame:
    t = pd.to_datetime(ut_to_wib(eph["ut"][0] + iv.ravel() * STEP)).to_numpy().reshape(-1, 2)
    return pd.DataFrame({"start": t[:, 0], "end": t[:, 1]})


def find_combo(eph: dict, names: list[str], orb: float = 3.0,
               phase_days: float = 1.0) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """(overlaps of all conditions, {condition: its own periods}), each a start / end table in WIB
    over the whole ephemeris (1970-2051)."""
    if not names:
        raise ValueError("choose at least one event")
    parts = {n: active(eph, n, orb, phase_days) for n in names}
    both = None
    for iv in parts.values():
        both = iv if both is None else intersect(both, iv)
    return _to_wib(eph, both), {n: _to_wib(eph, iv) for n, iv in parts.items()}


# ---------------------------------------------------------------- measuring
class _Stretches:
    """What any stretch of candle slots holds, for every start slot at once (vectorised by length)."""

    def __init__(self, data: pd.DataFrame, cal: _Calendar, window: int):
        self.cal, self.w, self.n = cal, int(window), cal.n
        cum = lambda mask: np.r_[0, np.cumsum(np.asarray(mask, dtype=np.int64))]
        tag = data["Tag"].to_numpy()
        self.high, self.low = cum(tag == TAG_SWING_HIGH), cum(tag == TAG_SWING_LOW)
        self.states = trend_states(data)
        self.turns = cum([False] + [a != b for a, b in zip(self.states, self.states[1:])])
        self.open, self.close = data["Open"].to_numpy(float), data["Close"].to_numpy(float)
        slots = np.arange(self.n + 1)
        self.first = np.searchsorted(cal.bar_slot, slots, side="left")     # first bar at or after a slot
        # swing status is unknown on the first and the last bar
        self.known_from, self.known_until = int(cal.bar_slot[1]), int(cal.bar_slot[-2])
        self.at = lru_cache(maxsize=None)(self._at)

    def bars(self, k, length: int, w: int = 0) -> tuple[np.ndarray, np.ndarray]:
        """First and last bar index in slots k-w .. k+length-1+w (last < first: no bar)."""
        k = np.asarray(k)
        return self.first[np.clip(k - w, 0, self.n)], self.first[np.clip(k + length + w, 0, self.n)] - 1

    def _at(self, length: int) -> dict[str, np.ndarray]:
        """Per start slot, for a stretch of `length` slots; NaN where it cannot be judged."""
        k = np.arange(self.n)
        inside = (k - self.w >= self.known_from) & (k + length - 1 + self.w <= self.known_until)
        i0, i1 = self.bars(k, length, self.w)
        ok = inside & (i1 >= i0)
        i1 = np.maximum(i1, i0 - 1)
        flag = lambda x: np.where(ok, x, np.nan)
        hi, lo = self.high[i1 + 1] - self.high[i0], self.low[i1 + 1] - self.low[i0]
        b0, b1 = self.bars(k, length)
        own = ok & (b1 >= b0)
        s0, s1 = np.minimum(b0, len(self.open) - 1), np.maximum(b1, 0)
        return {"swing": flag(hi + lo > 0), "high": flag(hi > 0), "low": flag(lo > 0),
                "change": np.where(own, (self.close[s1] / self.open[s0] - 1) * 100, np.nan),
                "turn": np.where(own, self.turns[s1 + 1] - self.turns[np.minimum(s0 + 1, len(self.open))] > 0, np.nan)}


METRICS = ["swing", "high", "low", "change", "turn"]


def _mean(x) -> float:
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    return float(x.mean()) if len(x) else float("nan")


def _slots(cal: _Calendar, periods: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    if not len(periods):
        return np.array([], np.int64), np.array([], np.int64)
    return cal.slot(periods["start"]), cal.slot(periods["end"])


def _mask(cal: _Calendar, periods: pd.DataFrame) -> np.ndarray:
    m = np.zeros(cal.n, bool)
    for a, b in zip(*_slots(cal, periods)):
        m[max(a, 0):max(b + 1, 0)] = True
    return m


def alone(st: _Stretches, only: np.ndarray, lengths: np.ndarray) -> dict[str, float]:
    """Every metric for stretches of the samples' `lengths` that lie completely in the slots `only`."""
    c = np.r_[0, np.cumsum(only)]
    by_length = {}
    for x in np.unique(lengths):
        fits = np.zeros(st.n, bool)
        if x <= st.n:
            fits[:st.n - x + 1] = c[x:] - c[:st.n - x + 1] == x
        by_length[x] = {m: _mean(v[fits]) for m, v in st.at(int(x)).items()}
    return {m: _mean([by_length[x][m] for x in lengths]) for m in METRICS}


def evaluate_combo(tagged: pd.DataFrame, periods: pd.DataFrame, components: dict[str, pd.DataFrame], start, end,
                   window: int = 0, tf: pd.Timedelta | None = None, min_samples: int = 10,
                   shifts: int = SHIFTS, seed: int = 0) -> dict:
    """Score the overlaps `periods` on the bars (Date in WIB, with Tag) between two dates.
    Returns {"meta", "stats" (one row per metric), "components", "halves", "samples"}."""
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize() + pd.Timedelta(days=1)
    data = tagged[(tagged["Date"] >= start) & (tagged["Date"] < end)].reset_index(drop=True)
    if len(data) < 5:
        raise ValueError("the date range is too short (at least 5 bars are needed)")
    cal = _Calendar(data, tf)
    st = _Stretches(data, cal, window)
    per = periods[(periods["start"] >= start) & (periods["end"] < end)].reset_index(drop=True)
    s0, s1 = _slots(cal, per)
    length = s1 - s0 + 1

    # the samples: overlaps whose swing status is known and that hold a bar
    rows, keep = [], []
    for j, (p, k, n) in enumerate(zip(per.itertuples(index=False), s0, length)):
        if k < 0 or k + n > cal.n:
            continue
        at = {m: v[k] for m, v in st.at(int(n)).items()}
        if np.isnan(at["swing"]):
            continue
        i0, i1 = (int(x) for x in st.bars(k, n, st.w))
        b0, b1 = (int(x) for x in st.bars(k, n))
        own = b1 >= b0
        rows.append({"start": p.start, "end": p.end, "days": (p.end - p.start).total_seconds() / 86400,
                     "bar_start": data["Date"].iloc[i0], "bar_end": data["Date"].iloc[i1],
                     "bars": b1 - b0 + 1, "swings_high": int(st.high[i1 + 1] - st.high[i0]),
                     "swings_low": int(st.low[i1 + 1] - st.low[i0]),
                     "open_start": st.open[b0] if own else np.nan, "close_end": st.close[b1] if own else np.nan,
                     "change_pct": at["change"], "trend_start": st.states[b0] if own else None,
                     "trend_end": st.states[b1] if own else None, **{f"m_{m}": at[m] for m in METRICS}})
        keep.append(j)
    samples = pd.DataFrame(rows, columns=["start", "end", "days", "bar_start", "bar_end", "bars", "swings_high",
                                          "swings_low", "open_start", "close_end", "change_pct", "trend_start",
                                          "trend_end", *[f"m_{m}" for m in METRICS]])
    n = length[keep].astype(int)
    # overlaps on closed days are shifted too: they land on open days about as often as samples land on
    # closed ones, so a shifted set has as many samples as the real one
    moved = [(int(a), int(x)) for a, x in zip(s0, length) if a >= 0 and a + x <= cal.n]

    rng = np.random.default_rng(seed)
    offsets = np.arange(1, cal.n) if cal.n - 1 <= shifts else rng.choice(np.arange(1, cal.n), shifts, replace=False)
    expected = {m: np.array([_mean(st.at(int(x))[m]) for x in n]) for m in METRICS}   # per sample
    stats = []
    for m in METRICS:
        got = _mean(samples[f"m_{m}"]) if len(samples) else float("nan")
        exp = _mean(expected[m]) if len(samples) else float("nan")
        p = float("nan")
        if len(samples):
            tot, cnt = np.zeros(len(offsets)), np.zeros(len(offsets))
            for a, x in moved:
                v = st.at(int(x))[m][(a + offsets) % cal.n]
                good = ~np.isnan(v)
                tot[good] += v[good]
                cnt[good] += 1
            enough = cnt >= max(1, len(samples) / 2)      # a shift may push samples onto closed days
            sim = tot[enough] / cnt[enough]
            if len(sim) and not np.isnan(got):
                as_good = np.abs(sim - exp) >= abs(got - exp) - 1e-12 if m == "change" else sim >= got - 1e-12
                p = float((1 + as_good.sum()) / (1 + len(sim)))
        stats.append({"metric": m, "value": got, "expected": exp,
                      "lift": got / exp if m != "change" and exp else float("nan"), "p": p})
    stats = pd.DataFrame(stats).set_index("metric")

    # one condition active, the combination not: stretches of the same lengths there
    combo = _mask(cal, per)
    comp_rows = []
    for name, own in components.items():
        val = alone(st, _mask(cal, own) & ~combo, n)
        times = own[(own["start"] >= start) & (own["end"] < end)]
        comp_rows.append({"condition": name, "periods": len(times), **val})
    comps = pd.DataFrame(comp_rows)

    half = len(samples) // 2
    halves = [{"part": part, "samples": len(ix), "from": samples["start"].iloc[ix[0]], "to": samples["end"].iloc[ix[-1]],
               "swing": _mean(samples["m_swing"].iloc[ix]), "expected": _mean(expected["swing"][ix]),
               "change": _mean(samples["m_change"].iloc[ix])}
              for part, ix in (("lama", np.arange(half)), ("baru", np.arange(half, len(samples)))) if len(ix)]

    best = comps["swing"].max() if len(comps) else float("nan")
    sw = stats.loc["swing"]
    meta = {"start": start.strftime("%Y-%m-%d"), "end": (end - pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
            "bars": len(data), "window": int(window), "timeframe_min": cal.tf.total_seconds() / 60,
            "min_samples": int(min_samples), "samples": len(samples), "overlaps": len(per),
            "avg_slots": float(n.mean() + 2 * st.w) if len(n) else float("nan"),
            "added": float(sw["value"] - best) if not np.isnan(best) else float("nan"),
            "saturated": bool(sw["expected"] >= SATURATED)}
    meta["passed"] = bool(len(samples) >= min_samples and not meta["saturated"] and sw["lift"] > 1
                          and sw["p"] <= P_MAX and not meta["added"] <= 0)
    return {"meta": meta, "stats": stats, "components": comps, "halves": halves, "samples": samples}
