import asyncio
import uuid
from datetime import datetime, timezone

from httpx import HTTPStatusError
from prefect import flow, task, get_run_logger

from config.watchlist import load_watchlist
from scrapers.base import RawArticle
from scrapers.fundamentals.screener_spider import ScreenerSpider
from scrapers.fundamentals.yfinance_spider import YFinanceSpider
from scrapers.filings.bse_announcements_spider import BSEAnnouncementsSpider
from scrapers.filings.nse_announcements_spider import NSEAnnouncementsSpider
from scrapers.news.reuters_spider import ReutersSpider
from scrapers.news.moneycontrol_spider import MoneycontrolSpider
from scrapers.news.et_markets_spider import ETMarketsSpider
from scrapers.news.business_standard_spider import BusinessStandardSpider
from scrapers.news.google_news_spider import GoogleNewsSpider
from scrapers.news.ndtv_profit_spider import NDTVProfitSpider
from scrapers.news.livemint_spider import LivemintSpider
from scrapers.news.hindu_businessline_spider import HinduBusinessLineSpider
from scrapers.macro.rbi_spider import RBISpider
from scrapers.filings.trendlyne_spider import TrendlyneSpider
from scrapers.filings.sec_edgar_spider import SecEdgarSpider
from scrapers.social.reddit_spider import RedditSpider
from utils.rate_limiter import throttled_fetch
from utils.dedup import deduplicate
from utils.ticker_tagger import tag_ticker
from db.client import supabase_client

OPTIONAL_SOURCES = {"sec_edgar", "reddit", "screener", "trendlyne"}


def get_spider_registry(include_optional: bool = False) -> dict[str, object]:
    watchlist = load_watchlist()
    symbols = [entry.symbol for entry in watchlist]
    yf_tickers = [f"{symbol}.NS" for symbol in symbols]

    registry: dict[str, object] = {
        "yfinance": YFinanceSpider(yf_tickers),
        "yahoo_finance": ReutersSpider(),
        "moneycontrol": MoneycontrolSpider(),
        "et_markets": ETMarketsSpider(),
        "business_standard": BusinessStandardSpider(),
        "ndtv_profit": NDTVProfitSpider(),
        "livemint": LivemintSpider(),
        "hindu_businessline": HinduBusinessLineSpider(),
        "rbi": RBISpider(),
        "nse_announcements": NSEAnnouncementsSpider(watchlist),
        "bse_announcements": BSEAnnouncementsSpider(watchlist),
    }
    for entry in watchlist:
        registry[f"google_news_{entry.symbol.lower()}"] = GoogleNewsSpider(
            ticker=entry.symbol,
            company_name=entry.company_name,
        )

    if include_optional:
        registry["sec_edgar"] = SecEdgarSpider()
        registry["reddit"] = RedditSpider()
        registry["screener"] = ScreenerSpider(symbols)
        registry["trendlyne"] = TrendlyneSpider(watchlist)
    return registry


def _get_default_sources(include_optional: bool = False) -> list[str]:
    registry = get_spider_registry(include_optional=include_optional)
    if include_optional:
        return list(registry.keys())
    return [name for name in registry.keys() if name not in OPTIONAL_SOURCES]


@task(retries=3, retry_delay_seconds=[2, 4, 8])
async def scrape_source(spider_name: str, run_id: uuid.UUID) -> list[dict]:
    logger = get_run_logger()
    spider = get_spider_registry(include_optional=True)[spider_name]
    links = await spider.get_article_links()
    logger.info(f"{spider_name}: found {len(links)} links")

    results = await asyncio.gather(
        *[throttled_fetch(spider, url) for url in links[:50]],
        return_exceptions=True,
    )

    # return_exceptions=True means re-raised 429s from fetch() land here as exception
    # objects, not task failures. Detect and re-raise so Prefect task retry fires.
    for r in results:
        if isinstance(r, HTTPStatusError) and r.response.status_code == 429:
            raise r

    now = datetime.now(timezone.utc).isoformat()
    articles = []
    for r in results:
        if isinstance(r, RawArticle):
            d = r.__dict__.copy()
            d["ingestion_run_id"] = str(run_id)
            d["parser_version"] = spider.parser_version
            d["scraped_at"] = now  # explicit - DEFAULT only fires on INSERT, needed for updates
            articles.append(d)
        else:
            logger.warning(f"{spider_name}: unhandled exception - {r}")

    logger.info(f"{spider_name}: {len(articles)} articles collected")
    return articles


@task
def deduplicate_task(articles: list[dict]) -> list[dict]:
    return deduplicate(articles)


@task
def store_bronze(articles: list[dict]):
    """
    Two write paths:
    - SUCCESS (status='raw'): full upsert, updates all content fields on conflict.
    - ERROR (status='error'): insert minimal record + patch diagnostics only,
      never nulls body_text/headline on an existing valid row.
    """
    if not articles:
        return
    client = supabase_client()
    watchlist = load_watchlist()

    for article in articles:
        if article.get("source_type") == "news" and not article.get("ticker"):
            ticker = tag_ticker(
                article.get("headline"),
                (article.get("body_text") or "")[:200],
                watchlist,
            )
            article["ticker"] = ticker
        if not article.get("data_as_of") and article.get("published_at"):
            article["data_as_of"] = article.get("published_at")

    success_rows = [a for a in articles if a.get("status") == "raw"]
    error_rows   = [a for a in articles if a.get("status") == "error"]

    if success_rows:
        client.table("raw_articles").upsert(
            success_rows,
            on_conflict="url_hash",
            ignore_duplicates=False,
        ).execute()

    for row in error_rows:
        # Step 1: insert minimal record if URL is new; DO NOTHING if it already exists
        client.table("raw_articles").upsert(
            [{
                "url":              row["url"],
                "url_hash":         row["url_hash"],
                "source":           row["source"],
                "source_type":      row["source_type"],
                "ticker":           row.get("ticker"),
                "data_as_of":       row.get("data_as_of"),
                "ingestion_run_id": row["ingestion_run_id"],
                "parser_version":   row["parser_version"],
                "status":           "error",
                "error_reason":     row.get("error_reason"),
                "http_status":      row.get("http_status"),
                "scraped_at":       row.get("scraped_at"),
            }],
            on_conflict="url_hash",
            ignore_duplicates=True,
        ).execute()
        # Step 2: always patch diagnostics - works for both new and existing rows
        client.table("raw_articles").update({
            "status":           "error",
            "error_reason":     row.get("error_reason"),
            "http_status":      row.get("http_status"),
            "scraped_at":       row.get("scraped_at"),
            "ingestion_run_id": row["ingestion_run_id"],
            "ticker":           row.get("ticker"),
            "data_as_of":       row.get("data_as_of"),
        }).eq("url_hash", row["url_hash"]).execute()


@flow(name="scraping_pipeline", log_prints=True)
async def scraping_pipeline(include_optional: bool = False):
    run_id = uuid.uuid4()
    sources = _get_default_sources(include_optional=include_optional)

    # .submit() runs all scrape tasks concurrently (Prefect 2.x pattern)
    scrape_futures = [scrape_source.submit(source, run_id) for source in sources]

    for future in scrape_futures:
        raw = future.result()
        clean = deduplicate_task(raw)
        store_bronze(clean)


@flow(name="retry_errors", log_prints=True)
def retry_errors():
    """
    Daily flow: re-queues rows with status='error' that are older than 1 day
    by resetting them to status='raw' for Silver to pick up.
    """
    logger = get_run_logger()
    client = supabase_client()
    result = (
        client.table("raw_articles")
        .update({"status": "raw", "error_reason": None})
        .eq("status", "error")
        .lt("scraped_at", "now() - interval '1 day'")
        .execute()
    )
    logger.info(f"retry_errors: re-queued {len(result.data)} rows")
