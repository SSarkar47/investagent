from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone

import feedparser
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle

# v2.0: RSS-only mode — NDTV Profit returns 403 on direct article fetches.
# We extract headline + summary from the RSS feed and never touch the article URL.
# body_text is the RSS description (100–400 chars); source_type stays "news".

RSS_FEEDS = [
    "https://feeds.feedburner.com/ndtvprofit-latest",
    "https://feeds.feedburner.com/ndtvprofit-markets",
    "https://feeds.feedburner.com/ndtvprofit-tax-savings",
]

MIN_BODY = 60


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_published(entry: dict) -> datetime:
    pp = entry.get("published_parsed")
    if pp:
        try:
            return datetime(*pp[:6], tzinfo=timezone.utc)
        except Exception:
            pass
    return datetime.now(timezone.utc)


class NDTVProfitSpider(BaseSpider):
    name = "ndtv_profit"
    source_type = "news"
    parser_version = "ndtv_profit_spider:v2.0"  # v2.0 — RSS-only, no HTTP fetches
    domain_concurrency = 1  # RSS only, no rate-limit concern

    def __init__(self) -> None:
        super().__init__()
        self._entry_by_url: dict[str, dict] = {}

    async def get_article_links(self) -> list[str]:
        links: list[str] = []
        for feed_url in RSS_FEEDS:
            try:
                feed = await asyncio.to_thread(feedparser.parse, feed_url)
                for entry in feed.entries:
                    if not hasattr(entry, "link"):
                        continue
                    url = entry.link.split("#")[0]  # strip #publisher= fragments
                    if url not in self._entry_by_url:
                        raw_summary = entry.get("summary", "") or ""
                        clean_summary = BeautifulSoup(raw_summary, "html.parser").get_text(" ", strip=True)
                        self._entry_by_url[url] = {
                            "title": entry.get("title", ""),
                            "summary": clean_summary,
                            "published_parsed": entry.get("published_parsed"),
                        }
                        links.append(url)
            except Exception:
                continue
        return list(dict.fromkeys(links))

    async def fetch(self, url: str) -> RawArticle:
        """No HTTP request — build article entirely from RSS entry data."""
        entry = self._entry_by_url.get(url, {})
        headline = (entry.get("title") or "").strip()
        summary = (entry.get("summary") or "").strip()
        published_at = _parse_published(entry)

        if not summary or len(summary) < MIN_BODY:
            return RawArticle(
                url=url,
                source=self.name,
                source_type=self.source_type,
                headline=headline or None,
                body_text=None,
                author=None,
                published_at=published_at,
                data_as_of=published_at,
                ticker=None,
                http_status=None,
                error_reason="rss_summary_too_short",
                raw_html_location=None,
                status="error",
            )

        return RawArticle(
            url=url,
            source=self.name,
            source_type=self.source_type,
            headline=headline or None,
            body_text=summary,
            author=None,
            published_at=published_at,
            data_as_of=published_at,
            ticker=None,
            http_status=200,
            error_reason=None,
            raw_html_location=None,
            status="raw",
        )
