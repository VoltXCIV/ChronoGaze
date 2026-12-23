// ChronoGaze: the Retrograde page.
// The user picks a date range and one or more planets; every change reruns the
// search at once (no Search button). For each planet it lists the retrograde
// periods that overlap the range: station retrograde (geocentric ecliptic
// longitude stops and turns backwards) to station direct (turns forwards).
// Uses Astronomy Engine, already loaded by the Astronomy page. window.CHRONOGAZE_RETRO = {name, rows} holds the
// figures of the loaded data's last Event Backtest, or null.
(function () {
  const A = window.Astronomy;
  if (!A) return;

  const PLANETS = ['Mercury', 'Venus', 'Mars', 'Jupiter', 'Saturn', 'Uranus', 'Neptune', 'Pluto'];
  const SIGNS = ['Aries', 'Taurus', 'Gemini', 'Cancer', 'Leo', 'Virgo',
                 'Libra', 'Scorpio', 'Sagittarius', 'Capricorn', 'Aquarius', 'Pisces'];
  const WD = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const DAY = 864e5;
  const MAX_YEARS = 50;
  // Longest retrograde (Pluto) lasts ~160 days, so look this far outside the
  // range to catch periods that started before it or end after it.
  const PAD_DAYS = 200;
  const RETRO = window.CHRONOGAZE_RETRO || null;
  const pad = n => String(n).padStart(2, '0');
  const tz = () => { const e = document.getElementById('tz'); return e ? parseFloat(e.value) || 0 : 7; };
  const tzLabel = () => { const z = tz(); return z === 7 ? 'WIB' : z === 8 ? 'WITA' : z === 9 ? 'WIT' : 'UTC' + (z >= 0 ? '+' : '') + z; };

  // ---------- page ----------
  document.body.insertAdjacentHTML('beforeend', `
<section class="ws-under" data-page="retrograde">
  <div class="ws-head"><h2 id="rtHead">Retrograde periods</h2><span class="row"><span class="mu sm" id="rtMsg"></span><button type="button" class="quiet csv" data-csv="rtResults">CSV</button></span></div>
  <div class="ws-pane"><table id="rtResults"></table>
    <div class="ws-pad"><p class="ws-note">Starts: the planet stops and begins to move backwards, seen from Earth. Ends: it stops and moves forwards again. Fastest: the quickest backward motion, near the
      middle of the period, when the planet is closest to Earth. Length runs from start to end. A marked row is retrograde right now. Tropical zodiac; times follow the UTC offset set in the
      Sky Calculator. Click a row to see the period on the chart.</p></div></div>
</section>
<aside class="ws-side" data-page="retrograde">
  <div class="ws-head"><h1>Retrograde</h1></div>
  <div class="ws-pane">
    <form class="block" onsubmit="return false">
      <div class="form">
        <div class="field"><label for="rtStart">From</label><input id="rtStart" type="date"></div>
        <div class="field"><label for="rtEnd">To</label><input id="rtEnd" type="date"></div>
      </div>
      <div class="chips" role="group" aria-label="Planets" style="margin-top:12px">
        ${PLANETS.map(p => `<label class="chip rt-chk"><input type="checkbox" value="${p}" checked> ${p}</label>`).join('')}
        <button type="button" class="quiet" data-all="1">All</button>
        <button type="button" class="quiet" data-all="0">None</button>
      </div>
    </form>
    <div class="block"><h3>Retrograde now</h3><div id="rtNow"></div></div>
    <div class="block"><h3>Next</h3><div id="rtNext"></div></div>
    <div class="block"><h3>Mercury and Venus${RETRO ? ' on ' + RETRO.name : ''}</h3>
      ${RETRO ? RETRO.rows.map(([name, value, below]) => `<div style="margin-bottom:10px"><div class="mu sm">${name}</div><b class="big">${value}</b><div class="mu sm">${below}</div></div>`).join('')
        : '<p class="mu" style="margin-bottom:10px">Event Backtest measures how the loaded ticker moved during their retrogrades.</p>'}
      <button type="button" id="rtBacktest">${RETRO ? 'See their backtest' : 'Open Event Backtest'}</button></div>
  </div>
</aside>`);

  const css = document.createElement('style');
  css.textContent = `.rt-chk{cursor:pointer;min-height:26px}.rt-chk:has(input:checked){background:var(--accent-soft);border-color:var(--accent)}
    #rtResults tr.now td:first-child{color:var(--accent);box-shadow:inset 3px 0 var(--accent)}`;
  document.head.appendChild(css);

  // ---------- astronomy ----------
  const lon = (body, t) => A.Ecliptic(A.GeoVector(body, t, true)).elon;
  // degrees per day, central difference over ±0.25 day
  function speed(body, t) {
    let d = lon(body, t.AddDays(0.25)) - lon(body, t.AddDays(-0.25));
    if (d > 180) d -= 360; if (d < -180) d += 360;
    return d / 0.5;
  }
  function stations(body, t0, t1) {
    const out = [];
    let t = A.MakeTime(t0), v = speed(body, t);
    const end = A.MakeTime(t1);
    while (t.ut < end.ut) {
      const n = t.AddDays(1), w = speed(body, n);
      if ((v > 0) !== (w > 0)) {
        const dir = v > 0 ? 'R' : 'D';                       // + -> - is station retrograde
        const f = dir === 'R' ? (x => -speed(body, x)) : (x => speed(body, x));
        const hit = A.Search(f, t, n, { dt_tolerance_seconds: 60 }) || t;
        out.push({ type: dir, time: hit, lon: lon(body, hit) });
      }
      t = n; v = w;
    }
    return { list: out, retroAtStart: speed(body, A.MakeTime(t0)) < 0 };
  }
  function periods(body, start, end) {
    const s0 = new Date(start.getTime() - PAD_DAYS * DAY), s1 = new Date(end.getTime() + PAD_DAYS * DAY);
    const { list, retroAtStart } = stations(body, s0, s1);
    const res = [];
    let open = null;
    if (retroAtStart) open = { body, sr: null };
    for (const st of list) {
      if (st.type === 'R') open = { body, sr: st };
      else if (open) { res.push(Object.assign(open, { sd: st })); open = null; }
    }
    if (open) res.push(Object.assign(open, { sd: null }));
    // keep periods that overlap [start, end]
    const kept = res.filter(p => (!p.sd || p.sd.time.date >= start) && (!p.sr || p.sr.time.date <= end));
    kept.forEach(p => { p.peak = peak(body, p); });
    return kept;
  }
  // Peak of a retrograde: the moment of fastest backward motion, where the
  // speed stops falling and starts rising again (acceleration crosses zero).
  // It falls near the middle of the period, when the planet is closest to Earth.
  function peak(body, p) {
    if (!p.sr || !p.sd) return null;
    const accel = t => speed(body, t.AddDays(0.5)) - speed(body, t.AddDays(-0.5));
    const hit = A.Search(accel, p.sr.time, p.sd.time, { dt_tolerance_seconds: 60 });
    return hit ? { time: hit, lon: lon(body, hit), speed: speed(body, hit) } : null;
  }

  // ---------- formatting ----------
  const local = t => new Date(t.date.getTime() + tz() * 3600e3);
  const day = t => { const l = local(t); return `${pad(l.getUTCDate())}/${pad(l.getUTCMonth() + 1)}/${pad(l.getUTCFullYear() % 100)}`; };
  const fmt = t => { const l = local(t); return `${day(t)} ${pad(l.getUTCHours())}:${pad(l.getUTCMinutes())}`; };
  function pos(x) {
    const v = ((x % 360) + 360) % 360, i = Math.floor(v / 30), d = v - i * 30;
    let deg = Math.floor(d), min = Math.round((d - deg) * 60);
    if (min === 60) { deg++; min = 0; }
    return `${pad(deg)}°${pad(min)}′ ${SIGNS[i]}`;
  }
  const cell = st => st ? [`${fmt(st.time)}<br><span class="mu sm">${pos(st.lon)}</span>`, st.time.ut] : ['<span class="mu">outside the search</span>', -1e9];

  // ---------- run ----------
  const $ = id => document.getElementById(id);
  const parse = v => { const m = (v || '').match(/^(\d{4})-(\d\d)-(\d\d)$/); return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]) - tz() * 3600e3) : null; };
  const span = p => [p.sr ? p.sr.time.date.getTime() : -Infinity, p.sd ? p.sd.time.date.getTime() : Infinity];
  const byStart = (a, b) => (a.sr ? a.sr.time.ut : -1e9) - (b.sr ? b.sr.time.ut : -1e9);
  const chosen = () => [...document.querySelectorAll('.rt-chk input:checked')].map(c => c.value);
  function run() {
    const start = parse($('rtStart').value), endDay = parse($('rtEnd').value), planets = chosen();
    const fail = h => { $('rtMsg').innerHTML = `<span class="err">${h}</span>`; $('rtResults').innerHTML = ''; $('rtHead').textContent = 'Retrograde periods'; };
    if (!start || !endDay) return fail('Pick both a start and an end date.');
    const end = new Date(endDay.getTime() + DAY - 1);       // include the whole end day
    if (end <= start) return fail('The end date must come after the start date.');
    if (end - start > MAX_YEARS * 365.25 * DAY) return fail(`The range can be ${MAX_YEARS} years at most.`);
    if (!planets.length) return fail('Choose at least one planet.');
    let rows = [];
    try { planets.forEach(b => { rows = rows.concat(periods(b, start, end)); }); }
    catch (e) { return fail(`Search failed: ${e.message}`); }
    // ascending by start time (a period already under way before the search window comes first)
    rows.sort(byStart);
    const now = Date.now();
    const dur = ms => { const h = Math.round(ms / 36e5); return `${Math.floor(h / 24)} days ${h % 24} h`; };
    // only the chosen period goes on the chart: those of eight planets together would cover all of it
    const marks = sel => {
      const p = sel === null ? null : rows[sel];
      if (p && p.sr && p.sd) CG.mark(`${p.body} retrograde`, [[CG.stamp(p.sr.time.date, tz()), CG.stamp(p.sd.time.date, tz())]], [`Fastest ${p.peak ? fmt(p.peak.time) : '—'}`], 0);
      else CG.mark('', [], [], null);
    };
    CG.table('rtResults', { name: 'Retrograde periods', empty: 'None of the chosen planets is retrograde in this range.', pick: marks,
      cols: [['Planet'], [`Starts (${tzLabel()})`], [`Ends (${tzLabel()})`], [`Fastest (${tzLabel()})`], ['Length', 1]],
      rows: rows.map(p => {
        const [a, b] = span(p), active = now >= a && now <= b;
        return { cls: active ? 'now' : '', c: [[`<b>${p.body}</b>${active ? ' ℞ now' : ''}`, p.body], cell(p.sr), cell(p.sd), cell(p.peak), p.sr && p.sd ? [dur(b - a), b - a] : ['—', 0]] };
      }) });
    $('rtHead').textContent = `${rows.length} retrograde period${rows.length === 1 ? '' : 's'}`;
    $('rtMsg').textContent = `${planets.length === PLANETS.length ? 'All planets' : planets.join(', ')}, ${day(A.MakeTime(start))} to ${day(A.MakeTime(end))}`;
    marks(null);
  }
  // what is retrograde now and what comes next, whatever range and planets are chosen
  function today() {
    const now = Date.now(), all = PLANETS.flatMap(b => periods(b, new Date(now), new Date(now + 366 * DAY))).sort(byStart);
    const open = all.filter(p => { const [a, b] = span(p); return a <= now && now <= b; }), next = all.find(p => span(p)[0] > now);
    const list = l => l.length < 2 ? l.join('') : l.slice(0, -1).join(', ') + ' and ' + l[l.length - 1];
    $('rtNow').innerHTML = open.length ? `<div class="big au">${list(open.map(p => p.body))}</div><div class="mu">Until ${list(open.map(p => p.sd ? day(p.sd.time) : '—'))}</div>` : '<span class="mu">No planet.</span>';
    $('rtNext').innerHTML = next ? `<div class="big">${next.body}, ${WD[local(next.sr.time).getUTCDay()]} ${day(next.sr.time)}</div><div class="mu">Until ${next.sd ? day(next.sd.time) : '—'}</div>` : '<span class="mu">—</span>';
  }
  let timer = null;
  const runSoon = () => { clearTimeout(timer); timer = setTimeout(run, 120); };

  // defaults: today .. +1 year (local date at the chosen UTC offset)
  const first = new Date(Date.now() + tz() * 3600e3);
  const iso = d => d.toISOString().slice(0, 10);
  $('rtStart').value = iso(first);
  const yr = new Date(first); yr.setUTCFullYear(yr.getUTCFullYear() + 1);
  $('rtEnd').value = iso(yr);
  if (window.CG_PROXY_DATE) { window.CG_PROXY_DATE('rtStart', false); window.CG_PROXY_DATE('rtEnd', false); }

  ['rtStart', 'rtEnd'].forEach(id => { $(id).addEventListener('change', runSoon); $(id).addEventListener('input', runSoon); });
  document.querySelectorAll('.rt-chk input').forEach(c => c.addEventListener('change', runSoon));
  document.querySelectorAll('[data-all]').forEach(b => b.addEventListener('click', () => {
    document.querySelectorAll('.rt-chk input').forEach(c => { c.checked = b.dataset.all === '1'; });
    runSoon();
  }));
  $('rtBacktest').addEventListener('click', () => {
    const go = (() => { try { return parent.document.querySelector('.st-key-navc_backtest button'); } catch (e) { return null; } })();
    if (go) go.click();
  });
  run();
  today();
})();
