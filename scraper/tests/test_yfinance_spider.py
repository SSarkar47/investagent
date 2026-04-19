import json
import asyncio
from unittest.mock import patch

from scrapers.fundamentals.yfinance_spider import YFinanceSpider


def test_yfinance_fetch_success():
    spider = YFinanceSpider(["CDSL.NS"])
    payload = {
        "ticker": "CDSL.NS",
        "name": "CDSL",
        "sector": "Financial Services",
        "market_cap": 1_000_000_000,
        "pe_ratio": 20.5,
        "pb_ratio": 3.2,
        "data_as_of": "2026-04-18T00:00:00+00:00",
    }
    with patch.object(spider, "_build_payload", return_value=payload):
        with patch("scrapers.fundamentals.yfinance_spider.upload_raw_html", return_value="raw/path"):
            article = asyncio.run(spider.fetch("yfinance://CDSL.NS/2026-04-18"))

    assert article.status == "raw"
    assert article.source_type == "fundamentals"
    assert article.ticker == "CDSL"
    payload = json.loads(article.body_text or "{}")
    assert payload["pe_ratio"] == 20.5
    assert payload["market_cap"] == 1_000_000_000
    assert payload["data_as_of"]
