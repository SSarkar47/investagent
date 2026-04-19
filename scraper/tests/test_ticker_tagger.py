from config.watchlist import WatchlistEntry
from utils.ticker_tagger import tag_ticker


def test_tagger_finds_symbol():
    watchlist = [WatchlistEntry(symbol="CDSL", bse_code="543232", company_name="Central Depository", aliases=["Central Depository"])]
    assert tag_ticker("CDSL Q4 results", "", watchlist) == "CDSL"


def test_tagger_finds_alias():
    watchlist = [WatchlistEntry(symbol="CDSL", bse_code="543232", company_name="Central Depository", aliases=["Central Depository"])]
    assert tag_ticker("Central Depository sees growth", "", watchlist) == "CDSL"


def test_tagger_returns_none_for_macro():
    watchlist = [WatchlistEntry(symbol="CDSL", bse_code="543232", company_name="Central Depository", aliases=["Central Depository"])]
    assert tag_ticker("RBI holds repo rate", "", watchlist) is None
