import pandas as pd

from shared import market_holidays as mh
from shared.market_holidays import load_ihsg_holidays
from shared.swing_detector import tag_bars


def test_save_and_load(tmp_path):
    path = tmp_path / "h.csv"
    mh.save_ihsg_holidays(["2027-01-01", "2026-12-25", "2027-01-01"], path)
    assert load_ihsg_holidays(path) == ["2026-12-25", "2027-01-01"]
    mh.save_ihsg_holidays([], path)
    assert load_ihsg_holidays(path) == [] and [p.name for p in tmp_path.iterdir()] == ["h.csv"]


def test_parse_dates():
    text = "01-01-2027\n- 17-08-2026, 5/3/2026;17-08-2026\n• 25.12.2026\n02-01-2027 31-02-2026 2026-12-25 1-1-27 abc"
    good, weekend, bad = mh.parse_dates(text)
    assert good == ["2026-03-05", "2026-08-17", "2026-12-25", "2027-01-01"]     # day first
    assert weekend == ["02-01-2027"] and bad == ["31-02-2026", "2026-12-25", "1-1-27", "abc"]
    assert mh.parse_dates(" \n ") == ([], [], [])


def test_trading_bars_drops_holidays_and_finds_swings_again():
    d = pd.DataFrame({"Date": pd.date_range("2026-08-10", periods=10, freq="D"), "Volume": 1.0})
    for c in ("Open", "High", "Low", "Close"):
        d[c] = [5.0, 6, 7, 8, 9, 8, 7, 9.5, 6, 5]
    t = tag_bars(d)
    out = mh.trading_bars(t, ["2026-08-17"])                 # the bar with the 9.5 spike
    assert len(out) == 9 and out["Tag"].tolist() == tag_bars(d.drop(index=7).reset_index(drop=True))["Tag"].tolist()
    assert mh.trading_bars(t, ["2026-01-01"]) is t and mh.trading_bars(t, []) is t
    hours = d.assign(Date=pd.date_range("2026-08-14 20:00", periods=10, freq="12h"))
    assert set(mh.trading_bars(tag_bars(hours), ["2026-08-17"])["Date"].dt.day) == {14, 15, 16, 18, 19}


def test_only_indonesian_files():
    assert [mh.is_idx_file(s) for s in ("BBCA", "^JKSE", "IDX_AMMN, 1D", "XAUUSD", "^DJI")] == [True] * 3 + [False] * 2


def test_sorted_unique_and_weekdays_only(tmp_path):
    path = tmp_path / "h.csv"
    path.write_text("Date\n2026-12-25\n2026-01-01\n2026-12-25\n2026-11-28\n", encoding="utf-8")   # 28-11-26 is a Saturday
    assert load_ihsg_holidays(path) == ["2026-01-01", "2026-12-25"]


def test_missing_file(tmp_path):
    assert load_ihsg_holidays(tmp_path / "none.csv") == []


def test_weekend_trading_read_from_dates():
    from shared.market_holidays import trades_on_weekends
    every_day = pd.Series(pd.date_range("2026-01-01", periods=400))
    weekdays = pd.Series(pd.bdate_range("2026-01-01", periods=400))
    with_sundays = pd.Series(sorted(set(weekdays) | set(pd.date_range("2026-01-04", periods=60, freq="W-SUN"))))
    assert trades_on_weekends(every_day) is True          # crypto: no holidays
    assert trades_on_weekends(weekdays) is False          # weekends closed
    assert trades_on_weekends(with_sundays) is False      # a Sunday session only, about 1 bar in 6
    assert trades_on_weekends(pd.Series([], dtype="datetime64[ns]")) is False
