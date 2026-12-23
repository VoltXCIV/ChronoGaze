"""modules/chart/oscillators.js (Stochastic, Stochastic RSI) and reversal.js (their backtest), run with node."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

CHART = Path(__file__).resolve().parent.parent / "modules" / "chart"
JS = "\n".join((CHART / f).read_text(encoding="utf-8") for f in ("reversal.js", "oscillators.js"))
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run(call: str, candles=()):
    code = f"{JS}\nconst candles = {json.dumps(list(candles))};\nconsole.log(JSON.stringify({call}))"
    return json.loads(subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8",
                                     check=True, timeout=30).stdout)


def bars(n=300, seed=7):
    rng = np.random.default_rng(seed)
    close = 1000 * np.exp(np.cumsum(rng.normal(0, .02, n)))
    return pd.DataFrame({"high": close * (1 + rng.uniform(0, .02, n)), "low": close * (1 - rng.uniform(0, .02, n)), "close": close})


def place(high, low, close, n):
    hh, ll = high.rolling(n).max(), low.rolling(n).min()
    return 100 * (close - ll) / (hh - ll)


def same(got, want):
    np.testing.assert_allclose(np.array(got, dtype=float), want.to_numpy(), atol=1e-6)


def test_stochastic_matches_pandas():
    df = bars()
    out = run("stochastic(candles, [14, 3, 5])", df.to_dict("records"))
    k = place(df.high, df.low, df.close, 14).rolling(3).mean()
    same(out["k"], k)
    same(out["d"], k.rolling(5).mean())


def test_stochastic_rsi_matches_pandas():
    df, n = bars(), 14
    diff = df.close.diff()

    def wilder(x):                                   # mean of the first n changes, then Wilder's smoothing
        seeded = x.copy()
        seeded.iloc[:n] = np.nan
        seeded.iloc[n] = x.iloc[1:n + 1].mean()
        return seeded.ewm(alpha=1 / n, adjust=False).mean()

    rsi = 100 - 100 / (1 + wilder(diff.clip(lower=0)) / wilder(-diff.clip(upper=0)))
    same(run("rsiOf(candles.map(c => c.close), 14)", df.to_dict("records")), rsi)
    out = run("stochRsi(candles, [3, 4, 14, 10])", df.to_dict("records"))
    k = place(rsi, rsi, rsi, 10).rolling(3).mean()
    same(out["k"], k)
    same(out["d"], k.rolling(4).mean())


def test_close_at_the_top_and_bottom_of_the_range():
    up = [{"high": i + 1, "low": i, "close": i + 1} for i in range(1, 6)]
    down = [{"high": 11 - i, "low": 10 - i, "close": 10 - i} for i in range(1, 6)]
    assert run("stochastic(candles, [3, 1, 1])", up)["k"] == [None, None, 100, 100, 100]
    assert run("stochastic(candles, [3, 1, 1])", down)["k"] == [None, None, 0, 0, 0]


def test_price_that_does_not_move_leaves_a_gap():
    """Illiquid stocks stay at 50 for weeks: rounding noise in the RSI must not turn into a line either."""
    moving = [{"high": c, "low": c, "close": c} for c in (50, 53, 51, 57, 52, 50)]
    flat = moving + [{"high": 50, "low": 50, "close": 50}] * 40
    assert run("stochastic(candles, [5, 1, 1])", flat)["k"][-30:] == [None] * 30
    assert run("stochRsi(candles, [1, 1, 3, 5])", flat)["k"][-30:] == [None] * 30


def test_fewer_candles_than_the_length():
    out = run("[stochastic(candles, [14, 1, 3]), stochRsi(candles, [3, 3, 14, 14])]", bars(5).to_dict("records"))
    assert all(v == [None] * 5 for o in out for v in o.values())


def test_signals_of_both_rules():
    lines = {"k": [50, 15, 10, 18, 25, 60, 85, 90, 82, 70], "d": [50, 30, 19, 16, 18, 40, 60, 80, 86, 80]}
    assert run(f"oscSignals({json.dumps(lines)}, 20, 'cross')") == [[3, 1], [8, -1]]
    assert run(f"oscSignals({json.dumps(lines)}, 20, 'exit')") == [[4, 1], [9, -1]]


DIP_K = [50, 30, 10, 25, 40, 45, 38, 30, 22, 28, 35]       # dips of 10 at bar 2 and 22 at bar 8, known at bar 9
DIP_LOW = [60, 55, 50, 53, 57, 58, 56, 52, 47, 49, 52]    # lows of 50 and 47


def div(k, low, zone=20):
    candles = [{"high": x + 100, "low": x, "close": x} for x in low]
    return run(f"oscSignals({{k: {json.dumps(k)}, d: []}}, {zone}, 'div', candles)", candles)


def test_divergence_at_a_low_and_at_a_high():
    assert div(DIP_K, DIP_LOW) == [[9, 1, {"k": [2, 8], "p": [2, 8]}]]
    candles = [{"high": -x, "low": -x - 100, "close": -x} for x in DIP_LOW]
    top = run(f"oscSignals({{k: {json.dumps([100 - v for v in DIP_K])}, d: []}}, 20, 'div', candles)", candles)
    assert top == [[9, -1, {"k": [2, 8], "p": [2, 8]}]]


def test_no_divergence_when_one_part_is_missing():
    assert div(DIP_K, [*DIP_LOW[:8], 51, 52, 53]) == []                      # the price makes no lower low
    assert div([*DIP_K[:8], 9, 28, 35], DIP_LOW) == []                       # %K makes a lower low too
    assert div(DIP_K, DIP_LOW, zone=5) == []                                 # the first dip is not in the zone
    assert div(DIP_K, DIP_LOW, zone=48) == []                                # %K never left the zone in between
    assert div(DIP_K, [*DIP_LOW[:5], 40, *DIP_LOW[6:]]) == []                # a lower low in between
    assert div([*DIP_K[:5], None, *DIP_K[6:]], DIP_LOW) == []                # a gap in %K
    assert div(DIP_K[:9], DIP_LOW[:9]) == []                                 # %K has not turned up yet


def test_settings_that_cannot_be_used_fall_back():
    read = lambda v: run(f"readOsc({json.dumps(v)}, OSC.stoch.def)")
    default = run("OSC.stoch.def")
    assert read(None) == read("no json") == read("[1") == default
    assert read({"len": [10, 0, "x"], "zone": 60, "rule": "?", "marks": 1, "size": 3}) == {**default, "len": [10, 1, 3]}
    own = {"len": [10, 5, 5], "zone": 30, "rule": "exit", "marks": True, "size": 7}
    assert read(json.dumps(own)) == own


# ---------------------------------------------------------------- reversal.js
def ohlc(close, spread=.5):
    return [{"open": c, "high": c + spread, "low": c - spread, "close": c} for c in map(float, close)]


def waves(n=1200, period=60, noise=0, seed=3):
    rng = np.random.default_rng(seed)
    return ohlc(100 + 15 * np.sin(np.arange(n) * 2 * np.pi / period) + noise * rng.normal(0, 1, n))


def test_trend_turns_at_the_high_and_low_and_is_confirmed_later():
    c = ohlc([*range(100, 130), *range(130, 100, -1), *range(100, 130)])
    turns = run("revStudy(candles, 4).turns", c)
    assert [(t["dir"], t["from"]) for t in turns] == [(-1, 30), (1, 60)]
    assert all(t["from"] < t["at"] <= t["from"] + 8 for t in turns)


def test_signals_never_use_later_candles():
    """The trend and the signals of the first 500 bars stay the same when more bars arrive."""
    c = ohlc(100 * np.exp(np.cumsum(np.random.default_rng(5).normal(0, .01, 700))), .3)
    call = "(c => revSignals(revStudy(c, 4), oscSignals(stochastic(c, [14, 3, 3]), 30, 'RULE', c)).filter(g => g.i < 500).map(g => [g.i, g.dir, g.info]))"
    for rule in ("cross", "exit", "div"):
        f = call.replace("RULE", rule)
        short, long = run(f"{f}(candles.slice(0, 500))", c), run(f"{f}(candles)", c)
        assert short == long and len(short) > 2, rule


def test_repeated_signals_count_once():
    study = {"state": [-1] * 9, "out": [{"way": 1, "end": 5}] * 5 + [{"way": -1, "end": 8}] * 2 + [{"way": 0, "end": -1}] * 2}
    out = run(f"revSignals({json.dumps(study)}, [[1, 1], [2, -1], [3, 1], [6, 1], [8, 1]])")
    assert [(g["i"], g["right"], g["repeat"]) for g in out] == [(1, True, False), (3, True, True), (6, False, False), (8, None, True)]


def test_backtest_finds_real_cycles_and_not_noise():
    """Regular waves can be called; a random walk must not come out as a working setting more often than luck allows."""
    found = run("oscBacktest(OSC.stoch, candles, 4)", waves(noise=1))
    assert found["verdict"] == "held" and found["rows"][0]["new"]["right"] > .8
    walks = [ohlc(100 * np.exp(np.cumsum(np.random.default_rng(s).normal(0, .01, 1500))), .3) for s in range(24)]
    code = f"{json.dumps(walks)}.map(c => oscBacktest(OSC.stoch, c, 4).verdict)"
    assert run(code).count("held") <= 5                  # luck: 1 in 20, so 1.2 of 24


def test_backtest_ranks_on_the_older_candles_only():
    """Other prices in the newest 30% change what is reported about a setting, not which one is chosen."""
    c = waves(1000, noise=2)
    other = c[:700] + waves(1000, period=23, noise=4, seed=9)[700:]
    pick = "(r => r.rows.slice(0, 5).map(x => [x.len, x.zone, x.rule, x.old]))(oscBacktest(OSC.srsi, candles, 2))"
    assert run(pick, c) == run(pick, other)


def test_backtest_needs_enough_candles():
    out = run("oscBacktest(OSC.stoch, candles, 4)", waves(200))
    assert out["verdict"] == "short" and out["rows"] == []
