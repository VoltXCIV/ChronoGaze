# Tampilan baru ChronoGaze

**Tujuan.** Tanggal swing berikutnya terlihat langsung setelah login, semua halaman terasa satu aplikasi, dan ganti
ticker semudah di web chart lain. Dipakai terutama di laptop; di HP tetap nyaman.

**Bukan tujuan.** Rumus, skor, hasil backtest, format angka (5.216,51) dan tanggal (23/12/26) tidak berubah.
Tidak ada fitur analisis baru.

**Diputuskan pemilik.** Tetap di Streamlit, dirapikan bertahap. Warna J. Semua teks Inggris. "Vibrational Dates".
Chart bisa dilipat dan tidak tampil di halaman admin. Gann dan BaZi tetap di menu dengan label "Soon".

**Pendekatan.**
1. *Tetap di Streamlit, bertahap* (dipilih): semua fitur tetap jalan, hasil terlihat di setiap tahap.
2. Ganti warna saja: cepat, tetapi tanggal swing tetap terkubur dan scroll ganda tetap ada.
3. Bangun ulang tampilan dari nol: paling bebas, paling lama dan berisiko.

## Warna (Sanzo Wada, kombinasi no. 286)

| Peran | Warna |
|---|---|
| Latar halaman | `#181A28` (Violet Blue `#40456A` digelapkan) |
| Kartu, sidebar, latar chart | `#262940` (Violet Blue digelapkan) |
| Garis | `#4F5476` |
| Aksen utama: tanggal terkuat, menu aktif, tombol utama | Orange Yellow `#FCB315` |
| Aksen kedua: tanggal terdekat, tautan | `#61BCC1` (Peacock Blue `#00939B` diterangkan) |
| Highlight kecil, tidak untuk teks | Burnt Sienna `#AE5224` |
| Naik / turun | `#6CC08E` / `#F07A88`, hanya untuk arah harga dan perubahan |

Selalu gelap; mode terang dihapus. Satu set token warna dipakai oleh tema Streamlit, chart, Time Geometry, dan
Astronomy. Satu font (IBM Plex Sans, angka IBM Plex Mono). Kontras teks minimal 4,5.

## Nama menu

- Time Geometry: **Vibrational Dates** (dulu Calculator), **Weight Backtest** (Backtest)
- Astronomy: Calendar, Aspect Seeker, Retrograde, **Event Backtest** (Backtest), **Combo Backtest** (Backtest
  Kombinasi), Universe Backtest, **Sky Calculator** (Calculator)
- Gann · Soon, BaZi · Soon
- Administrator: User Log, **Accounts**, Database

Kunci internal menu dan hak akses per role tidak berubah. Log lama tetap memakai nama lama.

## Memilih dan meng-upload data

- **Label ticker di kiri atas chart** menjadi tombol. Klik membuka pencarian (kode atau nama) dengan filter All, Stocks,
  Index, Commodities, Forex, Crypto. Enter memuat hasil teratas, Esc menutup.
- **Pasar dikenali otomatis** untuk ticker yang tercatat: simbol TradingView di Tag DB berawalan `IDX:` = IHSG (termasuk
  ^JKSE), sisanya = Global. Saat ini semua 953 file harga tercatat (917 di IDX Tag, 36 di Other Tag).
- File di `data/` yang belum tercatat: IHSG bila namanya kode emiten di sheet IDX Tag; selain itu pasar ditanyakan lewat
  popup yang sama dengan upload. Pasar tidak pernah ditebak diam-diam.
- **Upload CSV** terpisah, dibuka dari bagian bawah daftar pencarian: pilih file, lalu wajib pilih **IHSG** atau **Global**
  sebelum tombol Load file bekerja. Hasil upload hanya untuk sesi itu, seperti sekarang, dan bertanda "uploaded".
- Harga selalu diperbarui saat ticker dimuat (centang yang sekarang dihapus). Bila gagal, data tersimpan tetap dipakai
  dan pesannya tampil sebentar.
- Setelah login, ^JKSE langsung dimuat. Bagian Load Data di sidebar dihapus.
- Bila chart dilipat, label ticker, harga, dan timeframe tetap terlihat; klik label tetap membuka pencarian.

## Tahap

Setiap tahap selesai dengan semua test lulus dan dicoba di browser (laptop, HP).

Tahap 1 selesai. Tahap 2 dan 3 diganti oleh opsi B: `2026-12-23-workspace-b-design.md`. Tahap 4 tetap berlaku.

1. **Warna, navigasi, ticker.** Tema J di semua halaman, nama menu baru, label Soon, chart lipat dan tidak tampil di
   halaman admin, pencarian ticker, popup upload, sidebar HP menutup setelah memilih menu, tombol Deploy disembunyikan.
2. **Vibrational Dates.** Urutan: tanggal terkuat dan terdekat, Top 5, pengaturan skor (terlipat), swing yang dipakai
   (terlipat), proyeksi lengkap (terlipat). Tidak ada scroll di dalam scroll; Calendar ikut dirapikan. Judul ganda
   dan keterangan teknis (`db/backtest.sqlite`) dihapus.
3. **Bahasa Inggris** di semua teks, pesan, dan tooltip. Nama tag/sektor dari Tag DB tidak diterjemahkan. "Swing" di chart
   dan backtest tetap "Swing"; hanya nama halamannya yang menjadi Vibrational Dates.
4. **Login bertahan saat refresh** (desain keamanannya ditulis tersendiri sebelum dikerjakan) dan penyempurnaan chart
   di HP: legenda tidak menimpa candle, tombol minimal 24 px, ikon indikator bernama.

## Batasan

- `app.py` sedang diubah juga oleh sesi lain. Tahap 1 dimulai setelah perubahan itu di-commit, di branch tersendiri.
- Branch `redesign/phase1-theme-motion` di GitHub (10 Desember) berisi redesign terdahulu yang belum digabung: berbahasa
  Indonesia, chart di halaman sendiri, dan belum punya intraday serta Combo Backtest. Tidak dipakai sebagai dasar. Susunan
  Calculator dan Calendar-nya dijadikan bahan untuk tahap 2.
- Klik emiten di Calendar, garis Top 5 di chart, sorotan backtest, dan tombol timeframe harus tetap bekerja.
- Push ke `main` memicu deploy ke VPS; tidak ada push tanpa permintaan pemilik.
