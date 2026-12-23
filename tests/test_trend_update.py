from datetime import datetime

import openpyxl
import pytest

from shared import db_update, trend_update


def make_workbook(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "IDX Tag"
    ws.append(["kode_emiten", "Nama Perusahaan", "tag", "liquidity_tier", "file_name"])
    ws.append(["BBCA", "Bank BCA", "Bank", "A", "BBCA.csv"])
    ws.append(["TLKM", "Telkom", "Telko", "A", "TLKM.csv"])     # no price file
    ws.append(["NOFL", "No file", "", "D", None])               # no file_name: untouched
    other = wb.create_sheet("Other Tag")
    other.append(["ticker", "Nama", "yahoo_symbol", "file_name"])
    other.append(["XAU-USD", "Gold", "GC=F", "^XAU.csv"])
    wb.create_sheet("Moon in Sign").append(["Sign", "Date", "Tag"])
    wb.save(path)


def fake_trend(path):
    return {"BBCA.csv": {"trend": "Uptrend", "since": "2026-11-12", "last": "2026-12-07"},
            "^XAU.csv": {"trend": "Transition", "since": "2026-12-01", "last": "2026-12-07"}}[path.name]


def test_update_writes_trend_columns_and_keeps_the_rest(tmp_path):
    book, data = tmp_path / "Tag DB.xlsx", tmp_path / "data"
    data.mkdir()
    (data / "BBCA.csv").write_text("x")
    (data / "^XAU.csv").write_text("x")
    make_workbook(book)
    summary = trend_update.update_trends(book, data, compute=fake_trend, backup=False)
    assert summary["rows"] == 3 and summary["missing"] == 1
    assert summary["counts"] == {"Uptrend": 1, "(empty)": 1, "Transition": 1}

    ws = openpyxl.load_workbook(book)["IDX Tag"]
    head = [c.value for c in ws[1]]
    assert head == ["kode_emiten", "Nama Perusahaan", "tag", "liquidity_tier", "file_name"] + trend_update.TREND_COLS
    assert [c.value for c in ws[2]][5:8] == ["Uptrend", "2026-11-12", "2026-12-07"]
    assert [c.value for c in ws[2]][:5] == ["BBCA", "Bank BCA", "Bank", "A", "BBCA.csv"]
    assert ws.cell(3, 6).value in (None, "")                      # TLKM: no price file -> empty trend
    assert ws.cell(4, 9).value is None                            # no file_name: not stamped
    assert "Moon in Sign" in openpyxl.load_workbook(book).sheetnames

    got = trend_update.read_trends(book)
    assert got["BBCA"] == {"trend": "Uptrend", "since": "2026-11-12", "last": "2026-12-07",
                           "updated": summary["started"][:16]}
    assert got["XAU-USD"]["trend"] == "Transition"
    assert got["TLKM"]["trend"] == "" and "NOFL" not in got

    # a second run reuses the columns instead of adding new ones
    trend_update.update_trends(book, data, compute=fake_trend, backup=False)
    assert len([c.value for c in openpyxl.load_workbook(book)["IDX Tag"][1]]) == 9


def test_pending_trend_run_is_retried_until_it_succeeds(monkeypatch):
    status = {"trend_pending": "2026-12-08 16:10"}
    monkeypatch.setattr(db_update, "read_status", lambda *a, **k: dict(status))
    monkeypatch.setattr(db_update, "_write_status", lambda s, *a, **k: (status.clear(), status.update(s)))
    calls = []

    def locked(trigger):
        calls.append(trigger)
        raise PermissionError("Tag DB.xlsx is open")

    t0 = datetime(2026, 12, 8, 16, 11)
    db_update.run_pending_trends(t0, locked)
    assert calls == ["schedule 16:10 WIB"] and "trend_error" in status and status["trend_pending"]
    db_update.run_pending_trends(datetime(2026, 12, 8, 16, 15), locked)          # too soon: waits
    assert len(calls) == 1
    db_update.run_pending_trends(datetime(2026, 12, 8, 16, 22), lambda trigger: {"rows": 3})
    assert status == {"trend_last_run": {"rows": 3}}                             # done: pending cleared
    db_update.run_pending_trends(datetime(2026, 12, 8, 16, 40), locked)
    assert len(calls) == 1                                                       # nothing pending


def test_another_run_is_refused(tmp_path):
    with trend_update._running:
        with pytest.raises(RuntimeError):
            trend_update.update_trends(tmp_path / "x.xlsx")


def test_update_only_selected_files_leaves_other_rows(tmp_path):
    book, data = tmp_path / "Tag DB.xlsx", tmp_path / "data"
    data.mkdir()
    (data / "BBCA.csv").write_text("x")
    (data / "^XAU.csv").write_text("x")
    make_workbook(book)
    trend_update.update_trends(book, data, compute=fake_trend, backup=False)     # everything once
    seen = []
    newer = lambda p: {**fake_trend(p), "trend": "Downtrend"}
    s = trend_update.update_trends(book, data, compute=newer, backup=False, only={"BBCA.csv"},
                                   on_progress=lambda d, t, f: seen.append((d, t, f)))
    assert s["rows"] == 1 and seen == [(0, 1, "BBCA.csv")]
    got = trend_update.read_trends(book)
    assert got["BBCA"]["trend"] == "Downtrend"             # selected: rewritten
    assert got["XAU-USD"]["trend"] == "Transition"         # not selected: kept
