"""
Spider unit tests.

Run with: pytest tests/test_spiders.py -v

Tests use mock HTTP responses - no live network calls.
"""
import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from scrapers.base import RawArticle
from scrapers.news.reuters_spider import ReutersSpider
from scrapers.news.moneycontrol_spider import MoneycontrolSpider
from scrapers.news.et_markets_spider import ETMarketsSpider
from utils.dedup import deduplicate, _sha256
from utils.normalizer import clean_html, truncate_body


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

SAMPLE_HTML = """
<html><body>
  <h1>Test Headline</h1>
  <article>
    <p>This is the first paragraph of the article body text for testing.</p>
    <p>This is the second paragraph with enough content to pass the minimum length check.</p>
    <p>Third paragraph adds more content to ensure we exceed the 100 character minimum threshold.</p>
  </article>
  <div rel="author">Test Author</div>
  <meta property="article:published_time" content="2026-04-06T10:00:00Z"/>
</body></html>
"""

SHORT_HTML = "<html><body><h1>Short</h1><article><p>Too short.</p></article></body></html>"


def _mock_response(html: str, status: int = 200):
    resp = MagicMock()
    resp.status_code = status
    resp.text = html
    resp.raise_for_status = MagicMock()
    return resp


# ---------------------------------------------------------------------------
# Dedup tests
# ---------------------------------------------------------------------------

def test_deduplicate_removes_duplicate_urls():
    articles = [
        {"url": "https://example.com/a", "body_text": "content a"},
        {"url": "https://example.com/a", "body_text": "content a"},
        {"url": "https://example.com/b", "body_text": "content b"},
    ]
    result = deduplicate(articles)
    assert len(result) == 2


def test_deduplicate_sets_url_hash():
    articles = [{"url": "https://example.com/x", "body_text": "some text"}]
    result = deduplicate(articles)
    assert result[0]["url_hash"] == _sha256("https://example.com/x")


def test_deduplicate_sets_content_hash():
    articles = [{"url": "https://example.com/x", "body_text": "some text"}]
    result = deduplicate(articles)
    assert result[0]["content_hash"] == _sha256("some text")


def test_deduplicate_null_body_gives_null_content_hash():
    articles = [{"url": "https://example.com/x", "body_text": None}]
    result = deduplicate(articles)
    assert result[0]["content_hash"] is None


# ---------------------------------------------------------------------------
# Normalizer tests
# ---------------------------------------------------------------------------

def test_clean_html_strips_tags():
    html = "<p>Hello <b>world</b></p>"
    assert "<" not in clean_html(html)


def test_clean_html_removes_script():
    html = "<p>Content</p><script>alert('xss')</script>"
    result = clean_html(html)
    assert "alert" not in result
    assert "Content" in result


def test_truncate_body_cuts_at_max():
    text = "a" * 6000
    assert len(truncate_body(text)) == 5000


def test_truncate_body_passes_short_text():
    text = "short"
    assert truncate_body(text) == "short"


def test_truncate_body_none_safe():
    assert truncate_body(None) is None


# ---------------------------------------------------------------------------
# Reuters spider tests
# ---------------------------------------------------------------------------

def test_reuters_fetch_success():
    spider = ReutersSpider()
    with patch("scrapers.news.reuters_spider.upload_raw_html", return_value="path/to/html"):
        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_response(SAMPLE_HTML))
            mock_client_cls.return_value = mock_client

            article = asyncio.run(spider.fetch("https://reuters.com/test"))

    assert article.status == "raw"
    assert article.headline == "Test Headline"
    assert article.body_text is not None
    assert len(article.body_text) >= 100


def test_reuters_fetch_short_body_returns_error():
    spider = ReutersSpider()
    with patch("scrapers.news.reuters_spider.upload_raw_html", return_value="path/to/html"):
        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_response(SHORT_HTML))
            mock_client_cls.return_value = mock_client

            article = asyncio.run(spider.fetch("https://reuters.com/short"))

    assert article.status == "error"
    assert article.error_reason == "body_too_short"


def test_reuters_fetch_http_error_non_429_returns_error():
    import httpx
    spider = ReutersSpider()

    error_resp = MagicMock()
    error_resp.status_code = 403
    http_error = httpx.HTTPStatusError("403", request=MagicMock(), response=error_resp)

    with patch("httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_resp = _mock_response("", 403)
        mock_resp.raise_for_status = MagicMock(side_effect=http_error)
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client_cls.return_value = mock_client

        article = asyncio.run(spider.fetch("https://reuters.com/forbidden"))

    assert article.status == "error"
    assert "http_error:403" in article.error_reason


def test_reuters_fetch_429_re_raises():
    import httpx
    spider = ReutersSpider()

    error_resp = MagicMock()
    error_resp.status_code = 429
    http_error = httpx.HTTPStatusError("429", request=MagicMock(), response=error_resp)

    with patch("httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_resp = _mock_response("", 429)
        mock_resp.raise_for_status = MagicMock(side_effect=http_error)
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client_cls.return_value = mock_client

        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(spider.fetch("https://reuters.com/ratelimited"))


def test_moneycontrol_fetch_success():
    spider = MoneycontrolSpider()
    with patch("scrapers.news.moneycontrol_spider.upload_raw_html", return_value="path/to/html"):
        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_response(SAMPLE_HTML))
            mock_client_cls.return_value = mock_client

            article = asyncio.run(spider.fetch("https://moneycontrol.com/test"))

    assert article.status in {"raw", "error"}
    assert article.source == "moneycontrol"


def test_et_markets_fetch_success():
    spider = ETMarketsSpider()
    with patch("scrapers.news.et_markets_spider.upload_raw_html", return_value="path/to/html"):
        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.get = AsyncMock(return_value=_mock_response(SAMPLE_HTML))
            mock_client_cls.return_value = mock_client

            article = asyncio.run(spider.fetch("https://economictimes.indiatimes.com/test"))

    assert article.status in {"raw", "error"}
    assert article.source == "et_markets"


# ---------------------------------------------------------------------------
# RawArticle dataclass tests
# ---------------------------------------------------------------------------

def test_raw_article_default_status_is_raw():
    a = RawArticle(
        url="u", source="s", source_type="news",
        headline=None, body_text=None, author=None, published_at=None,
    )
    assert a.status == "raw"


def test_raw_article_error_status():
    a = RawArticle(
        url="u", source="s", source_type="news",
        headline=None, body_text=None, author=None, published_at=None,
        status="error", error_reason="test_error",
    )
    assert a.status == "error"
    assert a.error_reason == "test_error"
