"""Daily collection of intraday candles (shared/intraday_collect.py)."""
from datetime import datetime

import pandas as pd
import pytest

from shared import intraday_collect as ic
from shared.intraday import Intraday


def _load(symbol, tf):
    if symbol == "BAD":
        raise RuntimeError("tidak punya data")
    d = pd.DataFrame({"Date": pd.date_range("2026-12-01", periods=3, freq="h")})
    return Intraday(d, symbol, False, "putus" if symbol == "OLD" else "", 3, d["Date"].iloc[0])


def _paths(tmp_path):
    return dict(list_path=tmp_path / "l.json", status_path=tmp_path / "s.json", lock_path=tmp_path / "k.lock")


def test_list_defaults_then_saved(tmp_path):
    p = tmp_path / "l.json"
    assert ic.read_list(p) == ic.DEFAULT
    ic.save_list(["A.csv"], ["60", "1", "x"], p)
    assert ic.read_list(p) == {"files": ["A.csv"], "timeframes": ["1", "60"]}
    ic.save_list([], [], p)
    assert ic.read_list(p) == {"files": [], "timeframes": []}     # an emptied list stays empty


def test_one_failure_does_not_stop_the_others(tmp_path):
    p = _paths(tmp_path)
    ic.save_list(["B.csv", "O.csv", "N.csv", "A.csv"], ["5"], p["list_path"])
    run = ic.collect("tes", {"A.csv": "A", "B.csv": "BAD", "O.csv": "OLD"}, _load, **p)
    assert [r["ok"] for r in run["results"]] == [False, False, False, True]
    assert run["results"][3]["bars"] == 3 and "Tag DB" in run["results"][2]["message"]
    assert ic.read_status(p["status_path"])["last_run"] == run
    assert not p["lock_path"].exists() and not ic.progress()["running"]


def test_another_process_running(tmp_path):
    import os
    p = _paths(tmp_path)
    p["lock_path"].write_text(str(os.getpid()))
    with pytest.raises(RuntimeError, match="another process"):
        ic.collect("tes", {}, _load, **p)


def test_runs_once_a_day_and_catches_up(tmp_path):
    s, ran = tmp_path / "s.json", []
    go = lambda *t: ic.run_due(datetime(2026, 12, *t), ran.append, s)
    assert go(23, 16, 40) and not go(23, 16, 41) and not go(24, 9, 0)
    assert go(27, 10, 0) and not go(27, 11, 0)        # off for days: yesterday's slot, once
    assert go(27, 16, 45) and len(ran) == 3


def test_failure_is_recorded_not_retried(tmp_path):
    def boom(trigger):
        raise RuntimeError("Tag DB terkunci")
    s = tmp_path / "s.json"
    assert ic.run_due(datetime(2026, 12, 23, 17), boom, s) and not ic.run_due(datetime(2026, 12, 23, 18), boom, s)
    assert "Tag DB terkunci" in ic.read_status(s)["last_error"]
