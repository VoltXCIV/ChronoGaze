from datetime import date, datetime

from shared.activity_log import distinct, log_event, read_log


def test_log_filters_and_order(tmp_path):
    db = tmp_path / "log.sqlite"
    log_event("a", "Login", path=db, now=datetime(2026, 11, 1, 9, 0, 0))
    log_event("b", "Load data", "AADI · IHSG", "1.2.3.4", path=db, now=datetime(2026, 11, 2, 10, 30, 5))
    log_event("a", "Logout", path=db, now=datetime(2026, 11, 2, 23, 59, 59))

    all_rows = read_log(path=db)
    assert list(all_rows["action"]) == ["Logout", "Load data", "Login"]      # newest first
    assert read_log(users=["b"], path=db).iloc[0]["detail"] == "AADI · IHSG"
    assert len(read_log(start=date(2026, 11, 2), end=date(2026, 11, 2), path=db)) == 2
    assert len(read_log(actions=["Login", "Logout"], path=db)) == 2
    assert distinct("user", path=db) == ["a", "b"]


def test_log_event_never_raises(tmp_path):
    log_event("a", "x", path=tmp_path)   # a directory, not a database file
