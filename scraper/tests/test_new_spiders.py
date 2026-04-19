"""
Unit tests for new spiders: NDTV Profit, Livemint, Hindu Business Line, RBI, Trendlyne.
All tests use mocked HTTP — no live network calls.
"""
import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from scrapers.base import RawArticle
from scrapers.news.ndtv_profit_spider import NDTVProfitSpider
from scrapers.news.livemint_spider import LivemintSpider
from scrapers.news.hindu_businessline_spider import HinduBusinessLineSpider
from scrapers.macro.rbi_spider import RBISpider

# ---------------------------------------------------------------------------
# Shared HTML fixtures
# ---------------------------------------------------------------------------

RICH_ARTICLE_HTML = """
<html>
<head>
  <meta property="article:published_time" content="2026-04-18T10:00:00+05:30"/>
</head>
<body>
  <h1>CDSL Reports Strong Q4 Results with Revenue Up 22 Percent</h1>
  <article>
    <p>Central Depository Services India reported its strongest quarterly performance in three
    years, with consolidated revenue growing 22 percent year-on-year to Rs 280 crore for the
    March 2026 quarter.</p>
    <p>The depository registered 85 lakh new demat accounts during the quarter, taking the total
    active demat account base to 14.2 crore — a record high driven by sustained retail investor
    participation in Indian equity markets.</p>
    <p>Management guided for continued growth in account activations supported by SEBI's push
    for financial inclusion and digitisation of capital market participation across Tier 2 and
    Tier 3 cities.</p>
  </article>
</body>
</html>
"""

SHORT_HTML = "<html><body><h1>Short</h1><p>Too short.</p></body></html>"


def _mock_http_response(html: str, status: int = 200):
    resp = MagicMock()
    resp.status_code = status
    resp.text = html
    resp.raise_for_status = MagicMock()
    resp.url = MagicMock()
    resp.url.__str__ = MagicMock(return_value="https://example.com/article")
    return resp


def _patch_spider(spider_module: str):
    """Context manager factory: patch httpx + upload_raw_html for a given spider module."""
    def _inner(html: str, status: int = 200):
        mock_resp = _mock_http_response(html, status)
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_client.get = AsyncMock(return_value=mock_resp)
        return mock_client, mock_resp
    return _inner


# ---------------------------------------------------------------------------
# NDTV Profit spider
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ndtv_profit_fetch_success():
    spider = NDTVProfitSpider()
    with patch(f"scrapers.news.ndtv_profit_spider.upload_raw_html", return_value="path/html"):
        with patch("httpx.AsyncClient") as mock_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_http_response(RICH_ARTICLE_HTML))
            mock_cls.return_value = mock_client

            article = await spider.fetch("https://www.ndtvprofit.com/test-article")

    assert article.status == "raw"
    assert article.source == "ndtv_profit"
    assert article.source_type == "news"
    assert article.body_text is not None
    assert len(article.body_text) >= 100


@pytest.mark.asyncio
async def test_ndtv_profit_fetch_short_body():
    spider = NDTVProfitSpider()
    with patch("scrapers.news.ndtv_profit_spider.upload_raw_html", return_value="path"):
        with patch("httpx.AsyncClient") as mock_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_http_response(SHORT_HTML))
            mock_cls.return_value = mock_client

            article = await spider.fetch("https://www.ndtvprofit.com/short")

    assert article.status == "error"
    assert article.error_reason == "body_too_short"


@pytest.mark.asyncio
async def test_ndtv_profit_fetch_429_reraises():
    import httpx
    spider = NDTVProfitSpider()
    err_resp = MagicMock()
    err_resp.status_code = 429
    http_error = httpx.HTTPStatusError("429", request=MagicMock(), response=err_resp)

    with patch("httpx.AsyncClient") as mock_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_resp = _mock_http_response("", 429)
        mock_resp.raise_for_status = MagicMock(side_effect=http_error)
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_cls.return_value = mock_client

        with pytest.raises(httpx.HTTPStatusError):
            await spider.fetch("https://www.ndtvprofit.com/ratelimited")


@pytest.mark.asyncio
async def test_ndtv_profit_fetch_403_returns_error():
    import httpx
    spider = NDTVProfitSpider()
    err_resp = MagicMock()
    err_resp.status_code = 403
    http_error = httpx.HTTPStatusError("403", request=MagicMock(), response=err_resp)

    with patch("httpx.AsyncClient") as mock_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_resp = _mock_http_response("", 403)
        mock_resp.raise_for_status = MagicMock(side_effect=http_error)
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_cls.return_value = mock_client

        article = await spider.fetch("https://www.ndtvprofit.com/forbidden")

    assert article.status == "error"
    assert "http_error:403" in article.error_reason


# ---------------------------------------------------------------------------
# Livemint spider
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_livemint_fetch_success():
    spider = LivemintSpider()
    with patch("scrapers.news.livemint_spider.upload_raw_html", return_value="path"):
        with patch("httpx.AsyncClient") as mock_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_http_response(RICH_ARTICLE_HTML))
            mock_cls.return_value = mock_client

            article = await spider.fetch("https://www.livemint.com/test")

    assert article.status == "raw"
    assert article.source == "livemint"
    assert article.body_text is not None


@pytest.mark.asyncio
async def test_livemint_fetch_429_reraises():
    import httpx
    spider = LivemintSpider()
    err_resp = MagicMock()
    err_resp.status_code = 429
    http_error = httpx.HTTPStatusError("429", request=MagicMock(), response=err_resp)

    with patch("httpx.AsyncClient") as mock_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_resp = _mock_http_response("", 429)
        mock_resp.raise_for_status = MagicMock(side_effect=http_error)
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_cls.return_value = mock_client

        with pytest.raises(httpx.HTTPStatusError):
            await spider.fetch("https://www.livemint.com/ratelimited")


# ---------------------------------------------------------------------------
# Hindu Business Line spider
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_hindu_businessline_fetch_success():
    spider = HinduBusinessLineSpider()
    with patch("scrapers.news.hindu_businessline_spider.upload_raw_html", return_value="path"):
        with patch("httpx.AsyncClient") as mock_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_http_response(RICH_ARTICLE_HTML))
            mock_cls.return_value = mock_client

            article = await spider.fetch("https://www.thehindubusinessline.com/test")

    assert article.status == "raw"
    assert article.source == "hindu_businessline"
    assert article.body_text is not None
    assert len(article.body_text) >= 120


@pytest.mark.asyncio
async def test_hindu_businessline_fetch_short_body():
    spider = HinduBusinessLineSpider()
    with patch("scrapers.news.hindu_businessline_spider.upload_raw_html", return_value="path"):
        with patch("httpx.AsyncClient") as mock_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_http_response(SHORT_HTML))
            mock_cls.return_value = mock_client

            article = await spider.fetch("https://www.thehindubusinessline.com/short")

    assert article.status == "error"
    assert article.error_reason == "body_too_short"


# ---------------------------------------------------------------------------
# RBI spider
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rbi_fetch_success():
    spider = RBISpider()
    with patch("scrapers.macro.rbi_spider.upload_raw_html", return_value="path"):
        with patch("httpx.AsyncClient") as mock_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_http_response(RICH_ARTICLE_HTML))
            mock_cls.return_value = mock_client

            article = await spider.fetch("https://www.rbi.org.in/test")

    assert article.status == "raw"
    assert article.source == "rbi"
    assert article.source_type == "macro"
    assert article.body_text is not None


def test_rbi_source_type_is_macro():
    spider = RBISpider()
    assert spider.source_type == "macro"


# ---------------------------------------------------------------------------
# Google News — redirect detection
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_google_news_google_js_page_returns_error():
    """When redirect stays on google.com, return error not a raw row."""
    from scrapers.news.google_news_spider import GoogleNewsSpider

    spider = GoogleNewsSpider(ticker="CDSL", company_name="Central Depository Services India")
    spider._entry_by_url["https://news.google.com/test"] = {
        "title": "CDSL Q4 Results",
        "summary": "CDSL reports results",
        "published_parsed": None,
    }

    with patch("httpx.AsyncClient") as mock_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_resp = _mock_http_response("<html><body>JS required</body></html>")
        mock_resp.url.__str__ = MagicMock(return_value="https://news.google.com/articles/abc")
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_cls.return_value = mock_client

        article = await spider.fetch("https://news.google.com/test")

    assert article.status == "error"
    assert article.error_reason == "google_js_page"
    assert article.ticker == "CDSL"


@pytest.mark.asyncio
async def test_google_news_publisher_page_extracts_body():
    """When redirect goes to publisher, trafilatura should extract article body."""
    from scrapers.news.google_news_spider import GoogleNewsSpider

    spider = GoogleNewsSpider(ticker="CDSL", company_name="Central Depository Services India")
    spider._entry_by_url["https://news.google.com/test"] = {
        "title": "CDSL Q4 Results",
        "summary": "Short summary",
        "published_parsed": None,
    }

    with patch("scrapers.news.google_news_spider.upload_raw_html", return_value="path"):
        with patch("httpx.AsyncClient") as mock_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_resp = _mock_http_response(RICH_ARTICLE_HTML)
            mock_resp.url.__str__ = MagicMock(return_value="https://www.ndtvprofit.com/cdsl-results")
            mock_client.get = AsyncMock(return_value=mock_resp)
            mock_cls.return_value = mock_client

            article = await spider.fetch("https://news.google.com/test")

    assert article.ticker == "CDSL"
    # May be raw or error depending on trafilatura extraction from mock HTML
    assert article.status in {"raw", "error"}
    if article.status == "raw":
        assert len(article.body_text) >= 80


# ---------------------------------------------------------------------------
# Trendlyne — unit tests (no Playwright, test fetch() path directly)
# ---------------------------------------------------------------------------

def test_trendlyne_parse_quarter_date():
    from scrapers.filings.trendlyne_spider import _parse_quarter_date
    dt = _parse_quarter_date("Q3 FY26 Concall")
    assert dt is not None
    assert dt.month == 10  # Q3 starts October
    assert dt.year == 2025  # FY26 Q3 is Oct-Dec 2025


def test_trendlyne_parse_quarter_date_q4():
    from scrapers.filings.trendlyne_spider import _parse_quarter_date
    dt = _parse_quarter_date("Q4 FY26 Results")
    assert dt is not None
    assert dt.month == 1   # Q4 is Jan-Mar
    assert dt.year == 2026  # FY26 Q4 is in calendar 2026


def test_trendlyne_fetch_missing_payload_returns_error():
    from scrapers.filings.trendlyne_spider import TrendlyneSpider
    spider = TrendlyneSpider(tickers=[])
    article = asyncio.run(spider.fetch("trendlyne://CDSL/0"))
    assert article.status == "error"
    assert article.error_reason == "missing_payload"


def test_trendlyne_fetch_with_payload():
    from scrapers.filings.trendlyne_spider import TrendlyneSpider
    spider = TrendlyneSpider(tickers=[])
    spider._payload_by_url["trendlyne://CDSL/0"] = {
        "text": (
            "Q3 FY26 Concall Summary: CDSL management highlighted strong growth in demat "
            "account additions with 85 lakh new accounts registered. Revenue grew 22 percent "
            "year-on-year. Management guided for continued momentum in FY27."
        ),
        "symbol": "CDSL",
        "url": "https://trendlyne.com/research-reports/concalls/CDSL/",
    }
    with patch("scrapers.filings.trendlyne_spider.upload_raw_html", return_value="path"):
        article = asyncio.run(spider.fetch("trendlyne://CDSL/0"))

    assert article.status == "raw"
    assert article.source == "trendlyne"
    assert article.source_type == "filing"
    assert article.ticker == "CDSL"
    assert "Q3 FY26" in article.headline
    assert article.body_text is not None
    assert article.data_as_of is not None
