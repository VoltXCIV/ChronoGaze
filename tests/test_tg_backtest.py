import numpy as np
import pandas as pd
import pytest

from shared.swing_detector import tag_bars
from shared.tg_backtest import (CROSS, RATIOS, _walk_steps, rank_hits, run_tg_backtest, setting_weights,
                                step_projections)


def tagged_from(tags: dict[int, str], n: int) -> pd.DataFrame:
    return pd.DataFrame({"Date": pd.bdate_range("2026-01-05", periods=n),
                         "Tag": [tags.get(i, "") for i in range(n)]})


def by_name(result):
    return {r["variable"]: r for r in result["rows"]}


def points(target, anchor=36, same=(0, 10, 18, 30), prev=30):
    """(interval start, interval end, F, "tepat" or "±1") for every projection that gets a point."""
    p = step_projections(anchor, np.array(same), prev)
    out = set()
    for start, end, r, land in zip(p["start"], p["end"], p["ratio"], p["land"]):
        if land == target:
            out.add((int(start), int(end), RATIOS[r], "tepat"))
        elif abs(land - target) == 1:
            out.add((int(start), int(end), RATIOS[r], "±1"))
    return out


def test_sh5_example():
    # SH1 0, SH2 10, SH3 18, SH4 30, then a swing low at 36 (the anchor). Where does SH5 give points?
    assert points(45) == {(0, 18, 1.5, "tepat"), (0, 30, 0.5, "tepat"), (10, 30, 0.786, "±1"),
                          (18, 30, 1.272, "tepat"), (30, 36, 1.5, "tepat"),
                          (30, 36, 1.272, "±1"), (30, 36, 1.618, "±1")}     # cross: 44 and 46
    assert points(54) == {(0, 18, 2.0, "tepat"), (0, 30, 0.786, "tepat"), (10, 30, 1.272, "±1"),
                          (18, 30, 2.0, "tepat")}
    assert points(42) == {(0, 18, 1.272, "±1"), (10, 30, 0.618, "tepat"), (18, 30, 1.0, "tepat"),
                          (30, 36, 1.0, "tepat"), (30, 36, 0.786, "±1")}    # cross 0.786: 41


HAND = {1: "SH", 3: "SL", 5: "SH", 7: "SL", 9: "SH"}
# SH 1, SL 3, SH 5, SL 7, SH 9. Only one step has 2 same-type swings:
# anchor SL 7, target SH 9, interval SH 1 -> SH 5 (d=4, from bar 5) and cross SH 5 -> SL 7 (d=2, from bar 7).
# same-type lands 7,7,8,9,10,11,11,13,14,15; cross lands 8,8,9,9,10,10,10,11,11,12


def test_counts_by_hand():
    res = run_tg_backtest(tagged_from(HAND, 11))
    tol = res["tolerance"]
    assert (tol["exact_hits"], tol["exact_dates"]) == (3, 18)     # bar 9: F 1, cross F 0.786 and F 1
    assert (tol["near_hits"], tol["near_dates"]) == (7, 35)       # bar 8 or 10
    # OFF: only exact hits. F 1: 2 of 2 (same-type and cross), F 0.786: 1 of 2 (cross).
    # Scores after the anchor: bar 8 = 0.5 (same F 0.786), bar 9 = 1 (same F 1) + 1 (cross F 1 beats
    # cross F 0.786 on the same bar) = 2, so the swing at 9 is #1.
    # 0.5x: bar 8 = 0.75 + 0.5, bar 9 = 1 + 1, bar 10 = 0.5 + 0.5: still #1.
    # 1x: bars 8 to 11 all score 2 and the earlier bar goes first, so bar 9 is #2 (in the Top 5, not #1).
    # OFF and 0.5x tie; a tie keeps the simpler setting: OFF.
    assert [(o["tw"], o["top1"], o["topn"], o["steps"]) for o in tol["options"]] == \
        [(0.0, 1, 1, 1), (0.5, 1, 1, 1), (1.0, 0, 1, 1)]
    assert tol["on"] is False and tol["tw"] == 0.0
    rows = by_name(res)
    assert [rows[f"F {f:g}"]["weight"] for f in RATIOS] == [0, 0, 0.5, 1, 0, 0, 0, 0, 0, 0]
    assert (rows["F 1"]["hits"], rows["F 1"]["projections"]) == (2, 2)
    assert (rows["Faktor silang"]["hits"], rows["Faktor silang"]["projections"]) == (2, 10)
    assert rows["Faktor silang"]["weight"] == 1.0                 # 0.2 vs 1/8 for same-type, capped at 1
    assert res["setting"] == {"ratios": {f"{f:g}": rows[f"F {f:g}"]["weight"] for f in RATIOS},
                              "tolOn": False, "tolW": None, "cross": 1.0}


def test_weights_with_half_and_full_tolerance():
    # +-1 at 1x: a hit one bar off is a whole point; at 0.5x half a point (the Calculator's 0.5x bobot F Var)
    steps = _walk_steps(tagged_from(HAND, 11), 10)[1]
    full = setting_weights(steps, 1.0)
    assert [round(float(w), 3) for w in full["weights"]] == [0.5, 0.5, 1, 1, 1, 0.5, 0.5, 0, 0, 0]
    half = setting_weights(steps, 0.5)
    # F 1: exact 2 of 2; F 0.786: 1 exact + 1 one bar off (same-type lands 8) = 1.5 of 2
    assert half["f_hits"][RATIOS.index(1.0)] == 2 and half["f_hits"][RATIOS.index(0.786)] == 1.5
    assert round(float(half["weights"][RATIOS.index(0.786)]), 3) == 0.75


def calculator_scores(anchor, same, prev, weights, cross, tw):
    """The Calculator's scores (modules/time_geometry/index.html, project()), written plainly:
    per interval, every bar after the anchor takes the highest points of the ratios landing on it
    (exact: weight x mult, one bar off: weight x mult x tw); intervals add up."""
    same = list(same)
    intervals = [(same[i], same[j], 1.0) for i in range(len(same)) for j in range(i + 1, len(same))]
    intervals.append((prev, anchor, cross))
    scores = {}
    for start, end, mult in intervals:
        best = {}
        for f, w in zip(RATIOS, weights):
            bars = int(np.floor((end - start) * f + 0.5))
            for off, tw_ in ((0, 1.0), (-1, tw), (1, tw)):
                pts = w * mult * tw_
                bar = end + bars + off
                if pts > 0 and bar > anchor:
                    best[bar] = max(best.get(bar, 0.0), pts)
        for bar, pts in best.items():
            scores[bar] = scores.get(bar, 0.0) + pts
    return scores


@pytest.mark.parametrize("tw", [0.0, 0.5, 1.0])
def test_top_hits_match_the_calculator(tw):
    rng = np.random.default_rng(11)
    c = 100 + np.cumsum(rng.normal(0, 1, 900))
    df = pd.DataFrame({"Date": pd.bdate_range("2020-01-01", periods=900),
                       "High": c + rng.uniform(0, 1, 900), "Low": c - rng.uniform(0, 1, 900)})
    steps = _walk_steps(tag_bars(df), 10)[1]
    weights = rng.uniform(0, 1, len(RATIOS)).round(3)
    weights[3] = 0                                    # a switched-off F
    cross = 0.7
    top1 = topn = 0
    for anchor, target, _, same, prev in steps:
        s = calculator_scores(anchor, same, prev, weights, cross, tw)
        ranked = sorted(s, key=lambda b: (-round(s[b], 9), b))      # higher score first, then the earlier bar
        top1 += ranked[:1] == [target]
        topn += target in ranked[:5]
    assert rank_hits(steps, weights, cross, tw, top_n=5, batch=37) == (top1, topn)
    assert rank_hits(steps, weights, cross, tw, top_n=5) == (top1, topn)
    assert topn > 0


def jittered_cycles(seed: int = 0, blocks: int = 60) -> pd.DataFrame:
    """Swing highs repeat a cycle a few times, but each comes one bar early, on time or one
    bar late at random; each swing low sits half-way between two swing highs."""
    rng = np.random.default_rng(seed)
    tags, sh = {}, 5
    tags[sh] = "SH"
    for _ in range(blocks):
        period = int(rng.integers(10, 25))
        for _ in range(4):
            nxt = sh + period + int(rng.choice([-1, 0, 1]))
            tags[(sh + nxt) // 2] = "SL"
            sh = nxt
            tags[sh] = "SH"
    return tagged_from(tags, sh + 5)


def regular_cycles(seed: int = 0, blocks: int = 60) -> pd.DataFrame:
    """Swing highs repeat the same cycle length a few times before it changes;
    each swing low sits at a random bar between two swing highs."""
    rng = np.random.default_rng(seed)
    tags, sh = {}, 5
    tags[sh] = "SH"
    for _ in range(blocks):
        period = int(rng.integers(8, 25))
        for _ in range(4):
            tags[int(rng.integers(sh + 2, sh + period - 1))] = "SL"
            sh += period
            tags[sh] = "SH"
    return tagged_from(tags, sh + 5)


def test_repeating_cycles_find_the_cycle_ratios_exact():
    # the next swing high comes one cycle later: F 1 on one-cycle intervals and F 0.5 on two-cycle intervals
    res = run_tg_backtest(regular_cycles())
    weights = {r["variable"]: r["weight"] for r in res["rows"][:len(RATIOS)]}
    assert sorted(weights, key=weights.get)[-2:] in (["F 1", "F 0.5"], ["F 0.5", "F 1"])
    assert res["tolerance"]["on"] is False        # exact projections already rank the next swing best


def test_jittered_cycles_turn_tolerance_on():
    # the next swing high is one bar off the cycle: points one bar off put it higher in the Top 5
    tol = run_tg_backtest(jittered_cycles())["tolerance"]
    by_tw = {o["tw"]: o["topn"] for o in tol["options"]}
    assert tol["on"] is True and tol["tw"] in (0.5, 1.0)
    assert by_tw[tol["tw"]] > by_tw[0.0]


def test_weights_in_range_with_three_decimals():
    rng = np.random.default_rng(5)
    c = 100 + np.cumsum(rng.normal(0, 1, 1500))
    df = pd.DataFrame({"Date": pd.bdate_range("2020-01-01", periods=1500),
                       "High": c + rng.uniform(0, 1, 1500), "Low": c - rng.uniform(0, 1, 1500)})
    res = run_tg_backtest(tag_bars(df))
    assert [r["variable"] for r in res["rows"]] == [f"F {f:g}" for f in RATIOS] + ["Faktor silang"]
    for r in res["rows"]:
        assert 0 <= r["weight"] <= 1
        assert round(r["weight"], 3) == r["weight"]
    assert max(r["weight"] for r in res["rows"][:len(RATIOS)]) == 1.0
    assert set(res["setting"]) == {"ratios", "tolOn", "tolW", "cross"}
    assert res["setting"]["tolW"] == (res["tolerance"]["tw"] if res["setting"]["tolOn"] else None)


def test_cross_interval_is_last():
    p = step_projections(36, np.array([0, 10, 18, 30]), 30)
    assert set(p["source"][-len(RATIOS):]) == {CROSS}
    assert (p["start"][-1], p["end"][-1]) == (30, 36)
    assert len(p["land"]) == (6 + 1) * len(RATIOS)              # 6 pairs of 4 swings + cross


def test_too_few_swings():
    with pytest.raises(ValueError):
        run_tg_backtest(tagged_from({1: "SH", 3: "SL"}, 5))


def test_swing_share_per_f():
    # one swing (bar 9): exact on F 0.786 (cross) and F 1 (same-type and cross); within 1 bar on F 0.5 .. F 1.618
    rows = by_name(run_tg_backtest(tagged_from(HAND, 11)))
    assert [rows[f"F {f:g}"]["swing_exact"] for f in RATIOS] == [0, 0, 1, 1, 0, 0, 0, 0, 0, 0]
    assert [rows[f"F {f:g}"]["swing_near"] for f in RATIOS] == [1, 1, 1, 1, 1, 1, 1, 0, 0, 0]
    assert (rows["Faktor silang"]["swing_exact"], rows["Faktor silang"]["swing_near"]) == (1, 1)
