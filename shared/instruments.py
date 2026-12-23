"""What a global-market ticker is: its category, whether it trades on weekends, and its pip size.

The category comes from Tag DB.xlsx, sheet "Other Tag" (column kategori: Crypto, Forex, Komoditas,
Indeks Global, Indeks IDX, ETF, ...), found by the price file's name (file_name without .csv,
yahoo_symbol or ticker). Files that are not in Tag DB (e.g. a MetaTrader export
"XAUUSD_M5_2025..." or an upload) are recognised by their name.

Market days (trading_days)
  * Crypto trades every day, Sunday to Saturday.
  * Every other market (stocks, ETFs, indices, commodities, forex) trades on the days its recent data
    trades on (last 12 weeks): Monday-Friday, or e.g. Monday-Saturday for a market that opens on
    Saturday. Older data keeps whatever days it had; projections use the current days.

Pip size (one pip, in price units). Brokers do not agree on pips; these are the usual retail
conventions. An optional "pip" column in Other Tag overrides them per ticker.
  * Forex: 0.0001; pairs quoted in JPY 0.01; quoted in IDR, KRW or VND 1.
  * Gold (XAU, GC=F): 0.1, so a move of 1 USD = 10 pips. Silver (XAG, SI=F): 0.01.
  * Oil (WTI, Brent, CL=F, BZ=F): 0.01. Natural gas (NG=F): 0.001. Copper (HG=F): 0.0001.
  * CPO, nickel, tin, cocoa: 1. Corn, wheat, soybeans: 0.25 cent. Coffee: 0.05 cent (one tick).
  * Indices: 1 index point.
  * Crypto: BTC 1 USD, ETH 0.1 USD; other coins 0.0001 below 10 USD, else 0.01.
  * Stocks and ETFs: 0.01 (one cent).
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import pandas as pd

from shared.tag_db import OTHER_SHEET, TAG_DB_PATH, clean, column

CRYPTO, FOREX, COMMODITY, INDEX, STOCK = "Crypto", "Forex", "Komoditas", "Indeks", "Saham"
ZERO_DECIMAL_CCY = {"IDR", "KRW", "VND"}
CURRENCIES = {"USD", "EUR", "JPY", "GBP", "CHF", "AUD", "CAD", "NZD", "IDR", "SGD", "HKD", "CNY", "CNH", "KRW",
              "VND", "MYR", "THB", "PHP", "INR", "SEK", "NOK", "DKK", "MXN", "ZAR", "TRY"}
COINS = {"BTC", "ETH", "XRP", "SOL", "BNB", "ADA", "DOGE", "DOT", "LTC", "HYPE", "TRX", "AVAX", "LINK", "SHIB"}


def load_other_tag(path: Path = TAG_DB_PATH) -> list[dict]:
    """[{"names": {"btc-usd", "btc-usd.csv", ...}, "category": "Crypto", "symbol": "BTC-USD", "pip": None}, ...]"""
    try:
        df = pd.read_excel(path, sheet_name=OTHER_SHEET)
    except (FileNotFoundError, ValueError):
        return []
    tv = column(df, "tv_symbol")
    cat, sym, file, tick = (column(df, "kategori") or column(df, "category"), column(df, "yahoo"),
                            column(df, "file_name") or column(df, "file"), column(df, "ticker"))
    pip_col = next((c for c in df.columns if str(c).strip().lower() in ("pip", "pip_size", "pips")), None)
    out = []
    for _, row in df.iterrows():
        names = {clean(row[c]).lower() for c in (sym, tv, file, tick) if c is not None and clean(row[c])}
        names |= {n[:-4] for n in names if n.endswith(".csv")}
        pip = pd.to_numeric(row[pip_col], errors="coerce") if pip_col is not None else float("nan")
        out.append({"names": names, "category": clean(row[cat]) if cat else "", "symbol": (clean(row[tv]) if tv else "") or (clean(row[sym]) if sym else ""),
                    "pip": float(pip) if pd.notna(pip) and pip > 0 else None})
    return out


def find(name: str, rows: list[dict]) -> dict | None:
    key = str(name).strip().lower()
    return next((r for r in rows if key in r["names"]), None)


def _base(name: str) -> str:
    """'XAUUSDstd_ORB_M5_2025…' -> 'XAUUSD'; 'EURUSD=X' -> 'EURUSD'; 'BTC-USD' -> 'BTC-USD'."""
    s = str(name).upper().split(":")[-1].split("_")[0]      # "COMEX:GC1!" -> "GC1!"
    return re.sub(r"(STD|PRO|ECN|RAW|M|C)$", "", s.replace("=X", "")) if s[:6].isalpha() else s.replace("=X", "")


def category_of(name: str, row: dict | None = None) -> str:
    """Crypto, Forex, Komoditas, Indeks or Saham (Tag DB category first, then the name)."""
    cat = (row or {}).get("category", "").lower()
    if cat:
        if "crypto" in cat or "kripto" in cat:
            return CRYPTO
        if "forex" in cat or "valas" in cat:
            return FOREX
        if "komod" in cat or "commod" in cat:
            return COMMODITY
        if "indeks" in cat or "index" in cat:
            return INDEX
        return STOCK
    s = str((row or {}).get("symbol") or name).upper()
    b = _base(s)
    if s.startswith("^"):
        return INDEX
    coin = re.match(r"([A-Z]+?)(-?USDT?|-[A-Z]{3})?$", b)
    if (coin and coin[1] in COINS and coin[2]) or b.endswith(("-USD", "-USDT")):
        return CRYPTO
    if b.startswith(("XAU", "XAG", "XTI", "XBR", "USOIL", "UKOIL", "WTI", "BRENT")) or s.endswith("=F"):
        return COMMODITY
    if s.endswith("=X") or (len(b) == 6 and b[:3] in CURRENCIES and b[3:] in CURRENCIES):
        return FOREX
    if re.fullmatch(r"(US|UK|DE|JP|HK|AU)\d{2,3}|NAS100|SPX500|GER\d\d", b):
        return INDEX
    return STOCK


RECENT_WEEKS = 12   # trading days are read from the last 12 weeks of data
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def recent_trading_days(data_dates, weeks: int = RECENT_WEEKS) -> frozenset[int] | None:
    """Weekdays (0 = Monday ... 6 = Sunday) with a bar in at least half of the last `weeks` weeks of
    the data: the market's current days, whatever it did in the past (a market that moved from
    Monday-Saturday to Monday-Friday gives Monday-Friday). A holiday does not drop a day.
    None when the data holds fewer than 4 weeks."""
    if data_dates is None:
        return None
    day = pd.to_datetime(pd.Series(data_dates)).dt.normalize().drop_duplicates()
    if day.empty:
        return None
    recent = day[day > day.iloc[-1] - pd.Timedelta(weeks=weeks)]
    n_weeks = (recent - pd.to_timedelta(recent.dt.day_of_week, unit="D")).nunique()
    if n_weeks < 4:
        return None
    counts = recent.dt.day_of_week.value_counts()
    return frozenset(int(w) for w, c in counts.items() if c >= n_weeks / 2)


def trading_days(name: str, row: dict | None = None, data_dates=None) -> frozenset[int]:
    """The days the market trades now (0 = Monday ... 6 = Sunday).

    Crypto: every day. Any other market: the days its recent data trades on (so a market that
    opens Monday-Saturday gets Saturday too), Monday-Friday when the data is too short."""
    if category_of(name, row) == CRYPTO:
        return frozenset(range(7))
    return recent_trading_days(data_dates) or frozenset(range(5))


def days_label(days) -> str:
    """{0..4} -> 'Monday–Friday', {0..6} -> 'every day', {0,1,5} -> 'Monday, Tuesday, Saturday'."""
    d = sorted(days)
    if len(d) == 7:
        return "every day"
    if d and d == list(range(d[0], d[-1] + 1)) and len(d) > 2:
        return f"{DAY_NAMES[d[0]]}–{DAY_NAMES[d[-1]]}"
    return ", ".join(DAY_NAMES[i] for i in d)


def trades_weekends(name: str, row: dict | None = None, data_dates=None) -> bool:
    """Whether the market trades on Saturday or Sunday now (see trading_days)."""
    return bool(trading_days(name, row, data_dates) & {5, 6})


def pip_size(name: str, row: dict | None = None, price: float | None = None) -> tuple[float, str]:
    """(size of one pip, short rule shown to the user)."""
    if row and row.get("pip"):
        return row["pip"], "set in Tag DB (column pip)"
    cat = category_of(name, row)
    s = str((row or {}).get("symbol") or name).upper()
    b = _base(s)
    if cat == FOREX:
        quote = b[:3] if s.endswith("=X") and len(b) == 3 else b[3:6]    # Yahoo "JPY=X" = USD/JPY
        if quote == "JPY":
            return 0.01, "forex, pair JPY: 1 pip = 0,01"
        if quote in ZERO_DECIMAL_CCY:
            return 1.0, f"forex, pair {quote}: 1 pip = 1"
        return 0.0001, "forex: 1 pip = 0,0001"
    if cat == COMMODITY:
        if b.startswith(("XAU", "GC")):
            return 0.1, "gold: 1 pip = 0,1 (1 USD = 10 pips)"
        if b.startswith(("XAG", "SI")):
            return 0.01, "silver: 1 pip = 0,01"
        if b.startswith(("NG",)):
            return 0.001, "natural gas: 1 pip = 0,001"
        if b.startswith(("HG",)):
            return 0.0001, "copper: 1 pip = 0,0001"
        if b.startswith(("FCPO", "NICKEL", "FTIN", "CC")):
            return 1.0, "CPO, nickel, tin, cocoa: 1 pip = 1"
        if b.startswith(("ZC", "ZW", "ZS")):
            return 0.25, "corn, wheat, soybeans: 1 pip = 0,25 cents (1 tick)"
        if b.startswith("KC"):
            return 0.05, "coffee: 1 pip = 0,05 cents (1 tick)"
        return 0.01, "commodity: 1 pip = 0,01"
    if cat == INDEX:
        return 1.0, "index: 1 pip = 1 point"
    if cat == CRYPTO:
        coin = b.split("-")[0][:4].rstrip("0123456789")
        if coin.startswith("BTC"):
            return 1.0, "BTC: 1 pip = 1 USD"
        if coin.startswith("ETH"):
            return 0.1, "ETH: 1 pip = 0,1 USD"
        if price is not None and not math.isnan(price) and price < 10:
            return 0.0001, "crypto < 10 USD: 1 pip = 0,0001"
        return 0.01, "crypto: 1 pip = 0,01"
    return 0.01, "stocks and ETFs: 1 pip = 0,01"
