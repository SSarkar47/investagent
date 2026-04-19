import { BarChart2, CheckCircle, FileText, Layers, Tag } from "lucide-react";
import type { Overview } from "../types";

type Props = { overview: Overview };

export function OverviewTab({ overview }: Props) {
  const maxSourceCount = Math.max(...Object.values(overview.source_counts), 1);

  return (
    <div>
      <div className="metrics-row">
        <div className="metric-card">
          <div className="metric-card-header">
            <span className="metric-card-label">Total Articles</span>
            <div className="metric-card-icon teal">
              <FileText size={16} />
            </div>
          </div>
          <div className="metric-card-value">{overview.total_articles.toLocaleString()}</div>
          <div className="metric-card-sub">across all sources</div>
        </div>

        <div className="metric-card">
          <div className="metric-card-header">
            <span className="metric-card-label">Success Rate</span>
            <div className="metric-card-icon green">
              <CheckCircle size={16} />
            </div>
          </div>
          <div className="metric-card-value">{overview.success_rate.toFixed(1)}%</div>
          <div className="metric-card-sub">articles parsed successfully</div>
        </div>

        <div className="metric-card">
          <div className="metric-card-header">
            <span className="metric-card-label">Tickers Covered</span>
            <div className="metric-card-icon blue">
              <Tag size={16} />
            </div>
          </div>
          <div className="metric-card-value">{overview.tickers_covered}</div>
          <div className="metric-card-sub">unique tickers in this run</div>
        </div>

        <div className="metric-card">
          <div className="metric-card-header">
            <span className="metric-card-label">Parser Versions</span>
            <div className="metric-card-icon purple">
              <Layers size={16} />
            </div>
          </div>
          <div className="metric-card-value">{overview.parser_versions.length}</div>
          <div className="metric-card-sub">{overview.parser_versions.join(", ") || "—"}</div>
        </div>
      </div>

      <div className="overview-panels">
        <div className="panel">
          <h3 className="panel-title">
            <BarChart2 size={14} />
            Articles by Source
          </h3>
          <div className="bar-chart">
            {Object.entries(overview.source_counts)
              .sort(([, a], [, b]) => b - a)
              .map(([source, count]) => (
                <div key={source} className="bar-chart-row">
                  <span className="bar-chart-label" title={source}>{source}</span>
                  <div className="bar-chart-track">
                    <div
                      className="bar-chart-fill"
                      style={{ width: `${(count / maxSourceCount) * 100}%` }}
                    />
                  </div>
                  <span className="bar-chart-count">{count}</span>
                </div>
              ))}
          </div>
        </div>

        <div className="panel">
          <h3 className="panel-title">
            <CheckCircle size={14} />
            Status Distribution
          </h3>
          {Object.entries(overview.status_counts).map(([status, count]) => (
            <div key={status} className="kv-row">
              <span className="kv-row-label">
                <span className={status.toLowerCase() === "raw" ? "badge badge-success" : "badge badge-error"}>
                  {status}
                </span>
              </span>
              <span className="kv-row-value">{count.toLocaleString()}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
