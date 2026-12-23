import numpy as np
import pandas as pd
import pytest

from shared import fear_greed as fg
from shared import fear_greed_store as store

CODES = [f"S{i:03}" for i in range(130)]


@pytest.fixture(scope="module")
def market():
    rng = np.random.default_rng(3)
    days = pd.bdate_range("2020-01-01", periods=1300)
    common = rng.normal(0, .008, (1300, 1))
    close = pd.DataFrame(1000 * np.exp(np.cumsum(common + rng.normal(0, .015, (1300, 130)), axis=0)), index=days, columns=CODES)
    line = lambda s: pd.Series(1000 * np.exp(np.cumsum(rng.normal(0, s, 1300))), index=days)
    return {"ihsg": pd.Series(5000 * np.exp(np.cumsum(common[:, 0])), index=days), "close": close, "high": close * 1.01, "low": close * .99,
            "volume": pd.DataFrame(rng.uniform(1e5, 1e6, (1300, 130)), index=days, columns=CODES), "gold": line(.01), "rupiah": line(.004)}


def test_scores_and_index_stay_between_0_and_100(market):
    out = fg.compute(market)
    assert len(out) and out["index"].between(0, 100).all()
    assert out[list(fg.PARTS)].iloc[-1].notna().all()
    assert out["index"].iloc[-1] == pytest.approx(out[list(fg.PARTS)].iloc[-1].mean())


def test_past_values_do_not_change_when_new_days_arrive(market):
    cut = market["ihsg"].index[1000]
    early = fg.compute({k: v.loc[:cut] for k, v in market.items()})
    late = fg.compute(market).loc[:cut]
    pd.testing.assert_frame_equal(early, late, check_freq=False)


def test_gold_and_rupiah_of_the_same_day_are_not_used(market):
    changed = {**market, "gold": market["gold"].copy(), "rupiah": market["rupiah"].copy()}
    changed["gold"].iloc[-1] *= 2
    changed["rupiah"].iloc[-1] *= 2
    pd.testing.assert_series_equal(fg.raw_parts(changed).iloc[-1], fg.raw_parts(market).iloc[-1])


def test_a_crash_is_fear_and_a_rally_is_greed(market):
    def ending(daily):
        path = pd.Series(np.r_[np.ones(1270), np.cumprod(np.full(30, 1 + daily))], index=market["ihsg"].index)
        return fg.compute({**market, "ihsg": market["ihsg"] * path, **{k: market[k].mul(path, axis=0) for k in ("close", "high", "low")}}).iloc[-1]
    crash, rally = ending(-.03), ending(.03)
    for part in ("momentum", "strength", "breadth", "haven"):
        assert crash[part] < 10 and rally[part] > 90, part
    assert crash["index"] < 35 and rally["index"] > 55


def test_weaker_rupiah_is_fear(market):
    path = np.r_[np.ones(1290), np.linspace(1, 1.2, 10)]
    assert fg.compute({**market, "rupiah": market["rupiah"] * path})["rupiah"].iloc[-1] < 5


def test_one_false_rupiah_price_changes_little(market):
    usd = market["rupiah"].copy()
    usd.iloc[-2] *= 1.10
    a, b = (fg.raw_parts({**market, "rupiah": s})["rupiah"].iloc[-1] for s in (usd, market["rupiah"]))
    assert abs(a - b) < 2


def test_an_unadjusted_split_is_not_a_fall(market):
    split = {**market, "close": market["close"].copy()}
    split["close"].iloc[-1, 0] /= 10
    split["volume"] = market["volume"].copy()
    split["volume"].iloc[-1, 0] *= 1000
    assert fg.raw_parts(split)["breadth"].iloc[-1] == pytest.approx(fg.raw_parts(market)["breadth"].iloc[-1], abs=2)


def test_without_gold_the_index_uses_the_other_parts(market):
    out = fg.compute({**market, "gold": pd.Series(dtype=float, index=pd.DatetimeIndex([]))})
    assert out["haven"].isna().all() and out["index"].notna().any()


@pytest.mark.parametrize("value, name", [(0, "Extreme fear"), (24.9, "Extreme fear"), (25, "Fear"), (45, "Neutral"), (54.9, "Neutral"),
                                         (55, "Greed"), (75, "Extreme greed"), (100, "Extreme greed"), (float("nan"), "")])
def test_zones(value, name):
    assert fg.zone(value) == name


def test_after_zones():
    days = pd.bdate_range("2024-01-01", periods=6)
    r = {row["zone"]: row for row in fg.after_zones(pd.DataFrame({"ihsg": [100, 110, 121, 100, 110, 99], "index": [10, 10, 50, 10, 50, 50]}, index=days), (1,))}
    assert (r["Extreme fear"]["days"], r["Extreme fear"]["visits"]) == (3, 2)
    assert r["Extreme fear"][1]["mean"] == pytest.approx(10) and r["Extreme fear"][1]["up"] == 100
    assert r["Any day"][1]["n"] == 5 and r["Greed"][1]["mean"] is None


def test_load_market_skips_holidays_and_missing_files(tmp_path):
    def save(name, dates, closes):
        pd.DataFrame({"Date": dates, "Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": 5}).to_csv(tmp_path / f"{name}.csv", index=False)
    save("^JKSE", ["2024-01-01", "2024-01-02", "2024-01-03"], [1, 2, 3])
    save("AAAA", ["2024-01-02", "2024-01-03", "2024-01-03", "2024-01-06"], [5, 6, 7, 8])
    m = fg.load_market(tmp_path, ["AAAA", "GONE"], ["2024-01-01"])
    assert list(m["ihsg"]) == [2, 3] and list(m["close"].columns) == ["AAAA"]
    assert list(m["close"]["AAAA"]) == [5, 7] and m["gold"].empty


def test_on_bars_takes_the_last_value_of_each_candle():
    index = pd.Series([10., 20, 30, 40, 50], index=pd.to_datetime(["2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09", "2024-01-12"]))
    on = lambda dates, **k: fg.on_bars(index, pd.Series(pd.to_datetime(dates)), **k)
    assert on(["2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08"]) == [None, 10, 20, 50]      # the newest candle: the newest value
    assert on(["2024-01-01", "2024-01-08"]) == [20, 50]                                          # weeks, dated on their Monday
    assert on(["2024-01-08 09:00", "2024-01-09 09:00"], intraday=True) == [20, 30]               # today's value is not known yet
    assert on(["2024-01-12", "2024-03-01"]) == [50, None]


@pytest.fixture
def saved(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "SAVED", tmp_path / "fear_greed.csv")
    monkeypatch.setattr(store, "_known", {"version": None, "result": None})
    monkeypatch.setenv("CHRONOGAZE_NO_SCHEDULER", "1")
    return tmp_path


def test_chart_gets_saved_values_without_calculating(saved, monkeypatch):
    monkeypatch.setattr(fg, "load_market", lambda *a: pytest.fail("the chart must not wait for this"))
    assert store.last_index(saved) is None
    index = pd.Series([12.34, 56.7], index=pd.to_datetime(["2024-01-04", "2024-01-05"]))
    store._save(index)
    assert list(store.last_index(saved)) == [12.34, 56.7]


def test_result_is_calculated_once_until_prices_change(saved, monkeypatch, market):
    calls = []
    monkeypatch.setattr(fg, "load_market", lambda *a: calls.append(1) or market)
    (saved / "^JKSE.csv").write_text("Date,Close\n2024-01-04,1\n")
    first = store.result(saved)
    (saved / "BBCA.csv").write_text("Date,Close\n2024-01-04,9\n")        # opening a ticker rewrites its own file
    assert store.result(saved) is first and len(calls) == 1
    (saved / "^JKSE.csv").write_text("Date,Close\n2024-01-04,1\n2024-01-05,2\n")
    store.result(saved)
    assert len(calls) == 2 and store.last_index(saved).iloc[-1] == pytest.approx(first[0]["index"].iloc[-1])
