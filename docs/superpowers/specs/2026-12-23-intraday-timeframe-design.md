# Timeframe intraday dari TradingView

**Tujuan.** Tombol timeframe di chart (1M 5M 15M 1H 4H D W 1MO) menentukan data untuk chart, backtest, dan
Calculator sekaligus. Dipakai terutama untuk Time Geometry; backtest astro tetap paling bermakna di Daily.

**Disetujui.** Database tetap harian. Futures tanpa intraday memakai harga spot/CFD dengan label. Bar intraday
disimpan terpisah dan menumpuk. Satu halaman Backtest untuk semua timeframe, dengan peringatan selain Daily.
Universe Backtest tetap harian.

**Pendekatan.**
1. *Satu data aktif* (dipilih): `base_df` = file yang di-load, `df` = data timeframe terpilih; semua halaman
   membaca `df`. Sederhana, dan chart/backtest tidak bisa berbeda timeframe.
2. Setiap halaman menghitung timeframe sendiri: mudah tidak sinkron.
3. Menyimpan intraday semua ticker: berat, dan riwayat TradingView tetap pendek.

**Aturan.**
- Jam bar intraday = WIB (jam event astro). Bar yang masih berjalan ditampilkan tetapi tidak disimpan.
- Bar baru menggantikan bar tersimpan pada jam yang sama; harga beda >2% (split) membuang simpanan lama.
- Gagal menarik data: simpanan dipakai bila ada; bila tidak, chart tetap di timeframe sebelumnya.
- Jendela backtest = ± candle timeframe itu. Sampel di bawah minimum: "terlalu pendek untuk disimpulkan".
