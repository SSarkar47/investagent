import os
import asyncio
import hashlib
from datetime import datetime, timezone

import praw

from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import truncate_body
from utils.storage import upload_raw_html

SUBREDDITS = [
    "IndiaInvestments",
    "stocks",
    "investing",
    "IndianStockMarket",
]

POST_LIMIT = 25  # posts per subreddit per run


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _make_reddit_client() -> praw.Reddit:
    return praw.Reddit(
        client_id=os.environ["REDDIT_CLIENT_ID"],
        client_secret=os.environ["REDDIT_CLIENT_SECRET"],
        user_agent=os.environ["REDDIT_USER_AGENT"],
        ratelimit_seconds=300,
    )


class RedditSpider(BaseSpider):
    name = "reddit"
    source_type = "social"
    parser_version = "reddit_spider:v1.0"
    domain_concurrency = 2  # PRAW handles its own rate limiting; keep low

    async def get_article_links(self) -> list[str]:
        """
        Returns canonical Reddit post URLs (reddit.com/r/.../comments/...).
        These are used as the identity URL for dedup.
        """
        reddit = await asyncio.to_thread(_make_reddit_client)
        links = []

        def _collect():
            for sub_name in SUBREDDITS:
                try:
                    sub = reddit.subreddit(sub_name)
                    for post in sub.hot(limit=POST_LIMIT):
                        links.append(f"https://www.reddit.com{post.permalink}")
                except Exception:
                    continue

        await asyncio.to_thread(_collect)
        return links

    async def fetch(self, url: str) -> RawArticle:
        """
        Fetches post text + top-level comments via PRAW (API, not web scraping).
        Body text = post selftext + concatenated top comments.
        """
        try:
            reddit = await asyncio.to_thread(_make_reddit_client)

            def _fetch_post():
                submission = reddit.submission(url=url)
                submission.comments.replace_more(limit=0)
                title = submission.title
                selftext = submission.selftext or ""
                top_comments = " | ".join(
                    c.body for c in submission.comments.list()[:10]
                    if hasattr(c, "body") and len(c.body) > 20
                )
                created_utc = datetime.fromtimestamp(submission.created_utc, tz=timezone.utc)
                author = str(submission.author) if submission.author else None
                return title, selftext, top_comments, created_utc, author

            title, selftext, top_comments, created_utc, author = await asyncio.to_thread(_fetch_post)

            combined = f"{selftext}\n\nComments:\n{top_comments}".strip()
            body_text = truncate_body(combined or None)

            url_hash = _sha256(url)
            # Reddit is API-sourced; store the assembled text as the 'raw HTML' for audit
            raw_html_location = upload_raw_html(url_hash, self.name, combined)

            if not body_text or len(body_text) < 50:
                return RawArticle(
                    url=url, source=self.name, source_type=self.source_type,
                    headline=title, body_text=None, author=author,
                    published_at=None, data_as_of=None, ticker=None, http_status=200,
                    error_reason="body_too_short",
                    raw_html_location=raw_html_location,
                    status="error",
                )

            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=title, body_text=body_text, author=author,
                published_at=created_utc, data_as_of=created_utc, ticker=None, http_status=200,
                raw_html_location=raw_html_location,
                status="raw",
            )

        except Exception as e:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None, published_at=None, data_as_of=None, ticker=None,
                http_status=None,
                error_reason=f"reddit_error:{type(e).__name__}:{e}",
                status="error",
            )
