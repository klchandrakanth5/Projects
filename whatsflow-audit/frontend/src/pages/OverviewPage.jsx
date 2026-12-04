/**
 * Operations Overview Page displaying live KPIs, step failure breakdown, and recent incidents.
 * [Part: Executive & Operations KPI Dashboard]
 */

// Import useQuery from TanStack Query to poll live metrics and recent failures automatically.
import { useQuery } from "@tanstack/react-query";

// Import Link from React Router for instant deep-linking into failed WorkflowRun timelines.
import { Link } from "react-router-dom";

// Import API client functions for metrics and workflows.
import { fetchMetrics, fetchWorkflows } from "../api/client";

// Import shared StatusBadge component and step/timestamp utilities.
import { StatusBadge } from "../components/StatusBadge";
import { ORDERED_STEPS, STEP_LABELS, formatTimestamp } from "../utils/workflowConstants";

/**
 * Render KPI summary cards, drop-off step bars, and actionable failed/stalled runs table.
 * [Part: Overview Dashboard]
 */
export function OverviewPage({ selectedTenant }) {
  // Fetch tenant-scoped KPI metrics from Django `/api/v1/metrics/` with 10s auto-refresh.
  const metricsQuery = useQuery({
    queryKey: ["metrics", selectedTenant],
    queryFn: () => fetchMetrics(selectedTenant),
    refetchInterval: 10000,
  });

  // Fetch recent failed runs to highlight immediate operator recovery items.
  const failedQuery = useQuery({
    queryKey: ["workflows", "overview-failed", selectedTenant],
    queryFn: () => fetchWorkflows({ tenant__slug: selectedTenant, status: "failed" }),
    refetchInterval: 10000,
  });

  // Fetch recent stalled runs caught by the Celery Beat watchdog.
  const stalledQuery = useQuery({
    queryKey: ["workflows", "overview-stalled", selectedTenant],
    queryFn: () => fetchWorkflows({ tenant__slug: selectedTenant, status: "stalled" }),
    refetchInterval: 10000,
  });

  // Show loading placeholder on initial fetch.
  if (metricsQuery.isLoading) {
    return <div className="card">Loading workflow metrics...</div>;
  }

  // Show error state if backend is unreachable.
  if (metricsQuery.isError) {
    return <div className="card">Failed to load metrics: {metricsQuery.error.message}</div>;
  }

  // Extract KPI numbers and step breakdown dictionary.
  const metrics = metricsQuery.data;
  const failureByStep = metrics.failure_by_step || {};
  // Combine failed + stalled runs into one urgent incident list sorted newest first.
  const urgentRuns = [
    ...(failedQuery.data?.results || []),
    ...(stalledQuery.data?.results || []),
  ].slice(0, 8);
  // Compute max step failure count for proportional bar widths.
  const maxStepFailure = Math.max(1, ...Object.values(failureByStep));

  return (
    <div>
      {/* Page Header */}
      <div className="page-header">
        <div>
          <h1 className="page-title">Operations Overview</h1>
          <p className="page-subtitle">
            Real-time WhatsApp booking reliability, drop-off hotspots, and recovery metrics
          </p>
        </div>
        <Link to="/simulator" className="btn btn-primary">
          Simulate Failure Scenario
        </Link>
      </div>

      {/* KPI Summary Cards */}
      <div className="kpi-grid">
        <div className="card">
          <div className="kpi-label">Total Workflows</div>
          <div className="kpi-value">{metrics.total_runs}</div>
          <div className="kpi-hint">{metrics.in_progress_runs} active / {metrics.retrying_runs} retrying</div>
        </div>
        <div className="card">
          <div className="kpi-label">Completed Journeys</div>
          <div className="kpi-value" style={{ color: "var(--status-success)" }}>
            {metrics.completed_runs}
          </div>
          <div className="kpi-hint">{metrics.total_redirect_clicks} tracked redirect clicks</div>
        </div>
        <div className="card">
          <div className="kpi-label">Failed / Stalled</div>
          <div className="kpi-value" style={{ color: "var(--status-danger)" }}>
            {metrics.failed_runs + metrics.stalled_runs}
          </div>
          <div className="kpi-hint">
            {metrics.failed_runs} failed &middot; {metrics.stalled_runs} stalled
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Failure Rate</div>
          <div className="kpi-value" style={{ color: "var(--status-warning)" }}>
            {metrics.failure_rate_pct}%
          </div>
          <div className="kpi-hint">{metrics.total_alerts} alerts dispatched</div>
        </div>
        <div className="card">
          <div className="kpi-label">Duplicates Blocked</div>
          <div className="kpi-value" style={{ color: "var(--accent-primary)" }}>
            {metrics.duplicate_webhooks_blocked}
          </div>
          <div className="kpi-hint">Protected via tenant idempotency</div>
        </div>
      </div>

      {/* Two-Column Breakdown: Drop-Off by Step + Urgent Failures */}
      <div className="grid-2">
        {/* Step-Level Failure Distribution Card */}
        <section className="card">
          <h2 style={{ marginTop: 0, fontSize: 16 }}>Failures & Stalls by Pipeline Step</h2>
          <p style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 0 }}>
            Pinpoints exactly which step in the 6-stage guest journey is dropping bookings.
          </p>
          <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 14 }}>
            {ORDERED_STEPS.map((stepKey) => {
              const count = failureByStep[stepKey] || 0;
              const widthPct = count > 0 ? Math.max(8, (count / maxStepFailure) * 100) : 0;
              return (
                <div key={stepKey}>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13, marginBottom: 4 }}>
                    <span>{STEP_LABELS[stepKey]}</span>
                    <span className="mono">{count}</span>
                  </div>
                  <div style={{ height: 8, borderRadius: 99, backgroundColor: "var(--bg-elevated)", overflow: "hidden" }}>
                    <div
                      style={{
                        width: `${widthPct}%`,
                        height: "100%",
                        backgroundColor: count > 0 ? "var(--status-danger)" : "transparent",
                        borderRadius: 99,
                      }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Actionable Incidents Requiring Manual Retry */}
        <section className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
            <h2 style={{ margin: 0, fontSize: 16 }}>Incidents Needing Recovery</h2>
            <Link to="/failures" style={{ fontSize: 13 }}>
              View all &rarr;
            </Link>
          </div>
          {urgentRuns.length === 0 ? (
            <div style={{ color: "var(--text-secondary)", fontSize: 13, padding: "20px 0" }}>
              No active failed or stalled workflows for this tenant scope.
            </div>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Guest</th>
                    <th>Step</th>
                    <th>Status</th>
                    <th>Error</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {urgentRuns.map((run) => (
                    <tr key={run.id}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{run.customer_name || "Guest"}</div>
                        <div className="mono" style={{ color: "var(--text-secondary)" }}>
                          {run.customer_phone}
                        </div>
                      </td>
                      <td style={{ fontSize: 12 }}>{STEP_LABELS[run.current_step] || run.current_step}</td>
                      <td>
                        <StatusBadge value={run.status} />
                      </td>
                      <td className="mono" style={{ color: "var(--status-danger)" }}>
                        {run.last_error_code || "—"}
                      </td>
                      <td>
                        <Link to={`/workflows/${run.id}`} className="btn btn-secondary">
                          Inspect
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      {/* Quick Operational Tip Banner */}
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div style={{ fontSize: 13, color: "var(--text-secondary)" }}>
          Last refreshed: <span className="mono">{formatTimestamp(metricsQuery.dataUpdatedAt)}</span> &middot;
          Click any workflow to view all 6 step attempts, raw Meta payloads, and trigger safe Manual Retry.
        </div>
        <Link to="/audit" className="btn btn-secondary">
          Open Immutable Audit Log
        </Link>
      </div>
    </div>
  );
}
