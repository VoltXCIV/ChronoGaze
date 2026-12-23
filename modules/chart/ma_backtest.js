// Backtest of the moving averages: which setting called the turns of this ticker best? Uses ma.js; chart.html shows the
// result; tests/test_chart_ma_backtest.py runs this file with node.
//
// Trend     A reversal is a move of `size` x ATR(14) back from the last high or low. Only then is the new trend confirmed.
// Signal    Always against the trend confirmed so far: up in a downtrend, down in an uptrend. Known at the close of its candle.
//           cross  the close crosses its average, or a fast average crosses a slow one
//           meet   2 to 5 averages come together: from the highest to the lowest is `tight` x ATR or less
//           break  they come together and the close goes past all of them, at that moment or up to MABT_AFTER candles later
//           `hold`: cross and break count once it has stayed past for that many candles in a row, on the last of them
// Right     From that close, price goes `size` x ATR the signal's way before it goes as far against it. Any candle can be
//           measured like that, so "usual" is the share right without a signal, in the same trend.
// Choosing  Settings are ranked on the older 70% of the candles only; the newest 30% then show if the choice holds. A signal
//           that is decided across that border counts for neither.
const MABT_LENGTHS = [5, 8, 10, 13, 15, 20, 25, 30, 40, 50, 60, 75, 100, 120, 150, 200];
const MABT_MEET_LENGTHS = [5, 10, 20, 30, 50, 100, 200], MABT_TIGHT = [0.5, 1], MABT_AFTER = 5, MABT_HOLDS = [1, 2, 3, 5, 8];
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

// [[bar, 1 or -1], ...] where a crosses b and stays there for `hold` bars; a shorter visit to the other side is no cross
function maCrosses(a, b, hold = 1) {
  const out = [];
  let side = 0, now = 0, run = 0;
  for (let i = 0; i < a.length; i++) {
    if (a[i] === null || b[i] === null) continue;
    const s = Math.sign(a[i] - b[i]);
    run = s === now ? run + 1 : 1;
    now = s;
    if (!s || run < hold || s === side) continue;
    if (side) out.push([i, s]);
    side = s;
  }
  return out;
}

// highest and lowest of the lines at every bar, null until all are there
function maEnvelope(lines) {
  const hi = [], lo = [];
  for (let i = 0; i < lines[0].length; i++) {
    let h = -Infinity, l = Infinity;
    for (const line of lines) { const v = line[i]; if (v === null) { h = l = null; break; } if (v > h) h = v; if (v < l) l = v; }
    hi.push(h); lo.push(l);
  }
  return { hi, lo };
}

// [[bar, 1 or -1], ...] where the lines come together (see meet and break above); one signal each time they do. They have
// to move apart to 1.5 x `tight` before the next one counts.
function maMeets(study, { hi, lo }, tight, breaks, hold = 1) {
  const out = [], { c, atr, state } = study;
  let ready = false, since = -1;                       // ready: they were apart; since: last bar they were together, -1 = signal given
  let above = 0, below = 0;                            // closes in a row past all lines
  for (let i = 1; i < c.length; i++) {
    if (hi[i] === null) continue;
    above = c[i].close > hi[i] ? above + 1 : 0;
    below = c[i].close < lo[i] ? below + 1 : 0;
    const gap = (hi[i] - lo[i]) / atr[i];                    // atr 0 (no trading): NaN or Infinity, neither together nor a signal
    if (gap <= tight && ready) { since = i; if (!breaks) ready = false; }
    if (since >= 0 && i - since <= (breaks ? MABT_AFTER + hold - 1 : 0)) {
      const dir = -state[i - 1];
      if (dir && (!breaks || (dir > 0 ? above : below) >= hold)) { out.push([i, dir]); since = -1; ready = false; }
    }
    if (gap > tight * 1.5) ready = true;
  }
  return out;
}

const maSettingName = s => s.rule === 'cross' ? (s.lens.length > 1 ? `${s.kind} ${s.lens.join(' × ')}` : `Close × ${s.kind} ${s.lens[0]}`)
  : `${s.kind} ${s.lens.join(', ')}`;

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
  return { c, atr, close: c.map(b => b.close), size, state, turns, out, split, part, usual, pct: size * 100 * maMedian(c.map((b, i) => atr[i] / b.close)) };
}
function maMedian(v) { const s = [...v].sort((a, b) => a - b), m = s.length >> 1; return !s.length ? null : s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; }

const maAverageOf = (study, kind, n, cache) => cache[kind + n] = cache[kind + n] || movingAverage(study.close, n, kind);

// every signal of a setting, also in the direction of the trend: [[bar, 1 or -1], ...]
function maRawSignals(study, s, cache = {}) {
  const lines = s.lens.map(n => maAverageOf(study, s.kind, n, cache)), key = s.kind + s.lens;
  return s.rule === 'cross' ? maCrosses(lines.length > 1 ? lines[0] : study.close, lines.at(-1), s.hold)
    : maMeets(study, cache[key] = cache[key] || maEnvelope(lines), s.tight, s.rule === 'break', s.hold);
}

// the reversal signals of a setting: [{i, dir, right: true / false / null = not decided yet}]
function maSignals(study, s, cache = {}) {
  return maRawSignals(study, s, cache).filter(([i, dir]) => study.state[i - 1] === -dir)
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
  const lags = [], first = s.lens.at(-1), turns = study.turns.filter(t => t.from >= first);
  for (const t of turns) { const g = signals.find(g => g.dir === t.dir && g.i >= t.from && g.i <= t.at); if (g) lags.push(g.i - t.from); }
  return { ...r, turns: turns.length, caught: turns.length ? lags.length / turns.length : 0, lag: maMedian(lags) };
}

// lens: from short to long. holds: the numbers of candles in a row to try
function maSettings(method, holds = MABT_HOLDS) {
  const out = [], add = s => { for (const hold of holds) out.push({ ...s, hold }); };
  if (method === 'cross') {
    for (const kind of MA_KINDS) for (const slow of MABT_LENGTHS) {
      add({ rule: 'cross', kind, lens: [slow] });
      for (const fast of MABT_LENGTHS) if (fast * 1.5 <= slow) add({ rule: 'cross', kind, lens: [fast, slow] });
    }
    return out;
  }
  const all = MABT_MEET_LENGTHS;
  for (let mask = 1; mask < 1 << all.length; mask++) {
    const lens = all.filter((_, i) => mask >> i & 1);
    if (lens.length < 2 || lens.length > 5) continue;
    for (const kind of MA_KINDS) for (const tight of MABT_TIGHT) {
      if (holds.includes(1)) out.push({ rule: 'meet', kind, lens, tight, hold: 1 });   // nothing to stay past
      add({ rule: 'break', kind, lens, tight });
    }
  }
  return out;
}

// method: 'cross' or 'meet' (2 to 5 lines together, with and without the break).
// {bars, split, pct: the reversal size in %, tried, rows: best first, verdict}; verdict is about the first row:
// 'short' too few candles, 'none' no setting gave enough signals, 'few' too few new signals to tell, 'held', 'chance'
function maBacktest(c, size, method = 'cross', holds = MABT_HOLDS) {
  const base = { method, bars: c.length, rows: [], tried: 0 };
  if (c.length < MABT_MIN_BARS) return { ...base, verdict: 'short' };
  const study = maStudy(c, size), cache = {}, settings = maSettings(method, holds);
  const rows = settings.map(s => maMeasure(study, s, cache)).filter(r => r.old.n >= MABT_MIN_OLD && r.caught >= MABT_MIN_CAUGHT).sort((a, b) => b.old.z - a.old.z);
  const top = rows[0];
  // 1.64: luck alone gets there once in 20
  const verdict = !top ? 'none' : top.new.n < MABT_MIN_NEW ? 'few' : top.new.z >= 1.64 ? 'held' : 'chance';
  return { ...base, split: study.split, pct: study.pct, tried: settings.length, rows, verdict };
}

// ---------------- profit ----------------
// Trades at the open after a signal. side 'long' buys after an up signal, sells after the next down signal and waits in between;
// 'short' sells short after a down signal and buys back after the next up signal; 'both' turns from one into the other.
// With lines that come together only the entry waits for that: the trade ends once the close is past all of them on the wrong
// side for `hold` candles in a row, because a fast move never lets them meet. `cost` is the share lost to fees by one trade, in
// and out. The setting with the most profit on the older 70% is chosen; the newest 30% then show what it was worth, next to
// holding one position all the time.
const MABT_MIN_OLD_TRADES = 10, MABT_MIN_NEW_TRADES = 5, MABT_SIDES = ['long', 'short', 'both'];
const MABT_BROKE = 0.001;                              // what is left of a short once price has doubled: nothing

// what 1 put into a trade at `from` is worth at price `to`: a short gains what price falls, and is lost when price doubles
const maWorth = (dir, from, to) => dir > 0 ? to / from : Math.max(MABT_BROKE, 2 - to / from);

// [[bar, position wanted from the next open: 1 long, -1 short, 0 none], ...]
function maTradeSignals(study, s, cache) {
  const raw = maRawSignals(study, s, cache), want = dir => s.side === 'both' || dir > 0 === (s.side !== 'short') ? dir : 0;
  if (s.rule === 'cross') return raw.map(([i, dir]) => [i, want(dir)]);
  const { hi, lo } = cache[s.kind + s.lens], { c } = study, out = [];
  let k = 0, pos = 0, wrong = 0;
  for (let i = 0; i < c.length; i++) {
    const was = pos;
    if (pos) {
      wrong = lo[i] !== null && (pos > 0 ? c[i].close < lo[i] : c[i].close > hi[i]) ? wrong + 1 : 0;
      if (wrong >= s.hold) pos = 0;
    }
    while (k < raw.length && raw[k][0] < i) k++;
    if (!pos && k < raw.length && raw[k][0] === i) { pos = want(raw[k][1]); wrong = 0; }
    if (pos !== was) out.push([i, pos]);
  }
  return out;
}

// [{dir: 1 long / -1 short, on, off: bars of the signals (off null = still open), in, out: bars of the trades, price, exit,
// missed, gave, profit}]: missed = the move from the turn before the entry, gave = from the best price of the trade to its end,
// profit after fees; all as a share
function maTrades(study, s, cost, cache = {}) {
  const { c } = study, open = i => c[i].open > 0 ? c[i].open : c[i].close, out = [];
  let t = null;
  const end = (off, at, exit) => {
    let best = t.price;
    for (let i = t.in; i < at; i++) {
      if (t.dir < 0 && c[i].high >= 2 * t.price) { off = at = i; exit = 2 * t.price; break; }
      best = t.dir > 0 ? Math.max(best, c[i].high) : Math.min(best, c[i].low);
    }
    out.push({ ...t, off, out: at, exit, gave: t.dir > 0 ? 1 - exit / Math.max(best, exit) : exit / Math.min(best, exit) - 1, profit: maWorth(t.dir, t.price, exit) * (1 - cost) - 1 });
    t = null;
  };
  for (const [i, want] of maTradeSignals(study, s, cache)) {
    if (i + 1 >= c.length) break;                      // its trade is still to come
    const price = open(i + 1);
    if (t && t.dir !== want) end(i, i + 1, price);
    if (!want || t) continue;
    const last = out.at(-1);
    let turn = price;                                  // the low, or for a short the high, since the last trade the same way ended
    for (let j = !last ? 0 : last.dir === want ? last.out : last.in; j <= i; j++) turn = want > 0 ? Math.min(turn, c[j].low) : Math.max(turn, c[j].high);
    t = { dir: want, on: i, in: i + 1, price, missed: want > 0 ? price / turn - 1 : 1 - price / turn };
  }
  if (t) end(null, c.length, c[c.length - 1].close);
  return out;
}

// what the setting says after the last candle: the open trade, if any, and next = the position to take at the coming open
// (1, -1, 0 = close the trade), null = nothing to do
function maNow(study, s, cost) {
  const cache = {}, last = maTrades(study, s, cost, cache).at(-1), trade = last && last.off === null ? last : null, n = study.c.length - 1;
  const signal = maTradeSignals(study, s, cache).find(([i]) => i === n);
  return { trade, last, next: signal && signal[1] !== (trade ? trade.dir : 0) ? signal[1] : null };
}

const maTime = t => typeof t === 'number' ? t * 1000 : Date.parse(t);
function maSpans(study) {                              // what the profit of every setting needs, once
  const { c, split } = study, log = c.map(b => Math.log(b.close)), sum = [0], sq = [0];
  for (let i = 1; i < c.length; i++) { const r = log[i] - log[i - 1]; sum.push(sum[i - 1] + r); sq.push(sq[i - 1] + r * r); }
  const span = (a, b) => {
    const from = c[a - 1].close, broke = c.slice(a, b).some(x => x.high >= 2 * from);
    return { a, b, hold: log[b - 1] - log[a - 1], short: Math.log(broke ? MABT_BROKE : maWorth(-1, from, c[b - 1].close)),
      years: (maTime(c[b - 1].time) - maTime(c[a - 1].time)) / 31557600000 };
  };
  return { sum, sq, old: span(1, split), new: span(split, c.length) };
}

function maProfit(study, spans, s, cost, cache) {
  const { c } = study, { sum, sq } = spans, trades = maTrades(study, s, cost, cache), fee = Math.log(1 - cost) / 2, r = { ...s };
  for (const p of ['old', 'new']) {
    const { a, b } = spans[p], all = { n: b - a, sum: sum[b - 1] - sum[a - 1], sq: sq[b - 1] - sq[a - 1] };
    const long = { n: 0, sum: 0, sq: 0 }, short = { n: 0, sum: 0, sq: 0 };
    let profit = 0, n = 0, wins = 0;
    for (const t of trades) {
      if (t.in >= a && t.in < b) { n++; wins += t.profit > 0 ? 1 : 0; profit += fee; }
      if (t.out >= a && t.out < b) profit += fee;
      if (t.in >= b || t.out < a) continue;
      const worth = price => Math.log(maWorth(t.dir, t.price, price));
      profit += worth(t.out < b ? t.exit : c[b - 1].close) - (t.in >= a ? 0 : worth(c[a - 1].close));
      const x = Math.max(t.in, a), y = Math.min(t.out, b), g = t.dir > 0 ? long : short;
      if (y > x) { g.n += y - x; g.sum += sum[y - 1] - sum[x - 1]; g.sq += sq[y - 1] - sq[x - 1]; }
    }
    // timing: did price really do better per candle in a long than outside it, worse in a short, or better in longs than in shorts?
    const rest = { n: all.n - long.n - short.n, sum: all.sum - long.sum - short.sum, sq: all.sq - long.sq - short.sq };
    const up = s.side === 'short' ? rest : long, down = s.side === 'short' || s.side === 'both' ? short : rest;
    let z = 0;
    if (up.n > 1 && down.n > 1) {
      const m1 = up.sum / up.n, m0 = down.sum / down.n, v = (up.sq / up.n - m1 * m1) / up.n + (down.sq / down.n - m0 * m0) / down.n;
      if (v > 0) z = (m1 - m0) / Math.sqrt(v);
    }
    r[p] = { n, wins: n ? wins / n : 0, profit, held: (long.n + short.n) / all.n, z };
  }
  return { ...r, missed: maMedian(trades.map(t => t.missed)), gave: maMedian(trades.filter(t => t.off !== null).map(t => t.gave)) };
}

// like maBacktest; profit, hold and short (one long or one short all the time) are logarithms. verdict: 'short', 'none', 'few' as
// above, 'loss' the first row lost money on the newest candles, 'behind' it made less than holding (with shorts allowed: than the
// better of the two), 'ahead' more but its timing may be luck, 'held' more, and well timed
function maProfitBacktest(c, size, method = 'cross', holds = MABT_HOLDS, cost = 0, side = 'long') {
  const base = { goal: 'profit', method, side, bars: c.length, rows: [], tried: 0, cost };
  if (c.length < MABT_MIN_BARS) return { ...base, verdict: 'short' };
  const study = maStudy(c, size), spans = maSpans(study), cache = {}, settings = maSettings(method, holds);
  const rows = settings.map(s => maProfit(study, spans, { ...s, side }, cost, cache)).filter(r => r.old.n >= MABT_MIN_OLD_TRADES).sort((a, b) => b.old.profit - a.old.profit);
  const top = rows[0] && rows[0].new, still = side === 'long' ? spans.new.hold : Math.max(spans.new.hold, spans.new.short);
  const verdict = !top ? 'none' : top.n < MABT_MIN_NEW_TRADES ? 'few' : top.profit <= 0 ? 'loss' : top.profit <= still ? 'behind' : top.z < 1.64 ? 'ahead' : 'held';
  return { ...base, split: study.split, tried: settings.length, rows, verdict, spans: { old: spans.old, new: spans.new } };
}
