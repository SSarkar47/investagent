from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from scrapers.base import BaseSpider, RawArticle
from utils.storage import upload_raw_html


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _first_number(text: str | None) -> float | None:
    if not text:
        return None
    match = re.search(r"-?\d+(?:,\d{3})*(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", ""))
    except ValueError:
        return None


def _extract_ratio(html: str, label: str) -> float | None:
    pattern = re.compile(rf"{re.escape(label)}[^0-9-]*([-0-9,]+(?:\.\d+)?)", re.IGNORECASE)
    match = pattern.search(html)
    if not match:
        return None
    return _first_number(match.group(1))


class ScreenerSpider(BaseSpider):
    name = "screener"
    source_type = "fundamentals"
    parser_version = "screener_spider:v1.0"
    domain_concurrency = 1

    def __init__(self, tickers: list[str]):
        self.tickers = tickers

    async def get_article_links(self) -> list[str]:
        return [f"https://www.screener.in/company/{ticker}/" for ticker in self.tickers]

    async def fetch(self, url: str) -> RawArticle:
        ticker = urlparse(url).path.strip("/").split("/")[-1].upper()
        try:
            from playwright.async_api import async_playwright

            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True)
                page = await browser.new_page()
                response = await page.goto(url, wait_until="networkidle")
                html = await page.content()
                await browser.close()

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, html)

            payload = {
                "ticker": ticker,
                "market_cap_cr": _extract_ratio(html, "Market Cap"),
                "pe_ratio": _extract_ratio(html, "Stock P/E"),
                "pb_ratio": _extract_ratio(html, "Book Value"),
                "roe_pct": _extract_ratio(html, "ROE"),
                "roce_pct": _extract_ratio(html, "ROCE"),
                "sales_growth_3y_pct": _extract_ratio(html, "Sales Growth"),
                "profit_growth_3y_pct": _extract_ratio(html, "Profit Growth"),
                "promoter_holding_pct": _extract_ratio(html, "Promoter holding"),
                "debt_to_equity": _extract_ratio(html, "Debt to equity"),
                "current_ratio": _extract_ratio(html, "Current ratio"),
                "div_yield_pct": _extract_ratio(html, "Dividend Yield"),
            }
            body_text = json.dumps(payload, ensure_ascii=True)
            now = datetime.now(timezone.utc)
            status_code = response.status if response else 200

            if payload["pe_ratio"] is None and payload["market_cap_cr"] is None:
                return RawArticle(
                    url=url,
                    source=self.name,
                    source_type=self.source_type,
                    headline=f"{ticker} fundamentals snapshot",
                    body_text=None,
                    author=None,
                    published_at=now,
                    data_as_of=now,
                    ticker=ticker,
                    http_status=status_code,
                    error_reason="parse_error:missing_key_metrics",
                    raw_html_location=raw_html_location,
                    status="error",
                )

            return RawArticle(
                url=url,
                source=self.name,
                source_type=self.source_type,
                headline=f"{ticker} fundamentals snapshot",
                body_text=body_text,
                author=None,
                published_at=now,
                data_as_of=now,
                ticker=ticker,
                http_status=status_code,
                raw_html_location=raw_html_location,
                status="raw",
            )
        except Exception as exc:
            return RawArticle(
                url=url,
                source=self.name,
                source_type=self.source_type,
                headline=None,
                body_text=None,
                author=None,
                published_at=None,
                data_as_of=None,
                ticker=ticker,
                http_status=None,
                error_reason=f"parse_error:{type(exc).__name__}:{exc}",
                status="error",
            )
