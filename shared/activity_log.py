"""User activity log: who did what, and when, in the ChronoGaze app.

Rows live in user_log.sqlite in the state folder (see STATE_DIR; kept out of
git). Times are WIB (GMT+7) whatever the server's own clock zone is, so a
server running on UTC still logs Jakarta time. The admin's "User Log" menu
reads them.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

# Data the app writes while running (activity log, device bindings). Point
# CHRONOGAZE_STATE_DIR at a folder that outlives the app (on a server: a mounted
# volume or a folder outside the code checkout) so it survives restarts and deploys.
STATE_DIR = Path(os.environ.get("CHRONOGAZE_STATE_DIR")
                 or Path(__file__).resolve().parent.parent / "db")
DB_PATH = STATE_DIR / "user_log.sqlite"
WIB = timezone(timedelta(hours=7), "WIB")   # Indonesia has no daylight saving


def now_wib() -> datetime:
    """Current Jakarta wall-clock time, without tzinfo (as stored in the log)."""
    return datetime.now(WIB).replace(tzinfo=None)

_SCHEMA = """CREATE TABLE IF NOT EXISTS log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,          -- YYYY-MM-DD HH:MM:SS
    user TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT ''
)"""


def _connect(path: Path | None) -> sqlite3.Connection:
    path = path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=5)
    con.execute(_SCHEMA)
    return con


def log_event(user: str, action: str, detail: str = "", ip: str = "",
              path: Path | None = None, now: datetime | None = None) -> None:
    """Append one row. Never raises: a logging problem must not break the app."""
    ts = (now or now_wib()).strftime("%Y-%m-%d %H:%M:%S")
    try:
        with _connect(path) as con:
            con.execute("INSERT INTO log (ts, user, action, detail, ip) VALUES (?, ?, ?, ?, ?)",
                        (ts, str(user), str(action), str(detail), str(ip or "")))
        con.close()
    except sqlite3.Error:
        pass


def read_log(users: list[str] | None = None, start: date | None = None, end: date | None = None,
             actions: list[str] | None = None, path: Path | None = None) -> pd.DataFrame:
    """Rows newest first, filtered by user, by action, and by date (both ends inclusive)."""
    where, args = [], []
    if users:
        where.append(f"user IN ({','.join('?' * len(users))})")
        args += users
    if actions:
        where.append(f"action IN ({','.join('?' * len(actions))})")
        args += actions
    if start:
        where.append("ts >= ?")
        args.append(start.strftime("%Y-%m-%d"))
    if end:
        where.append("ts < ?")
        args.append((end + timedelta(days=1)).strftime("%Y-%m-%d"))
    sql = "SELECT ts, user, action, detail, ip FROM log"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC"
    con = _connect(path)
    try:
        df = pd.read_sql_query(sql, con, params=args)
    finally:
        con.close()
    df["ts"] = pd.to_datetime(df["ts"])
    return df


def distinct(column: str, path: Path | None = None) -> list[str]:
    """Sorted distinct values of `user` or `action`, for the filters."""
    if column not in ("user", "action"):
        raise ValueError(column)
    con = _connect(path)
    try:
        return [r[0] for r in con.execute(f"SELECT DISTINCT {column} FROM log ORDER BY {column}")]
    finally:
        con.close()
