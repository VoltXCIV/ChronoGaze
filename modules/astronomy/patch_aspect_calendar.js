// ChronoGaze: the Calendar page. Under the chart a month, beside it everything about the chosen day: its aspects and
// stations with their "Bounce Prediction" (Astro Tested Event.xlsx), and the tags and tickers favoured by the Moon, the Sun
// and the planets in their signs (Tag DB.xlsx, window.CHRONOGAZE_*).
// A planet counts for a day if it is in a listed sign at any time that day (local day at the UTC offset of the Sky
// Calculator); when it changes sign during the day the time is shown.
(function () {
  const A = window.Astronomy;
  if (!A) return;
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
  const CLOSED = new Set(window.CHRONOGAZE_CLOSED || []);   // BEI holidays, when they apply to the loaded data
  const TICKERS_SHOWN = 14;   // more are behind a "+N more" button

  const SIGNS = ['Aries', 'Taurus', 'Gemini', 'Cancer', 'Leo', 'Virgo',
                 'Libra', 'Scorpio', 'Sagittarius', 'Capricorn', 'Aquarius', 'Pisces'];
  const SYM = { Sun: '☉', Moon: '☽', Mercury: '☿', Venus: '♀', Mars: '♂', Jupiter: '♃',
                Saturn: '♄', Uranus: '♅', Neptune: '♆', Pluto: '♇' };
  const WD = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const DAY = 864e5;
  const pad = n => String(n).padStart(2, '0');
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const tz = () => { const e = document.getElementById('tz'); return e ? parseFloat(e.value) || 0 : 7; };
  const tzLabel = () => { const z = tz(); return z === 7 ? 'WIB' : z === 8 ? 'WITA' : z === 9 ? 'WIT' : 'UTC' + (z >= 0 ? '+' : '') + z; };
  const icon = d => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
  const LEFT = icon('M15 5l-7 7 7 7'), RIGHT = icon('M9 5l7 7-7 7'), CAL = icon('M4 6h16v14H4zM4 10h16M8 3v4M16 3v4');

  // ---------- page ----------
  document.body.insertAdjacentHTML('beforeend', `
<section class="ws-under" data-page="calendar">
  <div class="ws-head">
    <span class="pick-date"><button type="button" class="quiet title" id="acMonthBtn" aria-label="Choose a month"><span id="acMonthTxt"></span>${CAL}</button>
      <input type="month" id="acMonth" class="native" tabindex="-1" aria-hidden="true"></span>
    <span class="row"><button type="button" class="quiet icon" data-mstep="-1" aria-label="Previous month">${LEFT}</button>
      <button type="button" class="quiet" id="acToday">Today</button>
      <button type="button" class="quiet icon" data-mstep="1" aria-label="Next month">${RIGHT}</button></span>
  </div>
  <div class="ws-pane">
    <div id="acSum" class="cal-sum"></div>
    <div id="acCal" class="cal"></div>
    <div class="ws-pad cal-key">
      <p class="ws-note"><span class="k"><span class="sym">☽♏&#xFE0E;</span> planet in or entering a sign</span><span class="k a-soft"><span class="sym">☉△&#xFE0E;♂&#xFE0E;</span> easy aspect</span>
        <span class="k a-hard"><span class="sym">☉□&#xFE0E;♂&#xFE0E;</span> hard aspect, with its exact time</span>
        <span class="k"><span class="sym">☿&#xFE0E;℞</span> <span class="sym">☿&#xFE0E;D</span> station retrograde, direct</span><span class="k au">★ bounce predictions; a gold underline marks a proven event</span></p>
      <p class="ws-note"><span class="k">Liquidity tier: <span class="tk tA">A</span> <span class="tk tB">B</span> <span class="tk tC">C</span> <span class="tk tD">D</span></span>
        Tickers without a tier are not shown.</p>
      <p class="ws-note">The Sun, Mercury and Venus appear in a day only when they change sign; the line above the month says where they stand on the 1st.
        <span class="au">✦</span> marks what benefits from Mercury retrograde: gold (Emas) rises with it for the whole period, which is rare and fairly reliable. Dimmed tags are second class:
        Saturn tags shared with Mars push less. Times are <span id="acTz"></span>, tropical zodiac.</p>
    </div>
  </div>
</section>
<aside class="ws-side" data-page="calendar">
  <div class="ws-head day-head">
    <button type="button" class="quiet icon" data-step="-1" aria-label="Previous day">${LEFT}</button>
    <span class="pick-date"><button type="button" class="quiet title" id="acDateBtn" aria-label="Choose a date"><span id="acDateTxt"></span>${CAL}</button>
      <input type="date" id="acDate" class="native" tabindex="-1" aria-hidden="true"></span>
    <button type="button" class="quiet icon" data-step="1" aria-label="Next day">${RIGHT}</button>
  </div>
  <div class="ws-tabs" role="tablist" id="acTabs">
    <button type="button" role="tab" data-t="0" aria-selected="true">Aspects <span id="acStars"></span></button>
    <button type="button" role="tab" data-t="1" aria-selected="false">Signs and tickers</button>
  </div>
  <div class="ws-pane" id="acEvents"></div>
  <div class="ws-pane" id="acSigns" hidden></div>
</aside>`);

  const css = document.createElement('style');
  css.textContent = `
    .title{display:inline-flex;align-items:center;gap:8px;font-size:13.5px;font-weight:600}.title .ic{color:var(--muted)}
    .pick-date{position:relative}.native{position:absolute;left:50%;bottom:0;width:1px;height:1px;opacity:0;pointer-events:none;border:0;padding:0}
    .day-head{flex-wrap:nowrap}
    /* month */
    .cal-sum{padding:6px 14px;font-size:12.5px;color:var(--muted)}
    .ws-under[data-page=calendar] .ws-pane{position:relative}
    .cal{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));border-top:1px solid var(--thin)}
    .cal>*{border-right:1px solid var(--thin);border-bottom:1px solid var(--thin)}.cal>:nth-child(7n){border-right:0}
    .cal-wd{padding:4px 8px;color:var(--muted);font-size:12px}
    .cal-cell{min-height:64px;padding:4px 7px 6px;display:flex;flex-direction:column;gap:3px;min-width:0;overflow:hidden;font-size:12.5px;cursor:pointer}
    .cal-cell:hover{background:var(--surface2)}.cal-cell.out{color:var(--muted);background:var(--panel)}.cal-cell.out .cal-evs{opacity:.6}
    .cal-cell.sel{background:var(--accent-soft);box-shadow:inset 0 0 0 1.5px var(--accent)}
    .cal-top{display:flex;gap:7px;align-items:baseline;color:var(--muted)}.cal-n{font-size:14px;font-weight:600;color:var(--ink)}.out .cal-n{color:inherit}
    .cal-cell.today .cal-n{color:var(--accent);text-decoration:underline;text-underline-offset:3px}
    .cal-pv{margin-left:auto;color:var(--accent);white-space:nowrap}
    .cal-evs{display:flex;flex-wrap:wrap;gap:2px 8px}.ev{white-space:nowrap;color:var(--muted)}.ev:hover{color:var(--ink)}
    .ev .a-soft,.ev .a-hard,.ev .a-conj{font-size:13.5px}.ev.pv{box-shadow:inset 0 -1.5px var(--accent);color:var(--ink)}
    .cal-shut{font-size:11.5px;color:var(--muted)}
    .cal-key .k{display:inline-block;margin-right:16px}
    /* the day */
    .er{border-bottom:1px solid var(--thin)}.er>summary{list-style:none;cursor:pointer;display:flex;gap:9px;align-items:center;padding:7px 14px}
    .er>summary::-webkit-details-marker{display:none}.er>summary:hover{background:var(--surface2)}
    .er>summary::before{content:"";width:6px;height:6px;flex:none;border:solid var(--muted);border-width:0 1.5px 1.5px 0;transform:rotate(-45deg);transition:transform .15s}
    .er[open]>summary::before{transform:rotate(45deg)}
    .er .gg{min-width:52px;font-size:14px}.er .nm{flex:1;min-width:0}.er .in{padding:0 14px 12px}
    .er table{margin-top:6px}.er :is(th,td){padding:4px 5px;white-space:normal;background:none;vertical-align:top;position:static}.er :is(th,td):first-child{padding-left:0}.er :is(th,td):last-child{padding-right:0}
    .ci{display:grid;gap:7px}.ci+.ci{border-top:1px solid var(--thin);margin-top:10px;padding-top:10px}.cr{display:grid;gap:4px}
    /* ticker: the dot is its liquidity tier */
    .tk{font-size:12px;font-weight:500;display:inline-flex;align-items:center;gap:5px;padding:2px 7px;background:var(--bg);border:0;border-radius:4px;color:var(--ink);white-space:nowrap}
    .tk::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--t)}
    .tA{--t:#7FB2F0}.tB{--t:#6CC08E}.tC{--t:#FCB315}.tD{--t:#F07A88}
    button.tk:hover{background:var(--line)}.tk.gold{box-shadow:inset 0 0 0 1px var(--accent);color:var(--accent)}.tk.weak{opacity:.62}.tk.busy{opacity:.5;cursor:progress}
    .more{font-size:12px;padding:1px 8px;color:var(--accent);border-color:transparent}.rest{display:contents}
    .tip{position:fixed;z-index:50;width:290px;max-width:calc(100vw - 16px);pointer-events:none;background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:10px 12px;
      font-size:12.5px;line-height:1.4;box-shadow:0 8px 24px rgba(0,0,0,.4)}
    .tip .l{color:var(--muted);font-size:12px;margin-top:7px}
    .tip .tg{display:flex;flex-wrap:wrap;gap:4px;margin-top:3px}.tip .tg b{font-weight:400;border:1px solid var(--line);border-radius:10px;padding:0 7px;font-size:12px}
    .tip .tg b.on,.tip .tg b.gold{background:var(--accent-soft);border-color:var(--accent)}.tip .tg b.weak{opacity:.62}
    /* one column: the month first, then the day; small boxes keep the date, the Moon's sign and the number of predictions */
    .narrow .ws-side[data-page=calendar]{order:3}
    .narrow .cal-cell{min-height:56px;padding:4px;gap:0}.narrow .cal-top{flex-direction:column;gap:0;line-height:1.35}.narrow .cal-pv{margin:0}
    .narrow :is(.cal-evs,.cal-shut){display:none}.narrow .cal-wd{padding:4px;font-size:11.5px}
    .narrow .cal-dots{display:flex}.cal-dots{display:none;gap:3px;margin-top:auto}.cal-dots i{width:5px;height:5px;border-radius:50%;background:var(--asp-soft)}.cal-dots i.st{background:var(--retro)}`;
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

  // ---------- tags and tickers ----------
  const hm = date => { const l = new Date(date.getTime() + tz() * 3600e3); return `${pad(l.getUTCHours())}:${pad(l.getUTCMinutes())}`; };
  const whenOf = seg => seg.from ? `from ${hm(seg.from)}` : seg.to ? `until ${hm(seg.to)}` : '';
  const splitTags = str => String(str || '').split(';').map(x => x.trim()).filter(Boolean);
  const uniq = list => { const seen = new Set(); return list.filter(t => { const k = t.toLowerCase(); return seen.has(k) ? false : seen.add(k); }); };
  // tags: [{t: text, c: '' | 'gold' | 'weak', title}]
  const chips = list => `<div class="chips">${list.map(x =>
    `<span class="chip${x.c === 'gold' ? ' on' : x.c ? ' weak' : ''}"${x.title ? ` title="${esc(x.title)}"` : ''}>${x.c === 'gold' ? '<span class="au">✦</span>' : ''}${esc(x.t)}</span>`).join('')}</div>`;
  // Stocks with at least one of the card's tags. A stock takes the best rank
  // among its matching tags (gold > normal > weak); stronger and wider matches first.
  const RANK = { gold: 3, '': 2, weak: 1 };
  function tickersFor(tags) {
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
  // data-s = stock index, data-h = boosted tags as "tag:level|..." for the hover bubble
  const tickerChip = (st, cls, tags) => `<button type="button" class="tk t${st.tier} ${cls}" data-s="${st.i}" data-h="${esc(tags)}">${cls === 'gold' ? '✦ ' : ''}${esc(st.code)}</button>`;
  function tickerRow(list) {
    if (!list.length) return '';
    const chip = m => tickerChip(m.st, CLS[m.rank], m.hit.map((t, k) => t + ':' + m.lv[k]).join('|'));
    const rest = list.slice(TICKERS_SHOWN);
    return row(`Tickers <span class="num">${list.length}</span>`, `<div class="chips">${list.slice(0, TICKERS_SHOWN).map(chip).join('')}` + (rest.length
      ? `<span class="rest" hidden>${rest.map(chip).join('')}</span><button type="button" class="more" data-n="${rest.length}">+${rest.length} more</button>` : '') + '</div>');
  }
  const row = (lab, html) => `<div class="cr"><span class="mu sm">${lab}</span>${html}</div>`;
  const tagRow = (lab, tags) => tags.length ? row(lab, chips(tags)) : '';
  const card = (head, ...rows) => `<div class="ci"><div class="row">${head}</div>${rows.join('')}</div>`;
  const inSign = (body, sign, ...more) => `<span class="sym au">${SYM[body] || '•'}&#xFE0E;</span><b>${esc(body)} in ${esc(sign)}</b>${more.filter(Boolean).map(x => `<span class="mu sm">${x}</span>`).join('')}`;

  function moonCards(t0, t1) {
    return signsDuring('Moon', t0, t1).map(seg => {
      const tags = splitTags(MOON_SIGNS[seg.sign]).map(t => ({ t }));
      return { tags, html: card(inSign('Moon', seg.sign, whenOf(seg)), tickerRow(tickersFor(tags)), tagRow('Sector', tags),
        tags.length ? '' : '<p class="mu">The Moon in Sign sheet has no tags for this sign.</p>') };
    });
  }
  function sunCards(t0, t1) {
    return signsDuring('Sun', t0, t1).map(seg => {
      const info = SUN_SIGNS[seg.sign] || {};
      const bias = splitTags(info.bias).map(t => ({ t })), win = splitTags(info.winners).map(t => ({ t }));
      const tags = uniq([...bias, ...win].map(x => x.t)).map(t => ({ t }));
      return { tags, html: card(inSign('Sun', seg.sign, info.element ? esc(info.element) : '', whenOf(seg)), tickerRow(tickersFor(tags)),
        tagRow('Bias and basket', bias), tagRow('Winners of the last 5 years', win),
        tags.length ? '' : '<p class="mu">The Sun in Sign sheet has no tags for this sign.</p>') };
    });
  }
  // Tags of one planet card (weak and gold marked), also used by "shared by all three".
  function planetTags(e) {
    const r = e.rule, weak = weakTags(r.planet);
    const tag = t => weak.has(t.toLowerCase())
      ? { t, c: 'weak', title: `Shared with ${WEAKER_COPY_OF[r.planet]}; ${r.planet} pushes it less` } : { t };
    const sector = e.boostOnly ? [] : r.sector.map(tag);
    const commodity = e.boostOnly ? [] : r.commodity.map(tag);
    for (const t of e.boost || []) {
      const i = commodity.findIndex(x => x.t.toLowerCase() === t.toLowerCase());
      const gold = { t, c: 'gold', title: `${t} benefits for the whole ${r.planet} retrograde` };
      if (i >= 0) commodity[i] = gold; else commodity.push(gold);
    }
    return { sector, commodity };
  }
  function planetCard(e) {
    const r = e.rule, { sector, commodity } = planetTags(e);
    const rx = '<span class="au" title="Retrograde">℞</span>';
    const head = e.boostOnly ? `<span class="sym au">${SYM[r.planet]}&#xFE0E;</span><b>${esc(r.planet)} retrograde</b>${rx}<span class="mu sm">in ${esc(e.sign)}</span>`
      : inSign(r.planet, e.sign, e.retro ? rx : '', whenOf(e));
    const note = RETRO_BOOST[r.planet] || WEAKER_COPY_OF[r.planet] ? '' : r.note;   // those two notes are drawn on the tags
    return card(head, tickerRow(tickersFor([...sector, ...commodity])), tagRow('Sector', sector), tagRow('Commodity', commodity),
      note ? `<p class="mu sm">${esc(note)}</p>` : '');
  }
  // Shared = a tag in Moon in Sign AND Sun in Sign AND Planet in Sign of the day;
  // a ticker is shared when it carries a tag from each of the three (may be different tags).
  function sharedHtml(moon, sun, planets) {
    const moonSet = new Set(moon.flatMap(c => c.tags.map(x => x.t.toLowerCase())));
    const sunSet = new Set(sun.flatMap(c => c.tags.map(x => x.t.toLowerCase())));
    const pt = planets.map(planetTags);
    const pSector = pt.flatMap(x => x.sector), pComm = pt.flatMap(x => x.commodity);
    const planetSet = new Set([...pSector, ...pComm].map(x => x.t.toLowerCase()));
    const all3 = t => moonSet.has(t) && sunSet.has(t) && planetSet.has(t);
    const commSet = new Set(pComm.map(x => x.t.toLowerCase()));
    const shared = uniq([...pSector, ...pComm].map(x => x.t).filter(t => all3(t.toLowerCase())));
    const sector = shared.filter(t => !commSet.has(t.toLowerCase())).map(t => ({ t }));
    const commodity = shared.filter(t => commSet.has(t.toLowerCase())).map(t => ({ t }));
    const allTags = [...pSector, ...pComm, ...moon.flatMap(c => c.tags), ...sun.flatMap(c => c.tags)];
    const em = tickersFor(allTags).filter(m => {
      const lc = m.hit.map(t => t.toLowerCase());
      return lc.some(t => moonSet.has(t)) && lc.some(t => sunSet.has(t)) && lc.some(t => planetSet.has(t));
    });
    return (em.length || sector.length || commodity.length
      ? `<div class="ci">${tickerRow(em)}${tagRow('Sector', sector)}${tagRow('Commodity', commodity)}</div>`
      : '<p class="mu">No ticker, sector or commodity is shared by the three on this day.</p>') +
      '<p class="ws-note" style="margin-top:8px">Sector and commodity: tags that all three have. Tickers: at least one tag from each of the three.</p>';
  }
  function signsHtml(y, m, d) {
    const s = dayStart(y, m, d);
    const t0 = A.MakeTime(s), t1 = A.MakeTime(new Date(s.getTime() + DAY));
    const planets = entriesFor(y, m, d), moon = moonCards(t0, t1), sun = sunCards(t0, t1);
    const block = (title, inner) => `<div class="block"><h3>${title}</h3>${inner}</div>`;
    return block('Shared by Moon, Sun and planet signs', sharedHtml(moon, sun, planets)) +
      block('Moon in sign', moon.map(c => c.html).join('')) +
      block('Sun in sign', sun.map(c => c.html).join('')) +
      block('Planet in sign', planets.length ? planets.map(planetCard).join('') : '<p class="mu">No planet stands in a sign listed on the Planet in Sign sheet on this day.</p>');
  }

  const $ = id => document.getElementById(id);
  const label = (y, m, d) => `${WD[new Date(Date.UTC(y, m, d)).getUTCDay()]} ${pad(d)}/${pad(m + 1)}/${pad(y % 100)}`;
  const parts = iso => { const p = iso.split('-').map(Number); return [p[0], p[1] - 1, p[2]]; };
  const isoOf = (y, m, d) => new Date(Date.UTC(y, m, d)).toISOString().slice(0, 10);
  const todayIso = () => new Date(Date.now() + tz() * 3600e3).toISOString().slice(0, 10);

  // ---------- events ----------
  // Per day: Moon / Sun / Mercury / Venus in sign, every planet-aspect-planet at its exact
  // time, station retrograde / direct, the planets that are retrograde, and the "Bounce
  // Prediction" rows of Astro Tested Event.xlsx (window.CHRONOGAZE_PROVEN, by event name;
  // names as shared/backtest.py writes them: "Mars Conjunction Saturn", "Moon in Aries",
  // "Mercury station retrograde").
  const PROVEN = window.CHRONOGAZE_PROVEN || {};
  const BODIES = ['Sun', 'Moon', 'Mercury', 'Venus', 'Mars', 'Jupiter', 'Saturn', 'Uranus', 'Neptune', 'Pluto'];
  const ASPECTS = [['Conjunction', 0, '☌'], ['Sextile', 60, '✶'], ['Square', 90, '□'], ['Trine', 120, '△'], ['Opposition', 180, '☍']];
  const ASP_CLS = { Conjunction: 'a-conj', Sextile: 'a-soft', Trine: 'a-soft', Square: 'a-hard', Opposition: 'a-hard' };
  const ZOD = ['♈', '♉', '♊', '♋', '♌', '♍', '♎', '♏', '♐', '♑', '♒', '♓'];
  const SIGN_BODIES = ['Moon', 'Sun', 'Mercury', 'Venus'];
  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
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

  // ---------- the month ----------
  let calY, calM, calDays = {};
  const glyphs = x => x.type === 'aspect' ? `<span class="${ASP_CLS[x.asp]}">${g(SYM[x.p])}${g(x.sym)}${g(SYM[x.q])}</span>` : `<span class="dn">${g(SYM[x.body])}${x.rx ? '℞' : 'D'}</span>`;
  const signName = (body, seg) => `${body} in ${seg.sign}`;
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
      for (let d = 1 - first; d <= nDays + tail; d++) {
        const [yy, mm, dd] = parts(isoOf(calY, calM, d));
        const info = dayInfo(yy, mm, dd, events);
        calDays[info.iso] = info;
        html += cellHtml(info, info.iso === today, info.iso === sel, d < 1 || d > nDays);
      }
      $('acSum').innerHTML = sumHtml(calDays[isoOf(calY, calM, 1)]);
    } catch (e) {
      $('acSum').innerHTML = `<span class="err">The calculation failed: ${esc(e.message)}</span>`;
    }
    $('acCal').innerHTML = html;
    const now = $('acCal').querySelector('.sel') || $('acCal').querySelector('.today'), pane = $('acCal').parentElement;
    pane.scrollTop = now ? now.offsetTop - $('acCal').offsetTop - 28 : 0;        // the week of the chosen day in view
  }
  // Line above the grid: where Sun, Mercury and Venus stand and which planets are retrograde on
  // the 1st (they change rarely, so the days show them only when they change).
  function sumHtml(info) {
    const signs = ['Sun', 'Mercury', 'Venus'].map(b =>
      `<span class="ev${info.signs[b].some(sg => PROVEN[signName(b, sg)]) ? ' pv' : ''}">${g(SYM[b])}${info.signs[b].map(sg => zs(sg.sign)).join('›')}</span>`).join(' ');
    return `On 1 ${MONTHS[calM]}: ${signs}${info.rx.length ? `, retrograde ${info.rx.map(b => g(SYM[b])).join(' ')}` : ''}`;
  }
  // `out` = a date of the previous / next month filling the grid. data-k = the event of the day that a click opens.
  function cellHtml(info, isToday, isSel, out) {
    const pv = nm => PROVEN[nm] ? ' pv' : '';
    const signs = SIGN_BODIES.filter(b => b === 'Moon' || info.signs[b].length > 1).map(b => {
      const nm = info.signs[b].map(sg => signName(b, sg));
      return `<span class="ev${nm.some(x => PROVEN[x]) ? ' pv' : ''}" data-k="${esc(nm.find(x => PROVEN[x]) || nm[0])}" title="${esc(info.signs[b].map(sg => `${signName(b, sg)} ${whenOf(sg)}`.trim()).join(', '))}">` +
        `${g(SYM[b])}${info.signs[b].map(sg => zs(sg.sign)).join('›')}</span>`;
    }).join(' ');
    const evs = info.evs.map(x => `<span class="ev${pv(x.name)}" data-k="${esc(x.name)}" title="${esc(x.name)}, ${hm(x.date)}">${glyphs(x)} ${hm(x.date)}</span>`).join('');
    const n = info.proven.length, shut = CLOSED.has(info.iso);
    return `<div class="cal-cell${isToday ? ' today' : ''}${isSel ? ' sel' : ''}${out ? ' out' : ''}" role="button" tabindex="0" data-d="${info.iso}" ` +
      `aria-label="${label(info.y, info.m, info.d)}, ${info.evs.length} aspects and stations, ${n} bounce predictions${shut ? ', BEI closed' : ''}">` +
      `<div class="cal-top"><span class="cal-n">${info.d}</span><span>${signs}</span>${n ? `<span class="cal-pv">★ ${n}</span>` : ''}</div>` +
      (shut ? '<div class="cal-shut">BEI closed</div>' : '') + `<div class="cal-evs">${evs}</div>` +
      `<div class="cal-dots">${info.evs.map(x => `<i class="${x.type === 'station' ? 'st' : ''}"></i>`).slice(0, 5).join('')}</div></div>`;
  }

  // ---------- the day ----------
  const EVENT_TXT = { Conjunction: '0° apart', Sextile: '60° apart', Square: '90° apart', Trine: '120° apart', Opposition: '180° apart' };
  const deg = l => `${Math.floor(l % 30)}° ${SIGNS[Math.floor(l / 30)]}`;
  const num = (v, nd = 1, sign = false) => v == null ? '—' : (sign && v > 0 ? '+' : '') + CG.num(v, nd);
  const pct = (v, nd = 1) => v == null ? '—' : num(v, nd) + '%';
  const codeChip = t => {
    const st = STOCKS.find(x => x.code === t);
    return st ? tickerChip(st, '', '') : `<b>${esc(t)}</b>`;
  };
  // "Bounce Prediction" table of one event: which tickers it moved, how often and which way.
  function provenHtml(name) {
    const rows = PROVEN[name];
    if (!rows) return '<p class="mu sm">No ticker has a proven bounce for this event yet.</p>';
    const sign = rows[0].cat === 'In Sign';
    const head = (sign ? ['Ticker', 'Periods', 'Trend changed', 'While in the sign', 'Swing on entry'] : ['Ticker', 'Samples', '% swing', 'Tendency', 'Lift'])
      .map((h, i) => `<th${i === 1 || i === 2 || i === 4 ? ' class="r"' : ''}>${h}</th>`).join('');
    const body = rows.map(r => {
      const note = r.note ? `<div class="mu sm">${esc(r.note)}</div>` : '';
      if (sign) {
        const up = (r.up ?? 50) >= 50;
        return `<tr><td>${codeChip(r.t)}${note}</td><td class="r">${num(r.per, 0)}</td><td class="r">${pct(r.tr)}</td>` +
          `<td><span class="${up ? 'up' : 'dn'}">${up ? '▲' : '▼'} up in ${num(r.up, 0)}%</span>, average ${num(r.chg, 2, true)}%</td><td class="r">${pct(r.sw)}</td></tr>`;
      }
      const low = (r.sl ?? 0) > (r.sh ?? 0);
      const how = low ? `<span class="up">▲ low ${num(r.sl, 0)}%</span>, then ${num(r.ml, 1, true)}%`
        : `<span class="dn">▼ high ${num(r.sh, 0)}%</span>, then ${num(r.mh, 1, true)}%`;
      return `<tr><td>${codeChip(r.t)}${note}</td><td class="r">${num(r.n, 0)}</td><td class="r">${pct(r.sw)}</td><td>${how}</td><td class="r">${num(r.lift, 2)}×</td></tr>`;
    }).join('');
    return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
  }
  const isOpen = {};          // event name -> opened or closed by hand on this day
  function eventRow(name, sym, when, text) {
    const rows = PROVEN[name];
    return `<details class="er" data-k="${esc(name)}"${isOpen[name] ? ' open' : ''}><summary><span class="gg">${sym}</span><span class="nm">${esc(name)}</span>` +
      (rows ? `<span class="au sm">★ ${rows.length} ticker${rows.length > 1 ? 's' : ''}</span>` : '') + `<span class="mu">${when}</span></summary>` +
      `<div class="in"><p class="mu">${text}</p>${provenHtml(name)}</div></details>`;
  }
  function eventsHtml(info) {
    const at = (b, date) => { const t = A.MakeTime(date); return `${b} ${deg(lon(b, t))}${retro(b, t) ? ' ℞' : ''}`; };
    const evs = info.evs.map(x => eventRow(x.name, glyphs(x), hm(x.date), x.type === 'aspect'
      ? `${EVENT_TXT[x.asp]}: ${at(x.p, x.date)}, ${at(x.q, x.date)}.`
      : `Stops and ${x.rx ? 'starts to move backwards' : 'moves forwards again'} at ${deg(lon(x.body, A.MakeTime(x.date)))}.` +
        (x.body === 'Mercury' && x.rx ? ' Gold (Emas) benefits while Mercury is retrograde.' : ''))).join('');
    const signs = SIGN_BODIES.flatMap(b => info.signs[b].map(sg => eventRow(signName(b, sg), `${g(SYM[b])}${zs(sg.sign)}`, whenOf(sg) || 'all day',
      'What this sign favours is under Signs and tickers.'))).join('');
    const mid = A.MakeTime(new Date(info.t0.date.getTime() + DAY / 2));
    const rx = info.rx.map(b => `${b} (${deg(lon(b, mid))})`).join(', ');
    return (evs || '<p class="mu ws-pad">No aspect or station on this day.</p>') + signs +
      `<div class="ws-pad"><p class="ws-note"><span class="au">℞</span> Retrograde: ${rx || 'none'}.${info.rx.includes('Mercury') ? ' Gold (Emas) benefits for the whole Mercury retrograde.' : ''}</p>` +
      `<p class="ws-note">Times are ${tzLabel()}. ★ lists the tickers whose own backtest passed (Astro Tested Event). % swing: how often a high or low falls within ±1 day of the event. Tendency: the usual kind of
        swing and the average move to the next one. Lift compares with an ordinary day. For a sign: "Trend changed" counts the periods whose trend changed, and "While in the sign" runs from the Open of the first day to the Close of the last.</p></div>`;
  }
  let shownIso = '';
  // open: the event to open; without it the first proven event of a new day opens
  function showDay(open) {
    const v = $('acDate').value || todayIso(), [y, m, d] = parts(v);
    $('acDateTxt').textContent = label(y, m, d);
    try {
      const info = calDays[v] || dayInfo(y, m, d, rangeEvents(y, m, d, d));
      if (v !== shownIso) {
        for (const k in isOpen) delete isOpen[k];
        const first = info.evs.map(x => x.name).find(n => PROVEN[n]) || info.proven[0];
        if (first && !open) isOpen[first] = true;
      }
      if (open) isOpen[open] = true;
      $('acStars').textContent = info.proven.length ? `★ ${info.proven.length}` : '';
      $('acEvents').innerHTML = eventsHtml(info);
      $('acSigns').innerHTML = signsHtml(y, m, d);
    } catch (e) { $('acEvents').innerHTML = `<p class="err ws-pad">The calculation failed: ${esc(e.message)}</p>`; }
    if (v !== shownIso) { $('acEvents').scrollTop = 0; $('acSigns').scrollTop = 0; }
    shownIso = v;
    document.querySelectorAll('.cal-cell').forEach(el => el.classList.toggle('sel', el.dataset.d === v));
    try { sessionStorage.setItem('cg.cursor', JSON.stringify({ view: 'calendar', d: v })); } catch (e) {}   // a line on the chart
    const row = open && [...$('acEvents').querySelectorAll('.er')].find(x => x.dataset.k === open);
    if (row) { setTab(0); row.scrollIntoView({ block: 'nearest' }); }
  }
  function setDate(iso, open) {
    $('acDate').value = iso;
    const [y, m] = parts(iso);
    if (y !== calY || m !== calM) { calY = y; calM = m; showMonth(); }
    showDay(open);
  }
  function setTab(i) {
    document.querySelectorAll('#acTabs button').forEach((b, k) => b.setAttribute('aria-selected', k === i));
    $('acEvents').hidden = i !== 0; $('acSigns').hidden = i !== 1;
  }

  const side = document.querySelector('.ws-side[data-page=calendar]'), under = document.querySelector('.ws-under[data-page=calendar]');
  $('acTabs').addEventListener('click', e => { const b = e.target.closest('button'); if (b) setTab(+b.dataset.t); });
  $('acEvents').addEventListener('toggle', e => { if (e.target.dataset.k) isOpen[e.target.dataset.k] = e.target.open; }, true);
  side.querySelectorAll('[data-step]').forEach(b => b.addEventListener('click', () => {
    const [y, m, d] = parts($('acDate').value || todayIso());
    setDate(isoOf(y, m, d + +b.dataset.step));
  }));
  const choose = id => { try { $(id).showPicker(); } catch (e) { $(id).focus(); } };
  $('acDateBtn').addEventListener('click', () => choose('acDate'));
  $('acDate').addEventListener('change', () => setDate($('acDate').value || todayIso()));
  $('acToday').addEventListener('click', () => setDate(todayIso()));
  function openCell(e) {
    const cell = e.target.closest('.cal-cell');
    if (!cell) return;
    const k = e.target.closest('[data-k]');
    setDate(cell.dataset.d, k ? k.dataset.k : '');
    if (document.documentElement.classList.contains('narrow')) side.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  $('acCal').addEventListener('click', openCell);
  $('acCal').addEventListener('keydown', e => { if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('.cal-cell')) { e.preventDefault(); openCell(e); } });
  under.querySelectorAll('[data-mstep]').forEach(b => b.addEventListener('click', () => {
    const t = new Date(Date.UTC(calY, calM + +b.dataset.mstep, 1));
    calY = t.getUTCFullYear(); calM = t.getUTCMonth();
    showMonth();
  }));
  $('acMonthBtn').addEventListener('click', () => choose('acMonth'));
  $('acMonth').addEventListener('change', () => {
    const v = $('acMonth').value;
    if (!/^\d{4}-\d{2}$/.test(v)) return;
    calY = +v.slice(0, 4); calM = +v.slice(5, 7) - 1;
    showMonth();
  });

  // ---- hover bubble on a ticker: code, all its tags, boosted tags, liquidity tier, trend
  const TIER_TXT = { A: 'most liquid', B: 'liquid', C: 'fairly liquid', D: 'less liquid' };
  const TREND = { Uptrend: ['up', '▲ Uptrend'], Downtrend: ['dn', '▼ Downtrend'], Sideways: ['au', '▬ Sideways'], Transition: ['tl', '⇄ Transition'], '': ['mu', 'No trend'] };
  const dmy = iso => iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(2, 4)}` : '';
  const tipEl = document.createElement('div');
  tipEl.className = 'tip'; tipEl.hidden = true;
  document.body.appendChild(tipEl);
  function tipHtml(chip) {
    const st = STOCKS[+chip.dataset.s];
    const lv = new Map(chip.dataset.h.split('|').filter(Boolean).map(x => { const k = x.lastIndexOf(':'); return [x.slice(0, k).toLowerCase(), +x.slice(k + 1)]; }));
    const cls = l => l === 3 ? 'gold' : l === 1 ? 'weak' : 'on';
    const boosted = st.tags.filter(t => lv.has(t.toLowerCase()));
    const tr = TRENDS[st.code];
    let trend;
    if (!tr) trend = '<span class="mu">Not in Tag DB yet (updated every day at 16:10 WIB).</span>';
    else if (!tr.trend) trend = '<span class="mu">No price data to work out a trend.</span>';
    else {
      const [c, t] = TREND[tr.trend] || TREND[''];
      trend = `<b class="${c}">${t}</b>` + (tr.since ? ` <span class="mu">since ${dmy(tr.since)}</span>` : '') +
              `<div class="mu">Prices until ${dmy(tr.last)}${tr.updated ? `, updated ${dmy(tr.updated)} ${esc(tr.updated.slice(11, 16))}` : ''}</div>`;
    }
    return `<b>${esc(st.code)}</b> <span class="mu">${esc(st.name)}</span>` +
      `<div class="l">Tags</div><div class="tg">${st.tags.map(t => `<b class="${lv.has(t.toLowerCase()) ? cls(lv.get(t.toLowerCase())) : ''}">${esc(t)}</b>`).join('')}</div>` +
      (boosted.length ? `<div class="l">Favoured now</div><div class="tg">${boosted.map(t => `<b class="${cls(lv.get(t.toLowerCase()))}">${esc(t)}</b>`).join('')}</div>` : '') +
      `<div class="l">Liquidity</div><div>Tier ${esc(st.tier)} <span class="mu">${TIER_TXT[st.tier] || ''}</span></div>` +
      `<div class="l">Trend now</div><div>${trend}</div>` +
      `<div class="mu" style="margin-top:7px">Click to load all prices of ${esc(st.code)} and run Event Backtest.</div>`;
  }
  function placeTip(e) {
    const gap = 14, w = tipEl.offsetWidth, h = tipEl.offsetHeight;
    let x = e.clientX + gap, y = e.clientY + gap;
    if (x + w > innerWidth - 8) x = e.clientX - w - gap;
    if (y + h > innerHeight - 8) y = e.clientY - h - gap;
    x = Math.max(8, x); y = Math.max(8, y);
    // the chart covers its own corner of this page: stay beside it or below it
    const u = under.getBoundingClientRect();
    if (x < u.right && y < u.top && !document.documentElement.classList.contains('narrow')) { if (innerWidth - u.right >= w + 8) x = u.right + 4; else y = u.top + 4; }
    tipEl.style.left = x + 'px'; tipEl.style.top = y + 'px';
  }
  let tipFor = null;
  const noTip = () => { tipEl.hidden = true; tipFor = null; };
  document.addEventListener('mousemove', e => {
    const chip = e.target.closest('.tk[data-s]');
    if (!chip) { if (tipFor) noTip(); return; }
    if (chip !== tipFor) { tipFor = chip; tipEl.innerHTML = tipHtml(chip); tipEl.hidden = false; }
    placeTip(e);
  });
  document.addEventListener('mouseleave', noTip);
  window.addEventListener('scroll', noTip, true);

  // ---- click on a ticker: ChronoGaze downloads that stock's full price history,
  // loads it in the chart and opens Event Backtest with a run. The page talks to
  // Streamlit through a hidden text input (same origin as this iframe):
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
  side.addEventListener('click', e => {
    const more = e.target.closest('.more');
    if (more) {
      const rest = more.previousElementSibling, open = rest.hidden;
      rest.hidden = !open;
      more.textContent = open ? 'Show fewer' : `+${more.dataset.n} more`;
      return;
    }
    const chip = e.target.closest('.tk[data-s]');
    if (!chip) return;
    noTip();
    if (sendToApp(STOCKS[+chip.dataset.s].code)) {
      side.querySelectorAll('.tk.busy').forEach(x => x.classList.remove('busy'));
      chip.classList.add('busy');
    }
  });

  $('acDate').value = todayIso();
  [calY, calM] = parts(todayIso());
  showMonth();
  showDay();
})();
