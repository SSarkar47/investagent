import type {
  Article,
  ArticleListResponse,
  Overview,
  ReaderFilters,
  RunSummary,
  SavedViewsResponse,
  SourceHealth,
  TickerSnapshot
} from "./types";

const API_BASE = "http://127.0.0.1:8000/api";

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Request failed: ${response.status}`);
  }
  return (await response.json()) as T;
}

export function getRuns(): Promise<RunSummary[]> {
  return fetchJson<RunSummary[]>("/runs");
}

export function getOverview(runId: string): Promise<Overview> {
  return fetchJson<Overview>(`/runs/${runId}/overview`);
}

export function getArticles(runId: string, filters: ReaderFilters): Promise<ArticleListResponse> {
  const params = new URLSearchParams();
  filters.source.forEach((value) => params.append("source", value));
  filters.ticker.forEach((value) => params.append("ticker", value));
  filters.source_type.forEach((value) => params.append("source_type", value));
  if (filters.status) params.set("status", filters.status);
  if (filters.from) params.set("from", filters.from);
  if (filters.to) params.set("to", filters.to);
  if (filters.q) params.set("q", filters.q);
  params.set("sort", filters.sort);
  params.set("page", String(filters.page));
  params.set("page_size", String(filters.page_size));
  return fetchJson<ArticleListResponse>(`/runs/${runId}/articles?${params.toString()}`);
}

export function getArticle(runId: string, urlHash: string): Promise<Article> {
  return fetchJson<Article>(`/runs/${runId}/articles/${urlHash}`);
}

export function getTickerSnapshot(runId: string, ticker: string): Promise<TickerSnapshot> {
  return fetchJson<TickerSnapshot>(`/runs/${runId}/tickers/${ticker}`);
}

export function getSourceHealth(runId: string): Promise<SourceHealth> {
  return fetchJson<SourceHealth>(`/runs/${runId}/source-health`);
}

export function getAnnotations(runId: string): Promise<{ annotations: Record<string, Article["annotation"]> }> {
  return fetchJson(`/runs/${runId}/annotations`);
}

export function putAnnotation(runId: string, urlHash: string, annotation: Article["annotation"]): Promise<void> {
  return fetchJson(`/runs/${runId}/annotations/${urlHash}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      notes: annotation.notes ?? "",
      tags: annotation.tags ?? [],
      bookmarked: annotation.bookmarked ?? false,
      read_state: annotation.read_state ?? "unread"
    })
  }).then(() => undefined);
}

export function getSavedViews(): Promise<SavedViewsResponse> {
  return fetchJson<SavedViewsResponse>("/saved-views");
}

export function putSavedView(name: string, filters: ReaderFilters): Promise<void> {
  return fetchJson(`/saved-views/${encodeURIComponent(name)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filters })
  }).then(() => undefined);
}

export function deleteSavedView(name: string): Promise<void> {
  return fetchJson(`/saved-views/${encodeURIComponent(name)}`, { method: "DELETE" }).then(() => undefined);
}
