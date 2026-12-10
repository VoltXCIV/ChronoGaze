// ChronoGaze patch: the Aspect Seeker laid out as in the design. Runs after the swing column
// (SEEKER_SWING_JS in app.py) and reshapes what the page draws; the search itself is unchanged.
// - the search form as one card, its fields in a row;
// - the results as a second card, "7 aspek Mars–Jupiter", with the columns
//   Tanggal (+ time) · Aspek (a coloured pill) · planet A · planet B · Lama di orb · Swing.
(function () {
  const page = document.getElementById('page-seeker');
  const tbl = document.getElementById('seekResults');
  if (!page || !tbl) return;
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; };
  const ASPECT = { Conjunction: 'Konjungsi', Opposition: 'Oposisi', Sextile: 'Sextile', Square: 'Square', Trine: 'Trine',
                   'Semi-sextile': 'Semi-sextile', 'Semi-square': 'Semi-square', Quintile: 'Quintile',
                   Sesquiquadrate: 'Sesquiquadrate', Quincunx: 'Quincunx' };
  const TONE = { Sextile: 'up', Trine: 'low', Square: 'down', Opposition: 'gold', Conjunction: 'gold' };
  const PLANET = { Sun: 'Matahari', Moon: 'Bulan', Mercury: 'Merkurius', Saturn: 'Saturnus', Neptune: 'Neptunus' };

  document.head.append(el('style', '', `
#page-seeker>header,#page-seeker .sec-head{display:none!important}
#page-seeker>section.panel{background:#171a21;border:1px solid #2a2f3a;border-radius:16px;padding:20px}
#page-seeker .seek-form{display:grid!important;grid-template-columns:minmax(150px,1.2fr) minmax(150px,1.2fr) minmax(0,1fr) minmax(0,1.3fr) minmax(0,1fr) 80px auto;
  gap:12px;align-items:end;margin:0}
#page-seeker .seek-form .field{min-width:0;margin:0}
#page-seeker .seek-form .label{text-transform:none;letter-spacing:0;font-size:13px;color:#a3acba;font-weight:500}
#page-seeker .seek-form .btns{margin:0}
#page-seeker .seek-form #skGo{height:44px;padding:0 22px;border:0;border-radius:10px;background:#e8b931;color:#1a1406;font-weight:600}
#page-seeker .seek-form #skGo:hover{background:#f5d36b}
#page-seeker .seekmsg{display:none!important}
@media (max-width:900px){#page-seeker .seek-form{grid-template-columns:repeat(2,minmax(0,1fr))}#page-seeker .seek-form .btns{grid-column:1/-1}}
.cg-sk-res{margin-top:16px;display:flex;flex-direction:column;gap:12px}
.cg-sk-head{display:flex;justify-content:space-between;align-items:baseline;gap:12px;flex-wrap:wrap}
.cg-sk-head h2{margin:0;font:700 20px/1.2 'Space Grotesk',Inter,sans-serif!important;color:#e9ecf1;text-transform:none!important;letter-spacing:-.01em!important}
.cg-sk-head span{font-size:13px;color:#a3acba}
.cg-sk-res .tbl-wrap{margin:0}
#seekResults{font-size:14px}
#seekResults th{font-size:13px;font-weight:600;color:#a3acba;text-transform:none;letter-spacing:0;white-space:nowrap}
#seekResults td{white-space:nowrap;vertical-align:middle}
#seekResults td.cg-d{font-family:'JetBrains Mono',monospace}
#seekResults td.cg-d small{display:block;color:#a3acba;font-size:12px}
.cg-asp{display:inline-block;padding:2px 10px;border-radius:99px;font-size:13px;font-weight:600;white-space:nowrap;background:#1e222b;color:#c9d0db}
.cg-asp.up{background:#16302d;color:#5fd0c4}.cg-asp.down{background:#3a1a1c;color:#ff8a87}
.cg-asp.low{background:#1a2740;color:#8fbaf8}.cg-asp.gold{background:#2a2410;color:#f5d36b}
#seekResults td.sg-col{white-space:normal;min-width:170px;line-height:1.45}
#seekResults td .rx,#seekResults td [title*="etrograde"]{margin-left:4px}
#seekResults td.cg-orb{font-family:'JetBrains Mono',monospace;color:#c9d0db}
.cg-sk-res .note{font-size:13px;color:#a3acba;margin:0}
`));

  // results card: heading, then the table and its note moved in
  const res = el('section', 'panel cg-sk-res');
  const head = el('div', 'cg-sk-head', '<h2></h2><span></span>');
  const wrap = tbl.closest('.tbl-wrap'), note = document.getElementById('seekNote');
  res.append(head);
  if (wrap) res.append(wrap);
  if (note) res.append(note);
  page.querySelector('section.panel').after(res);

  const nameOf = id => { const s = document.getElementById(id); const t = s && s.selectedOptions[0] ? s.selectedOptions[0].textContent.trim() : ''; return PLANET[t] || t; };
  function duration(days) {
    const x = parseFloat(String(days).replace(',', '.'));
    if (isNaN(x)) return days;
    const d = Math.floor(x), h = Math.round((x - d) * 24);
    return (d ? `${d} hari` : '') + (h ? `${d ? ' ' : ''}${h} jam` : '') || '< 1 jam';
  }
  function shortDate(t) {   // "Sen, 20 Sep 2027" -> "Sen, 20 Sep 27"
    return t.replace(/(\d{1,2} \S+) (\d{2})(\d{2})$/, '$1 $3');
  }
  function reshape() {
    const hr = tbl.querySelector('thead tr');
    if (!hr || hr.dataset.cg || hr.cells.length < 9) return;
    hr.dataset.cg = '1';
    const A = nameOf('skA'), B = nameOf('skB');
    const swingHead = hr.cells[2].textContent.replace(/^Swing ±1 hari · (.+)$/, 'Swing $1 ±1 hari');
    hr.innerHTML = `<th class="l">Tanggal</th><th class="l">Aspek</th><th class="l">${A}</th><th class="l">${B}</th>` +
      `<th class="l">Lama di orb</th><th class="l">${swingHead}</th>`;
    let n = 0;
    tbl.querySelectorAll('tbody tr').forEach(tr => {
      const c = [...tr.cells];
      if (c.length < 9) return;   // "no aspect found" row
      n++;
      const aspName = c[4].textContent.replace(/^\S+\s*/, '').trim();
      const tone = TONE[aspName] || '';
      const orb = c[8].textContent.trim();
      tr.innerHTML = '';
      tr.append(
        el('td', 'l cg-d', `${shortDate(c[0].textContent.trim())}<small>${c[1].textContent.trim()}</small>`),
        el('td', 'l', `<span class="cg-asp ${tone}">${ASPECT[aspName] || aspName}</span>`),
        c[3], c[5],
        Object.assign(el('td', 'l cg-orb', /^\d/.test(orb) ? duration(orb) : orb),
                      { title: `${c[6].textContent.trim()} – ${c[7].textContent.trim()}` }),
        c[2]);
    });
    const ms = (document.getElementById('seekMsg') || {}).textContent.match(/([\d.,]+)\s*ms/);
    head.querySelector('h2').textContent = n ? `${n} aspek ${A}–${B}` : `Tidak ada aspek ${A}–${B}`;
    head.querySelector('span').textContent = 'Waktu dalam WIB' + (ms ? ` · dihitung ${ms[1]} md` : '');
  }
  new MutationObserver(reshape).observe(tbl, { childList: true });

  // default range: a year back to a year ahead, so the swing column has history to show
  const s = document.getElementById('skStart'), e = document.getElementById('skEnd');
  if (s && e && s.value && !s.dataset.cg) {
    s.dataset.cg = '1';
    const d0 = new Date(s.value);
    d0.setUTCFullYear(d0.getUTCFullYear() - 1);
    s.value = d0.toISOString().slice(0, 10);
    const d1 = new Date(Date.UTC(new Date().getUTCFullYear() + 1, 11, 31));
    e.value = d1.toISOString().slice(0, 10);
  }
  reshape();
})();
