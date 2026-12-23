"""ChronoGaze chart viewer.

Run:  streamlit run app.py

Shows a price file from data/ (chosen from the ticker label on the chart) as an
interactive candlestick chart drawn with TradingView's open-source Lightweight
Charts library, with the Time Geometry and Astronomy tools below it.
"""
import json
import re
from collections.abc import Sequence
from contextlib import contextmanager
import uuid
from html import escape as html_escape
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from shared.activity_log import distinct as log_distinct, log_event, now_wib, read_log
from shared.auth import (MIN_PASSWORD, ROLE_ADMIN, ROLE_USER, ROLE_VIP, ROLES, client_ip, create_account,
                         is_admin, load_devices, load_users, logout, require_login, reset_device, role_of, roles_of,
                         set_device_lock, set_role, update_account)
from shared import astro_tested, english, universe
from shared import combo_backtest, combo_search
from shared.chart_focus import bar_spans, event_spans
from shared.backtest import (DB_PATH as BACKTEST_DB, KIND_ASPECT, NEXT_MIN_PCT, SIGN_BODIES, SIGNS, TZ_MT5, WIB_OFFSET,
                             bar_timeframe, next_occurrences, run_backtest, save_run, timeframe_label,
                             times_to_wib)
from shared.csv_loader import load_ohlc_csv
from shared.ephemeris import DB_PATH as EPHEMERIS_DB, load_ephemeris
from shared.candle_calendar import (future_candles, future_count, is_intraday,
                                    timeline as candle_timeline)
from shared.market_holidays import (holidays_version, load_ihsg_holidays, parse_dates, save_ihsg_holidays, trades_on_weekends,
                                    trading_bars)
from shared import instruments
from shared.candle_calendar import market_days as market_days_of
from shared.timeframe import TIMEFRAMES, future_period_dates, period_start, resample_ohlc
from shared.numfmt import idn, idn_styler
from shared.moon_phases import EMOJI, load_moon_db, load_sign_sectors, nearest_bar_dates
from shared.tag_db import load_idx_tags, load_moon_sign_tags, load_planet_sign_tags
from shared.tg_backtest import RATIOS as TG_RATIOS, TOP_N as TG_TOP_N, run_tg_backtest
from shared.sun_signs import SYMBOLS as SUN_SYMBOLS, TAG_DB_PATH, load_sun_ingress_db, load_sun_sign_tags, sun_sign_segments
from shared.idx_filter import empty_bars, is_idx_stock, traded_bars
from shared import intraday_collect
from shared.intraday import INTRADAY, load_intraday
from shared.price_update import update_price_file
from shared.tv_data import to_tv
from shared.db_update import SCHEDULE as DB_SCHEDULE, next_slot, progress as db_progress, read_status as db_status,     run_trends, start_scheduler, update_database
from shared.tag_db import load_db_files
from shared.trend_update import (RETRY_MINUTES as TREND_RETRY, SCHEDULE as TREND_SCHEDULE,
                                 progress as trend_progress, read_trends as read_tag_trends,
                                 update_trends as trend_update_run)
from shared.tickers import DEFAULT_TICKER, find_ticker, ticker_list
from shared.version import version_label
from shared.theme import APP_CSS, CSS_VARS, FONT_LINK, MA_COLORS, TOKENS, page_css
from shared import fear_greed_page, parts, sky, table, workspace
from shared.swing_detector import (TAG_SWING_HIGH, TAG_SWING_LOW, denoised_swings, mother_candle_mask,
                                   swing_moves, tag_bars)

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / "cache"
# Supporting tools, each a self-contained HTML page shown in its own tab.
TOOLS = [
    ("Time Geometry", ROOT / "modules" / "time_geometry" / "index.html"),
    ("Astronomy", ROOT / "modules" / "astronomy" / "index.html"),
]
TOOL_HEIGHT = 1100
TABLE_MAX_ROWS = 20_000      # rows of the data table under the chart (Styler limit)
TIME_GEOMETRY_PAGE = TOOLS[0][1]
ASTRONOMY_PAGE = TOOLS[1][1]
# Scripts added to the Astronomy page: the date fields on every view, the rest on the view they are for.
ASTRO_PATCH_DATES = (ASTRONOMY_PAGE.parent / "patch_dates.js").read_text(encoding="utf-8")
ASTRO_PATCH_MOON_SECTORS = (ASTRONOMY_PAGE.parent / "patch_moon_sectors.js").read_text(encoding="utf-8")
ASTRO_PATCH_RETROGRADE = (ASTRONOMY_PAGE.parent / "patch_retrograde.js").read_text(encoding="utf-8")
ASTRO_PATCH_ASPECT_CALENDAR = (ASTRONOMY_PAGE.parent / "patch_aspect_calendar.js").read_text(encoding="utf-8")
# Name and view of the pages of the Astronomy group, in the order of the menu.
ASTRO_VIEWS = [("Calendar", "calendar"), ("Aspect Seeker", "seeker"), ("Retrograde", "retrograde"), ("Event Backtest", "backtest"),
               ("Combo Backtest", "combo"), ("Universe Backtest", "universe"), ("Sky Calculator", "calculator")]


def seeker_swing_payload() -> dict | None:
    """Swing moves of the loaded data, or None when nothing is loaded. The Seeker counts calendar days, so it
    reads the loaded file whatever timeframe the chart shows."""
    if "df" not in st.session_state:
        return None
    df = st.session_state.get("base_df", st.session_state["df"])
    if len(df) < 3:
        return None
    dates = df["Date"].dt.strftime("%Y-%m-%d")
    # The first and last bar can never be swings (a neighbour is missing),
    # so swing status is only known from the 2nd bar to the 2nd-to-last bar.
    return {"name": st.session_state["name"], "first": dates.iloc[1],
            "known_until": dates.iloc[-2], "moves": swing_moves(df)}


def tag_db_mtime() -> float:
    return TAG_DB_PATH.stat().st_mtime if TAG_DB_PATH.exists() else 0.0


@st.cache_data
def moon_sign_tags(mtime: float) -> dict[str, str]:
    """Moon sign -> sectors, from the "Moon in Sign" sheet of Tag DB.xlsx
    (db/moon_sign_sectors.csv when the workbook is missing). `mtime` reloads an edited file."""
    return load_moon_sign_tags() if mtime else load_sign_sectors()


@st.cache_data
def planet_sign_tags(mtime: float) -> list[dict]:
    """Rules from the "Planet in Sign" sheet of Tag DB.xlsx (none if the workbook is missing)."""
    return load_planet_sign_tags() if mtime else []


@st.cache_data
def idx_tags(mtime: float) -> list[dict]:
    """IDX stocks with a liquidity tier, and their tags, from the "IDX Tag" sheet of
    Tag DB.xlsx. Stocks the sheet gives no tier are left out of the web page."""
    return [s for s in load_idx_tags() if s["tier"]] if mtime else []


@st.cache_data(show_spinner=False)
def stock_trends(mtime: float) -> dict[str, dict]:
    """Current trend per code as stored in Tag DB.xlsx by the daily trend update (16:10 WIB,
    shared.trend_update); the Calendar no longer computes trends itself. `mtime` re-reads it."""
    try:
        return read_tag_trends() if mtime else {}
    except Exception:          # workbook mid-save, ...
        return {}


@st.cache_data(show_spinner=False)
def _proven_events(mtime: float) -> dict:
    return astro_tested.calendar_index()


def proven_events() -> dict:
    """Astro Tested Event rows by event, for the Calendar's "Bounce Prediction" (re-read when the file changes)."""
    path = astro_tested.PATH
    try:
        return _proven_events(path.stat().st_mtime if path.exists() else 0.0)
    except Exception:          # file open in Excel mid-save, bad sheet, ...
        return {}


def bei_closed() -> list[str]:
    """BEI holidays for the Calendar, when they apply to the loaded data."""
    if "df" not in st.session_state or not has_bei_holidays(st.session_state["name"], st.session_state["market"]):
        return []
    return [pd.Timestamp(d).strftime("%Y-%m-%d") for d in load_ihsg_holidays()]


def retro_payload() -> dict | None:
    """How the loaded data moved in the retrogrades of Mercury and Venus, from its last Event Backtest."""
    bt = st.session_state.get("backtest")
    if not bt or bt["name"] != st.session_state.get("name") or bt["result"]["retro"].empty:
        return None
    return {"name": bt["name"], "rows": retro_figures(bt["result"]["retro"], report_pip(bt["name"]))}


def astronomy_view(page: str) -> str:
    """The Astronomy page file as one view: calendar, seeker, retrograde or calculator, with the data it needs."""
    mtime = tag_db_mtime()
    data, script = {}, ""
    if page == "seeker":
        data = {"SWINGS": seeker_swing_payload()}
    elif page == "retrograde":
        data, script = {"RETRO": retro_payload()}, ASTRO_PATCH_RETROGRADE
    elif page == "calendar":
        data = {"PLANET_SIGNS": planet_sign_tags(mtime), "MOON_SIGNS": moon_sign_tags(mtime), "SUN_SIGNS": sun_sign_tags(mtime),
                "IDX": idx_tags(mtime), "TRENDS": stock_trends(mtime), "PROVEN": proven_events(), "CLOSED": bei_closed()}
        script = ASTRO_PATCH_ASPECT_CALENDAR
    elif not LIMITED:   # a User's Sky Calculator has no favoured sectors
        data, script = {"SECTORS": moon_sign_tags(mtime)}, ASTRO_PATCH_MOON_SECTORS
    given = f'window.CG_VIEW="{page}";' + "".join(f"window.CHRONOGAZE_{k}={json.dumps(v)};".replace("</", "<\\/") for k, v in data.items())
    html = ASTRONOMY_PAGE.read_text(encoding="utf-8")
    html = html.replace("<style>", f"{page_css('astronomy')}<script>{given}</script>\n<style>", 1)
    return html + f"<script>{ASTRO_PATCH_DATES}</script>" + (f"<script>{script}</script>" if script else "")


# Number of most recent swing highs (and, separately, swing lows) sent to Time Geometry.
TG_LAST_N = 10
# Time Geometry has two calendars: IHSG skips BEI holidays, Global does not.
MARKETS = {"ihsg": "IHSG", "global": "Global"}


# Denoised Swing: the user picks how many candles are merged into one, 1..DENOISE_MAX.
# Every choice is computed up front so the chart can switch without a rerun.
DENOISE_MAX = 30


@st.cache_resource(max_entries=12, show_spinner=False)
def _swing_sets(high: bytes, low: bytes) -> dict[int, list[tuple[int, str]]]:
    """Kept per price series: long intraday data takes seconds, and every click needs it several times.
    The result is shared, so callers must not change it."""
    h, lo = np.frombuffer(high), np.frombuffer(low)
    regular = denoised_swings(h, lo, 1)
    return {p: denoised_swings(h, lo, p, regular) for p in range(1, DENOISE_MAX + 1)}


def swing_sets(df: pd.DataFrame) -> dict[int, list[tuple[int, str]]]:
    """Denoised swings for every period; period 1 is the regular Swing indicator."""
    return _swing_sets(df["High"].to_numpy(dtype=float).tobytes(), df["Low"].to_numpy(dtype=float).tobytes())


def time_geometry_payload(df: pd.DataFrame, name: str, market: str, last_n: int) -> dict:
    """Most recent `last_n` swing highs and lows per swing indicator: "sets"["1"] is the
    regular Swing, "sets"["N"] Denoised Swing with N candles. The Time Geometry page
    picks the set of the indicator switched on in the chart. Daily data gives DD-MM-YY,
    intraday data DD-MM-YY HH:mm.
    "tl": the candle timeline (shared/candle_calendar.py) the page counts distances on:
    the data's candles, then future candles that follow the data's own pattern
    (IHSG also skips the BEI holidays).
    "weekend": the data trades on Saturdays and Sundays (crypto); used by the page's
    day calendar when the timeline is not there."""
    intraday = is_intraday(df["Date"])
    dates = df["Date"].dt.strftime("%d-%m-%y %H:%M" if intraday else "%d-%m-%y").tolist()
    sets, used = {}, []
    for p, pts in swing_sets(df).items():
        picked = {tag: [i for i, k in pts if k == tag][-last_n:] for tag in (TAG_SWING_HIGH, TAG_SWING_LOW)}
        used += picked[TAG_SWING_HIGH] + picked[TAG_SWING_LOW]
        sets[str(p)] = {"high": [dates[i] for i in picked[TAG_SWING_HIGH]],
                        "low": [dates[i] for i in picked[TAG_SWING_LOW]]}
    days = chart_days(df, name, market)   # current trading days: crypto every day, others from recent data
    weekend = bool(days & {5, 6})
    tl = candle_timeline(df["Date"], used, load_ihsg_holidays() if market == "ihsg" else (), weekend=days)
    return {"name": f"{chart_name()} · chart", "market": market, "weekend": weekend,
            "intraday": tl["intraday"], "tf": tl["tf"], "tl": tl, **sets["1"], "sets": sets}


def time_geometry_html() -> str:
    """The Calculator page with the IHSG holidays, the backtest weights and, when data is
    loaded, the chart's swings injected."""
    html = TIME_GEOMETRY_PAGE.read_text(encoding="utf-8").replace("<style>", page_css("time_geometry") + "\n<style>", 1)
    # IHSG holidays come from db/ihsg_holidays.csv; the page has no holiday input.
    html = inject_before_first_script(html, load_ihsg_holidays(), "CHRONOGAZE_HOLIDAYS")
    weights = st.session_state.get("tg_weights")
    if weights:
        html = inject_before_first_script(html, weights, "CHRONOGAZE_WEIGHTS")
    if "df" in st.session_state:
        payload = time_geometry_payload(st.session_state["df"], st.session_state["name"],
                                        st.session_state["market"], TG_LAST_N)
        html = inject_before_first_script(html, payload)
    return html


def inject_before_first_script(html: str, payload: dict, name: str = "CHRONOGAZE_SWINGS") -> str:
    """Define window.<name> before the page's own script runs."""
    data = json.dumps(payload).replace("</", "<\\/")
    return html.replace("<script>", f"<script>window.{name}={data};</script>\n<script>", 1)
LWC_URL = "https://unpkg.com/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js"
CHART_HEIGHT = 640
CHART_PAGE = ROOT / "modules" / "chart" / "chart.html"
CHART_LINES = ROOT / "modules" / "chart" / "lines.js"
CHART_MA = [ROOT / "modules" / "chart" / name for name in ("ma.js", "ma_backtest.js")]
CHART_OSC = [ROOT / "modules" / "chart" / f for f in ("reversal.js", "oscillators.js")]

st.set_page_config(page_title="ChronoGaze", page_icon=str(ROOT / "assets" / "logo-icon.png"), layout="wide")
st.markdown(APP_CSS, unsafe_allow_html=True)


@st.cache_resource
def db_scheduler():
    """Database auto update (12:10 and 16:10 WIB), one background thread per server process."""
    return start_scheduler()


db_scheduler()
auth_user = require_login()   # stops here with the login page until signed in
# Role "User": fewer features. Read on every run, so a role change applies at the next click.
LIMITED = role_of(auth_user) == ROLE_USER
USER_HIDDEN_VIEWS = {"calendar"}                         # not in a User's menu, and refused if reached anyway
ADMIN_VIEWS = {"userlog", "accounts", "database", "holidays"}


def visible_events(df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Backtest events this account may see: a User gets no planet aspects (moon phases and
    stations stay)."""
    if not LIMITED or df is None or "kind" not in df.columns:
        return df
    return df[df["kind"] != KIND_ASPECT]


def view_allowed(view: str) -> bool:
    """Server-side check of a menu view for the signed-in account, whatever way it was reached."""
    if view in ADMIN_VIEWS:
        return is_admin(auth_user)
    return not (LIMITED and view in USER_HIDDEN_VIEWS)


def log_activity(action: str, detail: str = "") -> None:
    """One row in the User Log for the signed-in user."""
    log_event(auth_user, action, detail, client_ip())


def to_chart_records(df: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    """Convert OHLC rows to Lightweight Charts candle + volume records."""
    daily = (df["Date"].dt.normalize() == df["Date"]).all()
    if daily:
        times = df["Date"].dt.strftime("%Y-%m-%d").tolist()
    else:
        # Intraday: wall-clock time as UTC seconds so the axis shows local time.
        times = df["Date"].astype("datetime64[s]").astype("int64").tolist()

    candles, volumes = [], []
    for t, o, h, l, c, v in zip(times, df["Open"], df["High"], df["Low"], df["Close"], df["Volume"]):
        candles.append({"time": t, "open": float(o), "high": float(h), "low": float(l), "close": float(c)})
        volumes.append({
            "time": t,
            "value": float(v),
            "color": TOKENS["up" if c >= o else "down"] + "80",   # half transparent
        })

    return candles, volumes


# How far past today (or past the last bar, if later) the chart extends so
# upcoming new/full moons are visible.
MOON_FUTURE_DAYS = 90


def is_daily(df: pd.DataFrame) -> bool:
    return bool((df["Date"].dt.normalize() == df["Date"]).all())


@st.cache_data(show_spinner=False)
def other_tag_rows(mtime: float) -> list[dict]:
    """Tag DB "Other Tag" rows for shared.instruments (category, Yahoo symbol, optional pip)."""
    return instruments.load_other_tag(TAG_DB_PATH) if mtime else []


def instrument_row(name: str) -> dict | None:
    return instruments.find(name, other_tag_rows(tag_db_mtime()))


def backtest_bars(df: pd.DataFrame, name: str, market: str) -> pd.DataFrame:
    """The bars a backtest reads: an IHSG stock without its empty bars (Open = High = Low = Close and
    volume 0, shared.idx_filter); an index or a global market as it is. The chart keeps every bar."""
    if market != "ihsg" or instruments.category_of(name, instrument_row(name)) == instruments.INDEX:
        return df
    return traded_bars(df)


def empty_bars_note(n: int) -> str:
    return f"{idn(n, '{:,}')} empty bars (Open = High = Low = Close, volume 0) are left out." if n else ""


def market_days(df: pd.DataFrame, name: str, market: str) -> frozenset[int]:
    """The weekdays (0 = Monday ... 6 = Sunday) the market trades now, for future bars and the Time
    Geometry projections: crypto every day; any other ticker the days of its last 12 weeks of data
    (Monday-Friday, or Monday-Saturday for a market that opens on Saturday). Past bars stay as they are."""
    if market != "global":   # IHSG: its own data (an IDX code like LINK is no coin)
        return instruments.recent_trading_days(df["Date"]) or frozenset(range(5))
    return instruments.trading_days(name, instrument_row(name), df["Date"])


def active_tf() -> str:
    """The chart's timeframe button: "" (the loaded file's own), D / W / M, or intraday minutes (INTRADAY)."""
    return st.session_state.get("chart_tf", "")


def chart_name() -> str:
    """"XAUUSD", or "XAUUSD · 5M" when another timeframe is picked: the name the chart, its highlights and
    the Calculator's lines share, so nothing of one timeframe is drawn on another."""
    name, tf = st.session_state["name"], active_tf()
    label = INTRADAY.get(tf) or {"D": "Daily", "W": "Weekly", "M": "Monthly"}.get(tf, "")
    return f"{name} · {label}" if label else name


def chart_days(df: pd.DataFrame, name: str, market: str) -> frozenset[int]:
    """market_days() for the timeframe shown. Daily and longer candles: the loaded file's days (a weekly
    candle is dated on a Sunday). Intraday from TradingView: the days its own candles fall on, in WIB."""
    if active_tf() in INTRADAY:
        recent = df["Date"][df["Date"] > df["Date"].iloc[-1] - pd.Timedelta(days=14)]
        return instruments.recent_trading_days(df["Date"]) or frozenset(int(d) for d in recent.dt.day_of_week)
    return market_days(st.session_state.get("base_df", df), name, market)


def tv_symbol(name: str) -> str | None:
    """The TradingView symbol of a price file of Tag DB; None for an upload or an unlisted file."""
    return ticker_symbols(tag_db_mtime()).get(f"{name}.csv")


def has_bei_holidays(name: str, market: str) -> bool:
    """Whether BEI holidays apply: an Indonesian ticker (by its Tag DB symbol; a file without one by its market).
    For an uploaded file the user's own choice decides, whatever the file is called."""
    if st.session_state.get("uploaded") and name == st.session_state.get("name"):
        return market == "ihsg"
    symbol = tv_symbol(name)
    return symbol.startswith("IDX:") if symbol else market == "ihsg"


def market_weekends(df: pd.DataFrame, name: str, market: str) -> bool:
    """Whether the market trades on Saturday or Sunday now."""
    return bool(market_days(df, name, market) & {5, 6})


def future_bar_dates(df: pd.DataFrame, tf: str = "D", weekend=None) -> list[str]:
    """Empty bars after daily, weekly or monthly data, so future moons and signs have somewhere to sit.

    Daily: on the market's current trading days (`weekend`: a set of weekdays, or a bool; by default
    read from the data), without the BEI holidays for an Indonesian ticker. Weekly: every Sunday. Monthly: every 1st.
    """
    last = df["Date"].iloc[-1]
    end = max(pd.Timestamp.today().normalize(), last) + pd.Timedelta(days=MOON_FUTURE_DAYS)
    if tf in ("W", "M"):
        return [d.strftime("%Y-%m-%d") for d in future_period_dates(last, end, tf)]
    days = market_days_of(weekend) if weekend is not None else instruments.trading_days("", None, df["Date"])
    future = pd.date_range(last + pd.Timedelta(days=1), end, freq="D")
    closed = (set(load_ihsg_holidays())
              if has_bei_holidays(st.session_state.get("name", ""), st.session_state.get("market", "")) else set())
    return [d for d in future[future.day_of_week.isin(list(days))].strftime("%Y-%m-%d") if d not in closed]


@st.cache_data
def sun_ingress_db() -> pd.DataFrame:
    return load_sun_ingress_db()


@st.cache_data
def sun_sign_tags(mtime: float) -> dict:
    """Tags per sign from Tag DB.xlsx; `mtime` makes an edited file reload."""
    return load_sun_sign_tags(TAG_DB_PATH)


def sun_sign_records(df: pd.DataFrame, tf: str = "D", weekend=None) -> tuple[list[dict], dict]:
    """Sun in Sign segments over the chart's bars (incl. empty future bars) + info per sign.

    Segment "from"/"to" are bar indexes on the chart's time axis. A daily bar
    belongs to the sign the Sun is in at 12:00 WIB that day.
    """
    if is_daily(df):
        dates = df["Date"].tolist() + [pd.Timestamp(d) for d in future_bar_dates(df, tf, weekend)]
        times = [d + pd.Timedelta(hours=12) for d in dates]
    else:
        times = df["Date"].tolist()
    segs = sun_sign_segments(times, sun_ingress_db())
    mtime = TAG_DB_PATH.stat().st_mtime if TAG_DB_PATH.exists() else 0.0
    info = {sign: dict(v, symbol=SUN_SYMBOLS[sign]) for sign, v in sun_sign_tags(mtime).items()}
    return segs, info


@st.cache_data
def moon_db() -> pd.DataFrame:
    return load_moon_db()


def moon_records(df: pd.DataFrame, tf: str = "D", weekend=None) -> tuple[list[dict], list[dict]]:
    """Moon series points (incl. empty future bars) and their emoji markers.

    Each new/full moon is drawn on its own date, or on the nearest bar that
    exists: a trading day for past dates, an empty future bar after the data.
    Weekly and monthly candles: on the candle whose week / month holds the moon (a monthly
    candle can hold both). Daily, weekly or monthly data only.
    """
    if not is_daily(df):
        return [], []
    bar_dates = df["Date"].dt.strftime("%Y-%m-%d").tolist()
    future_dates = future_bar_dates(df, tf, weekend)

    db = moon_db()
    last_day = (pd.Timestamp(future_dates[-1]) + (pd.DateOffset(months=1) if tf == "M" else pd.Timedelta(days=6))
                if future_dates and tf in ("W", "M") else None)
    db = db[(db["Date"] >= bar_dates[0]) & (db["Date"] <= (last_day.strftime("%Y-%m-%d") if last_day is not None
                                                            else future_dates[-1] if future_dates else "9999"))]
    if tf in ("W", "M"):
        snapped = period_start(pd.to_datetime(db["Date"]), tf).dt.strftime("%Y-%m-%d").tolist()
    else:
        snapped = nearest_bar_dates(db["Date"].tolist(), bar_dates + future_dates)

    moon_at: dict[str, list] = {}
    for (_, row), at in zip(db.iterrows(), snapped):
        if at is not None:
            moon_at.setdefault(at, []).append(row)
    series = [{"time": d, "value": 0} for d in bar_dates if d in moon_at]
    series += [{"time": d, "value": 0} if d in moon_at else {"time": d} for d in future_dates]
    markers = [{"time": d, "position": "inBar", "color": TOKENS["ink"], "shape": "circle", "size": 0,
                "text": " ".join(EMOJI[r["Phase"]] for r in moon_at[d]),
                "id": f"{moon_at[d][-1]['Phase']}|{moon_at[d][-1]['Local']}"}
               for d in sorted(moon_at)]
    return series, markers


def bt_next_min() -> float:
    """Swing % an event needs to be marked / listed with its next date. Set by the
    input under the chart's "Event Backtest" indicator (sent through the bridge)."""
    return float(st.session_state.get("bt_next_min", NEXT_MIN_PCT))


def backtest_next_marks(name: str) -> list[dict]:
    """Next dates of every event of this data's last backtest (enough samples), for the
    chart, which keeps those at or above its own % input:
    [{"date": "YYYY-MM-DD", "time": "HH:MM", "event", "kind", "pct": 94.7, "samples", "high", "low"}, ...]."""
    bt = st.session_state.get("backtest")
    if not bt or bt["name"] != name or bt.get("next") is None:
        return []
    return [{"date": r.date.strftime("%Y-%m-%d"), "time": r.time.strftime("%H:%M"),
             "event": r.event, "kind": r.kind, "pct": round(float(r.pct_swing), 1), "samples": int(r.samples),
             "high": round(float(r.pct_high)), "low": round(float(r.pct_low))} for r in visible_events(bt["next"]).itertuples()]


def strong_event_dates(summary: pd.DataFrame, min_samples: int) -> pd.DataFrame:
    """Next occurrence (from today, WIB) of every event with at least `min_samples`
    samples; the swing % limit is applied when shown (bt_next_min()).
    Columns of next_occurrences + the event's stats."""
    strong = summary[summary["samples"] >= min_samples]
    if strong.empty:
        return pd.DataFrame(columns=["event", "kind", "time", "date", "pct_swing", "samples", "pct_high", "pct_low"])
    today = (pd.Timestamp.utcnow().tz_localize(None) + pd.Timedelta(hours=7)).normalize()
    nxt = next_occurrences(ephemeris(), strong["event"].tolist(), today)
    return nxt.merge(strong[["event", "pct_swing", "samples", "pct_high", "pct_low"]], on="event")


def chart_timeframe(df: pd.DataFrame) -> tuple[str, str]:
    """(timeframe shown, label of the data's own timeframe). "" = the data as loaded; D/W/M or
    intraday minutes from the chart's buttons (sent through the bridge, kept in st.session_state["chart_tf"])."""
    base = st.session_state.get("base_df", df)
    return active_tf(), "D" if is_daily(base) else timeframe_label(bar_timeframe(base["Date"]))


def report_pip(name: str) -> tuple[float, str] | None:
    """(pip size, rule) for a backtest report of Global-market data, so its price changes read
    "+100 pips (+2,00%)"; None for IHSG or when the report is not of the loaded data."""
    if st.session_state.get("market") != "global" or st.session_state.get("name") != name:
        return None
    df = st.session_state.get("df")
    price = float(df["Close"].iloc[-1]) if df is not None and len(df) else None
    return instruments.pip_size(name, instrument_row(name), price)


def pips_text(pips, pct, pct_fmt: str = "{:+.2f}%") -> str:
    """'+1.234 pips (+2,10%)'; '—' when missing; the % alone when pips is missing."""
    if pct is None or pd.isna(pct):
        return "—"
    if pips is None or pd.isna(pips):
        return idn(pct, pct_fmt)
    return f"{idn(pips, '{:+,.0f}' if abs(pips) >= 10 else '{:+,.1f}')} pips ({idn(pct, pct_fmt)})"


def fear_greed_bars(df: pd.DataFrame, market: str) -> dict:
    """Fear & Greed under the candles, for Indonesian tickers. Kept with the loaded data: values calculated in the background
    meanwhile appear with the next load, so the chart is not drawn again while someone works in it."""
    if market != "ihsg":
        return {"fearGreed": None}
    kept = st.session_state.get("fg_bars")
    if kept is None or kept[0] is not df or kept[1]["fearGreed"] is None:
        kept = st.session_state["fg_bars"] = (df, fear_greed_page.chart_data(DATA_DIR, df["Date"], not is_daily(df)))
    return kept[1]


def render_chart(df: pd.DataFrame, title: str) -> None:
    market = st.session_state.get("market", "ihsg")
    weekend = chart_days(df, st.session_state["name"], market)   # the market's current trading days (set of weekdays)
    tf, native = chart_timeframe(df)
    candles, volumes = to_chart_records(df)
    # Swing indicators: bar indexes per period (1 = regular Swing), drawn by the page.
    sets = swing_sets(df)
    swings = {str(p): [[i, k] for i, k in pts] for p, pts in sets.items()}
    mother = mother_candle_mask(df["High"].to_numpy(dtype=float), df["Low"].to_numpy(dtype=float))
    moon_series, moon_markers = moon_records(df, tf or "D", weekend)
    if not is_daily(df):
        # Intraday: no moon row, but empty future candles that follow the data's own
        # pattern, as far as Time Geometry projects, so its Top 5 lines can be drawn.
        used = [i for pts in sets.values() for tag in (TAG_SWING_HIGH, TAG_SWING_LOW)
                for i in [j for j, k in pts if k == tag][-TG_LAST_N:]]
        holidays = load_ihsg_holidays() if st.session_state.get("market") == "ihsg" else ()
        future = future_candles(df["Date"], future_count(len(df), used), holidays, weekend=weekend)
        moon_series = [{"time": int(t)} for t in future.values.astype("datetime64[s]").astype("int64")]
    sun_segs, sun_info = sun_sign_records(df, tf or "D", weekend)
    payload = json.dumps(
        {"candles": candles, "volumes": volumes, "title": title, "theme": TOKENS, "maColors": MA_COLORS,
         "tickers": [[r["id"], r["name"], r["cat"]] for r in tickers()], "ticker": st.session_state["name"],
         "uploaded": MARKETS[st.session_state["market"]] if st.session_state.get("uploaded") else "",
         "swings": swings, "mother": mother.nonzero()[0].tolist(), "denoiseMax": DENOISE_MAX,
         "moonSeries": moon_series, "moonMarkers": moon_markers,
         "sunSegs": sun_segs, "sunInfo": sun_info, "market": MARKETS[market], "today": f"{now_wib():%Y-%m-%d}",
         "tf": tf or ("D" if native == "D" else ""), "tfNative": native,
         "tfIntraday": INTRADAY if tv_symbol(st.session_state["name"]) else {}, **fear_greed_bars(df, market)}
    ).replace("</", "<\\/")
    html = (CHART_PAGE.read_text(encoding="utf-8")
            .replace("__PAYLOAD__", payload)
            .replace("__LINES__", CHART_LINES.read_text(encoding="utf-8"))
            .replace("__MA__", "\n".join(p.read_text(encoding="utf-8") for p in CHART_MA))
            .replace("__OSCILLATORS__", "\n".join(f.read_text(encoding="utf-8") for f in CHART_OSC))
            .replace("__FONTS__", FONT_LINK)
            .replace("__THEME__", CSS_VARS)
            .replace("__LWC_URL__", LWC_URL))
    components.html(html, height=CHART_HEIGHT)       # the workspace gives the frame its real height


def send_chart_state(focus: dict | None = None) -> None:
    """Tell the chart what the page under it shows. focus = {"label", "spans": [[first, last] ...], "notes": [text ...],
    "sel": index of the clicked row or None}: the candles to mark; None marks nothing. The next dates of the backtest's
    events, their % limit and the open page always go along.

    It travels through sessionStorage ('cg.focus', this browser tab only), so the chart keeps its zoom and is not sent
    again. A changed "sel" makes the chart scroll to that span."""
    marks = backtest_next_marks(st.session_state["name"]) if is_daily(st.session_state["df"]) else []
    payload = json.dumps({"title": chart_name(), "view": st.session_state.get("nav_sel"), "next": marks, "min": bt_next_min(),
                          **(focus or {"spans": []})}).replace("</", "<\\/")
    components.html(f"<script>try {{ sessionStorage.setItem('cg.focus', {json.dumps(payload)}); }} catch (e) {{}}</script>",
                    height=0)
    global focus_sent
    focus_sent = True


# ---------------------------------------------------------------- backtest
TREND_LABEL = {"": "No trend"}


@st.cache_resource
def ephemeris() -> dict:
    return load_ephemeris()


def _dmy(x, time: bool = False) -> str:
    if x is None or x is pd.NaT or (isinstance(x, float) and pd.isna(x)):
        return "—"
    return pd.Timestamp(x).strftime("%d/%m/%y %H:%M" if time else "%d/%m/%y")


# Data time zones an uploaded intraday file's Backtest can shift to WIB (event times are WIB).
TZ_CHOICES = [TZ_MT5] + list(range(-12, 15))


def _tz_label(h) -> str:
    if h == TZ_MT5:
        return "MT5 server, UTC+2/+3 (New York DST)"
    return "UTC+7, WIB" if h == WIB_OFFSET else f"UTC{h:+d}"


def _default_tz(name: str):
    """MetaTrader export names look like XAUUSD_M5_202507100855_202612080310: server time."""
    return TZ_MT5 if re.search(r"_(M|H|D|W|MN)\d+_\d{12}_\d{12}", name, re.I) else WIB_OFFSET


# Backtest form defaults, also used by the backtest that runs by itself when a chart is loaded.
BT_DEFAULTS = {"window": 1, "threshold": 60, "min_samples": 10, "period": 1}


def astro_backtest(df: pd.DataFrame, name: str, market: str, beta: bool, start, end, window: int,
                   threshold: float, min_samples: int, period: int, tz: float) -> dict:
    """Run and save one Astronomy backtest; returns the session-state entry of Backtest.
    `beta`: other than daily candles, so the window counts candles."""
    tf = bar_timeframe(df["Date"]) if beta else None
    # swings come from the whole data set, so Denoised blocks line up with the chart's
    traded = backtest_bars(df, name, market)
    data = swings_tagged(traded, period)
    if tz != WIB_OFFSET:   # candle times to WIB, like the event times
        data = data.assign(Date=times_to_wib(data["Date"], tz))
    result = run_backtest(data, start, end, window, threshold, min_samples, eph=ephemeris(), tf=tf)
    result["meta"]["denoise"] = period
    result["meta"]["empty_bars"] = 0 if traded is df else int(
        (empty_bars(df) & df["Date"].dt.normalize().between(pd.Timestamp(start), pd.Timestamp(end))).sum())
    result["meta"]["tz"] = tz
    result["meta"]["beta"] = beta
    run_id = save_run(result, f"{name} [{timeframe_label(tf)}]" if beta else name, market)
    return {"name": name, "result": result, "run_id": run_id,
            "next": strong_event_dates(result["summary"], min_samples)}


def auto_astro_backtest(df: pd.DataFrame, name: str, market: str) -> None:
    """New chart data: the default Astronomy backtest at the data's timeframe, so its report (and the
    chart's next-event marks) are ready at once."""
    beta = not_daily(df)
    first, last = df["Date"].iloc[0].date(), df["Date"].iloc[-1].date()
    tz = _default_tz(name) if beta and bar_timeframe(df["Date"]) < pd.Timedelta(days=1) else WIB_OFFSET
    try:
        st.session_state["backtest"] = astro_backtest(
            df, name, market, beta, first, last, BT_DEFAULTS["window"], BT_DEFAULTS["threshold"],
            BT_DEFAULTS["min_samples"], BT_DEFAULTS["period"], tz)
    except Exception:   # too little data, ...: the user can still run it by hand
        pass


def not_daily(df: pd.DataFrame) -> bool:
    """Candles other than one per day: intraday, weekly or monthly."""
    return bar_timeframe(df["Date"]) != pd.Timedelta(days=1)


def tf_text(label: str) -> str:
    """timeframe_label() as the app shows it: "5 menit" (also stored with every run) -> "5 minutes"."""
    n, _, unit = label.partition(" ")
    name = {"detik": "second", "menit": "minute", "jam": "hour", "hari": "day", "minggu": "week", "bulan": "month"}.get(unit)
    return f"{n} {name}{'' if n == '1' else 's'}" if name else label


def timeframe_warning(df: pd.DataFrame, most_samples: int | None = None, min_samples: int = 0) -> None:
    """Outside daily candles: the result may not be optimal, or the data is too short to conclude anything
    (no event reached the minimum sample; `most_samples` = the most frequent event's)."""
    if not not_daily(df):
        return
    span = f"{_dmy(df['Date'].iloc[0])} to {_dmy(df['Date'].iloc[-1])}, {idn(len(df), '{:,}')} candles"
    if most_samples is not None and most_samples < min_samples:
        text = (f"<b>Too little data to conclude anything</b> ({span}). The most frequent event happened only {most_samples} times, below the "
                f"minimum of {min_samples} samples, so no event passes. Use the daily timeframe for this backtest.")
    else:
        text = (f"<b>Not on daily candles.</b> 1 candle = {tf_text(timeframe_label(bar_timeframe(df['Date'])))} ({span}). The result may be "
                "less reliable than on a daily chart.")
    parts.html(parts.verdict(text, warn=True), pad=True)


KIND_NAMES = {"Aspek": "Aspect", "Fase bulan": "Moon phase", "Stasiun": "Station", "Masuk rasi": "Enters sign", "Planet in Sign": "Planet in sign"}
CLICK_HINT = "Click a row to see it on the chart."
SIGN_STAY = {"Mars": "1,5 to 2 months (about 7 months when it turns retrograde)", "Jupiter": "1 year", "Saturn": "2,5 years"}
SIGN_SYMBOL = dict(zip(SIGNS, "♈♉♊♋♌♍♎♏♐♑♒♓"))
TREND_NOTE = ("Trend uses swing structure (Dow theory): higher highs and higher lows make an uptrend, lower highs and lower lows a "
              "downtrend. A trend lasts until a reversal: an uptrend ends when a bar closes below its last higher low, a downtrend "
              "when one closes above its last lower high; then it is Transition until a new pattern forms. Sideways means the last 4 "
              "swings are mixed within a 10% range. Swings within 0,3% of each other count as equal. The trend of a bar only uses "
              "swings already formed before it.")
PASSED = lambda ok: ("Passed", 1) if ok else ("—", 0)


def families() -> list[str]:
    """The kinds of report, as tabs: events, retrograde periods, and one per planet in sign."""
    return ["Phases and stations" if LIMITED else "Aspects and phases", "Retrograde", *(f"{b} in sign" for b in SIGN_BODIES)]


def swing_cell(tag, day=None) -> tuple[str, str]:
    """"High 23/12/26" or "Low ..." for a table's swing column; "No swing" without one."""
    if tag not in (TAG_SWING_HIGH, TAG_SWING_LOW):
        return "No swing", ""
    side = "High" if tag == TAG_SWING_HIGH else "Low"
    return (f"{side} {day}" if day else side), side


def time_cell(t, clock: bool = True) -> tuple[str, float | None]:
    return _dmy(t, clock), None if t is None or pd.isna(t) else pd.Timestamp(t).timestamp()


def move_cell(pct, start=None, end=None, pip: tuple[float, str] | None = None) -> tuple[str, float | None]:
    """A price change: "+2,10%", for a Global ticker "+1.234 pips (+2,10%)"."""
    if pct is None or pd.isna(pct):
        return "—", None
    return (pips_text((end - start) / pip[0], pct) if pip and pd.notna(start) and pd.notna(end) else idn(pct, "{:+.2f}%")), float(pct)


def trend_text(x) -> str:
    return "—" if x is None else TREND_LABEL.get(x, x)


@st.fragment
def render_backtest() -> None:
    """Event Backtest: how often a swing came around planet aspects, moon phases, stations, retrograde periods and planets
    in sign. The reports go under the chart; the samples of the chosen one, the coming dates and the settings beside it.

    It runs at the timeframe picked in the chart. Outside daily candles the window counts candles; intraday results have
    no coming dates on the chart. A fragment: choosing a report or a row redraws the two panels, never the chart, which is
    told what to highlight (send_chart_state)."""
    df, name = st.session_state["df"], st.session_state["name"]
    bt = st.session_state.get("backtest")
    if not bt or bt["name"] != name:
        with workspace.under():
            parts.html(parts.note("<b>No result for this data yet.</b> There may be too few bars. Check the test settings beside "
                                  "the chart, then press Run backtest."), pad=True)
        with workspace.side():
            parts.tabs("bt_side0", ["Test settings"])
            with workspace.pane("bt_side"):
                backtest_form(df, name)
        send_chart_state(None)
        return
    result, meta, pip = bt["result"], bt["result"]["meta"], report_pip(name)
    summary, hits = visible_events(result["summary"]), visible_events(result["hits"])
    fam = parts.opened("bt_fam", len(families()))
    if fam == 0:
        report = event_report(summary, hits, bt.get("next"), meta, pip)
    elif fam == 1:
        report = retro_report(result["retro"], pip)
    else:
        report = sign_report(result, SIGN_BODIES[fam - 2], pip)
    full = st.session_state.get("bt_full", False) and fam != 1 and report["samples"] is not None
    with workspace.under():
        if full:
            with parts.head("bt_full", f"{report['label']}, every sample"):
                all_columns_button("Back to the list")
            with workspace.pane("bt_all"):
                draw_samples(report, full=True)
        else:
            parts.tabs("bt_fam", families())
            with workspace.pane("bt_list"):
                backtest_warning(df, meta, summary)
                report["list"]()
                parts.html(parts.note(run_line(bt, summary)), pad=True)
    with workspace.side():
        tab = parts.tabs("bt_side", ["Samples", "Next dates", "Test settings"])
        if tab == 0 and report["samples"] is not None:
            with parts.head("bt_smp", report["label"]):
                if fam != 1:
                    all_columns_button("Show the list" if full else "All columns")
            with workspace.pane("bt_side"):
                parts.html(report["facts"], pad=True)
                draw_samples(report)
        elif tab == 1:
            next_dates(bt.get("next"), meta, on_chart=meta.get("timeframe_min", 1440) >= 1440)
        else:
            with workspace.pane("bt_side"):
                if tab == 2:
                    backtest_form(df, name)
                else:
                    parts.html(parts.note("Nothing to list here."), pad=True)
    focus = None
    if report["samples"] is not None and len(report["samples"]):
        sel = table.chosen(report["key"], range(len(report["samples"])), first=False)
        focus = {**chart_focus((report["label"], report["samples"], sel), meta, df), "notes": report["notes"]}
        st.session_state["smp_state"] = f"sel_{report['key']}"
    send_chart_state(focus)


def all_columns_button(label: str) -> None:
    """Switches the panel under the chart between the list and every column of the chosen row's samples."""
    st.button(label, key=f"bt_full_{label[:4]}", type="tertiary",
              icon=":material/open_in_full:" if label == "All columns" else ":material/arrow_back:",
              on_click=lambda: st.session_state.update(bt_full=not st.session_state.get("bt_full", False)))


def draw_samples(report: dict, full: bool = False) -> None:
    """The samples of a report, newest first: the short table for the side panel, or all columns for the panel under the
    chart. Both share one selection, the row the chart highlights."""
    cols, rows = report["all" if full else "short"]
    n = len(rows)
    table.table(f"{report['key']}{'_all' if full else ''}", cols, rows[::-1], pick=True, first=False, state=report["key"],
                ids=range(n - 1, -1, -1), panel=not full, csv=report["csv"] if full else "", empty="No complete period in this data.")
    parts.html(report["note"], pad=True)


def run_line(bt: dict, summary: pd.DataFrame) -> str:
    m = bt["result"]["meta"]
    beta = m.get("beta", False)
    tz = f"data time zone {_tz_label(m['tz'])}, " if m.get("timeframe_min", 1440) < 1440 and "tz" in m else ""
    pip = report_pip(bt["name"])
    return (f"Run #{bt['run_id']}, {_dmy(m['start'])} to {_dmy(m['end'])}, {idn(m['bars'], '{:,}')} bars"
            + (f" of {tf_text(m['timeframe'])}" if beta else "")
            + f", {idn(m['swings'], '{:,}')} swings ({swing_source_label(m.get('denoise', 1))}), {tz}"
            f"window ±{m['window']} {'candles' if beta else 'days'}, filter ≥{m['threshold']:g}% swing and ≥{m['min_samples']} samples. "
            f"Saved in {BACKTEST_DB.relative_to(ROOT).as_posix()}. {empty_bars_note(m.get('empty_bars', 0))}"
            + (f" Price changes are in pips and percent. 1 pip of {html_escape(bt['name'])}: {html_escape(pip[1])}." if pip else ""))


def backtest_warning(df: pd.DataFrame, meta: dict, summary: pd.DataFrame) -> None:
    timeframe_warning(df, int(summary["samples"].max()) if len(summary) else 0, meta["min_samples"])


def event_report(summary: pd.DataFrame, hits: pd.DataFrame, nxt: pd.DataFrame | None, meta: dict, pip) -> dict:
    """Aspects, moon phases and stations: the list of events and the occurrences of the chosen one."""
    shown = summary.sort_values("passed", ascending=False, kind="stable") if len(summary) else summary
    events, hide = shown["event"].tolist(), [not p for p in shown["passed"]]
    at = {}
    if pip and len(hits):    # Global market: the average change also in pips
        moves = hits.assign(pips=(pd.to_numeric(hits["next_price"]) - pd.to_numeric(hits["price"])) / pip[0])
        at = moves.groupby(["event", "swing"])["pips"].mean().to_dict()

    def average(e, pct, tag):
        return (pips_text(at.get((e, tag)), pct) if pip else idn(pct, "{:+.2f}%"), float(pct)) if pd.notna(pct) else ("—", None)

    def draw_list() -> None:
        rows = [[r.event, KIND_NAMES.get(r.kind, r.kind), parts.num(r.samples), parts.num(r.swings), parts.num(r.pct_swing, "{:.1f}%"),
                 parts.num(r.pct_high, "{:.1f}%"), parts.num(r.pct_low, "{:.1f}%"), average(r.event, r.avg_move_high, TAG_SWING_HIGH),
                 average(r.event, r.avg_move_low, TAG_SWING_LOW), parts.num(r.lift, "{:.2f}×"), PASSED(r.passed)]
                for r in shown.itertuples()]
        table.table("bt_ev", EVENT_COLS, rows, ids=events, pick=True, extra=hide, more="Show events that did not pass",
                    csv=f"{st.session_state['name']} events", info=parts.metrics([
                        ("Event types tested", idn(len(summary), "{:,}")), ("Events tested", idn(int(summary["samples"].sum()), "{:,}")),
                        ("Passed the filter", idn(int(summary["passed"].sum()), "{:,}"), "", True)]),
                    empty="No event passes the filter. Lower the minimum % swing or samples in Test settings.")
        parts.html(parts.note("% high and % low are shares of the swings that happened. Average high → low runs from a swing high to the "
                              "next swing low, average low → high from a swing low to the next swing high. Lift compares with an ordinary "
                              "day."), pad=True)
    i = table.chosen("bt_ev", events, extra=hide)
    if i is None:
        return {"label": "", "samples": None, "list": draw_list}
    e = shown.iloc[i]
    occ = hits[hits["event"] == e["event"]].reset_index(drop=True)
    clock = meta.get("timeframe_min", 1440) < 1440
    moves = [move_cell(o.pct, o.price, o.next_price, pip) for o in occ.itertuples()]
    full = [[time_cell(o.time), swing_cell(o.swing), time_cell(o.swing_date, clock), parts.num(o.price, "{:,.2f}"),
             time_cell(o.next_date, clock), parts.num(o.next_price, "{:,.2f}"), move, parts.num(o.bars)]
            for o, move in zip(occ.itertuples(), moves)]
    short = [[time_cell(o.time), swing_cell(o.swing, _dmy(o.swing_date)), move] for o, move in zip(occ.itertuples(), moves)]
    coming = nxt[nxt["event"] == e["event"]] if nxt is not None and len(nxt) else ()
    days = (coming["date"].iloc[0] - today_wib()).days if len(coming) else None
    return {"label": e["event"], "key": slug("smp", e["event"]), "samples": occ, "list": draw_list, "csv": f"{st.session_state['name']} {e['event']}",
            "short": ([table.col("Event (WIB)"), table.col("Swing", "swing"), table.col("Change", "sign")], short),
            "all": ([table.col("Event (WIB)"), table.col("Swing", "swing"), table.col("Swing date"), table.col("Swing price", "num"),
                     table.col("Next swing"), table.col("Next price", "num"), table.col("Change", "sign"), table.col("Bars", "num")], full),
            "notes": [f"{s[1][0]}{'' if s[2][0] == '—' else ', then ' + s[2][0]}" for s in short],
            "facts": parts.facts([
                ("Swing rate", f'<b class="cg-au cg-big">{idn(e["pct_swing"], "{:.1f}%")}</b>'),
                ("Samples", f"{idn(e['swings'], '{:,}')} swings in {idn(e['samples'], '{:,}')}"),
                ("High / low", f"{parts.num(e['pct_high'], '{:.1f}%')[0]} / {parts.num(e['pct_low'], '{:.1f}%')[0]}"),
                ("Average high → low", parts.signed(*average(e["event"], e["avg_move_high"], TAG_SWING_HIGH))),
                ("Average low → high", parts.signed(*average(e["event"], e["avg_move_low"], TAG_SWING_LOW))),
                ("Lift over an ordinary day", parts.num(e["lift"], "{:.2f}×")[0]),
                ("Next date", f"{_dmy(coming['time'].iloc[0], True)}, in {days} days" if len(coming)
                 else "—" if e["samples"] < meta["min_samples"] or nxt is None else f"Beyond {NEXT_YEARS} years")]),
            "note": parts.note(f"{idn(len(occ), '{:,}')} occurrences tested, {idn(int((occ['swing'] != '').sum()), '{:,}')} with a swing. Those "
                               f"without a swing still count as samples. {CLICK_HINT}")}


def slug(*words) -> str:
    """The words as one key for a widget."""
    return re.sub(r"\W+", "_", "_".join(str(w) for w in words))


EVENT_COLS = [table.col("Event"), table.col("Kind", "mute"), table.col("Samples", "num", "How often this event happened and was tested."),
              table.col("Swings", "num", "Occurrences with a swing inside the window."), table.col("% swing", "bar"),
              table.col("% high", "num", "Share of swing highs among the swings that happened."),
              table.col("% low", "num", "Share of swing lows among the swings that happened."),
              table.col("Avg high → low", "sign", "Average change from a swing high to the next swing low."),
              table.col("Avg low → high", "sign", "Average change from a swing low to the next swing high."),
              table.col("Lift", "num", "% swing compared with an ordinary day. Above 1 means more often than chance."), table.col("Passed", "ok")]
NEXT_YEARS = 3               # how far next_occurrences looks ahead


def today_wib() -> pd.Timestamp:
    return (pd.Timestamp.utcnow().tz_localize(None) + pd.Timedelta(hours=WIB_OFFSET)).normalize()


def period_tables(g: pd.DataFrame, pip, first: Sequence = (), last: Sequence = (), clock: bool = True) -> tuple[list, list]:
    """(short, all) tables of stays or retrograde periods. `first` / `last`: more columns as (column, cells) pairs, put
    before and after those every period has."""
    open_ = _open_col(g)
    moves = [move_cell(p, a, b, pip) for p, a, b in zip(g["change_pct"], open_, g["close_end"])]
    base = [(table.col("Start (WIB)"), [time_cell(t) for t in g["start"]]), (table.col("End (WIB)"), [time_cell(t) for t in g["end"]]),
            (table.col("Bars", "num"), [parts.num(b) for b in g["bars"]]), (table.col("First open", "num"), [parts.num(x, "{:,.2f}") for x in open_]),
            (table.col("Last close", "num"), [parts.num(x, "{:,.2f}") for x in g["close_end"]]), (table.col("Change", "sign"), moves)]
    trend = [(table.col("Trend start", "trend"), [trend_text(t) for t in g["trend_start"]]),
             (table.col("Trend end", "trend"), [trend_text(t) for t in g["trend_end"]])]
    whole = [*first, *base, *(p for p in last if p[0]["n"].startswith("Swing")), *trend, *(p for p in last if not p[0]["n"].startswith("Swing"))]
    short = [*first, (table.col("Start"), [time_cell(t, clock) for t in g["start"]]), base[2], base[5]]
    turn = lambda pairs: ([c for c, _ in pairs], [list(r) for r in zip(*(cells for _, cells in pairs))])
    return turn(short), turn(whole)


def period_notes(g: pd.DataFrame, pip) -> list[str]:
    return [f"{move_cell(p, a, b, pip)[0]} in {n} {'bar' if n == 1 else 'bars'}"
            for p, a, b, n in zip(g["change_pct"], _open_col(g), g["close_end"], g["bars"])]


CHANGED = lambda g: (table.col("Trend changed"), ["Yes" if x else "No" for x in g["trend_changed"]])


def retro_report(retro: pd.DataFrame, pip) -> dict:
    """Every retrograde period of Mercury and Venus that lies whole inside the data."""
    if retro.empty:
        return {"label": "", "samples": None,
                "list": lambda: parts.html(parts.note("No complete retrograde period in this range."), pad=True)}
    old = "open_start" not in retro.columns
    retro = retro.reset_index(drop=True)
    planets = retro["planet"].unique().tolist()
    short, whole = period_tables(retro, pip, first=[(table.col("Planet"), retro["planet"].tolist())], clock=False, last=[
        (table.col("Trend path", "trend"), [" → ".join(trend_text(x) for x in p) for p in retro["trend_path"]]), CHANGED(retro)])
    report = {"label": "Mercury and Venus retrograde" if len(planets) > 1 else f"{planets[0]} retrograde", "key": "smp_retro",
              "samples": retro, "short": short, "all": whole, "csv": f"{st.session_state['name']} retrograde", "notes": [
                  f"{p}: {n}" for p, n in zip(retro["planet"], period_notes(retro, pip))],
              "note": parts.note(f"Change runs from the Open of the first bar to the Close of the last bar. {CLICK_HINT}"),
              "facts": parts.metrics(retro_figures(retro, pip), "one")}

    def draw_list() -> None:
        if old:
            parts.html(parts.verdict("This is an older run that measured from Close to Close. Run the backtest again to measure from "
                                     "Open to Close.", warn=True), pad=True)
        draw_samples({**report, "note": parts.note(f"Change runs from the Open of the first bar to the Close of the last bar. {CLICK_HINT} "
                                                   f"{TREND_NOTE} The path shows every trend passed inside the period.")}, full=True)
    return {**report, "list": draw_list}


def retro_figures(retro: pd.DataFrame, pip) -> list[tuple]:
    out = []
    for planet in retro["planet"].unique():
        g = retro[retro["planet"] == planet]
        avg = g["change_pct"].mean()
        shown = pips_text(((g["close_end"] - _open_col(g)) / pip[0]).mean(), avg) if pip else idn(avg, "{:+.2f}%")
        share = lambda x: f"{100 * x.mean():.0f}%"
        out.append((f"{planet} ℞, {len(g)} periods, average change", parts.signed(shown, avg),
                    f"Up {share(g['change_pct'] > 0)}, down {share(g['change_pct'] < 0)}, trend changed in {share(g['trend_changed'])}"))
    return out


SIGN_COLS = [table.col("Sign"), table.col("Periods", "num", "⚠ marks fewer periods than the minimum samples."), table.col("Bars / period", "num"),
             table.col("Avg change", "sign"), table.col("Median", "sign"), table.col("% up", "num"), table.col("% down", "num"),
             table.col("Swing H / L", "num"), table.col("Trend changed", "num"),
             table.col("Entry samples", "num", "The moment the planet enters the sign, judged like any other event."),
             table.col("% swing on entry", "num"), table.col("High / low on entry", "num"), table.col("Lift on entry", "num"), table.col("Passed", "ok")]


def sign_report(result: dict, body: str, pip) -> dict:
    """One planet in the twelve signs, and its stays in the chosen sign."""
    nothing = lambda text: {"label": "", "samples": None, "list": lambda: parts.html(parts.note(text), pad=True)}
    summ, meta = result.get("sign_summary"), result["meta"]
    if summ is None or body not in set(summ["planet"]):
        return nothing(f"This run is older than {body} in sign. Run the backtest again to include it.")
    summ, stays = summ[summ["planet"] == body], result["signs"]
    stays = stays[stays["planet"] == body] if len(stays) else stays
    if summ["periods"].sum() == 0:
        stay = SIGN_STAY.get(body)
        return nothing(f"No complete period of {body} in a sign in this range."
                       + (f" {body} stays about {stay} in one sign, and the data must contain both its entry and its exit." if stay else ""))
    min_n, signs = int(meta["min_samples"]), summ["sign"].tolist()
    mean_p = med_p = {}
    if pip and len(stays):
        by = ((stays["close_end"] - stays["open_start"]) / pip[0]).groupby(stays["sign"])
        mean_p, med_p = by.mean().to_dict(), by.median().to_dict()
    change = lambda r, col, p: (pips_text(p.get(r["sign"]), r[col]) if p else idn(r[col], "{:+.2f}%"), float(r[col])) if pd.notna(r[col]) else ("—", None)

    def draw_list() -> None:
        rows = []
        for i, (_, r) in enumerate(summ.iterrows()):
            few = r["periods"] < min_n
            entry = "—" if pd.isna(r["ingress_pct_high"]) else f"{idn(r['ingress_pct_high'], '{:.0f}')} / {idn(r['ingress_pct_low'], '{:.0f}')}"
            rows.append([(f"{SIGN_SYMBOL[r['sign']]}\ufe0e {r['sign']}", i), (("⚠ " if few else "") + idn(r["periods"], "{:,}"), int(r["periods"])),
                         parts.num(r["avg_bars"], "{:.1f}"), change(r, "avg_change", mean_p), change(r, "median_change", med_p),
                         parts.num(r["pct_up"], "{:.0f}%"), parts.num(r["pct_down"], "{:.0f}%"),
                         (f"{r['swings_high']} / {r['swings_low']}", int(r["swings_high"])), parts.num(r["pct_trend_changed"], "{:.0f}%"),
                         parts.num(r["ingress_samples"]), parts.num(r["ingress_pct_swing"], "{:.1f}%"),
                         (entry, None if entry == "—" else float(r["ingress_pct_high"])), parts.num(r["ingress_lift"], "{:.2f}×"),
                         PASSED(r["ingress_passed"])])
        figures = [("Periods tested", idn(int(summ["periods"].sum()), "{:,}"), f"{idn(stays['days'].mean(), '{:.1f}')} days each on average")]
        best = summ.dropna(subset=["avg_change"])
        if len(best):
            for word, r in (("Best", best.loc[best["avg_change"].idxmax()]), ("Worst", best.loc[best["avg_change"].idxmin()])):
                figures.append((f"{word} average, {r['sign']}", change(r, "avg_change", mean_p)[0], f"{r['periods']} periods"))
        table.table(f"bt_sign_{body}", SIGN_COLS, rows, ids=signs, pick=True, csv=f"{st.session_state['name']} {body} in sign",
                    info=parts.metrics(figures))
        unit = "candles" if meta.get("beta") else "days"
        rule = ("A daily bar belongs to the sign {b} is in at 12:00 WIB" if meta.get("timeframe_min", 1440) == 1440
                else "A candle belongs to the sign {b} is in at its middle (WIB)").format(b=body)
        parts.html(parts.note(f"Click a sign to list its periods and see them on the chart. The entry columns judge the moment {body} enters the "
                              f"sign like any other event: is there a swing within ±{meta['window']} {unit}? Passed means it meets the minimum % swing "
                              "and samples. Change runs from the Open of the first bar to the Close of the last. "
                              f"{rule}; periods without a trading bar, such as the Moon over a weekend, are left out. ⚠ means fewer than {min_n} "
                              "periods, so the result is less reliable."), pad=True)
    i = table.chosen(f"bt_sign_{body}", signs)
    r = summ.iloc[i]
    g = stays[stays["sign"] == r["sign"]].reset_index(drop=True)
    short, whole = period_tables(g, pip, last=[
        (table.col("Swing H / L", "num"), [(f"{h} / {l}", int(h)) for h, l in zip(g["swings_high"], g["swings_low"])]), CHANGED(g)])
    lift = parts.num(r["ingress_lift"], "{:.2f}×")[0]
    return {"label": f"{body} in {r['sign']}", "key": slug("smp", body, r["sign"]), "samples": g, "list": draw_list, "short": short, "all": whole,
            "csv": f"{st.session_state['name']} {body} in {r['sign']}", "notes": period_notes(g, pip),
            "facts": parts.facts([
                ("Average change", f'<b class="cg-big">{parts.signed(*change(r, "avg_change", mean_p))}</b>'),
                ("Median change", parts.signed(*change(r, "median_change", med_p))),
                ("Periods", f"{idn(r['periods'], '{:,}')}, {parts.num(r['avg_bars'], '{:.1f}')[0]} bars each"),
                ("Up / down", f"{parts.num(r['pct_up'], '{:.0f}%')[0]} / {parts.num(r['pct_down'], '{:.0f}%')[0]}"),
                ("Swing highs / lows", f"{r['swings_high']} / {r['swings_low']}"),
                ("Trend changed", parts.num(r["pct_trend_changed"], "{:.0f}%")[0]),
                ("Swing on entry", f"{parts.num(r['ingress_pct_swing'], '{:.1f}%')[0]} of {r['ingress_samples']} entries"), ("Lift on entry", lift)]),
            "note": parts.note(f"{CLICK_HINT} {TREND_NOTE}")}


def next_dates(nxt: pd.DataFrame | None, meta: dict, on_chart: bool) -> None:
    """The coming date of every event whose swing rate reaches the limit; the chart marks the same ones."""
    st.session_state["bt_limit"] = bt_next_min()
    with parts.body("bt_limit"):
        st.number_input("Events with swing of at least (%)", min_value=0.0, max_value=100.0, step=5.0, format="%g", key="bt_limit",
                        on_change=lambda: st.session_state.update(bt_next_min=float(st.session_state["bt_limit"])))
    with workspace.pane("bt_side"):
        note = ('The same limit as "Next events" on the chart, where these dates are marked ◆. ' if on_chart
                else "Results of an intraday timeframe are not marked on the chart. ")
        note += (f"Only events with at least {meta['min_samples']} samples. The search covers the next {NEXT_YEARS} years; each event shows its "
                 "first date.")
        if nxt is None:
            parts.html(parts.note("Run the backtest again to work out the coming dates."), pad=True)
            return
        nxt = visible_events(nxt)
        nxt, today = nxt[nxt["pct_swing"] >= bt_next_min()], today_wib()
        rows = "".join(
            f'<div class="cg-li"><b><span class="cg-ev">◆</span> {_dmy(r.time, True)}</b><b class="cg-ev">{idn(r.pct_swing, "{:.1f}%")}</b>'
            f'<span>{html_escape(r.event)} <span class="cg-mu">{KIND_NAMES.get(r.kind, r.kind)}</span></span><span class="cg-mu">in {idn((r.date - today).days, "{:,}")} days</span>'
            f'<span class="cg-mu cg-sm">High {idn(r.pct_high, "{:.0f}")}% / low {idn(r.pct_low, "{:.0f}")}%</span><span class="cg-mu cg-sm">{r.samples} samples</span></div>'
            for r in nxt.itertuples())
        parts.html(rows or parts.note(f"No event reaches {idn(bt_next_min(), '{:g}')}% swing in this run. Lower the limit."), pad=not rows)
        parts.html(parts.note(note), pad=True)


def backtest_form(df: pd.DataFrame, name: str) -> None:
    """The settings of the test. They start from the last run on this data."""
    beta, tf = not_daily(df), bar_timeframe(df["Date"])
    intraday = tf < pd.Timedelta(days=1)
    first, last = df["Date"].iloc[0].date(), df["Date"].iloc[-1].date()
    ukey = f"{name}_{active_tf()}_{first}_{last}"   # the form starts afresh for another timeframe
    kept = {**BT_DEFAULTS, "start": first, "end": last, "tz": _default_tz(name), **st.session_state.get("bt_kept", {}).get(ukey, {})}
    unit = "candles" if beta else "days"
    with parts.body("bt_form"):
        if beta:
            parts.html(parts.note(f"This follows the chart's timeframe: <b>1 candle = {tf_text(timeframe_label(tf))}</b>. The window, trend and "
                                  "periods count these candles, so the result cannot be compared with a daily one."
                                  + ("" if intraday else " A window of ±1 candle already covers 3 whole candles, so a high % swing is normal; "
                                     "look at the Lift column.")))
        with st.form(f"bt_form_{ukey}"):
            c = st.columns(2)
            start = c[0].date_input("From", value=kept["start"], min_value=first, max_value=last, format="DD/MM/YYYY")
            end = c[1].date_input("To", value=kept["end"], min_value=first, max_value=last, format="DD/MM/YYYY")
            c = st.columns(2)
            period = int(c[0].number_input("Denoised swing (candles)", min_value=1, max_value=DENOISE_MAX, value=kept["period"], step=1,
                                           help="1 is the ordinary swing. A larger number leaves out small swings: only those that remain after every N "
                                                "candles are merged into one count. The trend is read from the same swings."))
            window = c[1].number_input(f"Time window (± {unit})", min_value=0, max_value=500 if beta else 10, value=kept["window"], step=1,
                                       help="A swing counts when it falls within this many " + unit + " of the event. 0 means the event's own bar only.")
            c = st.columns(2)
            threshold = c[0].number_input("Minimum % swing", min_value=0, max_value=100, value=kept["threshold"], step=5,
                                          help="An event passes when at least this share of its occurrences had a swing.")
            min_samples = c[1].number_input("Minimum samples", min_value=1, max_value=1000, value=kept["min_samples"], step=1,
                                            help="An event that happened less often does not pass.")
            tz = WIB_OFFSET
            if intraday and active_tf() not in INTRADAY:   # an uploaded file; TradingView's are WIB already
                tz = st.selectbox("Time zone of the data", TZ_CHOICES, index=TZ_CHOICES.index(kept["tz"]), format_func=_tz_label, help=TZ_HELP)
            run = st.form_submit_button("Run backtest", type="primary", icon=":material/play_arrow:", width="stretch")
        parts.html(parts.note(f"Data available from {_dmy(first)} to {_dmy(last)}. Every run is saved in {BACKTEST_DB.relative_to(ROOT).as_posix()}."))
        if not run:
            return
        log_activity("Astronomy Backtest", f"{name} · {start:%d/%m/%y}–{end:%d/%m/%y}" + (f" · {timeframe_label(tf)}" if beta else ""))
        if end <= start:
            st.error("The end date must be after the start date.")
            return
        with loading("Building the planet position database (once, about 1 minute)…" if not EPHEMERIS_DB.exists() else "Running the backtest…"):
            try:
                st.session_state["backtest"] = astro_backtest(df, name, st.session_state["market"], beta, start, end, window, threshold,
                                                              min_samples, period, tz)
            except Exception as exc:
                st.error(f"The backtest failed: {exc}")
                return
        st.session_state.setdefault("bt_kept", {})[ukey] = {"start": start, "end": end, "period": period, "window": window,
                                                            "threshold": threshold, "min_samples": min_samples, "tz": tz}
        st.session_state["tab_bt_side"] = 0
        st.rerun(scope="app")


TZ_HELP = ("The clock used in the file. Events are in WIB, so candle times are moved to WIB before they are matched. Yahoo data of BEI "
           "stocks is WIB already. MetaTrader 5 exports (such as XAUUSD_M5_…) use the broker's server time; most brokers run on New York "
           "time + 7 hours (UTC+3 in the US summer, UTC+2 in winter).")


def _open_col(df: pd.DataFrame) -> pd.Series:
    # runs saved before the switch to Open -> Close only have close_start
    return df["open_start"] if "open_start" in df.columns else df["close_start"]


def chart_focus(pick: tuple[str, pd.DataFrame, int | None], meta: dict, df: pd.DataFrame) -> dict:
    """The open report's samples as chart spans: the bars of each stay or retrograde period, or the
    candles tested around each occurrence of an event."""
    label, rows, sel = pick
    tz = meta.get("tz", WIB_OFFSET)
    wib = df["Date"] if tz == WIB_OFFSET else times_to_wib(df["Date"], tz)
    if "bar_start" in rows.columns:
        spans = bar_spans(df["Date"], wib, rows["bar_start"], rows["bar_end"])
    else:
        spans = event_spans(df["Date"], wib, rows["time"], int(meta["window"]),
                            pd.Timedelta(minutes=meta.get("timeframe_min", 1440)))
    return {"label": label, "sel": sel, "spans": spans}


# ---------------------------------------------------------------- combination backtest
COMBO_MAX = 4                # conditions in one combination
COMBO_START = ["Moon in Sagittarius", "Sun in Taurus"]
COMBO_KINDS = [combo_backtest.KIND_SIGN, combo_backtest.KIND_RETRO, combo_backtest.KIND_PHASE, combo_backtest.KIND_ASPECT]
COMBO_TARGETS = {"swing": "Swing (high or low)", "high": "Swing high", "low": "Swing low", "change": "Unusual price change"}
COMBO_ROWS = 100             # candidates listed
COMBO_DEFAULTS = {"combo_kinds": COMBO_KINDS, "combo_target": "swing", "combo_three": False,
                  "combo_names": COMBO_START, "combo_orb": 3.0, "combo_phase": 1.0, "combo_period": BT_DEFAULTS["period"],
                  "combo_window": 0, "combo_min": BT_DEFAULTS["min_samples"]}
COMBO_NEXT = 5               # upcoming occurrences listed


@st.cache_data(show_spinner=False)
def combo_conditions() -> dict[str, str]:
    return combo_backtest.possible_conditions(ephemeris())


@st.cache_data(show_spinner=False, max_entries=64)
def combo_periods(names: tuple[str, ...], orb: float, phase_days: float) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    return combo_backtest.find_combo(ephemeris(), list(names), orb, phase_days)


@st.fragment
def render_combo() -> None:
    """Combo Backtest: 2 to 4 astrological events active at the same time (shared/combo_backtest.py), picked by hand or
    searched for. One sample is one stretch of time in which all of them are active. The verdict and the settings go beside
    the chart, the samples under it. A fragment, so choosing events never redraws the chart; the samples are marked on it."""
    df, name, market = st.session_state["df"], st.session_state["name"], st.session_state["market"]
    tf = bar_timeframe(df["Date"])
    intraday = tf < pd.Timedelta(days=1)
    unit = "candles" if not_daily(df) else "days"
    kinds = combo_conditions()
    options = [n for n, k in kinds.items() if not (LIMITED and k == combo_backtest.KIND_ASPECT)]
    # Streamlit forgets a widget's value on another page: start from the last ones used
    kept = st.session_state.setdefault("combo_kept", dict(COMBO_DEFAULTS))
    for k, v in kept.items():
        if k not in st.session_state:
            st.session_state[k] = [n for n in v if n in options] if k == "combo_names" else v
    allowed = [k for k in COMBO_KINDS if not (LIMITED and k == combo_backtest.KIND_ASPECT)]
    st.session_state["combo_kinds"] = [k for k in st.session_state["combo_kinds"] if k in allowed]
    first, last = df["Date"].iloc[0].date(), df["Date"].iloc[-1].date()
    ukey = f"{name}_{active_tf()}_{first}_{last}"

    with workspace.side():
        with parts.head("combo", "Combo Backtest"):
            finding = parts.tabs("combo_mode", ["Pick events", "Find for me"], kind="seg") == 1
        with workspace.pane("combo"), parts.body("combo"):
            top = st.container(key="cg_combo_top")       # the verdict; filled in after the settings below it are read
            parts.html(parts.section("Search settings" if finding else "Settings"))
            if finding:
                used = st.pills("Kinds of event to combine", allowed, selection_mode="multi", key="combo_kinds",
                                format_func=lambda k: KIND_NAMES.get(k, k))
                target = st.selectbox("Looking for", list(COMBO_TARGETS), format_func=COMBO_TARGETS.get, key="combo_target")
                names = []
            else:
                names = st.multiselect(
                    "Events that must be active together (2 to 4)", options, max_selections=COMBO_MAX, key="combo_names",
                    format_func=lambda n: f"{n} · {KIND_NAMES.get(kinds[n], kinds[n])}", placeholder="Type a planet, sign, phase or aspect",
                    help="For example: 'moon sag', 'retrograde' or 'mercury sextile'. Aspects are named from the inner planet, so Venus "
                         "sextile Mercury is written Mercury Sextile Venus.")
                used, target = [kinds[n] for n in names], None
            c = st.columns(2)
            orb = c[0].number_input("Aspect orb (± degrees)", 0.5, 10.0, step=0.5, key="combo_orb", disabled=combo_backtest.KIND_ASPECT not in used,
                                    help="An aspect is active while it is within this many degrees of exact.")
            phase_days = c[1].number_input("Moon phase (± days)", 0.5, 5.0, step=0.5, key="combo_phase",
                                           disabled=combo_backtest.KIND_PHASE not in used, help="A moon phase is active this long around its exact time.")
            c = st.columns(2)
            period = int(c[0].number_input("Denoised swing (candles)", 1, DENOISE_MAX, step=1, key="combo_period",
                                           help="1 is the ordinary swing. A larger number leaves out small swings."))
            window = int(c[1].number_input(f"Extra window (± {unit})", 0, 100, step=1, key="combo_window",
                                           help="Widens each period on both sides before swings are counted. 0 means the swing must come while the "
                                                "combination is active."))
            c = st.columns(2)
            start = c[0].date_input("From", first, first, last, format="DD/MM/YYYY", key=f"combo_start_{ukey}")
            end = c[1].date_input("To", last, first, last, format="DD/MM/YYYY", key=f"combo_end_{ukey}")
            c = st.columns(2)
            min_samples = int(c[0].number_input("Minimum samples", 1, 1000, step=1, key="combo_min"))
            tz = WIB_OFFSET
            if intraday and active_tf() not in INTRADAY:   # an uploaded file; TradingView's are WIB already
                tz = c[1].selectbox("Time zone of the data", TZ_CHOICES, index=TZ_CHOICES.index(_default_tz(name)), format_func=_tz_label,
                                    key=f"combo_tz_{ukey}", help=TZ_HELP)
            three = finding and st.checkbox("Extend the best pairs to 3 events", key="combo_three")
            kept.update({k: st.session_state[k] for k in COMBO_DEFAULTS if k in st.session_state})
            pressed = (st.button("Search combinations", type="primary", key="combo_find", icon=":material/search:", width="stretch",
                                 disabled=intraday) if finding else
                       st.button("Run combo backtest", type="primary", key="combo_go", icon=":material/play_arrow:", width="stretch"))
            if finding:
                parts.html(parts.note("Every pair is tested on the oldest 70% of the data. The good ones are then checked on the newest 30%, which "
                                      "took no part in choosing them."))

    # as Event Backtest: swings from the whole data set, candle times in WIB
    def bars() -> pd.DataFrame:
        data = swings_tagged(backtest_bars(df, name, market), period)
        return data if tz == WIB_OFFSET else data.assign(Date=times_to_wib(data["Date"], tz))

    job = {"df": df, "name": name, "bars": bars, "start": start, "end": end, "tf": tf, "unit": unit, "ukey": ukey, "period": period, "tz": tz,
           "orb": float(orb), "phase_days": float(phase_days), "window": window, "min_samples": min_samples, "top": top, "pressed": pressed}
    if intraday and finding:
        combo_message(job, "The search only works on daily candles or longer. On intraday data nearly every period holds a swing, so nothing "
                           "can be told apart from chance.")
    elif end <= start:
        combo_message(job, "The end date must be after the start date.")
    elif finding:
        combo_search_panels(job, list(used), target, three)
    else:
        combo_pick_panels(job, names)


def combo_message(job: dict, text: str, more=None) -> None:
    """Nothing to test: say why in both panels."""
    with job["top"]:
        parts.html(parts.verdict(text, warn=True))
    with workspace.under(), workspace.pane("combo_u"):
        timeframe_warning(job["df"])
        parts.html(parts.note(text), pad=True)
        if more:
            more()
    send_chart_state(None)


def combo_pick_panels(job: dict, names: list[str]) -> None:
    if len(names) < 2:
        combo_message(job, "Pick at least 2 events.")
        return
    label, tf = " + ".join(names), job["tf"]
    periods, components = combo_periods(tuple(names), job["orb"], job["phase_days"])
    lo, hi = pd.Timestamp(job["start"]), pd.Timestamp(job["end"]) + pd.Timedelta(days=1)
    inside = periods[(periods["start"] >= lo) & (periods["end"] < hi)]
    if inside.empty:
        combo_message(job, f"<b>{label}</b> " + ("were never active together." if periods.empty else
                      "were never active together inside this range. Try a wider orb or a longer range."), lambda: combo_next(periods))
        return
    days = ((inside["end"] - inside["start"]) / pd.Timedelta(days=1)).mean()
    found = f"<b>{label}</b> happened <b>{len(inside)} times</b> in this data, {idn(days, '{:.1f}')} days each on average."
    few = "" if len(inside) >= job["min_samples"] else f" That is below the minimum of {job['min_samples']} samples, so no conclusion can be drawn yet."
    settings = (job["ukey"], tuple(names), job["orb"], job["phase_days"], job["period"], job["window"], job["start"], job["end"], job["min_samples"], job["tz"])
    if job["pressed"]:
        log_activity("Combo Backtest", f"{job['name']} · {label}")
        try:
            with loading("Testing the combination…"):
                result = combo_backtest.evaluate_combo(job["bars"](), periods, components, job["start"], job["end"], job["window"], tf, job["min_samples"])
        except Exception as exc:
            combo_message(job, f"The backtest failed: {html_escape(str(exc))}")
            return
        st.session_state["combo"] = {"settings": settings, "result": result}
        st.session_state.setdefault("combo_tried", set()).add(settings)
    done = st.session_state.get("combo")
    if done and done["settings"] == settings:
        combo_report(job, done["result"], label, periods, settings, note=found + few)
        return
    with job["top"]:
        parts.html(parts.verdict(found + few + " Press Run combo backtest to compare it with chance.", warn=bool(few)))
    with workspace.under(), workspace.pane("combo_u"):
        timeframe_warning(job["df"])
        parts.html(parts.note("The combination is marked on the chart. Its result appears here after Run combo backtest."), pad=True)
        combo_next(periods)
    # not run yet: show where the combination happened
    rows = inside.assign(bar_start=inside["start"] - tf + pd.Timedelta(1, "ns"), bar_end=inside["end"])
    send_chart_state(chart_focus((label, rows, None), {"tz": job["tz"]}, job["df"]))


def combo_search_panels(job: dict, kinds: list[str], target: str, three: bool) -> None:
    """Find for me: every pair of events tried on the older data, what it finds tested on the newer (shared/combo_search.py).
    A chosen candidate opens its report under the chart."""
    if not kinds:
        combo_message(job, "Pick at least one kind of event.")
        return
    opts = {"target": target, "orb": job["orb"], "phase_days": job["phase_days"], "window": job["window"], "min_samples": job["min_samples"]}
    settings = (job["ukey"], job["period"], job["start"], job["end"], three, tuple(kinds), *opts.values())
    if job["pressed"]:
        log_activity("Combo Search", f"{job['name']} · {COMBO_TARGETS[target]}")
        with job["top"]:
            bar = st.progress(0.0, "Preparing the data…")
        try:
            found = combo_search.search(job["bars"](), ephemeris(), job["start"], job["end"], tf=job["tf"], three=three, kinds=kinds,
                                        progress=lambda x, text: bar.progress(min(1.0, x), text), **opts)
        except Exception as exc:
            bar.empty()
            combo_message(job, f"The search failed: {html_escape(str(exc))}")
            return
        bar.empty()
        st.session_state["combo_search"] = {"settings": settings, "found": found}
        st.session_state.pop("sel_combo_found", None)
    done = st.session_state.get("combo_search")
    if not done or done["settings"] != settings:
        combo_message(job, "Press Search combinations to try every pair of these events on this data.")
        return
    m, found = done["found"]["meta"], done["found"]["table"]
    if not m["tried"]:
        combo_message(job, "No combination has enough samples. Lower the minimum samples or use a longer range.")
        return
    shown = found.head(COMBO_ROWS)
    labels = [" + ".join(n) for n in shown["names"]]
    i = table.chosen("combo_found", labels, first=False)
    if i is not None:
        names = shown["names"].iloc[i]
        one = (*settings, names)
        periods, components = combo_periods(tuple(names), job["orb"], job["phase_days"])
        if st.session_state.get("combo_one", {}).get("settings") != one:
            with loading("Preparing the report…"):
                st.session_state["combo_one"] = {"settings": one, "result": combo_backtest.evaluate_combo(
                    job["bars"](), periods, components, job["start"], job["end"], job["window"], job["tf"], job["min_samples"])}
        combo_report(job, st.session_state["combo_one"]["result"], labels[i], periods, one, found=shown.iloc[i], change=m["target"] == "change")
        return
    with job["top"]:
        better = m["p_all"] <= combo_backtest.P_MAX
        parts.html(parts.verdict(
            f"<b>{'More than luck.' if better else 'Not more than luck.'}</b> {idn(m['tried'], '{:,}')} pairs tested, {m['candidates']} look good. Luck "
            f"alone usually gives {m['chance_mean']:.0f} (normal range {m['chance_low']:.0f} to {m['chance_high']:.0f})."))
        parts.html(parts.metrics([
            ("Pairs tested", idn(m["tried"], "{:,}"), f"From {m['conditions']} events that repeat often enough"),
            ("Candidates", str(m["tested"]), "Chance ≤ 1% on old data, better than each event alone"),
            ("Held on new data", str(m["holds"]), "Above random, chance ≤ 5%", True),
            ("Held by luck", idn(m["holds_chance"], "{:.1f}"), "Expected if all were random (5% of the candidates)")], "two"))
    change = m["target"] == "change"
    what = "average change" if change else "share of periods with a " + {"swing": "swing", "high": "swing high", "low": "swing low"}[m["target"]]
    cell = lambda x, y: ("—", None) if pd.isna(x) else (f"{combo_value(x, change)}, random {combo_value(y, change)}", float(x))
    rows = [[label, ("Yes" if r.holds else "No", int(r.holds)), cell(r.value, r.expected), parts.num(r.samples), parts.num(100 * r.p, "{:.1f}%"),
             (idn(r.added if change else 100 * r.added, "{:+.2f}%" if change else "{:+.0f} pts"), float(r.added)),
             cell(r.test_value, r.test_expected), parts.num(r.test_samples), parts.num(None if pd.isna(r.test_p) else 100 * r.test_p, "{:.1f}%")]
            for label, r in zip(labels, shown.itertuples())]
    with workspace.under(), workspace.pane("combo_u"):
        table.table("combo_found", [table.col("Combination"), table.col("Held", "ok", "Still above random on the new data"),
                                    table.col("Old data", "num"), table.col("Samples", "num"), table.col("Chance", "num"),
                                    table.col("Added value", "num", "Against the best single event"), table.col("New data", "num"),
                                    table.col("New samples", "num"), table.col("New chance", "num")],
                    rows, ids=labels, pick=True, first=False, title="Candidates", csv=f"{job['name']} combinations",
                    empty="No pair does better than chance and than each of its events alone.")
        note = f"Old data {_dmy(m['start'])} to {_dmy(m['split'] - pd.Timedelta(days=1))}, new data {_dmy(m['split'])} to {_dmy(m['end'])}. "
        if three:
            note += (f"Three events: {idn(m['tried3'], '{:,}')} tested, {m['tested3']} better than their pair, {m['holds3']} held. They come from "
                     "chosen pairs, so judge them by the new data only. ")
        if len(found) > COMBO_ROWS:
            note += f"The best {COMBO_ROWS} of {len(found)} candidates are listed. "
        parts.html(parts.note(f"{note}Old and new data show the {what}. Events active fewer than 5 times (such as Pluto in Capricorn) are left out, "
                              "because they only mark one era. Click a combination to open its full report and mark it on the chart."), pad=True)
    send_chart_state(None)


def combo_value(x: float, change: bool) -> str:
    return "—" if pd.isna(x) else idn(x if change else 100 * x, "{:+.2f}%" if change else "{:.0f}%")


def combo_report(job: dict, result: dict, label: str, periods: pd.DataFrame, settings: tuple, note: str = "", found=None, change: bool = False) -> None:
    """Verdict and figures beside the chart, samples / comparison / next dates under it. `found`: the candidate's row when the
    combination was picked out of thousands for looking good, so its numbers here prove nothing."""
    m, stats, samples = result["meta"], result["stats"], result["samples"].reset_index(drop=True)
    back = None
    if found is not None:
        back = lambda: st.button("Back to candidates", key="combo_back", type="tertiary", icon=":material/arrow_back:",
                                 on_click=lambda: st.session_state.pop("sel_combo_found", None))
    if samples.empty:
        text = "Nothing can be tested: every occurrence falls on days without a bar. Try an extra window of ±1."
        combo_message(job, text, lambda: (back() if back else None, combo_next(periods)))
        return
    sw, pct = stats.loc["swing"], lambda x, f="{:.0f}%": "—" if pd.isna(x) else idn(100 * x, f)
    if found is not None:
        verdict = ("This combination was picked because its numbers look good, so they will look good here too. Judge it by the new data below.", False)
    elif m["samples"] < m["min_samples"]:
        verdict = (f"<b>Too few to tell.</b> Only {m['samples']} samples, at least {m['min_samples']} needed.", True)
    elif m["saturated"]:
        verdict = (f"<b>% swing means little here.</b> {pct(sw['expected'])} of periods this long hold a swing anyway. Look at the average change and "
                   "the trend, or raise Denoised swing.", True)
    elif m["passed"]:
        verdict = ('<b class="cg-up">Interesting.</b> Swings come more often than on random dates and than with each event alone.', False)
    elif sw["lift"] > 1 and sw["p"] <= combo_backtest.P_MAX:
        verdict = ("<b>The combination adds nothing.</b> One of its events alone does just as well.", False)
    else:
        verdict = ("<b>Not proven.</b> The result can still be a coincidence.", False)
    halves = ""
    if len(result["halves"]) == 2:
        halves = " ".join(f"{word} half ({h['samples']} samples): {pct(h['swing'])} swing, random {pct(h['expected'])}."
                          for word, h in zip(("Older", "Newer"), result["halves"]))
    tried = len(st.session_state.get("combo_tried", ()))
    luck = (f" You have tried {tried} settings in this session; about 1 in 20 looks good by luck alone." if tried > 1 and found is None else "")
    with job["top"]:
        parts.html(parts.verdict(*verdict))
        parts.html(parts.metrics([
            ("Samples", idn(m["samples"], "{:,}"), f"{m['overlaps']} occurrences; those without a bar are not tested"),
            ("% swing", pct(sw["value"]), f"Random dates: {pct(sw['expected'])}", True),
            ("Lift", parts.num(sw["lift"], "{:.2f}×")[0], "Above 1 beats random"),
            ("Added value", "—" if pd.isna(m["added"]) else idn(100 * m["added"], "{:+.0f} points"), "Against the best single event"),
            ("Chance of coincidence", pct(sw["p"], "{:.1f}%"), "Below 5% is worth a look")], "two"))
        parts.html(parts.note(note), parts.note(halves + luck))
        if found is not None:
            v = lambda x: combo_value(x, change)
            parts.html(parts.section("In the search"))
            parts.html(parts.facts([
                ("Held on new data", "Yes" if found["holds"] else "No"),
                ("Old data", f"{v(found['value'])}, random {v(found['expected'])}, {found['samples']} samples"), ("Chance on old data", pct(found["p"], "{:.1f}%")),
                ("Added value", idn(found["added"] if change else 100 * found["added"], "{:+.2f}%" if change else "{:+.0f} points")),
                ("New data", f"{v(found['test_value'])}, random {v(found['test_expected'])}, {found['test_samples']} samples"),
                ("Chance on new data", pct(found["test_p"], "{:.1f}%"))]))

    pip = report_pip(job["name"])
    short, whole = period_tables(samples, pip, last=[
        (table.col("Swing H / L", "num"), [(f"{h} / {l}", int(h + l)) for h, l in zip(samples["swings_high"], samples["swings_low"])])])
    report = {"key": slug("smp_combo", abs(hash(settings))), "short": short, "all": whole, "csv": f"{job['name']} {label}", "note": parts.note(
        f"{CLICK_HINT} Swings are counted on the highlighted candles" + (f", including the window of ±{m['window']} {job['unit']}" if m["window"] else "")
        + ". Change runs from the first Open to the last Close while the combination is active.")}
    with workspace.under():
        if back:
            with parts.head("combo_u", label):
                back()
        tab = parts.tabs("combo_u", ["Every time it happened", "Compared with each event alone", "Next dates"])
        with workspace.pane("combo_u"):
            if tab == 0:
                timeframe_warning(job["df"])
                draw_samples(report, full=True)
            elif tab == 1:
                combo_compare(result, label, job["name"])
            else:
                combo_next(periods)
    st.session_state["smp_state"] = f"sel_{report['key']}"
    sel = table.chosen(report["key"], range(len(samples)), first=False)
    send_chart_state({**chart_focus((label, samples, sel), {**m, "tz": job["tz"]}, job["df"]), "notes": period_notes(samples, pip)})


def combo_compare(result: dict, label: str, name: str) -> None:
    """The combination next to each of its events alone and to random dates."""
    m, stats = result["meta"], result["stats"]
    share = lambda x: parts.num(None if pd.isna(x) else 100 * x, "{:.0f}%")
    row = lambda title, n, v: [title, n, share(v["swing"]), share(v["high"]), share(v["low"]), parts.num(v["change"], "{:+.2f}%"), share(v["turn"])]
    rows = [row("Combination", str(m["samples"]), stats["value"]),
            *(row(f"Only {c['condition']}", str(c["periods"]), c) for _, c in result["components"].iterrows()),
            row("Random dates", "—", stats["expected"]),
            ["Chance of coincidence", "—", *(parts.num(None if pd.isna(stats["p"][k]) else 100 * stats["p"][k], "{:.1f}%")
                                            for k in ("swing", "high", "low")),
             (parts.num(100 * stats["p"]["change"], "{:.1f}%")[0], None), parts.num(100 * stats["p"]["turn"], "{:.1f}%")]]
    table.table("combo_cmp", [table.col(""), table.col("Periods", "num"), table.col("% swing", "num"), table.col("Has swing high", "num"),
                              table.col("Has swing low", "num"), table.col("Avg change", "sign"), table.col("Trend changed", "num")], rows,
                title="Compared", csv=f"{name} {label} compared")
    parts.html(parts.note("Every line is measured over periods of the same length, to be fair. <b>Only …</b> means that event was active while the "
                          "combination was not. For the chance of coincidence all occurrences are shifted to other times up to 2.000 times; it is the "
                          "share of shifts that did as well or better. The limit for passing is 5%."), pad=True)


def combo_next(periods: pd.DataFrame) -> None:
    """The next times the combination is active, from now on."""
    now = pd.Timestamp.utcnow().tz_localize(None) + pd.Timedelta(hours=WIB_OFFSET)
    nxt = periods[periods["end"] >= now].head(COMBO_NEXT)
    if nxt.empty:
        parts.html(parts.note("The combination does not happen again in the years the planet database covers."), pad=True)
        return
    parts.html(parts.note("<b>Next times this combination is active (WIB)</b>"), pad=True)
    parts.html("".join(
        f'<div class="cg-li"><b>{_dmy(p.start, True)} to {_dmy(p.end, True)}</b><span class="{"cg-au" if p.start <= now else "cg-mu"}">'
        + ("active now" if p.start <= now else f"in {idn((p.start.normalize() - now.normalize()).days, '{:,}')} days") + "</span></div>"
        for p in nxt.itertuples(index=False)))


# ---------------------------------------------------------------- time geometry backtest
def swings_tagged(df: pd.DataFrame, period: int) -> pd.DataFrame:
    """`df` with its Tag column holding Denoised Swing points (period 1 = regular Swing)."""
    if period == 1:
        return df
    tags = [""] * len(df)
    for i, kind in denoised_swings(df["High"].to_numpy(dtype=float), df["Low"].to_numpy(dtype=float), period):
        tags[i] = kind
    return df.assign(Tag=tags)


def swing_source_label(period: int) -> str:
    return "ordinary swing" if period == 1 else f"denoised swing, {period} candles"


@st.fragment
def render_tg_backtest() -> None:
    """Weight Backtest: the Vibrational Dates settings scored on the loaded chart (points per ratio, ±1 bar, cross factor).
    The weights go under the chart; the form, the result and what was tested beside it."""
    df, name, market = st.session_state["df"], st.session_state["name"], st.session_state["market"]
    daily, unit = is_daily(df), tg_unit(df)
    send_chart_state(None)
    st.session_state.setdefault("tgbt_period", st.session_state.get("tgbt_kept", 1))
    with workspace.side():
        parts.head("tgbt", "Weight Backtest")
        with workspace.pane("tgbt_side"), parts.body("tgbt"):
            period = int(st.number_input("Denoised swing (candles)", min_value=1, max_value=DENOISE_MAX, step=1, key="tgbt_period",
                                         help="1 is the ordinary swing. Use the same setting as the swing switched on in the chart, because "
                                              "those swings go to Vibrational Dates."))
            st.session_state["tgbt_kept"] = period
            pressed = st.button("Run backtest", type="primary", key="tgbt_go", icon=":material/play_arrow:", width="stretch")
            failed = ""
            traded = backtest_bars(df, name, market)
            tagged = swings_tagged(traded, period)
            run_key = (name, len(df), str(df["Date"].iloc[-1]), period)
            if pressed:
                log_activity("Time Geometry Backtest", name)
                with loading("Counting the points of every ratio…"):
                    try:
                        st.session_state["tg_backtest"] = {"key": run_key, "result": run_tg_backtest(tagged, history=TG_LAST_N)}
                    except ValueError as exc:
                        failed = str(exc)
            bt = st.session_state.get("tg_backtest")
            res = bt["result"] if bt and bt.get("key") == run_key and not failed else None
            if failed:
                parts.html(parts.verdict(html_escape(failed), warn=True))
            if res:
                tg_result(res, f"{name} · {swing_source_label(period)}", unit)
            counts = tagged["Tag"].value_counts()
            parts.html(parts.section("Data tested"))
            parts.html(parts.facts([
                ("Data", f"{html_escape(name)}, {MARKETS[market]}"), ("Bars", idn(len(traded), "{:,}")),
                ("Range", f"{_dmy(traded['Date'].iloc[0], not daily)} to {_dmy(traded['Date'].iloc[-1], not daily)}"),
                ("Swings", swing_source_label(period)),
                ("Swing highs / lows", f"{idn(counts.get(TAG_SWING_HIGH, 0), '{:,}')} / {idn(counts.get(TAG_SWING_LOW, 0), '{:,}')}"),
                ("Used at each step", f"last {TG_LAST_N} highs, {TG_LAST_N} lows")]),
                parts.note(empty_bars_note(len(df) - len(traded))))
            parts.html(parts.section("How it works"))
            ratios = ", ".join(idn(f, "{:g}") for f in TG_RATIOS)
            parts.html(parts.note(
                "The test walks forward from the first swing to the last. At each swing it projects from only the highs and lows known at that "
                f"moment, with every ratio ({ratios}) on every interval and on the cross factor. Then it checks which bar the next swing came on."),
                parts.note(f"A projection on the exact bar scores 1 point. One that misses by 1 bar scores 0, 0,5 or 1 point, depending on the ±1 {unit} "
                           "setting."),
                parts.note(f"Three settings are tested: {', '.join(tol_label(x) for x in (0, .5))} and {tol_label(1)}. For each one the weights "
                           "of the ratios and the cross factor follow from the points, and every swing is scored as Vibrational Dates does it. The "
                           f"setting that puts the next swing in the Top {TG_TOP_N} most often wins. Old and new intervals count the same."
                           + ("" if daily else " Distances are counted in candles.")))
    with workspace.under(), workspace.pane("tgbt"):
        timeframe_warning(df)
        if res:
            tg_weight_table(res, name, daily)
        else:
            parts.html(parts.note(failed and html_escape(failed) or "Press Run backtest to work out the weight of every ratio on this data."), pad=True)


def tol_label(tw: float) -> str:
    """A ±1 bar setting as Vibrational Dates shows it: Off, 0,5× weight or 1× weight."""
    return f"{idn(tw, '{:g}')}× weight" if tw else "Off"


def tg_unit(df: pd.DataFrame) -> str:
    """What ±1 counts in on this data: days for daily data, candles for any other timeframe."""
    return "candle" if not_daily(df) else "day"


def apply_tg_weights(setting: dict, label: str, unit: str = "day") -> None:
    """Button callback: hand the setting to the Vibrational Dates page and open it.
    The page applies it once (a new id per click), then keeps manual edits."""
    st.session_state["tg_weights"] = {"id": uuid.uuid4().hex, "label": label, "unit": unit, **setting}
    st.session_state["nav_sel"] = "tg"


def tg_result(res: dict, label: str, unit: str) -> None:
    """Beside the chart: which ±1 setting is best, and the button that uses it."""
    m, tol = res["meta"], res["tolerance"]
    top_n, best = tol["top_n"], next(o for o in tol["options"] if o["tw"] == tol["tw"])
    parts.html(parts.section("Result"))
    parts.html(parts.verdict(f"±1 {unit}: <b>{tol_label(tol['tw'])}</b> is best. It puts the next swing in the Top {top_n} "
                             f'<b class="cg-au">{idn(100 * best["topn"] / best["steps"], "{:.1f}%")}</b> of the time.'))
    table.table("tgbt_tol", [table.col(f"±1 {unit} setting"), table.col(f"In the Top {top_n}", "num"), table.col("Ranked #1", "num")],
                [[tol_label(o["tw"]) + (" ✓" if o["tw"] == tol["tw"] else ""), parts.num(100 * o["topn"] / o["steps"], "{:.1f}%"),
                  parts.num(100 * o["top1"] / o["steps"], "{:.1f}%")] for o in tol["options"]], panel=True)
    parts.html(parts.note(f"Of {idn(m['steps'], '{:,}')} swings: how often the next one was in the Top {top_n} of Vibrational Dates, and how often it "
                          "ranked #1. When two settings tie, the simpler one is chosen."))
    if st.button("Apply to Vibrational Dates", type="primary", key="tgbt_apply", width="stretch", on_click=apply_tg_weights,
                 args=(res["setting"], label, unit),
                 help=f"Sets the weights of the ratios and the cross factor in Vibrational Dates (weight 0 = switched off), and ±1 {unit} to "
                      f"{tol_label(tol['tw'])}."):
        st.rerun(scope="app")


def tg_weight_table(res: dict, name: str, daily: bool) -> None:
    m, tol = res["meta"], res["tolerance"]
    rows = [["Cross factor" if r["variable"] == "Faktor silang" else "× " + idn(float(r["variable"][2:]), "{:g}"),
             (idn(r["weight"], "{:.3f}"), 100 * r["weight"]), parts.num(r["hits"], "{:,.1f}" if tol["tw"] == 0.5 else "{:,.0f}"),
             parts.num(r["projections"]), parts.num(100 * r["rate"], "{:.2f}%"), parts.num(100 * r["swing_exact"], "{:.1f}%"),
             parts.num(100 * r["swing_near"], "{:.1f}%")] for r in res["rows"]]
    table.table("tgbt_weights", [table.col("Variable"), table.col("Weight", "bar"), table.col("Points", "num"), table.col("Projections", "num"),
                                 table.col("Hit rate", "num"), table.col("Swing exact", "num"), table.col("Swing ±1 bar", "num")], rows,
                title="Weight per ratio", csv=f"{name} weights, ±1 {tol_label(tol['tw'])}",
                info=f'<span class="mu">{idn(m["steps"], "{:,}")} swings scored, {_dmy(m["first"], not daily)} to {_dmy(m["last"], not daily)}</span>')
    points = f"exact 1 point, one bar beside {idn(tol['tw'], '{:g}')}" if tol["on"] else "exact only"
    parts.html(parts.facts([
        ("Points", f"Times a projection of this ratio landed on the next swing: {points}"),
        ("Projections", f"Times this ratio pointed at a {'date' if daily else 'candle'} after the last swing"), ("Hit rate", "Points ÷ projections"),
        ("Weight", "Hit rate ÷ the best hit rate, so the best ratio is 1"),
        ("Cross factor", f"Its hit rate ÷ the hit rate of same-type intervals ({idn(100 * m['same_rate'], '{:.2f}%')}), at most 1. Only its own "
                         "projections count"),
        ("Swing exact", f"Share of {idn(m['steps'], '{:,}')} swings that came exactly on a projection of this ratio"),
        ("Swing ±1 bar", "Exact or one bar beside. One swing can match several ratios, so the shares can add up to more than 100%")], wide=True), pad=True)


ROLE_NOTE = {ROLE_ADMIN: "every menu, plus the Administrator menus", ROLE_VIP: "every menu",
             ROLE_USER: "limited menus"}
LOCK_LABEL = "Lock to one device"
LOCK_HELP = "For any role. The account can then only log in from the first device used after the lock is turned on. Without it, any device works."


@st.dialog("Edit account", on_dismiss=lambda: st.session_state.pop("acct_edit", None))
def edit_account_dialog(user: str) -> None:
    """Popup: change the account's username, password, role and/or device lock. Open while
    st.session_state["acct_edit"] names the account; closing clears it."""
    old_role, old_lock = role_of(user), roles_of(user)["device_locked"]
    with st.form("edit_account", border=False):
        new = st.text_input("Username", value=user)
        pw = st.text_input("New password", type="password", autocomplete="new-password",
                           placeholder="Leave empty to keep the password")
        pw2 = st.text_input("Repeat new password", type="password", autocomplete="new-password")
        role = st.selectbox("Role", ROLES, index=ROLES.index(old_role), format_func=lambda r: f"{r}: {ROLE_NOTE[r]}",
                            disabled=user == auth_user,
                            help="You can't change the role of your own account here." if user == auth_user else None)
        lock = st.checkbox(LOCK_LABEL, value=old_lock, help=LOCK_HELP)
        st.caption(f"A password has at least {MIN_PASSWORD} characters. The role, the lock and the registered device move with a new "
                   "username. Changing the lock releases the registered device.")
        c = st.columns(2)
        save = c[0].form_submit_button("Save", type="primary", width="stretch")
        cancel = c[1].form_submit_button("Cancel", width="stretch")
    if cancel:
        st.session_state.pop("acct_edit", None)
        st.rerun()
    if not save:
        return
    if pw != pw2:
        st.error("The two new passwords are not the same.")
        return
    try:
        if role != old_role:
            set_role(user, role)               # before a rename, so the role moves with it
        if lock != old_lock:
            set_device_lock(user, lock)
        new = update_account(user, new, pw or None)
    except ValueError as exc:
        st.error(str(exc))
        return
    st.session_state.pop("acct_edit", None)
    changed = (([f"username {user} → {new}"] if new != user else []) + (["password"] if pw else [])
               + ([f"role {old_role} → {role}"] if role != old_role else [])
               + ([f"lock 1 device {'aktif' if lock else 'nonaktif'}"] if lock != old_lock else []))
    if not changed:
        st.rerun()
    log_activity("Edit akun", f"{user}: {', '.join(changed)}")
    if user == st.session_state.get("auth_user"):
        st.session_state["auth_user"] = new        # the admin renamed their own account
    st.session_state["account_done"] = f"Account **{new}** updated: {english.text(', '.join(changed))}."
    st.rerun()


@st.dialog("Create account", on_dismiss=lambda: st.session_state.pop("acct_create", None))
def create_account_dialog() -> None:
    with st.form("create_account", border=False):
        name = st.text_input("Username")
        pw = st.text_input("Password", type="password", autocomplete="new-password")
        pw2 = st.text_input("Repeat password", type="password", autocomplete="new-password")
        role = st.selectbox("Role", ROLES, index=ROLES.index(ROLE_USER), format_func=lambda r: f"{r}: {ROLE_NOTE[r]}")
        lock = st.checkbox(LOCK_LABEL, value=True, help=LOCK_HELP)
        st.caption(f"A password has at least {MIN_PASSWORD} characters.")
        c = st.columns(2)
        save = c[0].form_submit_button("Create account", type="primary", width="stretch")
        cancel = c[1].form_submit_button("Cancel", width="stretch")
    if cancel:
        st.session_state.pop("acct_create", None)
        st.rerun()
    if not save:
        return
    if pw != pw2:
        st.error("The two passwords are not the same.")
        return
    try:
        name = create_account(name, pw, role, device_locked=lock)
    except ValueError as exc:
        st.error(str(exc))
        return
    st.session_state.pop("acct_create", None)
    device = "lock 1 device" if lock else "device bebas"
    log_activity("Create akun", f"{name} ({role}, {device})")
    st.session_state["account_done"] = f"Account **{name}** created with the role **{role}**, {english.text(device)}."
    st.rerun()


def _release_token(user: str) -> None:
    reset_device(user)
    st.session_state.pop("release_confirm", None)
    st.session_state["account_done"] = f"The device of **{user}** is released. The next login registers a new one."
    log_activity("Release token", user)


def _last(user: str, action: str) -> str:
    rows = read_log([user], actions=[action])
    return f"{rows['ts'].iloc[0]:%d/%m/%y %H:%M:%S}" if not rows.empty else "—"


def render_manage_account() -> None:
    """Administrator: every account with its role, one-device lock and an Edit popup for username, password, role
    and lock; plus Create account."""
    devices = load_devices()
    widths = [2, 1.5, 2.2, 1.7, 1.6, 0.9]
    with workspace.under():
        with parts.head("acct", "Accounts"):
            st.button("Create account", key="acct_create_btn", type="primary", icon=":material/add:",
                      on_click=st.session_state.__setitem__, args=("acct_create", True))
        with workspace.pane("acct"):
            if done := st.session_state.pop("account_done", None):
                with parts.body("acct_done"):
                    st.success(done)
            with st.container(key="cg_row_head"):
                for col, label in zip(st.columns(widths), ("Username", "Role", "Device", "Last login")):
                    col.markdown(f'<span class="cg-mu cg-sm">{label}</span>', unsafe_allow_html=True)
            for i, user in enumerate(load_users()):
                role = role_of(user)
                locked = roles_of(user)["device_locked"]
                known = devices.get(user) if locked else None
                asked = st.session_state.get("release_confirm") == user
                with st.container(key=f"cg_row_{i}"):
                    c = st.columns(widths, vertical_alignment="center")
                    two = lambda col, top, below: col.markdown(top + (f'<br><span class="cg-mu cg-sm">{below}</span>' if below else ""), unsafe_allow_html=True)
                    two(c[0], f"<b>{html_escape(user)}</b>", "your account" if user == auth_user else "")
                    two(c[1], f'<span class="{ {ROLE_ADMIN: "cg-au", ROLE_VIP: "cg-tl"}.get(role, "")}">{role}</span>', "")
                    if not locked:
                        two(c[2], '<span class="cg-mu">Any device</span>', "")
                    elif known:
                        two(c[2], "Locked", f"since {pd.Timestamp(known['since']):%d/%m/%y %H:%M:%S}")
                    else:
                        two(c[2], "Lock on, no device yet", "the next login registers it")
                    two(c[3], _last(user, "Login"), "")
                    if locked and not asked:
                        c[4].button("Release device", key=f"release_{user}", width="stretch", disabled=not known,
                                    on_click=st.session_state.__setitem__, args=("release_confirm", user))
                    c[5].button("Edit", key=f"acct_edit_{user}", width="stretch",
                                on_click=st.session_state.__setitem__, args=("acct_edit", user))
                    if asked:
                        w = st.columns([4, 1.2, 1], vertical_alignment="center")
                        w[0].markdown(f'<span class="cg-au">Release the registered device of {html_escape(user)}? The next login registers a new one.</span>',
                                      unsafe_allow_html=True)
                        w[1].button("Yes, release", key=f"release_yes_{user}", type="primary", width="stretch",
                                    on_click=_release_token, args=(user,))
                        w[2].button("Cancel", key=f"release_no_{user}", width="stretch",
                                    on_click=st.session_state.pop, args=("release_confirm", None))
    with workspace.side():
        parts.head("roles", "Roles")
        with parts.body("roles"):
            parts.html(parts.facts([('<span class="cg-au">Administrator</span>', "Every menu, plus the Administrator menus."),
                                    ('<span class="cg-tl">VIP</span>', "Every menu."),
                                    ("User", "Limited menus.")], wide=True))
            parts.html(parts.note("<b>Lock to one device</b> is set per account with Edit, for any role: only the first device that logs in works. "
                                  "<b>Release device</b> removes that device, so the next login registers a new one."))
    if st.session_state.get("acct_edit") in load_users():
        edit_account_dialog(st.session_state["acct_edit"])
    elif st.session_state.get("acct_create"):
        create_account_dialog()


def render_user_log() -> None:
    """Administrator: every user's activity, newest first, with filters. Stored actions are shown in English."""
    today = now_wib().date()
    with workspace.side():
        parts.head("log", "Filter")
        with parts.body("log"):
            stored: dict[str, list[str]] = {}
            for a in log_distinct("action"):
                stored.setdefault(english.action(a), []).append(a)
            c = st.columns(2)
            users = c[0].multiselect("User", log_distinct("user"), placeholder="All users")
            chosen = c[1].multiselect("Activity", sorted(stored), placeholder="All activities")
            start = c[0].date_input("From", value=today - pd.Timedelta(days=6), format="DD/MM/YYYY")
            end = c[1].date_input("To", value=today, format="DD/MM/YYYY")
            log = read_log(users or None, start, end, [a for name in chosen for a in stored.get(name, [])] or None)
            parts.html(parts.metrics([("Activities", idn(len(log), "{:,}")), ("Active users", idn(log["user"].nunique(), "{:,}")),
                                      ("Failed logins", idn(int((log["action"] == "Login gagal").sum()), "{:,}"))]))
    with workspace.under(), workspace.pane("log"):
        rows = [[(f"{r.ts:%d/%m/%y %H:%M:%S}", int(r.ts.timestamp())), r.user, english.action(r.action), english.detail(r.action, r.detail) or "—", r.ip or "—"]
                for r in log.itertuples()]
        table.table("log", [table.col("Time (WIB)"), table.col("User"), table.col("Activity"), table.col("Detail", "wrap"), table.col("IP address", "mute")],
                    rows, title="User Log", info='<span class="cg-mu cg-sm">Newest first</span>', csv="User log", empty="No activity matches this filter.")


# ---------------------------------------------------------------- database (administrator)
DB_STATUS_LABEL = {"updated": "Updated", "up_to_date": "Already current", "downloaded": "Full download",
                   "skipped": "Skipped", "error": "Failed"}


def _last_line_date(path: Path) -> str:
    """Date of a price CSV's last row, read from the end of the file."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 400))
            return f.read().decode("utf-8", "ignore").strip().splitlines()[-1].split(",")[0][:10]
    except (OSError, IndexError):
        return ""


def _file_date(day: str) -> str:
    """"2026-12-23" as 23/12/26; anything else as it is."""
    return f"{day[8:10]}/{day[5:7]}/{day[2:4]}" if re.fullmatch(r"\d{4}-\d\d-\d\d", day) else day


def _start_db_update() -> None:
    """Button callback: run the database update in a background thread."""
    import threading
    from shared.db_update import lock_held

    if db_progress().get("running") or lock_held():
        st.session_state["db_update_msg"] = "A database update is already running (in another server process). Wait until it is done."
        return

    def run():
        try:
            update_database(trigger=f"manual · {auth_user}")
        except RuntimeError:
            pass   # another run is already going; its progress is shown
    threading.Thread(target=run, daemon=True, name="db-update-manual").start()
    log_activity("Database", "update manual")


def _start_trend_update() -> None:
    """Button callback: write every file's trend into Tag DB now, in a background thread."""
    import threading
    threading.Thread(target=run_trends, args=(f"manual · {auth_user}",), daemon=True,
                     name="trend-update-manual").start()
    log_activity("Database", "update trend manual")


def trend_panel(status: dict) -> None:
    """Daily trend update (16:10 WIB) into Tag DB: last run, pending retry, progress, button."""
    parts.html(parts.section("Trend written to Tag DB"), parts.note(f"Every day at {TREND_SCHEDULE} WIB, after the price update."))
    tl, prog = status.get("trend_last_run"), trend_progress()
    if prog["running"]:
        total = max(prog.get("total", 0), 1)
        st.progress(prog.get("done", 0) / total, text=f"Calculating trends ({prog.get('trigger', '')}), "
                                                      f"{prog.get('done', 0)} of {total}: {prog.get('current', '')}")
    else:
        st.button("Update trend now", on_click=_start_trend_update, key="trend_now", icon=":material/trending_up:",
                  help="Work out the trend of every file in Tag DB now and write it to the trend column there. "
                       "Close Tag DB.xlsx in Excel first.")
    if tl:
        counts = ", ".join(f"{english.text(k)} {idn(v, '{:,}')}" for k, v in sorted(tl["counts"].items()))
        parts.html(parts.note(f"Last: {_dmy(pd.Timestamp(tl['finished']), True)} ({html_escape(english.text(tl['trigger']))}, {tl['seconds']} seconds), "
                              f"{idn(tl['rows'], '{:,}')} rows: {counts}."))
    else:
        parts.html(parts.note("No trend written to Tag DB yet."))
    if status.get("trend_pending"):
        st.warning(f"The {status['trend_pending'][-5:]} trend update has not succeeded yet. It is tried again every "
                   f"{TREND_RETRY} minutes" + (f": {english.text(status['trend_error'])}" if status.get("trend_error") else "."))
    elif err := status.get("trend_error"):
        st.warning(f"The last trend update failed: {english.text(err)}. Tag DB.xlsx may be open in Excel.")


@st.fragment(run_every=3)
def db_update_panel() -> None:
    """Schedule, the running update's progress, and the last run's result (refreshes itself)."""
    now = now_wib()
    status, prog = db_status(), db_progress()
    last = status.get("last_run")
    parts.html(parts.metrics([
        ("Schedule (WIB, every day)", " and ".join(DB_SCHEDULE)), ("Next update", f"{next_slot(now):%d/%m/%y %H:%M}", "", True),
        ("Last update", _dmy(pd.Timestamp(last["finished"]), True) if last else "—",
         f"{html_escape(english.text(last['trigger']))}, {last['seconds']} seconds" if last else "")]))
    if prog["running"]:
        total = max(prog.get("total", 0), 1)
        st.progress(prog.get("done", 0) / total,
                    text=f"Updating ({english.text(prog.get('trigger', ''))}), {prog.get('done', 0)} of {total}: {prog.get('current', '')}")
    else:
        st.button("Update now", type="primary", on_click=_start_db_update, icon=":material/refresh:",
                  help="Update every file listed in Tag DB now, without waiting for the schedule.")
    if msg := st.session_state.pop("db_update_msg", None):
        st.warning(msg)
    if err := status.get("last_error"):
        st.warning(f"Last error of the schedule: {english.text(err)}")
    trend_panel(status)
    if not last:
        parts.html(parts.section("Last result"), parts.note("No update yet. The first one runs at the next scheduled time, or press Update now."))
        return
    n = last["counts"]
    parts.html(parts.section("Last result"),
               parts.note(", ".join(f"{DB_STATUS_LABEL[k].lower()} {idn(v, '{:,}')}" for k, v in n.items() if v).capitalize()
                          + f". Started {last['started'][11:16]} WIB, {last['seconds']} seconds."))
    res = pd.DataFrame(last["results"])
    if res.empty:
        return
    if st.toggle("Only failed, skipped or with a warning", value=bool(n.get("error") or n.get("skipped"))):
        res = res[res["status"].isin(["error", "skipped"]) | res["warnings"].map(bool)]
    good = {"updated": True, "downloaded": True, "error": False}
    rows = [[r.file, r.symbol, (DB_STATUS_LABEL[r.status], good.get(r.status)), _dmy(r.last) if r.last else "—", parts.num(r.added),
             english.text(" ".join([r.message, *(f"Warning: {w}" for w in r.warnings)]))] for r in res.itertuples()]
    table.table("db_result", [table.col("File"), table.col("Symbol"), table.col("Status", "state"), table.col("Last data"), table.col("New bars", "num"),
                              table.col("Note", "wrap")], rows, title=f"{idn(len(res), '{:,}')} files", csv="Price update", empty="No such file in the last update.")


def _start_intraday_collect() -> None:
    """Button callback: collect the chosen intraday candles now, in a background thread."""
    import threading

    def run():
        try:
            intraday_collect.collect(f"manual · {auth_user}")
        except Exception as exc:
            print("intraday:", exc)
    threading.Thread(target=run, daemon=True, name="intraday-manual").start()
    log_activity("Database", "kumpulkan intraday manual")


def render_db_intraday() -> None:
    """Tickers and timeframes whose intraday candles are collected every day, and the last run."""
    parts.html(parts.note("TradingView keeps only a few weeks to a few years of intraday data. Tickers on this list are collected every day at "
                          f"<b>{intraday_collect.SLOT} WIB</b> and joined to the stored data, so their history keeps growing. If ChronoGaze is off at "
                          "that time, it collects as soon as it runs again."))
    names, chosen = ticker_names(tag_db_mtime()), intraday_collect.read_list()
    options = sorted(set(names) | set(chosen["files"]))
    with st.form("intraday_list"):
        files = st.multiselect("Tickers", options, default=chosen["files"],
                               format_func=lambda f: f"{Path(f).stem} - {names.get(f) or 'not in Tag DB'}")
        tfs = st.multiselect("Timeframes", list(INTRADAY), default=chosen["timeframes"], format_func=INTRADAY.get)
        if st.form_submit_button("Save list", type="primary"):
            intraday_collect.save_list(files, tfs)
            log_activity("Database", f"daftar intraday: {len(files)} ticker")
            st.success(f"Saved: {len(files)} tickers × {len(tfs)} timeframes.")
    intraday_status_panel()


@st.fragment(run_every=3)
def intraday_status_panel() -> None:
    """Progress and last result of the intraday collection (refreshes itself)."""
    status, prog = intraday_collect.read_status(), intraday_collect.progress()
    if prog["running"]:
        total = max(prog.get("total", 0), 1)
        st.progress(prog.get("done", 0) / total,
                    text=f"Collecting {prog.get('current', '')}, {prog.get('done', 0)} of {total}")
    else:
        st.button("Collect now", on_click=_start_intraday_collect, key="intraday_now", icon=":material/refresh:")
    if err := status.get("last_error"):
        st.warning(f"The last collection failed: {english.text(err)}")
    if not (last := status.get("last_run")):
        parts.html(parts.note("Nothing collected yet."))
        return
    res = last["results"]
    when = lambda x: (_dmy(pd.Timestamp(x), True), int(pd.Timestamp(x).timestamp())) if x else ("—", None)
    rows = [[Path(r["file"]).stem, INTRADAY.get(r["tf"], r["tf"]), ("Collected" if r["ok"] else "Failed", r["ok"]), parts.num(r["bars"]),
             when(r["first"]), when(r["last"]), english.text(r["message"])] for r in res]
    table.table("intraday", [table.col("Ticker"), table.col("Timeframe"), table.col("Status", "state"), table.col("Bars stored", "num"), table.col("From"),
                             table.col("To"), table.col("Note", "wrap")], rows, title="Last collection", csv="Intraday collection",
                info=f'<span class="cg-mu cg-sm">{_dmy(pd.Timestamp(last["finished"]), True)} ({html_escape(english.text(last["trigger"]))}, '
                     f'{last["seconds"]} seconds), {sum(r["ok"] for r in res)} collected, {sum(not r["ok"] for r in res)} failed</span>')


def render_db_files() -> None:
    """Every price file Tag DB records, with what data/ holds for it."""
    try:
        entries = load_db_files()
    except Exception as exc:
        st.error(f"Tag DB.xlsx can't be read: {exc}")
        return
    if not entries:
        st.warning("No **file_name** is filled in yet in Tag DB.xlsx (sheets IDX Tag and Other Tag).")
        return
    rows = []
    for e in entries:
        path = DATA_DIR / e["file"]
        rows.append({"File": e["file"], "Symbol": e["symbol"], "Name": e["name"], "Sheet": e["sheet"],
                     "In data/": "Yes" if path.exists() else "No",
                     "Last data": _file_date(_last_line_date(path)) if path.exists() else ""})
    df = pd.DataFrame(rows)
    q = st.text_input("Search", placeholder="code, name or file", key="db_files_q")
    if q:
        df = df[df.apply(lambda r: q.lower() in " ".join(map(str, r.values)).lower(), axis=1)]
    parts.html(parts.note(f"<b>{idn(len(rows), '{:,}')} files</b> listed in Tag DB, {sum(r['In data/'] == 'No' for r in rows)} of them not in data/ yet "
                          "(downloaded in full at the next update)."))

    # selection: a checkbox column; the chosen files live in session state so they survive the search
    sel: set = st.session_state.setdefault("db_sel", set())
    ver = st.session_state.setdefault("db_sel_ver", 0)
    c = st.columns([1.3, 1.3, 4], vertical_alignment="center")
    if c[0].button("Select all", key="db_sel_all", width="stretch",
                   help="Select every row shown (follows the search)."):
        sel.update(df["File"])
        st.session_state["db_sel_ver"] = ver = ver + 1
    if c[1].button("Clear selection", key="db_sel_none", width="stretch", help="Select nothing."):
        sel.clear()
        st.session_state["db_sel_ver"] = ver = ver + 1
    view = df.copy()
    view.insert(0, "Select", view["File"].isin(sel))
    # the editor keeps its edits per row position: a new key whenever the rows or the selection reset
    edited = st.data_editor(view, hide_index=True, width="stretch", height=380,
                            key=f"db_files_ed_{ver}_{abs(hash(q))}",
                            disabled=[col for col in view.columns if col != "Select"],
                            column_config={"Select": st.column_config.CheckboxColumn("Select", width="small")})
    for f, on in zip(edited["File"], edited["Select"]):
        (sel.add if on else sel.discard)(f)
    c[2].caption(f"**{idn(len(sel), '{:,}')}** files selected")

    b = st.columns(2)
    b[0].button(f"Backtest selected ({idn(len(sel), '{:,}')})", type="primary",
                key="db_astro_bt", disabled=not sel, on_click=st.session_state.__setitem__,
                args=("db_astro_run", True), width="stretch")
    b[1].button(f"Detect trend of selected ({idn(len(sel), '{:,}')})", key="db_trend_bt",
                disabled=not sel, on_click=st.session_state.__setitem__, args=("db_trend_run", True),
                width="stretch",
                help="Work out the current trend (3-candle Denoised Swing, Dow trend rules) of the selected files and write it to "
                     "the trend column of Tag DB. Rows of other files don't change. Close Tag DB.xlsx in Excel first.")
    parts.html(parts.note(f"Backtest runs every astro event on the whole history of each selected ticker (ordinary swing, window ±{astro_tested.WINDOW} day). "
                          f"It saves events with at least {astro_tested.MIN_SAMPLES} samples: aspects, moon phases and retrogrades <b>above "
                          f"{astro_tested.MIN_PCT:g}% swing</b>, and Moon in sign when the <b>trend changed in at least {astro_tested.MIN_TREND_PCT:g}%</b> of "
                          f"its periods in that sign. They go to <b>{astro_tested.PATH.name}</b>, which feeds the ★ bounce predictions. Rows filled in by "
                          "hand (Sumber = Manual) and the columns Aktif and Catatan don't change. About 1 to 2 seconds per ticker."))
    if st.session_state.pop("db_astro_run", False):
        entries_by_file = {e["file"]: e for e in entries}
        run_astro_tested([entries_by_file[f] for f in sorted(sel) if f in entries_by_file])
    if st.session_state.pop("db_trend_run", False):
        run_trend_selected(set(sel))
    if msg := st.session_state.get("db_astro_msg"):
        getattr(st, msg[0])(msg[1])
    if msg := st.session_state.get("db_trend_msg"):
        getattr(st, msg[0])(msg[1])


def run_trend_selected(files: set[str]) -> None:
    """Detect the trend of the chosen price files and write it into their Tag DB rows."""
    log_activity("Detect trend", f"{len(files)} file")
    ph, bar = st.empty(), st.progress(0.0)

    def step(done: int, total: int, file: str) -> None:
        ph.markdown(LOADER_HTML.replace("{text}", html_escape(f"Detect trend {done + 1}/{total}: {file}…")),
                    unsafe_allow_html=True)
        bar.progress((done + 1) / max(total, 1), text=f"{done + 1}/{total} · {file}")

    try:
        ok = run_trends(f"manual · {auth_user} · {len(files)} file terpilih",
                        lambda trigger: trend_update_run(trigger=trigger, only=files, on_progress=step))
    finally:
        ph.empty()
        bar.empty()
    tl = db_status().get("trend_last_run") if ok else None
    if not ok:
        err = db_status().get("trend_error", "")
        st.session_state["db_trend_msg"] = (
            "error", f"The trend could not be saved to Tag DB: {english.text(err)}. Close Tag DB.xlsx in Excel and try again.")
    else:
        counts = ", ".join(f"{english.text(k)} {idn(v, '{:,}')}" for k, v in sorted(tl["counts"].items()))
        st.session_state["db_trend_msg"] = (
            "success", f"Trend of **{idn(tl['rows'], '{:,}')}** rows updated in Tag DB ({counts})"
                       + (f"; {tl['missing']} files are not in `data/` yet" if tl.get("missing") else "") + ".")


def run_astro_tested(entries: list[dict]) -> None:
    """Backtest the chosen price files and merge their passing events into Astro Tested Event.xlsx.
    Saves every 50 tickers too, so a long run that is interrupted keeps what it finished."""
    tested_at = now_wib().strftime("%Y-%m-%d %H:%M")
    log_activity("Astro Tested Event", f"{len(entries)} ticker")
    rows, tested, skipped, failed = [], set(), [], []

    def flush() -> None:
        astro_tested.save(astro_tested.merge(astro_tested.load(), rows, tested))

    ph, bar = st.empty(), st.progress(0.0)
    try:
        eph = ephemeris()
        for i, e in enumerate(entries, start=1):
            ticker = Path(e["file"]).stem
            ph.markdown(LOADER_HTML.replace("{text}", html_escape(
                f"Backtest astro {i}/{len(entries)}: {ticker}…")), unsafe_allow_html=True)
            bar.progress(i / len(entries), text=f"{i}/{len(entries)} · {ticker}")
            path = DATA_DIR / e["file"]
            if not path.exists():
                skipped.append(ticker)
                continue
            try:
                data = tag_bars(load_ohlc_csv(path))
                if not is_daily(data):
                    skipped.append(ticker)
                    continue
                if e.get("symbol", "").startswith("IDX:"):
                    data = trading_bars(data)
                if is_idx_stock(e.get("symbol", "")):
                    data = traded_bars(data)
                rows += astro_tested.backtest_ticker(data, ticker, e.get("symbol", ""), tested_at, eph=eph)
                tested.add(ticker)
            except Exception as exc:   # one bad file must not stop the batch
                failed.append(f"{ticker} ({exc})")
            if i % 50 == 0:
                flush()
        flush()
    except PermissionError:
        st.session_state["db_astro_msg"] = (
            "error", f"`{astro_tested.PATH.name}` can't be saved: close it in Excel and run again.")
        return
    finally:
        ph.empty()
        bar.empty()
    text = (f"Done: **{len(tested)}** tickers backtested, **{idn(len(rows), '{:,}')}** events that passed saved to "
            f"`{astro_tested.PATH.name}`.")
    if skipped:
        text += f" Skipped (no file, or not daily data): {', '.join(skipped[:20])}" + \
                (" …" if len(skipped) > 20 else "") + "."
    if failed:
        text += f" Failed: {'; '.join(failed[:10])}" + (" …" if len(failed) > 10 else "") + "."
    st.session_state["db_astro_msg"] = ("warning" if failed else "success", text)


def render_db_download() -> None:
    """The OHLCV downloader: full daily history per ticker, split into parts and merged."""
    from shared.db_update import save_tv_history
    parts.html(parts.note("Daily prices from TradingView, from the first bar until today, saved in data/ under the name of the symbol (IDX:BBCA → BBCA.csv, "
                          "COMEX:SI1! → SI1!.csv). A ticker listed in Tag DB uses the file name given there. A file with the same name is replaced."))
    with st.form("db_dl_form"):
        text = st.text_area("TradingView symbols or IDX codes, separated by commas, spaces or new lines",
                            placeholder="BBCA, IDX:COMPOSITE, COMEX:SI1!", height=100)
        go = st.form_submit_button("Download", type="primary", icon=":material/download:")
    if go:
        st.session_state["dl_result"] = _download(list(dict.fromkeys(t.upper() for t in re.split(r"[\s,;]+", text) if t)))
    if (out := st.session_state.get("dl_result")) is None:
        return
    if not out:
        st.warning("Enter at least one ticker.")
        return
    table.table("db_download", [table.col("Ticker"), table.col("File"), table.col("Status", "state"), table.col("Bars", "num"), table.col("From"), table.col("To"),
                                table.col("Note", "wrap")], out, title="Last download", csv="Downloads")
    parts.html(parts.note("To include a file in the auto update, list its name in the column <b>file_name</b> of Tag DB.xlsx (sheet IDX Tag, or Other Tag "
                          "together with tv_symbol)."))


def _download(tickers: list[str]) -> list[list]:
    """Save the full history of these tickers in data/; one table row each."""
    from shared.db_update import save_tv_history
    if not tickers:
        return []
    known = {e["symbol"]: e["file"] for e in load_db_files()}
    log_activity("Database", "download " + ", ".join(tickers[:10]) + (" …" if len(tickers) > 10 else ""))
    bar, out = st.progress(0.0), []
    for i, sym in enumerate(tickers):
        bar.progress(i / len(tickers), text=f"{sym}, {i + 1} of {len(tickers)}…")
        tv = to_tv(sym)
        file = known.get(tv) or (f"{tv.split(':')[1]}.csv" if tv else "")
        try:
            if not tv:
                raise ValueError("unknown symbol; write EXCHANGE:SYMBOL as on TradingView")
            replaced = (DATA_DIR / file).exists()
            d = load_ohlc_csv(save_tv_history(tv, DATA_DIR / file))
            out.append([tv, file, ("Downloaded", True), parts.num(len(d)), _dmy(d["Date"].iloc[0]), _dmy(d["Date"].iloc[-1]),
                        "replaced the old file" if replaced else "—"])
        except Exception as exc:
            out.append([tv or sym, file or "—", ("Failed", False), parts.num(None), "—", "—", str(exc)])
    bar.empty()
    return out


@st.cache_data(show_spinner=False)
def universe_data(mtime: float) -> tuple[dict, dict]:
    """({"event", "sign", "retro"} sum tables, run info) of the last Universe Backtest."""
    tables = universe.read_tables(Path("__none__.xlsx") if not mtime else None)
    # sheets of runs saved with the first wording ("emiten"); done here too, so a server still holding
    # an older shared.universe in memory shows them as well
    for key, df in tables.items():
        df = df.rename(columns={"emiten": "tickers"})
        df["emiten"] = df["tickers"]   # what an older shared.universe.retro_view() reads
        if "Tag" in df.columns:
            df["Tag"] = df["Tag"].replace({"★ Semua emiten": universe.ALL_TAG})
        tables[key] = df
    return tables, (universe.read_info() if mtime else {})


UV_SWING_KINDS = ["Aspek", "Fase bulan", "Stasiun"]   # shared.backtest KIND_ASPECT, KIND_MOON, KIND_STATION


def tag_name(tag: str) -> str:
    """A Tag as shown; the one that holds every ticker has a stored name of its own."""
    return "All tickers" if tag == universe.ALL_TAG else tag


def _uv_tag_order(tags) -> list[str]:
    rest = sorted(t for t in set(tags) if t != universe.ALL_TAG)
    return ([universe.ALL_TAG] if universe.ALL_TAG in set(tags) else []) + rest


def uv_events(ev: pd.DataFrame, by: str) -> tuple[list, list]:
    """event_view() rows as a table; `by`: "Event" (one Tag's events) or "Tag" (one event in every Tag)."""
    one = by == "Event"
    cols = [table.col(by), *([table.col("Kind", "mute")] if one else []), table.col("Tickers", "num", "Tickers with this tag that met the event."),
            table.col("Passed alone", "num", f"Tickers that pass on their own: above {astro_tested.MIN_PCT:g}% swing with at least "
                                             f"{astro_tested.MIN_SAMPLES} samples."),
            table.col("Samples", "num", "Occurrences × tickers."), table.col("Swings", "num"), table.col("% swing", "bar"), table.col("% high", "num"),
            table.col("% low", "num"), table.col("Avg high → low", "sign"), table.col("Avg low → high", "sign"),
            table.col("Lift", "num", "% swing compared with an ordinary day."), *([table.col("Passed", "ok")] if one else [])]
    rows = [[r.event if one else tag_name(r.Tag), *([KIND_NAMES.get(r.kind, r.kind)] if one else []), parts.num(r.tickers), parts.num(r.lolos),
             parts.num(r.samples), parts.num(r.swings), parts.num(r.pct_swing, "{:.1f}%"), parts.num(r.pct_high, "{:.1f}%"),
             parts.num(r.pct_low, "{:.1f}%"), parts.num(r.avg_move_high, "{:+.2f}%"), parts.num(r.avg_move_low, "{:+.2f}%"),
             parts.num(r.lift, "{:.2f}×"), *([PASSED(r.passed)] if one else [])] for r in ev.itertuples()]
    return cols, rows


def uv_signs(sg: pd.DataFrame, ing: pd.DataFrame, by: str, threshold: float) -> tuple[list, list]:
    """sign_view() rows with the entry rows of event_view(); `by`: "Sign" or "Tag"."""
    one = by == "Sign"
    entries = {(r.Tag, r.event): r for r in ing.itertuples()}
    cols = [table.col(by), table.col("Tickers", "num"), table.col("Periods", "num", "Stays in the sign × tickers."), table.col("Bars / period", "num"),
            table.col("Avg change", "sign"), table.col("% up", "num"), table.col("% down", "num"), table.col("Swing H / L", "num"),
            table.col("Trend changed", "num"), table.col(f"Tickers trend ≥ {astro_tested.MIN_TREND_PCT:g}%", "num",
                                                         "Tickers whose trend changed in at least this share of their periods."),
            table.col("Entry samples", "num", "The moment the planet enters the sign, judged like any other event."),
            table.col("% swing on entry", "num"), table.col("High / low on entry", "num"), table.col("Lift on entry", "num"),
            *([table.col("Passed", "ok")] if one else [])]
    rows = []
    for r in sg.itertuples():
        e = entries.get((r.Tag, f"{r.planet} enters {r.sign}"))
        n, pct, high = (int(e.samples), e.pct_swing, e.pct_high) if e is not None else (0, None, None)
        rows.append([(f"{SIGN_SYMBOL[r.sign]}\ufe0e {r.sign}", SIGNS.index(r.sign)) if one else tag_name(r.Tag), parts.num(r.tickers), parts.num(r.periods),
                     parts.num(r.avg_bars, "{:.1f}"), parts.num(r.avg_change, "{:+.2f}%"), parts.num(r.pct_up, "{:.0f}%"), parts.num(r.pct_down, "{:.0f}%"),
                     (f"{idn(r.sh, '{:,}')} / {idn(r.sl, '{:,}')}", int(r.sh)), parts.num(r.pct_trend_changed, "{:.0f}%"), parts.num(r.lolos),
                     parts.num(n), parts.num(pct, "{:.1f}%"),
                     ("—", None) if high is None or pd.isna(high) else (f"{idn(high, '{:.0f}')} / {idn(100 - high, '{:.0f}')}", float(high)),
                     parts.num(e.lift if e is not None else None, "{:.2f}×"),
                     *([PASSED(n >= astro_tested.MIN_SAMPLES and pct is not None and not pd.isna(pct) and pct >= threshold)] if one else [])])
    return cols, rows


def uv_retro_figures(rt: pd.DataFrame) -> str:
    out = []
    for planet in (x for x in ("Mercury", "Venus") if x in set(rt["planet"])):
        g = rt[rt["planet"] == planet]
        if n := g["tickers"].sum():
            avg, share = g["chg_sum"].sum() / n, lambda c: f"{100 * g[c].sum() / n:.0f}%"
            out.append((f"{planet} ℞, {len(g)} periods × tickers = {idn(int(n), '{:,}')}, average change", parts.signed(idn(avg, "{:+.2f}%"), avg),
                        f"Up {share('up')}, down {share('down')}, trend changed {share('trend_changed')}"))
    return parts.metrics(out)


def universe_tag_report(t: dict, tag: str, thr: float) -> None:
    """Under the chart: every ticker of the chosen Tag pooled into one report like Event Backtest's."""
    ev = universe.event_view(t["event"][t["event"]["Tag"] == tag], thr)
    fam, name = parts.tabs("uv_fam", families()), tag_name(tag)
    with workspace.pane("uv"):
        if fam == 0:
            main = ev[ev["kind"].isin(UV_SWING_KINDS)].sort_values(["passed", "pct_swing"], ascending=False)
            cols, rows = uv_events(main, "Event")
            table.table("uv_ev", cols, rows, extra=[not p for p in main["passed"]], more="Show events that did not pass", csv=f"{name} events",
                        info=parts.metrics([("Tickers in this tag", idn(uv_tickers(ev), "{:,}")), ("Event types tested", idn(len(main), "{:,}")),
                                            ("Passed the filter", idn(int(main["passed"].sum()), "{:,}"), "", True)]),
                        empty="No event passes the filter. Lower the minimum % swing.")
            text = ("Samples are occurrences × tickers. Tickers counts those of this tag that met the event. Passed alone counts those above "
                    f"{astro_tested.MIN_PCT:g}% swing with at least {astro_tested.MIN_SAMPLES} samples on their own. Lift compares with an ordinary day.")
        elif fam == 1:
            rt = universe.retro_view(t["retro"][t["retro"]["Tag"] == tag]).sort_values("start", ascending=False)
            rows = [[r.planet, time_cell(r.start), time_cell(r.end), parts.num(r.tickers), parts.num(r.avg_bars, "{:.1f}"),
                     parts.num(r.avg_change, "{:+.2f}%"), parts.num(r.pct_up, "{:.0f}%"), parts.num(r.pct_down, "{:.0f}%"),
                     parts.num(r.pct_trend_changed, "{:.0f}%")] for r in rt.itertuples()]
            table.table("uv_retro", [table.col("Planet"), table.col("Start (WIB)"), table.col("End (WIB)"), table.col("Tickers", "num"),
                                     table.col("Avg bars", "num"), table.col("Avg change", "sign"), table.col("% up", "num"), table.col("% down", "num"),
                                     table.col("Trend changed", "num")], rows, csv=f"{name} retrograde", info=uv_retro_figures(rt),
                        empty="No retrograde period.")
            text = ("Average over all tickers of this tag; change runs from the Open of the first bar to the Close of the last. % up, % down and trend "
                    f"changed are shares of its tickers in that period. {TREND_NOTE}")
        else:
            body = SIGN_BODIES[fam - 2]
            sg = universe.sign_view(t["sign"][(t["sign"]["Tag"] == tag) & (t["sign"]["planet"] == body)])
            cols, rows = uv_signs(sg.assign(_o=sg["sign"].map(SIGNS.index)).sort_values("_o"), ev, "Sign", thr)
            table.table(f"uv_sign_{body}", cols, rows, csv=f"{name} {body} in sign", title=f"{body} in sign",
                        empty=f"No complete period of {body} in a sign in this data.")
            text = (f"Periods are stays in the sign × tickers. Tickers trend ≥ {astro_tested.MIN_TREND_PCT:g}% are those whose trend changed in at least "
                    f"{astro_tested.MIN_TREND_PCT:g}% of at least {astro_tested.MIN_SAMPLES} periods. The entry columns count a swing within ±1 day of "
                    "entering the sign. Passed means it meets the minimum % swing and samples.")
        parts.html(parts.note(text), pad=True)


def uv_tickers(ev: pd.DataFrame) -> int:
    main = ev[ev["kind"].isin(UV_SWING_KINDS)]
    return int(main["tickers"].max()) if len(main) else 0


def universe_event_report(t: dict, group: str, name: str) -> None:
    """Under the chart: one event and its effect on every Tag."""
    order = lambda df: df.assign(_o=(df["Tag"] != universe.ALL_TAG)).sort_values(["_o"], kind="stable")
    with workspace.pane("uv"):
        if group == "sign":
            body, sign = name.split(" in ")
            sg = universe.sign_view(t["sign"][(t["sign"]["planet"] == body) & (t["sign"]["sign"] == sign)])
            ing = universe.event_view(t["event"][t["event"]["event"] == f"{body} enters {sign}"], 60)
            cols, rows = uv_signs(order(sg.sort_values("pct_trend_changed", ascending=False)), ing, "Tag", 60)
            text = ("Periods are stays in the sign × tickers. The entry columns count a swing within ±1 day of entering the sign. "
                    '"All tickers" is the yardstick.')
        elif group == "retro":
            rt = t["retro"][t["retro"]["planet"] == name.split()[0]]
            g = rt.groupby("Tag", sort=False).agg(periods=("start", "nunique"), tickers=("tickers", "max"), n=("tickers", "sum"), chg=("chg_sum", "sum"),
                                                 up=("up", "sum"), down=("down", "sum"), tc=("trend_changed", "sum")).reset_index()
            g = order(g.assign(avg=g["chg"] / g["n"]).sort_values("avg", ascending=False))
            cols = [table.col("Tag"), table.col("Periods", "num"), table.col("Tickers", "num"), table.col("Periods × tickers", "num"),
                    table.col("Avg change", "sign"), table.col("% up", "num"), table.col("% down", "num"), table.col("Trend changed", "num")]
            rows = [[tag_name(r.Tag), parts.num(r.periods), parts.num(r.tickers), parts.num(r.n), parts.num(r.avg, "{:+.2f}%"),
                     *(parts.num(100 * x / r.n, "{:.0f}%") for x in (r.up, r.down, r.tc))] for r in g.itertuples()]
            text = 'All retrograde periods; change runs from the Open of the first bar to the Close of the last. "All tickers" is the yardstick.'
        else:
            v = universe.event_view(t["event"][(t["event"]["event"] == name) & (t["event"]["kind"] == group)], 60)
            cols, rows = uv_events(order(v.sort_values("pct_swing", ascending=False)), "Tag")
            text = ('"All tickers" is the yardstick. Swings count within ±1 day of the event; all tickers of a tag are pooled into one sample. Passed '
                    f"alone means above {astro_tested.MIN_PCT:g}% swing with at least {astro_tested.MIN_SAMPLES} samples.")
        table.table("uv_tags", cols, rows, title=f"{name}, per tag", csv=f"{name} per tag", empty="No complete period in this data.")
        parts.html(parts.note(text), pad=True)


@st.fragment
def show_universe() -> None:
    """The last Universe Backtest: a Tag's pooled report, and one event across the Tags.
    A User sees no planet aspects; every planet in sign is shown to all roles."""
    path = astro_tested.PATH
    send_chart_state(None)
    try:
        t, info = universe_data(path.stat().st_mtime if path.exists() else 0.0)
        problem = "" if len(t["event"]) else "The administrator has not run the Universe Backtest yet."
    except Exception as exc:   # open in Excel mid-save, ...
        problem = f"`{path.name}` can't be read: {html_escape(str(exc))}"
    if problem:
        with workspace.under():
            parts.html(parts.note(problem), pad=True)
        return
    if LIMITED:
        t = {**t, "event": t["event"][t["event"]["kind"] != KIND_ASPECT]}
    with workspace.side():
        with parts.head("uv", "Universe Backtest"):
            by_event = parts.tabs("uv_mode", ["By tag", "By event"], kind="seg") == 1
        with workspace.pane("uv_side"), parts.body("uv"):
            if by_event:
                options = uv_event_options(t["event"])
                pick = options[st.selectbox("Event", list(options), key="uv_event")]
            else:
                c = st.columns([3, 2])
                tag = c[0].selectbox("Tag", _uv_tag_order(t["event"]["Tag"]), key="uv_tag", format_func=tag_name)
                thr = c[1].number_input("Minimum % swing", min_value=0, max_value=100, value=60, step=5, key="uv_thr",
                                        help="An event passes when the pooled % swing of all tickers with this tag reaches this, with at least "
                                             f"{astro_tested.MIN_SAMPLES} samples.")
                n = uv_tickers(t["event"][t["event"]["Tag"] == tag])
                parts.html(parts.note(f"All <b>{idn(n, '{:,}')} tickers</b>" + ("" if tag == universe.ALL_TAG else f" tagged <b>{html_escape(tag)}</b>")
                                      + " are pooled into one sample: every occurrence in every ticker counts."))
            parts.html(parts.section("Last run"))
            parts.html(universe_facts(info))
            parts.html(parts.section("How it is tested"))
            parts.html(parts.note(f"Whole history of every ticker, ordinary swing, window ±{astro_tested.WINDOW} day. All tickers with the same tag are "
                                  "pooled into one sample. For IHSG stocks, empty bars (Open = High = Low = Close with volume 0) are left out. A ticker "
                                  f"passes on its own above {astro_tested.MIN_PCT:g}% swing (in sign: trend changed in at least "
                                  f"{astro_tested.MIN_TREND_PCT:g}% of the periods) with at least {astro_tested.MIN_SAMPLES} samples."))
    with workspace.under():
        if by_event:
            universe_event_report(t, pick[0], pick[1])
        else:
            universe_tag_report(t, tag, thr)


UV_INFO = {"Dijalankan (WIB)": "Started", "Selesai (WIB)": "Finished", "Oleh": "Run by", "Ticker di-backtest": "Tickers tested",
           "Dilewati (tidak ada / bukan harian)": "Skipped (missing or not daily)", "Gagal": "Failed", "Event lolos per ticker": "Passed on their own", "Tag": "Tags"}


def uv_event_options(ev: pd.DataFrame) -> dict[str, tuple[str, str]]:
    """{label: (group, name)} of every event to choose from: "Moon phase · Full Moon", "In sign · Moon in Aries", ..."""
    swing = ev[ev["kind"].isin(UV_SWING_KINDS)][["event", "kind"]].drop_duplicates()
    rank = {k: i for i, k in enumerate(["Fase bulan", "Stasiun", "Aspek"])}
    swing = swing.assign(_o=swing["kind"].map(rank)).sort_values(["_o", "event"])
    return ({f"{KIND_NAMES[k]} · {e}": (k, e) for e, k in zip(swing["event"], swing["kind"])}
            | {f"In sign · {b} in {x}": ("sign", f"{b} in {x}") for b in SIGN_BODIES for x in SIGNS}
            | {f"Retrograde · {x} retrograde": ("retro", f"{x} retrograde") for x in ("Mercury", "Venus")})


def _start_universe() -> None:
    if universe.start_universe(f"manual · {auth_user}"):
        log_activity("Universe Backtest", "mulai")


@st.fragment(run_every=3)
def universe_progress() -> None:
    prog = universe.progress()
    if prog.get("running"):
        total = max(prog.get("total", 0), 1)
        st.progress(prog.get("done", 0) / total,
                    text=f"Backtest {prog.get('done', 0)} of {total}: {prog.get('current', '')} "
                         f"(started {prog.get('started', '')} WIB)")
        st.session_state["uv_was_running"] = True
    elif st.session_state.pop("uv_was_running", False):
        st.rerun()   # finished: redraw the whole tab with the new result


@st.cache_data(show_spinner=False)
def universe_info(mtime: float) -> dict:
    """The run information of the last Universe Backtest, without its tables."""
    return universe.read_info() if mtime else {}


def _universe_info() -> dict:
    path = astro_tested.PATH
    try:
        return universe_info(path.stat().st_mtime if path.exists() else 0.0)
    except Exception:            # open in Excel mid-save
        return {}


def universe_facts(info: dict) -> str:
    return parts.facts([(UV_INFO[k], _dmy(v, True) + " WIB" if "WIB" in k else idn(int(v), "{:,}") if str(v).isdigit() else html_escape(str(v))) for k, v in info.items() if k in UV_INFO])


def render_db_universe() -> None:
    """Administrator > Database > Universe Backtest: run it, then the result."""
    prog = universe.progress()
    parts.html(parts.note("Backtests every price file in Tag DB, about 1 second per ticker, in the background, so you can leave this page. Events that pass "
                          "for one ticker go to the sheet <b>Astro Tested Event</b>, the results pooled per tag to the sheets <b>Universe Event, Sign and "
                          f"Retro</b> of {astro_tested.PATH.name}."))
    b = st.columns([1.2, 1, 2], vertical_alignment="center")
    b[0].button("Run Universe Backtest", key="uv_run", type="primary", width="stretch", icon=":material/play_arrow:",
                disabled=bool(prog.get("running")), on_click=_start_universe)
    if b[1].button("See the results", key="uv_results", width="stretch"):
        st.session_state["nav_sel"] = "universe"
        st.rerun()
    universe_progress()
    if prog.get("error") and not prog.get("running"):
        st.error(f"The Universe Backtest failed: {prog['error']}")
    elif (last := prog.get("last")) and not prog.get("running"):
        st.success(f"Finished {last['finished']} WIB: **{last['tested']}** tickers backtested ({last['seconds']:.0f} seconds), "
                   f"**{idn(last['rows'], '{:,}')}** events passed for single tickers" + (f", **{last['tags']}** tags." if "tags" in last else ".")
                   + (f" Skipped {last['skipped']}." if last["skipped"] else "")
                   + (f" Failed: {', '.join(last['failed_list'])}." if last["failed"] else ""))
    if info := _universe_info():
        parts.html(parts.section("Last run"))
        parts.html(universe_facts(info))


DB_TABS = ["Auto update", "Intraday", "Files", "Universe Backtest", "Download prices"]


def render_database() -> None:
    """Administrator: the price files in data/ (auto update, intraday, file list, Universe Backtest, downloader)."""
    with workspace.under():
        tab = parts.tabs("db", DB_TABS)
        with workspace.pane(f"db{tab}"), parts.body(f"db{tab}"):
            (db_update_panel, render_db_intraday, render_db_files, render_db_universe, render_db_download)[tab]()
    with workspace.side():
        parts.head("dbside", "Database")
        with parts.body("dbside"):
            status, intraday, done = db_status(), intraday_collect.read_status(), _universe_info().get("Selesai (WIB)")
            last = lambda run: _dmy(pd.Timestamp(run["finished"]), True) if run else "—"
            parts.html(parts.facts([
                ("Price files in Tag DB", idn(len(ticker_names(tag_db_mtime())), "{:,}")),
                ("Next price update", f'<span class="cg-au">{next_slot(now_wib()):%d/%m/%y %H:%M}</span>'),
                ("Last price update", last(status.get("last_run"))), ("Intraday collection", f"every day {intraday_collect.SLOT}"),
                ("Last intraday collection", last(intraday.get("last_run"))), ("Trend update", f"every day {TREND_SCHEDULE}"),
                ("Last trend update", last(status.get("trend_last_run"))), ("Last Universe Backtest", _dmy(done, True) if done else "—")]))
            parts.html(parts.note("All times are WIB. A price file with a newer price on TradingView gets the missing bars at each update."))


def _traded_days(dates: list[str]) -> list[str]:
    """Those of `dates` on which IDX Composite moved: the exchange was open."""
    path = DATA_DIR / "^JKSE.csv"
    if not path.exists():
        return []
    df = load_ohlc_csv(path)
    return sorted(set(df.loc[df["High"] != df["Low"], "Date"].dt.strftime("%Y-%m-%d")) & set(dates))


def _dmy_full(day: str) -> str:
    return f"{day[8:10]}-{day[5:7]}-{day[:4]}"


def render_holidays() -> None:
    """Administrator: the BEI holidays (db/ihsg_holidays.csv). See shared/market_holidays.py."""
    saved = load_ihsg_holidays()
    with workspace.side():
        parts.head("hol", "Add closed days")
        with parts.body("hol"):
            if msg := st.session_state.pop("holidays_msg", None):
                st.success(msg)
                st.session_state.pop("holidays_text", None)      # saved: start with an empty box
            holidays_form(saved)
            parts.html(parts.note("For Indonesian stocks and IHSG only. Closed days are left out of the chart, the backtests, Vibrational Dates and the trend. "
                                  "Price data is not changed: take a date off the list and its bar comes back. Saturdays and Sundays need no entry."))
    with workspace.under():
        years = sorted({d[:4] for d in saved}, reverse=True)
        with parts.head("hols", "Closed days"):
            year = st.selectbox("Year", ["All", *years], index=1, key="holidays_year", label_visibility="collapsed", width=110) if saved else "All"
        with workspace.pane("hols"), parts.body("hols"):
            if not saved:
                parts.html(parts.note("No closed days on the list yet."))
                return
            shown = [d for d in saved if year in ("All", d[:4])]
            parts.html(parts.note(f"{len(shown)} dates" + (f" of {len(saved)} in all years" if len(shown) < len(saved) else "")
                                  + ". Tick Delete, then press the button below the list."))
            day = [pd.Timestamp(d) for d in shown]
            rows = pd.DataFrame({"Delete": False, "Date": [_dmy_full(d) for d in shown], "Day": [d.day_name() for d in day], "Month": [d.month_name() for d in day]})
            edited = st.data_editor(rows, hide_index=True, width="stretch", height="content", disabled=["Date", "Day", "Month"], key=f"holidays_ed_{year}_{holidays_version()}")
            gone = [d for d, x in zip(shown, edited["Delete"]) if x]
            if st.button(f"Delete {len(gone)} dates from the list" if gone else "Delete ticked dates", disabled=not gone, key="holidays_del"):
                save_ihsg_holidays([d for d in load_ihsg_holidays() if d not in gone])
                log_activity("Libur bursa", f"hapus {len(gone)}: {', '.join(map(_dmy_full, gone[:10]))}")
                st.session_state["holidays_msg"] = f"{len(gone)} dates removed from the list."
                st.rerun()


def holidays_form(saved: list[str]) -> None:
    with st.form("holidays_add"):
        text = st.text_area("Dates (DD-MM-YYYY)", key="holidays_text", height=180, placeholder="For example:\n01-01-2027\n29-01-2027\n17-02-2027",
                            help="One date per line, or separated by commas or spaces. You can paste a whole list.")
        force = st.checkbox("Save even if there was trading on that date", key="holidays_force")
        if not st.form_submit_button("Add dates", type="primary", icon=":material/add:"):
            return
        days, weekend, bad = parse_dates(text)
        traded = [] if force else _traded_days(days)
        new = [d for d in days if d not in saved]
        if bad:
            st.error(f"Not saved. These dates can't be read (use DD-MM-YYYY): {', '.join(bad[:20])}")
        elif traded:
            st.error("Not saved. IHSG was traded on these dates, so they may be typing mistakes: "
                     f"**{', '.join(map(_dmy_full, traded[:20]))}**. If they are right, tick **Save even if there was trading** and add them again.")
        elif not days and not weekend:
            st.warning("Enter at least one date.")
        else:
            save_ihsg_holidays([*saved, *new])
            log_activity("Libur bursa", f"tambah {len(new)}: {', '.join(map(_dmy_full, new[:10]))}")
            st.session_state["holidays_msg"] = (
                f"{len(new)} dates added."
                + (f" {len(days) - len(new)} were already on the list." if len(days) > len(new) else "")
                + (f" {len(weekend)} left out because they are a Saturday or Sunday: {', '.join(weekend[:10])}." if weekend else ""))
            st.rerun()


# ---------------------------------------------------------------- navigation
# Two rows above the chart: the groups, then the pages of the open group. The view keys are fixed (access rules, the
# bridge and old links use them); the names are what the user reads.
NAV_TIME_GEOMETRY, NAV_ASTRONOMY = TOOLS[0][0], TOOLS[1][0]
TG_VIEWS = [("Vibrational Dates", "tg"), ("Weight Backtest", "tg_backtest")]
NAV_GROUPS = [
    (NAV_TIME_GEOMETRY, TG_VIEWS),
    (NAV_ASTRONOMY, [(label, view) for label, view in ASTRO_VIEWS if view_allowed(view)]),
    ("Market", [("Fear & Greed", "feargreed")]),
    ("More", [("Gann", "gann"), ("BaZi", "bazi")]),      # not built yet
]
COMING_SOON = {"gann", "bazi"}
if is_admin(auth_user):
    NAV_GROUPS.append(("Administrator", [("User Log", "userlog"), ("Accounts", "accounts"),
                                         ("Database", "database"), ("Holidays", "holidays")]))
CHARTLESS_VIEWS = ADMIN_VIEWS | COMING_SOON | {"feargreed"}      # pages that are not about the loaded ticker


def update_prices(row: dict) -> None:
    """Bring a price file up to date from TradingView. Any problem leaves the saved file as it is and becomes a
    short message on the page."""
    name = row["id"]
    try:
        res = update_price_file(DATA_DIR / row["file"], symbol=ticker_symbols(tag_db_mtime()).get(row["file"]))
        problem, warnings = "" if res.status in ("updated", "up_to_date") else res.message or res.status, res.warnings
    except Exception as exc:
        problem, warnings = str(exc) or type(exc).__name__, []
    if problem:
        log_activity("Update harga gagal", f"{name}: {problem}")
        st.session_state["notice"] = f"Couldn't update the prices of {name}. Showing the saved data."
    elif warnings:
        st.session_state["notice"] = f"{name}: " + " ".join(warnings)


LOADER_HTML = """<style>
.cg-loader { position:fixed; inset:0; z-index:999999; display:flex; flex-direction:column; align-items:center;
  justify-content:center; gap:22px; background:rgba(24,26,40,.6); backdrop-filter:blur(2px); }
/* 3.4s loop: five coins fall one by one, each its own way, then the stack slides away as one */
.cg-coins { position:relative; width:220px; height:150px; overflow:hidden; }
.cg-stack { position:absolute; inset:0; animation:cg-slide 3.4s ease-in-out infinite; }
.cg-coin { position:absolute; left:80px; width:60px; height:18px; border-radius:50%; opacity:0;
  background:radial-gradient(ellipse at 40% 35%, #ffe58a, #f2b632 60%, #c98a12);
  box-shadow:0 5px 0 #a8700c, inset 0 0 0 2px rgba(255,255,255,.3);
  animation-duration:3.4s; animation-iteration-count:infinite; animation-fill-mode:both; }
.cg-coin:nth-child(1) { bottom:5px;  animation-name:cg-drop; }
.cg-coin:nth-child(2) { bottom:16px; animation-name:cg-spin; }
.cg-coin:nth-child(3) { bottom:27px; animation-name:cg-arc; }
.cg-coin:nth-child(4) { bottom:38px; animation-name:cg-wobble; }
.cg-coin:nth-child(5) { bottom:49px; animation-name:cg-squash; }
/* 1: straight drop with a small bounce */
@keyframes cg-drop {
  0% { transform:translateY(-120px); opacity:0; animation-timing-function:ease-in; }
  2% { opacity:1; }
  8% { transform:translateY(0); animation-timing-function:ease-out; }
  10% { transform:translateY(-10px); animation-timing-function:ease-in; }
  12%, 100% { transform:translateY(0); opacity:1; } }
/* 2: spins (flips) on the way down */
@keyframes cg-spin {
  0%, 12% { transform:translateY(-130px) scaleX(1); opacity:0; }
  13% { opacity:1; }
  16% { transform:translateY(-90px) scaleX(-1); }
  19% { transform:translateY(-45px) scaleX(1); }
  22% { transform:translateY(-12px) scaleX(-1); }
  24%, 100% { transform:translateY(0) scaleX(1); opacity:1; } }
/* 3: comes in on an arc from the left, tilted */
@keyframes cg-arc {
  0%, 24% { transform:translate(-90px,-120px) rotate(-35deg); opacity:0; }
  25% { opacity:1; }
  30% { transform:translate(-30px,-60px) rotate(-15deg); }
  35% { transform:translate(4px,0) rotate(6deg); }
  37%, 100% { transform:translate(0,0) rotate(0); opacity:1; } }
/* 4: drops from the right and wobbles into place */
@keyframes cg-wobble {
  0%, 37% { transform:translate(70px,-125px) rotate(25deg); opacity:0; }
  38% { opacity:1; }
  44% { transform:translate(0,0) rotate(-12deg); }
  46% { transform:rotate(9deg); }
  48% { transform:rotate(-5deg); }
  50%, 100% { transform:translate(0,0) rotate(0); opacity:1; } }
/* 5: fast drop, squashes on impact, springs back */
@keyframes cg-squash {
  0%, 50% { transform:translateY(-140px) scale(1,1); opacity:0; animation-timing-function:ease-in; }
  51% { opacity:1; }
  56% { transform:translateY(3px) scale(1.25,.6); }
  59% { transform:translateY(-14px) scale(.9,1.15); }
  62%, 100% { transform:translateY(0) scale(1,1); opacity:1; } }
/* the finished stack slides out as one, then the loop restarts */
@keyframes cg-slide {
  0%, 70% { transform:translateX(0); opacity:1; }
  86% { transform:translateX(150px); opacity:0; }
  99.9% { transform:translateX(150px); opacity:0; }
  100% { transform:translateX(0); opacity:0; } }
.cg-loader-text { color:#fff; font-size:15px; text-shadow:0 1px 3px rgba(0,0,0,.6); }
@keyframes cg-fadein { from { opacity:0; visibility:hidden; } to { opacity:1; visibility:visible; } }
</style>
<div class="cg-loader"><div class="cg-coins"><div class="cg-stack"><div class="cg-coin"></div>
<div class="cg-coin"></div><div class="cg-coin"></div><div class="cg-coin"></div><div class="cg-coin"></div></div></div>
<div class="cg-loader-text">{text}</div></div>"""


def show_loader(text: str, delay: float = 0):
    """Full-page loading overlay (five coins falling onto a stack, which then slides away) until the
    returned placeholder is emptied or the app reruns. With `delay` (seconds) it fades in only
    when the work takes that long, so quick (cached) work never flashes it."""
    ph = st.empty()
    html = LOADER_HTML.replace("{text}", html_escape(text))
    if delay:
        html = html.replace('<div class="cg-loader">',
                            f'<div class="cg-loader" style="animation:cg-fadein .25s {delay:g}s both">', 1)
    ph.markdown(html, unsafe_allow_html=True)
    return ph


@contextmanager
def loading(text: str, delay: float = 0):
    """`with loading("…"):` shows the coin loader while the block runs."""
    ph = show_loader(text, delay)
    try:
        yield
    finally:
        ph.empty()


# The same coins, drawn on every run but shown by CSS alone: only while Streamlit marks the app
# as running (page switch, calculation, backtest, first Calendar trend scan, ...) for longer than
# 0.6 s, so quick reruns never flash it. It disappears by itself when the run ends, even on an
# error. A loader from show_loader() (with its own text) takes its place.
#
# One <style> block only: markdown ends an HTML block at the line holding "</style>", so a
# second "<style>" glued onto that line made the rest of the CSS show up as page text.
BUSY_CSS = """
.cg-busy { opacity:0; visibility:hidden; pointer-events:none; transition:opacity .15s, visibility 0s .15s; }
.cg-busy .cg-stack, .cg-busy .cg-coin { animation-play-state:paused; }
[data-testid="stApp"]:is([data-test-script-state="running"], [data-test-script-state="rerunRequested"]) .cg-busy {
  opacity:1; visibility:visible; pointer-events:auto; transition:opacity .25s .6s, visibility 0s .6s; }
[data-testid="stApp"]:is([data-test-script-state="running"], [data-test-script-state="rerunRequested"]) .cg-busy :is(.cg-stack, .cg-coin) {
  animation-play-state:running; }
[data-testid="stApp"]:has(.cg-loader:not(.cg-busy)) .cg-busy { display:none; }
.st-key-cg_busy { position:absolute; width:0; height:0; overflow:visible; }
"""
BUSY_HTML = (LOADER_HTML.replace("<style>", "<style>" + BUSY_CSS, 1)
             .replace('class="cg-loader"', 'class="cg-loader cg-busy"')
             .replace("{text}", "Working, please wait…"))


def prepare_new_data(tagged: pd.DataFrame, name: str, market: str) -> None:
    """New chart data: drop the old backtest results, run the default Astronomy backtest (at the
    data's timeframe), then the Time Geometry backtest, whose setting
    goes to the Calculator."""
    for key in ("backtest", "tg_backtest", "tg_weights"):
        st.session_state.pop(key, None)
    auto_astro_backtest(tagged, name, market)
    period = int(st.session_state.get("tgbt_period", 1))
    try:
        result = run_tg_backtest(swings_tagged(backtest_bars(tagged, name, market), period), history=TG_LAST_N)
    except ValueError:   # too few swings to score
        return
    run_key = (name, len(tagged), str(tagged["Date"].iloc[-1]), period)
    st.session_state["tg_backtest"] = {"key": run_key, "result": result}
    # +-1 bar is left as it is (default OFF): only "Apply to Vibrational Dates" on the Backtest page sets it
    st.session_state["tg_weights"] = {"id": uuid.uuid4().hex, "label": f"{name} · {swing_source_label(period)}",
                                      "unit": tg_unit(tagged),
                                      **result["setting"], "tolOn": None, "tolW": None}


def show_timeframe(base: pd.DataFrame, name: str, market: str, tf: str) -> bool:
    """Make `tf` (see active_tf) the timeframe of the loaded data `base`: chart, backtests and Calculator all
    read st.session_state["df"]. False, with the reason in "tf_note", when its candles cannot be had; the data
    shown before then stays."""
    note = ""
    if tf in INTRADAY:
        symbol = tv_symbol(name)
        try:
            if not symbol:
                raise RuntimeError("this file has no TradingView symbol in Tag DB")
            got = load_intraday(symbol, tf)
        except Exception as exc:
            st.session_state["tf_note"] = f"The timeframe {INTRADAY[tf]} can't be opened: {exc}."
            return False
        df = tag_bars(got.df)
        if has_bei_holidays(name, market):
            df = trading_bars(df)
        note = (f"{INTRADAY[tf]} from TradingView **{got.symbol}**"
                + (" (spot/CFD prices, which can differ a little from the daily chart of the future)" if got.alternative else "")
                + f", {idn(len(df), '{:,}')} candles, {_dmy(df['Date'].iloc[0], True)} to {_dmy(df['Date'].iloc[-1], True)} WIB"
                + (", BEI data delayed by about 10 minutes" if symbol.startswith("IDX:") else "")
                + (f". Not updated, showing the stored data ({got.stale})" if got.stale else "")
                + ". Click the timeframe again to update.")
    elif tf in TIMEFRAMES and not (tf == "D" and is_daily(base)):
        df = tag_bars(resample_ohlc(base, tf))
    else:
        df, tf = base, ""
    st.session_state.update(base_df=base, df=df, name=name, market=market, chart_tf=tf, tf_note=note)
    prepare_new_data(df, name, market)
    return True


def show_loaded(tagged: pd.DataFrame, name: str, market: str) -> None:
    """Newly loaded data at the timeframe that was picked before, or as loaded when it has none. An
    Indonesian ticker is shown and calculated without its bars on BEI holidays."""
    st.session_state.update(raw_df=tagged, holidays_seen=holidays_version())
    if has_bei_holidays(name, market):
        tagged = trading_bars(tagged)
    if not show_timeframe(tagged, name, market, active_tf()):
        reason = st.session_state["tf_note"]
        show_timeframe(tagged, name, market, "")
        st.session_state["tf_note"] = f"{reason} Chart memakai timeframe asli data."


@st.cache_data
def ticker_names(mtime: float) -> dict[str, str]:
    """{"BBCA.csv": "PT Bank Central Asia Tbk", ...} from Tag DB.xlsx, so the file picker can be
    searched by long name too. `mtime` reloads an edited workbook."""
    try:
        return {e["file"]: e["name"] for e in load_db_files()} if mtime else {}
    except Exception:
        return {}


@st.cache_data
def ticker_symbols(mtime: float) -> dict[str, str]:
    """{"^DJI.csv": "TVC:DJI", "BBCA.csv": "IDX:BBCA", ...}: the TradingView symbol Tag DB.xlsx records per file,
    so the Load update works for indices, futures, crypto and forex too."""
    try:
        return {e["file"]: e["symbol"] for e in load_db_files()} if mtime else {}
    except Exception:
        return {}


@st.cache_data
def _tickers(files: tuple[str, ...], mtime: float) -> list[dict]:
    if not mtime:
        return ticker_list(list(files), [], set(), [])
    return ticker_list(list(files), load_db_files(), {s["code"] for s in load_idx_tags()}, instruments.load_other_tag())


def tickers() -> list[dict]:
    """Every ticker the chart can open (shared/tickers.py)."""
    files = sorted(p.name for p in DATA_DIR.glob("*.csv")) if DATA_DIR.exists() else []
    return _tickers(tuple(files), tag_db_mtime())


def load_prices(source, name: str, market: str, action: str, uploaded: bool = False) -> bool:
    """Read a price CSV (a path or its bytes) and make it the data of the chart and every calculation. False, with
    the reason in "error", when it cannot be read; the data shown before then stays. An uploaded file is shown at
    its own timeframe: the one picked before may not exist for it."""
    try:
        tagged = tag_bars(load_ohlc_csv(source))
        CACHE_DIR.mkdir(exist_ok=True)
        tagged.to_csv(CACHE_DIR / f"{name}_tags.csv", index=False)
    except Exception as exc:  # show the reason instead of crashing the app
        st.session_state["error"] = f"Couldn't open {name}: {exc}"
        log_activity("Load data gagal", f"{name}: {exc}")
        return False
    st.session_state.update(uploaded=uploaded, name=name)       # both decide whether BEI holidays apply
    if uploaded:
        st.session_state["chart_tf"] = ""
    show_loaded(tagged, name, market)
    st.session_state.pop("error", None)
    log_activity(action, f"{name} · {MARKETS[market]}")
    return True


def load_ticker(row: dict, market: str | None = None, action: str = "Load data", update: bool = True) -> bool:
    """Open a row of tickers() with its newest prices. `market`: the user's choice for a file without one."""
    loader = show_loader(f"Loading {row['id']}…")
    try:
        if update:
            update_prices(row)
        return load_prices(DATA_DIR / row["file"], row["id"], market or row["market"], action)
    finally:
        loader.empty()


def choose_ticker(row: dict | None) -> None:
    """The user picked a ticker; one whose market is not known opens the market question first."""
    if row is None:
        return
    if row["market"] is None:
        st.session_state["dialog"] = ("market", row["id"])
    else:
        load_ticker(row)


MARKET_HINT = ["BEI holidays are skipped.", "No BEI holidays. Trading days follow the data."]
NO_MARKET = "Choose IHSG or Global first."


def ask_market(key: str) -> str | None:
    """IHSG or Global, nothing chosen beforehand: a wrong guess would shift every future date."""
    return st.radio("Market", list(MARKETS), index=None, key=key, format_func=MARKETS.get, captions=MARKET_HINT)


def load_upload(name: str, content: bytes, market: str | None) -> str:
    """Show an uploaded CSV; it is not kept in data/. Returns what went wrong, "" when it is on the chart."""
    if market not in MARKETS:
        return NO_MARKET
    loader = show_loader(f"Loading {name}…")
    try:
        if load_prices(content, Path(name).stem, market, "Upload data", uploaded=True):
            return ""
    finally:
        loader.empty()
    return f"Couldn't read {name}: " + st.session_state.pop("error").split(": ", 1)[-1]


def close_dialog() -> None:
    st.session_state.pop("dialog", None)


@st.dialog("Upload prices", on_dismiss=close_dialog)
def upload_dialog() -> None:
    """Opened by "Upload CSV" in the chart's ticker search."""
    file = st.file_uploader("CSV file", type=["csv"], key="up_file",
                            help="Columns: Date, Open, High, Low, Close. Volume is optional.")
    market = ask_market("up_market")
    st.caption("The file is only used in this session. It is not saved to the database.")
    if not st.button("Load", key="up_load", type="primary", width="stretch"):
        return
    problem = load_upload(file.name, file.getvalue(), market) if file else "Choose a CSV file first."
    if problem:
        st.error(problem)
        return
    close_dialog()
    st.rerun()


@st.dialog("Choose the market", on_dismiss=close_dialog)
def market_dialog(row: dict) -> None:
    """Opened for a ticker whose market the database does not know."""
    st.write(f"The database has no market for **{row['id']}**.")
    market = ask_market("pick_market")
    if not st.button("Load", key="pick_load", type="primary", width="stretch"):
        return
    if market is None:
        st.error(NO_MARKET)
        return
    close_dialog()
    load_ticker(row, market)
    st.rerun()


def _nav_select(view: str) -> None:
    st.session_state["show_prices"] = False
    st.session_state["nav_sel"] = view


def _nav_group(group: str) -> None:
    """A group opens the page last used in it, its first one the first time."""
    views = [view for _, view in dict(NAV_GROUPS)[group]]
    last = st.session_state.get("nav_last", {}).get(group)
    st.session_state["show_prices"] = False
    st.session_state["nav_sel"] = last if last in views else views[0]


def top_nav() -> tuple[str, str, str]:
    """The menu. Returns (group, view key, view name) of the open page."""
    views = {view: (group, label) for group, items in NAV_GROUPS for label, view in items}
    sel = st.session_state.setdefault("nav_sel", "tg")
    if sel not in views:
        sel = st.session_state["nav_sel"] = "tg"
    group, name = views[sel]
    st.session_state.setdefault("nav_last", {})[group] = sel
    with st.container(key="cg_head"):
        st.markdown(f'<div class="cg-logo"><img src="{workspace.picture("logo-small.webp")}" alt=""></div>{sky.strip_sky()}',
                    unsafe_allow_html=True)
        with st.container(key="cg_groups", horizontal=True):
            st.markdown('<div class="cg-brand">ChronoGaze</div>', unsafe_allow_html=True, width="content")
            for i, (label, _) in enumerate(NAV_GROUPS):
                st.button(label, key=f"navg_{i}", type="primary" if label == group else "secondary",
                          on_click=_nav_group, args=(label,))
            with st.popover(auth_user, icon=":material/person:"):
                st.button("Log out", key="logout", on_click=logout, type="tertiary")
        with st.container(key="cg_pages", horizontal=True):
            for label, view in dict(NAV_GROUPS)[group]:
                st.button(label, key=f"navc_{view}", type="primary" if view == sel else "secondary",
                          on_click=_nav_select, args=(view,))
    return group, sel, name


def status_line() -> None:
    """How fresh the data is and which days are skipped, below the workspace."""
    parts = []
    if "df" in st.session_state:
        df = st.session_state["df"]
        parts.append(f"Data to {_dmy(df['Date'].iloc[-1], not is_daily(df))}")
    parts.append(f"Next update {next_slot(now_wib().replace(tzinfo=None), DB_SCHEDULE):%H:%M} WIB")
    if "df" in st.session_state and has_bei_holidays(st.session_state["name"], st.session_state["market"]):
        parts.append("BEI holidays skipped")
    parts.append(version_label())
    st.markdown('<div class="cg-stat">' + "".join(f"<span>{html_escape(p)}</span>" for p in parts) + "</div>",
                unsafe_allow_html=True)


def on_bridge() -> None:
    """Callback of the hidden bridge input. The message is handled by the run that follows, in its fixed place on the
    page: what a callback draws (a loader) would push every element down and make the chart load again."""
    st.session_state["bridge_message"] = str(st.session_state.get("cg_bridge_in", ""))


def handle_message(text: str) -> None:
    """What the chart and the Calendar wrote into the bridge input as "message|nonce":
    LOAD:<ticker> and UPLOAD (the chart's ticker label), TF:<timeframe>, BTMIN:<percent>, PX (price table) and
    SMP:<n> (a sample clicked on the chart, row n of the open table), or a stock code
    (an Emiten chip in the Calendar: download that stock's full daily history or update it, load it and open
    Event Backtest). Anything else is ignored."""
    message = text.split("|")[0].strip()
    if message == "PX":
        st.session_state["show_prices"] = not st.session_state.get("show_prices")
        return
    if message.startswith("SMP:"):       # a sample clicked on the chart: the same as clicking its row
        if (n := message[4:]).isdigit() and "smp_state" in st.session_state:
            st.session_state[st.session_state["smp_state"]] = n
        return
    if message == "UPLOAD":
        st.session_state["dialog"] = "upload"
        return
    if message.startswith("LOAD:"):
        choose_ticker(find_ticker(tickers(), message[5:]))
        return
    code = message.upper()
    # the chart's "Event Backtest" % input sends "BTMIN:65|nonce"
    if m := re.fullmatch(r"BTMIN:(\d+(?:\.\d+)?)", code):
        st.session_state["bt_next_min"] = min(100.0, max(0.0, float(m[1])))
        return
    # the chart's timeframe buttons send "TF:W|nonce" or "TF:5|nonce" ("TF:" = the data's own timeframe)
    if (m := re.fullmatch(r"TF:([DWM]?|\d+)", code)) and (m[1] in INTRADAY or not m[1].isdigit()):
        if "df" in st.session_state:
            base, name = st.session_state.get("base_df", st.session_state["df"]), st.session_state["name"]
            loader = show_loader(f"Loading {name} {INTRADAY.get(m[1], '')}…")
            try:
                show_timeframe(base, name, st.session_state["market"], m[1])
            finally:
                loader.empty()
            log_activity("Timeframe", chart_name())
        return
    if not re.fullmatch(r"[A-Z0-9]{2,8}", code):
        return
    if not view_allowed("calendar"):   # the Calendar is not open to this account
        log_activity("Akses ditolak", f"Calendar → {code}")
        return
    path = DATA_DIR / f"{code}.csv"
    new = not path.exists()
    if new:
        loader = show_loader(f"Downloading {code} from TradingView…")
        try:
            from shared.db_update import save_tv_history
            save_tv_history(f"IDX:{code}", path)
        except Exception as exc:
            st.session_state["error"] = f"Couldn't download {code} from TradingView: {exc}"
            return
        finally:
            loader.empty()
    if load_ticker({"id": code, "file": path.name, "market": "ihsg"}, action="Load dari Calendar", update=not new):
        st.session_state["nav_sel"] = "backtest"


# Data loaded before the market choice existed: make the user load it again
# rather than guess its market.
if "df" in st.session_state and "market" not in st.session_state:
    del st.session_state["df"]

with st.container(key="cg_busy"):
    st.markdown(BUSY_HTML, unsafe_allow_html=True)

with st.container(key="cg_load"):        # always there, so a loader or a message never moves what comes after it
    if message := st.session_state.pop("bridge_message", None):
        handle_message(message)
    # First page after signing in: IDX Composite. Once per session, so a failure is not tried again on every click.
    if "df" not in st.session_state and not st.session_state.get("first_load"):
        st.session_state["first_load"] = True
        choose_ticker(find_ticker(tickers(), DEFAULT_TICKER))
    if ("df" in st.session_state and "raw_df" in st.session_state and st.session_state.get("holidays_seen") != holidays_version()
            and has_bei_holidays(st.session_state["name"], st.session_state["market"])):
        # the administrator changed the BEI holidays: chart and calculations start again without them
        show_loaded(st.session_state["raw_df"], st.session_state["name"], st.session_state["market"])

st.markdown("\n".join((workspace.WORK_CSS, table.TABLE_CSS, parts.PARTS_CSS)), unsafe_allow_html=True)
nav, nav_view, nav_view_label = top_nav()
offstage = workspace.hidden()        # scripts and the bridge: needed by the browser, never seen
with offstage, st.container(key="cg_bridge"):
    st.text_input("bridge", key="cg_bridge_in", on_change=on_bridge, label_visibility="collapsed")

if st.session_state.get("logged_view") != nav_view:   # one row per menu change, not per rerun
    st.session_state["logged_view"] = nav_view
    log_activity("Buka menu", f"{nav} · {nav_view_label}")

# ---------------------------------------------------------------- main
focus_sent = False   # set when a backtest report told the chart what to highlight
show_chart = nav_view not in CHARTLESS_VIEWS
with st.container(key="cg_msgs"):
    if "error" in st.session_state:
        st.error(st.session_state["error"])
    if show_chart and (note := st.session_state.get("tf_note")):
        st.caption(note)
if notice := st.session_state.pop("notice", None):
    st.toast(notice, icon="⚠️", duration="long")
match st.session_state.get("dialog"):
    case "upload":
        upload_dialog()
    case ("market", ticker) if row := find_ticker(tickers(), ticker):
        market_dialog(row)


def first_pick() -> None:
    """No data at all (the first load failed): offer the tickers here, since there is no chart to pick one from."""
    st.title("ChronoGaze")
    st.write("Choose a ticker to start.")
    st.selectbox("Ticker", tickers(), index=None, key="first_pick", placeholder="Search code or name",
                 format_func=lambda r: f"{r['id']} · {r['name']}" if r["name"] else r["id"],
                 on_change=lambda: st.session_state.update(bridge_message=f"LOAD:{st.session_state['first_pick']['id']}"))


def price_table(df: pd.DataFrame) -> None:
    """Every bar of the chart, newest first (the chart's "Price data" button)."""
    shown = df.iloc[::-1]
    clock = not is_daily(df)
    with st.container(key="cg_act_px"):
        if st.button(f"Back to {nav_view_label}", key="px_back", type="tertiary", icon=":material/arrow_back:"):
            st.session_state["show_prices"] = False
            st.rerun()
    rows = [[(_dmy(d, clock), int(d.timestamp())), *((idn(p, "{:,.2f}"), p) for p in ohlc), (idn(v, "{:,.0f}"), v)]
            for d, *ohlc, v in zip(shown["Date"], shown["Open"], shown["High"], shown["Low"], shown["Close"], shown["Volume"])]
    with workspace.pane("px"):
        table.table("prices", [table.col("Date"), *(table.col(c, "num") for c in ("Open", "High", "Low", "Close", "Volume"))], rows,
                    title=f"Price data, {idn(len(df), '{:,}')} bars", csv=f"{chart_name()} prices")


def render_dates() -> None:
    """Vibrational Dates: the Time Geometry page with the chart's swings filled in. It draws both panels itself."""
    with workspace.tool():
        components.html(time_geometry_html(), height=TOOL_HEIGHT)


def render_astronomy(view: str) -> None:
    """Calendar, Aspect Seeker, Retrograde or Sky Calculator: one HTML page that draws both panels itself."""
    with loading("Loading…", delay=0.6):
        html = astronomy_view(view)
    with workspace.tool():
        components.html(html, height=TOOL_HEIGHT)


def render_page(view: str) -> None:
    """The panels of the open page."""
    if not view_allowed(view):   # reached without the menu (edited state, old link, role just changed)
        log_activity("Akses ditolak", view)
        st.session_state["nav_sel"] = "tg"
        with workspace.under():
            st.error("You don't have access to this page.")
        return
    if view in COMING_SOON:
        with workspace.under():
            st.markdown(workspace.night(sky.full_sky(), f"{nav_view_label} is coming soon", "This tool is still being built."),
                        unsafe_allow_html=True)
        return
    if view == "feargreed":      # the whole market: it has a chart of its own
        fear_greed_page.render(DATA_DIR, LWC_URL, loading)
        return
    if st.session_state.get("show_prices") and show_chart and "df" in st.session_state:
        with workspace.under():
            price_table(st.session_state["df"])
        return
    if page := {"tg": render_dates, "tg_backtest": render_tg_backtest, "backtest": render_backtest, "combo": render_combo, "universe": show_universe}.get(view):   # pages that fill both panels
        page()
        return
    if view not in ADMIN_VIEWS:
        render_astronomy(view)
        return
    {"userlog": render_user_log, "accounts": render_manage_account, "database": render_database, "holidays": render_holidays}[view]()


with workspace.work():
    if show_chart and "df" in st.session_state:
        with workspace.chart():
            render_chart(st.session_state["df"], chart_name())
    if show_chart and "df" not in st.session_state:
        with workspace.under():
            first_pick()
    else:
        render_page(nav_view)
status_line()

with offstage:
    if show_chart and "df" in st.session_state and nav_view != "tg" and view_allowed("tg"):
        # The chart's Top 5 lines come from the Calculator (localStorage 'cg.tg.top5'). Off its own
        # page the Calculator runs hidden, so a new score (new data, backtest weights, another
        # swing indicator in the chart) still updates the lines.
        components.html(time_geometry_html(), height=0)
    if "df" in st.session_state and not focus_sent:   # no report on this page: nothing to highlight
        send_chart_state(None)
