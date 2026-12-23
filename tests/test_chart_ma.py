"""modules/chart/ma.js: the moving averages of the chart, run with node and compared with pandas."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

MA = Path(__file__).resolve().parent.parent / "modules" / "chart" / "ma.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run(expression):
    code = MA.read_text(encoding="utf-8") + f"\nconsole.log(JSON.stringify({expression}))"
    return json.loads(subprocess.run(["node", "-"], input=code, capture_output=True, text=True, check=True, timeout=30).stdout)


def average(values, n, kind):
    return run(f"movingAverage({json.dumps(list(values))}, {n}, '{kind}')")


def test_small_example():
    assert average([1, 2, 3, 4, 8], 3, "SMA") == [None, None, 2, 3, 5]
    assert average([1, 2, 3, 4, 8], 3, "EMA") == [None, None, 2, 3, 5.5]
    assert average([1, 2, 3, 4, 8], 3, "WMA") == pytest.approx([None, None, 14 / 6, 20 / 6, 35 / 6])


@pytest.mark.parametrize("n", [1, 2, 20, 200])
def test_same_as_pandas(n):
    close = pd.Series(8000 + np.random.default_rng(7).normal(0, 60, 5000).cumsum()).round(2)
    weights = np.arange(1, n + 1)
    seeded = close.astype(float).copy()
    seeded.iloc[n - 1] = close.iloc[:n].mean()
    expected = {"SMA": close.rolling(n).mean(),
                "WMA": close.rolling(n).apply(lambda w: (w * weights).sum() / weights.sum(), raw=True),
                "EMA": seeded.iloc[n - 1:].ewm(span=n, adjust=False).mean().reindex(close.index)}
    for kind, want in expected.items():
        got = pd.Series(average(close, n, kind), dtype=float)
        assert got.isna().sum() == n - 1
        np.testing.assert_allclose(got[n - 1:], want[n - 1:], rtol=1e-9, err_msg=kind)


def test_too_few_bars_gives_no_average():
    assert average([1, 2], 3, "SMA") == [None, None] and average([], 3, "EMA") == []


def test_saved_lines_are_checked():
    good = {"on": False, "kind": "WMA", "n": 10, "color": "#112233"}
    bad = [{"kind": "HMA", "n": 5, "color": "#112233"}, {"kind": "SMA", "n": 5, "color": "red"}, None]
    assert run(f"readMaLines({json.dumps(json.dumps([good, *bad]))}, [])") == [good]
    assert run("""readMaLines('[{"kind":"SMA","n":-4,"color":"#112233"}]', [])""")[0]["n"] == 1
    assert run("""[readMaLines('oops', ['default']), readMaLines(null, ['default']), readMaLines('[]', ['default'])]""") == [
        ["default"], ["default"], []]
