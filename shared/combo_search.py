"""Search all combinations of two (and three) astrological conditions for one that beats chance.

Thousands of combinations are tried, so some look good by luck. Three guards:

  * Only the older part of the data (SPLIT of the time) is searched. What is found there is then tested on the
    newer part, which played no role in the choice.
  * Chance is measured for the search as a whole: the calendar is shifted along the prices by the same
    offsets for every combination, so each shift is a complete search in a world without any effect. It tells
    how many candidates luck alone brings, with all the correlation between combinations included.
  * Which combinations are tried depends on the calendar only (enough samples in both parts, conditions that
    come back often enough, not just a copy of one condition), never on prices.

A combination of three extends a candidate pair and has to beat that pair as well.
Measuring is the same as in shared/combo_backtest.py.
"""
from __future__ import annotations

from itertools import combinations

import numpy as np
import pandas as pd

from shared.backtest import _Calendar
from shared.combo_backtest import P_MAX, SATURATED, _Stretches, _to_wib, active, alone, condition_kinds, intersect

SPLIT = 0.7                 # share of the time range that is searched; the rest is the test
SHIFTS = 1000
P_SEARCH = 0.01             # chance level that makes a combination a candidate
MIN_TEST = 3                # samples needed in the newer part
MIN_PERIODS = 5             # a condition active fewer times only marks one stretch of history (Pluto in Capricorn)
COPY = 0.9                  # overlap this large a share of one condition: the other adds nothing
MAX_PARENTS = 40            # best pairs extended to three conditions
MIN_SIZE = 200              # bars needed

TARGETS = ("swing", "high", "low", "change")


class _Part:
    """One part of the data: its slots, and a fast scorer for sets of stretches."""

    def __init__(self, data: pd.DataFrame, tf, window: int, target: str, shifts: int, seed: int):
        self.cal = _Calendar(data, tf)
        self.st = _Stretches(data, self.cal, window)
        self.target, self.n = target, self.cal.n
        rng = np.random.default_rng(seed)
        self.offsets = (np.arange(1, self.n) if self.n - 1 <= shifts
                        else rng.choice(np.arange(1, self.n), shifts, replace=False))
        self._row: dict[int, int] = {}
        self._values = np.empty((0, self.n), np.float32)
        self._known = np.empty((0, self.n), np.float32)
        self._expected: list[float] = []

    def coord(self, t) -> np.ndarray:
        """Times as slot numbers with a fraction (floor = the slot); keeps order for months too."""
        k = self.cal.slot(t)
        a, b = self.cal.slot_start(k), self.cal.slot_start(k + 1)
        return k + np.clip((np.asarray(t, "datetime64[ns]") - a) / (b - a), 0, 1 - 1e-9)

    def _rows(self, lengths: np.ndarray) -> np.ndarray:
        new = [int(x) for x in np.unique(lengths) if int(x) not in self._row]
        if new:
            v = np.array([self.st._at(x)[self.target] for x in new])
            for x, row in zip(new, v):
                self._row[x] = len(self._row)
                good = row[~np.isnan(row)]
                self._expected.append(float(good.mean()) if len(good) else np.nan)
            self._known = np.vstack([self._known, (~np.isnan(v)).astype(np.float32)])
            self._values = np.vstack([self._values, np.nan_to_num(v).astype(np.float32)])
        return np.array([self._row[int(x)] for x in lengths])

    def stretches(self, iv: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Start slot and length of the periods (slot coordinates) that lie inside this part."""
        s = np.floor(iv).astype(np.int64)
        s = s[(iv[:, 0] >= 0) & (s[:, 1] < self.n)] if len(iv) else s.reshape(-1, 2)
        return s[:, 0], s[:, 1] - s[:, 0] + 1

    def score(self, k: np.ndarray, length: np.ndarray) -> dict:
        """Observed value, expected value and the values under every shift."""
        rows = self._rows(length)
        ok = self._known[rows, k] > 0
        if not ok.any():
            return {"n": 0}
        # also the ones on closed days are shifted, so a shifted set has as many samples as the real one
        at = (k[:, None] + self.offsets[None, :]) % self.n
        known = self._known[rows[:, None], at].sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            sim = self._values[rows[:, None], at].sum(0) / known
        k, rows, length = k[ok], rows[ok], length[ok]
        sim[known < max(1, len(k) / 2)] = np.nan
        return {"n": len(k), "value": float(self._values[rows, k].mean()),
                "expected": float(np.mean([self._expected[r] for r in rows])), "sim": sim, "k": k, "length": length}

    def badness(self, s: dict) -> tuple[float, np.ndarray]:
        """How far the observed value and every shifted one are on the wanted side (higher = better)."""
        if self.target == "change":
            return abs(s["value"] - s["expected"]), np.abs(s["sim"] - s["expected"])
        return s["value"], s["sim"]

    def p(self, s: dict) -> tuple[float, np.ndarray]:
        """Chance level of the observed value, and of every shifted one had it been the observed one."""
        got, sim = self.badness(s)
        good = np.sort(sim[~np.isnan(sim)]) + 1e-6      # a tie counts as just as good
        if not len(good):
            return np.nan, np.full(len(sim), np.nan)
        share = lambda x: (1 + len(good) - np.searchsorted(good, x, side="left")) / (1 + len(good))
        null = np.where(np.isnan(sim), np.nan, share(np.nan_to_num(sim)) - 1 / (1 + len(good)))
        return float(share(got)), null


def _mask(n: int, iv: np.ndarray) -> np.ndarray:
    m = np.zeros(n + 1, np.int64)
    s = np.floor(iv).astype(np.int64)
    np.add.at(m, np.clip(s[:, 0], 0, n), 1)
    np.add.at(m, np.clip(s[:, 1] + 1, 0, n), -1)
    return np.cumsum(m)[:n] > 0


def search(tagged: pd.DataFrame, eph: dict, start, end, kinds: list[str] | None = None, target: str = "swing",
           orb: float = 3.0, phase_days: float = 1.0, window: int = 0, tf: pd.Timedelta | None = None,
           min_samples: int = 10, three: bool = False, shifts: int = SHIFTS, seed: int = 0, progress=None) -> dict:
    """Try every pair of conditions of the given kinds. Returns {"meta", "table"}: one row per candidate,
    best first, those that also hold on the newer data on top."""
    if target not in TARGETS:
        raise ValueError(f"target tidak dikenal: {target}")
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize() + pd.Timedelta(days=1)
    data = tagged[(tagged["Date"] >= start) & (tagged["Date"] < end)].reset_index(drop=True)
    if len(data) < MIN_SIZE:
        raise ValueError(f"data terlalu pendek untuk pencarian (butuh minimal {MIN_SIZE} bar)")
    split = (data["Date"].iloc[0] + SPLIT * (data["Date"].iloc[-1] - data["Date"].iloc[0])).normalize()
    old = _Part(data[data["Date"] < split].reset_index(drop=True), tf, window, target, shifts, seed)
    new = _Part(data[data["Date"] >= split].reset_index(drop=True), tf, window, target, shifts, seed + 1)
    tell = progress or (lambda share, text: None)

    # every condition's periods as slot coordinates of each part (only those near the data)
    conds: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for name, kind in condition_kinds().items():
        if kinds is not None and kind not in kinds:
            continue
        per = _to_wib(eph, active(eph, name, orb, phase_days))
        whole = per[(per["end"] >= start) & (per["start"] < end)]
        if len(whole) < MIN_PERIODS:
            continue
        conds[name] = tuple(np.column_stack([part.coord(whole["start"]), part.coord(whole["end"])])
                            for part in (old, new))
    names = list(conds)

    def run(sets: list[tuple[str, ...]], lo: float, hi: float, text: str) -> tuple[list[dict], np.ndarray, int]:
        """Score every combination on the older part; candidates, chance candidates per shift, number tried."""
        found, chance, tried = [], np.zeros(len(old.offsets)), 0
        total = lambda iv: float((iv[:, 1] - iv[:, 0]).sum())
        for i, combo in enumerate(sets):
            if i % 500 == 0:
                tell(lo + (hi - lo) * i / max(1, len(sets)), text)
            iv = conds[combo[0]][0]
            for c in combo[1:]:
                iv = intersect(iv, conds[c][0])
                if len(iv) < min_samples:
                    break
            if len(iv) < min_samples:
                continue
            if total(iv) >= COPY * min(total(conds[c][0]) for c in combo):
                continue
            k, length = old.stretches(iv)
            if len(k) < min_samples:
                continue
            iv_new = conds[combo[0]][1]
            for c in combo[1:]:
                iv_new = intersect(iv_new, conds[c][1])
            k_new, length_new = new.stretches(iv_new)
            if len(k_new) < MIN_TEST:
                continue
            s = old.score(k, length)
            if s["n"] < min_samples or (target != "change" and s["expected"] >= SATURATED):
                continue
            tried += 1
            p, null = old.p(s)
            chance += np.nan_to_num(null, nan=1.0) <= P_SEARCH
            if p <= P_SEARCH:
                found.append({"names": combo, "p": p, "s": s, "iv": iv, "new": (k_new, length_new)})
        return found, chance, tried

    pairs, chance, tried = run(list(combinations(names, 2)), 0.05, 0.6 if three else 0.9, "Menguji semua pasangan…")
    rows = [_judge(old, new, conds, f, target) for f in pairs]
    tried3 = found3 = 0
    if three and pairs:
        good = sorted((r for r in rows if r["added"] > 0), key=lambda r: r["p"])[:MAX_PARENTS]
        parent = {frozenset(r["names"]): r for r in good}
        sets = {frozenset((*r["names"], c)) for r in good for c in names if c not in r["names"]}
        order = {n: i for i, n in enumerate(names)}
        sets = sorted((tuple(sorted(s, key=order.get)) for s in sets), key=lambda s: [order[n] for n in s])
        triples, _, tried3 = run(sets, 0.6, 0.9, "Memperluas ke tiga kejadian…")
        found3 = len(triples)
        for f in triples:
            r = _judge(old, new, conds, f, target,
                       [tuple(p) for p in parent if p < frozenset(f["names"])])
            if r["added"] > 0:
                rows.append(r)
    tell(0.95, "Menyusun hasil…")

    cols = ["names", "size", "samples", "value", "expected", "lift", "p", "added", "test_samples", "test_value",
            "test_expected", "test_lift", "test_p", "holds"]
    table = pd.DataFrame(rows, columns=cols)
    table = table[table["added"] > 0]
    table = table.sort_values(["holds", "p", "lift"], ascending=[False, True, False]).reset_index(drop=True)
    two = table[table["size"] == 2]
    meta = {"target": target, "conditions": len(names), "tried": tried, "candidates": len(pairs),
            "chance_mean": float(chance.mean()), "chance_low": float(np.quantile(chance, 0.05)),
            "chance_high": float(np.quantile(chance, 0.95)),
            "p_all": float((1 + (chance >= len(pairs)).sum()) / (1 + len(chance))),
            "tested": len(two), "holds": int(two["holds"].sum()), "holds_chance": P_MAX * len(two),
            "tried3": tried3, "candidates3": found3, "tested3": int((table["size"] == 3).sum()),
            "holds3": int(table.loc[table["size"] == 3, "holds"].sum()),
            "start": start, "split": split, "end": end - pd.Timedelta(days=1)}
    return {"meta": meta, "table": table}


def _judge(old: _Part, new: _Part, conds: dict, f: dict, target: str, parents: list[tuple[str, ...]] = ()) -> dict:
    """A candidate against its own conditions (and parent pairs) on the older part, and on the newer part."""
    s, combo = f["s"], _mask(old.n, f["iv"])
    singles = [conds[c][0] for c in f["names"]]
    singles += [intersect(conds[a][0], conds[b][0]) for a, b in parents]
    vals = [alone(old.st, _mask(old.n, iv) & ~combo, s["length"])[target] for iv in singles]
    vals = [v for v in vals if not np.isnan(v)]
    if target == "change":          # further from the usual change, in the same direction
        side = np.sign(s["value"] - s["expected"])
        added = side * s["value"] - max([side * v for v in vals], default=side * s["expected"])
    else:
        added = s["value"] - max(vals, default=s["expected"])
    t = new.score(*f["new"])
    lift = lambda x: x["value"] / x["expected"] if target != "change" and x["expected"] else np.nan
    row = {"names": f["names"], "size": len(f["names"]), "samples": s["n"], "value": s["value"],
           "expected": s["expected"], "lift": lift(s), "p": f["p"], "added": float(added), "test_samples": t["n"],
           "test_value": np.nan, "test_expected": np.nan, "test_lift": np.nan, "test_p": np.nan, "holds": False}
    if t["n"]:
        p, _ = new.p(t)
        same_side = (t["value"] - t["expected"]) * (s["value"] - s["expected"]) > 0
        row.update(test_value=t["value"], test_expected=t["expected"], test_lift=lift(t), test_p=p,
                   holds=bool(t["n"] >= MIN_TEST and same_side and p <= P_MAX))
    return row
