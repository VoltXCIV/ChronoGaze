"""The page as one workspace: the menu, then the chart, a panel under it and a panel beside it.

Streamlit draws the parts as containers; WORK_CSS places them on one CSS grid, so moving between pages, picking a row
or switching a tab never reloads the chart. The rules rely on the page structure of the Streamlit version pinned in
requirements.txt (tests/test_workspace.py).
"""
from __future__ import annotations

import base64
from functools import lru_cache
from html import escape
from pathlib import Path

import streamlit as st

from shared.theme import GOLD_SOFT, NARROW, PANEL, RAISED, SIDE_WIDTH, THIN, TOKENS

ROOT = Path(__file__).resolve().parent.parent
_PARTS = ".st-key-cg_chart,.st-key-cg_under,.st-key-cg_side,.st-key-cg_tool"
_WRAP = '[data-testid="stLayoutWrapper"],[data-testid="stVerticalBlock"]'

WORK_CSS = f"""<style>
/* ---- page: no scrolling of its own on a laptop, every panel scrolls by itself ---- */
[data-testid="stHeader"], [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stToolbar"] {{ display:none; }}
[data-testid="stMain"] [data-testid="stMainBlockContainer"] {{ padding:0; max-width:none; }}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] {{ height:100dvh; gap:0; flex-wrap:nowrap; }}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > * {{ flex:none; }}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > :has(> .st-key-cg_work) {{ flex:1 1 0; min-height:0; }}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > :has(> :is(.st-key-cg_hidden, .st-key-cg_busy, .st-key-cg_load)) {{ position:absolute; }}
.st-key-cg_hidden {{ position:absolute; width:1px; height:1px; overflow:hidden; opacity:0; pointer-events:none; }}
/* ---- the grid ---- */
.st-key-cg_work {{ display:grid !important; gap:0; height:100%; min-height:0;
  grid-template-columns:minmax(0,1fr) {SIDE_WIDTH}px; grid-template-rows:var(--ch, 52vh) minmax(0,1fr); }}
/* wrappers between the grid and its parts disappear, also the two that a fragment adds */
.st-key-cg_work :is({_WRAP}):not({_PARTS}):has(:is({_PARTS})) {{ display:contents !important; }}
:is({_PARTS}) {{ height:100% !important; align-self:stretch; }}
.st-key-cg_chart {{ grid-area:1/1; z-index:1; min-width:0; overflow:hidden; gap:0; }}
.st-key-cg_under {{ grid-area:2/1; position:relative; overflow:auto; min-width:0; min-height:0; background:{TOKENS["bg"]}; border-top:1px solid {THIN}; }}
.st-key-cg_side {{ grid-area:1/2/3/3; position:relative; overflow:auto; min-width:0; min-height:0; background:{PANEL}; border-left:1px solid {THIN}; }}
.st-key-cg_tool {{ grid-area:1/1/3/3; min-width:0; min-height:0; overflow:hidden; }}
.st-key-cg_work:not(:has(.st-key-cg_side)) .st-key-cg_under {{ grid-column:1/3; }}
.st-key-cg_work:not(:has(.st-key-cg_side)) .st-key-cg_chart {{ grid-column:1/3; }}
.st-key-cg_work:has(.st-key-cg_tool) .st-key-cg_chart {{ grid-column:1; }}
.st-key-cg_work:not(:has(.st-key-cg_chart)) {{ grid-template-rows:0 minmax(0,1fr); }}
.st-key-cg_work:not(:has(.st-key-cg_chart)) .st-key-cg_side {{ grid-row:1/3; }}
:is(.st-key-cg_chart, .st-key-cg_tool) :is([data-testid="stElementContainer"], [data-testid="stIFrame"], iframe) {{ height:100% !important; flex:none !important; }}
:is(.st-key-cg_chart, .st-key-cg_tool) iframe {{ display:block; }}
:is(.st-key-cg_under, .st-key-cg_side) {{ gap:0; flex-wrap:nowrap; scrollbar-color:{TOKENS["line"]} transparent; }}
:is(.st-key-cg_under, .st-key-cg_side) > * {{ flex:none; }}
/* a panel with a pane: only the pane scrolls */
:is(.st-key-cg_under, .st-key-cg_side):has(> * > [class*="st-key-cg_pane_"]) {{ overflow:hidden; }}
:is(.st-key-cg_under, .st-key-cg_side) > :has(> [class*="st-key-cg_pane_"]) {{ flex:1 1 0; min-height:0; }}
[class*="st-key-cg_pane_"] {{ height:100%; overflow:auto; gap:0; flex-wrap:nowrap; scrollbar-color:{TOKENS["line"]} transparent; }}
[class*="st-key-cg_pane_"] > * {{ flex:none; }}
/* a button on the heading line of the table below it, left of its CSV button */
.st-key-cg_work :has(> [class*="st-key-cg_act_"]) {{ position:absolute; right:78px; top:3px; z-index:3; width:auto; }}
[class*="st-key-cg_act_"] button {{ min-height:0; padding:4px 8px; }} [class*="st-key-cg_act_"] button p {{ font-size:13px; }}

/* ---- menu ---- */
.st-key-cg_head {{ position:relative; display:grid !important; grid-template-columns:82px minmax(0,1fr); grid-template-rows:47px 38px; gap:0;
  background:{TOKENS["card"]}; border-bottom:1px solid {THIN}; overflow:hidden; }}
.st-key-cg_head > :has(.cg-logo) {{ grid-area:1/1/3/2; position:static; }}
.st-key-cg_head > :has(> .st-key-cg_groups) {{ grid-area:1/2; z-index:1; }}
.st-key-cg_head > :has(> .st-key-cg_pages) {{ grid-area:2/2; z-index:1; }}
.cg-logo {{ position:absolute; left:6px; top:5px; width:74px; height:74px; }}
.cg-logo img {{ display:block; width:100%; height:100%; }}
.cg-strip {{ position:absolute; right:110px; top:0; width:min(620px, calc(100% - 850px)); height:100%; pointer-events:none;
  mask:linear-gradient(90deg, transparent, #000 22%, #000 88%, transparent); }}
.st-key-cg_groups, .st-key-cg_pages {{ gap:2px; flex-wrap:nowrap !important; align-items:center; overflow-x:auto; scrollbar-width:none; height:100%; }}
.st-key-cg_groups {{ border-bottom:1px solid {THIN}; padding-right:8px; }}
.cg-brand {{ font-size:15px; font-weight:600; color:{TOKENS["accent"]}; padding:0 16px 0 4px; white-space:nowrap; }}
:is(.st-key-cg_groups, .st-key-cg_pages) button {{ border:0; background:none; min-height:0; white-space:nowrap; color:{TOKENS["muted"]}; }}
:is(.st-key-cg_groups, .st-key-cg_pages) button p {{ font-size:13px; }}
:is(.st-key-cg_groups, .st-key-cg_pages) button:hover {{ color:{TOKENS["ink"]}; background:none; }}
.st-key-cg_groups [class*="st-key-navg_"] button {{ height:46px; padding:0 14px; border-radius:0; border-bottom:2px solid transparent; }}
.st-key-cg_groups [class*="st-key-navg_"] button[kind="primary"] {{ color:{TOKENS["ink"]}; border-color:{TOKENS["accent"]}; }}
.st-key-cg_groups [class*="st-key-navg_"] button p {{ font-weight:400; }}
.st-key-cg_groups > :last-child {{ margin-left:auto; }}
.st-key-cg_pages button {{ padding:4px 11px; border-radius:4px; }}
.st-key-cg_pages button:hover {{ background:{RAISED}; }}
.st-key-cg_pages button[kind="primary"], .st-key-cg_pages button[kind="primary"]:hover {{ background:{GOLD_SOFT}; color:{TOKENS["accent"]}; }}
.st-key-cg_pages button[kind="primary"] p {{ font-weight:400; }}
.st-key-cg_pages :is(.st-key-navc_gann, .st-key-navc_bazi) button::after {{ content:"Soon"; margin-left:7px; font-size:11px; color:{TOKENS["muted"]};
  border:1px solid {TOKENS["line"]}; border-radius:4px; padding:0 5px; }}

/* ---- lines above and below the workspace ---- */
.st-key-cg_msgs {{ gap:0; }}
.st-key-cg_msgs [data-testid="stCaptionContainer"] {{ padding:5px 14px; border-bottom:1px solid {THIN}; }}
.st-key-cg_msgs [data-testid="stCaptionContainer"] p {{ font-size:12.5px; }}
.st-key-cg_msgs [data-testid="stAlert"] {{ margin:8px 14px; }}
.cg-stat {{ display:flex; gap:18px; padding:3px 14px; border-top:1px solid {THIN}; color:{TOKENS["muted"]}; font-size:12px; line-height:18px;
  white-space:nowrap; overflow:hidden; }}
[data-testid="stMainBlockContainer"] [data-testid="stMarkdownContainer"] {{ margin-bottom:0; }}

/* ---- a page without data: the logo under the stars ---- */
.cg-night {{ position:relative; display:grid; place-content:center; justify-items:center; height:100%; min-height:420px; overflow:hidden; text-align:center;
  background:radial-gradient(120% 90% at 50% 45%, {TOKENS["card"]}, {TOKENS["bg"]} 62%); }}
.cg-night .cg-sky {{ position:absolute; inset:0; width:100%; height:100%; pointer-events:none; }}
.cg-night > :not(.cg-sky) {{ position:relative; }}
.cg-night b {{ font-size:18px; font-weight:600; }} .cg-night span {{ color:{TOKENS["muted"]}; }}
.st-key-cg_under:has(.cg-night) :is([data-testid="stElementContainer"], .stMarkdown, .stMarkdown > div, [data-testid="stMarkdownContainer"]) {{ height:100%; }}

@media (min-width:{NARROW + 1}px) {{ [data-testid="stMain"] {{ overflow:hidden; }} }}
/* ---- narrow screens: one column, the page scrolls ---- */
@media (max-width:{NARROW}px) {{
  [data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] {{ height:auto; min-height:100dvh; }}
  [data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > :has(> .st-key-cg_work) {{ flex:1 0 auto; }}
  .st-key-cg_work {{ grid-template-columns:minmax(0,1fr); grid-template-rows:var(--ch, 440px) auto auto; height:auto; }}
  :is(.st-key-cg_under, .st-key-cg_side, .st-key-cg_tool) {{ height:auto !important; }}
  .st-key-cg_work .st-key-cg_side {{ grid-area:3/1; border-left:0; border-top:1px solid {THIN}; }}
  .st-key-cg_work .st-key-cg_tool {{ grid-area:2/1; }}
  .st-key-cg_work:not(:has(.st-key-cg_chart)) .st-key-cg_side {{ grid-row:3; }}
  .st-key-cg_work .st-key-cg_under, .st-key-cg_work:not(:has(.st-key-cg_side)) :is(.st-key-cg_under, .st-key-cg_chart) {{ grid-column:1; }}
  .cg-strip {{ display:none; }} .cg-stat {{ flex-wrap:wrap; gap:2px 14px; }}
  .st-key-cg_head {{ position:sticky; top:0; z-index:5; grid-template-columns:68px minmax(0,1fr); grid-template-rows:47px 45px; }}
  /* panels as high as what they hold; only a long list under the chart scrolls by itself */
  :is(.st-key-cg_under, .st-key-cg_side) > :has(> [class*="st-key-cg_pane_"]) {{ flex:none; }}
  .st-key-cg_work [class*="st-key-cg_pane_"] {{ height:auto; }}
  .st-key-cg_under [class*="st-key-cg_pane_"] {{ max-height:62dvh; }}
  .st-key-cg_work [data-testid="stHorizontalBlock"] {{ gap:8px 10px; }}
  .st-key-cg_work [data-testid="stColumn"] {{ flex:1 1 135px; min-width:0; }}
  .st-key-cg_row_head {{ display:none; }}
  /* fingers: 40 px high */
  :is(.st-key-cg_head, .st-key-cg_under, .st-key-cg_side) :is([data-testid^="stBaseButton"], [data-testid="stNumberInputContainer"]) {{ min-height:40px !important; }}
  [class*="st-key-cg_pb_"] label:has(> input[type="checkbox"]) {{ min-height:40px; align-items:center; }}
  .cg-logo {{ left:3px; top:15px; width:62px; height:62px; }}
}}
</style>"""


def work():
    """The workspace; the parts below go inside it."""
    return st.container(key="cg_work")


def chart():
    return st.container(key="cg_chart")


def under():
    """The panel under the chart (the whole width when the page has no side panel)."""
    return st.container(key="cg_under")


def side():
    return st.container(key="cg_side")


def tool():
    """One HTML page as wide as the workspace; it leaves the chart's corner free itself."""
    return st.container(key="cg_tool")


def pane(name: str):
    """The part of a panel that scrolls, under tabs or a heading that stay in place."""
    return st.container(key=f"cg_pane_{name}")


def hidden():
    """What the browser needs but nobody looks at: scripts and the bridge input."""
    return st.container(key="cg_hidden")


@lru_cache
def picture(name: str) -> str:
    """A file of assets/ as a data URI."""
    kind = "png" if name.endswith(".png") else "webp"
    return f"data:image/{kind};base64," + base64.b64encode((ROOT / "assets" / name).read_bytes()).decode()


def night(sky: str, title: str, text: str, size: int = 150) -> str:
    """The owner's logo under the stars, for a page that has nothing to show yet."""
    return (f'<div class="cg-night">{sky}<img src="{picture("logo-dial.webp")}" width="{size}" height="{size}" alt="">'
            f"<b>{escape(title)}</b><span>{escape(text)}</span></div>")
