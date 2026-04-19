from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import httpx

from scrapers.base import BaseSpider, RawArticle

# NSE FII/DII daily trading activity — public API, no auth required
FII_DII_URL = "https://www.nseindia.com/api/fiidiiTradeReact"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
    "X-Requested-With": "XMLHttpRequest",
}

# NSE requires a session cookie from the main page before API calls work
NSE_MAIN = "https://www.nseindia.com/"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fmt_crore(value: float) -> str:
    if abs(value) >= 1000:
        return f"₹{value / 1000:.2f}K Cr"
    return f"₹{value:.2f} Cr"


class NSEFIISpider(BaseSpider):
    name = "nse_fii_dii"
    source_type = "macro"
    parser_version = "nse_fii_spider:v1.0"
    domain_concurrency = 1

    async def get_article_links(self) -> list[str]:
        # We synthesize one URL per day (last 7 days) as pseudo-IDs
        today = datetime.now(timezone.utc).date()
        urls = []
        for days_back in range(7):
            d = today - timedelta(days=days_back)
            urls.append(f"nse-fii://{d.isoformat()}")
        return urls

    async def fetch(self, url: str) -> RawArticle:
        date_str = url.replace("nse-fii://", "")
        try:
            target_date = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            target_date = datetime.now(timezone.utc)

        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                # Warm session first
                await client.get(NSE_MAIN, headers=HEADERS)
                resp = await client.get(FII_DII_URL, headers=HEADERS)
            resp.raise_for_status()

            data = resp.json()
            if not isinstance(data, list) or not data:
                return RawArticle(
                    url=url, source=self.name, source_type=self.source_type,
                    headline=None, body_text=None, author=None,
                    published_at=target_date, data_as_of=target_date, ticker=None,
                    http_status=resp.status_code, error_reason="empty_response",
                    status="error",
                )

            # Find matching date row or use most recent
            target_row = None
            for row in data:
                row_date = row.get("date", "")
                if date_str in row_date:
                    target_row = row
                    break
            if not target_row:
                target_row = data[0]  # Most recent available

            # Parse FII and DII values
            def _val(row: dict, key: str) -> float:
                try:
                    return float(str(row.get(key, "0")).replace(",", ""))
                except (ValueError, TypeError):
                    return 0.0

            fii_buy = _val(target_row, "fiiBuy")
            fii_sell = _val(target_row, "fiiSell")
            fii_net = _val(target_row, "fiiNet")
            dii_buy = _val(target_row, "diiBuy")
            dii_sell = _val(target_row, "diiSell")
            dii_net = _val(target_row, "diiNet")
            row_date = target_row.get("date", date_str)

            fii_dir = "bought" if fii_net >= 0 else "sold"
            dii_dir = "bought" if dii_net >= 0 else "sold"

            headline = (
                f"FII net {fii_dir} {_fmt_crore(abs(fii_net))}; "
                f"DII net {dii_dir} {_fmt_crore(abs(dii_net))} on {row_date}"
            )
            body_text = (
                f"NSE FII/DII Activity — {row_date}\n\n"
                f"FII: Bought {_fmt_crore(fii_buy)}, Sold {_fmt_crore(fii_sell)}, "
                f"Net {_fmt_crore(fii_net)}\n"
                f"DII: Bought {_fmt_crore(dii_buy)}, Sold {_fmt_crore(dii_sell)}, "
                f"Net {_fmt_crore(dii_net)}\n\n"
                f"Combined market participant net: {_fmt_crore(fii_net + dii_net)}"
            )

            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=body_text, author="NSE India",
                published_at=target_date, data_as_of=target_date, ticker=None,
                http_status=resp.status_code, raw_html_location=None,
                status="raw",
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=target_date, data_as_of=target_date, ticker=None,
                http_status=e.response.status_code,
                error_reason=f"http_error:{e.response.status_code}", status="error",
            )
        except Exception as e:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None,
                published_at=target_date, data_as_of=target_date, ticker=None,
                http_status=None,
                error_reason=f"parse_error:{type(e).__name__}:{e}", status="error",
            )
