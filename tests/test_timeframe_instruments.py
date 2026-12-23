import pandas as pd

from shared import instruments as ins
from shared.timeframe import future_period_dates, period_start, resample_ohlc


def _bars(dates, base=100.0):
    d = pd.to_datetime(dates)
    n = len(d)
    return pd.DataFrame({"Date": d, "Open": [base + i for i in range(n)], "High": [base + i + 5 for i in range(n)],
                         "Low": [base + i - 5 for i in range(n)], "Close": [base + i + 1 for i in range(n)],
                         "Volume": [10] * n})


def test_weekly_runs_sunday_to_saturday():
    # Sat 6 Dec | Sun 7 .. Sat 13 | Sun 14
    df = _bars(["2026-12-05", "2026-12-07", "2026-12-08", "2026-12-12", "2026-12-14"])
    w = resample_ohlc(df, "W")
    assert w["Date"].dt.strftime("%Y-%m-%d").tolist() == ["2026-11-29", "2026-12-06", "2026-12-13"]
    mid = w.iloc[1]
    assert (mid["Open"], mid["High"], mid["Low"], mid["Close"], mid["Volume"]) == (101, 108, 96, 104, 30)


def test_monthly_and_daily_from_intraday():
    df = _bars(["2026-11-30", "2026-12-01", "2026-12-31", "2027-01-01"])
    assert resample_ohlc(df, "M")["Date"].dt.strftime("%Y-%m-%d").tolist() == ["2026-11-01", "2026-12-01", "2027-01-01"]
    intra = _bars(["2026-12-08 09:00", "2026-12-08 15:00", "2026-12-09 09:00"])
    d = resample_ohlc(intra, "D")
    assert len(d) == 2 and d.iloc[0]["Close"] == 102 and d.iloc[0]["High"] == 106
    assert period_start(pd.Series(pd.to_datetime(["2026-12-13"])), "W").iloc[0] == pd.Timestamp("2026-12-13")
    assert [x.strftime("%m-%d") for x in future_period_dates(pd.Timestamp("2026-12-13"), pd.Timestamp("2027-01-01"), "W")] \
        == ["12-20", "12-27"]


def test_categories_weekends_and_pips():
    rows = [{"names": {"btc-usd"}, "category": "Crypto", "symbol": "BTC-USD", "pip": None},
            {"names": {"gc=f"}, "category": "Komoditas", "symbol": "GC=F", "pip": None},
            {"names": {"jpy=x"}, "category": "Forex", "symbol": "JPY=X", "pip": None},
            {"names": {"qqq"}, "category": "ETF", "symbol": "QQQ", "pip": 0.05}]
    f = lambda n: ins.find(n, rows)
    assert ins.trades_weekends("BTC-USD", f("BTC-USD")) and not ins.trades_weekends("GC=F", f("GC=F"))
    assert ins.pip_size("GC=F", f("GC=F"))[0] == 0.1 and ins.pip_size("JPY=X", f("JPY=X"))[0] == 0.01
    assert ins.pip_size("BTC-USD", f("BTC-USD"))[0] == 1.0
    assert ins.pip_size("QQQ", f("QQQ"))[0] == 0.05                                    # Tag DB override
    # not in Tag DB: by name
    assert ins.category_of("XAUUSDstd_ORB_M5_202507100335_202612091735") == ins.COMMODITY
    assert ins.pip_size("EURUSD_M15_2025") == (0.0001, "forex: 1 pip = 0,0001")
    assert ins.pip_size("XRP-USD", None, 0.5)[0] == 0.0001 and ins.trades_weekends("SOL-USD")
    assert ins.pip_size("^GSPC")[0] == 1.0
    weekend_data = pd.Series(pd.date_range("2026-01-01", periods=300, freq="D"))
    assert ins.trades_weekends("MYDATA", None, weekend_data)                        # unknown: follows the data


def test_future_candles_follow_market_days():
    from shared.candle_calendar import future_candles
    # data with a stray Saturday bar: a weekday market still gets Mon-Fri ahead
    dates = list(pd.bdate_range("2026-11-02", "2026-12-11")) + [pd.Timestamp("2026-12-12")]
    fut = future_candles(dates, 10, weekend=False)
    assert all(d.day_of_week < 5 for d in fut)
    # weekday-only data of a 7-day market (crypto) gets weekends ahead
    fut = future_candles(list(pd.bdate_range("2026-11-02", "2026-12-11")), 7, weekend=True)
    assert [d.day_of_week for d in fut] == [5, 6, 0, 1, 2, 3, 4]


def test_trading_days_follow_the_current_rule():
    every = pd.date_range("2025-01-01", "2026-12-12")
    mon_sat = every[every.day_of_week < 6]
    # Monday-Saturday until mid 2026, Monday-Friday since: projections use Monday-Friday
    switched = list(mon_sat[mon_sat < "2026-07-01"]) + list(pd.bdate_range("2026-07-01", "2026-12-12"))
    assert ins.recent_trading_days(switched) == frozenset(range(5))
    assert ins.trading_days("XYZ", None, mon_sat) == frozenset(range(6))          # opens on Saturday
    assert ins.days_label(range(6)) == "Monday–Saturday"
    assert ins.trading_days("BTC-USD", None, pd.bdate_range("2026-01-01", "2026-12-12")) == frozenset(range(7))
    assert ins.trading_days("XYZ", None, pd.bdate_range("2026-12-01", "2026-12-12")) == frozenset(range(5))  # short data
    assert ins.category_of("LINK") == ins.STOCK and ins.category_of("BTCUSD") == ins.CRYPTO
    from shared.candle_calendar import future_candles
    fut = future_candles(list(pd.bdate_range("2026-11-02", "2026-12-11")), 6, weekend=range(6))
    assert [d.day_of_week for d in fut] == [5, 0, 1, 2, 3, 4]
