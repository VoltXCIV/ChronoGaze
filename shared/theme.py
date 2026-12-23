"""The one set of colours of ChronoGaze, for every part that draws something.

Streamlit reads it from .streamlit/config.toml (kept equal by tests/test_theme.py), the chart and the app's own
HTML through CSS_VARS, and the Time Geometry and Astronomy pages through page_css(), which overrides the colours
those pages define for themselves. The app is always dark. Colours: combination 286 of "A Dictionary of Color
Combinations" on a dark navy.
"""
from __future__ import annotations

TOKENS = {
    "bg": "#181A28",         # page
    "card": "#262940",       # cards, sidebar, chart
    "line": "#4F5476",
    "accent": "#FCB315",     # the strongest date, the active menu, primary buttons
    "accent2": "#61BCC1",    # the nearest date, links
    "mark": "#AE5224",       # small highlights, never text
    "up": "#6CC08E",         # price direction only
    "down": "#F07A88",
    "ink": "#EDEDF2",
    "muted": "#ABADBD",
    "on_accent": "#2A1D00",  # text on gold
    "event": "#C79BFF",      # coming backtest events
}
RAISED = "#30334E"           # a surface on a card
GOLD_SOFT, TEAL_SOFT = "#453A26", "#27424F"   # tinted backgrounds for gold and teal text
THIN = "#3A3E5C"             # hairlines inside the workspace
# moving averages on the chart, in the order new lines take them; none looks like a colour with a meaning above
MA_COLORS = ["#5C9DFF", "#FF9A5C", "#F28AD0", "#EDE58A", "#7FE0E8", "#B9BCD0"]
PANEL = "#1F2135"            # the side panel, between page and card

FONT_URL = "https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&display=swap"
FONT_LINK = f'<link rel="stylesheet" href="{FONT_URL}">'

SCROLLBAR = f"scrollbar-color:{TOKENS['line']} transparent;"
CSS_VARS = (":root{color-scheme:dark;" + SCROLLBAR + "".join(f"--{k}:{v};" for k, v in TOKENS.items())
            + f"--hover:{RAISED};--gold_soft:{GOLD_SOFT};--teal_soft:{TEAL_SOFT};--thin:{THIN};--panel:{PANEL};"
            '--sans:"IBM Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif;'
            '--mono:"IBM Plex Mono",ui-monospace,Consolas,monospace;}')

APP_CSS = f"""<style>
/* elements that only carry CSS take no room */
[data-testid="stElementContainer"]:has(> .stMarkdown style) {{ position:absolute; }}
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"],
[data-testid="stBaseButton-primary"]:is(:hover, :focus, :active),
[data-testid="stBaseButton-primaryFormSubmit"]:is(:hover, :focus, :active) {{ color:{TOKENS["on_accent"]}; }}
[data-testid="stBaseButton-primary"] p, [data-testid="stBaseButton-primaryFormSubmit"] p {{ font-weight:600; }}
</style>"""

_PAGE_COLORS = {
    "astronomy": {
        "bg": TOKENS["bg"], "surface": TOKENS["card"], "surface2": RAISED, "line": TOKENS["line"], "thin": THIN, "panel": PANEL,
        "ink": TOKENS["ink"], "muted": TOKENS["muted"], "accent": TOKENS["accent"], "accent-soft": GOLD_SOFT,
        "sun": TOKENS["accent"], "moon": "#C9D1E6", "good": TOKENS["up"], "warn": "#E59A5C", "retro": TOKENS["down"],
        "sky": "#12131F", "sky-ring": "#3A3E5C", "sky-ink": "#B9BCD0", "below": "#1D1F30", "wheel": "#1D1F30",
        "fire": "#E8865C", "earth": "#9CC06E", "air": "#73B2DD", "water": "#8E9BE6",
        "asp-soft": TOKENS["accent2"], "asp-hard": TOKENS["down"],
    },
    # "red" marks swing highs, the best dates and what is switched on; "yel" marks swing lows
    "time_geometry": {
        "bg": TOKENS["bg"], "panel": TOKENS["card"], "panel2": RAISED, "line": TOKENS["line"],
        "ink": TOKENS["ink"], "muted": TOKENS["muted"],
        "red": TOKENS["accent"], "red-ink": TOKENS["accent"], "red-soft": GOLD_SOFT, "on-red": TOKENS["on_accent"],
        "yel": TOKENS["accent2"], "yel-ink": TOKENS["accent2"], "yel-soft": TEAL_SOFT, "on-yel": "#0E2426",
        "hover": RAISED, "focus": TOKENS["accent"], "tip-bg": TOKENS["ink"], "tip-ink": TOKENS["bg"],
    },
}


SIDE_WIDTH = 392             # px, the panel beside the chart
NARROW = 1000                # px, one column below this
# A page of modules/ lies over the whole workspace and leaves the chart's corner free: .ws-under below it, .ws-side beside it.
# --ch is the height of the chart's own box, so the grip and "Hide chart" move the page along. On a narrow screen the page is
# one column under the chart and gives its frame its own height.
_WS_CSS = f"""html {{ height:100%; }}
body.ws {{ margin:0; padding:0; height:100%; display:grid; overflow:hidden; background:none; color:{TOKENS["ink"]}; font:13px/1.45 "IBM Plex Sans",system-ui,sans-serif;
  font-variant-numeric:tabular-nums; grid-template-columns:minmax(0,1fr) {SIDE_WIDTH}px; grid-template-rows:var(--ch,52vh) minmax(0,1fr); }}
.ws-under, .ws-side {{ display:flex; flex-direction:column; min-width:0; min-height:0; overflow:hidden; }}
.ws-under {{ grid-area:2/1; background:{TOKENS["bg"]}; border-top:1px solid {THIN}; }}
.ws-side {{ grid-area:1/2/3/3; background:{PANEL}; border-left:1px solid {THIN}; }}
.ws-tabs {{ display:flex; flex:none; gap:2px; overflow-x:auto; scrollbar-width:none; border-bottom:1px solid {THIN}; }}
.ws-tabs button {{ flex:none; border:0; border-bottom:2px solid transparent; border-radius:0; min-height:0; padding:8px 11px; background:none; color:{TOKENS["muted"]};
  font:inherit; white-space:nowrap; cursor:pointer; }}
.ws-tabs button:hover {{ color:{TOKENS["ink"]}; background:{RAISED}; }}
.ws-tabs button[aria-selected="true"] {{ color:{TOKENS["accent"]}; border-color:{TOKENS["accent"]}; background:none; }}
.ws-head {{ display:flex; flex:none; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:4px 10px; min-height:39px; padding:5px 14px; border-bottom:1px solid {THIN};
  box-sizing:border-box; }}
.ws-head h1, .ws-head h2 {{ margin:0; font-size:13.5px; font-weight:600; letter-spacing:0; text-transform:none; color:{TOKENS["ink"]}; }}
.ws-pane {{ flex:1 1 0; min-height:0; overflow:auto; }}
.ws-pad {{ padding:12px 14px; }}
.ws-note {{ margin:0; max-width:110ch; font-size:12.5px; line-height:1.5; color:{TOKENS["muted"]}; }} .ws-note + .ws-note {{ margin-top:6px; }}
.narrow, .narrow body.ws {{ height:auto; }}
.narrow body.ws {{ display:flex; flex-direction:column; }}
.narrow .ws-side {{ border-left:0; border-top:1px solid {THIN}; }} .narrow .ws-under {{ order:2; }}
.narrow :is(.ws-under, .ws-side, .ws-pane) {{ overflow:visible; flex:none; }}
.narrow :is(button, select, input:not([type="checkbox"])) {{ min-height:40px; }} .narrow label:has(> input[type="checkbox"]) {{ min-height:40px; box-sizing:border-box; }}
.narrow :is(th button, .info) {{ min-height:0; }} .narrow th button {{ padding-block:8px; }}"""
_WS_JS = f"""(function () {{
  let page = null; try {{ page = window.frameElement && parent.document; }} catch (e) {{}}
  const root = document.documentElement, frame = page && window.frameElement;
  let height = 0;
  function fit() {{
    const box = page && page.querySelector('.st-key-cg_chart'), narrow = (page ? parent.innerWidth : innerWidth) <= {NARROW};
    root.classList.toggle('narrow', narrow);
    if (page) root.style.setProperty('--ch', (narrow || !box ? 0 : box.offsetHeight) + 'px');
    if (!frame || !frame.offsetWidth) return;
    const h = narrow ? document.body.offsetHeight : 0;
    if (h === height) return;
    height = h;
    if (h) frame.style.setProperty('height', h + 'px', 'important'); else frame.style.removeProperty('height');
  }}
  document.addEventListener('DOMContentLoaded', () => {{
    fit();
    const seen = new ResizeObserver(fit);
    seen.observe(document.body);
    const box = page && page.querySelector('.st-key-cg_chart');
    if (box) seen.observe(box);
    setTimeout(() => document.querySelectorAll('.narrow .ws-tabs [aria-selected="true"]').forEach(b => {{ b.parentElement.scrollLeft = b.offsetLeft - 12; }}), 300);
    if (page) {{ parent.addEventListener('resize', fit); window.addEventListener('pagehide', () => parent.removeEventListener('resize', fit)); }}
  }});
}})();"""


def page_css(page: str) -> str:
    """What a page of modules/ ("astronomy" or "time_geometry") gets from the app: its colours, whatever the browser's light or
    dark setting (":root" three times outranks each of the page's own colour blocks), and its place in the workspace."""
    colors = "".join(f"--{k}:{v};" for k, v in _PAGE_COLORS[page].items())
    return f"<style>:root:root:root{{color-scheme:dark;{SCROLLBAR}{colors}}}\n{_WS_CSS}</style><script>{_WS_JS}</script>"


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two "#RRGGBB" colours, 1 to 21."""
    def luminance(color: str) -> float:
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b_ = (c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in parts)
        return .2126 * r + .7152 * g + .0722 * b_
    low, high = sorted((luminance(a), luminance(b)))
    return (high + .05) / (low + .05)
