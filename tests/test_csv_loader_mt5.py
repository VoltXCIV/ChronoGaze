import pandas as pd

from shared.csv_loader import load_ohlc_csv

MT5_COMMA = (b"DATE,TIME,OPEN,HIGH,LOW,CLOSE,TICKVOL,VOL,SPREAD\r\n"
             b"2025.07.10,08:55:00,3320.83,3321.43,3320.65,3321.06,209,0,33\r\n"
             b"2025.07.10,09:00:00,3321.05,3322.48,3320.82,3321.55,327,0,32\r\n"
             b"2025.07.10,09:05:00,3321.58,3323.60,3321.30,3322.66,470,5,31\r\n")
MT5_TAB = (b"<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n"
           b"2025.07.10\t08:55:00\t3320.83\t3321.43\t3320.65\t3321.06\t209\t0\t33\n"
           b"2025.07.10\t09:00:00\t3321.05\t3322.48\t3320.82\t3321.55\t327\t0\t32\n")


def test_mt5_date_and_time_columns_are_joined():
    df = load_ohlc_csv(MT5_COMMA)
    assert len(df) == 3                                    # not collapsed into one daily bar
    assert list(df["Date"]) == list(pd.to_datetime(["2025-07-10 08:55", "2025-07-10 09:00", "2025-07-10 09:05"]))
    assert list(df["Volume"]) == [209, 327, 470]           # TICKVOL: VOL is mostly 0


def test_mt5_tab_export_with_angle_brackets():
    df = load_ohlc_csv(MT5_TAB)
    assert len(df) == 2 and df["Date"].iloc[1] == pd.Timestamp("2025-07-10 09:00")
    assert df["Close"].iloc[0] == 3321.06


def test_single_date_column_still_works():
    df = load_ohlc_csv(b"Date,Open,High,Low,Close,Volume\n2024-01-02,1,2,0.5,1.5,10\n")
    assert df["Date"].iloc[0] == pd.Timestamp("2024-01-02") and df["Volume"].iloc[0] == 10
