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


@pytest.mark.parametrize("setting", ["{rule: 'cross', kind: 'EMA', lens: [5, 20]}", "{rule: 'cross', kind: 'SMA', lens: [20], hold: 3}",
                                     "{rule: 'meet', kind: 'EMA', lens: [5, 10, 20], tight: 0.5}",
                                     "{rule: 'break', kind: 'WMA', lens: [5, 10, 20, 30, 50], tight: 1, hold: 2}"])
def test_signals_use_nothing_from_the_future(setting):
    c = walk(1)
    signals = "maSignals(maStudy(c.slice(0, {n}), 4), {setting}).map(g => [g.i, g.dir])"
    whole, cut = run(signals.format(n=1500, setting=setting), c), run(signals.format(n=900, setting=setting), c)
    assert len(cut) > 5 and cut == [s for s in whole if s[0] < 900]


def test_the_choice_does_not_see_the_newest_candles():
    a, b = walk(2), walk(3)
    mixed = a[:1050] + [{k: v * a[1049]["close"] / b[1050]["open"] for k, v in x.items()} for x in b[1050:]]
    order = "[...maBacktest(c, 4).rows].map(r => [maSettingName(r) + ' ' + r.hold, r.old.n, r.old.right, r.old.usual])"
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
    assert run("maBacktest(c, 4)", bars(UP_DOWN_UP)) == {"method": "cross", "bars": 90, "rows": [], "tried": 0, "verdict": "short"}


def meets(a, b, closes, breaks, state=1, hold=1):
    """Signals of two lines a and b; ATR 1, together within 1."""
    c = [{"open": x, "high": x, "low": x, "close": x} for x in closes]
    study = f"{{c, atr: c.map(() => 1), state: c.map(() => {state})}}"
    return run(f"maMeets({study}, maEnvelope({json.dumps([a, b])}), 1, {json.dumps(breaks)}, {hold})", c)


def test_lines_that_come_together_signal_once():
    top, bottom = [13, 12, 10.8, 10.5, 10.9, 12, 10.7], [10] * 7
    assert meets(top, bottom, [14] * 7, False) == [[2, -1], [6, -1]]            # apart again on bar 5, then the next one
    assert meets([13, 12, 10.8, 11.2, 10.8], [10] * 5, [14] * 5, False) == [[2, -1]]     # 1.2 apart is not yet a new start
    assert meets([10.5] * 4, [10] * 4, [14] * 4, False) == []                    # never apart
    assert meets(top, bottom, [14] * 7, False, state=0) == []                    # no trend to turn


def test_break_waits_for_the_close_past_all_lines():
    top, bottom = [13, 12, 10.8, 11.2, 11.4, 11.4, 11.4, 11.4, 11.4, 11.4], [10] * 10
    assert meets(top, bottom, [14, 14, 14, 10.5, 9, 9, 9, 9, 9, 9], True) == [[4, -1]]
    assert meets(top, bottom, [14] * 8 + [9, 9], True) == []                     # 6 candles later is too late
    assert meets(top, bottom, [9, 9, 9, 10.5, 12, 9, 9, 9, 9, 9], True, state=-1) == [[4, 1]]


def test_a_cross_has_to_stay_for_the_number_of_candles():
    a, b = [1, 1, 1, 3, 1, 3, 3, 1, 3, 3, 3, 1, 1, 1], [2] * 14
    crosses = lambda hold: run(f"maCrosses({json.dumps(a)}, {json.dumps(b)}, {hold})", [])
    assert crosses(1) == [[3, 1], [4, -1], [5, 1], [7, -1], [8, 1], [11, -1]]
    assert crosses(2) == [[6, 1], [12, -1]]                                      # bar 7 alone below does not end the cross
    assert crosses(3) == [[10, 1], [13, -1]]
    assert run("maCrosses([1, 3, 2, 3, 3], [2, 2, 2, 2, 2], 2)", []) == []       # on the line is not past it, and no side to come from
    assert run("maCrosses([1, 1, 3, 2, 3, 3], [2, 2, 2, 2, 2, 2], 2)", []) == [[5, 1]]


def test_break_has_to_stay_for_the_number_of_candles():
    top, bottom = [13, 12, 10.8, 11.2, 11.4, 11.4, 11.4, 11.4, 11.4, 11.4], [10] * 10
    assert meets(top, bottom, [14, 14, 14, 9, 11, 9, 9, 9, 9, 9], True, hold=3) == [[7, -1]]
    assert meets(top, bottom, [14, 14, 14, 9, 9, 11, 9, 9, 11, 9], True, hold=3) == []


def test_a_fixed_number_of_candles_is_the_only_one_tried():
    out = run("[maBacktest(c, 4, 'cross', [4]), maBacktest(c, 4, 'cross')].map(r => [r.tried, [...new Set(r.rows.map(s => s.hold))]])", walk(4))
    assert run("[...new Set(maSettings('meet', [4]).map(s => s.rule + s.hold))]", []) == ["break4"]
    assert out[0] == [366, [4]] and out[1][0] == 366 * 5 and len(out[1][1]) > 1


def test_every_set_of_two_to_five_lines_is_tried_once():
    names = run("maSettings('meet').map(s => [s.rule, s.tight, s.hold, maSettingName(s)].join('|'))", [])
    lens = run("maSettings('meet').map(s => s.lens)", [])
    assert len(names) == len(set(names)) == 112 * 3 * 2 * (1 + 5) and {len(x) for x in lens} == {2, 3, 4, 5}
    assert run("maBacktest(c, 4, 'meet').tried", walk(4)) == len(names)


def dated(candles):
    return [{"time": 86400 * i, **c} for i, c in enumerate(candles)]


SMA3 = "{rule: 'cross', kind: 'SMA', lens: [3], hold: 1}"


def test_trades_buy_and_sell_at_the_next_open_after_fees():
    c = [{"open": o, "high": max(o, x) + 1, "low": min(o, x) - 1, "close": x}
         for o, x in [(10, 10), (10, 9), (9, 8), (8, 7), (7, 9), (10, 12), (12, 15), (15, 14), (14, 11), (10, 9), (9, 8), (8, 12), (13, 14)]]
    first, still = run(f"maTrades(maStudy(c, 4), {SMA3}, 0.01)", c)
    assert (first["on"], first["in"], first["off"], first["out"]) == (4, 5, 8, 9)       # closes 9 > 8 and 11 < 13.3
    assert first["profit"] == pytest.approx(10 / 10 * 0.99 - 1)
    assert first["missed"] == pytest.approx(10 / 6 - 1) and first["gave"] == pytest.approx(1 - 10 / 16)
    assert (still["on"], still["in"], still["off"], still["out"]) == (11, 12, None, 13)
    assert still["profit"] == pytest.approx(14 / 13 * 0.99 - 1)


def test_profit_of_both_parts_is_the_profit_of_the_trades():
    c = dated(walk(6))
    out = run(f"""(() => {{ const st = maStudy(c, 4), sp = maSpans(st), r = maProfit(st, sp, {SMA3}, 0.004, {{}});
        return [r.old.profit + r.new.profit, maTrades(st, {SMA3}, 0.004).filter(t => t.off !== null).map(t => t.profit), r.old.n + r.new.n,
                maTrades(st, {SMA3}, 0.004).at(-1), sp.old.hold + sp.new.hold]; }})()""", c)
    total = sum(np.log1p(p) for p in out[1])
    if out[3]["off"] is None:
        total += np.log1p(out[3]["profit"]) - np.log(1 - 0.004) / 2                       # not sold yet: half of the fees
    assert out[0] == pytest.approx(total) and out[2] >= len(out[1]) > 100
    assert out[4] == pytest.approx(np.log(c[-1]["close"] / c[0]["close"]))


def test_profit_choice_uses_the_older_candles_only():
    a, b = walk(2), walk(3)
    order = "maProfitBacktest(c, 4, 'cross', [1, 3], 0.004).rows.map(r => [maSettingName(r) + r.hold, r.old.profit])"
    one, two = run(order, dated(a)), run(order, dated(a[:1050] + b[1050:]))
    assert one[:20] == [[n, pytest.approx(p)] for n, p in two[:20]]


def test_a_trending_market_pays_and_random_prices_do_not():
    t = np.arange(3000)
    c = bars([float(x) for x in (1000 + 100 * np.sin(t / 25) + np.random.default_rng(5).normal(0, 2, 3000)).round(3)], wick=1)
    r = run("maProfitBacktest(c, 4, 'cross', undefined, 0.004)", dated(c))
    assert r["verdict"] == "held" and r["rows"][0]["new"]["profit"] > r["spans"]["new"]["hold"] + 1
    assert [run("maProfitBacktest(c, 4, 'cross', undefined, 0.004).verdict", dated(walk(seed))) for seed in range(12)].count("held") <= 2


def test_what_to_do_after_the_last_candle():
    c = [{"open": x, "high": x, "low": x, "close": x} for x in [10, 9, 8, 7, 9, 12]]
    now = lambda n: run(f"(r => [!!r.trade, r.next])(maNow(maStudy(c.slice(0, {n}), 4), {SMA3}, 0))", c)
    assert now(4) == [False, None] and now(5) == [False, 1] and now(6) == [True, None]


def test_lines_together_sell_below_all_lines_without_meeting_again():
    setting = "{rule: 'break', kind: 'EMA', lens: [5, 20], tight: 1, hold: 2}"
    c = walk(8)
    trades = run(f"maTrades(maStudy(c, 4), {setting}, 0)", c)
    lines = run("(l => [maEnvelope(l).lo, maEnvelope(l).hi])([movingAverage(c.map(b => b.close), 5, 'EMA'), movingAverage(c.map(b => b.close), 20, 'EMA')])", c)
    low = [lines[0][i] is not None and b["close"] < lines[0][i] for i, b in enumerate(c)]
    assert len(trades) > 10
    for t in trades:
        assert c[t["on"]]["close"] > lines[1][t["on"]]
        first = next((i for i in range(t["on"] + 2, len(c)) if low[i] and low[i - 1]), None)
        assert t["off"] == (first if first is not None and first + 1 < len(c) else None)


def side3(side):
    return SMA3.replace("}", f", side: '{side}'}}")


def test_short_trades_earn_when_price_falls():
    c = [{"open": o, "high": max(o, x) + 1, "low": min(o, x) - 1, "close": x}
         for o, x in [(10, 10), (10, 11), (11, 12), (12, 13), (13, 11), (10, 8), (8, 5), (5, 6), (6, 9), (10, 11), (11, 12)]]
    [t] = run(f"maTrades(maStudy(c, 4), {side3('short')}, 0.01)", c)
    assert (t["dir"], t["on"], t["in"], t["off"], t["out"]) == (-1, 4, 5, 8, 9)
    assert t["profit"] == pytest.approx((2 - 10 / 10) * 0.99 - 1)
    assert t["missed"] == pytest.approx(1 - 10 / 14) and t["gave"] == pytest.approx(10 / 4 - 1)


def test_both_sides_are_the_long_and_the_short_trades_together():
    c = walk(6)
    key = "map(t => [t.dir, t.in, t.out, t.profit, t.missed, t.gave])"
    for rule in ("rule: 'cross', kind: 'EMA', lens: [10, 30], hold: 2", "rule: 'break', kind: 'EMA', lens: [5, 20], tight: 1, hold: 2"):
        long, short, both = (run(f"maTrades(maStudy(c, 4), {{{rule}, side: '{side}'}}, 0.004).{key}", c) for side in ("long", "short", "both"))
        assert len(long) > 5 and len(short) > 5
        assert all(t[0] == 1 for t in long) and all(t[0] == -1 for t in short)
        assert [t[:4] for t in both] == [t[:4] for t in sorted(long + short, key=lambda t: t[1])]
        assert all(a[2] <= b[1] for a, b in zip(both, both[1:]))                           # never two at once


@pytest.mark.parametrize("side", ["short", "both"])
def test_profit_of_both_parts_is_the_profit_of_the_trades_with_shorts(side):
    c = dated(walk(6))
    parts, trades = run(f"""(() => {{ const st = maStudy(c, 4), s = {side3(side)}, r = maProfit(st, maSpans(st), s, 0.004, {{}});
        return [r.old.profit + r.new.profit, maTrades(st, s, 0.004)]; }})()""", c)
    total = sum(np.log1p(t["profit"]) for t in trades) - (np.log(1 - 0.004) / 2 if trades[-1]["off"] is None else 0)
    assert parts == pytest.approx(total)


def test_a_short_is_lost_when_price_doubles():
    closes = [10, 11, 12, 13, 10, 10, 15, 21, 9, 8, 7]
    c = [{"open": x, "high": x, "low": x, "close": x} for x in closes]
    t = run(f"maTrades(maStudy(c, 4), {{rule: 'cross', kind: 'SMA', lens: [3], hold: 3, side: 'short'}}, 0)", c)
    assert t == []                                                                         # never 3 closes below in a row
    first = run("[maWorth(-1, 10, 25), maWorth(-1, 10, 8), maWorth(1, 10, 25)]", c)
    assert first == pytest.approx([0.001, 1.2, 2.5])
    c = [{"open": x, "high": h, "low": x, "close": x} for x, h in [(10, 10), (11, 11), (12, 12), (10, 10), (10, 10), (9, 25), (8, 8), (7, 7)]]
    [t] = run(f"maTrades(maStudy(c, 4), {side3('short')}, 0)", c)
    assert t["off"] == t["out"] == 5 and t["profit"] == pytest.approx(-0.999)


def test_short_and_both_pay_in_a_market_that_swings_and_not_at_random():
    t = np.arange(3000)
    c = dated(bars([float(x) for x in (1000 + 100 * np.sin(t / 25) + np.random.default_rng(5).normal(0, 2, 3000)).round(3)], wick=1))
    made = {side: run(f"(r => [r.verdict, r.rows[0].new.profit])(maProfitBacktest(c, 4, 'cross', undefined, 0.004, '{side}'))", c) for side in ("long", "short", "both")}
    assert {v for v, _ in made.values()} == {"held"} and made["both"][1] > max(made["long"][1], made["short"][1])
    for side in ("short", "both"):
        assert [run(f"maProfitBacktest(c, 4, 'cross', undefined, 0.004, '{side}').verdict", dated(walk(seed))) for seed in range(8)].count("held") <= 2


def test_what_to_do_after_the_last_candle_with_shorts():
    c = [{"open": x, "high": x, "low": x, "close": x} for x in [10, 9, 8, 7, 9, 12, 11, 8, 7]]
    now = lambda n, side: run(f"(r => [r.trade && r.trade.dir, r.next])(maNow(maStudy(c.slice(0, {n}), 4), {side3(side)}, 0))", c)
    assert now(8, "both") == [1, -1] and now(9, "both") == [-1, None]
    assert now(8, "long") == [1, 0] and now(8, "short") == [None, -1]
