import asyncio
import hashlib

import feedparser
import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import extract_with_trafilatura, truncate_body
from utils.storage import upload_raw_html

RSS_FEEDS = [
    "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
    "https://economictimes.indiatimes.com/industry/rssfeeds/13352306.cms",
]

USER_AGENT = "AnimalSpiritBot/1.0 (research; contact: your@email.com)"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ETMarketsSpider(BaseSpider):
    name = "et_markets"
    source_type = "news"
    parser_version = "et_markets_spider:v1.1"  # v1.1 - trafilatura
    domain_concurrency = 3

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
            h1 = soup.select_one("h1.artTitle") or soup.select_one("h1")
            headline = h1.get_text(strip=True) if h1 else None

            body_text = truncate_body(extract_with_trafilatura(resp.text))

            author_tag = soup.select_one("div.author-name") or soup.select_one(".artByline")
            author = author_tag.get_text(strip=True) if author_tag else None

            meta_time = soup.select_one("meta[property='article:published_time']")
            published_at = meta_time["content"] if meta_time and meta_time.get("content") else None

            if not body_text or len(body_text) < 100:
                return RawArticle(
                    url=url, source=self.name, source_type=self.source_type,
                    headline=headline, body_text=None, author=None,
                    published_at=None, data_as_of=None, ticker=None,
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

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=None, data_as_of=None, ticker=None,
                http_status=e.response.status_code,
                error_reason=f"http_error:{e.response.status_code}",
                status="error",
            )
        except Exception as e:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=None, data_as_of=None, ticker=None,
                http_status=None,
                error_reason=f"parse_error:{type(e).__name__}:{e}",
                status="error",
            )
