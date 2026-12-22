import numpy as np
import pandas as pd
import pytest

from shared.combo_backtest import KIND_PHASE, KIND_RETRO, KIND_SIGN, evaluate_combo, find_combo
from shared.combo_search import search
from shared.ephemeris import load_ephemeris

KINDS = [KIND_SIGN, KIND_RETRO, KIND_PHASE]
TRUE = ("Moon in Leo", "Saturn retrograde")
START, END = "2006-01-02", "2026-01-02"


@pytest.fixture(scope="module")
def eph():
    return load_ephemeris()


def _bars(eph=None, seed=0):
    """Daily bars with random swings; with `eph`, one more swing inside every TRUE overlap."""
    rng = np.random.default_rng(seed)
    d = pd.bdate_range(START, END)
    p = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(d))))
    tag = np.where(rng.random(len(d)) < 0.12, "SH", "").astype(object)
    if eph is not None:
        for r in find_combo(eph, list(TRUE))[0].itertuples():
            i = d.searchsorted(r.start.normalize())
            if i < len(d) and d[i] <= r.end:
                tag[i] = "SL"
    return pd.DataFrame({"Date": d, "Open": p, "High": p * 1.01, "Low": p * 0.99, "Close": p, "Tag": tag})


@pytest.fixture(scope="module")
def found(eph):
    return search(_bars(eph), eph, START, END, KINDS, shifts=400)


def test_a_real_effect_comes_first_and_holds(found):
    top = found["table"].iloc[0]
    assert set(top["names"]) == set(TRUE) and top["holds"] and top["value"] == 1 and top["test_value"] == 1
    assert top["added"] > 0.4 and top["test_p"] <= 0.01


def test_random_prices_bring_as_many_candidates_as_chance_says(eph):
    m = search(_bars(seed=5), eph, START, END, KINDS, shifts=400)["meta"]
    assert m["tried"] > 500 and m["p_all"] > 0.02
    assert m["candidates"] <= m["chance_high"] * 1.5
    assert m["holds"] <= 3 * m["holds_chance"] + 3


def test_same_numbers_as_the_single_backtest(eph, found):
    row, m = found["table"].iloc[0], found["meta"]
    periods, parts = find_combo(eph, list(row["names"]))
    for a, b, n, val, exp in ((START, m["split"] - pd.Timedelta(days=1), "samples", "value", "expected"),
                              (m["split"], END, "test_samples", "test_value", "test_expected")):
        r = evaluate_combo(_bars(eph), periods, parts, a, b)
        assert r["meta"]["samples"] == row[n]
        assert abs(r["stats"].loc["swing", "value"] - row[val]) < 1e-6
        assert abs(r["stats"].loc["swing", "expected"] - row[exp]) < 1e-6
        if n == "samples":
            assert abs(r["meta"]["added"] - row["added"]) < 1e-6


def test_choice_of_combinations_ignores_prices(eph, found):
    assert not any("Pluto in" in n for names in found["table"]["names"] for n in names)
    flat = _bars()
    flat["Tag"] = ""
    r = search(flat, eph, START, END, KINDS, shifts=200)
    assert r["meta"]["candidates"] == 0 and r["table"].empty


def test_three_conditions_must_beat_their_pair(eph):
    r = search(_bars(eph), eph, START, END, KINDS, three=True, shifts=200)
    three = r["table"][r["table"]["size"] == 3]
    assert len(three) and (three["added"] > 0).all()
    pairs = [set(n) for n in r["table"].loc[r["table"]["size"] == 2, "names"]]
    assert all(any(p < set(n) for p in pairs) for n in three["names"])


def test_short_data_is_refused(eph):
    with pytest.raises(ValueError):
        search(_bars().head(50), eph, START, END)
