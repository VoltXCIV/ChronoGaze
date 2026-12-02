"""The app's swing prediction must not look ahead, and the saved model must load."""
import pandas as pd
import pytest

from ml.features import market_features
from ml.swing_model import SwingModel, feature_columns, ticker_features
from shared.csv_loader import load_ohlc_csv
from tests.test_ml_features import _random_ohlc


def _market():
    m = _random_ohlc(500, seed=1)
    m["Date"] = m["Date"] - pd.Timedelta(days=30)
    return m


@pytest.mark.parametrize("cut", [80, 250, 399])
def test_ticker_features_are_causal(cut):
    df = _random_ohlc()
    mkt = pd.DataFrame({"Date": _market()["Date"], "mkt_ret_1": range(500)})
    full = ticker_features(df, mkt).iloc[:cut]
    part = ticker_features(df.iloc[:cut].copy(), mkt)
    pd.testing.assert_frame_equal(full, part, check_exact=False, rtol=1e-9)
    assert "mkt_date" not in feature_columns(full.columns)


@pytest.mark.skipif(not SwingModel.available(), reason="no trained model in ml/model/")
def test_saved_model_predicts_without_lookahead():
    pytest.importorskip("lightgbm")
    model = SwingModel()
    df = load_ohlc_csv("data/BBCA.csv")
    mkt = market_features()
    full = model.predict(df, mkt)
    part = model.predict(df.iloc[:-30], mkt)
    tail = full.iloc[len(part) - 5:len(part)].reset_index(drop=True)
    pd.testing.assert_frame_equal(tail, part.iloc[-5:].reset_index(drop=True), check_exact=False, rtol=1e-9)
    for t in model.meta["targets"]:
        assert full[t].between(0, 1).all()
