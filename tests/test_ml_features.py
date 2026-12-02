"""No-look-ahead check: features on bar t must not change when later bars are removed."""
import numpy as np
import pandas as pd
import pytest

from ml.features import causal_swing_features, price_features, add_labels


def _random_ohlc(n=400, seed=0):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    o = c * np.exp(rng.normal(0, 0.005, n))
    h = np.maximum(o, c) * np.exp(np.abs(rng.normal(0, 0.01, n)))
    l = np.minimum(o, c) * np.exp(-np.abs(rng.normal(0, 0.01, n)))
    return pd.DataFrame({"Date": pd.bdate_range("2020-01-01", periods=n), "Open": o, "High": h,
                         "Low": l, "Close": c, "Volume": rng.integers(1, 1000, n).astype(float)})


def _features(df):
    f, atr = price_features(df)
    sw = causal_swing_features(df["High"].to_numpy(float), df["Low"].to_numpy(float),
                               df["Close"].to_numpy(float), atr.to_numpy(float))
    return pd.concat([f, pd.DataFrame(sw, index=df.index)], axis=1)


@pytest.mark.parametrize("cut", [50, 123, 250, 399])
def test_features_are_causal(cut):
    df = _random_ohlc()
    full = _features(df).iloc[:cut]
    part = _features(df.iloc[:cut].copy())
    pd.testing.assert_frame_equal(full, part, check_exact=False, rtol=1e-9)


def test_labels_look_forward_only():
    df = add_labels(_random_ohlc())
    assert {"y_sh_d3h5", "y_sl_d3h5", "y_sh_r1h1", "y_sl_r1h1", "label_ok"} <= set(df.columns)
    assert not df["label_ok"].iloc[-1]
