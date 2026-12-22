import pandas as pd

from shared.backtest import TZ_MT5, times_to_wib
from shared.chart_focus import bar_spans, event_spans

DAY = pd.Timedelta(days=1)


def _days(*d):
    return pd.Series(pd.to_datetime([f"2024-01-{x:02d}" for x in d]))


def test_stay_covers_its_own_bars_only():
    d = _days(1, 2, 3, 4, 5, 8, 9)
    got = bar_spans(d, d, pd.to_datetime(["2024-01-02", "2024-01-06"]), pd.to_datetime(["2024-01-04", "2024-01-07"]))
    assert got == [["2024-01-02 00:00:00", "2024-01-04 00:00:00"], None]   # the 2nd is a weekend


def test_event_window_daily():
    d = _days(1, 2, 3, 4, 5, 8, 9)
    t = pd.to_datetime(["2024-01-03 10:00", "2024-01-06 23:00"])
    assert event_spans(d, d, t, 1, DAY) == [["2024-01-02 00:00:00", "2024-01-04 00:00:00"],
                                            ["2024-01-05 00:00:00", "2024-01-05 00:00:00"]]
    assert event_spans(d, d, t[:1], 0, DAY) == [["2024-01-03 00:00:00", "2024-01-03 00:00:00"]]
    # exactly at midnight the event belongs to the day that starts then
    assert event_spans(d, d, pd.to_datetime(["2024-01-03"]), 0, DAY) == [["2024-01-03 00:00:00"] * 2]


def test_spans_come_back_in_the_charts_clock():
    d = pd.Series(pd.date_range("2025-07-10", periods=24, freq="h"))   # MT5 server time; WIB = + 4 h in July
    wib = times_to_wib(d, TZ_MT5)
    got = event_spans(d, wib, pd.to_datetime(["2025-07-10 10:30"]), 1, pd.Timedelta(hours=1))
    assert got == [["2025-07-10 05:00:00", "2025-07-10 07:00:00"]]
