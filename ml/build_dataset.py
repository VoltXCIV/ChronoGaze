"""Build one merged training dataset from every price CSV in data/.

One row per (Ticker, Date). Usage:

    python -m ml.build_dataset                      # -> ml/output/dataset.parquet
    python -m ml.build_dataset --out my.csv.gz      # CSV instead of Parquet
    python -m ml.build_dataset --tickers BBRI BBCA  # a subset

No look-ahead
-------------
Every feature column (prefix px_, swing_, trend_, astro_, sector_, mkt_) at
the row for date t uses only what is known at the close of bar t:

  * Price features use bars <= t.
  * Swings are replayed bar by bar ("streaming" find_swings): a swing candidate
    at bar j needs bar j+1, so it enters the swing list at bar j+1. Later bars
    may still replace it (the "collapse" rule), but a row never sees that
    replacement before it happens. The trend is read from that live swing list
    with the same rules as shared/trend.py.
  * Astronomy is computed from the ephemeris, which is known in advance, so
    positions, aspects and phase/station events on date t are fair features.
    Events between two bars (e.g. on a weekend) are counted on the next bar.
  * Sector tags are static per ticker.

Label columns are deliberately future-looking and must NOT be used as features:
  Tag                 SH / SL / IB / "" from tag_bars() on the full series
  y_trend_hindsight   trend_states() on the full-series tags
  y_ret_fwd_<n>       Close[t+n] / Close[t] - 1
  y_next_swing_type   type of the next swing at or after t (from Tag)
  y_bars_to_next_swing  bars from t to that swing (0 = t itself is the swing)
"""
from __future__ import annotations

import argparse
import functools
import re
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from shared.backtest import ASPECTS, KIND_ASPECT, KIND_MOON, KIND_STATION, find_events
from shared.config import DATA_DIR, PROJECT_ROOT
from shared.csv_loader import load_ohlc_csv
from shared.ephemeris import BODIES, STEP, load_ephemeris
from shared.moon_phases import SIGNS, load_moon_db, load_sign_sectors
from shared.sun_signs import load_sun_ingress_db, load_sun_sign_tags
from shared.swing_detector import (TAG_SWING_HIGH, TAG_SWING_LOW, _candidates,
                                   inside_bar_mask, tag_bars)
from shared.trend import (DOWN, NONE, SIDEWAYS, SIDEWAYS_MIN_BARS, SIDEWAYS_TOL, UP,
                          _falling, _rising, _sideways_start, trend_states)

TAGS_PATH = PROJECT_ROOT / "idx_emiten_tags.csv"
DEFAULT_OUT = PROJECT_ROOT / "ml" / "output" / "dataset.parquet"
# Rows before this date are dropped (features still use the older bars as history).
# The moon-phase database starts in 1990, the ephemeris in 1970.
DEFAULT_START = "1990-01-01"
BAR_HOUR = 12                 # astro values are taken at 12:00 WIB of the bar's date
FWD_HORIZONS = (1, 5, 10, 20)
MIN_TAG_STOCKS = 10           # sector tags held by fewer stocks get no own column
INDEX_TICKERS = {"COMPOSITE", "LQ45"}
MARKET_TICKER = "COMPOSITE"   # IHSG, used for mkt_* features
TREND_CODE = {UP: 1, DOWN: -1, SIDEWAYS: 0, NONE: 0}
RETRO_CAPABLE = [b for b in BODIES if b not in ("Sun", "Moon")]


# ------------------------------------------------------------------ files
def ticker_of(path: Path) -> str:
    """'IDX_MEDC, 1D (Yahoo).csv' -> MEDC, 'bird_jk.csv' -> BIRD, 'BBRI.csv' -> BBRI."""
    stem = path.stem
    m = re.match(r"^(?:IDX|FX_IDC|FX|CRYPTO)_([A-Za-z0-9]+)\s*,", stem)
    if m:
        return m.group(1).upper()
    m = re.match(r"^([A-Za-z0-9]+)_jk$", stem, re.I)
    if m:
        return m.group(1).upper()
    return stem.split(",")[0].strip().upper()


def asset_type(ticker: str, path: Path) -> str:
    if ticker in INDEX_TICKERS:
        return "index"
    if path.name.startswith("CRYPTO_"):
        return "crypto"
    if path.name.startswith("FX_"):
        return "fx"
    return "stock"


def discover(data_dir: Path = DATA_DIR) -> dict[str, tuple[Path, pd.DataFrame]]:
    """{ticker: (chosen file, OHLC)}. When several files hold the same ticker the one
    with the most rows wins (ties: the one that ends later)."""
    best: dict[str, tuple[Path, pd.DataFrame]] = {}
    for path in sorted(Path(data_dir).glob("*.csv")):
        try:
            df = load_ohlc_csv(path)
        except Exception as exc:                      # unreadable file: report and skip
            print(f"skip {path.name}: {exc}", file=sys.stderr)
            continue
        t = ticker_of(path)
        if t in best:
            old = best[t][1]
            if (len(df), df["Date"].iloc[-1]) <= (len(old), old["Date"].iloc[-1]):
                continue
        best[t] = (path, df)
    return best


# ------------------------------------------------------------------ price
def price_features(df: pd.DataFrame) -> pd.DataFrame:
    o, h, l, c, v = (df[k].astype(float) for k in ["Open", "High", "Low", "Close", "Volume"])
    prev_c = c.shift(1)
    logret = np.log(c / prev_c)
    tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
    gain = logret.clip(lower=0).rolling(14).mean()
    loss = (-logret.clip(upper=0)).rolling(14).mean()
    logv = np.log1p(v.where(v > 0))
    out = {
        "px_ret_1": c / prev_c - 1,
        "px_ret_5": c / c.shift(5) - 1,
        "px_ret_20": c / c.shift(20) - 1,
        "px_ret_60": c / c.shift(60) - 1,
        "px_gap_pct": o / prev_c - 1,
        "px_body_pct": c / o - 1,
        "px_range_pct": (h - l) / c,
        "px_close_pos": ((c - l) / (h - l)).where(h > l, 0.5),
        "px_vol_20": logret.rolling(20).std(),
        "px_atr14_pct": tr.rolling(14).mean() / c,
        "px_rsi14": 100 * gain / (gain + loss).replace(0, np.nan),
        "px_close_ma20": c / c.rolling(20).mean() - 1,
        "px_close_ma50": c / c.rolling(50).mean() - 1,
        "px_close_ma200": c / c.rolling(200).mean() - 1,
        "px_dist_high20": c / h.rolling(20).max() - 1,
        "px_dist_low20": c / l.rolling(20).min() - 1,
        "px_volume_z20": (logv - logv.rolling(20).mean()) / logv.rolling(20).std(),
        "px_inside_bar": inside_bar_mask(h.to_numpy(), l.to_numpy()).astype(np.int8),
        "px_weekday": df["Date"].dt.weekday.astype(np.int8),
        "px_month": df["Date"].dt.month.astype(np.int8),
        "px_bar_index": np.arange(len(df), dtype=np.int32),
    }
    return pd.DataFrame(out, index=df.index).replace([np.inf, -np.inf], np.nan)


# ------------------------------------------------------------------ swings (causal)
def streaming_swings(high: np.ndarray, low: np.ndarray, tol: float = SIDEWAYS_TOL,
                     min_bars: int = SIDEWAYS_MIN_BARS) -> pd.DataFrame:
    """Swing and trend state as known at the close of every bar.

    Replays swing_detector.find_swings one candidate at a time: the candidate at
    bar j is applied at bar j+1. The trend uses shared/trend.py's rules on the
    swing list as it stands at that bar."""
    n = len(high)
    cand = {i: (h, l) for i, h, l in _candidates(high, low)}
    points: list[tuple[int, str]] = []
    cols = {k: np.full(n, np.nan) for k in [
        "swing_last_type", "swing_bars_since_last", "swing_bars_since_sh", "swing_bars_since_sl",
        "swing_dist_last_sh", "swing_dist_last_sl", "swing_last_leg_pct", "swing_last_leg_bars",
        "swing_count", "swing_new_sh", "swing_new_sl", "swing_replaced",
        "trend_code", "trend_up", "trend_down", "trend_sideways", "trend_bars_in_state"]}
    trend_str = np.full(n, NONE, dtype=object)
    base, side_from = NONE, None
    prev_state, state_since = None, 0
    for i in range(n):
        new_sh = new_sl = replaced = 0
        j = i - 1
        if j in cand:
            is_high, is_low = cand[j]
            kind = None
            if is_high and is_low:
                if points:
                    kind = TAG_SWING_LOW if points[-1][1] == TAG_SWING_HIGH else TAG_SWING_HIGH
            else:
                kind = TAG_SWING_HIGH if is_high else TAG_SWING_LOW
            if kind is not None:
                if points and points[-1][1] == kind:
                    k = points[-1][0]
                    better = high[j] >= high[k] if kind == TAG_SWING_HIGH else low[j] <= low[k]
                    if better:
                        points[-1] = (j, kind)
                        replaced = 1
                        new_sh, new_sl = kind == TAG_SWING_HIGH, kind == TAG_SWING_LOW
                else:
                    points.append((j, kind))
                    new_sh, new_sl = kind == TAG_SWING_HIGH, kind == TAG_SWING_LOW
                if new_sh or new_sl:
                    swings = [(p, t, high[p] if t == TAG_SWING_HIGH else low[p]) for p, t in points]
                    highs = [s[2] for s in swings if s[1] == TAG_SWING_HIGH]
                    lows = [s[2] for s in swings if s[1] == TAG_SWING_LOW]
                    if _rising(highs) and _rising(lows):
                        base = UP
                    elif _falling(highs) and _falling(lows):
                        base = DOWN
                    else:
                        base = NONE
                    side_from = _sideways_start(swings, tol) if base == NONE else None
        if base != NONE:
            state = base
        elif side_from is not None and i - side_from > min_bars:
            state = SIDEWAYS
        else:
            state = NONE
        if state != prev_state:
            prev_state, state_since = state, i
        trend_str[i] = state

        c = cols
        c["swing_new_sh"][i], c["swing_new_sl"][i], c["swing_replaced"][i] = new_sh, new_sl, replaced
        c["swing_count"][i] = len(points)
        c["trend_code"][i] = TREND_CODE[state]
        c["trend_up"][i], c["trend_down"][i], c["trend_sideways"][i] = state == UP, state == DOWN, state == SIDEWAYS
        c["trend_bars_in_state"][i] = i - state_since
        if points:
            p, t = points[-1]
            c["swing_last_type"][i] = 1 if t == TAG_SWING_HIGH else -1
            c["swing_bars_since_last"][i] = i - p
        last_sh = next((p for p, t in reversed(points) if t == TAG_SWING_HIGH), None)
        last_sl = next((p for p, t in reversed(points) if t == TAG_SWING_LOW), None)
        if last_sh is not None:
            c["swing_bars_since_sh"][i] = i - last_sh
            c["swing_dist_last_sh"][i] = high[last_sh]
        if last_sl is not None:
            c["swing_bars_since_sl"][i] = i - last_sl
            c["swing_dist_last_sl"][i] = low[last_sl]
        if len(points) >= 2:
            (p0, t0), (p1, t1) = points[-2], points[-1]
            a = high[p0] if t0 == TAG_SWING_HIGH else low[p0]
            b = high[p1] if t1 == TAG_SWING_HIGH else low[p1]
            c["swing_last_leg_pct"][i] = b / a - 1
            c["swing_last_leg_bars"][i] = p1 - p0
    out = pd.DataFrame(cols)
    out["trend_state"] = trend_str
    return out


def swing_trend_features(df: pd.DataFrame) -> pd.DataFrame:
    high, low = df["High"].to_numpy(float), df["Low"].to_numpy(float)
    out = streaming_swings(high, low)
    close = df["Close"].to_numpy(float)
    out["swing_dist_last_sh"] = close / out["swing_dist_last_sh"] - 1   # price level -> distance
    out["swing_dist_last_sl"] = close / out["swing_dist_last_sl"] - 1
    out.index = df.index
    return out


# ------------------------------------------------------------------ labels
def labels(df: pd.DataFrame) -> pd.DataFrame:
    tagged = tag_bars(df[["Date", "Open", "High", "Low", "Close"]])
    out = pd.DataFrame(index=df.index)
    out["Tag"] = tagged["Tag"].to_numpy()
    out["y_trend_hindsight"] = trend_states(tagged)
    c = df["Close"].astype(float)
    for n in FWD_HORIZONS:
        out[f"y_ret_fwd_{n}"] = c.shift(-n) / c - 1
    is_sw = out["Tag"].isin([TAG_SWING_HIGH, TAG_SWING_LOW]).to_numpy()
    idx = np.arange(len(df))
    nxt = pd.Series(np.where(is_sw, idx, np.nan)).bfill().to_numpy()
    out["y_bars_to_next_swing"] = nxt - idx
    typ = pd.Series(np.where(is_sw, out["Tag"], None)).bfill()
    out["y_next_swing_type"] = typ.fillna("").to_numpy()
    return out


# ------------------------------------------------------------------ astronomy (per date)
def _sep(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.abs((a - b + 180.0) % 360.0 - 180.0)


def astro_table(dates: pd.DatetimeIndex, eph: dict) -> pd.DataFrame:
    """Astronomy features for each calendar date, taken at BAR_HOUR WIB."""
    dates = pd.DatetimeIndex(sorted(set(pd.DatetimeIndex(dates).normalize())))
    t = dates + pd.Timedelta(hours=BAR_HOUR - 7)                # WIB -> UT
    j2000 = pd.Timestamp("2000-01-01 12:00:00")
    ut = ((t - j2000) / pd.Timedelta(days=1)).to_numpy(float)
    grid = eph["ut"]
    outside = (ut < grid[0]) | (ut > grid[-1])      # beyond the cached ephemeris
    out: dict[str, np.ndarray] = {}
    lon = {}
    for b in BODIES:
        raw = np.interp(ut, grid, eph[b])
        speed = np.interp(ut, grid, np.gradient(eph[b], STEP))
        raw[outside] = np.nan
        speed[outside] = np.nan
        lon[b] = raw % 360.0
        key = b.lower()
        out[f"astro_lon_{key}"] = lon[b]
        out[f"astro_sign_{key}"] = lon[b] // 30
        out[f"astro_speed_{key}"] = speed
        if b in RETRO_CAPABLE:
            out[f"astro_retro_{key}"] = np.where(outside, np.nan, speed < 0)
    elong = (lon["Moon"] - lon["Sun"]) % 360.0
    out["astro_moon_elong"] = elong
    out["astro_moon_illum"] = (1 - np.cos(np.radians(elong))) / 2
    out["astro_moon_waxing"] = (elong < 180).astype(np.int8)
    angles = np.array(sorted(ASPECTS.values()), float)
    for a, b in combinations(BODIES, 2):
        sep = _sep(lon[a], lon[b])
        d = np.abs(sep[:, None] - angles[None, :])
        k = d.argmin(axis=1)
        key = f"{a.lower()}_{b.lower()}"
        out[f"astro_orb_{key}"] = d[np.arange(len(sep)), k]
        out[f"astro_asp_{key}"] = np.where(np.isnan(sep), np.nan, angles[k])
    tab = pd.DataFrame(out, index=dates)

    # Moon phases db: days since / to the nearest new and full moon
    moon = load_moon_db()
    moon_t = pd.to_datetime(moon["Local"])
    bar_t = dates + pd.Timedelta(hours=BAR_HOUR)
    for ph, name in [("NEW", "new"), ("FULL", "full")]:
        ev = pd.DatetimeIndex(moon_t[moon["Phase"] == ph].sort_values())
        i = ev.searchsorted(bar_t, side="right")
        prev = np.where(i > 0, (bar_t - ev[np.clip(i - 1, 0, len(ev) - 1)]) / pd.Timedelta(days=1), np.nan)
        nxt = np.where(i < len(ev), (ev[np.clip(i, 0, len(ev) - 1)] - bar_t) / pd.Timedelta(days=1), np.nan)
        tab[f"astro_days_since_{name}_moon"] = prev
        tab[f"astro_days_to_{name}_moon"] = nxt

    # Sun ingress db: current sign and days since it entered
    ing = load_sun_ingress_db()
    ing_t = pd.DatetimeIndex(pd.to_datetime(ing["Local"]))
    k = ing_t.searchsorted(bar_t, side="right") - 1
    ok = k >= 0
    kk = np.clip(k, 0, len(ing) - 1)
    tab["astro_sun_sign_name"] = np.where(ok, ing["Sign"].to_numpy()[kk], "")
    tab["astro_sun_days_in_sign"] = np.where(ok, (bar_t - ing_t[kk]) / pd.Timedelta(days=1), np.nan)
    ms = tab["astro_sign_moon"].to_numpy()
    tab["astro_moon_sign_name"] = [SIGNS[int(x)] if x == x else "" for x in ms]
    return tab


EVENT_COLS = (["astro_ev_aspects"] + [f"astro_ev_{a.lower()}" for a in ASPECTS]
              + ["astro_ev_new_moon", "astro_ev_first_quarter", "astro_ev_full_moon", "astro_ev_last_quarter"]
              + [f"astro_ev_{b.lower()}_station_{d}" for b in ("Mercury", "Venus") for d in ("rx", "direct")])


def event_counts_by_day(start: pd.Timestamp, end: pd.Timestamp, eph: dict) -> pd.DataFrame:
    """Calendar-day counts of backtest events (aspects, moon phases, stations)."""
    ev = find_events(eph, start, end)
    days = pd.date_range(start, end, freq="D")
    tab = pd.DataFrame(0, index=days, columns=EVENT_COLS, dtype=np.int64)

    def add(col, mask):
        if mask.any():
            cnt = ev.loc[mask, "date"].value_counts()
            tab.loc[cnt.index, col] += cnt.to_numpy()

    asp = ev["kind"] == KIND_ASPECT
    add("astro_ev_aspects", asp)
    for a in ASPECTS:
        add(f"astro_ev_{a.lower()}", asp & ev["event"].str.contains(f" {a} "))
    for name in ["New Moon", "First Quarter", "Full Moon", "Last Quarter"]:
        add("astro_ev_" + name.lower().replace(" ", "_"), (ev["kind"] == KIND_MOON) & (ev["event"] == name))
    for b in ("Mercury", "Venus"):
        add(f"astro_ev_{b.lower()}_station_rx", (ev["kind"] == KIND_STATION) & (ev["event"] == f"{b} station retrograde"))
        add(f"astro_ev_{b.lower()}_station_direct", (ev["kind"] == KIND_STATION) & (ev["event"] == f"{b} station direct"))
    return tab


def events_for_bars(bar_dates: pd.Series, daily: pd.DataFrame) -> pd.DataFrame:
    """Events from the day after the previous bar up to and including this bar's date."""
    cum = daily.cumsum()
    d = pd.DatetimeIndex(bar_dates.dt.normalize())
    at = cum.reindex(d).fillna(0).to_numpy()      # bars before the table start count 0
    prev = np.vstack([cum.reindex([d[0] - pd.Timedelta(days=1)]).fillna(0).to_numpy(), at[:-1]])
    return pd.DataFrame((at - prev).astype(np.int32), columns=daily.columns, index=bar_dates.index)


# ------------------------------------------------------------------ sectors
def _tokens(text) -> set[str]:
    if not isinstance(text, str):
        return set()
    return {t.strip().lower() for t in re.split(r"[;,]", text) if t.strip()}


def _planet(text: str) -> str:
    return text.split("(")[0].strip()


def load_sector_tags(path: Path = TAGS_PATH) -> tuple[pd.DataFrame, list[str]]:
    tags = pd.read_csv(path)
    tags["kode_emiten"] = tags["kode_emiten"].str.strip().str.upper()
    counts = pd.Series([t for x in tags["tag"] for t in _tokens(x)]).value_counts()
    common = sorted(counts[counts >= MIN_TAG_STOCKS].index)
    return tags.set_index("kode_emiten"), common


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def sector_static(ticker: str, tags: pd.DataFrame, common: list[str]) -> dict:
    row = tags.loc[ticker] if ticker in tags.index else None
    toks = _tokens(row["tag"]) if row is not None else set()
    planets = {_planet(p) for p in _tokens(row["planet_terkait"])} if row is not None else set()
    out = {"sector_has_tags": int(row is not None),
           "sector_tags": row["tag"] if row is not None and isinstance(row["tag"], str) else "",
           "sector_planets": row["planet_terkait"] if row is not None and isinstance(row["planet_terkait"], str) else ""}
    for t in common:
        out[f"sector_tag_{_slug(t)}"] = int(t in toks)
    for b in BODIES:
        out[f"sector_planet_{b.lower()}"] = int(b.lower() in planets)
    return out


@functools.lru_cache(maxsize=1)
def _sign_sector_maps() -> tuple[dict, dict, dict]:
    moon_sec = {s: _tokens(v) for s, v in load_sign_sectors().items()}
    sun_tags = load_sun_sign_tags()
    sun_bias = {s: _tokens(v["bias"]) for s, v in sun_tags.items()}
    sun_win = {s: _tokens(v["winners"]) for s, v in sun_tags.items()}
    return moon_sec, sun_bias, sun_win


def sector_dynamic(ticker: str, tags: pd.DataFrame, astro: pd.DataFrame) -> pd.DataFrame:
    """Overlap of the stock's tags with what the current Moon / Sun sign boosts, and how many
    of its linked planets are retrograde."""
    row = tags.loc[ticker] if ticker in tags.index else None
    toks = _tokens(row["tag"]) if row is not None else set()
    planets = {_planet(p) for p in _tokens(row["planet_terkait"])} if row is not None else set()
    moon_sec, sun_bias, sun_win = _sign_sector_maps()
    ms, ss = astro["astro_moon_sign_name"], astro["astro_sun_sign_name"]
    out = pd.DataFrame(index=astro.index)
    out["sector_moon_sign_match"] = [len(toks & moon_sec.get(s, set())) for s in ms]
    out["sector_sun_bias_match"] = [len(toks & sun_bias.get(s, set())) for s in ss]
    out["sector_sun_winners_match"] = [len(toks & sun_win.get(s, set())) for s in ss]
    retro_cols = [f"astro_retro_{p.lower()}" for p in RETRO_CAPABLE if p.lower() in planets]
    out["sector_linked_planets_retro"] = astro[retro_cols].sum(axis=1) if retro_cols else 0
    return out


# ------------------------------------------------------------------ market context
def market_features(df: pd.DataFrame) -> pd.DataFrame:
    c = df["Close"].astype(float)
    sw = swing_trend_features(df)
    out = pd.DataFrame({"Date": df["Date"].dt.normalize(),
                        "mkt_ret_1": c / c.shift(1) - 1, "mkt_ret_5": c / c.shift(5) - 1,
                        "mkt_ret_20": c / c.shift(20) - 1,
                        "mkt_vol_20": np.log(c / c.shift(1)).rolling(20).std(),
                        "mkt_trend_code": sw["trend_code"].to_numpy()})
    return out.drop_duplicates("Date", keep="last")


# ------------------------------------------------------------------ assemble
def build_ticker(ticker: str, path: Path, df: pd.DataFrame, astro: pd.DataFrame,
                 daily_events: pd.DataFrame, tags: pd.DataFrame, common: list[str],
                 market: pd.DataFrame | None) -> pd.DataFrame:
    df = df.reset_index(drop=True)
    base = df[["Date", "Open", "High", "Low", "Close", "Volume"]].copy()
    base.insert(0, "Ticker", ticker)
    base.insert(1, "asset_type", asset_type(ticker, path))
    base.insert(2, "source_file", path.name)
    day = df["Date"].dt.normalize()
    a = astro.reindex(day)
    a.index = df.index
    parts = [base, price_features(df), swing_trend_features(df), a,
             events_for_bars(df["Date"], daily_events), sector_dynamic(ticker, tags, a)]
    out = pd.concat(parts, axis=1)
    for k, v in sector_static(ticker, tags, common).items():
        out[k] = v
    if market is not None:
        m = market.set_index("Date").reindex(day)
        for col in m.columns:
            out[col] = m[col].to_numpy()
    else:
        for col in ["mkt_ret_1", "mkt_ret_5", "mkt_ret_20", "mkt_vol_20", "mkt_trend_code"]:
            out[col] = np.nan
    out = pd.concat([out, labels(df)], axis=1)
    return out


def _compact(df: pd.DataFrame) -> pd.DataFrame:
    for col in df.columns:
        if df[col].dtype == np.float64 and col not in ("Open", "High", "Low", "Close", "Volume"):
            df[col] = df[col].astype(np.float32)
    return df


def build(out_path: Path = DEFAULT_OUT, data_dir: Path = DATA_DIR, tickers: list[str] | None = None,
          min_bars: int = 60, start_date: str = DEFAULT_START) -> dict:
    files = discover(data_dir)
    if tickers:
        want = {t.upper() for t in tickers}
        keep = want | {MARKET_TICKER}
        files = {t: v for t, v in files.items() if t in keep}
    first_row = pd.Timestamp(start_date)
    start = max(min(df["Date"].min() for _, df in files.values()).normalize(), first_row)
    end = max(df["Date"].max() for _, df in files.values()).normalize()
    eph = load_ephemeris()
    all_days = pd.DatetimeIndex(sorted({d for _, df in files.values() for d in df["Date"].dt.normalize()}))
    astro = astro_table(all_days, eph)
    daily_events = event_counts_by_day(start - pd.Timedelta(days=10), end, eph)
    tags, common = load_sector_tags()
    market = market_features(files[MARKET_TICKER][1]) if MARKET_TICKER in files else None

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    parquet = out_path.suffix == ".parquet"
    if parquet:
        try:
            import pyarrow  # noqa: F401
        except ImportError:
            raise SystemExit("Parquet butuh pyarrow: pip install pyarrow, "
                             "atau pakai --out dataset.csv.gz") from None
    writer, schema, rows, done, skipped = None, None, 0, [], []
    try:
        for t in sorted(files):
            if tickers and t not in want:
                continue
            path, df = files[t]
            if len(df) < min_bars:
                skipped.append(t)
                continue
            frame = build_ticker(t, path, df, astro, daily_events, tags, common, market)
            frame = _compact(frame[frame["Date"] >= first_row].reset_index(drop=True))
            if frame.empty:
                skipped.append(t)
                continue
            if parquet:
                import pyarrow as pa
                import pyarrow.parquet as pq
                table = pa.Table.from_pandas(frame, preserve_index=False)
                if writer is None:
                    schema = table.schema
                    writer = pq.ParquetWriter(out_path, schema, compression="zstd")
                writer.write_table(table.cast(schema))
            else:
                frame.to_csv(out_path, mode="a" if rows else "w", header=not rows, index=False)
            rows += len(frame)
            done.append(t)
            print(f"{t:10s} {len(frame):6d} rows  ({path.name})", file=sys.stderr)
    finally:
        if writer is not None:
            writer.close()
    return {"rows": rows, "tickers": done, "skipped_short": skipped, "out": str(out_path)}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help=".parquet or .csv / .csv.gz")
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--tickers", nargs="*")
    ap.add_argument("--min-bars", type=int, default=60)
    ap.add_argument("--start", default=DEFAULT_START, help="drop rows before this date")
    a = ap.parse_args(argv)
    res = build(a.out, a.data_dir, a.tickers, a.min_bars, a.start)
    print(f"wrote {res['rows']} rows, {len(res['tickers'])} tickers -> {res['out']}"
          + (f"; skipped (too short / no rows after start): {', '.join(res['skipped_short'])}" if res["skipped_short"] else ""))


if __name__ == "__main__":
    main()
