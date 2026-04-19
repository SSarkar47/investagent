# Data Scraping Layer -Implementation Plan (v2)

> **Revision note (v4):** Addresses all Critical and High flags from the v3 re-audit.
> Key fixes: 429 exceptions now detected after asyncio.gather and re-raised at task level so
> Prefect retries actually fire; store_bronze split into success and error write paths to prevent
> null/error payloads overwriting valid historical content; scraped_at explicitly set on every
> record so conflict updates reflect true freshness; retry_delay_seconds changed to [2, 4, 8]
> for true exponential backoff matching docs; non-ASCII characters replaced with ASCII equivalents.

---

## Objective

Build a robust, scheduled scraping pipeline that collects raw text data from diverse sources
(news, expert opinion, regulatory filings, social signals) and stores it in a structured Bronze
layer for downstream NLP processing.

---

## Architecture Overview

```
Sources -> Async Spiders (httpx / Playwright)
               |
               v
          Normalizer + Deduplicator
               |
               v
          Bronze Storage (Supabase Postgres + Object Storage)
               ^
               |
     Scheduler (Prefect 2.x - scheduling only)
```

**Runtime decision:** Pure async `httpx` / `Playwright` for all ingestion.
Scrapy is **removed** from the stack -it duplicates retry, throttling, and middleware logic
already handled here, and its sync/async boundary creates ambiguity with Prefect tasks.

---

## 1. Source Taxonomy

| Priority | Source Type           | Examples                                        | Signal Value | Allowed Method        |
|----------|-----------------------|-------------------------------------------------|--------------|-----------------------|
| P0       | Financial News        | Reuters, Moneycontrol, ET Markets               | High         | RSS feed / Public API |
| P0       | Regulatory Filings    | SEC EDGAR, SEBI disclosures                     | High         | Official API (free)   |
| P1       | Earnings Transcripts  | Screener.in, NSE filings                        | High         | Public web / API      |
| P1       | Industry Reports      | WHO, IBEF, Statista summaries                   | High         | Public web            |
| P2       | Social / Forums       | Reddit (r/IndiaInvestments, r/stocks)           | Medium       | Official API (PRAW)   |
| P2       | Patent Filings        | Google Patents, Indian Patent Office            | Medium       | Public web            |
| P3       | Job Postings          | Naukri public listings                          | Low          | Public web            |

**Removed from P0:** Bloomberg (strict ToS, no public scraping), Twitter/X (API prohibitively priced),
LinkedIn (anti-scraping ToS). These require a paid data partnership if needed later.

> See `config/source_policy.md` for per-source: allowed method, ToS status, rate limits, attribution requirements.

---

## 2. Tech Stack

| Component        | Tool                              | Rationale                                      |
|------------------|-----------------------------------|------------------------------------------------|
| Static scraping  | `httpx` (async)                   | Lightweight, async-native, connection pooling  |
| JS-rendered pages| `Playwright` (async)              | Handles SPAs; used only where RSS/API unavailable |
| Scheduling       | `Prefect 2.x`                     | Python-native orchestration, scheduling only   |
| Storage          | `Supabase` (Postgres + S3-compat) | Structured metadata + raw blob                 |
| Deduplication    | Dual SHA-256 hash                 | `url_hash` (identity) + `content_hash` (change detection) |
| Rate limiting    | `asyncio.Semaphore` per domain    | Hard concurrency cap before I/O                |
| Proxy rotation   | `Scraper API` / `Bright Data`     | Optional; only for high-frequency targets      |
| Feed parsing     | `feedparser` via `asyncio.to_thread` | Prevents blocking the event loop             |

**Pinned versions (update `requirements.txt` to match):**

```
httpx==0.27.0
playwright==1.44.0
prefect==2.19.3
feedparser==6.0.11
beautifulsoup4==4.12.3
supabase==2.4.6
praw==7.7.1
python-dotenv==1.0.1
```

---

## 3. Data Model (Bronze Layer)

```sql
-- Enum types for constrained fields
CREATE TYPE source_type_enum AS ENUM ('news', 'filing', 'social', 'report', 'patent', 'jobs');
CREATE TYPE status_enum      AS ENUM ('raw', 'processed', 'error', 'duplicate');

CREATE TABLE raw_articles (
    -- Identity
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    url                 TEXT NOT NULL,
    url_hash            CHAR(64) UNIQUE NOT NULL,       -- SHA-256(url) -identity dedup
    content_hash        CHAR(64),                       -- SHA-256(body_text) -change detection

    -- Source metadata
    source              TEXT NOT NULL,                  -- e.g. "reuters", "sec_edgar"
    source_type         source_type_enum NOT NULL,
    headline            TEXT,
    body_text           TEXT,
    author              TEXT,
    published_at        TIMESTAMPTZ,
    sector_tags         TEXT[],
    country             TEXT DEFAULT 'IN',
    language            TEXT DEFAULT 'en',

    -- Ingestion provenance
    scraped_at          TIMESTAMPTZ DEFAULT now(),
    ingestion_run_id    UUID NOT NULL,                  -- links to pipeline run
    parser_version      TEXT NOT NULL,                  -- e.g. "reuters_spider:v1.2"
    http_status         SMALLINT,                       -- HTTP response code
    raw_html_location   TEXT,                           -- S3/object-store path for full raw HTML

    -- Status + diagnostics
    status              status_enum DEFAULT 'raw',
    error_reason        TEXT                            -- populated when status = 'error'
);

-- Indexes for downstream query patterns
CREATE INDEX idx_raw_articles_status       ON raw_articles (status);
CREATE INDEX idx_raw_articles_source       ON raw_articles (source);
CREATE INDEX idx_raw_articles_published_at ON raw_articles (published_at DESC);
CREATE INDEX idx_raw_articles_run_id       ON raw_articles (ingestion_run_id);
```

---

## 4. Scraper Design

### 4.1 Base Spider Interface

```python
# scrapers/base.py
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

@dataclass
class RawArticle:
    url: str
    source: str
    source_type: str          # must match source_type_enum values
    headline: str | None
    body_text: str | None
    author: str | None
    published_at: datetime | None
    sector_tags: list[str] = field(default_factory=list)
    http_status: int | None = None
    error_reason: str | None = None
    status: str = "raw"       # 'raw' | 'error' -set explicitly on every return path

class BaseSpider(ABC):
    name: str
    source_type: str
    parser_version: str       # e.g. "reuters_spider:v1.0" -bump on selector changes
    domain_concurrency: int = 5   # max simultaneous requests to this domain

    @abstractmethod
    async def get_article_links(self) -> list[str]:
        ...

    @abstractmethod
    async def fetch(self, url: str) -> RawArticle:
        ...
```

### 4.2 Spider Implementations (Phase 1)

```
scrapers/
+-- base.py
+-- news/
|   +-- reuters_spider.py       # RSS feed -> article body
|   +-- moneycontrol_spider.py  # Sector pages -> articles
|   +-- et_markets_spider.py    # Economic Times Markets
+-- filings/
|   +-- sec_edgar_spider.py     # Full-text search API (free)
+-- social/
    +-- reddit_spider.py        # Reddit API (PRAW)
```

### 4.3 Reuters Spider (Example -null-safe)

```python
# scrapers/news/reuters_spider.py
import asyncio
import httpx
import feedparser
from bs4 import BeautifulSoup
from scrapers.base import BaseSpider, RawArticle

RSS_FEEDS = [
    "https://feeds.reuters.com/reuters/businessNews",
    "https://feeds.reuters.com/reuters/technologyNews",
]

# SEC and Reuters both expect an identifiable User-Agent with contact info.
USER_AGENT = "AnimalSpiritBot/1.0 (research; contact: your@email.com)"

class ReutersSpider(BaseSpider):
    name = "reuters"
    source_type = "news"
    parser_version = "reuters_spider:v1.0"
    domain_concurrency = 5

    async def get_article_links(self) -> list[str]:
        links = []
        for feed_url in RSS_FEEDS:
            # feedparser is synchronous -offload to thread to avoid blocking event loop
            feed = await asyncio.to_thread(feedparser.parse, feed_url)
            links.extend([entry.link for entry in feed.entries if hasattr(entry, "link")])
        return links

    async def fetch(self, url: str) -> RawArticle:
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
                resp = await client.get(url, headers={"User-Agent": USER_AGENT})
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")

            # Null-safe extraction with fallback chain
            h1 = soup.select_one("h1")
            headline = h1.get_text(strip=True) if h1 else None

            paragraphs = soup.select("article p")
            body_text = " ".join(p.get_text() for p in paragraphs).strip() or None

            author_tag = soup.select_one("[rel='author']")
            author = author_tag.get_text(strip=True) if author_tag else None

            # Discard articles with no meaningful body
            if not body_text or len(body_text) < 100:
                return RawArticle(
                    url=url, source="reuters", source_type="news",
                    headline=headline, body_text=None, author=None,
                    published_at=None, http_status=resp.status_code,
                    error_reason="body_too_short",
                    status="error",
                )

            return RawArticle(
                url=url, source="reuters", source_type="news",
                headline=headline, body_text=body_text, author=author,
                published_at=None,   # TODO: parse from <meta property="article:published_time">
                http_status=resp.status_code,
                status="raw",
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                # Re-raise so Prefect task retry (retries=3, backoff 60s) handles it.
                # Do NOT catch 429 silently -it must bubble up to trigger the retry decorator.
                raise
            return RawArticle(
                url=url, source="reuters", source_type="news",
                headline=None, body_text=None, author=None, published_at=None,
                http_status=e.response.status_code,
                error_reason=f"http_error:{e.response.status_code}",
                status="error",
            )
        except Exception as e:
            return RawArticle(
                url=url, source="reuters", source_type="news",
                headline=None, body_text=None, author=None, published_at=None,
                http_status=None,
                error_reason=f"parse_error:{type(e).__name__}:{e}",
                status="error",
            )
```

### 4.4 SEC EDGAR Spider

```python
# scrapers/filings/sec_edgar_spider.py
# Uses SEC EDGAR full-text search -no auth required.
# SEC fair-access policy requires a descriptive User-Agent with contact info.

EDGAR_SEARCH = (
    "https://efts.sec.gov/LATEST/search-index"
    "?q={query}&dateRange=custom&startdt={start}&enddt={end}&forms=10-K,10-Q,8-K"
)
USER_AGENT = "AnimalSpiritBot/1.0 (research; contact: your@email.com)"

QUERIES = ["artificial intelligence", "climate risk", "supply chain", "semiconductor"]
```

---

## 5. Concurrency & Rate Limiting

All spiders use a **per-domain semaphore** to enforce concurrency caps, decoupled from I/O:

```python
# utils/rate_limiter.py
import asyncio
from urllib.parse import urlparse

_semaphores: dict[str, asyncio.Semaphore] = {}

def _get_semaphore(domain: str, concurrency: int) -> asyncio.Semaphore:
    """
    Return the semaphore for this domain, creating it with the spider's
    domain_concurrency cap if it doesn't exist yet.
    NOTE: concurrency cap is set on first access per domain -spiders
    for the same domain must agree on the value (use sources.yaml to
    centralise this if two spiders share a domain).
    """
    if domain not in _semaphores:
        _semaphores[domain] = asyncio.Semaphore(concurrency)
    return _semaphores[domain]

async def throttled_fetch(spider, url: str):
    """Wrap spider.fetch with a per-domain semaphore sized to spider.domain_concurrency."""
    domain = urlparse(url).netloc
    sem = _get_semaphore(domain, spider.domain_concurrency)
    async with sem:
        return await spider.fetch(url)
```

Batch fetches use the throttled wrapper, not bare `asyncio.gather`:

```python
# Capped, domain-throttled batch -replaces raw asyncio.gather(...)
articles = await asyncio.gather(
    *[throttled_fetch(spider, url) for url in links[:50]],
    return_exceptions=True,
)
# Filter out any unhandled exceptions surfaced by return_exceptions=True
articles = [a for a in articles if isinstance(a, RawArticle)]
```

---

## 6. Pipeline Orchestration (Prefect 2.x)

**Prefect 2.x patterns used:** `@flow`, `@task`, `serve()` for deployment scheduling.
The `CronSchedule` import and syntax changed in Prefect 2 -the schedule is attached at
deployment time, not on the `@flow` decorator.

```python
# pipeline/flows.py
import asyncio
import uuid
from datetime import datetime, timezone
from prefect import flow, task, get_run_logger

from scrapers.news.reuters_spider import ReutersSpider
from scrapers.filings.sec_edgar_spider import SecEdgarSpider
from scrapers.social.reddit_spider import RedditSpider
from utils.rate_limiter import throttled_fetch
from utils.dedup import deduplicate
from db.client import supabase_client
from scrapers.base import RawArticle

SPIDER_REGISTRY = {
    "reuters":   ReutersSpider,
    "sec_edgar": SecEdgarSpider,
    "reddit":    RedditSpider,
}

def get_spider(name: str) -> "BaseSpider":
    """Resolve spider by name. Raises KeyError for unknown spiders."""
    cls = SPIDER_REGISTRY[name]
    return cls()

@task(retries=3, retry_delay_seconds=[2, 4, 8])   # true exponential: 2s -> 4s -> 8s
async def scrape_source(spider_name: str, run_id: uuid.UUID) -> list[dict]:
    logger = get_run_logger()
    spider = get_spider(spider_name)
    links = await spider.get_article_links()
    logger.info(f"{spider_name}: found {len(links)} links")

    results = await asyncio.gather(
        *[throttled_fetch(spider, url) for url in links[:50]],
        return_exceptions=True,
    )

    # IMPORTANT: return_exceptions=True means re-raised 429s from fetch() land here
    # as exception objects, not as task failures. We must detect and re-raise them so
    # the Prefect task retry decorator actually triggers.
    from httpx import HTTPStatusError
    for r in results:
        if isinstance(r, HTTPStatusError) and r.response.status_code == 429:
            raise r  # propagates out of the task -> Prefect retries with backoff

    now = datetime.now(timezone.utc).isoformat()
    articles = []
    for r in results:
        if isinstance(r, RawArticle):
            d = r.__dict__.copy()
            d["ingestion_run_id"] = str(run_id)
            d["parser_version"] = spider.parser_version
            d["scraped_at"] = now   # explicit -DEFAULT only fires on INSERT; needed for updates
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
    Two write paths to prevent error/null payloads overwriting valid historical content:

    SUCCESS rows (status='raw'):
      Full upsert -updates all content fields on conflict. content_hash reflects
      current body so Silver can detect changes. status resets to 'raw' to re-queue
      changed content for NLP.

    ERROR rows (status='error'):
      Insert-or-patch strategy -only diagnostic fields (status, error_reason,
      http_status, scraped_at) are written on conflict. body_text and headline are
      never nulled by a transient network/parse failure.
    """
    if not articles:
        return
    client = supabase_client()

    success_rows = [a for a in articles if a.get("status") == "raw"]
    error_rows   = [a for a in articles if a.get("status") == "error"]

    # --- Success path: full upsert ---
    if success_rows:
        client.table("raw_articles").upsert(
            success_rows,
            on_conflict="url_hash",
            ignore_duplicates=False,
        ).execute()

    # --- Error path: insert new, patch diagnostics on conflict ---
    for row in error_rows:
        # Step 1: insert a minimal record if the URL is brand-new (DO NOTHING if exists)
        client.table("raw_articles").upsert(
            [{
                "url":             row["url"],
                "url_hash":        row["url_hash"],
                "source":          row["source"],
                "source_type":     row["source_type"],
                "ingestion_run_id": row["ingestion_run_id"],
                "parser_version":  row["parser_version"],
                "status":          "error",
                "error_reason":    row.get("error_reason"),
                "http_status":     row.get("http_status"),
                "scraped_at":      row.get("scraped_at"),
            }],
            on_conflict="url_hash",
            ignore_duplicates=True,   # DO NOTHING if URL exists -preserve content fields
        ).execute()
        # Step 2: always patch diagnostic columns regardless of whether row is new or old
        client.table("raw_articles").update({
            "status":          "error",
            "error_reason":    row.get("error_reason"),
            "http_status":     row.get("http_status"),
            "scraped_at":      row.get("scraped_at"),
            "ingestion_run_id": row["ingestion_run_id"],
        }).eq("url_hash", row["url_hash"]).execute()

@flow(name="scraping_pipeline", log_prints=True)
async def scraping_pipeline():
    run_id = uuid.uuid4()
    sources = ["reuters", "sec_edgar", "reddit"]

    # Submit all scrape tasks concurrently -.submit() is the Prefect 2.x pattern
    # for parallel task execution. result() blocks until each completes.
    scrape_futures = [scrape_source.submit(source, run_id) for source in sources]

    for future in scrape_futures:
        raw = future.result()           # blocks here; raises on task failure
        clean = deduplicate_task(raw)
        store_bronze(clean)
```

**Deployment (schedule defined here, not on `@flow`):**

```python
# pipeline/deploy.py
from pipeline.flows import scraping_pipeline

if __name__ == "__main__":
    scraping_pipeline.serve(
        name="scraping-pipeline-6h",
        cron="0 */6 * * *",   # Every 6 hours
    )
```

---

## 7. Deduplication

Two hashes with distinct roles:

```python
# utils/dedup.py
import hashlib

def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def deduplicate(articles: list[dict]) -> list[dict]:
    """
    url_hash     -SHA-256(url): identity; prevents re-inserting same URL.
    content_hash -SHA-256(body_text): change detection; allows detecting
                   updated content on re-scrape without re-inserting.
    """
    seen_urls: set[str] = set()
    unique = []
    for a in articles:
        url_hash = _sha256(a["url"])
        if url_hash in seen_urls:
            continue
        seen_urls.add(url_hash)
        a["url_hash"] = url_hash
        a["content_hash"] = _sha256(a["body_text"]) if a.get("body_text") else None
        unique.append(a)
    return unique
```

**DB behavior on re-scrape:**
- Same URL, same content -> `url_hash` conflict, DO UPDATE fires but values are identical -effectively a no-op for Silver.
- Same URL, changed content -> DO UPDATE persists new `content_hash`, `body_text`; `status` resets to `'raw'`, re-queuing the row for Silver NLP processing.
- New URL -> clean INSERT, `status='raw'`.
- Error on any URL -> diagnostic-only patch; `body_text` and `headline` are never nulled.

**`scraped_at` note:** `DEFAULT now()` only fires on INSERT. For conflict updates, `scraped_at`
must be set explicitly in the payload -this is done in `scrape_source` before the rows are
passed to `store_bronze`.

> `content_hash` change detection only works because success rows use DO UPDATE (not DO NOTHING).
> Error rows intentionally use DO NOTHING on the content columns to protect valid historical data.

---

## 8. Storage & Raw HTML Archival

```python
# db/client.py
from supabase import create_client
import os

def supabase_client():
    return create_client(
        os.environ["SUPABASE_URL"],
        os.environ["SUPABASE_WRITER_KEY"],    # scoped writer role only -NOT the service key
    )
```

Full raw HTML is stored in object storage (Supabase Storage bucket `raw-html`), not in Postgres,
to avoid column bloat. The `raw_html_location` field holds the path:

```
raw-html/{source}/{YYYY}/{MM}/{DD}/{url_hash}.html
```

The upload happens inside the spider's `fetch()` immediately after a successful HTTP response,
before parsing. This preserves the raw HTML even if the parser fails:

```python
# utils/storage.py
import os
from datetime import datetime
from supabase import create_client

def upload_raw_html(url_hash: str, source: str, html: str) -> str:
    """
    Upload raw HTML to object storage. Returns the storage path written to
    raw_html_location in the Bronze row.
    """
    client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_WRITER_KEY"])
    now = datetime.utcnow()
    path = f"{source}/{now:%Y}/{now:%m}/{now:%d}/{url_hash}.html"
    client.storage.from_("raw-html").upload(
        path=path,
        file=html.encode("utf-8"),
        file_options={"content-type": "text/html; charset=utf-8"},
        upsert=True,   # overwrite on re-scrape
    )
    return path
```

Call site inside `fetch()` (add after `resp = await client.get(...)`):

```python
raw_html_location = upload_raw_html(
    url_hash=_sha256(url),
    source=self.name,
    html=resp.text,
)
# Pass raw_html_location into the returned RawArticle
```

---

## 9. Error Handling

| Error              | Strategy                                                                 |
|--------------------|--------------------------------------------------------------------------|
| HTTP 429           | Re-raised from fetch() -> Prefect task retry with delays [2s, 4s, 8s], max 3 retries |
| HTTP 403           | Store `status='error'`, `error_reason='http_403'`; skip on next run     |
| Parse failure      | Store `status='error'`, `error_reason` captures exception type + message |
| Timeout            | `httpx` timeout = 15s, Playwright = 30s; logged as `error_reason='timeout'` |
| Body too short     | Discard if `len(body_text) < 100`; logged as `error_reason='body_too_short'` |
| Malformed UTF-8    | `httpx` decodes with `errors='replace'`; logged via `error_reason`       |
| Redirect loops     | `httpx` `follow_redirects=True`, max_redirects=5 (default)               |
| Unhandled exception| `return_exceptions=True` in `asyncio.gather` surfaces as warning log     |

**Dead-letter strategy:** All records with `status='error'` remain in `raw_articles` with
`error_reason` populated. A separate Prefect flow `retry_errors` runs daily and retries
rows where `status='error'` and `scraped_at < now() - interval '1 day'`.

---

## 10. Compliance & Source Policy

Create `config/source_policy.md` documenting per-source:

| Source        | Allowed Method   | ToS / Robots.txt | Rate Limit      | Attribution Required |
|---------------|------------------|------------------|-----------------|----------------------|
| Reuters       | RSS feed         | Permitted (RSS)  | None specified  | "Source: Reuters"    |
| Moneycontrol  | Public web       | Check robots.txt | 2s/req          | "Source: Moneycontrol" |
| ET Markets    | Public web       | Check robots.txt | 2s/req          | "Source: ET Markets" |
| SEC EDGAR     | Official API     | Unrestricted     | 10 req/s max    | Attribution not req. |
| Reddit        | Official API     | API only         | 60 req/min      | Per API terms        |
| Bloomberg     | **NOT scraped**  | Prohibits scraping| -              | Requires license     |
| Twitter/X     | **NOT scraped**  | API required (paid)| -             | Requires license     |
| LinkedIn      | **NOT scraped**  | Prohibits scraping| -              | Requires license     |

**General rules:**
- Always check `robots.txt` before adding a new source.
- Default crawl delay: **2 seconds** between requests per domain.
- Respect `Retry-After` headers on 429 responses.
- Do not scrape paywalled content -use RSS or official APIs only.
- User-Agent must be identifiable: `AnimalSpiritBot/1.0 (research; contact: your@email.com)`
- SEC EDGAR specifically requires a descriptive User-Agent under its fair-access policy.

---

## 11. Folder Structure

```
scraper/
+-- scrapers/
|   +-- base.py
|   +-- news/
|   |   +-- reuters_spider.py
|   |   +-- moneycontrol_spider.py
|   |   +-- et_markets_spider.py
|   +-- filings/
|   |   +-- sec_edgar_spider.py
|   +-- social/
|       +-- reddit_spider.py
+-- pipeline/
|   +-- flows.py
|   +-- deploy.py
+-- db/
|   +-- client.py
+-- utils/
|   +-- dedup.py
|   +-- normalizer.py       # Cleans HTML, strips boilerplate
|   +-- rate_limiter.py
|   +-- storage.py          # Raw HTML upload
+-- config/
|   +-- sources.yaml        # All source configs in one place
|   +-- source_policy.md    # Per-source ToS, rate limits, attribution
+-- tests/
|   +-- test_spiders.py
+-- requirements.txt
+-- .env.example
```

---

## 12. Security Hardening

- **DB roles:** Create a `scraper_writer` Postgres role with `INSERT` + `UPDATE` only on `raw_articles`.
  The env var is `SUPABASE_WRITER_KEY` -this is a scoped JWT for that role, **not** the Supabase
  service key. Never use the service key in application code; it has superuser-equivalent privileges.
- **Secret management:** All credentials in environment variables only. Never commit `.env`.
  Use a secret scanner (e.g. `git-secrets` or GitHub secret scanning) in CI.
- **Key rotation:** Rotate `SUPABASE_WRITER_KEY` and all API keys quarterly. Document rotation
  procedure in runbook. The service key (admin use only) should be stored separately in a vault,
  not in `.env` or application config.
- **Object storage:** `raw-html` bucket must be private. No public read access.

---

## 13. Build Sequence

| Week | Task                                                                    | Deliverable                               |
|------|-------------------------------------------------------------------------|-------------------------------------------|
| 1    | **`source_policy.md` for all P0/P1 sources** (gate -no spider ships without it) | Compliance baseline locked          |
| 1    | Pin dependencies, setup Supabase schema (v3)                            | `raw_articles` table with all fields live |
| 1    | Reuters + Moneycontrol spiders (RSS-based, null-safe)                   | 2 spiders producing clean records         |
| 2    | SEC EDGAR spider (free API)                                             | Filing bodies in Bronze                   |
| 2    | Reddit spider via PRAW                                                  | Social signal baseline                    |
| 3    | Prefect 2.x scheduling + dual-hash dedup + raw HTML archival            | Automated 6-hour pipeline                 |
| 3    | Error handling, dead-letter retry flow, alerting                        | Production-grade pipeline                 |
| 4    | Add 2-3 more sources (ET, Seeking Alpha, patents)                       | Expanded coverage                         |

---

## 14. Environment Variables

```bash
SUPABASE_URL=https://xxx.supabase.co
SUPABASE_WRITER_KEY=eyJ...           # Scoped writer role JWT -NOT the Supabase service key
REDDIT_CLIENT_ID=xxx
REDDIT_CLIENT_SECRET=xxx
REDDIT_USER_AGENT=AnimalSpiritBot/1.0 (research; contact: your@email.com)
PROXY_API_KEY=xxx                    # Optional
```

---

## Key Risks (Residual)

| Risk                             | Mitigation                                                              |
|----------------------------------|-------------------------------------------------------------------------|
| Source blocks bot                | Playwright fallback + per-domain semaphore + identifiable User-Agent    |
| Schema changes break parser      | `parser_version` field + null-safe extraction + `error_reason` logging  |
| Storage costs with large text    | First 5000 chars in Postgres; full HTML in object storage via `raw_html_location` |
| Duplicate content across sources | `url_hash` (identity) + `content_hash` (change detection)              |
| Compliance breach                | `source_policy.md` gating; blocked sources list enforced               |
| Concurrency overload             | Per-domain `asyncio.Semaphore` with configurable cap                    |

---

*Next Layer: NLP Pipeline -FinBERT sentiment scoring + entity extraction on `raw_articles` where `status = 'raw'`*
