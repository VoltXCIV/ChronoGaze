# ChronoGaze

Core shared library for swing detection and the feature modules that build on it.
Modules (`modules/*`) are developed in separate discussions; this folder holds only `shared/`.

## Setup
    python -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt

## Test (offline, no network needed)
    python -m pytest -q

## Live download (run on your machine; needs internet)
    python -c "from shared.data_fetcher import load_daily; print(load_daily('BBRI').tail())"

Data is cached to `data/<TICKER>.csv`. Use `refresh=True` to re-download.

## Detect swings
    from shared.data_fetcher import load_daily
    from shared.swing_detector import detect_swings
    df = load_daily('BBRI')
    print(detect_swings(df))

## Parameters (shared/config.py, all PROPOSED defaults)
- `SWING_LOOKBACK = 2`: bars on each side that must be less/more extreme.
- `MIN_BAR_GAP = 5`: swings closer than this are flagged as sideways.
- Inside bars are never pivots; a bar that is both high and low pivot is skipped.
- Pivots are confirmed `SWING_LOOKBACK` bars later (`Confirmed_Date`). Do not act earlier.

## Chart viewer
    streamlit run app.py

^JKSE opens after login. Click the ticker name at the top left of the chart to search another one by code or name;
its market (IHSG or Global) comes from the database (`shared/tickers.py`). **Hide chart** folds the chart to one bar.

**Upload CSV**, at the bottom of that search, opens your own file: choose **IHSG** (BEI holidays are skipped) or
**Global** (trading days follow the data). The choice wins over the database, and the file is not saved in `data/`.
Needs columns Date, Open, High, Low, Close (Volume optional; any letter case; yfinance CSVs work).

Libur bursa BEI (`db/ihsg_holidays.csv`) diatur admin di menu Administrator → Holidays; tanggalnya tidak
tampil dan tidak dihitung untuk ticker Indonesia (`shared/market_holidays.py`). File harga tidak diubah.

Tombol timeframe di chart: **1M 5M 15M 1H 4H** (diambil dari TradingView saat diklik, jam WIB,
`shared/intraday.py`) dan **D W 1MO** (dari file harian). Chart, Backtest, dan Vibrational Dates memakai timeframe yang
sama. Bar intraday disimpan di `db/intraday/` dan bertambah setiap kali ticker itu dibuka lagi, dan otomatis setiap hari 16:40 WIB
untuk ticker yang dipilih di menu admin Database → Intraday (`shared/intraday_collect.py`).

## Fear & Greed (menu Market)
`shared/fear_greed.py` calculates one value per trading day, 0 (extreme fear) to 100 (extreme greed), from seven parts of equal
weight: momentum, new highs and lows, breadth, volatility, safe haven (gold), rupiah and risk appetite. Each part is ranked within
its last 504 trading days. It uses every IDX stock of `Tag DB.xlsx` in `data/`, plus `^JKSE`, `XAUUSD` and `IDR=X`, so it follows the
daily update. The page is `shared/fear_greed_page.py` with `modules/fear_greed/chart.html`. **Fear & Greed** in the indicator row draws the index under
the candles of Indonesian tickers, from the last calculated values (`shared/fear_greed_store.py`, saved in `cache/fear_greed.csv`).

## Screen layout
Every page has the same three parts: the **chart**, a panel **under** it (lists and tables) and a panel on the **right**
(form, summary, details of the clicked row). The administrator pages have no chart. Drag the line under the chart to change its
height. Below 1000 px wide everything is one column.
- `shared/workspace.py` — the grid, menu and status line; `shared/theme.py` — colours (palette J) and the style of the HTML pages;
  `shared/parts.py` — headings, tabs, figures and notes inside the panels.
- `shared/table.py` with `modules/table/` — the table with sorting, row choice and CSV used by all pages.
- `modules/chart/chart.html` — the chart; `modules/chart/ma.js` — its moving averages (SMA, EMA, WMA), `ma_backtest.js` — the search for the setting that called the turns of a ticker best; `oscillators.js` — Stochastic and Stoch RSI under the candles, `reversal.js` — the backtest of their signals; `modules/time_geometry/index.html` — Vibrational Dates;
  `modules/astronomy/index.html` — Calendar, Aspect Seeker, Retrograde and Sky Calculator.
- All text of the app is English. Log rows keep their stored Indonesian names; `shared/english.py` translates them for display.

## Database harga (menu Administrator › Database)
Hanya untuk administrator. File harga ada di `data/` (OHLCV harian dari TradingView, `shared/tv_data.py`).
- **Auto update** setiap hari pukul **12:10 dan 16:10 WIB** selama ChronoGaze berjalan
  (`shared/db_update.py`). Yang di-update: semua file di kolom `file_name` sheet **IDX Tag**
  dan **Other Tag** di `Tag DB.xlsx`. Lima bar terakhir diganti data TradingView, bar baru ditambahkan.
  Baris lama hanya diubah bila ada split/rights issue (`shared/tv_align.py`, salinan lama di `db/backup/realign/`). File yang tercatat tapi belum ada di-download penuh.
  Jadwal yang terlewat karena app mati tetap dijalankan bila app hidup lagi ≤3 jam setelahnya.
  Status run terakhir: `db/db_update_status.json`. Jalankan manual: `.venv\Scripts\python -m shared.db_update`.
- **Download prices**: unduh riwayat penuh simbol TradingView, disimpan sebagai `data/<KODE>.csv`.
- Simbol TradingView selain saham IDX diatur di kolom `tv_symbol` sheet *Other Tag*.
- Kolom `file_name` dan sheet *Other Tag* diisi dari `data/DB Index.csv` oleh
  `.venv\Scripts\python -m shared.tag_db_files` (tutup Tag DB.xlsx di Excel dulu; backup di `db/backup/`).
