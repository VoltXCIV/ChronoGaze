"""Backtests of IHSG stocks leave out bars with Open = High = Low = Close and volume 0."""
import pandas as pd

from shared.idx_filter import empty_bars, is_idx_stock, traded_bars
from shared.swing_detector import tag_bars


def _df(rows):
    d = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close", "Volume"], dtype=float)
    d.insert(0, "Date", pd.bdate_range("2026-01-01", periods=len(d)))
    return d


ROWS = [(10, 11, 9, 10, 5), (12, 15, 11, 14, 5),
        (14, 14, 14, 14, 0),            # empty: dropped
        (13, 13, 13, 13, 7),            # flat but traded: kept
        (12, 13, 11, 12, 0),            # volume 0 but the price moved: kept
        (9, 10, 8, 9, 5), (10, 12, 9, 11, 5)]


def test_only_flat_bars_without_volume_are_empty():
    assert empty_bars(_df(ROWS)).tolist() == [False, False, True, False, False, False, False]


def test_traded_bars_finds_the_swings_again():
    tagged = tag_bars(_df(ROWS))
    out = traded_bars(tagged)
    want = tag_bars(_df(ROWS).drop(index=2).reset_index(drop=True))
    pd.testing.assert_frame_equal(out, want)
    assert len(tagged) == 7 and traded_bars(want) is want


def test_file_without_volume_data_is_left_alone():
    d = _df([(10, 10, 10, 10, 0)] * 5)
    assert not empty_bars(d).any() and not empty_bars(d.drop(columns="Volume")).any()


def test_only_idx_stocks():
    assert is_idx_stock("IDX:BBCA") and is_idx_stock("BBCA.JK")
    for s in ("IDX:COMPOSITE", "TVC:DJI", "FX_IDC:USDIDR", "CRYPTO:BTCUSD", "COMEX:GC1!", "^JKSE", "", None):
        assert not is_idx_stock(s)
