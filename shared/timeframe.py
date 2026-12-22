"""Chart timeframes D / W / M: merge the loaded candles into daily, weekly or monthly candles.

  * D (daily):   one candle per calendar date of the data (intraday data merged per day).
  * W (weekly):  one candle per week, Sunday to Saturday; the candle is dated on that Sunday.
  * M (monthly): one candle per calendar month, the 1st to the last day; dated on the 1st.

Open = first Open, High = highest High, Low = lowest Low, Close = last Close, Volume = sum.
A week or month that is still running gives a candle from the bars so far.
"""
from __future__ import annotations

import pandas as pd

TIMEFRAMES = {"D": "Daily", "W": "Weekly", "M": "Monthly"}


def period_start(dates: pd.Series, tf: str) -> pd.Series:
    """The date each bar's candle is dated on: its day, its week's Sunday or its month's 1st."""
    day = pd.to_datetime(dates).dt.normalize()
    if tf == "W":
        return day - pd.to_timedelta((day.dt.day_of_week + 1) % 7, unit="D")   # Mon=0 ... Sun=6 -> back to Sunday
    if tf == "M":
        return day - pd.to_timedelta(day.dt.day - 1, unit="D")
    return day


def resample_ohlc(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Candles of `df` (Date, Open, High, Low, Close, Volume) merged into timeframe tf (D, W or M)."""
    if tf not in TIMEFRAMES:
        raise ValueError(f"timeframe tidak dikenal: {tf}")
    data = df.sort_values("Date")
    key = period_start(data["Date"], tf)
    vol = data["Volume"] if "Volume" in data.columns else pd.Series(0.0, index=data.index)
    g = data.assign(_k=key.to_numpy(), Volume=vol).groupby("_k", sort=True)
    out = pd.DataFrame({"Date": g["Date"].first().index, "Open": g["Open"].first().to_numpy(),
                        "High": g["High"].max().to_numpy(), "Low": g["Low"].min().to_numpy(),
                        "Close": g["Close"].last().to_numpy(), "Volume": g["Volume"].sum().to_numpy()})
    return out.reset_index(drop=True)


def future_period_dates(last: pd.Timestamp, end: pd.Timestamp, tf: str) -> list[pd.Timestamp]:
    """Empty future candles after `last` up to `end`: every Sunday (W) or every 1st (M)."""
    if tf == "W":
        return list(pd.date_range(last + pd.Timedelta(days=7), end, freq="W-SUN"))
    if tf == "M":
        return list(pd.date_range(last + pd.DateOffset(months=1), end, freq="MS"))
    raise ValueError(tf)
