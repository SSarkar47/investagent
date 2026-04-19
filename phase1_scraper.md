# Phase 1: Scraper Layer — Implementation Plan

> **Goal:** A fully working, multi-source scraper whose output is structured, ticker-aware, and ready to feed directly into the agent layer. Every source gets test cases that assert on insight quality, not just parse success.

---

## 1. Current State (Honest Audit)

### What's working

| Spider | Source | Type | Status | Tests |
|--------|--------|------|--------|-------|
| `yahoo_finance` | Yahoo Finance RSS | news | ✅ Working | ✅ 4 tests |
| `moneycontrol` | Moneycontrol RSS | news | ✅ Working | ✅ Partial |
| `et_markets` | ET Markets RSS | news | ✅ Working | ✅ Partial |
| `sec_edgar` | SEC EDGAR full-text API | filing | ⚠️ Broken URL construction | ❌ No tests |
| `reddit` | Reddit PRAW API | social | ✅ Working | ❌ No tests |

Infrastructure that's solid and carries forward:
- `BaseSpider` ABC + `RawArticle` dataclass
- Async per-domain semaphore rate limiting
- Dual SHA-256 dedup (`url_hash` identity + `content_hash` change detection)
- Two-path `store_bronze` (success full upsert / error diagnostic-only patch)
- Raw HTML upload to Supabase Storage before parsing
- `run_local.py` — no-Supabase test runner with CSV/Excel output

### Known bugs to fix before moving forward

**1. SEC EDGAR spider — broken URL construction**

`sec_edgar_spider.py:72` constructs:
```
https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&filenum={doc_id}
```
`doc_id` is `_id` from the EDGAR search response — this is an internal Elasticsearch ID, not a valid `filenum`. The correct approach for the EDGAR full-text search API is to use `_source.file_date`, `_source.entity_name`, and `_source.accession_no` to build:
```
https://www.sec.gov/Archives/edgar/data/{cik}/{accession_no_formatted}/{primary_doc}
```
For Phase 1, since this project targets Indian equities, **SEC EDGAR is low-priority** — replace it with NSE/BSE corporate announcements (see §3.3). SEC EDGAR stays in the registry for global context on MNCs but needs the URL fix before it produces valid rows.

**2. RawArticle has no `ticker` field**

All current spiders scrape generic feeds with no concept of which ticker the content relates to. Every downstream agent call will be `POST /analyze?ticker=CDSL` — the scraper output must carry ticker context. This is a **schema change** to both `RawArticle` and the Bronze table.

**3. Test coverage gaps**

SEC EDGAR and Reddit have zero tests. Moneycontrol and ET Markets tests only cover dedup and normalizer, not the spider `fetch()` logic. All four need the same test depth as the Yahoo Finance spider.

---

## 2. What Needs to Change Before Agents Can Consume This

### 2.1 Add `ticker` to `RawArticle` and the Bronze schema

Agents receive a ticker and need to reason about that company. Every row in `raw_articles` must say which ticker triggered its collection.

```python
# scrapers/base.py — add to RawArticle
ticker: str | None = None   # e.g. "CDSL", "IRCTC", "ANGELONE"
```

```sql
-- db/schema.sql — add column
ALTER TABLE raw_articles ADD COLUMN ticker TEXT;
CREATE INDEX idx_raw_articles_ticker ON raw_articles (ticker);
```

Generic feed articles (e.g. macro news not ticker-specific) carry `ticker = NULL`.

### 2.2 Add `data_as_of` to `RawArticle`

`published_at` is the article's publication timestamp. `scraped_at` is when we fetched it. Agents need `data_as_of` — which date does this content refer to? For news this equals `published_at`. For fundamentals (yfinance) this is the statement date. This is a CLAUDE.md provenance requirement.

```python
# scrapers/base.py — add to RawArticle
data_as_of: datetime | None = None
```

### 2.3 Define the output contract (what agents read)

The agent layer will query `raw_articles` through an MCP data tool (Phase 2). For Phase 1, the `run_local.py` runner acts as the bridge — it dumps rows the Reporter node will consume. Before writing any new spider, lock the contract:

```
Agent input per ticker = {
  ticker:          str               # e.g. "CDSL"
  fundamentals:    list[RawArticle]  # source_type="fundamentals", 1 row per run
  news:            list[RawArticle]  # source_type="news", last 7 days
  filings:         list[RawArticle]  # source_type="filing", last 30 days
  social:          list[RawArticle]  # source_type="social", last 7 days
}
```

Every spider added below must produce rows that fit cleanly into one of those buckets.

---

## 3. New Sources to Add

Priority order based on signal value for Indian equities research.

### 3.1 yfinance — Ticker Fundamentals (P0, add first)

**Why first:** yfinance is the fastest path to structured numeric fundamentals — no scraping, no HTML parsing, no rate-limit negotiation. It gives us the financial ratios and price data the Reporter agent needs immediately. It's also what CLAUDE.md specifies for Phase 1.

**File:** `scrapers/fundamentals/yfinance_spider.py`

**What it returns per ticker:**
```python
# One RawArticle per ticker, source_type="fundamentals"
# body_text = JSON-serialised dict of key ratios
{
  "ticker": "CDSL",
  "name": "Central Depository Services (India) Limited",
  "sector": "Financial Services",
  "market_cap": 28_500_000_000,
  "pe_ratio": 42.1,
  "pb_ratio": 12.3,
  "revenue_ttm": 8_200_000_000,
  "net_income_ttm": 3_400_000_000,
  "roe": 0.28,
  "debt_to_equity": 0.02,
  "dividend_yield": 0.011,
  "52w_high": 1820.0,
  "52w_low": 980.0,
  "price": 1340.0,
  "currency": "INR",
  "exchange": "NSE"
}
```

**Design notes:**
- `source_type = "fundamentals"` (new enum value — add to `source_type_enum` in schema.sql)
- `data_as_of` = statement date from yfinance (not today's date)
- LLM never touches the numbers — the Reporter will narrate ratios it receives as input; all arithmetic is done in Python before the LLM sees the data
- Body text is the JSON dict above, serialised to string; agents parse it as structured input
- One row per ticker per run; dedup by `url_hash` on a synthetic URL like `yfinance://{ticker}/{date}`

**Interface:**
```python
class YFinanceSpider(BaseSpider):
    name = "yfinance"
    source_type = "fundamentals"
    parser_version = "yfinance_spider:v1.0"
    domain_concurrency = 5  # no real HTTP; semaphore still used for consistency

    def __init__(self, tickers: list[str]):
        self.tickers = tickers  # ["CDSL.NS", "IRCTC.NS", "ANGELONE.NS"]

    async def get_article_links(self) -> list[str]:
        # Returns synthetic URLs; one per ticker
        return [f"yfinance://{t}/{date.today()}" for t in self.tickers]

    async def fetch(self, url: str) -> RawArticle:
        # Extract ticker from synthetic URL, call yfinance in thread
        ...
```

**Tests:** Patch `yfinance.Ticker` with a fixture dict. Assert that `body_text` is valid JSON, `ticker` field is set, `source_type == "fundamentals"`, and key ratio fields are present.

---

### 3.2 NSE/BSE Corporate Announcements (P0 — replaces SEC EDGAR for Indian equities)

**Why:** NSE India and BSE India provide free public APIs for corporate announcements, board meeting notices, quarterly results, and AGM notices. This is the Indian equivalent of SEC EDGAR and far more relevant for the target tickers.

**File:** `scrapers/filings/nse_announcements_spider.py`

**NSE API endpoint (public, no auth):**
```
GET https://www.nseindia.com/api/corp-info?symbol={SYMBOL}&subject=announcements
```
Returns JSON with `data[]` array — each item has `subject`, `desc`, `an_dt` (announcement date), `sm_isin`, `smIndustry`.

**Headers required (NSE blocks bots without a session cookie):**
NSE uses a cookie-gated API. The standard workaround:
1. First GET `https://www.nseindia.com` to obtain session cookies
2. Then hit the API endpoint with those cookies in the same `httpx` session

```python
async def _get_nse_session(client: httpx.AsyncClient) -> None:
    """Warm up NSE session cookies before hitting the API."""
    await client.get(
        "https://www.nseindia.com",
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
    )
```

**BSE API endpoint (public, no auth, simpler):**
```
GET https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w
    ?scrip_cd={BSE_CODE}&Category=Company%20Update&subcategory=-1
```
Returns JSON with `Table[]` array — each item has `HEADLINE`, `LONGNAME`, `DT_TM`, `ATTACHMENTNAME`.

**File:** `scrapers/filings/bse_announcements_spider.py`

**What it returns per announcement:**
- `source_type = "filing"`
- `headline` = announcement subject
- `body_text` = description / attachment text (truncated to 5000 chars)
- `ticker` = the NSE/BSE symbol queried
- `data_as_of` = announcement date (`an_dt` / `DT_TM`)
- `published_at` = same as `data_as_of`

**Watchlist-driven:** Both spiders take `tickers: list[str]` in their constructor, query per ticker, and tag each row with `ticker`.

**Tests:**
- Mock the session warm-up GET and the API GET; assert rows come back with `source_type="filing"`, `ticker` set, `data_as_of` parsed as datetime
- Assert 429 re-raises
- Assert that an empty `data[]` response returns an empty list without error

---

### 3.3 Business Standard India — News RSS (P1)

**Why:** Business Standard provides the most thorough coverage of Indian macro, RBI policy, and sector-level analysis. Better signal-to-noise than ET Markets for Indian institutional readers.

**File:** `scrapers/news/business_standard_spider.py`

**RSS feeds:**
```python
RSS_FEEDS = [
    "https://www.business-standard.com/rss/markets-106.rss",
    "https://www.business-standard.com/rss/economy-policy-102.rss",
    "https://www.business-standard.com/rss/finance-103.rss",
    "https://www.business-standard.com/rss/companies-101.rss",
]
```

**Design:** Same pattern as existing news spiders (RSS → feedparser → httpx fetch → BeautifulSoup). Body selector for BS: `div.p-content` or `div[itemprop="articleBody"]`.

**Ticker tagging from headline:** After fetching, scan the headline for watchlist ticker names (fuzzy match against a lookup dict `{"CDSL": ["CDSL", "Central Depository"], ...}`). If matched, set `ticker`. If not, `ticker = None` (macro article).

**Tests:** Same depth as Yahoo Finance spider — success, short body, 403, 429, parse exception.

---

### 3.4 Google News RSS — Ticker-Specific Queries (P1)

**Why:** Existing news spiders scrape generic feeds. For any given ticker like IRCTC, you want the last 7 days of news mentioning that company specifically, not just market news in general.

**File:** `scrapers/news/google_news_spider.py`

**Approach:** Google News RSS supports ticker/company name queries:
```
https://news.google.com/rss/search?q={COMPANY_NAME}+stock+India&hl=en-IN&gl=IN&ceid=IN:en
```

Each spider instance is initialised with a ticker + company name pair. The Prefect flow instantiates one spider per watchlist entry.

```python
class GoogleNewsSpider(BaseSpider):
    name = "google_news"
    source_type = "news"
    parser_version = "google_news_spider:v1.0"
    domain_concurrency = 2  # conservative

    def __init__(self, ticker: str, company_name: str):
        self.ticker = ticker
        self.company_name = company_name
        self._query_url = (
            f"https://news.google.com/rss/search"
            f"?q={company_name.replace(' ', '+')}+stock+India"
            f"&hl=en-IN&gl=IN&ceid=IN:en"
        )
```

Every `RawArticle` returned carries `ticker = self.ticker`.

**Tests:** Mock feedparser response + httpx GET. Assert `ticker` is propagated to the `RawArticle`.

---

### 3.5 Screener.in — Indian Stock Fundamentals (P1, Playwright-gated)

**Why:** Screener.in is the gold standard for Indian stock fundamentals — 10-year P&L, balance sheet, cash flow, peer comparison, and promoter holding history. It's a Playwright spider because the page is JS-rendered.

**File:** `scrapers/fundamentals/screener_spider.py`

**Approach:**
```python
# URL pattern: https://www.screener.in/company/{NSE_SYMBOL}/
async def fetch(self, url: str) -> RawArticle:
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(url, wait_until="networkidle")
        # Extract structured data from the rendered page
        ...
```

**What to extract (structured, not free-text):**
```python
{
  "ticker": "CDSL",
  "market_cap_cr": 28500,
  "pe_ratio": 42,
  "pb_ratio": 12.3,
  "roe_pct": 28,
  "roce_pct": 35,
  "sales_growth_3y_pct": 22,
  "profit_growth_3y_pct": 18,
  "promoter_holding_pct": 15,
  "debt_to_equity": 0.02,
  "current_ratio": 3.1,
  "div_yield_pct": 1.1,
  # 10-year trend arrays (for Python computation, not LLM)
  "revenue_history": [{"year": 2016, "value_cr": 120}, ...],
  "profit_history": [...],
}
```

**Why defer this slightly:** Playwright requires headless browser setup and is flakier than RSS/API sources. Build and prove yfinance first (§3.1), then layer Screener.in on top as the higher-fidelity fundamentals source once the agent is consuming yfinance data.

**Tests:** Cache a real Screener.in page HTML to `tests/fixtures/screener_cdsl.html`. Run spider against the fixture (no live network). Assert all key ratio fields are non-null, JSON-parseable, numerically sensible (e.g. PE > 0, market_cap > 0).

---

### 3.6 Fix and Retain: SEC EDGAR (P2, global context only)

**Fix URL construction** in `sec_edgar_spider.py:67-73`:

```python
# Current (broken)
filing_url = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&filenum={doc_id}"

# Fixed: use accession_no from _source to build the filing viewer URL
source = hit.get("_source", {})
accession_no = source.get("accession_no", "").replace("-", "")
cik = source.get("entity_id", "")
primary_doc = source.get("file_name", "")
if accession_no and cik:
    filing_url = (
        f"https://www.sec.gov/Archives/edgar/data/{cik}"
        f"/{accession_no}/{primary_doc}"
    )
    links.append(filing_url)
```

Once fixed, SEC EDGAR provides useful global context — semiconductor supply chain, AI capex disclosures, India operations mentions from US-listed MNCs — without being the primary filings source.

---

## 4. Ticker-Aware Scraping — Design

The current pipeline scrapes generic feeds regardless of what the user wants to research. The agent layer will always be ticker-driven. The scraper must bridge this.

### Watchlist file

```yaml
# config/watchlist.yaml
tickers:
  - symbol: CDSL
    bse_code: "543232"
    company_name: "Central Depository Services India"
    sector: financial_services
  - symbol: IRCTC
    bse_code: "542830"
    company_name: "Indian Railway Catering and Tourism"
    sector: travel_infrastructure
  - symbol: ANGELONE
    bse_code: "543235"
    company_name: "Angel One"
    sector: financial_services
  # add 5-10 of your real holdings
```

### Spider instantiation pattern

Spiders that are ticker-aware (yfinance, NSE/BSE, Google News, Screener) are instantiated per ticker by the Prefect flow:

```python
# pipeline/flows.py
from config.watchlist import load_watchlist

@flow(name="scraping_pipeline")
async def scraping_pipeline():
    run_id = uuid.uuid4()
    tickers = load_watchlist()

    # Generic feed spiders (one instance each, no ticker)
    generic_spiders = [MoneycontrolSpider(), ETMarketsSpider(), BusinessStandardSpider()]

    # Ticker-aware spiders (one instance per ticker)
    yfinance_spider = YFinanceSpider(tickers=[t.symbol for t in tickers])
    nse_spider = NSEAnnouncementsSpider(tickers=tickers)
    bse_spider = BSEAnnouncementsSpider(tickers=tickers)
    google_news_spiders = [
        GoogleNewsSpider(ticker=t.symbol, company_name=t.company_name)
        for t in tickers
    ]
```

### Ticker tagging for generic feed articles

After fetching a generic news article, scan its `headline` and first 200 chars of `body_text` against a lookup built from the watchlist:

```python
# utils/ticker_tagger.py
def tag_ticker(headline: str, body_preview: str, watchlist: list[WatchlistEntry]) -> str | None:
    text = f"{headline} {body_preview}".upper()
    for entry in watchlist:
        if entry.symbol in text or any(
            alias.upper() in text for alias in entry.aliases
        ):
            return entry.symbol
    return None
```

This runs in the Prefect `store_bronze` task, not inside individual spiders, so it's centrally maintainable.

---

## 5. Output Contract — What the Agent Layer Receives

This is the interface between Phase 1 (scraper) and Phase 2+ (agents). Lock it before building new spiders.

### Query pattern (Phase 1 — direct SQLite/Supabase query)

```python
def get_scraper_output(ticker: str, days_back: int = 7) -> ScraperOutput:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    return ScraperOutput(
        ticker=ticker,
        fundamentals=query(
            "SELECT * FROM raw_articles "
            "WHERE ticker = %s AND source_type = 'fundamentals' "
            "ORDER BY scraped_at DESC LIMIT 1",
            ticker
        ),
        news=query(
            "SELECT * FROM raw_articles "
            "WHERE (ticker = %s OR ticker IS NULL) "
            "AND source_type = 'news' AND status = 'raw' "
            "AND scraped_at > %s ORDER BY published_at DESC",
            ticker, cutoff
        ),
        filings=query(
            "SELECT * FROM raw_articles "
            "WHERE ticker = %s AND source_type = 'filing' "
            "AND status = 'raw' ORDER BY data_as_of DESC",
            ticker
        ),
        social=query(
            "SELECT * FROM raw_articles "
            "WHERE source_type = 'social' AND status = 'raw' "
            "AND scraped_at > %s ORDER BY published_at DESC",
            cutoff
        ),
    )
```

### `ScraperOutput` Pydantic model

```python
# schemas/scraper_output.py
from pydantic import BaseModel
from datetime import datetime

class ArticleRow(BaseModel):
    url: str
    ticker: str | None
    source: str
    source_type: str
    headline: str | None
    body_text: str | None
    author: str | None
    published_at: datetime | None
    data_as_of: datetime | None
    scraped_at: datetime
    confidence: str = "medium"  # all scraper output is medium until LLM validation

class ScraperOutput(BaseModel):
    ticker: str
    fetched_at: datetime
    fundamentals: list[ArticleRow]
    news: list[ArticleRow]
    filings: list[ArticleRow]
    social: list[ArticleRow]
```

This becomes the input type for the LangGraph `fetch_data` node in the next phase. **Define this schema before building any new spider.**

---

## 6. Test Plan — Per Spider

### Principle

Every test suite has three layers:
1. **Unit tests** — mocked HTTP, assert `RawArticle` fields set correctly
2. **Insight tests** — run against a cached real HTML fixture, assert the extracted content is meaningful
3. **Integration smoke test** — one live network call, skipped in CI (`@pytest.mark.integration`), run manually before each release

### Test files to create/extend

```
tests/
├── test_spiders.py           # existing — extend with moneycontrol/et_markets fetch() tests
├── test_yfinance_spider.py   # new
├── test_nse_spider.py        # new
├── test_bse_spider.py        # new
├── test_google_news_spider.py # new
├── test_screener_spider.py   # new (fixture-based)
├── test_sec_edgar_spider.py  # new (fix first, then test)
├── test_reddit_spider.py     # new
├── test_ticker_tagger.py     # new
├── test_scraper_output.py    # new — tests the output contract query
└── fixtures/
    ├── screener_cdsl.html    # cached real page for fixture-based tests
    ├── nse_announcements_cdsl.json
    └── bse_announcements_cdsl.json
```

### Insight test examples

**yfinance insight test:**
```python
def test_yfinance_cdsl_has_positive_pe():
    # Fixture: patch yfinance.Ticker to return a realistic dict for CDSL
    spider = YFinanceSpider(tickers=["CDSL.NS"])
    article = asyncio.run(spider.fetch("yfinance://CDSL.NS/2026-04-18"))
    data = json.loads(article.body_text)
    assert data["pe_ratio"] > 0, "PE should be positive for a profitable company"
    assert data["market_cap"] > 1_000_000_000, "CDSL market cap should be > 1B INR"
    assert data["sector"] is not None
```

**NSE announcements insight test:**
```python
def test_nse_cdsl_announcements_have_dates():
    # Fixture: nse_announcements_cdsl.json (real API response, cached)
    with open("tests/fixtures/nse_announcements_cdsl.json") as f:
        mock_data = json.load(f)
    # ... mock httpx to return mock_data
    articles = asyncio.run(spider.get_articles_for_ticker("CDSL"))
    for a in articles:
        assert a.data_as_of is not None, "Every filing must have data_as_of"
        assert a.ticker == "CDSL"
        assert a.source_type == "filing"
```

**Screener insight test (fixture-based, no network):**
```python
def test_screener_cdsl_extracts_pe_ratio():
    html = Path("tests/fixtures/screener_cdsl.html").read_text()
    # patch Playwright to return this HTML
    article = asyncio.run(spider.fetch("https://www.screener.in/company/CDSL/"))
    data = json.loads(article.body_text)
    assert "pe_ratio" in data
    assert isinstance(data["pe_ratio"], (int, float))
    assert data["promoter_holding_pct"] > 0
```

**Ticker tagger test:**
```python
def test_tagger_finds_cdsl_in_headline():
    watchlist = [WatchlistEntry(symbol="CDSL", aliases=["Central Depository"])]
    ticker = tag_ticker("CDSL Q3 results beat estimates", "", watchlist)
    assert ticker == "CDSL"

def test_tagger_returns_none_for_macro_news():
    ticker = tag_ticker("RBI holds rates at 6.5%", "", watchlist)
    assert ticker is None
```

**Output contract test:**
```python
def test_scraper_output_has_all_buckets():
    output = get_scraper_output("CDSL", days_back=7)
    assert output.ticker == "CDSL"
    assert len(output.fundamentals) >= 1, "Must have at least one fundamentals row"
    # news and social can be empty but must not be None
    assert output.news is not None
    assert output.filings is not None
```

---

## 7. Updated Bronze Schema

```sql
-- Add to schema.sql
ALTER TABLE raw_articles ADD COLUMN ticker TEXT;
ALTER TABLE raw_articles ADD COLUMN data_as_of TIMESTAMPTZ;

-- Add 'fundamentals' to the source_type enum
ALTER TYPE source_type_enum ADD VALUE 'fundamentals';

-- New index for ticker-based queries (primary access pattern for agents)
CREATE INDEX idx_raw_articles_ticker ON raw_articles (ticker);
CREATE INDEX idx_raw_articles_ticker_type ON raw_articles (ticker, source_type, status);
```

Also add to `RawArticle` dataclass in `scrapers/base.py`:
```python
ticker: str | None = None
data_as_of: datetime | None = None
```

---

## 8. Updated Requirements

```
# requirements.txt additions
yfinance>=0.2.38          # ticker fundamentals
playwright==1.44.0        # already pinned — needed for Screener
lxml>=5.2.0               # faster BeautifulSoup parser
pytest-asyncio==0.23.6    # already pinned
```

Add to `requirements.txt` dev section:
```
pytest-mock>=3.14.0       # cleaner mock fixtures
```

---

## 9. Build Sequence

Do these in order. Each step has a clear done-condition before moving to the next.

### Step 1 — Schema and base layer changes (Day 1)
- [ ] Add `ticker` and `data_as_of` to `RawArticle` dataclass
- [ ] Add `fundamentals` to `source_type_enum`, add `ticker` + `data_as_of` columns to `raw_articles`
- [ ] Create `schemas/scraper_output.py` with `ArticleRow` and `ScraperOutput` models
- [ ] Create `config/watchlist.yaml` with 5–10 real tickers
- [ ] Create `utils/ticker_tagger.py`
- [ ] Write `tests/test_ticker_tagger.py`

**Done when:** `ArticleRow` and `ScraperOutput` are importable; watchlist loads without error; ticker tagger passes all unit tests.

---

### Step 2 — yfinance fundamentals spider (Day 1–2)
- [ ] Create `scrapers/fundamentals/yfinance_spider.py`
- [ ] Write `tests/test_yfinance_spider.py` (unit + insight tests with patched yfinance)
- [ ] Add `yfinance` to `requirements.txt`
- [ ] Run against CDSL, IRCTC, ANGELONE via `run_local.py` — inspect output CSV

**Done when:** `run_local.py --sources yfinance` produces one `source_type=fundamentals` row per ticker, `body_text` is valid JSON with all key ratio fields, no `None` where data exists.

---

### Step 3 — NSE/BSE announcements spiders (Day 2–3)
- [ ] Create `scrapers/filings/nse_announcements_spider.py` (session cookie warm-up pattern)
- [ ] Create `scrapers/filings/bse_announcements_spider.py`
- [ ] Cache real API responses as fixtures: `tests/fixtures/nse_announcements_cdsl.json`, `bse_announcements_cdsl.json`
- [ ] Write `tests/test_nse_spider.py` and `tests/test_bse_spider.py` (unit + insight)
- [ ] Run against watchlist via `run_local.py` — verify `ticker` and `data_as_of` on all rows

**Done when:** Both spiders return `source_type=filing` rows with `ticker`, `data_as_of`, and a readable `headline` for at least 3 tickers. 429 re-raise verified by test.

---

### Step 4 — Google News per-ticker spider (Day 3)
- [ ] Create `scrapers/news/google_news_spider.py`
- [ ] Update Prefect flow to instantiate one per watchlist entry
- [ ] Write `tests/test_google_news_spider.py`
- [ ] Verify `ticker` propagation on all rows

**Done when:** Each watchlist ticker produces ≥3 news rows tagged with its ticker from the last 7 days.

---

### Step 5 — Business Standard spider (Day 3–4)
- [ ] Create `scrapers/news/business_standard_spider.py`
- [ ] Add ticker tagger call in `store_bronze` (or in the flow after scraping)
- [ ] Write `tests/test_business_standard_spider.py`

**Done when:** Produces `source_type=news` rows with `body_text >= 200 chars`, ticker tagged where headline matches watchlist.

---

### Step 6 — Complete test coverage for existing spiders (Day 4)
- [ ] Add `fetch()` unit tests for `MoneycontrolSpider` and `ETMarketsSpider` (success, short body, 403, 429)
- [ ] Write `tests/test_reddit_spider.py` (mock PRAW, assert `source_type=social`, `headline` = post title)
- [ ] Fix SEC EDGAR URL construction and write `tests/test_sec_edgar_spider.py`

**Done when:** `pytest tests/` passes with 0 failures across all spiders. Coverage on `fetch()` for every spider.

---

### Step 7 — Screener.in spider (Day 5–6)
- [ ] Cache a real Screener.in CDSL page to `tests/fixtures/screener_cdsl.html`
- [ ] Create `scrapers/fundamentals/screener_spider.py` (Playwright, headless)
- [ ] Write `tests/test_screener_spider.py` against the fixture
- [ ] Run against 2–3 tickers live; compare output to yfinance for same ticker

**Done when:** Screener spider extracts PE, PB, ROE, ROCE, promoter holding, and 5-year revenue trend for CDSL. All fields are numeric, non-null where data exists.

---

### Step 8 — Output contract validation (Day 6)
- [ ] Write `get_scraper_output()` function in `db/queries.py`
- [ ] Write `tests/test_scraper_output.py` (mock DB, assert all buckets populated, model validates)
- [ ] Run `get_scraper_output("CDSL")` against the real Supabase DB after a full pipeline run

**Done when:** `ScraperOutput` for any watchlist ticker has: ≥1 fundamentals row, ≥3 news rows, ≥1 filing row. All rows validate against `ArticleRow`. This output is ready to hand to the LangGraph `fetch_data` node.

---

### Step 9 — Pipeline integration and scheduling (Day 7)
- [ ] Update `pipeline/flows.py` to include all new spiders, ticker-aware instantiation pattern
- [ ] Update `run_local.py` to include new spider names
- [ ] Run full pipeline locally against entire watchlist; inspect output
- [ ] Deploy to Prefect with 6-hour schedule

**Done when:** Full pipeline run across all sources and all watchlist tickers completes with ≥80% success rate (status=raw). Error rows have meaningful `error_reason` values.

---

## 10. Phase Gate — Before Moving to Agents

The scraper layer is ready to hand off to the agent layer when all of the following are true:

- [ ] All 8 spiders pass their test suites with 0 failures
- [ ] `pytest tests/` reports 100% pass on all scraper and utility tests
- [ ] `ScraperOutput` for every watchlist ticker has data in all four buckets (fundamentals, news, filings, social)
- [ ] Every `RawArticle` has `ticker` set (or explicitly `None` for macro articles) and `data_as_of` set
- [ ] A full pipeline run has been executed against the real watchlist and results inspected in the CSV/Excel output
- [ ] `get_scraper_output("CDSL")` returns a valid `ScraperOutput` that a human can read and find informative
- [ ] No `status=error` rows have `None` body_text that previously had valid content (two-path upsert working)

**Do not start building agents until every box above is checked.** The agent layer is only as good as the data it receives.

---

## Appendix: Source Priority Map

| Source | Spider | Priority | Data Type | Ticker-Aware | Auth Needed |
|--------|--------|----------|-----------|--------------|-------------|
| yfinance | `yfinance_spider.py` | P0 | Fundamentals | Yes | No |
| NSE Announcements | `nse_announcements_spider.py` | P0 | Filings | Yes | No (cookie) |
| BSE Announcements | `bse_announcements_spider.py` | P0 | Filings | Yes | No |
| Google News (per ticker) | `google_news_spider.py` | P1 | News | Yes | No |
| Business Standard | `business_standard_spider.py` | P1 | News | Via tagger | No |
| Screener.in | `screener_spider.py` | P1 | Fundamentals | Yes | No (Playwright) |
| Yahoo Finance RSS | `reuters_spider.py` | P1 | News | Via tagger | No |
| Moneycontrol RSS | `moneycontrol_spider.py` | P1 | News | Via tagger | No |
| ET Markets RSS | `et_markets_spider.py` | P1 | News | Via tagger | No |
| Reddit PRAW | `reddit_spider.py` | P2 | Social | Via tagger | Yes (PRAW) |
| SEC EDGAR | `sec_edgar_spider.py` | P2 | Filings | No (global) | No |
