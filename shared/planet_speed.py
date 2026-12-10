"""Speed of the Sun, Moon and planets as seen from Earth (geocentric).

"Speed" = how fast the body's geocentric ecliptic longitude changes, in degrees per day
(tropical zodiac, true equinox of date, light-time and aberration corrected: the same
GeoVector -> Ecliptic call the Astronomy tab and shared/ephemeris.py use). Negative =
retrograde (moving backwards through the signs), near 0 = stationary.

Two ways to get it:
  * speed_at(body, when) / all_speeds(when): one moment, computed directly with Astronomy
    Engine by a central difference (exact to a tiny fraction of a degree per day). Also
    gives the speed in latitude and distance, and how the speed compares with the body's
    usual speed (see classify()).
  * speed_series(eph, body): the speed on the whole half-day grid of the cached ephemeris
    (db/ephemeris.npz), as one numpy array, fast enough for backtests over decades.

Times are WIB (UTC+7) like the rest of ChronoGaze: a naive datetime / Timestamp is read
as WIB, a timezone-aware one is converted.
"""
from __future__ import annotations


import numpy as np
import pandas as pd

from shared.ephemeris import BODIES, STEP

WIB_HOURS = 7
# Central-difference step (days): short enough for the Moon's changing speed, long enough
# to stay well above rounding noise for the slow outer planets.
DIFF_STEP = {"Moon": 1 / 24}
DEFAULT_DIFF_STEP = 0.5

# Measured on the cached ephemeris 1970-2051 (see usual_speeds()), degrees/day:
# (mean |speed|, 25th and 75th percentile of the direct speed). A direct speed below the
# 25th percentile is "slow" for that body, above the 75th "fast". Stored so classify()
# needs no ephemeris file.
USUAL_SPEED = {
    "Sun": (0.9856, 0.9624, 1.0089),
    "Moon": (13.1768, 12.1565, 14.1004),
    "Mercury": (1.2163, 1.0551, 1.7260),
    "Venus": (1.0395, 1.0772, 1.2344),
    "Mars": (0.5658, 0.5603, 0.7136),
    "Jupiter": (0.1330, 0.1031, 0.2144),
    "Saturn": (0.0694, 0.0506, 0.1151),
    "Uranus": (0.0335, 0.0232, 0.0552),
    "Neptune": (0.0212, 0.0144, 0.0349),
    "Pluto": (0.0196, 0.0130, 0.0315),
}
STATION_FRACTION = 0.10   # |speed| below this share of the mean |speed| = stationary (Mercury..Pluto)

STATE_RETRO, STATE_STATION, STATE_SLOW, STATE_NORMAL, STATE_FAST = \
    "Retrograde", "Stasioner", "Lambat", "Normal", "Cepat"


def _time(when):
    """WIB datetime -> astronomy.Time (UT)."""
    import astronomy
    ts = pd.Timestamp(when)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    else:
        ts = ts - pd.Timedelta(hours=WIB_HOURS)
    return astronomy.Time.Make(ts.year, ts.month, ts.day, ts.hour, ts.minute,
                               ts.second + ts.microsecond / 1e6)


def _ecliptic(body: str, t) -> tuple[float, float, float]:
    """Geocentric ecliptic longitude (deg), latitude (deg) and distance (AU) at astronomy.Time t."""
    import astronomy
    vec = astronomy.GeoVector(getattr(astronomy.Body, body), t, True)
    ecl = astronomy.Ecliptic(vec)
    return ecl.elon % 360.0, ecl.elat, vec.Length()


def _wrap(d: float) -> float:
    """Angle difference folded into -180..180."""
    return (d + 180.0) % 360.0 - 180.0


def classify(body: str, speed: float) -> str:
    """Stasioner (|speed| < 10% of its mean), Retrograde, or for direct motion Lambat / Normal /
    Cepat (below the 25th / above the 75th percentile of the body's direct speeds).
    The Sun and Moon are never retrograde or stationary."""
    mean, slow, fast = USUAL_SPEED[body]
    if body not in ("Sun", "Moon"):
        if abs(speed) < STATION_FRACTION * mean:
            return STATE_STATION
        if speed < 0:
            return STATE_RETRO
    return STATE_SLOW if speed < slow else STATE_FAST if speed > fast else STATE_NORMAL


def speed_at(body: str, when) -> dict:
    """Geocentric position and speed of one body at `when` (WIB).

    {"body", "time" (WIB Timestamp), "lon", "lat", "dist_au", "sign", "deg_in_sign",
     "speed" (deg/day in longitude, negative = retrograde), "speed_lat" (deg/day),
     "speed_dist" (AU/day, positive = moving away), "pct_usual" (|speed| as % of its mean),
     "retrograde" (bool), "state" (classify())}"""
    if body not in BODIES:
        raise ValueError(f"body harus salah satu dari {', '.join(BODIES)}")
    t = _time(when)
    h = DIFF_STEP.get(body, DEFAULT_DIFF_STEP)
    lon, lat, dist = _ecliptic(body, t)
    lon0, lat0, dist0 = _ecliptic(body, t.AddDays(-h))
    lon1, lat1, dist1 = _ecliptic(body, t.AddDays(h))
    speed = _wrap(lon1 - lon0) / (2 * h)
    from shared.backtest import SIGNS
    return {
        "body": body, "time": pd.Timestamp(when), "lon": lon, "lat": lat, "dist_au": dist,
        "sign": SIGNS[int(lon // 30) % 12], "deg_in_sign": lon % 30,
        "speed": speed, "speed_lat": (lat1 - lat0) / (2 * h), "speed_dist": (dist1 - dist0) / (2 * h),
        "pct_usual": 100.0 * abs(speed) / USUAL_SPEED[body][0],
        "retrograde": body not in ("Sun", "Moon") and speed < 0,
        "state": classify(body, speed),
    }


def all_speeds(when=None) -> pd.DataFrame:
    """speed_at() for all ten bodies at `when` (WIB; default now), one row each."""
    if when is None:
        when = pd.Timestamp.now(tz="UTC").tz_localize(None) + pd.Timedelta(hours=WIB_HOURS)
    return pd.DataFrame([speed_at(b, when) for b in BODIES])


def speed_series(eph: dict, body: str) -> np.ndarray:
    """Speed (deg/day, negative = retrograde) on every point of the cached ephemeris grid
    (eph["ut"], STEP days apart). Longitudes there are unwrapped, so a plain gradient works."""
    return np.gradient(eph[body], STEP)


def speed_frame(eph: dict, start, end, bodies: list[str] | None = None) -> pd.DataFrame:
    """Speeds between `start` and `end` (WIB) on the ephemeris grid: one column per body,
    indexed by WIB time."""
    from shared.ephemeris import ut_to_wib
    times = pd.to_datetime(ut_to_wib(eph["ut"]))
    keep = (times >= pd.Timestamp(start)) & (times <= pd.Timestamp(end))
    return pd.DataFrame({b: speed_series(eph, b)[keep] for b in (bodies or BODIES)}, index=times[keep])


def usual_speeds(eph: dict) -> dict[str, dict]:
    """Per body over the whole cached ephemeris: mean |speed|, 25th / 75th percentile of the
    direct speed (these three fill USUAL_SPEED), fastest direct and retrograde speed, and the
    share of time it is retrograde."""
    out = {}
    for b in BODIES:
        v = speed_series(eph, b)[1:-1]
        d = v[v > 0]
        out[b] = {"mean_abs": float(np.abs(v).mean()), "p25": float(np.percentile(d, 25)),
                  "p75": float(np.percentile(d, 75)), "max": float(v.max()), "min": float(v.min()),
                  "pct_retro": float(100.0 * (v < 0).mean())}
    return out


if __name__ == "__main__":
    pd.set_option("display.width", 160)
    df = all_speeds()
    print(f"Kecepatan geosentris, {df['time'].iloc[0]:%d-%m-%Y %H:%M} WIB")
    print(df[["body", "sign", "deg_in_sign", "speed", "pct_usual", "state"]].round(4).to_string(index=False))
