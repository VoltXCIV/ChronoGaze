"""Offline tests for the database auto update and the Tag DB file links."""
import shutil
from datetime import datetime
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from shared import db_update
from shared.db_update import due_slot, next_slot, update_database
from shared.tag_db import IDX_SHEET, OTHER_SHEET, TAG_DB_PATH, load_db_files


def yahoo(dates, close):
    d = pd.to_datetime(dates)
    return pd.DataFrame({"Date": d, "Open": close, "High": close, "Low": close, "Close": close,
                         "AdjClose": close, "Volume": [100] * len(d)})


def write(path, rows):
    path.write_text("Date,Open,High,Low,Close,Volume\n" + "".join(
        f"{d},{c},{c},{c},{c},100\n" for d, c in rows), encoding="utf-8")


# ---------------------------------------------------------------- schedule
@pytest.mark.parametrize("now, last, want", [
    ("2026-12-07 12:09", None, None),
    ("2026-12-07 12:10", None, "2026-12-07 12:10"),
    ("2026-12-07 12:10", "2026-12-07 12:10", None),             # already run
    ("2026-12-07 14:00", "2026-12-07 12:10", None),
    ("2026-12-07 16:30", "2026-12-07 12:10", "2026-12-07 16:10"),
    ("2026-12-07 13:00", "2026-12-06 16:10", "2026-12-07 12:10"),   # app was down at 12:10, still in grace
    ("2026-12-07 15:30", "2026-12-06 16:10", None),             # 12:10 slot missed by more than the grace
    ("2026-12-08 00:30", "2026-12-07 12:10", None),             # 16:10 grace ended at 19:10
])
def test_due_slot(now, last, want):
    assert due_slot(datetime.fromisoformat(now), last) == want


def test_next_slot():
    assert next_slot(datetime(2026, 12, 7, 12, 10)) == datetime(2026, 12, 7, 16, 10)
    assert next_slot(datetime(2026, 12, 7, 17, 0)) == datetime(2026, 12, 8, 12, 10)


# ---------------------------------------------------------------- update run
def test_update_database_updates_existing_and_downloads_missing(tmp_path):
    write(tmp_path / "BBCA.csv", [("2026-12-03", 100), ("2026-12-04", 101)])
    write(tmp_path / "IDX30.csv", [("2026-12-07", 300)])
    entries = [{"file": "BBCA.csv", "symbol": "BBCA.JK"}, {"file": "IDX30.csv", "symbol": "IDX30.JK"},
               {"file": "GC=F.csv", "symbol": "GC=F"}]
    asked = []

    def many(symbols, start):
        asked.append(sorted(symbols))
        return {"BBCA.JK": yahoo(["2026-12-03", "2026-12-04", "2026-12-07"], [100, 102, 103]),
                "IDX30.JK": yahoo(["2026-12-07", "2026-12-08"], [301, 302])}

    def new(sym, out_dir):
        write(out_dir / "GC=F.csv", [("2000-08-30", 270), ("2026-12-07", 4000)])
        return out_dir / "GC=F.csv"

    def single(sym, since):
        raise AssertionError("recent files must use the batch fetch")

    run = update_database(entries, tmp_path, fetch_many=many, fetch_single=single, download_new=new,
                          status_path=tmp_path / "s.json", lock_path=tmp_path / "l.lock")
    assert asked == [["BBCA.JK", "IDX30.JK"]]
    by = {r["file"]: r for r in run["results"]}
    assert by["BBCA.csv"]["status"] == "updated" and by["BBCA.csv"]["last"] == "2026-12-07"
    assert (tmp_path / "BBCA.csv").read_text().splitlines()[-2:] == ["2026-12-04,102,102,102,102,100",
                                                                     "2026-12-07,103,103,103,103,100"]
    assert by["IDX30.csv"]["added"] == 1           # 1-bar index files grow every run
    assert by["GC=F.csv"]["status"] == "downloaded"
    assert run["counts"]["updated"] == 2 and run["counts"]["downloaded"] == 1
    assert db_update.read_status(tmp_path / "s.json")["last_run"]["counts"] == run["counts"]
    assert not (tmp_path / "l.lock").exists()


def test_update_database_refuses_second_run(tmp_path):
    import os
    (tmp_path / "l.lock").write_text(str(os.getppid()))   # a live process (pytest's parent) holds it
    with pytest.raises(RuntimeError):
        update_database([], tmp_path, status_path=tmp_path / "s.json", lock_path=tmp_path / "l.lock")


# ---------------------------------------------------------------- Tag DB links
@pytest.mark.skipif(not TAG_DB_PATH.exists(), reason="Tag DB.xlsx not present")
def test_link_files_and_load_db_files(tmp_path):
    from shared.tag_db_files import link_files
    book = tmp_path / "Tag DB.xlsx"
    shutil.copy(TAG_DB_PATH, book)
    index = tmp_path / "DB Index.csv"
    index.write_text("Nama Ticker,Ticker Yahoo,Nama File,Jumlah Bar,Data Pertama,Data Terakhir\n"
                     "PT Bank Central Asia Tbk,BBCA.JK,BBCA.csv,1,2026-12-07,2026-12-07\n"
                     "IDX COMPOSITE,^JKSE,^JKSE.csv,1,2026-12-07,2026-12-07\n"
                     "BTC,BTC-USD,BTC-USD.csv,1,2026-12-07,2026-12-07\n", encoding="utf-8")
    res = link_files(book, index, backup=False)
    assert res["idx_linked"] == 1 and res["other"] == ["^JKSE", "BTC-USD"]
    wb = openpyxl.load_workbook(book)
    assert wb[OTHER_SHEET]["A2"].value == "COMPOSITE" and "Teknologi" in wb[OTHER_SHEET]["F3"].value
    assert "Uranus" in wb[OTHER_SHEET]["G3"].value              # Teknologi is a Uranus sector
    files = load_db_files(book)
    assert [(f["file"], f["symbol"]) for f in files[:3]] == [("BBCA.csv", "IDX:BBCA"), ("^JKSE.csv", "IDX:COMPOSITE"),
                                                         ("BTC-USD.csv", "CRYPTO:BTCUSD")]
    rest = {f["symbol"] for f in files[3:]}                      # TradingView-only rows survive a rebuild
    assert {"COMEX:GC1!", "MYX:FCPO1!"} <= rest and all(":" in s for s in rest)
    assert link_files(book, index, backup=False) == res          # running again changes nothing
    assert wb[IDX_SHEET].max_column == openpyxl.load_workbook(book)[IDX_SHEET].max_column


def test_lock_of_a_dead_process_is_taken_over(tmp_path):
    import os
    from shared import db_update as du
    lock = tmp_path / "db_update.lock"
    lock.write_text("999999")                      # no such process
    assert not du.lock_held(lock) and du._take_file_lock(lock)
    assert lock.read_text() == str(os.getpid())
    assert not du._take_file_lock(lock)            # now held by a live process
    assert du._pid_alive(os.getpid()) and not du._pid_alive(999999)
