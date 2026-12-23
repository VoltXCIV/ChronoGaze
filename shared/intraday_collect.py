"""Daily collection of intraday candles, so their history grows past what TradingView gives.

Without a login TradingView only serves the newest ~5,000-6,000 candles of a timeframe, whatever is asked.
Once a day (SLOT, WIB) the tickers and timeframes chosen on the admin page (db/intraday_list.json) are fetched
and joined to db/intraday/ (shared.intraday). The slot is run by the database scheduler (shared.db_update);
missed while ChronoGaze was off, it runs as soon as ChronoGaze is on again.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from shared.activity_log import now_wib
from shared.config import PROJECT_ROOT
from shared.intraday import INTRADAY, load_intraday

SLOT = "16:40"                       # after the BEI close and its 10-minute delay
CATCH_UP = timedelta(hours=24)       # the latest slot is always caught up
DEFAULT = {"files": ["XAUUSD.csv", "^JKSE.csv", "BBCA.csv", "BBRI.csv", "BMRI.csv", "TLKM.csv", "ASII.csv"],
           "timeframes": ["5", "15", "60"]}
LIST_PATH = PROJECT_ROOT / "db" / "intraday_list.json"
STATUS_PATH = PROJECT_ROOT / "db" / "intraday_status.json"
LOCK_PATH = PROJECT_ROOT / "db" / "intraday.lock"

_running = threading.Lock()
_progress: dict = {}


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_list(path: Path = LIST_PATH) -> dict:
    """{"files": ["BBCA.csv", ...], "timeframes": ["5", ...]}; DEFAULT until one is saved."""
    saved = _read(path)
    return {"files": [str(f) for f in saved.get("files", DEFAULT["files"])],
            "timeframes": [t for t in saved.get("timeframes", DEFAULT["timeframes"]) if t in INTRADAY]}


def save_list(files: list[str], timeframes: list[str], path: Path = LIST_PATH) -> None:
    _write(path, {"files": list(files), "timeframes": [t for t in INTRADAY if t in timeframes]})


def read_status(path: Path = STATUS_PATH) -> dict:
    """{"last_slot": "2026-12-23 16:40", "last_run": {...}, "last_error": "..."}"""
    return _read(path)


def progress() -> dict:
    return dict(_progress, running=_running.locked())


def collect(trigger: str, symbols: dict[str, str] | None = None, load: Callable = load_intraday,
            list_path: Path = LIST_PATH, status_path: Path = STATUS_PATH, lock_path: Path = LOCK_PATH) -> dict:
    """Fetch and store every chosen ticker x timeframe; one failing never stops the others. `symbols` maps
    a price file to its TradingView symbol (default: Tag DB). Raises RuntimeError when already running."""
    from shared.db_update import _take_file_lock
    if not _running.acquire(blocking=False):
        raise RuntimeError("the intraday collection is already running")
    try:
        if not _take_file_lock(lock_path):
            raise RuntimeError("the intraday collection is already running in another process")
        try:
            if symbols is None:
                from shared.tag_db import load_db_files
                symbols = {e["file"]: e["symbol"] for e in load_db_files()}
            chosen, started = read_list(list_path), now_wib()
            jobs = [(f, tf) for f in chosen["files"] for tf in chosen["timeframes"]]
            results = []
            for i, (file, tf) in enumerate(jobs):
                _progress.update(done=i, total=len(jobs), current=f"{Path(file).stem} {INTRADAY[tf]}", trigger=trigger)
                row = {"file": file, "tf": tf, "ok": False, "bars": 0, "first": "", "last": "", "message": ""}
                try:
                    if file not in symbols:
                        raise RuntimeError("not in Tag DB")
                    got = load(symbols[file], tf)
                    row.update(ok=not got.stale, bars=got.total or len(got.df), last=str(got.df["Date"].iloc[-1]),
                               first=str(got.first or got.df["Date"].iloc[0]), message=got.stale or got.symbol)
                except Exception as exc:
                    row["message"] = str(exc) or type(exc).__name__
                results.append(row)
            finished = now_wib()
            run = {"trigger": trigger, "finished": f"{finished:%Y-%m-%d %H:%M:%S}",
                   "seconds": round((finished - started).total_seconds()), "results": results}
            status = read_status(status_path)
            status["last_run"] = run
            status.pop("last_error", None)
            _write(status_path, status)
            return run
        finally:
            lock_path.unlink(missing_ok=True)
    finally:
        _running.release()
        _progress.clear()


def run_due(now: datetime | None = None, run: Callable[[str], dict] = collect, status_path: Path = STATUS_PATH) -> bool:
    """Run the daily slot when it is due; marked first, so a failing run waits for the next day."""
    from shared.db_update import due_slot
    status = read_status(status_path)
    slot = due_slot(now or now_wib(), status.get("last_slot"), (SLOT,), CATCH_UP)
    if not slot or _running.locked():
        return False
    _write(status_path, {**status, "last_slot": slot})
    try:
        run(f"schedule {SLOT} WIB")
    except Exception as exc:
        _write(status_path, {**read_status(status_path), "last_error": f"{now_wib():%Y-%m-%d %H:%M} {exc}"})
    return True


if __name__ == "__main__":
    for r in collect("manual (terminal)")["results"]:
        print("OK " if r["ok"] else "-- ", r["file"], INTRADAY[r["tf"]], r["bars"], r["first"], r["last"], r["message"])
