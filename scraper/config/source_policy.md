# Source Policy

Gate: No spider ships to production without an entry in this file.
Last reviewed: 2026-04-06

## Per-Source Policy

| Source        | Allowed Method      | ToS / Robots.txt Status   | Rate Limit        | Attribution Required       | Status    |
|---------------|---------------------|---------------------------|-------------------|----------------------------|-----------|
| Reuters       | RSS feed            | Permitted (RSS spec)      | None specified    | "Source: Reuters"          | APPROVED  |
| Moneycontrol  | RSS feed            | Check robots.txt before run| 2s per request   | "Source: Moneycontrol"     | APPROVED  |
| ET Markets    | RSS feed            | Check robots.txt before run| 2s per request   | "Source: Economic Times"   | APPROVED  |
| SEC EDGAR     | Official public API | Unrestricted (public data) | Max 10 req/s     | Not required               | APPROVED  |
| Reddit        | Official PRAW API   | API ToS - must use API     | 60 req/min OAuth  | Per Reddit API ToS         | APPROVED  |

## Blocked Sources (Do Not Scrape)

| Source    | Reason                                      | Alternative              |
|-----------|---------------------------------------------|--------------------------|
| Bloomberg | Strict ToS; prohibits scraping/redistribution| Paid data partnership   |
| Twitter/X | API prohibitively priced; ToS restricts bots | Paid API tier if needed |
| LinkedIn  | Anti-scraping ToS; legal risk               | Paid data partnership   |

## General Rules

1. Always verify robots.txt is not disallowing your path before a new spider ships.
2. Default crawl delay: 2 seconds between requests per domain (overridden per-source above).
3. Respect Retry-After headers on all 429 responses.
4. Never scrape paywalled content - use RSS or official APIs only.
5. User-Agent must always be: `AnimalSpiritBot/1.0 (research; contact: your@email.com)`
6. SEC EDGAR specifically requires a descriptive User-Agent under its fair-access policy.
7. Adding a new source requires: ToS review, robots.txt check, rate limit confirmation, entry here.
