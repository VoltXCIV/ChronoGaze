import re
import tomllib
from pathlib import Path

import pytest

from shared.theme import CSS_VARS, TOKENS, contrast, page_css

ROOT = Path(__file__).resolve().parent.parent


def test_contrast_formula():
    assert contrast("#000000", "#FFFFFF") == pytest.approx(21)
    assert contrast("#777777", "#777777") == pytest.approx(1)


@pytest.mark.parametrize("bg", ["bg", "card"])
@pytest.mark.parametrize("fg", ["ink", "muted", "accent", "accent2", "up", "down"])
def test_text_is_readable_everywhere(fg, bg):
    assert contrast(TOKENS[fg], TOKENS[bg]) >= 4.5


def test_text_on_gold_is_readable():
    assert contrast(TOKENS["on_accent"], TOKENS["accent"]) >= 4.5


def test_streamlit_theme_matches_tokens():
    config = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    theme = config["theme"]
    assert theme["base"] == "dark"
    assert [theme[k].upper() for k in ("primaryColor", "backgroundColor", "secondaryBackgroundColor", "textColor")] == \
        [TOKENS[k] for k in ("accent", "bg", "card", "ink")]
    assert theme["sidebar"]["backgroundColor"].upper() == TOKENS["card"]
    assert config["client"]["toolbarMode"] == "minimal"      # no Deploy button and no light/dark choice


@pytest.mark.parametrize("page", ["astronomy", "time_geometry"])
def test_page_css_sets_every_color_of_the_page(page):
    html = (ROOT / "modules" / page / "index.html").read_text(encoding="utf-8")
    dark = re.search(r':root\[data-theme="dark"\]\s*\{(.*?)\}', html, re.S)[1]
    names = re.findall(r"(--[\w-]+)\s*:\s*#", dark)
    assert len(names) > 10
    css = page_css(page)
    assert [n for n in names if f"{n}:" not in css] == []
    assert "color-scheme:dark" in css


@pytest.mark.parametrize("page, pairs", [
    ("astronomy", [("ink", "surface"), ("muted", "surface"), ("muted", "surface2"), ("accent", "accent-soft"), ("sky-ink", "sky")]),
    ("time_geometry", [("ink", "panel"), ("muted", "panel"), ("muted", "panel2"), ("red-ink", "red-soft"), ("yel-ink", "yel-soft"),
                       ("on-red", "red"), ("on-yel", "yel"), ("tip-ink", "tip-bg")])])
def test_page_text_is_readable(page, pairs):
    values = dict(re.findall(r"--([\w-]+):(#[0-9A-Fa-f]{6})", page_css(page)))
    assert [(f, b) for f, b in pairs if contrast(values[f], values[b]) < 4.5] == []


def test_chart_has_no_colors_of_its_own():
    """The chart takes its colours from the theme; only the event violet and the swing-low blue are its own."""
    html = (ROOT / "modules" / "chart" / "chart.html").read_text(encoding="utf-8")
    assert "__THEME__" in html
    assert set(re.findall(r"#[0-9a-fA-F]{6}\b", html)) <= {"#c77dff", "#2196f3"}
    used = set(re.findall(r"var\(--([\w-]+)\)", html)) - {"bar"}      # a height
    assert [u for u in used if f"--{u}:" not in CSS_VARS] == []
