"""Small parts the pages are built from inside the workspace panels: tabs, headings, figures, facts and notes.

The texts passed as HTML come from the app itself; anything from a file or a user goes through html.escape first.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from html import escape

import pandas as pd
import streamlit as st

from shared.numfmt import idn
from shared.theme import GOLD_SOFT, RAISED, THIN, TOKENS

PARTS_CSS = f"""<style>
/* ---- tabs and switches: a row of buttons, only the open one is drawn below ---- */
[class*="st-key-cg_tabs_"] {{ gap:2px; flex-wrap:nowrap !important; overflow-x:auto; scrollbar-width:none; border-bottom:1px solid {THIN}; }}
[class*="st-key-cg_tabs_"] > * {{ flex:none; }}
[class*="st-key-cg_tabs_"] button, [class*="st-key-cg_seg_"] button {{ border:0; background:none; min-height:0; white-space:nowrap; color:{TOKENS["muted"]}; }}
[class*="st-key-cg_tabs_"] button {{ padding:7px 11px; border-radius:0; border-bottom:2px solid transparent; }}
[class*="st-key-cg_tabs_"] button p, [class*="st-key-cg_seg_"] button p {{ font-size:13px; font-weight:400 !important; }}
[class*="st-key-cg_tabs_"] button:hover, [class*="st-key-cg_seg_"] button:hover {{ color:{TOKENS["ink"]}; background:{RAISED}; }}
[class*="st-key-cg_tabs_"] button[kind="primary"], [class*="st-key-cg_tabs_"] button[kind="primary"]:is(:hover,:focus,:active) {{
  color:{TOKENS["accent"]}; background:none; border-color:{TOKENS["accent"]}; }}
[class*="st-key-cg_seg_"] {{ gap:0; width:max-content; flex-wrap:nowrap !important; border:1px solid {TOKENS["line"]}; border-radius:6px; overflow:hidden; }}
[class*="st-key-cg_seg_"] button {{ padding:3px 10px; border-radius:0; }}
[class*="st-key-cg_seg_"] button[kind="primary"], [class*="st-key-cg_seg_"] button[kind="primary"]:is(:hover,:focus,:active) {{
  color:{TOKENS["accent"]}; background:{GOLD_SOFT}; }}
/* ---- heading line of a panel, padded body ---- */
[class*="st-key-cg_ph_"] {{ min-height:40px; padding:5px 14px; border-bottom:1px solid {THIN}; justify-content:space-between; align-items:center; gap:10px; }}
[class*="st-key-cg_ph_"] button {{ min-height:0; padding:4px 8px; }} [class*="st-key-cg_ph_"] button p {{ font-size:13px; }}
[class*="st-key-cg_ph_"] > :first-child {{ flex:1 1 0; min-width:0; }}
.cg-h {{ font-size:13.5px; font-weight:600; }}
[class*="st-key-cg_pb_"] {{ padding:12px 14px; gap:12px; }}
[class*="st-key-cg_pb_"] :is(label, input, [data-baseweb="select"], [data-testid="stWidgetLabel"] p) {{ font-size:13px; }}
[class*="st-key-cg_pb_"] [data-testid="stForm"] {{ border:0; padding:0; }}
[class*="st-key-cg_pb_"] [data-testid="stHorizontalBlock"] {{ gap:12px; }}
[data-testid="stMultiSelectTagsContainer"] [data-tag] {{ background:{GOLD_SOFT} !important; color:{TOKENS["ink"]} !important; }}
/* ---- a list of rows with buttons ---- */
[class*="st-key-cg_row_"] {{ padding:7px 14px; border-bottom:1px solid {THIN}; gap:8px; font-variant-numeric:tabular-nums; }}
[class*="st-key-cg_row_"] p {{ font-size:13px; line-height:1.4; }}
[class*="st-key-cg_row_"] button {{ min-height:0; padding:4px 10px; }}
/* ---- text ---- */
.cg-pad {{ padding:10px 14px; }}
.cg-note {{ color:{TOKENS["muted"]}; font-size:12.5px; line-height:1.5; max-width:110ch; }}
.cg-note + .cg-note {{ margin-top:6px; }}
.cg-note b {{ color:{TOKENS["ink"]}; font-weight:500; }}
.cg-ver {{ background:{RAISED}; border-radius:6px; padding:9px 12px; font-size:13px; line-height:1.5; }}
.cg-ver.warn {{ background:{GOLD_SOFT}; }}
.cg-ms {{ display:flex; flex-wrap:wrap; gap:10px 28px; font-variant-numeric:tabular-nums; }}
.cg-ms > div {{ min-width:0; font-size:12px; line-height:1.4; color:{TOKENS["muted"]}; }}
.cg-ms b {{ display:block; font-size:16px; font-weight:600; color:{TOKENS["ink"]}; }}
.cg-ms.two {{ display:grid; grid-template-columns:1fr 1fr; }} .cg-ms.one {{ display:grid; }}
.cg-kv {{ display:grid; grid-template-columns:auto 1fr; gap:5px 16px; font-size:13px; font-variant-numeric:tabular-nums; }}
.cg-kv span {{ color:{TOKENS["muted"]}; }} .cg-kv div {{ text-align:right; }} .cg-kv.wide div {{ text-align:left; color:{TOKENS["muted"]}; }}
.cg-kv.wide span {{ color:{TOKENS["ink"]}; }}
.cg-sec {{ border-top:1px solid {THIN}; padding-top:12px; font-size:13.5px; font-weight:600; }}
.cg-li {{ display:grid; grid-template-columns:minmax(0,1fr) auto; gap:1px 10px; padding:8px 14px; border-bottom:1px solid {THIN}; font-size:13px;
  font-variant-numeric:tabular-nums; }}
.cg-li > :nth-child(even) {{ text-align:right; }}
.cg-au {{ color:{TOKENS["accent"]} !important; }} .cg-tl {{ color:{TOKENS["accent2"]} !important; }} .cg-up {{ color:{TOKENS["up"]} !important; }}
.cg-dn {{ color:{TOKENS["down"]} !important; }} .cg-ev {{ color:{TOKENS["event"]} !important; }} .cg-mu {{ color:{TOKENS["muted"]}; }}
.cg-sm {{ font-size:12px; }} .cg-big {{ font-size:18px; font-weight:600; }}
</style>"""


def opened(key: str, n: int, default: int = 0) -> int:
    """The open tab of tabs(key), also where the tabs themselves are not drawn."""
    i = st.session_state.get(f"tab_{key}", default)
    return i if 0 <= i < n else 0


def tabs(key: str, names: Sequence[str], default: int = 0, kind: str = "tabs") -> int:
    """A row of tabs; returns the open one's index. Only what is open needs to be drawn. kind="seg": a small switch."""
    now = opened(key, len(names), default)

    def choose(i: int) -> None:
        st.session_state[f"tab_{key}"] = i
    with st.container(key=f"cg_{kind}_{key}", horizontal=True):
        for i, name in enumerate(names):
            st.button(name, key=f"{kind}_{key}_{i}", type="primary" if i == now else "secondary", on_click=choose, args=(i,))
    return now


def head(key: str, title: str):
    """The heading line of a panel; returns its container, for buttons at the right end."""
    box = st.container(key=f"cg_ph_{key}", horizontal=True)
    box.markdown(f'<div class="cg-h">{escape(title)}</div>', unsafe_allow_html=True)
    return box


def body(key: str):
    """A padded part of a panel, for inputs and text."""
    return st.container(key=f"cg_pb_{key}")


def html(*parts: str, pad: bool = False) -> None:
    text = "".join(p for p in parts if p)
    if text:
        st.markdown(f'<div class="cg-pad">{text}</div>' if pad else text, unsafe_allow_html=True)


def note(text: str) -> str:
    return f'<div class="cg-note">{text}</div>' if text else ""


def verdict(text: str, warn: bool = False) -> str:
    return f'<div class="cg-ver{" warn" if warn else ""}">{text}</div>'


def section(title: str) -> str:
    return f'<div class="cg-sec">{escape(title)}</div>'


def metrics(items: Iterable[tuple], shape: str = "") -> str:
    """Figures: (name, value[, line below[, gold]]) each. shape: "" in a row, "two" columns or "one"."""
    out = []
    for name, value, *rest in items:
        below, gold = (*rest, "", False)[:2] if len(rest) < 2 else rest
        out.append(f'<div>{name}<b{" class=cg-au" if gold else ""}>{value}</b>{below}</div>')
    return f'<div class="cg-ms {shape}">{"".join(out)}</div>'


def facts(items: Iterable[tuple[str, str]], wide: bool = False) -> str:
    """Name and value pairs under each other; wide: the value is a sentence."""
    return f'<div class="cg-kv{" wide" if wide else ""}">' + "".join(f"<span>{k}</span><div>{v}</div>" for k, v in items) + "</div>"


def signed(text: str, value: float | None) -> str:
    """The text coloured by the sign of its value."""
    return text if not value or pd.isna(value) else f'<span class="cg-{"up" if value > 0 else "dn"}">{text}</span>'


def num(x, fmt: str = "{:,.0f}") -> tuple[str, float | None]:
    """A table cell: the number as the app writes it, and the number to sort by."""
    return ("—", None) if x is None or pd.isna(x) else (idn(x, fmt), float(x))
