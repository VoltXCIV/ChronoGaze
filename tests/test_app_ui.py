"""The whole app, run headless with Streamlit's AppTest. No network, and nothing written to db/."""
import json
import math
import re
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from shared import activity_log, auth, backtest, csv_loader, fear_greed_store, price_update, tg_backtest

ROOT = Path(__file__).resolve().parent.parent
MENU = {"Time Geometry": {"tg": "Vibrational Dates", "tg_backtest": "Weight Backtest"},
        "Astronomy": {"calendar": "Calendar", "seeker": "Aspect Seeker", "retrograde": "Retrograde", "backtest": "Event Backtest",
                      "combo": "Combo Backtest", "universe": "Universe Backtest", "calculator": "Sky Calculator"},
        "Market": {"feargreed": "Fear & Greed"},
        "More": {"gann": "Gann", "bazi": "BaZi"},
        "Administrator": {"userlog": "User Log", "accounts": "Accounts", "database": "Database", "holidays": "Holidays"}}


@pytest.fixture
def app(monkeypatch, tmp_path):
    """app(role) -> the app for a signed-in account of that role, not run yet. Unless backtests=True, files are cut to
    their last 1,500 bars and the two backtests every load runs are left out (they have tests of their own)."""
    monkeypatch.setenv("CHRONOGAZE_NO_SCHEDULER", "1")
    monkeypatch.setattr(activity_log, "DB_PATH", tmp_path / "user_log.sqlite")
    monkeypatch.setattr(backtest, "save_run", lambda *a, **k: 1)
    monkeypatch.setattr(price_update, "update_price_file",
                        lambda path, **k: price_update.UpdateResult("up_to_date", "", "already up to date"))
    roles = {}
    monkeypatch.setattr(auth, "_load_roles", lambda path=None: roles)

    read = csv_loader.load_ohlc_csv

    def too_short(*args, **kwargs):
        raise ValueError("left out in this test")

    def make(role=auth.ROLE_ADMIN, backtests=False) -> AppTest:
        roles["tester"] = {"role": role}
        if not backtests:
            monkeypatch.setattr(backtest, "run_backtest", too_short)
            monkeypatch.setattr(tg_backtest, "run_tg_backtest", too_short)
            monkeypatch.setattr(csv_loader, "load_ohlc_csv", lambda source: read(source).tail(1500).reset_index(drop=True))
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        at.session_state["auth_user"] = "tester"
        return at
    return make


def groups(at):
    return [b.label for b in at.button if (b.key or "").startswith("navg_")]


def pages(at):
    return {b.key[5:]: b.label for b in at.button if (b.key or "").startswith("navc_")}


def go(at, view):
    """Open a page the way a user does: its group in the first row, then the page in the second."""
    group = next(i for i, name in enumerate(groups(at)) if view in MENU[name])
    click(at, f"navg_{group}")
    return click(at, f"navc_{view}")


def click(at, key):
    return at.button(key=key).click().run()


def send(at, message):
    """What the chart and the Calendar do: write "message|nonce" into the hidden bridge input."""
    return at.text_input(key="cg_bridge_in").set_value(f"{message}|{id(object())}").run()


def loaded(at):
    return at.session_state["name"], at.session_state["market"]


def chart_page(at):
    return next((e.proto.srcdoc for e in at.get("iframe") if "ChronoGaze main chart" in e.proto.srcdoc), None)


def has_chart(at):
    return chart_page(at) is not None


def blocks(at, key):
    """Containers of the page with this key (they become the CSS class st-key-<key>)."""
    found = []

    def walk(block):
        for child in getattr(block, "children", {}).values():
            if key in str(getattr(child.proto, "id", "")).split("-"):
                found.append(child)
            walk(child)
    walk(at.main)
    return found


def test_login_page_shows_only_the_form(app):
    at = app()
    del at.session_state["auth_user"]
    at.run()
    assert not at.exception and not groups(at)
    assert [t.label for t in at.text_input if t.key != "cg_dev_in"] == ["Username", "Password"]
    assert [b.label for b in at.button] == ["Log in"]
    assert any('class="cg-sky' in m.value and 'class="cg-login"' in m.value for m in at.markdown)


def test_menu_names(app):
    at = app().run()
    assert not at.exception
    assert groups(at) == list(MENU)
    for i, name in enumerate(MENU):
        click(at, f"navg_{i}")
        assert not at.exception, name
        assert pages(at) == MENU[name]


def test_user_role_has_no_calendar_and_no_admin(app):
    at = app(auth.ROLE_USER).run()
    assert not at.exception
    assert groups(at) == list(MENU)[:4]
    click(at, "navg_1")
    assert pages(at) == {k: v for k, v in MENU["Astronomy"].items() if k != "calendar"}


def test_a_group_reopens_the_page_last_used_in_it(app):
    at = go(app().run(), "combo")
    click(at, "navg_0")
    assert at.session_state["nav_sel"] == "tg"
    click(at, "navg_1")
    assert at.session_state["nav_sel"] == "combo"


def test_chart_is_the_same_frame_on_every_page(app):
    at = app().run()
    first = chart_page(at)
    for view in [v for g in ("Time Geometry", "Astronomy") for v in MENU[g]]:
        go(at, view)
        assert not at.exception, view
        assert chart_page(at) == first, view


def test_nothing_moves_the_chart_on_the_page(app):
    """Streamlit keeps a frame alive by its place in the page. A loader or a message must not change that place, or
    the chart loads again and loses its zoom."""
    at = app().run()

    def place():
        return [getattr(b, "key", None) or type(b).__name__ for b in at.main.children.values()]
    first = place()
    at.run()
    assert place() == first                                     # the first run also showed a loader
    send(at, "LOAD:BBCA")
    assert place() == first and loaded(at) == ("BBCA", "ihsg")
    go(at, "seeker")
    assert place() == first


def tables(at):
    """{key: what the browser gets} of every table on the page (shared/table.py)."""
    found = {}
    for e in at.get("bidi_component"):
        d = json.loads(e.proto.json) if e.proto.json else {}
        if "cols" in d:
            found[re.search(r"tbl_(\w+)", e.proto.id)[1]] = d
    return found


def names(tab):
    return [c["n"] for c in tab["cols"]]


def state_sent(at):
    """What the page under the chart last told the chart."""
    page = [e.proto.srcdoc for e in at.get("iframe") if "'cg.focus'" in e.proto.srcdoc and "ChronoGaze main chart" not in e.proto.srcdoc][-1]
    return json.loads(json.loads(re.search(r"setItem\('cg\.focus', (\".*\")\)", page)[1]))


def test_price_data_opens_under_the_chart(app):
    at = send(app().run(), "PX")
    assert not at.exception
    prices, df = tables(at)["prices"], at.session_state["df"]
    assert names(prices) == ["Date", "Open", "High", "Low", "Close", "Volume"]
    assert len(prices["rows"]) == len(df)                       # every bar, the newest first
    assert prices["rows"][0][0][0] == f"{df['Date'].iloc[-1]:%d/%m/%y}" and prices["rows"][0][4][1] == df["Close"].iloc[-1]
    assert has_chart(at)
    go(at, "combo")
    assert "prices" not in tables(at)


def test_the_limit_of_next_events_does_not_reload_the_chart(app):
    at = app().run()
    first = chart_page(at)
    assert state_sent(at)["min"] == 70
    send(at, "BTMIN:62.5")
    assert chart_page(at) == first and state_sent(at)["min"] == 62.5


def test_status_line(app):
    at = app().run()
    line = next(m.value for m in at.markdown if 'class="cg-stat"' in m.value)
    assert "Data to " in line and "Next update " in line and "BEI holidays skipped" in line
    line = next(m.value for m in send(at, "LOAD:EURUSD=X").markdown if 'class="cg-stat"' in m.value)
    assert "BEI holidays" not in line


def test_sky_only_where_there_is_no_data(app):
    """Stars are dots: next to candles or in a table they would read as data."""
    at = app().run()

    def skies():
        return [m.value for m in at.markdown if '<svg class="cg-sky' in m.value]
    assert len(skies()) == 1 and "cg-strip" in skies()[0]        # only the quiet end of the menu rows
    go(at, "gann")
    assert any('class="cg-night"' in m for m in skies())


def test_admin_and_soon_pages_have_no_chart(app):
    at = app().run()
    assert has_chart(at)
    for view in ("userlog", "accounts", "database", "holidays", "feargreed", "gann", "bazi"):
        go(at, view)
        assert not at.exception, view
        assert not has_chart(at), view
    go(at, "tg")
    assert has_chart(at)


def test_fear_greed_page_is_open_to_every_role(app):
    at = go(app(auth.ROLE_USER).run(), "feargreed")
    assert not at.exception and not at.error
    page = next(e.proto.srcdoc for e in at.get("iframe") if "Fear & Greed chart" in e.proto.srcdoc)
    assert "__" not in re.sub(r"\w*__proto__\w*", "", page.split("<script>", 1)[1])      # every placeholder is filled in
    assert any("Fear and Greed" in m.value and "<svg" in m.value for m in at.markdown)
    click(at, "tabs_fg_1")
    assert not at.exception


def test_fear_greed_under_the_candles_of_indonesian_tickers_only(app, monkeypatch):
    saved = pd.Series(40., index=pd.bdate_range("2026-01-01", "2026-12-31"))
    monkeypatch.setattr(fear_greed_store, "last_index", lambda data_dir: saved)

    def values(at):
        text = chart_page(at)
        return json.JSONDecoder().raw_decode(text, text.index("const data = ") + len("const data = "))[0]["fearGreed"]
    at = app().run()
    assert values(at)[-1] == 40 and values(at)[0] is None
    assert values(send(at, "LOAD:EURUSD=X")) is None


def test_first_page_loads_jkse_with_its_backtests(app):
    at = app(backtests=True).run()
    assert not at.exception
    assert loaded(at) == ("^JKSE", "ihsg")
    assert has_chart(at)
    assert at.session_state["backtest"]["name"] == "^JKSE" and at.session_state["tg_weights"]["label"].startswith("^JKSE")


@pytest.mark.parametrize("ticker, market", [("BBCA", "ihsg"), ("EURUSD=X", "global"), ("CL1!", "global"), ("BTC-USD", "global")])
def test_pick_from_chart_label(app, ticker, market):
    at = send(app().run(), f"LOAD:{ticker}")
    assert not at.exception
    assert loaded(at) == (ticker, market)


@pytest.mark.parametrize("bad", ["LOAD:NOPE", "LOAD:../db/users", "LOAD:", "HELLO WORLD"])
def test_unknown_message_is_ignored(app, bad):
    at = send(app().run(), bad)
    assert not at.exception
    assert loaded(at) == ("^JKSE", "ihsg")


def test_price_update_failure_keeps_saved_data(app, monkeypatch):
    at = app().run()
    assert not at.toast

    def offline(*args, **kwargs):
        raise RuntimeError("no connection")
    monkeypatch.setattr(price_update, "update_price_file", offline)
    send(at.run(), "LOAD:BBCA")          # run: a callback uses the functions of the run before it
    assert not at.exception
    assert loaded(at) == ("BBCA", "ihsg")
    assert "saved data" in at.toast[0].value


def test_unreadable_file_keeps_the_chart_that_was_open(app, monkeypatch):
    at = app().run()

    def broken(*args, **kwargs):
        raise ValueError("no Close column")
    monkeypatch.setattr(csv_loader, "load_ohlc_csv", broken)
    send(at.run(), "LOAD:BBCA")
    assert not at.exception
    assert loaded(at) == ("^JKSE", "ihsg")
    assert "BBCA" in at.error[0].value


def test_file_without_a_known_market_asks_for_it(app, monkeypatch):
    from shared import tickers
    real = tickers.ticker_list
    monkeypatch.setattr(tickers, "ticker_list", lambda *a: [{**r, "market": None} if r["id"] == "BBCA" else r for r in real(*a)])
    st.cache_data.clear()                # the app keeps the ticker list between runs
    try:
        at = send(app().run(), "LOAD:BBCA")
        assert loaded(at) == ("^JKSE", "ihsg")
        at = click(at, "pick_load")
        assert [e.value for e in at.error] == ["Choose IHSG or Global first."]
        at.radio(key="pick_market").set_value("ihsg")
        at = click(at, "pick_load")
    finally:
        st.cache_data.clear()
    assert loaded(at) == ("BBCA", "ihsg") and "dialog" not in at.session_state


def test_calendar_click_still_opens_event_backtest(app):
    at = send(app().run(), "BBCA")
    assert not at.exception
    assert loaded(at) == ("BBCA", "ihsg")
    assert at.session_state["nav_sel"] == "backtest"


def test_timeframe_button_still_works(app):
    at = send(app().run(), "TF:W")
    assert not at.exception
    assert at.session_state["chart_tf"] == "W" and len(at.session_state["df"]) < 400     # 1,500 days in weeks


def test_page_without_any_data_offers_a_ticker(app, monkeypatch):
    from shared import tickers
    monkeypatch.setattr(tickers, "find_ticker", lambda rows, ticker: None)
    at = app().run()
    assert not at.exception
    assert not has_chart(at)
    assert at.selectbox(key="first_pick").label == "Ticker"


# ---------------- upload ----------------
def price_csv() -> bytes:
    """Every weekday of 2025-2026 until October, BEI holidays such as Monday 17 Aug 2026 included."""
    days = pd.bdate_range("2025-01-01", "2026-10-01")
    close = [1000 + 80 * math.sin(i / 7) + i for i in range(len(days))]
    rows = [f"{d:%Y-%m-%d},{c - 3:.1f},{c + 9:.1f},{c - 9:.1f},{c:.1f},1000" for d, c in zip(days, close)]
    return "\n".join(["Date,Open,High,Low,Close,Volume", *rows]).encode()


def upload(at, name, content, market=None):
    """Fill in the upload dialog and press its button."""
    send(at, "UPLOAD")
    if content is not None:
        at.file_uploader(key="up_file").set_value((name, content, "text/csv"))
    if market:
        at.radio(key="up_market").set_value(market)
    return click(at, "up_load")


def shows(at, day):
    return pd.Timestamp(day) in set(at.session_state["df"]["Date"])


def test_upload_dialog_has_no_market_chosen(app):
    at = send(app().run(), "UPLOAD")
    assert at.radio(key="up_market").value is None
    assert at.radio(key="up_market").options == ["IHSG", "Global"]


def test_upload_needs_a_file(app):
    at = upload(app().run(), "", None, "global")
    assert [e.value for e in at.error] == ["Choose a CSV file first."]


def test_upload_needs_a_market(app):
    at = upload(app().run(), "MY.csv", price_csv())
    assert [e.value for e in at.error] == ["Choose IHSG or Global first."]
    assert loaded(at) == ("^JKSE", "ihsg")


def test_bad_csv_keeps_the_old_chart(app):
    at = upload(app().run(), "X.csv", b"not,a,price\n1,2,3", "global")
    assert [e.value[:18] for e in at.error] == ["Couldn't read X.cs"]
    assert loaded(at) == ("^JKSE", "ihsg") and not at.session_state["uploaded"]


def test_upload_loads_as_global_and_is_not_saved(app):
    at = upload(app().run(), "MY.csv", price_csv(), "global")
    assert not at.exception and not at.error
    assert loaded(at) == ("MY", "global") and at.session_state["uploaded"]
    assert "dialog" not in at.session_state and not (ROOT / "data" / "MY.csv").exists()
    assert shows(at, "2026-08-17")


def test_upload_loads_as_ihsg_without_bei_holidays(app):
    at = upload(app().run(), "MY.csv", price_csv(), "ihsg")
    assert loaded(at) == ("MY", "ihsg")
    assert shows(at, "2026-08-18") and not shows(at, "2026-08-17")


def test_the_chosen_market_wins_over_the_database(app):
    """BBCA is an Indonesian ticker in the database; an uploaded BBCA.csv follows the choice in the dialog."""
    at = upload(app().run(), "BBCA.csv", price_csv(), "global")
    assert loaded(at) == ("BBCA", "global") and shows(at, "2026-08-17")


def test_upload_shows_the_file_and_not_the_timeframe_picked_before(app):
    at = send(app().run(), "TF:W")
    at = upload(at, "MY.csv", price_csv(), "global")
    assert len(at.session_state["df"]) > 400 and at.session_state["chart_tf"] == ""


def test_choosing_a_ticker_ends_the_upload(app):
    at = upload(app().run(), "BBCA.csv", price_csv(), "global")
    at = send(at, "LOAD:BBCA")
    assert loaded(at) == ("BBCA", "ihsg") and not at.session_state["uploaded"]



def test_chart_label_tells_the_market_of_an_uploaded_file(app):
    at = upload(app().run(), "MY.csv", price_csv(), "global")
    page = next(e.proto.srcdoc for e in at.get("iframe") if "ChronoGaze main chart" in e.proto.srcdoc)
    assert '"uploaded": "Global"' in page


# ---- pages that fill both panels -------------------------------------------------------------------------------
def grid(at, title):
    """The table whose CSV name ends with this, or that has this key: (columns, rows)."""
    t = next(t for t in tables(at).values() if t["csv"].endswith(title))
    return [c["n"] for c in t["cols"]], t["rows"]


def words(at):
    """All text of the page that is not inside a table."""
    return " ".join(m.value for m in at.markdown)


def test_event_page_keeps_everything(app):
    at = go(app(backtests=True).run(), "backtest")
    assert not at.exception
    r = at.session_state["backtest"]["result"]
    cols, rows = grid(at, "events")
    assert len(cols) == 11 and len(rows) == len(r["summary"])            # those that did not pass wait behind the checkbox
    t = next(t for t in tables(at).values() if t["csv"].endswith("events"))
    assert t["extra"].count(False) == r["summary"]["passed"].sum()
    for name, n in (("Event types tested", r["meta"]["event_types"]), ("Events tested", r["meta"]["occurrences"]),
                    ("Passed the filter", r["meta"]["passed"])):
        assert name in t["info"] and f"{n:,}".replace(",", ".") in t["info"]
    first = t["ids"][0]
    occ = r["hits"][r["hits"]["event"] == first]
    assert sorted(len(t["rows"]) for t in tables(at).values()) == sorted([len(rows), len(occ)])      # beside the chart: the samples
    click(at, "bt_full_All ")                                                               # and with every column under it
    assert len(grid(at, first)[0]) == 8 and len(grid(at, first)[1]) == len(occ)
    click(at, "bt_full_Back")
    click(at, "tabs_bt_fam_1")
    cols, rows = grid(at, "retrograde")
    assert len(cols) == 11 and len(rows) == len(r["retro"])
    assert "Mercury ℞" in words(at) and "Venus ℞" in words(at)
    for i, body in enumerate(backtest.SIGN_BODIES):
        click(at, f"tabs_bt_fam_{i + 2}")
        assert not at.exception, body
        cols, rows = grid(at, f"{body} in sign")
        assert len(cols) == 14 and len(rows) == 12
    click(at, "tabs_bt_side_1")
    nxt = at.session_state["backtest"]["next"]
    assert words(at).count('class="cg-li"') == (nxt["pct_swing"] >= 70).sum()
    click(at, "tabs_bt_side_2")
    assert [n.label for n in at.number_input] == ["Denoised swing (candles)", "Time window (± days)", "Minimum % swing", "Minimum samples"]
    assert [d.label for d in at.date_input] == ["From", "To"]


def test_picking_an_event_or_a_sample_tells_the_chart(app):
    at = go(app(backtests=True).run(), "backtest")
    page = chart_page(at)
    event = at.session_state["backtest"]["result"]["summary"]["event"].iloc[1]
    at.session_state["sel_bt_ev"] = event
    at.run()
    assert state_sent(at)["label"] == event and state_sent(at)["sel"] is None
    send(at, "SMP:3")                                                    # a sample clicked on the chart itself
    assert state_sent(at)["sel"] == 3 and len(state_sent(at)["notes"]) == len(state_sent(at)["spans"])
    assert chart_page(at) == page


def test_event_page_of_a_global_ticker_shows_pips(app):
    at = go(send(app(backtests=True).run(), "LOAD:EURUSD=X"), "backtest")
    assert not at.exception
    assert any("pips" in str(row[7]) for row in grid(at, "events")[1])
    assert "1 pip of" in words(at)


def test_a_user_gets_no_aspects_in_event_backtest(app):
    at = go(app(auth.ROLE_USER, backtests=True).run(), "backtest")
    assert not at.exception
    assert {row[1] for row in grid(at, "events")[1]} == {"Moon phase", "Station"}
    assert at.button(key="tabs_bt_fam_0").label == "Phases and stations"


def test_event_page_without_result_opens_the_settings(app):
    at = go(app().run(), "backtest")                                     # the backtests are left out in this fixture
    assert not at.exception
    assert "No result for this data yet" in words(at) and any(b.label == "Run backtest" for b in at.button)


def test_combo_page_keeps_everything(app):
    at = go(app().run(), "combo")
    assert not at.exception
    assert "Moon in Sagittarius + Sun in Taurus" in words(at) and "happened" in words(at)
    assert [n.label for n in at.number_input] == ["Aspect orb (± degrees)", "Moon phase (± days)", "Denoised swing (candles)",
                                                  "Extra window (± days)", "Minimum samples"]
    assert state_sent(at)["label"] == "Moon in Sagittarius + Sun in Taurus"
    click(at, "combo_go")
    assert not at.exception
    result = at.session_state["combo"]["result"]
    for name in ("Samples", "% swing", "Lift", "Added value", "Chance of coincidence", "Older half", "Newer half"):
        assert name in words(at)
    cols, rows = grid(at, "Moon in Sagittarius + Sun in Taurus")
    assert cols == ["Start (WIB)", "End (WIB)", "Bars", "First open", "Last close", "Change", "Swing H / L", "Trend start", "Trend end"]
    assert len(rows) == len(result["samples"])
    click(at, "tabs_combo_u_1")
    cols, rows = grid(at, "compared")
    assert len(cols) == 7 and [r[0] for r in rows] == ["Combination", "Only Moon in Sagittarius", "Only Sun in Taurus", "Random dates",
                                                       "Chance of coincidence"]
    click(at, "tabs_combo_u_2")
    assert words(at).count('class="cg-li"') == 5


def test_combo_page_explains_what_is_missing(app):
    at = go(app().run(), "combo")
    at.multiselect(key="combo_names").set_value(["Moon in Aries"]).run()
    assert not at.exception and "Pick at least 2 events" in words(at)


def test_combo_candidate_opens_its_report(app):
    at = go(app().run(), "combo")
    click(at, "seg_combo_mode_1")
    at.session_state["combo_kinds"] = ["Fase bulan", "Retrograde"]
    click(at, "combo_find")
    assert not at.exception
    m, found = (at.session_state["combo_search"]["found"][k] for k in ("meta", "table"))
    for name in ("Pairs tested", "Candidates", "Held on new data", "Held by luck"):
        assert name in words(at)
    t = tables(at)["combo_found"]
    assert len(t["cols"]) == 9 and len(t["rows"]) == min(100, len(found))
    if t["ids"]:
        at.session_state["sel_combo_found"] = t["ids"][0]
        at.run()
        assert not at.exception and "In the search" in words(at) and state_sent(at)["label"] == t["ids"][0]
        click(at, "combo_back")
        assert "combo_found" in tables(at)


def test_a_user_cannot_combine_aspects(app):
    at = go(app(auth.ROLE_USER).run(), "combo")
    assert not at.exception
    assert not any("Aspect" in o for o in at.multiselect(key="combo_names").options)


def test_universe_page_keeps_everything(app):
    at = go(app().run(), "universe")
    assert not at.exception
    if not tables(at):
        pytest.skip("this copy has no Universe Backtest yet")
    t = tables(at)["uv_ev"]
    assert len(t["cols"]) == 13 and all(n in t["info"] for n in ("Tickers in this tag", "Event types tested", "Passed the filter"))
    assert "Last run" in words(at) and "Tickers tested" in words(at)
    click(at, "tabs_uv_fam_1")
    assert len(tables(at)["uv_retro"]["cols"]) == 9 and "Mercury ℞" in tables(at)["uv_retro"]["info"]
    for i, body in enumerate(backtest.SIGN_BODIES):
        click(at, f"tabs_uv_fam_{i + 2}")
        t = tables(at)[f"uv_sign_{body}"]
        assert not at.exception and len(t["cols"]) == 15 and len(t["rows"]) == 12
    click(at, "seg_uv_mode_1")
    event = at.selectbox(key="uv_event")
    for i, n in ((0, 11), (next(i for i, o in enumerate(event.options) if o.startswith("In sign")), 14), (len(event.options) - 1, 8)):
        at.selectbox(key="uv_event").select_index(i).run()
        t = tables(at)["uv_tags"]
        assert not at.exception and len(t["cols"]) == n and "All tickers" in [r[0] for r in t["rows"]]


def test_weight_page_keeps_everything_and_applies(app):
    at = go(app(backtests=True).run(), "tg_backtest")
    assert not at.exception
    res = at.session_state["tg_backtest"]["result"]
    t = tables(at)
    assert names(t["tgbt_weights"]) == ["Variable", "Weight", "Points", "Projections", "Hit rate", "Swing exact", "Swing ±1 bar"]
    assert len(t["tgbt_weights"]["rows"]) == len(res["rows"]) == 11 and len(t["tgbt_tol"]["rows"]) == 3
    assert all(x in words(at) for x in ("Data tested", "How it works", "Swing highs / lows", "same-type intervals"))
    click(at, "tgbt_apply")
    assert not at.exception and at.session_state["nav_sel"] == "tg"
    got = at.session_state["tg_weights"]
    assert {k: got[k] for k in res["setting"]} == res["setting"]


def test_weight_page_without_enough_swings(app):
    at = go(app().run(), "tg_backtest")
    assert not at.exception and "Press Run backtest" in words(at)
    click(at, "tgbt_go")
    assert not at.exception and "left out in this test" in words(at)


# ---------------- Astronomy pages ----------------
def tool_page(at):
    """The HTML page that draws both panels itself."""
    frames = [e.proto.srcdoc for box in blocks(at, "cg_tool") for e in box.children.values() if e.type == "iframe"]
    return frames[0] if len(frames) == 1 else None


def test_astronomy_pages_fill_the_workspace(app):
    at = app().run()
    for view in ("calendar", "seeker", "retrograde", "calculator"):
        go(at, view)
        assert not at.exception, view
        page = tool_page(at)
        assert has_chart(at) and page and f'window.CG_VIEW="{view}"' in page, view
        assert not blocks(at, "cg_under") and not blocks(at, "cg_side"), view


def test_seeker_and_calendar_get_the_data_they_show(app):
    at = go(app().run(), "seeker")
    swings = json.loads(re.search(r"window\.CHRONOGAZE_SWINGS=(\{.*?\});", tool_page(at))[1])
    assert swings["name"] == at.session_state["name"] and swings["moves"]
    page = tool_page(go(at, "calendar"))
    closed = json.loads(re.search(r"window\.CHRONOGAZE_CLOSED=(\[.*?\]);", page)[1])
    assert "2026-08-17" in closed                               # IDX Composite: BEI holidays apply


def test_retrograde_page_without_a_backtest(app):
    assert "window.CHRONOGAZE_RETRO=null;" in tool_page(go(app().run(), "retrograde"))


def test_retrograde_page_shows_the_backtest_of_the_loaded_data(app):
    at = go(app(backtests=True).run(), "retrograde")
    figures = json.loads(re.search(r"window\.CHRONOGAZE_RETRO=(\{.*?\});", tool_page(at))[1])
    assert figures["name"] == at.session_state["name"] and [r[0].split()[0] for r in figures["rows"]] == ["Mercury", "Venus"]


# ---------------------------------------------------------------- administrator pages
def test_admin_pages_put_the_list_left_and_the_filter_or_form_right(app):
    at = app().run()
    for view in MENU["Administrator"]:
        go(at, view)
        assert not at.exception, view
        assert len(blocks(at, "cg_under")) == 1 and len(blocks(at, "cg_side")) == 1, view


def test_database_page_keeps_its_five_parts(app, monkeypatch):
    from shared import db_update, intraday_collect
    monkeypatch.setattr(db_update, "read_status", lambda *a: {"last_run": {
        "trigger": "jadwal 12:10 WIB", "started": "2026-12-23 12:10:00", "finished": "2026-12-23 12:14:00", "seconds": 214, "counts": {"updated": 1, "error": 1},
        "results": [{"file": "BBCA.csv", "symbol": "IDX:BBCA", "status": "updated", "message": "1 bar baru sampai 2026-12-23", "last": "2026-12-23", "added": 1, "warnings": []},
                    {"file": "XX.csv", "symbol": "IDX:XX", "status": "error", "message": "no symbol", "last": "", "added": 0, "warnings": []}]}})
    at = go(app().run(), "database")
    assert "Update now" in [b.label for b in at.button] and "Update trend now" in [b.label for b in at.button]
    assert [r[0] for r in tables(at)["db_result"]["rows"]] == ["XX.csv"]             # something failed: only that is shown first
    at.toggle[0].set_value(False).run()
    assert [r[5] for r in tables(at)["db_result"]["rows"]] == ["1 new bars until 2026-12-23", "no symbol"]
    assert "schedule 12:10 WIB, 214 seconds" in words(at)
    click(at, "tabs_db_1")
    assert [m.label for m in at.multiselect] == ["Tickers", "Timeframes"] and "Collect now" in [b.label for b in at.button]
    click(at, "tabs_db_2")
    assert [t.label for t in at.text_input if t.key == "db_files_q"] == ["Search"]
    click(at, "db_sel_all")
    n = len(at.session_state["db_sel"])
    assert n > 900 and at.button(key="db_astro_bt").label == f"Backtest selected ({n})" and not at.button(key="db_trend_bt").disabled
    click(at, "tabs_db_3")
    assert at.button(key="uv_run").label == "Run Universe Backtest" and "Tickers tested" in words(at)
    click(at, "tabs_db_4")
    assert "Download" in [b.label for b in at.button] and not at.exception


def test_accounts_page_edits_and_releases(app, monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "load_users", lambda *a: {"tester": "x", "member01": "x"})
    monkeypatch.setattr(auth, "load_devices", lambda *a: {"member01": {"token": "t", "since": "2026-12-18 08:02:11"}})
    released = []
    monkeypatch.setattr(auth, "reset_device", released.append)
    make = app()
    auth._load_roles()["member01"] = {"role": auth.ROLE_USER}
    at = go(make.run(), "accounts")
    assert "since 18/12/26 08:02:11" in words(at) and "your account" in words(at)
    click(at, "release_member01")
    assert not released and "Release the registered device of member01?" in words(at)      # asked first
    click(at, "release_yes_member01")
    assert released == ["member01"] and "is released" in at.success[0].value
    click(at, "acct_edit_member01")
    assert "New password" in [t.label for t in at.text_input]


def test_accounts_page_sets_the_device_lock_of_any_role(app, monkeypatch, tmp_path):
    """The lock is a setting of the account, not of the role: a VIP can be locked, a User free."""
    monkeypatch.setattr(auth, "load_users", lambda *a: {"tester": "x", "vip01": "x", "member01": "x"})
    monkeypatch.setattr(auth, "load_devices", lambda *a: {"vip01": {"token": "t", "since": "2026-12-18 08:02:11"}})
    locks, made = [], []
    monkeypatch.setattr(auth, "set_device_lock", lambda *a: locks.append(a))
    monkeypatch.setattr(auth, "update_account", lambda old, new, *a, **k: new)
    monkeypatch.setattr(auth, "create_account", lambda name, pw, role, **k: made.append((name, role, k)) or name)
    make = app()
    auth._load_roles().update(vip01={"role": auth.ROLE_VIP, "device_locked": True}, member01={"role": auth.ROLE_USER, "device_locked": False})
    at = go(make.run(), "accounts")
    keys = {b.key for b in at.button}
    assert "since 18/12/26 08:02:11" in words(at) and "release_vip01" in keys and "release_member01" not in keys
    lock = lambda: next(c for c in at.checkbox if c.label == "Lock to one device")
    click(at, "acct_edit_vip01")
    assert lock().value is True
    lock().uncheck()
    next(b for b in at.button if b.label == "Save").click().run()
    assert locks == [("vip01", False)] and "one-device lock off" in at.success[0].value
    click(at, "acct_create_btn")
    assert lock().value is True
    for label, text in (("Username", "new01"), ("Password", "secret"), ("Repeat password", "secret")):
        next(t for t in at.text_input if t.label == label).set_value(text)
    lock().uncheck()
    next(b for b in at.button if b.label == "Create account" and b.key != "acct_create_btn").click().run()
    assert made == [("new01", auth.ROLE_USER, {"device_locked": False})] and "any device" in at.success[0].value


def test_holidays_are_added_and_checked(app, monkeypatch):
    from shared import market_holidays
    saved = ["2026-12-25", "2027-01-01"]
    monkeypatch.setattr(market_holidays, "load_ihsg_holidays", lambda *a: list(saved))
    monkeypatch.setattr(market_holidays, "save_ihsg_holidays", lambda days, *a: saved.__setitem__(slice(None), sorted(days)))
    at = go(app().run(), "holidays")
    add = lambda text: at.text_area(key="holidays_text").set_value(text) and next(b for b in at.button if b.label == "Add dates").click().run()
    add("31-02-2027")
    assert "can't be read" in at.error[0].value and len(saved) == 2
    add("22-12-2026")                                             # IHSG traded that day
    assert "IHSG was traded" in at.error[0].value and len(saved) == 2
    add("04-01-2027, 02-01-2027")
    assert saved == ["2026-12-25", "2027-01-01", "2027-01-04"] and "1 dates added." in at.success[0].value and "Saturday or Sunday" in at.success[0].value
