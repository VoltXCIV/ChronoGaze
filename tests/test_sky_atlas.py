import json

import pandas as pd

from shared import sky_atlas as sa


def test_payload_for_a_known_moment():
    p = sa.atlas_payload("2026-12-10 12:00")
    assert p["when"] == "Kam, 10 Des 26 · 12:00 WIB"
    assert p["cycle"] == "2026–27"
    assert p["selected"] == "sagittarius"           # the Sun's sign
    json.dumps(p)                                    # JSON-ready for the page

    signs = {s["id"]: s for s in p["signs"]}
    assert len(signs) == 12 and [s["start"] for s in p["signs"]] == list(range(0, 360, 30))
    sag = signs["sagittarius"]
    assert sag["sun"] == "22 Nov – 22 Des 26" and sag["sunNow"]
    assert sag["sunNote"] == "Sedang berlangsung · Capricorn mulai 22 Des, 03:50"
    assert signs["capricorn"]["sun"] == "22 Des 26 – 20 Jan 27" and not signs["capricorn"]["sunNow"]
    assert sag["sectors"] == ["Komoditas", "Kesehatan", "Farmasi"]
    assert signs["scorpio"]["ruler"] == "pluto" and signs["scorpio"]["classical"] == "mars"

    planets = {x["id"]: x for x in p["planets"]}
    assert list(planets) == ["sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune", "pluto"]
    assert planets["sun"]["sign"] == "sagittarius" and planets["sun"]["deg"] == "18°08′"
    assert planets["uranus"]["state"] == "Retrograde" and planets["uranus"]["retro"]
    assert planets["uranus"]["speed"].startswith("−")
    assert not planets["sun"]["retro"] and planets["sun"]["retroFreq"] == "Tidak pernah"
    assert planets["mars"]["rules"] == [{"sign": "aries", "note": ""}, {"sign": "scorpio", "note": "klasik"}]


def test_every_sign_has_one_modern_ruler():
    p = sa.atlas_payload("2026-12-10 12:00")
    modern = [r["sign"] for x in p["planets"] for r in x["rules"] if not r["note"]]
    assert sorted(modern) == sorted(s["id"] for s in p["signs"])


def test_sun_year_before_aries_ingress_uses_previous_cycle():
    year = sa.sun_year(pd.Timestamp("2027-03-01 00:00"))
    assert year["Aries"]["start"].year == 2026 and year["Pisces"]["now"]


def test_formatting():
    assert sa.fmt_deg(245.86) == "5°51′"
    assert sa.fmt_deg(30.0) == "0°00′"
    assert sa.fmt_range(pd.Timestamp("2026-11-22"), pd.Timestamp("2026-12-22")) == "22 Nov – 22 Des 26"
