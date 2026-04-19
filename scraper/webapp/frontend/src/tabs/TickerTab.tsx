import { Calendar, FileText, Tag } from "lucide-react";
import type { Article, TickerSnapshot } from "../types";

function formatDate(value?: string | null): string {
  if (!value) return "N/A";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString();
}

function formatFundamental(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return value.toLocaleString();
  if (typeof value === "string") return value || "—";
  if (Array.isArray(value)) return value.join(", ") || "—";
  return JSON.stringify(value);
}

function StatusBadge({ status }: { status: string }) {
  const isOk = status.toLowerCase() === "raw";
  return (
    <span className={isOk ? "badge badge-success" : "badge badge-error"}>{status}</span>
  );
}

type Props = {
  tickers: string[];
  activeTicker: string;
  snapshot: TickerSnapshot | null;
  onSelectTicker: (ticker: string) => void;
};

export function TickerTab({ tickers, activeTicker, snapshot, onSelectTicker }: Props) {
  const hasFundamentals =
    snapshot?.fundamentals && Object.keys(snapshot.fundamentals).length > 0;

  return (
    <div>
      {tickers.length === 0 ? (
        <div className="empty-state">
          <Tag size={32} />
          <p className="empty-state-text">No tickers found in this run.</p>
        </div>
      ) : (
        <>
          <div className="ticker-tabs">
            {tickers.map((ticker) => (
              <button
                key={ticker}
                type="button"
                className={`ticker-tab-btn${ticker === activeTicker ? " active" : ""}`}
                onClick={() => onSelectTicker(ticker)}
              >
                {ticker}
              </button>
            ))}
          </div>

          {snapshot ? (
            <>
              <div className="metrics-row" style={{ gridTemplateColumns: "repeat(3, 1fr)", marginBottom: 16 }}>
                <div className="metric-card">
                  <div className="metric-card-header">
                    <span className="metric-card-label">Articles</span>
                    <div className="metric-card-icon teal">
                      <FileText size={16} />
                    </div>
                  </div>
                  <div className="metric-card-value">{snapshot.article_count}</div>
                  <div className="metric-card-sub">{snapshot.raw_count} parsed ok</div>
                </div>

                <div className="metric-card">
                  <div className="metric-card-header">
                    <span className="metric-card-label">Latest Published</span>
                    <div className="metric-card-icon blue">
                      <Calendar size={16} />
                    </div>
                  </div>
                  <div className="metric-card-value" style={{ fontSize: 16 }}>
                    {snapshot.latest_published_at
                      ? new Date(snapshot.latest_published_at).toLocaleDateString()
                      : "N/A"}
                  </div>
                  <div className="metric-card-sub">
                    {snapshot.latest_published_at
                      ? new Date(snapshot.latest_published_at).toLocaleTimeString()
                      : ""}
                  </div>
                </div>

                <div className="metric-card">
                  <div className="metric-card-header">
                    <span className="metric-card-label">Ticker</span>
                    <div className="metric-card-icon purple">
                      <Tag size={16} />
                    </div>
                  </div>
                  <div className="metric-card-value" style={{ fontSize: 22 }}>
                    {snapshot.ticker}
                  </div>
                  <div className="metric-card-sub">active watchlist symbol</div>
                </div>
              </div>

              <div className="ticker-content">
                <div className="panel">
                  <h3 className="panel-title">Fundamentals</h3>
                  {hasFundamentals ? (
                    <div className="fundamentals-list">
                      {Object.entries(snapshot.fundamentals).map(([key, val]) => (
                        <div key={key} className="fundamental-row">
                          <span className="fundamental-key">{key}</span>
                          <span className="fundamental-val">{formatFundamental(val)}</span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="muted text-sm">No fundamentals data available for this ticker.</p>
                  )}
                </div>

                <div className="panel">
                  <h3 className="panel-title">
                    <FileText size={14} />
                    Recent Articles
                  </h3>
                  {snapshot.articles.length === 0 ? (
                    <p className="muted text-sm">No articles found.</p>
                  ) : (
                    snapshot.articles.map((article: Article) => (
                      <div key={article.url_hash} className="ticker-article-item">
                        <p className="ticker-article-headline">{article.header.headline}</p>
                        <div className="row">
                          <span className="text-sm" style={{ color: "var(--text-secondary)", fontWeight: 500 }}>
                            {article.header.source}
                          </span>
                          <StatusBadge status={article.header.status} />
                          <span className="text-sm muted">{formatDate(article.header.published_at)}</span>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </>
          ) : (
            <div className="empty-state" style={{ padding: 60 }}>
              <Tag size={32} />
              <p className="empty-state-text">Select a ticker above to view its data.</p>
            </div>
          )}
        </>
      )}
    </div>
  );
}
