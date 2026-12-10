// ChronoGaze patch: the Calendar laid out as in the design. Runs after patch_aspect_calendar.js
// and reshapes what it draws, so every calculation, chip click and popup works as before.
// - the day stepper (‹ date ›) and a "Hari ini" button on top, with a legend for the data
//   loaded in the app (window.CHRONOGAZE_ACTIVE), whose chip is gold everywhere;
// - "Disepakati ketiga aspek" as one card that turns gold when something matches all three;
// - Moon, Sun and planet in sign as cards in two columns: kind, "Bulan di Sagitarius",
//   when, the stocks, then the sectors.
(function () {
  const page = document.getElementById('page-acal');
  const one = document.getElementById('acOne');
  if (!page || !one) return;
  const ACTIVE = String(window.CHRONOGAZE_ACTIVE || '').toUpperCase();
  const PLANET = { Sun: 'Matahari', Moon: 'Bulan', Mercury: 'Merkurius', Venus: 'Venus', Mars: 'Mars', Jupiter: 'Jupiter',
                   Saturn: 'Saturnus', Uranus: 'Uranus', Neptune: 'Neptunus', Pluto: 'Pluto' };
  const SIGN = { Sagittarius: 'Sagitarius', Aquarius: 'Akuarius' };
  const KIND = { 'Moon in Sign': 'Bulan di rasi', 'Sun in Sign': 'Matahari di rasi', 'Planet in Sign': 'Planet di rasi' };
  const LAB = { Sector: 'Sektor', Commodity: 'Komoditas' };
  const ELEMENT = { Fire: 'Api', Earth: 'Tanah', Air: 'Udara', Water: 'Air' };
  const SHOWN = 12;   // stock chips per card before "+N lainnya", as in the design
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; };

  document.head.append(el('style', '', `
#page-acal .ac-one{background:none!important;border:0!important;padding:0!important;box-shadow:none!important}
.cg-top{display:flex;justify-content:space-between;align-items:center;gap:12px 16px;flex-wrap:wrap;margin:0 0 16px}
.cg-top .ac-nav{margin:0;justify-content:flex-start;gap:4px;background:#171a21;border:1px solid #2a2f3a;border-radius:12px;padding:4px}
.cg-top .ac-step{width:40px;height:40px;color:#e9ecf1;font-size:20px;border-radius:8px}
.cg-top .ac-date{font:15px 'JetBrains Mono',monospace;color:#e9ecf1;min-height:40px;padding:0 10px;border-radius:8px;white-space:nowrap}
.cg-top .ac-date svg{width:16px;height:16px;color:#a3acba}
.cg-today{height:40px;padding:0 12px;border:0;border-radius:8px;background:#1e222b;color:#e9ecf1;font:600 13px Inter,sans-serif;cursor:pointer;white-space:nowrap}
.cg-today:hover{background:#2a2f3a}
.cg-legend{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px;color:#a3acba}
.cg-legend .me{padding:4px 10px;border-radius:8px;background:#e8b931;color:#1a1406;font:600 13px 'JetBrains Mono',monospace}
.cg-legend .arrow{color:#e8b931;margin-left:8px}
.cg-hero-grp>h3,.cg-cards-src{display:none!important}
.ac-item.agree{display:grid;gap:12px;background:#171a21;border:1px solid #2a2f3a;border-radius:16px;padding:18px 20px}
.ac-item.agree.on{background:#2a2410;border-color:#e8b93166}
.ac-item.agree .ac-head{display:flex;flex-wrap:nowrap;gap:18px;align-items:center;font-size:inherit}
.cg-badge{flex:none;display:flex;align-items:center;justify-content:center;width:64px;height:64px;border-radius:50%;
  background:#2a2f3a;color:#a3acba;font:700 22px 'Space Grotesk',Inter,sans-serif}
.on .cg-badge{background:#e8b931;color:#1a1406}
.cg-ht{display:flex;flex-direction:column;gap:4px;min-width:0}
.cg-ht b{font-size:17px;color:#e9ecf1}
.cg-ht span{font-size:14px;color:#c9d0db}
.ac-item.agree:not(.on)>.ac-note{display:none}
.ac-item.agree .ac-src{font-size:12px;color:#a3acba}
.cg-cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin:16px 0}
@media (max-width:760px){.cg-cards{grid-template-columns:1fr}.cg-badge{width:48px;height:48px;font-size:18px}
  .ac-item.agree .ac-head{gap:12px}.cg-ht b{font-size:15px}.cg-ht span{font-size:13px}.cg-top .ac-step{width:34px}}
.cg-cards>.ac-item,.cg-cards>.ac-empty{background:#171a21;border:1px solid #2a2f3a;border-radius:16px;padding:18px;gap:12px;
  align-content:start;animation:cg-cal-in .3s ease-out both}
.cg-cards .ac-head{display:block}
.cg-k{display:block;font-size:12px;color:#a3acba}
.cg-cards>.ac-empty{color:#a3acba;font-size:14px}
.cg-cards>.ac-empty .cg-k{margin-bottom:6px}
.cg-tl{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.cg-tl b{font-size:17px;color:#e9ecf1}
.cg-tl .rx{color:#ff8a87}
.cg-when{margin-left:auto;font:13px 'JetBrains Mono',monospace;color:#a3acba}
.cg-cards .ac-row{display:flex!important;flex-wrap:nowrap;gap:8px;align-items:flex-start}
.cg-cards .ac-row+.ac-row{border-top:1px solid #222733;padding-top:10px}
.cg-cards .ac-row.em-row .ac-lab{display:none}
.cg-cards .ac-lab{flex:none;font-size:13px;color:#a3acba;line-height:26px;white-space:nowrap;min-width:0;width:auto}
.cg-cards .ac-row .ac-chips{flex:1;min-width:0}
#page-acal .ac-chips.em span{display:inline-flex;align-items:center;height:32px;padding:0 10px;border-radius:8px;
  background:#1e222b!important;border:1px solid #2a2f3a!important;border-left-width:3px!important;color:#c9d0db!important;
  font:13px 'JetBrains Mono',monospace;box-shadow:none!important;text-shadow:none!important;opacity:1}
#page-acal .ac-chips.em span.tA{border-left-color:#5b9cf5!important}
#page-acal .ac-chips.em span.tB{border-left-color:#26a69a!important}
#page-acal .ac-chips.em span.tC{border-left-color:#a3acba!important}
#page-acal .ac-chips.em span.tD{border-left-color:#ef5350!important}
#page-acal .ac-chips.em span.weak{border-style:dashed!important;opacity:.6}
#page-acal .ac-chips.em span.gold{background:#2a2410!important;border-color:#e8b931!important;color:#f5d36b!important;font-weight:600}
#page-acal .ac-chips.em span.cg-me{background:#e8b931!important;border-color:#e8b931!important;color:#1a1406!important;font-weight:600}
#page-acal .ac-chips.em span[data-s]:hover{outline:0;border-color:#e8b931!important;color:#f5d36b!important}
#page-acal .ac-chips.em span.cg-me:hover{color:#1a1406!important}
#page-acal .ac-chips:not(.em) span{padding:3px 10px;border-radius:99px;background:#1e222b;border:1px solid #2a2f3a;color:#c9d0db;
  font:13px Inter,sans-serif}
#page-acal .ac-chips:not(.em) span.gold{background:#2a2410;border-color:#e8b931;color:#f5d36b;box-shadow:none;text-shadow:none}
#page-acal .ac-more{border:0;background:none;color:#e8b931;font:600 13px Inter,sans-serif;height:32px;padding:0 8px;cursor:pointer}
#page-acal .ac-more:hover{color:#f5d36b}
#page-acal .ac-key.tA,#page-acal .ac-key.tB,#page-acal .ac-key.tC,#page-acal .ac-key.tD{background:#1e222b;color:#c9d0db;border:1px solid #2a2f3a;border-left-width:3px}
#page-acal .ac-key.tA{border-left-color:#5b9cf5}#page-acal .ac-key.tB{border-left-color:#26a69a}
#page-acal .ac-key.tC{border-left-color:#a3acba}#page-acal .ac-key.tD{border-left-color:#ef5350}
#page-acal .ac-key.gold{background:#2a2410;border:1px solid #e8b931;color:#f5d36b;box-shadow:none;text-shadow:none}
@keyframes cg-cal-in{from{opacity:0;transform:translateY(8px)}}
@media (prefers-reduced-motion:reduce){.cg-cards>.ac-item,.cg-cards>.ac-empty{animation:none}}
`));

  // ---------- top bar: day stepper + "Hari ini", and the legend ----------
  const nav = page.querySelector('.ac-one .ac-nav');
  const top = el('div', 'cg-top');
  if (nav) {
    const today = el('button', 'cg-today', 'Hari ini');
    today.type = 'button';
    today.addEventListener('click', () => {
      const z = parseFloat((document.getElementById('tz') || {}).value);
      const iso = new Date(Date.now() + (isNaN(z) ? 7 : z) * 3600e3).toISOString().slice(0, 10);
      const inp = document.getElementById('acDate');
      if (inp && inp.value !== iso) { inp.value = iso; inp.dispatchEvent(new Event('change')); }
    });
    nav.append(today);
    top.append(nav);
  }
  top.append(el('div', 'cg-legend',
    (ACTIVE ? `<span class="me">${esc(ACTIVE)}</span><span>data aktif</span>` : '') +
    '<span class="arrow" aria-hidden="true">→</span><span>Klik emiten untuk download datanya lalu langsung backtest.</span>'));
  const oneSec = page.querySelector('.ac-one');
  (oneSec || one).before(top);

  // ---------- each render of the chosen day ----------
  function head(item, kind) {
    const h = item.querySelector('.ac-head');
    if (!h || h.dataset.cg) return;
    const b = h.querySelectorAll('b');
    const planet = b[0] ? b[0].textContent.trim() : '';
    const sign = b[1] ? b[1].textContent.trim() : '';
    const when = [...h.querySelectorAll('.when')].map(w => w.textContent.trim().replace(/^hingga /, 's/d ').replace(/^in /, 'di ')).map(w => ELEMENT[w] || w);
    const rx = h.querySelector('.rx');
    const title = sign ? `${PLANET[planet] || planet} di ${SIGN[sign] || sign}` : `${PLANET[planet] || planet} retrograde`;
    h.dataset.cg = '1';
    h.innerHTML = `<span class="cg-k">${esc(kind)}</span><span class="cg-tl"><b>${esc(title)}</b>` +
      (rx && sign ? '<span class="rx" title="Retrograde">℞</span>' : '') +
      (when.length ? `<span class="cg-when">${esc(when.join(' · '))}</span>` : '') + '</span>';
  }
  function rows(item) {
    item.querySelectorAll('.ac-row').forEach(r => {
      const lab = r.querySelector('.ac-lab');
      if (!lab) return;
      if (r.querySelector('.ac-chips.em')) r.classList.add('em-row');
      const t = lab.firstChild && lab.firstChild.nodeType === 3 ? lab.firstChild : null;
      if (t && LAB[t.nodeValue.trim()]) t.nodeValue = LAB[t.nodeValue.trim()];
    });
  }
  // the calendar shows 24 chips per card; the design 12: move the rest behind "+N lainnya"
  function fewer(root) {
    root.querySelectorAll('.cg-cards .ac-chips.em').forEach(box => {
      const shown = [...box.children].filter(c => c.matches('span[data-s]'));
      if (shown.length <= SHOWN) return;
      let rest = box.querySelector(':scope > .ac-rest'), more = box.querySelector(':scope > .ac-more');
      if (!rest) {
        rest = el('span', 'ac-rest'); rest.hidden = true;
        more = el('button', 'ac-more'); more.type = 'button';
        box.append(rest, more);
      }
      rest.prepend(...shown.slice(SHOWN));
      if (rest.hidden) more.textContent = `+${rest.children.length} lainnya`;
    });
  }
  function markActive(root) {
    if (!ACTIVE) return;
    root.querySelectorAll('.ac-chips.em span[data-s]').forEach(s => {
      const code = (s.firstChild && s.firstChild.nodeType === 3 ? s.firstChild.nodeValue : s.textContent).trim().toUpperCase();
      if (code !== ACTIVE) return;
      s.classList.add('cg-me');
      const box = s.parentElement.classList.contains('ac-rest') ? s.parentElement.parentElement : s.parentElement;
      box.prepend(s);   // first, also when it was behind "+N lainnya"
    });
  }
  function shape() {
    const groups = [...one.querySelectorAll(':scope > .ac-grp')];
    if (!groups.length || one.querySelector(':scope > .cg-cards')) return;
    const [agree, ...rest] = groups;
    agree.classList.add('cg-hero-grp');
    const item = agree.querySelector('.ac-item.agree');
    if (item) {
      const on = !item.querySelector(':scope > .ac-note');
      const n = item.querySelectorAll('.ac-chips.em span[data-s]').length;
      item.classList.toggle('on', on);
      const h = item.querySelector('.ac-head');
      if (h) h.innerHTML = `<span class="cg-badge">${on ? (n || '✓') : '0'}</span><span class="cg-ht"><b>Disepakati ketiga aspek</b><span>` +
        (on ? (n ? `${n} emiten didukung Bulan, Matahari dan planet sekaligus.`
                 : 'Sektor atau komoditas yang didukung Bulan, Matahari dan planet sekaligus.')
            : 'Hari ini tidak ada emiten atau sektor yang didukung Bulan, Matahari dan planet sekaligus.') + '</span></span>';
      rows(item);
    }
    const grid = el('div', 'cg-cards');
    let k = 0;
    rest.forEach(g => {
      const h3 = g.querySelector(':scope > h3');
      const kind = KIND[h3 ? h3.textContent.trim() : ''];
      if (!kind) return;                       // Bounce Prediction stays a full-width section below
      g.querySelectorAll('.ac-item, :scope > .ac-empty').forEach(it => {
        if (it.classList.contains('ac-item')) { head(it, kind); rows(it); }
        else it.prepend(el('span', 'cg-k', esc(kind)));
        it.style.animationDelay = `${100 + 60 * k++}ms`;
        grid.append(it);
      });
      g.classList.add('cg-cards-src');
    });
    agree.after(grid);
    fewer(one);
    markActive(one);
  }
  new MutationObserver(() => shape()).observe(one, { childList: true });
  shape();
})();
