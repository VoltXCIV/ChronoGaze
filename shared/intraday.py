"""Intraday candles for the chart's 1M / 5M / 15M / 1H / 4H buttons, from TradingView.

The price database (data/) stays daily. Intraday bars are asked when a timeframe is picked and kept in
db/intraday/<SYMBOL>_<minutes>.csv, so the history of a ticker that is opened regularly, or collected daily
(shared.intraday_collect), grows beyond the few weeks or months TradingView gives without a login. Times are WIB, like the astro event times.

US futures have no intraday data without a login: ALTERNATIVE names the spot / CFD series used instead.
"""
from __future__ import annotations

import re
import shutil
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pandas as pd

from shared.config import PROJECT_ROOT
from shared.csv_loader import load_ohlc_csv
from shared.tv_data import fetch_tv_intraday

INTRADAY_DIR = PROJECT_ROOT / "db" / "intraday"
INTRADAY = {"1": "1M", "5": "5M", "15": "15M", "60": "1H", "240": "4H"}      # TradingView minutes -> label
ALTERNATIVE = {
    "COMEX:GC1!": "OANDA:XAUUSD", "COMEX:SI1!": "OANDA:XAGUSD", "COMEX:HG1!": "OANDA:XCUUSD",
    "NYMEX:CL1!": "OANDA:WTICOUSD", "NYMEX:NG1!": "OANDA:NATGASUSD",
    "CBOT:ZC1!": "CAPITALCOM:CORN", "CBOT:ZW1!": "CAPITALCOM:WHEAT", "CBOT:ZS1!": "CAPITALCOM:SOYBEAN",
}
MAX_SHOWN = 50_000      # newest bars given to the chart
MIN_BARS = 30           # fewer is not a chart
MAX_GAP_PCT = 2.0       # stored and new prices further apart than this: a split, or another series
COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]
_lock = threading.Lock()


@dataclass
class Intraday:
    df: pd.DataFrame
    symbol: str          # the series the bars come from
    alternative: bool    # a spot / CFD series instead of the ticker's own
    stale: str = ""      # why the stored bars were not refreshed ("" = fresh)
    total: int = 0       # bars kept, also those before the MAX_SHOWN newest
    first: pd.Timestamp | None = None    # the oldest of them


def cache_path(symbol: str, minutes: str, folder: Path) -> Path:
    return folder / f"{re.sub(r'[^A-Za-z0-9!]+', '_', symbol)}_{minutes}.csv"


def merge_bars(old: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    """Stored bars + new ones; on the same time the new bar wins. After a split the stored prices are
    rescaled to the new ones; stored bars that do not match them at all are left out."""
    if old is None or old.empty:
        return new
    both = old.merge(new, on="Date", suffixes=("", "_n"))
    ratio = both["Close_n"] / both["Close"]
    if len(both) and abs(ratio.median() - 1) * 100 > MAX_GAP_PCT:
        k = ratio.median()
        if (ratio.quantile(0.95) - ratio.quantile(0.05)) / k * 100 > MAX_GAP_PCT:
            return new
        old = old.copy()
        price = ["Open", "High", "Low", "Close"]
        old[price] = (old[price] * k).round(6)
        old["Volume"] = (old["Volume"] / k).round(2)
    out = pd.concat([old, new], ignore_index=True)
    return out.drop_duplicates("Date", keep="last").sort_values("Date").reset_index(drop=True)


def load_intraday(symbol: str, minutes: str, fetch: Callable[[str, str], pd.DataFrame] = fetch_tv_intraday,
                  folder: Path = INTRADAY_DIR) -> Intraday:
    """The newest bars of `symbol` joined to the stored ones. Raises RuntimeError with a message for the
    user when TradingView has none and nothing is stored."""
    if minutes not in INTRADAY:
        raise ValueError(f"timeframe tidak dikenal: {minutes}")
    source = ALTERNATIVE.get(symbol, symbol)
    path = cache_path(source, minutes, folder)
    with _lock:
        old = load_ohlc_csv(path) if path.exists() else None
        stale = ""
        try:
            new = fetch(source, minutes)
        except Exception as exc:
            if old is None:
                raise RuntimeError(f"data {INTRADAY[minutes]} {source} tidak bisa diambil dari TradingView ({exc})") from exc
            new, stale = old, str(exc) or type(exc).__name__
        if len(new) == 0 and old is not None:
            new, stale = old, "TradingView tidak memberi data"
        if len(new) < MIN_BARS:
            raise RuntimeError(f"TradingView tidak punya data {INTRADAY[minutes]} untuk {source}")
        df = new if stale else merge_bars(old, new)
        if not stale:      # the last bar may still be running: it is shown, not stored
            folder.mkdir(parents=True, exist_ok=True)
            if old is not None and df["Date"].iloc[0] > old["Date"].iloc[0]:     # left out: keep a copy of them
                shutil.copy2(path, path.with_suffix(f".{pd.Timestamp.now():%Y%m%d%H%M%S}.bak"))
            tmp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
            df.iloc[:-1][COLUMNS].to_csv(tmp, index=False, date_format="%Y-%m-%d %H:%M:%S", lineterminator="\n")
            tmp.replace(path)
    return Intraday(df.tail(MAX_SHOWN).reset_index(drop=True), source, source != symbol, stale,
                    len(df), df["Date"].iloc[0])
