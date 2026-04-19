import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from scrapers.filings.sec_edgar_spider import SecEdgarSpider


def test_sec_edgar_builds_archives_url():
    spider = SecEdgarSpider()

    fake_response = MagicMock()
    fake_response.raise_for_status = MagicMock()
    fake_response.json = MagicMock(
        return_value={
            "hits": {
                "hits": [
                    {
                        "_source": {
                            "accession_no": "0000320193-26-000123",
                            "ciks": ["320193"],
                            "file_name": "a10q.htm",
                        }
                    }
                ]
            }
        }
    )

    with patch("httpx.AsyncClient") as client_cls:
        client = AsyncMock()
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)
        client.get = AsyncMock(return_value=fake_response)
        client_cls.return_value = client
        links = asyncio.run(spider.get_article_links())

    assert links
    assert "Archives/edgar/data/320193/000032019326000123/a10q.htm" in links[0]
