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


def test_times_are_wib_whatever_the_server_zone():
    from datetime import timezone
    from shared.activity_log import now_wib
    utc = datetime.now(timezone.utc).replace(tzinfo=None)
    diff = (now_wib() - utc).total_seconds()
    assert abs(diff - 7 * 3600) < 5


def test_state_dir_from_environment(tmp_path):
    import os, subprocess, sys
    env = {**os.environ, "CHRONOGAZE_STATE_DIR": str(tmp_path)}
    out = subprocess.run([sys.executable, "-c",
                          "import shared.activity_log as a, shared.auth as b; print(a.DB_PATH); print(b.DEVICES_PATH)"],
                         env=env, capture_output=True, text=True, check=True).stdout.split()
    assert out == [str(tmp_path / "user_log.sqlite"), str(tmp_path / "devices.json")]
