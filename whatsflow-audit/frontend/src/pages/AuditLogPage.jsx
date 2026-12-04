/**
 * Immutable Audit Log Feed Page for compliance and operator action review.
 * [Part: Immutable Audit & Compliance Console View]
 */

// Import useState for filtering audit entries by action type.
import { useState } from "react";

// Import useQuery to fetch immutable AuditLog records from Django DRF.
import { useQuery } from "@tanstack/react-query";

// Import Link to jump directly from an audit event to its owning WorkflowRun timeline.
import { Link } from "react-router-dom";

// Import AuditLog API fetcher.
import { fetchAuditLogs } from "../api/client";

// Import shared timestamp formatter.
import { formatTimestamp } from "../utils/workflowConstants";

/**
 * Render filterable append-only AuditLog feed scoped by selected tenant.
 * [Part: Immutable Audit Log UI]
 */
export function AuditLogPage({ selectedTenant }) {
  // Filter state for isolating specific audit actions (e.g., manual_retry_triggered, duplicate_ignored).
  const [actionFilter, setActionFilter] = useState("");

  // Fetch audit logs from `/api/v1/audit-logs/` with 10s live refresh.
  const auditQuery = useQuery({
    queryKey: ["audit-logs", selectedTenant, actionFilter],
    queryFn: () => fetchAuditLogs({ tenant__slug: selectedTenant, action: actionFilter }),
    refetchInterval: 10000,
  });

  // Extract paginated results safely.
  const logs = auditQuery.data?.results || [];

  return (
    <div>
      {/* Page Header & Action Filter */}
      <div className="page-header">
        <div>
          <h1 className="page-title">Immutable Audit Log</h1>
          <p className="page-subtitle">
            Append-only history of webhook ingestions, duplicate blocks, auto-retries, stalls, and manual recoveries
          </p>
        </div>

        <select
          className="select"
          value={actionFilter}
          onChange={(e) => setActionFilter(e.target.value)}
        >
          <option value="">All Audit Actions</option>
          <option value="webhook_ingested">webhook_ingested</option>
          <option value="duplicate_ignored">duplicate_ignored</option>
          <option value="auto_retry_scheduled">auto_retry_scheduled</option>
          <option value="retries_exhausted">retries_exhausted</option>
          <option value="step_failed">step_failed</option>
          <option value="delivery_failed">delivery_failed</option>
          <option value="marked_stalled">marked_stalled</option>
          <option value="manual_retry_triggered">manual_retry_triggered</option>
          <option value="redirect_clicked">redirect_clicked</option>
          <option value="alert_dispatched">alert_dispatched</option>
        </select>
      </div>

      {/* Audit Entries Table */}
      <div className="card">
        {auditQuery.isLoading ? (
          <div>Loading audit entries...</div>
        ) : auditQuery.isError ? (
          <div>Error loading audit log: {auditQuery.error.message}</div>
        ) : logs.length === 0 ? (
          <div style={{ color: "var(--text-secondary)", padding: "20px 0" }}>No audit records found.</div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Timestamp</th>
                  <th>Tenant</th>
                  <th>Actor</th>
                  <th>Action</th>
                  <th>Transition</th>
                  <th>Details</th>
                  <th>Workflow</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((entry) => (
                  <tr key={entry.id}>
                    <td style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      {formatTimestamp(entry.created_at)}
                    </td>
                    <td className="mono">{entry.tenant_slug}</td>
                    <td className="mono">{entry.actor}</td>
                    <td>
                      <span className="badge badge-info">{entry.action}</span>
                    </td>
                    <td className="mono">
                      {entry.from_status || "—"} &rarr; {entry.to_status || "—"}
                    </td>
                    <td className="mono" style={{ maxWidth: 320, color: "var(--text-secondary)" }}>
                      {JSON.stringify(entry.details)}
                    </td>
                    <td>
                      {entry.workflow_run ? (
                        <Link to={`/workflows/${entry.workflow_run}`} className="btn btn-secondary">
                          Inspect
                        </Link>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
