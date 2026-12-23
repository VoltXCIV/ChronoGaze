"""One table for the whole app (modules/table): sortable, one selected row, thousands of rows, CSV.

The cells are written in Python in the app's number format; each may bring the plain value it is sorted by. The
selected row lives in st.session_state["sel_<key>"] as the row's id, so it survives new results, and a test or another
part of the app (a click on the chart) can choose a row by setting it.
"""
from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

import streamlit as st

from shared.theme import CSS_VARS, PANEL, TOKENS

PAGE = Path(__file__).resolve().parent.parent / "modules" / "table"


@lru_cache
def _component():
    css = CSS_VARS.replace(":root{", ":host{", 1) + (PAGE / "table.css").read_text(encoding="utf-8")
    return st.components.v2.component("cg_table", html='<div class="cgt"></div>', css=css,
                                      js=(PAGE / "table.js").read_text(encoding="utf-8"))


def col(name: str, kind: str = "", tip: str = "") -> dict:
    """A column. kind: "" text, "num", "sign" (coloured by its sign), "bar" (value 0-100 as a bar), "swing"
    ("High ..." / "Low ..."), "ok" (a star when true), "trend", "mute"."""
    return {"n": name, "k": kind, "t": tip}


def table(key: str, cols: Sequence[dict], rows: Sequence[Sequence], *, title: str = "", info: str = "", csv: str = "",
          pick: bool = False, first: bool = True, ids: Sequence | None = None, more: str = "", extra: Sequence[bool] | None = None,
          empty: str = "", panel: bool = False) -> int | None:
    """Draw a table; returns the index of the selected row (None: no row, or pick=False).

    ids name the rows (default: their position); `first` selects the first row until the user picks one. Rows marked in
    `extra` are only shown after ticking the box labelled `more`. `info` is HTML beside the title. `panel`: it sits in
    the side panel."""
    names = [str(x) for x in (range(len(rows)) if ids is None else ids)]
    state = f"sel_{key}"
    sel = st.session_state.get(state)
    if not pick:
        sel = None
    elif sel not in names:
        shown = [n for i, n in enumerate(names) if not (extra is not None and extra[i])] or names
        sel = shown[0] if first and shown else None

    def picked() -> None:
        st.session_state[state] = st.session_state[f"tbl_{key}"].get("pick")

    clean = [[_cell(c) for c in row] for row in rows]
    with st.container(key=f"cgt{'p' if panel else 'u'}_{key}"):
        _component()(key=f"tbl_{key}", on_pick_change=picked, height="content",
                     data={"title": title, "info": info, "csv": csv, "cols": list(cols), "rows": clean, "ids": names, "pick": pick,
                           "sel": sel, "more": more, "extra": None if extra is None else [bool(x) for x in extra], "empty": empty})
    return names.index(sel) if sel is not None else None


def _cell(c):
    if isinstance(c, (tuple, list)):
        shown, value = c
        value = value.item() if hasattr(value, "item") else value
        return [str(shown), None if value is None or value != value else value]
    return c.item() if hasattr(c, "item") else c


TABLE_CSS = f"""<style>
[class*="st-key-cgtu_"] {{ --bgp:{TOKENS["bg"]}; }} [class*="st-key-cgtp_"] {{ --bgp:{PANEL}; }}
[class*="st-key-cgtu_"], [class*="st-key-cgtp_"] {{ gap:0; }}
</style>"""
