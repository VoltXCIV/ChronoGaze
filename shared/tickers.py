"""The tickers the chart can open: every price file in data/, with its name, market and category.

The market decides whether BEI holidays apply, so it is never guessed: it comes from the symbol Tag DB.xlsx records
for the file ("IDX:..." = ihsg, any other = global), or from an IDX code used as the file name. A file with neither
has market None, and the app asks the user.
"""
from __future__ import annotations

from pathlib import Path

from shared import instruments

DEFAULT_TICKER = "^JKSE"
NOT_PRICES = {"DB Index.csv"}
CATEGORIES = {instruments.STOCK: "Stocks", instruments.INDEX: "Index", instruments.COMMODITY: "Commodities",
              instruments.FOREX: "Forex", instruments.CRYPTO: "Crypto"}


def ticker_list(files: list[str], recorded: list[dict], idx_codes: set[str], other: list[dict]) -> list[dict]:
    """[{"id": "BBCA", "file": "BBCA.csv", "name": "PT Bank ...", "market": "ihsg" | "global" | None, "cat": "Stocks"}],
    the default ticker first, then by code. `recorded`: tag_db.load_db_files(); `idx_codes`: the codes of the
    "IDX Tag" sheet; `other`: instruments.load_other_tag()."""
    known = {e["file"]: e for e in recorded}
    rows = []
    for file in files:
        if file in NOT_PRICES:
            continue
        code, entry = Path(file).stem, known.get(file)
        if entry:
            market = "ihsg" if entry["symbol"].startswith("IDX:") else "global"
        else:
            market = "ihsg" if code in idx_codes else None
        cat = CATEGORIES[instruments.category_of(code, instruments.find(code, other))] if market else ""
        rows.append({"id": code, "file": file, "name": entry["name"] if entry else "", "market": market, "cat": cat})
    return sorted(rows, key=lambda r: (r["id"] != DEFAULT_TICKER, r["id"]))


def find_ticker(rows: list[dict], ticker: str) -> dict | None:
    """The row with this id (upper or lower case), or None."""
    key = ticker.strip().upper()
    return next((r for r in rows if r["id"].upper() == key), None)
