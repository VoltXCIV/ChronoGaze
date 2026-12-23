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
}
RAISED = "#30334E"           # a surface on a card
GOLD_SOFT, TEAL_SOFT = "#453A26", "#27424F"   # tinted backgrounds for gold and teal text

FONT_URL = "https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&display=swap"
FONT_LINK = f'<link rel="stylesheet" href="{FONT_URL}">'

SCROLLBAR = f"scrollbar-color:{TOKENS['line']} transparent;"
CSS_VARS = (":root{color-scheme:dark;" + SCROLLBAR + "".join(f"--{k}:{v};" for k, v in TOKENS.items())
            + f"--hover:{RAISED};"
            '--sans:"IBM Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif;'
            '--mono:"IBM Plex Mono",ui-monospace,Consolas,monospace;}')

APP_CSS = f"""<style>
[data-testid="stMain"] [data-testid="stMainBlockContainer"] {{ padding-top:4rem; }}   /* just below Streamlit's 60px header */
/* elements that only carry CSS take no room */
[data-testid="stElementContainer"]:has(> .stMarkdown style) {{ position:absolute; }}
/* the chart folds itself by setting --cg-chart-h on the page (modules/chart/chart.html) */
.st-key-cg_chart [data-testid="stElementContainer"] {{ height:auto !important; flex:none !important; }}
.st-key-cg_chart iframe {{ display:block; height:var(--cg-chart-h, 644px) !important; }}
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"],
[data-testid="stBaseButton-primary"]:is(:hover, :focus, :active),
[data-testid="stBaseButton-primaryFormSubmit"]:is(:hover, :focus, :active) {{ color:{TOKENS["on_accent"]}; }}
[data-testid="stBaseButton-primary"] p, [data-testid="stBaseButton-primaryFormSubmit"] p {{ font-weight:600; }}
</style>"""

_PAGE_COLORS = {
    "astronomy": {
        "bg": TOKENS["bg"], "surface": TOKENS["card"], "surface2": RAISED, "line": TOKENS["line"],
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


def page_css(page: str) -> str:
    """<style> that gives a page of modules/ ("astronomy" or "time_geometry") the app's colours, whatever the
    browser's light or dark setting: ":root" three times outranks each of the page's own colour blocks."""
    colors = "".join(f"--{k}:{v};" for k, v in _PAGE_COLORS[page].items())
    return f"<style>:root:root:root{{color-scheme:dark;{SCROLLBAR}{colors}}}</style>"


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two "#RRGGBB" colours, 1 to 21."""
    def luminance(color: str) -> float:
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b_ = (c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in parts)
        return .2126 * r + .7152 * g + .0722 * b_
    low, high = sorted((luminance(a), luminance(b)))
    return (high + .05) / (low + .05)
