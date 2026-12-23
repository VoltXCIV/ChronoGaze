// The tables of the app (shared/table.py): sortable headers, one selected row, rows added while scrolling, CSV.
// data = {title, info, csv, cols: [{n, k, t}], rows: [[cell, ...]], ids, pick, sel, more, extra}
//   cell = shown text, or [shown text, value to sort and draw by]; k = kind of column (see draw)
const BATCH = 150;
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const text = c => Array.isArray(c) ? c[0] : c === null || c === undefined ? '—' : String(c);
const value = c => Array.isArray(c) ? c[1] : c;
const RIGHT = new Set(['num', 'sign', 'bar']);

function draw(cell, kind) {
  const t = esc(text(cell)), v = value(cell);
  if (kind === 'bar') return `<span class="bar"><i style="width:${Math.max(0, Math.min(100, +v || 0))}%"></i></span>${t}`;
  if (kind === 'sign') return typeof v === 'number' && v ? `<span class="${v < 0 ? 'dn' : 'up'}">${t}</span>` : t;
  if (kind === 'swing') return t.replace(/^High/, '<span class="au">▼ High</span>').replace(/^Low/, '<span class="tl">▲ Low</span>');
  if (kind === 'ok') return v ? `<span class="au">★ ${t}</span>` : `<span class="mu">${t}</span>`;
  if (kind === 'state') return `<span class="${v === true ? 'up' : v === false ? 'dn' : 'mu'}">${t}</span>`;
  if (kind === 'trend') return t.replace(/Uptrend/g, '<span class="up">Uptrend</span>').replace(/Downtrend/g, '<span class="dn">Downtrend</span>');
  if (kind === 'wrap') return `<div class="mu wr">${t}</div>`;
  if (kind === 'mute') return `<span class="mu">${t}</span>`;
  return t;
}

export default function ({ data, parentElement, setStateValue }) {
  const root = parentElement, box = root.querySelector('.cgt');
  const mem = root._cgt || (root._cgt = { sort: null, more: false, sel: undefined, sent: undefined });
  if (mem.sent !== data.sel) { mem.sel = data.sel; mem.sent = data.sel; }      // Python chose another row
  const all = data.rows.map((cells, i) => ({ cells, id: data.ids ? data.ids[i] : String(i), extra: !!(data.extra && data.extra[i]) }));
  const order = () => {
    let rows = data.more && !mem.more ? all.filter(r => !r.extra) : all.slice();
    if (mem.sort) {
      const [c, dir] = mem.sort, empty = v => v === null || v === undefined || v === '' || Number.isNaN(v);
      rows.sort((a, b) => {
        const x = value(a.cells[c]), y = value(b.cells[c]);
        if (empty(x) || empty(y)) return empty(x) - empty(y);                    // rows without a value stay at the end
        return (typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y))) * dir;
      });
    }
    return rows;
  };
  const cls = k => RIGHT.has(k) ? ' class="r"' : '';
  let rows = [], shown = 0;
  const html = r => `<tr data-id="${esc(r.id)}"${data.pick ? ` class="pick${r.id === mem.sel ? ' on' : ''}" tabindex="0" aria-selected="${r.id === mem.sel}"` : ''}>` +
    r.cells.map((c, i) => `<td${cls(data.cols[i].k)}>${draw(c, data.cols[i].k)}</td>`).join('') + '</tr>';
  const more = () => {
    const body = box.querySelector('tbody');
    if (!body || shown >= rows.length) return;
    body.insertAdjacentHTML('beforeend', rows.slice(shown, shown + BATCH).map(html).join(''));
    shown += BATCH;
  };
  const paint = () => {
    rows = order(); shown = 0;
    const s = mem.sort;
    box.innerHTML = (data.title || data.info || data.csv || data.more ? `<div class="top">${data.title ? `<h3>${esc(data.title)}</h3>` : ''}${data.info || ''}<span class="gap"></span>` +
        (data.more ? `<label><input type="checkbox"${mem.more ? ' checked' : ''}>${esc(data.more)}</label>` : '') +
        (data.csv ? '<button type="button" class="csv" title="Download this table as CSV">CSV</button>' : '') + '</div>' : '') +
      `<table><thead><tr>${data.cols.map((c, i) => `<th${cls(c.k)}${s && s[0] === i ? ` aria-sort="${s[1] > 0 ? 'ascending' : 'descending'}"` : ''}>` +
        `<button type="button" data-c="${i}"${c.t ? ` title="${esc(c.t)}"` : ''}>${esc(c.n)}${s && s[0] === i ? (s[1] > 0 ? ' ↑' : ' ↓') : ''}</button></th>`).join('')}</tr></thead><tbody></tbody></table>` +
      (rows.length ? '' : `<p class="mu none">${esc(data.empty || 'No rows.')}</p>`) + '<div class="end"></div>';
    more();
    if (mem.watch) mem.watch.disconnect();
    mem.watch = new IntersectionObserver(e => { if (e.some(x => x.isIntersecting)) more(); }, { rootMargin: '600px' });
    mem.watch.observe(box.querySelector('.end'));
  };
  const pick = tr => {
    if (!data.pick || !tr || tr.dataset.id === mem.sel) return;
    mem.sel = tr.dataset.id; mem.sent = mem.sel;
    box.querySelectorAll('tr.on').forEach(x => { x.classList.remove('on'); x.setAttribute('aria-selected', 'false'); });
    tr.classList.add('on'); tr.setAttribute('aria-selected', 'true');
    setStateValue('pick', mem.sel + '|' + Date.now());      // a time, so the same row counts as a new choice
  };
  box.onclick = e => {
    const th = e.target.closest('th button'), tr = e.target.closest('tbody tr');
    if (th) {
      const c = +th.dataset.c, first = ['num', 'sign', 'bar', 'ok'].includes(data.cols[c].k) ? -1 : 1;
      mem.sort = !mem.sort || mem.sort[0] !== c ? [c, first] : mem.sort[1] === first ? [c, -first] : null;
      paint();
    } else if (e.target.closest('.csv')) {
      const q = s => /[",\n;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
      const lines = [data.cols.map(c => q(c.n)), ...order().map(r => r.cells.map(c => q(text(c))))].map(l => l.join(','));
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv' }));
      a.download = data.csv + '.csv'; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    } else pick(tr);
  };
  box.onchange = e => { if (e.target.type === 'checkbox') { mem.more = e.target.checked; paint(); } };
  box.onkeydown = e => {
    const tr = e.target.closest('tbody tr');
    if (!tr) return;
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(tr); }
    const to = { ArrowDown: tr.nextElementSibling, ArrowUp: tr.previousElementSibling }[e.key];
    if (to) { e.preventDefault(); to.focus(); pick(to); }
  };
  const key = JSON.stringify([data.title, data.cols, data.rows.length, data.rows[0], data.rows[data.rows.length - 1], data.info]);
  if (mem.key === key && mem.json === data.rows.length && box.firstChild && mem.rows === JSON.stringify(data.rows)) {
    const on = [...box.querySelectorAll('tr.pick')];                             // same table: only the selection moved
    on.forEach(x => { const y = x.dataset.id === mem.sel; x.classList.toggle('on', y); x.setAttribute('aria-selected', String(y)); });
  } else {
    if (mem.cols !== JSON.stringify(data.cols)) mem.sort = null;
    mem.cols = JSON.stringify(data.cols); mem.key = key; mem.json = data.rows.length; mem.rows = JSON.stringify(data.rows);
    paint();
  }
  const on = box.querySelector('tr.on');
  if (on && mem.seen !== mem.sel) { mem.seen = mem.sel; on.scrollIntoView({ block: 'nearest' }); }
  return () => { if (mem.watch) mem.watch.disconnect(); };
}
