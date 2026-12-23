"""Fear & Greed Index of the Indonesian stock market, 0 (extreme fear) to 100 (extreme greed), one value per trading day.

Built like CNN's index: seven parts of equal weight, each compared with its own recent past. CNN's put/call ratio and
junk bond spread have no Indonesian counterpart with data, so the rupiah and the appetite for volatile stocks take
their places, and gold stands in for bonds as the safe haven.

Every part is turned into a score by its percentile rank within the last RANK_DAYS trading days: 80 means it is greedier
than on 80% of those days. Only that day and earlier are used, so a past value never changes when new bars arrive, and
gold and the rupiah count with their close of the day before (they close after the BEI does).

Known limit: data/ holds the stocks that are listed today, so breadth in the past misses the ones that were delisted.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

RANK_DAYS, RANK_MIN = 504, 252       # two years to compare with, one year at least
YEAR = 252
MOMENTUM_DAYS = 125
RETURN_DAYS = 20
VOL_DAYS, VOL_MEAN_DAYS = 20, 50
TRADED, SHARE = 200, .3              # risk appetite: the wildest and the calmest 30% of the 200 most traded stocks
PAST_DAYS = 60                       # days that decide which stocks those are
RUPIAH_DAYS = 5                      # median over these days: the rupiah file has false one-day jumps of 3%
MIN_STOCKS = 100                     # fewer stocks than this say nothing about the market
MIN_PARTS = 5                        # an index value needs at least this many of the seven parts
MAX_MOVE = 0.40                      # a larger daily move breaks the BEI limits: an unadjusted corporate action
INDEX, GOLD, RUPIAH = "^JKSE", "XAUUSD", "IDR=X"

FIELDS = ["High", "Low", "Close", "Volume"]

# key: (name, what it measures)
PARTS = {
    "momentum": ("Market momentum", "IHSG against its 125-day average. Far above it is greed."),
    "strength": ("New highs and lows", "Stocks at a 52-week high minus stocks at a 52-week low, as % of all stocks (5-day average)."),
    "breadth": ("Market breadth", "McClellan summation of the value traded in rising against falling stocks."),
    "volatility": ("Volatility", "20-day volatility of IHSG against its 50-day average. Higher than usual is fear."),
    "haven": ("Safe haven demand", "20-day return of IHSG minus that of gold. Gold doing better is fear."),
    "rupiah": ("Rupiah", "20-day change of the rupiah against the US dollar. A falling rupiah is fear."),
    "appetite": ("Risk appetite", "20-day return of the most volatile minus the calmest of the 200 most traded stocks. Volatile stocks doing better is greed."),
}
# (name, first value above the zone)
ZONES = [("Extreme fear", 25), ("Fear", 45), ("Neutral", 55), ("Greed", 75), ("Extreme greed", 101)]


def zone(value: float) -> str:
    """The zone of an index value; "" when there is none."""
    return "" if pd.isna(value) else next(name for name, top in ZONES if value < top)


def score(raw: pd.Series) -> pd.Series:
    """0-100: how much of the last RANK_DAYS days this day's value reaches or beats."""
    return raw.rolling(RANK_DAYS, min_periods=RANK_MIN).rank(pct=True) * 100


def _prices(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, usecols=["Date", "Close"])
    df["Date"] = pd.to_datetime(df["Date"].astype(str).str[:10], format="%Y-%m-%d", errors="coerce")
    return df.dropna(subset=["Date", "Close"]).drop_duplicates("Date", keep="last").set_index("Date").sort_index()


def load_market(data_dir: Path, codes: list[str], holidays=()) -> dict:
    """What compute() needs, from the price files of data/. A stock file that is missing or can't be read is skipped."""
    ihsg = _prices(data_dir / f"{INDEX}.csv")["Close"]
    ihsg = ihsg[~ihsg.index.isin(pd.to_datetime(list(holidays)))]
    frames = {}
    for code in dict.fromkeys(codes):
        try:
            frames[code] = pd.read_csv(data_dir / f"{code}.csv", usecols=["Date", *FIELDS])
        except (OSError, ValueError):
            continue
    wide = {name.lower(): pd.DataFrame(index=ihsg.index, dtype=float) for name in FIELDS}
    if frames:
        # All stocks in one table, so the few thousand different dates are read once instead of once per stock.
        rows = pd.concat(frames.values(), ignore_index=True)
        which = np.repeat(np.arange(len(frames)), [len(f) for f in frames.values()])
        text, dates = pd.factorize(rows["Date"].astype(str).str[:10])
        day = ihsg.index.get_indexer(pd.to_datetime(pd.Series(dates), format="%Y-%m-%d", errors="coerce"))[text]
        keep = (day >= 0) & rows["Close"].notna().to_numpy()
        for name in FIELDS:
            grid = np.full((len(ihsg), len(frames)), np.nan)
            grid[day[keep], which[keep]] = rows[name].to_numpy(dtype=float)[keep]
            wide[name.lower()] = pd.DataFrame(grid, index=ihsg.index, columns=list(frames))
    other = {}
    for name, stem in (("gold", GOLD), ("rupiah", RUPIAH)):
        path = data_dir / f"{stem}.csv"
        other[name] = _prices(path)["Close"] if path.exists() else pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    return {"ihsg": ihsg, **wide, **other}


def _day_before(s: pd.Series, days: pd.DatetimeIndex) -> pd.Series:
    """The last value known before each day."""
    if s.empty:
        return pd.Series(np.nan, index=days)
    return pd.Series(s.reindex(days - pd.Timedelta(days=1), method="ffill").to_numpy(), index=days)


def _change(s: pd.Series, n: int = RETURN_DAYS) -> pd.Series:
    return (s / s.shift(n) - 1) * 100


def raw_parts(m: dict) -> pd.DataFrame:
    """The seven parts in their own units, each with higher = greedier."""
    ihsg, close, volume = m["ihsg"], m["close"], m["volume"].fillna(0)
    days = ihsg.index
    out = pd.DataFrame(index=days)
    out["momentum"] = (ihsg / ihsg.rolling(MOMENTUM_DAYS).mean() - 1) * 100

    full = close.notna() & (close.notna().rolling(YEAR).sum() >= YEAR * .8)
    highs = full & (m["high"] >= m["high"].rolling(YEAR, min_periods=1).max())
    lows = full & (m["low"] <= m["low"].rolling(YEAR, min_periods=1).min())
    n = full.sum(axis=1)
    out["strength"] = ((highs.sum(axis=1) - lows.sum(axis=1)) / n * 100).where(n >= MIN_STOCKS).rolling(5).mean()

    move = close / close.ffill().shift(1) - 1
    move = move.where(move.abs() <= MAX_MOVE)
    value = close * volume
    up, down = value.where(move > 0, 0).sum(axis=1), value.where(move < 0, 0).sum(axis=1)
    net = ((up - down) / (up + down).replace(0, np.nan) * 100).where(move.notna().sum(axis=1) >= MIN_STOCKS)
    osc = net.ewm(alpha=.10, ignore_na=True).mean() - net.ewm(alpha=.05, ignore_na=True).mean()
    out["breadth"] = osc.where(net.notna()).cumsum()

    vol = np.log(ihsg).diff().rolling(VOL_DAYS).std()
    out["volatility"] = -(vol / vol.rolling(VOL_MEAN_DAYS).mean() - 1) * 100
    out["haven"] = _change(ihsg) - _change(_day_before(m["gold"], days))
    out["rupiah"] = -_change(_day_before(m["rupiah"].rolling(RUPIAH_DAYS, min_periods=1).median(), days))

    # The groups are chosen from what was known at the start of the 20 days, not by the rise that is measured.
    traded = value.rolling(PAST_DAYS, min_periods=PAST_DAYS // 2).mean().shift(RETURN_DAYS)
    liquid = traded.where(traded > 0).rank(axis=1, ascending=False) <= TRADED
    wild = move.rolling(PAST_DAYS, min_periods=PAST_DAYS // 2).std().shift(RETURN_DAYS).where(liquid).rank(axis=1, pct=True)
    ret = np.expm1(np.log1p(move).fillna(0).rolling(RETURN_DAYS).sum()).where(close.notna()) * 100
    out["appetite"] = (ret.where(wild > 1 - SHARE).mean(axis=1) - ret.where(wild <= SHARE).mean(axis=1)).where(wild.notna().sum(axis=1) >= MIN_STOCKS)
    return out.replace([np.inf, -np.inf], np.nan)


def compute(m: dict) -> pd.DataFrame:
    """One row per trading day from the first index value on: "ihsg", "index", and per part "<key>" (score) and "<key>_raw"."""
    raw = raw_parts(m)
    scores = raw.apply(score)[list(PARTS)]
    out = pd.concat([m["ihsg"].rename("ihsg"), scores, raw.add_suffix("_raw")], axis=1)
    out.insert(1, "index", scores.mean(axis=1).where(scores.notna().sum(axis=1) >= MIN_PARTS))
    first = out["index"].first_valid_index()
    return out.loc[first:] if first is not None else out.iloc[:0]


def on_bars(index: pd.Series, dates: pd.Series, intraday: bool = False) -> list[float | None]:
    """The index value of every candle: the last one within its day, week or month. An intraday candle gets the value of the
    day before, because a day's value is only known at its close. None where the last value is over ten days older."""
    dates = pd.Series(pd.to_datetime(dates)).reset_index(drop=True)
    index = index.dropna()
    before = dates.dt.normalize() if intraday else dates.shift(-1).fillna(pd.Timestamp("2200-01-01"))
    at = index.index.searchsorted(before.to_numpy(), side="left") - 1
    return [round(float(index.iloc[k]), 1) if k >= 0 and index.index[k] >= day - pd.Timedelta(days=10) else None for k, day in zip(at, dates)]


def after_zones(result: pd.DataFrame, horizons=(20, 60)) -> list[dict]:
    """What IHSG did after the days of each zone, and after any day (the last row): days, separate visits to the zone,
    and per horizon in trading days the mean return, the share that rose and the days that have an outcome."""
    zones = result["index"].map(zone)
    visits = zones.ne(zones.shift())
    later = {h: (result["ihsg"].shift(-h) / result["ihsg"] - 1) * 100 for h in horizons}
    rows = []
    for name in [z for z, _ in ZONES] + ["Any day"]:
        here = zones.ne("") if name == "Any day" else zones.eq(name)
        row = {"zone": name, "days": int(here.sum()), "visits": int((here & visits).sum()) if name != "Any day" else None}
        for h, ret in later.items():
            r = ret[here].dropna()
            row[h] = {"n": len(r), "mean": float(r.mean()) if len(r) else None, "up": float((r > 0).mean() * 100) if len(r) else None}
        rows.append(row)
    return rows
