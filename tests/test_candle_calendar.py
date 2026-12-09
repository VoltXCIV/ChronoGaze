import numpy as np
import pandas as pd
import pytest

from shared.candle_calendar import (MAX_RATIO, future_candles, is_intraday, timeframe_label,
                                    timeline)


def idx_sessions(start: str, days: int) -> pd.DatetimeIndex:
    """30-minute candles like BEI: 09:00-11:30 and 13:30-15:30, Friday afternoon from 14:00."""
    out = []
    for day in pd.bdate_range(start, periods=days):
        afternoon = "14:00" if day.day_of_week == 4 else "13:30"
        out += list(pd.date_range(day + pd.Timedelta("09:00:00"), day + pd.Timedelta("11:30:00"), freq="30min"))
        out += list(pd.date_range(day + pd.Timedelta(afternoon + ":00"), day + pd.Timedelta("15:30:00"), freq="30min"))
    return pd.DatetimeIndex(out)


def test_daily_weekdays_skip_weekends_and_holidays():
    dates = pd.bdate_range("2026-10-01", "2026-12-04")                     # ends on a Friday
    fut = future_candles(dates, 16, holidays=["2026-12-24", "2026-12-25"])
    assert fut[0] == pd.Timestamp("2026-12-07")                            # Monday
    assert not (fut.day_of_week >= 5).any()
    assert pd.Timestamp("2026-12-24") not in fut and pd.Timestamp("2026-12-25") not in fut
    assert fut[-1] == pd.Timestamp("2026-12-30")


def test_daily_crypto_every_day():
    dates = pd.date_range("2026-10-01", "2026-12-04")
    fut = future_candles(dates, 3)
    assert list(fut) == list(pd.date_range("2026-12-05", periods=3))       # Saturday included


def test_intraday_sessions_follow_the_data():
    t = idx_sessions("2026-11-02", 25)
    t = t[t <= pd.Timestamp("2026-12-03 10:00")]                           # ends Thursday mid-morning
    fut = future_candles(t, 30)
    times = [x.strftime("%a %H:%M") for x in fut]
    assert times[:4] == ["Thu 10:30", "Thu 11:00", "Thu 11:30", "Thu 13:30"]
    friday = [x for x in times if x.startswith("Fri")]
    assert friday[6] == "Fri 14:00"                                        # Friday's longer lunch break
    assert not any(x.startswith(("Sat", "Sun")) for x in times)
    assert times[len(times) - times[::-1].index(friday[-1])] == "Mon 09:00"


def test_short_day_in_the_window_does_not_shrink_the_pattern():
    t = idx_sessions("2026-11-02", 25)
    half = (t.normalize() == pd.Timestamp("2026-11-26")) & (t.hour >= 12)   # a Thursday with no afternoon
    t = t[~half]
    t = t[t <= pd.Timestamp("2026-12-02 15:30")]                           # ends Wednesday's close
    fut = future_candles(t, 12)
    assert any(x.day_of_week == 3 and x.hour == 15 for x in fut)             # Thursday keeps its afternoon


def test_weekly_and_monthly_step():
    weekly = pd.date_range("2025-01-06", periods=60, freq="7D")
    assert future_candles(weekly, 2)[0] == weekly[-1] + pd.Timedelta(days=7)
    monthly = pd.date_range("2020-01-01", periods=60, freq="MS")
    assert list(future_candles(monthly, 2)) == [pd.Timestamp("2025-01-01"), pd.Timestamp("2025-02-01")]


@pytest.mark.parametrize("freq,label", [("5min", "5m"), ("15min", "15m"), ("1h", "1H"), ("4h", "4H"),
                                         ("1D", "1D"), ("7D", "1W")])
def test_timeframe_labels(freq, label):
    assert timeframe_label(pd.date_range("2026-01-05", periods=300, freq=freq)) == label


def test_intraday_flag():
    assert is_intraday(pd.date_range("2026-01-05", periods=10, freq="1h"))
    assert not is_intraday(pd.bdate_range("2026-01-05", periods=10))


def test_timeline_decodes_to_data_then_future():
    t = idx_sessions("2026-11-02", 25)
    tl = timeline(t, swing_bars=[len(t) - 40, len(t) - 10])
    minutes = tl["t0"] + np.cumsum(tl["d"])
    times = pd.to_datetime(minutes, unit="m")
    assert list(times[:len(t)]) == list(t)
    assert tl["last"] == len(t) - 1 and tl["intraday"] and tl["tf"] == "30m"
    # far enough for the oldest swing's longest projection
    assert len(times) - 1 - tl["last"] >= int(np.ceil(39 * MAX_RATIO))
    assert np.all(np.diff(minutes) > 0)


def test_timeline_cuts_long_data():
    t = pd.date_range("2025-01-01", periods=60000, freq="5min")
    # recent swings: the last 20,000 data candles are sent
    tl = timeline(t, swing_bars=[59000, 59900])
    assert pd.to_datetime(tl["t0"], unit="m") == t[40000]
    assert tl["last"] == 60000 - 1 - 40000
    # an older swing: the timeline starts 2,000 candles before it
    tl = timeline(t, swing_bars=[30000, 59900])
    assert pd.to_datetime(tl["t0"], unit="m") == t[28000]
