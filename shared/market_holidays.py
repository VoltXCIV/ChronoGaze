"""Market calendars: the BEI holidays, and whether a global market trades on weekends.

IHSG: the holidays in db/ihsg_holidays.csv, one date per row (column Date, YYYY-MM-DD), edited by the
administrator on the page "Libur Bursa". They are no candles in the future part of the chart and in the
Time Geometry projections, and trading_bars() leaves out the bars a price file holds on them (a flat bar
without volume, as some sources give). The price files themselves are never changed, so taking a date off
the list brings its bar back. The holidays apply to Indonesian tickers only.

Global: no holidays. Whether Saturdays and Sundays count is read from the data:
crypto trades every day, other global markets are closed on weekends.
"""
from __future__ import annotations

import os
import re
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Iterable

import pandas as pd

from shared.swing_detector import tag_bars

HOLIDAYS_PATH = Path(__file__).resolve().parent.parent / "db" / "ihsg_holidays.csv"

# A market that trades every day has about 2 weekend bars in every 7 (28.6%).
WEEKEND_RECENT_BARS = 250
WEEKEND_MIN_SHARE = 0.2


def load_ihsg_holidays(path: Path = HOLIDAYS_PATH) -> list[str]:
    """Sorted, unique holiday dates as YYYY-MM-DD; weekend dates are dropped."""
    if not path.exists():
        return []
    dates = pd.to_datetime(pd.read_csv(path)["Date"], format="%Y-%m-%d")
    dates = dates[dates.dt.day_of_week < 5]
    return sorted(set(dates.dt.strftime("%Y-%m-%d")))


def save_ihsg_holidays(dates: Iterable[str], path: Path = HOLIDAYS_PATH) -> None:
    """Replace the list (dates as YYYY-MM-DD)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text("\n".join(["Date", *sorted(set(dates))]) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def holidays_version(path: Path = HOLIDAYS_PATH) -> int:
    """Changes whenever the list is saved."""
    return path.stat().st_mtime_ns if path.exists() else 0


def parse_dates(text: str) -> tuple[list[str], list[str], list[str]]:
    """A typed or pasted list of DD-MM-YYYY dates (one per line, or separated by commas or spaces; "/" and
    "." also separate day, month and year) -> (dates as YYYY-MM-DD, entries on a weekend, unreadable entries)."""
    good, weekend, bad = set(), [], []
    for item in re.split(r"[\s,;]+", text):
        item = item.strip("\"'•*")
        if not item.strip("-–"):
            continue                       # blank, or the dash of a bulleted list
        m = re.fullmatch(r"-?(\d{1,2})([-/.])(\d{1,2})\2(\d{4})", item)
        try:
            day = pd.Timestamp(int(m[4]), int(m[3]), int(m[1])) if m and 1900 <= int(m[4]) <= 2100 else None
        except ValueError:                 # 31-02-2026
            day = None
        if day is None:
            bad.append(item)
        elif day.day_of_week >= 5:
            weekend.append(item)
        else:
            good.add(day.strftime("%Y-%m-%d"))
    return sorted(good), weekend, bad


def trading_bars(tagged: pd.DataFrame, holidays: Iterable[str] | None = None) -> pd.DataFrame:
    """`tagged` (output of tag_bars; daily or intraday) without its bars on BEI holidays and with the swings
    of the bars left; the same object when there is nothing to drop. For Indonesian tickers only."""
    closed = pd.to_datetime(list(load_ihsg_holidays() if holidays is None else holidays))
    drop = tagged["Date"].dt.normalize().isin(closed)
    if not drop.any() or drop.all():
        return tagged
    return tag_bars(tagged[~drop].drop(columns="Tag", errors="ignore").reset_index(drop=True))


@lru_cache(maxsize=2)
def _tag_db_symbols(mtime: float) -> dict[str, str]:
    from shared.tag_db import load_db_files
    try:
        return {Path(e["file"]).stem: e["symbol"] for e in load_db_files()}
    except Exception:
        return {}


def is_idx_file(stem: str) -> bool:
    """Whether a price file ("BBCA", "^JKSE", "IDX_AMMN, 1D") holds an Indonesian ticker: by its symbol in
    Tag DB, else by its name."""
    from shared.tag_db import TAG_DB_PATH
    symbol = _tag_db_symbols(TAG_DB_PATH.stat().st_mtime if TAG_DB_PATH.exists() else 0.0).get(stem)
    if symbol:
        return symbol.upper().startswith("IDX:") or symbol.upper().endswith(".JK")
    return bool(re.fullmatch(r"[A-Z]{4}|IDX_.+", stem))


def trades_on_weekends(dates: pd.Series, recent: int = WEEKEND_RECENT_BARS,
                       min_share: float = WEEKEND_MIN_SHARE) -> bool:
    """True when the data trades on Saturdays and Sundays, like crypto.

    Judged on the last `recent` bars: at least `min_share` of them fall on a
    weekend. A Monday-Friday market has none; a feed with only a Sunday session
    has about 1 in 6, which stays below the default share.
    """
    days = pd.to_datetime(pd.Series(dates)).iloc[-recent:].dt.day_of_week
    return bool(len(days)) and float((days >= 5).mean()) >= min_share
