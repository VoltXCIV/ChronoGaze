// ChronoGaze patch: Indonesian text for the Astronomy page (the page file itself stays English).
// Exact phrases come from WORDS, text with numbers from RULES, and English dates such as
// "Thu, 17 Dec 2026" become "Kam, 17 Des 2026". Astrology terms (planets, signs, aspects,
// house systems) stay in English, as in the Calendar. Text is translated as the page draws it.
//
// Headings h1 stay as they are (product names). The Aspect Seeker's swing column reads the
// result dates in either language (app.py SEEKER_SWING_JS).
(function () {
  const WORDS = {
    // input panel
    'Location': 'Lokasi', 'Latitude (°)': 'Lintang (°)', 'Longitude (°)': 'Bujur (°)',
    'UTC offset': 'Selisih UTC', 'Local date & time': 'Tanggal & jam lokal', 'Now': 'Sekarang',
    'Live mode': 'Mode live', 'My location': 'Lokasi saya', 'Custom coordinates': 'Koordinat manual',
    'Custom coordinates…': 'Koordinat manual…', 'live': 'live',
    // natal chart, aspects
    'Minor aspects': 'Aspek minor', 'Aspects': 'Aspek', 'Aspect': 'Aspek', 'Exact angle': 'Sudut eksak',
    'Separation': 'Jarak sudut', 'Motion': 'Gerak', 'applying': 'mendekat', 'separating': 'menjauh',
    'Point A': 'Planet A', 'Point B': 'Planet B', 'Any major aspect': 'Semua aspek mayor',
    // moon
    'Upcoming moon phases': 'Fase bulan berikutnya', 'New Moon': 'Bulan Baru', 'First quarter': 'Kuartal Pertama',
    'Full Moon': 'Bulan Purnama', 'Last quarter': 'Kuartal Akhir', 'Next perigee': 'Perigee berikutnya',
    'Next apogee': 'Apogee berikutnya', 'Next ascending node': 'Node naik berikutnya',
    'Next descending node': 'Node turun berikutnya', 'Angular diameter': 'Diameter sudut',
    'Libration (lon, lat)': 'Librasi (bujur, lintang)',
    // events
    'Upcoming events': 'Event mendatang',
    'Eclipses, lunar perigee/apogee, greatest elongations of Mercury & Venus, and oppositions of the outer planets over the next 18 months.':
      'Gerhana, perigee/apogee bulan, elongasi terbesar Mercury & Venus, dan oposisi planet luar dalam 18 bulan ke depan.',
    'Time': 'Jam', 'Event': 'Event', 'Details': 'Detail', 'From your location': 'Dari lokasi Anda',
    'For a global solar eclipse, “greatest eclipse” is the point on Earth where the eclipse is largest. For lunar eclipses, the “From your location” column says whether the Moon is above the horizon at maximum. The highlighted row is the next solar eclipse actually visible from your location, which may be more than 18 months away.':
      'Untuk gerhana matahari global, “puncak gerhana” adalah titik di Bumi tempat gerhana paling besar. Untuk gerhana bulan, kolom “Dari lokasi Anda” menunjukkan apakah Bulan di atas horizon saat puncak. Baris yang disorot adalah gerhana matahari berikutnya yang benar-benar terlihat dari lokasi Anda, bisa lebih dari 18 bulan lagi.',
    'Moon at perigee': 'Bulan di perigee', 'Moon at apogee': 'Bulan di apogee',
    'Solar eclipse visible from your location': 'Gerhana matahari terlihat dari lokasi Anda',
    'see the highlighted row': 'lihat baris yang disorot', 'below horizon': 'di bawah horizon',
    'partial only, in polar regions': 'hanya sebagian, di daerah kutub',
    // seeker
    'Search': 'Cari', 'Start date': 'Tanggal mulai', 'End date': 'Tanggal akhir', 'until': 'sampai', 'Days': 'Hari',
    'Find every date in a range on which one point makes a chosen aspect to another. The search solves for the exact moment the aspect is perfect, then reports how long it stays within your orb.':
      'Cari semua tanggal dalam rentang saat satu planet membentuk aspek tertentu dengan planet lain. Pencarian mencari momen aspek tepat eksak, lalu melaporkan berapa lama aspek itu tetap di dalam orb.',
    'Aspects between two moving points are geocentric, so they happen at the same instant everywhere on Earth — no location needed. Times are shown in the time zone selected on the Calculator page.':
      'Aspek antar dua planet bersifat geosentris, jadi terjadi di saat yang sama di seluruh Bumi; lokasi tidak diperlukan. Jam ditampilkan dalam zona waktu yang dipilih di halaman Calculator.',
    'Pick both a start and an end date.': 'Isi tanggal mulai dan tanggal akhir.',
    'Point A and point B must be different.': 'Planet A dan Planet B harus berbeda.',
    'The end date must come after the start date.': 'Tanggal akhir harus setelah tanggal mulai.',
    // status
    'The calculation library failed to load. Check your internet connection and reload the page.':
      'Library perhitungan gagal dimuat. Periksa koneksi internet lalu muat ulang halaman.',
    'This browser does not support geolocation. Enter the latitude and longitude manually.':
      'Browser ini tidak mendukung lokasi. Isi lintang dan bujur secara manual.',
    'Location permission denied or unavailable. Pick a city or enter coordinates manually.':
      'Izin lokasi ditolak atau tidak tersedia. Pilih kota atau isi koordinat secara manual.',
  };
  const DAY = { Mon: 'Sen', Tue: 'Sel', Wed: 'Rab', Thu: 'Kam', Fri: 'Jum', Sat: 'Sab', Sun: 'Min' };
  const MON = { May: 'Mei', Aug: 'Agu', Oct: 'Okt', Dec: 'Des' };   // the rest are the same
  const KIND = { partial: 'sebagian', annular: 'cincin', total: 'total', penumbral: 'penumbra' };
  const RULES = [
    [/\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun), (\d{1,2} )/g, (_, d, n) => `${DAY[d]}, ${n}`],
    [/\b(\d{1,2}) (May|Aug|Oct|Dec)\b/g, (_, n, m) => `${n} ${MON[m]}`],
    [/^Date \((.+)\)$/, 'Tanggal ($1)'],
    [/computed in (\d+) ms/, 'dihitung dalam $1 ms'],
    [/^orbs: major aspects (.+?) \((.+?) when the Sun or Moon is involved, (.+?) for Asc\/MC\/node\/PoF\); minor aspects (.+)$/,
      'orb: aspek mayor $1 ($2 bila melibatkan Sun atau Moon, $3 untuk Asc/MC/node/PoF); aspek minor $4'],
    [/^orbs: (.+?) \((.+?) when the Sun or Moon is involved, (.+?) for Asc\/MC\/node\/PoF\)$/,
      'orb: $1 ($2 bila melibatkan Sun atau Moon, $3 untuk Asc/MC/node/PoF)'],
    [/^Within (.+) from$/, 'Dalam orb $1 sejak'],
    [/^exact hits? found in (\d+) ms(.*)$/, 'aspek eksak ditemukan dalam $1 ms$2'],
    [/stopped at the (\d+)-result limit/, 'berhenti di batas $1 hasil'],
    [/^Search failed: (.*)$/, 'Pencarian gagal: $1'],
    [/^Calculation failed: (.*?)\. Check the latitude .*$/,
      'Perhitungan gagal: $1. Periksa lintang (−90…90), bujur (−180…180) dan tanggal.'],
    [/^That range needs about (\S+) samples for this pair, beyond the (\S+) limit\. .*$/,
      'Rentang ini butuh sekitar $1 sampel untuk pasangan ini, melebihi batas $2. Perpendek rentang atau pilih planet yang lebih lambat.'],
    [/^No such aspect occurs between (\d+) and (\d+)\.$/, 'Aspek ini tidak terjadi antara $1 dan $2.'],
    [/^Scan step (\S+) h, refined to better than one second by bisection\. “Days in orb” is the full span during which the separation stays within (\S+) of exact; “> range” means it never left that orb inside the searched span\. A square, trine, sextile and the minor aspects each occur twice per cycle — once with (.+) ahead of (.+) and once behind — and both are listed\.$/,
      'Langkah scan $1 jam, diperhalus sampai kurang dari satu detik dengan bisection. “Hari” adalah lama jarak sudut tetap dalam $2 dari eksak; “> range” berarti aspek tidak pernah keluar dari orb di dalam rentang pencarian. Square, trine, sextile dan aspek minor terjadi dua kali per siklus (sekali $3 di depan $4 dan sekali di belakang); keduanya ditampilkan.'],
    [/^Lunar eclipse \((\w+)\)$/, (_, k) => `Gerhana bulan (${KIND[k] || k})`],
    [/^Solar eclipse \((\w+)\)$/, (_, k) => `Gerhana matahari (${KIND[k] || k})`],
    [/^(partial|annular|total|penumbral) · /, (_, k) => `${KIND[k]} · `],
    [/^(penumbral|partial) phase (\d+) min$/, (_, k, n) => `fase ${k === 'partial' ? 'sebagian' : 'penumbra'} ${n} menit`],
    [/^totality (\d+) min$/, 'total $1 menit'],
    [/^greatest at (.+)$/, 'puncak di $1'],
    [/^(\w+) at greatest elongation \((morning|evening)\)$/,
      (_, p, w) => `${p} di elongasi terbesar (${w === 'morning' ? 'pagi' : 'sore'})`],
    [/^(\S+) from the Sun$/, '$1 dari Sun'],
    [/^(\w+) at opposition$/, '$1 beroposisi'],
    [/^brightest, visible all night(.*)$/, 'paling terang, terlihat sepanjang malam$1'],
    [/(\d+)% obscured/, '$1% tertutup'],
    [/^partial phase only · Sun (\S+) above horizon$/, 'hanya fase sebagian · Sun $1 di atas horizon'],
    [/^maximum at altitude (\S+)$/, 'puncak di ketinggian $1'],
    [/^visible · (.+)$/, 'terlihat · $1'],
  ];
  const SKIP = 'script,style,h1';

  function translate(text) {
    const core = text.trim();
    if (!core || !/[A-Za-z]/.test(core)) return text;
    let out = Object.prototype.hasOwnProperty.call(WORDS, core) ? WORDS[core] : core;
    for (const [re, rep] of RULES) out = out.replace(re, rep);
    return out === core ? text : text.replace(core, out);
  }
  function walk(root) {
    if (root.nodeType === 3) {
      const el = root.parentElement;
      if (el && !el.closest(SKIP)) {
        const t = translate(root.nodeValue);
        if (t !== root.nodeValue) root.nodeValue = t;
      }
      return;
    }
    if (root.nodeType !== 1 || root.matches(SKIP)) return;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = [];
    for (let n = w.nextNode(); n; n = w.nextNode()) nodes.push(n);
    nodes.forEach(walk);
  }
  walk(document.body);
  new MutationObserver(list => list.forEach(m => m.addedNodes.forEach(walk)))
    .observe(document.body, { childList: true, subtree: true });
})();
