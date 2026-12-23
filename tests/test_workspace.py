"""The three-part workspace: its CSS, the starry sky and the owner's logo."""
import re
from pathlib import Path

import streamlit

from shared import sky, workspace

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
