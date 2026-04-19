import { Activity, BarChart2, BookOpen, Tag, TrendingUp } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import {
  getArticle,
  getArticles,
  getOverview,
  getRuns,
  getSavedViews,
  getSourceHealth,
  getTickerSnapshot,
} from "./api";
import { MultiSelect } from "./components/MultiSelect";
import { ToastProvider } from "./components/Toast";
import { HealthTab } from "./tabs/HealthTab";
import { OverviewTab } from "./tabs/OverviewTab";
import { ReaderTab } from "./tabs/ReaderTab";
import { TickerTab } from "./tabs/TickerTab";
import type { Article, Overview, ReaderFilters, RunSummary, SourceHealth, TickerSnapshot } from "./types";

type TabName = "Overview" | "Reader" | "By Ticker" | "Source Health";

const defaultFilters: ReaderFilters = {
  source: [],
  ticker: [],
  source_type: [],
  sort: "published_at_desc",
  page: 1,
  page_size: 25,
  q: "",
};

const TABS: { name: TabName; icon: React.ReactNode }[] = [
  { name: "Overview",       icon: <BarChart2 size={14} /> },
  { name: "Reader",         icon: <BookOpen size={14} /> },
  { name: "By Ticker",      icon: <Tag size={14} /> },
  { name: "Source Health",  icon: <Activity size={14} /> },
];

type SavedViews = Record<string, { filters: ReaderFilters }>;

function App() {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [runId, setRunId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<TabName>("Reader");

  const [overview, setOverview] = useState<Overview | null>(null);
  const [health, setHealth] = useState<SourceHealth | null>(null);

  const [filters, setFilters] = useState<ReaderFilters>(defaultFilters);
  const [savedViews, setSavedViews] = useState<SavedViews>({});

  const [articleList, setArticleList] = useState<Article[]>([]);
  const [totalArticles, setTotalArticles] = useState(0);
  const [loadingArticles, setLoadingArticles] = useState(false);
  const [facets, setFacets] = useState<{
    sources: string[];
    tickers: string[];
    statuses: string[];
    source_types: string[];
  }>({ sources: [], tickers: [], statuses: [], source_types: [] });

  const [selectedHash, setSelectedHash] = useState<string>("");
  const [selectedArticle, setSelectedArticle] = useState<Article | null>(null);

  const [tickerTab, setTickerTab] = useState<string>("");
  const [tickerSnapshot, setTickerSnapshot] = useState<TickerSnapshot | null>(null);

  const selectedRun = useMemo(() => runs.find((r) => r.run_id === runId), [runs, runId]);

  /* ── Load runs on mount ── */
  useEffect(() => {
    getRuns().then((items) => {
      setRuns(items);
      if (items.length && !runId) setRunId(items[0].run_id);
    });
  }, [runId]);

  /* ── Load per-run data ── */
  useEffect(() => {
    if (!runId) return;
    getOverview(runId).then(setOverview);
    getSourceHealth(runId).then(setHealth);
    getSavedViews().then((payload) => {
      const parsed: SavedViews = {};
      Object.entries(payload.saved_views || {}).forEach(([name, item]) => {
        parsed[name] = { filters: item.filters as ReaderFilters };
      });
      setSavedViews(parsed);
    });
  }, [runId]);

  /* ── Load article list ── */
  useEffect(() => {
    if (!runId) return;
    setLoadingArticles(true);
    getArticles(runId, filters)
      .then((payload) => {
        setArticleList(payload.items);
        setTotalArticles(payload.total);
        setFacets(payload.facets);
        if (payload.items.length && !selectedHash) {
          setSelectedHash(payload.items[0].url_hash);
        }
      })
      .finally(() => setLoadingArticles(false));
  }, [runId, filters, selectedHash]);

  /* ── Load selected article ── */
  useEffect(() => {
    if (!runId || !selectedHash) return;
    getArticle(runId, selectedHash).then(setSelectedArticle);
  }, [runId, selectedHash]);

  /* ── Load ticker snapshot ── */
  useEffect(() => {
    if (!runId || !tickerTab) return;
    getTickerSnapshot(runId, tickerTab).then(setTickerSnapshot);
  }, [runId, tickerTab]);

  /* ── Set default ticker when facets load ── */
  useEffect(() => {
    if (facets.tickers.length && !tickerTab) {
      setTickerTab(facets.tickers[0]);
    }
  }, [facets.tickers, tickerTab]);

  /* ── Keyboard shortcuts ── */
  useEffect(() => {
    const handle = (e: KeyboardEvent) => {
      if (activeTab !== "Reader") return;
      if (e.key === "/" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {
        e.preventDefault();
        document.getElementById("search-input")?.focus();
      }
      if (!articleList.length) return;
      const idx = articleList.findIndex((a) => a.url_hash === selectedHash);
      if (e.key === "j") {
        const next = articleList[Math.min(idx + 1, articleList.length - 1)];
        if (next) setSelectedHash(next.url_hash);
      }
      if (e.key === "k") {
        const prev = articleList[Math.max(idx - 1, 0)];
        if (prev) setSelectedHash(prev.url_hash);
      }
      if (e.key === "b" && selectedArticle) {
        const annotation = { ...selectedArticle.annotation, bookmarked: !selectedArticle.annotation?.bookmarked };
        setSelectedArticle({ ...selectedArticle, annotation });
        setArticleList((list) =>
          list.map((item) => (item.url_hash === selectedArticle.url_hash ? { ...item, annotation } : item))
        );
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [activeTab, articleList, selectedArticle, selectedHash]);

  const updateFilter = <K extends keyof ReaderFilters>(key: K, value: ReaderFilters[K]) =>
    setFilters((prev) => ({ ...prev, [key]: value, page: 1 }));

  return (
    <ToastProvider>
      <div className="app-shell">
        {/* ── Topbar ── */}
        <header className="topbar">
          <div className="topbar-brand">
            <span className="topbar-icon">
              <TrendingUp size={22} />
            </span>
            <div>
              <div className="topbar-wordmark">invest-agent</div>
              <div className="topbar-sub">Research dashboard</div>
            </div>
          </div>

          <div className="topbar-right">
            {selectedRun && (
              <span style={{ fontSize: 12, color: "var(--sidebar-muted)" }}>
                {selectedRun.row_count.toLocaleString()} rows
              </span>
            )}
            <div className="run-selector">
              <span className="run-selector-label">Run</span>
              <select value={runId} onChange={(e) => setRunId(e.target.value)}>
                {runs.map((run) => (
                  <option key={run.run_id} value={run.run_id}>
                    {run.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </header>

        {/* ── Tab nav ── */}
        <nav className="tab-nav">
          {TABS.map(({ name, icon }) => (
            <button
              key={name}
              type="button"
              className={`tab${name === activeTab ? " active" : ""}`}
              onClick={() => setActiveTab(name)}
            >
              {icon}
              {name}
            </button>
          ))}
        </nav>

        {/* ── Filter bar (Reader only) ── */}
        {activeTab === "Reader" && (
          <div style={{ padding: "12px 20px 0", maxWidth: 1440, margin: "0 auto", width: "100%" }}>
            <div className="filter-bar">
              <div className="filter-search">
                <svg className="filter-search-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/></svg>
                <input
                  id="search-input"
                  value={filters.q ?? ""}
                  onChange={(e) => updateFilter("q", e.target.value)}
                  placeholder="Search headline, body, source, ticker… (press /)"
                />
              </div>
              <div className="filter-controls">
                <MultiSelect
                  label="Sources"
                  options={facets.sources}
                  selected={filters.source}
                  onChange={(v) => updateFilter("source", v)}
                />
                <MultiSelect
                  label="Tickers"
                  options={facets.tickers}
                  selected={filters.ticker}
                  onChange={(v) => updateFilter("ticker", v)}
                />
                <MultiSelect
                  label="Types"
                  options={facets.source_types}
                  selected={filters.source_type}
                  onChange={(v) => updateFilter("source_type", v)}
                />
                <select
                  className="filter-select-native"
                  value={filters.status ?? ""}
                  onChange={(e) => updateFilter("status", e.target.value || undefined)}
                >
                  <option value="">All statuses</option>
                  {facets.statuses.map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
                <select
                  className="filter-select-native"
                  value={filters.sort}
                  onChange={(e) => updateFilter("sort", e.target.value)}
                >
                  <option value="published_at_desc">Newest first</option>
                  <option value="published_at_asc">Oldest first</option>
                  <option value="scraped_at_desc">Latest scraped</option>
                  <option value="scraped_at_asc">Earliest scraped</option>
                </select>
              </div>
            </div>
          </div>
        )}

        {/* ── Page body ── */}
        <div className="page-body">
          {activeTab === "Overview" && overview && (
            <OverviewTab overview={overview} />
          )}

          {activeTab === "Reader" && (
            <ReaderTab
              runId={runId}
              articleList={articleList}
              totalArticles={totalArticles}
              loading={loadingArticles}
              selectedHash={selectedHash}
              selectedArticle={selectedArticle}
              filters={filters}
              savedViews={savedViews}
              onSelectHash={setSelectedHash}
              onPageChange={(page) => setFilters((prev) => ({ ...prev, page }))}
              onApplyView={(name) => {
                const view = savedViews[name];
                if (view) setFilters({ ...view.filters, page: 1 });
              }}
              onArticleUpdate={setSelectedArticle}
              onArticleListUpdate={setArticleList}
              onViewsChange={setSavedViews}
            />
          )}

          {activeTab === "By Ticker" && (
            <TickerTab
              tickers={facets.tickers}
              activeTicker={tickerTab}
              snapshot={tickerSnapshot}
              onSelectTicker={(ticker) => {
                setTickerTab(ticker);
                setTickerSnapshot(null);
              }}
            />
          )}

          {activeTab === "Source Health" && health && (
            <HealthTab
              health={health}
              onOpenErrors={(source) => {
                setActiveTab("Reader");
                setFilters((prev) => ({ ...prev, source: [source], status: "error", page: 1 }));
              }}
            />
          )}
        </div>
      </div>
    </ToastProvider>
  );
}

export default App;
