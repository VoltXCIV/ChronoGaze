// Moving averages of the chart. chart.html draws them; tests/test_chart_ma.py runs this file with node.
const MA_KINDS = ['SMA', 'EMA', 'WMA'], MA_MAX_N = 1000, MA_MAX_LINES = 6, MA_BT_LINES = 5;   // lines of the user; lines the backtest adds to them (bt)

// The average at every bar; null until n bars are there.
//   SMA  every one of the last n bars counts the same
//   WMA  weights n, n-1, ... 1: the newest bar counts most
//   EMA  each bar moves it 2 / (n + 1) of the way to the new price; it starts at the SMA of the first n bars
function movingAverage(values, n, kind) {
  const out = new Array(values.length).fill(null);
  if (n < 1 || values.length < n) return out;
  let sum = 0, weighted = 0;                          // of the last n bars
  for (let i = 0; i < n; i++) { sum += values[i]; weighted += (i + 1) * values[i]; }
  const wide = n * (n + 1) / 2, a = 2 / (n + 1);
  out[n - 1] = kind === 'WMA' ? weighted / wide : sum / n;
  for (let i = n; i < values.length; i++) {
    weighted += n * values[i] - sum;                  // every older bar loses one weight, the oldest drops out
    sum += values[i] - values[i - n];
    out[i] = kind === 'WMA' ? weighted / wide : kind === 'EMA' ? out[i - 1] + a * (values[i] - out[i - 1]) : sum / n;
  }
  return out;
}

const maLength = v => Math.min(MA_MAX_N, Math.max(1, Math.round(+v) || 1));

// The lines saved in the browser; the given ones when nothing usable is saved.
function readMaLines(text, defaults) {
  let v = null;
  try { v = JSON.parse(text); } catch (e) {}
  if (!Array.isArray(v)) return defaults;
  return v.filter(l => l && MA_KINDS.includes(l.kind) && /^#[0-9a-f]{6}$/i.test(l.color)).slice(0, MA_MAX_LINES + MA_BT_LINES)
    .map(l => ({ on: l.on !== false, kind: l.kind, n: maLength(l.n), color: l.color, ...(l.bt ? { bt: true } : {}) }));
}
