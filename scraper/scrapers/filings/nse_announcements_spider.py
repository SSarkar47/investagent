from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timezone

import httpx

from config.watchlist import WatchlistEntry
from scrapers.base import BaseSpider, RawArticle
from utils.storage import upload_raw_html

NSE_HOME_URL = "https://www.nseindia.com"
NSE_STATUS_URL = "https://www.nseindia.com/api/marketStatus"
# More stable endpoint than corp-info for automated access
NSE_API_URL = "https://www.nseindia.com/api/corporate-announcements"

# Full browser header set required — NSE blocks requests missing any of these
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": "https://www.nseindia.com/",
    "x-requested-with": "XMLHttpRequest",
    "Connection": "keep-alive",
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    formats = [
        "%d-%b-%Y %H:%M:%S",
        "%d-%b-%Y",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%d",
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(raw, fmt)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


class NSEAnnouncementsSpider(BaseSpider):
    name = "nse_announcements"
    source_type = "filing"
    parser_version = "nse_announcements_spider:v1.1"  # v1.1 - new endpoint, hardened headers
    domain_concurrency = 2

    def __init__(self, tickers: list[WatchlistEntry]):
        self.tickers = tickers
        self._payload_by_url: dict[str, dict] = {}

    async def _warm_session(self, client: httpx.AsyncClient) -> None:
        await client.get(NSE_HOME_URL, headers=_HEADERS)
        await asyncio.sleep(1.0)
        await client.get(NSE_STATUS_URL, headers=_HEADERS)
        await asyncio.sleep(0.5)

    async def get_article_links(self) -> list[str]:
        links: list[str] = []
        self._payload_by_url.clear()

        async with httpx.AsyncClient(
            timeout=25,
            follow_redirects=True,
            headers=_HEADERS,
        ) as client:
            try:
                await self._warm_session(client)
            except Exception:
                return links

            for entry in self.tickers:
                try:
                    await asyncio.sleep(1.5)  # avoid rate limiting between tickers
                    response = await client.get(
                        NSE_API_URL,
                        params={"index": "equities", "symbol": entry.symbol},
                    )
                    # Re-warm on auth failures
                    if response.status_code in {401, 403}:
                        await self._warm_session(client)
                        await asyncio.sleep(2.0)
                        response = await client.get(
                            NSE_API_URL,
                            params={"index": "equities", "symbol": entry.symbol},
                        )
                    response.raise_for_status()
                    payload = response.json()
                    # Response is a list directly (not wrapped in "data" key)
                    items = payload if isinstance(payload, list) else payload.get("data") or []
                    for idx, item in enumerate(items[:20]):  # cap at 20 per ticker
                        link = f"nse-ann://{entry.symbol}/{idx}"
                        self._payload_by_url[link] = {"item": item, "symbol": entry.symbol}
                        links.append(link)
                except Exception:
                    continue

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

        item = payload["item"]
        ticker = payload["symbol"]
        headline = item.get("subject") or item.get("desc") or item.get("anType")
        body_text = item.get("desc") or item.get("attchmntText") or item.get("subject")
        parsed_date = _parse_datetime(item.get("an_dt") or item.get("exchdisstime"))

        raw_blob = json.dumps(item, ensure_ascii=True)
        url_hash = _sha256(url)
        raw_html_location = upload_raw_html(url_hash, self.name, raw_blob)

        if not headline and not body_text:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=parsed_date, data_as_of=parsed_date,
                ticker=ticker, http_status=200,
                error_reason="empty_announcement",
                raw_html_location=raw_html_location,
                status="error",
            )

        return RawArticle(
            url=url, source=self.name, source_type=self.source_type,
            headline=headline, body_text=body_text, author=None,
            published_at=parsed_date, data_as_of=parsed_date,
            ticker=ticker, http_status=200,
            raw_html_location=raw_html_location,
            status="raw",
        )
