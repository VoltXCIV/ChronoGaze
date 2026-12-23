# Ruang kerja opsi B — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Semua halaman memakai tiga bagian opsi B (chart, panel bawah, panel kanan), dan Event Backtest punya garis vertikal di chart.

**Architecture:** `shared/workspace.py` memegang CSS grid dan container-nya; `app.py` mengisi container itu per halaman.
Halaman Streamlit menulis ke container `under` dan `side`. Halaman HTML memakai satu iframe (`tool`) selebar ruang kerja
yang mengosongkan kiri atas untuk chart. Tinggi chart adalah satu variabel CSS `--ch`, ditulis oleh chart.

**Tech Stack:** Python 3.13, Streamlit 1.67.0 (terkunci), Lightweight Charts 4.2, pytest, `AppTest`.

**Spec:** `docs/superpowers/specs/2026-12-23-workspace-b-design.md`. **Tampilan:** `docs/mockups/chronogaze-b.html`.

## Global Constraints

- Rumus, skor, hasil backtest, format angka `5.216,51`, format tanggal `23/12/26`, kunci menu (`tg`, `backtest`, ...), dan
  hak akses per role tidak berubah.
- Tidak ada informasi yang hilang. Yang hanya muncul di kondisi tertentu juga tetap ada: pips (Global), zona waktu dan
  jendela per candle (intraday), sumber intraday, peringatan timeframe, tampilan role User.
- Semua teks yang tampil berbahasa Inggris, dengan istilah dari mockup. Nilai yang **tersimpan** di database (misalnya
  aksi di User Log) tidak diubah; hanya tampilannya yang diterjemahkan.
- Warna hanya dari `TOKENS`; tambahan satu token `event` = `#C79BFF`. Kontras teks minimal 4,5.
- Panel kanan 392 px; satu kolom di bawah 1.000 px. Laptop acuan 1440×860, HP acuan 375×812.
- Dikerjakan di branch `ui-redesign`. Tidak ada push. Pengujian di browser memakai salinan terpisah dan akun uji.

## Review Focus

1. Ganti halaman, klik baris, atau ganti tab tidak boleh memuat ulang chart atau menghilangkan zoom (Task 1, 4).
2. Banyak event di tanggal berdekatan, atau di tanggal yang sama dengan Top 5: label tidak saling menimpa (Task 3).
3. Chart disembunyikan atau sangat pendek: pencarian ticker tetap bisa dipakai penuh (Task 2).
4. Data yang terlalu pendek, tanpa volume, atau tanpa hasil backtest: panel berisi penjelasan, bukan kosong (Task 4, 6).
5. Role User: tidak ada aspek planet di tabel, kandidat, garis, maupun rincian (Task 4, 5).

---

### Task 1: Kerangka tiga bagian dan menu atas

**Files:** Create `shared/workspace.py`, `shared/sky.py`, `tests/test_workspace.py`, `tests/ui_inventory.py`, `tests/ui_inventory.json`.
Modify `app.py` (nav, bagian utama), `shared/theme.py`, `tests/test_app_ui.py`.

**Interfaces — Produces:** di `shared/workspace.py`: `WORK_CSS: str`; `work()`, `under()`, `side()`, `tool()` yang
mengembalikan `st.container` dengan key `cg_work`, `cg_under`, `cg_side`, `cg_tool`. Di `app.py`: `top_nav() -> tuple[str,
str, str]` pengganti `nav_tree()`; `status_line() -> None`. Test: `go(at, view)` membuka grup lalu halaman.

- [ ] **Step 1:** Sebelum mengubah apa pun, buat `tests/ui_inventory.py`: untuk setiap halaman dan role, catat metrik (nama,
  nilai), kolom dan jumlah baris setiap tabel (termasuk tabel HTML), dan field form. Simpan hasil dari kode **sekarang** untuk
  `^JKSE` dan `EURUSD=X` ke `ui_inventory.json`. Berkas ini menjadi acuan "tidak ada yang hilang" di setiap task.
- [ ] **Step 2: Test yang gagal**

```python
def test_groups_and_pages(app):
    at = app().run()
    assert groups(at) == ["Time Geometry", "Astronomy", "More", "Administrator"]
    assert pages(at) == ["Vibrational Dates", "Weight Backtest"]
    go(at, "backtest"); assert "Event Backtest" in pages(at)

def test_user_role_menu(app):
    at = app(auth.ROLE_USER).run()
    assert "Administrator" not in groups(at)
    go(at, "seeker"); assert "Calendar" not in pages(at)

def test_chart_is_the_same_frame_on_every_page(app):
    at = app().run(); first = chart_srcdoc(at)
    for view in ("tg_backtest", "calendar", "seeker", "retrograde", "backtest", "combo", "universe", "calculator"):
        go(at, view); assert not at.exception; assert chart_srcdoc(at) == first, view
```

- [ ] **Step 3:** `python -m pytest tests/test_app_ui.py tests/test_workspace.py -q` → gagal pada test baru.
- [ ] **Step 4:** Tulis `WORK_CSS`. Aturan yang sudah terbukti di Streamlit 1.67, jangan diganti dengan `st.columns`:

```css
.st-key-cg_work { display:grid !important; gap:0; grid-template-columns:minmax(0,1fr) 392px;
  grid-template-rows:var(--ch,340px) minmax(0,1fr); }
/* wrappers between the grid and its parts disappear, also the two that a fragment adds */
.st-key-cg_work :is([data-testid="stLayoutWrapper"],[data-testid="stVerticalBlock"]):has(:is(.st-key-cg_chart,.st-key-cg_under,.st-key-cg_side,.st-key-cg_tool)) { display:contents !important; }
.st-key-cg_chart { grid-area:1/1; z-index:1; }  .st-key-cg_under { grid-area:2/1; overflow:auto; min-height:0; }
.st-key-cg_side { grid-area:1/2/3/3; overflow:auto; min-height:0; }  .st-key-cg_tool { grid-area:1/1/3/3; }
.st-key-cg_tool iframe { height:100% !important; }
```

  `--ch` ada di `:root`, bukan di container, karena Streamlit menulis ulang container saat rerun.
- [ ] **Step 5:** `top_nav()`: grup `navg_<n>`, halaman `navc_<view>`; klik grup membuka halaman yang terakhir dibuka di grup
  itu. Sidebar dan `CLOSE_SIDEBAR_JS` dihapus. Jembatan `cg_bridge` dan iframe tanpa tampilan masuk `st.container(key=
  "cg_hidden")` di luar grid. Halaman yang belum dipindah tampil utuh di `under`, sehingga aplikasi tetap lengkap.
- [ ] **Step 5b:** Pasang logo dan langit menurut spec: `shared/sky.py` dengan `sky_svg(width: int, height: int, place:
  list[tuple[str, float, float, float]], seed: int) -> str` (koordinat rasi dan cara menggambarnya dari mockup), dipakai login
  (`shared/auth.py`), halaman Soon, dan baris menu. Logo dari `assets/logo-dial.webp` (login, Soon), `assets/logo-small.webp` (menu), dan
  `assets/logo-icon.png` (ikon tab); jangan digambar ulang. Palet J di `TOKENS` tidak berubah. Test: `test_sky_only_where_there_is_no_data` (ada di login dan Gann;
  tidak ada di dalam `cg_work`) dan test kontras yang sudah ada tetap lulus.
- [ ] **Step 6:** `python -m pytest -q` → semua lulus.
- [ ] **Step 7:** Browser 1440×860: halaman tidak bisa di-scroll; `performance.timeOrigin` iframe chart sama setelah pindah
  lima halaman.
- [ ] **Step 8:** Commit `Show every page as chart, table and side panel`.

### Task 2: Judul, baris indikator, dan kaki chart

**Files:** Modify `modules/chart/chart.html`, `app.py` (`render_chart`, `on_bridge`), `tests/test_app_ui.py`.

**Interfaces — Produces:** pesan bridge `PX` menukar `st.session_state["show_prices"]`; pindah halaman mengembalikannya ke
`False`. localStorage `cg.ch` = tinggi chart dalam px (0 = disembunyikan). Kunci `cg.ind.*` yang lama tetap dipakai.

- [ ] **Step 1: Test yang gagal:** `test_price_data_opens_under_the_chart`: setelah `send(at, "PX")` ada tabel berkolom
  `Date, Open, High, Low, Close, Volume` dengan bar terbaru di atas; setelah `go(at, "combo")` tabel itu tidak ada.
- [ ] **Step 2:** Jalankan → gagal.
- [ ] **Step 3:** Pindahkan panel `#ind` menjadi satu baris tombol di bawah judul (nama dan urutan dari mockup, `aria-pressed`,
  contoh warna di tiap tombol), termasuk isian Denoised dan batas %. Sun, Moon, dan Events menjadi jalur di kaki chart.
- [ ] **Step 4:** Pegangan 12 px di bawah chart mengubah `--ch` di dokumen induk (160 px sampai tinggi layar dikurangi 220 px),
  juga dengan tombol panah. Hide chart menyisakan baris judul. Pencarian ticker memperbesar frame selama terbuka bila
  tingginya kurang dari 420 px, lalu mengembalikannya.
- [ ] **Step 5:** `python -m pytest -q` → lulus. Browser: setiap indikator mati dan hidup, pilihan bertahan setelah reload,
  pencarian ticker saat chart disembunyikan.
- [ ] **Step 6:** Commit `Put the chart's indicators in one row and make its height adjustable`.

### Task 3: Garis vertikal Event Backtest dan kelima Top 5

**Files:** Create `modules/chart/lines.js`, `tests/test_chart_lines.py`. Modify `modules/chart/chart.html`, `app.py`
(`render_chart` menyisipkan `lines.js` di `__LINES__`), `shared/theme.py`.

**Interfaces — Produces:** `placeLabels(items, width, rows) -> [{...item, row, left}]`, dengan `items` = `{x, w, rank}`; `rank`
kecil ditempatkan lebih dulu. Label yang tidak muat di `rows` baris tidak dikembalikan; garisnya tetap digambar.

- [ ] **Step 1: Test yang gagal** (menjalankan `lines.js` dengan `node`; dilewati bila `node` tidak ada)

```python
def test_labels_never_overlap():      # 40 items, 3 px apart, 90 px wide, 3 rows
    out = place([{"x": 100 + 3 * i, "w": 90, "rank": i} for i in range(40)], 900, 3)
    for a, b in combinations(out, 2):
        assert a["row"] != b["row"] or abs(a["left"] - b["left"]) >= 90
    assert out[0]["rank"] == 0        # the strongest one always has its label

def test_labels_stay_inside_the_chart():
    assert [o["left"] for o in place([{"x": 2, "w": 90, "rank": 0}, {"x": 899, "w": 90, "rank": 1}], 900, 3)] == [0, 810]
```

- [ ] **Step 2:** `python -m pytest tests/test_chart_lines.py -q` → gagal: `lines.js` tidak ada.
- [ ] **Step 3:** Gambar garis di overlay `#tgl` yang sudah ada, dari `btByTime` (sudah mengikuti batas %): satu garis per candle,
  warna token `event`, putus-putus, hanya saat `btOn`. Label `◆ 27/12 64%` memakai % tertinggi di candle itu. `loadTop5()`
  menggambar kelima tanggal dari `cg.tg.top5`. Urutan `rank`: Top 5 (#1 sampai #5), lalu event dari % tertinggi.
- [ ] **Step 4:** Menyentuh garis event menampilkan keterangan yang sama dengan menyentuh ◆. Bila event berikutnya di luar
  layar, jalur Events menampilkan `Next: dd/mm/yy NN% ›` yang membawa chart ke sana.
- [ ] **Step 5:** `python -m pytest -q` → lulus. Browser: batas 70%, 60%, dan 0%; tombol indikator mematikan garis dan label.
- [ ] **Step 6:** Commit `Draw a line on the chart for every coming backtest event`.

### Task 4: Event Backtest

**Files:** Modify `app.py` (`render_backtest`, `show_next_events`, `event_table`, `show_backtest_report`, `show_*_section`,
`show_occurrences`), `tests/test_app_ui.py`.

**Interfaces — Produces:** `pick_table(view: pd.DataFrame, key: str, columns: dict) -> int | None`: tabel yang barisnya bisa
dipilih, baris pertama terpilih sejak awal. Dipakai juga di Task 5 dan 6.

- [ ] **Step 1: Test yang gagal:** `test_event_page_keeps_everything` membandingkan halaman dengan `ui_inventory.json` (metrik,
  kolom, dan jumlah baris yang sama, lewat peta nama Indonesia → Inggris di test itu) untuk Admin, User, `^JKSE`, dan
  `EURUSD=X` (pips); `test_event_page_without_result` memeriksa penjelasan bila data terlalu pendek.
- [ ] **Step 2:** Jalankan → gagal.
- [ ] **Step 3:** Satu fragment mengisi `under` dan `side`. Bawah: 9 keluarga event, metrik, tabel, CSV. Kanan: tab `Samples`,
  `Next dates`, `Test settings`. `All columns` memindahkan sampel lengkap (8 kolom) ke `under`. Tombol jalankan memakai
  `st.rerun(scope="app")`. Memilih baris tetap memanggil `send_chart_focus`.
- [ ] **Step 4:** `python -m pytest -q` → lulus. Browser: pilih event, pilih sampel, chart bergeser tanpa dimuat ulang.
- [ ] **Step 5:** Commit `Lay out Event Backtest in the workspace`.

### Task 5: Combo Backtest dan Universe Backtest

**Files:** Modify `app.py` (`render_combo`, `render_combo_search`, `show_combo_report`, `combo_next`, `show_universe`,
`universe_tag_report`, `universe_event_report`), `tests/test_app_ui.py`.

- [ ] **Step 1: Test yang gagal:** `test_combo_page_keeps_everything`, `test_combo_candidate_opens_its_report`,
  `test_universe_page_keeps_everything` dengan acuan yang sama; role User tidak melihat aspek di pilihan dan kandidat.
- [ ] **Step 2:** Jalankan → gagal.
- [ ] **Step 3:** Combo kanan: `Pick events` / `Find for me`, kesimpulan, 5 metrik, form. Bawah: `Every time it happened`,
  `Compared`, `Next dates`, atau `Candidates`. Universe kanan: `By tag` / `By event`, metrik, info run; bawah: tabel.
- [ ] **Step 4:** `python -m pytest -q` → lulus. **Step 5:** Commit `Lay out Combo and Universe Backtest in the workspace`.

### Task 6: Weight Backtest

**Files:** Modify `app.py` (`render_tg_backtest`, `show_tg_backtest`, `apply_tg_weights`), `tests/test_app_ui.py`.

- [ ] **Step 1: Test yang gagal:** `test_weight_page_keeps_everything`; `test_apply_weights_still_reaches_dates`: setelah
  Apply, `st.session_state["tg_weights"]` sama dengan setting hasil, dan halaman Vibrational Dates menampilkan catatannya.
- [ ] **Step 2:** Jalankan → gagal. **Step 3:** Bawah: tabel bobot dan definisi. Kanan: form, hasil, Apply, data, cara kerja.
- [ ] **Step 4:** `python -m pytest -q` → lulus. **Step 5:** Commit `Lay out Weight Backtest in the workspace`.

### Task 7: Vibrational Dates

**Files:** Modify `modules/time_geometry/index.html`, `shared/theme.py` (`page_css`), `app.py`, `tests/test_workspace.py`.

**Interfaces — Produces:** kelas `.ws` di `body` halaman HTML: grid yang sama dengan `WORK_CSS`, dengan `.ws-under` dan
`.ws-side`. Halaman membaca `cg.ch` dari localStorage dan mengikuti event `storage`. Dipakai juga di Task 8.

- [ ] **Step 1: Test yang gagal:** setiap `id` input dan tabel yang ada sekarang masih ada di halaman, dan halaman punya
  `.ws-under` serta `.ws-side`. Skor diuji di browser: Top 5 dan semua skor `^JKSE` sama sebelum dan sesudah.
- [ ] **Step 2:** Jalankan → gagal.
- [ ] **Step 3:** Kanan: Top 5. Bawah: tab `Why this date`, `All candidate dates` (peak dan bottom), `Swings and intervals`
  (isian swing, interval, libur, weekend), `Score settings`. Keterangan Streamlit di atas halaman pindah ke dalam halaman.
  Iframe tersembunyi yang memperbarui Top 5 di halaman lain tetap ada.
- [ ] **Step 4:** `python -m pytest -q` → lulus. **Step 5:** Commit `Lay out Vibrational Dates in the workspace`.

### Task 8: Calendar, Aspect Seeker, Retrograde, Sky Calculator

**Files:** Modify `modules/astronomy/patch_*.js`, `app.py` (`ASTRO_VIEWS`, `astronomy_view`, `SEEKER_*_JS`), `tests/test_workspace.py`.

- [ ] **Step 1: Test yang gagal:** keempat halaman memakai `.ws`; `id` yang dipakai skrip masih ada; klik emiten di Calendar
  tetap membuka Event Backtest (test yang sudah ada).
- [ ] **Step 2:** Jalankan → gagal.
- [ ] **Step 3:** Isi panel menurut tabel di spec. Memilih baris Seeker atau Retrograde menyorot waktunya di chart lewat
  `sessionStorage` `cg.focus`, bentuk yang sama dengan `send_chart_focus`; Python tidak boleh menghapusnya di halaman itu.
- [ ] **Step 4:** `python -m pytest -q` → lulus. Browser: bandingkan satu bulan Calendar dan satu pencarian Seeker dengan
  versi sebelum task ini. **Step 5:** Commit `Lay out the Astronomy pages in the workspace`.

### Task 9: Halaman admin, dialog, dan sisa teks Indonesia

**Files:** Modify `app.py`, `shared/auth.py`, `shared/astro_tested.py`; Create `tests/test_english.py`.

- [ ] **Step 1: Test yang gagal:** `test_no_indonesian_text` membuka semua halaman untuk kedua role dan memeriksa teks,
  label, kolom, dan srcdoc iframe tanpa komentar kode terhadap daftar kata: `yang, dan, dengan, untuk, dari, hari, tidak,
  belum, sudah, sampel, lolos, rincian, tanggal, bobot, kejadian, jendela, libur, unduh, simpan, hapus, akun`.
  `test_old_log_rows_are_shown_in_english`: baris lama `Buka menu` tampil `Open page`, isi database tetap.
- [ ] **Step 2:** Jalankan → gagal.
- [ ] **Step 3:** Admin: tabel di `under`, filter dan form di `side`, tanpa chart. Terjemahkan sisanya, juga pesan error dan
  loader. `_last(user, action)` tetap mencari dengan nilai tersimpan.
- [ ] **Step 4:** `python -m pytest -q` → lulus. **Step 5:** Commit `Lay out the administrator pages and finish the English text`.

### Task 10: HP dan pemeriksaan akhir

**Files:** Modify `shared/workspace.py`, `modules/chart/chart.html`, `README.md`, seperlunya.

- [ ] **Step 1:** Di bawah 1.000 px: satu kolom, chart 320 px, menu bisa digeser ke samping, target sentuh minimal 40 px.
- [ ] **Step 2:** Browser, setiap halaman di 1440×860 dan 375×812, untuk `^JKSE`, `BBCA`, `EURUSD=X`, satu timeframe 1H, satu
  upload tanpa volume, dan role User: tidak ada scroll ke samping, teks terpotong, `undefined`, `NaN`, atau error console.
- [ ] **Step 3:** Bandingkan setiap halaman dengan mockup dan `ui_inventory.json`. Yang berbeda diperbaiki atau dicatat.
- [ ] **Step 4:** `python -m pytest -q` → lulus. **Step 5:** Commit `Fit the workspace on phones`.
