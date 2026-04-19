import json
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from config.watchlist import WatchlistEntry
from scrapers.filings.nse_announcements_spider import NSEAnnouncementsSpider


def test_nse_fetch_from_payload_map():
    spider = NSEAnnouncementsSpider(
        [WatchlistEntry(symbol="CDSL", bse_code="543232", company_name="CDSL", aliases=["CDSL"])]
    )
    payload = json.loads(Path("tests/fixtures/nse_announcements_cdsl.json").read_text(encoding="utf-8"))
    spider._payload_by_url["nse-ann://CDSL/0"] = {"item": payload["data"][0], "symbol": "CDSL"}

    with patch("scrapers.filings.nse_announcements_spider.upload_raw_html", return_value="raw/path"):
        article = asyncio.run(spider.fetch("nse-ann://CDSL/0"))

    assert article.status == "raw"
    assert article.source_type == "filing"
    assert article.ticker == "CDSL"
    assert article.data_as_of is not None


def test_nse_get_article_links_empty_data_returns_empty():
    spider = NSEAnnouncementsSpider(
        [WatchlistEntry(symbol="CDSL", bse_code="543232", company_name="CDSL", aliases=["CDSL"])]
    )

    fake_home = MagicMock()
    fake_home.raise_for_status = MagicMock()
    fake_data = MagicMock()
    fake_data.raise_for_status = MagicMock()
    fake_data.json = MagicMock(return_value={"data": []})

    with patch("httpx.AsyncClient") as client_cls:
        client = AsyncMock()
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)
        client.get = AsyncMock(side_effect=[fake_home, fake_data])
        client_cls.return_value = client
        links = asyncio.run(spider.get_article_links())

    assert links == []
