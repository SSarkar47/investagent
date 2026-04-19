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

# Reuters India RSS feeds — international coverage with India focus
RSS_FEEDS = [
    "https://feeds.reuters.com/reuters/INbusinessNews",
    "https://feeds.reuters.com/reuters/INtopNews",
    "https://feeds.reuters.com/reuters/businessNews",
]
RSS_FALLBACK_FEEDS = [
    "https://www.reutersagency.com/feed/?best-topics=business-finance&post_type=best",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.reuters.com/",
}

MIN_BODY = 80
ARTICLE_SELECTORS = [
    "div[data-testid='article-body']",
    "article",
    "div[class*='article-body']",
]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ReutersIndiaSpider(BaseSpider):
    name = "reuters_india"
    source_type = "news"
    parser_version = "reuters_india_spider:v1.1"
    domain_concurrency = 2

    def __init__(self) -> None:
        super().__init__()
        self._entry_by_url: dict[str, dict] = {}
        self._degraded_reason: str | None = None

    async def get_article_links(self) -> list[str]:
        links: list[str] = []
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
                headline="Reuters India source degraded",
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
        rss_title = entry.get("title")
        rss_summary = entry.get("summary", "")

        try:
            resp = await get_with_retries(url, headers=HEADERS, max_attempts=3, backoff_seconds=1.2)

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, resp.text)

            soup = BeautifulSoup(resp.text, "html.parser")
            h1 = soup.select_one("h1[class*='Headline']") or soup.select_one("h1")
            headline = (h1.get_text(strip=True) if h1 else None) or rss_title

            body_text, degrade_reason = extract_article_text(
                resp.text,
                min_chars=MIN_BODY,
                container_selectors=ARTICLE_SELECTORS,
                fallback_summary=rss_summary,
            )

            meta_time = soup.select_one("meta[property='article:published_time']")
            published_at = meta_time["content"] if meta_time and meta_time.get("content") else None

            if not body_text or len(body_text) < MIN_BODY:
                return RawArticle(
                    url=url, source=self.name, source_type=self.source_type,
                    headline=headline, body_text=None, author=None,
                    published_at=None, data_as_of=None, ticker=None,
                    http_status=resp.status_code, error_reason="body_too_short",
                    raw_html_location=raw_html_location, status="error",
                )

            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=body_text, author=None,
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=resp.status_code, raw_html_location=raw_html_location,
                error_reason=degrade_reason,
                status="raw",
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise
            if rss_summary and len(rss_summary) >= MIN_BODY:
                return RawArticle(
                    url=url, source=self.name, source_type=self.source_type,
                    headline=rss_title, body_text=rss_summary, author=None,
                    published_at=None, data_as_of=None, ticker=None,
                    http_status=e.response.status_code,
                    raw_html_location=None, status="raw",
                )
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=None, data_as_of=None, ticker=None,
                http_status=e.response.status_code,
                error_reason=f"http_error:{e.response.status_code}", status="error",
            )
        except Exception as e:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=None, data_as_of=None, ticker=None,
                http_status=None,
                error_reason=f"parse_error:{type(e).__name__}:{e}", status="error",
            )
