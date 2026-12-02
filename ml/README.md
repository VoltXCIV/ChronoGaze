# Swing prediction (ML)

Training pipeline that predicts upcoming swing highs / lows from ChronoGaze data.
Kept out of the app's `requirements.txt`; install extras with `pip install -r ml/requirements.txt`.

    # 1. build features + labels from data/*.csv (4-letter stock CSVs, ~1 min)
    python -c "from ml.features import build_dataset; build_dataset().to_parquet('dataset.parquet')"
    # 2. train and compare feature sets (~12 min on 4 cores)
    python -m ml.train_swing --data dataset.parquet --out ml_results/
    # cross-check on the merged dataset (all CSVs, incl. IDX_*/crypto/gold)
    python -m ml.build_dataset                       # -> ml/output/dataset.parquet (~500 MB)
    python -m ml.train_on_merged --data ml/output/dataset.parquet --out ml_results_merged/

## Targets
- `y_sh_d3h5` / `y_sl_d3h5`: a Denoised Swing (3 candles) high / low falls on one of the next 5 bars.
- `y_sh_r1h1` / `y_sl_r1h1`: the next bar is a regular swing high / low.

## No look-ahead
- Features on row t use data up to the close of t (`tests/test_ml_features.py` cuts the series and checks).
- Final `Tag` and `trend_states` are NOT used as features: swing collapsing makes them depend on later bars.
  Swings and trend are replayed as a stream instead (`causal_swing_features`).
- Split by time: train < 2020, valid 2020-2021 (early stopping), test >= 2022, 30-day embargo at each boundary.

## Feature sets
`price` (price, causal swing/trend, IHSG), `price_cal`, `price_sec`, `full` (+ astro + sector-astro matches),
`placebo` (astro of a sky 777 days off), `astro_only`, `placebo_only`. `full` vs `placebo` is the test of whether
the astronomy features carry real signal.

## Model used by the app (`ml/swing_model.py`)
The stock page shows the probability of a swing high / low (next 5 bars and next bar) from a
price-only model, since astronomy added nothing in the comparison above.

    python -m ml.swing_model     # rebuild ml/model/*.txt + meta.json from data/*.csv (~10 min)

Fit < 2020, early stop on 2020-2021, refit on < 2022 with those rounds, score 2022+ (out of sample).
`meta.json` keeps the test AUC, base rate and the 2022+ score distribution; 🔥 in the app = the
score is in the top 10% of that distribution. The app hides the section when `lightgbm` or the
model files are missing.
