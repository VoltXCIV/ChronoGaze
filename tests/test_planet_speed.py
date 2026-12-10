import numpy as np
import pandas as pd
import pytest

from shared import planet_speed as ps
from shared.ephemeris import BODIES


def test_sun_and_moon_speed_ranges():
    sun = ps.speed_at("Sun", "2026-01-03 12:00")      # near perihelion: Sun fastest (~1.02 deg/day)
    assert 1.01 < sun["speed"] < 1.025 and sun["state"] == ps.STATE_FAST and not sun["retrograde"]
    sun = ps.speed_at("Sun", "2026-07-04 12:00")      # near aphelion: slowest (~0.953)
    assert 0.95 < sun["speed"] < 0.96 and sun["state"] == ps.STATE_SLOW
    moon = ps.speed_at("Moon", "2026-12-09 12:00")
    assert 11.7 < moon["speed"] < 15.4


def test_station_and_retrograde():
    # Mars stations retrograde on 10 Jan 2027 (~20:00 WIB) at 10 deg Virgo
    st = ps.speed_at("Mars", "2027-01-10 20:00")
    assert abs(st["speed"]) < 0.01 and st["state"] == ps.STATE_STATION
    assert st["sign"] == "Virgo" and 9.5 < st["deg_in_sign"] < 10.5
    rx = ps.speed_at("Mars", "2027-02-15 12:00")
    assert rx["speed"] < 0 and rx["retrograde"] and rx["state"] == ps.STATE_RETRO


def test_timezone_aware_input_matches_wib():
    a = ps.speed_at("Moon", "2026-12-09 19:00")
    b = ps.speed_at("Moon", pd.Timestamp("2026-12-09 12:00", tz="UTC"))
    assert a["lon"] == pytest.approx(b["lon"], abs=1e-9)


def test_all_speeds_has_every_body():
    df = ps.all_speeds("2026-12-09 12:00")
    assert df["body"].tolist() == BODIES
    assert set(df["state"]) <= {ps.STATE_RETRO, ps.STATE_STATION, ps.STATE_SLOW, ps.STATE_NORMAL, ps.STATE_FAST}


def test_series_matches_direct_speed():
    from shared.ephemeris import load_ephemeris
    eph = load_ephemeris()
    frame = ps.speed_frame(eph, "2026-12-01", "2026-12-31")
    t = frame.index[20]
    for body in ["Sun", "Mercury", "Mars", "Saturn"]:
        assert frame.loc[t, body] == pytest.approx(ps.speed_at(body, t)["speed"], abs=0.01)


def test_classify_bands():
    mean, slow, fast = ps.USUAL_SPEED["Jupiter"]
    assert ps.classify("Jupiter", 0.0) == ps.STATE_STATION
    assert ps.classify("Jupiter", -0.1) == ps.STATE_RETRO
    assert ps.classify("Jupiter", (slow + fast) / 2) == ps.STATE_NORMAL
    assert ps.classify("Jupiter", fast * 1.01) == ps.STATE_FAST
    assert ps.classify("Moon", 0.5) == ps.STATE_SLOW                   # the Moon is never "stationary"
    with pytest.raises(ValueError):
        ps.speed_at("Ceres", "2026-12-09")
