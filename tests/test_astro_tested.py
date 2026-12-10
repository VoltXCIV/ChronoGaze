import pandas as pd

from shared import astro_tested as at
from shared.backtest import KIND_ASPECT, KIND_STATION


def _summary_row(event, kind, samples, swings):
    pct = 100.0 * swings / samples
    return {"event": event, "kind": kind, "samples": samples, "swings": swings, "pct_swing": pct,
            "pct_high": 50.0, "pct_low": 50.0, "avg_move_high": -5.0, "avg_move_low": 6.0, "lift": 1.5,
            "passed": False}


def _result():
    summary = pd.DataFrame([
        _summary_row("Sun Square Mars", KIND_ASPECT, 20, 15),      # 75%: kept
        _summary_row("Sun Trine Mars", KIND_ASPECT, 20, 14),       # 70%: not above 70, dropped
        _summary_row("Saturn Trine Neptune", KIND_ASPECT, 3, 3),   # too few samples
        _summary_row("Full Moon", "Fase bulan", 50, 45),           # Moon Phase 90%: kept
        _summary_row("New Moon", "Fase bulan", 50, 30),            # 60%: dropped
        _summary_row("Mercury station retrograde", KIND_STATION, 12, 10),
    ])
    retro = pd.DataFrame({"planet": ["Mercury", "Mercury", "Venus"], "change_pct": [2.0, -1.0, 4.0]})
    # ingress: Moon enters Aries 9 of 10 times with a swing; Jupiter is not a sign body
    rows = []
    for i in range(10):
        rows.append({"event": "Moon enters Aries", "kind": "Masuk rasi", "time": pd.Timestamp("2020-01-01"),
                     "swing": "SH" if i < 9 else "", "swing_date": None, "price": None, "next_date": None,
                     "next_price": None, "bars": None, "pct": -3.0 if i < 9 else None})
    sign = lambda planet, sign, periods, trend: {"planet": planet, "sign": sign, "periods": periods,
                                                 "avg_change": 0.8, "pct_up": 60.0, "pct_trend_changed": trend}
    sign_summary = pd.DataFrame([sign("Moon", "Aries", 30, 65.0),      # kept (trend changed >= 60%)
                                 sign("Moon", "Taurus", 30, 59.9),     # below 60%
                                 sign("Moon", "Leo", 20, 60.0),        # exactly 60%: kept
                                 sign("Moon", "Libra", 9, 90.0),       # too few stays
                                 sign("Sun", "Leo", 20, 95.0)])        # Sun/Mercury/Venus: never kept
    meta = {"start": "2020-01-01", "end": "2024-12-31", "bars": 1200, "window": 1, "baseline": 0.3}
    return {"meta": meta, "summary": summary, "retro": retro, "ingress_hits": pd.DataFrame(rows),
            "sign_summary": sign_summary}


def test_tested_rows_keeps_only_passing_wanted_events():
    rows = at.tested_rows(_result(), "BBCA", "BBCA.JK", "2026-12-07 10:00")
    got = {(r["Kategori"], r["Event"]): r for r in rows}
    assert set(got) == {("Aspect", "Sun Square Mars"), ("Moon Phase", "Full Moon"), ("Retrograde", "Mercury station retrograde"),
                        ("In Sign", "Moon in Aries"), ("In Sign", "Moon in Leo")}
    assert got[("In Sign", "Moon in Aries")]["% Trend Berubah"] == 65.0
    assert "% Swing" not in got[("In Sign", "Moon in Leo")]         # no ingress swing data for it
    assert got[("Aspect", "Sun Square Mars")]["% Swing"] == 75.0
    retro = got[("Retrograde", "Mercury station retrograde")]
    assert retro["Periode"] == 2 and retro["Avg Change Periode %"] == 0.5 and retro["% Periode Naik"] == 50.0
    sign = got[("In Sign", "Moon in Aries")]
    assert sign["% Swing"] == 90.0 and sign["Periode"] == 30 and sign["% Periode Naik"] == 60.0
    assert all(r["Sumber"] == "Backtest" and r["Aktif"] == "Ya" and r["Ticker"] == "BBCA" for r in rows)


def test_merge_keeps_manual_rows_other_tickers_and_admin_columns():
    old = pd.DataFrame([
        {"Ticker": "BBCA", "Kategori": "Aspect", "Event": "Sun Square Mars", "% Swing": 72.0,
         "Sumber": "Backtest", "Aktif": "Tidak", "Catatan": "cek lagi", "Prioritas": "A"},
        {"Ticker": "BBCA", "Kategori": "Aspect", "Event": "Moon Trine Venus", "% Swing": 71.0,
         "Sumber": "Backtest", "Aktif": "Ya", "Catatan": ""},                       # no longer passes
        {"Ticker": "BBCA", "Kategori": "Aspect", "Event": "Mars Square Pluto", "% Swing": 80.0,
         "Sumber": "Manual", "Aktif": "Ya", "Catatan": "dari pengamatan"},
        {"Ticker": "TLKM", "Kategori": "Aspect", "Event": "Sun Square Mars", "% Swing": 75.0,
         "Sumber": "Backtest", "Aktif": "Ya", "Catatan": ""},
    ])
    new = at.tested_rows(_result(), "BBCA")
    out = at.merge(old, new, {"BBCA"})
    bbca = out[out["Ticker"] == "BBCA"].set_index("Event")
    assert "Moon Trine Venus" not in bbca.index                       # old Backtest row replaced
    assert bbca.loc["Mars Square Pluto", "Sumber"] == "Manual"        # manual row untouched
    sq = bbca.loc["Sun Square Mars"]
    assert (sq["% Swing"], sq["Aktif"], sq["Catatan"], sq["Prioritas"]) == (75.0, "Tidak", "cek lagi", "A")
    assert bbca.loc["Moon in Aries", "Aktif"] == "Ya"                 # new row: default
    assert len(out[out["Ticker"] == "TLKM"]) == 1                     # other ticker kept


def test_save_and_load_round_trip(tmp_path):
    path = tmp_path / "Astro Tested Event.xlsx"
    df = at.merge(at.load(path), at.tested_rows(_result(), "BBCA"), {"BBCA"})
    at.save(df, path)
    back = at.load(path)
    assert len(back) == 5 and list(back.columns[:3]) == at.KEY
    assert set(pd.ExcelFile(path).sheet_names) == {"Astro Tested Event", "Keterangan"}
    at.save(None, path, sheets={"Universe Tag": pd.DataFrame({"Tag": ["Bank"]})})   # main table kept
    at.save(back, path)                                                            # other sheets kept
    assert set(pd.ExcelFile(path).sheet_names) == {"Astro Tested Event", "Keterangan", "Universe Tag"}
    assert len(at.load(path)) == 5 and at.read_sheet("Universe Tag", path)["Tag"].tolist() == ["Bank"]


def test_calendar_index_groups_active_rows_by_event():
    df = pd.DataFrame([
        {"Ticker": "BBCA", "Kategori": "Aspect", "Event": "Sun Square Mars", "% Swing": 72.0, "Aktif": "Ya"},
        {"Ticker": "BBRI", "Kategori": "Aspect", "Event": "Sun Square Mars", "% Swing": 80.0, "Aktif": None},
        {"Ticker": "TLKM", "Kategori": "Aspect", "Event": "Sun Square Mars", "% Swing": 90.0, "Aktif": "Tidak"},
        {"Ticker": "BBCA", "Kategori": "In Sign", "Event": "Moon in Aries", "% Trend Berubah": 65.0, "Aktif": "Ya",
         "Catatan": "ok"},
    ])
    idx = at.calendar_index(df)
    assert [r["t"] for r in idx["Sun Square Mars"]] == ["BBRI", "BBCA"]     # Tidak left out, best first
    moon = idx["Moon in Aries"][0]
    assert moon["tr"] == 65.0 and moon["sw"] is None and moon["note"] == "ok"
