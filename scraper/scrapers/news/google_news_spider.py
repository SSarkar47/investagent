from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
import time
from urllib.parse import quote_plus

import feedparser
import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import extract_with_trafilatura, truncate_body
from utils.storage import upload_raw_html

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class GoogleNewsSpider(BaseSpider):
    name = "google_news"
    source_type = "news"
    parser_version = "google_news_spider:v1.1"  # v1.1 - follow redirect to publisher + trafilatura
    domain_concurrency = 2

    def __init__(self, ticker: str, company_name: str):
        self.ticker = ticker.upper().strip()
        self.company_name = company_name
        self._entry_by_url: dict[str, dict] = {}
        query = quote_plus(f"{company_name} stock India")
        self._query_url = (
            "https://news.google.com/rss/search"
            f"?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
        )

    async def get_article_links(self) -> list[str]:
        feed = await asyncio.to_thread(feedparser.parse, self._query_url)
        self._entry_by_url.clear()
        links = []
        for entry in feed.entries:
            if not hasattr(entry, "link"):
                continue
            link = entry.link
            links.append(link)
            self._entry_by_url[link] = {
                "title": getattr(entry, "title", None),
                "summary": getattr(entry, "summary", None),
                "published_parsed": getattr(entry, "published_parsed", None),
            }
        return list(dict.fromkeys(links))

    async def fetch(self, url: str) -> RawArticle:
        # Google News RSS article URLs redirect to a JS/consent page — fetch is not reliable.
        # Use RSS metadata only: headline + source attribution as body text.
        entry = self._entry_by_url.get(url, {})
        rss_title = entry.get("title") or f"{self.company_name} news"

        published_at = None
        published_parsed = entry.get("published_parsed")
        if published_parsed:
            published_at = datetime.fromtimestamp(time.mktime(published_parsed), tz=timezone.utc)
        if published_at is None:
            published_at = datetime.now(timezone.utc)

        # RSS summary for Google News is usually "Headline - Publisher" — use as body
        raw_summary = BeautifulSoup(entry.get("summary") or "", "html.parser").get_text(" ", strip=True)
        source_tag = entry.get("source", {})
        publisher = source_tag.get("title", "") if isinstance(source_tag, dict) else ""
        body_text = raw_summary if raw_summary and len(raw_summary) >= 20 else rss_title
        if publisher and publisher not in body_text:
            body_text = f"{body_text} [{publisher}]"

        return RawArticle(
            url=url, source=self.name, source_type=self.source_type,
            headline=rss_title, body_text=body_text, author=publisher or None,
            published_at=published_at, data_as_of=published_at,
            ticker=self.ticker, http_status=200,
            raw_html_location=None,
            status="raw",
        )
