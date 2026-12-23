"""Daily trend update: read the current trend of every price file recorded in Tag DB.xlsx and
write it back into Tag DB, where the Calendar's hover bubble reads it.

For each row of the "IDX Tag" and "Other Tag" sheets that has a file_name, the price file in
data/ is read and its trend computed with shared.trend.stock_trend (Denoised Swing 3 candles,
the Dow rules of shared.trend). The result goes into these columns of the same row (added at
the right of the sheet when missing; every other cell, sheet and format is left as it is):

    trend            Uptrend / Downtrend / Sideways / Transition ("" = no data)
    trend_since      date the current state began (YYYY-MM-DD)
    trend_last_bar   date of the last price bar used
    trend_updated    when this update ran (YYYY-MM-DD HH:MM WIB)

Schedule: every day at 16:10 WIB, right after the price update of that slot (see
shared.db_update). When Tag DB.xlsx cannot be saved (open in Excel), the run is retried every
RETRY_MINUTES until it succeeds. A copy of the workbook is kept in db/backup/ once a day before
the first save.

Run once by hand from the project folder (close Tag DB.xlsx in Excel first):
    .venv\\Scripts\\python -m shared.trend_update
"""
from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Callable

import openpyxl
import pandas as pd

from shared.activity_log import STATE_DIR, now_wib
from shared.config import DATA_DIR
from shared.tag_db import IDX_SHEET, OTHER_SHEET, TAG_DB_PATH

SCHEDULE = "16:10"                 # WIB, after that slot's price update
RETRY_MINUTES = 10
TREND_COLS = ["trend", "trend_since", "trend_last_bar", "trend_updated"]
BACKUP_DIR = STATE_DIR / "backup"
SHEETS = (IDX_SHEET, OTHER_SHEET)
CODE_HEADERS = {IDX_SHEET: ("kode_emiten", "kode", "ticker", "code"), OTHER_SHEET: ("ticker",)}

_running = threading.Lock()
_progress: dict = {}


def progress() -> dict:
    return {"running": _running.locked(), **_progress}


def _header(ws) -> list[str]:
    return [str(c.value or "").strip() for c in ws[1]]


def _find(head: list[str], *names: str) -> int | None:
    """0-based index of the first header equal to (then containing) one of `names`."""
    low = [h.lower() for h in head]
    for n in names:
        if n in low:
            return low.index(n)
    for n in names:
        for i, h in enumerate(low):
            if n in h:
                return i
    return None


def trend_of(path: Path) -> dict:
    """{"trend", "since", "last"} of one price file ("" values when it is missing or unreadable)."""
    from shared.csv_loader import load_ohlc_csv
    from shared.market_holidays import is_idx_file, trading_bars
    from shared.trend import stock_trend
    try:
        df = load_ohlc_csv(path)
        t = stock_trend(trading_bars(df) if is_idx_file(Path(path).stem) else df)
        return {"trend": t["trend"], "since": t["since"], "last": t["last"]}
    except Exception:
        return {"trend": "", "since": "", "last": ""}


def update_trends(path: Path = TAG_DB_PATH, data_dir: Path = DATA_DIR, trigger: str = "manual",
                  compute: Callable[[Path], dict] = trend_of, backup: bool = True,
                  log: Callable[[str], None] = lambda m: None, only: set[str] | None = None,
                  on_progress: Callable[[int, int, str], None] | None = None) -> dict:
    """Compute and write the trend of every file in Tag DB (or only the file names in `only`; the
    other rows keep what they hold). `on_progress(done, total, file)` is called per file. Returns a summary
    {"trigger", "finished", "rows", "counts": {trend: n}, "missing"}. Raises PermissionError when
    the workbook cannot be saved and RuntimeError when another trend update is running."""
    if not _running.acquire(blocking=False):
        raise RuntimeError("a trend update is already running")
    try:
        started = now_wib()
        wb = openpyxl.load_workbook(path)
        jobs = []                                            # (sheet, row, file)
        for name in SHEETS:
            if name not in wb.sheetnames:
                continue
            ws = wb[name]
            fcol = _find(_header(ws), "file_name", "file")
            if fcol is None:
                continue
            for r in range(2, ws.max_row + 1):
                f = str(ws.cell(r, fcol + 1).value or "").strip()
                if f and (only is None or f in only):
                    jobs.append((name, r, f))
        _progress.update(trigger=trigger, started=f"{started:%Y-%m-%d %H:%M:%S}", done=0, total=len(jobs))
        stamp = f"{started:%Y-%m-%d %H:%M}"
        results: dict[str, dict] = {}
        counts: dict[str, int] = {}
        missing = 0
        for i, (name, r, f) in enumerate(jobs, 1):
            _progress.update(done=i - 1, current=f)
            if on_progress:
                on_progress(i - 1, len(jobs), f)
            if f not in results:
                p = Path(data_dir) / f
                results[f] = compute(p) if p.exists() else {"trend": "", "since": "", "last": ""}
                missing += not p.exists()
            t = results[f]["trend"] or "(empty)"
            counts[t] = counts.get(t, 0) + 1
        for name in SHEETS:
            if name not in wb.sheetnames:
                continue
            ws = wb[name]
            head = _header(ws)
            cols = {}
            for c in TREND_COLS:                             # add the trend columns when missing
                i = _find([h if h.lower() == c else "" for h in head], c)
                if i is None:
                    head.append(c)
                    i = len(head) - 1
                    ws.cell(1, i + 1, c)
                cols[c] = i + 1
            for sheet, r, f in jobs:
                if sheet != name:
                    continue
                t = results[f]
                ws.cell(r, cols["trend"], t["trend"])
                ws.cell(r, cols["trend_since"], t["since"])
                ws.cell(r, cols["trend_last_bar"], t["last"])
                ws.cell(r, cols["trend_updated"], stamp)
        if backup:
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            copy = BACKUP_DIR / f"Tag DB {started:%Y%m%d} sebelum trend.xlsx"
            if not copy.exists():
                shutil.copy2(path, copy)
        wb.save(path)                                        # PermissionError while open in Excel
        finished = now_wib()
        summary = {"trigger": trigger, "started": f"{started:%Y-%m-%d %H:%M:%S}",
                   "finished": f"{finished:%Y-%m-%d %H:%M:%S}",
                   "seconds": round((finished - started).total_seconds()), "rows": len(jobs),
                   "counts": counts, "missing": missing}
        log(f"trend: {len(jobs)} rows updated")
        return summary
    finally:
        _running.release()
        _progress.clear()


def read_trends(path: Path = TAG_DB_PATH) -> dict[str, dict]:
    """{code: {"trend", "since", "last", "updated"}} from Tag DB: kode_emiten of IDX Tag and ticker of
    Other Tag. Rows that were never updated are left out."""
    if not Path(path).exists():
        return {}
    sheets = pd.read_excel(path, sheet_name=list(SHEETS), dtype=str)
    out: dict[str, dict] = {}
    for name, df in sheets.items():
        head = [str(c).strip() for c in df.columns]
        code_i = _find(head, *CODE_HEADERS[name])
        idx = {c: _find([h if h.lower() == c else "" for h in head], c) for c in TREND_COLS}
        if code_i is None or idx["trend_updated"] is None:
            continue
        for row in df.itertuples(index=False):
            code = str(row[code_i] or "").strip()
            updated = row[idx["trend_updated"]]
            if not code or code == "nan" or pd.isna(updated):
                continue
            val = lambda c: "" if idx[c] is None or pd.isna(row[idx[c]]) else str(row[idx[c]]).strip()[:16]
            out.setdefault(code.upper() if name == IDX_SHEET else code, {
                "trend": val("trend"), "since": val("trend_since")[:10],
                "last": val("trend_last_bar")[:10], "updated": val("trend_updated")})
    return out


if __name__ == "__main__":
    print(update_trends(trigger="manual (command line)", log=print))
