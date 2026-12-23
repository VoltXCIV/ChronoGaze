# Opsi B: ruang kerja tiga bagian

Menggantikan bagian **Tahap** 2 dan 3 di `2026-12-23-ui-redesign-design.md`. Warna J, nama menu, pemilihan ticker,
dan upload dari tahap 1 tetap berlaku.

**Tujuan.** Chart, tabel, dan rincian terlihat bersamaan di semua halaman, tanpa scroll halaman di laptop.

**Acuan tampilan.** `docs/mockups/chronogaze-b.html`. Letak, urutan, isi, dan teks Inggris mengikuti mockup. Bila mockup
berbeda dari aplikasi soal **isi informasi**, aplikasi yang benar.

**Bukan tujuan.** Rumus, skor, hasil backtest, format angka dan tanggal, kunci menu, dan hak akses tidak berubah.

## Diputuskan pemilik

- Opsi B. Opsi A dan C tidak dipakai.
- Tiga bagian: chart, panel di bawah chart, panel di kanan. Chart tampil di semua halaman selain admin, Gann, dan BaZi.
- Semua indikator chart tetap ada, dengan letak dan tampilan yang lebih baik.
- Tidak ada informasi yang hilang, terutama di backtest (rincian setiap sampel).
- Indikator **Event Backtest** juga memakai garis vertikal di chart, seperti Top 5 Time Geometry.

## Kerangka

- Baris atas: ChronoGaze, grup menu (Time Geometry, Astronomy, More, Administrator), nama akun dan Log out. Baris kedua:
  halaman dari grup itu. Sidebar dihapus. Menu yang tidak boleh dibuka oleh role tidak tampil, seperti sekarang.
- Panel kanan 392 px. Panel bawah mengisi sisa tinggi. Tiap panel punya scroll sendiri; halaman tidak.
- Garis di bawah chart bisa digeser untuk mengatur tinggi chart; tingginya diingat di browser itu.
- Baris bawah: tanggal data terakhir, jadwal update berikutnya, aturan hari bursa, versi.
- Di bawah lebar 1.000 px semuanya satu kolom dengan urutan chart, panel bawah, panel kanan, dan halaman boleh di-scroll.

## Chart

- Baris judul: ticker (klik untuk mencari), nama, pasar, tanda "uploaded", harga dan perubahan, timeframe, **Price data**
  (tabel harga yang sekarang bernama "Lihat data tabel", tampil di panel bawah), Hide chart.
- Baris indikator: Sun in sign, Moon phase, Swing, Denoised + jumlah candle, Mother candle, Next events + batas %,
  Backtest samples, Top 5 dates, Volume. Pilihan yang tersimpan di browser tetap berlaku.
- Kaki chart: jalur Sun, Moon, dan Events, sehingga tidak menimpa candle.
- **Next events** (dulu Event Backtest): garis vertikal ungu `#C79BFF` putus-putus di setiap tanggal yang lolos batas %,
  dengan label `◆ 27/12 64%`, simbol event dan rinciannya saat disentuh. Beberapa event di satu candle berbagi satu garis.
  Label tidak saling menimpa dan tidak menimpa label Top 5; event dengan % tertinggi diberi label lebih dulu.
- **Top 5**: kelima tanggal digambar (sekarang dua): #1 emas utuh, lainnya teal putus-putus.
- Bila sampel berada di luar layar, tombol "Last sample" membawa chart ke sana. "Back to latest" kembali ke hari ini.

## Halaman

| Halaman | Panel bawah | Panel kanan |
|---|---|---|
| Vibrational Dates | Tab: Why this date, All candidate dates, Swings and intervals, Score settings | Top 5 |
| Weight Backtest | Bobot per rasio, definisi | Form, hasil, Apply, data yang diuji, cara kerja |
| Calendar | Bulan | Hari terpilih: Aspects ★, Signs and tickers |
| Aspect Seeker, Retrograde | Tabel | Form, berikutnya, ringkasan |
| Event Backtest | 9 keluarga event, atau semua kolom sampel | Tab: Samples, Next dates, Test settings |
| Combo Backtest | Sampel, perbandingan, berikutnya; atau kandidat | Pick events / Find for me, kesimpulan, 5 metrik, form |
| Universe Backtest | Tabel per Tag atau per event | Pilihan, metrik, info run |
| Sky Calculator | Aspects, Coming events | Lokasi, fase bulan, sektor |
| Admin | Tabel | Filter, ringkasan, form (tanpa chart) |

Yang tidak ada di mockup karena mockup hanya berisi ^JKSE harian, tetapi wajib tetap ada: perubahan dalam pips untuk pasar
Global, zona waktu dan jendela per candle untuk data intraday, catatan sumber intraday, peringatan timeframe, tampilan
terbatas untuk role User, dan catatan data tanpa volume.

## Logo dan langit berbintang

- **Diputuskan pemilik:** latar tetap palet J, dan selalu logo asli, bukan gambar ulang. Hanya biru logo yang disesuaikan ke
  J; emas, perunggu, dan perak tidak berubah.
- `assets/logo-original.jpg`: file dari pemilik. `assets/logo.webp`: gambar utuh dengan biru menjadi J (`#181A28` di tepi,
  menuju `#262940` di tengah), disimpan untuk pemakaian lain. `assets/logo-dial.webp` (login, Soon) dan
  `assets/logo-small.webp` (menu): jam dan teleskop dipotong dari gambar asli tanpa langitnya. `assets/logo-icon.png`: ikon tab.
- Menu: logo 74 px di kiri, setinggi kedua baris menu (62 px di HP), karena detailnya hilang di bawah kira-kira 60 px.
- Login (dipilih pemilik): logo di tengah, nama di bawahnya, lalu form; lingkaran orbit dan rasi di sekelilingnya. Hanya
  Username, Password, dan Log in yang tampil.
- Langit: titik bintang dan rasi dengan bentuk aslinya (Biduk, Cassiopeia, Orion, Scorpius, Leo) sebagai SVG, di samping logo
  pada login serta halaman Gann dan BaZi; tipis di ujung kanan menu pada layar lebar.
- **Tidak** di belakang chart, tabel, atau form: titik dan garisnya bisa terbaca sebagai tanda swing atau garis tanggal.

## Cara membuatnya

1. *Grid CSS di atas container Streamlit* (dipilih): tiga container ditempatkan oleh satu grid. Sudah dibuktikan di
   Streamlit 1.67: klik baris dan ganti halaman tidak memuat ulang chart. Halaman HTML memakai satu iframe selebar
   ruang kerja dengan bagian kiri atas kosong untuk chart, sehingga logikanya tidak perlu dipecah.
2. `st.columns` biasa: lebih sederhana, tetapi panel tidak bisa punya scroll sendiri yang pas dengan layar.
3. Aplikasi web baru di luar Streamlit: paling bebas, tetapi semua fitur harus ditulis ulang.

Risiko: grid bergantung pada struktur HTML Streamlit. Versinya dikunci di `requirements.txt`, dan satu test memeriksa
container yang dipakai.

## Diserahkan ke pembuat

Pembagian file, nama fungsi, dan cara menggambar garis, selama semua test lulus dan isi halaman cocok dengan daftar cek.
