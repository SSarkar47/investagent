import { Activity, AlertTriangle, Globe } from "lucide-react";
import { colorClass, ProgressBar } from "../components/ProgressBar";
import type { SourceHealth } from "../types";

type Props = {
  health: SourceHealth;
  onOpenErrors: (source: string) => void;
};

export function HealthTab({ health, onOpenErrors }: Props) {
  return (
    <div>
      <div className="health-grid">
        <div className="panel" style={{ gridColumn: "1 / -1" }}>
          <h3 className="panel-title">
            <Activity size={14} />
            Source Reliability
          </h3>
          {health.summary.map((row) => {
            const cls = colorClass(row.success_rate_pct);
            return (
              <div key={row.source} className={`health-source-row ${cls}`}>
                <div className="health-source-header">
                  <div>
                    <div className="health-source-name">{row.source}</div>
                    <div className="health-source-stats">
                      <span>{row.total} total</span>
                      <span>·</span>
                      <span style={{ color: "var(--success)" }}>{row.raw} ok</span>
                      <span>·</span>
                      <span style={{ color: "var(--error)" }}>{row.error} errors</span>
                      {row.parser_version && (
                        <>
                          <span>·</span>
                          <span className="badge badge-neutral">{row.parser_version}</span>
                        </>
                      )}
                    </div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <span className={`health-source-rate ${cls}`}>
                      {row.success_rate_pct.toFixed(0)}%
                    </span>
                    {row.error > 0 && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => onOpenErrors(row.source)}
                      >
                        View errors
                      </button>
                    )}
                  </div>
                </div>
                <ProgressBar value={row.success_rate_pct} size="md" />
              </div>
            );
          })}
        </div>

        <div className="panel">
          <h3 className="panel-title">
            <AlertTriangle size={14} />
            Error Breakdown
          </h3>
          {health.error_breakdown.length === 0 ? (
            <p className="muted text-sm">No errors recorded.</p>
          ) : (
            health.error_breakdown.map((row, i) => (
              <div key={`${row.source}-${row.error_reason}-${i}`} className="kv-row">
                <span className="kv-row-label">
                  <strong>{row.source}</strong>
                  {row.error_reason ? ` · ${row.error_reason}` : " · unknown"}
                </span>
                <span className="kv-row-value">{row.count}</span>
              </div>
            ))
          )}
        </div>

        <div className="panel">
          <h3 className="panel-title">
            <Globe size={14} />
            HTTP Status Distribution
          </h3>
          {health.http_status_distribution.length === 0 ? (
            <p className="muted text-sm">No data.</p>
          ) : (
            health.http_status_distribution.map((row, i) => {
              const status = String(row.http_status);
              const isOk = status.startsWith("2");
              const isRedirect = status.startsWith("3");
              const badgeClass = isOk ? "badge-success" : isRedirect ? "badge-neutral" : "badge-error";
              return (
                <div key={`${row.source}-${row.http_status}-${i}`} className="kv-row">
                  <span className="kv-row-label">
                    <strong>{row.source}</strong>
                    {" · "}
                    <span className={`badge ${badgeClass}`}>{row.http_status || "N/A"}</span>
                  </span>
                  <span className="kv-row-value">{row.count}</span>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
