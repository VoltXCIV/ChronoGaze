"""Trend state of every bar, read from the swing highs and lows (Dow theory).

Step 1 - swing labels. Every swing is compared with the previous swing of the same kind:
  swing high: HH (Higher High) above the previous swing high, LH (Lower High) below it;
  swing low:  HL (Higher Low)  above the previous swing low,  LL (Lower Low)  below it;
  the first swing high / low (nothing to compare with) is H / L;
  a difference within `equal_tolerance_pct` of the previous price is EH (Equal High) / EL
  (Equal Low).

  How "equal" is used: EH / EL are neutral. They neither confirm a trend nor break one:
  an Uptrend or Downtrend that is running stays (a double top in an uptrend is not yet a
  reversal), a new trend needs a real HH + HL or LH + LL pair, and in a range they count as
  mixed labels, i.e. they support Sideways.

Step 2 - trend classification, one state per bar:
  Uptrend     the latest swing high is HH and the latest swing low is HL.
  Downtrend   the latest swing high is LH and the latest swing low is LL.
  Persistence (Dow: a trend persists until a clear reversal occurs): once Uptrend or
              Downtrend, a single swing that goes the other way does not change it; one HL
              inside a run of LH / LL is still a Downtrend. Only the reversal rule ends it.
  Reversal    (`reversal`, default "close"): an Uptrend ends when a bar closes below the last
              confirmed HL; a Downtrend ends when a bar closes above the last confirmed LH.
              "wick" uses the bar's Low / High instead of the Close; "pattern" ends the trend
              only when the opposite HH+HL / LH+LL pair forms (and then turns straight into it).
  Transition  after a reversal, until a new pattern forms from swings at or after the reversal
              bar: a new HH + HL pair gives Uptrend, a new LH + LL pair Downtrend.
  Sideways    while there is no running trend (no trend yet, or Transition): the last
              `lookback_swings` swings (at least one high and one low) have mixed labels (not
              all HH/HL and not all LH/LL) and lie within a horizontal range no wider than
              `max_range_pct` (highest swing high vs lowest swing low). It ends when a bar
              closes more than `boundary_tolerance_pct` beyond the range (-> Transition), when
              a new swing widens the range too much (-> Transition), or when a trend pattern
              forms (-> Uptrend / Downtrend).
  No trend    "" before any of the above.

Step 3 - trendline (trendline()): in an Uptrend, the line through the last two confirmed HL;
  in a Downtrend, the line through the last two confirmed LH. Its slope (% of the first point's
  price per bar) measures the trend's strength, the steeper the stronger; a close on the wrong
  side of the line is a trendline break, an early warning of a reversal.

A swing at bar j is only known (confirmed) once bar j+1 exists (it needs its right-hand
neighbour), so the state at bar i uses swings at bars < i plus bar i's own Close: no look-ahead.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from shared.swing_detector import TAG_SWING_HIGH, TAG_SWING_LOW

UP, DOWN, SIDEWAYS, TRANSITION, NONE = "Uptrend", "Downtrend", "Sideways", "Transition", ""
HH, LH, EH, H = "HH", "LH", "EH", "H"
HL, LL, EL, L = "HL", "LL", "EL", "L"
REVERSAL_RULES = ("close", "wick", "pattern")


@dataclass(frozen=True)
class TrendParams:
    equal_tolerance_pct: float = 0.3      # swings closer than this (% of the previous one) are equal
    lookback_swings: int = 4              # swings that must fit the range for Sideways
    max_range_pct: float = 10.0           # widest range (highest high vs lowest low) still Sideways
    boundary_tolerance_pct: float = 1.0   # close this far beyond the range before Sideways breaks
    reversal: str = "close"               # "close", "wick" or "pattern" (see the module docstring)

    def __post_init__(self):
        if self.reversal not in REVERSAL_RULES:
            raise ValueError(f"reversal must be one of {REVERSAL_RULES}")


DEFAULT = TrendParams()


@dataclass
class Swing:
    bar: int        # bar index of the swing
    kind: str       # TAG_SWING_HIGH or TAG_SWING_LOW
    price: float    # High of a swing high, Low of a swing low
    label: str      # HH / LH / EH / H or HL / LL / EL / L


def _label(kind: str, price: float, prev: float | None, eq_pct: float) -> str:
    high = kind == TAG_SWING_HIGH
    if prev is None:
        return H if high else L
    if prev and abs(price / prev - 1) * 100 <= eq_pct:
        return EH if high else EL
    if price > prev:
        return HH if high else HL
    return LH if high else LL


def swing_labels(tagged: pd.DataFrame, params: TrendParams = DEFAULT) -> list[Swing]:
    """Every swing of `tagged` (Tag, High, Low columns) in bar order, with its HH/LH/... label."""
    data = tagged.reset_index(drop=True)
    tags, high, low = data["Tag"].tolist(), data["High"].tolist(), data["Low"].tolist()
    out: list[Swing] = []
    prev: dict[str, float | None] = {TAG_SWING_HIGH: None, TAG_SWING_LOW: None}
    for j, t in enumerate(tags):
        if t not in (TAG_SWING_HIGH, TAG_SWING_LOW):
            continue
        price = float(high[j] if t == TAG_SWING_HIGH else low[j])
        out.append(Swing(j, t, price, _label(t, price, prev[t], params.equal_tolerance_pct)))
        prev[t] = price
    return out


def _sideways_range(swings: list[Swing], params: TrendParams) -> tuple[float, float] | None:
    """(top, bottom) when the last `lookback_swings` swings make a mixed, narrow range, else None."""
    last = swings[-params.lookback_swings:]
    if len(last) < max(2, params.lookback_swings):
        return None
    highs = [s for s in last if s.kind == TAG_SWING_HIGH]
    lows = [s for s in last if s.kind == TAG_SWING_LOW]
    if not highs or not lows:
        return None
    labels = {s.label for s in last}
    if labels <= {HH, HL} or labels <= {LH, LL}:     # a clean trend run is not mixed
        return None
    top, bottom = max(s.price for s in highs), min(s.price for s in lows)
    if bottom <= 0 or (top / bottom - 1) * 100 > params.max_range_pct:
        return None
    return top, bottom


def analyze(tagged: pd.DataFrame, params: TrendParams = DEFAULT) -> pd.DataFrame:
    """Per bar of `tagged` (output of tag_bars; needs High, Low, Tag, and Close for the "close"
    reversal): the swing label at swing bars ("label"), the trend state ("trend"), and the
    trendline of a running Uptrend / Downtrend ("line", its "slope" in % per bar, and
    "line_break" when the bar closes on the wrong side of it)."""
    data = tagged.reset_index(drop=True)
    n = len(data)
    high, low = data["High"].astype(float).tolist(), data["Low"].astype(float).tolist()
    close = data["Close"].astype(float).tolist() if "Close" in data else [(h + l) / 2 for h, l in zip(high, low)]
    swings = swing_labels(data, params)
    by_bar = {s.bar: s for s in swings}

    labels, states = [""] * n, [NONE] * n
    lines, slopes, breaks = [None] * n, [None] * n, [False] * n
    known: list[Swing] = []
    last_high = last_low = None          # latest swing high / low
    hls: list[Swing] = []                # confirmed HL, oldest first
    lhs: list[Swing] = []                # confirmed LH
    state, since_rev, rng = NONE, -1, None
    btol = params.boundary_tolerance_pct / 100
    for s in swings:
        labels[s.bar] = s.label

    for i in range(n):
        s = by_bar.get(i - 1)                    # the swing at bar i-1 is confirmed at bar i
        if s is not None:
            known.append(s)
            if s.kind == TAG_SWING_HIGH:
                last_high = s
                if s.label == LH:
                    lhs.append(s)
            else:
                last_low = s
                if s.label == HL:
                    hls.append(s)

        # 1) a running trend or range ends on this bar's price
        if state == UP and params.reversal != "pattern" and hls:
            ref = close[i] if params.reversal == "close" else low[i]
            if ref < hls[-1].price:
                state, since_rev = TRANSITION, i
        elif state == DOWN and params.reversal != "pattern" and lhs:
            ref = close[i] if params.reversal == "close" else high[i]
            if ref > lhs[-1].price:
                state, since_rev = TRANSITION, i
        elif state == SIDEWAYS and rng is not None:
            top, bottom = rng
            if close[i] > top * (1 + btol) or close[i] < bottom * (1 - btol):
                state, since_rev, rng = TRANSITION, i, None

        # 2) a newly confirmed swing may start a trend, flip it ("pattern" rule) or make a range
        if s is not None and last_high is not None and last_low is not None:
            up = last_high.label == HH and last_low.label == HL
            down = last_high.label == LH and last_low.label == LL
            fresh = last_high.bar >= since_rev and last_low.bar >= since_rev
            if state in (NONE, TRANSITION, SIDEWAYS) and fresh and (up or down):
                state, rng = (UP if up else DOWN), None
            elif params.reversal == "pattern" and ((state == UP and down) or (state == DOWN and up)):
                state, since_rev = (DOWN if down else UP), i
            elif state in (NONE, TRANSITION, SIDEWAYS):
                r = _sideways_range(known, params)
                if r is not None:
                    state, rng = SIDEWAYS, r
                elif state == SIDEWAYS:              # the range got too wide or lost its mix
                    state, since_rev, rng = TRANSITION, i, None
        states[i] = state

        # 3) trendline of the running trend: the last two confirmed HL (up) or LH (down)
        pts = hls if state == UP else lhs if state == DOWN else []
        if len(pts) >= 2:
            a, b = pts[-2], pts[-1]
            value = a.price + (b.price - a.price) * (i - a.bar) / (b.bar - a.bar)
            lines[i] = value
            slopes[i] = (b.price / a.price - 1) * 100 / (b.bar - a.bar) if a.price else None
            breaks[i] = close[i] < value if state == UP else close[i] > value

    return pd.DataFrame({"label": labels, "trend": states, "line": lines, "slope": slopes,
                         "line_break": breaks})


def trend_states(tagged: pd.DataFrame, params: TrendParams = DEFAULT) -> list[str]:
    """One trend state per bar of `tagged` (output of tag_bars)."""
    return analyze(tagged, params)["trend"].tolist()


def trendline(tagged: pd.DataFrame, params: TrendParams = DEFAULT) -> dict | None:
    """Trendline at the last bar, or None when no Uptrend / Downtrend has two points for one:
    {"trend", "from": (date, price), "to": (date, price), "slope_pct_per_bar", "value", "broken"}."""
    a = analyze(tagged, params)
    if a.empty or a["line"].iloc[-1] is None or pd.isna(a["line"].iloc[-1]):
        return None
    state = a["trend"].iloc[-1]
    data = tagged.reset_index(drop=True)
    want = HL if state == UP else LH
    pts = [s for s in swing_labels(data, params) if s.label == want and s.bar < len(data) - 1][-2:]
    dates = pd.to_datetime(data["Date"]).dt.strftime("%Y-%m-%d").tolist()
    return {"trend": state, "from": (dates[pts[0].bar], pts[0].price), "to": (dates[pts[1].bar], pts[1].price),
            "slope_pct_per_bar": float(a["slope"].iloc[-1]), "value": float(a["line"].iloc[-1]),
            "broken": bool(a["line_break"].iloc[-1])}


def current_trend(tagged: pd.DataFrame, none_as: str = NONE, params: TrendParams = DEFAULT) -> dict:
    """Trend at the last bar of `tagged`, with the date that state began.

    {"trend": "Uptrend" | "Downtrend" | "Sideways" | "Transition" | "", "since": "YYYY-MM-DD" or "",
     "last": "YYYY-MM-DD", "slope": trendline slope in % per bar or None,
     "line_break": the last close broke the trendline} (dates from the "Date" column). Bars with
    no trend are labelled `none_as` (e.g. SIDEWAYS) before the state and its start are read.
    """
    a = analyze(tagged, params)
    states = [s or none_as for s in a["trend"].tolist()]
    if not states:
        return {"trend": NONE, "since": "", "last": "", "slope": None, "line_break": False}
    dates = pd.to_datetime(tagged["Date"]).dt.strftime("%Y-%m-%d").tolist()
    now, i = states[-1], len(states) - 1
    while i > 0 and states[i - 1] == now:
        i -= 1
    slope = a["slope"].iloc[-1]
    return {"trend": now, "since": dates[i] if now else "", "last": dates[-1],
            "slope": None if slope is None or pd.isna(slope) else round(float(slope), 4),
            "line_break": bool(a["line_break"].iloc[-1])}


TREND_DENOISE = 3            # candles merged by Denoised Swing before reading a stock's trend


def stock_trend(df: pd.DataFrame, period: int = TREND_DENOISE) -> dict:
    """Current trend of a stock (OHLC with Date, High, Low, Close), as shown in the Calendar.

    Swings are marked with Denoised Swing (`period` candles), then the trend
    rules above are read; a bar with no trend counts as Sideways. Same dict as
    current_trend().
    """
    from shared.swing_detector import TAG_NONE, denoised_swings

    data = df.reset_index(drop=True).copy()
    tags = [TAG_NONE] * len(data)
    for i, kind in denoised_swings(data["High"].to_numpy(dtype=float), data["Low"].to_numpy(dtype=float), period):
        tags[i] = kind
    data["Tag"] = tags
    return current_trend(data, none_as=SIDEWAYS)
