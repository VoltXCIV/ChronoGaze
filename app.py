"""ChronoGaze chart viewer.

Run:  streamlit run app.py

Shows a price file from data/ (chosen from the ticker label on the chart) as an
interactive candlestick chart drawn with TradingView's open-source Lightweight
Charts library, with the Time Geometry and Astronomy tools below it.
"""
import json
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
                         is_admin, load_devices, load_users, logout, require_login, reset_device, role_of,
                         set_role, update_account)
from shared import astro_tested, universe
from shared import combo_backtest, combo_search
from shared.chart_focus import bar_spans, event_spans
from shared.backtest import (DB_PATH as BACKTEST_DB, KIND_ASPECT, NEXT_MIN_PCT, SIGN_BODIES, SIGNS, TZ_MT5, WIB_OFFSET,
                             bar_timeframe, next_occurrences, run_backtest, save_run, timeframe_label,
                             times_to_wib)
from shared.csv_loader import load_ohlc_csv
from shared.ephemeris import DB_PATH as EPHEMERIS_DB, load_ephemeris
from shared.candle_calendar import (PATTERN_DAYS as CANDLE_PATTERN_DAYS, future_candles, future_count, is_intraday,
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
from shared import sky, table, workspace
from shared.theme import APP_CSS, CSS_VARS, FONT_LINK, TOKENS, page_css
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
# Small scripts added to the Astronomy page (the page file itself is unchanged).
ASTRO_PATCH_DATES = (ASTRONOMY_PAGE.parent / "patch_dates.js").read_text(encoding="utf-8")
ASTRO_PATCH_MOON_SECTORS = (ASTRONOMY_PAGE.parent / "patch_moon_sectors.js").read_text(encoding="utf-8")
ASTRO_PATCH_RETROGRADE = (ASTRONOMY_PAGE.parent / "patch_retrograde.js").read_text(encoding="utf-8")
ASTRO_PATCH_ASPECT_CALENDAR = (ASTRONOMY_PAGE.parent / "patch_aspect_calendar.js").read_text(encoding="utf-8")
# Seeker: call the two pickers "Planet A" / "Planet B" instead of "Point A" / "Point B".
SEEKER_LABELS_JS = ("<script>[['skA','Planet A'],['skB','Planet B']].forEach(([id,t])=>{"
                    "const l=document.querySelector('label[for='+id+']');if(l)l.textContent=t;});</script>")

# The Astronomy page is shown once per sub-tab, each time trimmed by CSS to one job.
# The calculations still run in full; only what is displayed changes.
_ASTRO_COMMON_CSS = """
[hidden] { display:none !important; }  /* the artifact wrapper used to supply this */
.side, footer { display:none !important; }
.shell { grid-template-columns:1fr !important; }
"""
ASTRO_VIEWS = [
    ("Calendar", "calendar", 1100, _ASTRO_COMMON_CSS + """
#page-calculator, #page-seeker { display:none !important; }
"""),
    ("Aspect Seeker", "seeker", 900, _ASTRO_COMMON_CSS),
    ("Retrograde", "retrograde", 900, _ASTRO_COMMON_CSS + """
#page-calculator, #page-seeker { display:none !important; }
"""),
    ("Event Backtest", "backtest", 0, ""),   # native Streamlit, see render_backtest()
    ("Combo Backtest", "combo", 0, ""),   # native, see render_combo()
    ("Universe Backtest", "universe", 0, ""),     # native: the administrator's last Universe Backtest
    ("Sky Calculator", "calculator", 1100, _ASTRO_COMMON_CSS + """
#page-calculator > header, .hero,
section.panel:has(#planets), section.panel:has(#timeInfo) { display:none !important; }
.grid2 { grid-template-columns:1fr !important; }
/* natal chart: keep only the Aspects table (and the minor-aspects toggle) */
#horo > .sec-head, #horo .field:has(#hsys), #transitBtn, #horo .horo-grid,
#horo > div:has(#placements), #transitWrap, #horoNote { display:none !important; }
#horo::before { content:"Aspects"; font-family:var(--serif); font-size:26px; line-height:1.15; }
/* order: moon phases, upcoming events, input, aspects */
#page-calculator > .grid2 { order:1; }
#page-calculator > section.panel:has(#events) { order:2; }
#page-calculator > #ctl { order:3; position:static; }
#page-calculator > #horo { order:4; }
"""),
]


# Seeker: extra column telling whether a swing formed within ±1 calendar day of
# each exact aspect date, and the move from that swing to the next one.
# __SWINGS__ is replaced by the JSON from seeker_swing_payload() (or null).
SEEKER_SWING_JS = r"""
<style>
.sg-hi{color:var(--accent);font-weight:700}.sg-lo{color:#2196f3;font-weight:700}
.sg-none{color:var(--muted)}td.sg-col{font-family:var(--sans);white-space:nowrap}
</style>
<script>
(function(){
const SG = __SWINGS__;
const MON = {Jan:0,Feb:1,Mar:2,Apr:3,May:4,Jun:5,Jul:6,Aug:7,Sep:8,Oct:9,Nov:10,Dec:11};
const MNAME = Object.keys(MON);
const tbl = document.getElementById('seekResults');
const iso = (y,m,d) => new Date(Date.UTC(y,m,d)).toISOString().slice(0,10);
const num = (x,dg) => x.toLocaleString('id-ID',{maximumFractionDigits:dg});
const short = s => { const p=s.split('-'); return +p[2]+' '+MNAME[+p[1]-1]; };
function describe(e){
  const hi = e.type==='SH';
  const head = `<span class="${hi?'sg-hi':'sg-lo'}">${hi?'^':'v'}</span> ${short(e.date)}`;
  if(e.next_price==null) return head+` · <span class="sg-none">swing ${hi?'low':'high'} berikutnya belum terbentuk</span>`;
  const sign = e.change>=0?'+':'−';
  return head+` <b>${sign}${num(Math.abs(e.pct),2)}%</b> (${sign}${num(Math.abs(e.change),2)}) · ${e.bars} bar`;
}
function cellFor(y,m,d){
  if(!SG) return '<span class="sg-none">No Data</span>';
  const lo = iso(y,m,d-1), hi = iso(y,m,d+1);
  const hits = SG.moves.filter(e => e.date>=lo && e.date<=hi);
  if(hits.length) return hits.map(describe).join('<br>');
  const covered = lo>=SG.first && hi<=SG.known_until;
  return `<span class="sg-none">${covered?'No Effect':'No Data'}</span>`;
}
function decorate(){
  const head = tbl.querySelector('thead tr');
  if(!head || head.querySelector('.sg-col')) return;
  // placed right after Date and Time so it is visible without scrolling sideways
  head.cells[1].insertAdjacentHTML('afterend',
    `<th class="l sg-col">Swing ±1 hari${SG?' · '+SG.name:''}</th>`);
  tbl.querySelectorAll('tbody tr').forEach(tr => {
    if(tr.cells.length < 2) return;   // "no aspect found" message row
    const m = tr.cells[0].textContent.match(/(\d{1,2}) ([A-Z][a-z]{2}) (\d{4})/);
    const html = m && (m[2] in MON) ? cellFor(+m[3], MON[m[2]], +m[1]) : '—';
    tr.cells[1].insertAdjacentHTML('afterend', `<td class="l sg-col">${html}</td>`);
  });
  // column order: ... Swing | Planet A | Aspect | Planet B ... (the page puts Aspect first)
  tbl.querySelectorAll('tr').forEach(tr => {
    if(tr.cells.length > 4) tr.insertBefore(tr.cells[4], tr.cells[3]);
  });
}
new MutationObserver(decorate).observe(tbl, {childList:true});
decorate();
})();
</script>
"""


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


def astronomy_view(html: str, page: str, css: str) -> str:
    """Add view CSS and the view's scripts; `page` is calendar, seeker, retrograde or calculator."""
    html = html.replace("<style>", page_css("astronomy") + "\n<style>", 1)
    extra = f"<script>{ASTRO_PATCH_DATES}</script>"
    if page == "seeker":
        data = json.dumps(seeker_swing_payload()).replace("</", "<\\/")
        extra += SEEKER_SWING_JS.replace("__SWINGS__", data) + SEEKER_LABELS_JS
    elif page == "retrograde":
        extra += f"<script>{ASTRO_PATCH_RETROGRADE}</script>"
    elif page == "calendar":
        rules = json.dumps(planet_sign_tags(tag_db_mtime())).replace("</", "<\\/")
        stocks = json.dumps(idx_tags(tag_db_mtime())).replace("</", "<\\/")
        trends = json.dumps(stock_trends(tag_db_mtime())).replace("</", "<\\/")
        moon = json.dumps(moon_sign_tags(tag_db_mtime())).replace("</", "<\\/")
        sun = json.dumps(sun_sign_tags(tag_db_mtime())).replace("</", "<\\/")
        proven = json.dumps(proven_events()).replace("</", "<\\/")
        extra += f"<script>window.CHRONOGAZE_MOON_SIGNS={moon};window.CHRONOGAZE_SUN_SIGNS={sun};window.CHRONOGAZE_PROVEN={proven};"
        extra += f"window.CHRONOGAZE_PLANET_SIGNS={rules};window.CHRONOGAZE_IDX={stocks};window.CHRONOGAZE_TRENDS={trends};{ASTRO_PATCH_ASPECT_CALENDAR}</script>"
    elif not LIMITED:   # a User's Calculator has no Moon in Sign / favoured sectors box
        sectors = json.dumps(moon_sign_tags(tag_db_mtime())).replace("</", "<\\/")
        extra += f"<script>window.CHRONOGAZE_SECTORS={sectors};{ASTRO_PATCH_MOON_SECTORS}</script>"
    if page in ("retrograde", "calendar"):   # own page, built by the patch; nothing to switch to
        return html.replace("<style>", f"<style>{css}</style>\n<style>", 1) + extra
    open_page = (f"<script>document.querySelector('.navbtn[data-page=\"{page}\"]').click();"
                 + ("document.getElementById('skGo').click();" if page == "seeker" else "")
                 + "window.scrollTo(0,0);</script>")
    return html.replace("<style>", f"<style>{css}</style>\n<style>", 1) + extra + open_page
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
    return (f"{idn(n, '{:,}')} bar kosong (Open = High = Low = Close dan volume 0) tidak ikut dihitung."
            if n else "")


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
        {"candles": candles, "volumes": volumes, "title": title, "theme": TOKENS,
         "tickers": [[r["id"], r["name"], r["cat"]] for r in tickers()], "ticker": st.session_state["name"],
         "uploaded": MARKETS[st.session_state["market"]] if st.session_state.get("uploaded") else "",
         "swings": swings, "mother": mother.nonzero()[0].tolist(), "denoiseMax": DENOISE_MAX,
         "moonSeries": moon_series, "moonMarkers": moon_markers,
         "sunSegs": sun_segs, "sunInfo": sun_info, "market": MARKETS[market], "today": f"{now_wib():%Y-%m-%d}",
         "tf": tf or ("D" if native == "D" else ""), "tfNative": native,
         "tfIntraday": INTRADAY if tv_symbol(st.session_state["name"]) else {}}
    ).replace("</", "<\\/")
    html = (CHART_PAGE.read_text(encoding="utf-8")
            .replace("__PAYLOAD__", payload)
            .replace("__LINES__", CHART_LINES.read_text(encoding="utf-8"))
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


def picked_row(event, n: int) -> int | None:
    """Row of the detail (oldest first) clicked in its table, which lists the n rows newest first."""
    cells = event.selection.cells
    return n - 1 - int(cells[0][0]) if cells and int(cells[0][0]) < n else None



# ---------------------------------------------------------------- backtest
TREND_LABEL = {"": "Tanpa trend"}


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
        return "Server MT5 · UTC+2/+3 (ikut DST New York)"
    return "UTC+7 · WIB" if h == WIB_OFFSET else f"UTC{h:+d}"


def _default_tz(name: str):
    """MetaTrader export names look like XAUUSD_M5_202507100855_202612080310: server time."""
    import re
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


def timeframe_warning(df: pd.DataFrame, most_samples: int | None = None, min_samples: int = 0) -> None:
    """Outside daily candles: the result may not be optimal, or the data is too short to conclude anything
    (no event reached the minimum sample; `most_samples` = the most frequent event's)."""
    if not not_daily(df):
        return
    span = f"{_dmy(df['Date'].iloc[0])} – {_dmy(df['Date'].iloc[-1])}, {idn(len(df), '{:,}')} candle"
    if most_samples is not None and most_samples < min_samples:
        st.error(f"🚫 **Data terlalu pendek untuk disimpulkan** ({span}). Event yang paling sering hanya terjadi "
                 f"{most_samples} kali, di bawah minimal {min_samples} sampel, jadi tidak ada event yang lolos. "
                 "Pakai timeframe **Daily** untuk backtest astro.")
    else:
        st.warning(f"⚠️ **Hasil mungkin tidak optimal** karena tidak memakai chart **Daily**: 1 candle = "
                   f"{timeframe_label(bar_timeframe(df['Date']))} ({span}).")


def render_backtest() -> None:
    """Backtest tab: swing hit rate around planet aspects, moon phases and stations.

    It runs at the timeframe picked in the chart. Outside daily candles (`beta`) the window counts
    candles; intraday results are not marked on the chart."""
    key, state = "bt", "backtest"
    st.markdown("#### Backtest astro × swing")
    if "df" not in st.session_state:
        st.info("Load data dulu lewat **📂 Load Data** di sidebar. Backtest memakai data chart yang sedang ditampilkan.")
        return
    df, name = st.session_state["df"], st.session_state["name"]
    beta = not_daily(df)
    tf = bar_timeframe(df["Date"]) if beta else pd.Timedelta(days=1)
    intraday = tf < pd.Timedelta(days=1)
    tf_name = timeframe_label(tf)
    if beta:
        st.caption(f"Mengikuti timeframe chart: **1 candle = {tf_name}**. Jendela waktu, trend, dan periode dihitung "
                   "dalam candle sebesar ini, jadi hasilnya tidak bisa dibandingkan langsung dengan Daily."
                   + ("" if intraday else " Jendela ±1 candle di sini sudah mencakup 3 candle penuh, jadi % swing yang "
                      "tinggi itu wajar; lihat kolom **Lift**."))
    first, last = df["Date"].iloc[0].date(), df["Date"].iloc[-1].date()
    ukey = f"{name}_{active_tf()}_{first}_{last}"   # the form starts afresh for another timeframe
    with st.form(f"{key}_form_{ukey}"):
        # three groups (what data, which swings, what the report keeps), two short-labelled inputs each,
        # so labels never wrap and every input lines up; columns stack on narrow screens
        g = st.columns(3, gap="large")
        with g[0]:
            st.markdown("**Periode data**")
            start = st.date_input("Mulai", value=first, min_value=first, max_value=last, format="DD/MM/YYYY",
                                  key=f"{key}_start_{ukey}")
            end = st.date_input("Sampai", value=last, min_value=first, max_value=last, format="DD/MM/YYYY",
                                key=f"{key}_end_{ukey}")
            tz = WIB_OFFSET
            if intraday and active_tf() not in INTRADAY:   # an uploaded file; TradingView's are WIB already
                tz = st.selectbox("Zona waktu data", TZ_CHOICES, index=TZ_CHOICES.index(_default_tz(name)),
                                  format_func=_tz_label, key=f"{key}_tz_{ukey}",
                                  help="Zona jam pada file data. Waktu event dihitung dalam WIB, jadi jam candle "
                                       "digeser ke WIB sebelum dicocokkan. Data Yahoo saham BEI sudah WIB. Export "
                                       "MetaTrader 5 (mis. XAUUSD_M5_…) memakai jam server broker; kebanyakan broker "
                                       "= jam New York + 7 (UTC+3 saat musim panas AS, UTC+2 saat musim dingin).")
        with g[1]:
            st.markdown("**Swing**")
            period = int(st.number_input(
                "Denoised Swing (candle)", min_value=1, max_value=DENOISE_MAX, value=BT_DEFAULTS["period"], step=1, key=f"{key}_period_{ukey}",
                help="Swing yang dipakai backtest. 1 = Swing biasa. Angka lebih besar menyaring swing kecil: "
                     "hanya swing yang tetap muncul setelah setiap N candle digabung jadi satu yang dihitung. "
                     "Trend di laporan Retrograde dan in Sign juga dibaca dari swing ini."))
            if beta:
                window = st.number_input(
                    "Jendela waktu (± candle)", min_value=0, max_value=500, value=BT_DEFAULTS["window"], step=1, key=f"{key}_window_{ukey}",
                    help=f"Swing dihitung terjadi saat event bila ada swing dalam ± sekian candle ({tf_name} per candle) "
                         "dari candle tempat event jatuh. 0 = hanya candle itu sendiri.")
            else:
                window = st.number_input("Jendela waktu (± hari)", min_value=0, max_value=10, value=BT_DEFAULTS["window"], step=1,
                                         help="Swing dihitung terjadi saat event bila ada swing dalam ± hari kalender ini.")
        with g[2]:
            st.markdown("**Filter laporan**")
            threshold = st.number_input("Minimal % swing", min_value=0, max_value=100, value=BT_DEFAULTS["threshold"], step=5,
                                        key=f"{key}_thr_{ukey}", help="Event lolos bila persentase kejadian yang punya swing minimal sebesar ini.")
            min_samples = st.number_input("Minimal sampel", min_value=1, max_value=1000, value=BT_DEFAULTS["min_samples"], step=1,
                                          key=f"{key}_min_{ukey}", help="Event yang terjadi lebih sedikit dari ini tidak lolos filter.")
        b = st.columns([1, 3])
        go = b[0].form_submit_button("▶ Jalankan backtest", type="primary", use_container_width=True)
        b[1].caption(f"Data tersedia {first:%d/%m/%Y} – {last:%d/%m/%Y}. Hasil setiap run otomatis disimpan "
                     f"di `{BACKTEST_DB.relative_to(ROOT).as_posix()}`.")
    if go:
        log_activity("Astronomy Backtest",
                     f"{name} · {start:%d/%m/%y}–{end:%d/%m/%y}" + (f" · {tf_name}" if beta else ""))
        if end <= start:
            st.error("Tanggal akhir harus setelah tanggal mulai.")
            return
        first_time = not EPHEMERIS_DB.exists()
        with loading("Membangun database posisi planet (sekali saja, ±1 menit)…" if first_time
                     else "Menjalankan backtest astrologi…"):
            try:
                st.session_state[state] = astro_backtest(df, name, st.session_state["market"], beta, start, end,
                                                         window, threshold, min_samples, period, tz)
            except Exception as exc:
                st.error(f"Backtest gagal: {exc}")
                return
        if not intraday:
            st.rerun()   # so the chart above draws the next event dates
    bt = st.session_state.get(state)
    if not bt or bt["name"] != name:
        st.caption("Atur periode, swing, dan filter, lalu tekan **Jalankan backtest**.")
        return
    meta, stats = bt["result"]["meta"], bt["result"]["summary"]
    timeframe_warning(df, int(stats["samples"].max()) if len(stats) else 0, meta["min_samples"])
    if note := empty_bars_note(meta.get("empty_bars", 0)):
        st.caption(note)
    show_backtest_report(bt["result"], bt["run_id"], name, df)
    show_next_events(bt.get("next"), meta, on_chart=not intraday)


def show_next_events(nxt: pd.DataFrame | None, meta: dict, on_chart: bool = True) -> None:
    """Table of the next dates of the events with swing % >= bt_next_min() (also marked on the chart,
    except for intraday candles)."""
    lim = bt_next_min()
    st.markdown(f"**Tanggal kejadian berikutnya** · event dengan swing ≥ {idn(lim, '{:g}')}% "
                f"dan ≥ {meta['min_samples']} sampel" + (", ditandai ◆ di chart" if on_chart else ""))
    st.caption("Batas % swing diubah lewat kotak input di bawah indikator **Event Backtest** pada chart."
               + ("" if on_chart else " Hasil timeframe intraday tidak ditandai di chart."))
    if nxt is None:
        st.caption("Jalankan backtest lagi untuk menghitung tanggal kejadian berikutnya.")
        return
    nxt = visible_events(nxt)
    nxt = nxt[nxt["pct_swing"] >= lim]
    if nxt.empty:
        st.info(f"Tidak ada event dengan swing ≥ {idn(lim, '{:g}')}% pada run ini.")
        return
    today = (pd.Timestamp.utcnow().tz_localize(None) + pd.Timedelta(hours=7)).normalize()
    st.dataframe(pd.DataFrame({
        "Tanggal (WIB)": [_dmy(t, True) for t in nxt["time"]],
        "Hari lagi": [(d - today).days for d in nxt["date"]],
        "Event": nxt["event"], "Jenis": nxt["kind"],
        "% Swing": [idn(x, "{:.1f}%") for x in nxt["pct_swing"]],
        "% High / % Low": [f"{idn(h, '{:.0f}')} / {idn(l, '{:.0f}')}" for h, l in zip(nxt["pct_high"], nxt["pct_low"])],
        "Sampel": nxt["samples"]}), hide_index=True, use_container_width=True)
    if on_chart:
        st.caption(f"Dicari sampai {3} tahun ke depan. Chart hanya punya bar kosong ±{MOON_FUTURE_DAYS} hari ke depan, "
                   "jadi tanggal yang lebih jauh hanya ada di tabel ini.")
    else:
        st.caption(f"Dicari sampai {3} tahun ke depan.")


def _pct_col(label: str, fmt: str = "%.1f%%", help: str | None = None):
    return st.column_config.NumberColumn(label, format=fmt, help=help)


# Event table columns: (DataFrame column, header lines, number format, tooltip).
# A custom HTML table so long headers can wrap onto two lines and the table stays slim.
EVENT_COLUMNS = [
    ("Tag", ["Tag"], None, None),                  # Universe Backtest, tab Event
    ("Event", ["Event"], None, None),
    ("Jenis", ["Jenis"], None, None),
    ("Ticker", ["Ticker"], "{:,.0f}", "Ticker ber-Tag ini yang mengalami event."),
    ("Ticker lolos", ["Ticker", "lolos"], "{:,.0f}", "Ticker yang lolos sendiri: % swing > 70% dengan ≥ 10 sampel."),
    ("Sampel", ["Sampel"], "{:,.0f}", "Berapa kali event ini terjadi dan diuji."),
    ("Swing", ["Swing"], "{:,.0f}", "Berapa kejadian yang punya swing dalam jendela."),
    ("% Swing", ["%", "Swing"], "{:.1f}%", None),
    ("% High", ["%", "High"], "{:.1f}%", "Porsi swing high di antara swing yang terjadi."),
    ("% Low", ["%", "Low"], "{:.1f}%", "Porsi swing low di antara swing yang terjadi."),
    ("Rata² SH → SL", ["Rata²", "SH → SL"], "{:+.2f}%", "Rata-rata perubahan dari High swing high ke Low swing low berikutnya."),
    ("Rata² SL → SH", ["Rata²", "SL → SH"], "{:+.2f}%", "Rata-rata perubahan dari Low swing low ke High swing high berikutnya."),
    ("Lift", ["Lift"], "{:.2f}×", "% Swing dibanding peluang swing pada hari biasa. Di atas 1 = lebih sering dari kebetulan."),
    ("Lolos", ["Lolos"], None, None),
]


def event_table(view: pd.DataFrame, max_height: int = 420) -> None:
    """Sortable event table with two-line headers (click a header to sort)."""
    from html import escape
    cols = [c for c in EVENT_COLUMNS if c[0] in view.columns]
    head = "".join(
        f'<th data-i="{i}" class="{"num" if fmt else "txt"}"'
        f'{f" title={chr(34)}{escape(tip)}{chr(34)}" if tip else ""}>{"<br>".join(escape(x) for x in lines)}'
        f'<span class="ar"></span></th>'
        for i, (_, lines, fmt, tip) in enumerate(cols))
    body = []
    for _, row in view.iterrows():
        cells = []
        for key, _, fmt, _ in cols:
            v = row[key]
            if isinstance(v, (bool,)) or key == "Lolos":
                cells.append(f'<td class="ok" data-v="{int(bool(v))}">{"✓" if v else ""}</td>')
            elif fmt:
                missing = v is None or pd.isna(v)
                cls = "num" + (" neg" if not missing and key.startswith("Rata") and v < 0 else
                               " pos" if not missing and key.startswith("Rata") and v > 0 else "")
                shown = "—" if missing else (pips_text(row[key + " pips"], v, fmt) if key + " pips" in view.columns
                                             else idn(v, fmt))
                cells.append(f'<td class="{cls}" data-v="{"" if missing else float(v)}">{shown}</td>')
            else:
                cells.append(f'<td data-v="{escape(str(v))}">{escape(str(v))}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    height = min(max_height, 62 + 33 * len(view))
    html = f"""<style>
    {CSS_VARS}
    html,body{{margin:0;background:var(--bg);color:var(--ink);font:14px var(--sans)}}
    .wrap{{height:{height - 2}px;overflow:auto;border:1px solid var(--line);border-radius:8px}}
    table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
    th{{position:sticky;top:0;background:var(--card);color:var(--muted);font-weight:600;font-size:13px;line-height:1.2;
        padding:7px 8px;border-bottom:1px solid var(--line);cursor:pointer;user-select:none;vertical-align:bottom;white-space:nowrap}}
    th:hover{{color:var(--ink)}}
    th.txt{{text-align:left}} th.num{{text-align:right}}
    th .ar{{font-size:10px;margin-left:3px;color:var(--accent)}}
    td{{padding:6px 8px;border-bottom:1px solid var(--line);white-space:nowrap}}
    td.num{{text-align:right}} td.ok{{text-align:center;color:var(--up)}}
    td.pos{{color:var(--up)}} td.neg{{color:var(--down)}}
    tr:hover td{{background:var(--hover)}}
    </style>
    <div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>
    <script>
    const tb=document.querySelector('tbody'), ths=[...document.querySelectorAll('th')];
    let col=-1, dir=1;
    ths.forEach(th=>th.addEventListener('click',()=>{{
      const i=+th.dataset.i; dir = col===i ? -dir : (th.classList.contains('num') ? -1 : 1); col=i;
      const key=tr=>tr.children[i].dataset.v, num=th.classList.contains('num')||i===ths.length-1;
      [...tb.rows].sort((a,b)=>{{
        const x=key(a), y=key(b);
        if(x==='') return 1; if(y==='') return -1;      // empty values always last
        return (num ? (+x - +y) : x.localeCompare(y)) * dir;
      }}).forEach(r=>tb.appendChild(r));
      ths.forEach(t=>t.querySelector('.ar').textContent='');
      th.querySelector('.ar').textContent = dir>0 ? '▲' : '▼';
    }}));
    </script>"""
    components.html(html, height=height)


@st.fragment
def show_backtest_report(result: dict, run_id: int, name: str, df: pd.DataFrame) -> None:
    """The report under the form. A fragment: picking a sign or a detail row redraws only the report,
    not the chart, which is told what to highlight (send_chart_focus)."""
    m, summary, hits, retro = result["meta"], result["summary"], result["hits"], result["retro"]
    if LIMITED:   # no planet aspects for a User; the counts follow what is shown
        summary, hits = visible_events(summary), visible_events(hits)
        m = {**m, "event_types": len(summary), "occurrences": int(summary["samples"].sum()),
             "passed": int(summary["passed"].sum())}
    tf_min = m.get("timeframe_min", 1440)
    intraday = tf_min < 1440
    beta = m.get("beta", False)
    window = f"jendela ±{m['window']} {'candle' if beta else 'hari'}"
    st.divider()
    st.markdown(f"##### Laporan backtest · {name}")
    st.caption(f"Run #{run_id} · {_dmy(m['start'])} – {_dmy(m['end'])} · {idn(m['bars'], '{:,}')} bar"
               + (f" × {m['timeframe']}" if beta else "") + " · "
               f"{idn(m['swings'], '{:,}')} swing ({swing_source_label(m.get('denoise', 1))}) · "
               + (f"zona data {_tz_label(m['tz'])} · " if intraday and "tz" in m else "") +
               f"{window} · filter ≥{m['threshold']:g}% swing dan ≥{m['min_samples']} sampel · "
               f"tersimpan di `{BACKTEST_DB.relative_to(ROOT).as_posix()}`")
    k = st.columns(3)
    k[0].metric("Jenis Event Astrology Diuji", idn(m['event_types'], "{:,}"))
    k[1].metric("Event Diuji", idn(m['occurrences'], "{:,}"))
    k[2].metric("Lolos filter", idn(m['passed'], "{:,}"))

    pip = report_pip(name)   # Global market: changes also in pips
    if pip:
        st.caption(f"Perubahan harga ditulis dalam pips dan persen. 1 pip {name}: {pip[1]}.")
    bodies = SIGN_BODIES   # every planet in Sign, for every role
    tabs = st.tabs(["🌙 Fase bulan & stasiun" if LIMITED else "🔭 Aspek & fase", "℞ Retrograde"]
                   + [f"{SIGN_TAB_ICON[b]} {b} in Sign" for b in bodies], key=f"bt_tabs_{run_id}", on_change="rerun")
    picks = []   # per tab: (label, detail rows, clicked row) or None
    with tabs[0]:
        picks.append(show_event_section(summary, hits, run_id, intraday, pip))
    with tabs[1]:
        picks.append(show_retro_section(retro, pip, run_id))
    for tab, body in zip(tabs[2:], bodies):
        with tab:
            picks.append(show_sign_section(result, body, run_id, pip))
    pick = next((p for tab, p in zip(tabs, picks) if tab.open), None)
    send_chart_state(chart_focus(pick, m, df) if pick else None)


def chart_focus(pick: tuple[str, pd.DataFrame, int | None], meta: dict, df: pd.DataFrame) -> dict:
    """The open tab's detail rows as chart spans: the bars of each stay or retrograde period, or the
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


CLICK_HINT = "Klik salah satu baris untuk menggeser chart ke waktu itu."


SIGN_TAB_ICON = {"Moon": "☽", "Sun": "☉", "Mercury": "☿", "Venus": "♀", "Mars": "♂", "Jupiter": "♃", "Saturn": "♄"}
SIGN_STAY = {"Mars": "1,5–2 bulan (bisa ±7 bulan saat retrograde)", "Jupiter": "1 tahun", "Saturn": "2,5 tahun"}
SIGN_SYMBOL = dict(zip(SIGNS, "♈♉♊♋♌♍♎♏♐♑♒♓"))
TREND_NOTE = ("Trend (teori Dow): Uptrend = swing high terakhir HH dan swing low terakhir HL; Downtrend = LH dan "
              "LL. Trend bertahan sampai ada reversal: Uptrend berakhir saat Close di bawah HL terakhir, "
              "Downtrend saat Close di atas LH terakhir; setelah itu Transition sampai pola baru terbentuk. "
              "Sideways = 4 swing terakhir campur (HH/LH/HL/LL) dalam range ≤10%. Swing yang beda ≤0,3% "
              "dianggap equal (EH/EL) dan netral. Trend di suatu bar hanya memakai swing yang sudah "
              "terbentuk sebelum bar itu.")


def show_event_section(summary: pd.DataFrame, hits: pd.DataFrame, run_id: int, intraday: bool = False,
                       pip: tuple[float, str] | None = None) -> tuple | None:
    st.markdown("**Event dengan swing ≥ filter** · " + ("fase bulan, stasiun Mercury/Venus" if LIMITED
                else "aspek planet, fase bulan, stasiun Mercury/Venus"))
    show_all = st.toggle("Tampilkan semua event (termasuk yang tidak lolos)", key=f"bt_all_{run_id}")
    table = summary if show_all else summary[summary["passed"]]
    if table.empty:
        st.info("Tidak ada event yang lolos filter. Coba turunkan filter % swing atau sampel minimal.")
        return
    view = pd.DataFrame({
        "Event": table["event"], "Jenis": table["kind"], "Sampel": table["samples"],
        "Swing": table["swings"], "% Swing": table["pct_swing"], "% High": table["pct_high"],
        "% Low": table["pct_low"], "Rata² SH → SL": table["avg_move_high"],
        "Rata² SL → SH": table["avg_move_low"], "Lift": table["lift"], "Lolos": table["passed"]})
    if pip:   # average move in pips, from each occurrence's swing prices
        h = hits.assign(pips=(pd.to_numeric(hits["next_price"]) - pd.to_numeric(hits["price"])) / pip[0])
        avg = h.groupby(["event", "swing"])["pips"].mean()
        look = lambda tag: [avg.get((e, tag), np.nan) for e in table["event"]]
        view["Rata² SH → SL pips"] = look(TAG_SWING_HIGH)
        view["Rata² SL → SH pips"] = look(TAG_SWING_LOW)
    event_table(view)
    st.download_button("⬇ Download CSV", view.to_csv(index=False).encode("utf-8"),
                       file_name=f"backtest_{run_id}_events.csv", mime="text/csv", key=f"bt_csv_{run_id}")
    st.caption("% High / % Low = porsi swing high / swing low di antara swing yang terjadi. "
               "SH → SL = perubahan dari High swing high ke Low swing low berikutnya; "
               "SL → SH = dari Low swing low ke High swing high berikutnya.")
    pick = st.selectbox("Rincian kejadian untuk event", table["event"].tolist(), key=f"bt_pick_{run_id}")
    occ = hits[hits["event"] == pick]
    return pick, occ, show_occurrences(occ, intraday, pip, key=f"bt_occ_{run_id}_{pick}")


def show_occurrences(occ: pd.DataFrame, intraday: bool = False, pip: tuple[float, str] | None = None,
                     key: str | None = None) -> int | None:
    """Table of an event's occurrences; returns the clicked one."""
    sw_label = {TAG_SWING_HIGH: "^ Swing high", TAG_SWING_LOW: "v Swing low", "": "—"}
    # text columns so a missing value reads "—" instead of "None"
    num = lambda x, fmt="{:,.2f}": "—" if x is None or pd.isna(x) else idn(x, fmt)
    ev = st.dataframe(pd.DataFrame({
        "Waktu event (WIB)": [_dmy(t, True) for t in occ["time"]],
        "Swing": occ["swing"].map(sw_label),
        "Tanggal swing": [_dmy(x, intraday) for x in occ["swing_date"]],
        "Harga swing": [num(x) for x in occ["price"]],
        "Swing berikutnya": [_dmy(x, intraday) for x in occ["next_date"]],
        "Harga berikutnya": [num(x) for x in occ["next_price"]],
        "Perubahan": ([pips_text((n - p) / pip[0] if pd.notna(n) and pd.notna(p) else None, x)
                       for p, n, x in zip(pd.to_numeric(occ["price"]), pd.to_numeric(occ["next_price"]), occ["pct"])]
                      if pip else [num(x, "{:+.2f}%") for x in occ["pct"]]),
        "Bar": [num(x, "{:.0f}") for x in occ["bars"]]}).iloc[::-1],
        hide_index=True, use_container_width=True, key=key, on_select="rerun", selection_mode="single-cell")
    st.caption(f"{len(occ)} kejadian diuji, {int((occ['swing'] != '').sum())} dengan swing. "
               f"Kejadian tanpa swing tetap dihitung sebagai sampel. {CLICK_HINT}")
    return picked_row(ev, len(occ))


def change_col(start: pd.Series, end: pd.Series, pct: pd.Series, pip: tuple[float, str] | None):
    """A Perubahan column: the % numbers, or "+N pips (+x%)" text for Global data."""
    if not pip:
        return pct
    return [pips_text((e - s) / pip[0], x) for s, e, x in zip(start, end, pct)]


def _open_col(df: pd.DataFrame) -> pd.Series:
    # runs saved before the switch to Open -> Close only have close_start
    return df["open_start"] if "open_start" in df.columns else df["close_start"]


def show_retro_section(retro: pd.DataFrame, pip: tuple[float, str] | None = None, run_id: int = 0) -> tuple | None:
    st.markdown("**Periode retrograde Mercury & Venus** · perubahan = Open bar pertama → Close bar terakhir")
    if retro.empty:
        st.info("Tidak ada periode retrograde yang utuh di dalam rentang ini.")
        return
    if "open_start" not in retro.columns:
        st.warning("Hasil ini dari run lama (Close → Close). Tekan **Jalankan backtest** lagi untuk menghitung Open → Close.")
    planets = retro["planet"].unique().tolist()
    for col, planet in zip(st.columns(len(planets)), planets):
        g = retro[retro["planet"] == planet]
        avg_pips = ((g["close_end"] - _open_col(g)) / pip[0]).mean() if pip else None
        col.metric(f"{planet} ℞ · {len(g)} periode · rata-rata perubahan",
                   pips_text(avg_pips, g['change_pct'].mean()) if pip else idn(g['change_pct'].mean(), "{:+.2f}%"),
                   help="Rata-rata perubahan dari Open bar pertama ke Close bar terakhir periode retrograde.")
        col.caption(f"Naik {100 * (g['change_pct'] > 0).mean():.0f}% · turun {100 * (g['change_pct'] < 0).mean():.0f}% · "
                    f"trend berubah {100 * g['trend_changed'].mean():.0f}% periode")
    tl = lambda x: TREND_LABEL.get(x, x)
    ev = st.dataframe(idn_styler(pd.DataFrame({
        "Planet": retro["planet"],
        "Mulai (WIB)": [_dmy(t, True) for t in retro["start"]],
        "Selesai (WIB)": [_dmy(t, True) for t in retro["end"]],
        "Bar": retro["bars"], "Open awal": _open_col(retro), "Close akhir": retro["close_end"],
        "Perubahan": change_col(_open_col(retro), retro["close_end"], retro["change_pct"], pip),
        "Trend awal": retro["trend_start"].map(tl), "Trend akhir": retro["trend_end"].map(tl),
        "Perjalanan trend": [" → ".join(tl(x) for x in p) for p in retro["trend_path"]],
        "Trend berubah": retro["trend_changed"].map({True: "Ya", False: "Tidak"})}).iloc[::-1],
        {**({} if pip else {"Perubahan": "{:+.2f}%"}), "Open awal": "{:,.2f}", "Close akhir": "{:,.2f}"}),
        hide_index=True, use_container_width=True, key=f"bt_retro_{run_id}", on_select="rerun",
        selection_mode="single-cell")
    st.caption(f"{CLICK_HINT} {TREND_NOTE}")
    return "Retrograde " + " & ".join(planets), retro, picked_row(ev, len(retro))


def show_sign_section(result: dict, body: str, run_id: int, pip: tuple[float, str] | None = None) -> tuple | None:
    if "sign_summary" not in result:
        st.info("Run ini dibuat sebelum fitur *in Sign* ada. Tekan **Jalankan backtest** lagi untuk menghitungnya.")
        return
    summ = result["sign_summary"]
    if body not in set(summ["planet"]):
        st.info(f"Run ini dibuat sebelum {body} in Sign dihitung. Tekan **Jalankan backtest** lagi untuk menghitungnya.")
        return
    summ = summ[summ["planet"] == body]
    stays = result["signs"]
    stays = stays[stays["planet"] == body] if len(stays) else stays
    st.markdown(f"**{body} in Sign** · setiap periode {body} berada di satu rasi; "
                "perubahan = Open bar pertama → Close bar terakhir periode")
    if summ["periods"].sum() == 0:
        stay = SIGN_STAY.get(body)
        st.info(f"Tidak ada periode {body} in Sign yang utuh di dalam rentang ini."
                + (f" {body} tinggal ±{stay} di satu rasi, jadi rentang data harus mencakup masuk dan keluarnya."
                   if stay else ""))
        return
    best = summ.dropna(subset=["avg_change"])
    k = st.columns(3)
    k[0].metric("Periode diuji", idn(int(summ["periods"].sum()), "{:,}"),
                help=f"Rata-rata {idn(stays['days'].mean(), '{:.1f}')} hari per periode.")
    if len(best):
        up, dn = best.loc[best["avg_change"].idxmax()], best.loc[best["avg_change"].idxmin()]
        stay_pips = ((stays["close_end"] - stays["open_start"]) / pip[0]).groupby(stays["sign"]).mean() \
            if pip and len(stays) else None
        avg_txt = lambda r: (pips_text(stay_pips.get(r["sign"]), r["avg_change"]) if stay_pips is not None
                             else idn(r["avg_change"], "{:+.2f}%"))
        k[1].metric(f"Rata-rata terbaik · {SIGN_SYMBOL[up['sign']]} {up['sign']}", avg_txt(up))
        k[2].metric(f"Rata-rata terburuk · {SIGN_SYMBOL[dn['sign']]} {dn['sign']}", avg_txt(dn))
    view = pd.DataFrame({
        "Rasi": [f"{SIGN_SYMBOL[s]} {s}" for s in summ["sign"]],
        "Periode": summ["periods"], "Bar/periode": summ["avg_bars"],
        "Rata² perubahan": summ["avg_change"], "Median": summ["median_change"],
        "% Naik": summ["pct_up"], "% Turun": summ["pct_down"],
        "Swing H / L": [f"{h} / {l}" for h, l in zip(summ["swings_high"], summ["swings_low"])],
        "% Trend berubah": summ["pct_trend_changed"],
        "Sampel ingress": summ["ingress_samples"], "% Swing saat masuk": summ["ingress_pct_swing"],
        "% High / Low saat masuk": [("—" if pd.isna(h) else f"{idn(h, '{:.0f}')} / {idn(l, '{:.0f}')}")
                                    for h, l in zip(summ["ingress_pct_high"], summ["ingress_pct_low"])],
        "Lift masuk": summ["ingress_lift"],
        "Lolos": summ["ingress_passed"].map({True: "✓", False: ""})})
    # ⚠️ next to a period count below the minimum sample size; the CSV keeps the plain number
    min_n = int(result["meta"]["min_samples"])
    shown = view.assign(Periode=[f"{idn(n, '{:,}')} ⚠️" if n < min_n else idn(n, "{:,}") for n in summ["periods"]])
    if pip and len(stays):   # Global: average / median change also in pips
        sp = ((stays["close_end"] - stays["open_start"]) / pip[0]).groupby(stays["sign"])
        mean_p, med_p = sp.mean(), sp.median()
        shown["Rata² perubahan"] = [pips_text(mean_p.get(s), x) for s, x in zip(summ["sign"], summ["avg_change"])]
        shown["Median"] = [pips_text(med_p.get(s), x) for s, x in zip(summ["sign"], summ["median_change"])]
    pct_fmt = {} if pip and len(stays) else {"Rata² perubahan": "{:+.2f}%", "Median": "{:+.2f}%"}
    # a click on a sign's row picks that sign for the detail below (and so for the chart highlight);
    # picking one in the box instead gives the table a new key, which clears its old selected cell
    pick_key, ver_key = f"bt_sign_pick_{run_id}_{body}", f"bt_sign_ver_{run_id}_{body}"
    table_key = f"bt_signs_{run_id}_{body}_{st.session_state.get(ver_key, 0)}"
    signs = summ["sign"].tolist()

    def pick_clicked_sign() -> None:
        cells = st.session_state[table_key].selection.cells
        if cells:
            st.session_state[pick_key] = signs[int(cells[0][0])]

    def clear_clicked_sign() -> None:
        st.session_state[ver_key] = st.session_state.get(ver_key, 0) + 1

    st.dataframe(idn_styler(shown, {
        "Bar/periode": "{:.1f}", **pct_fmt, "% Naik": "{:.0f}%",
        "% Turun": "{:.0f}%", "% Trend berubah": "{:.0f}%",
        "% Swing saat masuk": "{:.1f}%", "Lift masuk": "{:.2f}×"}),
        hide_index=True, use_container_width=True, key=table_key, on_select=pick_clicked_sign,
        selection_mode="single-cell")
    tf_min = result["meta"].get("timeframe_min", 1440)
    bar_rule = ("Sebuah bar harian dihitung milik rasi tempat {b} berada pada jam 12:00 WIB" if tf_min == 1440 else
                "Sebuah candle dihitung milik rasi tempat {b} berada di tengah candle itu (WIB)").format(b=body)
    st.caption(f"Klik salah satu rasi untuk melihat rincian periodenya di bawah dan di chart. Kolom *saat masuk* menilai momen {body} masuk rasi seperti event lain: ada swing dalam "
               f"±jendela {'candle' if result['meta'].get('beta') else 'hari'}? Lolos = memenuhi filter % swing dan sampel minimal. "
               f"{bar_rule}; periode tanpa bar bursa (mis. Moon di akhir pekan) "
               f"tidak dihitung. ⚠️ = jumlah periode di bawah sampel minimal ({min_n}), hasilnya kurang bisa dipercaya.")
    st.download_button("⬇ Download CSV", view.to_csv(index=False).encode("utf-8"),
                       file_name=f"backtest_{run_id}_{body.lower()}_in_sign.csv", mime="text/csv",
                       key=f"bt_sign_csv_{run_id}_{body}")

    pick = st.selectbox(f"Rincian periode {body} di rasi", SIGNS, key=pick_key, on_change=clear_clicked_sign,
                        format_func=lambda s: f"{SIGN_SYMBOL[s]} {s}")
    g = stays[stays["sign"] == pick]
    if g.empty:
        st.caption("Tidak ada periode untuk rasi ini.")
        return
    tl = lambda x: TREND_LABEL.get(x, x)
    ev = st.dataframe(idn_styler(pd.DataFrame({
        "Masuk (WIB)": [_dmy(t, True) for t in g["start"]],
        "Keluar (WIB)": [_dmy(t, True) for t in g["end"]],
        "Bar": g["bars"], "Open awal": g["open_start"], "Close akhir": g["close_end"],
        "Perubahan": change_col(g["open_start"], g["close_end"], g["change_pct"], pip),
        "Swing H / L": [f"{h} / {l}" for h, l in zip(g["swings_high"], g["swings_low"])],
        "Trend awal": g["trend_start"].map(tl), "Trend akhir": g["trend_end"].map(tl),
        "Trend berubah": g["trend_changed"].map({True: "Ya", False: "Tidak"})}).iloc[::-1],
        {**({} if pip else {"Perubahan": "{:+.2f}%"}), "Open awal": "{:,.2f}", "Close akhir": "{:,.2f}"}),
        hide_index=True, use_container_width=True, key=f"bt_stays_{run_id}_{body}_{pick}", on_select="rerun",
        selection_mode="single-cell")
    st.caption(f"{CLICK_HINT} {TREND_NOTE}")
    return f"{body} in {pick}", g, picked_row(ev, len(g))


# ---------------------------------------------------------------- combination backtest
COMBO_MAX = 4                # conditions in one combination
COMBO_START = ["Moon in Sagittarius", "Sun in Taurus"]
COMBO_PICK, COMBO_FIND = "✋ Pilih sendiri", "🔎 Cari otomatis"
COMBO_KINDS = [combo_backtest.KIND_SIGN, combo_backtest.KIND_RETRO, combo_backtest.KIND_PHASE, combo_backtest.KIND_ASPECT]
COMBO_TARGETS = {"swing": "Swing (high atau low)", "high": "Swing high", "low": "Swing low",
                 "change": "Perubahan harga tidak biasa"}
COMBO_ROWS = 100             # candidates listed
COMBO_DEFAULTS = {"combo_mode": COMBO_PICK, "combo_kinds": COMBO_KINDS, "combo_target": "swing", "combo_three": False,
                  "combo_names": COMBO_START, "combo_orb": 3.0, "combo_phase": 1.0, "combo_period": BT_DEFAULTS["period"],
                  "combo_window": 0, "combo_min": BT_DEFAULTS["min_samples"]}
COMBO_NEXT = 3               # upcoming occurrences listed


@st.cache_data(show_spinner=False)
def combo_conditions() -> dict[str, str]:
    return combo_backtest.possible_conditions(ephemeris())


@st.cache_data(show_spinner=False, max_entries=64)
def combo_periods(names: tuple[str, ...], orb: float, phase_days: float) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    return combo_backtest.find_combo(ephemeris(), list(names), orb, phase_days)


@st.fragment
def render_combo() -> None:
    """Backtest Kombinasi: 2 to 4 astrological conditions active at the same time (shared/combo_backtest.py).
    A fragment, so choosing conditions does not redraw the chart; the overlaps are highlighted on it."""
    st.markdown("#### Backtest kombinasi event astrologi")
    if "df" not in st.session_state:
        st.info("Load data dulu lewat **📂 Load Data** di sidebar. Backtest memakai data chart yang sedang ditampilkan.")
        return
    df, name, market = st.session_state["df"], st.session_state["name"], st.session_state["market"]
    tf = bar_timeframe(df["Date"])
    intraday = tf < pd.Timedelta(days=1)
    unit = "candle" if not_daily(df) else "hari"
    st.caption("Satu sampel = satu rentang waktu saat semua kejadian yang digabung aktif bersamaan.")
    timeframe_warning(df)

    kinds = combo_conditions()
    options = [n for n, k in kinds.items() if not (LIMITED and k == combo_backtest.KIND_ASPECT)]
    # Streamlit forgets a widget's value on another page: start from the last ones used
    kept = st.session_state.setdefault("combo_kept", dict(COMBO_DEFAULTS))
    for k, v in kept.items():
        if k not in st.session_state:
            st.session_state[k] = [n for n in v if n in options] if k == "combo_names" else v
    allowed = [k for k in COMBO_KINDS if not (LIMITED and k == combo_backtest.KIND_ASPECT)]
    st.session_state["combo_kinds"] = [k for k in st.session_state["combo_kinds"] if k in allowed]
    finding = st.radio("Cara", [COMBO_PICK, COMBO_FIND], horizontal=True, key="combo_mode",
                       label_visibility="collapsed") == COMBO_FIND
    if finding:
        g = st.columns([2, 1])
        used = g[0].multiselect("Jenis kejadian yang dicoba", allowed, key="combo_kinds")
        target = g[1].selectbox("Yang dicari", list(COMBO_TARGETS), format_func=COMBO_TARGETS.get, key="combo_target")
        names = []
    else:
        names = st.multiselect(
            "Kejadian yang digabung", options, max_selections=COMBO_MAX, key="combo_names",
            format_func=lambda n: f"{n} · {kinds[n]}", placeholder="Ketik nama planet, rasi, fase, atau aspek",
            help="Contoh: ketik 'moon sag', 'retrograde', atau 'mercury sextile'. Nama aspek diurutkan dari planet "
                 "yang lebih dalam, jadi Venus sextile Mercury tertulis Mercury Sextile Venus.")
        used = [kinds[n] for n in names]
    first, last = df["Date"].iloc[0].date(), df["Date"].iloc[-1].date()
    ukey = f"{name}_{active_tf()}_{first}_{last}"
    g = st.columns(4)
    orb = g[0].number_input("Orb aspek (± derajat)", 0.5, 10.0, step=0.5, key="combo_orb",
                            disabled=combo_backtest.KIND_ASPECT not in used,
                            help="Aspek dianggap aktif selama jaraknya masih dalam ± derajat ini dari sudut tepatnya.")
    phase_days = g[1].number_input("Fase bulan (± hari)", 0.5, 5.0, step=0.5, key="combo_phase",
                                   disabled=combo_backtest.KIND_PHASE not in used,
                                   help="Fase bulan dianggap aktif ± hari ini dari momen tepatnya.")
    period = int(g[2].number_input("Denoised Swing (candle)", 1, DENOISE_MAX, step=1, key="combo_period",
                                   help="1 = Swing biasa. Angka lebih besar menyaring swing kecil."))
    window = int(g[3].number_input(f"Jendela tambahan (± {unit})", 0, 100, step=1, key="combo_window",
                                   help="Rentang kombinasi dilebarkan sekian di kedua sisi sebelum swing dicari. "
                                        "0 = swing harus terjadi saat kombinasi aktif."))
    g = st.columns(4)
    start = g[0].date_input("Mulai", first, first, last, format="DD/MM/YYYY", key=f"combo_start_{ukey}")
    end = g[1].date_input("Sampai", last, first, last, format="DD/MM/YYYY", key=f"combo_end_{ukey}")
    min_samples = int(g[2].number_input("Minimal sampel", 1, 1000, step=1, key="combo_min"))
    tz = WIB_OFFSET
    if intraday and active_tf() not in INTRADAY:   # an uploaded file; TradingView's are WIB already
        tz = g[3].selectbox("Zona waktu data", TZ_CHOICES, index=TZ_CHOICES.index(_default_tz(name)),
                            format_func=_tz_label, key=f"combo_tz_{ukey}")

    # as the Astronomy backtest: swings from the whole data set, candle times in WIB
    def bars() -> pd.DataFrame:
        data = swings_tagged(backtest_bars(df, name, market), period)
        return data if tz == WIB_OFFSET else data.assign(Date=times_to_wib(data["Date"], tz))

    kept.update({k: st.session_state[k] for k in COMBO_DEFAULTS if k in st.session_state})
    if finding:
        if intraday:
            st.info("Pencarian otomatis hanya untuk timeframe **Daily** ke atas. Di data intraday setiap rentang hampir "
                    "pasti memuat swing, jadi tidak ada yang bisa dibedakan dari kebetulan.")
            send_chart_state(None)
            return
        render_combo_search(df, name, bars, dict(kinds=list(used), target=target, orb=float(orb), phase_days=float(phase_days),
                                                 window=window, min_samples=min_samples), start, end, period, tf, ukey, unit)
        return
    if len(names) < 2:
        st.info("Pilih minimal 2 kejadian.")
        send_chart_state(None)
        return
    if end <= start:
        st.error("Tanggal akhir harus setelah tanggal mulai.")
        send_chart_state(None)
        return
    label = " + ".join(names)
    periods, components = combo_periods(tuple(names), float(orb), float(phase_days))
    lo, hi = pd.Timestamp(start), pd.Timestamp(end) + pd.Timedelta(days=1)
    inside = periods[(periods["start"] >= lo) & (periods["end"] < hi)]
    if inside.empty:
        why = ("tidak pernah aktif bersamaan" if periods.empty else "tidak pernah aktif bersamaan di rentang data ini")
        st.warning(f"**{label}** {why}." + ("" if periods.empty else " Coba perbesar orb atau rentang data."))
        combo_next(periods)
        send_chart_state(None)
        return
    days = ((inside["end"] - inside["start"]) / pd.Timedelta(days=1)).mean()
    found = f"**{label}** terjadi **{len(inside)} kali** di rentang data ini, rata-rata {idn(days, '{:.1f}')} hari per kejadian."
    if len(inside) < min_samples:
        st.warning(f"{found} Itu di bawah minimal {min_samples} sampel, jadi hasilnya belum bisa disimpulkan.")
    else:
        st.markdown(found)

    settings = (ukey, tuple(names), float(orb), float(phase_days), period, window, start, end, min_samples, tz)
    if st.button("▶ Jalankan backtest kombinasi", type="primary", key="combo_go"):
        log_activity("Combo Backtest", f"{name} · {label}")
        try:
            with loading("Menguji kombinasi…"):
                result = combo_backtest.evaluate_combo(bars(), periods, components, start, end, window, tf, min_samples)
        except Exception as exc:
            st.error(f"Backtest gagal: {exc}")
            send_chart_state(None)
            return
        st.session_state["combo"] = {"settings": settings, "result": result}
        st.session_state.setdefault("combo_tried", set()).add(settings)
    done = st.session_state.get("combo")
    if done and done["settings"] == settings:
        rows, sel = show_combo_report(done["result"], label, name, unit, settings)
        meta = {**done["result"]["meta"], "tz": tz}
    else:
        rows, sel, meta = None, None, {"tz": tz}
    combo_next(periods)
    if rows is None:   # not run yet: show where the combination happened
        rows = inside.assign(bar_start=inside["start"] - tf + pd.Timedelta(1, "ns"), bar_end=inside["end"])
    send_chart_state(chart_focus((label, rows, sel), meta, df) if len(rows) else None)


def render_combo_search(df: pd.DataFrame, name: str, bars, opts: dict, start, end, period: int, tf: pd.Timedelta,
                        ukey: str, unit: str) -> None:
    """Cari otomatis: every pair of conditions tried on the older data, what it finds tested on the newer
    (shared/combo_search.py). A clicked candidate opens its report and its highlight."""
    three = st.checkbox("Perluas pasangan terbaik ke 3 kejadian", key="combo_three")
    st.session_state["combo_kept"]["combo_three"] = three
    if not opts["kinds"] or end <= start:
        st.info("Pilih minimal satu jenis kejadian." if not opts["kinds"] else "Tanggal akhir harus setelah tanggal mulai.")
        send_chart_state(None)
        return
    st.caption("Semua pasangan diuji di 70% data terlama. Yang bagus lalu dites di 30% data terbaru, yang tidak ikut "
               "dipakai untuk memilih.")
    settings = (ukey, period, start, end, three, tuple(opts["kinds"]), *(v for k, v in opts.items() if k != "kinds"))
    if st.button("▶ Cari kombinasi", type="primary", key="combo_find"):
        log_activity("Combo Search", f"{name} · {COMBO_TARGETS[opts['target']]}")
        bar = st.progress(0.0, "Menyiapkan data…")
        try:
            found = combo_search.search(bars(), ephemeris(), start, end, tf=tf, three=three,
                                        progress=lambda x, text: bar.progress(min(1.0, x), text), **opts)
        except Exception as exc:
            bar.empty()
            st.error(f"Pencarian gagal: {exc}")
            send_chart_state(None)
            return
        bar.empty()
        st.session_state["combo_search"] = {"settings": settings, "found": found}
    done = st.session_state.get("combo_search")
    if not done or done["settings"] != settings:
        send_chart_state(None)
        return
    m, table = done["found"]["meta"], done["found"]["table"]
    st.divider()
    if not m["tried"]:
        st.warning("Tidak ada kombinasi dengan sampel cukup. Turunkan minimal sampel atau perbesar rentang data.")
        send_chart_state(None)
        return
    luck = (f"{idn(m['tried'], '{:,}')} pasangan diuji, **{m['candidates']} terlihat bagus**. Dari kebetulan saja biasanya "
            f"muncul {m['chance_mean']:.0f} (rentang wajar {m['chance_low']:.0f}–{m['chance_high']:.0f}).")
    if m["p_all"] <= combo_backtest.P_MAX:
        st.success(f"**Lebih banyak dari kebetulan.** {luck}")
    else:
        st.info(f"**Tidak lebih banyak dari kebetulan.** {luck}")
    k = st.columns(4)
    k[0].metric("Pasangan diuji", idn(m["tried"], "{:,}"), help=f"Dari {m['conditions']} kejadian yang cukup sering berulang.")
    k[1].metric("Kandidat", m["tested"], help="Peluang kebetulan ≤1% di data lama dan lebih baik dari tiap kejadian sendirian.")
    k[2].metric("Bertahan di data baru", m["holds"], help="Tetap di atas acak dengan peluang kebetulan ≤5% di data baru.")
    k[3].metric("Bertahan karena kebetulan", idn(m["holds_chance"], "{:.1f}"),
                help="Perkiraan jumlah kandidat yang bertahan walaupun semuanya acak (5% dari kandidat).")
    note = f"Data lama {_dmy(m['start'])} – {_dmy(m['split'] - pd.Timedelta(days=1))}, data baru {_dmy(m['split'])} – {_dmy(m['end'])}. "
    if three:
        note += (f"Tiga kejadian: {idn(m['tried3'], '{:,}')} diuji, {m['tested3']} lebih baik dari pasangannya, "
                 f"{m['holds3']} bertahan. Karena berasal dari pasangan terpilih, nilailah dari data baru saja. ")
    st.caption(note + "Kejadian yang aktif kurang dari 5 kali di rentang data (mis. Pluto in Capricorn) tidak ikut, "
               "karena hanya menandai satu masa tertentu.")
    if table.empty:
        send_chart_state(None)
        return
    shown = table.head(COMBO_ROWS)
    change = m["target"] == "change"
    val = lambda x: "—" if pd.isna(x) else idn(x if change else 100 * x, "{:+.2f}%" if change else "{:.0f}%")
    what = "Rata² perubahan" if change else "% " + {"swing": "Swing", "high": "Swing high", "low": "Swing low"}[m["target"]]
    view = pd.DataFrame({
        "Kombinasi": [" + ".join(n) for n in shown["names"]],
        "Bertahan": shown["holds"].map({True: "✓", False: ""}),
        "Data lama": [f"{val(x)} · acak {val(y)}" for x, y in zip(shown["value"], shown["expected"])],
        "Sampel": shown["samples"], "Kebetulan": [idn(100 * x, "{:.1f}%") for x in shown["p"]],
        "Nilai tambah": [idn(x if change else 100 * x, "{:+.2f}%" if change else "{:+.0f} poin") for x in shown["added"]],
        "Data baru": [f"{val(x)} · acak {val(y)}" for x, y in zip(shown["test_value"], shown["test_expected"])],
        "Sampel ": shown["test_samples"],
        "Kebetulan ": ["—" if pd.isna(x) else idn(100 * x, "{:.1f}%") for x in shown["test_p"]]})
    ev = st.dataframe(view, hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-cell",
                      key=f"combo_found_{abs(hash(settings))}")
    st.caption((f"{COMBO_ROWS} teratas dari {len(table)} kandidat. " if len(table) > COMBO_ROWS else "")
               + f"Data lama dan data baru = {what}. Klik satu kombinasi untuk melihat laporannya dan menandainya di chart.")
    st.download_button("⬇ Download CSV", table.assign(names=[" + ".join(n) for n in table["names"]])
                       .to_csv(index=False).encode("utf-8"), file_name=f"kombinasi_{name}.csv", mime="text/csv", key="combo_csv")
    cells = ev.selection.cells
    if not cells or int(cells[0][0]) >= len(shown):
        send_chart_state(None)
        return
    names = shown["names"].iloc[int(cells[0][0])]
    label = " + ".join(names)
    one = (*settings, names)
    if st.session_state.get("combo_one", {}).get("settings") != one:
        periods, components = combo_periods(tuple(names), opts["orb"], opts["phase_days"])
        with loading("Menyusun laporan…"):
            st.session_state["combo_one"] = {"settings": one, "result": combo_backtest.evaluate_combo(
                bars(), periods, components, start, end, opts["window"], tf, opts["min_samples"])}
    result = st.session_state["combo_one"]["result"]
    rows, sel = show_combo_report(result, label, name, unit, one, searched=True)
    combo_next(combo_periods(tuple(names), opts["orb"], opts["phase_days"])[0])
    send_chart_state(chart_focus((label, rows, sel), result["meta"], df) if len(rows) else None)


def show_combo_report(result: dict, label: str, name: str, unit: str, settings: tuple,
                      searched: bool = False) -> tuple[pd.DataFrame, int | None]:
    """Verdict, comparison and detail table; returns the samples and the clicked one. `searched`: the
    combination was picked out of thousands for looking good, so its numbers here prove nothing."""
    m, stats, comps, samples = result["meta"], result["stats"], result["components"], result["samples"]
    pct = lambda x, f="{:.0f}%": "—" if pd.isna(x) else idn(100 * x, f)
    st.divider()
    if samples.empty:
        st.warning("Tidak ada kejadian yang bisa diuji: semuanya jatuh di hari tanpa bar. Coba jendela tambahan ±1.")
        return samples, None
    sw = stats.loc["swing"]
    few = m["samples"] < m["min_samples"]
    if searched:
        st.markdown(f"**{label}** · seluruh data")
        st.info("Kombinasi ini dipilih karena angkanya bagus, jadi angka di bawah pasti terlihat bagus juga. "
                "Bukti sebenarnya ada di kolom data baru pada tabel di atas.")
    elif few:
        st.warning(f"**Belum bisa disimpulkan:** hanya {m['samples']} sampel, minimal {m['min_samples']}.")
    elif m["saturated"]:
        st.warning(f"**% swing tidak berarti di sini:** rentang sepanjang ini {pct(sw['expected'])} pasti memuat swing. "
                   "Lihat perubahan harga dan trend, atau naikkan Denoised Swing.")
    elif m["passed"]:
        st.success("**Menarik:** swing lebih sering daripada acak dan daripada tiap kejadian sendirian.")
    elif sw["lift"] > 1 and sw["p"] <= combo_backtest.P_MAX:
        st.info("**Kombinasi tidak menambah apa-apa:** salah satu kejadiannya sendirian sudah sama baiknya.")
    else:
        st.info("**Tidak terbukti:** hasilnya masih wajar terjadi karena kebetulan.")
    k = st.columns(5)
    k[0].metric("Sampel", idn(m["samples"], "{:,}"),
                help=f"{m['overlaps']} kejadian di rentang data; yang jatuh di hari tanpa bar atau di ujung data tidak diuji.")
    k[1].metric("% Swing", pct(sw["value"]), help="Kejadian yang memuat minimal satu swing high atau low.")
    k[2].metric("Lift", "—" if pd.isna(sw["lift"]) else idn(sw["lift"], "{:.2f}×"),
                help="Dibanding rentang sama panjang di sembarang waktu. Di atas 1 = lebih sering dari acak.")
    k[3].metric("Nilai tambah", "—" if pd.isna(m["added"]) else idn(100 * m["added"], "{:+.0f} poin"),
                help="Selisih % swing dengan kejadian tunggal terbaik, diukur saat kejadian itu aktif tanpa kombinasi.")
    k[4].metric("Peluang kebetulan", "—" if pd.isna(sw["p"]) else idn(100 * sw["p"], "{:.1f}%"),
                help="Seluruh kejadian digeser ke waktu lain sampai 2.000 kali. Ini porsi geseran yang hasilnya sama "
                     "bagus atau lebih bagus. Batas lolos 5%.")

    row = lambda title, n, v: {"": title, "Periode": n, "% Swing": pct(v["swing"]), "% ada Swing High": pct(v["high"]),
                               "% ada Swing Low": pct(v["low"]),
                               "Rata² perubahan": "—" if pd.isna(v["change"]) else idn(v["change"], "{:+.2f}%"),
                               "% Trend berubah": pct(v["turn"])}
    table = [row("Kombinasi", str(m["samples"]), stats["value"])]
    table += [row(f"Hanya {c['condition']}", str(c["periods"]), c) for _, c in comps.iterrows()]
    table.append(row("Acak", "—", stats["expected"]))
    p = stats["p"]
    table.append({"": "Peluang kebetulan", "Periode": "—",
                  **{col: pct(p[key], "{:.1f}%") for col, key in (("% Swing", "swing"), ("% ada Swing High", "high"),
                     ("% ada Swing Low", "low"), ("Rata² perubahan", "change"), ("% Trend berubah", "turn"))}})
    st.dataframe(pd.DataFrame(table), hide_index=True, use_container_width=True)
    note = ("Semua baris memakai rentang sama panjang supaya adil. *Hanya …* = saat kejadian itu aktif tetapi "
            "kombinasinya tidak. ")
    if len(result["halves"]) == 2:
        a, b = result["halves"]
        note += (f"Paruh lama ({a['samples']} sampel): {pct(a['swing'])} swing, acak {pct(a['expected'])}. "
                 f"Paruh baru ({b['samples']} sampel): {pct(b['swing'])}, acak {pct(b['expected'])}. ")
    tried = len(st.session_state.get("combo_tried", ()))
    if tried > 1 and not searched:
        note += (f"Anda sudah mencoba {tried} setelan di sesi ini. Kira-kira 1 dari 20 akan terlihat lolos walaupun "
                 "sebenarnya acak.")
    st.caption(note)

    st.markdown(f"**Rincian kejadian** · {label}")
    pip = report_pip(name)
    tl = lambda x: "—" if x is None else TREND_LABEL.get(x, x)
    ev = st.dataframe(idn_styler(pd.DataFrame({
        "Mulai (WIB)": [_dmy(t, True) for t in samples["start"]],
        "Selesai (WIB)": [_dmy(t, True) for t in samples["end"]],
        "Bar": samples["bars"], "Swing H / L": [f"{h} / {l}" for h, l in zip(samples["swings_high"], samples["swings_low"])],
        "Open awal": samples["open_start"], "Close akhir": samples["close_end"],
        "Perubahan": change_col(samples["open_start"], samples["close_end"], samples["change_pct"], pip),
        "Trend awal": samples["trend_start"].map(tl), "Trend akhir": samples["trend_end"].map(tl)}).iloc[::-1],
        {**({} if pip else {"Perubahan": "{:+.2f}%"}), "Open awal": "{:,.2f}", "Close akhir": "{:,.2f}"}),
        hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-cell",
        key=f"combo_rows_{abs(hash(settings))}")
    st.caption(f"{CLICK_HINT} Swing dihitung di candle yang di-highlight"
               + (f", termasuk jendela ±{m['window']} {unit}" if m["window"] else "")
               + ". Perubahan = Open bar pertama → Close bar terakhir saat kombinasi aktif.")
    return samples, picked_row(ev, len(samples))


def combo_next(periods: pd.DataFrame) -> None:
    """The next times the combination is active, from now on."""
    now = pd.Timestamp.utcnow().tz_localize(None) + pd.Timedelta(hours=WIB_OFFSET)
    nxt = periods[periods["end"] >= now].head(COMBO_NEXT)
    if nxt.empty:
        return
    text = [f"{_dmy(p.start, True)} – {_dmy(p.end, True)}" + (" (sedang aktif)" if p.start <= now else "")
            for p in nxt.itertuples(index=False)]
    st.markdown("**Berikutnya (WIB):** " + " · ".join(text))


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
    return "Swing biasa" if period == 1 else f"Denoised Swing {period} candle"


def render_tg_backtest() -> None:
    """Time Geometry > Backtest: a confirmation, then the Calculator setting scored
    on the loaded chart (points per var F, +-1 bar on/off, cross factor)."""
    if "df" not in st.session_state:
        st.info("Load data dulu lewat **📂 Load Data** di sidebar. Backtest memakai data chart yang sedang ditampilkan.")
        return
    df, name, market = st.session_state["df"], st.session_state["name"], st.session_state["market"]
    daily = is_daily(df)
    unit = tg_unit(df)
    c = st.columns(3)
    period = int(c[0].number_input(
        "Swing: jumlah candle Denoised Swing (1 = Swing biasa)", min_value=1, max_value=DENOISE_MAX,
        value=1, step=1, key="tgbt_period",
        help="Samakan dengan indikator swing yang Anda pakai di chart, karena itulah yang dikirim ke Vibrational Dates."))
    traded = backtest_bars(df, name, market)
    timeframe_warning(df)
    tagged = swings_tagged(traded, period)
    counts = tagged["Tag"].value_counts()
    ratios = ", ".join(f"{f:g}" for f in TG_RATIOS)
    st.markdown(
        f"Backtest akan menilai **setting Vibrational Dates** untuk **{name}** ({MARKETS[market]}): "
        f"**{idn(len(traded), '{:,}')} bar**, {_dmy(traded['Date'].iloc[0], not daily)} sampai "
        f"{_dmy(traded['Date'].iloc[-1], not daily)}, dengan "
        f"**{counts.get(TAG_SWING_HIGH, 0)} swing high** dan **{counts.get(TAG_SWING_LOW, 0)} swing low** "
        f"dari {swing_source_label(period)}.\n\n"
        "Backtest berjalan maju dari swing paling awal sampai paling akhir. Di setiap swing, proyeksi dihitung "
        f"hanya dari {TG_LAST_N} swing high dan {TG_LAST_N} swing low terakhir yang sudah terbentuk saat itu, "
        f"untuk semua var F ({ratios}) di setiap interval dan di faktor silang. Lalu dicek di bar mana swing "
        "berikutnya benar-benar terjadi:\n"
        "- Proyeksi yang jatuh **tepat** di bar itu: 1 poin untuk var F-nya.\n"
        f"- Proyeksi yang meleset **1 bar** (sebelum atau sesudah): 0, 0.5 atau 1 poin, sesuai setting ±1 {unit}.\n\n"
        f"Tiga setting ±1 {unit} diuji: **OFF**, **0.5x bobot F Var** dan **1x bobot F Var**. Untuk tiap setting, "
        "bobot var F dan faktor silang dihitung dari poin di atas, lalu skor Vibrational Dates dihitung di setiap swing "
        f"seperti di halaman Vibrational Dates. Setting yang paling sering memasukkan swing berikutnya ke **Top {TG_TOP_N}** "
        "Vibrational Dates yang dipakai.\n\n"
        f"Hasilnya: **setting ±1 {unit}**, **bobot 0–1 tiap var F**, dan **bobot faktor silang**. "
        "Interval lama dan baru dihitung sama."
        + ("" if daily else " Data intraday: jarak dihitung per candle.")
        + (f"\n\n{note}" if (note := empty_bars_note(len(df) - len(traded))) else ""))
    run_key = (name, len(df), str(df["Date"].iloc[-1]), period)
    if st.button("▶ Start Backtest", type="primary", key="tgbt_go"):
        log_activity("Time Geometry Backtest", name)
        with loading("Backtest Time Geometry: menghitung poin tiap var F…"):
            try:
                result = run_tg_backtest(tagged, history=TG_LAST_N)
            except ValueError as exc:
                st.error(str(exc))
                return
        st.session_state["tg_backtest"] = {"key": run_key, "result": result}
    bt = st.session_state.get("tg_backtest")
    if bt and bt.get("key") == run_key:
        show_tg_backtest(bt["result"], name, swing_source_label(period), daily)


def tol_label(tw: float) -> str:
    """A +-1 bar setting as the Calculator shows it: OFF, 0.5x or 1x bobot F Var."""
    return f"{tw:g}x bobot F Var" if tw else "OFF"


def tg_unit(df: pd.DataFrame) -> str:
    """What +-1 counts in on this data: days for daily data, candles for any other timeframe."""
    return "candle" if not_daily(df) else "hari"


def apply_tg_weights(setting: dict, label: str, unit: str = "hari") -> None:
    """Button callback: hand the setting to the Calculator page and open it.
    The page applies it once (a new id per click), then keeps manual edits."""
    st.session_state["tg_weights"] = {"id": uuid.uuid4().hex, "label": label, "unit": unit, **setting}
    st.session_state["tg_weights_notice"] = True
    st.session_state["nav_sel"] = "tg"


def show_tg_backtest(res: dict, name: str, source: str, daily: bool = True) -> None:
    m, tol, rows = res["meta"], res["tolerance"], res["rows"]
    unit, when = ("hari", "tanggal") if daily else ("candle", "candle")
    pct = lambda x: idn(100 * x, "{:.2f}%")
    state = tol_label(tol["tw"])
    st.divider()
    st.markdown(f"##### Hasil backtest · {name} · {source}")
    st.caption(f"{idn(m['steps'], '{:,}')} swing dinilai · {_dmy(m['first'], not daily)} – "
               f"{_dmy(m['last'], not daily)}")
    top_n = tol["top_n"]
    st.markdown(f"**±1 {unit}: {state}.** Setting ini paling sering memasukkan swing berikutnya ke Top {top_n} "
                "Vibrational Dates. Ketiga setting dengan bobot var F dan faktor silangnya masing-masing:")
    opts = pd.DataFrame({
        f"Setting ±1 {unit}": [tol_label(o["tw"]) + ("  ✓" if o["tw"] == tol["tw"] else "") for o in tol["options"]],
        f"Masuk Top {top_n}": [100 * o["topn"] / o["steps"] for o in tol["options"]],
        "Jadi #1": [100 * o["top1"] / o["steps"] for o in tol["options"]]})
    st.dataframe(idn_styler(opts, {f"Masuk Top {top_n}": "{:.1f}%", "Jadi #1": "{:.1f}%"}), hide_index=True,
                 use_container_width=True, height=35 * (len(opts) + 1) + 3)
    st.caption(f"Dari {idn(m['steps'], '{:,}')} swing: berapa persen swing berikutnya ada di Top {top_n} Vibrational Dates, "
               "dan berapa persen menjadi peringkat #1. Bila sama, setting yang lebih sederhana dipilih (OFF, lalu "
               f"0.5x). Bobot di bawah memakai setting ±1 {unit} yang dipilih.")
    table = pd.DataFrame({
        "Variabel": [r["variable"] for r in rows],
        "Bobot": [r["weight"] for r in rows],
        "Poin": [r["hits"] for r in rows],
        "Proyeksi": [r["projections"] for r in rows],
        "Kena %": [100 * r["rate"] for r in rows],
        "Swing tepat %": [100 * r["swing_exact"] for r in rows],
        "Swing ±1 %": [100 * r["swing_near"] for r in rows]})
    st.dataframe(idn_styler(table, {"Kena %": "{:.2f}%", "Poin": "{:,.1f}" if tol["tw"] == 0.5 else "{:,.0f}",
                                    "Proyeksi": "{:,}", "Swing tepat %": "{:.1f}%", "Swing ±1 %": "{:.1f}%"}),
                 hide_index=True, use_container_width=True, height=35 * (len(table) + 1) + 3,
                 column_config={
                     "Bobot": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.3f")})
    hit = ("tepat (1 poin) atau meleset 1 bar (" + f"{tol['tw']:g} poin)" if tol["on"] else "tepat")
    st.caption(
        f"**Poin** = berapa kali proyeksi var F itu jatuh {hit} di swing berikutnya. **Proyeksi** = berapa kali "
        f"var F itu menunjuk {when} sesudah swing terakhir. **Kena %** = Poin ÷ Proyeksi. **Bobot** = Kena % "
        "dibagi Kena % tertinggi di antara var F, jadi var F terbaik = 1. Bobot faktor silang = Kena % faktor "
        f"silang ÷ Kena % interval swing sejenis ({pct(m['same_rate'])}), paling tinggi 1. "
        f"**Swing tepat %** = dari {idn(m['steps'], '{:,}')} swing, berapa persen swing berikutnya terjadi tepat "
        f"di proyeksi var F itu (minimal satu interval); **Swing ±1 %** = tepat atau meleset 1 bar. Satu swing bisa "
        "kena beberapa var F sekaligus, jadi jumlahnya bisa lebih dari 100%. Untuk faktor silang: hanya proyeksi "
        "interval silang.")
    c = st.columns([1.5, 1, 2.5])
    c[0].button("Apply to Vibrational Dates", type="primary", key="tgbt_apply", use_container_width=True,
                on_click=apply_tg_weights, args=(res["setting"], f"{name} · {source}", unit),
                help="Bobot var F dan faktor silang dipasang di Vibrational Dates (bobot 0 = dimatikan), "
                     f"dan ±1 {unit} diatur ke {state}.")
    csv = pd.concat([pd.DataFrame({"Variabel": [f"±1 {unit}"], "Bobot": [state]}), table.astype({"Bobot": object})],
                    ignore_index=True)
    c[1].download_button("⬇ Download CSV", csv.to_csv(index=False).encode("utf-8"), use_container_width=True,
                         file_name=f"tg_setting_{name}.csv", mime="text/csv", key="tgbt_csv")


ROLE_ICON = {ROLE_ADMIN: "🛡️", ROLE_VIP: "⭐", ROLE_USER: "👤"}
ROLE_NOTE = {ROLE_ADMIN: "semua menu + Administrator", ROLE_VIP: "semua menu, device bebas",
             ROLE_USER: "menu terbatas, 1 device"}


@st.dialog("✏️ Edit akun", on_dismiss=lambda: st.session_state.pop("acct_edit", None))
def edit_account_dialog(user: str) -> None:
    """Popup: change the account's username, password and/or role. Open while
    st.session_state["acct_edit"] names the account; closing clears it."""
    old_role = role_of(user)
    with st.form("edit_account", border=False):
        new = st.text_input("Username", value=user)
        pw = st.text_input("Password baru", type="password", autocomplete="new-password",
                           placeholder="Kosongkan bila password tidak diganti")
        pw2 = st.text_input("Ulangi password baru", type="password", autocomplete="new-password")
        role = st.selectbox("Role", ROLES, index=ROLES.index(old_role),
                            format_func=lambda r: f"{ROLE_ICON[r]} {r} — {ROLE_NOTE[r]}",
                            disabled=user == auth_user,
                            help="Role akun Anda sendiri tidak bisa diubah dari sini." if user == auth_user else None)
        st.caption(f"Password minimal {MIN_PASSWORD} karakter. Role dan device terdaftar ikut pindah ke username baru.")
        c = st.columns(2)
        save = c[0].form_submit_button("💾 Simpan", type="primary", width="stretch")
        cancel = c[1].form_submit_button("Batal", width="stretch")
    if cancel:
        st.session_state.pop("acct_edit", None)
        st.rerun()
    if not save:
        return
    if pw != pw2:
        st.error("Password baru dan ulangannya tidak sama.")
        return
    try:
        if role != old_role:
            set_role(user, role)               # before a rename, so the role moves with it
        new = update_account(user, new, pw or None)
    except ValueError as exc:
        st.error(str(exc))
        return
    st.session_state.pop("acct_edit", None)
    changed = (([f"username {user} → {new}"] if new != user else []) + (["password"] if pw else [])
               + ([f"role {old_role} → {role}"] if role != old_role else []))
    if not changed:
        st.rerun()
    log_activity("Edit akun", f"{user}: {', '.join(changed)}")
    if user == st.session_state.get("auth_user"):
        st.session_state["auth_user"] = new        # the admin renamed their own account
    st.session_state["account_done"] = f"Akun **{new}** sudah diperbarui: {', '.join(changed)}."
    st.rerun()


@st.dialog("➕ Create account", on_dismiss=lambda: st.session_state.pop("acct_create", None))
def create_account_dialog() -> None:
    with st.form("create_account", border=False):
        name = st.text_input("Username")
        pw = st.text_input("Password", type="password", autocomplete="new-password")
        pw2 = st.text_input("Ulangi password", type="password", autocomplete="new-password")
        role = st.selectbox("Role", ROLES, index=ROLES.index(ROLE_USER),
                            format_func=lambda r: f"{ROLE_ICON[r]} {r} — {ROLE_NOTE[r]}")
        st.caption(f"Password minimal {MIN_PASSWORD} karakter. Akun User terkunci ke device pertama yang dipakai login.")
        c = st.columns(2)
        save = c[0].form_submit_button("➕ Buat akun", type="primary", width="stretch")
        cancel = c[1].form_submit_button("Batal", width="stretch")
    if cancel:
        st.session_state.pop("acct_create", None)
        st.rerun()
    if not save:
        return
    if pw != pw2:
        st.error("Password dan ulangannya tidak sama.")
        return
    try:
        name = create_account(name, pw, role)
    except ValueError as exc:
        st.error(str(exc))
        return
    st.session_state.pop("acct_create", None)
    log_activity("Create akun", f"{name} ({role})")
    st.session_state["account_done"] = f"Akun **{name}** dibuat dengan role **{role}**."
    st.rerun()


def _release_token(user: str) -> None:
    reset_device(user)
    st.session_state.pop("release_confirm", None)
    st.session_state["account_done"] = f"Token **{user}** sudah di-release. Login berikutnya akan mendaftarkan device baru."
    log_activity("Release token", user)


def _last(user: str, action: str) -> str:
    rows = read_log([user], actions=[action])
    return f"{rows['ts'].iloc[0]:%d/%m/%y %H:%M:%S}" if not rows.empty else "—"


def render_manage_account() -> None:
    """Administrator view: every account with its role, device token (User role) and an Edit popup
    for username, password and role; plus Create account."""
    if not is_admin(auth_user):
        st.error("Menu ini hanya untuk administrator.")
        return
    if done := st.session_state.pop("account_done", None):
        st.success(done)
    top = st.columns([1.3, 4], vertical_alignment="center")
    top[0].button("➕ Create account", key="acct_create_btn", type="primary", width="stretch",
                  on_click=st.session_state.__setitem__, args=("acct_create", True))
    top[1].caption("🛡️ **Administrator**: semua menu + Administrator · ⭐ **VIP**: semua menu, device bebas · "
                   "👤 **User**: menu terbatas dan hanya device pertama. **Release token** melepas device User "
                   "yang terdaftar, sehingga login berikutnya mendaftarkan device baru.")
    devices = load_devices()
    widths = [1.8, 1.8, 2.2, 1.6, 1.4, 1.0]
    h = st.columns(widths)
    for col, label in zip(h, ["**Username**", "**Role**", "**Device**", "**Login terakhir**", "", ""]):
        col.markdown(label)
    for user in load_users():
        role = role_of(user)
        with st.container(border=True):
            c = st.columns(widths, vertical_alignment="center")
            c[0].markdown(f"**{user}**" + ("  \n<small>akun Anda</small>" if user == auth_user else ""),
                          unsafe_allow_html=True)
            c[1].markdown(f"{ROLE_ICON[role]} {role}")
            known = devices.get(user) if role == ROLE_USER else None
            if role != ROLE_USER:
                c[2].markdown("<small>device bebas</small>", unsafe_allow_html=True)
            elif known:
                c[2].markdown(f"🔒 Terkunci  \n<small>sejak {pd.Timestamp(known['since']):%d/%m/%y %H:%M:%S}</small>",
                              unsafe_allow_html=True)
            else:
                c[2].markdown("⚪ Belum ada device  \n<small>login pertama mendaftarkannya</small>",
                              unsafe_allow_html=True)
            c[3].markdown(f"<small>{_last(user, 'Login')}</small>", unsafe_allow_html=True)
            if role == ROLE_USER:
                if st.session_state.get("release_confirm") == user:
                    c[4].button("✅ Ya, release", key=f"release_yes_{user}", type="primary", width="stretch",
                                on_click=_release_token, args=(user,))
                else:
                    c[4].button("🔓 Release token", key=f"release_{user}", width="stretch", disabled=not known,
                                on_click=st.session_state.__setitem__, args=("release_confirm", user))
            c[5].button("✏️ Edit", key=f"acct_edit_{user}", width="stretch",
                        on_click=st.session_state.__setitem__, args=("acct_edit", user))
            if st.session_state.get("release_confirm") == user:
                w = st.columns([4, 1], vertical_alignment="center")
                w[0].warning(f"Release token **{user}**? Device yang terdaftar sekarang akan dilepas.")
                w[1].button("Batal", key=f"release_no_{user}", width="stretch",
                            on_click=st.session_state.pop, args=("release_confirm", None))
    if st.session_state.get("acct_edit") in load_users():
        edit_account_dialog(st.session_state["acct_edit"])
    elif st.session_state.get("acct_create"):
        create_account_dialog()


def render_user_log() -> None:
    """Administrator view: every user's activity, newest first, with filters."""
    if not is_admin(auth_user):
        st.error("Menu ini hanya untuk administrator.")
        return
    today = now_wib().date()
    c = st.columns([2, 2, 1.6])
    users = c[0].multiselect("User", log_distinct("user"), placeholder="Semua user")
    actions = c[1].multiselect("Aktivitas", log_distinct("action"), placeholder="Semua aktivitas")
    period = c[2].date_input("Tanggal", value=(today - pd.Timedelta(days=6), today), format="DD/MM/YYYY")
    start, end = (period + (period[0],))[:2] if isinstance(period, tuple) and period else (None, None)
    log = read_log(users or None, start, end, actions or None)
    m = st.columns(3)
    m[0].metric("Aktivitas", idn(len(log), "{:,}"))
    m[1].metric("User aktif", idn(log["user"].nunique(), "{:,}"))
    m[2].metric("Login gagal", idn(int((log["action"] == "Login gagal").sum()), "{:,}"))
    if log.empty:
        st.info("Belum ada aktivitas pada filter ini.")
        return
    st.dataframe(log, use_container_width=True, hide_index=True, height=520,
                 column_config={"ts": st.column_config.DatetimeColumn("Waktu (WIB)", format="DD/MM/YY HH:mm:ss"),
                                "user": "User", "action": "Aktivitas", "detail": "Detail", "ip": "IP"})


# ---------------------------------------------------------------- database (administrator)
DB_STATUS_LABEL = {"updated": "✅ diperbarui", "up_to_date": "☑️ sudah terbaru", "downloaded": "⬇️ download penuh",
                   "skipped": "⏭️ dilewati", "error": "❌ gagal"}


def _last_line_date(path: Path) -> str:
    """Date of a price CSV's last row, read from the end of the file."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 400))
            return f.read().decode("utf-8", "ignore").strip().splitlines()[-1].split(",")[0][:10]
    except (OSError, IndexError):
        return ""


def _start_db_update() -> None:
    """Button callback: run the database update in a background thread."""
    import threading
    from shared.db_update import lock_held

    if db_progress().get("running") or lock_held():
        st.session_state["db_update_msg"] = "Update database sedang berjalan (di proses server lain). Tunggu sampai selesai."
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
    st.markdown(f"**📈 Trend ke Tag DB** · setiap hari {TREND_SCHEDULE} WIB, setelah update harga")
    tl, prog = status.get("trend_last_run"), trend_progress()
    if prog["running"]:
        total = max(prog.get("total", 0), 1)
        st.progress(prog.get("done", 0) / total, text=f"Menghitung trend ({prog.get('trigger', '')}) · "
                                                      f"{prog.get('done', 0)}/{total} · {prog.get('current', '')}")
    else:
        st.button("📈 Update trend sekarang", on_click=_start_trend_update, key="trend_now",
                  help="Hitung trend semua file di Tag DB sekarang dan tulis ke kolom trend di Tag DB. "
                       "Tutup Tag DB.xlsx di Excel dulu.")
    if tl:
        counts = " · ".join(f"{k} {idn(v, '{:,}')}" for k, v in sorted(tl["counts"].items()))
        st.caption(f"Terakhir: {_dmy(pd.Timestamp(tl['finished']), True)} ({tl['trigger']}, {tl['seconds']} detik) · "
                   f"{idn(tl['rows'], '{:,}')} baris · {counts}")
    else:
        st.caption("Trend belum pernah ditulis ke Tag DB.")
    if status.get("trend_pending"):
        st.warning(f"Update trend jadwal {status['trend_pending'][-5:]} belum berhasil dan dicoba lagi setiap "
                   f"{TREND_RETRY} menit" + (f": {status['trend_error']}" if status.get("trend_error") else "."))
    elif err := status.get("trend_error"):
        st.warning(f"Update trend terakhir gagal: {err}. Tag DB.xlsx mungkin sedang terbuka di Excel.")


@st.fragment(run_every=3)
def db_update_panel() -> None:
    """Schedule, the running update's progress, and the last run's result (refreshes itself)."""
    now = now_wib()
    status, prog = db_status(), db_progress()
    last = status.get("last_run")
    c = st.columns(3)
    c[0].metric("Jadwal (WIB, setiap hari)", " & ".join(DB_SCHEDULE))
    c[1].metric("Update berikutnya", f"{next_slot(now):%d/%m %H:%M}")
    c[2].metric("Update terakhir", _dmy(pd.Timestamp(last["finished"]), True) if last else "—",
                help=f"Dipicu: {last['trigger']} · {last['seconds']} detik" if last else None)
    if prog["running"]:
        total = max(prog.get("total", 0), 1)
        st.progress(prog.get("done", 0) / total,
                    text=f"Update berjalan ({prog.get('trigger', '')}) · {prog.get('done', 0)}/{total} · {prog.get('current', '')}")
    else:
        st.button("🔄 Update sekarang", type="primary", on_click=_start_db_update,
                  help="Perbarui semua file yang tercatat di Tag DB sekarang juga, tanpa menunggu jadwal.")
    if msg := st.session_state.pop("db_update_msg", None):
        st.warning(msg)
    if err := status.get("last_error"):
        st.warning(f"Error terakhir penjadwal: {err}")
    trend_panel(status)
    if not last:
        st.info("Belum pernah ada update. Update pertama berjalan pada jadwal berikutnya, atau tekan **Update sekarang**.")
        return
    n = last["counts"]
    st.caption(" · ".join(f"{DB_STATUS_LABEL[k]} {idn(v, '{:,}')}" for k, v in n.items() if v)
               + f" · mulai {last['started'][11:16]} WIB, {last['seconds']} detik")
    res = pd.DataFrame(last["results"])
    if res.empty:
        return
    only_bad = st.toggle("Hanya yang gagal / dilewati / ada peringatan", value=bool(n.get("error") or n.get("skipped")))
    if only_bad:
        res = res[res["status"].isin(["error", "skipped"]) | res["warnings"].map(bool)]
    st.dataframe(pd.DataFrame({"File": res["file"], "Simbol": res["symbol"],
                               "Status": res["status"].map(DB_STATUS_LABEL), "Data terakhir": res["last"],
                               "Bar baru": res["added"],
                               "Keterangan": res["message"] + res["warnings"].map(lambda w: (" ⚠️ " + " ".join(w)) if w else "")}),
                 hide_index=True, use_container_width=True, height=380)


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
    st.caption("TradingView hanya memberi beberapa minggu sampai beberapa tahun data intraday. Ticker di daftar ini "
               f"diambil setiap hari pukul **{intraday_collect.SLOT} WIB** dan disambung ke data tersimpan, jadi "
               "riwayatnya terus bertambah. Kalau ChronoGaze sedang mati, dijalankan begitu menyala lagi.")
    names, chosen = ticker_names(tag_db_mtime()), intraday_collect.read_list()
    options = sorted(set(names) | set(chosen["files"]))
    with st.form("intraday_list"):
        files = st.multiselect("Ticker", options, default=chosen["files"],
                               format_func=lambda f: f"{Path(f).stem} - {names.get(f) or 'tidak ada di Tag DB'}")
        tfs = st.multiselect("Timeframe", list(INTRADAY), default=chosen["timeframes"], format_func=INTRADAY.get)
        if st.form_submit_button("💾 Simpan daftar", type="primary"):
            intraday_collect.save_list(files, tfs)
            log_activity("Database", f"daftar intraday: {len(files)} ticker")
            st.success(f"Tersimpan: {len(files)} ticker × {len(tfs)} timeframe.")
    intraday_status_panel()


@st.fragment(run_every=3)
def intraday_status_panel() -> None:
    """Progress and last result of the intraday collection (refreshes itself)."""
    status, prog = intraday_collect.read_status(), intraday_collect.progress()
    if prog["running"]:
        total = max(prog.get("total", 0), 1)
        st.progress(prog.get("done", 0) / total,
                    text=f"Mengambil {prog.get('current', '')} · {prog.get('done', 0)}/{total}")
    else:
        st.button("🕒 Kumpulkan sekarang", on_click=_start_intraday_collect, key="intraday_now")
    if err := status.get("last_error"):
        st.warning(f"Pengumpulan terakhir gagal: {err}")
    if not (last := status.get("last_run")):
        st.info("Belum pernah dikumpulkan.")
        return
    res = last["results"]
    st.caption(f"Terakhir: {_dmy(pd.Timestamp(last['finished']), True)} ({last['trigger']}, {last['seconds']} detik) · "
               f"{sum(r['ok'] for r in res)} berhasil, {sum(not r['ok'] for r in res)} gagal")
    st.dataframe(pd.DataFrame([{"": "✅" if r["ok"] else "❌", "Ticker": Path(r["file"]).stem,
                                "Timeframe": INTRADAY.get(r["tf"], r["tf"]), "Candle": r["bars"],
                                "Dari": _dmy(pd.Timestamp(r["first"]), True) if r["first"] else "",
                                "Sampai": _dmy(pd.Timestamp(r["last"]), True) if r["last"] else "",
                                "Keterangan": r["message"]} for r in res]), hide_index=True, width="stretch")


def render_db_files() -> None:
    """Every price file Tag DB records, with what data/ holds for it."""
    try:
        entries = load_db_files()
    except Exception as exc:
        st.error(f"Tag DB.xlsx tidak bisa dibaca: {exc}")
        return
    if not entries:
        st.warning("Belum ada kolom **file_name** terisi di Tag DB.xlsx (sheet IDX Tag / Other Tag).")
        return
    rows = []
    for e in entries:
        path = DATA_DIR / e["file"]
        rows.append({"File": e["file"], "Simbol": e["symbol"], "Nama": e["name"], "Sheet": e["sheet"],
                     "Ada di data/": "✅" if path.exists() else "❌",
                     "Data terakhir": _last_line_date(path) if path.exists() else ""})
    df = pd.DataFrame(rows)
    q = st.text_input("Cari", placeholder="kode, nama, atau file", key="db_files_q")
    if q:
        df = df[df.apply(lambda r: q.lower() in " ".join(map(str, r.values)).lower(), axis=1)]
    st.caption(f"{idn(len(rows), '{:,}')} file tercatat di Tag DB · "
               f"{sum(r['Ada di data/'] == '❌' for r in rows)} belum ada di `data/` (di-download penuh saat update berikutnya)")

    # selection: a checkbox column; the chosen files live in session state so they survive the search
    sel: set = st.session_state.setdefault("db_sel", set())
    ver = st.session_state.setdefault("db_sel_ver", 0)
    c = st.columns([1.3, 1.3, 4], vertical_alignment="center")
    if c[0].button("☑️ Select all", key="db_sel_all", width="stretch",
                   help="Pilih semua baris yang tampil (ikut filter Cari)."):
        sel.update(df["File"])
        st.session_state["db_sel_ver"] = ver = ver + 1
    if c[1].button("⬜ Deselect all", key="db_sel_none", width="stretch", help="Kosongkan semua pilihan."):
        sel.clear()
        st.session_state["db_sel_ver"] = ver = ver + 1
    view = df.copy()
    view.insert(0, "Pilih", view["File"].isin(sel))
    # the editor keeps its edits per row position: a new key whenever the rows or the selection reset
    edited = st.data_editor(view, hide_index=True, use_container_width=True, height=460,
                            key=f"db_files_ed_{ver}_{abs(hash(q))}",
                            disabled=[col for col in view.columns if col != "Pilih"],
                            column_config={"Pilih": st.column_config.CheckboxColumn("✔", width="small")})
    for f, on in zip(edited["File"], edited["Pilih"]):
        (sel.add if on else sel.discard)(f)
    c[2].caption(f"**{idn(len(sel), '{:,}')}** file dipilih")

    b = st.columns([1, 1, 1.4])
    b[0].button(f"🔭 Backtest (Astro) Selected Ticker ({idn(len(sel), '{:,}')})", type="primary",
                key="db_astro_bt", disabled=not sel, on_click=st.session_state.__setitem__,
                args=("db_astro_run", True), width="stretch")
    b[1].button(f"📈 Detect Trend Selected File ({idn(len(sel), '{:,}')})", key="db_trend_bt",
                disabled=not sel, on_click=st.session_state.__setitem__, args=("db_trend_run", True),
                width="stretch",
                help="Hitung trend saat ini (Denoised Swing 3 candle, aturan trend Dow) untuk file terpilih dan "
                     "tulis ke kolom trend di Tag DB. Baris file lain tidak diubah. Tutup Tag DB.xlsx di Excel dulu.")
    st.caption(f"Backtest astro (data penuh, Swing biasa, jendela ±{astro_tested.WINDOW} hari) untuk tiap ticker "
               f"terpilih. Yang disimpan (semua **≥ {astro_tested.MIN_SAMPLES} sampel**): Aspect dan Retrograde dengan "
               f"**% swing > {astro_tested.MIN_PCT:g}%**, Moon in Sign dengan **trend berubah "
               f"≥ {astro_tested.MIN_TREND_PCT:g}%** dari periode di rasi itu. Disimpan ke "
               f"`{astro_tested.PATH.name}`. Baris yang diisi manual (Sumber = Manual) serta kolom Aktif dan "
               "Catatan tidak diubah. Sekitar 1–2 detik per ticker.")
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
            "error", f"Trend tidak bisa disimpan ke Tag DB: {err}. Tutup Tag DB.xlsx di Excel lalu coba lagi.")
    else:
        counts = ", ".join(f"{k} {idn(v, '{:,}')}" for k, v in sorted(tl["counts"].items()))
        st.session_state["db_trend_msg"] = (
            "success", f"Trend **{idn(tl['rows'], '{:,}')}** baris diperbarui di Tag DB ({counts})"
                       + (f"; {tl['missing']} file belum ada di `data/`" if tl.get("missing") else "") + ".")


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
            "error", f"`{astro_tested.PATH.name}` tidak bisa ditulis: tutup file itu di Excel lalu jalankan lagi.")
        return
    finally:
        ph.empty()
        bar.empty()
    text = (f"Selesai: **{len(tested)}** ticker di-backtest, **{idn(len(rows), '{:,}')}** event lolos disimpan ke "
            f"`{astro_tested.PATH.name}`.")
    if skipped:
        text += f" Dilewati (file tidak ada atau bukan data harian): {', '.join(skipped[:20])}" + \
                (" …" if len(skipped) > 20 else "") + "."
    if failed:
        text += f" Gagal: {'; '.join(failed[:10])}" + (" …" if len(failed) > 10 else "") + "."
    st.session_state["db_astro_msg"] = ("warning" if failed else "success", text)


def render_db_download() -> None:
    """The OHLCV downloader: full daily history per ticker, split into parts and merged."""
    import re
    from shared.db_update import save_tv_history
    st.caption("Download OHLCV harian dari TradingView, dari bar paling awal sampai terkini. Disimpan di `data/` "
               "dengan nama simbolnya (IDX:BBCA → BBCA.csv, COMEX:SI1! → SI1!.csv); ticker yang sudah tercatat "
               "di Tag DB memakai nama file di sana. File bernama sama ditimpa.")
    with st.form("db_dl_form"):
        text = st.text_area("Simbol TradingView atau kode IDX (pisah koma, spasi, atau baris baru)",
                            placeholder="BBCA, IDX:COMPOSITE, COMEX:SI1!",
                            height=100)
        go = st.form_submit_button("⬇️ Download", type="primary")
    if not go:
        return
    tickers = list(dict.fromkeys(t.upper() for t in re.split(r"[\s,;]+", text) if t))
    if not tickers:
        st.warning("Isi minimal satu ticker.")
        return
    known = {e["symbol"]: e["file"] for e in load_db_files()}
    log_activity("Database", "download " + ", ".join(tickers[:10]) + (" …" if len(tickers) > 10 else ""))
    bar = st.progress(0.0)
    out = []
    for i, sym in enumerate(tickers):
        bar.progress(i / len(tickers), text=f"{sym} ({i + 1}/{len(tickers)})…")
        tv = to_tv(sym)
        file = known.get(tv) or (f"{tv.split(':')[1]}.csv" if tv else "")
        try:
            if not tv:
                raise ValueError("simbol tidak dikenal; tulis BURSA:SIMBOL seperti di TradingView")
            replaced = (DATA_DIR / file).exists()
            d = load_ohlc_csv(save_tv_history(tv, DATA_DIR / file))
            out.append({"Ticker": tv, "File": file, "Status": "✅", "Bar": len(d),
                        "Dari": f"{d['Date'].iloc[0]:%Y-%m-%d}", "Sampai": f"{d['Date'].iloc[-1]:%Y-%m-%d}",
                        "Catatan": "menimpa file lama" if replaced else ""})
        except Exception as exc:
            out.append({"Ticker": tv or sym, "File": file, "Status": "❌", "Catatan": str(exc)})
    bar.progress(1.0, text="Selesai")
    st.dataframe(pd.DataFrame(out), hide_index=True, use_container_width=True)
    st.caption("Agar ikut auto update, catat nama file-nya di kolom **file_name** Tag DB.xlsx "
               "(sheet IDX Tag, atau Other Tag beserta tv_symbol).")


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


def _uv_tag_order(tags) -> list[str]:
    rest = sorted(t for t in set(tags) if t != universe.ALL_TAG)
    return ([universe.ALL_TAG] if universe.ALL_TAG in set(tags) else []) + rest


def _uv_event_frame(ev: pd.DataFrame, first: str) -> pd.DataFrame:
    """event_view() rows -> the Backtest event table columns; `first` is "Event" or "Tag"."""
    return pd.DataFrame({
        first: ev["event"] if first == "Event" else ev["Tag"], "Jenis": ev["kind"], "Ticker": ev["tickers"],
        "Ticker lolos": ev["lolos"], "Sampel": ev["samples"], "Swing": ev["swings"], "% Swing": ev["pct_swing"],
        "% High": ev["pct_high"], "% Low": ev["pct_low"], "Rata² SH → SL": ev["avg_move_high"],
        "Rata² SL → SH": ev["avg_move_low"], "Lift": ev["lift"], "Lolos": ev["passed"]})


def _uv_sign_frame(sg: pd.DataFrame, ing: pd.DataFrame, first: str, threshold: float) -> pd.DataFrame:
    """sign_view() rows (+ the ingress rows of event_view()) -> the Backtest in-Sign columns."""
    key = sg["planet"] + " enters " + sg["sign"]
    ing = ing.assign(_k=ing["Tag"] + "|" + ing["event"]).set_index("_k")
    look = lambda col: (sg["Tag"] + "|" + key).map(ing[col]) if len(ing) else pd.Series(np.nan, index=sg.index)
    n_in, pct_in = look("samples").fillna(0).astype(int), look("pct_swing")
    return pd.DataFrame({
        first: [f"{SIGN_SYMBOL[x]} {x}" for x in sg["sign"]] if first == "Rasi" else sg["Tag"],
        "Ticker": sg["tickers"], "Periode": sg["periods"], "Bar/periode": sg["avg_bars"],
        "Rata² perubahan": sg["avg_change"], "% Naik": sg["pct_up"], "% Turun": sg["pct_down"],
        "Swing H / L": [f"{h} / {l}" for h, l in zip(sg["sh"], sg["sl"])],
        "% Trend berubah": sg["pct_trend_changed"], "Ticker trend ≥60%": sg["lolos"],
        "Sampel ingress": n_in, "% Swing saat masuk": pct_in,
        "% High / Low saat masuk": [("—" if pd.isna(h) else f"{idn(h, '{:.0f}')} / {idn(100 - h, '{:.0f}')}")
                                    for h in look("pct_high")],
        "Lift masuk": look("lift"),
        "Lolos": [("✓" if n >= astro_tested.MIN_SAMPLES and not pd.isna(x) and x >= threshold else "")
                  for n, x in zip(n_in, pct_in)]})


UV_SIGN_FMT = {"Bar/periode": "{:.1f}", "Rata² perubahan": "{:+.2f}%", "% Naik": "{:.0f}%", "% Turun": "{:.0f}%",
               "% Trend berubah": "{:.0f}%", "% Swing saat masuk": "{:.1f}%", "Lift masuk": "{:.2f}×"}
UV_RETRO_FMT = {"Bar rata²": "{:.1f}", "Rata² perubahan": "{:+.2f}%", "% Naik": "{:.0f}%", "% Turun": "{:.0f}%",
                "% Trend berubah": "{:.0f}%"}


def _uv_retro_metrics(rt: pd.DataFrame) -> None:
    planets = [x for x in ("Mercury", "Venus") if x in set(rt["planet"])]
    for col, planet in zip(st.columns(max(len(planets), 1)), planets):
        g = rt[rt["planet"] == planet]
        n = g["tickers"].sum()
        col.metric(f"{planet} ℞ · {len(g)} periode × ticker = {idn(int(n), '{:,}')} · rata-rata perubahan",
                   idn(g["chg_sum"].sum() / n, "{:+.2f}%") if n else "—")
        if n:
            col.caption(f"Naik {100 * g['up'].sum() / n:.0f}% · turun {100 * g['down'].sum() / n:.0f}% · "
                        f"trend berubah {100 * g['trend_changed'].sum() / n:.0f}%")


def universe_tag_report(t: dict) -> None:
    """Tab Tag: every ticker of the chosen Tag pooled into one Backtest-style report."""
    tags = _uv_tag_order(t["event"]["Tag"])
    c = st.columns([2.5, 1.2, 3], vertical_alignment="bottom")
    tag = c[0].selectbox("Tag", tags, key="uv_tag")
    thr = c[1].number_input("Minimal % swing", min_value=0, max_value=100, value=60, step=5, key="uv_thr",
                            help="Event lolos bila % swing gabungan semua ticker Tag ini minimal sebesar ini "
                                 f"(dan ≥ {astro_tested.MIN_SAMPLES} sampel).")
    ev = universe.event_view(t["event"][t["event"]["Tag"] == tag], thr)
    main = ev[ev["kind"].isin(UV_SWING_KINDS)].sort_values(["passed", "pct_swing"], ascending=False)
    n_tick = int(main["tickers"].max()) if len(main) else 0
    c[2].caption(f"**{idn(n_tick, '{:,}')} ticker** ber-Tag **{tag}** digabung jadi satu sampel: setiap kejadian "
                 "di setiap ticker dihitung.")
    k = st.columns(3)
    k[0].metric("Ticker di Tag", idn(n_tick, "{:,}"))
    k[1].metric("Jenis Event Astrology Diuji", idn(len(main), "{:,}"))
    k[2].metric("Lolos filter", idn(int(main["passed"].sum()), "{:,}"))
    bodies = SIGN_BODIES   # every planet in Sign, for every role
    tabs = st.tabs(["🌙 Fase bulan & stasiun" if LIMITED else "🔭 Aspek & fase", "℞ Retrograde"]
                   + [f"{SIGN_TAB_ICON[b]} {b} in Sign" for b in bodies])
    with tabs[0]:
        show_all = st.toggle("Tampilkan semua event (termasuk yang tidak lolos)", key="uv_all")
        view = main if show_all else main[main["passed"]]
        if view.empty:
            st.info("Tidak ada event yang lolos filter. Coba turunkan Minimal % swing.")
        else:
            event_table(_uv_event_frame(view, "Event"))
            st.caption("Sampel = kejadian event × ticker. Ticker = ticker Tag ini yang mengalami event; Ticker lolos = "
                       f"yang lolos sendiri (% swing > {astro_tested.MIN_PCT:g}%, ≥ {astro_tested.MIN_SAMPLES} sampel). "
                       "Lift = % swing dibanding peluang swing pada hari biasa.")
    with tabs[1]:
        rt = universe.retro_view(t["retro"][t["retro"]["Tag"] == tag]).sort_values("start", ascending=False)
        st.markdown("**Periode retrograde Mercury & Venus** · rata-rata semua ticker Tag ini; "
                    "perubahan = Open bar pertama → Close bar terakhir")
        if rt.empty:
            st.info("Tidak ada periode retrograde.")
        else:
            _uv_retro_metrics(rt)
            st.dataframe(idn_styler(pd.DataFrame({
                "Planet": rt["planet"], "Mulai (WIB)": [_dmy(x, True) for x in rt["start"]],
                "Selesai (WIB)": [_dmy(x, True) for x in rt["end"]], "Ticker": rt["tickers"],
                "Bar rata²": rt["avg_bars"], "Rata² perubahan": rt["avg_change"], "% Naik": rt["pct_up"],
                "% Turun": rt["pct_down"], "% Trend berubah": rt["pct_trend_changed"]}), UV_RETRO_FMT),
                hide_index=True, use_container_width=True)
            st.caption("% Naik / % Turun / % Trend berubah = porsi ticker Tag ini pada periode itu. " + TREND_NOTE)
    sg_all = universe.sign_view(t["sign"][t["sign"]["Tag"] == tag])
    for tab, body in zip(tabs[2:], bodies):
        with tab:
            sg = sg_all[sg_all["planet"] == body]
            sg = sg.assign(_o=sg["sign"].map(SIGNS.index)).sort_values("_o")
            st.markdown(f"**{body} in Sign** · semua periode {body} di tiap rasi, di semua ticker Tag ini")
            if sg.empty:
                st.info(f"Tidak ada periode {body} in Sign yang utuh di rentang data.")
                continue
            st.dataframe(idn_styler(_uv_sign_frame(sg, ev, "Rasi", thr), UV_SIGN_FMT),
                         hide_index=True, use_container_width=True)
            st.caption(f"Periode = tinggal di rasi × ticker. Ticker trend ≥60% = ticker yang trend-nya berubah di "
                       f"≥ {astro_tested.MIN_TREND_PCT:g}% periodenya (≥ {astro_tested.MIN_SAMPLES} periode). "
                       "Kolom *saat masuk* menilai momen masuk rasi: ada swing dalam ±1 hari? Lolos = memenuhi "
                       "Minimal % swing dan sampel minimal.")


def universe_event_report(t: dict) -> None:
    """Tab Event: one astro event and its effect on every Tag."""
    ev_all = t["event"]
    swing = ev_all[ev_all["kind"].isin(UV_SWING_KINDS)][["event", "kind"]].drop_duplicates()
    kind_order = {k: i for i, k in enumerate(["Fase bulan", "Stasiun", "Aspek"])}
    swing = swing.assign(_o=swing["kind"].map(kind_order)).sort_values(["_o", "event"])
    bodies = SIGN_BODIES   # every planet in Sign, for every role
    # "Fase bulan · Full Moon", "In Sign · Moon in Aries", "Retrograde · Mercury retrograde"
    options = ([f"{k} · {e}" for e, k in zip(swing["event"], swing["kind"])]
               + [f"In Sign · {b} in {x}" for b in bodies for x in SIGNS]
               + [f"Retrograde · {x} retrograde" for x in ("Mercury", "Venus")])
    pick = st.selectbox("Event", options, key="uv_event")
    if pick is None:
        return
    group, name = pick.split(" · ", 1)
    kind = "sign" if group == "In Sign" else "retro" if group == "Retrograde" else "swing"
    if kind == "sign":
        name = name.replace(" in ", "|", 1)
    elif kind == "retro":
        name = name.split()[0]
    order = lambda df: df.assign(_o=(df["Tag"] != universe.ALL_TAG)).sort_values(["_o"], kind="stable")
    if kind == "swing":
        v = universe.event_view(ev_all[(ev_all["event"] == name) & (ev_all["kind"] == group)], 60)
        v = order(v.sort_values("pct_swing", ascending=False))
        st.markdown(f"**{name}** · % swing dalam ±1 hari dari event, per Tag (semua ticker Tag digabung)")
        event_table(_uv_event_frame(v, "Tag").drop(columns=["Jenis", "Lolos"]), max_height=620)
        st.caption(f"{universe.ALL_TAG} = semua ticker, sebagai pembanding. Ticker lolos = ticker yang lolos sendiri "
                   f"(% swing > {astro_tested.MIN_PCT:g}%, ≥ {astro_tested.MIN_SAMPLES} sampel).")
    elif kind == "sign":
        body, sign = name.split("|")
        sg = universe.sign_view(t["sign"][(t["sign"]["planet"] == body) & (t["sign"]["sign"] == sign)])
        sg = order(sg.sort_values("pct_trend_changed", ascending=False))
        st.markdown(f"**{body} in {SIGN_SYMBOL[sign]} {sign}** · perubahan harga dan trend selama {body} di rasi ini, per Tag")
        st.dataframe(idn_styler(_uv_sign_frame(sg, universe.event_view(ev_all[ev_all["event"] == f"{body} enters {sign}"], 60), "Tag", 60).drop(columns=["Lolos"]), UV_SIGN_FMT),
                     hide_index=True, use_container_width=True, height=620)
        st.caption("Periode = tinggal di rasi × ticker. Kolom *saat masuk* = swing dalam ±1 hari dari momen masuk rasi.")
    else:
        rt = t["retro"][t["retro"]["planet"] == name]
        g = rt.groupby("Tag", sort=False).agg(periode=("start", "nunique"), tickers=("tickers", "max"),
                                             n=("tickers", "sum"), chg=("chg_sum", "sum"), up=("up", "sum"),
                                             down=("down", "sum"), tc=("trend_changed", "sum")).reset_index()
        g = g.assign(avg=g["chg"] / g["n"], pu=100 * g["up"] / g["n"], pdn=100 * g["down"] / g["n"],
                     ptc=100 * g["tc"] / g["n"])
        g = order(g.sort_values("avg", ascending=False))
        st.markdown(f"**{name} retrograde** · semua periode retrograde, per Tag; perubahan = Open bar pertama → "
                    "Close bar terakhir periode")
        st.dataframe(idn_styler(pd.DataFrame({
            "Tag": g["Tag"], "Periode": g["periode"], "Ticker": g["tickers"], "Periode × ticker": g["n"],
            "Rata² perubahan": g["avg"], "% Naik": g["pu"], "% Turun": g["pdn"], "% Trend berubah": g["ptc"]}),
            UV_RETRO_FMT), hide_index=True, use_container_width=True, height=620)


def show_universe() -> None:
    """The last Universe Backtest: a Tag's pooled report, and one event across the Tags.
    A User sees no planet aspects; every planet in Sign is shown to all roles."""
    path = astro_tested.PATH
    try:
        t, info = universe_data(path.stat().st_mtime if path.exists() else 0.0)
    except Exception as exc:   # open in Excel mid-save, ...
        st.error(f"`{path.name}` tidak bisa dibaca: {exc}")
        return
    if t["event"].empty:
        st.info("Universe Backtest belum pernah dijalankan oleh Administrator.")
        return
    if LIMITED:
        t = {**t, "event": t["event"][t["event"]["kind"] != KIND_ASPECT]}
    st.caption(f"Hasil terakhir: {info.get('Selesai (WIB)', '—')} WIB · {info.get('Ticker di-backtest', '—')} ticker · "
               f"{info.get('Tag', '—')} Tag. {info.get('Cara uji', '')}")
    t1, t2 = st.tabs(["🏷️ Tag", "✨ Event"])
    with t1:
        universe_tag_report(t)
    with t2:
        universe_event_report(t)


def _start_universe() -> None:
    if universe.start_universe(f"manual · {auth_user}"):
        log_activity("Universe Backtest", "mulai")


@st.fragment(run_every=3)
def universe_progress() -> None:
    prog = universe.progress()
    if prog.get("running"):
        total = max(prog.get("total", 0), 1)
        st.progress(prog.get("done", 0) / total,
                    text=f"Backtest {prog.get('done', 0)}/{total} · {prog.get('current', '')} "
                         f"(mulai {prog.get('started', '')} WIB)")
        st.session_state["uv_was_running"] = True
    elif st.session_state.pop("uv_was_running", False):
        st.rerun()   # finished: redraw the whole tab with the new result


def render_db_universe() -> None:
    """Administrator > Database > Universe Backtest: run it, then the result."""
    prog = universe.progress()
    b = st.columns([1.4, 4], vertical_alignment="center")
    b[0].button("🌐 Run Universe Backtest", key="uv_run", type="primary", width="stretch",
                disabled=bool(prog.get("running")), on_click=_start_universe)
    b[1].caption("Backtest astro semua file harga di Tag DB (±1 detik per ticker, berjalan di latar belakang; "
                 "halaman boleh ditinggal). Event lolos per ticker masuk sheet **Astro Tested Event**, hasil gabungan "
                 f"per Tag ke sheet **Universe Event / Sign / Retro** di `{astro_tested.PATH.name}`.")
    universe_progress()
    if prog.get("error") and not prog.get("running"):
        st.error(f"Universe Backtest gagal: {prog['error']}")
    elif (last := prog.get("last")) and not prog.get("running"):
        st.success(f"Selesai {last['finished']} WIB: **{last['tested']}** ticker di-backtest ({last['seconds']:.0f} dtk), "
                   f"**{idn(last['rows'], '{:,}')}** event lolos per ticker" + (f", **{last['tags']}** Tag." if "tags" in last else ".")
                   + (f" Dilewati {last['skipped']}." if last["skipped"] else "")
                   + (f" Gagal: {', '.join(last['failed_list'])}." if last["failed"] else ""))
    st.divider()
    show_universe()


def render_database() -> None:
    """Administrator view: price database in data/ (auto update, file list, downloader)."""
    if not is_admin(auth_user):
        st.error("Menu ini hanya untuk administrator.")
        return
    tabs = st.tabs(["🔄 Auto update", "🕒 Intraday", "📋 Daftar file", "🌐 Universe Backtest", "⬇️ Download OHLCV"])
    with tabs[0]:
        db_update_panel()
    with tabs[1]:
        render_db_intraday()
    with tabs[2]:
        render_db_files()
    with tabs[3]:
        render_db_universe()
    with tabs[4]:
        render_db_download()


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
    """Administrator view: the BEI holidays (db/ihsg_holidays.csv). See shared/market_holidays.py."""
    if not is_admin(auth_user):
        st.error("Menu ini hanya untuk administrator.")
        return
    st.caption("Khusus saham Indonesia dan IHSG. Tanggal di daftar ini tidak tampil di chart dan tidak ikut dihitung di "
               "backtest, Time Geometry, dan trend. Data harga asli tidak diubah: kalau tanggalnya dihapus dari daftar, "
               "bar-nya muncul lagi. Sabtu dan Minggu tidak perlu diisi.")
    saved = load_ihsg_holidays()
    if msg := st.session_state.pop("holidays_msg", None):
        st.success(msg)
        st.session_state.pop("holidays_text", None)      # saved: start with an empty box
    with st.form("holidays_add"):
        text = st.text_area("Tambah tanggal libur (DD-MM-YYYY)", key="holidays_text", height=180,
                            placeholder="Contoh:\n01-01-2027\n29-01-2027\n17-02-2027",
                            help="Satu tanggal per baris, atau dipisah koma / spasi. Bisa ditempel langsung dari daftar.")
        force = st.checkbox("Tetap simpan walaupun ada transaksi di tanggal itu", key="holidays_force")
        if st.form_submit_button("💾 Simpan", type="primary"):
            days, weekend, bad = parse_dates(text)
            traded = [] if force else _traded_days(days)
            new = [d for d in days if d not in saved]
            if bad:
                st.error(f"Belum disimpan. Tanggal ini tidak terbaca (format DD-MM-YYYY): {', '.join(bad[:20])}")
            elif traded:
                st.error("Belum disimpan. Di tanggal ini IHSG ada transaksinya, jadi kemungkinan salah ketik: "
                         f"**{', '.join(map(_dmy_full, traded[:20]))}**. Kalau memang benar, centang "
                         "**Tetap simpan** lalu simpan lagi.")
            elif not days and not weekend:
                st.warning("Belum ada tanggal yang diisi.")
            else:
                save_ihsg_holidays([*saved, *new])
                log_activity("Libur bursa", f"tambah {len(new)}: {', '.join(map(_dmy_full, new[:10]))}")
                st.session_state["holidays_msg"] = (
                    f"{len(new)} tanggal ditambahkan."
                    + (f" {len(days) - len(new)} sudah ada di daftar." if len(days) > len(new) else "")
                    + (f" {len(weekend)} dilewati karena Sabtu/Minggu: {', '.join(weekend[:10])}." if weekend else ""))
                st.rerun()
    if not saved:
        st.info("Daftar libur masih kosong.")
        return
    years = sorted({d[:4] for d in saved}, reverse=True)
    year = st.selectbox("Tahun", ["Semua", *years], index=1, key="holidays_year")
    shown = [d for d in saved if year in ("Semua", d[:4])]
    st.caption(f"{len(shown)} tanggal" + (f" dari {len(saved)} di semua tahun" if len(shown) < len(saved) else ""))
    names = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
    table = pd.DataFrame({"Hapus": False, "Tanggal": [_dmy_full(d) for d in shown],
                          "Hari": [names[pd.Timestamp(d).day_of_week] for d in shown]})
    edited = st.data_editor(table, hide_index=True, width="stretch", disabled=["Tanggal", "Hari"],
                            key=f"holidays_ed_{year}_{holidays_version()}")
    gone = [d for d, x in zip(shown, edited["Hapus"]) if x]
    if st.button(f"🗑️ Hapus {len(gone)} tanggal dari daftar" if gone else "🗑️ Hapus yang dicentang",
                 disabled=not gone, key="holidays_del"):
        save_ihsg_holidays([d for d in load_ihsg_holidays() if d not in gone])
        log_activity("Libur bursa", f"hapus {len(gone)}: {', '.join(map(_dmy_full, gone[:10]))}")
        st.session_state["holidays_msg"] = f"{len(gone)} tanggal dihapus dari daftar."
        st.rerun()


# ---------------------------------------------------------------- navigation
# Two rows above the chart: the groups, then the pages of the open group. The view keys are fixed (access rules, the
# bridge and old links use them); the names are what the user reads.
NAV_TIME_GEOMETRY, NAV_ASTRONOMY = TOOLS[0][0], TOOLS[1][0]
TG_VIEWS = [("Vibrational Dates", "tg"), ("Weight Backtest", "tg_backtest")]
NAV_GROUPS = [
    (NAV_TIME_GEOMETRY, TG_VIEWS),
    (NAV_ASTRONOMY, [(label, view) for label, view, _, _ in ASTRO_VIEWS if view_allowed(view)]),
    ("More", [("Gann", "gann"), ("BaZi", "bazi")]),      # not built yet
]
COMING_SOON = {"gann", "bazi"}
if is_admin(auth_user):
    NAV_GROUPS.append(("Administrator", [("User Log", "userlog"), ("Accounts", "accounts"),
                                         ("Database", "database"), ("Holidays", "holidays")]))
CHARTLESS_VIEWS = ADMIN_VIEWS | COMING_SOON      # pages that are not about the loaded ticker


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
             .replace("{text}", "Program sedang berjalan, mohon tunggu…"))


def prepare_new_data(tagged: pd.DataFrame, name: str, market: str) -> None:
    """New chart data: drop the old backtest results, run the default Astronomy backtest (at the
    data's timeframe), then the Time Geometry backtest, whose setting
    goes to the Calculator."""
    for key in ("backtest", "tg_backtest", "tg_weights", "tg_weights_notice"):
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
    st.session_state["tg_weights_notice"] = True


def show_timeframe(base: pd.DataFrame, name: str, market: str, tf: str) -> bool:
    """Make `tf` (see active_tf) the timeframe of the loaded data `base`: chart, backtests and Calculator all
    read st.session_state["df"]. False, with the reason in "tf_note", when its candles cannot be had; the data
    shown before then stays."""
    note = ""
    if tf in INTRADAY:
        symbol = tv_symbol(name)
        try:
            if not symbol:
                raise RuntimeError("file ini tidak punya simbol TradingView di Tag DB")
            got = load_intraday(symbol, tf)
        except Exception as exc:
            st.session_state["tf_note"] = f"❌ Timeframe {INTRADAY[tf]} tidak bisa dibuka: {exc}."
            return False
        df = tag_bars(got.df)
        if has_bei_holidays(name, market):
            df = trading_bars(df)
        note = (f"🕒 {INTRADAY[tf]} dari TradingView **{got.symbol}**"
                + (" (harga spot/CFD, bisa sedikit berbeda dari chart harian yang memakai futures)" if got.alternative else "")
                + f" · {idn(len(df), '{:,}')} candle, {_dmy(df['Date'].iloc[0], True)} – {_dmy(df['Date'].iloc[-1], True)} WIB"
                + (" · data BEI tertunda ±10 menit" if symbol.startswith("IDX:") else "")
                + (f" · ⚠️ belum diperbarui, memakai data tersimpan ({got.stale})" if got.stale else "")
                + ". Klik lagi tombol timeframe untuk memperbarui.")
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
    import re
    message = text.split("|")[0].strip()
    if message == "PX":
        st.session_state["show_prices"] = not st.session_state.get("show_prices")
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
            loader = show_loader(f"Memuat {name} {INTRADAY.get(m[1], '')}…")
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

st.markdown(workspace.WORK_CSS + table.TABLE_CSS, unsafe_allow_html=True)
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
    """Vibrational Dates: the Time Geometry page with the chart's swings filled in."""
    weights = st.session_state.get("tg_weights")
    if weights and st.session_state.pop("tg_weights_notice", False):
        unit = weights.get("unit", "hari")
        if weights.get("tolOn") is None:
            what = f"bobot var F dan faktor silang (±1 {unit} tidak diubah)"
        else:
            tol = tol_label(weights.get("tolW") or 0) if weights.get("tolOn") else "OFF"
            what = f"bobot var F, faktor silang, dan ±1 {unit}: {tol}"
        st.success(f"Setting dari backtest **{weights['label']}** sudah diterapkan ke Vibrational Dates: {what}. "
                   "Var F atau faktor silang dengan "
                   "bobot 0 dimatikan. Semuanya masih bisa diubah manual di bagian Pengaturan skor.")
    html = time_geometry_html()
    if "df" in st.session_state:
        df = st.session_state["df"]
        market = st.session_state["market"]
        payload = time_geometry_payload(df, st.session_state["name"], market, TG_LAST_N)
        future = (f"candle ke depan mengikuti pola {CANDLE_PATTERN_DAYS} hari bursa terakhir di data"
                  + (", dan libur BEI dari database dilewati." if market == "ihsg" else ", tanpa libur bursa."))
        st.caption(f"{TG_LAST_N} swing high dan {TG_LAST_N} swing low terakhir dari **{st.session_state['name']}** "
                   f"sudah diisi ke Vibrational Dates (pasar {MARKETS[market]}, timeframe {payload['tf']}), dari "
                   "indikator swing yang sedang aktif di chart (Swing atau Denoised Swing). Isinya ditimpa "
                   "ulang setiap kali data di-load atau indikator swing diubah. Jarak dihitung per candle data "
                   "ini; " + future + (" Format waktu: DD-MM-YY HH:mm." if payload["intraday"] else ""))
    components.html(html, height=TOOL_HEIGHT, scrolling=True)


def render_astronomy(view: str) -> None:
    _, _, height, css = next(v for v in ASTRO_VIEWS if v[1] == view)
    html = ASTRONOMY_PAGE.read_text(encoding="utf-8")
    with loading("Memuat halaman…", delay=0.6):
        view_html = astronomy_view(html, view, css)
    components.html(view_html, height=height, scrolling=True)


def render_page(view: str) -> None:
    """The panels of the open page."""
    if not view_allowed(view):   # reached without the menu (edited state, old link, role just changed)
        log_activity("Akses ditolak", view)
        st.session_state["nav_sel"] = "tg"
        with workspace.under():
            st.error("⛔ Anda tidak punya akses ke halaman ini.")
        return
    if view in COMING_SOON:
        with workspace.under():
            st.markdown(workspace.night(sky.full_sky(), f"{nav_view_label} is coming soon", "This tool is still being built."),
                        unsafe_allow_html=True)
        return
    if st.session_state.get("show_prices") and show_chart and "df" in st.session_state:
        with workspace.under():
            price_table(st.session_state["df"])
        return
    with workspace.under():      # pages that still use one panel
        match view:
            case "userlog": render_user_log()
            case "accounts": render_manage_account()
            case "database": render_database()
            case "holidays": render_holidays()
            case "tg": render_dates()
            case "tg_backtest": render_tg_backtest()
            case "backtest": render_backtest()
            case "combo": render_combo()
            case "universe":
                st.markdown("#### Universe Backtest · ticker dan Tag yang dipengaruhi event astro")
                show_universe()
            case _: render_astronomy(view)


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
