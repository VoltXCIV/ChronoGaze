// ChronoGaze patch: "Calendar" page (was "Aspect Calendar").
// Uses the "Planet in Sign" sheet of Tag DB.xlsx (window.CHRONOGAZE_PLANET_SIGNS):
// a planet standing in one of its listed signs favours the listed sectors and
// commodities. Container 1 shows one chosen date (arrows step a day, the date
// opens a calendar); container 2 is a month calendar: per day the Moon / Sun /
// Mercury / Venus sign, aspects, stations, retrogrades and "Bounce Prediction"
// (Astro Tested Event.xlsx); clicking one opens a popup with the details.
// A planet counts for a day if it is in a listed sign at any time that day
// (local day at the UTC offset chosen on the Calculator tab); when it changes
// sign during the day the time is shown.
(function () {
  const A = window.Astronomy;
  const wrap = document.querySelector('.wrap');
  const RULES = window.CHRONOGAZE_PLANET_SIGNS || [];
  // IDX stocks and their tags ("IDX Tag" sheet); matched case-insensitively.
  const STOCKS = (window.CHRONOGAZE_IDX || []).map((x, i) => Object.assign({ i, lc: x.tags.map(t => t.toLowerCase()) }, x));
  // Current trend per code, read from Tag DB (written daily at 16:10 WIB by shared/trend_update.py):
  // {"AMMN": {trend: "Uptrend" | "Downtrend" | "Sideways" | "Transition" | "", since, last, updated}}
  const TRENDS = window.CHRONOGAZE_TRENDS || {};
  // "Moon in Sign" sheet: {"Aries": "Otomotif; Infrastruktur; ...", ...}
  const MOON_SIGNS = window.CHRONOGAZE_MOON_SIGNS || {};
  // "Sun in Sign" sheet: {"Aries": {element, bias: "a; b", winners: "c; d"}, ...}
  const SUN_SIGNS = window.CHRONOGAZE_SUN_SIGNS || {};
  const EMITEN_SHOWN = 24;   // more are behind a "+N lainnya" button
  if (!A || !wrap) return;

  const SIGNS = ['Aries', 'Taurus', 'Gemini', 'Cancer', 'Leo', 'Virgo',
                 'Libra', 'Scorpio', 'Sagittarius', 'Capricorn', 'Aquarius', 'Pisces'];
  const SYM = { Sun: '☉', Moon: '☽', Mercury: '☿', Venus: '♀', Mars: '♂', Jupiter: '♃',
                Saturn: '♄', Uranus: '♅', Neptune: '♆', Pluto: '♇' };
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const WD = ['Min', 'Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab'];
  const DAY = 864e5;
  const EMPTY = 'Tidak ada planet di rasi yang tercatat di sheet Planet in Sign pada tanggal ini.';
  const pad = n => String(n).padStart(2, '0');
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const tz = () => { const e = document.getElementById('tz'); return e ? parseFloat(e.value) || 0 : 7; };
  const tzLabel = () => { const z = tz(); return z === 7 ? 'WIB' : z === 8 ? 'WITA' : z === 9 ? 'WIT' : 'UTC' + (z >= 0 ? '+' : '') + z; };

  // ---------- page ----------
  const page = document.createElement('div');
  page.className = 'page';
  page.id = 'page-acal';
  page.innerHTML = `
    <header>
      <h1>Calendar</h1>
    </header>
    <section class="panel ac-one">
      <div class="ac-nav">
        <button type="button" class="ac-step" data-step="-1" aria-label="Hari sebelumnya">‹</button>
        <button type="button" class="ac-date" id="acDateBtn" aria-label="Pilih tanggal"><span id="acDateTxt"></span>
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/></svg></button>
        <input type="date" id="acDate" class="ac-native" tabindex="-1" aria-hidden="true">
        <button type="button" class="ac-step" data-step="1" aria-label="Hari berikutnya">›</button>
      </div>
      <div id="acOne"></div>
    </section>
    <section class="panel">
      <div class="ac-nav">
        <button type="button" class="ac-step" data-mstep="-1" aria-label="Bulan sebelumnya">‹</button>
        <button type="button" class="ac-date" id="acMonthBtn" aria-label="Pilih bulan"><span id="acMonthTxt"></span>
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/></svg></button>
        <input type="month" id="acMonth" class="ac-native" tabindex="-1" aria-hidden="true">
        <button type="button" class="ac-step" data-mstep="1" aria-label="Bulan berikutnya">›</button>
      </div>
      <div id="acCal" class="cal"></div>
      <p class="ac-sub cal-key"><span class="cal-desk">Klik info di kotak tanggal untuk detailnya; klik angka tanggal untuk membukanya di atas.</span>
        <span class="cal-mob">Tap tanggal untuk melihat agenda hari itu. Titik: <i class="dot pv"></i> Bounce Prediction · <i class="dot asp"></i> aspect · <i class="dot st"></i> station.</span>
        Baris di atas kalender = posisi Sun, Mercury, Venus dan planet retrograde di awal bulan; di kotak tanggal mereka hanya muncul saat pindah rasi.
        <span class="cal-ev sg">☽♏&#xFE0E;</span> planet di rasi ·
        <span class="cal-ev asp">☉□&#xFE0E;♂&#xFE0E;</span> aspect (waktu exact) ·
        <span class="cal-ev st">☿&#xFE0E;℞</span> / <span class="cal-ev st">☿&#xFE0E;D</span> station retrograde / direct ·
        <span class="cal-ev rx">℞ ♃&#xFE0E;</span> sedang retrograde ·
        <span class="cal-pv">★ 2</span> Bounce Prediction (Astro Tested Event); info yang terbukti diberi garis emas.</p>
      <p class="note">Waktu dalam ${'<span id="acTz"></span>'}; posisi memakai zodiak tropis. "mulai"/"hingga" berarti planet
        berpindah rasi pada jam tersebut di hari itu. ℞ = sedang retrograde.
        <span class="ac-key gold">Emas</span> = Mercury retrograde: Emas ikut diuntungkan sepanjang periode retrograde
        (jarang terjadi dan cukup akurat). <span class="ac-key weak">Baja</span> = tag kelas dua: tag Saturn yang
        sama dengan Mars, dorongannya lebih lemah.<br>Warna kode emiten = liquidity tier:
        <span class="ac-key tA">Tier A</span> <span class="ac-key tB">Tier B</span>
        <span class="ac-key tC">Tier C</span> <span class="ac-key tD">Tier D</span>; emiten tanpa tier tidak ditampilkan.
        Emiten berkilau emas dengan tanda ✦ diuntungkan Mercury retrograde (huruf kecil = tier-nya).</p>
    </section>`;
  wrap.insertBefore(page, wrap.firstChild);

  const css = document.createElement('style');
  css.textContent = `
    .ac-nav{display:flex;align-items:center;justify-content:center;gap:6px;position:relative;margin-bottom:14px}
    .ac-step{width:38px;height:38px;padding:0;font-size:22px;line-height:1;background:none;border-color:transparent;color:var(--accent)}
    .ac-step:hover{background:var(--surface2)}
    .ac-date{display:inline-flex;align-items:center;gap:10px;font-size:18px;font-weight:500;color:var(--accent);
             background:none;border-color:transparent;padding:6px 12px;min-height:38px}
    .ac-date:hover{background:var(--surface2)}
    .ac-date svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round}
    .ac-native{position:absolute;left:50%;bottom:0;width:1px;height:1px;opacity:0;pointer-events:none;border:0;padding:0}
    .ac-items{display:grid;gap:10px}
    .ac-item{background:var(--surface2);border-radius:10px;padding:12px 14px;display:grid;gap:8px}
    .ac-head{font-size:14.5px;display:flex;flex-wrap:wrap;align-items:baseline;gap:6px}
    .ac-head .sym{font-size:17px;color:var(--accent);width:20px;text-align:center}
    .ac-head .when{font-family:var(--mono);font-size:12px;color:var(--muted)}
    .ac-head .rx{color:var(--retro);font-weight:700}
    .ac-row{display:grid;grid-template-columns:92px 1fr;gap:8px;align-items:start}
    .ac-lab{font-size:12px;font-weight:600;color:var(--muted);padding-top:5px}
    .ac-chips{display:flex;flex-wrap:wrap;gap:6px}
    .ac-chips span{background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:4px 10px;font-size:12.5px;font-weight:600}
    /* Mercury retrograde: metallic gold (static gradient) and a star, so it never reads as flat Tier C yellow */
    .ac-chips span.gold{background:linear-gradient(115deg,#A8740F 0%,#F3CF5E 22%,#FFF7D1 38%,#E9B73F 52%,#B07A12 74%,#F5D46A 100%);border:1px solid #8A6100;color:#2E2000;text-shadow:0 1px 0 rgba(255,250,220,.6);box-shadow:0 0 0 1px rgba(255,214,90,.25),0 1px 7px rgba(212,162,43,.55);font-weight:700}
    .ac-chips span.gold::before{content:"✦ "}
    .ac-chips span.weak{background:transparent;border-style:dashed;color:var(--muted);font-weight:500}
    .ac-key{display:inline-block;border:1px solid var(--line);border-radius:6px;padding:0 6px;font-weight:600;font-size:11.5px}
    .ac-key.gold{background:linear-gradient(115deg,#A8740F 0%,#F3CF5E 22%,#FFF7D1 38%,#E9B73F 52%,#B07A12 74%,#F5D46A 100%);border:1px solid #8A6100;color:#2E2000;text-shadow:0 1px 0 rgba(255,250,220,.6);box-shadow:0 0 0 1px rgba(255,214,90,.25),0 1px 7px rgba(212,162,43,.55)}
    .ac-key.weak{border-style:dashed;color:var(--muted);font-weight:500}
    .ac-note{font-size:12px;color:var(--muted)}
    .ac-lab small{display:block;font-weight:500;font-size:11px}
    .ac-chips.em span{font-family:var(--mono);font-size:12px;letter-spacing:.02em;color:#1F2430}
    /* liquidity tier = chip background */
    .ac-chips.em span.tA,.ac-key.tA{background:#CFE2FA;border-color:#9DBFEA}
    .ac-chips.em span.tB,.ac-key.tB{background:#D2F0D7;border-color:#9DD4A8}
    .ac-chips.em span.tC,.ac-key.tC{background:#FBF0B8;border-color:#E3CF73}
    .ac-chips.em span.tD,.ac-key.tD{background:#F9D3D3;border-color:#E5A3A3}
    .ac-chips.em span.weak{border-style:dashed;opacity:.5;font-weight:500}
    .ac-chips.em span.gold{color:#2E2000}
    .ac-chips.em span i{font-style:normal;font-size:9.5px;font-weight:700;opacity:.7;margin-left:3px;vertical-align:1px}
    .ac-key.tA,.ac-key.tB,.ac-key.tC,.ac-key.tD{color:#1F2430;font-family:var(--mono)}
    .ac-chips .ac-more{background:none;border:1px dashed var(--line);border-radius:8px;padding:3px 9px;font-size:12px;color:var(--accent);min-height:0}
    .ac-chips .ac-rest{display:contents}
    .ac-chips.em span[data-s]{cursor:pointer}
    .ac-chips.em span.busy{opacity:.55;cursor:progress}
    .ac-chips.em span[data-s]:hover{outline:2px solid var(--accent);outline-offset:1px}
    /* hover bubble for an Emiten chip */
    .ac-tip{position:fixed;z-index:50;width:290px;max-width:calc(100vw - 16px);box-sizing:border-box;pointer-events:none;
      background:var(--surface);color:var(--ink);border:1px solid var(--line);border-radius:10px;padding:10px 12px;
      font-size:12.5px;line-height:1.4;box-shadow:0 8px 24px rgba(0,0,0,.35)}
    .ac-tip .c{font-family:var(--mono);font-size:15px;font-weight:700}
    .ac-tip .spin{display:inline-block;width:11px;height:11px;margin-right:6px;vertical-align:-1px;border:2px solid var(--line);border-top-color:var(--accent);border-radius:50%;animation:acspin .8s linear infinite}
    @keyframes acspin{to{transform:rotate(360deg)}}
    .ac-tip .n{color:var(--muted);font-size:11.5px;margin-bottom:6px}
    .ac-tip .l{color:var(--muted);font-size:11px;font-weight:600;margin-top:7px;text-transform:uppercase;letter-spacing:.04em}
    .ac-tip .tg{display:flex;flex-wrap:wrap;gap:4px;margin-top:3px}
    .ac-tip .tg b{font-weight:500;border:1px solid var(--line);border-radius:6px;padding:1px 6px;font-size:11.5px}
    .ac-tip .tg b.on{background:var(--accent-soft);border-color:var(--accent);font-weight:700}
    .ac-tip .tg b.gold{background:linear-gradient(115deg,#A8740F 0%,#F3CF5E 22%,#FFF7D1 38%,#E9B73F 52%,#B07A12 74%,#F5D46A 100%);border-color:#8A6100;color:#2E2000;font-weight:700}
    .ac-tip .tg b.weak{border-style:dashed;color:var(--muted)}
    .ac-tip .tier{display:inline-block;font-family:var(--mono);font-weight:700;border-radius:6px;padding:0 7px;color:#1F2430}
    .ac-tip .tr{font-weight:700}
    .ac-tip .tr.t-up{color:#22a55b} .ac-tip .tr.t-down{color:#e5484d} .ac-tip .tr.t-side{color:#d29b0c} .ac-tip .tr.t-trans{color:#8e7cc3} .ac-tip .tr.t-none{color:var(--muted)}
    .ac-tip .s{color:var(--muted);font-size:11.5px}
    .ac-empty{color:var(--muted);font-size:13.5px;padding:10px 2px}
    .ac-grp{margin-top:16px}
    .ac-grp:first-child{margin-top:0}
    .ac-grp > h3{margin:0 0 8px;font-size:12px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.05em}
    .ac-item.agree{background:var(--accent-soft);border:1px solid var(--accent)}
    .ac-item.agree .ac-head{font-weight:600}
    .ac-src{font-size:11.5px;color:var(--muted)}
    .ac-sub{margin:-6px 0 10px;font-size:12.5px;color:var(--muted)}
    /* month calendar */
    .cal{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px}
    .cal-wd{font-size:11px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;text-align:center;padding:2px 0 4px}
    .cal-cell{min-height:118px;border:1px solid var(--line);border-radius:8px;padding:4px 5px 6px;display:flex;flex-direction:column;gap:4px;background:var(--surface);min-width:0}
    .cal-cell.out{opacity:.7;cursor:pointer;background:none;border-style:dashed}
    .cal-cell.out:hover{border-color:var(--accent)}
    .cal-cell.out .cal-n{color:var(--muted);pointer-events:none}
    .cal-cell.today{background:rgba(34,165,91,.20);border:2px solid #22a55b}
    .cal-cell.today .cal-n{color:#22a55b}
    .cal-cell.sel{box-shadow:0 0 0 2px var(--accent) inset}
    .cal-top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:2px 4px}
    .cal-sum{grid-column:1/-1;display:flex;flex-wrap:wrap;align-items:center;gap:4px;font-size:12px;color:var(--muted);margin-bottom:4px}
    .cal-dots{display:none;gap:3px;align-items:center;padding-left:4px}
    .dot{display:inline-block;width:7px;height:7px;border-radius:50%;vertical-align:middle}
    .dot.pv{background:#E9B73F;box-shadow:0 0 4px rgba(233,183,63,.8)} .dot.asp{background:#6FA8FF} .dot.st{background:var(--retro)}
    .cal-mob{display:none}
    .ag-list{display:grid;gap:6px;margin-top:4px}
    .ag-row{display:flex;align-items:center;gap:8px;width:100%;text-align:left;min-height:0;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--surface2);color:var(--ink);font-size:13.5px;cursor:pointer}
    .ag-row:hover{border-color:var(--accent)}
    .ag-row .s{font-size:16px;min-width:58px;color:var(--accent)}
    .ag-row .t{margin-left:auto;font-family:var(--mono);font-size:12px;color:var(--muted)}
    .ag-row.pv{border-color:#D4A22B}
    .ag-row.st .s,.ag-row.rx .s{color:var(--retro)}
    .ag-back,.ag-open{background:none;border:1px solid var(--line);border-radius:8px;padding:5px 10px;min-height:0;font-size:12.5px;color:var(--accent);margin:0 6px 10px 0}
    .cal-n{background:none;border:0;padding:1px 5px;min-height:0;font-family:var(--mono);font-size:13px;font-weight:700;color:var(--ink);border-radius:6px}
    .cal-n:hover{background:var(--surface2)}
    .cal-evs{display:flex;flex-wrap:wrap;gap:3px}
    .cal-ev,.cal-pv{display:inline-flex;align-items:center;gap:1px;min-height:0;border:1px solid var(--line);border-radius:6px;padding:1px 5px;
      font-size:12px;line-height:1.35;background:var(--surface2);color:var(--ink);white-space:nowrap;cursor:pointer}
    .cal-ev small{font-family:var(--mono);font-size:9.5px;color:var(--muted);margin-left:2px}
    .cal-ev:hover,.cal-pv:hover{outline:2px solid var(--accent);outline-offset:0}
    .cal-ev.sg{color:var(--accent)}
    .cal-ev.st{color:var(--retro);font-weight:700}
    .cal-ev.rx{color:var(--retro);background:none;border-style:dashed}
    .cal-ev.pv{border:1.5px solid #D4A22B;box-shadow:0 0 5px rgba(212,162,43,.55)}
    .cal-pv{background:linear-gradient(115deg,#B07A12,#F3CF5E 45%,#E9B73F);border-color:#8A6100;color:#2E2000;font-weight:700;font-size:10px;padding:0 4px}
    .cal-key .cal-ev,.cal-key .cal-pv{cursor:default;font-size:11.5px}
    .cal-key .cal-ev:hover,.cal-key .cal-pv:hover{outline:0}
    /* popup */
    .ac-modal{position:fixed;inset:0;z-index:40;background:rgba(0,0,0,.55);display:flex;align-items:flex-start;justify-content:center;padding:28px 12px;overflow:auto}
    .ac-modal[hidden]{display:none}
    .ac-box{position:relative;width:min(720px,100%);background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:16px 18px 18px;box-shadow:0 16px 40px rgba(0,0,0,.45)}
    .ac-box > h2{margin:0 34px 4px 0;font-size:17px}
    .ac-box .ac-when{font-family:var(--mono);font-size:12px;color:var(--muted);margin-bottom:12px}
    .ac-x{position:absolute;top:8px;right:8px;width:32px;height:32px;padding:0;font-size:20px;line-height:1;background:none;border-color:transparent;color:var(--muted)}
    .ac-x:hover{background:var(--surface2);color:var(--ink)}
    .pv-sec{margin-top:8px;border:1px solid var(--line);border-radius:10px;background:var(--surface2)}
    .pv-sec > summary{cursor:pointer;list-style:none;display:flex;flex-wrap:wrap;align-items:baseline;gap:6px;padding:9px 12px;font-size:13.5px}
    .pv-sec > summary::-webkit-details-marker{display:none}
    .pv-sec > summary::before{content:"▸";color:var(--muted);width:12px;transition:transform .15s}
    .pv-sec[open] > summary::before{transform:rotate(90deg)}
    .pv-sec > summary:hover{background:var(--surface)}
    .pv-sec > summary .pv-t{font-size:12px;font-weight:700;color:#D4A22B;text-transform:uppercase;letter-spacing:.05em}
    .pv-sec > summary b{color:var(--ink)}
    .pv-sec > summary .pv-w{font-family:var(--mono);font-size:12px;color:var(--muted)}
    .pv-in{padding:0 12px 10px}
    div.pv-sec{padding:9px 12px}
    div.pv-sec.pv-full{padding:0}
    .pv-full > .pv-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px;padding:9px 12px;font-size:13.5px}
    .pv-full > .pv-head .pv-t{font-size:12px;font-weight:700;color:#D4A22B;text-transform:uppercase;letter-spacing:.05em}
    .pv-full > .pv-head .pv-w{font-family:var(--mono);font-size:12px;color:var(--muted)}
    .pv-tbl{width:100%;border-collapse:collapse;font-size:12.5px}
    .pv-tbl th{text-align:left;font-size:11px;color:var(--muted);font-weight:600;padding:4px 6px;border-bottom:1px solid var(--line)}
    .pv-tbl td{padding:5px 6px;border-bottom:1px solid var(--line);vertical-align:middle}
    .pv-tbl td.num{font-family:var(--mono);text-align:right;white-space:nowrap}
    .pv-tbl .ac-chips span{padding:2px 8px}
    .pv-up{color:#22a55b;font-weight:700} .pv-down{color:#e5484d;font-weight:700}
    .pv-none{font-size:12.5px;color:var(--muted)}
    @media (max-width:760px){ .cal-cell{min-height:90px;padding:3px} .cal-ev,.cal-pv{font-size:10.5px;padding:0 3px} .cal-ev small{display:none} }
    /* phone: compact boxes (date, Moon sign, dots); a tap opens the day's agenda */
    @media (max-width:600px){
      .cal{gap:2px} .cal-cell{min-height:62px;padding:3px 2px;gap:3px;cursor:pointer;border-radius:6px}
      .cal-cell.today{border-width:2px}
      .cal-evs .cal-ev:not(.moon),.cal-top .cal-pv{display:none}
      .cal-evs{justify-content:center} .cal-ev.moon{font-size:11px;padding:0 3px;border:0;background:none}
      .cal-top{justify-content:center} .cal-n{font-size:12px;padding:0 2px;pointer-events:none}
      .cal-dots{display:flex;justify-content:center;padding:0}
      .cal-wd{font-size:10px;letter-spacing:0}
      .cal-desk{display:none} .cal-mob{display:inline}
    }
    @media (max-width:560px){ .ac-row{grid-template-columns:1fr;gap:4px} .ac-lab{padding-top:0} }`;
  document.head.appendChild(css);

  // ---------- astronomy ----------
  const lon = (body, t) => ((A.Ecliptic(A.GeoVector(body, t, true)).elon % 360) + 360) % 360;
  const wrapDeg = x => ((x + 540) % 360) - 180;
  function retro(body, t) {
    if (body === 'Sun' || body === 'Moon') return false;
    return wrapDeg(lon(body, t.AddDays(0.25)) - lon(body, t.AddDays(-0.25))) < 0;
  }
  // The planet's sign(s) during [t0, t1): one entry, or two when it changes sign.
  function signsDuring(body, t0, t1) {
    const l0 = lon(body, t0), l1 = lon(body, t1);
    const s0 = Math.floor(l0 / 30), s1 = Math.floor(l1 / 30);
    if (s0 === s1) return [{ sign: SIGNS[s0], from: null, to: null }];
    const dir = wrapDeg(l1 - l0) >= 0 ? 1 : -1;
    const boundary = dir > 0 ? s1 * 30 : s0 * 30;
    const hit = A.Search(t => dir * wrapDeg(lon(body, t) - boundary), t0, t1, { dt_tolerance_seconds: 30 });
    if (!hit) return [{ sign: SIGNS[s0], from: null, to: null }];
    return [{ sign: SIGNS[s0], from: null, to: hit.date }, { sign: SIGNS[s1], from: hit.date, to: null }];
  }
  // Day = local calendar day (y, m, d) at the chosen UTC offset.
  function dayStart(y, m, d) { return new Date(Date.UTC(y, m, d) - tz() * 3600e3); }
  // The two notes on the sheet, as rules:
  //  * Mercury: for the whole of a Mercury retrograde, Emas is favoured as well,
  //    whatever sign Mercury is in. Rare and reliable, so its tag is shown in gold.
  //  * Saturn: shares many tags with Mars but moves them less, so a tag Saturn
  //    shares with Mars is shown grey (second-class) on Saturn's card.
  const RETRO_BOOST = { Mercury: ['Emas'] };
  const WEAKER_COPY_OF = { Saturn: 'Mars' };
  const ruleOf = p => RULES.find(r => r.planet === p);
  function weakTags(planet) {
    const strong = ruleOf(WEAKER_COPY_OF[planet]);
    return strong ? new Set([...strong.sector, ...strong.commodity].map(x => x.toLowerCase())) : new Set();
  }

  function entriesFor(y, m, d) {
    const s = dayStart(y, m, d);
    const t0 = A.MakeTime(s), t1 = A.MakeTime(new Date(s.getTime() + DAY));
    const mid = A.MakeTime(new Date(s.getTime() + DAY / 2));
    const out = [];
    for (const r of RULES) {
      const inSign = signsDuring(r.planet, t0, t1).filter(seg => r.signs.includes(seg.sign));
      // retrograde at any moment of the day (a station can fall inside it)
      const rx = retro(r.planet, t0) || retro(r.planet, mid) || retro(r.planet, t1);
      const boost = rx ? (RETRO_BOOST[r.planet] || []) : [];
      for (const seg of inSign) out.push(Object.assign({ rule: r, retro: rx, boost }, seg));
      if (boost.length && !inSign.length) {
        // retrograde outside its listed signs: only the retrograde boost applies
        const sign = SIGNS[Math.floor(lon(r.planet, mid) / 30)];
        out.push({ rule: r, retro: true, boost, sign, from: null, to: null, boostOnly: true });
      }
    }
    return out;
  }

  // ---------- rendering ----------
  const hm = date => { const l = new Date(date.getTime() + tz() * 3600e3); return `${pad(l.getUTCHours())}:${pad(l.getUTCMinutes())}`; };
  // tags: [{t: text, c: '' | 'gold' | 'weak', title}]
  const chips = list => `<div class="ac-chips">${list.map(x =>
    `<span${x.c ? ` class="${x.c}"` : ''}${x.title ? ` title="${esc(x.title)}"` : ''}>${esc(x.t)}</span>`).join('')}</div>`;
  // Stocks with at least one of the card's tags. A stock takes the best colour
  // among its matching tags (gold > normal > grey); stronger and wider matches first.
  const RANK = { gold: 3, '': 2, weak: 1 };
  function emitenFor(tags) {
    const best = new Map();
    for (const x of tags) {
      const k = x.t.toLowerCase(), r = RANK[x.c || ''];
      if (!best.has(k) || best.get(k) < r) best.set(k, r);
    }
    const out = [];
    for (const st of STOCKS) {
      const hit = st.tags.filter((t, i) => best.has(st.lc[i]));
      if (!hit.length) continue;
      const rank = Math.max(...hit.map(t => best.get(t.toLowerCase())));
      out.push({ st, hit, rank, lv: hit.map(t => best.get(t.toLowerCase())) });
    }
    return out.sort((a, b) => b.rank - a.rank || a.st.tier.localeCompare(b.st.tier) ||
      b.hit.length - a.hit.length || a.st.code.localeCompare(b.st.code));
  }
  const CLS = { 3: 'gold', 2: '', 1: 'weak' };
  function emitenChips(list) {
    // Background = liquidity tier; a gold (Mercury retrograde) chip keeps its tier as a small letter.
    // data-s = stock index, data-h = boosted tags as "tag:level|..." for the hover bubble
    const chip = m => `<span class="${CLS[m.rank] === 'gold' ? 'gold' : `t${m.st.tier} ${CLS[m.rank]}`}" ` +
      `data-s="${m.st.i}" data-h="${esc(m.hit.map((t, k) => t + ':' + m.lv[k]).join('|'))}">${esc(m.st.code)}` +
      `${CLS[m.rank] === 'gold' ? `<i>${esc(m.st.tier)}</i>` : ''}</span>`;
    const head = list.slice(0, EMITEN_SHOWN).map(chip).join('');
    const rest = list.slice(EMITEN_SHOWN);
    return `<div class="ac-chips em">${head}` + (rest.length
      ? `<span class="ac-rest" hidden>${rest.map(chip).join('')}</span><button type="button" class="ac-more">+${rest.length} lainnya</button>`
      : '') + '</div>';
  }
  function itemHtml(e) {
    const r = e.rule;
    const weak = weakTags(r.planet);
    const weakTitle = `Tag yang sama dengan ${WEAKER_COPY_OF[r.planet]}; dorongan dari ${r.planet} lebih lemah`;
    const tag = t => weak.has(t.toLowerCase()) ? { t, c: 'weak', title: weakTitle } : { t };
    const sector = e.boostOnly ? [] : r.sector.map(tag);
    const commodity = e.boostOnly ? [] : r.commodity.map(tag);
    for (const t of e.boost || []) {
      const i = commodity.findIndex(x => x.t.toLowerCase() === t.toLowerCase());
      const g = { t, c: 'gold', title: `${r.planet} retrograde: ${t} ikut diuntungkan sepanjang periode retrograde` };
      if (i >= 0) commodity[i] = g; else commodity.push(g);
    }
    const emiten = emitenFor([...sector, ...commodity]);
    const when = e.from ? `mulai ${hm(e.from)}` : e.to ? `hingga ${hm(e.to)}` : '';
    const head = e.boostOnly
      ? `<b>${esc(r.planet)}</b> <span class="rx">℞ retrograde</span> <span class="when">in ${esc(e.sign)}</span>`
      : `<b>${esc(r.planet)}</b> in <b>${esc(e.sign)}</b> ${e.retro ? '<span class="rx" title="Retrograde">℞</span>' : ''}` +
        (when ? `<span class="when">${when}</span>` : '');
    const note = RETRO_BOOST[r.planet] || WEAKER_COPY_OF[r.planet] ? '' : r.note;   // those two notes are drawn as colours
    return `<div class="ac-item">
      <div class="ac-head"><span class="sym">${SYM[r.planet] || '•'}&#xFE0E;</span>${head}</div>
      ${emiten.length ? `<div class="ac-row"><span class="ac-lab">Emiten<small>${emiten.length}</small></span>${emitenChips(emiten)}</div>` : ''}
      ${sector.length ? `<div class="ac-row"><span class="ac-lab">Sector</span>${chips(sector)}</div>` : ''}
      ${commodity.length ? `<div class="ac-row"><span class="ac-lab">Commodity</span>${chips(commodity)}</div>` : ''}
      ${note ? `<div class="ac-note">Catatan: ${esc(note)}</div>` : ''}
    </div>`;
  }
  const blockHtml = list => list.length ? `<div class="ac-items">${list.map(itemHtml).join('')}</div>` : `<div class="ac-empty">${EMPTY}</div>`;

  // ---------- container 1: Moon in Sign, Sun in Sign, Planet in Sign + what all three agree on ----------
  const splitTags = str => String(str || '').split(';').map(x => x.trim()).filter(Boolean);
  const uniq = list => { const seen = new Set(); return list.filter(t => { const k = t.toLowerCase(); return seen.has(k) ? false : seen.add(k); }); };
  const whenOf = seg => seg.from ? `mulai ${hm(seg.from)}` : seg.to ? `hingga ${hm(seg.to)}` : '';
  const row = (lab, html) => `<div class="ac-row"><span class="ac-lab">${lab}</span>${html}</div>`;
  const emRow = em => em.length ? `<div class="ac-row"><span class="ac-lab">Emiten<small>${em.length}</small></span>${emitenChips(em)}</div>` : '';
  function moonCards(t0, t1) {
    return signsDuring('Moon', t0, t1).map(seg => {
      const tags = splitTags(MOON_SIGNS[seg.sign]).map(t => ({ t }));
      const w = whenOf(seg);
      return { tags, html: `<div class="ac-item">
        <div class="ac-head"><span class="sym">☽&#xFE0E;</span><b>Moon</b> in <b>${esc(seg.sign)}</b>${w ? `<span class="when">${w}</span>` : ''}</div>
        ${emRow(emitenFor(tags))}
        ${tags.length ? row('Sector', chips(tags)) : '<div class="ac-note">Tidak ada tag untuk rasi ini di sheet Moon in Sign.</div>'}
      </div>` };
    });
  }
  function sunCards(t0, t1) {
    return signsDuring('Sun', t0, t1).map(seg => {
      const info = SUN_SIGNS[seg.sign] || {};
      const bias = splitTags(info.bias).map(t => ({ t })), win = splitTags(info.winners).map(t => ({ t }));
      const tags = uniq([...bias, ...win].map(x => x.t)).map(t => ({ t }));
      const w = whenOf(seg);
      return { tags, html: `<div class="ac-item">
        <div class="ac-head"><span class="sym">☉&#xFE0E;</span><b>Sun</b> in <b>${esc(seg.sign)}</b>${info.element ? ` <span class="when">${esc(info.element)}</span>` : ''}${w ? `<span class="when">${w}</span>` : ''}</div>
        ${emRow(emitenFor(tags))}
        ${bias.length ? row('Bias &amp; Basket', chips(bias)) : ''}
        ${win.length ? row('5Y Winners', chips(win)) : ''}
        ${!tags.length ? '<div class="ac-note">Tidak ada tag untuk rasi ini di sheet Sun in Sign.</div>' : ''}
      </div>` };
    });
  }
  // Tags of one planet card (as drawn: weak / gold kept), so "agreed" can reuse them.
  function planetTags(e) {
    const r = e.rule, weak = weakTags(r.planet);
    const tag = t => weak.has(t.toLowerCase()) ? { t, c: 'weak' } : { t };
    const sector = e.boostOnly ? [] : r.sector.map(tag);
    const commodity = e.boostOnly ? [] : r.commodity.map(tag);
    for (const t of e.boost || []) {
      const i = commodity.findIndex(x => x.t.toLowerCase() === t.toLowerCase());
      if (i >= 0) commodity[i] = { t, c: 'gold' }; else commodity.push({ t, c: 'gold' });
    }
    return { sector, commodity };
  }
  // Agreed = a tag in Moon in Sign AND Sun in Sign AND Planet in Sign of the day;
  // an emiten agrees when it carries a tag from each of the three (may be different tags).
  function agreedHtml(moon, sun, planets) {
    const moonSet = new Set(moon.flatMap(c => c.tags.map(x => x.t.toLowerCase())));
    const sunSet = new Set(sun.flatMap(c => c.tags.map(x => x.t.toLowerCase())));
    const pt = planets.map(planetTags);
    const pSector = pt.flatMap(x => x.sector), pComm = pt.flatMap(x => x.commodity);
    const planetSet = new Set([...pSector, ...pComm].map(x => x.t.toLowerCase()));
    const all3 = t => moonSet.has(t) && sunSet.has(t) && planetSet.has(t);
    const commSet = new Set(pComm.map(x => x.t.toLowerCase()));
    const agreedTags = uniq([...pSector, ...pComm].map(x => x.t).filter(t => all3(t.toLowerCase())));
    const sector = agreedTags.filter(t => !commSet.has(t.toLowerCase())).map(t => ({ t }));
    const commodity = agreedTags.filter(t => commSet.has(t.toLowerCase())).map(t => ({ t }));
    const allTags = [...pSector, ...pComm, ...moon.flatMap(c => c.tags), ...sun.flatMap(c => c.tags)];
    const em = emitenFor(allTags).filter(m => {
      const lc = m.hit.map(t => t.toLowerCase());
      return lc.some(t => moonSet.has(t)) && lc.some(t => sunSet.has(t)) && lc.some(t => planetSet.has(t));
    });
    const body = em.length || sector.length || commodity.length
      ? `${emRow(em)}${sector.length ? row('Sector', chips(sector)) : ''}${commodity.length ? row('Commodity', chips(commodity)) : ''}`
      : '<div class="ac-note">Tidak ada emiten, sector, atau commodity yang disepakati ketiga aspek pada tanggal ini.</div>';
    return `<div class="ac-item agree">
      <div class="ac-head"><span class="sym">✓</span>Disepakati Moon in Sign, Sun in Sign &amp; Planet in Sign</div>
      ${body}
      <div class="ac-src">Sector/commodity: tag yang ada di ketiga aspek. Emiten: punya tag dari ketiga aspek sekaligus.</div>
    </div>`;
  }
  function oneDayHtml(y, m, d) {
    const s = dayStart(y, m, d);
    const t0 = A.MakeTime(s), t1 = A.MakeTime(new Date(s.getTime() + DAY));
    const planets = entriesFor(y, m, d), moon = moonCards(t0, t1), sun = sunCards(t0, t1);
    const grp = (title, inner) => `<div class="ac-grp"><h3>${title}</h3>${inner}</div>`;
    return grp('Disepakati ketiga aspek', `<div class="ac-items">${agreedHtml(moon, sun, planets)}</div>`) +
      grp('Moon in Sign', `<div class="ac-items">${moon.map(c => c.html).join('')}</div>`) +
      grp('Sun in Sign', `<div class="ac-items">${sun.map(c => c.html).join('')}</div>`) +
      grp('Planet in Sign', blockHtml(planets)) +
      grp('★ Bounce Prediction', provenDayHtml(y, m, d));
  }

  const $ = id => document.getElementById(id);
  const label = (y, m, d) => `${pad(d)} ${MON[m]} ${String(y).slice(-2)}`;
  const parts = iso => { const p = iso.split('-').map(Number); return [p[0], p[1] - 1, p[2]]; };
  const isoOf = (y, m, d) => new Date(Date.UTC(y, m, d)).toISOString().slice(0, 10);
  const todayIso = () => new Date(Date.now() + tz() * 3600e3).toISOString().slice(0, 10);

  function showOne() {
    const v = $('acDate').value || todayIso();
    const [y, m, d] = parts(v);
    $('acDateTxt').textContent = label(y, m, d);
    try { $('acOne').innerHTML = oneDayHtml(y, m, d); }
    catch (e) { $('acOne').innerHTML = `<div class="ac-empty">Perhitungan gagal: ${esc(e.message)}</div>`; }
    page.querySelectorAll('.cal-cell').forEach(el => el.classList.toggle('sel', el.dataset.d === v));
  }
  // ---------- container 2: month calendar ----------
  // Per day: Moon / Sun / Mercury / Venus in sign, every planet-aspect-planet at its exact
  // time, station retrograde / direct, the planets that are retrograde, and the "Bounce
  // Prediction" rows of Astro Tested Event.xlsx (window.CHRONOGAZE_PROVEN, by event name;
  // names as shared/backtest.py writes them: "Mars Conjunction Saturn", "Moon in Aries",
  // "Mercury station retrograde").
  const PROVEN = window.CHRONOGAZE_PROVEN || {};
  const BODIES = ['Sun', 'Moon', 'Mercury', 'Venus', 'Mars', 'Jupiter', 'Saturn', 'Uranus', 'Neptune', 'Pluto'];
  const ASPECTS = [['Conjunction', 0, '☌'], ['Sextile', 60, '✶'], ['Square', 90, '□'], ['Trine', 120, '△'], ['Opposition', 180, '☍']];
  const ZOD = ['♈', '♉', '♊', '♋', '♌', '♍', '♎', '♏', '♐', '♑', '♒', '♓'];
  const SIGN_BODIES = ['Moon', 'Sun', 'Mercury', 'Venus'];
  const MONTHS = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'];
  const STEP_H = 3;   // sampling step (hours) for aspects and stations; refined by search
  const g = s => s + '&#xFE0E;';   // text (not emoji) glyph
  const zs = sign => g(ZOD[SIGNS.indexOf(sign)]);
  const localIso = date => new Date(date.getTime() + tz() * 3600e3).toISOString().slice(0, 10);

  // Aspects and stations whose exact moment falls on local days d0 .. d1 of month (y, m)
  // (d0 < 1 / d1 past the month's end reach into the months around it), each with its local day.
  function rangeEvents(y, m, d0, d1) {
    const s = dayStart(y, m, d0).getTime(), e = dayStart(y, m, d1 + 1).getTime();
    const n = Math.ceil((e - s) / (STEP_H * 3600e3));
    const T = [], L = {};
    for (let i = 0; i <= n + 1; i++) T.push(A.MakeTime(new Date(s + i * STEP_H * 3600e3)));
    for (const b of BODIES) L[b] = T.map(t => lon(b, t));
    const out = [];
    const refine = (f, i, j) => {
      const sg = f(T[i]) < 0 ? 1 : -1;
      const hit = A.Search(t => sg * f(t), T[i], T[j], { dt_tolerance_seconds: 60 });
      return (hit || T[i]).date;
    };
    for (let a = 0; a < BODIES.length; a++) for (let b = a + 1; b < BODIES.length; b++) {
      const p = BODIES[a], q = BODIES[b];
      for (const [asp, ang, sym] of ASPECTS) for (const tgt of ang % 180 ? [ang, -ang] : [ang]) {
        const f = i => wrapDeg(L[p][i] - L[q][i] - tgt);
        for (let i = 0; i < n; i++) {
          const f0 = f(i), f1 = f(i + 1);
          if ((f0 < 0) === (f1 < 0) || Math.abs(f0 - f1) > 90) continue;   // no crossing / wrap-around
          const date = refine(t => wrapDeg(lon(p, t) - lon(q, t) - tgt), i, i + 1);
          out.push({ type: 'aspect', p, q, asp, sym, name: `${p} ${asp} ${q}`, date });
        }
      }
    }
    for (const b of BODIES.slice(2)) {   // Mercury .. Pluto
      const v = i => wrapDeg(L[b][i + 1] - L[b][i]);
      for (let i = 0; i < n; i++) {
        const v0 = v(i), v1 = v(i + 1);
        if ((v0 < 0) === (v1 < 0)) continue;
        const date = refine(t => wrapDeg(lon(b, t.AddDays(0.05)) - lon(b, t.AddDays(-0.05))), i, i + 2);
        const rx = v1 < 0;
        out.push({ type: 'station', body: b, rx, name: `${b} station ${rx ? 'retrograde' : 'direct'}`, date });
      }
    }
    for (const x of out) x.iso = localIso(x.date);
    const lo = isoOf(y, m, d0), hi = isoOf(y, m, d1);
    return out.filter(x => x.iso >= lo && x.iso <= hi).sort((a, b) => a.date - b.date);
  }

  // Everything drawn in one day's box (and used by its popups).
  function dayInfo(y, m, d, events) {
    const s = dayStart(y, m, d);
    const t0 = A.MakeTime(s), t1 = A.MakeTime(new Date(s.getTime() + DAY)), mid = A.MakeTime(new Date(s.getTime() + DAY / 2));
    const iso = isoOf(y, m, d);
    const signs = {};
    for (const b of SIGN_BODIES) signs[b] = signsDuring(b, t0, t1);
    const evs = events.filter(x => x.iso === iso);
    const rx = BODIES.slice(2).filter(b => retro(b, mid));
    // proven = names of the day's events that have Astro Tested Event rows
    const names = [...SIGN_BODIES.flatMap(b => signs[b].map(sg => `${b} in ${sg.sign}`)), ...evs.map(x => x.name)];
    const proven = uniq(names).filter(nm => PROVEN[nm]);
    return { y, m, d, iso, t0, t1, signs, evs, rx, proven };
  }

  let calY, calM, calDays = {};
  function showMonth() {
    $('acTz').textContent = tzLabel();
    $('acMonthTxt').textContent = `${MONTHS[calM]} ${calY}`;
    $('acMonth').value = `${calY}-${pad(calM + 1)}`;
    const today = todayIso(), sel = $('acDate').value;
    let html = WD.map(w => `<div class="cal-wd">${w}</div>`).join('');
    try {
      const first = new Date(Date.UTC(calY, calM, 1)).getUTCDay();   // Sunday first
      const nDays = new Date(Date.UTC(calY, calM + 1, 0)).getUTCDate();
      const tail = (7 - (first + nDays) % 7) % 7;
      // the grid also shows the end of last month and the start of next month (dimmed, with their events)
      const events = rangeEvents(calY, calM, 1 - first, nDays + tail);
      calDays = {};
      let cells = '';
      for (let d = 1 - first; d <= nDays + tail; d++) {
        const [yy, mm, dd] = parts(isoOf(calY, calM, d));
        const info = dayInfo(yy, mm, dd, events);
        calDays[info.iso] = info;
        cells += cellHtml(info, info.iso === today, info.iso === sel, d < 1 || d > nDays);
      }
      html = sumHtml(calDays[isoOf(calY, calM, 1)]) + html + cells;
    } catch (e) {
      html += `<div class="ac-empty" style="grid-column:1/-1">Perhitungan gagal: ${esc(e.message)}</div>`;
    }
    $('acCal').innerHTML = html;
  }
  // Row above the grid: where Sun, Mercury and Venus stand and which planets are retrograde on
  // the 1st (they change rarely, so the boxes show them only on the day they change).
  function sumHtml(info) {
    const chip = (cls, key, inner) => `<button type="button" class="cal-ev ${cls}" data-k="${key}">${inner}</button>`;
    const signs = ['Sun', 'Mercury', 'Venus'].map(b => {
      const nm = info.signs[b].map(sg => `${b} in ${sg.sign}`);
      return chip('sg' + (nm.some(x => PROVEN[x]) ? ' pv' : ''), `sign:${b}`, `${g(SYM[b])}${info.signs[b].map(sg => zs(sg.sign)).join('›')}`);
    }).join('');
    const rx = info.rx.length ? chip('rx', 'rx', `℞ ${info.rx.map(b => g(SYM[b])).join('')}`) : '';
    return `<div class="cal-sum" data-d="${info.iso}"><span>Awal bulan:</span>${signs}${rx}</div>`;
  }
  // `out` = a date of the previous / next month filling the grid: dimmed; its info opens the
  // popup as usual, a click anywhere else in the box moves to that month.
  function cellHtml(info, isToday, isSel, out = false) {
    const pv = nm => PROVEN[nm] ? ' pv' : '';
    const chip = (cls, key, title, inner) =>
      `<button type="button" class="cal-ev ${cls}" data-k="${key}" title="${esc(title)}">${inner}</button>`;
    let evs = '';
    for (const b of SIGN_BODIES) {
      const segs = info.signs[b];
      if (b !== 'Moon' && segs.length < 2) continue;   // Sun / Mercury / Venus: only on the day they change sign
      const nm = segs.map(sg => `${b} in ${sg.sign}`);
      const title = segs.map((sg, k) => `${b} in ${sg.sign}${whenOf(sg) ? ' ' + whenOf(sg) : ''}`).join(' · ');
      evs += chip('sg' + (b === 'Moon' ? ' moon' : '') + (nm.some(x => PROVEN[x]) ? ' pv' : ''), `sign:${b}`, title,
        `${g(SYM[b])}${segs.map(sg => zs(sg.sign)).join('›')}`);
    }
    info.evs.forEach((x, k) => {
      evs += x.type === 'aspect'
        ? chip('asp' + pv(x.name), `ev:${k}`, `${x.name} · ${hm(x.date)}`, `${g(SYM[x.p])}${g(x.sym)}${g(SYM[x.q])}<small>${hm(x.date)}</small>`)
        : chip('st' + pv(x.name), `ev:${k}`, `${x.name} · ${hm(x.date)}`, `${g(SYM[x.body])}${x.rx ? '℞' : 'D'}<small>${hm(x.date)}</small>`);
    });
    const n = info.proven.length;
    const dots = (n ? '<i class="dot pv"></i>' : '') + (info.evs.some(x => x.type === 'aspect') ? '<i class="dot asp"></i>' : '') +
      (info.evs.some(x => x.type === 'station') ? '<i class="dot st"></i>' : '');
    const cls = `${isToday ? ' today' : ''}${isSel ? ' sel' : ''}${out ? ' out' : ''}`;
    return `<div class="cal-cell${cls}" data-d="${info.iso}"${out ? ` title="Buka ${MONTHS[info.m]} ${info.y}"` : ''}>
      <div class="cal-top"><button type="button" class="cal-n" data-d="${info.iso}" title="Buka tanggal ini di atas">${info.d}</button>` +
      (n ? `<button type="button" class="cal-pv" data-k="pv" title="${n} event dengan Bounce Prediction">★ ${n}</button>` : '') +
      `</div><div class="cal-evs">${evs}</div><div class="cal-dots">${dots}</div></div>`;
  }

  // ---- popup with the details of one info of a day
  const modal = document.createElement('div');
  modal.className = 'ac-modal'; modal.hidden = true;
  modal.innerHTML = '<div class="ac-box" role="dialog" aria-modal="true"><button type="button" class="ac-x" aria-label="Tutup">×</button><div id="acModalBody"></div></div>';
  page.appendChild(modal);
  const closeModal = () => { modal.hidden = true; tipEl.hidden = true; tipFor = null; };
  let modalIso = null, modalKey = null;
  modal.addEventListener('click', e => {
    if (e.target === modal || e.target.closest('.ac-x')) { closeModal(); return; }
    const open = e.target.closest('.ag-open');
    if (open) {
      closeModal();
      setDate(open.dataset.d);
      page.querySelector('.ac-one').scrollIntoView({ behavior: 'smooth', block: 'start' });
      return;
    }
    const k = e.target.closest('[data-k]');   // agenda rows and the "back" button
    if (k) openModal(modalIso, k.dataset.k, modalKey === 'day');
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !modal.hidden) closeModal(); });

  const fmt = (v, nd = 1, sign = false) => v == null ? '–' : (sign && v > 0 ? '+' : '') + v.toFixed(nd);
  const pct = (v, nd = 1) => v == null ? '–' : fmt(v, nd) + '%';
  const codeChip = t => {
    const st = STOCKS.find(x => x.code === t);
    return st ? `<div class="ac-chips em"><span class="t${st.tier}" data-s="${st.i}" data-h="">${esc(t)}</span></div>`
              : `<b style="font-family:var(--mono)">${esc(t)}</b>`;
  };
  // "Bounce Prediction" table of one event: which tickers it moved, how often and which way.
  // Container 1: every event of the chosen day that has Astro Tested Event rows, one table each.
  function provenDayHtml(y, m, d) {
    const info = dayInfo(y, m, d, rangeEvents(y, m, d, d));
    if (!info.proven.length)
      return '<div class="ac-empty">Tidak ada event pada tanggal ini yang tercatat di Astro Tested Event.</div>';
    return info.proven.map(nm => provenHtml(nm, whenOfName(info, nm))).join('');
  }
  // Time label of an event of the day: exact time of an aspect / station, sign change time or "sepanjang hari".
  function whenOfName(info, nm) {
    const x = info.evs.find(e => e.name === nm);
    if (x) return `exact ${hm(x.date)} ${tzLabel()}`;
    const b = nm.split(' ')[0], seg = (info.signs[b] || []).find(sg => nm === `${b} in ${sg.sign}`);
    return seg && whenOf(seg) ? `${whenOf(seg)} ${tzLabel()}` : 'sepanjang hari';
  }
  // full = always open (calendar popups); otherwise collapsed to one line (container 1).
  function provenHtml(name, when = '', full = false) {
    const rows = PROVEN[name];
    if (!rows) return '';
    const sign = rows[0].cat === 'In Sign';
    const head = sign
      ? '<tr><th>Ticker</th><th>Periode</th><th>% Trend berubah</th><th>Selama di rasi</th><th>Swing saat masuk</th></tr>'
      : '<tr><th>Ticker</th><th>Sampel</th><th>% Swing</th><th>Kecenderungan</th><th>Lift</th></tr>';
    const body = rows.map(r => {
      const note = r.note ? `<div class="pv-none">${esc(r.note)}</div>` : '';
      if (sign) {
        const up = (r.up ?? 50) >= 50;
        return `<tr><td>${codeChip(r.t)}${note}</td><td class="num">${fmt(r.per, 0)}</td><td class="num">${pct(r.tr)}</td>` +
          `<td><span class="${up ? 'pv-up' : 'pv-down'}">${up ? '▲' : '▼'} naik ${fmt(r.up, 0)}% periode</span> · rata² ${fmt(r.chg, 2, true)}%</td>` +
          `<td class="num">${pct(r.sw)}</td></tr>`;
      }
      const low = (r.sl ?? 0) > (r.sh ?? 0);
      const how = low
        ? `<span class="pv-up">▲ jadi bottom ${fmt(r.sl, 0)}%</span> · lalu naik rata² ${fmt(r.ml, 1, true)}%`
        : `<span class="pv-down">▼ jadi top ${fmt(r.sh, 0)}%</span> · lalu turun rata² ${fmt(r.mh, 1, true)}%`;
      return `<tr><td>${codeChip(r.t)}${note}</td><td class="num">${fmt(r.n, 0)}</td><td class="num">${pct(r.sw)}</td><td>${how}</td><td class="num">${fmt(r.lift, 2)}×</td></tr>`;
    }).join('');
    const expl = sign
      ? '% Trend berubah = dari semua periode di rasi ini, berapa persen trend-nya berubah. Selama di rasi = Open hari pertama → Close hari terakhir.'
      : '% Swing = seberapa sering ada swing high/low dalam ±1 hari dari event. Kecenderungan = swing yang paling sering (top/bottom) dan rata-rata gerak harga ke swing berikutnya. Lift = dibanding hari biasa.';
    // collapsed: only "Bounce Prediction <event> <time>"; click to see the tickers
    const title = `<span class="pv-t">★ Bounce Prediction</span> <b>${esc(name)}</b>${when ? ` <span class="pv-w">${esc(when)}</span>` : ''}`;
    const inner = `<div class="pv-in"><table class="pv-tbl"><thead>${head}</thead><tbody>${body}</tbody></table>
      <div class="ac-src" style="margin-top:6px">Dari Astro Tested Event (hasil backtest). ${expl}</div></div>`;
    return full ? `<div class="pv-sec pv-full"><div class="pv-head">${title}</div>${inner}</div>`
                : `<details class="pv-sec"><summary>${title}</summary>${inner}</details>`;
  }
  const noProven = names => names.some(nm => PROVEN[nm]) ? ''
    : '<div class="pv-sec"><span class="pv-none">★ Bounce Prediction: belum ada ticker di Astro Tested Event yang terbukti untuk event ini.</span></div>';
  const EVENT_TXT = { Conjunction: 'konjungsi (0°)', Sextile: 'sextile (60°)', Square: 'square (90°)', Trine: 'trine (120°)', Opposition: 'oposisi (180°)' };

  const isPhone = () => matchMedia('(max-width:600px)').matches;
  function agendaHtml(info) {
    const row = (cls, key, s, txt, t) =>
      `<button type="button" class="ag-row ${cls}" data-k="${key}"><span class="s">${s}</span><span>${txt}</span>${t ? `<span class="t">${t}</span>` : ''}</button>`;
    const signs = SIGN_BODIES.map(b => {
      const segs = info.signs[b], nm = segs.map(sg => `${b} in ${sg.sign}`);
      return row(nm.some(x => PROVEN[x]) ? 'pv' : '', `sign:${b}`, `${g(SYM[b])}${segs.map(sg => zs(sg.sign)).join('›')}`,
        `${b} in ${segs.map(sg => esc(sg.sign)).join(' → ')}`, segs.length > 1 ? hm(segs[0].to) : '');
    }).join('');
    const evs = info.evs.map((x, k) => x.type === 'aspect'
      ? row(PROVEN[x.name] ? 'pv' : '', `ev:${k}`, `${g(SYM[x.p])}${g(x.sym)}${g(SYM[x.q])}`, esc(x.name), hm(x.date))
      : row('st' + (PROVEN[x.name] ? ' pv' : ''), `ev:${k}`, `${g(SYM[x.body])}${x.rx ? '℞' : 'D'}`, esc(x.name), hm(x.date))).join('');
    const rx = info.rx.length ? row('rx', 'rx', `℞`, `Sedang retrograde: ${info.rx.join(', ')}`, '') : '';
    const pv = info.proven.length ? row('pv', 'pv', '★', `Bounce Prediction (${info.proven.length} event)`, '') : '';
    return `<button type="button" class="ag-open" data-d="${info.iso}">Buka tanggal ini di atas</button>
      <div class="ac-grp"><h3>Rasi</h3><div class="ag-list">${signs}</div></div>` +
      (evs ? `<div class="ac-grp"><h3>Aspect &amp; station</h3><div class="ag-list">${evs}</div></div>` : '') +
      (rx || pv ? `<div class="ac-grp"><h3>Lainnya</h3><div class="ag-list">${pv}${rx}</div></div>` : '');
  }

  function openModal(iso, key, fromAgenda = false) {
    const info = calDays[iso];
    if (!info) return;
    modalIso = iso; modalKey = key;
    const day = `${label(info.y, info.m, info.d)} · ${WD[new Date(Date.UTC(info.y, info.m, info.d)).getUTCDay()]}`;
    let title = '', when = day, body = '';
    if (key.startsWith('sign:')) {
      const b = key.slice(5), segs = info.signs[b];
      title = `${g(SYM[b])} ${b} in ${segs.map(sg => esc(sg.sign)).join(' → ')}`;
      when += segs.length > 1 ? ` · pindah rasi ${hm(segs[0].to)} ${tzLabel()}` : '';
      if (b === 'Moon') body = `<div class="ac-items">${moonCards(info.t0, info.t1).map(c => c.html).join('')}</div>`;
      else if (b === 'Sun') body = `<div class="ac-items">${sunCards(info.t0, info.t1).map(c => c.html).join('')}</div>`;
      else {
        const items = entriesFor(info.y, info.m, info.d).filter(e => e.rule.planet === b);
        body = items.length ? `<div class="ac-items">${items.map(itemHtml).join('')}</div>`
          : `<div class="ac-empty">${b} in ${segs.map(sg => esc(sg.sign)).join(' / ')} tidak tercatat di sheet Planet in Sign.</div>`;
      }
      const names = segs.map(sg => `${b} in ${sg.sign}`);
      body += `<div class="ac-grp">${names.map(nm => provenHtml(nm, whenOfName(info, nm), true)).join('')}${noProven(names)}</div>`;
    } else if (key.startsWith('ev:')) {
      const x = info.evs[+key.slice(3)];
      if (x.type === 'aspect') {
        title = `${g(SYM[x.p])}${g(x.sym)}${g(SYM[x.q])} ${esc(x.name)}`;
        const lp = lon(x.p, A.MakeTime(x.date)), lq = lon(x.q, A.MakeTime(x.date));
        const pos = (b, l) => `${b} ${Math.floor(l % 30)}° ${SIGNS[Math.floor(l / 30)]}${retro(b, A.MakeTime(x.date)) ? ' ℞' : ''}`;
        body = `<div class="ac-item"><div class="ac-head">${esc(x.p)} dan ${esc(x.q)} membentuk ${EVENT_TXT[x.asp]}.</div>
          <div class="ac-note">Posisi saat exact: ${esc(pos(x.p, lp))} · ${esc(pos(x.q, lq))}</div></div>`;
      } else {
        title = `${g(SYM[x.body])}${x.rx ? '℞' : 'D'} ${esc(x.name)}`;
        const l = lon(x.body, A.MakeTime(x.date));
        body = `<div class="ac-item"><div class="ac-head">${esc(x.body)} ${x.rx ? 'berhenti lalu mulai bergerak mundur (retrograde)' : 'berhenti lalu kembali bergerak maju (direct)'}
          di ${Math.floor(l % 30)}° ${SIGNS[Math.floor(l / 30)]}.</div>` +
          (x.body === 'Mercury' && x.rx ? '<div class="ac-note">Selama Mercury retrograde, <span class="ac-key gold">Emas</span> ikut diuntungkan.</div>' : '') + '</div>';
      }
      when += ` · exact ${hm(x.date)} ${tzLabel()}`;
      body += `<div class="ac-grp">${provenHtml(x.name, whenOfName(info, x.name), true)}${noProven([x.name])}</div>`;
    } else if (key === 'rx') {
      title = '℞ Sedang retrograde';
      const mid = A.MakeTime(new Date(info.t0.date.getTime() + DAY / 2));
      body = `<div class="ac-items">${info.rx.map(b => {
        const l = lon(b, mid);
        return `<div class="ac-item"><div class="ac-head"><span class="sym">${g(SYM[b])}</span><b>${b}</b> <span class="rx">℞</span> in <b>${SIGNS[Math.floor(l / 30)]}</b> <span class="when">${Math.floor(l % 30)}°</span></div>` +
          (b === 'Mercury' ? '<div class="ac-note"><span class="ac-key gold">Emas</span> ikut diuntungkan sepanjang Mercury retrograde.</div>' : '') + '</div>';
      }).join('')}</div>`;
    } else if (key === 'pv') {
      title = `★ Bounce Prediction (${info.proven.length} event)`;
      body = info.proven.map(nm => provenHtml(nm, whenOfName(info, nm), true)).join('');
    } else if (key === 'day') {
      title = 'Agenda';
      body = agendaHtml(info);
    }
    const back = fromAgenda && key !== 'day' ? '<button type="button" class="ag-back" data-k="day">‹ Kembali ke agenda</button>' : '';
    $('acModalBody').innerHTML = `${back}<h2>${title}</h2><div class="ac-when">${when}</div>${body}`;
    modal.hidden = false;
    modal.scrollTop = 0;
  }

  function setDate(iso) {
    $('acDate').value = iso;
    showOne();
    page.querySelectorAll('.cal-cell').forEach(el => el.classList.toggle('sel', el.dataset.d === iso));
  }

  page.querySelectorAll('.ac-step').forEach(b => b.addEventListener('click', () => {
    const [y, m, d] = parts($('acDate').value || todayIso());
    setDate(isoOf(y, m, d + +b.dataset.step));
  }));
  $('acDateBtn').addEventListener('click', () => { try { $('acDate').showPicker(); } catch (e) { $('acDate').focus(); } });
  $('acDate').addEventListener('change', showOne);
  page.addEventListener('click', e => {
    const b = e.target.closest('.ac-more');
    if (!b) return;
    const rest = b.previousElementSibling, open = rest.hidden;
    rest.hidden = !open;
    b.textContent = open ? 'Sembunyikan' : `+${rest.children.length} lainnya`;
  });
  $('acCal').addEventListener('click', e => {
    const cell = e.target.closest('.cal-cell');
    if (isPhone() && cell && !cell.classList.contains('out')) { openModal(cell.dataset.d, 'day'); return; }   // phone: day agenda
    const k = e.target.closest('[data-k]');
    if (k) { openModal(k.closest('[data-d]').dataset.d, k.dataset.k); return; }
    const out = e.target.closest('.cal-cell.out');
    if (out) {
      [calY, calM] = parts(out.dataset.d);
      showMonth();
      return;
    }
    const n = e.target.closest('.cal-n');
    if (n) {
      setDate(n.dataset.d);
      page.querySelector('.ac-one').scrollIntoView({ behavior: 'smooth', block: 'start' });
      return;
    }
  });
  page.querySelectorAll('[data-mstep]').forEach(b => b.addEventListener('click', () => {
    const t = new Date(Date.UTC(calY, calM + +b.dataset.mstep, 1));
    calY = t.getUTCFullYear(); calM = t.getUTCMonth();
    showMonth();
  }));
  $('acMonthBtn').addEventListener('click', () => { try { $('acMonth').showPicker(); } catch (e) { $('acMonth').focus(); } });
  $('acMonth').addEventListener('change', () => {
    const v = $('acMonth').value;
    if (!/^\d{4}-\d{2}$/.test(v)) return;
    calY = +v.slice(0, 4); calM = +v.slice(5, 7) - 1;
    showMonth();
  });

  // ---- hover bubble on an Emiten chip: code, all its tags, boosted tags, liquidity tier, trend
  const TIER_BG = { A: '#CFE2FA', B: '#D2F0D7', C: '#FBF0B8', D: '#F9D3D3' };
  const TIER_TXT = { A: 'paling likuid', B: 'likuid', C: 'cukup likuid', D: 'kurang likuid' };
  const TREND = { Uptrend: ['t-up', '▲ Uptrend'], Downtrend: ['t-down', '▼ Downtrend'], Sideways: ['t-side', '▬ Sideways'], Transition: ['t-trans', '⇄ Transition'], '': ['t-none', 'Tanpa trend'] };
  const dmy = iso => iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(2, 4)}` : '';
  const tipEl = document.createElement('div');
  tipEl.className = 'ac-tip'; tipEl.hidden = true;
  document.body.appendChild(tipEl);
  function tipHtml(chip) {
    const st = STOCKS[+chip.dataset.s];
    const lv = new Map(chip.dataset.h.split('|').filter(Boolean).map(x => { const k = x.lastIndexOf(':'); return [x.slice(0, k).toLowerCase(), +x.slice(k + 1)]; }));
    const cls = l => l === 3 ? 'gold' : l === 1 ? 'weak' : 'on';
    const boosted = st.tags.filter(t => lv.has(t.toLowerCase()));
    const tr = TRENDS[st.code];
    let trend;
    if (!tr) trend = '<span class="s">Belum ada data trend di Tag DB (diperbarui setiap hari 16.10 WIB).</span>';
    else if (!tr.trend) trend = '<span class="s">Belum ada data harga untuk menghitung trend.</span>';
    else {
      const [c, t] = TREND[tr.trend] || TREND[''];
      trend = `<span class="tr ${c}">${t}</span>` + (tr.since ? ` <span class="s">sejak ${dmy(tr.since)}</span>` : '') +
              `<div class="s">Data harga s/d ${dmy(tr.last)}${tr.updated ? ` · diperbarui ${dmy(tr.updated)} ${esc(tr.updated.slice(11, 16))}` : ''}</div>`;
    }
    return `<div class="c">${esc(st.code)}</div><div class="n">${esc(st.name)}</div>` +
      `<div class="l">Tag emiten</div><div class="tg">${st.tags.map(t => `<b class="${lv.has(t.toLowerCase()) ? cls(lv.get(t.toLowerCase())) : ''}">${esc(t)}</b>`).join('')}</div>` +
      `<div class="l">Tag yang sedang boost</div><div class="tg">${boosted.map(t => `<b class="${cls(lv.get(t.toLowerCase()))}">${esc(t)}</b>`).join('')}</div>` +
      `<div class="l">Likuiditas</div><div><span class="tier" style="background:${TIER_BG[st.tier] || '#ddd'}">Tier ${esc(st.tier)}</span> <span class="s">${TIER_TXT[st.tier] || ''}</span></div>` +
      `<div class="l">Trend saat ini</div><div>${trend}</div>` +
      `<div class="s" style="margin-top:7px">Klik untuk unduh seluruh data harga ${esc(st.code)} dan jalankan Backtest.</div>`;
  }
  function placeTip(e) {
    const pad = 14, w = tipEl.offsetWidth, h = tipEl.offsetHeight;
    let x = e.clientX + pad, y = e.clientY + pad;
    if (x + w > innerWidth - 8) x = e.clientX - w - pad;
    if (y + h > innerHeight - 8) y = e.clientY - h - pad;
    tipEl.style.left = Math.max(8, x) + 'px'; tipEl.style.top = Math.max(8, y) + 'px';
  }
  let tipFor = null;
  page.addEventListener('mousemove', e => {
    const chip = e.target.closest('.ac-chips.em span[data-s]');
    if (!chip) { if (tipFor) { tipEl.hidden = true; tipFor = null; } return; }
    if (chip !== tipFor) { tipFor = chip; tipEl.innerHTML = tipHtml(chip); tipEl.hidden = false; }
    placeTip(e);
  });
  page.addEventListener('mouseleave', () => { tipEl.hidden = true; tipFor = null; });
  window.addEventListener('scroll', () => { tipEl.hidden = true; tipFor = null; }, true);

  // ---- click on an Emiten chip: ChronoGaze downloads that stock's full price history,
  // loads it in the chart and opens Astronomy · Backtest with a run. The page talks to
  // Streamlit through a hidden text input in the sidebar (same origin as this iframe):
  // it writes "CODE|nonce" and presses Enter.
  function sendToApp(code) {
    let doc;
    try { doc = window.parent.document; } catch (e) { return false; }
    const inp = doc && doc.querySelector('.st-key-cg_bridge input');
    if (!inp) return false;
    const setter = Object.getOwnPropertyDescriptor(inp.ownerDocument.defaultView.HTMLInputElement.prototype, 'value').set;
    setter.call(inp, `${code}|${Date.now()}`);
    inp.dispatchEvent(new Event('input', { bubbles: true }));
    inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
    return true;
  }
  page.addEventListener('click', e => {
    const chip = e.target.closest('.ac-chips.em span[data-s]');
    if (!chip) return;
    const code = STOCKS[+chip.dataset.s].code;
    tipEl.hidden = true; tipFor = null;
    if (sendToApp(code)) {
      page.querySelectorAll('.ac-chips.em span.busy').forEach(x => x.classList.remove('busy'));
      chip.classList.add('busy');
    }
  });

  $('acDate').value = todayIso();
  [calY, calM] = parts(todayIso());
  showMonth();
  showOne();
})();
