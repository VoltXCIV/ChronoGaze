"""ChronoGaze chart viewer.

Run:  streamlit run app.py

Sidebar "Load Data" menu picks a CSV (from the data/ folder or an upload)
and shows it as an interactive candlestick chart drawn with TradingView's
open-source Lightweight Charts library.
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
from shared.backtest import (DB_PATH as BACKTEST_DB, KIND_ASPECT, NEXT_MIN_PCT, SIGN_BODIES, SIGNS, TZ_MT5, WIB_OFFSET,
                             bar_timeframe, next_occurrences, run_backtest, save_run, timeframe_label,
                             times_to_wib)
from shared.csv_loader import load_ohlc_csv
from shared.ephemeris import DB_PATH as EPHEMERIS_DB, load_ephemeris
from shared.candle_calendar import (PATTERN_DAYS as CANDLE_PATTERN_DAYS, future_candles, future_count, is_intraday,
                                    timeline as candle_timeline)
from shared.market_holidays import load_ihsg_holidays, trades_on_weekends
from shared.numfmt import idn, idn_styler
from shared.moon_phases import EMOJI, load_moon_db, load_sign_sectors, nearest_bar_dates
from shared.tag_db import load_idx_tags, load_moon_sign_tags, load_planet_sign_tags
from shared.tg_backtest import RATIOS as TG_RATIOS, TOP_N as TG_TOP_N, run_tg_backtest
from shared.sky_atlas import atlas_payload, now_wib as atlas_now
from shared.sun_signs import SYMBOLS as SUN_SYMBOLS, TAG_DB_PATH, load_sun_ingress_db, load_sun_sign_tags, sun_sign_segments
from shared.price_store import download_full_history
from shared.price_update import update_price_file
from shared.db_update import SCHEDULE as DB_SCHEDULE, next_slot, progress as db_progress, read_status as db_status,     run_trends, start_scheduler, update_database
from shared.tag_db import load_db_files
from shared.trend_update import (RETRY_MINUTES as TREND_RETRY, SCHEDULE as TREND_SCHEDULE,
                                 progress as trend_progress, read_trends as read_tag_trends,
                                 update_trends as trend_update_run)
from shared.version import version_label
from shared.swing_detector import (TAG_SWING_HIGH, TAG_SWING_LOW, denoised_swings, mother_candle_mask,
                                   swing_moves, tag_bars)

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / "cache"
# Supporting tools, each a self-contained HTML page shown in its own tab.
TOOLS = [
    ("Time Geometry", ROOT / "modules" / "time_geometry" / "index.html"),
    ("Astronomi", ROOT / "modules" / "astronomy" / "index.html"),
]
TOOL_HEIGHT = 1100
TABLE_MAX_ROWS = 20_000      # rows of the data table under the chart (Styler limit)
TIME_GEOMETRY_PAGE = TOOLS[0][1]
ASTRONOMY_PAGE = TOOLS[1][1]
# Small scripts added to the Astronomy page (the page file itself is unchanged).
TG_PATCH_LAYOUT = (TIME_GEOMETRY_PAGE.parent / "patch_layout.js").read_text(encoding="utf-8")
ASTRO_PATCH_DATES = (ASTRONOMY_PAGE.parent / "patch_dates.js").read_text(encoding="utf-8")
ASTRO_PATCH_MOON_SECTORS = (ASTRONOMY_PAGE.parent / "patch_moon_sectors.js").read_text(encoding="utf-8")
ASTRO_PATCH_RETROGRADE = (ASTRONOMY_PAGE.parent / "patch_retrograde.js").read_text(encoding="utf-8")
ASTRO_PATCH_ASPECT_CALENDAR = (ASTRONOMY_PAGE.parent / "patch_aspect_calendar.js").read_text(encoding="utf-8")
ASTRO_PATCH_CALENDAR_LAYOUT = (ASTRONOMY_PAGE.parent / "patch_calendar_layout.js").read_text(encoding="utf-8")
ASTRO_PATCH_SEEKER_LAYOUT = (ASTRONOMY_PAGE.parent / "patch_seeker_layout.js").read_text(encoding="utf-8")
ASTRO_PATCH_I18N = (ASTRONOMY_PAGE.parent / "patch_i18n.js").read_text(encoding="utf-8")

# The ChronoGaze look inside the tool pages (they are iframes, so THEME_CSS can't reach them).
# Added after each page's own styles; ":root:root:root" outranks the pages' light/dark variable
# blocks. Gold marks actions, red swing high / price down, blue swing low.
_TOOL_FONTS = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700'
               '&family=Space+Grotesk:wght@500;600;700&family=JetBrains+Mono:wght@400;600&display=swap">')
TG_THEME = _TOOL_FONTS + """<style>
:root:root:root { color-scheme:dark;
  --bg:#0f1115; --panel:#171a21; --panel2:#1e222b; --line:#2a2f3a; --ink:#e9ecf1; --muted:#a3acba; --hover:#1e222b;
  --red:#ef5350; --red-ink:#f28b89; --red-soft:#3a1d1f; --yel:#e8b931; --yel-ink:#f5d36b; --yel-soft:#2a2410;
  --focus:#e8b931; --on-red:#ffffff; --on-yel:#1a1406; --tip-bg:#e9ecf1; --tip-ink:#0f1115; --low:#5b9cf5; --low-ink:#8fbaf8; }
body { font-family:Inter,system-ui,sans-serif; }
h1 { font-family:'Space Grotesk',Inter,sans-serif; }
.mono, textarea, .chip, .wgrid label, .wgrid input, .swing-row input[type=text], tr.detail td {
  font-family:'JetBrains Mono',ui-monospace,monospace; }
/* actions: gold */
.segbtn[aria-checked="true"], .switch:checked, .picker .d.sel { background:var(--yel); border-color:var(--yel); color:var(--on-yel); }
.info:hover, .info[aria-expanded="true"] { border-color:var(--yel); color:var(--yel-ink); background:var(--yel-soft); }
.tabs button[aria-selected="true"] { background:var(--yel-soft); color:var(--yel-ink); }
.swing-row .chk input { accent-color:var(--yel); }
tr.nowline .nl { color:var(--yel-ink); }
tr.nowline .nl::before, tr.nowline .nl::after { background:var(--yel); }
.switch, .segbtn, button { transition:background-color .15s ease, border-color .15s ease, color .15s ease; }
/* swing high: gold, swing low: blue (red stays for price going down only) */
.series.high { border-top-color:var(--yel); }
.series.high h2, .series.high .detail .cx { color:var(--yel-ink); }
.series.high .intervals .chip { border-color:var(--yel); }
.series.high .bar { background:var(--yel); }
.series.high .rank { background:var(--yel-soft); color:var(--yel-ink); }
.series.low { border-top-color:var(--low); }
.series.low h2 { color:var(--low-ink); }
.series.low .intervals .chip { border-color:var(--low); }
.series.low .bar { background:var(--low); }
.series.low .rank { background:#16243a; color:var(--low-ink); }

.series.low .detail .cx { color:var(--low-ink); }
.bar { transform-origin:left; animation:cg-grow .4s ease-out both; }
@keyframes cg-grow { from { transform:scaleX(0); } }
@media (prefers-reduced-motion: reduce) { .bar { animation:none; } .switch, .segbtn, button { transition:none; } }
</style>"""
ASTRO_THEME = _TOOL_FONTS + """<style>
:root:root:root { color-scheme:dark;
  --bg:#0f1115; --surface:#171a21; --surface2:#1e222b; --line:#2a2f3a; --ink:#e9ecf1; --muted:#a3acba;
  --accent:#e8b931; --accent-soft:#2a2410; --good:#26a69a; --retro:#ef5350; --asp-hard:#ef5350; --asp-soft:#5b9cf5;
  --sky:#0b0d11; --wheel:#13161c; --below:#13161c;
  --serif:'Space Grotesk',Inter,sans-serif; --sans:Inter,system-ui,sans-serif; --mono:'JetBrains Mono',ui-monospace,monospace; }
h1, h2 { font-weight:600; letter-spacing:-.01em; }
button.primary { color:#1a1406; font-weight:600; }
button.primary:hover { background:#f5d36b; border-color:#f5d36b; }
button { transition:background-color .15s ease, border-color .15s ease; }
@media (prefers-reduced-motion: reduce) { button { transition:none; } }
</style>"""


SKY_ATLAS_PAGE = ROOT / "modules" / "sky_atlas" / "index.html"


@st.cache_data(show_spinner=False)
def sky_atlas_data(minute: str) -> dict:
    """atlas_payload() for one minute (WIB), so reruns within the minute reuse it."""
    return atlas_payload(minute)


def render_sky_atlas() -> None:
    """Astronomi › Rasi & planet: the zodiac wheel with today's planets, sign and planet details."""
    if not SKY_ATLAS_PAGE.exists():
        st.error(f"File tidak ditemukan: `{SKY_ATLAS_PAGE}`")
        return
    payload = sky_atlas_data(f"{atlas_now():%Y-%m-%d %H:%M}")
    html = inject_before_first_script(SKY_ATLAS_PAGE.read_text(encoding="utf-8"), payload, "CHRONOGAZE_ATLAS")
    components.html(html, height=1400)   # the page then sizes its frame to its content


def with_theme(html: str, theme: str) -> str:
    """`theme` (fonts and a <style>) placed after the page's own styles."""
    i = html.rfind("</body>")
    return html[:i] + theme + html[i:] if i >= 0 else html + theme


# Seeker: call the two pickers "Planet A" / "Planet B" instead of "Point A" / "Point B".
SEEKER_LABELS_JS = ("<script>[['skA','Planet A'],['skB','Planet B']].forEach(([id,t])=>{"
                    "const l=document.querySelector('label[for='+id+']');if(l)l.textContent=t;});</script>")

# The Astronomy page is shown once per sub-tab, each time trimmed by CSS to one job.
# The calculations still run in full; only what is displayed changes.
_ASTRO_COMMON_CSS = """
[hidden] { display:none !important; }
.page > header h1 { display:none !important; }   /* the app shows the page title */  /* the artifact wrapper used to supply this */
.side, footer { display:none !important; }
.shell { grid-template-columns:1fr !important; }
"""
ASTRO_VIEWS = [
    ("Kalender", "calendar", 1100, _ASTRO_COMMON_CSS + """
#page-calculator, #page-seeker { display:none !important; }
"""),
    ("Pencari aspek", "seeker", 900, _ASTRO_COMMON_CSS),
    ("Retrograde", "retrograde", 900, _ASTRO_COMMON_CSS + """
#page-calculator, #page-seeker { display:none !important; }
"""),
    ("Backtest", "backtest", 0, ""),   # native Streamlit, see render_backtest() (Hari or Candle)
    ("Universe", "universe", 0, ""),   # native: the administrator's last Universe Backtest
    ("Rasi & planet", "atlas", 0, ""),   # its own page, see render_sky_atlas()
    ("Fase bulan", "calculator", 1100, _ASTRO_COMMON_CSS + """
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
.sg-hi{color:#f5d36b;font-weight:600}.sg-lo{color:#8fbaf8;font-weight:600}.sg-future{color:#6b7380}
.sg-none{color:var(--muted)}td.sg-col{font-family:var(--sans);white-space:nowrap}
</style>
<script>
(function(){
const SG = __SWINGS__;
const MNAME = ['Jan','Feb','Mar','Apr','Mei','Jun','Jul','Agu','Sep','Okt','Nov','Des'];
// English month names too: rows may be read before patch_i18n.js translates them
const MON = Object.assign({May:4,Aug:7,Oct:9,Dec:11}, ...MNAME.map((m,i)=>({[m]:i})));
const tbl = document.getElementById('seekResults');
const iso = (y,m,d) => new Date(Date.UTC(y,m,d)).toISOString().slice(0,10);
const num = (x,dg) => x.toLocaleString('id-ID',{maximumFractionDigits:dg});
const short = s => { const p=s.split('-'); return +p[2]+' '+MNAME[+p[1]-1]; };
function describe(e){
  const hi = e.type==='SH';
  const head = `<span class="${hi?'sg-hi':'sg-lo'}">Swing ${hi?'high':'low'}</span> · ${short(e.date)}`;
  if(e.next_price==null) return head+` · <span class="sg-none">swing ${hi?'low':'high'} berikutnya belum terbentuk</span>`;
  const sign = e.change>=0?'+':'−';
  return head+` <b>${sign}${num(Math.abs(e.pct),2)}%</b> (${sign}${num(Math.abs(e.change),2)}) · ${e.bars} bar`;
}
function cellFor(y,m,d){
  if(!SG) return '<span class="sg-none">Belum ada data</span>';
  const lo = iso(y,m,d-1), hi = iso(y,m,d+1);
  const hits = SG.moves.filter(e => e.date>=lo && e.date<=hi);
  if(hits.length) return hits.map(describe).join('<br>');
  if(lo>SG.known_until) return '<span class="sg-future">Di masa depan</span>';
  const covered = lo>=SG.first && hi<=SG.known_until;
  return `<span class="sg-none">${covered?'Tidak ada swing':'Belum ada data'}</span>`;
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
    """Swing moves of the loaded data, or None when nothing is loaded."""
    if "df" not in st.session_state:
        return None
    df = st.session_state["df"]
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
    extra = ASTRO_THEME + f"<script>{ASTRO_PATCH_DATES}</script>"
    if page == "seeker":
        data = json.dumps(seeker_swing_payload()).replace("</", "<\\/")
        extra += (SEEKER_SWING_JS.replace("__SWINGS__", data) + SEEKER_LABELS_JS
                  + f"<script>{ASTRO_PATCH_SEEKER_LAYOUT}</script>")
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
        active = json.dumps(st.session_state.get("name", "")).replace("</", "<\\/")
        extra += f"window.CHRONOGAZE_PLANET_SIGNS={rules};window.CHRONOGAZE_IDX={stocks};window.CHRONOGAZE_TRENDS={trends};{ASTRO_PATCH_ASPECT_CALENDAR}</script>"
        extra += f"<script>window.CHRONOGAZE_ACTIVE={active};{ASTRO_PATCH_CALENDAR_LAYOUT}</script>"
    elif not LIMITED:   # a User's Calculator has no Moon in Sign / favoured sectors box
        sectors = json.dumps(moon_sign_tags(tag_db_mtime())).replace("</", "<\\/")
        extra += f"<script>window.CHRONOGAZE_SECTORS={sectors};{ASTRO_PATCH_MOON_SECTORS}</script>"
    i18n = f"<script>{ASTRO_PATCH_I18N}</script>"   # last, so it sees what the other patches drew
    if page in ("retrograde", "calendar"):   # own page, built by the patch; nothing to switch to
        return html.replace("<style>", f"<style>{css}</style>\n<style>", 1) + extra + i18n
    open_page = (f"<script>document.querySelector('.navbtn[data-page=\"{page}\"]').click();"
                 + ("document.getElementById('skGo').click();" if page == "seeker" else "")
                 + "window.scrollTo(0,0);</script>")
    return html.replace("<style>", f"<style>{css}</style>\n<style>", 1) + extra + open_page + i18n
# Number of most recent swing highs (and, separately, swing lows) sent to Time Geometry.
TG_LAST_N = 10
# Time Geometry has two calendars: IHSG skips BEI holidays, Global does not.
MARKETS = {"ihsg": "IHSG", "global": "Global"}


# Denoised Swing: the user picks how many candles are merged into one, 1..DENOISE_MAX.
# Every choice is computed up front so the chart can switch without a rerun.
DENOISE_MAX = 30


def swing_sets(df: pd.DataFrame) -> dict[int, list[tuple[int, str]]]:
    """Denoised swings for every period; period 1 is the regular Swing indicator."""
    high = df["High"].to_numpy(dtype=float)
    low = df["Low"].to_numpy(dtype=float)
    return {p: denoised_swings(high, low, p) for p in range(1, DENOISE_MAX + 1)}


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
    tl = candle_timeline(df["Date"], used, load_ihsg_holidays() if market == "ihsg" else ())
    return {"name": f"{name} · chart", "market": market, "weekend": trades_on_weekends(df["Date"]),
            "intraday": tl["intraday"], "tf": tl["tf"], "tl": tl, **sets["1"], "sets": sets}


def inject_before_first_script(html: str, payload: dict, name: str = "CHRONOGAZE_SWINGS") -> str:
    """Define window.<name> before the page's own script runs."""
    data = json.dumps(payload).replace("</", "<\\/")
    return html.replace("<script>", f"<script>window.{name}={data};</script>\n<script>", 1)
LWC_URL = "https://unpkg.com/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js"
CHART_HEIGHT = 580          # the chart and indicator panel; the price strip and key add CHART_CHROME
CHART_CHROME = 100
MINI_CHART_HEIGHT = 170     # the small chart on the Kalkulator
CHART_PAGE = ROOT / "modules" / "chart" / "chart.html"

st.set_page_config(page_title="ChronoGaze Chart", layout="wide")

# Colours and fonts come from .streamlit/config.toml; this adds what the theme can't say.
# Gold is the brand and action colour, so primary buttons get dark text on it (white on gold
# fails contrast). .cg-view fades the chosen tool in: its container is keyed by the view, so
# the animation runs when the menu choice changes, not on every rerun inside the same view.
THEME_CSS = """<style>
button[kind="primary"], button[kind="primaryFormSubmit"] { color:#1a1406 !important; font-weight:600; }
button[kind="primary"]:hover, button[kind="primaryFormSubmit"]:hover { background:#f5d36b !important;
  border-color:#f5d36b !important; color:#1a1406 !important; }
button { transition:background-color .15s ease, border-color .15s ease, color .15s ease; }
[data-testid="stCaptionContainer"] { color:#a3acba; }
@keyframes cg-view { from { opacity:0; transform:translateY(8px); } to { opacity:1; transform:none; } }
[class*="st-key-cg_view_"] { animation:cg-view .18s ease-out both; }
@keyframes cg-bar { to { background-position:28px 0; } }
.cg-progress { width:min(360px, 80vw); height:10px; border-radius:6px; background:rgba(255,255,255,.14); overflow:hidden; }
.cg-progress i { display:block; height:100%; border-radius:6px; transition:width .35s ease;
  background:repeating-linear-gradient(-45deg, #e8b931 0 8px, #f5d36b 8px 14px); background-size:28px 100%;
  animation:cg-bar .8s linear infinite; }
.cg-progress-step { color:#e9ecf1; font:13px 'JetBrains Mono', monospace; opacity:.85; }
@media (prefers-reduced-motion: reduce) {
  [class*="st-key-cg_view_"], .cg-progress i { animation:none; } button, .cg-progress i { transition:none; } }
</style>"""
st.markdown(THEME_CSS, unsafe_allow_html=True)


@st.cache_resource
def db_scheduler():
    """Database auto update (12:10 and 16:10 WIB), one background thread per server process."""
    return start_scheduler()


db_scheduler()
auth_user = require_login()   # stops here with the login page until signed in
# Role "User": fewer features. Read on every run, so a role change applies at the next click.
LIMITED = role_of(auth_user) == ROLE_USER
USER_HIDDEN_VIEWS = {"calendar"}                         # not in a User's menu, and refused if reached anyway
ADMIN_VIEWS = {"userlog", "accounts", "database"}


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
            "color": "rgba(38,166,154,0.5)" if c >= o else "rgba(239,83,80,0.5)",
        })

    return candles, volumes


# How far past today (or past the last bar, if later) the chart extends so
# upcoming new/full moons are visible.
MOON_FUTURE_DAYS = 90


def is_daily(df: pd.DataFrame) -> bool:
    return bool((df["Date"].dt.normalize() == df["Date"]).all())


def future_bar_dates(df: pd.DataFrame) -> list[str]:
    """Empty bars after daily data, so future moons and signs have somewhere to sit.

    Data with weekend bars (crypto) gets weekend bars in the future too.
    """
    last = df["Date"].iloc[-1]
    end = max(pd.Timestamp.today().normalize(), last) + pd.Timedelta(days=MOON_FUTURE_DAYS)
    has_weekends = (df["Date"].dt.dayofweek >= 5).any()
    future = pd.date_range(last + pd.Timedelta(days=1), end, freq="D" if has_weekends else "B")
    return future.strftime("%Y-%m-%d").tolist()


@st.cache_data
def sun_ingress_db() -> pd.DataFrame:
    return load_sun_ingress_db()


@st.cache_data
def sun_sign_tags(mtime: float) -> dict:
    """Tags per sign from Tag DB.xlsx; `mtime` makes an edited file reload."""
    return load_sun_sign_tags(TAG_DB_PATH)


def sun_sign_records(df: pd.DataFrame) -> tuple[list[dict], dict]:
    """Sun in Sign segments over the chart's bars (incl. empty future bars) + info per sign.

    Segment "from"/"to" are bar indexes on the chart's time axis. A daily bar
    belongs to the sign the Sun is in at 12:00 WIB that day.
    """
    if is_daily(df):
        dates = df["Date"].tolist() + [pd.Timestamp(d) for d in future_bar_dates(df)]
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


def moon_records(df: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    """Moon series points (incl. empty future bars) and their emoji markers.

    Each new/full moon is drawn on its own date, or on the nearest bar that
    exists: a trading day for past dates, an empty future bar after the data.
    Daily data only.
    """
    if not is_daily(df):
        return [], []
    bar_dates = df["Date"].dt.strftime("%Y-%m-%d").tolist()
    future_dates = future_bar_dates(df)

    db = moon_db()
    db = db[(db["Date"] >= bar_dates[0]) & (db["Date"] <= future_dates[-1] if future_dates else True)]
    snapped = nearest_bar_dates(db["Date"].tolist(), bar_dates + future_dates)

    moon_at = {}
    for (_, row), at in zip(db.iterrows(), snapped):
        if at is not None:
            moon_at[at] = row
    series = [{"time": d, "value": 0} for d in bar_dates if d in moon_at]
    series += [{"time": d, "value": 0} if d in moon_at else {"time": d} for d in future_dates]
    markers = [{"time": d, "position": "inBar", "color": "#d1d4dc", "shape": "circle", "size": 0,
                "text": EMOJI[moon_at[d]["Phase"]],
                "id": f"{moon_at[d]['Phase']}|{moon_at[d]['Local']}"}
               for d in sorted(moon_at)]
    return series, markers


def bt_next_min() -> float:
    """Swing % an event needs to be marked / listed with its next date. Set by the
    input under the chart's "Event Backtest" indicator (sent through the bridge)."""
    return float(st.session_state.get("bt_next_min", NEXT_MIN_PCT))


def backtest_next_marks(name: str) -> list[dict]:
    """Next dates of every event of this data's last backtest (enough samples), for the
    chart, which keeps those at or above its own % input:
    [{"date": "YYYY-MM-DD", "time": "HH:MM", "event": ..., "pct": 94.7}, ...]."""
    bt = st.session_state.get("backtest")
    if not bt or bt["name"] != name or bt.get("next") is None:
        return []
    return [{"date": r.date.strftime("%Y-%m-%d"), "time": r.time.strftime("%H:%M"),
             "event": r.event, "pct": round(float(r.pct_swing), 1)} for r in visible_events(bt["next"]).itertuples()]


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


def render_chart(df: pd.DataFrame, title: str, compact: bool = False) -> None:
    """The chart. compact: the small Kalkulator preview (no toolbars or indicator panel, last
    ~90 bars, swings and Top 5 Time Geometry lines; see chart.html)."""
    candles, volumes = to_chart_records(df)
    # Swing indicators: bar indexes per period (1 = regular Swing), drawn by the page.
    sets = swing_sets(df)
    swings = {str(p): [[i, k] for i, k in pts] for p, pts in sets.items()}
    mother = mother_candle_mask(df["High"].to_numpy(dtype=float), df["Low"].to_numpy(dtype=float))
    moon_series, moon_markers = moon_records(df)
    if not is_daily(df):
        # Intraday: no moon row, but empty future candles that follow the data's own
        # pattern, as far as Time Geometry projects, so its Top 5 lines can be drawn.
        used = [i for pts in sets.values() for tag in (TAG_SWING_HIGH, TAG_SWING_LOW)
                for i in [j for j, k in pts if k == tag][-TG_LAST_N:]]
        holidays = load_ihsg_holidays() if st.session_state.get("market") == "ihsg" else ()
        future = future_candles(df["Date"], future_count(len(df), used), holidays)
        moon_series = [{"time": int(t)} for t in future.values.astype("datetime64[s]").astype("int64")]
    sun_segs, sun_info = sun_sign_records(df)
    payload = json.dumps(
        {"candles": candles, "volumes": volumes, "title": title,
         "swings": swings, "mother": mother.nonzero()[0].tolist(), "denoiseMax": DENOISE_MAX,
         "moonSeries": moon_series, "moonMarkers": moon_markers,
         "sunSegs": sun_segs, "sunInfo": sun_info, "btNext": backtest_next_marks(title), "btNextMin": bt_next_min(),
         "compact": compact}
    ).replace("</", "<\\/")
    html = (CHART_PAGE.read_text(encoding="utf-8")
            .replace("__PAYLOAD__", payload)
            .replace("__HEIGHT__", str(MINI_CHART_HEIGHT if compact else CHART_HEIGHT))
            .replace("__LWC_URL__", LWC_URL))
    components.html(html, height=MINI_CHART_HEIGHT + 4 if compact else CHART_HEIGHT + CHART_CHROME)



# ---------------------------------------------------------------- backtest
TREND_LABEL = {"": "Tanpa trend"}


@st.cache_resource
def ephemeris() -> dict:
    return load_ephemeris()


def _dmy(x, time: bool = False) -> str:
    if x is None or x is pd.NaT or (isinstance(x, float) and pd.isna(x)):
        return "—"
    return pd.Timestamp(x).strftime("%d/%m/%y %H:%M" if time else "%d/%m/%y")


# Data time zones a per-candle backtest can shift to WIB (event times are WIB).
TZ_CHOICES = [TZ_MT5] + list(range(-12, 15))


def _tz_label(h) -> str:
    if h == TZ_MT5:
        return "Server MT5 · UTC+2/+3 (ikut DST New York)"
    return "UTC+7 · WIB" if h == WIB_OFFSET else f"UTC{h:+d}"


def _default_tz(name: str):
    """MetaTrader export names look like XAUUSD_M5_202507100855_202612080310: server time."""
    import re
    return TZ_MT5 if re.search(r"_(M|H|D|W|MN)\d+_\d{12}_\d{12}", name, re.I) else WIB_OFFSET


BT_UNITS = ("Hari", "Candle")


# Backtest form defaults, also used by the backtest that runs by itself when a chart is loaded.
BT_DEFAULTS = {"window": 1, "threshold": 60, "min_samples": 10, "period": 1}


def astro_backtest(df: pd.DataFrame, name: str, market: str, beta: bool, start, end, window: int,
                   threshold: float, min_samples: int, period: int, tz: float, on_progress=None) -> dict:
    """Run and save one Astronomy backtest; returns the session-state entry of Backtest (Beta)."""
    tf = bar_timeframe(df["Date"]) if beta else None
    # swings come from the whole data set, so Denoised blocks line up with the chart's
    data = swings_tagged(df, period)
    if tz != WIB_OFFSET:   # candle times to WIB, like the event times
        data = data.assign(Date=times_to_wib(data["Date"], tz))
    result = run_backtest(data, start, end, window, threshold, min_samples, eph=ephemeris(), tf=tf,
                          on_progress=on_progress)
    result["meta"]["denoise"] = period
    result["meta"]["tz"] = tz
    result["meta"]["beta"] = beta
    run_id = save_run(result, f"{name} [Beta]" if beta else name, market)
    return {"name": name, "result": result, "run_id": run_id,
            "next": strong_event_dates(result["summary"], min_samples)}


def auto_astro_backtest(df: pd.DataFrame, name: str, market: str) -> None:
    """New chart data: the default Astronomy backtest, Backtest for daily data and Backtest Beta
    for intraday data, so its report (and the chart's next-event marks) are ready at once."""
    beta = not is_daily(df)
    first, last = df["Date"].iloc[0].date(), df["Date"].iloc[-1].date()
    tz = _default_tz(name) if beta and bar_timeframe(df["Date"]) < pd.Timedelta(days=1) else WIB_OFFSET
    try:
        st.session_state["backtest_beta" if beta else "backtest"] = astro_backtest(
            df, name, market, beta, first, last, BT_DEFAULTS["window"], BT_DEFAULTS["threshold"],
            BT_DEFAULTS["min_samples"], BT_DEFAULTS["period"], tz)
    except Exception:   # too little data, ...: the user can still run it by hand
        pass


BT_CSS = """<style>
.st-key-cg_bt_form, .st-key-cg_bt_res { background:#171a21; border:1px solid #2a2f3a; border-radius:16px; padding:20px; }
.st-key-cg_bt_res { margin-top:8px; }
.st-key-cg_bt_form [data-testid="stForm"] { padding:0; border:0; }
.cg-bt-res-head { display:flex; justify-content:space-between; align-items:baseline; gap:12px; flex-wrap:wrap; }
.cg-bt-res-head h2, .cg-bt-res-head h2 span { margin:0; padding:0; font:700 20px/1.2 'Space Grotesk',Inter,sans-serif !important; color:#e9ecf1; letter-spacing:-.01em; }
.cg-bt-res-head > span { font:600 13px 'JetBrains Mono',monospace; color:#a3acba; }
</style>"""


def render_backtest() -> None:
    """Backtest tab: swing hit rate around planet aspects, moon phases and stations.

    The "Satuan waktu" switch picks how time is counted. Hari: daily bars, a window in calendar
    days, and the next strong events are marked on the chart. Candle (the former Backtest Beta
    tab): the candle length of the loaded data (5 minutes, 1 hour, 1 day ...), so the window
    counts candles and intraday data works too; it keeps its own form, result and session key,
    is saved as "<name> [Beta]" as before, and does not mark the chart. Intraday data is Candle only."""
    if "df" not in st.session_state:
        st.info("Pilih dan load data dulu. Backtest memakai data yang sedang dibuka.")
        return
    df, name = st.session_state["df"], st.session_state["name"]
    st.markdown(BT_CSS, unsafe_allow_html=True)
    with st.container(key="cg_bt_form"):
        if is_daily(df):
            st.session_state.setdefault("bt_unit", BT_UNITS[0])
            unit = st.segmented_control(
                "Satuan jendela waktu", BT_UNITS, key="bt_unit",
                help="**Hari**: jendela dihitung dalam hari kalender, event berikutnya ditandai di grafik. "
                     "**Candle**: jendela, trend dan periode dihitung per candle data (sama dengan Backtest Beta "
                     "sebelumnya); hasilnya tidak ditandai di grafik.") or BT_UNITS[0]
        else:
            unit = BT_UNITS[1]
            st.caption("Data intraday: backtest dihitung per **candle**.")
        beta = unit == BT_UNITS[1]
        key, state = ("btb", "backtest_beta") if beta else ("bt", "backtest")
        tf = bar_timeframe(df["Date"]) if beta else pd.Timedelta(days=1)
        intraday = tf < pd.Timedelta(days=1)
        tf_name = timeframe_label(tf)
        if beta:
            st.caption(f"1 candle = **{tf_name}** (jarak antar-bar yang paling sering); jendela, trend dan periode "
                       "dihitung per candle.")
        first, last = df["Date"].iloc[0].date(), df["Date"].iloc[-1].date()
        with st.form(f"{key}_form_{name}", border=False):
            # three groups (what data, which swings, what the report keeps), two short-labelled inputs each,
            # so labels never wrap and every input lines up; columns stack on narrow screens
            g = st.columns(3, gap="large")
            with g[0]:
                st.markdown("**Periode data**")
                start = st.date_input("Mulai", value=first, min_value=first, max_value=last, format="DD/MM/YYYY",
                                      key=f"{key}_start_{name}")
                end = st.date_input("Sampai", value=last, min_value=first, max_value=last, format="DD/MM/YYYY",
                                    key=f"{key}_end_{name}")
                tz = WIB_OFFSET
                if intraday:
                    tz = st.selectbox("Zona waktu data", TZ_CHOICES, index=TZ_CHOICES.index(_default_tz(name)),
                                      format_func=_tz_label, key=f"{key}_tz_{name}",
                                      help="Zona jam pada file data. Waktu event dihitung dalam WIB, jadi jam candle "
                                           "digeser ke WIB sebelum dicocokkan. Data Yahoo saham BEI sudah WIB. Export "
                                           "MetaTrader 5 (mis. XAUUSD_M5_…) memakai jam server broker; kebanyakan broker "
                                           "= jam New York + 7 (UTC+3 saat musim panas AS, UTC+2 saat musim dingin).")
            with g[1]:
                st.markdown("**Swing**")
                period = int(st.number_input(
                    "Gabung candle (denoise)", min_value=1, max_value=DENOISE_MAX, value=BT_DEFAULTS["period"], step=1, key=f"{key}_period_{name}",
                    help="Swing yang dipakai backtest. 1 = Swing biasa. Angka lebih besar menyaring swing kecil: "
                         "hanya swing yang tetap muncul setelah setiap N candle digabung jadi satu yang dihitung. "
                         "Trend di laporan Retrograde dan in Sign juga dibaca dari swing ini."))
                if beta:
                    window = st.number_input(
                        "Jendela waktu (± candle)", min_value=0, max_value=500, value=BT_DEFAULTS["window"], step=1, key=f"{key}_window_{name}",
                        help=f"Swing dihitung terjadi saat event bila ada swing dalam ± sekian candle ({tf_name} per candle) "
                             "dari candle tempat event jatuh. 0 = hanya candle itu sendiri.")
                else:
                    window = st.number_input("Jendela waktu (± hari)", min_value=0, max_value=10, value=BT_DEFAULTS["window"], step=1,
                                             help="Swing dihitung terjadi saat event bila ada swing dalam ± hari kalender ini.")
            with g[2]:
                st.markdown("**Filter laporan**")
                threshold = st.number_input("Minimal % swing", min_value=0, max_value=100, value=BT_DEFAULTS["threshold"], step=5,
                                            key=f"{key}_thr_{name}", help="Event lolos bila persentase kejadian yang punya swing minimal sebesar ini.")
                min_samples = st.number_input("Minimal sampel", min_value=1, max_value=1000, value=BT_DEFAULTS["min_samples"], step=1,
                                              key=f"{key}_min_{name}", help="Event yang terjadi lebih sedikit dari ini tidak lolos filter.")
            b = st.columns([1, 3])
            go = b[0].form_submit_button("Jalankan backtest", type="primary", use_container_width=True)
            b[1].caption(f"Data tersedia {first:%d/%m/%Y} – {last:%d/%m/%Y}. Hasil setiap run otomatis disimpan "
                         f"di `{BACKTEST_DB.relative_to(ROOT).as_posix()}`.")
    if go:
        log_activity("Astronomy Backtest Beta" if beta else "Astronomy Backtest",
                     f"{name} · {start:%d/%m/%y}–{end:%d/%m/%y}" + (f" · {tf_name}" if beta else ""))
        if end <= start:
            st.error("Tanggal akhir harus setelah tanggal mulai.")
            return
        first_time = not EPHEMERIS_DB.exists()
        with progress_loading("Membangun database posisi planet (sekali saja, ±1 menit)…" if first_time
                              else f"Backtest astro × swing · {name}") as step:
            try:
                st.session_state[state] = astro_backtest(df, name, st.session_state["market"], beta, start, end,
                                                         window, threshold, min_samples, period, tz, on_progress=step)
            except Exception as exc:
                st.error(f"Backtest gagal: {exc}")
                return
        if not beta:
            st.rerun()   # so the chart above draws the next event dates
    bt = st.session_state.get(state)
    if not bt or bt["name"] != name:
        st.caption("Atur periode, swing, dan filter, lalu tekan **Jalankan backtest**.")
        return
    show_backtest_report(bt["result"], bt["run_id"], name)
    show_next_events(bt.get("next"), bt["result"]["meta"], on_chart=not beta)


def show_next_events(nxt: pd.DataFrame | None, meta: dict, on_chart: bool = True) -> None:
    """Table of the next dates of the events with swing % >= bt_next_min() (also marked on the chart,
    except for runs counted per candle)."""
    lim = bt_next_min()
    st.markdown(f"**Tanggal kejadian berikutnya** · event dengan swing ≥ {idn(lim, '{:g}')}% "
                f"dan ≥ {meta['min_samples']} sampel" + (", ditandai ◆ di halaman Grafik" if on_chart else ""))
    st.caption("Batas % swing diubah lewat kotak input di bawah indikator **Event Backtest** pada chart."
               + ("" if on_chart else " Hasil satuan Candle tidak ditandai di grafik."))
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
                cells.append(f'<td class="{cls}" data-v="{"" if missing else float(v)}">'
                             f'{"—" if missing else idn(v, fmt)}</td>')
            else:
                cells.append(f'<td data-v="{escape(str(v))}">{escape(str(v))}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    height = min(max_height, 62 + 33 * len(view))
    html = f"""<style>
    :root{{--bg:#0E1117;--head:#1A1D26;--line:rgba(250,250,250,.10);--ink:#FAFAFA;--muted:rgba(250,250,250,.6);
           --hover:rgba(250,250,250,.05);--pos:#5FD38D;--neg:#FF7B7B;--accent:#FF4B4B}}
    html,body{{margin:0;background:var(--bg);color:var(--ink);font:14px "Source Sans Pro","Source Sans 3",system-ui,sans-serif}}
    .wrap{{height:{height - 2}px;overflow:auto;border:1px solid var(--line);border-radius:8px}}
    table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
    th{{position:sticky;top:0;background:var(--head);color:var(--muted);font-weight:600;font-size:13px;line-height:1.2;
        padding:7px 8px;border-bottom:1px solid var(--line);cursor:pointer;user-select:none;vertical-align:bottom;white-space:nowrap}}
    th:hover{{color:var(--ink)}}
    th.txt{{text-align:left}} th.num{{text-align:right}}
    th .ar{{font-size:10px;margin-left:3px;color:var(--accent)}}
    td{{padding:6px 8px;border-bottom:1px solid var(--line);white-space:nowrap}}
    td.num{{text-align:right}} td.ok{{text-align:center;color:var(--pos)}}
    td.pos{{color:var(--pos)}} td.neg{{color:var(--neg)}}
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


def show_backtest_report(result: dict, run_id: int, name: str) -> None:
    m, summary, hits, retro = result["meta"], result["summary"], result["hits"], result["retro"]
    if LIMITED:   # no planet aspects for a User; the counts follow what is shown
        summary, hits = visible_events(summary), visible_events(hits)
        m = {**m, "event_types": len(summary), "occurrences": int(summary["samples"].sum()),
             "passed": int(summary["passed"].sum())}
    tf_min = m.get("timeframe_min", 1440)
    intraday = tf_min < 1440
    beta = m.get("beta", False)
    window = f"jendela ±{m['window']} {'candle' if beta else 'hari'}"
    with st.container(key="cg_bt_res"):
        passed = idn(m["passed"], "{:,}")
        st.markdown(f'<div class="cg-bt-res-head"><h2>Hasil terakhir · {passed} event lolos filter</h2>'
                    f'<span>{html_escape(name)}</span></div>', unsafe_allow_html=True)
        st.caption(f"Run #{run_id} · {_dmy(m['start'])} – {_dmy(m['end'])} · {idn(m['bars'], '{:,}')} bar"
                   + (f" × {m['timeframe']}" if beta else "") + " · "
                   f"{idn(m['swings'], '{:,}')} swing ({swing_source_label(m.get('denoise', 1))}) · "
                   + (f"zona data {_tz_label(m['tz'])} · " if intraday and "tz" in m else "") +
                   f"{window} · filter ≥{m['threshold']:g}% swing dan ≥{m['min_samples']} sampel · "
                   f"tersimpan di `{BACKTEST_DB.relative_to(ROOT).as_posix()}`")
        k = st.columns(3)
        k[0].metric("Jenis event diuji", idn(m['event_types'], "{:,}"))
        k[1].metric("Kejadian diuji", idn(m['occurrences'], "{:,}"))
        k[2].metric("Lolos filter", idn(m['passed'], "{:,}"))

        bodies = SIGN_BODIES   # every planet in Sign, for every role
        tabs = st.tabs(["Fase bulan & stasiun" if LIMITED else "Aspek & fase", "Retrograde"]
                       + [f"{SIGN_TAB_NAME.get(b, b)} di rasi" for b in bodies])
        with tabs[0]:
            show_event_section(summary, hits, run_id, intraday)
        with tabs[1]:
            show_retro_section(retro)
        for tab, body in zip(tabs[2:], bodies):
            with tab:
                show_sign_section(result, body, run_id)


SIGN_TAB_NAME = {"Moon": "Bulan", "Sun": "Matahari", "Mercury": "Merkurius", "Saturn": "Saturnus"}
SIGN_STAY = {"Mars": "1,5–2 bulan (bisa ±7 bulan saat retrograde)", "Jupiter": "1 tahun", "Saturn": "2,5 tahun"}
SIGN_SYMBOL = dict(zip(SIGNS, "♈♉♊♋♌♍♎♏♐♑♒♓"))
TREND_NOTE = ("Trend (teori Dow): Uptrend = swing high terakhir HH dan swing low terakhir HL; Downtrend = LH dan "
              "LL. Trend bertahan sampai ada reversal: Uptrend berakhir saat Close di bawah HL terakhir, "
              "Downtrend saat Close di atas LH terakhir; setelah itu Transition sampai pola baru terbentuk. "
              "Sideways = 4 swing terakhir campur (HH/LH/HL/LL) dalam range ≤10%. Swing yang beda ≤0,3% "
              "dianggap equal (EH/EL) dan netral. Trend di suatu bar hanya memakai swing yang sudah "
              "terbentuk sebelum bar itu.")


def show_event_section(summary: pd.DataFrame, hits: pd.DataFrame, run_id: int, intraday: bool = False) -> None:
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
    event_table(view)
    st.download_button("⬇ Download CSV", view.to_csv(index=False).encode("utf-8"),
                       file_name=f"backtest_{run_id}_events.csv", mime="text/csv", key=f"bt_csv_{run_id}")
    st.caption("% High / % Low = porsi swing high / swing low di antara swing yang terjadi. "
               "SH → SL = perubahan dari High swing high ke Low swing low berikutnya; "
               "SL → SH = dari Low swing low ke High swing high berikutnya.")
    pick = st.selectbox("Rincian kejadian untuk event", table["event"].tolist(), key=f"bt_pick_{run_id}")
    show_occurrences(hits[hits["event"] == pick], intraday)


def show_occurrences(occ: pd.DataFrame, intraday: bool = False) -> None:
    sw_label = {TAG_SWING_HIGH: "^ Swing high", TAG_SWING_LOW: "v Swing low", "": "—"}
    # text columns so a missing value reads "—" instead of "None"
    num = lambda x, fmt="{:,.2f}": "—" if x is None or pd.isna(x) else idn(x, fmt)
    st.dataframe(pd.DataFrame({
        "Waktu event (WIB)": [_dmy(t, True) for t in occ["time"]],
        "Swing": occ["swing"].map(sw_label),
        "Tanggal swing": [_dmy(x, intraday) for x in occ["swing_date"]],
        "Harga swing": [num(x) for x in occ["price"]],
        "Swing berikutnya": [_dmy(x, intraday) for x in occ["next_date"]],
        "Harga berikutnya": [num(x) for x in occ["next_price"]],
        "Perubahan": [num(x, "{:+.2f}%") for x in occ["pct"]],
        "Bar": [num(x, "{:.0f}") for x in occ["bars"]]}).iloc[::-1],
        hide_index=True, use_container_width=True)
    st.caption(f"{len(occ)} kejadian diuji, {int((occ['swing'] != '').sum())} dengan swing. "
               "Kejadian tanpa swing tetap dihitung sebagai sampel.")


def _open_col(df: pd.DataFrame) -> pd.Series:
    # runs saved before the switch to Open -> Close only have close_start
    return df["open_start"] if "open_start" in df.columns else df["close_start"]


def show_retro_section(retro: pd.DataFrame) -> None:
    st.markdown("**Periode retrograde Mercury & Venus** · perubahan = Open bar pertama → Close bar terakhir")
    if retro.empty:
        st.info("Tidak ada periode retrograde yang utuh di dalam rentang ini.")
        return
    if "open_start" not in retro.columns:
        st.warning("Hasil ini dari run lama (Close → Close). Tekan **Jalankan backtest** lagi untuk menghitung Open → Close.")
    planets = retro["planet"].unique().tolist()
    for col, planet in zip(st.columns(len(planets)), planets):
        g = retro[retro["planet"] == planet]
        col.metric(f"{planet} ℞ · {len(g)} periode · rata-rata perubahan", idn(g['change_pct'].mean(), "{:+.2f}%"),
                   help="Rata-rata perubahan dari Open bar pertama ke Close bar terakhir periode retrograde.")
        col.caption(f"Naik {100 * (g['change_pct'] > 0).mean():.0f}% · turun {100 * (g['change_pct'] < 0).mean():.0f}% · "
                    f"trend berubah {100 * g['trend_changed'].mean():.0f}% periode")
    tl = lambda x: TREND_LABEL.get(x, x)
    st.dataframe(idn_styler(pd.DataFrame({
        "Planet": retro["planet"],
        "Mulai (WIB)": [_dmy(t, True) for t in retro["start"]],
        "Selesai (WIB)": [_dmy(t, True) for t in retro["end"]],
        "Bar": retro["bars"], "Open awal": _open_col(retro), "Close akhir": retro["close_end"],
        "Perubahan": retro["change_pct"],
        "Trend awal": retro["trend_start"].map(tl), "Trend akhir": retro["trend_end"].map(tl),
        "Perjalanan trend": [" → ".join(tl(x) for x in p) for p in retro["trend_path"]],
        "Trend berubah": retro["trend_changed"].map({True: "Ya", False: "Tidak"})}).iloc[::-1],
        {"Perubahan": "{:+.2f}%", "Open awal": "{:,.2f}", "Close akhir": "{:,.2f}"}),
        hide_index=True, use_container_width=True)
    st.caption(TREND_NOTE)


def show_sign_section(result: dict, body: str, run_id: int) -> None:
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
        k[1].metric(f"Rata-rata terbaik · {SIGN_SYMBOL[up['sign']]} {up['sign']}", idn(up["avg_change"], "{:+.2f}%"))
        k[2].metric(f"Rata-rata terburuk · {SIGN_SYMBOL[dn['sign']]} {dn['sign']}", idn(dn["avg_change"], "{:+.2f}%"))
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
    st.dataframe(idn_styler(shown, {
        "Bar/periode": "{:.1f}", "Rata² perubahan": "{:+.2f}%", "Median": "{:+.2f}%", "% Naik": "{:.0f}%",
        "% Turun": "{:.0f}%", "% Trend berubah": "{:.0f}%",
        "% Swing saat masuk": "{:.1f}%", "Lift masuk": "{:.2f}×"}),
        hide_index=True, use_container_width=True)
    tf_min = result["meta"].get("timeframe_min", 1440)
    bar_rule = ("Sebuah bar harian dihitung milik rasi tempat {b} berada pada jam 12:00 WIB" if tf_min == 1440 else
                "Sebuah candle dihitung milik rasi tempat {b} berada di tengah candle itu (WIB)").format(b=body)
    st.caption(f"⚠️ = kurang dari {min_n} periode, hasilnya kurang bisa dipercaya.")
    how_it_works(f"Kolom *saat masuk* menilai momen {body} masuk rasi seperti event lain: ada swing dalam "
                 f"±jendela {'candle' if result['meta'].get('beta') else 'hari'}? Lolos = memenuhi filter % swing "
                 f"dan sampel minimal. {bar_rule}; periode tanpa bar bursa (mis. Moon di akhir pekan) tidak dihitung.",
                 "Cara membaca")
    st.download_button("⬇ Download CSV", view.to_csv(index=False).encode("utf-8"),
                       file_name=f"backtest_{run_id}_{body.lower()}_in_sign.csv", mime="text/csv",
                       key=f"bt_sign_csv_{run_id}_{body}")

    pick = st.selectbox(f"Rincian periode {body} di rasi", SIGNS, key=f"bt_sign_pick_{run_id}_{body}",
                        format_func=lambda s: f"{SIGN_SYMBOL[s]} {s}")
    g = stays[stays["sign"] == pick]
    if g.empty:
        st.caption("Tidak ada periode untuk rasi ini.")
        return
    tl = lambda x: TREND_LABEL.get(x, x)
    st.dataframe(idn_styler(pd.DataFrame({
        "Masuk (WIB)": [_dmy(t, True) for t in g["start"]],
        "Keluar (WIB)": [_dmy(t, True) for t in g["end"]],
        "Bar": g["bars"], "Open awal": g["open_start"], "Close akhir": g["close_end"],
        "Perubahan": g["change_pct"], "Swing H / L": [f"{h} / {l}" for h, l in zip(g["swings_high"], g["swings_low"])],
        "Trend awal": g["trend_start"].map(tl), "Trend akhir": g["trend_end"].map(tl),
        "Trend berubah": g["trend_changed"].map({True: "Ya", False: "Tidak"})}).iloc[::-1],
        {"Perubahan": "{:+.2f}%", "Open awal": "{:,.2f}", "Close akhir": "{:,.2f}"}),
        hide_index=True, use_container_width=True)
    st.caption(TREND_NOTE)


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


TGBT_CSS = """<style>
.st-key-cg_tgbt_form, .st-key-cg_tgbt_res { background:#171a21; border:1px solid #2a2f3a !important; border-radius:16px; padding:20px; }
.st-key-cg_tgbt_res { gap:18px; }
.st-key-cg_tgbt_form [data-testid="stMarkdownContainer"], .st-key-cg_tgbt_res [data-testid="stMarkdownContainer"] { margin-bottom:0; }
.cg-bt-data { display:flex; flex-direction:column; gap:6px; font-size:14px; }
.cg-bt-data b { font:400 14px 'JetBrains Mono',monospace; color:#c9d0db; min-height:40px; display:flex; align-items:center; }
.cg-bt-data small { color:#a3acba; font-size:12px; }
.cg-bt-kicker { font-size:13px; color:#a3acba; }
.cg-bt-title { margin:4px 0 0; font:700 24px/1.2 'Space Grotesk',Inter,sans-serif; color:#e9ecf1; letter-spacing:-.01em; }
.cg-bt-cards { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:14px; }
@media (max-width:760px) { .cg-bt-cards { grid-template-columns:1fr; } .cg-bt-card { gap:8px; padding:12px 14px; } .cg-bt-big b { font-size:26px; }
  .cg-bt-tbl { font-size:12px; } .cg-bt-tbl th, .cg-bt-tbl td { padding:7px 4px; } .cg-bt-tbl th { font-size:11px; } .cg-bt-tbl td.w .cg-bt-trk { display:none; }
  .cg-bt-tbl th:nth-child(2), .cg-bt-tbl td:nth-child(2) { display:none; } .cg-bt-tbl td:first-child { white-space:normal; } }
.cg-bt-card { display:flex; flex-direction:column; gap:10px; padding:16px; border-radius:12px; background:#1e222b; border:1px solid #2a2f3a;
  animation:cg-bt-in .3s ease-out both; }
.cg-bt-card.best { background:#2a2410; border-color:#e8b931; }
.cg-bt-card .hd { display:flex; justify-content:space-between; align-items:center; font-weight:600; font-size:15px; }
.cg-bt-badge { padding:2px 10px; border-radius:99px; background:#e8b931; color:#1a1406; font-size:12px; font-weight:600;
  animation:cg-bt-pop .35s cubic-bezier(.2,.7,.2,1) .6s both; }
.cg-bt-big { display:flex; align-items:baseline; gap:8px; }
.cg-bt-big b { font:600 32px/1 'JetBrains Mono',monospace; color:#e9ecf1; }
.cg-bt-big span, .cg-bt-card .ft { font-size:13px; color:#a3acba; }
.cg-bt-card .ft b { font:400 13px 'JetBrains Mono',monospace; color:#e9ecf1; }
.cg-bt-trk { height:8px; background:#2a2f3a; border-radius:6px; overflow:hidden; }
.cg-bt-trk i { display:block; height:100%; border-radius:6px; background:#6b7380; transform-origin:left; animation:cg-bt-grow .5s cubic-bezier(.2,.7,.2,1) .2s both; }
.cg-bt-card.best .cg-bt-trk i, .cg-bt-tbl .cg-bt-trk i { background:#e8b931; }
.cg-bt-tblwrap { overflow-x:auto; }
.cg-bt-tbl { width:100%; border-collapse:collapse; font-size:14px; border:0 !important; }
.cg-bt-tbl th, .cg-bt-tbl td { border-left:0 !important; border-right:0 !important; border-top:0 !important; background:none !important; }
.cg-bt-tbl th { padding:8px 10px; font-size:13px; font-weight:600; color:#a3acba; text-align:right; border-bottom:1px solid #2a2f3a; white-space:nowrap; }
.cg-bt-tbl td { padding:8px 10px; text-align:right; border-bottom:1px solid #222733; font-family:'JetBrains Mono',monospace; color:#e9ecf1; white-space:nowrap; }
.cg-bt-tbl th:first-child, .cg-bt-tbl td:first-child { text-align:left; }
.cg-bt-tbl td.w span.wv { display:flex; align-items:center; gap:10px; justify-content:flex-end; }
.cg-bt-tbl td.w .cg-bt-trk { width:120px; height:6px; }
.cg-bt-tbl tr.zero td { color:#6b7380; }
.cg-bt-tbl caption.sr-only { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0); }
@keyframes cg-bt-in { from { opacity:0; transform:translateY(8px); } }
@keyframes cg-bt-grow { from { transform:scaleX(0); } }
@keyframes cg-bt-pop { 0% { opacity:0; transform:scale(.6); } 70% { opacity:1; transform:scale(1.1); } 100% { transform:none; } }
@media (prefers-reduced-motion:reduce) { .cg-bt-card, .cg-bt-badge, .cg-bt-trk i { animation:none; } }
</style>"""


def render_tg_backtest() -> None:
    """Time Geometry > Backtest: pick the swing source, run, then the three +-1 bar settings as
    cards (the best one marked) with the var F weights it gives, ready for the Calculator."""
    if "df" not in st.session_state:
        st.info("Pilih dan load data dulu. Backtest memakai data yang sedang dibuka.")
        return
    df, name, market = st.session_state["df"], st.session_state["name"], st.session_state["market"]
    daily = is_daily(df)
    unit = tg_unit(df)
    st.markdown(TGBT_CSS, unsafe_allow_html=True)
    with st.container(key="cg_tgbt_form"):
        c = st.columns([1.3, 2.2, 1.2], vertical_alignment="bottom")
        period = int(c[0].selectbox(
            "Swing dari", range(1, DENOISE_MAX + 1), format_func=swing_source_label, key="tgbt_period",
            help="Samakan dengan indikator swing yang Anda pakai di grafik, karena itulah yang dikirim ke "
                 "Kalkulator."))
        tagged = swings_tagged(df, period)
        counts = tagged["Tag"].value_counts()
        n_high, n_low = counts.get(TAG_SWING_HIGH, 0), counts.get(TAG_SWING_LOW, 0)
        c[1].markdown(
            f'<div class="cg-bt-data"><span>Data</span><b>{_dmy(df["Date"].iloc[0], not daily)} → '
            f'{_dmy(df["Date"].iloc[-1], not daily)} · {idn(n_high + n_low, "{:,}")} swing</b>'
            f'<small>{idn(len(df), "{:,}")} bar · {idn(n_high, "{:,}")} high · {idn(n_low, "{:,}")} low · '
            f'pasar {MARKETS[market]}</small></div>', unsafe_allow_html=True)
        go = c[2].button("Mulai backtest", type="primary", key="tgbt_go", width="stretch")
    run_key = (name, len(df), str(df["Date"].iloc[-1]), period)
    if go:
        log_activity("Time Geometry Backtest", name)
        with progress_loading(f"Backtest Time Geometry · {name}") as step:
            try:
                result = run_tg_backtest(tagged, history=TG_LAST_N, on_progress=step)
            except ValueError as exc:
                st.error(str(exc))
                return
        st.session_state["tg_backtest"] = {"key": run_key, "result": result}
    bt = st.session_state.get("tg_backtest")
    if bt and bt.get("key") == run_key:
        show_tg_backtest(bt["result"], name, swing_source_label(period), daily)
    else:
        st.caption(f"Belum ada hasil untuk {swing_source_label(period).lower()}. Tekan **Mulai backtest**.")
    ratios = ", ".join(f"{f:g}" for f in TG_RATIOS)
    how_it_works(
        "Backtest berjalan maju dari swing paling awal sampai paling akhir. Di setiap swing, proyeksi dihitung "
        f"hanya dari {TG_LAST_N} swing high dan {TG_LAST_N} swing low terakhir yang sudah terbentuk saat itu, "
        f"untuk semua var F ({ratios}) di setiap interval dan di faktor silang. Lalu dicek di bar mana swing "
        "berikutnya benar-benar terjadi:\n"
        "- Proyeksi yang jatuh **tepat** di bar itu: 1 poin untuk var F-nya.\n"
        f"- Proyeksi yang meleset **1 bar** (sebelum atau sesudah): 0, 0.5 atau 1 poin, sesuai setting ±1 {unit}.\n\n"
        f"Tiga setting ±1 {unit} diuji: **OFF**, **0,5× bobot F var** dan **1× bobot F var**. Untuk tiap setting, "
        "bobot var F dan faktor silang dihitung dari poin di atas, lalu skor Kalkulator dihitung di setiap swing "
        f"seperti di halaman Kalkulator. Setting yang paling sering memasukkan swing berikutnya ke **Top {TG_TOP_N}** "
        "Kalkulator yang dipakai.\n\n"
        f"Hasilnya: **setting ±1 {unit}**, **bobot 0–1 tiap var F**, dan **bobot faktor silang**. "
        "Interval lama dan baru dihitung sama."
        + ("" if daily else " Data intraday: jarak dihitung per candle."))


def tol_label(tw: float) -> str:
    """A +-1 bar setting as the Calculator shows it: OFF, 0.5x or 1x bobot F Var."""
    return f"{idn(tw, '{:g}')}× bobot F var" if tw else "OFF"


def tg_unit(df: pd.DataFrame) -> str:
    """What +-1 counts in on this data: days for daily data, candles for intraday."""
    return "hari" if is_daily(df) else "candle"


def apply_tg_weights(setting: dict, label: str, unit: str = "hari") -> None:
    """Button callback: hand the setting to the Calculator page and open it.
    The page applies it once (a new id per click), then keeps manual edits."""
    st.session_state["tg_weights"] = {"id": uuid.uuid4().hex, "label": label, "unit": unit, **setting}
    st.session_state["tg_weights_notice"] = True
    st.session_state["nav_sel"] = "tg"


def show_tg_backtest(res: dict, name: str, source: str, daily: bool = True) -> None:
    """The result as one card: the three +-1 bar settings side by side (the best marked "Terbaik"),
    the var F weights of the best one, and the button that puts them in the Calculator."""
    m, tol, rows = res["meta"], res["tolerance"], res["rows"]
    unit, when = ("hari", "tanggal") if daily else ("candle", "candle")
    pct = lambda x, f="{:.1f}%": idn(100 * x, f)
    state = tol_label(tol["tw"])
    top_n = tol["top_n"]
    title = f"{state} paling sering tepat" if tol["tw"] else f"Tanpa ±1 {unit} paling sering tepat"
    with st.container(key="cg_tgbt_res"):
        c = st.columns([3, 1.2], vertical_alignment="center")
        c[0].markdown(
            f'<div class="cg-bt-kicker">Hasil · {html_escape(name)} · {html_escape(source.lower())} · '
            f'{idn(m["steps"], "{:,}")} swing · {_dmy(m["first"], not daily)} – {_dmy(m["last"], not daily)}</div>'
            f'<h2 class="cg-bt-title">{html_escape(title)}</h2>', unsafe_allow_html=True)
        c[1].button("Terapkan ke Kalkulator", type="primary", key="tgbt_apply", width="stretch",
                    on_click=apply_tg_weights, args=(res["setting"], f"{name} · {source}", unit),
                    help="Bobot var F dan faktor silang dipasang di Kalkulator (bobot 0 = dimatikan), "
                         f"dan ±1 {unit} diatur ke {state}.")
        cards = []
        for k, o in enumerate(tol["options"]):
            best = o["tw"] == tol["tw"]
            share = o["topn"] / o["steps"] if o["steps"] else 0
            label = "OFF" if not o["tw"] else tol_label(o["tw"])
            cards.append(
                f'<div class="cg-bt-card{" best" if best else ""}" style="animation-delay:{150 + 120 * k}ms">'
                f'<div class="hd"><span>{label}</span>{"<span class=cg-bt-badge>Terbaik</span>" if best else ""}</div>'
                f'<div class="cg-bt-big"><b>{pct(share)}</b><span>masuk Top {top_n}</span></div>'
                f'<div class="cg-bt-trk"><i style="width:{100 * share:.1f}%"></i></div>'
                f'<div class="ft">Jadi #1: <b>{pct(o["top1"] / o["steps"] if o["steps"] else 0)}</b></div></div>')
        st.markdown(f'<div class="cg-bt-cards" role="list" aria-label="Setting ±1 {unit}">{"".join(cards)}</div>',
                    unsafe_allow_html=True)
        pts = "{:,.1f}" if tol["tw"] == 0.5 else "{:,.0f}"
        body = "".join(
            f'<tr class="{"zero" if not r["weight"] else ""}"><td>{html_escape(r["variable"].replace("F ", "×"))}</td>'
            f'<td>{idn(r["projections"], "{:,}")}</td><td>{idn(r["hits"], pts)}</td><td>{pct(r["rate"])}</td>'
            f'<td class="w"><span class="wv"><span class="cg-bt-trk"><i style="width:{100 * r["weight"]:.1f}%"></i></span>'
            f'{idn(r["weight"], "{:.2f}")}</span></td></tr>' for r in rows)
        st.markdown(
            f'<div class="cg-bt-tblwrap"><table class="cg-bt-tbl"><caption class="sr-only">Bobot var F untuk {state}'
            '</caption><thead><tr><th>Var F</th><th>Proyeksi</th><th>Poin</th><th>Kena %</th><th>Bobot</th></tr></thead>'
            f'<tbody>{body}</tbody></table></div>', unsafe_allow_html=True)
        hit = ("tepat (1 poin) atau meleset 1 bar (" + f"{idn(tol['tw'], '{:g}')} poin)" if tol["on"] else "tepat")
        how_it_works(
            f"**Kartu atas:** dari {idn(m['steps'], '{:,}')} swing, berapa persen swing berikutnya masuk Top {top_n} "
            "Kalkulator, dan berapa persen menjadi peringkat #1, untuk tiap setting ±1 " + unit + ". Bila sama, "
            "setting yang lebih sederhana dipilih (OFF, lalu 0,5×).\n\n"
            f"**Tabel** memakai setting terbaik. **Poin** = berapa kali proyeksi var F itu jatuh {hit} di swing "
            f"berikutnya. **Proyeksi** = berapa kali var F itu menunjuk {when} sesudah swing terakhir. **Kena %** = "
            "Poin ÷ Proyeksi. **Bobot** = Kena % dibagi Kena % tertinggi di antara var F, jadi var F terbaik = 1. "
            f"Bobot faktor silang = Kena % faktor silang ÷ Kena % interval swing sejenis ({pct(m['same_rate'], '{:.2f}%')}), "
            "paling tinggi 1.", "Cara membaca")
        table = pd.DataFrame({
            "Variabel": [r["variable"] for r in rows], "Bobot": [r["weight"] for r in rows],
            "Poin": [r["hits"] for r in rows], "Proyeksi": [r["projections"] for r in rows],
            "Kena %": [100 * r["rate"] for r in rows]})
        csv = pd.concat([pd.DataFrame({"Variabel": [f"±1 {unit}"], "Bobot": [state]}),
                         table.astype({"Bobot": object})], ignore_index=True)
        st.download_button("Download CSV", csv.to_csv(index=False).encode("utf-8"), type="tertiary",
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
    st.dataframe(pd.DataFrame({"File": res["file"], "Ticker Yahoo": res["symbol"],
                               "Status": res["status"].map(DB_STATUS_LABEL), "Data terakhir": res["last"],
                               "Bar baru": res["added"],
                               "Keterangan": res["message"] + res["warnings"].map(lambda w: (" ⚠️ " + " ".join(w)) if w else "")}),
                 hide_index=True, use_container_width=True, height=380)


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
        rows.append({"File": e["file"], "Ticker Yahoo": e["symbol"], "Nama": e["name"], "Sheet": e["sheet"],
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
    from shared.ohlc_downloader import clean_tickers, download_symbol, find_name_collisions, output_filename
    st.caption("Download OHLCV harian dari Yahoo Finance, dari bar paling awal sampai terkini. Rentang panjang "
               "dipecah per bagian lalu digabung. Disimpan di `data/` dengan nama kode tanpa `.JK` "
               "(BBCA.JK → BBCA.csv); file bernama sama ditimpa.")
    with st.form("db_dl_form"):
        text = st.text_area("Ticker Yahoo (pisah koma, spasi, atau baris baru)", placeholder="BBCA.JK, ^JKSE, BTC-USD",
                            height=100)
        c = st.columns(3)
        years = int(c[0].number_input("Panjang per bagian (tahun)", 1, 50, 10))
        adjusted = c[1].checkbox("Harga disesuaikan dividen & split", value=False,
                                 help="Mati = harga mentah (sama dengan isi data/ sekarang).")
        adj_close = c[2].checkbox("Tambah kolom Adj Close", value=False, disabled=adjusted)
        go = st.form_submit_button("⬇️ Download", type="primary")
    if not go:
        return
    tickers = clean_tickers([text])
    if not tickers:
        st.warning("Isi minimal satu ticker.")
        return
    if clash := find_name_collisions(tickers):
        st.error(" ".join(f"{' dan '.join(v)} sama-sama akan disimpan sebagai {k}." for k, v in clash.items()))
        return
    log_activity("Database", "download " + ", ".join(tickers[:10]) + (" …" if len(tickers) > 10 else ""))
    bar = st.progress(0.0)
    out = []
    for i, sym in enumerate(tickers):
        bar.progress(i / len(tickers), text=f"{sym} ({i + 1}/{len(tickers)})…")
        try:
            r = download_symbol(sym, DATA_DIR, years=years, adjusted=adjusted, adj_close=adj_close and not adjusted,
                                log=lambda m: None)
            out.append({"Ticker": sym, "File": output_filename(sym), "Status": "✅", "Bar": r.rows,
                        "Dari": str(r.first)[:10], "Sampai": str(r.last)[:10],
                        "Catatan": ("menimpa file lama · " if r.replaced else "") + " | ".join(r.notes)})
        except Exception as exc:
            out.append({"Ticker": sym, "File": output_filename(sym), "Status": "❌", "Catatan": str(exc)})
    bar.progress(1.0, text="Selesai")
    st.dataframe(pd.DataFrame(out), hide_index=True, use_container_width=True)
    st.caption("Agar ikut auto update, catat nama file-nya di kolom **file_name** Tag DB.xlsx "
               "(sheet IDX Tag, atau Other Tag beserta yahoo_symbol).")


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
    tabs = st.tabs(["Fase bulan & stasiun" if LIMITED else "Aspek & fase", "Retrograde"]
                   + [f"{SIGN_TAB_NAME.get(b, b)} di rasi" for b in bodies])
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
    tabs = st.tabs(["🔄 Auto update", "📋 Daftar file", "🌐 Universe Backtest", "⬇️ Download OHLCV"])
    with tabs[0]:
        db_update_panel()
    with tabs[1]:
        render_db_files()
    with tabs[2]:
        render_db_universe()
    with tabs[3]:
        render_db_download()


# ---------------------------------------------------------------- navigation
# Sidebar navigation: flat sections with a small title each, every view one item.
# Only the chosen view is drawn in the main area.
NAV_TIME_GEOMETRY, NAV_ASTRONOMY = TOOLS[0][0], TOOLS[1][0]
TG_VIEWS = [("Kalkulator", "tg"), ("Backtest", "tg_backtest")]
_ASTRO_LABEL = {view: label for label, view, _, _ in ASTRO_VIEWS}
NAV_GROUPS = [
    ("data", "Data", [("Grafik", "chart")]),
    ("tg", NAV_TIME_GEOMETRY, TG_VIEWS),
    ("astro", NAV_ASTRONOMY, [(_ASTRO_LABEL[v], v) for v in ("calendar", "seeker", "retrograde", "calculator",
                                                             "atlas", "backtest", "universe") if view_allowed(v)]),
]
COMING_SOON = {"gann", "bazi"}
SOON_TOOLS = ["Gann", "BaZi"]   # not built yet: listed greyed out, not clickable
if is_admin(auth_user):
    NAV_GROUPS.append(("admin", "Administrator", [   # administrator only
        ("Log pengguna", "userlog"), ("Kelola akun", "accounts"), ("Database", "database")]))
# The page title when it differs from the menu item, and a one-line summary for pages
# whose tool doesn't write its own.
PAGE_TITLES = {"backtest": "Backtest astro × swing"}
PAGE_LEDES = {
    "tg": "Tanggal swing berikutnya dari jarak antar swing × rasio Fibonacci.",
    "calendar": "Emiten dan sektor yang didukung posisi Bulan, Matahari dan planet pada satu hari.",
    "seeker": "Kapan dua planet membentuk aspek, dan apakah {name} sedang di swing saat itu.",
    "calculator": "Fase bulan berikutnya, event astronomi mendatang dan aspek antar planet.",
    "atlas": "Kenali 12 rasi dan 10 benda langit: sifatnya, posisinya hari ini, dan sektor yang dikaitkan dengannya.",
    "universe": "Ticker dan Tag yang paling dipengaruhi event astro, dari Universe Backtest terakhir.",
    "backtest": "Event astronomi mana yang paling sering jatuh dekat swing {name}.",
    "tg_backtest": "Uji setting Kalkulator pada seluruh riwayat {name}, lalu pakai yang paling sering tepat.",
}


def update_message(name: str, res) -> tuple[str, str]:
    """(level, text) shown under the Load menu after a Yahoo update."""
    if res.status == "updated":
        level, text = "success", f"🔄 **{name}** ({res.symbol}): {res.message}."
    elif res.status == "up_to_date":
        level, text = "info", f"🔄 **{name}** ({res.symbol}): {res.message} (terakhir {res.last_after})."
    elif res.status == "skipped":
        level, text = "info", f"🔄 **{name}** tidak di-update: {res.message}."
    else:
        level, text = "warning", f"🔄 **{name}** tidak di-update: {res.message}. Data lama yang dipakai."
    if res.warnings:
        level, text = "warning", text + " ⚠️ " + " ".join(res.warnings)
    return level, text


LOADER_HTML = """<style>
.cg-loader { position:fixed; inset:0; z-index:999999; display:flex; flex-direction:column; align-items:center;
  justify-content:center; gap:22px; background:rgba(14,17,23,.55); backdrop-filter:blur(2px); }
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


def how_it_works(text: str, label: str = "Cara kerja") -> None:
    """The long explanation of a page, folded away under the summary so the tool comes first."""
    with st.expander(label):
        st.markdown(text)


@contextmanager
def progress_loading(title: str):
    """`with progress_loading("…") as step:` shows the coin loader with a progress bar under its text.
    Pass `step` as a backtest's on_progress(done, total, text): each call redraws the bar and the
    "done/total · text" line (bar style in THEME_CSS)."""
    ph = st.empty()

    def step(done: int, total: int, text: str) -> None:
        pct = 100 * done / max(total, 1)
        bar = (f'<div class="cg-loader-text">{html_escape(title)}</div>'
               f'<div class="cg-progress" role="progressbar" aria-valuenow="{pct:.0f}" aria-valuemin="0" '
               f'aria-valuemax="100"><i style="width:{pct:.1f}%"></i></div>'
               f'<div class="cg-progress-step">{done}/{total} · {html_escape(text)}</div>')
        ph.markdown(LOADER_HTML.replace('<div class="cg-loader-text">{text}</div>', bar), unsafe_allow_html=True)

    step(0, 1, "Menyiapkan…")
    try:
        yield step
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
.st-key-cg_close_menu_js, .st-key-cg_open_menu_js { position:absolute; width:0; height:0; overflow:hidden; }
"""
BUSY_HTML = (LOADER_HTML.replace("<style>", "<style>" + BUSY_CSS, 1)
             .replace('class="cg-loader"', 'class="cg-loader cg-busy"')
             .replace("{text}", "Program sedang berjalan, mohon tunggu…"))


def prepare_new_data(tagged: pd.DataFrame, name: str, market: str) -> None:
    """New chart data: drop the old backtest results, run the default Astronomy backtest (Backtest
    or Backtest Beta, by the data's timeframe), then the Time Geometry backtest, whose setting
    goes to the Calculator."""
    for key in ("backtest", "backtest_beta", "tg_backtest", "tg_weights", "tg_weights_notice"):
        st.session_state.pop(key, None)
    auto_astro_backtest(tagged, name, market)
    period = int(st.session_state.get("tgbt_period", 1))
    try:
        result = run_tg_backtest(swings_tagged(tagged, period), history=TG_LAST_N)
    except ValueError:   # too few swings to score
        return
    run_key = (name, len(tagged), str(tagged["Date"].iloc[-1]), period)
    st.session_state["tg_backtest"] = {"key": run_key, "result": result}
    st.session_state["tg_weights"] = {"id": uuid.uuid4().hex, "label": f"{name} · {swing_source_label(period)}",
                                      "unit": tg_unit(tagged), **result["setting"]}
    st.session_state["tg_weights_notice"] = True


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
    """{"^DJI.csv": "^DJI", "BBCA.csv": "BBCA.JK", ...}: the Yahoo symbol Tag DB.xlsx records per file,
    so the Load update works for indices, futures, crypto and forex too."""
    try:
        return {e["file"]: e["symbol"] for e in load_db_files()} if mtime else {}
    except Exception:
        return {}


def load_data(name: str, content: bytes, market: str, loader) -> None:
    """Tag the bars of `content`, keep them as the chart data, and rerun so every tool shows
    them. On failure the reason goes to the sidebar and nothing changes."""
    try:
        tagged = tag_bars(load_ohlc_csv(content))
        CACHE_DIR.mkdir(exist_ok=True)
        tagged.to_csv(CACHE_DIR / f"{name}_tags.csv", index=False)
    except Exception as exc:  # show the reason instead of crashing the app
        st.session_state["error"] = f"Gagal load **{name}**: {exc}"
        log_activity("Load data gagal", f"{name}: {exc}")
        loader.empty()
        return
    prepare_new_data(tagged, name, market)
    st.session_state.update(df=tagged, name=name, market=market)
    st.session_state.pop("error", None)
    st.session_state.pop("cg_change_data", None)   # back from the start screen to the tools
    log_activity("Load data", f"{name} · {MARKETS[market]}")
    st.rerun()


def load_file(pick: Path, market: str, auto_update: bool) -> None:
    """Load a file from data/, first bringing it up to date from Yahoo Finance when asked."""
    loader = show_loader(f"Memuat {pick.stem}…")
    st.session_state.pop("update_msg", None)
    if auto_update:
        res = update_price_file(pick, symbol=ticker_symbols(tag_db_mtime()).get(pick.name))
        st.session_state["update_msg"] = update_message(pick.stem, res)
    load_data(pick.stem, pick.read_bytes(), market, loader)


UPDATE_HELP = ("Bar tanggal terakhir di file diganti data Yahoo, lalu bar yang lebih baru ditambahkan. "
               "Baris lama tidak diubah.")
CSV_COLUMNS_NOTE = "Kolom: Date, Open, High, Low, Close (Volume opsional)."


def data_files() -> list[Path]:
    return sorted(DATA_DIR.glob("*.csv")) if DATA_DIR.exists() else []


def is_idx_file(path: Path, symbols: dict[str, str]) -> bool:
    """A BEI stock: Tag DB gives it a .JK symbol, or (not in Tag DB) its name is a 4-letter code.
    The IHSG index itself (^JKSE) counts too: it follows the BEI calendar."""
    if path.stem.upper() in ("^JKSE", "JKSE"):
        return True
    sym = symbols.get(path.name)
    return sym.endswith(".JK") if sym else len(path.stem) == 4 and path.stem.isalpha() and path.stem.isupper()


_DAYS_ID = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
_MONTHS_ID = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")


def day_label(ts: pd.Timestamp) -> str:
    """Rab, 09 Des 26"""
    return f"{_DAYS_ID[ts.weekday()]}, {ts.day:02d} {_MONTHS_ID[ts.month - 1]} {ts:%y}"


def last_bar_date(path: Path) -> pd.Timestamp | None:
    """Date of the file's last row, read from its tail only."""
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 400))
            last = f.read().decode("utf-8", "ignore").strip().splitlines()[-1]
        return pd.Timestamp(last.split(",")[0].strip())
    except Exception:
        return None


def recent_loads(limit: int = 6) -> list[tuple[Path, str]]:
    """(file, market) of the signed-in user's latest loads from data/, newest first, from the User Log."""
    by_label = {v: k for k, v in MARKETS.items()}
    try:
        log = read_log(users=[auth_user], actions=["Load data", "Load dari Calendar"],
                       start=(now_wib() - pd.Timedelta(days=120)).date())
    except Exception:
        return []
    out, seen = [], set()
    for detail in log["detail"]:
        name, _, label = str(detail).rpartition(" · ")
        path = DATA_DIR / f"{name}.csv"
        if name in seen or label not in by_label or not path.exists():
            continue
        seen.add(name)
        out.append((path, by_label[label]))
        if len(out) == limit:
            break
    return out


START_SOURCES = ("🇮🇩 Saham IHSG", "🌐 Komoditas global", "⬆ Upload CSV")


def render_start() -> None:
    """Main area before any data is loaded: pick a stock or commodity and load it."""
    st.caption("MULAI")
    st.markdown("## Pilih saham atau komoditas untuk mulai")
    st.markdown("Semua alat bekerja dari data harga yang Anda load di sini.")
    with st.container(border=True, key="cg_start"):
        st.session_state.setdefault("start_src", START_SOURCES[0])
        src = st.segmented_control("Sumber", START_SOURCES, key="start_src",
                                   label_visibility="collapsed") or START_SOURCES[0]
        if src == START_SOURCES[2]:
            up = st.file_uploader("Pilih file CSV", type=["csv"], help=CSV_COLUMNS_NOTE)
            market = st.radio("Kalender pasar", list(MARKETS), format_func=MARKETS.get, horizontal=True,
                              help="IHSG: libur BEI dilewati di Time Geometry. Global: tanpa libur bursa.")
            if st.button("Load " + (Path(up.name).stem if up else "file"), type="primary", disabled=up is None):
                load_data(Path(up.name).stem, up.getvalue(), market, show_loader(f"Memuat {Path(up.name).stem}…"))
            st.caption(CSV_COLUMNS_NOTE)
        else:
            market = "ihsg" if src == START_SOURCES[0] else "global"
            symbols, names = ticker_symbols(tag_db_mtime()), ticker_names(tag_db_mtime())
            files = [f for f in data_files() if is_idx_file(f, symbols) == (market == "ihsg")]
            if not files:
                st.info(f"Belum ada file .csv untuk pasar ini di folder:\n\n`{DATA_DIR}`")
            else:
                pick = st.selectbox("Pilih " + ("emiten" if market == "ihsg" else "komoditas"), files,
                                    key=f"start_pick_{market}", placeholder="Cari kode atau nama",
                                    format_func=lambda p: f"{p.stem} · {names[p.name]}" if names.get(p.name) else p.stem)
                last = last_bar_date(pick)
                if last is not None:
                    st.caption(f"Data s/d {day_label(last)}")
                auto_update = st.checkbox("Perbarui dari Yahoo Finance sebelum load", value=True,
                                          key="start_update", help=UPDATE_HELP)
                if st.button(f"Load {pick.stem}", type="primary", key="start_go"):
                    load_file(pick, market, auto_update)
    recent = recent_loads()
    if recent:
        st.markdown("##### Terakhir dibuka")
        cols = st.columns(6)   # fixed width, however few there are
        for col, (path, market) in zip(cols, recent):
            if col.button(f"**{path.stem}**  \n{MARKETS[market]}", key=f"recent_{path.stem}",
                          use_container_width=True, help=f"Load {path.stem} lagi (diperbarui dari Yahoo Finance)"):
                load_file(path, market, True)


SIDEBAR_CSS = """<style>
/* footer (name, version, Keluar) at the bottom of the sidebar */
[data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlock"] { min-height:calc(100dvh - 100px); }
[data-testid="stSidebarUserContent"] { padding-bottom:16px; }
[data-testid="stLayoutWrapper"]:has(> .st-key-cg_side_foot) { margin-top:auto; }
.st-key-cg_side_foot { border-top:1px solid #2a2f3a; padding-top:14px; }
/* Streamlit pulls each text block up 16px; the sidebar's own blocks keep their real height */
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"]:has(.cg-logo, .cg-dc-row, .cg-nav-h, .cg-soon, .cg-user) {
  margin-bottom:0; }
.cg-logo { display:flex; align-items:center; gap:10px; padding:0 6px; }
.cg-head { margin-bottom:6px; }
.cg-crumb { font-size:13px; color:#a3acba; }
.cg-title { font:700 32px/1.1 'Space Grotesk',Inter,sans-serif; letter-spacing:-.02em; color:#e9ecf1; margin:2px 0 4px; }
.cg-lede { color:#a3acba; margin:0; }
.cg-orb { width:26px; height:26px; border-radius:50%; flex:none;
  background:radial-gradient(circle at 35% 30%,#f7da7a,#e8b931 55%,#a87c10); }
.cg-logo b { font:700 18px 'Space Grotesk',Inter,sans-serif; color:#e9ecf1; }
/* data card */
.st-key-cg_datacard { background:#1e222b; border:1px solid #2a2f3a; border-radius:12px; padding:12px; gap:8px; }
.cg-dc { display:flex; flex-direction:column; gap:4px; padding-bottom:4px; }
.cg-dc-row { display:flex; justify-content:space-between; align-items:baseline; gap:8px; }
.cg-dc-code { font:600 16px 'JetBrains Mono',monospace; color:#e9ecf1; }
.cg-dc-px { font:18px 'JetBrains Mono',monospace; color:#e9ecf1; }
.cg-dc-chg { font:13px 'JetBrains Mono',monospace; }
.cg-dc-sub { font-size:12px; color:#a3acba; }
.st-key-cg_datacard button { min-height:36px; border:1px solid #3a4150; }
/* menu */
.st-key-navtree { gap:2px; }
.cg-nav-h { font-size:12px; font-weight:600; color:#a3acba; padding:12px 8px 4px; }
.st-key-navtree button { justify-content:flex-start; border:none; border-radius:8px; min-height:40px;
  padding:0 10px; color:#d5dbe4; background:transparent; }
.st-key-navtree button > div { justify-content:flex-start; width:100%; }
.st-key-navtree button p { font-size:14px; display:flex; align-items:center; gap:10px; }
.st-key-navtree button p::before { content:""; width:14px; height:14px; flex:none; border-radius:4px;
  border:1.5px solid #6b7380; }
.st-key-navtree button:hover { background:#1e222b; color:#e9ecf1; }
.st-key-navtree button[kind="secondary"] { background:#2a2410; color:#f5d36b; box-shadow:inset 3px 0 0 #e8b931;
  animation:cg-nav-on .25s ease-out both; }
.st-key-navtree button[kind="secondary"] p { font-weight:600; }
.st-key-navtree button[kind="secondary"] p::before { border-color:#e8b931; }
@keyframes cg-nav-on { from { box-shadow:inset 0 0 0 #e8b931; } }
@media (prefers-reduced-motion: reduce) { .st-key-navtree button[kind="secondary"] { animation:none; } }
.cg-soon { display:flex; align-items:center; gap:10px; min-height:40px; padding:0 10px; color:#6b7380; font-size:14px; }
.cg-soon::before { content:""; width:14px; height:14px; flex:none; border-radius:4px; border:1.5px solid #3a4150; }
.cg-soon span { margin-left:auto; padding:1px 8px; border-radius:99px; background:#2a2410; color:#f5d36b;
  font-size:11px; font-weight:600; }
/* footer */
.cg-user { display:flex; align-items:center; gap:8px; }
.cg-ava { width:28px; height:28px; border-radius:50%; background:#2a2f3a; display:flex; align-items:center;
  justify-content:center; font-weight:700; font-size:12px; color:#e9ecf1; flex:none; }
.cg-user b { display:block; font-size:14px; color:#e9ecf1; line-height:1.2; }
.cg-user small { font-size:12px; color:#a3acba; }
.st-key-cg_side_foot button { min-height:36px; border:1px solid #3a4150; }
</style>"""


def _nav_select(item: str) -> None:
    st.session_state["nav_sel"] = item
    st.session_state["cg_close_menu"] = True   # on a phone, the menu drawer closes after a choice


# On a phone the sidebar is a drawer over the page: close it once a menu item is picked, so the
# chosen page shows at once. Desktop widths (>= 768px) keep their sidebar.
CLOSE_MENU_JS = """<script>
const d = window.parent.document;
if (window.parent.innerWidth < 768) {
  const b = d.querySelector('[data-testid="stSidebar"] [data-testid="stSidebarCollapseButton"] button')
         || d.querySelector('[data-testid="stSidebarCollapseButton"] button');
  if (b) b.click();
}
</script>"""


# The phone bar's menu button: open the sidebar drawer (Streamlit's own button sits in its
# top bar, which phones don't show).
OPEN_MENU_JS = """<script>
const d = window.parent.document;
const b = d.querySelector('[data-testid="stExpandSidebarButton"]')
       || d.querySelector('[data-testid="stSidebarCollapsedControl"] button');
if (b) b.click();
</script>"""

MOBILE_CSS = """<style>
.st-key-cg_mtop, .cg-soon-box { display:none; }
@media (max-width: 767px) {
  header[data-testid="stHeader"] { display:none; }
  [data-testid="stMainBlockContainer"] { padding-top:0 !important; }
  .st-key-cg_mtop { display:flex; position:sticky; top:0; z-index:999; gap:4px; margin:0 -1rem 8px; padding:8px 8px;
                    background:#0f1115; border-bottom:1px solid #2a2f3a; flex-wrap:nowrap; }
  .st-key-cg_mtop > div { width:auto !important; flex:none; }
  .st-key-cg_mtop > div:has(.cg-mt) { flex:1; min-width:0; }
  .st-key-cg_mtop button { width:44px; height:44px; min-height:44px; padding:0; color:#e9ecf1; }
  .st-key-cg_mtop button span[data-testid="stIconMaterial"] { font-size:24px; }
  .st-key-cg_mtop [data-testid="stMarkdownContainer"] { margin-bottom:0; }
  .cg-mt { display:flex; flex-direction:column; align-items:center; line-height:1.25; }
  .cg-mt b { font:600 15px 'JetBrains Mono',monospace; color:#e9ecf1; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:100%; }
  .cg-mt span { font:13px 'JetBrains Mono',monospace; }
  /* the menu drawer: large items, the coming-soon tools as one note */
  .st-key-navtree button { min-height:48px; margin-bottom:6px; border:1px solid #2a2f3a !important; border-radius:12px;
                           background:#171a21; }
  .st-key-navtree button p { font-size:15px; font-weight:600; }
  .st-key-navtree button p::before { display:none; }
  .st-key-navtree button[kind="secondary"] { border-color:#e8b931 !important; box-shadow:none; }
  .cg-soon { display:none; }
  .cg-soon-box { display:block; padding:12px 14px; border:1px dashed #3a4150; border-radius:12px; color:#a3acba; font-size:13px; }
  .cg-soon-box span { margin-right:8px; padding:1px 8px; border-radius:99px; background:#2a2410; color:#f5d36b; font-size:12px; font-weight:600; }
}
</style>"""


def nav_menu() -> tuple[str, str, str]:
    """Flat menu: a small title per tool, its views below it, Gann and BaZi greyed out
    until they are built. Returns (tool label, view key, view label)."""
    sel = st.session_state.setdefault("nav_sel", "tg")
    if sel == "backtest_beta":   # menu item merged into Backtest (its "Candle" unit)
        sel = st.session_state["nav_sel"] = "backtest"
        st.session_state["bt_unit"] = "Candle"
    if not any(v == sel for g in NAV_GROUPS for _, v in g[2]):
        sel = st.session_state["nav_sel"] = "tg"
    with st.container(key="navtree"):
        for group, label, items in NAV_GROUPS:
            st.markdown(f"<div class='cg-nav-h'>{label}</div>", unsafe_allow_html=True)
            for child, view in items:
                st.button(child, key=f"navc_{view}", width="stretch",
                          type="secondary" if sel == view else "tertiary", on_click=_nav_select, args=(view,))
        st.markdown("<div class='cg-nav-h'>Lainnya</div>"
                    + "".join(f"<div class='cg-soon'>{t}<span>Segera</span></div>" for t in SOON_TOOLS)
                    + f"<div class='cg-soon-box'><span>Segera</span>{' dan '.join(SOON_TOOLS)} sedang dibuat.</div>",
                    unsafe_allow_html=True)
    _, tool, items = next(g for g in NAV_GROUPS if any(v == sel for _, v in g[2]))
    return tool, sel, next(child for child, v in items if v == sel)


TG_STRIP_CSS = """<style>
.st-key-cg_tg_strip { background:#171a21; border:1px solid #2a2f3a; border-radius:12px; padding:6px 8px 6px 14px; }
.cg-dot { display:inline-block; width:8px; height:8px; border-radius:50%; background:#e8b931; margin-right:10px; }
.st-key-cg_tg_strip p { font-size:14px; color:#c9d0db; margin:0; }
.st-key-cg_tg_strip [data-testid="stMarkdownContainer"] { margin-bottom:0; }
.st-key-cg_tg_strip button p { color:#e8b931; font-weight:600; }
</style>"""


def tg_backtest_strip(weights: dict | None) -> None:
    """One line above the Calculator: which backtest setting it uses, with a way to the backtest."""
    def go() -> None:
        st.session_state["nav_sel"] = "tg_backtest"
    with st.container(key="cg_tg_strip"):
        st.markdown(TG_STRIP_CSS, unsafe_allow_html=True)
        text, btn = st.columns([5, 1], vertical_alignment="center")
        if weights:
            tol = tol_label(weights.get("tolW") or 0) if weights.get("tolOn") else "OFF"
            msg = (f"Pakai setting terbaik dari backtest **{html_escape(str(weights['label']))}**: "
                   f"±1 {weights.get('unit', 'hari')} = {tol}.")
            label = "Lihat backtest"
        else:
            msg = (f"Belum ada backtest untuk **{html_escape(st.session_state['name'])}**. "
                   "Backtest mencari setting ±1 bar yang paling sering tepat.")
            label = "Jalankan backtest"
        text.markdown(f"<span class='cg-dot'></span>{msg}", unsafe_allow_html=True)
        btn.button(label, key="tg_strip_go", type="tertiary", on_click=go, width="stretch")


MINI_CHART_CSS = """<style>
.st-key-cg_tg_mini { position:relative; gap:0; }
.st-key-cg_tg_mini .st-key-tg_mini_full { position:absolute; right:76px; bottom:34px; z-index:5; width:auto !important; }
.st-key-cg_tg_mini .stButton button { white-space:nowrap;  min-height:32px; padding:4px 12px; background:#1e222bee; border:1px solid #3a4150;
                                      border-radius:8px; color:#e9ecf1; }
.st-key-cg_tg_mini .stButton button:hover { border-color:#e8b931; color:#f5d36b; }
.st-key-cg_tg_mini .stButton button p { font-size:13px; font-weight:600; }
@media (max-width: 640px) { .st-key-cg_tg_mini .st-key-tg_mini_full { right:60px; bottom:30px; } }
</style>"""


def tg_mini_chart(df: pd.DataFrame) -> None:
    """Small chart above the Kalkulator: the last ~90 bars with their swings and the Top 5
    projection lines (the Kalkulator saves those; the chart redraws when they change), and a
    button to the full chart."""
    with st.container(key="cg_tg_mini"):
        st.markdown(MINI_CHART_CSS, unsafe_allow_html=True)
        render_chart(df, st.session_state["name"], compact=True)
        st.button("Buka grafik penuh", key="tg_mini_full", on_click=_nav_select, args=("chart",))


def render_chart_page(df: pd.DataFrame) -> None:
    """The chart on its own page: code, company, market and timeframe as the header, the chart
    (price strip, range buttons and indicator switches are inside it), and the data table."""
    name, market = st.session_state["name"], st.session_state["market"]
    company = ticker_names(tag_db_mtime()).get(f"{name}.csv", "")
    tf = "harian" if is_daily(df) else timeframe_label(bar_timeframe(df["Date"]))
    page_header("Data", html_escape(name), " · ".join(html_escape(x) for x in (company, MARKETS[market], tf) if x))
    render_chart(df, name)
    table = st.expander(f"Tabel data ({idn(len(df), '{:,}')} bar)", key="cg_chart_table", on_change="rerun")
    if table.open:   # built only while open
        with table:
            prices = {c: "{:,.2f}" for c in ("Open", "High", "Low", "Close")}
            # pandas Styler stops at 262,144 cells, so long (intraday) data shows its newest bars only
            shown = df.drop(columns="Tag").iloc[::-1].head(TABLE_MAX_ROWS)
            if len(df) > TABLE_MAX_ROWS:
                st.caption(f"Menampilkan {idn(TABLE_MAX_ROWS, '{:,}')} bar terbaru dari {idn(len(df), '{:,}')} bar.")
            st.dataframe(idn_styler(shown, {**prices, "Volume": "{:,.0f}"}), width="stretch", hide_index=True,
                         column_config={"Date": st.column_config.DatetimeColumn(
                             format="DD/MM/YY" if is_daily(df) else "DD/MM/YY HH:mm")})


def page_header(section: str, title: str, lede: str = "") -> None:
    """Small section label, the page title, and an optional one-line summary."""
    st.markdown(f"<div class='cg-head'><div class='cg-crumb'>{section}</div><div class='cg-title'>{title}</div>"
                + (f"<p class='cg-lede'>{lede}</p>" if lede else "") + "</div>", unsafe_allow_html=True)


def last_price(df: pd.DataFrame) -> tuple[str, str, str]:
    """(last close, its change vs the bar before as "+2,55%", the change's colour)."""
    close = df["Close"]
    last = float(close.iloc[-1])
    chg = (last / float(close.iloc[-2]) - 1) * 100 if len(df) > 1 and close.iloc[-2] else 0.0
    sign = "+" if chg > 0 else ("−" if chg < 0 else "")
    color = "#5fd0c4" if chg > 0 else ("#ff8a87" if chg < 0 else "#a3acba")
    return idn(last, "{:,.0f}" if last >= 1000 else "{:,.2f}"), f"{sign}{idn(abs(chg), '{:,.2f}')}%", color


def phone_bar() -> None:
    """Top bar on phones (hidden from 768px): the menu button, the loaded data and its price,
    and a search button that opens the start screen to change data. Streamlit's own top bar
    is hidden on phones (MOBILE_CSS)."""
    with st.container(key="cg_mtop", horizontal=True, vertical_alignment="center"):
        st.button(":material/menu:", key="m_menu", type="tertiary", help="Buka menu",
                  on_click=lambda: st.session_state.update(cg_open_menu=True))
        if "df" in st.session_state:
            price, chg, color = last_price(st.session_state["df"])
            st.markdown(f"<div class='cg-mt'><b>{html_escape(st.session_state['name'])} · {price}</b>"
                        f"<span style='color:{color}'>{chg}</span></div>", unsafe_allow_html=True)
            st.button(":material/search:", key="m_change", type="tertiary", help="Ganti data",
                      on_click=lambda: st.session_state.update(cg_change_data=True))
        else:
            st.markdown("<div class='cg-mt'><b>ChronoGaze</b></div>", unsafe_allow_html=True)


def data_card(df: pd.DataFrame) -> None:
    """Sidebar card for the loaded data: code, market, last close and its change, bar and
    swing counts, and the button back to the start screen."""
    price, chg_txt, color = last_price(df)
    tf = "1D" if is_daily(df) else timeframe_label(bar_timeframe(df["Date"]))
    counts = df["Tag"].value_counts()
    with st.container(key="cg_datacard"):
        st.markdown(
            f"<div class='cg-dc'><div class='cg-dc-row'><span class='cg-dc-code'>{html_escape(st.session_state['name'])}</span>"
            f"<span class='cg-dc-sub'>{MARKETS[st.session_state['market']]} · {tf}</span></div>"
            f"<div class='cg-dc-row'><span class='cg-dc-px'>{price}</span>"
            f"<span class='cg-dc-chg' style='color:{color}'>{chg_txt}</span></div>"
            f"<div class='cg-dc-sub'>{idn(len(df), '{:,}')} bar · {idn(counts.get(TAG_SWING_HIGH, 0), '{:,}')} swing high"
            f" · {idn(counts.get(TAG_SWING_LOW, 0), '{:,}')} low</div></div>", unsafe_allow_html=True)
        st.button("Ganti data", key="change_data", width="stretch",
                  on_click=lambda: st.session_state.update(cg_change_data=True))


def open_stock_from_calendar() -> None:
    """Callback of the hidden bridge input. A click on an Emiten chip in the Aspect
    Calendar writes "CODE|nonce" into it: download that stock's full daily history
    from Yahoo Finance, load it as the chart data, open Astronomy · Backtest and run it."""
    import re
    code = str(st.session_state.get("cg_bridge_in", "")).split("|")[0].strip().upper()
    # the chart's "Event Backtest" % input sends "BTMIN:65|nonce"
    if m := re.fullmatch(r"BTMIN:(\d+(?:\.\d+)?)", code):
        st.session_state["bt_next_min"] = min(100.0, max(0.0, float(m[1])))
        return
    if not re.fullmatch(r"[A-Z0-9]{2,8}", code):
        return
    if not view_allowed("calendar"):   # the Calendar is not open to this account
        log_activity("Akses ditolak", f"Calendar → {code}")
        return
    loader = show_loader(f"Mengunduh {code} dari Yahoo Finance…")
    try:
        path = download_full_history(code, DATA_DIR)
        tagged = tag_bars(load_ohlc_csv(path))
        CACHE_DIR.mkdir(exist_ok=True)
        tagged.to_csv(CACHE_DIR / f"{path.stem}_tags.csv", index=False)
        prepare_new_data(tagged, path.stem, "ihsg")
    except Exception as exc:
        st.session_state["error"] = f"Gagal download **{code}** dari Yahoo Finance: {exc}"
        return
    finally:
        loader.empty()
    log_activity("Load dari Calendar", f"{path.stem} · IHSG")
    st.session_state.update(df=tagged, name=path.stem, market="ihsg", nav_sel="backtest",
                            bt_unit=BT_UNITS[0])
    st.session_state.pop("error", None)


BRIDGE_CSS = "<style>.st-key-cg_bridge { display:none !important; }</style>"


# Data loaded before the market choice existed: make the user load it again
# rather than guess its market.
if "df" in st.session_state and "market" not in st.session_state:
    del st.session_state["df"]

with st.container(key="cg_busy"):
    st.markdown(BUSY_HTML, unsafe_allow_html=True)

with st.sidebar:
    st.markdown(SIDEBAR_CSS + BRIDGE_CSS + MOBILE_CSS, unsafe_allow_html=True)
    st.markdown("<div class='cg-logo'><span class='cg-orb'></span><b>ChronoGaze</b></div>", unsafe_allow_html=True)
    with st.container(key="cg_bridge"):
        st.text_input("bridge", key="cg_bridge_in", on_change=open_stock_from_calendar,
                      label_visibility="collapsed")
    if "error" in st.session_state:
        st.error(st.session_state["error"])
    if "update_msg" in st.session_state:   # the Yahoo update result: shown once, as a toast
        level, text = st.session_state.pop("update_msg")
        st.toast(text, icon="⚠️" if level in ("warning", "error") else "🔄")

    if "df" in st.session_state:   # before that, the start screen in the main area loads the data
        data_card(st.session_state["df"])
    nav, nav_view, nav_view_label = nav_menu()

    with st.container(key="cg_side_foot"):
        lc, rc = st.columns([3, 2], vertical_alignment="center")
        lc.markdown(f"<div class='cg-user'><span class='cg-ava'>{html_escape(auth_user[:1].upper())}</span>"
                    f"<div><b>{html_escape(auth_user)}</b><small>{version_label()}</small></div></div>",
                    unsafe_allow_html=True)
        rc.button("Keluar", key="logout", on_click=logout, width="stretch")

if st.session_state.get("logged_view") != nav_view:   # one row per menu change, not per rerun
    st.session_state["logged_view"] = nav_view
    log_activity("Buka menu", f"{nav} · {nav_view_label}" if nav_view_label else nav)

# ---------------------------------------------------------------- main
phone_bar()
if st.session_state.pop("cg_open_menu", False):
    with st.container(key="cg_open_menu_js"):
        components.html(OPEN_MENU_JS, height=0)
if st.session_state.pop("cg_close_menu", False):
    with st.container(key="cg_close_menu_js"):
        components.html(CLOSE_MENU_JS, height=0)
changing = "df" in st.session_state and st.session_state.get("cg_change_data")
# Pages that use no price data skip the start screen while nothing is loaded.
DATA_FREE_VIEWS = {"atlas"}
if ("df" not in st.session_state and nav_view not in DATA_FREE_VIEWS) or changing:
    render_start()
    if changing:
        st.button("Batal", key="change_cancel", on_click=lambda: st.session_state.pop("cg_change_data", None))
        st.stop()

# ---------------------------------------------------------------- chosen tool
# keyed by the view, so the fade-in (THEME_CSS) runs on a menu change only
with st.container(key=f"cg_view_{nav_view}"):
    page = TIME_GEOMETRY_PAGE if nav == NAV_TIME_GEOMETRY else ASTRONOMY_PAGE
    if nav_view != "chart":   # the chart page writes its own header (code, company, market)
        page_header(nav, PAGE_TITLES.get(nav_view, nav_view_label),
                    PAGE_LEDES.get(nav_view, "").format(name=html_escape(st.session_state.get("name", "data aktif"))))
    if not view_allowed(nav_view):   # reached without the menu (edited state, old link, role just changed)
        log_activity("Akses ditolak", nav_view)
        st.session_state["nav_sel"] = "tg"
        st.error("Anda tidak punya akses ke halaman ini.")
    elif nav_view == "userlog":
        render_user_log()
    elif nav_view == "accounts":
        render_manage_account()
    elif nav_view == "database":
        render_database()
    elif nav_view in COMING_SOON:
        st.markdown('<div style="display:flex;align-items:center;justify-content:center;min-height:420px">'
                    '<span style="font-size:64px;font-weight:700;letter-spacing:.02em;opacity:.75">Coming Soon</span>'
                    '</div>', unsafe_allow_html=True)
    elif nav_view == "chart":
        if "df" in st.session_state:
            render_chart_page(st.session_state["df"])
    elif nav_view == "tg_backtest":
        render_tg_backtest()
    elif not page.exists():
        st.error(f"File tidak ditemukan: `{page}`")
    elif page == TIME_GEOMETRY_PAGE:
        html = page.read_text(encoding="utf-8")
        # IHSG holidays come from db/ihsg_holidays.csv; the page has no holiday input.
        html = inject_before_first_script(html, load_ihsg_holidays(), "CHRONOGAZE_HOLIDAYS")
        weights = st.session_state.get("tg_weights")
        if weights:
            html = inject_before_first_script(html, weights, "CHRONOGAZE_WEIGHTS")
        st.session_state.pop("tg_weights_notice", None)
        if "df" in st.session_state:
            tg_backtest_strip(weights)
            tg_mini_chart(st.session_state["df"])
        if "df" in st.session_state:
            df = st.session_state["df"]
            market = st.session_state["market"]
            payload = time_geometry_payload(df, st.session_state["name"], market, TG_LAST_N)
            html = inject_before_first_script(html, payload)
            future = (f"candle ke depan mengikuti pola {CANDLE_PATTERN_DAYS} hari bursa terakhir di data"
                      + (", dan libur BEI dari database dilewati." if market == "ihsg" else ", tanpa libur bursa."))
            st.caption(f"Diisi otomatis dari {TG_LAST_N} swing high dan {TG_LAST_N} swing low terakhir "
                       f"**{st.session_state['name']}** · pasar {MARKETS[market]} · timeframe {payload['tf']}"
                       + (" · libur BEI dilewati" if market == "ihsg" else ""))
            how_it_works(f"{TG_LAST_N} swing high dan {TG_LAST_N} swing low terakhir dari **{st.session_state['name']}** "
                       f"sudah diisi ke Calculator (pasar {MARKETS[market]}, timeframe {payload['tf']}), dari "
                       "indikator swing yang sedang aktif di chart (Swing atau Denoised Swing). Isinya ditimpa "
                       "ulang setiap kali data di-load atau indikator swing diubah. Jarak dihitung per candle data "
                       "ini; " + future + (" Format waktu: DD-MM-YY HH:mm." if payload["intraday"] else ""))
        # the layout patch sizes the frame to its content, so the page has no inner scroll bar
        components.html(with_theme(html, TG_THEME) + f"<script>{TG_PATCH_LAYOUT}</script>", height=TOOL_HEIGHT)
    else:
        _, view, height, css = next(v for v in ASTRO_VIEWS if v[1] == nav_view)
        if view == "backtest":
            render_backtest()
        elif view == "atlas":
            render_sky_atlas()
        elif view == "universe":
            show_universe()
        else:
            html = page.read_text(encoding="utf-8")
            with loading("Memuat halaman…", delay=0.6):
                view_html = astronomy_view(html, view, css)
            components.html(view_html, height=height, scrolling=True)
