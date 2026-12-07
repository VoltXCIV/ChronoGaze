import pandas as pd
import pytest

from shared.trend import (DOWN, NONE, SIDEWAYS, TRANSITION, UP, TrendParams, analyze, current_trend,
                          swing_labels, trend_states, trendline)


def frame(points):
    """Bars from (tag, high, low) or (tag, high, low, close) tuples; Close defaults to the middle."""
    return pd.DataFrame({"Date": pd.date_range("2024-01-01", periods=len(points)),
                         "High": [p[1] for p in points], "Low": [p[2] for p in points],
                         "Close": [p[3] if len(p) > 3 else (p[1] + p[2]) / 2 for p in points],
                         "Tag": [p[0] for p in points]})


UP_START = [("SL", 11, 9), ("SH", 21, 19), ("SL", 13, 11), ("SH", 23, 21)]   # L, H, HL, HH


def test_labels_compare_with_the_previous_swing_of_the_same_kind():
    pts = [("SH", 100, 95), ("SL", 96, 90), ("SH", 105, 99), ("SL", 97, 92), ("SH", 103, 98),
           ("SL", 95, 88), ("SH", 103.2, 99), ("SL", 95, 88.1)]
    got = [s.label for s in swing_labels(frame(pts))]
    assert got == ["H", "L", "HH", "HL", "LH", "LL", "EH", "EL"]   # 103.2 vs 103 and 88.1 vs 88: within 0.3 %


def test_uptrend_starts_when_latest_high_is_hh_and_latest_low_is_hl():
    st = trend_states(frame(UP_START + [("", 22, 20), ("", 22, 20)]))
    assert st[3] == NONE and st[4] == UP and st[5] == UP      # the HH at bar 3 is confirmed at bar 4


def test_one_deviating_swing_does_not_end_a_downtrend():
    pts = [("SH", 31, 29), ("SL", 21, 19), ("SH", 29, 27), ("SL", 19, 17),   # H, L, LH, LL
           ("SH", 27, 25), ("SL", 20, 18), ("SH", 26, 24), ("SL", 17, 15), ("", 18, 16)]
    a = analyze(frame(pts))
    assert a["label"][5] == "HL"                               # the odd one out
    assert a["trend"][4:].tolist() == [DOWN] * 5


def test_close_below_last_hl_ends_uptrend_then_new_pattern_decides():
    pts = UP_START + [("", 22, 20), ("SL", 15, 10, 10.5), ("SH", 18, 16), ("", 17, 15)]
    st = trend_states(frame(pts))
    assert st[4] == UP
    assert st[5] == TRANSITION and st[6] == TRANSITION       # closed 10.5 below the HL at 11
    assert st[7] == DOWN                                      # new LH (18) + LL (10)


def test_old_swings_cannot_restart_the_trend_after_a_reversal():
    pts = UP_START + [("", 22, 20), ("", 15, 10.5, 10.8), ("SH", 24, 22), ("", 23, 21)]
    st = trend_states(frame(pts))
    assert st[5] == TRANSITION
    assert st[7] == TRANSITION      # HH at bar 6 is new, but the latest HL (bar 2) is from before the reversal


def test_reversal_rule_is_a_parameter():
    pts = UP_START + [("", 22, 20), ("SL", 15, 10, 12), ("SH", 18, 16), ("", 17, 15)]
    assert trend_states(frame(pts))[5] == UP                                     # close 12 stays above 11
    assert trend_states(frame(pts), TrendParams(reversal="wick"))[5] == TRANSITION  # low 10 went below
    pattern = trend_states(frame(pts), TrendParams(reversal="pattern"))
    assert pattern[5] == pattern[6] == UP and pattern[7] == DOWN                  # flips on LH + LL
    with pytest.raises(ValueError):
        TrendParams(reversal="other")


def test_equal_swings_are_neutral():
    pts = UP_START + [("SL", 14, 11.02), ("SH", 23.05, 22), ("", 22, 21)]
    a = analyze(frame(pts))
    assert a["label"][4] == "EL" and a["label"][5] == "EH"
    assert a["trend"][4:].tolist() == [UP] * 3                # a double top / bottom does not end it
    flat = [("SH", 100, 98), ("SL", 96, 95), ("SH", 100.1, 99), ("SL", 97, 95.1), ("", 99, 97)]
    assert trend_states(frame(flat))[-1] == SIDEWAYS          # ... and with no trend they mean a range


def test_sideways_range_and_breakout():
    pts = [("SH", 100, 98), ("SL", 96, 95), ("SH", 102, 99), ("SL", 97, 94),   # H, L, HH, LL: mixed
           ("", 99, 97), ("", 99, 97), ("", 110, 104, 108)]
    st = trend_states(frame(pts))
    assert st[3] == NONE and st[4] == SIDEWAYS and st[5] == SIDEWAYS   # range 94-102 = 8.5 %
    assert st[6] == TRANSITION                                          # closed above 102 + 1 %


def test_wide_range_is_not_sideways():
    pts = [("SH", 100, 98), ("SL", 96, 80), ("SH", 102, 99), ("SL", 97, 79)] + [("", 99, 95)] * 5
    assert set(trend_states(frame(pts))) == {NONE}
    assert trend_states(frame(pts), TrendParams(max_range_pct=30))[-1] == SIDEWAYS


def test_trendline_slope_and_break():
    pts = UP_START + [("SL", 15, 13), ("SH", 25, 23), ("", 24, 22), ("", 16, 14, 14.5)]
    a = analyze(frame(pts))
    assert a["line"][6] == pytest.approx(15.0)                # through the HL at 11 (bar 2) and 13 (bar 4)
    assert a["slope"][6] == pytest.approx((13 / 11 - 1) * 100 / 2)
    assert not a["line_break"][6]
    assert a["trend"][7] == UP and a["line_break"][7]         # close 14.5 under the line (16), above the HL
    line = trendline(frame(pts))
    assert line["from"] == ("2024-01-03", 11.0) and line["to"] == ("2024-01-05", 13.0) and line["broken"]


def test_current_trend_reports_state_start_and_slope():
    got = current_trend(frame(UP_START + [("", 22, 20), ("", 22, 20)]))
    assert got == {"trend": UP, "since": "2024-01-05", "last": "2024-01-06", "slope": None, "line_break": False}
    assert current_trend(frame(UP_START[:3]))["trend"] == NONE


def test_current_trend_can_count_no_trend_as_sideways():
    got = current_trend(frame(UP_START[:3]), none_as=SIDEWAYS)
    assert (got["trend"], got["since"], got["last"]) == (SIDEWAYS, "2024-01-01", "2024-01-03")


def test_stock_trend_uses_denoised_swings():
    import numpy as np
    from shared.swing_detector import denoised_swings
    from shared.trend import stock_trend
    rng = np.random.default_rng(1)
    close = 100 + np.cumsum(rng.normal(0.3, 2, 400))
    df = pd.DataFrame({"Date": pd.date_range("2024-01-01", periods=400),
                       "High": close + 1, "Low": close - 1, "Close": close})
    tags = [""] * 400
    for i, k in denoised_swings(df["High"].to_numpy(), df["Low"].to_numpy(), 3):
        tags[i] = k
    expected = current_trend(df.assign(Tag=tags), none_as=SIDEWAYS)
    got = stock_trend(df)
    assert got == expected and got["trend"] in (UP, DOWN, SIDEWAYS, TRANSITION)
