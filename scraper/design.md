# UX Dashboard Design

## Purpose

This document describes the React + FastAPI dashboard that replaces the Streamlit UI for scraper result exploration.

Primary goals:

- Reader-first experience (article cards + full reader pane), not table-first browsing.
- CSV-backed local workflow (no database required).
- Collaboration features for a single user: notes, tags, bookmarks, read/unread, saved views.


## System Architecture

The dashboard is split into two local apps:

1. **Backend**: FastAPI
   - Path: `webapp/backend/main.py`
   - Responsibility: load CSV runs, normalize article payloads, expose filtering APIs, persist collaboration data.

2. **Frontend**: React + Vite + TypeScript
   - Path: `webapp/frontend`
   - Responsibility: UX shell, run selection, filtering, reader interactions, collaboration controls.

### Data Sources

- Scrape runs: `output/results_*.csv`
- Collaboration sidecars:
  - `output/annotations.json`
  - `output/saved_views.json`

No SQL/No external backend service is required for v1.


## Data Model

### Canonical Article Identifier

- `url_hash` is the article id across all reader and collaboration workflows.

### Normalized Reader Object

Each row is normalized into:

- `header`: `headline`, `source`, `ticker`, `published_at`, `status`
- `body_blocks`: paragraph array derived from `body_text` (double-newline split, sentence fallback)
- `meta`: `url`, `parser_version`, `http_status`, `raw_html_location`, `error_reason`, `source_type`, `data_as_of`, `scraped_at`
- `annotation`: `notes`, `tags`, `bookmarked`, `read_state`

### Null/NaN Safety

Backend converts missing/NaN values to safe strings/nulls before returning to UI to prevent rendering crashes.


## API Contract

Base URL: `http://127.0.0.1:8000/api`

- `GET /runs`
  - Lists runs newest-first with: `run_id`, label, filename, row_count, time_range.
- `GET /runs/{run_id}/overview`
  - High-level metrics: totals, success rate, source/status counts, ticker coverage, parser versions.
- `GET /runs/{run_id}/articles`
  - Filters:
    - `source[]`, `ticker[]`, `status`, `source_type[]`, `from`, `to`, `q`, `page`, `page_size`, `sort`
  - Returns paginated articles + facets.
- `GET /runs/{run_id}/articles/{url_hash}`
  - Full reader payload for a single article.
- `GET /runs/{run_id}/tickers/{ticker}`
  - Ticker snapshot with fundamentals + related articles.
- `GET /runs/{run_id}/source-health`
  - Reliability summary, error breakdown, HTTP status distribution.
- `GET /runs/{run_id}/annotations`
  - Returns annotation map by `url_hash`.
- `PUT /runs/{run_id}/annotations/{url_hash}`
  - Upserts annotation payload.
- `GET /saved-views`
  - Returns named saved filter sets.
- `PUT /saved-views/{name}`
  - Saves a named filter set.
- `DELETE /saved-views/{name}`
  - Removes a saved filter set.


## Frontend UX Design

## App Shell

- Top bar:
  - Run selector (manual)
  - Current run label and row count
- Navigation tabs:
  - `Overview`, `Reader`, `By Ticker`, `Source Health`
- Persistent filter bar:
  - Search, source multiselect, ticker multiselect, status, sort

## Reader Page (Primary Experience)

- Left panel:
  - Article cards with headline, source, ticker chip, timestamp, status badge, bookmark/read markers
  - Saved view controls (save/apply/delete)
- Right panel:
  - Full article reader
  - Metadata drawer
  - Notes/tags/bookmark/read-state editor

Keyboard shortcuts:

- `j` next article
- `k` previous article
- `b` toggle bookmark
- `/` focus search

## By Ticker

- Ticker tabs: `CDSL`, `IRCTC`, `ANGELONE`
- Metrics: count, raw count, latest published time
- Fundamentals JSON panel
- Ticker-specific article list

## Source Health

- Source reliability cards/table
- Error reason breakdown
- HTTP status distribution
- Drilldown action: open Reader pre-filtered to source errors


## Persistence Design

### Annotations (`output/annotations.json`)

Shape:

```json
{
  "results_YYYYMMDD_HHMMSS": {
    "url_hash_1": {
      "notes": "...",
      "tags": ["..."],
      "bookmarked": true,
      "read_state": "read",
      "updated_at": "..."
    }
  }
}
```

### Saved Views (`output/saved_views.json`)

Shape:

```json
{
  "my-view": {
    "filters": {
      "source": [],
      "ticker": [],
      "status": "raw",
      "source_type": [],
      "sort": "published_at_desc",
      "page": 1,
      "page_size": 25,
      "q": ""
    },
    "updated_at": "..."
  }
}
```


## Local Runbook

### Backend

From `scraper`:

```bash
python -m pip install -r requirements.txt
python -m uvicorn webapp.backend.main:app --reload --host 127.0.0.1 --port 8000
```

### Frontend

From `scraper/webapp/frontend`:

```bash
npm install
npm run dev
```

UI URL:

- Usually `http://127.0.0.1:5173`


## Test Strategy

### Backend

- File: `tests/test_webapp_api.py`
- Covers:
  - run listing + overview
  - article filters + single article retrieval
  - annotations + saved views persistence

Run:

```bash
python -m pytest -q tests/test_webapp_api.py
```

### Frontend

- File: `webapp/frontend/src/App.test.tsx`
- Covers:
  - app render + initial run load smoke behavior

Run:

```bash
npm run test
```


## Known Constraints

- This is a local single-user app (no auth/multi-user sync).
- CSV remains the system of record for scrape data.
- Collaboration sidecars are eventually consistent file writes (no locking/transactions).
- Frontend test execution may fail in restricted Windows environments due process spawn permissions (`EPERM`), even when app code is valid.


## Future Enhancements

- Add virtualized card list for very large runs.
- Add article compare mode between two runs.
- Add theme switch and typography presets.
- Add export/import for annotations/saved views.
