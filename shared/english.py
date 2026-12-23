"""English text for what is stored in Indonesian: the activity log, and the status files of the updates.

The stored values stay as they are, so old and new rows filter together; only what the page shows goes through here.
"""
from __future__ import annotations

import re

ACTIONS = {
    "Login": "Logged in", "Logout": "Logged out", "Login gagal": "Login failed", "Login ditolak": "Login refused", "Login diblokir": "Login blocked",
    "Device didaftarkan": "Device registered", "Release token": "Released device", "Reset device": "Released device",
    "Edit akun": "Edited account", "Create akun": "Created account", "Buka menu": "Opened page", "Akses ditolak": "Access refused",
    "Load data": "Loaded data", "Upload data": "Uploaded data", "Load dari Calendar": "Loaded from Calendar", "Load data gagal": "Loading failed",
    "Update harga gagal": "Price update failed", "Timeframe": "Changed timeframe", "Astronomy Backtest": "Event Backtest",
    "Astronomy Backtest Beta": "Event Backtest", "Time Geometry Backtest": "Weight Backtest", "Libur bursa": "Changed holidays", "Detect trend": "Detected trend",
}
# whole menu names of earlier versions, without their emoji
_PAGES = {"Kalkulator": "Calculator", "Libur Bursa": "Holidays", "Manage Account": "Accounts", "Backtest Kombinasi": "Combo Backtest",
          "Backtest Beta": "Event Backtest", "Release Token": "Accounts"}
_TEXT = [(re.compile(rf"(?<!\w)(?:{old})(?!\w)"), new) for old, new in (
    # activity log
    ("terlalu banyak percobaan gagal", "too many failed attempts"), ("username atau password salah", "wrong username or password"),
    ("browser tanpa token device \\(cookie\\)", "browser without a device token (cookie)"), ("device pertama untuk akun ini", "first device of this account"),
    ("lock 1 device nonaktif", "one-device lock off"), ("lock 1 device aktif", "one-device lock on"), ("lock 1 device", "locked to one device"),
    ("device bebas", "any device"), ("device lain", "another device"), ("kumpulkan intraday manual", "collected intraday, manual"), ("daftar intraday", "intraday list"),
    ("update trend manual", "trend update, manual"), ("update manual", "price update, manual"), ("^mulai$", "started"),
    ("^tambah (\\d+)", "added \\1"), ("^hapus (\\d+)", "deleted \\1"), ("Perubahan harga tidak biasa", "Unusual price change"), ("Swing \\(high atau low\\)", "Swing (high or low)"),
    ("(\\d+) menit", "\\1 minutes"), ("(\\d+) jam", "\\1 hours"), ("(\\d+) hari", "\\1 day"), ("(\\d+) minggu", "\\1 week"),
    ("jadwal", "schedule"), ("file terpilih", "selected files"),
    # status files of the price, trend and intraday updates
    ("(\\d+) bar baru sampai", "\\1 new bars until"), ("bar (\\S+) diganti data", "bar \\1 replaced with data from"), ("sudah paling baru", "already current"),
    ("tidak ada perdagangan baru di TradingView \\(suspend atau libur\\)", "no new trading on TradingView (suspended or closed)"),
    ("belum punya bar sampai tanggal terakhir file", "has no bar yet up to the last date of the file"), ("gagal mengambil data", "couldn't get data from"),
    ("menolak", "refused"), ("download penuh", "full download"), ("download gagal", "download failed"), ("\\(kosong\\)", "(empty)"),
    ("tidak ada di Tag DB", "not in Tag DB"), ("TradingView tidak memberi data", "TradingView gave no data"),
    ("riwayat disesuaikan", "history adjusted"), ("(\\d+) bar beku diisi dari", "\\1 missing days filled from"), ("sebelum (\\d\\S*)", "before \\1"))]
_EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u23f3\u231b\u211e\ufe0f\ufe0e]+ ?")


def action(stored: str) -> str:
    return ACTIONS.get(stored, stored)


def text(stored: str) -> str:
    for pattern, new in _TEXT:
        stored = pattern.sub(new, stored)
    return stored


def detail(stored_action: str, stored: str) -> str:
    """The detail of a log row; for an opened page its present name."""
    if stored_action != "Buka menu":
        return text(stored)
    return " · ".join(_PAGES.get(p, p) for p in _EMOJI.sub("", stored).split(" · "))
