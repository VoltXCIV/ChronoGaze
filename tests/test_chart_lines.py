"""modules/chart/lines.js: the labels of the chart's vertical lines, run with node."""
import json
import shutil
import subprocess
from itertools import combinations
from pathlib import Path

import pytest

LINES = Path(__file__).resolve().parent.parent / "modules" / "chart" / "lines.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def place(items, width, rows):
    code = LINES.read_text(encoding="utf-8") + f"\nconsole.log(JSON.stringify(placeLabels({json.dumps(items)}, {width}, {rows})))"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True, timeout=30).stdout)


def test_labels_never_overlap():
    out = place([{"x": 100 + 3 * i, "w": 90, "rank": i} for i in range(40)], 900, 3)
    for a, b in combinations(out, 2):
        assert a["row"] != b["row"] or abs(a["left"] - b["left"]) >= 90
    assert out[0]["rank"] == 0                       # the strongest one always has its label
    assert len({o["row"] for o in out}) == 3


def test_labels_stay_inside_the_chart():
    assert [o["left"] for o in place([{"x": 2, "w": 90, "rank": 0}, {"x": 899, "w": 90, "rank": 1}], 900, 3)] == [0, 810]


def test_labels_of_different_widths_do_not_touch():
    out = place([{"x": 200, "w": 40, "rank": 0}, {"x": 262, "w": 90, "rank": 1}], 900, 1)
    assert [o["rank"] for o in out] == [0]           # 217..307 would start inside 180..220
