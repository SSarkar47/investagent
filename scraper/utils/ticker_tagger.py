from __future__ import annotations

import re

from config.watchlist import WatchlistEntry

# Minimum alias length to use in matching (avoids false positives on "IT", "RE", etc.)
_MIN_ALIAS_LEN = 4

# Short aliases that are fine to match but need word-boundary enforcement
_ALWAYS_WORD_BOUNDARY = {"ITC", "HCL", "TCS", "SBI", "HUL", "RIL", "CIL", "DRL", "JLR", "RE"}


def _build_pattern(term: str) -> re.Pattern[str]:
    """Word-boundary regex for a search term, case-insensitive."""
    escaped = re.escape(term)
    return re.compile(r"\b" + escaped + r"\b", re.IGNORECASE)


def _matches(pattern: re.Pattern[str], text: str) -> bool:
    return bool(pattern.search(text))


def tag_ticker(
    headline: str | None,
    body_preview: str | None,
    watchlist: list[WatchlistEntry],
) -> tuple[str | None, list[str]]:
    """
    Return (primary_ticker, sector_tags) for a piece of text.

    primary_ticker: the single best-matched ticker symbol, or None
    sector_tags:    deduplicated list of sectors for all matched tickers

    Matching strategy:
    - Search headline + first 2000 chars of body
    - Match company_name (always), symbol (word-boundary), and aliases
    - Short aliases (<4 chars, not in safelist) are skipped to avoid false positives
    - Multiple tickers can match; primary is the first match found
    """
    search_text = f"{headline or ''} {(body_preview or '')[:2000]}"

    matched_symbols: list[str] = []
    matched_sectors: list[str] = []
    seen_symbols: set[str] = set()

    for entry in watchlist:
        if entry.symbol in seen_symbols:
            continue

        terms_to_check: list[str] = [entry.company_name]

        for alias in entry.aliases:
            alias_stripped = alias.strip()
            if not alias_stripped:
                continue
            # Skip very short aliases unless they're known safe short-forms
            if len(alias_stripped) < _MIN_ALIAS_LEN and alias_stripped.upper() not in _ALWAYS_WORD_BOUNDARY:
                continue
            terms_to_check.append(alias_stripped)

        matched = False
        for term in terms_to_check:
            pattern = _build_pattern(term)
            if _matches(pattern, search_text):
                matched = True
                break

        if matched:
            matched_symbols.append(entry.symbol)
            seen_symbols.add(entry.symbol)
            if entry.sector and entry.sector != "unknown":
                matched_sectors.append(entry.sector)

    primary = matched_symbols[0] if matched_symbols else None
    sector_tags = list(dict.fromkeys(matched_sectors))  # dedup, preserve order
    return primary, sector_tags


def tag_ticker_simple(
    headline: str | None,
    body_preview: str | None,
    watchlist: list[WatchlistEntry],
) -> str | None:
    """Legacy single-return interface for callers that only need the primary ticker."""
    primary, _ = tag_ticker(headline, body_preview, watchlist)
    return primary
