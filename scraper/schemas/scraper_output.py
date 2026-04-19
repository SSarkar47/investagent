from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ArticleRow(BaseModel):
    url: str
    ticker: str | None = None
    source: str
    source_type: str
    headline: str | None = None
    body_text: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    data_as_of: datetime | None = None
    scraped_at: datetime
    confidence: str = Field(default="medium")


class ScraperOutput(BaseModel):
    ticker: str
    fetched_at: datetime
    fundamentals: list[ArticleRow]
    news: list[ArticleRow]
    filings: list[ArticleRow]
    social: list[ArticleRow]
