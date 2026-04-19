from __future__ import annotations

from datetime import datetime, timedelta, timezone

from db.client import supabase_client
from schemas.scraper_output import ArticleRow, ScraperOutput


def _to_articles(rows: list[dict]) -> list[ArticleRow]:
    return [ArticleRow.model_validate(row) for row in rows]


def get_scraper_output(ticker: str, days_back: int = 7) -> ScraperOutput:
    ticker = ticker.upper().strip()
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=days_back)).isoformat()
    client = supabase_client()

    fundamentals_rows = (
        client.table("raw_articles")
        .select("*")
        .eq("ticker", ticker)
        .eq("source_type", "fundamentals")
        .eq("status", "raw")
        .order("scraped_at", desc=True)
        .limit(1)
        .execute()
        .data
        or []
    )
    news_rows = (
        client.table("raw_articles")
        .select("*")
        .or_(f"ticker.eq.{ticker},ticker.is.null")
        .eq("source_type", "news")
        .eq("status", "raw")
        .gte("scraped_at", cutoff_iso)
        .order("published_at", desc=True)
        .execute()
        .data
        or []
    )
    filing_rows = (
        client.table("raw_articles")
        .select("*")
        .eq("ticker", ticker)
        .eq("source_type", "filing")
        .eq("status", "raw")
        .order("data_as_of", desc=True)
        .execute()
        .data
        or []
    )
    social_rows = (
        client.table("raw_articles")
        .select("*")
        .eq("source_type", "social")
        .eq("status", "raw")
        .gte("scraped_at", cutoff_iso)
        .order("published_at", desc=True)
        .execute()
        .data
        or []
    )

    return ScraperOutput(
        ticker=ticker,
        fetched_at=datetime.now(timezone.utc),
        fundamentals=_to_articles(fundamentals_rows),
        news=_to_articles(news_rows),
        filings=_to_articles(filing_rows),
        social=_to_articles(social_rows),
    )
