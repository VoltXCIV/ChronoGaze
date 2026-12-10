"""Astro Tested Event: the astro events that worked for a ticker, kept in an Excel file.

Administrator > Database runs the Astro backtest (shared.backtest, whole data range, regular
Swing, window +/- WINDOW days) on the selected tickers and keeps the events that pass, each
with at least MIN_SAMPLES occurrences:

  * Aspect:      every planet-aspect-planet pair ("Sun Square Mars"), measured at the exact
                 aspect; passes when % Swing is above MIN_PCT.
  * In Sign:     the Moon in each sign ("Moon in Aries"); passes when the trend changed during
                 at least MIN_TREND_PCT of the stays in that sign. The swing rate at the ingress
                 and the price change over the stays are added. Sun, Mercury and Venus stay in a
                 sign for weeks, long enough for the trend to change almost every time, so they
                 are left out (SIGN_PLANETS).
  * Retrograde:  Mercury / Venus station retrograde and station direct, measured at the
                 station; passes when % Swing is above MIN_PCT. The price change over the
                 retrograde periods is added as well.
  * Moon Phase:  New Moon, First Quarter, Full Moon, Last Quarter, measured at the exact
                 phase; passes when % Swing is above MIN_PCT.

"% Swing" = share of occurrences with a swing high or low within +/- WINDOW days.
"% Trend Berubah" = share of stays whose trend (shared.trend) was not the same from the first
to the last bar of the stay.

The file is a database the administrator edits by hand and that travels with the app to every
next version (it lives next to Tag DB.xlsx and is tracked in git). A new run only replaces the
rows it made itself ("Sumber" = Backtest) for the tickers it tested:
  * rows typed in by hand ("Sumber" = Manual, or empty) are never touched,
  * "Aktif", "Catatan" and any column the administrator added are carried over to the new row
    of the same Ticker + Kategori + Event,
  * tickers that could not be tested keep their old rows.
The rows are meant to drive warnings when an event is near or happening ("Aktif" = Ya).

Other sheets in the file (the Universe Backtest's "Universe Tag" and "Universe Info", see
shared.universe) are kept as they are when this sheet is saved.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from shared.backtest import KIND_ASPECT, KIND_MOON, KIND_STATION, run_backtest, summarize

PATH = Path(__file__).resolve().parent.parent / "Astro Tested Event.xlsx"
SHEET = "Astro Tested Event"
MIN_PCT = 70.0        # Aspect and Retrograde are kept when their % Swing is above this
MIN_TREND_PCT = 60.0  # In Sign is kept when the trend changed in at least this % of the stays
MIN_SAMPLES = 10      # ... and it happened at least this often
SIGN_PLANETS = ["Moon"]   # In Sign: only the Moon (see above)
WINDOW = 1            # swing within +/- this many days of the event

CAT_ASPECT, CAT_SIGN, CAT_RETRO, CAT_MOON = "Aspect", "In Sign", "Retrograde", "Moon Phase"
NOTES_SHEET = "Keterangan"
SOURCE_AUTO, SOURCE_MANUAL = "Backtest", "Manual"
KEY = ["Ticker", "Kategori", "Event"]
AUTO_COLS = KEY + [
    "Yahoo", "Sampel", "Swing", "% Swing", "% Swing High", "% Swing Low",
    "Avg Move SH %", "Avg Move SL %", "Lift", "Periode", "% Trend Berubah", "Avg Change Periode %", "% Periode Naik",
    "Data Dari", "Data Sampai", "Bar", "Jendela (± hari)", "Diuji (WIB)", "Sumber"]
ADMIN_COLS = ["Aktif", "Catatan"]
COLUMNS = AUTO_COLS + ADMIN_COLS

NOTES = [
    ("Ticker", "Nama dataset = nama file harga di data/ tanpa .csv (sama dengan nama chart saat di-load)."),
    ("Kategori", "Aspect (planet-aspect-planet), In Sign (Moon di rasi; Sun/Mercury/Venus tidak dipakai), Retrograde (station Mercury/Venus), Moon Phase (New/First Quarter/Full/Last Quarter)."),
    ("Event", "Aspect: 'Sun Square Mars'. In Sign: 'Moon in Aries'. Retrograde: 'Mercury station retrograde' / 'station direct'."),
    ("Filter backtest", f"Aspect, Retrograde dan Moon Phase: % Swing > {MIN_PCT:g}% dengan Sampel ≥ {MIN_SAMPLES}. In Sign (Moon saja): % Trend Berubah ≥ {MIN_TREND_PCT:g}% dengan Periode ≥ {MIN_SAMPLES}."),
    ("Sampel", "Berapa kali event terjadi di rentang data (In Sign: berapa kali planet masuk rasi itu)."),
    ("Swing", "Berapa kali ada swing high/low dalam ± Jendela hari dari event (In Sign: dari hari masuk rasi)."),
    ("% Swing", "Swing ÷ Sampel."),
    ("% Trend Berubah", "In Sign: dari semua periode planet tinggal di rasi itu, berapa persen trend-nya berubah (trend di bar pertama ≠ trend di bar terakhir periode)."),
    ("% Swing High / Low", "Dari swing yang terjadi, berapa persen swing high dan swing low."),
    ("Avg Move SH % / SL %", "Rata-rata gerak harga dari swing high ke swing low berikutnya (negatif) / swing low ke swing high berikutnya."),
    ("Lift", "% Swing ÷ % swing hari biasa. Di atas 1 = lebih sering dari kebetulan."),
    ("Periode, Avg Change Periode %, % Periode Naik", "In Sign: tiap kali Moon tinggal di rasi itu. Retrograde: tiap periode retrograde planet itu. Perubahan = Open bar pertama → Close bar terakhir."),
    ("Data Dari / Sampai, Bar", "Rentang data harga yang di-backtest."),
    ("Diuji (WIB)", "Waktu backtest dijalankan."),
    ("Sumber", f"{SOURCE_AUTO} = ditulis program; backtest berikutnya untuk ticker itu menggantinya. {SOURCE_MANUAL} (atau kosong) = diisi administrator; tidak pernah diubah program."),
    ("Aktif", "Ya / Tidak. Dipakai untuk warning saat event akan atau sedang terjadi. Dipertahankan saat backtest diulang."),
    ("Catatan", "Bebas diisi administrator. Dipertahankan saat backtest diulang, begitu juga kolom tambahan buatan administrator."),
]


def _r(x, nd: int = 2):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)


def tested_rows(result: dict, ticker: str, yahoo: str = "", tested_at: str = "",
                min_pct: float = MIN_PCT, min_samples: int = MIN_SAMPLES) -> list[dict]:
    """The events of one run_backtest() result that pass: Aspect and Retrograde with % Swing > min_pct,
    In Sign with % Trend Berubah >= MIN_TREND_PCT; all with at least min_samples occurrences."""
    m = result["meta"]
    base = {"Ticker": ticker, "Yahoo": yahoo, "Data Dari": m["start"], "Data Sampai": m["end"], "Bar": m["bars"],
            "Jendela (± hari)": m["window"], "Diuji (WIB)": tested_at, "Sumber": SOURCE_AUTO, "Aktif": "Ya",
            "Catatan": ""}

    def ok(samples, pct) -> bool:
        return samples >= min_samples and pct is not None and not np.isnan(pct) and pct > min_pct

    def swing_cols(r) -> dict:
        return {"Sampel": int(r["samples"]), "Swing": int(r["swings"]), "% Swing": _r(r["pct_swing"]),
                "% Swing High": _r(r["pct_high"]), "% Swing Low": _r(r["pct_low"]),
                "Avg Move SH %": _r(r["avg_move_high"]), "Avg Move SL %": _r(r["avg_move_low"]),
                "Lift": _r(r["lift"], 3)}

    rows = []
    summary = result["summary"]
    for kind, cat in ((KIND_ASPECT, CAT_ASPECT), (KIND_MOON, CAT_MOON)):
        for r in summary[summary["kind"] == kind].to_dict("records"):
            if ok(r["samples"], r["pct_swing"]):
                rows.append({**base, "Kategori": cat, "Event": r["event"], **swing_cols(r)})

    retro = result.get("retro", pd.DataFrame())
    for r in summary[summary["kind"] == KIND_STATION].to_dict("records"):
        if not ok(r["samples"], r["pct_swing"]):
            continue
        planet = r["event"].split()[0]
        g = retro[retro["planet"] == planet] if len(retro) else retro
        rows.append({**base, "Kategori": CAT_RETRO, "Event": r["event"], **swing_cols(r),
                     "Periode": len(g), "Avg Change Periode %": _r(g["change_pct"].mean()) if len(g) else None,
                     "% Periode Naik": _r(100.0 * (g["change_pct"] > 0).mean()) if len(g) else None})

    # in sign: passes on the trend changes over the stays; the swing rate at the ingress is extra info
    ingress = summarize(result["ingress_hits"], m["baseline"], min_pct, min_samples) \
        if len(result.get("ingress_hits", [])) else pd.DataFrame(columns=["event"])
    ingress = ingress.set_index("event") if len(ingress) else None
    signs = result.get("sign_summary", pd.DataFrame())
    for s in (signs.to_dict("records") if len(signs) else []):
        trend = s.get("pct_trend_changed")
        if s["planet"] not in SIGN_PLANETS or s["periods"] < min_samples or trend is None \
                or np.isnan(trend) or trend < MIN_TREND_PCT:
            continue
        key = f"{s['planet']} enters {s['sign']}"
        r = ingress.loc[key] if ingress is not None and key in ingress.index else None
        rows.append({**base, "Kategori": CAT_SIGN, "Event": f"{s['planet']} in {s['sign']}",
                     **(swing_cols({**r, "event": key}) if r is not None else {}),
                     "Periode": int(s["periods"]), "% Trend Berubah": _r(trend),
                     "Avg Change Periode %": _r(s["avg_change"]), "% Periode Naik": _r(s["pct_up"])})
    return rows


def backtest_ticker(tagged: pd.DataFrame, ticker: str, yahoo: str = "", tested_at: str = "",
                    eph: dict | None = None) -> list[dict]:
    """Backtest one ticker's daily data (Date and Tag columns, regular Swing) over its whole range."""
    result = run_backtest(tagged, tagged["Date"].iloc[0], tagged["Date"].iloc[-1], WINDOW, MIN_PCT,
                          MIN_SAMPLES, eph=eph)
    return tested_rows(result, ticker, yahoo, tested_at)


def load(path: Path | None = None) -> pd.DataFrame:
    """The file as a table (every column the administrator added included); empty if it does not exist."""
    path = path or PATH
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    df = pd.read_excel(path, sheet_name=SHEET, dtype={"Ticker": str, "Catatan": str})
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = None
    return df


def merge(old: pd.DataFrame, new_rows: list[dict], tested: set[str]) -> pd.DataFrame:
    """`old` with the Backtest rows of the `tested` tickers replaced by `new_rows`; manual rows,
    other tickers, and the administrator's columns of rows that come back are kept."""
    old = old.copy()
    src = old["Sumber"].fillna("").astype(str).str.strip()
    replace = (src.str.lower() == SOURCE_AUTO.lower()) & old["Ticker"].astype(str).isin(tested)
    admin_cols = [c for c in old.columns if c not in AUTO_COLS]          # Aktif, Catatan, extras
    keep_admin = old[replace].set_index(KEY)[admin_cols] if admin_cols else None
    new = pd.DataFrame(new_rows, columns=COLUMNS)
    if keep_admin is not None and len(new) and len(keep_admin):
        keep_admin = keep_admin[~keep_admin.index.duplicated()]
        idx = pd.MultiIndex.from_frame(new[KEY])
        hit = idx.isin(keep_admin.index)
        for c in admin_cols:
            if c not in new.columns:
                new[c] = None
            new.loc[hit, c] = keep_admin.loc[idx[hit], c].to_numpy()
    out = pd.concat([old[~replace], new], ignore_index=True)
    order = {CAT_ASPECT: 0, CAT_MOON: 1, CAT_SIGN: 2, CAT_RETRO: 3}
    rate = pd.to_numeric(out["% Swing"], errors="coerce").where(
        out["Kategori"] != CAT_SIGN, pd.to_numeric(out["% Trend Berubah"], errors="coerce"))
    out = out.assign(_k=out["Kategori"].map(order).fillna(9), _p=-rate)
    out = out.sort_values(["Ticker", "_k", "_p", "Event"], na_position="last").drop(columns=["_k", "_p"])
    cols = COLUMNS + [c for c in out.columns if c not in COLUMNS]
    return out[cols].reset_index(drop=True)


def _write_table(xw, df: pd.DataFrame, sheet: str, freeze: str = "D2") -> None:
    from openpyxl.utils import get_column_letter

    df.to_excel(xw, sheet_name=sheet, index=False)
    ws = xw.sheets[sheet]
    ws.freeze_panes = freeze
    ws.auto_filter.ref = ws.dimensions
    for i, c in enumerate(df.columns, start=1):
        longest = max([len(str(c))] + [len(str(v)) for v in df[c].head(500) if v is not None])
        ws.column_dimensions[get_column_letter(i)].width = min(45, max(8, longest + 2))


def read_sheet(name: str, path: Path | None = None) -> pd.DataFrame | None:
    """Another sheet of the file (e.g. "Universe Tag"), or None when the file or sheet is missing."""
    path = path or PATH
    if not path.exists():
        return None
    try:
        return pd.read_excel(path, sheet_name=name)
    except ValueError:      # no such sheet
        return None


def save(df: pd.DataFrame | None, path: Path | None = None, sheets: dict[str, pd.DataFrame] | None = None,
         drop: list[str] | None = None) -> None:
    """Write the table (header frozen, filters on, readable widths) plus a "Keterangan" sheet.
    `sheets` adds or replaces other sheets; every other sheet already in the file is kept.
    `drop` names sheets to remove. df=None keeps the main table as it is in the file."""
    path = path or PATH
    old = pd.read_excel(path, sheet_name=None) if path.exists() else {}
    if df is None:
        df = load(path)
    extra = {k: v for k, v in old.items() if k not in (SHEET, NOTES_SHEET, *(drop or []))}
    extra.update(sheets or {})
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        _write_table(xw, df, SHEET)
        pd.DataFrame(NOTES, columns=["Kolom", "Keterangan"]).to_excel(xw, sheet_name=NOTES_SHEET, index=False)
        notes = xw.sheets[NOTES_SHEET]
        notes.column_dimensions["A"].width, notes.column_dimensions["B"].width = 34, 120
        for name, table in extra.items():
            _write_table(xw, table, name)


def calendar_index(df: pd.DataFrame | None = None) -> dict[str, list[dict]]:
    """Active rows ("Aktif" not Tidak) grouped by Event, for the Calendar's "Bounce Prediction":
    {"Sun Square Mars": [{"t": "BBCA", "cat": "Aspect", "n": 26, "sw": 73.1, ...}, ...]}.
    Best first: highest % Swing (In Sign: % Trend Berubah)."""
    df = load() if df is None else df
    if df.empty:
        return {}
    df = df[df["Aktif"].fillna("Ya").astype(str).str.strip().str.lower() != "tidak"]
    num = lambda v: None if v is None or pd.isna(v) else float(v)
    cols = {"n": "Sampel", "sw": "% Swing", "sh": "% Swing High", "sl": "% Swing Low", "mh": "Avg Move SH %",
            "ml": "Avg Move SL %", "lift": "Lift", "per": "Periode", "tr": "% Trend Berubah",
            "chg": "Avg Change Periode %", "up": "% Periode Naik"}
    out: dict[str, list[dict]] = {}
    for r in df.to_dict("records"):
        event, ticker = str(r.get("Event") or "").strip(), str(r.get("Ticker") or "").strip()
        if not event or not ticker or event == "nan":
            continue
        note = r.get("Catatan")
        row = {"t": ticker, "cat": str(r.get("Kategori") or ""), **{k: num(r.get(c)) for k, c in cols.items()},
               "note": "" if note is None or pd.isna(note) else str(note)}
        out.setdefault(event, []).append(row)
    for rows in out.values():
        rows.sort(key=lambda x: -((x["tr"] if x["cat"] == CAT_SIGN else x["sw"]) or 0))
    return out
