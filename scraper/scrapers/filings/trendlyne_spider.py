from __future__ import annotations

import asyncio
import hashlib
import re
from datetime import datetime, timezone

from config.watchlist import WatchlistEntry
from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import truncate_body
from utils.storage import upload_raw_html

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
TRENDLYNE_BASE = "https://trendlyne.com"

# Quarter date pattern: "Q3 FY26", "Q2 FY25" etc.
_QUARTER_RE = re.compile(r"Q[1-4]\s+FY\d{2,4}", re.IGNORECASE)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_quarter_date(label: str) -> datetime | None:
    """Convert 'Q3 FY26' → approximate datetime (start of that quarter)."""
    m = _QUARTER_RE.search(label)
    if not m:
        return None
    parts = m.group().upper().split()
    quarter = int(parts[0][1])  # 1-4
    fy_str = parts[1][2:]       # "26" or "2026"
    fy = int(fy_str) if len(fy_str) == 4 else 2000 + int(fy_str)
    # Indian FY starts April. Q1=Apr-Jun, Q2=Jul-Sep, Q3=Oct-Dec, Q4=Jan-Mar
    month_map = {1: 4, 2: 7, 3: 10, 4: 1}
    year_adj = {1: 0, 2: 0, 3: 0, 4: 1}  # Q4 is in calendar year fy (not fy-1)
    calendar_year = (fy - 1) if quarter != 4 else fy
    month = month_map[quarter]
    try:
        return datetime(calendar_year, month, 1, tzinfo=timezone.utc)
    except ValueError:
        return None


class TrendlyneSpider(BaseSpider):
    name = "trendlyne"
    source_type = "filing"
    parser_version = "trendlyne_spider:v1.0"
    domain_concurrency = 1  # Playwright is slow; keep concurrency low

    def __init__(self, tickers: list[WatchlistEntry]):
        self.tickers = tickers
        self._payload_by_url: dict[str, dict] = {}

    async def get_article_links(self) -> list[str]:
        links: list[str] = []
        self._payload_by_url.clear()
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return links

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(user_agent=USER_AGENT)
            page = await context.new_page()

            for entry in self.tickers:
                url = f"{TRENDLYNE_BASE}/research-reports/concalls/{entry.symbol}/"
                try:
                    await page.goto(url, wait_until="networkidle", timeout=30_000)
                    await asyncio.sleep(2)

                    # Each concall card: look for quarter labels and summary text
                    cards = await page.query_selector_all("[class*='concall'], [class*='transcript']")
                    if not cards:
                        # Broader fallback: any article/section with a quarter label
                        cards = await page.query_selector_all("article, section, .card, [class*='quarter']")

                    for idx, card in enumerate(cards[:8]):  # last 8 quarters
                        try:
                            text = await card.inner_text()
                            text = text.strip()
                            if not text or len(text) < 50:
                                continue
                            link = f"trendlyne://{entry.symbol}/{idx}"
                            self._payload_by_url[link] = {
                                "text": text,
                                "symbol": entry.symbol,
                                "url": url,
                            }
                            links.append(link)
                        except Exception:
                            continue
                except Exception:
                    continue

            await browser.close()
        return links

    async def fetch(self, url: str) -> RawArticle:
        payload = self._payload_by_url.get(url)
        if payload is None:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=None, data_as_of=None, ticker=None,
                http_status=None, error_reason="missing_payload", status="error",
            )

        text = payload["text"]
        ticker = payload["symbol"]
        source_url = payload["url"]

        # Extract quarter label for headline
        m = _QUARTER_RE.search(text)
        quarter_label = m.group() if m else "Concall"
        headline = f"{ticker} {quarter_label} Concall Summary"
        data_as_of = _parse_quarter_date(quarter_label)
        published_at = data_as_of or datetime.now(timezone.utc)

        body_text = truncate_body(text, max_chars=3000)

        url_hash = _sha256(url)
        raw_html_location = upload_raw_html(url_hash, self.name, text)

        if not body_text or len(body_text) < 50:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=None, author=None,
                published_at=published_at, data_as_of=data_as_of,
                ticker=ticker, http_status=200,
                error_reason="body_too_short",
                raw_html_location=raw_html_location,
                status="error",
            )

        return RawArticle(
            url=url, source=self.name, source_type=self.source_type,
            headline=headline, body_text=body_text, author=None,
            published_at=published_at, data_as_of=data_as_of,
            ticker=ticker, http_status=200,
            raw_html_location=raw_html_location,
            status="raw",
        )
