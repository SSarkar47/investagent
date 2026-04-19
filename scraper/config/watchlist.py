from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class WatchlistEntry:
    symbol: str
    bse_code: str
    company_name: str
    sector: str = "unknown"
    industry: str = "unknown"
    aliases: list[str] = field(default_factory=list)


def load_watchlist(path: str | None = None) -> list[WatchlistEntry]:
    watchlist_path = Path(path) if path else Path(__file__).with_name("watchlist.yaml")
    content = yaml.safe_load(watchlist_path.read_text(encoding="utf-8")) or {}
    rows = content.get("tickers", [])

    entries: list[WatchlistEntry] = []
    for row in rows:
        symbol = str(row["symbol"]).strip().upper()
        company_name = str(row["company_name"]).strip()
        aliases = [str(a).strip() for a in row.get("aliases", []) if str(a).strip()]
        # Always include the symbol itself as an alias
        if symbol not in aliases:
            aliases.append(symbol)
        entries.append(
            WatchlistEntry(
                symbol=symbol,
                bse_code=str(row["bse_code"]).strip(),
                company_name=company_name,
                sector=str(row.get("sector", "unknown")).strip().lower(),
                industry=str(row.get("industry", "unknown")).strip(),
                aliases=sorted(set(aliases)),
            )
        )
    return entries
