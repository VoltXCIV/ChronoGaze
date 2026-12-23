import pandas as pd

from shared import instruments as ins
from shared import price_update as pu
from shared import tv_data as tv
from shared.db_update import update_database
from shared.tv_align import realign


def _frame(dates, close, volume=100.0):
    d = pd.to_datetime(dates)
    return pd.DataFrame({"Date": d, "Open": close, "High": close + 1, "Low": close - 1, "Close": close,
                         "AdjClose": close, "Volume": volume})


def test_symbol_decides_the_source(monkeypatch):
    assert tv.is_tv_symbol("COMEX:GC1!") and tv.is_tv_symbol("NYMEX:CL1!")
    assert not any(tv.is_tv_symbol(s) for s in ("GC=F", "^JKSE", "BTC-USD", "BBCA.JK", "", None))
    monkeypatch.setattr(pu, "fetch_tv", lambda s, start: "tv")
    monkeypatch.setattr(pu, "fetch_yahoo", lambda s, start: "yahoo")
    assert pu.fetch_daily("COMEX:GC1!", None) == "tv" and pu.fetch_daily("GC=F", None) == "yahoo"


def test_evening_open_belongs_to_the_next_trading_day():
    # Sunday 18:00 New York (23:00 UTC) opens Monday's session; also before 1970
    t = lambda s: (pd.Timestamp(s) - pd.Timestamp("1970-01-01")).total_seconds()
    bars = {t("2026-12-20 23:00"): [t("2026-12-20 23:00"), 1, 2, 0.5, 1.5, 9], t("1969-06-01 22:00"): [t("1969-06-01 22:00"), 1, 1, 1, 1]}
    df = tv.bars_to_frame(bars, "America/New_York")
    assert df["Date"].dt.strftime("%Y-%m-%d").tolist() == ["1969-06-02", "2026-12-21"]
    assert df["Volume"].tolist() == [0.0, 9]


def test_messages_round_trip():
    raw = tv.encode("a", 1) + tv.encode("b", "x")
    assert tv.decode(raw) == ['{"m":"a","p":[1]}', '{"m":"b","p":["x"]}']


def test_tv_file_refreshes_its_last_bars(tmp_path):
    p = tmp_path / "GC1!.csv"
    days = pd.bdate_range("2026-12-01", periods=8)
    rows = [f"{d:%Y-%m-%d},10,11,9,10,{0 if i >= 6 else 100}" for i, d in enumerate(days)]
    p.write_text("Date,Open,High,Low,Close,Volume\n" + "\n".join(rows) + "\n", encoding="utf-8")
    new = _frame(pd.bdate_range("2026-12-01", periods=9), 20.0)
    res = pu.update_price_file(p, fetch=lambda s, start: new, symbol="COMEX:GC1!")
    out = pd.read_csv(p)
    assert res.status == "updated" and res.added == 1 and "TradingView" in res.message
    assert out["Close"].tolist() == [10] * 3 + [20] * 6          # last 5 rewritten, 1 added, older kept
    assert out["Date"].is_unique and out["Date"].is_monotonic_increasing
    # a Yahoo file still replaces only its last bar
    p.write_text("Date,Open,High,Low,Close,Volume\n" + "\n".join(rows) + "\n", encoding="utf-8")
    pu.update_price_file(p, fetch=lambda s, start: new, symbol="GC=F")
    assert pd.read_csv(p)["Close"].tolist() == [10] * 7 + [20] * 2


def test_database_update_of_a_tv_symbol_missing_from_the_batch(tmp_path):
    (tmp_path / "GC1!.csv").write_text("Date,Open,High,Low,Close,Volume\n2026-12-01,10,11,9,10,5\n", encoding="utf-8")
    asked, single = [], []
    update_database([{"file": "GC1!.csv", "symbol": "COMEX:GC1!"}], tmp_path,
                    fetch_many=lambda syms, start: asked.extend(syms) or {},
                    fetch_single=lambda s, start: single.append(s) or _frame(["2026-12-01", "2026-12-02"], 10.0),
                    status_path=tmp_path / "s.json", lock_path=tmp_path / "l.lock")
    assert asked == single and single == ["COMEX:GC1!"]


def test_pips_of_the_tv_futures():
    row = lambda s: {"names": set(), "category": "Komoditas", "symbol": s, "pip": None}
    assert ins.pip_size("GC1!", row("COMEX:GC1!"))[0] == 0.1 and ins.pip_size("CL1!", row("NYMEX:CL1!"))[0] == 0.01


def test_yahoo_symbols_and_codes_to_tradingview():
    for a, b in {"BBCA.JK": "IDX:BBCA", "BBCA": "IDX:BBCA", "^JKSE": "IDX:COMPOSITE", "JPY=X": "FX_IDC:USDJPY",
                 "EURUSD=X": "FX_IDC:EURUSD", "BTC-USD": "CRYPTO:BTCUSD", "comex:gc1!": "COMEX:GC1!"}.items():
        assert tv.to_tv(a) == b
    assert tv.to_tv("^UNKNOWN") is None and tv.to_tv("") is None


def test_batch_goes_to_the_source_of_each_symbol(monkeypatch):
    from shared import db_update as du
    monkeypatch.setattr(du, "fetch_tv_many", lambda syms, start: {s: "tv" for s in syms})
    monkeypatch.setattr(du, "fetch_recent", lambda syms, start: {s: "yahoo" for s in syms})
    assert du.fetch_recent_all(["IDX:BBCA", "^ODD"], None) == {"IDX:BBCA": "tv", "^ODD": "yahoo"}


def _walk(n=60, seed=1):
    import numpy as np
    c = (1000 * np.cumprod(1 + np.random.default_rng(seed).normal(0, 0.01, n))).round()
    return _frame(pd.bdate_range("2026-01-01", periods=n), pd.Series(c))


def test_realign_missing_split_and_whole_file():
    t = _walk()
    old = t.copy()
    px = ["Open", "High", "Low", "Close"]
    old.loc[:29, px] *= 5                                   # split on bar 30 missing in the old rows
    old.loc[:29, "Volume"] /= 5
    new, notes = realign(old, t)
    assert len(notes) == 1 and new["Close"].tolist() == t["Close"].tolist() and set(new["Volume"]) == {100}
    old = t.copy()
    old[px] *= 5                                            # split after the last bar of the file
    new, notes = realign(old, t)
    assert "seluruh file" in notes[0] and new["Close"].tolist() == t["Close"].tolist()
    assert realign(t, t) == (t, []) or realign(t, t)[1] == []


def test_realign_keeps_the_file_when_tradingview_is_unadjusted():
    good = _walk()
    t = good.copy()
    t.loc[:29, ["Open", "High", "Low", "Close"]] *= 5       # TradingView's own old rows lack the split
    new, notes = realign(good, t)
    assert notes == [] and new["Close"].tolist() == good["Close"].tolist()


def test_frozen_bars_take_the_real_ones():
    t = _walk()
    old = t.copy()
    old.loc[20:40, ["Open", "High", "Low", "Close"]] = 1525.0
    old.loc[20:40, "Volume"] = 0
    t2 = t.drop(index=30)                                   # nobody traded that day: no TradingView bar
    new, notes = realign(old, t2)
    assert notes == ["20 missing days filled from TradingView"] and len(new) == len(old)
    want = t["Close"].copy()
    want[30] = want[29]
    assert new["Close"].tolist() == want.tolist()


def test_update_after_a_split_realigns_and_keeps_a_copy(tmp_path):
    t = _walk()
    p = tmp_path / "PRDA.csv"
    old = t.iloc[:55].copy()
    old[["Open", "High", "Low", "Close"]] *= 5
    pu.write_price_file(p, old)
    res = pu.update_price_file(p, fetch=lambda s, start: t[t["Date"] >= start], symbol="IDX:PRDA",
                               fetch_full=lambda s: t, backup_dir=tmp_path / "bk")
    out = pd.read_csv(p)
    assert res.status == "updated" and res.added == 5 and "split" in res.message
    assert out["Close"].tolist() == t["Close"].tolist() and len(list((tmp_path / "bk").glob("*.csv"))) == 1


def test_suspended_stock_is_not_an_error(tmp_path):
    p = tmp_path / "ABBA.csv"
    pu.write_price_file(p, _walk())
    res = pu.update_price_file(p, fetch=lambda s, start: _walk().iloc[0:0], symbol="IDX:ABBA")
    assert res.status == "up_to_date"
