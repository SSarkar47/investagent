from __future__ import annotations

import json
import math
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from config.watchlist import WatchlistEntry

GOOGLE_SOURCE_NAME = "google_news"
PRIMARY_TRUST_SOURCES = {
    "moneycontrol",
    "et_markets",
    "business_standard",
    "livemint",
    "ndtv_profit",
    "hindu_businessline",
    "financial_express",
    "cnbctv18",
    "reuters_india",
    "yahoo_finance",
    "nse_announcements",
    "bse_announcements",
    "sebi",
    "rbi",
    "nse_fii_dii",
    "mospi",
}
REQUIRED_FUNDAMENTALS_FIELDS = [
    "name",
    "sector",
    "market_cap",
    "price",
    "pe_ratio",
    "pb_ratio",
    "data_as_of",
]


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _count_paragraphs(text: str) -> int:
    if not text:
        return 0
    parts = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    if parts:
        return len(parts)
    sentence_parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    return max(1, min(len(sentence_parts), 20))


def assess_body_quality(row: dict, min_body_len: int = 40, min_paragraphs: int = 1) -> tuple[bool, str]:
    source_type = _safe_text(row.get("source_type")).lower()
    if source_type in ("fundamentals", "macro"):
        return True, ""

    body_text = _safe_text(row.get("body_text"))
    headline = _safe_text(row.get("headline"))
    normalized_body = re.sub(r"\s+", " ", body_text).strip().lower()
    normalized_headline = re.sub(r"\s+", " ", headline).strip().lower()

    if len(body_text) < min_body_len:
        return False, "quality_reject:low_content_length"
    paragraph_count = _count_paragraphs(body_text)
    if paragraph_count < min_paragraphs:
        return False, "quality_reject:insufficient_paragraphs"
    if normalized_headline and normalized_body == normalized_headline:
        return False, "quality_reject:headline_only_body"
    if re.search(r"\b(subscribe|newsletter|download app|all rights reserved|also read|read more)\b", normalized_body):
        # allow as long as there is enough original body beyond boilerplate
        alpha_chars = len(re.sub(r"[^a-z]", "", normalized_body))
        if alpha_chars < 150:
            return False, "quality_reject:boilerplate_only"
    return True, ""


def score_row(row: dict, duplicate_penalty: bool = False) -> float:
    status = _safe_text(row.get("status")).lower()
    if status != "raw":
        return 0.0

    source = _safe_text(row.get("source"))
    source_type = _safe_text(row.get("source_type")).lower()
    body_text = _safe_text(row.get("body_text"))
    body_len = len(body_text)
    paragraphs = _count_paragraphs(body_text)

    score = 20.0
    if source in PRIMARY_TRUST_SOURCES:
        score += 20.0
    elif source == GOOGLE_SOURCE_NAME:
        score += 8.0
    else:
        score += 12.0

    if source_type == "fundamentals":
        score += 20.0
    if source_type in {"filing", "macro"}:
        score += 10.0

    score += min(25.0, body_len / 80.0)
    score += min(15.0, paragraphs * 4.0)

    if duplicate_penalty:
        score -= 25.0

    return max(0.0, min(100.0, round(score, 2)))


def enforce_google_caps(rows: list[dict], watchlist: list[WatchlistEntry]) -> list[dict]:
    if not rows:
        return rows

    watchlist_symbols = {w.symbol for w in watchlist}
    working = [r.copy() for r in rows]

    # Sort google rows by quality descending so best survive caps.
    for row in working:
        row["_quality_score"] = score_row(row)

    google_rows = [
        r for r in working
        if _safe_text(r.get("source")) == GOOGLE_SOURCE_NAME
        and _safe_text(r.get("source_type")).lower() == "news"
        and _safe_text(r.get("status")).lower() == "raw"
    ]
    non_google_raw_count = sum(
        1 for r in working
        if _safe_text(r.get("source")) != GOOGLE_SOURCE_NAME and _safe_text(r.get("status")).lower() == "raw"
    )
    max_google_global = int(non_google_raw_count / 3) if non_google_raw_count > 0 else 0

    allowed_google_hashes: set[str] = set()
    by_ticker: dict[str, list[dict]] = {}
    for row in google_rows:
        ticker = _safe_text(row.get("ticker"))
        by_ticker.setdefault(ticker, []).append(row)

    non_google_news_by_ticker: dict[str, int] = {}
    for symbol in watchlist_symbols:
        non_google_news_by_ticker[symbol] = sum(
            1
            for r in working
            if _safe_text(r.get("source")) != GOOGLE_SOURCE_NAME
            and _safe_text(r.get("source_type")).lower() == "news"
            and _safe_text(r.get("status")).lower() == "raw"
            and _safe_text(r.get("ticker")) == symbol
        )

    for ticker, items in by_ticker.items():
        items_sorted = sorted(items, key=lambda r: r.get("_quality_score", 0), reverse=True)
        non_google_ticker_count = non_google_news_by_ticker.get(ticker, 0)
        cap_by_ratio = int(math.floor(non_google_ticker_count * 0.4286))
        # Require at least 5 non-google rows for generous Google allowance.
        if non_google_ticker_count < 5:
            cap_by_ratio = min(cap_by_ratio, 1)
        cap_by_ratio = max(0, cap_by_ratio)

        for row in items_sorted[:cap_by_ratio]:
            allowed_google_hashes.add(_safe_text(row.get("url_hash")))

    # Apply global cap after per-ticker cap.
    allowed_google_rows = [r for r in google_rows if _safe_text(r.get("url_hash")) in allowed_google_hashes]
    allowed_google_rows = sorted(allowed_google_rows, key=lambda r: r.get("_quality_score", 0), reverse=True)[:max_google_global]
    allowed_global_hashes = {_safe_text(r.get("url_hash")) for r in allowed_google_rows}

    for row in working:
        if (
            _safe_text(row.get("source")) == GOOGLE_SOURCE_NAME
            and _safe_text(row.get("source_type")).lower() == "news"
            and _safe_text(row.get("status")).lower() == "raw"
            and _safe_text(row.get("url_hash")) not in allowed_global_hashes
        ):
            row["status"] = "error"
            row["error_reason"] = "quality_reject:google_cap_exceeded"

    for row in working:
        row.pop("_quality_score", None)
    return working


def validate_fundamentals_payload(payload: dict) -> list[str]:
    missing: list[str] = []
    for field in REQUIRED_FUNDAMENTALS_FIELDS:
        value = payload.get(field)
        if value is None:
            missing.append(field)
        elif isinstance(value, str) and not value.strip():
            missing.append(field)
    return missing


def apply_fundamentals_contract(rows: list[dict]) -> list[dict]:
    working = [r.copy() for r in rows]
    for row in working:
        if _safe_text(row.get("source_type")).lower() != "fundamentals":
            continue
        if _safe_text(row.get("status")).lower() != "raw":
            continue
        body = _safe_text(row.get("body_text"))
        try:
            payload = json.loads(body) if body else {}
        except Exception:
            row["status"] = "error"
            row["error_reason"] = "fundamentals_invalid_json"
            continue
        if not isinstance(payload, dict):
            row["status"] = "error"
            row["error_reason"] = "fundamentals_invalid_payload"
            continue
        missing = validate_fundamentals_payload(payload)
        if missing:
            row["status"] = "error"
            row["error_reason"] = f"fundamentals_missing_fields:{','.join(missing)}"
    return working


def _parse_datetime(value: Any) -> datetime | None:
    text = _safe_text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except Exception:
        return None


def apply_fundamentals_fallback(
    rows: list[dict],
    watchlist: list[WatchlistEntry],
    cache_path: Path,
    stale_days: int = 7,
) -> tuple[list[dict], dict]:
    working = [r.copy() for r in rows]
    cache = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
            if not isinstance(cache, dict):
                cache = {}
        except Exception:
            cache = {}

    now = datetime.now(tz=UTC)
    valid_fundamentals_by_ticker: dict[str, dict] = {}
    for row in working:
        if _safe_text(row.get("source_type")).lower() != "fundamentals":
            continue
        if _safe_text(row.get("status")).lower() != "raw":
            continue
        ticker = _safe_text(row.get("ticker"))
        if not ticker:
            continue
        try:
            payload = json.loads(_safe_text(row.get("body_text")))
            if isinstance(payload, dict):
                valid_fundamentals_by_ticker[ticker] = payload
                cache[ticker] = payload
        except Exception:
            continue

    for entry in watchlist:
        ticker = entry.symbol
        if ticker in valid_fundamentals_by_ticker:
            continue
        cached_payload = cache.get(ticker)
        if isinstance(cached_payload, dict):
            data_as_of = _parse_datetime(cached_payload.get("data_as_of"))
            stale = False
            if data_as_of is not None and now - data_as_of > timedelta(days=stale_days):
                stale = True
            payload = dict(cached_payload)
            payload["stale"] = stale
            working.append(
                {
                    "status": "raw",
                    "source": "fundamentals_cache",
                    "source_type": "fundamentals",
                    "headline": f"{ticker} fundamentals snapshot (cache fallback)",
                    "body_text": json.dumps(payload, ensure_ascii=True),
                    "author": None,
                    "ticker": ticker,
                    "published_at": payload.get("data_as_of"),
                    "data_as_of": payload.get("data_as_of"),
                    "url": f"cache://fundamentals/{ticker}",
                    "url_hash": f"cache_fundamentals_{ticker}",
                    "content_hash": None,
                    "http_status": 200,
                    "error_reason": "fallback_cache",
                    "raw_html_location": None,
                    "parser_version": "fundamentals_cache:v1.0",
                    "sector_tags": [entry.sector] if entry.sector else [],
                }
            )
        # No cache entry — silently skip; don't pollute output with phantom rows

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, ensure_ascii=True, indent=2), encoding="utf-8")
    return working, cache


def apply_body_quality_rules(rows: list[dict], min_body_len: int = 120, min_paragraphs: int = 2) -> list[dict]:
    working = [r.copy() for r in rows]
    for row in working:
        if _safe_text(row.get("status")).lower() != "raw":
            continue
        source_type = _safe_text(row.get("source_type")).lower()
        if source_type not in {"news", "filing", "macro", "social"}:
            continue
        ok, reason = assess_body_quality(row, min_body_len=min_body_len, min_paragraphs=min_paragraphs)
        if not ok:
            row["status"] = "error"
            row["error_reason"] = reason
    return working


def compute_quality_summary(rows: list[dict], watchlist: list[WatchlistEntry], targets: dict[str, float] | None = None) -> dict[str, Any]:
    if targets is None:
        targets = {
            "non_google_share": 0.70,
            "fundamentals_coverage": 1.0,
            "raw_success": 0.75,
            "mean_quality_score": 50.0,
            "google_share": 0.25,
        }

    scored_rows = []
    content_hash_seen: set[str] = set()
    for row in rows:
        duplicate_penalty = False
        c_hash = _safe_text(row.get("content_hash"))
        if c_hash:
            if c_hash in content_hash_seen:
                duplicate_penalty = True
            else:
                content_hash_seen.add(c_hash)
        quality_score = score_row(row, duplicate_penalty=duplicate_penalty)
        copied = dict(row)
        copied["quality_score"] = quality_score
        scored_rows.append(copied)

    total = len(scored_rows)
    raw_rows = [r for r in scored_rows if _safe_text(r.get("status")).lower() == "raw"]
    raw_count = len(raw_rows)
    google_raw = [r for r in raw_rows if _safe_text(r.get("source")) == GOOGLE_SOURCE_NAME]
    non_google_raw = [r for r in raw_rows if _safe_text(r.get("source")) != GOOGLE_SOURCE_NAME]

    watchlist_symbols = {w.symbol for w in watchlist}
    fundamentals_raw_tickers = {
        _safe_text(r.get("ticker"))
        for r in raw_rows
        if _safe_text(r.get("source_type")).lower() == "fundamentals" and _safe_text(r.get("ticker"))
    }
    fundamentals_coverage = (
        len(fundamentals_raw_tickers & watchlist_symbols) / len(watchlist_symbols)
        if watchlist_symbols
        else 1.0
    )

    non_google_share = (len(non_google_raw) / raw_count) if raw_count else 0.0
    google_share = (len(google_raw) / raw_count) if raw_count else 0.0
    raw_success = (raw_count / total) if total else 0.0
    mean_quality_score = sum(r.get("quality_score", 0) for r in raw_rows) / raw_count if raw_count else 0.0

    gates = {
        "non_google_share": non_google_share >= targets["non_google_share"],
        "fundamentals_coverage": fundamentals_coverage >= targets["fundamentals_coverage"],
        "raw_success": raw_success >= targets["raw_success"],
        "mean_quality_score": mean_quality_score >= targets["mean_quality_score"],
        "google_share": google_share <= targets["google_share"],
    }
    degraded = not all(gates.values())

    by_source: dict[str, dict[str, Any]] = {}
    for row in scored_rows:
        source = _safe_text(row.get("source"))
        status = _safe_text(row.get("status")).lower() or "unknown"
        by_source.setdefault(source, {"total": 0, "raw": 0, "error": 0, "mean_quality_score": 0.0})
        by_source[source]["total"] += 1
        if status == "raw":
            by_source[source]["raw"] += 1
        else:
            by_source[source]["error"] += 1
    for source, stats in by_source.items():
        source_scores = [r["quality_score"] for r in scored_rows if _safe_text(r.get("source")) == source and _safe_text(r.get("status")).lower() == "raw"]
        stats["mean_quality_score"] = round(sum(source_scores) / len(source_scores), 2) if source_scores else 0.0

    by_ticker: dict[str, dict[str, Any]] = {}
    for row in scored_rows:
        ticker = _safe_text(row.get("ticker"))
        if not ticker:
            continue
        by_ticker.setdefault(ticker, {"total": 0, "raw": 0, "google_raw": 0})
        by_ticker[ticker]["total"] += 1
        if _safe_text(row.get("status")).lower() == "raw":
            by_ticker[ticker]["raw"] += 1
            if _safe_text(row.get("source")) == GOOGLE_SOURCE_NAME:
                by_ticker[ticker]["google_raw"] += 1

    top_errors: dict[str, int] = {}
    for row in scored_rows:
        reason = _safe_text(row.get("error_reason"))
        if not reason:
            continue
        top_errors[reason] = top_errors.get(reason, 0) + 1
    top_error_list = sorted(top_errors.items(), key=lambda x: x[1], reverse=True)[:10]

    return {
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "totals": {
            "rows": total,
            "raw_rows": raw_count,
            "google_raw_rows": len(google_raw),
            "non_google_raw_rows": len(non_google_raw),
        },
        "metrics": {
            "non_google_share": round(non_google_share, 4),
            "google_share": round(google_share, 4),
            "fundamentals_coverage": round(fundamentals_coverage, 4),
            "raw_success_rate": round(raw_success, 4),
            "mean_quality_score": round(mean_quality_score, 2),
        },
        "targets": targets,
        "gates": gates,
        "degraded": degraded,
        "by_source": by_source,
        "by_ticker": by_ticker,
        "top_errors": [{"error_reason": reason, "count": count} for reason, count in top_error_list],
        "rows_with_scores": scored_rows,
    }


def write_quality_reports(output_dir: Path, run_id: str, quality_summary: dict[str, Any]) -> dict[str, str]:
    reports_dir = output_dir / "quality_reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    json_path = reports_dir / f"{run_id}_quality.json"
    latest_path = reports_dir / "latest_quality.json"
    markdown_path = reports_dir / f"{run_id}_quality.md"

    json_path.write_text(json.dumps(quality_summary, ensure_ascii=True, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(quality_summary, ensure_ascii=True, indent=2), encoding="utf-8")

    gates = quality_summary.get("gates", {})
    gate_lines = "\n".join([f"- {name}: {'PASS' if ok else 'FAIL'}" for name, ok in gates.items()])
    metrics = quality_summary.get("metrics", {})
    markdown = "\n".join(
        [
            f"# Run Quality Report: {run_id}",
            "",
            f"- Generated: {quality_summary.get('generated_at')}",
            f"- Degraded: {quality_summary.get('degraded')}",
            "",
            "## Metrics",
            *(f"- {k}: {v}" for k, v in metrics.items()),
            "",
            "## Gates",
            gate_lines or "- none",
            "",
            "## Top Errors",
            *(f"- {item['error_reason']}: {item['count']}" for item in quality_summary.get("top_errors", [])),
        ]
    )
    markdown_path.write_text(markdown, encoding="utf-8")
    return {
        "json": str(json_path),
        "latest_json": str(latest_path),
        "markdown": str(markdown_path),
    }
