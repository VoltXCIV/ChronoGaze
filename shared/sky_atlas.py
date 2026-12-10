"""Rasi & planet: what the Astronomi › Rasi & planet page shows.

atlas_payload(when) gathers, for one moment (WIB):
  * the 12 signs: Indonesian name, symbol, element, modality, ruler, traditional keywords,
    the sectors the Calendar links to the sign (db/moon_sign_sectors.csv), and when the Sun
    is in the sign in the zodiac year (Aries ingress to Aries ingress) that holds `when`
    (db/sun_ingress.csv);
  * the 10 bodies: their geocentric position, speed and state at `when`
    (shared/planet_speed), plus fixed facts: zodiac cycle, time per sign, how often and how
    long they go retrograde, which signs they rule.

The fixed facts are textbook astronomy (geocentric averages); the keywords are traditional
astrology, shown as context only. modules/sky_atlas/index.html draws the page from it.
"""
from __future__ import annotations

import pandas as pd

from shared.moon_phases import SIGNS, load_sign_sectors
from shared.planet_speed import WIB_HOURS, all_speeds
from shared.sun_signs import load_sun_ingress_db

MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
DAYS = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]

# English sign name (as in the databases) -> (id, Indonesian name, symbol meaning, element,
# modality, ruling body, classical ruler or "", traditional keywords)
SIGN_INFO = {
    "Aries": ("aries", "Aries", "Kambing jantan", "Api", "Kardinal", "Mars", "", "Inisiatif, dorongan, bergerak cepat"),
    "Taurus": ("taurus", "Taurus", "Banteng", "Tanah", "Tetap", "Venus", "", "Stabil, nilai, kepemilikan"),
    "Gemini": ("gemini", "Gemini", "Si kembar", "Udara", "Mutabel", "Mercury", "", "Komunikasi, pertukaran, berubah-ubah"),
    "Cancer": ("cancer", "Cancer", "Kepiting", "Air", "Kardinal", "Moon", "", "Melindungi, rumah, siklus"),
    "Leo": ("leo", "Leo", "Singa", "Api", "Tetap", "Sun", "", "Ekspresi, kepemimpinan, percaya diri"),
    "Virgo": ("virgo", "Virgo", "Gadis", "Tanah", "Mutabel", "Mercury", "", "Detail, analisis, perbaikan"),
    "Libra": ("libra", "Libra", "Timbangan", "Udara", "Kardinal", "Venus", "", "Keseimbangan, kemitraan, keadilan"),
    "Scorpio": ("scorpio", "Scorpio", "Kalajengking", "Air", "Tetap", "Pluto", "Mars",
                "Intensitas, transformasi, sumber daya bersama"),
    "Sagittarius": ("sagittarius", "Sagitarius", "Pemanah", "Api", "Mutabel", "Jupiter", "", "Ekspansi, optimisme, jarak jauh"),
    "Capricorn": ("capricorn", "Capricorn", "Kambing laut", "Tanah", "Kardinal", "Saturn", "", "Struktur, ambisi, disiplin"),
    "Aquarius": ("aquarius", "Aquarius", "Pembawa air", "Udara", "Tetap", "Uranus", "Saturn", "Inovasi, kolektif, terobosan"),
    "Pisces": ("pisces", "Pisces", "Ikan", "Air", "Mutabel", "Neptune", "Jupiter", "Intuisi, imajinasi, batas yang kabur"),
}
SIGN_GLYPHS = dict(zip(SIGNS, "♈♉♊♋♌♍♎♏♐♑♒♓"))

# body -> (id, Indonesian name, glyph, zodiac cycle, time in one sign, retrograde how often,
# retrograde how long, traditional keywords)
PLANET_INFO = {
    "Sun": ("sun", "Matahari", "☉", "1 tahun", "± 30 hari", "Tidak pernah", "", "Vitalitas, identitas, arah utama"),
    "Moon": ("moon", "Bulan", "☽", "27,3 hari", "± 2,3 hari", "Tidak pernah", "", "Emosi, sentimen, siklus pendek"),
    "Mercury": ("mercury", "Merkurius", "☿", "± 1 tahun", "± 3–4 minggu", "3–4 kali setahun", "sekitar 3 minggu",
                "Komunikasi, perdagangan, transportasi"),
    "Venus": ("venus", "Venus", "♀", "± 1 tahun", "± 4–5 minggu", "Tiap ± 19 bulan", "sekitar 6 minggu",
              "Nilai, harmoni, uang, kemewahan"),
    "Mars": ("mars", "Mars", "♂", "± 1,9 tahun", "± 6–7 minggu", "Tiap ± 26 bulan", "sekitar 2–2,5 bulan",
             "Energi, konflik, keberanian, logam"),
    "Jupiter": ("jupiter", "Jupiter", "♃", "11,9 tahun", "± 1 tahun", "Tiap ± 13 bulan", "sekitar 4 bulan",
                "Ekspansi, kredit, pertumbuhan"),
    "Saturn": ("saturn", "Saturnus", "♄", "29,5 tahun", "± 2,5 tahun", "Setiap tahun", "sekitar 4,5 bulan",
               "Struktur, batasan, kontraksi"),
    "Uranus": ("uranus", "Uranus", "♅", "84 tahun", "± 7 tahun", "Setiap tahun", "sekitar 5 bulan",
               "Kejutan, teknologi, perubahan mendadak"),
    "Neptune": ("neptune", "Neptunus", "♆", "165 tahun", "± 14 tahun", "Setiap tahun", "sekitar 5 bulan",
                "Ilusi, spekulasi, cairan dan minyak"),
    "Pluto": ("pluto", "Pluto", "♇", "248 tahun", "12–31 tahun", "Setiap tahun", "sekitar 5 bulan",
              "Transformasi, kekuasaan, utang"),
}


def now_wib() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC").tz_localize(None) + pd.Timedelta(hours=WIB_HOURS)


def fmt_day(ts: pd.Timestamp, year: bool = True) -> str:
    """"22 Des 26" (or "22 Des")."""
    return f"{ts.day:02d} {MONTHS[ts.month - 1]}" + (f" {ts:%y}" if year else "")


def fmt_moment(ts: pd.Timestamp) -> str:
    """"Kam, 10 Des 26 · 12:00 WIB"."""
    return f"{DAYS[ts.weekday()]}, {fmt_day(ts)} · {ts:%H:%M} WIB"


def fmt_range(a: pd.Timestamp, b: pd.Timestamp) -> str:
    """"22 Nov – 22 Des 26", or "22 Des 26 – 20 Jan 27" across a new year."""
    return f"{fmt_day(a, a.year != b.year)} – {fmt_day(b)}"


def fmt_deg(lon: float) -> str:
    """Degrees and minutes inside the sign, minutes cut (not rounded) as almanacs do: "5°51′"."""
    d = lon % 30
    whole = int(d)
    return f"{whole}°{int((d - whole) * 60):02d}′"


def _num(x: float, digits: int) -> str:
    return f"{x:.{digits}f}".replace("-", "−").replace(".", ",")


def sun_year(when: pd.Timestamp, ingress: pd.DataFrame | None = None) -> dict[str, dict]:
    """{"Sagittarius": {"start", "end" (WIB Timestamps), "range", "now" (bool)}, ...} for the
    zodiac year (last Aries ingress at or before `when`, to the next one) that holds `when`."""
    db = load_sun_ingress_db() if ingress is None else ingress
    local = pd.to_datetime(db["Local"])
    past_aries = db.index[(db["Sign"] == "Aries") & (local <= when)]
    first = past_aries[-1] if len(past_aries) else db.index[db["Sign"] == "Aries"][0]
    out = {}
    for i in range(first, min(first + 12, len(db) - 1)):
        start, end = local.iloc[i], local.iloc[i + 1]
        out[db["Sign"].iloc[i]] = {"start": start, "end": end, "range": fmt_range(start, end),
                                   "now": bool(start <= when < end)}
    return out


def atlas_payload(when: pd.Timestamp | None = None) -> dict:
    """Everything the page needs, JSON-ready. `when` is WIB (default now, to the minute)."""
    when = (now_wib() if when is None else pd.Timestamp(when)).floor("min")
    speeds = all_speeds(when)
    sectors = load_sign_sectors()
    year = sun_year(when)
    id_of = {body: info[0] for body, info in PLANET_INFO.items()}
    name_of = {body: info[1] for body, info in PLANET_INFO.items()}

    planets = []
    for row in speeds.itertuples(index=False):
        pid, name, glyph, cycle, per_sign, rx_freq, rx_len, keys = PLANET_INFO[row.body]
        digits = 2 if abs(row.speed) >= 10 else 3
        planets.append({
            "id": pid, "name": name, "glyph": glyph, "lon": round(float(row.lon), 4),
            "sign": SIGN_INFO[row.sign][0], "deg": fmt_deg(row.lon),
            "speed": _num(row.speed, digits) + "°/hari", "pct": f"{row.pct_usual:.0f}%",
            "state": row.state, "retro": bool(row.retrograde),
            "cycle": cycle, "perSign": per_sign, "retroFreq": rx_freq, "retroLen": rx_len or "—", "keys": keys,
            "rules": [],
        })
    by_id = {p["id"]: p for p in planets}

    signs = []
    for i, sign in enumerate(SIGNS):
        sid, name, symbol, element, mode, ruler, classical, keys = SIGN_INFO[sign]
        by_id[id_of[ruler]]["rules"].append({"sign": sid, "note": ""})
        if classical:
            by_id[id_of[classical]]["rules"].append({"sign": sid, "note": "klasik"})
        sun = year.get(sign)
        note = ""
        if sun and sun["now"]:
            note = f"Sedang berlangsung · {SIGN_INFO[SIGNS[(i + 1) % 12]][1]} mulai {fmt_day(sun['end'], False)}, {sun['end']:%H:%M}"
        signs.append({
            "id": sid, "name": name, "glyph": SIGN_GLYPHS[sign], "symbol": symbol, "start": i * 30,
            "element": element, "mode": mode, "ruler": id_of[ruler], "rulerName": name_of[ruler],
            "classical": id_of[classical] if classical else "", "classicalName": name_of[classical] if classical else "",
            "keys": keys, "sectors": [s.strip() for s in sectors.get(sign, "").split(";") if s.strip()],
            "sun": sun["range"] if sun else "", "sunShort": (f"{sun['start'].day}/{sun['start'].month}–"
                                                          f"{sun['end'].day}/{sun['end'].month}") if sun else "",
            "sunNow": bool(sun and sun["now"]), "sunNote": note,
        })
    # keep a planet's rulerships in zodiac order with the modern rulership first
    for p in planets:
        p["rules"].sort(key=lambda r: (r["note"] != "", [s["id"] for s in signs].index(r["sign"])))
    first = min(v["start"] for v in year.values()) if year else when
    last = max(v["end"] for v in year.values()) if year else when
    return {"when": fmt_moment(when), "cycle": f"{first.year}–{last:%y}" if first.year != last.year else str(first.year),
            "signs": signs, "planets": planets, "selected": next((s["id"] for s in signs if s["sunNow"]), "aries")}
