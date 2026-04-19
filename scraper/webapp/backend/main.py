from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parents[2]
OUTPUT_DIR = BASE_DIR / "output"
ANNOTATIONS_PATH = OUTPUT_DIR / "annotations.json"
SAVED_VIEWS_PATH = OUTPUT_DIR / "saved_views.json"
ALLOWED_SORTS = {"published_at_desc", "published_at_asc", "scraped_at_desc", "scraped_at_asc"}


class RunSummary(BaseModel):
    run_id: str
    label: str
    filename: str
    row_count: int
    time_range: dict[str, str | None]


class OverviewResponse(BaseModel):
    run_id: str
    total_articles: int
    success_rate: float
    source_counts: dict[str, int]
    status_counts: dict[str, int]
    tickers_covered: int
    parser_versions: list[str]


class ReaderHeader(BaseModel):
    headline: str
    source: str
    ticker: str | None
    published_at: str | None
    status: str


class ReaderMeta(BaseModel):
    url: str
    parser_version: str
    http_status: str
    raw_html_location: str
    error_reason: str
    source_type: str
    data_as_of: str
    scraped_at: str


class ArticleModel(BaseModel):
    url_hash: str
    header: ReaderHeader
    body_blocks: list[str]
    meta: ReaderMeta
    annotation: dict[str, Any] = Field(default_factory=dict)


class ArticleListResponse(BaseModel):
    run_id: str
    total: int
    page: int
    page_size: int
    items: list[ArticleModel]
    facets: dict[str, list[str]]


class TickerResponse(BaseModel):
    run_id: str
    ticker: str
    article_count: int
    raw_count: int
    latest_published_at: str | None
    fundamentals: dict[str, Any]
    articles: list[ArticleModel]


class SourceHealthResponse(BaseModel):
    run_id: str
    summary: list[dict[str, Any]]
    error_breakdown: list[dict[str, Any]]
    http_status_distribution: list[dict[str, Any]]


class AnnotationUpdate(BaseModel):
    notes: str = ""
    tags: list[str] = Field(default_factory=list)
    bookmarked: bool = False
    read_state: str = "unread"


class SavedViewPayload(BaseModel):
    filters: dict[str, Any]


app = FastAPI(title="invest-agent UX Dashboard API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    return str(value)


def _safe_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        if value.tzinfo is None:
            value = value.tz_localize(UTC)
        return value.astimezone(UTC).isoformat()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat()
    text = _safe_text(value).strip()
    return text or None


def _parse_run_label(path: Path) -> str:
    # expected: results_YYYYMMDD_HHMMSS.csv
    stem_parts = path.stem.split("_")
    if len(stem_parts) < 3:
        return path.name
    date_part = stem_parts[-2]
    time_part = stem_parts[-1]
    if len(date_part) == 8 and len(time_part) == 6:
        return f"{date_part[0:4]}-{date_part[4:6]}-{date_part[6:8]} {time_part[0:2]}:{time_part[2:4]}:{time_part[4:6]}"
    return path.name


def _split_body_blocks(text: str) -> list[str]:
    cleaned = _safe_text(text).strip()
    if not cleaned:
        return []
    by_lines = [segment.strip() for segment in re.split(r"\n{2,}", cleaned) if segment.strip()]
    if by_lines:
        return by_lines
    return [segment.strip() for segment in re.split(r"(?<=[.!?])\s+", cleaned) if segment.strip()]


def _load_json_file(path: Path, default_value: Any) -> Any:
    if not path.exists():
        return default_value
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default_value


def _save_json_file(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")


def _get_run_files() -> list[Path]:
    return sorted(OUTPUT_DIR.glob("results_*.csv"), reverse=True)


def _run_id_from_path(path: Path) -> str:
    return path.stem


def _find_run_file(run_id: str) -> Path:
    target = OUTPUT_DIR / f"{run_id}.csv"
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return target


def _parse_sector_tags(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(t) for t in value if t]
    text = _safe_text(value).strip()
    if not text or text == "[]":
        return []
    try:
        import ast
        parsed = ast.literal_eval(text)
        if isinstance(parsed, list):
            return [str(t) for t in parsed if t]
    except Exception:
        pass
    return [t.strip() for t in text.strip("[]").split(",") if t.strip()]


@lru_cache(maxsize=32)
def _load_df(run_id: str) -> pd.DataFrame:
    path = _find_run_file(run_id)
    df = pd.read_csv(path, encoding="utf-8-sig")
    for col in ["published_at", "data_as_of", "scraped_at"]:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], utc=True, errors="coerce")
    for col in ["status", "source", "source_type", "ticker", "headline", "body_text", "url", "url_hash"]:
        if col in df.columns:
            df[col] = df[col].fillna("")
    # Parse sector_tags into Python lists stored as objects
    if "sector_tags" in df.columns:
        df["sector_tags_parsed"] = df["sector_tags"].apply(_parse_sector_tags)
    else:
        df["sector_tags_parsed"] = [[] for _ in range(len(df))]
    return df


def _get_annotations(run_id: str) -> dict[str, Any]:
    all_annotations = _load_json_file(ANNOTATIONS_PATH, {})
    run_annotations = all_annotations.get(run_id, {})
    return run_annotations if isinstance(run_annotations, dict) else {}


def _set_annotation(run_id: str, url_hash: str, payload: dict[str, Any]) -> dict[str, Any]:
    all_annotations = _load_json_file(ANNOTATIONS_PATH, {})
    if not isinstance(all_annotations, dict):
        all_annotations = {}
    run_annotations = all_annotations.get(run_id, {})
    if not isinstance(run_annotations, dict):
        run_annotations = {}
    run_annotations[url_hash] = payload
    all_annotations[run_id] = run_annotations
    _save_json_file(ANNOTATIONS_PATH, all_annotations)
    return payload


def _to_article(row: pd.Series, annotation: dict[str, Any] | None = None) -> ArticleModel:
    status = _safe_text(row.get("status")) or "unknown"
    headline = _safe_text(row.get("headline")) or "(untitled)"
    source = _safe_text(row.get("source")) or "unknown"
    ticker = _safe_text(row.get("ticker")).strip() or None

    return ArticleModel(
        url_hash=_safe_text(row.get("url_hash")),
        header=ReaderHeader(
            headline=headline,
            source=source,
            ticker=ticker,
            published_at=_safe_iso(row.get("published_at")),
            status=status,
        ),
        body_blocks=_split_body_blocks(_safe_text(row.get("body_text"))),
        meta=ReaderMeta(
            url=_safe_text(row.get("url")),
            parser_version=_safe_text(row.get("parser_version")),
            http_status=_safe_text(row.get("http_status")),
            raw_html_location=_safe_text(row.get("raw_html_location")),
            error_reason=_safe_text(row.get("error_reason")),
            source_type=_safe_text(row.get("source_type")),
            data_as_of=_safe_iso(row.get("data_as_of")) or "",
            scraped_at=_safe_iso(row.get("scraped_at")) or "",
        ),
        annotation=annotation or {},
    )


def _apply_filters(
    df: pd.DataFrame,
    source: list[str] | None,
    ticker: list[str] | None,
    status: str | None,
    source_type: list[str] | None,
    sector: list[str] | None,
    from_: datetime | None,
    to: datetime | None,
    q: str | None,
) -> pd.DataFrame:
    filtered = df.copy()
    if source:
        filtered = filtered[filtered["source"].isin(source)]
    if ticker:
        ticker_values = [item.strip().upper() for item in ticker]
        filtered = filtered[filtered["ticker"].str.upper().isin(ticker_values)]
    if status:
        filtered = filtered[filtered["status"].str.lower() == status.lower()]
    if source_type:
        filtered = filtered[filtered["source_type"].isin(source_type)]
    if sector:
        sector_lower = [s.lower() for s in sector]
        mask = filtered["sector_tags_parsed"].apply(
            lambda tags: any(t.lower() in sector_lower for t in tags)
        )
        filtered = filtered[mask]
    if from_ is not None and "published_at" in filtered.columns:
        filtered = filtered[filtered["published_at"] >= from_]
    if to is not None and "published_at" in filtered.columns:
        filtered = filtered[filtered["published_at"] <= to]
    if q:
        q_lower = q.lower().strip()
        mask = (
            filtered["headline"].str.lower().str.contains(q_lower, na=False)
            | filtered["body_text"].str.lower().str.contains(q_lower, na=False)
            | filtered["source"].str.lower().str.contains(q_lower, na=False)
            | filtered["ticker"].str.lower().str.contains(q_lower, na=False)
        )
        filtered = filtered[mask]
    return filtered


def _apply_sort(df: pd.DataFrame, sort: str) -> pd.DataFrame:
    sort = sort if sort in ALLOWED_SORTS else "published_at_desc"
    if sort == "published_at_asc":
        return df.sort_values("published_at", ascending=True, na_position="last")
    if sort == "scraped_at_desc":
        return df.sort_values("scraped_at", ascending=False, na_position="last")
    if sort == "scraped_at_asc":
        return df.sort_values("scraped_at", ascending=True, na_position="last")
    return df.sort_values("published_at", ascending=False, na_position="last")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/runs", response_model=list[RunSummary])
def list_runs() -> list[RunSummary]:
    run_items: list[RunSummary] = []
    for path in _get_run_files():
        run_id = _run_id_from_path(path)
        try:
            df = _load_df(run_id)
            min_time = _safe_iso(df["scraped_at"].min()) if "scraped_at" in df.columns else None
            max_time = _safe_iso(df["scraped_at"].max()) if "scraped_at" in df.columns else None
            run_items.append(
                RunSummary(
                    run_id=run_id,
                    label=_parse_run_label(path),
                    filename=path.name,
                    row_count=int(len(df)),
                    time_range={"from": min_time, "to": max_time},
                )
            )
        except Exception:
            run_items.append(
                RunSummary(
                    run_id=run_id,
                    label=_parse_run_label(path),
                    filename=path.name,
                    row_count=0,
                    time_range={"from": None, "to": None},
                )
            )
    return run_items


@app.get("/api/runs/{run_id}/overview", response_model=OverviewResponse)
def get_overview(run_id: str) -> OverviewResponse:
    df = _load_df(run_id)
    total = len(df)
    raw_count = int((df["status"].str.lower() == "raw").sum()) if "status" in df.columns else 0
    success_rate = (raw_count / total * 100.0) if total else 0.0

    source_counts = df["source"].value_counts().to_dict() if "source" in df.columns else {}
    status_counts = df["status"].value_counts().to_dict() if "status" in df.columns else {}
    tickers_covered = int(df["ticker"].replace("", pd.NA).dropna().nunique()) if "ticker" in df.columns else 0
    parser_versions = sorted(set(_safe_text(v) for v in df.get("parser_version", pd.Series(dtype="object")) if _safe_text(v)))

    return OverviewResponse(
        run_id=run_id,
        total_articles=int(total),
        success_rate=round(success_rate, 2),
        source_counts={str(k): int(v) for k, v in source_counts.items()},
        status_counts={str(k): int(v) for k, v in status_counts.items()},
        tickers_covered=tickers_covered,
        parser_versions=parser_versions,
    )


@app.get("/api/runs/{run_id}/articles", response_model=ArticleListResponse)
def get_articles(
    run_id: str,
    source: list[str] | None = Query(default=None),
    ticker: list[str] | None = Query(default=None),
    status: str | None = Query(default=None),
    source_type: list[str] | None = Query(default=None),
    sector: list[str] | None = Query(default=None),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    sort: str = Query(default="published_at_desc"),
) -> ArticleListResponse:
    df = _load_df(run_id)
    filtered = _apply_filters(df, source, ticker, status, source_type, sector, from_, to, q)
    filtered = _apply_sort(filtered, sort)

    total = len(filtered)
    start = (page - 1) * page_size
    end = start + page_size
    page_df = filtered.iloc[start:end]

    # Collect all sectors across filtered rows
    all_sectors: set[str] = set()
    for tags in filtered["sector_tags_parsed"]:
        all_sectors.update(tags)

    annotations = _get_annotations(run_id)
    items = [_to_article(row, annotations.get(_safe_text(row.get("url_hash")), {})) for _, row in page_df.iterrows()]
    facets = {
        "sources": sorted(v for v in filtered["source"].unique().tolist() if _safe_text(v)),
        "tickers": sorted(v for v in filtered["ticker"].unique().tolist() if _safe_text(v)),
        "statuses": sorted(v for v in filtered["status"].unique().tolist() if _safe_text(v)),
        "source_types": sorted(v for v in filtered["source_type"].unique().tolist() if _safe_text(v)),
        "sectors": sorted(all_sectors),
    }
    return ArticleListResponse(run_id=run_id, total=int(total), page=page, page_size=page_size, items=items, facets=facets)


@app.get("/api/runs/{run_id}/articles/{url_hash}", response_model=ArticleModel)
def get_article(run_id: str, url_hash: str) -> ArticleModel:
    df = _load_df(run_id)
    matches = df[df["url_hash"] == url_hash]
    if matches.empty:
        raise HTTPException(status_code=404, detail=f"Article not found: {url_hash}")
    annotations = _get_annotations(run_id)
    return _to_article(matches.iloc[0], annotations.get(url_hash, {}))


@app.get("/api/runs/{run_id}/tickers/{ticker}", response_model=TickerResponse)
def get_ticker_snapshot(run_id: str, ticker: str) -> TickerResponse:
    normalized_ticker = ticker.upper().strip()
    df = _load_df(run_id)
    ticker_df = df[df["ticker"].str.upper() == normalized_ticker]
    annotations = _get_annotations(run_id)

    fundamentals_df = ticker_df[ticker_df["source_type"] == "fundamentals"]
    fundamentals: dict[str, Any] = {}
    if not fundamentals_df.empty:
        raw_payload = _safe_text(fundamentals_df.iloc[0].get("body_text"))
        try:
            parsed = json.loads(raw_payload)
            fundamentals = parsed if isinstance(parsed, dict) else {"raw": raw_payload}
        except Exception:
            fundamentals = {"raw": raw_payload}

    articles_df = ticker_df[ticker_df["source_type"] != "fundamentals"]
    articles_df = _apply_sort(articles_df, "published_at_desc")
    article_models = [
        _to_article(row, annotations.get(_safe_text(row.get("url_hash")), {}))
        for _, row in articles_df.iterrows()
    ]

    latest_published = _safe_iso(articles_df["published_at"].max()) if not articles_df.empty else None
    raw_count = int((ticker_df["status"].str.lower() == "raw").sum()) if "status" in ticker_df.columns else 0
    return TickerResponse(
        run_id=run_id,
        ticker=normalized_ticker,
        article_count=int(len(ticker_df)),
        raw_count=raw_count,
        latest_published_at=latest_published,
        fundamentals=fundamentals,
        articles=article_models,
    )


@app.get("/api/runs/{run_id}/source-health", response_model=SourceHealthResponse)
def get_source_health(run_id: str) -> SourceHealthResponse:
    df = _load_df(run_id)
    grouped = df.groupby("source", dropna=False)

    summary_rows: list[dict[str, Any]] = []
    for source_name, group in grouped:
        total = len(group)
        raw = int((group["status"].str.lower() == "raw").sum())
        error = int((group["status"].str.lower() == "error").sum())
        success_rate = round((raw / total * 100.0) if total else 0.0, 2)
        parser_version = ", ".join(sorted(set(_safe_text(v) for v in group["parser_version"] if _safe_text(v))))
        summary_rows.append(
            {
                "source": _safe_text(source_name),
                "total": int(total),
                "raw": raw,
                "error": error,
                "success_rate_pct": success_rate,
                "last_scraped_at": _safe_iso(group["scraped_at"].max()),
                "parser_version": parser_version,
            }
        )

    error_rows: list[dict[str, Any]] = []
    error_df = df[df["status"].str.lower() == "error"]
    if not error_df.empty:
        grouped_errors = (
            error_df.groupby(["source", "error_reason"])
            .size()
            .reset_index(name="count")
            .sort_values("count", ascending=False)
        )
        error_rows = grouped_errors.to_dict(orient="records")

    http_rows: list[dict[str, Any]] = []
    if "http_status" in df.columns:
        http_df = (
            df.assign(http_status=df["http_status"].replace("", pd.NA).fillna("NA").astype(str))
            .groupby(["source", "http_status"])
            .size()
            .reset_index(name="count")
            .sort_values(["source", "count"], ascending=[True, False])
        )
        http_rows = http_df.to_dict(orient="records")

    return SourceHealthResponse(
        run_id=run_id,
        summary=summary_rows,
        error_breakdown=error_rows,
        http_status_distribution=http_rows,
    )


@app.get("/api/runs/{run_id}/sectors")
def get_sectors(run_id: str) -> dict[str, Any]:
    df = _load_df(run_id)
    sector_counts: dict[str, int] = {}
    sector_tickers: dict[str, set[str]] = {}

    for _, row in df.iterrows():
        tags = row.get("sector_tags_parsed", [])
        if not isinstance(tags, list):
            continue
        ticker_val = _safe_text(row.get("ticker")).strip()
        for tag in tags:
            tag = str(tag).strip()
            if not tag:
                continue
            sector_counts[tag] = sector_counts.get(tag, 0) + 1
            if ticker_val:
                sector_tickers.setdefault(tag, set()).add(ticker_val)

    breakdown = [
        {
            "sector": sector,
            "article_count": count,
            "top_tickers": sorted(sector_tickers.get(sector, set()))[:10],
        }
        for sector, count in sorted(sector_counts.items(), key=lambda x: -x[1])
    ]
    return {"run_id": run_id, "sectors": breakdown}


@app.get("/api/runs/{run_id}/annotations")
def get_annotations(run_id: str) -> dict[str, Any]:
    return {"run_id": run_id, "annotations": _get_annotations(run_id)}


@app.put("/api/runs/{run_id}/annotations/{url_hash}")
def put_annotation(run_id: str, url_hash: str, payload: AnnotationUpdate) -> dict[str, Any]:
    record = payload.model_dump()
    record["updated_at"] = datetime.now(tz=UTC).isoformat()
    _set_annotation(run_id, url_hash, record)
    return {"run_id": run_id, "url_hash": url_hash, "annotation": record}


@app.get("/api/saved-views")
def get_saved_views() -> dict[str, Any]:
    payload = _load_json_file(SAVED_VIEWS_PATH, {})
    if not isinstance(payload, dict):
        payload = {}
    return {"saved_views": payload}


@app.put("/api/saved-views/{name}")
def put_saved_view(name: str, payload: SavedViewPayload) -> dict[str, Any]:
    views = _load_json_file(SAVED_VIEWS_PATH, {})
    if not isinstance(views, dict):
        views = {}
    views[name] = {
        "filters": payload.filters,
        "updated_at": datetime.now(tz=UTC).isoformat(),
    }
    _save_json_file(SAVED_VIEWS_PATH, views)
    return {"name": name, "saved_view": views[name]}


@app.delete("/api/saved-views/{name}")
def delete_saved_view(name: str) -> dict[str, Any]:
    views = _load_json_file(SAVED_VIEWS_PATH, {})
    if not isinstance(views, dict):
        views = {}
    views.pop(name, None)
    _save_json_file(SAVED_VIEWS_PATH, views)
    return {"deleted": name}
