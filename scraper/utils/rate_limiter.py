import asyncio
from urllib.parse import urlparse

_semaphores: dict[str, asyncio.Semaphore] = {}


def _get_semaphore(domain: str, concurrency: int) -> asyncio.Semaphore:
    """
    Return the semaphore for this domain, creating it with the spider's
    domain_concurrency cap if it doesn't exist yet.

    NOTE: cap is set on first access per domain. If two spiders share a domain,
    the first one to run sets the cap. Centralise per-domain overrides in sources.yaml.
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
