from __future__ import annotations

import asyncio
import hashlib

import feedparser
import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import extract_with_trafilatura, truncate_body
from utils.storage import upload_raw_html

RSS_FEEDS = [
    "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/market.xml",
    "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/economy.xml",
    "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/finance.xml",
    "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/business.xml",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.cnbctv18.com/",
}

MIN_BODY = 100


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class CNBCTV18Spider(BaseSpider):
    name = "cnbctv18"
    source_type = "news"
    parser_version = "cnbctv18_spider:v1.0"
    domain_concurrency = 3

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
        return list(dict.fromkeys(links))

    async def fetch(self, url: str) -> RawArticle:
        entry = self._entry_by_url.get(url, {})
        rss_title = entry.get("title")
        rss_summary = entry.get("summary", "")

        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
                resp = await client.get(url, headers=HEADERS)
            resp.raise_for_status()

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, resp.text)

            soup = BeautifulSoup(resp.text, "html.parser")
            h1 = soup.select_one("h1") or soup.select_one("[class*='headline']")
            headline = (h1.get_text(strip=True) if h1 else None) or rss_title

            body_text = truncate_body(extract_with_trafilatura(resp.text))
            if not body_text or len(body_text) < MIN_BODY:
                if rss_summary and len(rss_summary) >= MIN_BODY:
                    body_text = rss_summary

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
                status="raw",
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise
            # Fall back to RSS summary on access errors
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
