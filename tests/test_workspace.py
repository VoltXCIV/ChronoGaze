"""The three-part workspace: its CSS, the starry sky and the owner's logo."""
import math
import re
from pathlib import Path

import streamlit

from shared import sky, workspace
from shared.theme import page_css

ROOT = Path(__file__).resolve().parent.parent


def test_streamlit_is_the_version_the_layout_was_made_for():
    """The grid sits on Streamlit's own page structure; look at every page again before raising this."""
    pinned = re.search(r"^streamlit==(.+)$", (ROOT / "requirements.txt").read_text(), re.M)[1].strip()
    assert pinned == streamlit.__version__ == "1.67.0"


def test_every_part_has_a_place_in_the_grid():
    for part in ("cg_chart", "cg_under", "cg_side", "cg_tool"):
        assert re.search(rf"\.st-key-{part}[^{{]*{{[^}}]*grid-area", workspace.WORK_CSS), part


def test_sky_draws_the_real_constellations():
    svg = sky.sky_svg(400, 300, [("orion", 200, 150, 120)], seed=3, stars=20)
    assert svg.startswith("<svg") and "cg-sky" in svg
    assert svg.count("<circle") == 20
    assert svg.count("<path") == len(sky.CONSTELLATIONS["orion"]["stars"]) + len(sky.CONSTELLATIONS["orion"]["lines"])
    assert svg == sky.sky_svg(400, 300, [("orion", 200, 150, 120)], seed=3, stars=20)      # the same sky on every run


def test_logo_files():
    for name in ("logo-dial.webp", "logo-small.webp", "logo-icon.png"):
        assert (ROOT / "assets" / name).stat().st_size < 120_000, name
        assert workspace.picture(name).startswith("data:image/")


DATES_PAGE = (ROOT / "modules" / "time_geometry" / "index.html").read_text(encoding="utf-8")


def test_vibrational_dates_page_fills_the_workspace_and_keeps_every_input():
    assert '<body class="ws">' in DATES_PAGE and 'class="ws-under"' in DATES_PAGE and 'class="ws-side"' in DATES_PAGE
    ids = re.findall(r'\bid="([\w-]+)"', DATES_PAGE)
    assert len(ids) == len(set(ids))
    kept = {"mkIhsg", "mkGlobal", "wkOn", "wkHint", "holidays", "holStat", "fchips", "tolOn", "tolW", "crossOn", "crossW", "recency", "list-high",
            "list-low", "msg-high", "msg-low", "int-high", "int-low", "res-high", "res-low", "stat-high", "stat-low", "top5-list", "savedAt", "picker",
            "why-list", "onboard"}
    assert kept - set(ids) == set()
    assert "hits:hitCount(r)" in DATES_PAGE and "cg.cursor" in DATES_PAGE      # the chart's tooltip and its day line


def test_tool_page_leaves_the_corner_of_the_chart_free():
    css = page_css("time_geometry")
    assert re.search(r"body\.ws ?\{[^}]*var\(--ch", css) and f"{workspace.SIDE_WIDTH}px" in css


ASTRONOMY = ROOT / "modules" / "astronomy"
ASTRO_FILES = {"index.html": "calculator seeker", "patch_aspect_calendar.js": "calendar", "patch_retrograde.js": "retrograde"}


def test_every_astronomy_page_fills_both_panels():
    for name, views in ASTRO_FILES.items():
        page = (ASTRONOMY / name).read_text(encoding="utf-8")
        for view in views.split():
            assert re.search(rf'class="ws-under" data-page="{view}"', page), view
            assert re.search(rf'class="ws-side" data-page="{view}"', page), view
    assert re.search(r'<body class="ws"', (ASTRONOMY / "index.html").read_text(encoding="utf-8"))


def test_astronomy_pages_keep_every_input_and_result():
    kept = {"index.html": {"city", "lat", "lon", "tz", "dt", "now", "live", "gps", "status", "minorBtn", "aspects", "orbNote", "phases", "moonExtra",
                           "events", "skStart", "skEnd", "skA", "skAsp", "skB", "skOrb", "skGo", "seekMsg", "seekResults", "seekNote"},
            "patch_aspect_calendar.js": {"acDate", "acDateBtn", "acDateTxt", "acMonth", "acMonthBtn", "acMonthTxt", "acCal", "acTz"},
            "patch_retrograde.js": {"rtStart", "rtEnd", "rtMsg", "rtResults"}}
    for name, ids in kept.items():
        found = re.findall(r'\bid="([\w-]+)"', (ASTRONOMY / name).read_text(encoding="utf-8"))
        assert len(found) == len(set(found)), name
        assert ids - set(found) == set(), name


def test_a_day_or_period_chosen_on_an_astronomy_page_shows_on_the_chart():
    page, calendar, retro = ((ASTRONOMY / n).read_text(encoding="utf-8") for n in ASTRO_FILES)
    chart = (ROOT / "modules" / "chart" / "chart.html").read_text(encoding="utf-8")
    assert "'cg.focus'" in page and "CG.mark(" in page and "CG.mark(" in retro
    assert "'cg.cursor'" in calendar
    assert ".future" in chart                                   # periods after the last candle have a place too


def test_buttons_are_large_enough_to_touch_on_a_phone():
    """Narrow screens: 40 px for menus, tabs, buttons and inputs, in the app, the HTML pages, the chart and the tables."""
    from shared import theme, workspace
    root = Path(__file__).resolve().parent.parent
    phone = workspace.WORK_CSS.split(f"@media (max-width:{theme.NARROW}px)")[1]
    assert "max-height:62dvh" in phone                          # the list scrolls, its details stay near below it
    assert "min-height:40px" in phone and "grid-template-rows:var(--ch, 440px)" in phone
    assert ".narrow :is(button, select, input" in theme.page_css("astronomy") and "min-height:40px" in theme.page_css("astronomy")
    chart = (root / "modules/chart/chart.html").read_text(encoding="utf-8").split("@media (max-width:700px)")[1]
    assert "min-height:40px" in chart
    assert f"@media (max-width:{theme.NARROW}px)" in (root / "modules/table/table.css").read_text(encoding="utf-8")


def test_login_sky_turns_and_never_runs_empty():
    """The constellations circle the logo; whatever the angle, some are in view and none touches the logo or the form."""
    from shared import auth
    moving, still = sky.full_sky(moving=True), sky.full_sky()
    assert 'class="cg-turn"' in moving and "cg-turn" not in still          # the "coming soon" pages stay as they are
    assert re.search(r"\.cg-turn[^{]*\{[^}]*animation:cg-turn \d+s linear infinite", auth.LOGIN_CSS)
    assert re.search(r"prefers-reduced-motion:reduce\)[^@]*animation:none", auth.LOGIN_CSS)
    (cx, cy), placed = sky.CENTRE, sky.FULL + sky.AROUND
    assert {p[0] for p in placed} == set(sky.CONSTELLATIONS) and len(placed) == len(sky.CONSTELLATIONS)
    for name, x, y, width in sky.AROUND:                                   # these start outside the picture
        assert y + width / 2 < 0 or y - width / 2 > 780, name
    for name, x, y, width in placed:                                       # the logo and the name reach 250 from the centre
        assert math.hypot(x - cx, y - cy) - width / 2 > 250, name
    for angle in range(0, 360, 5):
        seen = 0
        for _, x, y, _ in placed:
            r, a = math.hypot(x - cx, y - cy), math.atan2(y - cy, x - cx) - math.radians(angle)
            px, py = cx + r * math.cos(a), cy + r * math.sin(a)
            seen += 0 < px < 1440 and 0 < py < 780
        assert seen >= 3, angle
