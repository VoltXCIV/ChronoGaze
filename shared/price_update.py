"""Bring a price CSV in data/ up to date from TradingView (shared.tv_data). Only a symbol without a
TradingView match (tv_data.to_tv) is still asked from Yahoo Finance.

When the file and TradingView disagree on days both have, a split or rights issue happened since the
file was saved: its old rows are then brought to the new basis first (shared.tv_align), after a copy
of the file is put in db/backup/realign/.

Rule (run on every Load):
  1. Find the last date D already in the file.
  2. Replace the bar of D with Yahoo's bar for D (the old one may have been
     an unfinished intraday bar).
  3. Append every Yahoo bar after D, up to Yahoo's latest bar.
Older rows are never touched. If Yahoo has no bar for D, the old bar stays.
TradingView files refresh their last TV_REFRESH bars instead of one: it fills in a futures bar's
volume and final settlement a day or two late.

Price basis: files differ. TradingView exports ("time,open,..." header) hold
prices that are not dividend-adjusted; files saved by shared.price_store
("Date,Open,..." header) hold Yahoo's adjusted prices. Yahoo is asked for raw
bars plus Adj Close, and the basis whose close is closest to the file's close
on the latest shared date is used, so the new rows continue the old ones.

The file is edited as text: only the last line is replaced and new lines are
appended, so the rest of the file stays byte-for-byte the same.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pandas as pd

from shared.activity_log import STATE_DIR
from shared.csv_loader import load_ohlc_csv
from shared.tv_align import realign
from shared.tv_data import fetch_tv, is_tv_symbol, to_tv

OVERLAP_DAYS = 10          # Yahoo is asked from D - OVERLAP_DAYS to compare price basis
TV_REFRESH = 5             # bars at the end of a TradingView file that are fetched again
WARN_GAP_PCT = 2.0         # warn when the file and Yahoo disagree by more than this on a shared date

REALIGN_BACKUP = STATE_DIR / "backup" / "realign"

# Special file names -> Yahoo symbol. Anything else is tried as an IDX code.
SPECIAL = {"COMPOSITE": "^JKSE", "LQ45": "^JKLQ45"}


@dataclass
class UpdateResult:
    status: str                    # "updated", "up_to_date", "skipped", "error"
    symbol: str | None = None
    message: str = ""
    last_before: str | None = None
    last_after: str | None = None
    added: int = 0
    replaced: bool = False
    basis: str | None = None       # "raw" or "adjusted"
    warnings: list[str] = field(default_factory=list)


def yahoo_symbol(stem: str) -> str | None:
    """File name (without .csv) -> Yahoo Finance symbol, or None when there is no match.

    "BBCA" / "IDX_BBCA, 1D" / "IDX_BBCA, 1D (Yahoo)" -> "BBCA.JK"
    "IDX_COMPOSITE, 1D (5)" -> "^JKSE",  "CRYPTO_BTCUSD, 1D" -> "BTC-USD".
    FX files (e.g. XAUUSD spot) have no matching Yahoo series and return None.
    """
    s = stem.strip().upper()
    m = re.match(r"IDX_([A-Z0-9]+)\b", s)
    if m:
        code = m[1]
        return SPECIAL.get(code, code + ".JK")
    m = re.match(r"CRYPTO_([A-Z0-9]+?)(USDT?|USD)\b", s)
    if m:
        return f"{m[1]}-USD"
    if re.fullmatch(r"[A-Z0-9]{2,8}", s):
        return s + ".JK"
    # already a Yahoo symbol: index (^XAU), future (GC=F), forex (IDR=X), crypto (BTC-USD)
    if re.fullmatch(r"\^[A-Z0-9.]{2,12}|[A-Z0-9]{1,10}=[FX]|[A-Z0-9]{2,10}=X|[A-Z0-9]{2,15}-USD", s):
        return s
    return None


def fetch_yahoo(symbol: str, start: pd.Timestamp) -> pd.DataFrame:
    """Raw daily bars from `start`: Date, Open, High, Low, Close, AdjClose, Volume."""
    import yfinance as yf

    raw = yf.download(symbol, start=start.strftime("%Y-%m-%d"), interval="1d", auto_adjust=False,
                      progress=False, multi_level_index=False)
    if raw is None or raw.empty:
        return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close", "AdjClose", "Volume"])
    df = raw.reset_index().rename(columns={"Adj Close": "AdjClose"})
    df = df.rename(columns={df.columns[0]: "Date"})
    df["Date"] = pd.to_datetime(df["Date"]).dt.tz_localize(None).dt.normalize()
    if "AdjClose" not in df.columns:
        df["AdjClose"] = df["Close"]
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    return df.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)


def fetch_daily(symbol: str, start: pd.Timestamp) -> pd.DataFrame:
    """Daily bars from the source the symbol belongs to: TradingView for "COMEX:GC1!", else Yahoo."""
    return fetch_tv(symbol, start) if is_tv_symbol(symbol) else fetch_yahoo(symbol, start)


def source_name(symbol: str) -> str:
    return "TradingView" if is_tv_symbol(symbol) else "Yahoo"


def _basis_frame(yh: pd.DataFrame, basis: str) -> pd.DataFrame:
    out = yh[["Date", "Open", "High", "Low", "Close", "Volume"]].copy()
    if basis == "adjusted":
        factor = (yh["AdjClose"] / yh["Close"]).where(yh["Close"] > 0, 1.0)
        for c in ["Open", "High", "Low", "Close"]:
            out[c] = yh[c] * factor
    return out


def choose_basis(old: pd.DataFrame, yh: pd.DataFrame, default: str) -> tuple[str, float | None]:
    """Pick "raw" or "adjusted" by the latest date both have; returns (basis, gap %).

    The file's own last bar is avoided when possible: it is the one being
    replaced, often because it was saved mid-session and is not final."""
    common = sorted(set(old["Date"]) & set(yh["Date"]))
    if not common:
        return default, None
    settled = [d for d in common if d < old["Date"].iloc[-1]]
    d = settled[-1] if settled else common[-1]
    file_close = float(old.loc[old["Date"] == d, "Close"].iloc[-1])
    row = yh.loc[yh["Date"] == d].iloc[-1]
    raw_close = float(row["Close"])
    adj_close = float(row["AdjClose"])
    gaps = {b: abs(v - file_close) / file_close * 100 if file_close else 0.0
            for b, v in (("raw", raw_close), ("adjusted", adj_close))}
    if abs(gaps["raw"] - gaps["adjusted"]) < 1e-9:
        return default, gaps[default]
    best = min(gaps, key=gaps.get)
    return best, gaps[best]


def _fmt(x) -> str:
    if x is None or pd.isna(x):
        return ""
    x = float(x)
    if x.is_integer():
        return str(int(x))
    return f"{x:.6f}".rstrip("0").rstrip(".")


def _date_style(field: str) -> str | None:
    field = field.strip().strip('"')
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", field):
        return "iso"
    if re.fullmatch(r"\d{9,11}", field):
        return "unix"
    return None


PLAIN_HEADER = ["Date", "Open", "High", "Low", "Close", "Volume"]


def write_price_file(path: Path, df: pd.DataFrame) -> None:
    """Save a whole price file (PLAIN_HEADER, dates as YYYY-MM-DD), replacing `path` in one step."""
    lines = [",".join(PLAIN_HEADER)]
    lines += [f"{r.Date:%Y-%m-%d}," + ",".join(_fmt(x) for x in (r.Open, r.High, r.Low, r.Close, r.Volume))
              for r in df.itertuples(index=False)]
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    tmp.replace(path)


def _realign_file(path: Path, old: pd.DataFrame, header: list[str], full: pd.DataFrame,
                  backup_dir: Path) -> list[str]:
    """Bring the file to TradingView's split basis; returns what was changed ([] = nothing)."""
    if header != PLAIN_HEADER:
        return []
    new, notes = realign(old, full)
    if notes:
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup_dir / f"{path.stem} {pd.Timestamp.now():%Y%m%d-%H%M%S}.csv")
        write_price_file(path, new)
    return notes


def update_price_file(path: Path, fetch: Callable[[str, pd.Timestamp], pd.DataFrame] = fetch_daily,
                      symbol: str | None = None, fetch_full: Callable[[str], pd.DataFrame] | None = None,
                      backup_dir: Path = REALIGN_BACKUP) -> UpdateResult:
    """Apply the update rule to one CSV file in place. Never raises; see UpdateResult.
    `fetch_full(symbol)`: the whole history, for the split realignment; by default TradingView's,
    or no realignment when `fetch` is not the default source."""
    if fetch_full is None and fetch is fetch_daily:
        fetch_full = fetch_tv
    path = Path(path)
    sym = symbol or yahoo_symbol(path.stem)
    if symbol is None:
        sym = to_tv(sym) if sym else None
    if sym is None:
        return UpdateResult("skipped", message="there is no TradingView symbol for this file")
    try:
        old = load_ohlc_csv(path)
    except Exception as exc:
        return UpdateResult("error", sym, f"the file can't be read: {exc}")
    if not (old["Date"].dt.normalize() == old["Date"]).all():
        # the update adds daily bars; mixing them into intraday data would ruin it
        return UpdateResult("skipped", sym, "intraday data is not updated (daily data only)")

    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.rstrip("\r\n").splitlines()
    header = [h.strip().lstrip("﻿") for h in lines[0].split(",")]
    style = _date_style(lines[-1].split(",")[0]) if len(lines) > 1 else None
    if style is None:
        return UpdateResult("skipped", sym, "the dates in the file have an unknown format (YYYY-MM-DD or unix is needed)")

    last = old["Date"].iloc[-1].normalize()
    first = lines[-1].split(",")[0].strip().strip('"')
    tail_date = pd.Timestamp(first) if style == "iso" else pd.Timestamp(int(first), unit="s")
    if tail_date.normalize() != last:
        return UpdateResult("skipped", sym, "the last row of the file is not its newest date (the file is not sorted)")
    res = UpdateResult("up_to_date", sym, last_before=f"{last:%Y-%m-%d}", last_after=f"{last:%Y-%m-%d}")
    src = source_name(sym)
    try:
        yh = fetch(sym, last - pd.Timedelta(days=OVERLAP_DAYS))
    except Exception as exc:
        res.status, res.message = "error", f"couldn't get data from {src}: {exc}"
        return res
    if is_tv_symbol(sym) and yh is not None and yh.empty:
        res.message = "no new trading on TradingView (suspended or closed)"
        return res
    if yh is None or yh.empty:
        res.status, res.message = "error", f"{src} returned no data for {sym}"
        return res

    default = "adjusted" if header[0] == "Date" else "raw"
    res.basis, gap = choose_basis(old, yh, default)
    if fetch_full and is_tv_symbol(sym) and (gap is None or gap > WARN_GAP_PCT):
        # no shared day (back from a long suspension) or another price: maybe a split since the last update
        try:
            notes = _realign_file(path, old, header, fetch_full(sym), backup_dir)
        except Exception as exc:
            res.status, res.message = "error", f"the prices differ from TradingView and adjusting them failed: {exc}"
            return res
        if notes:
            again = update_price_file(path, fetch, sym, fetch_full=lambda s: old.iloc[0:0], backup_dir=backup_dir)
            again.status = "updated" if again.status == "up_to_date" else again.status
            again.message = f"history adjusted (split / rights issue): {'; '.join(notes)}. {again.message}"
            return again
    if gap is not None and gap > WARN_GAP_PCT:
        res.warnings.append(
            f"prices in the file differ {gap:.1f}% from {src} on the same dates; there was probably a "
            "dividend or split since the file was made. Consider a new full download.")

    new = _basis_frame(yh, res.basis)
    # first bar to rewrite: the last one, or a few before it as long as the source has each of them
    cut, have = last, set(new["Date"])
    if is_tv_symbol(sym) and last in have:
        for d in reversed(old["Date"].iloc[-TV_REFRESH:-1].tolist()):
            if d not in have:
                break
            cut = d
    new = new[new["Date"] >= cut].reset_index(drop=True)
    if new.empty:
        res.message = f"{src} has no bar yet up to the last date of the file"
        return res

    # Rule step 2: replace the last bar only when Yahoo has that same date.
    replace_last = bool((new["Date"] == last).any())
    n_old = int((old["Date"] >= cut).sum()) if replace_last else 0
    keep = lines[:len(lines) - n_old]

    lower = [h.lower() for h in header]
    def row_line(r) -> str:
        cells = []
        for name in lower:
            if name in ("date", "time", "datetime", "timestamp"):
                cells.append(f"{r.Date:%Y-%m-%d}" if style == "iso" else str(int(r.Date.timestamp())))
            elif name in ("open", "high", "low", "close"):
                cells.append(_fmt(round(getattr(r, name.capitalize()), 6)))
            elif name == "volume":
                cells.append(_fmt(r.Volume))
            else:
                cells.append("")       # indicator columns from TradingView: unknown for new bars
        return ",".join(cells)

    out = keep + [row_line(r) for r in new.itertuples(index=False)]
    end = nl if text.endswith(("\n", "\r")) else ""
    new_text = nl.join(out) + end
    added = int((new["Date"] > last).sum())
    res.replaced, res.added = replace_last, added
    res.last_after = f"{new['Date'].iloc[-1]:%Y-%m-%d}"
    if new_text != text:
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(new_text)
        tmp.replace(path)
        res.status = "updated"
    if res.status == "updated":
        res.message = (f"{added} new bars until {res.last_after}"
                       + (f", bar {res.last_before} replaced with data from {src}" if replace_last else ""))
    else:
        res.message = "already current"
    return res
