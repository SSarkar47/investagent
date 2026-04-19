from __future__ import annotations

import asyncio
import hashlib
import re
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle
from utils.storage import upload_raw_html

# SEBI circulars and press releases listing pages
LISTING_URLS = [
    ("circular",       "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1&ssid=3&smid=0"),
    ("press_release",  "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=2&ssid=9&smid=0"),
    ("enforcement",    "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=5&ssid=12&smid=0"),
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.sebi.gov.in/",
}

BASE_URL = "https://www.sebi.gov.in"
MIN_BODY = 30


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_sebi_date(text: str) -> datetime | None:
    """Parse dates like 'Apr 18, 2026' or 'April 18, 2026'."""
    patterns = [
        "%b %d, %Y",
        "%B %d, %Y",
        "%d/%m/%Y",
        "%Y-%m-%d",
    ]
    text = text.strip()
    for fmt in patterns:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


class SEBISpider(BaseSpider):
    name = "sebi"
    source_type = "regulatory"
    parser_version = "sebi_spider:v1.0"
    domain_concurrency = 1  # Be respectful to government site

    def __init__(self) -> None:
        super().__init__()
        self._meta_by_url: dict[str, dict] = {}

    async def get_article_links(self) -> list[str]:
        links: list[str] = []

        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            for doc_type, listing_url in LISTING_URLS:
                try:
                    resp = await client.get(listing_url, headers=HEADERS)
                    resp.raise_for_status()
                    soup = BeautifulSoup(resp.text, "html.parser")

                    # SEBI listing tables: each row has date, title, link
                    for row in soup.select("table tr"):
                        cells = row.select("td")
                        if len(cells) < 2:
                            continue

                        # Find the anchor with actual document link
                        anchor = row.select_one("a[href]")
                        if not anchor:
                            continue

                        href = anchor["href"]
                        if not href or href.startswith("#") or href.startswith("javascript"):
                            continue

                        full_url = href if href.startswith("http") else BASE_URL + href
                        title = anchor.get_text(strip=True)

                        # Extract date from first cell
                        date_text = cells[0].get_text(strip=True)
                        parsed_date = _parse_sebi_date(date_text)

                        if full_url not in self._meta_by_url:
                            self._meta_by_url[full_url] = {
                                "title": title,
                                "doc_type": doc_type,
                                "date_text": date_text,
                                "published_at": parsed_date,
                            }
                            links.append(full_url)

                except Exception:
                    continue

        return list(dict.fromkeys(links))

    async def fetch(self, url: str) -> RawArticle:
        meta = self._meta_by_url.get(url, {})
        headline = meta.get("title") or "SEBI document"
        doc_type = meta.get("doc_type", "circular")
        published_at = meta.get("published_at") or datetime.now(timezone.utc)

        # For PDFs, we can't extract body — record headline + metadata only
        if url.lower().endswith(".pdf"):
            body_text = (
                f"SEBI {doc_type.replace('_', ' ').title()}: {headline}. "
                f"Published: {published_at.strftime('%Y-%m-%d') if published_at else 'N/A'}. "
                f"Source: {url}"
            )
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=body_text, author="SEBI",
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=200, raw_html_location=None, status="raw",
            )

        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                resp = await client.get(url, headers=HEADERS)
            resp.raise_for_status()

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, resp.text)

            soup = BeautifulSoup(resp.text, "html.parser")

            # Extract main content from SEBI page
            content_div = (
                soup.select_one("div.content-wrapper")
                or soup.select_one("div#contentDiv")
                or soup.select_one("div.main-content")
                or soup.select_one("main")
            )
            if content_div:
                body_text = content_div.get_text(" ", strip=True)
            else:
                # Fallback: all paragraph text
                paras = soup.select("p")
                body_text = " ".join(p.get_text(strip=True) for p in paras if p.get_text(strip=True))

            body_text = re.sub(r"\s{2,}", " ", body_text).strip()

            if not body_text or len(body_text) < MIN_BODY:
                body_text = f"SEBI {doc_type}: {headline}"

            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=body_text[:8000], author="SEBI",
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=resp.status_code, raw_html_location=raw_html_location,
                status="raw",
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=None, author=None,
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=e.response.status_code,
                error_reason=f"http_error:{e.response.status_code}", status="error",
            )
        except Exception as e:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=None, author=None,
                published_at=published_at, data_as_of=published_at, ticker=None,
                http_status=None,
                error_reason=f"parse_error:{type(e).__name__}:{e}", status="error",
            )
