# Tampilan baru, tahap 1: warna, navigasi, ticker — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Seluruh aplikasi memakai warna J dan nama menu baru, chart bisa dilipat, dan ticker dipilih dari label di chart.

**Architecture:** Satu modul `shared/theme.py` memegang semua token warna dan dipakai oleh tema Streamlit, chart, dan halaman
HTML. `shared/tickers.py` membuat daftar ticker beserta pasarnya. Chart mengirim pilihan user ke Python lewat input
tersembunyi `cg_bridge` yang sudah ada; upload memakai `st.dialog`.

**Tech Stack:** Python 3.13, Streamlit 1.67, Lightweight Charts 4.2, pytest, `streamlit.testing.v1.AppTest`.

**Spec:** `docs/superpowers/specs/2026-12-23-ui-redesign-design.md`

## Global Constraints

- Warna: latar `#181A28`, kartu/sidebar/chart `#262940`, garis `#4F5476`, aksen utama `#FCB315`, aksen kedua `#61BCC1`,
  highlight `#AE5224` (bukan teks), naik `#6CC08E`, turun `#F07A88`, teks `#EDEDF2`, teks redup `#ABADBD`,
  teks di atas emas `#2A1D00`. Selalu gelap.
- Kontras teks minimal 4,5.
- Teks **baru atau yang disentuh** memakai Inggris; sisanya tahap 3.
- Rumus, skor, hasil backtest, format angka dan tanggal, kunci menu, dan hak akses per role tidak berubah.
- Tetap bekerja: klik emiten di Calendar, garis Top 5, sorotan backtest, tombol timeframe, libur BEI (menu Holidays).
- Dikerjakan di branch `ui-redesign` (worktree tersendiri), dibuat **setelah** perubahan sesi lain di-commit. Tidak ada push.

## Review Focus

1. Kode dengan karakter khusus (`^JKSE`, `EURUSD=X`, `GC1!`, `BTC-USD`) harus sampai utuh ke Python (Task 4).
2. Pesan bridge dengan nama file yang tidak ada di daftar, atau berisi path, ditolak tanpa error (Task 4).
3. TradingView gagal saat memuat ticker: chart tetap tampil dari data tersimpan (Task 4).
4. Upload tanpa memilih pasar, atau CSV rusak: popup tetap terbuka dengan pesan, chart lama tidak hilang (Task 5).
5. Role User: Calendar tetap tertutup dan tidak muncul di menu; halaman admin tanpa chart tidak memicu error (Task 2).

---

### Task 1: Satu set warna untuk semua halaman

**Files:** Create `shared/theme.py`, `.streamlit/config.toml`, `tests/test_theme.py`. Modify `app.py`, `shared/auth.py`,
`modules/chart/chart.html`.

**Interfaces — Produces:** `TOKENS: dict[str, str]` (kunci `bg, card, line, accent, accent2, mark, up, down, ink, muted,
on_accent`); `APP_CSS: str`; `page_css(page: str) -> str` untuk `page` = `"astronomy"` atau `"time_geometry"`: blok
`<style>` yang menimpa variabel `:root` halaman itu dan memasang `color-scheme: dark`; `contrast(a: str, b: str) -> float`.

- [ ] **Step 1: Tulis test yang gagal** (`tests/test_theme.py`)

```python
def test_text_is_readable_everywhere():
    for fg in ("ink", "muted", "accent", "accent2", "up", "down"):
        for bg in ("bg", "card"):
            assert contrast(TOKENS[fg], TOKENS[bg]) >= 4.5, (fg, bg)
    assert contrast(TOKENS["on_accent"], TOKENS["accent"]) >= 4.5

def test_streamlit_theme_matches_tokens():
    theme = tomllib.loads(Path(".streamlit/config.toml").read_text(encoding="utf-8"))
    assert theme["theme"]["base"] == "dark"
    assert theme["theme"]["primaryColor"].upper() == TOKENS["accent"]
    assert theme["theme"]["backgroundColor"].upper() == TOKENS["bg"]
    assert theme["theme"]["secondaryBackgroundColor"].upper() == TOKENS["card"]
    assert theme["client"]["toolbarMode"] == "viewer"      # no Deploy button

def test_page_css_sets_every_color_variable_of_the_page():
    for page in ("astronomy", "time_geometry"):
        html = Path(f"modules/{page}/index.html").read_text(encoding="utf-8")
        dark = re.search(r':root\[data-theme="dark"\]\s*\{(.*?)\}', html, re.S)[1]
        for var in re.findall(r"(--[\w-]+)\s*:\s*#", dark):
            assert f"{var}:" in page_css(page), (page, var)
```

- [ ] **Step 2:** `python -m pytest tests/test_theme.py -q` → gagal: `No module named 'shared.theme'`.
- [ ] **Step 3:** Buat `shared/theme.py` dan `.streamlit/config.toml` (juga `borderColor`, `textColor`, font IBM Plex Sans,
  kode IBM Plex Mono). `APP_CSS`: tombol utama memakai `on_accent` (bawaan Streamlit putih, tidak terbaca di emas).
- [ ] **Step 4:** Pasang di pemakainya. `app.py`: `APP_CSS` setelah `set_page_config`; `page_css` di `astronomy_view()` dan
  `time_geometry_html()`, disisipkan **setelah** gaya asli halaman; `:root` di `event_table()` dan warna di `LOADER_HTML`.
  `auth.py`: halaman login. `chart.html`: semua hex menjadi variabel CSS, dan nilai untuk Lightweight Charts dibaca dari
  payload `theme` (dikirim `render_chart`). Warna ungu `#c77dff` (event backtest), biru swing low `#2196f3`, dan zodiak tetap.
- [ ] **Step 5:** `python -m pytest -q` → semua lulus.
- [ ] **Step 6:** Lihat di browser: login, chart, Vibrational Dates, Calendar, Backtest, Database. Tidak ada latar putih,
  scrollbar putih, atau tombol Deploy.
- [ ] **Step 7:** Commit `Use one navy-dusk and gold theme on every page`.

### Task 2: Menu baru, tanpa chart di halaman admin

**Files:** Modify `app.py` (`TG_VIEWS`, `ASTRO_VIEWS`, `NAV_GROUPS`, `NAV_CSS`, `nav_tree`, blok utama). Create
`tests/test_app_ui.py`.

**Interfaces — Produces:** fixture `app(role="Administrator") -> AppTest` di `tests/test_app_ui.py`: `auth_user` sudah
diisi, `CHRONOGAZE_NO_SCHEDULER=1`, log ke `tmp_path`, role diganti lewat monkeypatch, `update_price_file` diganti tiruan
tanpa jaringan. `CHARTLESS_VIEWS = ADMIN_VIEWS | COMING_SOON`.

- [ ] **Step 1: Tulis test yang gagal**

```python
MENU = ["Vibrational Dates", "Weight Backtest", "Calendar", "Aspect Seeker", "Retrograde", "Event Backtest",
        "Combo Backtest", "Universe Backtest", "Sky Calculator", "Gann · Soon", "BaZi · Soon",
        "User Log", "Accounts", "Database", "Holidays"]

def nav(at): return [b.label for b in at.button if (b.key or "").startswith("navc_")]

def test_menu_names(app):
    assert nav(app().run()) == MENU

def test_user_role_has_no_calendar_and_no_admin(app):
    names = nav(app(role="User").run())
    assert "Calendar" not in names and "Database" not in names

def test_admin_and_soon_pages_have_no_chart(app, monkeypatch):
    at = app().run()
    for view in ("userlog", "accounts", "database", "holidays", "gann"):
        at.button(key=f"navc_{view}").click().run()
        assert not at.exception
        assert not at.session_state["chart_shown"], view
    at.button(key="navc_tg").click().run()
    assert at.session_state["chart_shown"]
```

- [ ] **Step 2:** Jalankan → gagal pada nama menu.
- [ ] **Step 3:** Nama baru sesuai spec, tanpa emoji. Grup (Time Geometry, Astronomy, More, Administrator) menjadi label
  kecil yang selalu terbuka; fungsi lipat (`_nav_toggle`, `nav_open_*`) dihapus. Kunci tombol `navc_<view>`, kunci view tetap.
- [ ] **Step 4:** Chart, tabel data, dan Calculator tersembunyi dilewati bila `nav_view in CHARTLESS_VIEWS`;
  `chart_shown` dicatat di session state.
- [ ] **Step 5:** HP: skrip di halaman induk menutup sidebar setelah tombol `navc_` diklik bila lebar layar < 768 px
  (pola yang sama dengan `CLEAR_SEARCH_JS`).
- [ ] **Step 6:** `python -m pytest -q` lulus; di browser 375 px sidebar menutup setelah memilih menu.
- [ ] **Step 7:** Commit `Rename menus and hide the chart on admin pages`.

### Task 3: Daftar ticker dan pasarnya

**Files:** Create `shared/tickers.py`, `tests/test_tickers.py`.

**Interfaces — Produces:** `ticker_list(files: list[str], recorded: list[dict], idx_codes: set[str], other: list[dict]) ->
list[dict]`, setiap baris `{"id": "BBCA", "file": "BBCA.csv", "name": str, "market": "ihsg" | "global" | None, "cat":
"Stocks" | "Index" | "Commodities" | "Forex" | "Crypto" | ""}`; `recorded` = hasil `tag_db.load_db_files()`, `other` = hasil
`instruments.load_other_tag()`. `find_ticker(rows, id) -> dict | None`, tidak peka huruf besar/kecil.

- [ ] **Step 1: Tulis test yang gagal**

```python
def test_market_comes_from_the_recorded_symbol():
    rows = ticker_list(["BBCA.csv", "^JKSE.csv", "XAUUSD.csv", "NEWX.csv", "MYFILE.csv", "DB Index.csv"],
        [dict(file="BBCA.csv", symbol="IDX:BBCA", name="Bank Central Asia", sheet="IDX Tag"),
         dict(file="^JKSE.csv", symbol="IDX:COMPOSITE", name="IDX COMPOSITE", sheet="Other Tag"),
         dict(file="XAUUSD.csv", symbol="COMEX:GC1!", name="Gold", sheet="Other Tag")], {"BBCA", "NEWX"}, [])
    assert {r["id"]: r["market"] for r in rows} == {
        "^JKSE": "ihsg", "BBCA": "ihsg", "XAUUSD": "global", "NEWX": "ihsg", "MYFILE": None}
    assert rows[0]["id"] == "^JKSE"                       # the default ticker comes first

def test_real_files_all_have_a_market():
    ...  # DATA_DIR + Tag DB.xlsx: no row has market None; EURUSD=X -> Forex, BTC-USD -> Crypto, ^GSPC -> Index

def test_find_ticker():
    assert find_ticker(rows, "eurusd=x")["file"] == "EURUSD=X.csv"
    assert find_ticker(rows, "../db/users") is None
```

- [ ] **Step 2:** Jalankan → gagal: modul belum ada.
- [ ] **Step 3:** Implementasi. Kategori dari `instruments.category_of`, diterjemahkan ke lima nama Inggris; saham IDX =
  Stocks; ETF = Stocks. `DB Index.csv` bukan file harga dan dilewati.
- [ ] **Step 4:** `python -m pytest tests/test_tickers.py -q` lulus.
- [ ] **Step 5:** Commit `List tickers with their market from Tag DB`.

### Task 4: Pilih ticker dari label chart, dan lipat chart

**Files:** Modify `app.py` (`load_data_menu`, `load_buttons`, `CLEAR_SEARCH_JS` dihapus; `open_stock_from_calendar`,
`render_chart`, sidebar, blok utama), `modules/chart/chart.html`, `tests/test_app_ui.py`.

**Interfaces — Consumes:** Task 3. **Produces:** `load_ticker(row: dict, market: str | None = None) -> bool` (False bila
gagal; data lama tetap); pesan bridge `LOAD:<id>|<nonce>` dan `UPLOAD|<nonce>`; `session_state["dialog"]` = `"upload"` atau
`("market", id)`.

- [ ] **Step 1: Tulis test yang gagal** (`send(at, msg)` mengisi `cg_bridge_in` lalu `run()`)

```python
def test_first_page_loads_jkse(app):
    at = app().run()
    assert (at.session_state["name"], at.session_state["market"]) == ("^JKSE", "ihsg")

@pytest.mark.parametrize("tid, market", [("BBCA", "ihsg"), ("EURUSD=X", "global"), ("CL1!", "global"), ("BTC-USD", "global")])
def test_pick_from_chart_label(app, tid, market):
    at = send(app().run(), f"LOAD:{tid}|1")
    assert (at.session_state["name"], at.session_state["market"]) == (tid, market)

@pytest.mark.parametrize("bad", ["LOAD:NOPE", "LOAD:../db/users", "LOAD:"])
def test_unknown_ticker_is_ignored(app, bad):
    at = send(app().run(), bad + "|1")
    assert not at.exception and at.session_state["name"] == "^JKSE"

def test_price_update_failure_keeps_saved_data(app, monkeypatch):
    ...  # update_price_file raises RuntimeError -> LOAD:BBCA still loads, a warning is shown

def test_calendar_click_still_opens_event_backtest(app):
    at = send(app().run(), "BBCA|1")
    assert (at.session_state["name"], at.session_state["nav_sel"]) == ("BBCA", "backtest")
```

- [ ] **Step 2:** Jalankan → gagal.
- [ ] **Step 3:** Python: `load_ticker` menggabungkan alur muat yang ada (update harga, `tag_bars`, cache, `show_loaded`,
  log "Load data"). ^JKSE dimuat sekali per sesi; bila gagal, tampil halaman kosong dengan tombol untuk memilih ticker dan
  tanpa mencoba ulang terus. Pesan hasil update menjadi `st.toast`. Load Data dan ringkasan data hilang dari sidebar.
- [ ] **Step 4:** Chart: `#legend .t` menjadi tombol (`aria-expanded`) yang membuka panel: input pencarian (kode atau nama),
  filter All/Stocks/Index/Commodities/Forex/Crypto, maksimal 50 hasil, Enter = hasil teratas, panah atas/bawah, Esc dan klik
  luar menutup, "Upload CSV" di bawah. Daftar dikirim di payload `tickers`; nama ditampilkan lewat `textContent`/`esc()`.
- [ ] **Step 5:** Chart: tombol **Hide chart / Show chart**. Terlipat = tinggi 48 px, hanya label, harga, dan timeframe;
  tinggi `window.frameElement` diubah tanpa rerun, disimpan di `localStorage['cg.chart.fold']`. Membuka pencarian saat
  terlipat meninggikan frame sementara.
- [ ] **Step 6:** `python -m pytest -q` lulus. Di browser: ketik "gold", Enter, chart XAUUSD tampil sebagai Global; lipat,
  ganti menu, tetap terlipat; garis Top 5, sorotan backtest, dan timeframe masih bekerja; catat lama muat setelah login.
- [ ] **Step 7:** Commit `Pick the ticker from the chart label and fold the chart`.

### Task 5: Popup upload

**Files:** Modify `app.py`, `tests/test_app_ui.py`.

**Interfaces — Consumes:** `session_state["dialog"]`, `load_ticker`. **Produces:** `upload_dialog()` dan
`market_dialog(row)` (`st.dialog`); `load_upload(name: str, content: bytes, market: str | None) -> str` mengembalikan pesan
kesalahan, atau `""` bila berhasil.

- [ ] **Step 1: Tulis test yang gagal**

```python
def test_upload_needs_a_market():
    assert load_upload("X.csv", CSV, None) == "Choose IHSG or Global first."

def test_bad_csv_keeps_the_old_chart():
    assert load_upload("X.csv", b"not,a,price\n1,2,3", "global").startswith("Couldn't read X.csv")
    # session name unchanged

def test_upload_loads_with_the_chosen_market():
    assert load_upload("MY.csv", CSV, "global") == ""     # name "MY", market "global", uploaded True
```

- [ ] **Step 2:** Jalankan → gagal.
- [ ] **Step 3:** Implementasi. Pasar: dua pilihan tanpa bawaan, dengan keterangan "BEI holidays are skipped." /
  "No BEI holidays. Trading days follow the data.". File tidak disimpan ke `data/`; label chart bertanda "uploaded" dan
  hilang setelah ticker lain dimuat.
- [ ] **Step 4:** `python -m pytest -q` lulus; di browser unggah satu CSV sebagai IHSG dan satu sebagai Global.
- [ ] **Step 5:** Perbarui `README.md` (bagian Chart viewer). Commit `Upload price files in their own dialog`.

### Task 6: Pemeriksaan akhir tahap 1

- [ ] `python -m pytest -q` lulus.
- [ ] Bandingkan hasil dengan versi sebelum tahap 1 untuk ^JKSE, BBCA, dan XAUUSD pada data yang sama: jumlah event lolos
  dan Top 5 tanggal harus **sama persis**.
- [ ] Browser 1440×900, 1920×1080, 375×812 sebagai Administrator dan User: setiap menu dibuka, tidak ada error di console.
- [ ] Review menyeluruh branch, lalu tunjukkan hasilnya ke pemilik sebelum digabung.
