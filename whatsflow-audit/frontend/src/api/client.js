/**
 * Typed REST API client for communicating with the WhatsFlow Audit Django DRF backend.
 * [Part: Frontend-to-Backend API Integration Layer]
 */

// Use VITE_API_BASE_URL when configured (e.g. production); empty string uses Vite dev proxy (/api, /r).
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

/**
 * Execute an HTTP request against the Django DRF API and normalize JSON errors cleanly.
 * [Part: HTTP Transport Helper]
 */
async function request(path, options = {}) {
  // Construct full API endpoint URL.
  const url = `${API_BASE_URL}${path}`;
  // Send fetch request with JSON Content-Type headers by default.
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  // Attempt to parse JSON body even on 4xx/5xx errors so DRF detail messages surface in UI.
  let data = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await response.json();
  }

  // Throw descriptive Error if Django returned non-2xx HTTP status.
  if (!response.ok) {
    const message = (data && (data.detail || JSON.stringify(data))) || `HTTP ${response.status}`;
    throw new Error(message);
  }

  // Return parsed JSON response payload.
  return data;
}

/**
 * Build a URL query string skipping null, undefined, or empty string filter parameters.
 * [Part: Query Parameter Serialization]
 */
function toQuery(params = {}) {
  // Collect valid key=value query pairs.
  const searchParams = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      searchParams.set(key, String(value));
    }
  });
  const qs = searchParams.toString();
  // Prefix with '?' only when at least one query param is present.
  return qs ? `?${qs}` : "";
}

/** Fetch backend healthcheck status (`GET /api/v1/health/`). [Part: Health Monitoring] */
export function fetchHealth() {
  return request("/api/v1/health/");
}

/** Fetch active hospitality tenants for multi-tenant filtering (`GET /api/v1/tenants/`). [Part: Multi-Tenant UI] */
export function fetchTenants() {
  return request("/api/v1/tenants/");
}

/** Fetch aggregated KPI dashboard metrics (`GET /api/v1/metrics/`). [Part: KPI Overview] */
export function fetchMetrics(tenantSlug = "") {
  return request(`/api/v1/metrics/${toQuery({ tenant: tenantSlug })}`);
}

/** Fetch paginated, filtered WorkflowRuns (`GET /api/v1/workflows/`). [Part: Failures & Runs Queue] */
export function fetchWorkflows(filters = {}) {
  return request(`/api/v1/workflows/${toQuery(filters)}`);
}

/** Fetch single WorkflowRun with steps, audit logs, alerts, and webhook payload (`GET /api/v1/workflows/:id/`). [Part: Timeline Inspector] */
export function fetchWorkflowDetail(workflowId) {
  return request(`/api/v1/workflows/${workflowId}/`);
}

/** Trigger safe Manual Retry recovery from failed step (`POST /api/v1/workflows/:id/retry/`). [Part: Audited Manual Recovery] */
export function triggerManualRetry(workflowId, payload) {
  return request(`/api/v1/workflows/${workflowId}/retry/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Trigger Celery Beat stall watchdog sweep on demand (`POST /api/v1/workflows/run-stall-watchdog/`). [Part: Stall Watchdog] */
export function runStallWatchdog() {
  return request("/api/v1/workflows/run-stall-watchdog/", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

/** Fetch immutable AuditLog records (`GET /api/v1/audit-logs/`). [Part: Audit Compliance Feed] */
export function fetchAuditLogs(filters = {}) {
  return request(`/api/v1/audit-logs/${toQuery(filters)}`);
}

/** Fetch AlertNotification feed (`GET /api/v1/alerts/`). [Part: Operations Alerts Feed] */
export function fetchAlerts(filters = {}) {
  return request(`/api/v1/alerts/${toQuery(filters)}`);
}

/** Fetch tenant AlertRule configurations (`GET /api/v1/alert-rules/`). [Part: Alerting Rules] */
export function fetchAlertRules(tenantSlug = "") {
  return request(`/api/v1/alert-rules/${toQuery({ "tenant__slug": tenantSlug })}`);
}

/** Execute built-in simulation scenario (`POST /api/v1/simulator/run/`). [Part: Scenario Simulator] */
export function runSimulationScenario(payload) {
  return request("/api/v1/simulator/run/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Build clickable public tracked redirect URL (`/r/<token>/`). [Part: Tracked Redirects] */
export function getTrackedRedirectUrl(token) {
  return `${API_BASE_URL}/r/${token}/`;
}
