import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from scrapers.news.business_standard_spider import BusinessStandardSpider


def test_business_standard_fetch_success():
    spider = BusinessStandardSpider()
    html = """
    <html><body>
      <h1>Business Standard Test</h1>
      <div itemprop="articleBody">
        <p>Paragraph one with sufficient detail for parser output.</p>
        <p>Paragraph two with additional market context and details.</p>
      </div>
    </body></html>
    """
    response = MagicMock()
    response.status_code = 200
    response.text = html
    response.raise_for_status = MagicMock()

    with patch("httpx.AsyncClient") as client_cls:
        client = AsyncMock()
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)
        client.get = AsyncMock(return_value=response)
        client_cls.return_value = client
        with patch("scrapers.news.business_standard_spider.upload_raw_html", return_value="raw/path"):
            article = asyncio.run(spider.fetch("https://www.business-standard.com/story"))

    assert article.source == "business_standard"
    assert article.source_type == "news"
