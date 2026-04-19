import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from scrapers.news.google_news_spider import GoogleNewsSpider


def test_google_news_get_links():
    spider = GoogleNewsSpider(ticker="CDSL", company_name="Central Depository")
    fake_feed = MagicMock()
    fake_feed.entries = [MagicMock(link="https://example.com/a"), MagicMock(link="https://example.com/b")]
    with patch("scrapers.news.google_news_spider.feedparser.parse", return_value=fake_feed):
        links = asyncio.run(spider.get_article_links())
    assert len(links) == 2


def test_google_news_fetch_propagates_ticker():
    spider = GoogleNewsSpider(ticker="CDSL", company_name="Central Depository")
    html = "<html><body><h1>Headline</h1><article><p>Long enough body text for parsing and success.</p><p>More details here.</p></article></body></html>"
    resp = MagicMock()
    resp.status_code = 200
    resp.text = html
    resp.raise_for_status = MagicMock()

    with patch("httpx.AsyncClient") as client_cls:
        client = AsyncMock()
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)
        client.get = AsyncMock(return_value=resp)
        client_cls.return_value = client
        with patch("scrapers.news.google_news_spider.upload_raw_html", return_value="raw/path"):
            article = asyncio.run(spider.fetch("https://example.com/story"))

    assert article.ticker == "CDSL"
    assert article.source_type == "news"
