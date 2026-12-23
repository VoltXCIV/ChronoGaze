// Oscillators drawn in the panels under the candles (chart.html): Stochastic and Stochastic RSI, both 0-100.
// Every function takes and returns one value per candle; null = no value there yet (or no way to tell, see stochOf).

// Simple moving average; null until n values in a row are there.
function smaOf(v, n) {
  return v.map((_, i) => {
    if (i < n - 1) return null;
    let sum = 0;
    for (let k = i - n + 1; k <= i; k++) { if (v[k] === null) return null; sum += v[k]; }
    return sum / n;
  });
}

// Where the last value lies between the lowest low and the highest high of n candles: 0 = at the low, 100 = at the high.
// A price that did not move in n candles has no such place, so it is null: a gap in the line, not a false 0 or 100.
function stochOf(high, low, close, n) {
  return close.map((c, i) => {
    if (i < n - 1) return null;
    let hh = -Infinity, ll = Infinity;
    for (let k = i - n + 1; k <= i; k++) {
      if (high[k] === null || low[k] === null) return null;
      hh = Math.max(hh, high[k]); ll = Math.min(ll, low[k]);
    }
    return hh - ll < 1e-9 ? null : 100 * (c - ll) / (hh - ll);
  });
}

// RSI with Wilder's smoothing: the first average is a plain mean of n changes, later ones (old * (n - 1) + new) / n.
function rsiOf(close, n) {
  let up = 0, down = 0;
  return close.map((c, i) => {
    if (i === 0) return null;
    const d = c - close[i - 1], u = Math.max(d, 0), w = Math.max(-d, 0);
    if (i <= n) { up += u / n; down += w / n; if (i < n) return null; }
    else { up = (up * (n - 1) + u) / n; down = (down * (n - 1) + w) / n; }
    return down === 0 ? 100 : 100 - 100 / (1 + up / down);
  });
}

// Stochastic: %K = place of the close in the range of n candles, averaged over `smooth` candles; %D = average of %K.
function stochastic(candles, [n, smooth, d]) {
  const of = f => candles.map(c => c[f]);
  const k = smaOf(stochOf(of('high'), of('low'), of('close'), n), smooth);
  return { k, d: smaOf(k, d) };
}

// Stochastic RSI: the same measure taken on the RSI instead of the price.
function stochRsi(candles, [smooth, d, rsiLen, n]) {
  const r = rsiOf(candles.map(c => c.close), rsiLen), k = smaOf(stochOf(r, r, r, n), smooth);
  return { k, d: smaOf(k, d) };
}

// The signals of an oscillator: [[bar, 1 up / -1 down], ...]. `zone` = the oversold level; overbought is 100 - zone.
//   cross  %K crosses %D while %D is still in the zone
//   exit   %K comes back out of the zone
//   div    divergence, see divergences(); needs the candles
const OSC_RULES = ['cross', 'exit', 'div'];
function oscSignals({ k, d }, zone, rule, candles) {
  if (rule === 'div') return [...divergences(k, candles.map(c => c.low), zone, 1),
    ...divergences(k.map(v => v === null ? null : 100 - v), candles.map(c => -c.high), zone, -1)].sort((a, b) => a[0] - b[0]);
  const out = [];
  for (let i = 1; i < k.length; i++) {
    if (k[i] === null || k[i - 1] === null) continue;
    if (rule === 'exit') {
      if (k[i - 1] <= zone && k[i] > zone) out.push([i, 1]);
      else if (k[i - 1] >= 100 - zone && k[i] < 100 - zone) out.push([i, -1]);
    } else if (d[i] !== null && d[i - 1] !== null) {
      if (d[i - 1] <= zone && k[i - 1] <= d[i - 1] && k[i] > d[i]) out.push([i, 1]);
      else if (d[i - 1] >= 100 - zone && k[i - 1] >= d[i - 1] && k[i] < d[i]) out.push([i, -1]);
    }
  }
  return out;
}

// Divergence at a low: the price makes a lower low while %K makes a higher one. `x` = the lows. (At a high the caller
// turns both upside down.) The two dips of %K are 5 to 60 candles apart; the first one is in the zone, %K leaves the zone
// after it and does not go below it again. The signal comes on the first candle on which %K is up from the second dip:
// only then is the dip known. The low that belongs to a dip lies within two candles of it.
// -> [[bar, dir, {k: [bar of dip 1, dip 2], p: [bar of low 1, low 2]}], ...]
const DIV_MIN = 5, DIV_MAX = 60;
function divergences(k, x, zone, dir) {
  const out = [], dips = [];
  const lowest = (a, b) => { let m = Math.max(0, a); for (let i = m + 1; i <= b; i++) if (x[i] <= x[m]) m = i; return m; };
  for (let i = 2; i < k.length; i++) {
    const j = i - 1;
    if (k[i] === null || k[j] === null || !(k[i] > k[j])) continue;
    let b = j - 1;
    while (b >= 0 && k[b] === k[j]) b--;                // a flat bottom counts as one dip, at its last candle
    if (b < 0 || k[b] === null || k[b] < k[j]) continue;
    const p2 = lowest(j - 2, i);
    let floor = Infinity, top = -Infinity, at = j - 1;  // the lowest and highest %K between the two dips
    for (let n = dips.length - 1; n >= 0 && j - dips[n] <= DIV_MAX; n--) {
      const m = dips[n];
      for (; at > m; at--) { if (k[at] === null) break; floor = Math.min(floor, k[at]); top = Math.max(top, k[at]); }
      if (k[at] === null) break;
      if (j - m < DIV_MIN || k[m] > zone || k[m] >= k[j] || k[m] > floor || top <= zone) continue;
      const p1 = lowest(m - 2, m + 2);
      if (x[p2] < x[p1] && lowest(m - 2, i) === p2) { out.push([i, dir, { k: [m, j], p: [p1, p2] }]); break; }
    }
    dips.push(j);
  }
  return out;
}

// What the chart can show; `fields` name the numbers of `len`, `def` are the settings until the user chooses others.
// grid() = the settings the backtest tries: %D matters to the cross rule only, so the others are tried with one %D.
const OSC_ZONES = [10, 20, 30];
const oscRules = (lens, dAt) => lens.flatMap(len => OSC_ZONES.flatMap(zone =>
  [{ len, zone, rule: 'cross' }].concat(len[dAt] === 3 ? [{ len, zone, rule: 'exit' }, { len, zone, rule: 'div' }] : [])));
const mix = (...lists) => lists.reduce((all, l) => all.flatMap(a => l.map(x => [...a, x])), [[]]);
const OSC = {
  stoch: { name: 'Stoch', title: 'Stochastic', calc: stochastic, fields: ['%K length', '%K smoothing', '%D smoothing'],
    def: { len: [14, 1, 3], zone: 20, rule: 'cross', marks: false, size: 4 },
    grid: () => oscRules(mix([5, 8, 10, 14, 21, 34, 50], [1, 3, 5], [3, 5]), 2) },
  srsi: { name: 'Stoch RSI', title: 'Stochastic RSI', calc: stochRsi, fields: ['%K smoothing', '%D smoothing', 'RSI length', 'Stochastic length'],
    def: { len: [3, 3, 14, 14], zone: 20, rule: 'cross', marks: false, size: 4 },
    grid: () => oscRules(mix([1, 3, 5], [3, 5], [7, 14, 21, 28], [8, 14, 21, 34]), 1) },
};

// Settings saved in the browser or typed by the user; anything unusable is taken from `def`.
function readOsc(v, def) {
  if (typeof v === 'string') { try { v = JSON.parse(v); } catch (e) { v = null; } }
  if (!v || typeof v !== 'object') return { ...def };
  const whole = (x, lo, hi, or) => Number.isInteger(+x) && +x >= lo && +x <= hi ? +x : or;
  return { len: def.len.map((x, i) => whole((v.len || [])[i], 1, 500, x)), zone: whole(v.zone, 1, 49, def.zone),
    rule: OSC_RULES.includes(v.rule) ? v.rule : def.rule, marks: typeof v.marks === 'boolean' ? v.marks : def.marks,
    size: REV_SIZES.some(s => s[1] === v.size) ? v.size : def.size };
}

// The settings that called the turns of these candles best (reversal.js).
function oscBacktest(o, candles, size) {
  const lines = {};                                    // settings that differ only in zone and rule share their lines
  return revBacktest(candles, size, o.grid(), s => oscSignals(lines[s.len] = lines[s.len] || o.calc(candles, s.len), s.zone, s.rule, candles));
}
