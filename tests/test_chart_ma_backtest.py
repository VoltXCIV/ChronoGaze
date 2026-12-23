"""modules/chart/ma_backtest.js: the search for the best moving average setting, run with node."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

CHART = Path(__file__).resolve().parent.parent / "modules" / "chart"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run(expression, candles):
    code = "".join((CHART / f).read_text(encoding="utf-8") for f in ("ma.js", "ma_backtest.js"))
    code += f"\nconst c = {json.dumps(candles)};\nconsole.log(JSON.stringify({expression}))"
    return json.loads(subprocess.run(["node", "-"], input=code, capture_output=True, text=True, check=True, timeout=60).stdout)


def bars(closes, wick=0.5):
    opens = [closes[0], *closes[:-1]]
    return [{"open": o, "high": max(o, c) + wick, "low": min(o, c) - wick, "close": c} for o, c in zip(opens, closes)]


def walk(seed, n=1500):
    return bars([float(x) for x in (1000 * np.exp(np.random.default_rng(seed).normal(0, 0.012, n).cumsum())).round(3)], wick=2)


UP_DOWN_UP = [*range(100, 130), *range(130, 100, -1), *range(100, 130)]


def test_turns_start_at_the_extreme_and_are_confirmed_later():
    out = run("maTrend(c, c.map(() => 1), 4)", bars(UP_DOWN_UP))
    assert [(t["dir"], t["from"]) for t in out["turns"]] == [(-1, 31), (1, 61)]     # 31 opens at the top close: same high as 30
    assert [t["at"] for t in out["turns"]] == [33, 63]                              # high 130.5: 126.5 is first reached on bar 33
    assert out["state"][32] == 1 and out["state"][33] == -1


def test_outcome_is_the_side_reached_first():
    c = [{"open": 10, "high": 10, "low": 10, "close": 10}, {"open": 10, "high": 11, "low": 9.5, "close": 10},
         {"open": 10, "high": 12, "low": 10, "close": 12}, {"open": 12, "high": 14, "low": 9, "close": 10}]
    out = run("maOutcome(c, c.map(() => 1), 2)", c)
    assert out == [{"way": 1, "end": 2}, {"way": 1, "end": 2}, {"way": 0, "end": 3}, {"way": 0, "end": -1}]


def test_signals_use_nothing_from_the_future():
    c = walk(1)
    signals = "maSignals(maStudy(c.slice(0, {n}), 4), {{kind: 'EMA', fast: 5, slow: 20}}).map(g => [g.i, g.dir])"
    whole, cut = run(signals.format(n=1500), c), run(signals.format(n=900), c)
    assert len(cut) > 5 and cut == [s for s in whole if s[0] < 900]


def test_the_choice_does_not_see_the_newest_candles():
    a, b = walk(2), walk(3)
    mixed = a[:1050] + [{k: v * a[1049]["close"] / b[1050]["open"] for k, v in x.items()} for x in b[1050:]]
    order = "[...maBacktest(c, 4).rows].map(r => [maSettingName(r), r.old.n, r.old.right, r.old.usual])"
    one, two = run(order, a), run(order, mixed)
    old = {name: rest for name, *rest in two}
    same = [name for name, *rest in one if name in old]                  # `caught` covers all candles and may drop a few
    # a signal just before the border may be decided on either side of it
    assert len(same) > 50 and all(abs(old[name][0] - n) <= 2 for name, n, *_ in one if name in old)


def test_random_prices_do_not_pass():
    """The newest candles must expose a setting that was only lucky on the older ones."""
    verdicts = [run("maBacktest(c, 4).verdict", walk(seed)) for seed in range(12)]
    assert verdicts.count("held") <= 2 and "chance" in verdicts


def test_a_market_that_really_turns_slowly_passes():
    t = np.arange(3000)
    c = bars([float(x) for x in (1000 + 100 * np.sin(t / 25) + np.random.default_rng(5).normal(0, 2, 3000)).round(3)], wick=1)
    r = run("(r => ({v: r.verdict, top: r.rows[0], tried: r.tried}))(maBacktest(c, 4))", c)
    assert r["v"] == "held" and r["top"]["new"]["right"] > r["top"]["new"]["usual"] + 0.15 and r["top"]["caught"] > 0.5


def test_too_few_candles():
    assert run("maBacktest(c, 4)", bars(UP_DOWN_UP)) == {"bars": 90, "rows": [], "tried": 0, "verdict": "short"}
