// Backtest of an indicator's reversal signals: which settings called the turns of this ticker best? It knows nothing of
// the indicator: revBacktest() gets the settings to try and a function that lists the signals of one of them.
//
// Trend     A reversal is a move of `size` x ATR(14) back from the last high or low. Only then is the new trend confirmed.
// Signal    Counts only against the trend confirmed so far: up in a downtrend, down in an uptrend. It is known at the
//           close of its candle.
// Right     From that close, price goes `size` x ATR the signal's way before it goes as far against it. Any candle can be
//           measured like that, so "usual" is the share that is right without a signal, in the same trend.
// Repeats   A signal given while an earlier one of the same direction is still open is the same call again: not counted.
// Choosing  Settings are ranked on the older 70% of the candles only; the newest 30% then show if the choice holds. A
//           signal that is decided across that border counts for neither.
const REV_SIZES = [['Small', 2], ['Medium', 4], ['Large', 7]];
const REV_MIN_BARS = 300, REV_MIN_OLD = 15, REV_MIN_NEW = 10, REV_OLD = 0.7;

function revAtr(c, n = 14) {                           // Wilder; the first bars use the average so far
  let a = 0;
  return c.map((b, i) => {
    const p = i ? c[i - 1].close : b.open, r = Math.max(b.high, p) - Math.min(b.low, p);
    return a += (r - a) / Math.min(i + 1, n);
  });
}

// {state: trend confirmed at the close of every bar (1 up, -1 down, 0 not yet), turns: [{dir, from, at}]}: the new trend
// `dir` began at the high or low of bar `from` and was confirmed on bar `at`
function revTrend(c, atr, size) {
  const state = [], turns = [];
  let dir = 0, hi = 0, lo = 0;                         // bars of the high and the low since the last turn
  for (let i = 0; i < c.length; i++) {
    const newHi = c[i].high >= c[hi].high, newLo = c[i].low <= c[lo].low, far = size * atr[i];
    if (newHi) hi = i;
    if (newLo) lo = i;
    let to = 0;
    if (far > 0 && dir !== -1 && !newHi && c[hi].high - c[i].low >= far) to = -1;
    else if (far > 0 && dir !== 1 && !newLo && c[i].high - c[lo].low >= far) to = 1;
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

// for every bar: which way price first went `size` x ATR from its close (1, -1, 0 = both within one bar) and on which
// bar; end -1 = not decided yet
function revOutcome(c, atr, size) {
  return c.map((b, i) => {
    const up = b.close + size * atr[i], down = b.close - size * atr[i];
    for (let j = i + 1; j < c.length; j++) {
      const u = c[j].high >= up, d = c[j].low <= down;
      if (u || d) return { way: u && d ? 0 : u ? 1 : -1, end: j };
    }
    return { way: 0, end: -1 };
  });
}

function revMedian(v) {
  const s = [...v].sort((a, b) => a - b), m = s.length >> 1;
  return !s.length ? null : s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

// what every setting is measured with; pct = the size of a reversal in %, for the median candle
function revStudy(c, size) {
  const atr = revAtr(c), { state, turns } = revTrend(c, atr, size), out = revOutcome(c, atr, size), split = Math.floor(c.length * REV_OLD);
  const part = i => out[i].end < 0 ? null : out[i].end < split ? 'old' : i >= split ? 'new' : null;
  const count = { old: { '1': [0, 0], '-1': [0, 0] }, new: { '1': [0, 0], '-1': [0, 0] } };
  for (let i = 1; i < c.length; i++) {
    const p = part(i), s = -state[i - 1];
    if (p && s) { count[p][s][0]++; if (out[i].way === s) count[p][s][1]++; }
  }
  const usual = (p, s) => count[p][s][0] ? count[p][s][1] / count[p][s][0] : 0;
  return { size, state, turns, out, split, part, usual, pct: size * 100 * revMedian(c.map((b, i) => atr[i] / b.close)) };
}

// raw = [[bar, 1 up / -1 down, anything], ...] in bar order -> those against the trend: [{i, dir, right, repeat, info}];
// right = true / false / null (not decided yet), info = the third part of the signal
function revSignals(study, raw) {
  const open = { '1': -1, '-1': -1 };                  // the bar that decides the last counted signal of each direction
  return raw.filter(([i, dir]) => i > 0 && study.state[i - 1] === -dir).map(([i, dir, info]) => {
    const { way, end } = study.out[i], repeat = i <= open[dir];
    if (!repeat) open[dir] = end < 0 ? Infinity : end;
    return { i, dir, right: end < 0 ? null : way === dir, repeat, info };
  });
}

// {old, new: {n, right, usual, z}, turns, caught, lag}; z = how far the share right is above the usual one, in standard
// deviations; caught = share of the turns with a signal between their high or low and their confirmation, lag candles later
function revMeasure(study, raw) {
  const signals = revSignals(study, raw), r = {};
  for (const p of ['old', 'new']) {
    let n = 0, right = 0, expected = 0, spread = 0;
    for (const g of signals) {
      if (g.repeat || study.part(g.i) !== p) continue;
      const u = study.usual(p, g.dir);
      n++; right += g.right ? 1 : 0; expected += u; spread += u * (1 - u);
    }
    r[p] = { n, right: n ? right / n : 0, usual: n ? expected / n : 0, z: spread ? (right - expected) / Math.sqrt(spread) : 0 };
  }
  const lags = [];
  let first = 0;                                       // turns and signals are both in bar order
  for (const t of study.turns) {
    while (first < signals.length && signals[first].i < t.from) first++;
    for (let n = first; n < signals.length && signals[n].i <= t.at; n++) if (signals[n].dir === t.dir) { lags.push(signals[n].i - t.from); break; }
  }
  return { ...r, turns: study.turns.length, caught: study.turns.length ? lags.length / study.turns.length : 0, lag: revMedian(lags) };
}

// {bars, tried, pct, rows: best first, verdict}; every row is its setting + revMeasure(). The verdict is about the first
// row: 'short' too few candles, 'none' no setting gave enough signals, 'few' too few new signals to tell, 'held', 'chance'
function revBacktest(c, size, settings, signalsOf) {
  const base = { bars: c.length, tried: settings.length, rows: [] };
  if (c.length < REV_MIN_BARS) return { ...base, verdict: 'short' };
  const study = revStudy(c, size);
  const rows = settings.map(s => ({ ...s, ...revMeasure(study, signalsOf(s)) }))
    .filter(r => r.old.n >= REV_MIN_OLD).sort((a, b) => b.old.z - a.old.z);
  const top = rows[0];
  // 1.64: luck alone gets there once in 20
  const verdict = !top ? 'none' : top.new.n < REV_MIN_NEW ? 'few' : top.new.z >= 1.64 ? 'held' : 'chance';
  return { ...base, pct: study.pct, rows, verdict };
}
