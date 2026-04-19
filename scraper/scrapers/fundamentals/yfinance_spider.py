from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import date, datetime, timezone
from urllib.parse import urlparse

from scrapers.base import BaseSpider, RawArticle
from utils.storage import upload_raw_html


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_float(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class YFinanceSpider(BaseSpider):
    name = "yfinance"
    source_type = "fundamentals"
    parser_version = "yfinance_spider:v1.0"
    domain_concurrency = 5

    def __init__(self, tickers: list[str]):
        self.tickers = tickers

    async def get_article_links(self) -> list[str]:
        today = date.today().isoformat()
        return [f"yfinance://{ticker}/{today}" for ticker in self.tickers]

    async def fetch(self, url: str) -> RawArticle:
        ticker = urlparse(url).netloc or url.split("://", 1)[-1].split("/", 1)[0]
        ticker = ticker.upper().strip()
        ticker_symbol = ticker.split(".", 1)[0]
        try:
            payload = await asyncio.to_thread(self._build_payload, ticker)
            payload_text = json.dumps(payload, ensure_ascii=True)
            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, payload_text)
            data_as_of_raw = payload.get("data_as_of")
            data_as_of = datetime.fromisoformat(data_as_of_raw) if isinstance(data_as_of_raw, str) else None
            return RawArticle(
                url=url,
                source=self.name,
                source_type=self.source_type,
                headline=f"{ticker_symbol} fundamentals snapshot",
                body_text=payload_text,
                author=None,
                published_at=data_as_of,
                data_as_of=data_as_of,
                ticker=ticker_symbol,
                http_status=200,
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
                ticker=ticker_symbol,
                http_status=None,
                error_reason=f"yfinance_error:{type(exc).__name__}:{exc}",
                status="error",
            )

    def _build_payload(self, ticker: str) -> dict:
        import yfinance as yf

        yf_ticker = yf.Ticker(ticker)
        info = yf_ticker.info or {}
        history = yf_ticker.history(period="1y", interval="1d")

        data_as_of = None
        price = None
        low_52w = None
        high_52w = None
        if history is not None and not history.empty:
            index_value = history.index[-1]
            if hasattr(index_value, "to_pydatetime"):
                data_as_of = index_value.to_pydatetime()
            else:
                data_as_of = datetime.now(timezone.utc)
            last_row = history.iloc[-1]
            price = _safe_float(last_row.get("Close"))
            low_52w = _safe_float(history["Low"].min()) if "Low" in history else None
            high_52w = _safe_float(history["High"].max()) if "High" in history else None
        if data_as_of is None:
            data_as_of = datetime.now(timezone.utc)
        if data_as_of.tzinfo is None:
            data_as_of = data_as_of.replace(tzinfo=timezone.utc)

        payload = {
            "ticker": ticker,
            "name": info.get("longName") or info.get("shortName"),
            "sector": info.get("sector"),
            "market_cap": _safe_float(info.get("marketCap")),
            "pe_ratio": _safe_float(info.get("trailingPE")),
            "pb_ratio": _safe_float(info.get("priceToBook")),
            "revenue_ttm": _safe_float(info.get("totalRevenue")),
            "net_income_ttm": _safe_float(info.get("netIncomeToCommon")),
            "roe": _safe_float(info.get("returnOnEquity")),
            "debt_to_equity": _safe_float(info.get("debtToEquity")),
            "dividend_yield": _safe_float(info.get("dividendYield")),
            "52w_high": high_52w if high_52w is not None else _safe_float(info.get("fiftyTwoWeekHigh")),
            "52w_low": low_52w if low_52w is not None else _safe_float(info.get("fiftyTwoWeekLow")),
            "price": price if price is not None else _safe_float(info.get("currentPrice")),
            "currency": info.get("currency"),
            "exchange": info.get("exchange"),
            "data_as_of": data_as_of.isoformat(),
        }
        return payload
