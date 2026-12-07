"""Tes offline untuk pemecahan rentang & penggabungan (tanpa internet)."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from shared.ohlc_downloader import (add_years, build_chunks, clean_tickers,
                             collect_history, finalize_columns, merge_chunks,
                             find_name_collisions, normalize_frame,
                             output_filename, quality_report)

TZ = "America/New_York"


def fake_source(first: str, last: str):
    """Data harian palsu (hari kerja) + fetcher yang meniru Ticker.history."""
    idx = pd.bdate_range(first, last, tz=TZ, name="Date")
    n = len(idx)
    close = 10 + np.arange(n) * 0.01
    df = pd.DataFrame({"Open": close, "High": close + 0.5, "Low": close - 0.5,
                       "Close": close, "Adj Close": close * 0.9,
                       "Volume": np.arange(n) + 1000}, index=idx)
    calls = []

    def fetch(s: date, e: date) -> pd.DataFrame:
        calls.append((s, e))
        m = (idx >= pd.Timestamp(s, tz=TZ)) & (idx < pd.Timestamp(e, tz=TZ))
        return df[m]

    return df, fetch, calls


def quiet(_msg):
    pass


# --- build_chunks -----------------------------------------------------------

def test_chunks_cover_whole_range_with_overlap():
    start, end = date(1927, 12, 30), date(2026, 12, 9)
    chunks = build_chunks(start, end, years=10, overlap_days=5)
    assert chunks[0][0] == start
    assert chunks[-1][1] == end
    for (s1, e1), (s2, e2) in zip(chunks, chunks[1:]):
        assert s2 == e1 - timedelta(days=5)   # tumpang tindih 5 hari
        assert s1 < e1 and s2 < e2
    assert len(chunks) == 10


def test_chunks_short_range_is_single_chunk():
    assert build_chunks(date(2024, 1, 1), date(2024, 3, 1), 10) == [
        (date(2024, 1, 1), date(2024, 3, 1))]


def test_chunks_empty_when_start_not_before_end():
    assert build_chunks(date(2024, 1, 1), date(2024, 1, 1)) == []


def test_chunks_reject_bad_args():
    with pytest.raises(ValueError):
        build_chunks(date(2000, 1, 1), date(2010, 1, 1), years=0)
    with pytest.raises(ValueError):
        build_chunks(date(2000, 1, 1), date(2010, 1, 1), overlap_days=400)


def test_add_years_leap_day():
    assert add_years(date(2004, 2, 29), 10) == date(2014, 2, 28)
    assert add_years(date(2004, 2, 29), -4) == date(2000, 2, 29)


# --- normalize / merge --------------------------------------------------------

def test_normalize_strips_timezone_and_keeps_trading_date():
    idx = pd.DatetimeIndex(["2024-01-02 00:00:00+07:00"]).tz_convert("Asia/Jakarta")
    df = pd.DataFrame({"Open": [1.0], "High": [2.0], "Low": [0.5],
                       "Close": [1.5], "Volume": [10], "Dividends": [0.0]}, index=idx)
    out = normalize_frame(df)
    assert out.index.tz is None
    assert out.index[0] == pd.Timestamp("2024-01-02")
    assert "Dividends" not in out.columns


def test_merge_dedupes_overlap_and_sorts():
    full, fetch, _ = fake_source("2020-01-01", "2020-03-31")
    a = fetch(date(2020, 2, 1), date(2020, 4, 1))
    b = fetch(date(2020, 1, 1), date(2020, 2, 10))   # tumpang tindih
    merged = merge_chunks([a, b])
    assert merged.index.is_monotonic_increasing
    assert not merged.index.has_duplicates
    assert len(merged) == len(full)


def test_merge_drops_rows_without_any_price():
    idx = pd.date_range("2024-01-01", periods=3)
    df = pd.DataFrame({"Open": [1, np.nan, 1], "High": [1, np.nan, 1],
                       "Low": [1, np.nan, 1], "Close": [1, np.nan, 1],
                       "Volume": [1, 0, 1]}, index=idx, dtype=float)
    assert len(merge_chunks([df])) == 2


def test_merge_of_nothing_is_empty():
    assert merge_chunks([pd.DataFrame(), None]).empty


# --- collect_history ----------------------------------------------------------

def expected(full):
    return normalize_frame(full)


def test_collect_with_correct_first_date():
    full, fetch, calls = fake_source("1927-12-30", "2026-12-04")
    out = collect_history(fetch, date(2026, 12, 9), date(1927, 12, 30),
                          years=10, overlap_days=5, log=quiet)
    pd.testing.assert_frame_equal(out, expected(full), check_freq=False)
    assert len(calls) == 10 + 1          # 10 bagian maju + 1 cek mundur


def test_collect_recovers_when_metadata_first_date_is_too_late():
    full, fetch, _ = fake_source("1985-03-01", "2026-12-04")
    out = collect_history(fetch, date(2026, 12, 9), date(2001, 6, 15),
                          years=10, overlap_days=5, log=quiet)
    assert out.index.min() == pd.Timestamp("1985-03-01")
    pd.testing.assert_frame_equal(out, expected(full), check_freq=False)


def test_collect_without_first_date_walks_backward():
    full, fetch, _ = fake_source("2004-06-08", "2026-12-07")
    out = collect_history(fetch, date(2026, 12, 9), None,
                          years=10, overlap_days=5, log=quiet)
    pd.testing.assert_frame_equal(out, expected(full), check_freq=False)


def test_collect_small_chunks_same_result():
    full, fetch, _ = fake_source("2014-09-17", "2026-12-07")
    out = collect_history(fetch, date(2026, 12, 9), date(2014, 9, 17),
                          years=1, overlap_days=0, log=quiet)
    pd.testing.assert_frame_equal(out, expected(full), check_freq=False)


def test_collect_unknown_symbol_gives_empty():
    out = collect_history(lambda s, e: pd.DataFrame(), date(2026, 12, 9), None,
                          log=quiet)
    assert out.empty


# --- misc ---------------------------------------------------------------------

def test_quality_report_clean_and_gap():
    full, _, _ = fake_source("2020-01-01", "2020-12-31")
    clean = normalize_frame(full)
    assert quality_report(clean) == []
    holey = clean.drop(clean.loc["2020-05-01":"2020-06-30"].index)
    notes = quality_report(holey)
    assert any("celah" in n for n in notes)


def test_quality_report_lists_dates_of_odd_bars():
    full, _, _ = fake_source("2020-01-01", "2020-03-31")
    df = normalize_frame(full)
    bad = df.index[[3, 10, 20, 30, 40, 50, 60]]
    df.loc[bad, "Close"] = df.loc[bad, "High"] + 1          # Close di atas High
    note = next(n for n in quality_report(df) if "High-Low" in n)
    assert note.startswith("7 bar")
    assert bad[0].strftime("%Y-%m-%d") in note and bad[4].strftime("%Y-%m-%d") in note
    assert bad[5].strftime("%Y-%m-%d") not in note and "+2 lainnya" in note


def test_finalize_columns_is_ohlcv_by_default():
    full, _, _ = fake_source("2020-01-01", "2020-01-31")
    out = finalize_columns(normalize_frame(full))
    assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert str(out["Volume"].dtype) == "Int64"
    csv = out.to_csv(date_format="%Y-%m-%d").splitlines()
    assert csv[0] == "Date,Open,High,Low,Close,Volume"
    assert csv[1].endswith(",1000")                      # volume tanpa ".0"


def test_finalize_columns_adj_close_goes_last():
    full, _, _ = fake_source("2020-01-01", "2020-01-31")
    out = finalize_columns(normalize_frame(full), adj_close=True)
    assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume", "Adj Close"]
    # tanpa kolom Adj Close di sumber (mode --adjusted): tetap OHLCV saja
    no_adj = normalize_frame(full).drop(columns="Adj Close")
    assert list(finalize_columns(no_adj, adj_close=True).columns)[-1] == "Volume"


def test_finalize_columns_adds_missing_volume_as_empty():
    full, _, _ = fake_source("2020-01-01", "2020-01-10")
    out = finalize_columns(normalize_frame(full).drop(columns="Volume"))
    assert list(out.columns)[-1] == "Volume" and out["Volume"].isna().all()
    assert any("Volume tidak tersedia" in n for n in quality_report(out))


def test_quality_report_volume_notes():
    full, _, _ = fake_source("2020-01-01", "2020-03-31")
    df = finalize_columns(normalize_frame(full))
    df.iloc[[5, 6], df.columns.get_loc("Volume")] = 0
    df.iloc[9, df.columns.get_loc("Volume")] = pd.NA
    notes = quality_report(df)
    assert any(n.startswith("2 hari dengan Volume 0") and df.index[5].strftime("%Y-%m-%d") in n for n in notes)
    assert any(n.startswith("1 baris tanpa Volume") for n in notes)
    df["Volume"] = 0
    assert any(n.startswith("Volume selalu 0") for n in quality_report(df))


def test_clean_tickers_strips_invisible_chars_and_dupes():
    assert clean_tickers(["﻿aapl, bbca.jk;^jkse  AAPL btc-usd"]) == [
        "AAPL", "BBCA.JK", "^JKSE", "BTC-USD"]
    assert clean_tickers(["  ", "﻿"]) == []


def test_output_filename_matches_chronogaze_style():
    assert output_filename("UNVR.JK") == "UNVR.csv"
    assert output_filename("bbca.jk") == "BBCA.csv"
    assert output_filename("^JKSE") == "^JKSE.csv"
    assert output_filename("^XAU") == "^XAU.csv"
    assert output_filename("BTC-USD") == "BTC-USD.csv"
    assert output_filename("USDIDR=X") == "USDIDR=X.csv"
    assert output_filename("IBKD.SI") == "IBKD.SI.csv"     # hanya .JK yang dibuang
    assert output_filename("CON") == "CON_.csv"            # nama terlarang Windows


def test_find_name_collisions():
    assert find_name_collisions(["BBCA.JK", "BBRI.JK", "AAPL"]) == {}
    assert find_name_collisions(["BBCA.JK", "BBRI.JK", "BBCA"]) == {"BBCA.csv": ["BBCA.JK", "BBCA"]}
