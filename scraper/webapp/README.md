# invest-agent UX Dashboard

Hard-switch replacement for the Streamlit dashboard.

## Stack

- Backend: FastAPI (`webapp/backend/main.py`)
- Frontend: React + Vite + TypeScript (`webapp/frontend`)
- Data source: CSV files in `scraper/output/results_*.csv`
- Collaboration persistence:
  - `scraper/output/annotations.json`
  - `scraper/output/saved_views.json`

## Run Backend

From `D:\Main Project PF BLR\scraper`:

```bash
python -m pip install -r requirements.txt
python -m uvicorn webapp.backend.main:app --reload --host 127.0.0.1 --port 8000
```

## Run Frontend

From `D:\Main Project PF BLR\scraper\webapp\frontend`:

```bash
npm install
npm run dev
```

Open `http://127.0.0.1:5173`.

## API Endpoints

- `GET /api/runs`
- `GET /api/runs/{run_id}/overview`
- `GET /api/runs/{run_id}/articles`
- `GET /api/runs/{run_id}/articles/{url_hash}`
- `GET /api/runs/{run_id}/tickers/{ticker}`
- `GET /api/runs/{run_id}/source-health`
- `GET /api/runs/{run_id}/annotations`
- `PUT /api/runs/{run_id}/annotations/{url_hash}`
- `GET /api/saved-views`
- `PUT /api/saved-views/{name}`
- `DELETE /api/saved-views/{name}`

## Keyboard Shortcuts (Reader Tab)

- `j`: next article
- `k`: previous article
- `b`: toggle bookmark
- `/`: focus search
