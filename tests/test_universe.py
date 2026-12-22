import numpy as np
import pandas as pd

from shared import astro_tested as at
from shared import universe as uv
from shared.backtest import KIND_ASPECT, KIND_INGRESS, KIND_MOON


def _hits(event, kind, n, highs, lows, move=2.0):
    rows = []
    for i in range(n):
        sw = "SH" if i < highs else "SL" if i < highs + lows else ""
        rows.append({"event": event, "kind": kind, "swing": sw,
                     "pct": (-move if sw == "SH" else move) if sw else np.nan})
    return rows


def _result(highs: int, trend_changed: int, change: float = 1.0):
    hits = pd.DataFrame(_hits("Sun Square Mars", KIND_ASPECT, 20, highs, 2) + _hits("Full Moon", KIND_MOON, 10, 1, 1))
    ing = pd.DataFrame(_hits("Moon enters Aries", KIND_INGRESS, 10, 3, 3))
    signs = pd.DataFrame([{"planet": "Moon", "sign": "Aries", "bars": 3, "change_pct": change if i % 2 else -change,
                           "swings_high": 1, "swings_low": 0, "trend_changed": i < trend_changed} for i in range(10)])
    retro = pd.DataFrame([{"planet": "Mercury", "start": pd.Timestamp("2024-04-01"), "end": pd.Timestamp("2024-04-25"),
                           "bars": 17, "change_pct": change, "trend_changed": True}])
    meta = {"start": "2020-01-01", "end": "2024-12-31", "bars": 1200, "window": 1, "baseline": 0.25}
    return {"meta": meta, "summary": pd.DataFrame(columns=["event", "kind", "samples", "swings", "pct_swing"]),
            "hits": hits, "ingress_hits": ing, "signs": signs, "retro": retro,
            "sign_summary": pd.DataFrame(columns=["planet", "sign", "periods", "pct_trend_changed"])}


def test_ticker_sums_pool_and_views():
    a, b = uv.ticker_sums(_result(14, 7, 2.0), "AAA"), uv.ticker_sums(_result(4, 2, -4.0), "BBB")
    tags = {"AAA": ["Bank"], "BBB": ["Bank", "BUMN"]}
    ev = uv.pool([a["event"], b["event"]], tags, ["event", "kind"], uv.EVENT_SUMS)
    assert set(ev["Tag"]) == {uv.ALL_TAG, "Bank", "BUMN"}
    v = uv.event_view(ev, threshold=60).set_index(["Tag", "event"])
    sq = v.loc[("Bank", "Sun Square Mars")]
    assert sq["samples"] == 40 and sq["swings"] == 22 and sq["tickers"] == 2 and sq["lolos"] == 1   # AAA 80%
    assert sq["pct_swing"] == 55.0 and not sq["passed"] and sq["lift"] == 22 / 10
    assert sq["avg_move_high"] == -2.0 and sq["avg_move_low"] == 2.0
    assert v.loc[("BUMN", "Sun Square Mars")]["samples"] == 20
    assert ("Bank", "Moon enters Aries") in v.index                      # ingress kept for the in-Sign tab

    sg = uv.sign_view(uv.pool([a["sign"], b["sign"]], tags, ["planet", "sign"], uv.SIGN_SUMS))
    bank = sg[sg["Tag"] == "Bank"].iloc[0]
    assert bank["periods"] == 20 and bank["pct_trend_changed"] == 45.0 and bank["lolos"] == 1
    assert bank["avg_change"] == 0.0 and bank["pct_up"] == 50.0

    rt = uv.retro_view(uv.pool([a["retro"], b["retro"]], tags, ["planet", "start", "end"], uv.RETRO_SUMS))
    bank = rt[rt["Tag"] == "Bank"].iloc[0]
    assert bank["tickers"] == 2 and bank["avg_change"] == -1.0 and bank["pct_up"] == 50.0


def test_run_universe_writes_all_sheets(tmp_path):
    tag_db = tmp_path / "Tag DB.xlsx"
    with pd.ExcelWriter(tag_db) as xw:
        pd.DataFrame({"kode_emiten": ["AAA", "BBB", "CCC"], "tag": ["Bank; BUMN", "Bank", "Bank"],
                      "file_name": ["AAA.csv", "BBB.csv", "CCC.csv"]}).to_excel(xw, sheet_name="IDX Tag", index=False)
    data = tmp_path / "data"
    data.mkdir()
    for f in ("AAA.csv", "BBB.csv"):
        (data / f).write_text("x")
    out = tmp_path / "Astro Tested Event.xlsx"
    at.save(at.load(out), out, sheets={"Universe Tag": pd.DataFrame({"x": [1]})})     # first-version sheet
    s = uv.run_universe("test", tag_db, data, out, backtest=lambda p, eph, idx: _result(14, 7), eph={})
    assert s["tested"] == 2 and s["skipped"] == 1 and s["tags"] == 2
    names = set(pd.ExcelFile(out).sheet_names)
    assert {uv.EVENT_SHEET, uv.SIGN_SHEET, uv.RETRO_SHEET, uv.INFO_SHEET} <= names and "Universe Tag" not in names
    t = uv.read_tables(out)
    assert set(t["event"]["Tag"]) == {uv.ALL_TAG, "Bank", "BUMN"}
    assert len(t["retro"]) == 3 and uv.read_info(out)["Ticker di-backtest"] == 2
    assert not uv.progress()["running"]


def test_read_tables_accepts_first_wording(tmp_path):
    out = tmp_path / "Astro Tested Event.xlsx"
    old = pd.DataFrame({"Tag": ["★ Semua emiten", "Bank"], "event": ["Full Moon"] * 2, "kind": ["Fase bulan"] * 2,
                        "emiten": [3, 2]})
    info = pd.DataFrame({"Info": ["Cara uji"], "Nilai": ["Seluruh rentang data tiap emiten"]})
    at.save(at.load(out), out, sheets={uv.EVENT_SHEET: old, uv.INFO_SHEET: info})
    ev = uv.read_tables(out)["event"]
    assert ev["tickers"].tolist() == [3, 2] and ev["Tag"].tolist() == [uv.ALL_TAG, "Bank"]
    assert uv.read_info(out)["Cara uji"] == "Seluruh rentang data tiap ticker"
