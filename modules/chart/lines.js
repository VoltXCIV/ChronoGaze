// Places the labels of the vertical lines (chart.html). Each item is {x, w, rank}: its line, its width and how
// important it is (0 first). The most important label takes the top row; one that would touch another goes a row
// down, and one that finds no room in `rows` rows is left out: its line is still drawn. Labels stay inside `width`.
function placeLabels(items, width, rows, gap = 0) {
  const out = [];
  for (const it of [...items].sort((a, b) => a.rank - b.rank)) {
    const left = Math.max(0, Math.min(width - it.w, it.x - it.w / 2));
    for (let row = 0; row < rows; row++) {
      if (out.every(o => o.row !== row || left >= o.left + o.w + gap || left + it.w + gap <= o.left)) {
        out.push({ ...it, row, left });
        break;
      }
    }
  }
  return out;
}
