/**
 * Alerts & Alert Rules Page displaying dispatched incident notifications and tenant policies.
 * [Part: Multi-Tenant Alerting Console View]
 */

// Import useQuery to fetch alert notifications and tenant alert rules concurrently.
import { useQuery } from "@tanstack/react-query";

// Import Link to jump straight to the failing workflow from any alert notification.
import { Link } from "react-router-dom";

// Import alerts and alert-rules API fetchers.
import { fetchAlertRules, fetchAlerts } from "../api/client";

// Import StatusBadge and timestamp formatter.
import { StatusBadge } from "../components/StatusBadge";
import { formatTimestamp } from "../utils/workflowConstants";

/**
 * Render dispatched AlertNotifications feed alongside active tenant AlertRules.
 * [Part: Operations Alerts & Rules UI]
 */
export function AlertsPage({ selectedTenant }) {
  // Fetch recent alert notifications scoped by selected tenant.
  const alertsQuery = useQuery({
    queryKey: ["alerts", selectedTenant],
    queryFn: () => fetchAlerts({ tenant__slug: selectedTenant }),
    refetchInterval: 10000,
  });

  // Fetch configured tenant alert rules.
  const rulesQuery = useQuery({
    queryKey: ["alert-rules", selectedTenant],
    queryFn: () => fetchAlertRules(selectedTenant),
  });

  // Extract paginated results safely.
  const alerts = alertsQuery.data?.results || [];
  const rules = rulesQuery.data?.results || [];

  return (
    <div>
      {/* Page Header */}
      <div className="page-header">
        <div>
          <h1 className="page-title">Alerts & Escalation Rules</h1>
          <p className="page-subtitle">
            Triggered failure notifications and per-tenant alerting destinations
          </p>
        </div>
      </div>

      {/* Dispatched Alerts Table */}
      <section className="card" style={{ marginBottom: 20 }}>
        <h2 style={{ marginTop: 0, fontSize: 16 }}>Dispatched Alert Notifications</h2>
        {alertsQuery.isLoading ? (
          <div>Loading alerts...</div>
        ) : alerts.length === 0 ? (
          <div style={{ color: "var(--text-secondary)", padding: "16px 0" }}>
            No alert notifications dispatched yet.
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Tenant</th>
                  <th>Severity</th>
                  <th>Title & Message</th>
                  <th>Delivery</th>
                  <th>Workflow</th>
                </tr>
              </thead>
              <tbody>
                {alerts.map((alert) => (
                  <tr key={alert.id}>
                    <td style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      {formatTimestamp(alert.created_at)}
                    </td>
                    <td className="mono">{alert.tenant_slug}</td>
                    <td>
                      <StatusBadge value={alert.severity} />
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{alert.title}</div>
                      <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>{alert.message}</div>
                    </td>
                    <td>
                      <StatusBadge value={alert.delivery_status} />
                    </td>
                    <td>
                      <Link to={`/workflows/${alert.workflow_run}`} className="btn btn-secondary">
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

      {/* Active Tenant Alert Rules Table */}
      <section className="card">
        <h2 style={{ marginTop: 0, fontSize: 16 }}>Configured Tenant Alert Rules</h2>
        {rulesQuery.isLoading ? (
          <div>Loading alert rules...</div>
        ) : rules.length === 0 ? (
          <div style={{ color: "var(--text-secondary)" }}>No alert rules configured.</div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Rule Name</th>
                  <th>Tenant</th>
                  <th>Trigger Condition</th>
                  <th>Channel</th>
                  <th>Destination</th>
                  <th>State</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((rule) => (
                  <tr key={rule.id}>
                    <td style={{ fontWeight: 600 }}>{rule.name}</td>
                    <td className="mono">{rule.tenant_slug}</td>
                    <td className="mono">{rule.trigger_on}</td>
                    <td>
                      <span className="badge badge-info">{rule.channel}</span>
                    </td>
                    <td className="mono">{rule.destination}</td>
                    <td>
                      <StatusBadge value={rule.is_active ? "succeeded" : "pending"} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
