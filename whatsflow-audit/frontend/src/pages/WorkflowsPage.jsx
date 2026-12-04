/**
 * Filterable, searchable, paginated Workflows & Failures Queue Page.
 * [Part: Failure Dashboard & Workflow Triage Table]
 */

// Import useState for filter and pagination state inside WorkflowsPage.
import { useState } from "react";

// Import useQuery to fetch paginated workflow runs from Django DRF.
import { useQuery } from "@tanstack/react-query";

// Import Link to navigate into individual WorkflowRun timeline details.
import { Link } from "react-router-dom";

// Import workflows API fetcher.
import { fetchWorkflows } from "../api/client";

// Import shared StatusBadge component and step/timestamp utilities.
import { StatusBadge } from "../components/StatusBadge";
import { ORDERED_STEPS, STEP_LABELS, formatTimestamp } from "../utils/workflowConstants";

/**
 * Render filterable Workflows table (optionally defaulting to failed/stalled failure triage mode).
 * [Part: Workflows & Failure Queue]
 */
export function WorkflowsPage({ selectedTenant, failuresOnly = false }) {
  // Status filter state; defaults to 'failed' when opened from Failures & Stalled nav item.
  const [statusFilter, setStatusFilter] = useState(failuresOnly ? "failed" : "");
  // Step filter state to isolate drops at a specific pipeline stage.
  const [stepFilter, setStepFilter] = useState("");
  // Search text state filtering by guest phone, name, inbound text, or error code.
  const [searchText, setSearchText] = useState("");
  // Current pagination page number.
  const [page, setPage] = useState(1);

  // Query DRF `/api/v1/workflows/` whenever filters or tenant scope change.
  const workflowsQuery = useQuery({
    queryKey: ["workflows", selectedTenant, statusFilter, stepFilter, searchText, page],
    queryFn: () =>
      fetchWorkflows({
        tenant__slug: selectedTenant,
        status: statusFilter,
        current_step: stepFilter,
        search: searchText,
        page,
      }),
    refetchInterval: 10000,
  });

  // Extract paginated results and total count safely.
  const runs = workflowsQuery.data?.results || [];
  const totalCount = workflowsQuery.data?.count || 0;
  const hasNext = Boolean(workflowsQuery.data?.next);
  const hasPrevious = Boolean(workflowsQuery.data?.previous);

  return (
    <div>
      {/* Page Title & Mode Description */}
      <div className="page-header">
        <div>
          <h1 className="page-title">{failuresOnly ? "Failures & Stalled Queue" : "All Workflow Runs"}</h1>
          <p className="page-subtitle">
            {totalCount} matching workflow run(s) &middot; Click any row ID to inspect step timeline and retry
          </p>
        </div>
        <Link to="/simulator" className="btn btn-primary">
          + Simulate New Event
        </Link>
      </div>

      {/* Filter Toolbar */}
      <div className="card" style={{ marginBottom: 16, display: "flex", flexWrap: "wrap", gap: 10 }}>
        {/* Search Box */}
        <input
          type="text"
          className="input"
          placeholder="Search phone, guest, message, or error code..."
          value={searchText}
          onChange={(e) => {
            setSearchText(e.target.value);
            setPage(1);
          }}
          style={{ minWidth: 260, flex: 1 }}
        />

        {/* Status Dropdown */}
        <select
          className="select"
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All Statuses</option>
          <option value="failed">Failed</option>
          <option value="stalled">Stalled</option>
          <option value="retrying">Retrying</option>
          <option value="in_progress">In Progress</option>
          <option value="completed">Completed</option>
          <option value="pending">Pending</option>
        </select>

        {/* Step Dropdown */}
        <select
          className="select"
          value={stepFilter}
          onChange={(e) => {
            setStepFilter(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All Pipeline Steps</option>
          {ORDERED_STEPS.map((stepKey) => (
            <option key={stepKey} value={stepKey}>
              {STEP_LABELS[stepKey]}
            </option>
          ))}
        </select>
      </div>

      {/* Workflows Data Table */}
      <div className="card">
        {workflowsQuery.isLoading ? (
          <div>Loading workflows...</div>
        ) : workflowsQuery.isError ? (
          <div>Error loading workflows: {workflowsQuery.error.message}</div>
        ) : runs.length === 0 ? (
          <div style={{ color: "var(--text-secondary)", padding: "24px 0" }}>
            No workflows match the selected filters.
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Guest / Tenant</th>
                  <th>Status</th>
                  <th>Current Step</th>
                  <th>Delivery</th>
                  <th>Retries</th>
                  <th>Duplicates / Clicks</th>
                  <th>Last Error</th>
                  <th>Last Activity</th>
                  <th>Timeline</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{run.customer_name || "Guest"}</div>
                      <div className="mono" style={{ color: "var(--text-secondary)" }}>
                        {run.customer_phone}
                      </div>
                      <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{run.tenant_name}</div>
                    </td>
                    <td>
                      <StatusBadge value={run.status} />
                    </td>
                    <td style={{ fontSize: 12 }}>{STEP_LABELS[run.current_step] || run.current_step}</td>
                    <td>
                      <StatusBadge value={run.delivery_status} />
                    </td>
                    <td className="mono">
                      {run.retry_count}/{run.max_retries}
                    </td>
                    <td className="mono">
                      dups: {run.duplicate_count} &middot; clicks: {run.redirect_clicks}
                    </td>
                    <td style={{ maxWidth: 230 }}>
                      {run.last_error_code ? (
                        <div>
                          <div className="mono" style={{ color: "var(--status-danger)" }}>
                            {run.last_error_code}
                          </div>
                          <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                            {run.last_error_message?.slice(0, 75)}
                          </div>
                        </div>
                      ) : (
                        <span style={{ color: "var(--text-muted)" }}>—</span>
                      )}
                    </td>
                    <td style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      {formatTimestamp(run.last_activity_at)}
                    </td>
                    <td>
                      <Link to={`/workflows/${run.id}`} className="btn btn-secondary">
                        Open
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination Controls */}
        {(hasPrevious || hasNext) && (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 14 }}>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!hasPrevious}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              Previous
            </button>
            <span style={{ fontSize: 13, color: "var(--text-secondary)" }}>Page {page}</span>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!hasNext}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
