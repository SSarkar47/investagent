import asyncio
from unittest.mock import patch

from scrapers.social.reddit_spider import RedditSpider


class _FakeComment:
    def __init__(self, body: str):
        self.body = body


class _FakeComments:
    def replace_more(self, limit=0):
        return None

    def list(self):
        return [
            _FakeComment("This is a sufficiently long reddit comment for the parser."),
            _FakeComment("Another detailed comment body for extraction."),
        ]


class _FakeSubmission:
    title = "CDSL outlook discussion"
    selftext = "Strong quarterly growth observed."
    created_utc = 1713436800
    author = "user1"
    comments = _FakeComments()


class _FakeReddit:
    def submission(self, url: str):
        return _FakeSubmission()


def test_reddit_fetch_success():
    spider = RedditSpider()
    with patch("scrapers.social.reddit_spider._make_reddit_client", return_value=_FakeReddit()):
        with patch("scrapers.social.reddit_spider.upload_raw_html", return_value="raw/path"):
            article = asyncio.run(spider.fetch("https://www.reddit.com/r/test/comments/abc123"))

    assert article.status == "raw"
    assert article.source_type == "social"
    assert article.headline == "CDSL outlook discussion"
