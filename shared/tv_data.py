"""Daily bars from TradingView, the way the tvDatafeed library reads them: the chart websocket,
without an account ("unauthorized_user_token", so exchange data can be delayed).

Written against the websockets package because tvDatafeed stops at 5,000 bars per request, while
the chart itself can ask for more until the start of the series (request_more_data).

It is the price source of the whole database. A symbol is written "EXCHANGE:SYMBOL" ("IDX:BBCA",
"COMEX:GC1!"); to_tv() turns an IDX code or a Yahoo symbol into it, and the tv_symbol column of
Tag DB.xlsx (sheet Other Tag) decides for everything that is not an IDX stock.

Unofficial: TradingView can change or refuse it at any time; callers then get a RuntimeError.
"""
from __future__ import annotations

import json
import queue
import random
import re
import string
import threading
import time
from typing import Callable

import pandas as pd

URL = "wss://data.tradingview.com/socket.io/websocket"
ORIGIN = "https://data.tradingview.com"
CHUNK = 5000                 # bars per request
TIMEOUT = 30                 # seconds without an answer
MAX_BARS = 100_000
WORKERS = 4                  # connections open at the same time in fetch_tv_many
COLUMNS = ["Date", "Open", "High", "Low", "Close", "AdjClose", "Volume"]
ERRORS = {"symbol_error", "series_error", "critical_error", "protocol_error"}


def is_tv_symbol(symbol: str | None) -> bool:
    return bool(re.fullmatch(r"[A-Z0-9_]+:[A-Z0-9_.!]+", str(symbol or "").strip().upper()))


# Yahoo symbols of the database -> TradingView
YAHOO_TO_TV = {
    "^JKSE": "IDX:COMPOSITE", "^JKLQ45": "IDX:LQ45", "^HSI": "TVC:HSI", "^N225": "TVC:NI225", "^KS11": "TVC:KOSPI",
    "^GSPC": "TVC:SPX", "^DJI": "TVC:DJI", "^IXIC": "NASDAQ:IXIC", "QQQ": "NASDAQ:QQQ",
    "BTC-USD": "CRYPTO:BTCUSD", "ETH-USD": "CRYPTO:ETHUSD", "XRP-USD": "CRYPTO:XRPUSD",
    "HYPE32196-USD": "CRYPTO:HYPEHUSD", "GC=F": "COMEX:GC1!", "XAUUSD": "COMEX:GC1!", "CL=F": "NYMEX:CL1!",
}


def to_tv(symbol: str | None) -> str | None:
    """"BBCA.JK" / "BBCA" -> "IDX:BBCA", "^JKSE" -> "IDX:COMPOSITE", "JPY=X" -> "FX_IDC:USDJPY";
    a TradingView symbol stays as it is. None when there is no known match."""
    s = str(symbol or "").strip().upper()
    if is_tv_symbol(s):
        return s
    if s in YAHOO_TO_TV:
        return YAHOO_TO_TV[s]
    if m := re.fullmatch(r"([A-Z]{3})([A-Z]{3})?=X", s):
        return f"FX_IDC:{m[1]}{m[2]}" if m[2] else f"FX_IDC:USD{m[1]}"
    if m := re.fullmatch(r"([A-Z0-9]{2,8})(\.JK)?", s):
        return f"IDX:{m[1]}"
    return None


def encode(method: str, *params) -> str:
    body = json.dumps({"m": method, "p": list(params)}, separators=(",", ":"))
    return f"~m~{len(body)}~m~{body}"


def decode(raw: str) -> list[str]:
    return [p for p in re.split(r"~m~\d+~m~", raw) if p]


def bars_to_frame(bars: dict[float, list], timezone: str) -> pd.DataFrame:
    """{bar open (unix s): [t, o, h, l, c, v]} -> COLUMNS, one row per trading date.

    A futures or forex session opens the evening before (17:00-18:00 New York) and belongs to the next day, so
    the date is the one seven hours after the open."""
    if not bars:
        return pd.DataFrame(columns=COLUMNS)
    rows = [(list(v) + [0.0])[:6] for _, v in sorted(bars.items())]
    df = pd.DataFrame(rows, columns=["t", "Open", "High", "Low", "Close", "Volume"])
    opened = pd.Timestamp("1970-01-01", tz="UTC") + pd.to_timedelta(df["t"], unit="s")
    local = opened.dt.tz_convert(timezone).dt.tz_localize(None)
    df["Date"] = (local + pd.Timedelta(hours=7)).dt.normalize()
    weekend = lambda d: (d.dt.day_of_week >= 5).mean()
    if weekend(df["Date"]) > 0.05 and weekend(local) <= 0.05:
        df["Date"] = local.dt.normalize()                  # settlement-only series stamped in the evening (SGX)
    df["AdjClose"] = df["Close"]
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    return df[COLUMNS].drop_duplicates("Date", keep="last").reset_index(drop=True)


def _read_bars(ws, symbol: str, start: pd.Timestamp | None, resolution: str = "1D") -> tuple[dict[float, list], str]:
    """Raw bars {open (unix s): [t, o, h, l, c, v]} of one symbol over an open connection (its own chart
    session, closed afterwards), and the exchange's time zone."""
    symbol = symbol.strip().upper()
    session = "cs_" + "".join(random.choices(string.ascii_lowercase, k=12))
    count = CHUNK
    if start is not None:
        count = min(CHUNK, max(10, (pd.Timestamp.now() - pd.Timestamp(start)).days + 10))
    bars: dict[float, list] = {}
    timezone, before = "America/New_York", -1
    ws.send(encode("chart_create_session", session, ""))
    ws.send(encode("resolve_symbol", session, "s1",
                   "=" + json.dumps({"symbol": symbol, "adjustment": "splits"})))
    ws.send(encode("create_series", session, "sds", "s1", "s1", resolution, count))
    answered = time.monotonic()
    try:
        while True:
            completed = False
            if time.monotonic() - answered > TIMEOUT:      # heartbeats keep coming while a request gets no answer
                if bars:
                    break
                raise TimeoutError(f"TradingView tidak menjawab untuk {symbol}")
            for part in decode(ws.recv(timeout=TIMEOUT)):
                if part.startswith("~h~"):                 # heartbeat: echo it back
                    ws.send(f"~m~{len(part)}~m~{part}")
                    continue
                msg = json.loads(part)
                kind, params = msg.get("m"), msg.get("p") or []
                if kind == "protocol_error" or (kind in ERRORS and params[:1] == [session]):
                    raise RuntimeError(f"TradingView menolak {symbol}: {' '.join(map(str, params[2:] or params))}")
                if params[:1] != [session]:
                    continue                               # server greeting, or a session already closed
                answered = time.monotonic()
                if kind == "symbol_resolved":
                    timezone = params[2].get("timezone") or timezone
                elif kind in ("timescale_update", "du"):
                    for bar in params[1].get("sds", {}).get("s", []):
                        bars[bar["v"][0]] = bar["v"]
                elif kind == "series_completed":
                    completed = True
            if not completed:
                continue
            oldest = pd.Timestamp("1970-01-01") + pd.Timedelta(seconds=min(bars)) if bars else None
            reached = start is not None and oldest is not None and oldest <= pd.Timestamp(start)
            if not bars or reached or len(bars) == before or len(bars) >= MAX_BARS:
                break
            before = len(bars)
            ws.send(encode("request_more_data", session, "sds", CHUNK))
    finally:
        try:
            ws.send(encode("chart_delete_session", session))
        except Exception:
            pass                                           # the connection itself is gone
    return bars, timezone


def _read_series(ws, symbol: str, start: pd.Timestamp | None) -> pd.DataFrame:
    """Daily bars of one symbol over an open connection."""
    df = bars_to_frame(*_read_bars(ws, symbol, start))
    return df if start is None else df[df["Date"] >= pd.Timestamp(start)].reset_index(drop=True)


def _open():
    from websockets.sync.client import connect
    ws = connect(URL, origin=ORIGIN, max_size=None, open_timeout=TIMEOUT).__enter__()   # closed by the caller
    ws.send(encode("set_auth_token", "unauthorized_user_token"))
    return ws


def fetch_tv(symbol: str, start: pd.Timestamp | None = None) -> pd.DataFrame:
    """Daily bars of "EXCHANGE:SYMBOL" from `start`, or the whole history when start is None."""
    ws = _open()
    try:
        return _read_series(ws, symbol, start)
    finally:
        ws.close()


def fetch_tv_intraday(symbol: str, resolution: str) -> pd.DataFrame:
    """Every intraday bar TradingView gives without a login (some 5,000-12,000): Date = bar open in WIB,
    Open, High, Low, Close, Volume. `resolution` in minutes: "1", "5", "15", "60", "240"."""
    ws = _open()
    try:
        bars, _ = _read_bars(ws, symbol, None, resolution)
    finally:
        ws.close()
    cols = ["Date", "Open", "High", "Low", "Close", "Volume"]
    df = pd.DataFrame([(list(v) + [0.0])[:6] for _, v in sorted(bars.items())], columns=cols)
    if df.empty:
        return df
    df["Date"] = pd.Timestamp("1970-01-01") + pd.to_timedelta(df["Date"], unit="s") + pd.Timedelta(hours=7)
    return df.dropna(subset=cols[1:5]).fillna({"Volume": 0.0}).reset_index(drop=True)


def fetch_tv_many(symbols: list[str], start: pd.Timestamp | None = None, workers: int = WORKERS,
                  errors: dict[str, str] | None = None,
                  on_result: Callable[[str, pd.DataFrame], None] | None = None) -> dict[str, pd.DataFrame]:
    """Daily bars of many symbols over a few shared connections. A symbol that fails is left out
    (reason in `errors`); after a broken connection the symbol is tried once more on a new one."""
    todo: queue.Queue = queue.Queue()
    for s in dict.fromkeys(symbols):
        todo.put(s)
    out: dict[str, pd.DataFrame] = {}
    failed: dict[str, str] = {} if errors is None else errors

    def work() -> None:
        ws = None
        try:
            while True:
                try:
                    sym = todo.get_nowait()
                except queue.Empty:
                    return
                for attempt in (1, 2):
                    try:
                        ws = ws or _open()
                        df = _read_series(ws, sym, start)
                    except RuntimeError as exc:            # refused by TradingView: no use in retrying
                        failed[sym] = str(exc)
                        break
                    except Exception as exc:               # connection trouble
                        failed[sym] = f"{type(exc).__name__}: {exc}"
                        if ws is not None:
                            ws.close()
                        ws = None
                        continue
                    failed.pop(sym, None)
                    out[sym] = df
                    if on_result:
                        on_result(sym, df)
                    break
        finally:
            if ws is not None:
                ws.close()

    threads = [threading.Thread(target=work, daemon=True) for _ in range(max(1, min(workers, todo.qsize())))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out
