from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone

import feedparser
import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle
from utils.source_resilience import collect_feed_links, extract_article_text, get_with_retries
from utils.storage import upload_raw_html

RSS_FEEDS = [
    "https://www.business-standard.com/rss/markets-106.rss",
    "https://www.business-standard.com/rss/economy-policy-102.rss",
    "https://www.business-standard.com/rss/finance-103.rss",
    "https://www.business-standard.com/rss/companies-101.rss",
]
RSS_FALLBACK_FEEDS = [
    "https://www.business-standard.com/rss/latest.rss",
]
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.business-standard.com/",
}
ARTICLE_SELECTORS = [
    "div[itemprop='articleBody']",
    "article",
    "section.article-body",
]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class BusinessStandardSpider(BaseSpider):
    name = "business_standard"
    source_type = "news"
    parser_version = "business_standard_spider:v1.2"  # v1.2 - resilience + degraded mode
    domain_concurrency = 3

    def __init__(self) -> None:
        super().__init__()
        self._entry_by_url: dict[str, dict] = {}
        self._degraded_reason: str | None = None

    async def get_article_links(self) -> list[str]:
        links: list[str] = []
        self._entry_by_url.clear()
        for feed_url in [*RSS_FEEDS, *RSS_FALLBACK_FEEDS]:
            try:
                feed = await asyncio.to_thread(feedparser.parse, feed_url)
                for entry in feed.entries:
                    if not hasattr(entry, "link"):
                        continue
                    if entry.link not in self._entry_by_url:
                        raw_summary = entry.get("summary", "") or ""
                        self._entry_by_url[entry.link] = {
                            "title": entry.get("title", ""),
                            "summary": BeautifulSoup(raw_summary, "html.parser").get_text(" ", strip=True),
                            "published_parsed": entry.get("published_parsed"),
                        }
                        links.append(entry.link)
            except Exception:
                continue

        if links:
            self._degraded_reason = None
            return list(dict.fromkeys(links))

        fallback = await collect_feed_links(
            RSS_FEEDS,
            fallback_feed_urls=RSS_FALLBACK_FEEDS,
            headers=HEADERS,
            max_links=120,
        )
        if fallback.links:
            self._degraded_reason = None
            for link in fallback.links:
                self._entry_by_url.setdefault(link, {"title": "", "summary": "", "published_parsed": None})
            return fallback.links

        self._degraded_reason = "feed_failure:no_links"
        if fallback.diagnostics.get("failures"):
            self._degraded_reason = f"feed_failure:no_links:{fallback.diagnostics['failures'][0]}"
        return [f"degraded://{self.name}/feed"]

    async def fetch(self, url: str) -> RawArticle:
        if url.startswith("degraded://"):
            now = datetime.now(timezone.utc)
            return RawArticle(
                url=url,
                source=self.name,
                source_type=self.source_type,
                headline="Business Standard source degraded",
                body_text=None,
                author=None,
                published_at=now,
                data_as_of=now,
                ticker=None,
                http_status=None,
                error_reason=self._degraded_reason or "feed_failure:no_links",
                status="error",
            )

        entry = self._entry_by_url.get(url, {})
        rss_summary = entry.get("summary", "")
        try:
            response = await get_with_retries(url, headers=HEADERS, max_attempts=3, backoff_seconds=1.2)

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, response.text)

            soup = BeautifulSoup(response.text, "html.parser")
            headline_node = soup.select_one("h1")
            headline = headline_node.get_text(strip=True) if headline_node else None

            body_text, degrade_reason = extract_article_text(
                response.text,
                min_chars=120,
                container_selectors=ARTICLE_SELECTORS,
                fallback_summary=rss_summary,
            )

            meta_time = soup.select_one("meta[property='article:published_time']")
            published_at = None
            if meta_time and meta_time.get("content"):
                try:
                    published_at = datetime.fromisoformat(meta_time["content"].replace("Z", "+00:00"))
                except ValueError:
                    published_at = None
            if published_at is None:
                published_at = datetime.now(timezone.utc)

            if not body_text or len(body_text) < 120:
                return RawArticle(
                    url=url, source=self.name, source_type=self.source_type,
                    headline=headline, body_text=None, author=None,
                    published_at=published_at, data_as_of=published_at, ticker=None,
                    http_status=response.status_code,
                    error_reason="body_too_short",
                    raw_html_location=raw_html_location,
                    status="error",
                )

            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=body_text, author=None,
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=response.status_code,
                raw_html_location=raw_html_location,
                error_reason=degrade_reason,
                status="raw",
            )
        except httpx.HTTPStatusError as err:
            if err.response.status_code == 429:
                raise
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=None, data_as_of=None, ticker=None,
                http_status=err.response.status_code,
                error_reason=f"http_error:{err.response.status_code}",
                status="error",
            )
        except Exception as exc:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=None, data_as_of=None, ticker=None,
                http_status=None,
                error_reason=f"parse_error:{type(exc).__name__}:{exc}",
                status="error",
            )
