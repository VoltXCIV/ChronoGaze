// Backtest of the moving averages: which setting called the turns of this ticker best? Uses ma.js; chart.html shows the
// result; tests/test_chart_ma_backtest.py runs this file with node.
//
// Trend     A reversal is a move of `size` x ATR(14) back from the last high or low. Only then is the new trend confirmed.
// Signal    The close crosses its average, or a fast average crosses a slow one, against the trend confirmed so far:
//           up in a downtrend, down in an uptrend. It is known at the close of its candle.
// Right     From that close, price goes `size` x ATR the signal's way before it goes as far against it. Any candle can be
//           measured like that, so "usual" is the share right without a signal, in the same trend.
// Choosing  Settings are ranked on the older 70% of the candles only; the newest 30% then show if the choice holds. A signal
//           that is decided across that border counts for neither.
const MABT_LENGTHS = [5, 8, 10, 13, 15, 20, 25, 30, 40, 50, 60, 75, 100, 120, 150, 200];
const MABT_SIZES = [['Small', 2], ['Medium', 4], ['Large', 7]];
const MABT_MIN_BARS = 300, MABT_MIN_OLD = 25, MABT_MIN_NEW = 10, MABT_OLD = 0.7;
const MABT_MIN_CAUGHT = 0.2;                           // a setting that misses almost every turn is of no use, however often it is right

function maAtr(c, n = 14) {                            // Wilder; the first bars use the average so far
  let a = 0;
  return c.map((b, i) => {
    const p = i ? c[i - 1].close : b.open, r = Math.max(b.high, p) - Math.min(b.low, p), m = Math.min(i + 1, n);
    return a += (r - a) / m;
  });
}

// {state: trend confirmed at the close of every bar (1 up, -1 down, 0 not yet), turns: [{dir, from, at}]}: the new trend
// `dir` began at the high or low of bar `from` and was confirmed on bar `at`
function maTrend(c, atr, size) {
  const state = [], turns = [];
  let dir = 0, hi = 0, lo = 0;                         // bars of the high and the low since the last turn
  for (let i = 0; i < c.length; i++) {
    const newHi = c[i].high >= c[hi].high, newLo = c[i].low <= c[lo].low, far = size * atr[i];
    if (newHi) hi = i;
    if (newLo) lo = i;
    let to = 0;
    if (dir !== -1 && !newHi && c[hi].high - c[i].low >= far) to = -1;
    else if (dir !== 1 && !newLo && c[i].high - c[lo].low >= far) to = 1;
    if (to) {
      const from = to === 1 ? lo : hi;
      if (dir) turns.push({ dir: to, from, at: i });
      dir = to;
      hi = lo = from;
      for (let j = from + 1; j <= i; j++) { if (c[j].high >= c[hi].high) hi = j; if (c[j].low <= c[lo].low) lo = j; }
    }
    state.push(dir);
  }
  return { state, turns };
}

// for every bar: which way price first went `size` x ATR from its close (1, -1, 0 = both within one bar) and on which bar;
// end -1 = not decided yet
function maOutcome(c, atr, size) {
  return c.map((b, i) => {
    const up = b.close + size * atr[i], down = b.close - size * atr[i];
    for (let j = i + 1; j < c.length; j++) {
      const u = c[j].high >= up, d = c[j].low <= down;
      if (u || d) return { way: u && d ? 0 : u ? 1 : -1, end: j };
    }
    return { way: 0, end: -1 };
  });
}

// [[bar, 1 or -1], ...] where a crosses b
function maCrosses(a, b) {
  const out = [];
  let side = 0;
  for (let i = 0; i < a.length; i++) {
    if (a[i] === null || b[i] === null) continue;
    const s = Math.sign(a[i] - b[i]);
    if (s && side && s !== side) out.push([i, s]);
    if (s) side = s;
  }
  return out;
}

const maSettingName = s => s.fast ? `${s.kind} ${s.fast} × ${s.slow}` : `Close × ${s.kind} ${s.slow}`;

// what every setting is measured with
function maStudy(c, size) {
  const atr = maAtr(c), { state, turns } = maTrend(c, atr, size), out = maOutcome(c, atr, size), split = Math.floor(c.length * MABT_OLD);
  const part = i => out[i].end < 0 ? null : out[i].end < split ? 'old' : i >= split ? 'new' : null;
  const count = { old: { '1': [0, 0], '-1': [0, 0] }, new: { '1': [0, 0], '-1': [0, 0] } };
  for (let i = 1; i < c.length; i++) {
    const p = part(i), s = -state[i - 1];
    if (p && s) { count[p][s][0]++; if (out[i].way === s) count[p][s][1]++; }
  }
  const usual = (p, s) => count[p][s][0] ? count[p][s][1] / count[p][s][0] : 0;
  return { c, close: c.map(b => b.close), size, state, turns, out, split, part, usual, pct: size * 100 * maMedian(c.map((b, i) => atr[i] / b.close)) };
}
function maMedian(v) { const s = [...v].sort((a, b) => a - b), m = s.length >> 1; return !s.length ? null : s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; }

const maAverageOf = (study, kind, n, cache) => cache[kind + n] = cache[kind + n] || movingAverage(study.close, n, kind);

// the reversal signals of a setting: [{i, dir, right: true / false / null = not decided yet}]
function maSignals(study, s, cache = {}) {
  const slow = maAverageOf(study, s.kind, s.slow, cache), fast = s.fast ? maAverageOf(study, s.kind, s.fast, cache) : study.close;
  return maCrosses(fast, slow).filter(([i, dir]) => study.state[i - 1] === -dir)
    .map(([i, dir]) => ({ i, dir, right: study.out[i].end < 0 ? null : study.out[i].way === dir }));
}

function maMeasure(study, s, cache) {
  const signals = maSignals(study, s, cache), r = { ...s, old: null, new: null };
  for (const p of ['old', 'new']) {
    let n = 0, right = 0, expected = 0, spread = 0;
    for (const g of signals) {
      if (study.part(g.i) !== p) continue;
      const u = study.usual(p, g.dir);
      n++; right += g.right ? 1 : 0; expected += u; spread += u * (1 - u);
    }
    r[p] = { n, right: n ? right / n : 0, usual: n ? expected / n : 0, z: spread ? (right - expected) / Math.sqrt(spread) : 0 };
  }
  // turns that had a signal between their high or low and their confirmation, and how many candles after it
  const lags = [], first = study.turns.length ? Math.max(s.slow, 0) : 0, turns = study.turns.filter(t => t.from >= first);
  for (const t of turns) { const g = signals.find(g => g.dir === t.dir && g.i >= t.from && g.i <= t.at); if (g) lags.push(g.i - t.from); }
  return { ...r, turns: turns.length, caught: turns.length ? lags.length / turns.length : 0, lag: maMedian(lags) };
}

// {bars, split, pct: the reversal size in %, tried, rows: best first, verdict}; verdict is about the first row:
// 'short' too few candles, 'none' no setting gave enough signals, 'few' too few new signals to tell, 'held', 'chance'
function maBacktest(c, size) {
  const base = { bars: c.length, rows: [], tried: 0 };
  if (c.length < MABT_MIN_BARS) return { ...base, verdict: 'short' };
  const study = maStudy(c, size), cache = {}, settings = [];
  for (const kind of MA_KINDS) for (const slow of MABT_LENGTHS) {
    settings.push({ kind, fast: 0, slow });
    for (const fast of MABT_LENGTHS) if (fast * 1.5 <= slow) settings.push({ kind, fast, slow });
  }
  const rows = settings.map(s => maMeasure(study, s, cache)).filter(r => r.old.n >= MABT_MIN_OLD && r.caught >= MABT_MIN_CAUGHT).sort((a, b) => b.old.z - a.old.z);
  const top = rows[0];
  // 1.64: luck alone gets there once in 20
  const verdict = !top ? 'none' : top.new.n < MABT_MIN_NEW ? 'few' : top.new.z >= 1.64 ? 'held' : 'chance';
  return { ...base, split: study.split, pct: study.pct, tried: settings.length, rows, verdict };
}
