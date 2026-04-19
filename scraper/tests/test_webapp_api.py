from __future__ import annotations

import json
from pathlib import Path
import shutil

import pandas as pd
from fastapi.testclient import TestClient

from webapp.backend import main as backend


def _write_sample_run(output_dir: Path) -> str:
    output_dir.mkdir(parents=True, exist_ok=True)
    run_id = "results_20260418_221500"
    df = pd.DataFrame(
        [
            {
                "status": "raw",
                "source": "google_news",
                "source_type": "news",
                "headline": "CDSL quarterly update",
                "body_text": "Paragraph one.\n\nParagraph two.",
                "author": "",
                "ticker": "CDSL",
                "published_at": "2026-04-18T10:00:00+00:00",
                "data_as_of": "2026-04-18T10:00:00+00:00",
                "scraped_at": "2026-04-18T10:05:00+00:00",
                "url": "https://example.com/a",
                "url_hash": "hash-a",
                "content_hash": "content-a",
                "http_status": 200,
                "error_reason": "",
                "raw_html_location": "google_news/2026/04/18/hash-a.html",
                "parser_version": "google_news_spider:v1.0",
                "sector_tags": "[]",
            },
            {
                "status": "error",
                "source": "nse_announcements",
                "source_type": "filing",
                "headline": "Announcement missing details",
                "body_text": "",
                "author": "",
                "ticker": "IRCTC",
                "published_at": "2026-04-18T11:00:00+00:00",
                "data_as_of": "2026-04-18T11:00:00+00:00",
                "scraped_at": "2026-04-18T11:05:00+00:00",
                "url": "https://example.com/b",
                "url_hash": "hash-b",
                "content_hash": "content-b",
                "http_status": 403,
                "error_reason": "http_error:403",
                "raw_html_location": "nse_announcements/2026/04/18/hash-b.html",
                "parser_version": "nse_announcements_spider:v1.0",
                "sector_tags": "[]",
            },
        ]
    )
    df.to_csv(output_dir / f"{run_id}.csv", index=False, encoding="utf-8-sig")
    return run_id


def _build_client() -> tuple[TestClient, str]:
    output_dir = Path("output") / "_api_test_tmp"
    if output_dir.exists():
        shutil.rmtree(output_dir, ignore_errors=True)
    run_id = _write_sample_run(output_dir)
    backend.OUTPUT_DIR = output_dir
    backend.ANNOTATIONS_PATH = output_dir / "annotations.json"
    backend.SAVED_VIEWS_PATH = output_dir / "saved_views.json"
    backend._load_df.cache_clear()
    return TestClient(backend.app), run_id


def test_list_runs_and_overview():
    client, run_id = _build_client()
    runs_resp = client.get("/api/runs")
    assert runs_resp.status_code == 200
    runs = runs_resp.json()
    assert runs and runs[0]["run_id"] == run_id

    overview_resp = client.get(f"/api/runs/{run_id}/overview")
    assert overview_resp.status_code == 200
    overview = overview_resp.json()
    assert overview["total_articles"] == 2
    assert overview["tickers_covered"] == 2


def test_articles_filters_and_detail():
    client, run_id = _build_client()
    resp = client.get(f"/api/runs/{run_id}/articles", params={"ticker": "CDSL", "status": "raw"})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["total"] == 1
    assert payload["items"][0]["url_hash"] == "hash-a"

    detail_resp = client.get(f"/api/runs/{run_id}/articles/hash-a")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["body_blocks"] == ["Paragraph one.", "Paragraph two."]


def test_annotations_and_saved_views():
    client, run_id = _build_client()

    ann_resp = client.put(
        f"/api/runs/{run_id}/annotations/hash-a",
        json={"notes": "important", "tags": ["earnings"], "bookmarked": True, "read_state": "read"},
    )
    assert ann_resp.status_code == 200
    get_ann = client.get(f"/api/runs/{run_id}/annotations")
    assert get_ann.status_code == 200
    assert get_ann.json()["annotations"]["hash-a"]["bookmarked"] is True

    save_resp = client.put("/api/saved-views/my-view", json={"filters": {"status": "raw"}})
    assert save_resp.status_code == 200
    views_resp = client.get("/api/saved-views")
    assert views_resp.status_code == 200
    assert "my-view" in views_resp.json()["saved_views"]

    delete_resp = client.delete("/api/saved-views/my-view")
    assert delete_resp.status_code == 200
