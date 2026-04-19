import { Bookmark, BookOpen, ChevronDown, ChevronLeft, ChevronRight, ExternalLink } from "lucide-react";
import { useState } from "react";
import { ArticleCard } from "../components/ArticleCard";
import { SkeletonCard } from "../components/Skeleton";
import { useToast } from "../components/Toast";
import { putAnnotation, putSavedView, deleteSavedView } from "../api";
import type { Article, ReaderFilters } from "../types";

function formatDate(value?: string | null): string {
  if (!value) return "N/A";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString();
}

type SavedViews = Record<string, { filters: ReaderFilters }>;

type Props = {
  runId: string;
  articleList: Article[];
  totalArticles: number;
  loading: boolean;
  selectedHash: string;
  selectedArticle: Article | null;
  filters: ReaderFilters;
  savedViews: SavedViews;
  onSelectHash: (hash: string) => void;
  onPageChange: (page: number) => void;
  onApplyView: (name: string) => void;
  onArticleUpdate: (article: Article) => void;
  onArticleListUpdate: (updater: (list: Article[]) => Article[]) => void;
  onViewsChange: (views: SavedViews) => void;
};

export function ReaderTab({
  runId,
  articleList,
  totalArticles,
  loading,
  selectedHash,
  selectedArticle,
  filters,
  savedViews,
  onSelectHash,
  onPageChange,
  onApplyView,
  onArticleUpdate,
  onArticleListUpdate,
  onViewsChange,
}: Props) {
  const { showToast } = useToast();
  const [saveViewName, setSaveViewName] = useState("");
  const [metaOpen, setMetaOpen] = useState(false);
  const [annotOpen, setAnnotOpen] = useState(true);

  const totalPages = Math.max(1, Math.ceil(totalArticles / filters.page_size));

  const persistAnnotation = async (partial: Partial<Article["annotation"]>) => {
    if (!selectedArticle || !runId) return;
    const updated = {
      notes: selectedArticle.annotation?.notes ?? "",
      tags: selectedArticle.annotation?.tags ?? [],
      bookmarked: selectedArticle.annotation?.bookmarked ?? false,
      read_state: selectedArticle.annotation?.read_state ?? "unread",
      ...partial,
    } as Article["annotation"];
    try {
      await putAnnotation(runId, selectedArticle.url_hash, updated);
      onArticleUpdate({ ...selectedArticle, annotation: updated });
      onArticleListUpdate((list) =>
        list.map((item) =>
          item.url_hash === selectedArticle.url_hash ? { ...item, annotation: updated } : item
        )
      );
      showToast("Saved", "success");
    } catch {
      showToast("Failed to save", "error");
    }
  };

  const handleBookmark = (article: Article) => {
    if (!runId) return;
    const updated = {
      ...article.annotation,
      bookmarked: !article.annotation?.bookmarked,
    };
    putAnnotation(runId, article.url_hash, updated).then(() => {
      onArticleListUpdate((list) =>
        list.map((item) =>
          item.url_hash === article.url_hash ? { ...item, annotation: updated } : item
        )
      );
      if (selectedArticle?.url_hash === article.url_hash) {
        onArticleUpdate({ ...article, annotation: updated });
      }
    });
  };

  const saveCurrentView = async () => {
    const name = saveViewName.trim();
    if (!name) return;
    try {
      await putSavedView(name, filters);
      onViewsChange({ ...savedViews, [name]: { filters } });
      setSaveViewName("");
      showToast(`View "${name}" saved`, "success");
    } catch {
      showToast("Failed to save view", "error");
    }
  };

  const removeView = async (name: string) => {
    await deleteSavedView(name);
    const next = { ...savedViews };
    delete next[name];
    onViewsChange(next);
  };

  return (
    <div className="reader-layout">
      {/* LEFT: article list */}
      <aside className="reader-list">
        <div className="reader-list-header">
          <div className="saved-views-row">
            <input
              value={saveViewName}
              onChange={(e) => setSaveViewName(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && saveCurrentView()}
              placeholder="Save current view as…"
            />
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={saveCurrentView}
              disabled={!saveViewName.trim()}
            >
              Save
            </button>
          </div>
          {Object.keys(savedViews).length > 0 && (
            <div className="saved-view-chips">
              {Object.keys(savedViews).map((name) => (
                <div key={name} className="chip-group">
                  <button
                    type="button"
                    className="chip-btn"
                    onClick={() => onApplyView(name)}
                    title={`Apply view: ${name}`}
                  >
                    {name}
                  </button>
                  <button
                    type="button"
                    className="chip-remove-btn"
                    onClick={() => removeView(name)}
                    title="Remove view"
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="reader-count">
          {loading
            ? "Loading…"
            : `Showing ${articleList.length} of ${totalArticles.toLocaleString()} articles`}
        </div>

        <div className="reader-articles">
          {loading
            ? Array.from({ length: 6 }).map((_, i) => <SkeletonCard key={i} />)
            : articleList.map((article) => (
                <ArticleCard
                  key={article.url_hash}
                  article={article}
                  active={article.url_hash === selectedHash}
                  onSelect={() => {
                    onSelectHash(article.url_hash);
                    if (article.annotation?.read_state !== "read") {
                      persistAnnotation({ read_state: "read" });
                    }
                  }}
                  onBookmark={() => handleBookmark(article)}
                />
              ))}
        </div>

        {totalPages > 1 && (
          <div className="reader-pagination">
            <span className="pagination-info">
              Page {filters.page} of {totalPages}
            </span>
            <div className="pagination-controls">
              <button
                type="button"
                className="btn-icon"
                onClick={() => onPageChange(filters.page - 1)}
                disabled={filters.page <= 1}
                title="Previous page"
              >
                <ChevronLeft size={15} />
              </button>
              <button
                type="button"
                className="btn-icon"
                onClick={() => onPageChange(filters.page + 1)}
                disabled={filters.page >= totalPages}
                title="Next page"
              >
                <ChevronRight size={15} />
              </button>
            </div>
          </div>
        )}
      </aside>

      {/* RIGHT: reader pane */}
      <main className="reader-pane">
        {selectedArticle ? (
          <div className="reader-pane-inner">
            <div className="reader-article-header">
              <h2>{selectedArticle.header.headline}</h2>
              <div className="reader-article-meta">
                <span style={{ fontWeight: 600 }}>{selectedArticle.header.source}</span>
                {selectedArticle.header.ticker && (
                  <>
                    <span className="divider">·</span>
                    <span className="badge badge-accent">{selectedArticle.header.ticker}</span>
                  </>
                )}
                <span className="divider">·</span>
                <span className={selectedArticle.header.status.toLowerCase() === "raw" ? "badge badge-success" : "badge badge-error"}>
                  {selectedArticle.header.status}
                </span>
                <span className="divider">·</span>
                <span>{formatDate(selectedArticle.header.published_at)}</span>
                {selectedArticle.meta.url && (
                  <>
                    <span className="divider">·</span>
                    <a
                      href={selectedArticle.meta.url}
                      target="_blank"
                      rel="noreferrer"
                      style={{ display: "inline-flex", alignItems: "center", gap: 4, color: "var(--accent)", textDecoration: "none", fontSize: 12 }}
                    >
                      Source <ExternalLink size={11} />
                    </a>
                  </>
                )}
              </div>
            </div>

            <div className="reader-body">
              {selectedArticle.body_blocks.length ? (
                selectedArticle.body_blocks.map((block, i) => (
                  <p key={`${selectedArticle.url_hash}-${i}`}>{block}</p>
                ))
              ) : (
                <p className="muted">No readable body available for this article.</p>
              )}
            </div>

            <hr className="reader-divider" />

            {/* Metadata collapsible */}
            <div className="collapsible">
              <button
                type="button"
                className={`collapsible-trigger${metaOpen ? " open" : ""}`}
                onClick={() => setMetaOpen((v) => !v)}
              >
                <span>Metadata</span>
                <ChevronDown size={14} />
              </button>
              {metaOpen && (
                <div className="collapsible-body">
                  <div className="kv-row">
                    <span className="kv-row-label">Source type</span>
                    <span className="kv-row-value">{selectedArticle.meta.source_type || "—"}</span>
                  </div>
                  <div className="kv-row">
                    <span className="kv-row-label">HTTP status</span>
                    <span className="kv-row-value">{selectedArticle.meta.http_status || "—"}</span>
                  </div>
                  <div className="kv-row">
                    <span className="kv-row-label">Parser version</span>
                    <span className="kv-row-value">{selectedArticle.meta.parser_version || "—"}</span>
                  </div>
                  <div className="kv-row">
                    <span className="kv-row-label">Scraped at</span>
                    <span className="kv-row-value">{formatDate(selectedArticle.meta.scraped_at)}</span>
                  </div>
                  {selectedArticle.meta.error_reason && (
                    <div className="kv-row">
                      <span className="kv-row-label">Error reason</span>
                      <span className="kv-row-value" style={{ color: "var(--error)" }}>
                        {selectedArticle.meta.error_reason}
                      </span>
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Annotation collapsible */}
            <div className="collapsible">
              <button
                type="button"
                className={`collapsible-trigger${annotOpen ? " open" : ""}`}
                onClick={() => setAnnotOpen((v) => !v)}
              >
                <span>Notes &amp; Tags</span>
                <ChevronDown size={14} />
              </button>
              {annotOpen && (
                <div className="collapsible-body">
                  <textarea
                    className="annotation-textarea"
                    value={selectedArticle.annotation?.notes ?? ""}
                    onChange={(e) => persistAnnotation({ notes: e.target.value })}
                    placeholder="Write your notes here…"
                  />
                  <input
                    className="annotation-tags-input"
                    value={(selectedArticle.annotation?.tags ?? []).join(", ")}
                    onChange={(e) =>
                      persistAnnotation({
                        tags: e.target.value
                          .split(",")
                          .map((t) => t.trim())
                          .filter(Boolean),
                      })
                    }
                    placeholder="Add tags, comma-separated"
                  />
                  <div className="annotation-actions">
                    <button
                      type="button"
                      className={`btn btn-sm ${selectedArticle.annotation?.bookmarked ? "btn-ghost-accent" : "btn-ghost"}`}
                      onClick={() =>
                        persistAnnotation({ bookmarked: !selectedArticle.annotation?.bookmarked })
                      }
                    >
                      <Bookmark size={13} fill={selectedArticle.annotation?.bookmarked ? "currentColor" : "none"} />
                      {selectedArticle.annotation?.bookmarked ? "Bookmarked" : "Bookmark"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() =>
                        persistAnnotation({
                          read_state:
                            selectedArticle.annotation?.read_state === "read" ? "unread" : "read",
                        })
                      }
                    >
                      <BookOpen size={13} />
                      Mark as{" "}
                      {selectedArticle.annotation?.read_state === "read" ? "Unread" : "Read"}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="empty-state" style={{ height: "100%" }}>
            <BookOpen size={40} />
            <p className="empty-state-text">
              Select an article from the list to start reading.
              <br />
              <span className="text-sm muted">Use j/k to navigate, b to bookmark, / to search.</span>
            </p>
          </div>
        )}
      </main>
    </div>
  );
}
