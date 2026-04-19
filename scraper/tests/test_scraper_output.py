from datetime import datetime, timezone
from unittest.mock import patch

from db.queries import get_scraper_output


class _MockExec:
    def __init__(self, data):
        self.data = data


class _MockTable:
    def __init__(self, name, data_map):
        self.name = name
        self.data_map = data_map

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, *_args, **_kwargs):
        return self

    def or_(self, *_args, **_kwargs):
        return self

    def gte(self, *_args, **_kwargs):
        return self

    def order(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def execute(self):
        return _MockExec(self.data_map.get(self.name, []))


class _MockClient:
    def __init__(self, data_map):
        self.data_map = data_map

    def table(self, name):
        return _MockTable(name, self.data_map)


def test_get_scraper_output_has_all_buckets():
    row = {
        "url": "https://example.com/article",
        "ticker": "CDSL",
        "source": "yfinance",
        "source_type": "fundamentals",
        "headline": "Sample",
        "body_text": "{}",
        "author": None,
        "published_at": datetime.now(timezone.utc).isoformat(),
        "data_as_of": datetime.now(timezone.utc).isoformat(),
        "scraped_at": datetime.now(timezone.utc).isoformat(),
    }
    mock_client = _MockClient({"raw_articles": [row]})
    with patch("db.queries.supabase_client", return_value=mock_client):
        output = get_scraper_output("CDSL", days_back=7)
    assert output.ticker == "CDSL"
    assert output.fundamentals is not None
    assert output.news is not None
    assert output.filings is not None
    assert output.social is not None
