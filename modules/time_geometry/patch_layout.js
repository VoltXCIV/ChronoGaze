// ChronoGaze patch: the Calculator laid out as in the design.
// The result on top at full width (the strongest next swing date as a gold card, #2–#5 as
// small cards, every projection folded under "Semua proyeksi"), then "Pengaturan" folded under
// one summary line (market, Fibonacci ratios, ±1 bar, cross factor, the swing dates). The tool's own panels are moved, not copied, so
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
.cg-grid{display:flex;flex-direction:column;gap:16px}
.cg-col{background:#171a21;border:1px solid #2a2f3a;border-radius:16px;padding:20px;display:flex;flex-direction:column;gap:16px;min-width:0}
.cg-set{padding:0;gap:0}
.cg-sethead{all:unset;box-sizing:border-box;display:flex;align-items:center;gap:12px;padding:16px 20px;cursor:pointer;border-radius:16px;width:100%}
.cg-sethead:focus-visible{outline:2px solid #e8b931;outline-offset:2px}
.cg-sethead .cg-h{font-size:17px!important;flex:none}
.cg-sum{display:flex;flex-wrap:wrap;gap:6px;flex:1;min-width:0}
.cg-sum span{background:#1e222b;border:1px solid #2a2f3a;border-radius:99px;padding:2px 10px;color:#a3acba;font-size:12px;white-space:nowrap}
.cg-chev{flex:none;width:8px;height:8px;margin:0 4px 4px;border:solid #a3acba;border-width:0 2px 2px 0;transform:rotate(45deg);transition:transform .2s ease}
.cg-set.open .cg-chev{transform:translateY(4px) rotate(-135deg)}
.cg-sethead:hover .cg-h{color:#f5d36b!important}
.cg-sethead:hover .cg-chev{border-color:#f5d36b}
.cg-setbody{display:none;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:28px;padding:16px 20px 20px;border-top:1px solid #2a2f3a}
.cg-set.open .cg-setbody{display:grid}
.cg-setbody>div{display:flex;flex-direction:column;gap:16px;min-width:0}
@media (max-width:760px){.cg-setbody{grid-template-columns:1fr}}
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
.cg-swings .series>.row:first-child{flex-wrap:wrap;gap:6px;flex-direction:column;align-items:flex-start!important}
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
.cg-list{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.cg-mini{all:unset;box-sizing:border-box;display:flex;flex-direction:column;gap:6px;background:#1e222b;border:1px solid transparent;border-radius:10px;padding:10px 12px;cursor:pointer;min-width:0}
.cg-mini:hover{border-color:#e8b93166}
.cg-mini:focus-visible{outline:2px solid #e8b931;outline-offset:2px}
.cg-mini .top{display:flex;justify-content:space-between;font-size:12px;color:#a3acba}
.cg-mini .d{font:14px 'JetBrains Mono',monospace;color:#e9ecf1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cg-mini .bot{display:flex;align-items:center;gap:8px}
.cg-mini .bot .cg-trk{flex:1}
.cg-mini .s{font:13px 'JetBrains Mono',monospace;color:#e9ecf1}
.cg-trk{height:6px;background:#2a2f3a;border-radius:6px;overflow:hidden}
.cg-trk i{display:block;height:100%;background:#e8b931;border-radius:6px;transform-origin:left;animation:cg-grow .4s cubic-bezier(.2,.7,.2,1) both}
.cg-res.low .cg-trk i{background:#5b9cf5}
@media (max-width:520px){
  .cg-col{padding:16px}
  .cg-list{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .cg-sethead{flex-wrap:wrap;padding:14px 16px}
  .cg-sum{order:3;flex-basis:100%}
  .cg-chev{margin-left:auto}
  .cg-setbody{padding:14px 16px 16px}
  .cg-hero{gap:12px;padding:14px}
  .cg-what b{font-size:15px}
  .cg-score div{font-size:26px}
}
.cg-empty{padding:18px;border-radius:12px;border:1px dashed #3a4150;color:#a3acba;font-size:14px}
@keyframes cg-grow{from{transform:scaleX(0)}}
@keyframes cg-pop{0%{opacity:0;transform:scale(.96)}60%{opacity:1;transform:scale(1.015)}100%{transform:none}}
.cg-hero.pop{animation:cg-pop .45s cubic-bezier(.2,.7,.2,1) both}
@media (prefers-reduced-motion:reduce){.cg-trk i,.cg-hero.pop{animation:none}.cg-fold>summary::before,.cg-chev{transition:none}}
`);
  document.head.appendChild(css);

  // ---------- Pengaturan: folded under one line that sums up the setup ----------
  const left = el('section', 'cg-col cg-set');
  left.setAttribute('aria-label', 'Pengaturan');
  const setHead = el('button', 'cg-sethead', '<h2 class="cg-h">Pengaturan</h2><span class="cg-sum"></span><span class="cg-chev" aria-hidden="true"></span>');
  setHead.type = 'button';
  const body = el('div', 'cg-setbody');
  body.id = 'cgSetBody';
  setHead.setAttribute('aria-controls', body.id);
  const colA = el('div'), colB = el('div');
  body.append(colA, colB);
  left.append(setHead, body);
  const OPEN_KEY = 'cg.tg.setOpen';
  const setOpen = on => {
    left.classList.toggle('open', on);
    setHead.setAttribute('aria-expanded', String(on));
    try { localStorage.setItem(OPEN_KEY, on ? '1' : '0'); } catch (e) { /* private mode */ }
  };
  setHead.addEventListener('click', () => setOpen(!left.classList.contains('open')));
  let wasOpen = false;
  try { wasOpen = localStorage.getItem(OPEN_KEY) === '1'; } catch (e) { /* private mode */ }
  setOpen(wasOpen);

  const seg = $('.market-bar .seg');
  if (seg) colA.append(seg);
  [...document.querySelectorAll('#panelSettings > details.group')].forEach(d => colA.append(d));
  const swings = el('div', 'cg-swings');
  [...document.querySelectorAll('.main .two.v-input > .series')].forEach(s => swings.append(s));
  colB.append(swings);
  const more = el('button', 'cg-more');
  more.type = 'button';
  colB.append(more);
  colB.append(el('p', 'cg-note', 'Diisi otomatis dari swing di grafik. Hapus centang untuk tidak memakai satu tanggal.'));
  const cal = el('details', 'cg-fold', '<summary>Kalender pasar &amp; libur bursa</summary>');
  ['#panelWeekend', '#panelHolidays'].forEach(id => { const p = $(id); if (p) cal.append(p); });
  colB.append(cal);

  const sum = setHead.querySelector('.cg-sum');
  function syncSum() {
    const q = s => document.querySelector(s);
    const market = (q('.cg-set .seg [aria-checked=true]') || {}).textContent || '';
    const ratios = document.querySelectorAll('#fchips [aria-pressed=true]').length;
    const tolOn = q('#tolOn'), tolW = q('#tolW'), crossOn = q('#crossOn'), crossW = q('#crossW');
    const tolTxt = tolW && tolW.selectedOptions[0] ? tolW.selectedOptions[0].textContent.split(' ')[0] : '';
    const used = k => document.querySelectorAll(`#list-${k} .chk input:checked`).length;
    const parts = [
      market.trim(),
      `${ratios} rasio`,
      tolOn && tolOn.checked ? `±1 bar ${tolTxt}`.trim() : '±1 bar mati',
      crossOn && crossOn.checked ? `Faktor silang ×${(crossW && crossW.value) || 1}` : 'Faktor silang mati',
      `${used('high')} high · ${used('low')} low`,
    ].filter(Boolean);
    sum.innerHTML = '';
    parts.forEach(p => sum.append(el('span', '', p.replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]))));
  }
  ['input', 'change', 'click'].forEach(ev => body.addEventListener(ev, () => setTimeout(syncSum, 0)));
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
  grid.append(right, left);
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
    syncSum();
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
    list.innerHTML = '';
    rest.forEach((r, i) => {
      // "Kam, 10 Des 26" -> "Kam, 10 Des": the year is the card's, said once in the hero
      const short = r.date.replace(/^(\S+ \d+ \S+) \d{2}(?=$| )/, '$1');
      const card = el('button', 'cg-mini', `<span class="top"><span>#${r.rank}</span><span>${r.hits} hit</span></span>` +
        `<span class="d" title="${r.date}">${short}</span>` +
        `<span class="bot"><span class="cg-trk"><i style="width:${Math.round(num(r.score) / max * 1000) / 10}%;animation-delay:${450 + i * 60}ms"></i></span>` +
        `<span class="s">${r.score}</span></span>`);
      card.type = 'button';
      card.setAttribute('aria-label', `#${r.rank} ${r.date}, ${r.hits} proyeksi, skor ${r.score}`);
      card.addEventListener('click', () => openRow(r));
      list.append(card);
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
      // measure the content, not the document: the document is never shorter than the frame,
      // so it would let the frame grow but never shrink again
      if (f) f.style.height = Math.ceil(grid.getBoundingClientRect().bottom + window.scrollY + 8) + 'px';
    } catch (e) { /* not same-origin: keep the fixed height */ }
  };
  new ResizeObserver(fit).observe(grid);
  fit();
})();
