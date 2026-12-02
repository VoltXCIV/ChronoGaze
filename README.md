# ChronoGaze

Chart viewer saham IDX (Streamlit) dengan deteksi swing, trend, kalender astronomi,
backtest, dan pipeline machine learning untuk memprediksi swing berikutnya.

## Isi repo

| Folder / file | Isi |
|---|---|
| `app.py` | Aplikasi Streamlit (chart, backtest, menu admin) |
| `shared/` | Library inti: loader CSV, swing detector, trend, ephemeris, backtest, login |
| `modules/` | Halaman HTML pendukung (Time Geometry, Nusantara Sky, chart) |
| `data/` | Harga harian OHLC per ticker (`BBRI.csv`, `IDX_COMPOSITE, 1D (5).csv`, dst.), ~60 MB, ikut di git |
| `db/` | Database kecil: ephemeris, fase bulan, sun ingress, libur bursa, akun login |
| `idx_emiten_tags.csv`, `Tag DB*.xlsx` | Tag sektor / planet per emiten |
| `ml/` | Membangun dataset dan melatih model swing (LightGBM) |
| `tests/` | Test offline (`python -m pytest -q`) |

## Setup

Butuh Python 3.11+ (server memakai 3.13).

    git clone https://github.com/VoltXCIV/ChronoGaze.git
    cd ChronoGaze
    python -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python -m pytest -q              # cek instalasi, tidak butuh internet

## Menjalankan aplikasi

Aplikasi dilindungi login. Buat akun sendiri dulu (password disimpan sebagai hash di `db/users.json`):

    python -m shared.auth add namaku
    streamlit run app.py

Buka http://localhost:8501. Di sidebar **Load Data**, pilih CSV dari `data/` atau upload sendiri,
lalu klik **Load**. CSV butuh kolom Date, Open, High, Low, Close (Volume opsional; huruf besar/kecil
bebas; CSV dari yfinance dan export TradingView bisa langsung dipakai).

Akun baru di `db/users.json` cukup untuk dipakai lokal. Jangan commit perubahan file itu kecuali
akunnya memang untuk server.

## Data

- **Sudah ada di repo.** `data/*.csv` dan `db/*` ikut ter-clone, jadi aplikasi dan training langsung jalan.
  Semua file jauh di bawah batas 100 MB GitHub, jadi tidak perlu Git LFS.
- **Update harga.** Butuh internet:

      python -c "from shared.data_fetcher import load_daily; print(load_daily('BBRI', refresh=True).tail())"

  Hasilnya disimpan ke `data/<TICKER>.csv`.
- **Tambah ticker.** Taruh CSV baru di `data/`. Nama `ABCD.csv` (4 huruf) dipakai oleh `ml.features`;
  `ml.build_dataset` juga membaca nama seperti `IDX_ABCD, 1D.csv`.
- **Tidak ikut git (dibuat ulang otomatis atau terlalu besar):** `cache/`, `db/prices/`,
  `db/backtest.sqlite`, `db/user_log.sqlite`, `db/devices.json`, `ml/output/`, `*.parquet`,
  folder hasil training `ml_results*/`, dan file model (`*.pkl`, `*.joblib`, ...).

## Training model AI

Paket tambahan untuk ML (tidak dibutuhkan aplikasi):

    pip install -r ml/requirements.txt

**A. Dataset sendiri dari saham 4 huruf** (lebih cepat):

    python -c "from ml.features import build_dataset; build_dataset().to_parquet('dataset.parquet')"
    python -m ml.train_swing --data dataset.parquet --out ml_results/

**B. Dataset gabungan semua CSV** (saham, IDX_*, BTC, emas; hasil ~500 MB):

    python -m ml.build_dataset                  # -> ml/output/dataset.parquet
    python -m ml.build_dataset --tickers BBRI BBCA --out kecil.parquet   # subset untuk coba cepat
    python -m ml.train_on_merged --data ml/output/dataset.parquet --out ml_results_merged/

Hasil metrik ditulis ke folder `--out` sebagai JSON. Hasil run sebelumnya ada di `ml/results/`
sebagai pembanding. Detail target, aturan no-look-ahead, dan feature set ada di [`ml/README.md`](ml/README.md).

Catatan hasil terakhir (test 2022 sampai Nov 2026, 297 ticker): AUC untuk swing high dalam 5 bar ke depan
sekitar 0.67, dan feature set `full` (dengan astronomi) tidak lebih baik dari `placebo`
(astronomi digeser 777 hari) maupun `price` saja.

## Parameter swing (`shared/config.py`)

- `SWING_LOOKBACK = 2`: jumlah bar di tiap sisi yang harus kurang/lebih ekstrem.
- `MIN_BAR_GAP = 5`: swing yang lebih dekat dari ini ditandai sideways.
- Inside bar tidak pernah jadi pivot; bar yang sekaligus pivot high dan low dilewati.
- Pivot terkonfirmasi `SWING_LOOKBACK` bar kemudian (`Confirmed_Date`). Jangan bertindak lebih awal.

## Deploy

Setiap push ke `main` menjalankan test lalu deploy ke VPS (`.github/workflows/deploy.yml`).
Kerjakan perubahan di branch sendiri dan buka pull request; jangan push langsung ke `main`.
