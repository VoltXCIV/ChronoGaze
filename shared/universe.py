"""Universe Backtest: the Astro backtest on every price file of Tag DB, pooled per Tag.

Every daily price file listed in Tag DB.xlsx is backtested the same way as Astro Tested Event
(shared.astro_tested: whole data range, regular Swing, +/- 1 day); IHSG stocks without their empty
bars (shared.idx_filter). Then:

  * per ticker, the events that pass go into the "Astro Tested Event" sheet (the same rows a
    "Backtest (Astro) Selected Ticker" run writes; manual rows and admin columns are kept);
  * per Tag (Tag DB "tag" column, e.g. "Keuangan", plus ALL_TAG for every ticker), all tickers
    carrying the Tag are pooled as one sample, so a Tag gets the same report as a single
    chart in Astronomy > Backtest:
      - swing events (aspects, moon phases, stations, and the ingress of a body into a sign):
        occurrences, swings high/low, average moves, lift;
      - planet in sign: the stays of every ticker, price change, swings inside, trend changes;
      - retrograde: each Mercury/Venus retrograde period, averaged over the tickers.
    "Ticker" counts the tickers of the Tag that saw the event, "Ticker lolos" the ones that pass
    on their own (Astro Tested Event rules).

The pooled tables hold sums only (see EVENT_SUMS, SIGN_SUMS, RETRO_SUMS); the rates are taken
from them when shown (event_view, sign_view, retro_view). They are kept in the "Universe Event",
"Universe Sign", "Universe Retro" and "Universe Info" sheets of Astro Tested Event.xlsx, so the
result travels with the file to the next version. A run takes 1-2 seconds per ticker; it runs
in a background thread and saves the per-ticker rows every SAVE_EVERY tickers.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

from shared import astro_tested as at
from shared.backtest import KIND_ASPECT, KIND_INGRESS, KIND_MOON, KIND_STATION, run_backtest
from shared.config import DATA_DIR
from shared.csv_loader import load_ohlc_csv
from shared.ephemeris import load_ephemeris
from shared.idx_filter import is_idx_stock, traded_bars
from shared.market_holidays import is_idx_file, trading_bars
from shared.swing_detector import TAG_SWING_HIGH, TAG_SWING_LOW, tag_bars
from shared.tag_db import IDX_SHEET, OTHER_SHEET, TAG_DB_PATH, clean, column, split_tags

EVENT_SHEET, SIGN_SHEET, RETRO_SHEET, INFO_SHEET = "Universe Event", "Universe Sign", "Universe Retro", "Universe Info"
OLD_SHEETS = ["Universe Tag"]          # written by the first version; dropped on the next run
ALL_TAG = "★ Semua ticker"
OLD_ALL_TAGS = ["★ Semua emiten"]
SAVE_EVERY = 50
SWING_KINDS = [KIND_ASPECT, KIND_MOON, KIND_STATION, KIND_INGRESS]
EVENT_SUMS = ["tickers", "lolos", "n", "k_high", "k_low", "mh_sum", "mh_n", "ml_sum", "ml_n", "expected"]
SIGN_SUMS = ["tickers", "lolos", "periods", "bars", "chg_sum", "up", "down", "with_swing", "sh", "sl", "trend_changed"]
RETRO_SUMS = ["tickers", "bars", "chg_sum", "up", "down", "trend_changed"]

_lock = threading.Lock()
_progress: dict = {"running": False}


def progress() -> dict:
    return dict(_progress)


def file_tags(path: Path = TAG_DB_PATH) -> dict[str, dict]:
    """{"BBCA.csv": {"ticker": "BBCA", "symbol": "BBCA.JK", "tags": ["Keuangan", ...]}, ...} from both sheets."""
    sheets = pd.read_excel(path, sheet_name=None)
    out: dict[str, dict] = {}
    for sheet in (IDX_SHEET, OTHER_SHEET):
        df = sheets.get(sheet)
        if df is None or (file_col := column(df, "file_name") or column(df, "file")) is None:
            continue
        tag_col, sym_col = column(df, "tag"), column(df, "yahoo")
        code_col = column(df, "kode") or column(df, "ticker")
        for _, row in df.iterrows():
            file = clean(row[file_col])
            if not file or file in out:
                continue
            code = clean(row[code_col]).upper() if code_col else Path(file).stem
            sym = clean(row[sym_col]) if sym_col else (code + ".JK" if sheet == IDX_SHEET else "")
            out[file] = {"ticker": Path(file).stem, "symbol": sym,
                         "tags": split_tags(clean(row[tag_col])) if tag_col else []}
    return out


# ---------------------------------------------------------------- one ticker -> sums
def ticker_sums(result: dict, ticker: str) -> dict[str, pd.DataFrame]:
    """The sums of one run_backtest() result: {"event", "sign", "retro"} tables with a Ticker column."""
    m = result["meta"]
    hits = pd.concat([result["hits"], result.get("ingress_hits", pd.DataFrame())], ignore_index=True)
    hits = hits[hits["kind"].isin(SWING_KINDS)] if len(hits) else hits
    ev = []
    for (event, kind), g in (hits.groupby(["event", "kind"], sort=False) if len(hits) else []):
        sh, sl = g[g["swing"] == TAG_SWING_HIGH], g[g["swing"] == TAG_SWING_LOW]
        n = len(g)
        ev.append({"Ticker": ticker, "event": event, "kind": kind, "tickers": 1,
                   "lolos": int(n >= at.MIN_SAMPLES and 100.0 * (len(sh) + len(sl)) / n > at.MIN_PCT),
                   "n": n, "k_high": len(sh), "k_low": len(sl),
                   "mh_sum": float(sh["pct"].sum()), "mh_n": int(sh["pct"].notna().sum()),
                   "ml_sum": float(sl["pct"].sum()), "ml_n": int(sl["pct"].notna().sum()),
                   "expected": n * float(m["baseline"])})
    sg = []
    signs = result.get("signs", pd.DataFrame())
    for (planet, sign), g in (signs.groupby(["planet", "sign"], sort=False) if len(signs) else []):
        n, changed = len(g), int(g["trend_changed"].sum())
        sg.append({"Ticker": ticker, "planet": planet, "sign": sign, "tickers": 1,
                   "lolos": int(n >= at.MIN_SAMPLES and 100.0 * changed / n >= at.MIN_TREND_PCT),
                   "periods": n, "bars": int(g["bars"].sum()), "chg_sum": float(g["change_pct"].sum()),
                   "up": int((g["change_pct"] > 0).sum()), "down": int((g["change_pct"] < 0).sum()),
                   "with_swing": int(((g["swings_high"] + g["swings_low"]) > 0).sum()),
                   "sh": int(g["swings_high"].sum()), "sl": int(g["swings_low"].sum()), "trend_changed": changed})
    rt = []
    for r in (result.get("retro", pd.DataFrame()).to_dict("records")):
        rt.append({"Ticker": ticker, "planet": r["planet"], "start": pd.Timestamp(r["start"]),
                   "end": pd.Timestamp(r["end"]), "tickers": 1, "bars": int(r["bars"]),
                   "chg_sum": float(r["change_pct"]), "up": int(r["change_pct"] > 0),
                   "down": int(r["change_pct"] < 0), "trend_changed": int(bool(r["trend_changed"]))})
    return {"event": pd.DataFrame(ev), "sign": pd.DataFrame(sg), "retro": pd.DataFrame(rt)}


def pool(parts: list[pd.DataFrame], tags: dict[str, list[str]], keys: list[str], sums: list[str]) -> pd.DataFrame:
    """Sum the per-ticker tables per Tag (and once over all tickers as ALL_TAG)."""
    parts = [p for p in parts if len(p)]
    if not parts:
        return pd.DataFrame(columns=["Tag"] + keys + sums)
    df = pd.concat(parts, ignore_index=True)
    df["Tag"] = df["Ticker"].map(lambda t: [ALL_TAG] + list(tags.get(t) or []))
    df = df.explode("Tag")
    out = df.groupby(["Tag"] + keys, sort=False)[sums].sum().reset_index()
    return out


# ---------------------------------------------------------------- sums -> report rows
def _div(a, b, scale: float = 100.0):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(b > 0, scale * a / b, np.nan)


def event_view(df: pd.DataFrame, threshold: float, min_samples: int = at.MIN_SAMPLES) -> pd.DataFrame:
    """Swing-event sums -> the Backtest report's event columns (plus Ticker, Ticker lolos)."""
    k = df["k_high"] + df["k_low"]
    pct = _div(k, df["n"])
    out = df.assign(samples=df["n"], swings=k, pct_swing=pct, pct_high=_div(df["k_high"], k),
                    pct_low=_div(df["k_low"], k), avg_move_high=_div(df["mh_sum"], df["mh_n"], 1.0),
                    avg_move_low=_div(df["ml_sum"], df["ml_n"], 1.0), lift=_div(k, df["expected"], 1.0))
    out["passed"] = (out["samples"] >= min_samples) & (np.nan_to_num(pct) >= threshold)
    return out


def sign_view(df: pd.DataFrame) -> pd.DataFrame:
    """Sign-stay sums -> the Backtest report's in-Sign columns."""
    sw = df["sh"] + df["sl"]
    return df.assign(avg_bars=_div(df["bars"], df["periods"], 1.0), avg_change=_div(df["chg_sum"], df["periods"], 1.0),
                     pct_up=_div(df["up"], df["periods"]), pct_down=_div(df["down"], df["periods"]),
                     pct_with_swing=_div(df["with_swing"], df["periods"]), pct_high=_div(df["sh"], sw),
                     pct_trend_changed=_div(df["trend_changed"], df["periods"]))


def retro_view(df: pd.DataFrame) -> pd.DataFrame:
    """Retro-period sums -> average change, % up/down and % trend changed over the tickers."""
    return df.assign(avg_change=_div(df["chg_sum"], df["tickers"], 1.0), pct_up=_div(df["up"], df["tickers"]),
                     pct_down=_div(df["down"], df["tickers"]), pct_trend_changed=_div(df["trend_changed"], df["tickers"]),
                     avg_bars=_div(df["bars"], df["tickers"], 1.0))


# ---------------------------------------------------------------- run + storage
def backtest_file(path: Path, eph: dict, idx_stock: bool = False) -> dict | None:
    """run_backtest() of one daily price file over its whole range; None for intraday data.
    `idx_stock`: leave out the empty bars (shared.idx_filter)."""
    data = tag_bars(load_ohlc_csv(path))
    if not bool((data["Date"].dt.normalize() == data["Date"]).all()):
        return None
    if is_idx_file(path.stem):
        data = trading_bars(data)
    if idx_stock:
        data = traded_bars(data)
    return run_backtest(data, data["Date"].iloc[0], data["Date"].iloc[-1], at.WINDOW, at.MIN_PCT,
                        at.MIN_SAMPLES, eph=eph)


def info_table(summary: dict) -> pd.DataFrame:
    rows = [("Dijalankan (WIB)", summary["started"]), ("Selesai (WIB)", summary["finished"]),
            ("Oleh", summary["trigger"]), ("Ticker di-backtest", summary["tested"]),
            ("Dilewati (tidak ada / bukan harian)", summary["skipped"]), ("Gagal", summary["failed"]),
            ("Event lolos per ticker", summary["rows"]), ("Tag", summary["tags"]),
            ("Cara uji", f"Seluruh rentang data tiap ticker, Swing biasa, jendela ±{at.WINDOW} hari. Semua ticker "
                         "ber-Tag yang sama digabung jadi satu sampel. Saham IHSG: bar kosong (Open = High = "
                         "Low = Close dan volume 0) tidak dihitung."),
            ("Ticker lolos", f"Ticker yang lolos sendiri: % swing > {at.MIN_PCT:g}% (in Sign: % trend berubah ≥ "
                             f"{at.MIN_TREND_PCT:g}%) dengan ≥ {at.MIN_SAMPLES} sampel.")]
    return pd.DataFrame(rows, columns=["Info", "Nilai"])


def read_info(path: Path | None = None) -> dict:
    df = at.read_sheet(INFO_SHEET, path)
    if df is None:
        return {}
    return {str(k).replace("emiten", "ticker").replace("Emiten", "Ticker"):
            str(v).replace("emiten", "ticker").replace("Emiten", "Ticker") if isinstance(v, str) else v
            for k, v in zip(df["Info"], df["Nilai"])}


def read_tables(path: Path | None = None) -> dict[str, pd.DataFrame]:
    """{"event", "sign", "retro"} sum tables of the last run (empty tables before the first one)."""
    out = {}
    for key, sheet, keys, sums in (("event", EVENT_SHEET, ["event", "kind"], EVENT_SUMS),
                                   ("sign", SIGN_SHEET, ["planet", "sign"], SIGN_SUMS),
                                   ("retro", RETRO_SHEET, ["planet", "start", "end"], RETRO_SUMS)):
        df = at.read_sheet(sheet, path)
        if df is not None:   # runs saved before the "emiten" -> "ticker" wording
            df = df.rename(columns={"emiten": "tickers"})
            df["Tag"] = df["Tag"].replace(OLD_ALL_TAGS, ALL_TAG)
        out[key] = pd.DataFrame(columns=["Tag"] + keys + sums) if df is None else df
    return out


def run_universe(trigger: str = "manual", tag_db: Path = TAG_DB_PATH, data_dir: Path = DATA_DIR,
                 path: Path | None = None, backtest=backtest_file, eph: dict | None = None,
                 now=None) -> dict:
    """Backtest every Tag DB price file and save all sheets. Raises RuntimeError when a run is going
    and PermissionError when the workbook is open in Excel (the progress then holds the error)."""
    now = now or (lambda: pd.Timestamp.now("UTC").tz_localize(None) + pd.Timedelta(hours=7))
    if not _lock.acquire(blocking=False):
        raise RuntimeError("Universe Backtest sedang berjalan.")
    try:
        stamp = now().strftime("%Y-%m-%d %H:%M")
        files = file_tags(tag_db)
        _progress.clear()
        _progress.update(running=True, trigger=trigger, started=stamp, done=0, total=len(files), current="",
                         error=None)
        eph = eph or load_ephemeris()
        rows, tested, skipped, failed = [], set(), [], []
        parts: dict[str, list[pd.DataFrame]] = {"event": [], "sign": [], "retro": []}
        t0 = time.time()

        def flush() -> None:
            at.save(at.merge(at.load(path), rows, tested), path)

        for i, (file, e) in enumerate(files.items(), start=1):
            _progress.update(done=i - 1, current=e["ticker"])
            p = data_dir / file
            try:
                result = backtest(p, eph, is_idx_stock(e["symbol"])) if p.exists() else None
                if result is not None:
                    sums = ticker_sums(result, e["ticker"])
            except Exception as exc:   # one bad file must not stop the run
                failed.append(f"{e['ticker']} ({exc})")
                continue
            if result is None:
                skipped.append(e["ticker"])
                continue
            rows += at.tested_rows(result, e["ticker"], e["symbol"], stamp)
            for k in parts:
                parts[k].append(sums[k])
            tested.add(e["ticker"])
            if i % SAVE_EVERY == 0:
                flush()
        _progress.update(done=len(files), current="menyimpan…")
        tags = {e["ticker"]: e["tags"] for e in files.values()}
        sheets = {EVENT_SHEET: pool(parts["event"], tags, ["event", "kind"], EVENT_SUMS),
                  SIGN_SHEET: pool(parts["sign"], tags, ["planet", "sign"], SIGN_SUMS),
                  RETRO_SHEET: pool(parts["retro"], tags, ["planet", "start", "end"], RETRO_SUMS)}
        summary = {"trigger": trigger, "started": stamp, "finished": now().strftime("%Y-%m-%d %H:%M"),
                   "seconds": round(time.time() - t0, 1), "tested": len(tested), "skipped": len(skipped),
                   "failed": len(failed), "rows": len(rows), "failed_list": failed[:20],
                   "tags": int(sheets[EVENT_SHEET]["Tag"].nunique()) - 1 if len(sheets[EVENT_SHEET]) else 0}
        sheets[INFO_SHEET] = info_table(summary)
        at.save(at.merge(at.load(path), rows, tested), path, sheets=sheets, drop=OLD_SHEETS)
        _progress.update(running=False, last=summary)
        return summary
    except Exception as exc:
        _progress.update(running=False, error=("Tutup Astro Tested Event.xlsx di Excel lalu jalankan lagi."
                                               if isinstance(exc, PermissionError) else str(exc)))
        raise
    finally:
        _lock.release()


def start_universe(trigger: str) -> bool:
    """Start run_universe() in a background thread; False when one is already running."""
    if _progress.get("running"):
        return False

    def go() -> None:
        try:
            run_universe(trigger)
        except Exception:
            pass   # kept in progress()["error"]

    threading.Thread(target=go, daemon=True, name="universe-backtest").start()
    return True
