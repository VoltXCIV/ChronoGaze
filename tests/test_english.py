"""Every text of the app is English; what the database holds in Indonesian is translated when it is shown."""
import re
from datetime import datetime

import pytest

from shared import activity_log, auth, english
from test_app_ui import MENU, app, go, tables                                # noqa: F401  (app is a fixture)

WORDS = re.compile(r"\b(yang|dan|dengan|untuk|dari|hari|tidak|belum|sudah|sampel|lolos|rincian|tanggal|bobot|kejadian|jendela|libur|unduh|simpan|"
                   r"hapus|akun|memuat|gagal|berhasil|semua|harus|sedang|aktivitas|berikutnya|terakhir|dicari|pilih|ulangi|batal|karakter|dilewati|selesai)\b", re.I)


def page_texts(at):
    """Everything the browser gets: labels, help, options, tables and HTML pages, without comments in their code."""
    out = []

    def walk(node):
        for child in getattr(node, "children", {}).values():
            walk(child)
            proto = getattr(child, "proto", None)
            if proto is None:
                continue
            if hasattr(proto, "srcdoc"):
                out.append(re.sub(r"/\*.*?\*/|<!--.*?-->|(?<![:\"'])//[^\n]*", " ", proto.srcdoc, flags=re.S))
            else:
                out.append(str(proto).encode("latin-1", "backslashreplace").decode("unicode_escape", "ignore"))
    walk(at._tree)
    return out


def indonesian(at):
    found = set()
    for t in page_texts(at):
        t = re.sub(r'"[^"]*\bTbk\b[^"]*"', '""', t).replace("Semua Bentuk Kristal", "")      # company names and tags stay as they are
        for m in WORDS.finditer(t):
            found.add(re.sub(r"\s+", " ", t[max(0, m.start() - 40):m.end() + 40]))
    return found


@pytest.mark.parametrize("role, group", [(auth.ROLE_ADMIN, g) for g in MENU] + [(auth.ROLE_USER, "Time Geometry"), (auth.ROLE_USER, "Astronomy")])
def test_no_indonesian_text(app, role, group):
    at = app(role).run()
    for view in MENU[group]:
        if role == auth.ROLE_USER and view == "calendar":
            continue
        go(at, view)
        assert not at.exception, view
        assert not indonesian(at), view


def test_old_log_rows_are_shown_in_english(app):
    now = datetime.now()
    for who, action, detail in [("someone", "Buka menu", "🔭 Astronomy · 🧩 Backtest Kombinasi"), ("someone", "Login gagal", "username atau password salah"),
                                ("someone", "Libur bursa", "tambah 3: 03-06-2019, 04-06-2019, 01-01-2027"), ("someone", "Database", "daftar intraday: 7 ticker")]:
        activity_log.log_event(who, action, detail, now=now)
    at = go(app().run(), "userlog")
    rows = [r[1:4] for r in tables(at)["log"]["rows"] if r[1] == "someone"]
    assert rows == [["someone", "Database", "intraday list: 7 ticker"], ["someone", "Changed holidays", "added 3: 03-06-2019, 04-06-2019, 01-01-2027"],
                    ["someone", "Login failed", "wrong username or password"], ["someone", "Opened page", "Astronomy · Combo Backtest"]]
    assert set(activity_log.read_log(["someone"])["action"]) == {"Buka menu", "Login gagal", "Libur bursa", "Database"}      # stored as before
    choose = next(m for m in at.multiselect if m.label == "Activity")
    choose.set_value(["Login failed"]).run()
    assert [r[2] for r in tables(at)["log"]["rows"]] == ["Login failed"]


@pytest.mark.parametrize("stored, shown", [
    ("jadwal 12:10 WIB", "schedule 12:10 WIB"),
    ("0 bar baru sampai 2026-12-22, bar 2026-12-22 diganti data TradingView", "0 new bars until 2026-12-22, bar 2026-12-22 replaced with data from TradingView"),
    ("TradingView belum punya bar sampai tanggal terakhir file", "TradingView has no bar yet up to the last date of the file"),
    ("tidak ada perdagangan baru di TradingView (suspend atau libur)", "no new trading on TradingView (suspended or closed)"),
    ("riwayat disesuaikan (split / rights issue): sebelum 2026-05-04 ×0.5; 2 bar beku diisi dari TradingView. sudah paling baru",
     "history adjusted (split / rights issue): before 2026-05-04 ×0.5; 2 missing days filled from TradingView. already current"),
    ("IDX:BBCA", "IDX:BBCA")])
def test_stored_update_messages(stored, shown):
    assert english.text(stored) == shown


def test_device_lock_changes_are_shown_in_english():
    from shared import english
    assert english.detail("Edit akun", "vip01: role User → VIP, lock 1 device aktif") == "vip01: role User → VIP, one-device lock on"
    assert english.detail("Edit akun", "vip01: lock 1 device nonaktif") == "vip01: one-device lock off"
    assert english.detail("Create akun", "a (VIP, lock 1 device)") == "a (VIP, locked to one device)"
    assert english.detail("Create akun", "a (VIP, device bebas)") == "a (VIP, any device)"
