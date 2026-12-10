import sqlite3

import numpy as np
import pandas as pd

from shared.backtest import (_crossings, evaluate, find_events, retro_periods, run_backtest, save_run,
                             summarize)
from shared.ephemeris import load_ephemeris


def test_crossings_find_each_pass_mod_360():
    d = np.array([350.0, 370.0, 390.0, 700.0, 740.0])      # passes 360 and 720
    fi = _crossings(d, 0)
    assert np.allclose(fi, [0.5, 3.5])
    assert np.allclose(_crossings(d, -60), [2.0 + 270 / 310])   # 660 between 390 and 700


def test_events_match_known_sky():
    eph = load_ephemeris()
    ev = find_events(eph, pd.Timestamp("2024-01-01"), pd.Timestamp("2024-02-29"))
    full = ev[ev.event == "Full Moon"].time.iloc[0]
    assert abs(full - pd.Timestamp("2024-01-26 00:54")) < pd.Timedelta(minutes=5)   # WIB
    st = ev[ev.event == "Mercury station direct"].time.iloc[0]
    assert abs(st - pd.Timestamp("2024-01-02 10:08")) < pd.Timedelta(hours=1)
    rp = retro_periods(eph, pd.Timestamp("2026-10-01"), pd.Timestamp("2026-12-31"))
    merc = rp[rp.planet == "Mercury"].iloc[0]
    assert merc.start.strftime("%d/%m/%y") == "24/10/26" and merc.end.strftime("%d/%m/%y") == "13/11/26"


def _tagged():
    dates = pd.bdate_range("2024-01-01", periods=12)          # Mon..Tue, weekends skipped
    tags = ["", "SH", "", "SL", "", "", "SH", "", "SL", "", "SH", ""]
    high = [10, 12, 11, 9, 10, 11, 14, 12, 8, 10, 13, 12]
    low = [h - 2 for h in high]
    return pd.DataFrame({"Date": dates, "Open": high, "High": high, "Low": low, "Close": high, "Tag": tags})


def test_evaluate_window_and_moves():
    t = _tagged()
    ev = pd.DataFrame({"event": ["A", "A", "A", "B"], "kind": ["Aspek"] * 4,
                       "time": pd.to_datetime(["2024-01-03 09:00", "2024-01-06 09:00", "2024-01-15 00:00", "2024-01-12 00:00"])})
    ev["date"] = ev["time"].dt.normalize()
    hits, base, _ = evaluate(t, ev, window=1)
    # 3 Jan (Wed): Tue 2 Jan is SH, Thu 4 Jan is SL -> tie, earlier (SH) wins
    a = hits[hits.event == "A"].reset_index(drop=True)
    assert a.loc[0, "swing"] == "SH" and a.loc[0, "pct"] == (7 - 12) / 12 * 100
    # 6 Jan (Sat): window Fri 5..Sun 7 has a bar (Fri) but no swing
    assert a.loc[1, "swing"] == ""
    # 15 Jan (Mon): window reaches Tue 16, the last bar (swing status unknown): dropped
    assert len(a) == 2
    s = summarize(hits, base, threshold=60, min_samples=2)
    row = s[s.event == "A"].iloc[0]
    assert row.samples == 2 and row.swings == 1 and row.pct_swing == 50 and not row.passed
    assert 0 < base <= 1


def test_run_and_save(tmp_path):
    t = _tagged()
    r = run_backtest(t, "2024-01-01", "2024-01-16", window=1, threshold=60, min_samples=1)
    assert r["meta"]["bars"] == 12 and r["meta"]["occurrences"] > 0
    rid = save_run(r, "TEST", "ihsg", tmp_path / "bt.sqlite")
    with sqlite3.connect(tmp_path / "bt.sqlite") as con:
        assert con.execute("select count(*) from event_stats where run_id=?", (rid,)).fetchone()[0] == len(r["summary"])
        assert con.execute("select dataset from runs").fetchone()[0] == "TEST"


def test_next_occurrences_gives_first_date_after():
    from shared.backtest import next_occurrences
    eph = load_ephemeris()
    nx = next_occurrences(eph, ["Full Moon", "Mercury station direct", "No Such Event"], pd.Timestamp("2024-01-01"))
    assert list(nx.event) == ["Mercury station direct", "Full Moon"]          # sorted by time
    assert nx.date.iloc[0] == pd.Timestamp("2024-01-02")
    assert abs(nx.time.iloc[1] - pd.Timestamp("2024-01-26 00:54")) < pd.Timedelta(minutes=5)


def test_sign_periods_match_known_ingresses():
    from shared.backtest import sign_periods
    eph = load_ephemeris()
    sp = sign_periods(eph, pd.Timestamp("2026-01-01"), pd.Timestamp("2026-12-31"))
    leo = sp[(sp.planet == "Sun") & (sp.sign == "Leo")].iloc[0]
    # Sun enters Leo 23/07/26 02:13 WIB and Virgo 23/08/26 09:19 WIB (Astronomy Engine)
    assert abs(leo.start - pd.Timestamp("2026-07-23 02:13")) < pd.Timedelta(minutes=5)
    assert abs(leo.end - pd.Timestamp("2026-08-23 09:19")) < pd.Timedelta(minutes=5)
    moon = sp[sp.planet == "Moon"]
    assert 150 <= len(moon) <= 170                       # ~13.4 laps x 12 signs a year
    assert (moon.end - moon.start).max() < pd.Timedelta(days=3)
    # consecutive stays of one body touch end to start
    sun = sp[sp.planet == "Sun"].reset_index(drop=True)
    assert (sun.start.iloc[1:].to_numpy() == sun.end.iloc[:-1].to_numpy()).all()


def test_period_change_is_open_to_close():
    from shared.backtest import evaluate_sign_periods
    t = _tagged()
    t["Open"] = t["High"] - 1
    periods = pd.DataFrame({"planet": ["Sun"], "sign": ["Aries"],
                            "start": [pd.Timestamp("2024-01-02 06:00")], "end": [pd.Timestamp("2024-01-04 18:00")]})
    r = evaluate_sign_periods(t, periods, [""] * len(t)).iloc[0]
    # bars 2, 3, 4 Jan (each counted at 12:00 WIB): Open of 2 Jan = 11, Close of 4 Jan = 9
    assert r.bars == 3 and r.open_start == 11 and r.close_end == 9
    assert abs(r.change_pct - (9 / 11 - 1) * 100) < 1e-9
    assert r.swings_high == 1 and r.swings_low == 1


def test_run_includes_signs_and_saves_them(tmp_path):
    t = _tagged()
    r = run_backtest(t, "2024-01-01", "2024-01-16", window=1, threshold=60, min_samples=1)
    assert set(r["sign_summary"].planet) == {"Moon", "Sun", "Mercury", "Venus", "Mars", "Jupiter", "Saturn"}
    assert len(r["sign_summary"]) == 84 and len(r["signs"]) > 0
    rid = save_run(r, "TEST", "ihsg", tmp_path / "bt.sqlite")
    with sqlite3.connect(tmp_path / "bt.sqlite") as con:
        assert con.execute("select count(*) from sign_stats where run_id=?", (rid,)).fetchone()[0] == 84
        assert con.execute("select count(*) from sign_periods where run_id=?", (rid,)).fetchone()[0] == len(r["signs"])


def _intraday():
    """Hourly bars 09:00..15:00 (WIB) on two days, the same pattern as _tagged()."""
    times = [pd.Timestamp(f"2024-01-0{d} {h:02d}:00") for d in (2, 3) for h in range(9, 15)]
    tags = ["", "SH", "", "SL", "", "", "SH", "", "SL", "", "SH", ""]
    high = [10, 12, 11, 9, 10, 11, 14, 12, 8, 10, 13, 12]
    return pd.DataFrame({"Date": times, "Open": high, "High": high, "Low": [h - 2 for h in high],
                         "Close": high, "Tag": tags})


def test_timeframe_is_detected_from_bar_gaps():
    from shared.backtest import bar_timeframe, timeframe_label
    assert bar_timeframe(_tagged()["Date"]) == pd.Timedelta(days=1)          # weekend gaps ignored
    assert bar_timeframe(_intraday()["Date"]) == pd.Timedelta(hours=1)       # overnight gap ignored
    assert timeframe_label(pd.Timedelta(minutes=5)) == "5 menit"
    assert timeframe_label(pd.Timedelta(hours=4)) == "4 jam"


def test_intraday_window_counts_candles():
    from shared.backtest import _calendar
    t = _intraday()
    cal = _calendar(t, pd.Timedelta(hours=1))
    ev = pd.DataFrame({"event": ["A", "A", "A"], "kind": ["Aspek"] * 3,
                       "time": pd.to_datetime(["2024-01-02 11:40",     # 11:00 candle, swing at 10:00 (±1)
                                               "2024-01-02 12:10",     # 12:00 candle: SL at 12:00 itself
                                               "2024-01-02 20:00"])})  # overnight: no candle within ±1
    ev["date"] = ev["time"].dt.normalize()
    hits, base, _ = evaluate(t, ev, window=1, cal=cal)
    assert len(hits) == 2
    assert hits.loc[0, "swing"] == "SH" and hits.loc[0, "swing_date"] == "2024-01-02 10:00"
    assert hits.loc[1, "swing"] == "SL" and hits.loc[1, "next_date"] == "2024-01-03 09:00"
    # with ±0 candles only the candle holding the event counts
    hits0, _, _ = evaluate(t, ev.iloc[:1], window=0, cal=cal)
    assert hits0.loc[0, "swing"] == ""


def test_intraday_sign_period_uses_candle_middle():
    from shared.backtest import _calendar, evaluate_sign_periods
    t = _intraday()
    cal = _calendar(t, pd.Timedelta(hours=1))
    periods = pd.DataFrame({"planet": ["Moon"], "sign": ["Aries"],
                            "start": [pd.Timestamp("2024-01-02 10:20")], "end": [pd.Timestamp("2024-01-02 13:40")]})
    r = evaluate_sign_periods(t, periods, [""] * len(t), cal).iloc[0]
    # candle middles 10:30, 11:30, 12:30, 13:30 fall inside; 09:30 and 14:30 do not
    assert r.bars == 4 and r.open_start == 12 and r.close_end == 10


def test_intraday_run_saves_timeframe(tmp_path):
    t = _intraday()
    r = run_backtest(t, "2024-01-02", "2024-01-03", window=1, threshold=60, min_samples=1, tf=pd.Timedelta(hours=1))
    assert r["meta"]["timeframe"] == "1 jam" and r["meta"]["bars"] == 12
    rid = save_run(r, "TEST", "ihsg", tmp_path / "bt.sqlite")
    with sqlite3.connect(tmp_path / "bt.sqlite") as con:
        assert con.execute("select timeframe from runs where id=?", (rid,)).fetchone()[0] == "1 jam"


def test_mt5_server_time_to_wib_follows_us_dst():
    from shared.backtest import TZ_MT5, times_to_wib
    t = pd.Series(pd.to_datetime(["2025-07-10 00:00", "2025-12-10 00:00"]))   # server time = NY + 7 h
    # July: NY 17:00 EDT = 21:00 UTC = 04:00 WIB; December: NY 17:00 EST = 22:00 UTC = 05:00 WIB
    assert list(times_to_wib(t, TZ_MT5)) == list(pd.to_datetime(["2025-07-10 04:00", "2025-12-10 05:00"]))
    assert times_to_wib(t, 0).iloc[0] == pd.Timestamp("2025-07-10 07:00")


def test_run_reports_progress_to_the_end():
    calls = []
    run_backtest(_tagged(), "2024-01-01", "2024-01-16", window=1, threshold=60, min_samples=1,
                 on_progress=lambda done, total, text: calls.append((done, total)))
    assert [d for d, _ in calls] == sorted(d for d, _ in calls)
    assert calls[0][0] == 0 and calls[-1][0] == calls[-1][1]
