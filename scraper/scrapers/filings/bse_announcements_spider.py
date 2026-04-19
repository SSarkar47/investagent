from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timezone

import httpx

from config.watchlist import WatchlistEntry
from scrapers.base import BaseSpider, RawArticle
from utils.storage import upload_raw_html

BSE_API_URL = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
BSE_HOME_URL = "https://www.bseindia.com/"

# Full browser header set — BSE API blocks stripped requests
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": BSE_HOME_URL,
    "Origin": "https://www.bseindia.com",
    "Connection": "keep-alive",
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    formats = [
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y",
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


class BSEAnnouncementsSpider(BaseSpider):
    name = "bse_announcements"
    source_type = "filing"
    parser_version = "bse_announcements_spider:v1.1"  # v1.1 - hardened headers + inter-request delay
    domain_concurrency = 2

    def __init__(self, tickers: list[WatchlistEntry]):
        self.tickers = tickers
        self._payload_by_url: dict[str, dict] = {}

    async def _warm_session(self, client: httpx.AsyncClient) -> None:
        await client.get(BSE_HOME_URL, headers=_HEADERS)
        await asyncio.sleep(1.0)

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
                    await asyncio.sleep(1.5)  # avoid rate limiting
                    response = await client.get(
                        BSE_API_URL,
                        params={
                            "scrip_cd": entry.bse_code,
                            "Category": "Company Update",
                            "subcategory": "-1",
                        },
                    )
                    if response.status_code in {401, 403}:
                        await self._warm_session(client)
                        await asyncio.sleep(2.0)
                        response = await client.get(
                            BSE_API_URL,
                            params={
                                "scrip_cd": entry.bse_code,
                                "Category": "Company Update",
                                "subcategory": "-1",
                            },
                        )
                    response.raise_for_status()
                    payload = response.json()
                    rows = payload.get("Table") or []
                    for idx, row in enumerate(rows[:20]):  # cap at 20 per ticker
                        link = f"bse-ann://{entry.symbol}/{idx}"
                        self._payload_by_url[link] = {"item": row, "symbol": entry.symbol}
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
        headline = item.get("HEADLINE") or item.get("LONGNAME")
        attachment = item.get("ATTACHMENTNAME")
        body_text = item.get("NEWS_SUB") or item.get("HEADLINE")
        if attachment:
            body_text = f"{body_text or ''} | attachment: {attachment}".strip(" |")
        parsed_date = _parse_datetime(item.get("DT_TM"))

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
