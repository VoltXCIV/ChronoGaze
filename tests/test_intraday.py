"""Intraday candles for the chart's timeframe buttons (shared/intraday.py) and monthly backtest slots."""
import numpy as np
import pandas as pd
import pytest

from shared import intraday as it
from shared import tv_data as tv
from shared.backtest import _calendar, bar_timeframe, timeframe_label
from shared.swing_detector import tag_bars
from shared.timeframe import resample_ohlc


def _bars(start, n, close=100.0, minutes=5):
    c = np.full(n, close)
    return pd.DataFrame({"Date": pd.date_range(start, periods=n, freq=f"{minutes}min"), "Open": c, "High": c + 1,
                         "Low": c - 1, "Close": c, "Volume": 1.0})


def test_history_grows_and_the_running_bar_is_not_stored(tmp_path):
    a, b = _bars("2026-12-01", 100), _bars("2026-12-01 05:00", 100, 100.5)
    r = it.load_intraday("IDX:BBCA", "5", lambda s, m: a, tmp_path)
    assert len(r.df) == 100 and not r.alternative and r.symbol == "IDX:BBCA"
    assert len(pd.read_csv(tmp_path / "IDX_BBCA_5.csv")) == 99
    r = it.load_intraday("IDX:BBCA", "5", lambda s, m: b, tmp_path)
    assert len(r.df) == 160 and r.df["Close"].iloc[59] == 100 and r.df["Close"].iloc[60] == 100.5   # new bar wins
    assert not list(tmp_path.glob("*.tmp"))


def test_split_rescales_the_stored_bars(tmp_path):
    it.load_intraday("IDX:X", "60", lambda s, m: _bars("2026-12-01", 100, 500), tmp_path)
    r = it.load_intraday("IDX:X", "60", lambda s, m: _bars("2026-12-01 05:00", 100, 100), tmp_path)
    assert len(r.df) == r.total == 160 and set(r.df["Close"]) == {100} and r.df["Volume"].iloc[0] == 5


def test_unrelated_stored_bars_are_left_out_but_kept_aside(tmp_path):
    odd = _bars("2026-12-01", 100, 500)
    odd["Close"] = np.linspace(300, 900, 100)
    it.load_intraday("IDX:X", "60", lambda s, m: odd, tmp_path)
    r = it.load_intraday("IDX:X", "60", lambda s, m: _bars("2026-12-01 05:00", 100, 100), tmp_path)
    assert len(r.df) == 100 and len(list(tmp_path.glob("*.bak"))) == 1


def test_us_futures_use_the_spot_series(tmp_path):
    asked = []
    r = it.load_intraday("COMEX:GC1!", "5", lambda s, m: asked.append((s, m)) or _bars("2026-12-01", 50), tmp_path)
    assert asked == [("OANDA:XAUUSD", "5")] and r.alternative


def test_failure_uses_the_stored_bars_or_explains(tmp_path):
    def down(s, m):
        raise TimeoutError("putus")
    with pytest.raises(RuntimeError, match="1H"):
        it.load_intraday("IDX:X", "60", down, tmp_path)
    with pytest.raises(RuntimeError, match="tidak punya data"):
        it.load_intraday("IDX:X", "60", lambda s, m: _bars("2026-12-01", 0), tmp_path)
    it.load_intraday("IDX:X", "60", lambda s, m: _bars("2026-12-01", 100), tmp_path)
    r = it.load_intraday("IDX:X", "60", down, tmp_path)
    assert r.stale == "putus" and len(r.df) == 99


class _Socket:
    """Answers like TradingView: one batch of bars, then silence apart from heartbeats."""
    def __init__(self, bars):
        self.sent, self.bars, self.step = [], bars, 0

    def send(self, m):
        self.sent.append(m)

    def recv(self, timeout=None):
        session = tv.json.loads(tv.decode(self.sent[0])[0])["p"][0]
        self.step += 1
        if self.step == 1 and self.bars:
            return tv.encode("timescale_update", session, {"sds": {"s": [{"v": b} for b in self.bars]}})
        if self.step <= 2:
            return tv.encode("series_completed", session, "sds")
        return "~m~4~m~~h~1"


def test_symbol_without_bars_ends_at_once():
    ws = _Socket([])
    assert tv._read_bars(ws, "SGX:AMAF1!", None, "60")[0] == {} and ws.step <= 2


def test_heartbeats_alone_do_not_wait_forever(monkeypatch):
    clock = iter(range(0, 10_000, 10))
    monkeypatch.setattr(tv.time, "monotonic", lambda: next(clock))
    bars, _ = tv._read_bars(_Socket([[60.0, 1, 2, 0.5, 1.5, 3]]), "X:Y", None, "1")
    assert list(bars) == [60.0]


def test_monthly_candles_have_one_slot_each():
    d = pd.date_range("2015-01-01", "2026-12-01", freq="D")
    x = pd.Series(np.arange(len(d)) % 50 + 100.0)
    m = tag_bars(resample_ohlc(pd.DataFrame({"Date": d, "Open": x, "High": x + 1, "Low": x - 1, "Close": x,
                                             "Volume": 1.0}), "M"))
    tf = bar_timeframe(m["Date"])
    cal = _calendar(m, tf)
    assert timeframe_label(tf) == "1 bulan" and cal.bar_slot.tolist() == list(range(len(m)))
    assert (cal.slot_start(cal.bar_slot) == m["Date"].to_numpy()).all()
    assert cal.slot(pd.Series([pd.Timestamp("2015-03-31 23:00")])).tolist() == [2]
