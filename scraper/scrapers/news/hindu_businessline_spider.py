from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone

import feedparser
import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import extract_with_trafilatura, truncate_body
from utils.storage import upload_raw_html

RSS_FEEDS = [
    "https://www.thehindubusinessline.com/markets/?service=rss",
    "https://www.thehindubusinessline.com/economy/?service=rss",
    "https://www.thehindubusinessline.com/companies/?service=rss",
    "https://www.thehindubusinessline.com/portfolio/?service=rss",
]

USER_AGENT = "AnimalSpiritBot/1.0 (research; contact: your@email.com)"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class HinduBusinessLineSpider(BaseSpider):
    name = "hindu_businessline"
    source_type = "news"
    parser_version = "hindu_businessline_spider:v1.0"
    domain_concurrency = 2

    async def get_article_links(self) -> list[str]:
        links = []
        for feed_url in RSS_FEEDS:
            feed = await asyncio.to_thread(feedparser.parse, feed_url)
            links.extend([entry.link for entry in feed.entries if hasattr(entry, "link")])
        return list(dict.fromkeys(links))

    async def fetch(self, url: str) -> RawArticle:
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
                resp = await client.get(url, headers={"User-Agent": USER_AGENT})
            resp.raise_for_status()

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, resp.text)

            soup = BeautifulSoup(resp.text, "html.parser")
            h1 = soup.select_one("h1")
            headline = h1.get_text(strip=True) if h1 else None

            body_text = truncate_body(extract_with_trafilatura(resp.text))

            author_tag = soup.select_one("[class*='author']") or soup.select_one("[rel='author']")
            author = author_tag.get_text(strip=True) if author_tag else None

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
                    http_status=resp.status_code,
                    error_reason="body_too_short",
                    raw_html_location=raw_html_location,
                    status="error",
                )

            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=body_text, author=author,
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=resp.status_code,
                raw_html_location=raw_html_location,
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
