#!/usr/bin/env python3
"""
ohlc_downloader.py - Tarik data OHLCV harian dari Yahoo Finance (yfinance),
mulai dari bar paling awal sampai harga terkini.

Kolom output: Date, Open, High, Low, Close, Volume
(+ Adj Close di kolom terakhir bila diminta dengan --adj-close).

Rentang waktu dipecah menjadi beberapa bagian (default 10 tahun per bagian),
setiap bagian didownload terpisah, lalu digabung oleh aplikasi ini:
diurutkan per tanggal, baris dobel di sambungan dibuang, hasilnya dicek.

Kenapa dipecah? Request `period="max"` di yfinance dibatasi 99 tahun ke
belakang, dan request besar lebih rentan timeout / gagal sebagian.

Contoh:
    python ohlc_downloader.py BBCA.JK ^JKSE AAPL
    python ohlc_downloader.py ^GSPC --chunk-years 5 --verify
    python ohlc_downloader.py            (mode interaktif, ditanya tickernya)
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

PRICE_COLS = ["Open", "High", "Low", "Close"]
OHLCV_COLS = PRICE_COLS + ["Volume"]
OUTPUT_COLS = OHLCV_COLS + ["Adj Close"]     # Adj Close opsional, selalu paling akhir
MIN_DATE = date(1850, 1, 1)   # batas aman saat mencari data paling awal
GAP_WARN_DAYS = 14            # celah antar bar lebih dari ini akan dilaporkan

# fetch(start, end) -> DataFrame bar harian, start inklusif, end eksklusif
Fetcher = Callable[[date, date], pd.DataFrame]
Logger = Callable[[str], None]


class DownloadCancelled(Exception):
    """Download dihentikan oleh pengguna."""


@dataclass
class DownloadResult:
    symbol: str
    path: Path
    rows: int
    first: date
    last: date
    last_close: float
    last_volume: int | None = None
    columns: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    verified: bool | None = None      # None = tidak diverifikasi
    replaced: bool = False            # True = menimpa file lama bernama sama


# ---------------------------------------------------------------------------
# Pemecahan rentang & penggabungan (murni, tanpa jaringan)
# ---------------------------------------------------------------------------

def add_years(d: date, years: int) -> date:
    """Geser tanggal sebanyak `years` tahun (29 Feb jatuh ke 28 Feb)."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def build_chunks(start: date, end: date, years: int = 10,
                 overlap_days: int = 5) -> list[tuple[date, date]]:
    """Pecah [start, end) menjadi bagian-bagian `years` tahun.

    Bagian berikutnya dimulai `overlap_days` hari sebelum bagian sebelumnya
    berakhir, supaya tidak ada bar yang terlewat di sambungan. Baris yang
    dobel dibuang saat penggabungan.
    """
    if years < 1:
        raise ValueError("chunk years minimal 1")
    if not 0 <= overlap_days < 300:
        raise ValueError("overlap_days harus 0..299")
    chunks: list[tuple[date, date]] = []
    cur = start
    while cur < end:
        nxt = min(add_years(cur, years), end)
        chunks.append((cur, nxt))
        if nxt >= end:
            break
        cur = nxt - timedelta(days=overlap_days)
    return chunks


def normalize_frame(df: pd.DataFrame | None) -> pd.DataFrame:
    """Index jadi tanggal polos (tanpa zona waktu), hanya kolom OHLC(V)."""
    if df is None or df.empty:
        return pd.DataFrame(columns=OUTPUT_COLS,
                            index=pd.DatetimeIndex([], name="Date"))
    df = df.copy()
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)       # jam lokal bursa -> tanggal bursa
    df.index = idx.normalize()
    df.index.name = "Date"
    df = df[[c for c in OUTPUT_COLS if c in df.columns]]
    price_cols = [c for c in PRICE_COLS if c in df.columns]
    return df.dropna(how="all", subset=price_cols)


def merge_chunks(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Gabung semua bagian: urutkan, buang tanggal dobel (simpan yang terbaru)."""
    parts = [normalize_frame(f) for f in frames]
    parts = [p for p in parts if not p.empty]
    if not parts:
        return normalize_frame(None)
    merged = pd.concat(parts)
    merged = merged[~merged.index.duplicated(keep="last")]
    return merged.sort_index()


def collect_history(fetch: Fetcher, end: date, first_date: date | None,
                    years: int = 10, overlap_days: int = 5,
                    log: Logger = print) -> pd.DataFrame:
    """Download seluruh riwayat per bagian, lalu gabungkan.

    1. Jika tanggal perdagangan pertama diketahui: download maju per bagian
       dari tanggal itu sampai `end`.
    2. Lalu mundur per bagian dari bar paling awal yang sudah didapat, sampai
       ada bagian yang tidak berisi data lebih tua. Ini menjaga hasil tetap
       lengkap walau metadata tanggal pertama dari Yahoo salah/tidak ada.
    """
    frames: list[pd.DataFrame] = []

    if first_date is not None:
        chunks = build_chunks(first_date, end, years, overlap_days)
        for i, (s, e) in enumerate(chunks, 1):
            df = normalize_frame(fetch(s, e))
            log(f"  bagian {i}/{len(chunks)}: {s} s/d {e - timedelta(days=1)}"
                f"  -> {len(df):>5} bar")
            frames.append(df)
        earliest = first_date
    else:
        log("  tanggal perdagangan pertama tidak diketahui, menelusuri mundur...")
        earliest = end

    while earliest > MIN_DATE:
        s = max(add_years(earliest, -years), MIN_DATE)
        e = min(earliest + timedelta(days=overlap_days), end)
        df = normalize_frame(fetch(s, e))
        older = df[df.index < pd.Timestamp(earliest)]
        log(f"  cek sebelum {earliest}: {s} s/d {e - timedelta(days=1)}"
            f"  -> {len(older):>5} bar lebih tua")
        if older.empty:
            break
        frames.append(df)
        earliest = s

    return merge_chunks(frames)


def quality_report(df: pd.DataFrame) -> list[str]:
    """Cek hasil gabungan; kembalikan daftar catatan (kosong = bersih)."""
    notes: list[str] = []
    if df.empty:
        return ["tidak ada data"]

    def dates(mask, limit: int = 5) -> str:
        idx = df.index[mask]
        out = ", ".join(d.strftime("%Y-%m-%d") for d in idx[:limit])
        return out + (f", +{len(idx) - limit} lainnya" if len(idx) > limit else "")

    if df.index.has_duplicates:
        notes.append(f"{int(df.index.duplicated().sum())} tanggal dobel")
    if not df.index.is_monotonic_increasing:
        notes.append("urutan tanggal tidak naik")
    nan_mask = df[PRICE_COLS].isna().any(axis=1).to_numpy()
    if nan_mask.any():
        notes.append(f"{int(nan_mask.sum())} baris dengan harga OHLC kosong: "
                     f"{dates(nan_mask)}")
    tol = 1e-6
    hi = df["High"] * (1 + tol)
    lo = df["Low"] * (1 - tol)
    odd_mask = ((df["Low"] > hi) | (df["Open"] > hi) | (df["Open"] < lo)
                | (df["Close"] > hi) | (df["Close"] < lo)).to_numpy()
    if odd_mask.any():
        notes.append(f"{int(odd_mask.sum())} bar dengan Open/Close di luar rentang "
                     f"High-Low (data mentah Yahoo): {dates(odd_mask)}")
    if "Volume" in df.columns:
        vol = pd.to_numeric(df["Volume"], errors="coerce").astype("float64")
        vnan = vol.isna().to_numpy()
        zero = (vol == 0).to_numpy()
        if vnan.all():
            notes.append("Volume tidak tersedia dari Yahoo untuk ticker ini")
        elif zero.all():
            notes.append("Volume selalu 0: Yahoo tidak menyediakan volume untuk "
                         "ticker ini (umum untuk kurs & sebagian indeks)")
        else:
            if vnan.any():
                notes.append(f"{int(vnan.sum())} baris tanpa Volume: {dates(vnan)}")
            neg = (vol < 0).to_numpy()
            if neg.any():
                notes.append(f"{int(neg.sum())} baris dengan Volume negatif: {dates(neg)}")
            if zero.any():
                notes.append(f"{int(zero.sum())} hari dengan Volume 0 (tidak ada "
                             f"transaksi, mis. disuspensi/libur): {dates(zero)}")
    gaps = df.index.to_series().diff().dt.days
    big = gaps[gaps > GAP_WARN_DAYS]
    if len(big):
        notes.append(f"{len(big)} celah > {GAP_WARN_DAYS} hari kalender "
                     f"(terbesar {int(big.max())} hari, berakhir "
                     f"{big.idxmax().date()})")
    return notes


def finalize_columns(df: pd.DataFrame, adj_close: bool = False) -> pd.DataFrame:
    """Susun kolom OHLCV: Open, High, Low, Close, Volume (bilangan bulat),
    lalu Adj Close di kolom terakhir bila diminta dan tersedia."""
    df = df.copy()
    if "Volume" not in df.columns:
        df["Volume"] = pd.NA
    df["Volume"] = (pd.to_numeric(df["Volume"], errors="coerce")
                    .round().astype("Int64"))           # kosong tetap kosong
    cols = OHLCV_COLS + (["Adj Close"] if adj_close and "Adj Close" in df.columns
                         else [])
    return df[cols]


_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                 *(f"LPT{i}" for i in range(1, 10))}


def output_filename(symbol: str) -> str:
    """Nama file CSV: simbol Yahoo tanpa akhiran .JK, mis. UNVR.JK -> UNVR.csv,
    ^JKSE -> ^JKSE.csv, BTC-USD -> BTC-USD.csv, USDIDR=X -> USDIDR=X.csv."""
    name = symbol.strip().upper()
    if name.endswith(".JK"):
        name = name[:-3]
    name = re.sub(r'[\\/:*?"<>|\s]', "_", name).strip(" .") or "TICKER"
    if name in _WIN_RESERVED:            # nama terlarang di Windows
        name += "_"
    return f"{name}.csv"


def find_name_collisions(symbols: list[str]) -> dict[str, list[str]]:
    """Ticker berbeda yang akan disimpan ke nama file yang sama (mis. BBCA & BBCA.JK)."""
    by_name: dict[str, list[str]] = {}
    for s in symbols:
        by_name.setdefault(output_filename(s).lower(), []).append(s)
    return {output_filename(v[0]): v for v in by_name.values() if len(v) > 1}


def clean_tickers(items: list[str]) -> list[str]:
    """Pisah koma/spasi, buang karakter tak terlihat (BOM, zero-width), upper-case,
    dan hilangkan duplikat dengan urutan tetap."""
    out: list[str] = []
    for item in items:
        item = re.sub(r"[﻿​‌‍ ]", " ", item)
        for sym in item.replace(",", " ").replace(";", " ").split():
            sym = sym.upper()
            if sym not in out:
                out.append(sym)
    return out


# ---------------------------------------------------------------------------
# Bagian yang bicara dengan Yahoo Finance
# ---------------------------------------------------------------------------

def make_fetcher(ticker, adjusted: bool, retries: int, pause: float,
                 log: Logger) -> Fetcher:
    from yfinance.exceptions import (YFPricesMissingError, YFRateLimitError,
                                     YFTzMissingError)

    def fetch(start: date, end: date) -> pd.DataFrame:
        for attempt in range(1, retries + 1):
            try:
                df = ticker.history(start=start.isoformat(), end=end.isoformat(),
                                    interval="1d", auto_adjust=adjusted,
                                    actions=False, timeout=30)
                time.sleep(pause)
                return df
            except YFPricesMissingError:
                time.sleep(pause)
                return pd.DataFrame()          # memang tidak ada data di rentang ini
            except YFTzMissingError:
                raise                          # ticker tidak dikenal / delisted
            except YFRateLimitError as exc:
                err, wait = exc, 30 * attempt
            except Exception as exc:          # jaringan, timeout, dsb.
                err, wait = exc, 2 ** attempt
            if attempt == retries:
                raise RuntimeError(f"gagal download {start} s/d {end} setelah "
                                   f"{retries} percobaan: {err}") from err
            log(f"    gagal ({type(err).__name__}: {err}); "
                f"coba lagi dalam {wait} detik...")
            time.sleep(wait)
        raise AssertionError("unreachable")

    return fetch


def find_first_trade_date(ticker) -> date | None:
    """Tanggal perdagangan pertama dari metadata Yahoo, atau None."""
    try:
        ticker.history(period="5d", interval="1d")   # mengisi metadata
        meta = ticker.history_metadata or {}
    except Exception:
        return None
    ftd = meta.get("firstTradeDate")
    if ftd is None:
        return None
    try:
        ts = (pd.Timestamp(ftd, unit="s", tz="UTC")
              if isinstance(ftd, (int, float)) else pd.Timestamp(ftd))
        if ts.tzinfo is not None and meta.get("exchangeTimezoneName"):
            ts = ts.tz_convert(meta["exchangeTimezoneName"])
        return ts.date()
    except Exception:
        return None


def verify_against_single_request(ticker, merged: pd.DataFrame, end: date,
                                  adjusted: bool, log: Logger) -> bool:
    """Bandingkan hasil gabungan dengan 1 request utuh untuk rentang yang sama."""
    start = merged.index.min().date()
    single = normalize_frame(ticker.history(
        start=start.isoformat(), end=end.isoformat(), interval="1d",
        auto_adjust=adjusted, actions=False, timeout=60))
    only_single = single.index.difference(merged.index)
    only_merged = merged.index.difference(single.index)
    # Bar beberapa hari terakhir bisa berubah selama pasar buka; abaikan nilainya.
    cutoff = merged.index.max() - pd.Timedelta(days=3)
    common = merged.index.intersection(single.index)
    common = common[common < cutoff]
    cols = [c for c in OHLCV_COLS if c in merged.columns and c in single.columns]
    a = merged.loc[common, cols].astype("float64")
    b = single.loc[common, cols].astype("float64")
    same = ((a - b).abs() <= 1e-9 * b.abs().clip(lower=1)) | (a.isna() & b.isna())
    value_diff = int((~same).any(axis=1).sum())

    log(f"  verifikasi vs 1 request utuh: {len(single)} bar; "
        f"hanya di request utuh: {len(only_single)}, hanya di gabungan: "
        f"{len(only_merged)}, nilai berbeda: {value_diff}")
    try:
        mx = normalize_frame(ticker.history(period="max", interval="1d",
                                            auto_adjust=adjusted, actions=False))
        if not mx.empty:
            log(f"  pembanding period='max': {len(mx)} bar, mulai "
                f"{mx.index.min().date()} (gabungan: {len(merged)} bar, mulai "
                f"{merged.index.min().date()})")
    except Exception as exc:
        log(f"  pembanding period='max' gagal: {exc}")
    return not len(only_single) and not len(only_merged) and not value_diff


def setup_yfinance(verbose: bool = False) -> None:
    """Error yfinance dilempar (supaya bisa di-retry), log internalnya disenyapkan."""
    import yfinance as yf
    yf.config.debug.hide_exceptions = False
    logging.getLogger("yfinance").setLevel(logging.DEBUG if verbose
                                           else logging.CRITICAL)


def download_symbol(symbol: str, out_dir: Path, years: int = 10,
                    overlap_days: int = 5, adjusted: bool = False,
                    retries: int = 4, pause: float = 0.5, verify: bool = False,
                    log: Logger = print,
                    stop_event: threading.Event | None = None,
                    adj_close: bool = False) -> DownloadResult:
    import yfinance as yf

    def check_stop() -> None:
        if stop_event is not None and stop_event.is_set():
            raise DownloadCancelled("dibatalkan")

    check_stop()
    ticker = yf.Ticker(symbol)
    end = date.today() + timedelta(days=2)   # end eksklusif; ikutkan bar hari ini
    first = find_first_trade_date(ticker)
    log(f"\n[{symbol}] tanggal perdagangan pertama (metadata Yahoo): "
        f"{first or 'tidak tersedia'}")

    raw_fetch = make_fetcher(ticker, adjusted, retries, pause, log)

    def fetch(s: date, e: date) -> pd.DataFrame:
        check_stop()
        return raw_fetch(s, e)

    data = collect_history(fetch, end, first, years, overlap_days, log)
    if data.empty:
        raise RuntimeError("tidak ada data harga; cek penulisan ticker "
                           "(contoh saham IDX: BBCA.JK)")

    data = finalize_columns(data, adj_close)

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / output_filename(symbol)
    replaced = path.exists()
    # Tulis ke file sementara lalu ganti sekaligus, supaya file lama tidak rusak
    # kalau proses terhenti di tengah penulisan.
    tmp = path.with_name(path.name + ".tmp")
    try:
        data.to_csv(tmp, date_format="%Y-%m-%d")
        os.replace(tmp, path)
    except PermissionError as exc:
        raise RuntimeError(f"tidak bisa menulis {path.name}: file mungkin sedang "
                           "dibuka program lain (mis. Excel). Tutup dulu, lalu "
                           "ulangi.") from exc
    finally:
        tmp.unlink(missing_ok=True)

    last_vol = data["Volume"].iloc[-1]
    last_vol = None if pd.isna(last_vol) else int(last_vol)
    log(f"  hasil: {len(data)} bar, {data.index.min().date()} s/d "
        f"{data.index.max().date()}  (terakhir: Close = "
        f"{data['Close'].iloc[-1]:g}, Volume = "
        f"{'-' if last_vol is None else f'{last_vol:,}'})")
    log(f"  kolom: Date, {', '.join(data.columns)}")
    notes = quality_report(data)
    for n in notes:
        log(f"  catatan: {n}")
    verified = None
    if verify:
        check_stop()
        verified = verify_against_single_request(ticker, data, end, adjusted, log)
        log(f"  verifikasi: {'COCOK' if verified else 'ADA PERBEDAAN'}")
    log(f"  tersimpan: {path}" + ("  (menimpa file lama)" if replaced else ""))
    return DownloadResult(symbol=symbol, path=path, rows=len(data),
                          first=data.index.min().date(),
                          last=data.index.max().date(),
                          last_close=float(data["Close"].iloc[-1]),
                          last_volume=last_vol,
                          columns=["Date", *data.columns],
                          notes=notes, verified=verified, replaced=replaced)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Download data OHLCV harian Yahoo Finance dari awal sampai "
                    "terkini, dipecah per bagian lalu digabung. Kolom: Date, Open, "
                    "High, Low, Close, Volume.")
    p.add_argument("tickers", nargs="*",
                   help="simbol Yahoo, contoh: BBCA.JK ^JKSE AAPL BTC-USD")
    p.add_argument("-o", "--out", default="data",
                   help="folder output CSV (default: data)")
    p.add_argument("--chunk-years", type=int, default=10,
                   help="panjang tiap bagian download, dalam tahun (default 10)")
    p.add_argument("--overlap-days", type=int, default=5,
                   help="tumpang tindih antar bagian, dalam hari (default 5)")
    p.add_argument("--adjusted", action="store_true",
                   help="OHLC disesuaikan dividen & split")
    p.add_argument("--adj-close", action="store_true",
                   help="tambahkan kolom Adj Close di akhir (setelah Volume); "
                        "tidak berlaku bersama --adjusted")
    p.add_argument("--verify", action="store_true",
                   help="bandingkan hasil gabungan dengan 1 request utuh")
    p.add_argument("--retries", type=int, default=4,
                   help="jumlah percobaan per bagian bila gagal (default 4)")
    p.add_argument("--pause", type=float, default=0.5,
                   help="jeda antar request dalam detik (default 0.5)")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="tampilkan log internal yfinance")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass

    args = parse_args(argv)
    interactive = not args.tickers
    tickers = clean_tickers(args.tickers)
    if interactive:
        raw = input("Ticker (pisahkan spasi/koma, contoh: BBCA.JK ^JKSE AAPL): ")
        tickers = clean_tickers([raw])
        if not tickers:
            print("Tidak ada ticker.")
            return 1

    clashes = find_name_collisions(tickers)
    if clashes:
        for name, syms in clashes.items():
            print(f"Ticker {', '.join(syms)} sama-sama akan disimpan sebagai {name}. "
                  "Pilih salah satu saja.")
        if interactive:
            input("Tekan Enter untuk keluar...")
        return 1

    from yfinance.exceptions import YFTzMissingError
    setup_yfinance(args.verbose)

    failed: list[str] = []
    for sym in tickers:
        try:
            download_symbol(sym, Path(args.out), years=args.chunk_years,
                            overlap_days=args.overlap_days, adjusted=args.adjusted,
                            retries=args.retries, pause=args.pause,
                            verify=args.verify, adj_close=args.adj_close)
        except YFTzMissingError:
            print(f"  GAGAL [{sym}]: ticker tidak dikenal Yahoo Finance "
                  "(salah tulis atau sudah delisted). Contoh saham IDX: BBCA.JK")
            failed.append(sym)
        except Exception as exc:
            print(f"  GAGAL [{sym}]: {type(exc).__name__}: {exc}")
            failed.append(sym)

    print(f"\nSelesai: {len(tickers) - len(failed)} berhasil, {len(failed)} gagal"
          + (f" ({', '.join(failed)})" if failed else ""))
    if interactive:
        input("Tekan Enter untuk keluar...")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
