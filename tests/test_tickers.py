from shared import instruments, tag_db
from shared.config import DATA_DIR
from shared.tickers import find_ticker, ticker_list


def recorded(file, symbol, name="", sheet="Other Tag"):
    return {"file": file, "symbol": symbol, "name": name, "sheet": sheet}


ROWS = ticker_list(
    ["BBCA.csv", "^JKSE.csv", "XAUUSD.csv", "NEWX.csv", "MYFILE.csv", "DB Index.csv", "EURUSD=X.csv"],
    [recorded("BBCA.csv", "IDX:BBCA", "PT Bank Central Asia Tbk", "IDX Tag"), recorded("^JKSE.csv", "IDX:COMPOSITE", "IDX COMPOSITE"),
     recorded("XAUUSD.csv", "COMEX:GC1!", "Gold"), recorded("EURUSD=X.csv", "FX_IDC:EURUSD", "EUR/USD"),
     recorded("GONE.csv", "IDX:GONE", "", "IDX Tag")],
    {"BBCA", "NEWX"},
    [{"names": {"xauusd", "xauusd.csv"}, "category": "Komoditas", "symbol": "COMEX:GC1!", "pip": None}])


def test_market_comes_from_the_recorded_symbol():
    # a file Tag DB does not record is Indonesian only when it is named after an IDX code; it is never guessed
    assert {r["id"]: r["market"] for r in ROWS} == {
        "^JKSE": "ihsg", "BBCA": "ihsg", "XAUUSD": "global", "NEWX": "ihsg", "MYFILE": None, "EURUSD=X": "global"}


def test_names_and_categories():
    by = {r["id"]: r for r in ROWS}
    assert by["BBCA"] == {"id": "BBCA", "file": "BBCA.csv", "name": "PT Bank Central Asia Tbk", "market": "ihsg", "cat": "Stocks"}
    assert [by[k]["cat"] for k in ("^JKSE", "XAUUSD", "EURUSD=X", "NEWX", "MYFILE")] == ["Index", "Commodities", "Forex", "Stocks", ""]
    assert by["MYFILE"]["name"] == ""


def test_default_ticker_comes_first_then_by_code():
    assert [r["id"] for r in ROWS] == ["^JKSE", "BBCA", "EURUSD=X", "MYFILE", "NEWX", "XAUUSD"]


def test_find_ticker():
    assert find_ticker(ROWS, "eurusd=x")["file"] == "EURUSD=X.csv"
    assert [find_ticker(ROWS, bad) for bad in ("../db/users", "NOPE", "", "BBCA.csv", "GONE")] == [None] * 5


def test_real_files_all_have_a_market():
    files = [p.name for p in DATA_DIR.glob("*.csv")]
    rows = ticker_list(files, tag_db.load_db_files(), {s["code"] for s in tag_db.load_idx_tags()}, instruments.load_other_tag())
    assert len(rows) == len(files) - 1                                   # all but DB Index.csv
    assert [r["id"] for r in rows if not r["market"] or not r["cat"]] == []
    got = {r["id"]: (r["market"], r["cat"]) for r in rows}
    assert {k: got[k] for k in ("^JKSE", "BBCA", "EURUSD=X", "BTC-USD", "^GSPC", "CL1!", "XAUUSD", "QQQ")} == {
        "^JKSE": ("ihsg", "Index"), "BBCA": ("ihsg", "Stocks"), "EURUSD=X": ("global", "Forex"), "BTC-USD": ("global", "Crypto"),
        "^GSPC": ("global", "Index"), "CL1!": ("global", "Commodities"), "XAUUSD": ("global", "Commodities"), "QQQ": ("global", "Stocks")}
