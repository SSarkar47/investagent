"""
Local test runner — scrapes data and saves to CSV + Excel.
No Supabase required. Raw HTML saved to output/raw_html/.

Usage:
    python run_local.py                          # all default spiders, limit 20
    python run_local.py --sources et_markets     # single spider
    python run_local.py --sources et_markets moneycontrol --limit 5
    python run_local.py --all --limit 10         # every registered spider (incl. optional)
    python run_local.py --limit 20               # default spiders at 20 articles each
"""
import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# ─── Patch storage BEFORE any spider imports ───────────────────────────────
_OUTPUT_DIR   = Path("output")
_RAW_HTML_DIR = _OUTPUT_DIR / "raw_html"


def _save_html_locally(url_hash: str, source: str, html: str) -> str:
    now  = datetime.now(timezone.utc)
    dest = _RAW_HTML_DIR / source / f"{now:%Y-%m-%d}"
    dest.mkdir(parents=True, exist_ok=True)
    filepath = dest / f"{url_hash}.html"
    filepath.write_text(html, encoding="utf-8")
    return str(filepath)


import utils.storage as _storage_mod
_storage_mod.upload_raw_html = _save_html_locally

# ─── Spider imports (pick up patched upload_raw_html) ─────────────────────
from config.watchlist import load_watchlist

# News
from scrapers.news.business_standard_spider   import BusinessStandardSpider
from scrapers.news.cnbctv18_spider            import CNBCTV18Spider
from scrapers.news.et_markets_spider          import ETMarketsSpider
from scrapers.news.financial_express_spider   import FinancialExpressSpider
from scrapers.news.goodreturns_spider         import GoodReturnsSpider
from scrapers.news.google_news_spider         import GoogleNewsSpider
from scrapers.news.hindu_businessline_spider  import HinduBusinessLineSpider
from scrapers.news.investing_com_spider       import InvestingComSpider
from scrapers.news.livemint_spider            import LivemintSpider
from scrapers.news.moneycontrol_spider        import MoneycontrolSpider
from scrapers.news.ndtv_profit_spider         import NDTVProfitSpider
from scrapers.news.reuters_india_spider       import ReutersIndiaSpider
from scrapers.news.reuters_spider             import ReutersSpider

# Filings
from scrapers.filings.bse_announcements_spider import BSEAnnouncementsSpider
from scrapers.filings.nse_announcements_spider import NSEAnnouncementsSpider
from scrapers.filings.sebi_spider              import SEBISpider
from scrapers.filings.sec_edgar_spider         import SecEdgarSpider
from scrapers.filings.trendlyne_spider         import TrendlyneSpider

# Macro
from scrapers.macro.mospi_spider   import MOSPISpider
from scrapers.macro.nse_fii_spider import NSEFIISpider
from scrapers.macro.rbi_spider     import RBISpider

# Fundamentals
from scrapers.fundamentals.screener_spider import ScreenerSpider
from scrapers.fundamentals.yfinance_spider import YFinanceSpider

# Social
from scrapers.social.reddit_spider import RedditSpider

from scrapers.base   import RawArticle
from utils.dedup     import deduplicate
from utils.rate_limiter  import throttled_fetch
from utils.quality import (
    apply_body_quality_rules,
    apply_fundamentals_contract,
    apply_fundamentals_fallback,
    compute_quality_summary,
    enforce_google_caps,
    write_quality_reports,
)
from utils.ticker_tagger import tag_ticker

# Sources that require API keys, headless browser, or very slow Playwright
OPTIONAL_SOURCES = {"sec_edgar", "reddit", "screener", "trendlyne"}
_FUNDAMENTALS_CACHE_PATH = _OUTPUT_DIR / "fundamentals_cache.json"


def get_spider_registry(include_optional: bool = False) -> dict:
    watchlist = load_watchlist()
    symbols   = [e.symbol for e in watchlist]

    registry: dict = {
        # ── Core news ────────────────────────────────────────────────────
        "yahoo_finance":       ReutersSpider([f"{s}.NS" for s in symbols]),
        "reuters_india":       ReutersIndiaSpider(),
        "moneycontrol":        MoneycontrolSpider(),
        "et_markets":          ETMarketsSpider(),
        "business_standard":   BusinessStandardSpider(),
        "ndtv_profit":         NDTVProfitSpider(),
        "livemint":            LivemintSpider(),
        "hindu_businessline":  HinduBusinessLineSpider(),
        "financial_express":   FinancialExpressSpider(),
        "cnbctv18":            CNBCTV18Spider(),
        "zee_business":        ZeeBusinessSpider() if False else _lazy("zee_business"),
        "goodreturns":         GoodReturnsSpider(),
        "investing_com":       InvestingComSpider(),

        # ── Filings & regulatory ─────────────────────────────────────────
        "nse_announcements":   NSEAnnouncementsSpider(watchlist),
        "bse_announcements":   BSEAnnouncementsSpider(watchlist),
        "sebi":                SEBISpider(),

        # ── Macro ─────────────────────────────────────────────────────────
        "rbi":                 RBISpider(),
        "nse_fii_dii":         NSEFIISpider(),
        "mospi":               MOSPISpider(),

        # ── Fundamentals ──────────────────────────────────────────────────
        "yfinance":            YFinanceSpider([f"{s}.NS" for s in symbols]),
    }

    # Per-ticker Google News — one entry per watchlist symbol
    for entry in watchlist:
        key = f"google_news_{entry.symbol.lower()}"
        registry[key] = GoogleNewsSpider(
            ticker=entry.symbol,
            company_name=entry.company_name,
        )

    if include_optional:
        registry["sec_edgar"] = SecEdgarSpider()
        registry["reddit"]    = RedditSpider()
        registry["screener"]  = ScreenerSpider(symbols)
        registry["trendlyne"] = TrendlyneSpider(watchlist)

    return registry


def _lazy(name: str):
    """Placeholder — import ZeeBusiness lazily to avoid circular issues."""
    from scrapers.news.zee_business_spider import ZeeBusinessSpider
    return ZeeBusinessSpider()


def _build_registry(include_optional: bool = False) -> dict:
    """Build registry, replacing _lazy placeholders."""
    reg = get_spider_registry(include_optional)
    # Resolve any lazy placeholders
    resolved = {}
    for k, v in reg.items():
        if callable(v) and not hasattr(v, "get_article_links"):
            resolved[k] = v()
        else:
            resolved[k] = v
    return resolved


# ─── Field standardisation ────────────────────────────────────────────────

def _standardise_fields(rows: list[dict], watchlist) -> list[dict]:
    """Ensure every row has all expected fields with clean, non-NaN values."""
    sector_map = {e.symbol: e.sector for e in watchlist}
    out = []
    for row in rows:
        r = dict(row)

        # ticker: always a clean string or ""
        ticker = str(r.get("ticker") or "").strip()
        r["ticker"] = ticker

        # sector_tags: derive from ticker if missing/empty
        raw_tags = r.get("sector_tags")
        if not raw_tags or raw_tags == [] or str(raw_tags) in ("[]", "nan", ""):
            sector = sector_map.get(ticker)
            r["sector_tags"] = [sector] if sector else []
        elif isinstance(raw_tags, str):
            try:
                import ast
                parsed = ast.literal_eval(raw_tags)
                r["sector_tags"] = parsed if isinstance(parsed, list) else []
            except Exception:
                r["sector_tags"] = []

        # headline: never blank
        if not r.get("headline"):
            r["headline"] = "(untitled)"

        # body_text: never NaN, empty string instead
        if r.get("body_text") is None or str(r.get("body_text")) == "nan":
            r["body_text"] = ""

        # error_reason: always a string
        if not r.get("error_reason"):
            r["error_reason"] = ""

        # source_type fallback
        if not r.get("source_type"):
            r["source_type"] = "news"

        out.append(r)
    return out


# ─── Core runner ──────────────────────────────────────────────────────────

async def run_spider(spider, limit: int) -> list[dict]:
    print(f"  [{spider.name}] fetching links...")
    try:
        links = await spider.get_article_links()
    except Exception as e:
        print(f"  [{spider.name}] get_article_links failed: {e}")
        return []

    links = links[:limit]
    print(f"  [{spider.name}] fetching {len(links)} articles...")

    results = await asyncio.gather(
        *[throttled_fetch(spider, url) for url in links],
        return_exceptions=True,
    )

    now  = datetime.now(timezone.utc).isoformat()
    rows = []
    for r in results:
        if isinstance(r, RawArticle):
            d = r.__dict__.copy()
            d["scraped_at"]     = now
            d["parser_version"] = spider.parser_version
            rows.append(d)
        else:
            print(f"  [{spider.name}] unhandled exception: {r}")

    success = sum(1 for r in rows if r.get("status") == "raw")
    errors  = sum(1 for r in rows if r.get("status") == "error")
    print(f"  [{spider.name}] done: {success} success, {errors} errors")
    return rows


async def main(sources: list[str], limit: int, include_optional: bool = False):
    _OUTPUT_DIR.mkdir(exist_ok=True)
    watchlist = load_watchlist()
    registry  = _build_registry(include_optional=include_optional)

    all_rows: list[dict] = []
    for name in sources:
        if name not in registry:
            print(f"  [warn] unknown source '{name}', skipping")
            continue
        spider = registry[name]
        # Cap Google News per-ticker at 5 so they don't dominate the output
        effective_limit = 5 if name.startswith("google_news_") else limit
        rows   = await run_spider(spider, effective_limit)

        for row in rows:
            # Tag ticker + sector for news articles that don't already have one
            if row.get("source_type") in ("news", "regulatory") and not row.get("ticker"):
                primary, sector_tags = tag_ticker(
                    row.get("headline"),
                    (row.get("body_text") or "")[:2000],
                    watchlist,
                )
                if primary:
                    row["ticker"] = primary
                row["sector_tags"] = sector_tags
            elif not row.get("sector_tags"):
                # For ticker-tagged sources (google_news, yfinance), derive sector from watchlist
                ticker = row.get("ticker")
                if ticker:
                    sector_map = {e.symbol: e.sector for e in watchlist}
                    sector = sector_map.get(ticker)
                    row["sector_tags"] = [sector] if sector else []
                else:
                    row["sector_tags"] = []

            if not row.get("data_as_of") and row.get("published_at"):
                row["data_as_of"] = row["published_at"]

        all_rows.extend(rows)

    if not all_rows:
        print("\nNo data collected.")
        return

    unique_rows = deduplicate(all_rows)
    removed     = len(all_rows) - len(unique_rows)
    print(f"\nTotal after dedup: {len(unique_rows)} rows ({removed} duplicates removed)")

    # Quality pipeline — permissive thresholds to preserve RSS-only content
    quality_rows = apply_body_quality_rules(unique_rows, min_body_len=40, min_paragraphs=1)
    quality_rows = apply_fundamentals_contract(quality_rows)
    quality_rows, _ = apply_fundamentals_fallback(
        quality_rows,
        watchlist=watchlist,
        cache_path=_FUNDAMENTALS_CACHE_PATH,
        stale_days=7,
    )
    # Google caps disabled: Google News is primary ticker source (87%+ attribution)

    # Standardise all output fields so frontend never sees NaN
    quality_rows = _standardise_fields(quality_rows, watchlist)

    quality_summary = compute_quality_summary(
        quality_rows,
        watchlist=watchlist,
        targets={
            "non_google_share": 0.30,
            "fundamentals_coverage": 0.50,
            "raw_success": 0.60,
            "mean_quality_score": 30.0,
            "google_share": 0.80,
        },
    )
    scored_rows = quality_summary.pop("rows_with_scores", quality_rows)

    raw_count = sum(1 for r in scored_rows if r.get("status") == "raw")
    err_count = sum(1 for r in scored_rows if r.get("status") == "error")
    print(f"After quality pass: {raw_count} raw, {err_count} errors")

    _save_results(scored_rows, watchlist, quality_summary=quality_summary)


def _save_results(rows: list[dict], watchlist=None, quality_summary: dict | None = None):
    try:
        import pandas as pd
    except ImportError:
        print("\npandas not installed — CSV fallback only")
        _save_csv_fallback(rows)
        return

    col_order = [
        "status", "source", "source_type", "headline", "body_text",
        "author", "ticker", "sector_tags", "published_at", "data_as_of",
        "scraped_at", "url", "url_hash", "content_hash", "quality_score", "http_status",
        "error_reason", "raw_html_location", "parser_version",
    ]
    df   = pd.DataFrame(rows)
    cols = [c for c in col_order if c in df.columns]
    df   = df[cols]

    # Normalise sector_tags to a JSON-safe string list; guarantee no NaN
    if "sector_tags" in df.columns:
        df["sector_tags"] = df["sector_tags"].apply(
            lambda v: str(list(v)) if isinstance(v, list) else (str(v) if v and str(v) not in ("nan", "[]") else "[]")
        )
    # Guarantee ticker is always a string (no NaN in CSV)
    if "ticker" in df.columns:
        df["ticker"] = df["ticker"].fillna("").astype(str)
    if "body_text" in df.columns:
        df["body_text"] = df["body_text"].fillna("")
    if "error_reason" in df.columns:
        df["error_reason"] = df["error_reason"].fillna("")

    if "body_text" in df.columns:
        df["body_text"] = df["body_text"].str[:500]

    ts         = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path   = _OUTPUT_DIR / f"results_{ts}.csv"
    excel_path = _OUTPUT_DIR / f"results_{ts}.xlsx"

    df.to_csv(csv_path, index=False, encoding="utf-8-sig")
    print(f"\nCSV  saved -> {csv_path}")

    report_paths = None
    if quality_summary:
        report_paths = write_quality_reports(_OUTPUT_DIR, ts, quality_summary)
        print(f"Quality report (json) -> {report_paths['json']}")

    try:
        excel_df = df.copy()
        for dt_col in ("published_at", "data_as_of", "scraped_at"):
            if dt_col in excel_df.columns:
                parsed = pd.to_datetime(excel_df[dt_col], errors="coerce", utc=True)
                excel_df[dt_col] = parsed.dt.tz_convert("UTC").dt.tz_localize(None)

        with pd.ExcelWriter(excel_path, engine="openpyxl") as writer:
            excel_df.to_excel(writer, index=False, sheet_name="raw_articles")

            # Summary sheet
            ticker_counts = (
                excel_df[excel_df["ticker"].notna() & (excel_df["ticker"] != "")]
                .groupby("ticker")["status"]
                .count()
                .sort_values(ascending=False)
                .head(20)
            )
            sector_counts = {}
            if "sector_tags" in excel_df.columns:
                import ast
                for tags_str in excel_df["sector_tags"].dropna():
                    try:
                        tags = ast.literal_eval(str(tags_str))
                        for t in tags:
                            sector_counts[t] = sector_counts.get(t, 0) + 1
                    except Exception:
                        pass

            summary = pd.DataFrame([
                {"metric": "Total rows",           "value": len(df)},
                {"metric": "Success (raw)",         "value": int((df["status"] == "raw").sum())},
                {"metric": "Errors",               "value": int((df["status"] == "error").sum())},
                {"metric": "Sources",              "value": excel_df["source"].nunique()},
                {"metric": "Tickers tagged",       "value": int(df["ticker"].notna().sum())},
                {"metric": "Ticker attribution %", "value": f"{100 * df['ticker'].notna().mean():.1f}%"},
                {"metric": "Run timestamp",        "value": ts},
            ])
            if quality_summary:
                quality_metrics = quality_summary.get("metrics", {})
                quality_gates = quality_summary.get("gates", {})
                summary = pd.concat(
                    [
                        summary,
                        pd.DataFrame(
                            [
                                {"metric": "Run degraded", "value": quality_summary.get("degraded", False)},
                                {"metric": "Non-google share", "value": quality_metrics.get("non_google_share")},
                                {"metric": "Google share", "value": quality_metrics.get("google_share")},
                                {"metric": "Fundamentals coverage", "value": quality_metrics.get("fundamentals_coverage")},
                                {"metric": "Raw success rate", "value": quality_metrics.get("raw_success_rate")},
                                {"metric": "Mean quality score", "value": quality_metrics.get("mean_quality_score")},
                                {"metric": "Gate non_google_share", "value": quality_gates.get("non_google_share")},
                                {"metric": "Gate fundamentals_coverage", "value": quality_gates.get("fundamentals_coverage")},
                                {"metric": "Gate raw_success", "value": quality_gates.get("raw_success")},
                                {"metric": "Gate mean_quality_score", "value": quality_gates.get("mean_quality_score")},
                                {"metric": "Gate google_share", "value": quality_gates.get("google_share")},
                            ]
                        ),
                    ],
                    ignore_index=True,
                )
            summary.to_excel(writer, index=False, sheet_name="summary")

            # Ticker breakdown sheet
            if not ticker_counts.empty:
                ticker_counts.reset_index().to_excel(writer, index=False, sheet_name="by_ticker")

            # Sector breakdown sheet
            if sector_counts:
                pd.DataFrame(
                    sorted(sector_counts.items(), key=lambda x: -x[1]),
                    columns=["sector", "article_count"]
                ).to_excel(writer, index=False, sheet_name="by_sector")

            for sheet_name in writer.sheets:
                ws = writer.sheets[sheet_name]
                for col in ws.columns:
                    max_len = max((len(str(c.value or "")) for c in col), default=10)
                    ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 60)

        print(f"Excel saved -> {excel_path}")
    except Exception as e:
        print(f"Excel export failed ({e}); CSV is still available.")

    # Terminal summary
    print("\n--- Summary by source ---")
    print(df.groupby(["source", "status"]).size().to_string())
    ticker_pct = 100 * df["ticker"].notna().mean()
    print(f"\nTicker attribution: {ticker_pct:.1f}% of all articles")
    if "sector_tags" in df.columns:
        tagged = df["sector_tags"].apply(lambda x: x != "[]" and bool(x)).sum()
        print(f"Sector tags present: {tagged} / {len(df)} articles")
    if report_paths:
        print(f"Quality report (latest) -> {report_paths['latest_json']}")


def _save_csv_fallback(rows: list[dict]):
    import csv
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = _OUTPUT_DIR / f"results_{ts}.csv"
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"CSV saved -> {path}")


# ─── Entry point ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    _registry_preview = _build_registry(include_optional=True)
    all_source_names  = list(_registry_preview.keys())
    default_sources   = [n for n in all_source_names if n not in OPTIONAL_SOURCES]

    parser = argparse.ArgumentParser(
        description="Local scraper test runner",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument(
        "--sources", nargs="+", metavar="SOURCE",
        help=f"Which spiders to run (space-separated).\nAvailable: {', '.join(all_source_names)}",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="Run every registered spider, including optional ones.",
    )
    parser.add_argument(
        "--include-optional", action="store_true",
        help="Include optional sources (sec_edgar, reddit, screener, trendlyne).",
    )
    parser.add_argument(
        "--limit", type=int, default=20,
        help="Max URLs to fetch per spider (default: 20).",
    )
    args = parser.parse_args()

    include_opt = args.all or args.include_optional
    if args.all:
        chosen = all_source_names
    elif args.sources:
        # Validate
        invalid = [s for s in args.sources if s not in all_source_names]
        if invalid:
            print(f"Unknown sources: {invalid}")
            print(f"Available: {', '.join(all_source_names)}")
            sys.exit(1)
        chosen = args.sources
    else:
        chosen = default_sources

    print(f"Spiders : {len(chosen)} selected  |  limit: {args.limit} URLs each")
    print(f"Output  : {_OUTPUT_DIR.resolve()}\n")

    asyncio.run(main(chosen, args.limit, include_optional=include_opt))
