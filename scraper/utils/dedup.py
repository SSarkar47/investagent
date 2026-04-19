import hashlib


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def deduplicate(articles: list[dict]) -> list[dict]:
    """
    url_hash     - SHA-256(url): identity; prevents re-inserting same URL.
    content_hash - SHA-256(body_text): change detection; allows detecting
                   updated content on re-scrape.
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
