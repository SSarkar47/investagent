import { Bookmark } from "lucide-react";
import type { Article } from "../types";

function relativeDate(value?: string | null): string {
  if (!value) return "N/A";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const diff = Date.now() - date.getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  return date.toLocaleDateString();
}

function StatusBadge({ status }: { status: string }) {
  const isOk = status.toLowerCase() === "raw";
  return (
    <span className={isOk ? "badge badge-success" : "badge badge-error"}>
      {status}
    </span>
  );
}

type Props = {
  article: Article;
  active: boolean;
  onSelect: () => void;
  onBookmark: () => void;
};

export function ArticleCard({ article, active, onSelect, onBookmark }: Props) {
  const isRead = article.annotation?.read_state === "read";
  const isBookmarked = article.annotation?.bookmarked ?? false;

  let cardClass = "article-card";
  if (active) cardClass += " active";
  else if (isBookmarked) cardClass += " bookmarked";
  else if (!isRead) cardClass += " unread";

  return (
    <div
      className={cardClass}
      onClick={onSelect}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect()}
      role="button"
      tabIndex={0}
    >
      <div className="article-card-top">
        <h4 className="article-card-headline">{article.header.headline}</h4>
        <button
          type="button"
          className={`article-bookmark-btn${isBookmarked ? " bookmarked" : ""}`}
          onClick={(e) => {
            e.stopPropagation();
            onBookmark();
          }}
          title={isBookmarked ? "Remove bookmark" : "Bookmark"}
        >
          <Bookmark size={14} fill={isBookmarked ? "currentColor" : "none"} />
        </button>
      </div>
      <div className="article-card-meta">
        {!isRead && <span className="article-read-dot" title="Unread" />}
        <span className="article-source">{article.header.source}</span>
        {article.header.ticker && (
          <span className="badge badge-accent">{article.header.ticker}</span>
        )}
        <StatusBadge status={article.header.status} />
        <span style={{ marginLeft: "auto" }}>{relativeDate(article.header.published_at)}</span>
      </div>
    </div>
  );
}
