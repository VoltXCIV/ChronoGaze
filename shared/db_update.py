"""Database auto update: bring every price file recorded in Tag DB.xlsx up to date.

The files are the ones in the "file_name" column of the "IDX Tag" and "Other Tag" sheets
(shared.tag_db.load_db_files), stored in data/. Each existing file is updated with the
same rule as the chart's Load (shared.price_update: the last bars are replaced by the source's,
newer bars are appended, older rows are never touched). A listed file that does not
exist yet is downloaded in full. Prices come from TradingView (shared.tv_data); Yahoo is only asked
for a symbol that has no TradingView match.

Schedule: every day at 12:10 and 16:10 WIB, while ChronoGaze is running; after the 16:10
slot the trend of every file is written into Tag DB (shared.trend_update)
(start_scheduler(), started once by app.py). The same thread collects intraday candles at 16:40
(shared.intraday_collect). A slot missed because the app was down is
still run when the app comes back within SLOT_GRACE of it.

Run once by hand from the project folder:
    .venv\\Scripts\\python -m shared.db_update
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from shared.activity_log import STATE_DIR, now_wib
from shared.config import DATA_DIR
from shared.price_update import UpdateResult, fetch_daily, update_price_file, write_price_file
from shared.tv_data import fetch_tv, fetch_tv_many, is_tv_symbol

SCHEDULE = ("12:10", "16:10")          # WIB, every day (crypto trades on weekends too)
SLOT_GRACE = timedelta(hours=3)        # a slot is still run this long after its time
BATCH = 80                             # symbols per Yahoo request
RECENT_DAYS = 30                       # batch-fetched window; staler files are fetched one by one
STATUS_PATH = STATE_DIR / "db_update_status.json"
LOCK_PATH = STATE_DIR / "db_update.lock"
LOCK_STALE = timedelta(hours=3)

_running = threading.Lock()
_progress: dict = {}


# ---------------------------------------------------------------- status
def read_status(path: Path = STATUS_PATH) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_status(status: dict, path: Path = STATUS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def progress() -> dict:
    """{"running": bool, "done": n, "total": n, "current": "BBCA.csv", "trigger": ...} of this process."""
    return dict(_progress, running=_running.locked())


# ---------------------------------------------------------------- lock across processes
def _pid_alive(pid: int) -> bool:
    """Whether a process with this id is running (on Windows without sending it any signal)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259           # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lock_is_stale(path: Path) -> bool:
    """Left behind by a run that crashed or was killed: too old, or its process is gone."""
    if datetime.now() - datetime.fromtimestamp(path.stat().st_mtime) > LOCK_STALE:
        return True
    try:
        pid = int(path.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return False
    return pid != os.getpid() and not _pid_alive(pid)


def _take_file_lock(path: Path = LOCK_PATH) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.exists() and _lock_is_stale(path):
            path.unlink()        # left behind by a crashed or killed run
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return True


# ---------------------------------------------------------------- fetching
def _one(raw: pd.DataFrame) -> pd.DataFrame:
    """One symbol's yf.download columns -> the shape fetch_yahoo returns."""
    df = raw.reset_index().rename(columns={"Adj Close": "AdjClose"})
    df = df.rename(columns={df.columns[0]: "Date"})
    if df.empty or "Close" not in df.columns:
        return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close", "AdjClose", "Volume"])
    df["Date"] = pd.to_datetime(df["Date"]).dt.tz_localize(None).dt.normalize()
    if "AdjClose" not in df.columns:
        df["AdjClose"] = df["Close"]
    if "Volume" not in df.columns:
        df["Volume"] = 0
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    return df.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)


def fetch_recent(symbols: list[str], start: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """Daily raw bars + Adj Close from `start` for many symbols, BATCH per request."""
    import yfinance as yf

    out: dict[str, pd.DataFrame] = {}
    for k in range(0, len(symbols), BATCH):
        part = symbols[k:k + BATCH]
        try:
            raw = yf.download(part, start=start.strftime("%Y-%m-%d"), interval="1d", auto_adjust=False,
                              group_by="ticker", progress=False, threads=True)
        except Exception:
            continue                      # these symbols fall back to one request each
        if raw is None or raw.empty:
            continue
        have = set(raw.columns.get_level_values(0)) if isinstance(raw.columns, pd.MultiIndex) else set()
        for sym in part:
            if sym in have:
                df = _one(raw[sym])
                if not df.empty:
                    out[sym] = df
    return out


def fetch_recent_all(symbols: list[str], start: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """Daily bars from `start` for many symbols, each from its own source."""
    tv = [s for s in symbols if is_tv_symbol(s)]
    rest = [s for s in symbols if not is_tv_symbol(s)]
    out = fetch_tv_many(tv, start) if tv else {}
    if rest:
        out.update(fetch_recent(rest, start))
    return out


# ---------------------------------------------------------------- update
def update_database(entries: list[dict] | None = None, data_dir: Path = DATA_DIR, trigger: str = "manual",
                    log: Callable[[str], None] = lambda m: None,
                    fetch_many: Callable = fetch_recent_all, fetch_single: Callable = fetch_daily,
                    download_new: Callable | None = None, status_path: Path = STATUS_PATH,
                    lock_path: Path = LOCK_PATH) -> dict:
    """Update every file in `entries` (default: Tag DB.xlsx). Returns the run summary, also saved
    to STATUS_PATH. Raises RuntimeError when another update is already running."""
    if not _running.acquire(blocking=False):
        raise RuntimeError("a database update is already running")
    try:
        if not _take_file_lock(lock_path):
            raise RuntimeError("a database update is already running in another process")
        try:
            return _run(entries, Path(data_dir), trigger, log, fetch_many, fetch_single, download_new, status_path)
        finally:
            lock_path.unlink(missing_ok=True)
    finally:
        _running.release()
        _progress.clear()


def _run(entries, data_dir, trigger, log, fetch_many, fetch_single, download_new, status_path) -> dict:
    if entries is None:
        from shared.tag_db import load_db_files
        entries = load_db_files()
    started = now_wib()
    _progress.update(trigger=trigger, started=f"{started:%Y-%m-%d %H:%M:%S}", done=0, total=len(entries), current="")
    today = pd.Timestamp(started.date())
    start = today - pd.Timedelta(days=RECENT_DAYS)
    existing = [e for e in entries if (data_dir / e["file"]).exists()]
    log(f"{len(entries)} files in Tag DB · {len(existing)} are in {data_dir.name}/ · "
        f"{len(entries) - len(existing)} are not there yet")
    log("getting the newest bars from TradingView…")
    recent = fetch_many(sorted({e["symbol"] for e in existing}), start) if existing else {}

    def fetch(sym: str, since: pd.Timestamp) -> pd.DataFrame:
        if since >= start and sym in recent:
            df = recent[sym]
            return df[df["Date"] >= since].reset_index(drop=True)
        return fetch_single(sym, since)

    results = []
    for i, e in enumerate(entries, 1):
        _progress.update(done=i - 1, current=e["file"])
        path = data_dir / e["file"]
        if path.exists():
            res = update_price_file(path, fetch=fetch, symbol=e["symbol"],
                                    fetch_full=fetch_tv if fetch_single is fetch_daily else None)
        else:
            res = _download(e, data_dir, download_new)
        results.append({"file": e["file"], "symbol": e["symbol"], "status": res.status,
                        "message": res.message, "last": res.last_after, "added": res.added,
                        "warnings": res.warnings})
        if res.status in ("error", "skipped") or res.warnings:
            log(f"{e['file']}: {res.status} · {res.message} {' '.join(res.warnings)}".strip())
    _progress.update(done=len(entries), current="")
    counts = {k: sum(r["status"] == k for r in results) for k in ("updated", "up_to_date", "downloaded",
                                                                   "skipped", "error")}
    status = read_status(status_path)
    finished = now_wib()
    status.update(last_run={"trigger": trigger, "started": f"{started:%Y-%m-%d %H:%M:%S}",
                            "finished": f"{finished:%Y-%m-%d %H:%M:%S}",
                            "seconds": round((finished - started).total_seconds()), "counts": counts,
                            "results": results})
    _write_status(status, status_path)
    log("done · " + ", ".join(f"{k} {v}" for k, v in counts.items() if v))
    return status["last_run"]


def daily_part(df: pd.DataFrame) -> pd.DataFrame:
    """Without the monthly or yearly points some TradingView series start with: the first bar kept is
    the first one followed by ten bars within 100 days. Later gaps (a suspension) are left alone."""
    span = (df["Date"].shift(-10) - df["Date"]).dt.days
    daily = span[span <= 100]
    return df if daily.empty else df.loc[daily.index[0]:].reset_index(drop=True)


def save_tv_history(symbol: str, path: Path) -> Path:
    """The whole TradingView history of `symbol` as a price file (Date, Open, High, Low, Close, Volume)."""
    df = daily_part(fetch_tv(symbol))
    if df.empty:
        raise RuntimeError(f"TradingView returned no data for {symbol}")
    write_price_file(path, df)
    return path


def _download(e: dict, data_dir: Path, download_new: Callable | None) -> UpdateResult:
    """Full history for a file Tag DB lists but data/ lacks, saved under the listed name."""
    try:
        if download_new is not None:
            path = download_new(e["symbol"], data_dir)
        elif is_tv_symbol(e["symbol"]):
            path = save_tv_history(e["symbol"], data_dir / e["file"])
        else:
            from shared.ohlc_downloader import download_symbol
            path = Path(download_symbol(e["symbol"], data_dir, log=lambda m: None).path)
        if path.name != e["file"]:
            os.replace(path, data_dir / e["file"])
        df = pd.read_csv(data_dir / e["file"], usecols=[0])
        return UpdateResult("downloaded", e["symbol"], f"full download, {len(df)} bars",
                            last_after=str(df.iloc[-1, 0])[:10] if len(df) else None, added=len(df))
    except Exception as exc:
        return UpdateResult("error", e["symbol"], f"download failed: {exc}")


# ---------------------------------------------------------------- schedule
def due_slot(now: datetime, last_slot: str | None, schedule=SCHEDULE,
             grace: timedelta = SLOT_GRACE) -> str | None:
    """The latest slot ("YYYY-MM-DD HH:MM") that is due at `now` (WIB) and not run yet, or None."""
    due = None
    for day in (now.date() - timedelta(days=1), now.date()):
        for t in schedule:
            h, m = map(int, t.split(":"))
            slot = datetime(day.year, day.month, day.day, h, m)
            if slot <= now < slot + grace:
                due = f"{slot:%Y-%m-%d %H:%M}"
    if due and (last_slot is None or due > last_slot):
        return due
    return None


def next_slot(now: datetime, schedule=SCHEDULE) -> datetime:
    for day in (now.date(), now.date() + timedelta(days=1)):
        for t in sorted(schedule):
            h, m = map(int, t.split(":"))
            slot = datetime(day.year, day.month, day.day, h, m)
            if slot > now:
                return slot
    raise AssertionError("unreachable")


def _record_error(exc: Exception, key: str = "last_error") -> None:
    status = read_status()
    status[key] = f"{now_wib():%Y-%m-%d %H:%M:%S} {exc}"
    _write_status(status)


def run_pending_trends(now: datetime | None = None, run: Callable | None = None) -> None:
    """Run the trend update the schedule asked for (status "trend_pending"), at most once every
    RETRY_MINUTES; it stays pending while Tag DB.xlsx cannot be saved (open in Excel)."""
    from shared import trend_update
    now = now or now_wib()
    status = read_status()
    pending, tried = status.get("trend_pending"), status.get("trend_tried")
    if not pending or (tried and now - datetime.fromisoformat(tried) < timedelta(minutes=trend_update.RETRY_MINUTES)):
        return
    status["trend_tried"] = f"{now:%Y-%m-%dT%H:%M:%S}"
    _write_status(status)
    run_trends(f"schedule {pending[-5:]} WIB", run)    # on failure it stays pending: tried again later


def run_trends(trigger: str, run: Callable | None = None) -> bool:
    """Run the trend update now and record the outcome in the status file: "trend_last_run" (and
    nothing pending) on success, "trend_error" on failure (Tag DB open in Excel, ...)."""
    from shared import trend_update
    try:
        summary = (run or trend_update.update_trends)(trigger=trigger)
    except Exception as exc:
        _record_error(exc, "trend_error")
        return False
    status = read_status()
    status.update(trend_last_run=summary)
    for k in ("trend_pending", "trend_tried", "trend_error"):
        status.pop(k, None)
    _write_status(status)
    return True


def _scheduler_loop(interval: float) -> None:
    from shared import intraday_collect, trend_update
    while True:
        try:
            slot = due_slot(now_wib(), read_status().get("last_slot"))
            if slot and not _running.locked():
                status = read_status()
                status["last_slot"] = slot           # marked first, so a failing run is not retried in a loop
                if slot[-5:] == trend_update.SCHEDULE:
                    status["trend_pending"] = slot   # trends after this slot's prices (even if the update fails)
                    status.pop("trend_tried", None)
                _write_status(status)
                try:
                    update_database(trigger=f"schedule {slot[-5:]} WIB")
                except Exception as exc:
                    _record_error(exc)
            if not _running.locked():
                run_pending_trends()
                intraday_collect.run_due()       # daily 16:40 WIB
        except Exception as exc:                     # keep the scheduler alive; the error is in the status
            _record_error(exc)
        time.sleep(interval)


_scheduler: threading.Thread | None = None


def lock_held(path: Path = LOCK_PATH) -> bool:
    """An update is running in another process (its lock file is there and not stale)."""
    return path.exists() and not _lock_is_stale(path)


def start_scheduler(interval: float = 30.0) -> threading.Thread | None:
    """Start the daily schedule in a background thread (once per process). Set the environment
    variable CHRONOGAZE_NO_SCHEDULER=1 for test runs of the app, which must not update anything."""
    global _scheduler
    if os.environ.get("CHRONOGAZE_NO_SCHEDULER"):
        return None
    if _scheduler is None or not _scheduler.is_alive():
        _scheduler = threading.Thread(target=_scheduler_loop, args=(interval,), daemon=True, name="db-update")
        _scheduler.start()
    return _scheduler


if __name__ == "__main__":
    summary = update_database(trigger="manual (terminal)", log=print)
    for r in summary["results"]:
        if r["status"] == "error":
            print(" -", r["file"], r["message"])
