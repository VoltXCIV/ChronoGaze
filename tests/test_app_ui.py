"""The whole app, run headless with Streamlit's AppTest. No network, and nothing written to db/."""
import math
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from shared import activity_log, auth, backtest, csv_loader, price_update, tg_backtest

ROOT = Path(__file__).resolve().parent.parent
MENU = ["Vibrational Dates", "Weight Backtest", "Calendar", "Aspect Seeker", "Retrograde", "Event Backtest",
        "Combo Backtest", "Universe Backtest", "Sky Calculator", "Gann · Soon", "BaZi · Soon",
        "User Log", "Accounts", "Database", "Holidays"]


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


def nav(at):
    return [b.label for b in at.button if (b.key or "").startswith("navc_")]


def click(at, key):
    return at.button(key=key).click().run()


def send(at, message):
    """What the chart and the Calendar do: write "message|nonce" into the hidden bridge input."""
    return at.text_input(key="cg_bridge_in").set_value(f"{message}|{id(object())}").run()


def loaded(at):
    return at.session_state["name"], at.session_state["market"]


def has_chart(at):
    return any("ChronoGaze main chart" in e.proto.srcdoc for e in at.get("iframe"))


def test_menu_names(app):
    at = app().run()
    assert not at.exception
    assert nav(at) == MENU


def test_user_role_has_no_calendar_and_no_admin(app):
    at = app(auth.ROLE_USER).run()
    assert not at.exception
    assert nav(at) == [n for n in MENU[:11] if n != "Calendar"]


def test_admin_and_soon_pages_have_no_chart(app):
    at = app().run()
    assert has_chart(at)
    for view in ("userlog", "accounts", "database", "holidays", "gann", "bazi"):
        click(at, f"navc_{view}")
        assert not at.exception, view
        assert not has_chart(at), view
    click(at, "navc_tg")
    assert has_chart(at)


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
