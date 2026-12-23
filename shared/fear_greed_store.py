"""The calculated Fear & Greed Index, kept so nobody waits for it twice.

Calculating reads every stock file (about 8 seconds). The Fear & Greed page waits for that; the ticker chart must not, so it
takes the last saved values (cache/fear_greed.csv) and, when prices are newer, has them calculated in the background.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import pandas as pd

from shared import fear_greed as fg
from shared.config import PROJECT_ROOT
from shared.db_update import STATUS_PATH
from shared.market_holidays import holidays_version, load_ihsg_holidays
from shared.tag_db import TAG_DB_PATH, load_idx_tags

SAVED = PROJECT_ROOT / "cache" / "fear_greed.csv"
_lock = threading.Lock()                       # one calculation at a time, for all users together
_known: dict = {"version": None, "result": None}
_failed: dict = {"version": None}              # a version the background could not calculate is not tried again


def data_version(data_dir: Path) -> tuple:
    """Changes with the last price of IHSG, gold or the rupiah, with a finished database update and with the holidays.
    Not with a single stock: opening a ticker rewrites its file."""
    def last_line(name: str) -> bytes:
        try:
            with open(data_dir / f"{name}.csv", "rb") as f:
                f.seek(max(0, f.seek(0, os.SEEK_END) - 300))
                return f.read().strip().rsplit(b"\n", 1)[-1]
        except OSError:
            return b""
    updated = STATUS_PATH.stat().st_mtime_ns if STATUS_PATH.exists() else 0
    return str(data_dir), *(last_line(n) for n in (fg.INDEX, fg.GOLD, fg.RUPIAH)), updated, holidays_version()


def result(data_dir: Path) -> tuple[pd.DataFrame, list[dict], int]:
    """(one row per day, what followed each zone, stocks with a price on the last day that has an index value).
    Calculated now when the prices changed."""
    with _lock:
        version = data_version(data_dir)
        if _known["version"] != version:
            codes = [s["code"] for s in load_idx_tags()] if TAG_DB_PATH.exists() else []
            market = fg.load_market(data_dir, codes, load_ihsg_holidays())
            days = fg.compute(market)
            last = days["index"].last_valid_index()
            stocks = int(market["close"].loc[last].notna().sum()) if last is not None else 0
            _known.update(version=version, result=(days, fg.after_zones(days), stocks))
            _save(days["index"].dropna())
        return _known["result"]


def _save(index: pd.Series) -> None:
    try:
        SAVED.parent.mkdir(parents=True, exist_ok=True)
        tmp = SAVED.with_suffix(".tmp")
        index.rename("index").rename_axis("Date").to_csv(tmp, date_format="%Y-%m-%d", float_format="%.2f")
        os.replace(tmp, SAVED)
    except OSError:
        pass                                   # only a cache


def _refresh(data_dir: Path, version: tuple) -> None:
    try:
        result(data_dir)
    except Exception:
        _failed["version"] = version


def last_index(data_dir: Path) -> pd.Series | None:
    """The index per day as last calculated, at once; None when it never was."""
    version = data_version(data_dir)
    if version not in (_known["version"], _failed["version"]) and not _lock.locked() and os.environ.get("CHRONOGAZE_NO_SCHEDULER") != "1":
        threading.Thread(target=_refresh, args=(data_dir, version), name="fear-greed", daemon=True).start()
    if _known["result"] is not None:
        index = _known["result"][0]["index"].dropna()
        return index if len(index) else None
    try:
        saved = pd.read_csv(SAVED, parse_dates=["Date"]).set_index("Date")["index"]
        return saved if len(saved) else None
    except (OSError, ValueError, KeyError):
        return None
