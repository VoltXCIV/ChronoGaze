"""The three-part workspace: its CSS, the starry sky and the owner's logo."""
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
