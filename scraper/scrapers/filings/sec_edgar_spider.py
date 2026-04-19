import hashlib
from datetime import datetime, timedelta, timezone

import httpx

from scrapers.base import BaseSpider, RawArticle
from utils.normalizer import truncate_body
from utils.storage import upload_raw_html

# SEC EDGAR full-text search - no auth required.
# SEC fair-access policy requires a descriptive User-Agent with contact info.
EDGAR_SEARCH_URL = (
    "https://efts.sec.gov/LATEST/search-index"
    "?q={query}&dateRange=custom&startdt={start}&enddt={end}&forms=10-K,10-Q,8-K"
)
USER_AGENT = "AnimalSpiritBot/1.0 (research; contact: your@email.com)"

QUERIES = [
    "artificial intelligence",
    "climate risk",
    "supply chain",
    "semiconductor",
    "India operations",
]

# Look back 30 days on each run; dedup prevents re-processing
LOOKBACK_DAYS = 30


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SecEdgarSpider(BaseSpider):
    name = "sec_edgar"
    source_type = "filing"
    parser_version = "sec_edgar_spider:v1.0"
    domain_concurrency = 5  # SEC allows up to 10 req/s; stay conservative

    async def get_article_links(self) -> list[str]:
        """
        Returns document viewer URLs for matching filings.
        Each URL is treated as a unique 'article' for dedup purposes.
        """
        end = datetime.now(timezone.utc).date()
        start = end - timedelta(days=LOOKBACK_DAYS)
        links = []

        async with httpx.AsyncClient(
            timeout=20,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            for query in QUERIES:
                url = EDGAR_SEARCH_URL.format(
                    query=query,
                    start=start.isoformat(),
                    end=end.isoformat(),
                )
                try:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    data = resp.json()
                    hits = data.get("hits", {}).get("hits", [])
                    for hit in hits:
                        source = hit.get("_source", {})
                        accession_no = str(source.get("accession_no", "")).replace("-", "")
                        cik = str(source.get("ciks", [""])[0] if source.get("ciks") else source.get("cik", ""))
                        primary_doc = source.get("file_name", "")
                        if accession_no and cik and primary_doc:
                            filing_url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession_no}/{primary_doc}"
                            links.append(filing_url)
                except Exception:
                    continue  # log in calling task

        return links

    async def fetch(self, url: str) -> RawArticle:
        try:
            async with httpx.AsyncClient(
                timeout=20,
                follow_redirects=True,
                headers={"User-Agent": USER_AGENT},
            ) as client:
                resp = await client.get(url)
            resp.raise_for_status()

            url_hash = _sha256(url)
            raw_html_location = upload_raw_html(url_hash, self.name, resp.text)

            from bs4 import BeautifulSoup
            soup = BeautifulSoup(resp.text, "html.parser")

            h1 = soup.select_one("h1") or soup.select_one("h2")
            headline = h1.get_text(strip=True) if h1 else None

            # EDGAR pages: extract main document text
            content = soup.select_one("div#main-content") or soup.select_one("body")
            paragraphs = content.select("p") if content else []
            body_text = truncate_body(
                " ".join(p.get_text() for p in paragraphs).strip() or None
            )

            if not body_text or len(body_text) < 100:
                return RawArticle(
                    url=url, source=self.name, source_type=self.source_type,
                    headline=headline, body_text=None, author=None,
                    published_at=None, data_as_of=None, ticker=None, http_status=resp.status_code,
                    error_reason="body_too_short",
                    raw_html_location=raw_html_location,
                    status="error",
                )

            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=headline, body_text=body_text, author=None,
                published_at=None, data_as_of=None, ticker=None, http_status=resp.status_code,
                raw_html_location=raw_html_location,
                status="raw",
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None, published_at=None, data_as_of=None, ticker=None,
                http_status=e.response.status_code,
                error_reason=f"http_error:{e.response.status_code}",
                status="error",
            )
        except Exception as e:
            return RawArticle(
                url=url, source=self.name, source_type=self.source_type,
                headline=None, body_text=None, author=None, published_at=None, data_as_of=None, ticker=None,
                http_status=None,
                error_reason=f"parse_error:{type(e).__name__}:{e}",
                status="error",
            )
