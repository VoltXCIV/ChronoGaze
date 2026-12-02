"""Feature and label builder for the swing prediction model.

Every feature on the row for date t uses only information available at the
close of bar t (no look-ahead). Labels use the final `tag_bars` tags, which
do look ahead by design: they are what we want to predict.

Why swings/trend are recomputed here instead of using `Tag` / `trend_states`:
`find_swings` collapses consecutive same-type candidates into the most
extreme one, so a final SH at bar j can depend on bars far after j. Using the
final tags (or `trend_states` built on them) as features would leak. Here
the same algorithm is run as a stream: a candidate at bar j is known at bar
j+1, and the swing list is snapshotted bar by bar.

Feature groups (column prefixes):
  p_    price / volume of the ticker itself
  sw_   causal swing and trend state
  mkt_  IHSG (IDX Composite) context
  cal_  calendar (day of week, month, day of year)
  sec_  ticker sector tags (from Tag DB.xlsx "IDX Tag")
  astro_ planetary positions, speeds, retrogrades, aspects, moon phase
  match_ ticker-sector x astro rules from Tag DB.xlsx (Moon/Sun/Planet in Sign)
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from shared.csv_loader import load_ohlc_csv
from shared.ephemeris import BODIES, load_ephemeris
from shared.moon_phases import SIGNS, load_moon_db
from shared.swing_detector import TAG_SWING_HIGH, TAG_SWING_LOW, _candidates, denoised_swings, tag_bars
from shared.tag_db import load_idx_tags, load_moon_sign_tags, load_planet_sign_tags
from shared.sun_signs import load_sun_sign_tags

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
TICKER_FILE = re.compile(r"^[A-Z]{4}\.csv$")
INDEX_FILE = "IDX_COMPOSITE, 1D (5).csv"

TOP_SECTOR_TAGS = 30
CLOSE_HOUR_UTC = 9.0             # IDX close ~16:00 WIB


# ---------------------------------------------------------------- labels
# Label sets: name -> (denoise period, horizon). A label is 1 when a swing of
# that kind (from the final, look-ahead swing list) falls on bars t+1..t+horizon.
#   d3h5: Denoised Swing with 3 candles (the swings the app uses for trend),
#         within the next 5 bars. The main target: tradeable swings.
#   r1h1: regular 1-bar swing on the very next bar.
LABEL_SETS = {"d3h5": (3, 5), "r1h1": (1, 1)}


def _window_any(flag: np.ndarray, horizon: int) -> np.ndarray:
    n = len(flag)
    c = np.concatenate([[0], np.cumsum(flag)])
    idx = np.arange(n)
    hi = np.minimum(idx + horizon, n - 1)
    return ((c[hi + 1] - c[np.minimum(idx + 1, n)]) > 0).astype(np.int8)


def add_labels(df: pd.DataFrame) -> pd.DataFrame:
    high, low = df["High"].to_numpy(float), df["Low"].to_numpy(float)
    n = len(df)
    max_h = 1
    for name, (period, horizon) in LABEL_SETS.items():
        sh = np.zeros(n, np.int8)
        sl = np.zeros(n, np.int8)
        for i, kind in denoised_swings(high, low, period):
            (sh if kind == TAG_SWING_HIGH else sl)[i] = 1
        df[f"y_sh_{name}"] = _window_any(sh, horizon)
        df[f"y_sl_{name}"] = _window_any(sl, horizon)
        max_h = max(max_h, horizon, period)
    # the newest bars cannot be labelled reliably: later bars may still
    # create or replace a swing there
    df["label_ok"] = np.arange(n) < n - 4 * max_h
    return df


# ------------------------------------------------- causal swings + trend
def causal_swing_features(high: np.ndarray, low: np.ndarray, close: np.ndarray,
                          atr: np.ndarray) -> dict[str, np.ndarray]:
    """Stream `find_swings`; snapshot the known swing list at every bar."""
    n = len(high)
    cands = {i: (h, l) for i, h, l in _candidates(high, low)}
    points: list[tuple[int, str]] = []
    f = {k: np.full(n, np.nan) for k in (
        "sw_bars_since_sh", "sw_bars_since_sl", "sw_dist_sh_atr", "sw_dist_sl_atr",
        "sw_last_kind", "sw_last_amp_atr", "sw_avg_len4", "sw_trend",
        "sw_hh", "sw_hl", "sw_cand_high_prev", "sw_cand_low_prev")}

    def price(p):
        return high[p[0]] if p[1] == TAG_SWING_HIGH else low[p[0]]

    for t in range(n):
        j = t - 1                       # candidate at j is known once bar j+1 = t exists
        ch = cl = 0
        if j in cands:
            is_high, is_low = cands[j]
            ch, cl = int(is_high), int(is_low)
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
                else:
                    points.append((j, kind))
        f["sw_cand_high_prev"][t] = ch
        f["sw_cand_low_prev"][t] = cl
        if not points:
            continue
        a = atr[t] if atr[t] > 0 else np.nan
        last_sh = next((p for p in reversed(points) if p[1] == TAG_SWING_HIGH), None)
        last_sl = next((p for p in reversed(points) if p[1] == TAG_SWING_LOW), None)
        if last_sh:
            f["sw_bars_since_sh"][t] = t - last_sh[0]
            f["sw_dist_sh_atr"][t] = (close[t] - high[last_sh[0]]) / a
        if last_sl:
            f["sw_bars_since_sl"][t] = t - last_sl[0]
            f["sw_dist_sl_atr"][t] = (close[t] - low[last_sl[0]]) / a
        f["sw_last_kind"][t] = 1 if points[-1][1] == TAG_SWING_HIGH else -1
        if len(points) >= 2:
            f["sw_last_amp_atr"][t] = abs(price(points[-1]) - price(points[-2])) / a
        if len(points) >= 5:
            f["sw_avg_len4"][t] = (points[-1][0] - points[-5][0]) / 4
        recent = points[-8:]
        hs = [high[p[0]] for p in recent if p[1] == TAG_SWING_HIGH][-3:]
        ls = [low[p[0]] for p in recent if p[1] == TAG_SWING_LOW][-3:]
        if len(hs) >= 2:
            f["sw_hh"][t] = np.sign(hs[-1] - hs[-2])
        if len(ls) >= 2:
            f["sw_hl"][t] = np.sign(ls[-1] - ls[-2])
        up = len(hs) == 3 and hs[0] < hs[1] < hs[2] and len(ls) == 3 and ls[0] < ls[1] < ls[2]
        dn = len(hs) == 3 and hs[0] > hs[1] > hs[2] and len(ls) == 3 and ls[0] > ls[1] > ls[2]
        f["sw_trend"][t] = 1 if up else (-1 if dn else 0)
    return f


# ---------------------------------------------------------- price features
def _rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def price_features(df: pd.DataFrame) -> pd.DataFrame:
    o, h, l, c, v = (df[k] for k in ("Open", "High", "Low", "Close", "Volume"))
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14, min_periods=5).mean()
    out = pd.DataFrame(index=df.index)
    lc = np.log(c)
    for n in (1, 2, 3, 5, 10, 20, 60):
        out[f"p_ret_{n}"] = lc - lc.shift(n)
    out["p_natr14"] = atr / c
    out["p_range_atr"] = (h - l) / atr
    out["p_body_atr"] = (c - o) / atr
    rng = (h - l).replace(0, np.nan)
    out["p_close_pos"] = (c - l) / rng
    out["p_upper_wick"] = (h - np.maximum(o, c)) / rng
    out["p_lower_wick"] = (np.minimum(o, c) - l) / rng
    out["p_gap"] = o / pc - 1
    for n in (5, 10, 20, 60):
        hh, ll = h.rolling(n, min_periods=2).max(), l.rolling(n, min_periods=2).min()
        out[f"p_dist_hh{n}_atr"] = (hh - c) / atr
        out[f"p_dist_ll{n}_atr"] = (c - ll) / atr
        out[f"p_pos{n}"] = (c - ll) / (hh - ll).replace(0, np.nan)
    out["p_bars_since_hh20"] = h.rolling(20, min_periods=2).apply(lambda x: len(x) - 1 - np.argmax(x), raw=True)
    out["p_bars_since_ll20"] = l.rolling(20, min_periods=2).apply(lambda x: len(x) - 1 - np.argmin(x), raw=True)
    out["p_rsi14"] = _rsi(c)
    out["p_rsi3"] = _rsi(c, 3)
    for n in (5, 20, 50):
        out[f"p_ma{n}_dist"] = c / c.rolling(n, min_periods=2).mean() - 1
    out["p_vol_ratio20"] = v / v.rolling(20, min_periods=5).mean().replace(0, np.nan)
    out["p_vol_ret20"] = (lc - lc.shift(1)).rolling(20, min_periods=5).std()
    out["p_hi_up"] = (h > h.shift(1)).astype(float)       # today could become an SH
    out["p_lo_dn"] = (l < l.shift(1)).astype(float)
    out["p_inside"] = ((h < h.shift(1)) & (l > l.shift(1))).astype(float)
    up = (c > pc).astype(int)
    grp = (up != up.shift()).cumsum()
    out["p_streak"] = up.groupby(grp).cumcount().add(1) * np.where(up == 1, 1, -1)
    out["p_flat_bar"] = ((h == l) | (v == 0)).astype(float)
    return out, atr


# --------------------------------------------------------- market context
def market_features() -> pd.DataFrame:
    m = load_ohlc_csv(DATA_DIR / INDEX_FILE)
    c, h, l = m["Close"], m["High"], m["Low"]
    lc = np.log(c)
    out = pd.DataFrame({"Date": m["Date"]})
    for n in (1, 5, 20, 60):
        out[f"mkt_ret_{n}"] = (lc - lc.shift(n)).to_numpy()
    out["mkt_pos20"] = ((c - l.rolling(20).min()) / (h.rolling(20).max() - l.rolling(20).min())).to_numpy()
    out["mkt_ma50_dist"] = (c / c.rolling(50).mean() - 1).to_numpy()
    out["mkt_vol20"] = (lc.diff().rolling(20).std()).to_numpy()
    return out


def calendar_features(dates: pd.Series) -> pd.DataFrame:
    d = pd.to_datetime(dates)
    return pd.DataFrame({"cal_dow": d.dt.dayofweek, "cal_month": d.dt.month,
                         "cal_doy": d.dt.dayofyear, "cal_dom": d.dt.day}, index=dates.index)


# ------------------------------------------------------------- astronomy
_J2000 = pd.Timestamp("2000-01-01 12:00:00")
ASPECT_BODIES = ["Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn"]
RETRO_BODIES = ["Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto"]
MAJOR_ASPECTS = np.array([0, 60, 90, 120, 180])


def astro_features(dates: pd.Series, shift_days: float = 0.0) -> pd.DataFrame:
    """Date-level astro features at the IDX close. `shift_days` != 0 builds a
    placebo (sky of another date) for the control experiment."""
    eph = load_ephemeris()
    d = pd.to_datetime(pd.Series(pd.unique(dates))).sort_values().reset_index(drop=True)
    ut = ((d - _J2000) / pd.Timedelta(days=1)).to_numpy() + (CLOSE_HOUR_UTC - 12) / 24 + shift_days
    lon = {b: np.interp(ut, eph["ut"], eph[b]) for b in BODIES}
    spd = {b: (np.interp(ut + 0.5, eph["ut"], eph[b]) - np.interp(ut - 0.5, eph["ut"], eph[b])) for b in BODIES}
    out = {"Date": d}
    for b in BODIES:
        r = np.deg2rad(lon[b] % 360)
        out[f"astro_{b}_sin"], out[f"astro_{b}_cos"] = np.sin(r), np.cos(r)
        out[f"astro_{b}_sign"] = (lon[b] % 360 // 30).astype(int)
    for b in RETRO_BODIES:
        out[f"astro_{b}_speed"] = spd[b]
        out[f"astro_{b}_retro"] = (spd[b] < 0).astype(int)
    out["astro_n_retro"] = sum(out[f"astro_{b}_retro"] for b in RETRO_BODIES)
    phase = (lon["Moon"] - lon["Sun"]) % 360
    out["astro_moon_phase"] = phase
    out["astro_moon_phase_sin"] = np.sin(np.deg2rad(phase))
    out["astro_moon_phase_cos"] = np.cos(np.deg2rad(phase))
    for i, a in enumerate(ASPECT_BODIES):
        for b in ASPECT_BODIES[i + 1:]:
            sep = np.abs((lon[a] - lon[b] + 180) % 360 - 180)
            out[f"astro_sep_{a}_{b}"] = sep
            out[f"astro_orb_{a}_{b}"] = np.min(np.abs(sep[:, None] - MAJOR_ASPECTS[None, :]), axis=1)

    # days since / until new & full moon (event table, WIB dates)
    moon = load_moon_db()
    ev_ut = ((pd.to_datetime(moon["UTC"]) - _J2000) / pd.Timedelta(days=1)).to_numpy()
    for ph in ("NEW", "FULL"):
        e = np.sort(ev_ut[moon["Phase"].to_numpy() == ph])
        k = np.searchsorted(e, ut, side="right")
        prev = e[np.clip(k - 1, 0, len(e) - 1)]
        nxt = e[np.clip(k, 0, len(e) - 1)]
        out[f"astro_days_since_{ph.lower()}"] = ut - prev
        out[f"astro_days_to_{ph.lower()}"] = nxt - ut
    return pd.DataFrame(out), lon


# ------------------------------------------------------------ sector tags
def _norm(s: str) -> str:
    return s.strip().lower()


def sector_table() -> tuple[pd.DataFrame, list[str]]:
    idx = load_idx_tags()
    counts = pd.Series([_norm(t) for r in idx for t in r["tags"]]).value_counts()
    top = counts.index[:TOP_SECTOR_TAGS].tolist()
    rows = []
    for r in idx:
        tags = {_norm(t) for t in r["tags"]}
        row = {"Ticker": r["code"], "sec_tier": "ABCD".find(r["tier"]) if r["tier"] else -1,
               "sec_n_tags": len(tags), "_tags": tags}
        for t in top:
            row["sec_" + re.sub(r"\W+", "_", t)] = int(t in tags)
        rows.append(row)
    return pd.DataFrame(rows).drop_duplicates("Ticker"), top


def match_features(df: pd.DataFrame, lon: dict, date_index: pd.Series) -> pd.DataFrame:
    """Overlap between ticker tags and the sectors the sky 'boosts' per Tag DB.

    df has Ticker, Date, _tags; lon/date_index come from astro_features (date level)."""
    moon_tags = {s: {_norm(t) for t in v.split(";") if t.strip()} for s, v in load_moon_sign_tags().items()}
    sun = load_sun_sign_tags()
    sun_bias = {s: {_norm(t) for t in v["bias"].split(";") if t.strip()} for s, v in sun.items()}
    sun_win = {s: {_norm(t) for t in v["winners"].split(";") if t.strip()} for s, v in sun.items()}
    planets = [p for p in load_planet_sign_tags() if p["signs"]]

    date_pos = pd.Series(np.arange(len(date_index)), index=pd.to_datetime(date_index))
    pos = date_pos.reindex(pd.to_datetime(df["Date"])).to_numpy()
    sign_of = {b: (lon[b] % 360 // 30).astype(int) for b in lon}
    moon_sign = np.array(SIGNS)[sign_of["Moon"][pos]]
    sun_sign = np.array(SIGNS)[sign_of["Sun"][pos]]
    tags = df["_tags"].to_numpy()
    out = pd.DataFrame(index=df.index)
    out["match_moon"] = [len(t & moon_tags[s]) for t, s in zip(tags, moon_sign)]
    out["match_sun_bias"] = [len(t & sun_bias[s]) for t, s in zip(tags, sun_sign)]
    out["match_sun_win"] = [len(t & sun_win[s]) for t, s in zip(tags, sun_sign)]
    total = np.zeros(len(df))
    for p in planets:
        body = p["planet"]
        if body not in lon:
            continue
        in_sign = np.isin(np.array(SIGNS)[sign_of[body][pos]], p["signs"])
        ptags = {_norm(t) for t in p["sector"] + p["commodity"]}
        hit = np.array([len(t & ptags) for t in tags]) * in_sign
        out[f"match_{body.lower()}"] = hit
        total += hit
    out["match_planets_total"] = total
    # Tag DB note: Mercury retrograde boosts gold
    merc = lon["Mercury"]
    merc_retro = (np.gradient(merc) < 0)[pos]
    out["match_mercury_retro_gold"] = np.array(["emas" in t for t in tags]) & merc_retro
    out["match_mercury_retro_gold"] = out["match_mercury_retro_gold"].astype(int)
    return out


# ------------------------------------------------------------ build all
def build_ticker(path: Path) -> pd.DataFrame | None:
    df = load_ohlc_csv(path)
    if len(df) < 200:
        return None
    df = tag_bars(df)
    df = add_labels(df)
    feats, atr = price_features(df)
    sw = causal_swing_features(df["High"].to_numpy(float), df["Low"].to_numpy(float),
                               df["Close"].to_numpy(float), atr.to_numpy(float))
    out = pd.concat([df[["Date", "Open", "High", "Low", "Close", "Volume", "Tag", *[c for c in df.columns if c.startswith("y_")], "label_ok"]],
                     feats, pd.DataFrame(sw, index=df.index)], axis=1)
    out.insert(0, "Ticker", path.stem)
    return out


def build_dataset(tickers: list[str] | None = None,
                  placebo_shift_days: float = 777.0, progress=print) -> pd.DataFrame:
    files = sorted(p for p in DATA_DIR.iterdir() if TICKER_FILE.match(p.name))
    if tickers:
        files = [p for p in files if p.stem in tickers]
    parts = []
    for k, p in enumerate(files):
        try:
            part = build_ticker(p)
        except Exception as e:                       # noqa: BLE001
            progress(f"skip {p.name}: {e}")
            continue
        if part is not None:
            parts.append(part)
        if progress and (k + 1) % 50 == 0:
            progress(f"{k + 1}/{len(files)} tickers")
    data = pd.concat(parts, ignore_index=True)
    data = data.merge(market_features(), on="Date", how="left")
    data = pd.concat([data, calendar_features(data["Date"])], axis=1)

    sec, _ = sector_table()
    data = data.merge(sec, on="Ticker", how="left")
    data["_tags"] = data["_tags"].apply(lambda t: t if isinstance(t, set) else set())
    for c in [c for c in data.columns if c.startswith("sec_")]:
        data[c] = data[c].fillna(-1 if c == "sec_tier" else 0)

    astro, lon = astro_features(data["Date"])
    data = data.merge(astro, on="Date", how="left")
    data = pd.concat([data, match_features(data, lon, astro["Date"])], axis=1)

    # placebo: the same astro + match features computed for a shifted sky
    pa, plon = astro_features(data["Date"], shift_days=placebo_shift_days)
    pa = pa.rename(columns={c: "plc_" + c for c in pa.columns if c != "Date"})
    data = data.merge(pa, on="Date", how="left")
    pm = match_features(data, plon, pa["Date"])
    data = pd.concat([data, pm.add_prefix("plc_")], axis=1)
    return data.drop(columns=["_tags"])
