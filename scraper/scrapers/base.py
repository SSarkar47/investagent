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
    ticker: str | None = None
    data_as_of: datetime | None = None
    http_status: int | None = None
    error_reason: str | None = None
    status: str = "raw"       # 'raw' | 'error' - set explicitly on every return path
    raw_html_location: str | None = None


class BaseSpider(ABC):
    name: str
    source_type: str
    parser_version: str       # e.g. "reuters_spider:v1.0" - bump on selector changes
    domain_concurrency: int = 5   # max simultaneous requests to this domain

    @abstractmethod
    async def get_article_links(self) -> list[str]:
        ...

    @abstractmethod
    async def fetch(self, url: str) -> RawArticle:
        ...
