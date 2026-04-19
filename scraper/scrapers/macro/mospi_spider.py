from __future__ import annotations

import asyncio
import hashlib
import re
from datetime import datetime, timezone

import feedparser
import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import extract_with_trafilatura, truncate_body
from utils.storage import upload_raw_html

# Ministry of Statistics and Programme Implementation (MOSPI)
# Publishes CPI, WPI, IIP, GDP press releases
RSS_FEEDS = [
    "http://mospi.gov.in/rss-feed",
    "https://mospi.gov.in/web/mospi/press-releases",  # fallback listing
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://mospi.gov.in/",
}

MIN_BODY = 40


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class MOSPISpider(BaseSpider):
    name = "mospi"
    source_type = "macro"
    parser_version = "mospi_spider:v1.0"
    domain_concurrency = 1

    def __init__(self) -> None:
        super().__init__()
        self._entry_by_url: dict[str, dict] = {}

    async def get_article_links(self) -> list[str]:
        links: list[str] = []

        # Try RSS first
        for feed_url in RSS_FEEDS[:1]:
            try:
                feed = await asyncio.to_thread(feedparser.parse, feed_url)
                for entry in feed.entries:
                    if not hasattr(entry, "link"):
                        continue
                    raw_summary = entry.get("summary", "") or ""
                    if entry.link not in self._entry_by_url:
                        self._entry_by_url[entry.link] = {
                            "title": entry.get("title", ""),
                            "summary": BeautifulSoup(raw_summary, "html.parser").get_text(" ", strip=True),
                            "published_parsed": entry.get("published_parsed"),
                        }
                        links.append(entry.link)
            except Exception:
                pass

        # Fallback: scrape press releases listing page
        if not links:
            try:
                async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                    resp = await client.get(RSS_FEEDS[1], headers=HEADERS)
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "html.parser")
                for anchor in soup.select("a[href*='press-release']")[:20]:
                    href = anchor["href"]
                    full_url = href if href.startswith("http") else f"https://mospi.gov.in{href}"
                    title = anchor.get_text(strip=True)
                    if full_url not in self._entry_by_url and title:
                        self._entry_by_url[full_url] = {"title": title, "summary": "", "published_parsed": None}
                        links.append(full_url)
            except Exception:
                pass

        return list(dict.fromkeys(links))

    async def fetch(self, url: str) -> RawArticle:
        entry = self._entry_by_url.get(url, {})
        rss_title = entry.get("title", "MOSPI Press Release")
        rss_summary = entry.get("summary", "")

        pp = entry.get("published_parsed")
        if pp:
            try:
                published_at: datetime = datetime(*pp[:6], tzinfo=timezone.utc)
            except Exception:
                published_at = datetime.now(timezone.utc)
        else:
            published_at = datetime.now(timezone.utc)

        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                resp = await client.get(url, headers=HEADERS)
            resp.raise_for_status()

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, resp.text)

            soup = BeautifulSoup(resp.text, "html.parser")
            h1 = soup.select_one("h1") or soup.select_one("h2")
            headline = (h1.get_text(strip=True) if h1 else None) or rss_title

            body_text = truncate_body(extract_with_trafilatura(resp.text))
            if not body_text or len(body_text) < MIN_BODY:
                if rss_summary and len(rss_summary) >= MIN_BODY:
                    body_text = rss_summary

            if not body_text or len(body_text) < MIN_BODY:
                return RawArticle(
                    url=url, source=self.name, source_type=self.source_type,
                    headline=headline, body_text=None, author=None,
                    published_at=published_at, data_as_of=published_at, ticker=None,
                    http_status=resp.status_code, error_reason="body_too_short",
                    raw_html_location=raw_html_location, status="error",
                )

            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=body_text, author="MOSPI",
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=resp.status_code, raw_html_location=raw_html_location,
                status="raw",
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise
            if rss_summary and len(rss_summary) >= MIN_BODY:
                return RawArticle(
                    url=url, source=self.name, source_type=self.source_type,
                    headline=rss_title, body_text=rss_summary, author="MOSPI",
                    published_at=published_at, data_as_of=published_at, ticker=None,
                    http_status=e.response.status_code,
                    raw_html_location=None, status="raw",
                )
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=e.response.status_code,
                error_reason=f"http_error:{e.response.status_code}", status="error",
            )
        except Exception as e:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=None,
                error_reason=f"parse_error:{type(e).__name__}:{e}", status="error",
            )
