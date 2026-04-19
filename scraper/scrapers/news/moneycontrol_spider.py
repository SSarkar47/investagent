import asyncio
import hashlib

import feedparser
import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import extract_with_trafilatura, truncate_body
from utils.storage import upload_raw_html

RSS_FEEDS = [
    "https://www.moneycontrol.com/rss/latestnews.xml",
    "https://www.moneycontrol.com/rss/marketreports.xml",
    "https://www.moneycontrol.com/rss/economy.xml",
]

# Moneycontrol returns 403 to bot User-Agents; browser headers required
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Referer": "https://www.moneycontrol.com/",
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class MoneycontrolSpider(BaseSpider):
    name = "moneycontrol"
    source_type = "news"
    parser_version = "moneycontrol_spider:v1.1"  # v1.1 - trafilatura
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
                resp = await client.get(url, headers=HEADERS)
            resp.raise_for_status()

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, resp.text)

            soup = BeautifulSoup(resp.text, "html.parser")
            h1 = soup.select_one("h1")
            headline = h1.get_text(strip=True) if h1 else None

            body_text = truncate_body(extract_with_trafilatura(resp.text))

            author_tag = soup.select_one("div.article_author a") or soup.select_one(".author-name")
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
