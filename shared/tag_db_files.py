"""One-off / repeatable: link Tag DB.xlsx to the price files in data/.

  * "IDX Tag" sheet gets a "file_name" column: <KODE>.csv when data/DB Index.csv lists it.
  * Every other DB Index entry (indices, global markets, commodities, crypto, forex)
    goes to the "Other Tag" sheet with its Yahoo symbol, file name and tags.

A copy of the workbook is saved in db/backup/ first. Close the workbook in Excel before running:
    .venv\\Scripts\\python -m shared.tag_db_files
"""
from __future__ import annotations

import csv
import shutil
from datetime import datetime
from pathlib import Path

import openpyxl
from openpyxl.styles import Font

from shared.config import DATA_DIR, PROJECT_ROOT
from shared.tag_db import (IDX_SHEET, OTHER_SHEET, TAG_DB_PATH, load_moon_sign_tags, load_planet_sign_tags,
                           split_tags)
from shared.tv_data import is_tv_symbol, to_tv

DB_INDEX = DATA_DIR / "DB Index.csv"
OTHER_HEADER = ["ticker", "Nama", "kategori", "yahoo_symbol", "file_name", "tag", "planet_terkait", "tv_symbol"]

# yahoo symbol -> (short ticker, category, tags; "" = no tag). Tags use the vocabulary of the IDX Tag sheet so the
# Planet/Moon/Sun rules of the workbook match them.
OTHER = {
    "^JKSE": ("COMPOSITE", "Indeks IDX", ""),
    "^HSI": ("HANGSENG", "Indeks Global", ""),
    "^N225": ("NIKKEI", "Indeks Global", ""),
    "^KS11": ("KOSPI", "Indeks Global", ""),
    "^GSPC": ("S&P", "Indeks Global", ""),
    "^DJI": ("Dow jones", "Indeks Global", "Investasi; Keuangan"),
    "^IXIC": ("NASDAQ", "Indeks Global", "Teknologi; IT; Inovasi"),
    "QQQ": ("QQQ", "ETF", "Teknologi; IT; Inovasi"),
    "BTC-USD": ("BTC-USD", "Crypto", "Keuangan Berisiko Tinggi; Teknologi; Inovasi"),
    "HYPE32196-USD": ("HYPE-USD", "Crypto", "Keuangan Berisiko Tinggi; Teknologi; Inovasi"),
    "ETH-USD": ("ETH-USD", "Crypto", "Keuangan Berisiko Tinggi; Teknologi; Inovasi"),
    "XRP-USD": ("XRP-USD", "Crypto", "Keuangan Berisiko Tinggi; Teknologi; Inovasi"),
    "IDR=X": ("USD/IDR", "Forex", "Keuangan"),
    "EURUSD=X": ("EUR/USD", "Forex", "Keuangan"),
    "JPY=X": ("USD/JPY", "Forex", "Keuangan"),
    "GBPUSD=X": ("GBP/USD", "Forex", "Keuangan"),
    "CHF=X": ("USD/CHF", "Forex", "Keuangan"),
    "AUDUSD=X": ("AUD/USD", "Forex", "Keuangan"),
    "CAD=X": ("USD/CAD", "Forex", "Keuangan"),
    "NZDUSD=X": ("NZD/USD", "Forex", "Keuangan"),
}


def read_db_index(path: Path = DB_INDEX) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def related_planets(tags: str, rules: list[dict], moon: dict[str, str]) -> str:
    """Planets whose Planet in Sign sector/commodity shares a tag; Moon when a Moon in Sign row does."""
    t = set(split_tags(tags))
    out = [r["planet"] for r in rules if t & (set(r["sector"]) | set(r["commodity"]))]
    if any(t & set(split_tags(v)) for v in moon.values()):
        out.insert(1 if out[:1] == ["Sun"] else 0, "Moon")   # the sheet lists Sun, Moon, Mercury, ...
    return "; ".join(out)


def link_files(path: Path = TAG_DB_PATH, db_index: Path = DB_INDEX, backup: bool = True) -> dict:
    rows = read_db_index(db_index)
    files = {r["Ticker Yahoo"]: r for r in rows}
    if backup:
        bdir = PROJECT_ROOT / "db" / "backup"
        bdir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, bdir / f"Tag DB {datetime.now():%Y%m%d-%H%M%S}.xlsx")
    rules, moon = load_planet_sign_tags(path), load_moon_sign_tags(path)
    wb = openpyxl.load_workbook(path)

    ws = wb[IDX_SHEET]
    head = [str(c.value or "").strip() for c in ws[1]]
    code_i = next(i for i, h in enumerate(head) if "kode" in h.lower() or "code" in h.lower())
    col = head.index("file_name") + 1 if "file_name" in head else len(head) + 1
    ws.cell(1, col, "file_name").font = Font(bold=ws.cell(1, 1).font.bold)
    linked, idx_codes = 0, set()
    for r in range(2, ws.max_row + 1):
        code = str(ws.cell(r, code_i + 1).value or "").strip().upper()
        if not code:
            continue
        idx_codes.add(code)
        hit = files.get(code + ".JK")
        ws.cell(r, col).value = hit["Nama File"] if hit else None   # ws.cell(r, c, None) would keep an old value
        linked += bool(hit)

    # rows with a TradingView symbol only (commodities) are not in DB Index: they are carried over
    kept, tv_of = [], {}
    if OTHER_SHEET in wb.sheetnames:
        lines = list(wb[OTHER_SHEET].iter_rows(values_only=True))
        for line in lines[1:]:
            row = dict(zip(lines[0], line))
            tv_of[row.get("yahoo_symbol")] = row.get("tv_symbol")
            if is_tv_symbol(row.get("yahoo_symbol")):
                kept.append([row.get(h) for h in OTHER_HEADER])
        del wb[OTHER_SHEET]
    other = wb.create_sheet(OTHER_SHEET)
    other.append(OTHER_HEADER)
    for c in other[1]:
        c.font = Font(bold=True)
    added = []
    for r in rows:
        sym = r["Ticker Yahoo"]
        if sym.endswith(".JK") and sym[:-3] in idx_codes:
            continue
        short, cat, tags = OTHER.get(sym, (sym.removesuffix(".JK"), "Saham IDX" if sym.endswith(".JK") else "Lainnya", ""))
        other.append([short, r["Nama Ticker"], cat, sym, r["Nama File"], tags, related_planets(tags, rules, moon),
                      tv_of.get(sym) or to_tv(sym)])
        added.append(sym)
    for line in kept:
        other.append(line)
    for letter, w in zip("ABCDEFGH", (14, 30, 20, 16, 18, 48, 50, 18)):
        other.column_dimensions[letter].width = w
    other.freeze_panes = "A2"
    wb.save(path)
    return {"idx_linked": linked, "idx_rows": len(idx_codes), "other": added}


if __name__ == "__main__":
    res = link_files()
    print(f"IDX Tag: {res['idx_linked']}/{res['idx_rows']} kode diberi file_name")
    print(f"{OTHER_SHEET}: {len(res['other'])} baris")
