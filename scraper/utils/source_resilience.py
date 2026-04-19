from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import feedparser
import httpx
from bs4 import BeautifulSoup

from utils.normalizer import clean_html, extract_with_trafilatura, truncate_body

DEFAULT_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Connection": "keep-alive",
}


@dataclass
class FeedCollectionResult:
    links: list[str]
    diagnostics: dict[str, Any]


def _domain_from_url(url: str) -> str:
    try:
        parsed = urlparse(url)
        return parsed.netloc.lower()
    except Exception:
        return ""


def _merge_headers(custom_headers: dict[str, str] | None) -> dict[str, str]:
    merged = dict(DEFAULT_BROWSER_HEADERS)
    if custom_headers:
        merged.update(custom_headers)
    return merged


def _extract_html_links(html: str, allowed_domains: set[str] | None = None) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    for anchor in soup.select("a[href]"):
        href = (anchor.get("href") or "").strip()
        if not href.startswith("http"):
            continue
        if allowed_domains:
            domain = _domain_from_url(href)
            if not any(domain.endswith(ad) for ad in allowed_domains):
                continue
        if any(marker in href.lower() for marker in ("/news/", "/markets/", "/economy/", "/business/", "/stocks/")):
            links.append(href)
    return links


async def collect_feed_links(
    feed_urls: list[str],
    fallback_feed_urls: list[str] | None = None,
    headers: dict[str, str] | None = None,
    max_links: int = 250,
) -> FeedCollectionResult:
    urls = list(feed_urls)
    if fallback_feed_urls:
        urls.extend(fallback_feed_urls)

    merged_headers = _merge_headers(headers)
    collected: list[str] = []
    failures: list[str] = []

    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers=merged_headers) as client:
        for feed_url in urls:
            try:
                parsed = await asyncio.to_thread(feedparser.parse, feed_url)
                feed_links = [entry.link for entry in parsed.entries if hasattr(entry, "link")]
                if feed_links:
                    collected.extend(feed_links)
                    continue

                response = await client.get(feed_url)
                response.raise_for_status()
                parsed_from_body = await asyncio.to_thread(feedparser.parse, response.text)
                body_links = [entry.link for entry in parsed_from_body.entries if hasattr(entry, "link")]
                if body_links:
                    collected.extend(body_links)
                    continue

                allowed_domain = _domain_from_url(feed_url)
                html_links = _extract_html_links(response.text, allowed_domains={allowed_domain} if allowed_domain else None)
                collected.extend(html_links[:40])
            except Exception as exc:
                failures.append(f"{feed_url}:{type(exc).__name__}")

    deduped = list(dict.fromkeys(collected))[:max_links]
    diagnostics = {
        "attempted_feeds": len(urls),
        "failed_feeds": len(failures),
        "failures": failures[:10],
    }
    return FeedCollectionResult(links=deduped, diagnostics=diagnostics)


async def get_with_retries(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
    max_attempts: int = 3,
    backoff_seconds: float = 1.2,
) -> httpx.Response:
    merged_headers = _merge_headers(headers)
    final_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=merged_headers) as client:
                response = await client.get(url)
                response.raise_for_status()
                return response
        except httpx.HTTPStatusError as exc:
            final_error = exc
            if exc.response.status_code == 429:
                raise
            if attempt >= max_attempts:
                raise
        except Exception as exc:
            final_error = exc
            if attempt >= max_attempts:
                raise
        delay = backoff_seconds * attempt + random.uniform(0.0, 0.3)
        await asyncio.sleep(delay)

    if final_error:
        raise final_error
    raise RuntimeError("get_with_retries failed without explicit exception")


def extract_article_text(
    html: str,
    min_chars: int = 100,
    container_selectors: list[str] | None = None,
    fallback_summary: str | None = None,
) -> tuple[str | None, str | None]:
    # 1) Try trafilatura.
    extracted = truncate_body(extract_with_trafilatura(html))
    if extracted and len(extracted) >= min_chars:
        return extracted, None

    # 2) Try deterministic selectors.
    if container_selectors:
        soup = BeautifulSoup(html, "html.parser")
        paragraphs: list[str] = []
        for selector in container_selectors:
            container = soup.select_one(selector)
            if not container:
                continue
            paragraphs = [p.get_text(" ", strip=True) for p in container.select("p") if p.get_text(" ", strip=True)]
            if paragraphs:
                break
        if paragraphs:
            candidate = truncate_body("\n\n".join(paragraphs))
            if candidate and len(candidate) >= min_chars:
                return candidate, None

    # 3) Last pass with cleaned full page text.
    cleaned = truncate_body(clean_html(html))
    if cleaned and len(cleaned) >= min_chars:
        return cleaned, None

    # 4) Fallback summary.
    if fallback_summary and len(fallback_summary) >= min_chars:
        return truncate_body(fallback_summary), "degraded_source_mode:summary_fallback"

    return None, "quality_reject:body_too_short"
