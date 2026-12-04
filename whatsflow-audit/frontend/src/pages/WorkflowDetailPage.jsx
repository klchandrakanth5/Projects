/**
 * Workflow Detail Page showing 6-step execution timeline, JSON payload modal, and Manual Retry.
 * [Part: Step Execution Timeline Inspector & Audited Manual Recovery UI]
 */

// Import useState to manage Manual Retry inputs and the Payload Inspector Modal state.
import { useState } from "react";

// Import Lucide icons for visual step indicators, external redirect test, and retry button.
import { ArrowLeft, ExternalLink, RotateCcw, Terminal, X } from "lucide-react";

// Import React Query hooks to fetch workflow details and submit Manual Retry mutations.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

// Import React Router hooks and Link to read `:id` param and return to queues.
import { Link, useParams } from "react-router-dom";

// Import API client helpers for workflow detail, manual retry, and tracked redirect URL.
import { fetchWorkflowDetail, getTrackedRedirectUrl, triggerManualRetry } from "../api/client";

// Import shared StatusBadge component and step/timestamp utilities.
import { StatusBadge } from "../components/StatusBadge";
import { ORDERED_STEPS, STEP_LABELS, formatTimestamp } from "../utils/workflowConstants";

/**
 * Determine visual status for each of the 6 canonical pipeline nodes from step attempt history.
 * [Part: 6-Step Visual Pipeline State Mapper]
 */
function resolveStepNodeState(stepKey, stepExecutions, workflowRun) {
  // Filter attempts belonging to this specific pipeline step.
  const matching = (stepExecutions || []).filter((s) => s.step_name === stepKey);
  if (matching.length > 0) {
    // Use the latest attempt status as the current visual state of this step node.
    const latest = matching[matching.length - 1];
    return {
      status: latest.status,
      attempts: matching.length,
      errorCode: latest.error_code,
    };
  }
  // If workflow stalled at this step without a step execution row yet, highlight amber.
  if (workflowRun.status === "stalled" && workflowRun.current_step === stepKey) {
    return { status: "retrying", attempts: 0, errorCode: workflowRun.last_error_code };
  }
  return { status: "pending", attempts: 0, errorCode: "" };
}

/**
 * Render complete forensic view for a single customer WorkflowRun.
 * [Part: Workflow Detail & Recovery Console]
 */
export function WorkflowDetailPage() {
  // Read workflow UUID from URL path `/workflows/:id`.
  const { id } = useParams();
  // Access QueryClient to refresh workflow, metrics, and audit log caches after Manual Retry.
  const queryClient = useQueryClient();

  // Operator identity and reason inputs persisted into immutable AuditLog on retry.
  const [actor, setActor] = useState("operator:support");
  const [reason, setReason] = useState("Verified downstream PMS availability; resuming safely.");
  // Currently inspected step execution shown inside the Payload Inspector Modal (null when closed).
  const [inspectedAttempt, setInspectedAttempt] = useState(null);

  // Fetch full WorkflowRun details including nested step_executions, audit_logs, alerts, and webhook.
  const detailQuery = useQuery({
    queryKey: ["workflow-detail", id],
    queryFn: () => fetchWorkflowDetail(id),
    refetchInterval: 8000,
  });

  // Mutation invoking POST /api/v1/workflows/<id>/retry/.
  const retryMutation = useMutation({
    mutationFn: () =>
      triggerManualRetry(id, {
        actor,
        reason,
        clear_simulated_faults: true,
      }),
    onSuccess: () => {
      // Refresh this detail view alongside global metrics, queues, and audit feeds.
      queryClient.invalidateQueries({ queryKey: ["workflow-detail", id] });
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
      queryClient.invalidateQueries({ queryKey: ["metrics"] });
      queryClient.invalidateQueries({ queryKey: ["audit-logs"] });
    },
  });

  // Render loading state while fetching detail payload.
  if (detailQuery.isLoading) {
    return <div className="card">Loading workflow timeline...</div>;
  }

  // Render error state if workflow ID is invalid or API unreachable.
  if (detailQuery.isError) {
    return <div className="card">Error loading workflow: {detailQuery.error.message}</div>;
  }

  // Extract loaded WorkflowRun payload.
  const run = detailQuery.data;
  // Determine whether this run is eligible for operator Manual Retry (only failed or stalled).
  const canRetry = run.status === "failed" || run.status === "stalled";
  // Build full clickable /r/<token>/ URL for testing live redirect tracking.
  const trackedUrl = getTrackedRedirectUrl(run.redirect_token);

  return (
    <div>
      {/* Breadcrumb Back Navigation & Header */}
      <div className="page-header">
        <div>
          <Link to="/workflows" style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13 }}>
            <ArrowLeft size={14} /> Back to Workflows
          </Link>
          <h1 className="page-title" style={{ marginTop: 6 }}>
            {run.customer_name || "Guest"} ({run.customer_phone})
          </h1>
          <div className="mono" style={{ color: "var(--text-secondary)", marginTop: 2 }}>
            Run ID: {run.id} &middot; Tenant: {run.tenant_name} ({run.tenant_slug})
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <StatusBadge value={run.status} />
          <StatusBadge value={`delivery:${run.delivery_status}`} />
        </div>
      </div>

      {/* 6-Step Visual Pipeline Stepper */}
      <section className="card" style={{ marginBottom: 18 }}>
        <h2 style={{ marginTop: 0, fontSize: 15 }}>End-to-End 6-Step Pipeline</h2>
        <div className="pipeline-stepper">
          {ORDERED_STEPS.map((stepKey) => {
            const node = resolveStepNodeState(stepKey, run.step_executions, run);
            return (
              <div key={stepKey} className={`step-node ${node.status}`}>
                <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                  {STEP_LABELS[stepKey]}
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <StatusBadge value={node.status} />
                  <span className="mono" style={{ color: "var(--text-secondary)" }}>
                    {node.attempts}x
                  </span>
                </div>
                {node.errorCode && (
                  <div className="mono" style={{ color: "var(--status-danger)", marginTop: 6 }}>
                    {node.errorCode}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* Two-Column Summary: Guest Journey Details & Audited Manual Recovery */}
      <div className="grid-2">
        {/* Guest Message, Delivery & Tracked Redirect Metadata */}
        <section className="card">
          <h2 style={{ marginTop: 0, fontSize: 15 }}>Inquiry & Redirect Tracking</h2>
          <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13 }}>
            <div>
              <span style={{ color: "var(--text-secondary)" }}>Inbound Message: </span>
              <strong>&ldquo;{run.inbound_text}&rdquo;</strong>
            </div>
            <div>
              <span style={{ color: "var(--text-secondary)" }}>Outbound WAMID: </span>
              <span className="mono">{run.outbound_wamid || "Not dispatched yet"}</span>
            </div>
            <div>
              <span style={{ color: "var(--text-secondary)" }}>Duplicate Replays Blocked: </span>
              <span className="mono">{run.duplicate_count}</span>
            </div>
            <div>
              <span style={{ color: "var(--text-secondary)" }}>Retries Used: </span>
              <span className="mono">
                {run.retry_count} / {run.max_retries}
              </span>
            </div>
            <div>
              <span style={{ color: "var(--text-secondary)" }}>Tracked Redirect Clicks: </span>
              <span className="mono">{run.redirect_clicks}</span>{" "}
              {run.first_clicked_at && (
                <span style={{ color: "var(--text-muted)", fontSize: 12 }}>
                  (first clicked {formatTimestamp(run.first_clicked_at)})
                </span>
              )}
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginTop: 4 }}>
              <a
                href={trackedUrl}
                target="_blank"
                rel="noreferrer"
                className="btn btn-secondary"
                title="Simulate guest clicking tracked WhatsApp booking link"
              >
                <ExternalLink size={14} /> Open Tracked Link (/r/{run.redirect_token.slice(0, 8)}...)
              </a>
            </div>
          </div>
        </section>

        {/* Audited Manual Recovery Panel */}
        <section className="card">
          <h2 style={{ marginTop: 0, fontSize: 15 }}>Audited Manual Recovery</h2>
          {run.last_error_message && (
            <div
              style={{
                backgroundColor: "var(--status-danger-bg)",
                border: "1px solid rgba(239,68,68,0.4)",
                borderRadius: "var(--radius-sm)",
                padding: 10,
                marginBottom: 12,
                fontSize: 13,
              }}
            >
              <strong className="mono">{run.last_error_code || "ERROR"}:</strong> {run.last_error_message}
            </div>
          )}

          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <input
              type="text"
              className="input"
              value={actor}
              onChange={(e) => setActor(e.target.value)}
              placeholder="Operator actor ID (e.g., operator:alice)"
              disabled={!canRetry}
            />
            <input
              type="text"
              className="input"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Audit reason for manual retry"
              disabled={!canRetry}
            />
            <button
              type="button"
              className="btn btn-primary"
              disabled={!canRetry || retryMutation.isPending}
              onClick={() => retryMutation.mutate()}
            >
              <RotateCcw size={14} />
              {retryMutation.isPending
                ? "Retrying..."
                : canRetry
                ? "Manual Retry From Failed Step"
                : `Retry Disabled (Status: ${run.status})`}
            </button>

            {retryMutation.isSuccess && (
              <div style={{ fontSize: 12, color: "var(--status-success)" }}>
                Recovered safely from step: <span className="mono">{retryMutation.data.resume_step}</span>
              </div>
            )}
            {retryMutation.isError && (
              <div style={{ fontSize: 12, color: "var(--status-danger)" }}>
                Retry failed: {retryMutation.error.message}
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Step Execution Attempts Table */}
      <section className="card" style={{ marginTop: 18 }}>
        <h2 style={{ marginTop: 0, fontSize: 15 }}>Step Execution Attempts</h2>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Step</th>
                <th>Attempt</th>
                <th>Status</th>
                <th>Classification</th>
                <th>Error Code</th>
                <th>Latency</th>
                <th>Started</th>
                <th>Payloads</th>
              </tr>
            </thead>
            <tbody>
              {(run.step_executions || []).map((attempt) => (
                <tr key={attempt.id}>
                  <td>{STEP_LABELS[attempt.step_name] || attempt.step_name}</td>
                  <td className="mono">#{attempt.attempt_number}</td>
                  <td>
                    <StatusBadge value={attempt.status} />
                  </td>
                  <td>
                    <StatusBadge value={attempt.error_classification} />
                  </td>
                  <td className="mono" style={{ color: attempt.error_code ? "var(--status-danger)" : "inherit" }}>
                    {attempt.error_code || "—"}
                  </td>
                  <td className="mono">{attempt.duration_ms != null ? `${attempt.duration_ms} ms` : "—"}</td>
                  <td style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    {formatTimestamp(attempt.started_at)}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => setInspectedAttempt(attempt)}
                    >
                      <Terminal size={13} /> Inspect JSON
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Immutable Audit Trail & Alerts for this Run */}
      <div className="grid-2" style={{ marginTop: 18 }}>
        <section className="card">
          <h2 style={{ marginTop: 0, fontSize: 15 }}>Workflow Audit Trail</h2>
          {(run.audit_logs || []).length === 0 ? (
            <div style={{ color: "var(--text-secondary)", fontSize: 13 }}>No audit entries recorded.</div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {run.audit_logs.map((log) => (
                <div
                  key={log.id}
                  style={{
                    borderLeft: "3px solid var(--accent-primary)",
                    paddingLeft: 10,
                    fontSize: 13,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <strong className="mono">{log.action}</strong>
                    <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                      {formatTimestamp(log.created_at)}
                    </span>
                  </div>
                  <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    actor: <span className="mono">{log.actor}</span>
                    {log.to_status && (
                      <>
                        {" "}
                        &middot; {log.from_status || "init"} &rarr; <strong>{log.to_status}</strong>
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="card">
          <h2 style={{ marginTop: 0, fontSize: 15 }}>Triggering Webhook & Alerts</h2>
          {(run.alerts || []).length > 0 && (
            <div style={{ marginBottom: 12, display: "flex", flexDirection: "column", gap: 8 }}>
              {run.alerts.map((alert) => (
                <div
                  key={alert.id}
                  style={{
                    padding: 10,
                    borderRadius: "var(--radius-sm)",
                    backgroundColor: "var(--bg-elevated)",
                    border: "1px solid var(--border-subtle)",
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <strong>{alert.title}</strong>
                    <StatusBadge value={alert.severity} />
                  </div>
                  <div style={{ color: "var(--text-secondary)", marginTop: 4 }}>{alert.message}</div>
                </div>
              ))}
            </div>
          )}
          <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 6 }}>
            Trigger Webhook Event ({run.trigger_event?.idempotency_key}):
          </div>
          <pre className="json-pre">{JSON.stringify(run.trigger_event?.payload || {}, null, 2)}</pre>
        </section>
      </div>

      {/* JSON Payload & Error Inspector Modal */}
      {inspectedAttempt && (
        <div className="modal-backdrop" onClick={() => setInspectedAttempt(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <div>
                <h3 style={{ margin: 0 }}>
                  {STEP_LABELS[inspectedAttempt.step_name]} — Attempt #{inspectedAttempt.attempt_number}
                </h3>
                <div style={{ marginTop: 4 }}>
                  <StatusBadge value={inspectedAttempt.status} />{" "}
                  {inspectedAttempt.error_code && (
                    <span className="mono" style={{ color: "var(--status-danger)", marginLeft: 8 }}>
                      {inspectedAttempt.error_code}
                    </span>
                  )}
                </div>
              </div>
              <button type="button" className="btn btn-secondary" onClick={() => setInspectedAttempt(null)}>
                <X size={15} /> Close
              </button>
            </div>

            {inspectedAttempt.error_message && (
              <div style={{ marginBottom: 12, color: "var(--status-danger)", fontSize: 13 }}>
                {inspectedAttempt.error_message}
              </div>
            )}

            <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>Request Payload</div>
            <pre className="json-pre">{JSON.stringify(inspectedAttempt.request_payload || {}, null, 2)}</pre>

            <div style={{ fontSize: 12, color: "var(--text-secondary)", margin: "12px 0 4px" }}>
              Response / Error Payload
            </div>
            <pre className="json-pre">{JSON.stringify(inspectedAttempt.response_payload || {}, null, 2)}</pre>
          </div>
        </div>
      )}
    </div>
  );
}
