import json
from pathlib import Path
from unittest.mock import patch

from config.watchlist import WatchlistEntry
from utils.quality import (
    apply_body_quality_rules,
    apply_fundamentals_contract,
    apply_fundamentals_fallback,
    compute_quality_summary,
    enforce_google_caps,
    write_quality_reports,
)


def _row(**overrides):
    base = {
        "status": "raw",
        "source": "moneycontrol",
        "source_type": "news",
        "headline": "CDSL posts strong quarterly growth",
        "body_text": "Paragraph one with enough detail.\n\nParagraph two with useful context and numbers.",
        "author": None,
        "ticker": "CDSL",
        "published_at": "2026-04-18T10:00:00+00:00",
        "data_as_of": "2026-04-18T10:00:00+00:00",
        "scraped_at": "2026-04-18T12:00:00+00:00",
        "url": "https://example.com/article",
        "url_hash": "u1",
        "content_hash": "c1",
        "http_status": 200,
        "error_reason": None,
        "raw_html_location": None,
        "parser_version": "test:v1.0",
        "sector_tags": ["financials"],
    }
    base.update(overrides)
    return base


def _watchlist():
    return [
        WatchlistEntry(symbol="CDSL", bse_code="532488", company_name="CDSL", sector="financials"),
        WatchlistEntry(symbol="IRCTC", bse_code="542830", company_name="IRCTC", sector="travel"),
    ]


def _fundamentals_payload(ticker: str, as_of: str = "2026-04-18T10:00:00+00:00"):
    return {
        "ticker": ticker,
        "name": ticker,
        "sector": "financials",
        "market_cap": 1000.0,
        "price": 100.0,
        "pe_ratio": 25.0,
        "pb_ratio": 4.0,
        "revenue_ttm": 500.0,
        "net_income_ttm": 120.0,
        "roe": 0.18,
        "debt_to_equity": 0.05,
        "data_as_of": as_of,
    }


class _MemoryParent:
    def mkdir(self, parents: bool = False, exist_ok: bool = False):
        return None


class _MemoryPath:
    def __init__(self, initial_text: str | None = None):
        self._text = initial_text
        self.parent = _MemoryParent()

    def exists(self) -> bool:
        return self._text is not None

    def read_text(self, encoding: str = "utf-8") -> str:
        return self._text or ""

    def write_text(self, value: str, encoding: str = "utf-8") -> int:
        self._text = value
        return len(value)


def test_apply_body_quality_rules_rejects_low_content():
    rows = [_row(body_text="single short line", content_hash="cx")]
    out = apply_body_quality_rules(rows, min_body_len=120, min_paragraphs=2)
    assert out[0]["status"] == "error"
    assert out[0]["error_reason"] == "quality_reject:low_content_length"


def test_enforce_google_caps_limits_google_share():
    watchlist = _watchlist()
    rows = [
        _row(url_hash="n1", content_hash="n1", source="moneycontrol", ticker="CDSL"),
        _row(url_hash="n2", content_hash="n2", source="moneycontrol", ticker="CDSL"),
        _row(url_hash="n3", content_hash="n3", source="et_markets", ticker="CDSL"),
        _row(url_hash="n4", content_hash="n4", source="livemint", ticker="CDSL"),
        _row(url_hash="n5", content_hash="n5", source="et_markets", ticker="IRCTC"),
        _row(url_hash="n6", content_hash="n6", source="livemint", ticker="IRCTC"),
        _row(url_hash="g1", content_hash="g1", source="google_news", ticker="CDSL"),
        _row(url_hash="g2", content_hash="g2", source="google_news", ticker="CDSL"),
        _row(url_hash="g3", content_hash="g3", source="google_news", ticker="IRCTC"),
    ]
    out = enforce_google_caps(rows, watchlist)
    kept_google = [r for r in out if r["source"] == "google_news" and r["status"] == "raw"]
    rejected_google = [r for r in out if r["source"] == "google_news" and r["status"] == "error"]
    assert len(kept_google) <= 1
    assert len(rejected_google) >= 2
    assert all(r["error_reason"] == "quality_reject:google_cap_exceeded" for r in rejected_google)


def test_apply_fundamentals_contract_downgrades_missing_fields():
    payload = {"ticker": "CDSL", "name": "CDSL"}
    rows = [
        _row(
            source_type="fundamentals",
            source="yfinance",
            ticker="CDSL",
            body_text=json.dumps(payload),
            content_hash="f1",
        )
    ]
    out = apply_fundamentals_contract(rows)
    assert out[0]["status"] == "error"
    assert out[0]["error_reason"].startswith("fundamentals_missing_fields:")


def test_apply_fundamentals_fallback_uses_cache():
    watchlist = _watchlist()
    cached = {"IRCTC": _fundamentals_payload("IRCTC")}
    cache_path = _MemoryPath(initial_text=json.dumps(cached))

    rows = [
        _row(
            source_type="fundamentals",
            source="yfinance",
            ticker="CDSL",
            body_text=json.dumps(_fundamentals_payload("CDSL")),
            content_hash="f2",
        )
    ]
    out, updated_cache = apply_fundamentals_fallback(rows, watchlist, cache_path, stale_days=7)
    irctc_rows = [r for r in out if r.get("ticker") == "IRCTC" and r.get("source") == "fundamentals_cache"]
    assert len(irctc_rows) == 1
    assert irctc_rows[0]["status"] == "raw"
    assert updated_cache.get("CDSL") is not None
    assert cache_path.exists()


def test_compute_quality_summary_and_reports():
    watchlist = _watchlist()
    rows = [
        _row(url_hash="n1", content_hash="n1", source="moneycontrol", ticker="CDSL"),
        _row(url_hash="g1", content_hash="g1", source="google_news", ticker="CDSL"),
        _row(
            source_type="fundamentals",
            source="yfinance",
            ticker="CDSL",
            body_text=json.dumps(_fundamentals_payload("CDSL")),
            content_hash="f3",
        ),
    ]
    summary = compute_quality_summary(rows, watchlist)
    assert summary["metrics"]["google_share"] >= 0
    assert summary["degraded"] is True

    written_paths: set[str] = set()

    def _fake_write_text(self, text: str, encoding: str = "utf-8"):
        written_paths.add(str(self))
        return len(text)

    with patch("pathlib.Path.mkdir", return_value=None):
        with patch("pathlib.Path.write_text", _fake_write_text):
            paths = write_quality_reports(Path("virtual_output"), "20260419_120000", summary)

    assert "json" in paths and "markdown" in paths
    assert any("20260419_120000_quality.json" in p for p in written_paths)
