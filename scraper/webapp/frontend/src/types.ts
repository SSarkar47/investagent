export type RunSummary = {
  run_id: string;
  label: string;
  filename: string;
  row_count: number;
  time_range: { from: string | null; to: string | null };
};

export type Overview = {
  run_id: string;
  total_articles: number;
  success_rate: number;
  source_counts: Record<string, number>;
  status_counts: Record<string, number>;
  tickers_covered: number;
  parser_versions: string[];
};

export type Article = {
  url_hash: string;
  header: {
    headline: string;
    source: string;
    ticker: string | null;
    published_at: string | null;
    status: string;
  };
  body_blocks: string[];
  meta: {
    url: string;
    parser_version: string;
    http_status: string;
    raw_html_location: string;
    error_reason: string;
    source_type: string;
    data_as_of: string;
    scraped_at: string;
  };
  annotation: {
    notes?: string;
    tags?: string[];
    bookmarked?: boolean;
    read_state?: "read" | "unread";
  };
};

export type ArticleListResponse = {
  run_id: string;
  total: number;
  page: number;
  page_size: number;
  items: Article[];
  facets: {
    sources: string[];
    tickers: string[];
    statuses: string[];
    source_types: string[];
  };
};

export type TickerSnapshot = {
  run_id: string;
  ticker: string;
  article_count: number;
  raw_count: number;
  latest_published_at: string | null;
  fundamentals: Record<string, unknown>;
  articles: Article[];
};

export type SourceHealth = {
  run_id: string;
  summary: Array<{
    source: string;
    total: number;
    raw: number;
    error: number;
    success_rate_pct: number;
    last_scraped_at: string | null;
    parser_version: string;
  }>;
  error_breakdown: Array<{
    source: string;
    error_reason: string;
    count: number;
  }>;
  http_status_distribution: Array<{
    source: string;
    http_status: string;
    count: number;
  }>;
};

export type SavedViewsResponse = {
  saved_views: Record<string, { filters: Record<string, unknown>; updated_at: string }>;
};

export type ReaderFilters = {
  source: string[];
  ticker: string[];
  status?: string;
  source_type: string[];
  from?: string;
  to?: string;
  q?: string;
  sort: string;
  page: number;
  page_size: number;
};
