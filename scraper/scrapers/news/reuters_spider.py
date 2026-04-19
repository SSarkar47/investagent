"""
Yahoo Finance news spider — uses the yfinance library's .news property.
Returns recent news items for each watchlist ticker, sourced via Yahoo Finance's
internal news API (no RSS, no scraping, no 403/DNS failures).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from scrapers.base import BaseSpider, RawArticle


class ReutersSpider(BaseSpider):
    """Fetches ticker-specific news via yfinance.Ticker.news for watchlist symbols."""
    name = "yahoo_finance"
    source_type = "news"
    parser_version = "reuters_spider:v2.0"  # v2.0 - yfinance news API
    domain_concurrency = 3

    def __init__(self, tickers: list[str] | None = None):
        # tickers in "RELIANCE.NS" format
        self._tickers: list[str] = tickers or []
        # pseudo-URLs: yfinews://<ticker>/<index>
        self._news_cache: dict[str, list[dict]] = {}

    async def get_article_links(self) -> list[str]:
        links: list[str] = []
        for ticker in self._tickers:
            items = await asyncio.to_thread(self._fetch_news, ticker)
            self._news_cache[ticker] = items
            for i, _ in enumerate(items):
                links.append(f"yfinews://{ticker}/{i}")
        return links

    def _fetch_news(self, ticker: str) -> list[dict]:
        try:
            import yfinance as yf
            return yf.Ticker(ticker).news or []
        except Exception:
            return []

    async def fetch(self, url: str) -> RawArticle:
        # Parse pseudo-URL: yfinews://RELIANCE.NS/0
        rest = url.removeprefix("yfinews://")
        parts = rest.rsplit("/", 1)
        ticker = parts[0] if len(parts) == 2 else rest
        idx = int(parts[1]) if len(parts) == 2 and parts[1].isdigit() else 0
        ticker_symbol = ticker.split(".", 1)[0]

        items = self._news_cache.get(ticker, [])
        if idx >= len(items):
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=None, data_as_of=None, ticker=ticker_symbol,
                http_status=None, error_reason="index_out_of_range",
                status="error",
            )

        item = items[idx]
        headline = item.get("title") or item.get("headline") or ""
        publisher = item.get("publisher") or ""
        article_url = item.get("link") or item.get("url") or url

        # providerPublishTime is a Unix timestamp
        ts = item.get("providerPublishTime")
        if ts:
            published_at = datetime.fromtimestamp(int(ts), tz=timezone.utc)
        else:
            published_at = datetime.now(timezone.utc)

        # body_text: headline + publisher attribution (no HTTP fetch needed)
        body_text = headline
        if publisher and publisher not in body_text:
            body_text = f"{body_text} [{publisher}]"

        return RawArticle(
            url=article_url,
            source=self.name,
            source_type=self.source_type,
            headline=headline,
            body_text=body_text,
            author=publisher or None,
            published_at=published_at,
            data_as_of=published_at,
            ticker=ticker_symbol,
            http_status=200,
            raw_html_location=None,
            status="raw",
        )
