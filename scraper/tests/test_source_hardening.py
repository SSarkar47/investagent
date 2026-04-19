import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from scrapers.news.goodreturns_spider import GoodReturnsSpider
from scrapers.news.reuters_india_spider import ReutersIndiaSpider


def test_goodreturns_get_links_degraded_marker_when_feed_empty():
    spider = GoodReturnsSpider()
    fake_feed = MagicMock()
    fake_feed.entries = []

    with patch("scrapers.news.goodreturns_spider.feedparser.parse", return_value=fake_feed):
        with patch(
            "scrapers.news.goodreturns_spider.collect_feed_links",
            new=AsyncMock(return_value=MagicMock(links=[], diagnostics={"failures": ["feed:test"]})),
        ):
            links = asyncio.run(spider.get_article_links())

    assert links == ["degraded://goodreturns/feed"]
    assert spider._degraded_reason.startswith("feed_failure:no_links")


def test_goodreturns_fetch_degraded_url_returns_structured_error():
    spider = GoodReturnsSpider()
    spider._degraded_reason = "feed_failure:no_links:test"
    article = asyncio.run(spider.fetch("degraded://goodreturns/feed"))
    assert article.status == "error"
    assert article.error_reason == "feed_failure:no_links:test"


def test_reuters_india_fetch_403_can_fallback_to_rss_summary():
    spider = ReutersIndiaSpider()
    long_summary = (
        "Reuters summary with enough details to satisfy minimum body size for fallback mode. "
        "It contains multiple clauses and market context for testing."
    )
    spider._entry_by_url["https://example.com/reuters"] = {
        "title": "Reuters test headline",
        "summary": long_summary,
        "published_parsed": None,
    }

    err_resp = MagicMock()
    err_resp.status_code = 403
    http_error = httpx.HTTPStatusError("403", request=MagicMock(), response=err_resp)

    with patch("scrapers.news.reuters_india_spider.get_with_retries", new=AsyncMock(side_effect=http_error)):
        article = asyncio.run(spider.fetch("https://example.com/reuters"))

    assert article.status == "raw"
    assert article.body_text == long_summary
