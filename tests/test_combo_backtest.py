import numpy as np
import pandas as pd
import pytest

from shared.backtest import retro_periods, sign_periods
from shared.combo_backtest import active, evaluate_combo, find_combo, intersect, possible_conditions
from shared.ephemeris import load_ephemeris

A, B = pd.Timestamp("2004-06-08"), pd.Timestamp("2026-12-22")


@pytest.fixture(scope="module")
def eph():
    return load_ephemeris()


def _in(df, a=A, b=B):
    return df[(df["start"] >= a) & (df["end"] <= b)].reset_index(drop=True)


def _close(x, y):
    return abs((pd.DatetimeIndex(x) - pd.DatetimeIndex(y)).total_seconds()).max() < 1


def test_intersect():
    x, y = np.array([[0, 5], [8, 10.]]), np.array([[1, 2], [4, 9.]])
    assert intersect(x, y).tolist() == [[1, 2], [4, 5], [8, 9]]
    assert intersect(x, np.empty((0, 2))).shape == (0, 2)


def test_single_conditions_match_the_backtest(eph):
    for name in ("Moon in Sagittarius", "Mercury in Leo"):
        planet, sign = name.split(" in ")
        sp = sign_periods(eph, A, B, [planet])
        sp = sp[sp["sign"] == sign]
        got = _in(find_combo(eph, [name])[0])
        assert len(got) == len(sp) and _close(got["start"], sp["start"]) and _close(got["end"], sp["end"])
    rp = retro_periods(eph, A, B)
    rp = rp[rp["planet"] == "Mercury"]
    got = _in(find_combo(eph, ["Mercury retrograde"])[0])
    assert len(got) == len(rp) and _close(got["start"], rp["start"])


def test_combination_against_a_brute_force_grid(eph):
    names = ["New Moon", "Mercury retrograde", "Mercury Sextile Venus"]
    got = _in(find_combo(eph, names, orb=6, phase_days=2)[0])
    t = np.arange(0, len(eph["ut"]) - 1, 0.05)          # 36-minute steps
    g = np.arange(len(eph["ut"]))
    f = {b: np.interp(t, g, eph[b]) for b in ("Sun", "Moon", "Mercury", "Venus")}
    sep = np.abs((f["Mercury"] - f["Venus"] + 180) % 360 - 180)
    retro = np.interp(t, g, np.gradient(eph["Mercury"])) < 0
    from shared.backtest import _crossings
    exact = _crossings(eph["Moon"] - eph["Sun"], 0)
    j = np.clip(np.searchsorted(exact, t), 1, len(exact) - 1)
    near = np.minimum(np.abs(t - exact[j - 1]), np.abs(t - exact[j])) <= 4
    days = (near & retro & (np.abs(sep - 60) <= 6))
    ut0 = pd.Timestamp("2000-01-01 19:00") + pd.Timedelta(days=eph["ut"][0])
    when = ut0 + pd.to_timedelta(t * 0.5, unit="D")
    m = days & (when >= A) & (when <= B)
    assert len(got) > 0
    assert abs((got["end"] - got["start"]).sum() / pd.Timedelta(days=1) - m.sum() * 0.025) < 0.05 * len(got)


def test_aspect_orb_and_impossible_conditions(eph):
    iv = active(eph, "Sun Square Mars", orb=3)
    mid = np.interp(iv.mean(1)[1:-1], np.arange(len(eph["ut"])), eph["Sun"] - eph["Mars"])
    assert (np.abs(np.abs((mid + 180) % 360 - 180) - 90) <= 3).all()
    names = possible_conditions(eph)
    assert "Sun Trine Venus" not in names and "Mercury Sextile Venus" in names and "Pluto in Capricorn" in names
    assert len(find_combo(eph, ["Moon in Leo", "Moon in Aries"])[0]) == 0


def _bars(n=400, swing_days=()):
    d = pd.date_range("2024-01-01", periods=n)
    tag = np.full(n, "", object)
    for i, k in enumerate(swing_days):
        tag[k] = "SH" if i % 2 == 0 else "SL"
    p = np.full(n, 100.0)
    return pd.DataFrame({"Date": d, "Open": p, "High": p + 1, "Low": p - 1, "Close": p, "Tag": tag})


def _periods(days, length=2):
    s = pd.Timestamp("2024-01-01") + pd.to_timedelta(np.asarray(days), unit="D")
    return pd.DataFrame({"start": s + pd.Timedelta(hours=1), "end": s + pd.Timedelta(days=length - 1, hours=2)})


def test_real_effect_is_found_and_compared_with_equal_lengths():
    days = np.arange(10, 380, 19)                        # a swing inside every sample, nowhere else
    r = evaluate_combo(_bars(swing_days=days), _periods(days), {"A": _periods(days, 6)}, "2024-01-01", "2025-02-03")
    s = r["stats"].loc["swing"]
    assert r["meta"]["samples"] == len(days) and s["value"] == 1
    assert abs(s["expected"] - 2 * len(days) / 397) < 0.003       # 2-day stretches anywhere
    assert s["p"] < 0.06 and s["lift"] > 9
    a = r["components"].iloc[0]
    assert a["periods"] == len(days) and a["swing"] == 0 and r["meta"]["added"] == 1   # A alone has none
    assert r["samples"]["bars"].eq(2).all() and [h["samples"] for h in r["halves"]] == [10, 10]


def test_no_effect_is_not_passed_and_few_samples_never_pass():
    rng = np.random.default_rng(3)
    bars = _bars(swing_days=np.sort(rng.choice(np.arange(2, 398), 90, replace=False)))
    per = _periods(np.sort(rng.choice(np.arange(5, 390), 30, replace=False)))
    r = evaluate_combo(bars, per, {"A": per}, "2024-01-01", "2025-02-03")
    assert not r["meta"]["passed"] and 0.05 < r["stats"].loc["swing", "p"] <= 1
    days = np.arange(10, 90, 19)
    r = evaluate_combo(_bars(swing_days=days), _periods(days), {}, "2024-01-01", "2025-02-03")
    assert r["meta"]["samples"] == 5 and not r["meta"]["passed"]


def test_change_trend_and_window():
    bars = _bars()
    bars["Close"] = np.arange(400) + 100.0
    bars["Open"] = bars["Close"] - 1
    r = evaluate_combo(bars, _periods([10, 50], 3), {}, "2024-01-01", "2025-02-03", window=2)
    x = r["samples"].iloc[0]
    assert x.open_start == 109 and x.close_end == 112 and abs(x.change_pct - (112 / 109 - 1) * 100) < 1e-9
    assert x.bar_start == pd.Timestamp("2024-01-09") and x.bar_end == pd.Timestamp("2024-01-15") and x.bars == 3


def test_closed_days_and_no_overlap():
    bars = _bars()
    bars = bars[bars["Date"].dt.day_of_week < 5].reset_index(drop=True)
    sat = _periods([5, 12, 14])                          # 6-7 Jan and 13-14 Jan 2024 are weekends
    assert evaluate_combo(bars, sat, {}, "2024-01-01", "2025-02-03")["meta"]["samples"] == 1
    assert evaluate_combo(bars, sat, {}, "2024-01-01", "2025-02-03", window=1)["meta"]["samples"] == 3
    r = evaluate_combo(bars, sat.iloc[:0], {"A": sat}, "2024-01-01", "2025-02-03")
    assert r["meta"]["samples"] == 0 and not r["meta"]["passed"]
