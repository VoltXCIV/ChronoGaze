"""The whole app, run headless with Streamlit's AppTest. No network, and nothing written to db/."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from shared import activity_log, auth, backtest, price_update

ROOT = Path(__file__).resolve().parent.parent
MENU = ["Vibrational Dates", "Weight Backtest", "Calendar", "Aspect Seeker", "Retrograde", "Event Backtest",
        "Combo Backtest", "Universe Backtest", "Sky Calculator", "Gann · Soon", "BaZi · Soon",
        "User Log", "Accounts", "Database", "Holidays"]


@pytest.fixture
def app(monkeypatch, tmp_path):
    """app(role) -> the app for a signed-in account of that role, not run yet."""
    monkeypatch.setenv("CHRONOGAZE_NO_SCHEDULER", "1")
    monkeypatch.setattr(activity_log, "DB_PATH", tmp_path / "user_log.sqlite")
    monkeypatch.setattr(backtest, "save_run", lambda *a, **k: 1)
    monkeypatch.setattr(price_update, "update_price_file",
                        lambda path, **k: price_update.UpdateResult("up_to_date", "", "already up to date"))
    roles = {}
    monkeypatch.setattr(auth, "_load_roles", lambda path=None: roles)

    def make(role=auth.ROLE_ADMIN) -> AppTest:
        roles["tester"] = {"role": role}
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        at.session_state["auth_user"] = "tester"
        return at
    return make


def nav(at):
    return [b.label for b in at.button if (b.key or "").startswith("navc_")]


def click(at, key):
    return at.button(key=key).click().run()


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
    if not has_chart(at):
        at = next(b for b in at.button if b.label.endswith("Load Saham IHSG")).click().run()
    assert has_chart(at)
    for view in ("userlog", "accounts", "database", "holidays", "gann", "bazi"):
        click(at, f"navc_{view}")
        assert not at.exception, view
        assert not has_chart(at), view
    click(at, "navc_tg")
    assert has_chart(at)
