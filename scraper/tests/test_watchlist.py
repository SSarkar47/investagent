from config.watchlist import load_watchlist


def test_watchlist_loads_default_file():
    rows = load_watchlist()
    assert rows
    assert all(row.symbol for row in rows)
    assert all(row.company_name for row in rows)
