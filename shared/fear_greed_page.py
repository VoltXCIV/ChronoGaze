"""The Fear & Greed page: IHSG with the index below it, today's value and its seven parts beside it, history under it."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from shared import fear_greed as fg
from shared import parts, table, workspace
from shared.market_holidays import holidays_version, load_ihsg_holidays
from shared.numfmt import idn
from shared.tag_db import TAG_DB_PATH, load_idx_tags
from shared.theme import CSS_VARS, FONT_LINK, TOKENS

PAGE = Path(__file__).resolve().parent.parent / "modules" / "fear_greed" / "chart.html"
ZONE_COLORS = dict(zip((z for z, _ in fg.ZONES), (TOKENS["down"], "#E59A5C", TOKENS["muted"], "#9CC06E", TOKENS["up"])))
UNITS = {"breadth": ("{:+,.0f}", 1), "volatility": ("{:+,.1f}%", -1)}   # volatility reads as "above its average", so higher = fear
HISTORY_ROWS = 1000
AGO = [("Previous day", 1), ("1 week ago", 5), ("1 month ago", 21), ("1 year ago", 250)]


def data_version(data_dir: Path) -> tuple:
    """Changes when prices or holidays do. An update rewrites the stock files one by one for minutes, so their time counts
    in steps of ten minutes: the page is not calculated again for every file."""
    def when(name: str) -> int:
        path = data_dir / f"{name}.csv"
        return path.stat().st_mtime_ns if path.exists() else 0
    newest = max((f.stat().st_mtime for f in data_dir.glob("*.csv")), default=0)
    return when(fg.INDEX), when(fg.GOLD), when(fg.RUPIAH), int(newest // 600), holidays_version()


@st.cache_data(show_spinner=False, max_entries=1)
def result(data_dir: str, version: tuple) -> tuple[pd.DataFrame, list[dict], int]:
    """(one row per day, what followed each zone, stocks with a price on the last day)."""
    codes = [s["code"] for s in load_idx_tags()] if TAG_DB_PATH.exists() else []
    market = fg.load_market(Path(data_dir), codes, load_ihsg_holidays())
    days = fg.compute(market)
    return days, fg.after_zones(days), int(market["close"].iloc[-1].notna().sum())


def gauge(value: float) -> str:
    """Half a dial with the five zones and a needle."""
    def point(v: float, r: float) -> str:
        a = math.pi * (1 - v / 100)
        return f"{110 + r * math.cos(a):.1f} {108 - r * math.sin(a):.1f}"
    arcs, low = [], 0
    for name, top in fg.ZONES:
        top = min(top, 100)
        arcs.append(f'<path d="M{point(low + .6, 90)} A90 90 0 0 1 {point(top - .6, 90)}" fill="none" stroke="{ZONE_COLORS[name]}" '
                    f'stroke-width="14" opacity="{1 if name == fg.zone(value) else .3}"/>')
        low = top
    name = fg.zone(value)
    return (f'<div style="text-align:center"><svg viewBox="0 0 220 118" width="220" role="img" aria-label="Fear and Greed {value:.0f}, {name}">'
            f'{"".join(arcs)}<path d="M110 108 L{point(value, 72)}" stroke="{TOKENS["ink"]}" stroke-width="3" stroke-linecap="round"/>'
            f'<circle cx="110" cy="108" r="5" fill="{TOKENS["ink"]}"/></svg>'
            f'<div style="font-size:32px;font-weight:600;line-height:1.2">{idn(value, "{:.0f}")}</div>'
            f'<div style="font-size:15px;font-weight:600;color:{ZONE_COLORS[name]}">{name}</div></div>')


def _value(v: float) -> str:
    return "—" if pd.isna(v) else f'{idn(v, "{:.0f}")} <span style="color:{ZONE_COLORS[fg.zone(v)]}">{fg.zone(v)}</span>'


def _reading(key: str, raw: float) -> tuple[str, float | None]:
    fmt, sign = UNITS.get(key, ("{:+,.1f}%", 1))
    return parts.num(raw * sign, fmt)


def _chart(days: pd.DataFrame, lwc_url: str) -> None:
    payload = {"theme": TOKENS, "zones": [{"name": n, "top": t, "color": ZONE_COLORS[n]} for n, t in fg.ZONES],
               "rows": [[f"{d:%Y-%m-%d}", round(p, 2), None if pd.isna(v) else round(v, 1)]
                        for d, p, v in zip(days.index, days["ihsg"], days["index"])]}
    html = (PAGE.read_text(encoding="utf-8").replace("__PAYLOAD__", json.dumps(payload).replace("</", "<\\/"))
            .replace("__FONTS__", FONT_LINK).replace("__THEME__", CSS_VARS).replace("__LWC_URL__", lwc_url))
    components.html(html, height=640)       # the workspace gives the frame its real height


def _side(days: pd.DataFrame, stocks: int) -> None:
    known = days["index"].dropna()
    now, day = known.iloc[-1], known.index[-1]
    parts.head("fg", "Fear & Greed Index, IHSG")
    with workspace.pane("fg_side"):
        with parts.body("fg"):
            parts.html(gauge(now))
            parts.html(parts.facts([("Date", f"{day:%d/%m/%y}")]
                                   + [(name, _value(known.iloc[-1 - n])) for name, n in AGO if len(known) > n]))
        row = days.loc[day]
        table.table("fg_parts", [table.col("Part"), table.col("Score", "bar", "0 = fear, 100 = greed"), table.col("Reading", "num")],
                    [[name, parts.num(row[key]), _reading(key, row[f"{key}_raw"])] for key, (name, _) in fg.PARTS.items()],
                    title="The seven parts", panel=True)
        with parts.body("fg_how"):
            parts.html(parts.section("How it is calculated"))
            parts.html(parts.note(f"The index is the average of the parts. A part's score is its rank within the last {fg.RANK_DAYS} trading days: 80 means "
                                  "greedier than on 80% of them. Gold and the rupiah count with their close of the day before."),
                       *(parts.note(f"<b>{name}</b>: {text}") for name, text in fg.PARTS.values()),
                       parts.note(f"<b>Data</b>: {idn(stocks, '{:,}')} stocks on the last day. Delisted stocks are missing from the past. CNN's put/call ratio "
                                  "and junk bond spread have no Indonesian data; the rupiah and risk appetite take their places."))


def _after(rows: list[dict]) -> None:
    body = []
    for r in rows:
        line = [r["zone"], parts.num(r["days"], "{:,}"), parts.num(r["visits"], "{:,}")]
        for h in (20, 60):
            line += [parts.num(r[h]["mean"], "{:+.1f}%"), parts.num(r[h]["up"], "{:.0f}%")]
        body.append(line)
    table.table("fg_after", [table.col("Zone"), table.col("Days", "num"), table.col("Visits", "num", "Separate times the index entered the zone."),
                             table.col("IHSG after 20 days", "sign"), table.col("Rose", "num"), table.col("IHSG after 60 days", "sign"), table.col("Rose", "num")],
                body, title="What IHSG did after each zone", csv="Fear and Greed zones")
    parts.html(parts.note("Average change after 20 and 60 trading days. Compare each zone with <b>Any day</b>: only the difference says something. "
                          "Days in one visit share most of their outcome, so the number of visits is the real sample size."), pad=True)


def _history(days: pd.DataFrame) -> None:
    shown = days.iloc[::-1].head(HISTORY_ROWS)
    rows = [[(f"{d:%d/%m/%y}", int(d.timestamp())), parts.num(r["index"]), fg.zone(r["index"]) or "—", parts.num(r["ihsg"], "{:,.2f}"),
             *(parts.num(r[key]) for key in fg.PARTS)] for d, r in shown.iterrows()]
    table.table("fg_days", [table.col("Date"), table.col("Index", "num"), table.col("Zone"), table.col("IHSG", "num"),
                            *(table.col(name, "num", text) for name, text in fg.PARTS.values())],
                rows, title=f"The last {idn(len(rows), '{:,}')} trading days", csv="Fear and Greed")


def render(data_dir: Path, lwc_url: str, loading) -> None:
    try:
        with loading("Calculating Fear & Greed…", delay=0.6):
            days, after, stocks = result(str(data_dir), data_version(data_dir))
        problem = "" if len(days) else "There is not enough price data to calculate the index yet."
    except (OSError, ValueError) as exc:      # no ^JKSE file, Tag DB.xlsx open in Excel mid-save, ...
        problem = f"The index can't be calculated: {exc}"
    if problem:
        with workspace.under():
            st.error(problem)
        return
    with workspace.chart():
        _chart(days, lwc_url)
    with workspace.side():
        _side(days, stocks)
    with workspace.under():
        tab = parts.tabs("fg", ["After each zone", "History"])
        with workspace.pane("fg"):
            _history(days) if tab else _after(after)
