from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import extract_with_trafilatura, truncate_body
from utils.storage import upload_raw_html

RBI_BASE = "https://www.rbi.org.in"

# Listing pages: press releases and monetary policy
LISTING_PAGES = [
    f"{RBI_BASE}/Scripts/BS_PressReleaseDisplay.aspx",
    f"{RBI_BASE}/Scripts/BS_MonetaryPolicyStatementsDisplay.aspx",
]

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RBISpider(BaseSpider):
    name = "rbi"
    source_type = "macro"
    parser_version = "rbi_spider:v1.1"
    domain_concurrency = 2

    async def get_article_links(self) -> list[str]:
        links: list[str] = []
        headers = {"User-Agent": USER_AGENT}
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            for page_url in LISTING_PAGES:
                try:
                    resp = await client.get(page_url, headers=headers)
                    resp.raise_for_status()
                    soup = BeautifulSoup(resp.text, "html.parser")
                    for a in soup.select("table.tablebg a[href], td.tabledata a[href]"):
                        href = a.get("href", "")
                        if not href or href.startswith("http"):
                            continue
                        if "prid=" in href or "Id=" in href or "SID=" in href:
                            full = f"{RBI_BASE}/Scripts/{href.lstrip('/')}"
                            if full not in links:
                                links.append(full)
                except Exception:
                    continue
        return links[:30]

    async def fetch(self, url: str) -> RawArticle:
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
                resp = await client.get(url, headers={"User-Agent": USER_AGENT})
            resp.raise_for_status()

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, resp.text)

            soup = BeautifulSoup(resp.text, "html.parser")
            h1 = soup.select_one("h1") or soup.select_one("h2") or soup.select_one(".pressRelease h3")
            headline = h1.get_text(strip=True) if h1 else None

            body_text = truncate_body(extract_with_trafilatura(resp.text))

            date_tag = soup.select_one(".pressRelease td:first-child") or soup.select_one("span.tabledata")
            published_at = datetime.now(timezone.utc)

            if not body_text or len(body_text) < 80:
                # Fall back to direct text scraping from RBI's table layout
                content_div = soup.select_one("div#main") or soup.select_one("table.tablebg")
                if content_div:
                    raw_text = content_div.get_text(separator=" ", strip=True)
                    if len(raw_text) >= 80:
                        body_text = raw_text[:5000]

            if not body_text or len(body_text) < 80:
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
                headline=headline, body_text=body_text, author=None,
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
