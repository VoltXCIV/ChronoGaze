// ChronoGaze patch: the Calculator laid out as in the design.
// Two columns: "Pengaturan" (market, Fibonacci ratios, ±1 bar, cross factor, the swing dates)
// and "Hasil" (the strongest next swing date as a gold card, #2–#5 as gold bars, and every
// projection folded under "Semua proyeksi"). The tool's own panels are moved, not copied, so
// all its inputs and calculations work as before. The result card is read from the tool's
// projection tables, which already mark #1–#5 per swing kind.
(function () {
  const $ = s => document.querySelector(s);
  const app = $('#app');
  if (!app || !$('#res-high')) return;
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; };

  const css = el('style', '', `
.app{display:block!important;max-width:none!important}
.app>header,.app>.tabs,.app>.side,.app>.main{display:none!important}
body{padding:0 2px 8px!important}
.cg-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.25fr);gap:20px;align-items:start}
@media (max-width:900px){.cg-grid{grid-template-columns:1fr}.cg-res{order:-1}}
.cg-col{background:#171a21;border:1px solid #2a2f3a;border-radius:16px;padding:20px;display:flex;flex-direction:column;gap:16px;min-width:0}
.cg-h{font:700 20px/1.2 'Space Grotesk',Inter,sans-serif!important;margin:0;color:#e9ecf1;text-transform:none!important;letter-spacing:-.01em!important}
.cg-col .panel{background:none;border:0;border-radius:0;padding:0}
.cg-col .v-input,.cg-col .v-hasil,.cg-col .v-set{display:block!important}
.cg-col .two{display:grid!important}
.cg-col [hidden],.cg-col #top5{display:none!important}
.cg-col details.group{border-top:1px solid #2a2f3a}
.cg-col .seg{align-self:flex-start}
.cg-swings{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;border-top:1px solid #2a2f3a;padding-top:12px}
@media (max-width:420px){.cg-swings{grid-template-columns:1fr}}
.cg-swings .series{border-top:0!important}
.cg-swings .series h2{font-size:14px}
.cg-swings .swing-list{gap:6px}
.cg-swings .swing-row{grid-template-columns:minmax(0,1fr) 26px 26px 26px;gap:3px}
.cg-swings.wide{grid-template-columns:1fr}
.cg-swings .swing-row input[type=text]{min-height:34px;padding:4px 6px;font-size:13px;letter-spacing:0;background:#1e222b;border-color:#2a2f3a}
.cg-swings .swing-row button.icon,.cg-swings .swing-row .chk{width:26px;height:34px;min-height:34px}
.cg-swings .swing-row button.icon svg{width:15px;height:15px}
.cg-swings .swing-row .chk input{width:16px;height:16px}
.cg-swings:not(.all) .swing-row:nth-child(n+5),.cg-swings:not(.all) .intervals{display:none}
.cg-more{align-self:flex-start;border:0!important;background:none!important;color:#e8b931;font-weight:600;font-size:13px;padding:0!important;min-height:28px!important}
.cg-note{margin:0;font-size:13px;color:#a3acba}
.cg-fold{border-top:1px solid #2a2f3a;padding-top:10px}
.cg-fold>summary{cursor:pointer;color:#e8b931;font-weight:600;font-size:14px;list-style:none;min-height:32px;display:flex;align-items:center}
.cg-fold>summary::-webkit-details-marker{display:none}
.cg-fold>summary::before{content:'›';display:inline-block;width:16px;transition:transform .15s ease}
.cg-fold[open]>summary::before{transform:rotate(90deg)}
.cg-fold>summary:hover{color:#f5d36b}
.cg-fold .panel+.panel{margin-top:16px}
.cg-reshead{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
.cg-kind{display:flex;background:#0f1115;border:1px solid #2a2f3a;border-radius:10px;padding:3px;font-size:14px}
.cg-kind button{border:0;background:none;color:#a3acba;border-radius:8px;padding:6px 14px;min-height:0}
.cg-kind button[aria-selected=true]{background:#2a2410;color:#f5d36b;font-weight:600}
.cg-seek{padding:4px 12px;border-radius:99px;background:#2a2410;color:#f5d36b;font-size:13px;font-weight:600}
.cg-res.low .cg-seek{background:#16243a;color:#8fbaf8}
.cg-hero{display:flex;gap:16px;align-items:center;padding:18px;border-radius:12px;background:#2a2410;border:1px solid #e8b93155;cursor:pointer}
.cg-hero.low{background:#16243a;border-color:#5b9cf555}
.cg-day{display:flex;flex-direction:column;align-items:center;justify-content:center;width:72px;height:72px;border-radius:12px;background:#e8b931;color:#1a1406;flex:none;line-height:1.15}
.cg-hero.low .cg-day{background:#5b9cf5;color:#0b1526}
.cg-day span{font-size:12px;font-weight:600}
.cg-day b{font:700 28px/1 'Space Grotesk',Inter,sans-serif}
.cg-what{flex:1;display:flex;flex-direction:column;gap:4px;min-width:0}
.cg-what b{font-size:17px}
.cg-what span{font-size:14px;color:#c9d0db}
.cg-score{text-align:right}
.cg-score div{font:600 32px/1 'JetBrains Mono',monospace;color:#f5d36b}
.cg-hero.low .cg-score div{color:#8fbaf8}
.cg-score small{font-size:12px;color:#a3acba}
.cg-list{display:grid;grid-template-columns:28px minmax(0,1fr) 44px minmax(0,1.3fr) 52px;gap:8px 12px;align-items:center;font-size:14px}
.cg-list .hd{font-size:12px;color:#a3acba}
.cg-list .m{font-family:'JetBrains Mono',monospace}
.cg-list .r{text-align:right}
.cg-list .rk{color:#a3acba}
.cg-list .row{display:contents;cursor:pointer}
.cg-list .row:hover>*{color:#f5d36b}
.cg-trk{height:8px;background:#2a2f3a;border-radius:6px;overflow:hidden}
.cg-trk i{display:block;height:100%;background:#e8b931;border-radius:6px;transform-origin:left;animation:cg-grow .4s cubic-bezier(.2,.7,.2,1) both}
.cg-res.low .cg-trk i{background:#5b9cf5}
@media (max-width:520px){
  .cg-col{padding:16px}
  .cg-list{grid-template-columns:16px max-content 22px minmax(30px,1fr) max-content;gap:8px 8px;font-size:13px}
  .cg-list .m{white-space:nowrap}
  .cg-hero{gap:12px;padding:14px}
  .cg-what b{font-size:15px}
  .cg-score div{font-size:26px}
}
.cg-empty{padding:18px;border-radius:12px;border:1px dashed #3a4150;color:#a3acba;font-size:14px}
@keyframes cg-grow{from{transform:scaleX(0)}}
@keyframes cg-pop{0%{opacity:0;transform:scale(.96)}60%{opacity:1;transform:scale(1.015)}100%{transform:none}}
.cg-hero.pop{animation:cg-pop .45s cubic-bezier(.2,.7,.2,1) both}
@media (prefers-reduced-motion:reduce){.cg-trk i,.cg-hero.pop{animation:none}.cg-fold>summary::before{transition:none}}
`);
  document.head.appendChild(css);

  // ---------- Pengaturan ----------
  const left = el('section', 'cg-col cg-set');
  left.setAttribute('aria-label', 'Pengaturan');
  left.append(el('h2', 'cg-h', 'Pengaturan'));
  const seg = $('.market-bar .seg');
  if (seg) left.append(seg);
  [...document.querySelectorAll('#panelSettings > details.group')].forEach(d => left.append(d));
  const swings = el('div', 'cg-swings');
  [...document.querySelectorAll('.main .two.v-input > .series')].forEach(s => swings.append(s));
  left.append(swings);
  const more = el('button', 'cg-more');
  more.type = 'button';
  left.append(more);
  left.append(el('p', 'cg-note', 'Diisi otomatis dari swing di grafik. Hapus centang untuk tidak memakai satu tanggal.'));
  const cal = el('details', 'cg-fold', '<summary>Kalender pasar &amp; libur bursa</summary>');
  ['#panelWeekend', '#panelHolidays'].forEach(id => { const p = $(id); if (p) cal.append(p); });
  left.append(cal);
  more.addEventListener('click', () => { swings.classList.toggle('all'); syncMore(); });
  function syncMore() {
    const n = Math.max(...[...swings.querySelectorAll('.swing-list')].map(l => l.children.length), 0);
    more.hidden = n <= 4;
    // intraday dates carry a time: one list per row so they fit
    swings.classList.toggle('wide', [...swings.querySelectorAll('.swing-row input[type=text]')].some(i => i.value.includes(' ')));
    more.textContent = swings.classList.contains('all') ? 'Tampilkan lebih sedikit' : `+${n - 4} tanggal lainnya`;
  }

  // ---------- Hasil ----------
  const right = el('section', 'cg-col cg-res');
  right.setAttribute('aria-label', 'Hasil');
  const head = el('div', 'cg-reshead', '<h2 class="cg-h">Tanggal swing berikutnya</h2>' +
    '<div class="cg-kind" role="tablist"><button type="button" role="tab" data-k="high">Swing high</button>' +
    '<button type="button" role="tab" data-k="low">Swing low</button></div><span class="cg-seek"></span>');
  const hero = el('div', 'cg-hero');
  hero.setAttribute('role', 'button'); hero.tabIndex = 0;
  const list = el('div', 'cg-list');
  right.append(head, hero, list);
  const onboard = $('#onboard');
  if (onboard) right.append(onboard);
  const all = el('details', 'cg-fold', '<summary></summary>');
  const top5 = $('#top5'), results = $('#results');
  if (top5) all.append(top5);   // stays hidden: the card above replaces it
  if (results) all.append(results);
  right.append(all);

  const grid = el('div', 'cg-grid');
  grid.append(left, right);
  app.append(grid);

  // ---------- result card ----------
  let userKind = null, lastSig = '';
  const sought = () => /swing low/.test(($('#top5Title') || {}).textContent || '') && !(top5 && top5.hidden) ? 'low' : 'high';
  // The tool projects only the swing kind looked for next (after a low comes a high), so the
  // high/low switch shows only when both kinds have results; otherwise a label names the kind.
  const has = k => !!document.querySelector(`#res-${k} tr.hit`);
  const kindNow = () => (userKind && has(userKind)) ? userKind : has(sought()) ? sought() : has('low') ? 'low' : 'high';
  head.querySelectorAll('[data-k]').forEach(b => b.addEventListener('click', () => { userKind = b.dataset.k; build(true); }));

  function rowsOf(kind) {
    return [...document.querySelectorAll(`#res-${kind} tr.hit`)].map(tr => {
      const r = tr.querySelector('.rk .rank');
      return r && {
        rank: +r.textContent.replace('#', ''), tr,
        date: tr.querySelector('td.mono').textContent.trim(),
        key: (tr.dataset.k || '').split(':').slice(1).join(':'),
        hits: tr.querySelector('td.hits').textContent.trim(),
        score: tr.querySelector('.num').textContent.trim(),
      };
    }).filter(Boolean).sort((a, b) => a.rank - b.rank);
  }
  const num = s => parseFloat(String(s).replace(/\./g, '').replace(',', '.')) || 0;
  function daysTo(key) {
    const m = key.match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return '';
    const now = new Date(), today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
    const d = Math.round((Date.UTC(+m[1], +m[2] - 1, +m[3]) - today) / 86400000);
    return d <= 0 ? 'hari ini' : d === 1 ? 'besok' : `${d} hari lagi`;
  }
  function openRow(r) {
    all.open = true;
    if (r.tr.getAttribute('aria-expanded') !== 'true') r.tr.click();
    r.tr.scrollIntoView({ block: 'center' });
  }
  function countUp(node, target, text) {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) { node.textContent = text; return; }
    const dec = (text.split(',')[1] || '').length, t0 = performance.now() + 150, dur = 500;
    const tick = now => {
      const k = Math.min(1, Math.max(0, (now - t0) / dur)), e = 1 - Math.pow(1 - k, 3);
      node.textContent = (target * e).toLocaleString('id-ID', { minimumFractionDigits: dec, maximumFractionDigits: dec });
      if (k < 1) requestAnimationFrame(tick); else node.textContent = text;
    };
    requestAnimationFrame(tick);
  }
  function build(force) {
    const kind = kindNow(), rows = rowsOf(kind);
    const nAll = document.querySelectorAll('#res-high tr.hit, #res-low tr.hit').length;
    all.querySelector('summary').textContent = `Semua proyeksi (${nAll.toLocaleString('id-ID')} tanggal)`;
    head.querySelectorAll('[data-k]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.k === kind)));
    const both = has('high') && has('low');
    head.querySelector('.cg-kind').hidden = !both;
    const seek = head.querySelector('.cg-seek');
    seek.hidden = both || !nAll;
    seek.textContent = `Yang dicari: swing ${kind}`;
    seek.title = (document.getElementById('top5-stat') || {}).textContent || '';
    right.classList.toggle('low', kind === 'low');
    syncMore();
    const sig = kind + '|' + rows.map(r => r.key + r.score + r.hits).join(';');
    if (!force && sig === lastSig) return;
    lastSig = sig;
    if (!rows.length) {
      hero.className = 'cg-empty';
      hero.textContent = nAll ? `Semua tanggal proyeksi swing ${kind} sudah lewat.` : 'Isi minimal dua swing high dan dua swing low untuk melihat proyeksi.';
      list.innerHTML = '';
      return;
    }
    const [first, ...rest] = rows;
    const [dow, dmy] = first.date.split(', ');
    const [day, ...my] = (dmy || '').split(' ');
    hero.className = 'cg-hero pop' + (kind === 'low' ? ' low' : '');
    hero.innerHTML = `<div class="cg-day"><span>${dow}</span><b>${day}</b><span>${my.join(' ')}</span></div>` +
      `<div class="cg-what"><b>Kandidat terkuat swing ${kind}</b>` +
      `<span>${first.hits} proyeksi jatuh di tanggal ini${daysTo(first.key) ? ' · ' + daysTo(first.key) : ''}</span></div>` +
      `<div class="cg-score"><div aria-label="skor ${first.score}"></div><small>skor</small></div>`;
    countUp(hero.querySelector('.cg-score div'), num(first.score), first.score);
    hero.onclick = () => openRow(first);
    hero.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openRow(first); } };
    const max = num(first.score) || 1;
    list.innerHTML = rest.length ? '<span class="hd">#</span><span class="hd">Tanggal</span><span class="hd r">Hit</span><span class="hd">Skor</span><span></span>' : '';
    rest.forEach((r, i) => {
      const row = el('div', 'row', `<span class="m rk">${r.rank}</span><span class="m">${r.date}</span><span class="m r">${r.hits}</span>` +
        `<span class="cg-trk"><i style="width:${Math.round(num(r.score) / max * 1000) / 10}%;animation-delay:${450 + i * 60}ms"></i></span>` +
        `<span class="m r">${r.score}</span>`);
      row.addEventListener('click', () => openRow(r));
      list.append(row);
    });
  }
  let frame = 0;
  const soon = () => { if (!frame) frame = requestAnimationFrame(() => { frame = 0; build(false); }); };
  const mo = new MutationObserver(soon);
  ['#res-high', '#res-low', '#top5Title', '#list-high', '#list-low'].forEach(id => {
    const n = $(id); if (n) mo.observe(n, { childList: true, subtree: true, characterData: true });
  });
  if (top5) mo.observe(top5, { attributes: true, attributeFilter: ['hidden'] });
  build(true);

  // ---------- the frame grows with the page: no scroll bar inside the app ----------
  const fit = () => {
    try {
      const f = window.frameElement;
      if (f) f.style.height = Math.ceil(document.documentElement.scrollHeight) + 'px';
    } catch (e) { /* not same-origin: keep the fixed height */ }
  };
  new ResizeObserver(fit).observe(document.body);
  fit();
})();
