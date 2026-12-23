"""Daily prices of many IDX stocks, for reading each stock's current trend.

Saved as db/prices/<CODE>.csv (Date, Open, High, Low, Close, Volume), one file
per stock, separate from data/ so the chart's file list stays short.
Downloaded from TradingView in batches (IDX:<CODE>, split-adjusted prices).

Run from the project folder to refresh every stock with a liquidity tier:
    .venv\\Scripts\\python -m shared.price_store
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from shared.config import DATA_DIR, PROJECT_ROOT
from shared.tv_data import fetch_tv_many

PRICES_DIR = PROJECT_ROOT / "db" / "prices"
START = None                  # None = the whole history TradingView has
BATCH = 50


def download_prices(codes: list[str], start: str | None = START, out_dir: Path = PRICES_DIR,
                    log=print) -> dict[str, list[str]]:
    """Download and save daily bars for `codes`. Returns {"ok": [...], "failed": [...]}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ok, failed = [], []
    begin = pd.Timestamp(start) if start else None
    for k in range(0, len(codes), BATCH):
        part = codes[k:k + BATCH]
        got = fetch_tv_many([f"IDX:{c}" for c in part], begin)
        for code in part:
            df = got.get(f"IDX:{code}")
            if df is None or len(df) < 30:
                failed.append(code)
                continue
            df.to_csv(out_dir / f"{code}.csv", index=False, date_format="%Y-%m-%d", float_format="%.4f")
            ok.append(code)
        log(f"{min(k + BATCH, len(codes))}/{len(codes)} diproses · {len(ok)} tersimpan · {len(failed)} gagal")
    return {"ok": ok, "failed": failed}


def price_files(data_dir: Path = DATA_DIR, prices_dir: Path = PRICES_DIR) -> dict[str, Path]:
    """{"AMMN": Path, ...}: a daily price CSV per IDX code. Looked for in `data_dir`
    ("IDX_AMMN, 1D.csv", "IDX_AMMN, 1D (Yahoo).csv" or "AMMN.csv") and in `prices_dir`
    ("AMMN.csv"); when a code has several files the newest one wins."""
    import re
    found = []
    for d in (data_dir, prices_dir):
        for f in d.glob("*.csv") if d.is_dir() else []:
            m = re.match(r"IDX_([A-Z0-9]+), 1D\b", f.stem) or re.fullmatch(r"([A-Z0-9]{2,8})", f.stem)
            if m:
                found.append((m[1], f, f.stat().st_mtime))
    out: dict[str, tuple[Path, float]] = {}
    for code, f, mt in found:
        if code not in out or mt > out[code][1]:
            out[code] = (f, mt)
    return {code: f for code, (f, _) in out.items()}


def trend_of_file(path: Path, data_dir: Path = DATA_DIR) -> dict:
    """Current trend (shared.trend.stock_trend) of one price CSV, plus where the data came from."""
    from shared.csv_loader import load_ohlc_csv
    from shared.market_holidays import is_idx_file, trading_bars
    from shared.trend import stock_trend
    try:
        stem = Path(path).stem
        own = Path(path).parent == data_dir and stem.startswith("IDX_") and "(Yahoo)" not in stem
        src = "data/" if own else "TradingView"
        df = load_ohlc_csv(path)
        return {**stock_trend(trading_bars(df) if is_idx_file(stem) else df), "src": src}
    except Exception:
        return {"trend": "", "since": "", "last": "", "error": True}


if __name__ == "__main__":
    from shared.tag_db import load_idx_tags

    codes = [s["code"] for s in load_idx_tags() if s["tier"]]
    res = download_prices(codes)
    print("Gagal:", ", ".join(res["failed"]) or "-")
