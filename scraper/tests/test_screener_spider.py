import json
import asyncio
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from scrapers.fundamentals.screener_spider import ScreenerSpider


class _FakePlaywrightContext:
    def __init__(self, html: str):
        self.html = html
        self._browser = AsyncMock()
        self._page = AsyncMock()
        self._response = MagicMock()
        self._response.status = 200

        self._page.goto = AsyncMock(return_value=self._response)
        self._page.content = AsyncMock(return_value=html)
        self._browser.new_page = AsyncMock(return_value=self._page)
        self._browser.close = AsyncMock(return_value=None)

        self.chromium = AsyncMock()
        self.chromium.launch = AsyncMock(return_value=self._browser)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


def test_screener_fetch_extracts_key_metrics():
    html = Path("tests/fixtures/screener_cdsl.html").read_text(encoding="utf-8")
    spider = ScreenerSpider(["CDSL"])
    fake_ctx = _FakePlaywrightContext(html)
    fake_module = types.SimpleNamespace(async_playwright=lambda: fake_ctx)

    with patch.dict("sys.modules", {"playwright.async_api": fake_module}):
        with patch("scrapers.fundamentals.screener_spider.upload_raw_html", return_value="raw/path"):
            article = asyncio.run(spider.fetch("https://www.screener.in/company/CDSL/"))

    payload = json.loads(article.body_text or "{}")
    assert article.status == "raw"
    assert payload["pe_ratio"] is not None
    assert payload["market_cap_cr"] is not None
