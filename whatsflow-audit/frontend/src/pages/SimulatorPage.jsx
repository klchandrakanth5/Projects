/**
 * Interactive WhatsApp Cloud API & Reliability Scenario Simulator Page.
 * [Part: Built-in Scenario Simulator UI]
 */

// Import useState for simulator guest inputs and latest execution result card.
import { useState } from "react";

// Import Play icon for scenario trigger buttons.
import { Play } from "lucide-react";

// Import React Query hooks for executing simulation mutations and refreshing dashboards.
import { useMutation, useQueryClient } from "@tanstack/react-query";

// Import Link to open newly simulated WorkflowRuns in the Timeline Inspector.
import { Link } from "react-router-dom";

// Import simulator API call.
import { runSimulationScenario } from "../api/client";

// Import StatusBadge for displaying resulting workflow status immediately.
import { StatusBadge } from "../components/StatusBadge";

// Define all 8 backend-supported reliability scenarios with clear operator descriptions.
const SCENARIO_CATALOG = [
  {
    id: "happy_path",
    title: "Happy Path (End-to-End)",
    description: "Inbound message -> PMS booking link -> WhatsApp dispatch -> delivered -> tracked redirect click.",
    badge: "completed",
  },
  {
    id: "pms_timeout_recover",
    title: "PMS Timeout -> Auto-Retry Recovery",
    description: "Simulates 1 transient 504 timeout at Step 3; Celery retries with backoff and recovers on attempt 2.",
    badge: "retrying",
  },
  {
    id: "pms_timeout_exhausted",
    title: "PMS Timeout -> Retries Exhausted",
    description: "Simulates repeated timeouts exceeding max_retries=3; marks FAILED and triggers escalation alert.",
    badge: "failed",
  },
  {
    id: "pms_permanent_4xx",
    title: "PMS Permanent 400 Rejection",
    description: "Simulates HTTP 400 client/config error; skips automatic retries and alerts operations immediately.",
    badge: "failed",
  },
  {
    id: "duplicate_webhook",
    title: "Duplicate Webhook Replay",
    description: "Sends identical Meta wamid twice; second replay is blocked by DB idempotency and logged.",
    badge: "in_progress",
  },
  {
    id: "silent_delivery_failure",
    title: "Silent WhatsApp Delivery Failure",
    description: "Dispatches outbound link, then injects Meta failed status callback (code 131026 / 24h window).",
    badge: "failed",
  },
  {
    id: "stalled_workflow",
    title: "Stalled Mid-Journey Watchdog",
    description: "Simulates silent worker drop past tenant stall timeout and runs Celery Beat watchdog detection.",
    badge: "stalled",
  },
  {
    id: "broken_redirect",
    title: "Broken / Missing Redirect Link",
    description: "Simulates guest clicking /r/<token>/ when destination booking_url is empty; logs 410 failure + alert.",
    badge: "failed",
  },
];

/**
 * Render interactive Simulator form and one-click scenario cards for local demonstrations.
 * [Part: Scenario Simulator Panel]
 */
export function SimulatorPage({ selectedTenant }) {
  // Access QueryClient to update KPIs, queues, alerts, and audit logs after each simulation.
  const queryClient = useQueryClient();

  // Customizable simulated guest fields.
  const [customerName, setCustomerName] = useState("Jordan Lee");
  const [customerPhone, setCustomerPhone] = useState("+15550199001");
  const [inboundText, setInboundText] = useState("Hi! I want to book a room for this weekend.");
  // Track which scenario is currently executing so only that button shows loading state.
  const [activeScenario, setActiveScenario] = useState("");

  // Mutation calling POST /api/v1/simulator/run/.
  const simMutation = useMutation({
    mutationFn: (scenarioId) =>
      runSimulationScenario({
        scenario: scenarioId,
        tenant_slug: selectedTenant || undefined,
        customer_name: customerName,
        customer_phone: customerPhone,
        inbound_text: inboundText,
      }),
    onSuccess: () => {
      // Refresh all dashboard caches so Overview, Failures, Audit, and Alerts update immediately.
      queryClient.invalidateQueries({ queryKey: ["metrics"] });
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
      queryClient.invalidateQueries({ queryKey: ["alerts"] });
      queryClient.invalidateQueries({ queryKey: ["audit-logs"] });
    },
    onSettled: () => {
      // Clear active scenario indicator once request finishes.
      setActiveScenario("");
    },
  });

  // Helper invoking simulation for a clicked scenario card.
  function handleRunScenario(scenarioId) {
    setActiveScenario(scenarioId);
    simMutation.mutate(scenarioId);
  }

  return (
    <div>
      {/* Page Header */}
      <div className="page-header">
        <div>
          <h1 className="page-title">WhatsApp Scenario Simulator</h1>
          <p className="page-subtitle">
            Test every happy path, timeout recovery, duplicate replay, delivery rejection, and stall locally without paid APIs
          </p>
        </div>
      </div>

      {/* Simulated Guest Parameters Card */}
      <section className="card" style={{ marginBottom: 20 }}>
        <h2 style={{ marginTop: 0, fontSize: 15 }}>Simulated Guest Inquiry Parameters</h2>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
          <div>
            <label style={{ display: "block", fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
              Guest Name
            </label>
            <input
              type="text"
              className="input"
              style={{ width: "100%" }}
              value={customerName}
              onChange={(e) => setCustomerName(e.target.value)}
            />
          </div>
          <div>
            <label style={{ display: "block", fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
              WhatsApp Phone
            </label>
            <input
              type="text"
              className="input"
              style={{ width: "100%" }}
              value={customerPhone}
              onChange={(e) => setCustomerPhone(e.target.value)}
            />
          </div>
          <div>
            <label style={{ display: "block", fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
              Inbound Message Body
            </label>
            <input
              type="text"
              className="input"
              style={{ width: "100%" }}
              value={inboundText}
              onChange={(e) => setInboundText(e.target.value)}
            />
          </div>
        </div>
      </section>

      {/* Latest Simulation Result Banner */}
      {simMutation.isSuccess && (
        <section
          className="card"
          style={{
            marginBottom: 20,
            borderColor: "var(--accent-primary)",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 12,
          }}
        >
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <strong>Simulation Completed:</strong>
              <StatusBadge value={simMutation.data.workflow_run.status} />
            </div>
            <div style={{ fontSize: 13, color: "var(--text-secondary)", marginTop: 4 }}>
              {simMutation.data.summary}
            </div>
          </div>
          <Link to={`/workflows/${simMutation.data.workflow_run.id}`} className="btn btn-primary">
            Inspect Step Timeline &rarr;
          </Link>
        </section>
      )}

      {simMutation.isError && (
        <section className="card" style={{ marginBottom: 20, borderColor: "var(--status-danger)" }}>
          Simulation failed: {simMutation.error.message}
        </section>
      )}

      {/* 8 Scenario Trigger Cards */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))", gap: 14 }}>
        {SCENARIO_CATALOG.map((item) => {
          const isRunning = simMutation.isPending && activeScenario === item.id;
          return (
            <div
              key={item.id}
              className="card"
              style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 12 }}
            >
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <h3 style={{ margin: 0, fontSize: 15 }}>{item.title}</h3>
                  <StatusBadge value={item.badge} />
                </div>
                <p style={{ fontSize: 13, color: "var(--text-secondary)", marginBottom: 0 }}>
                  {item.description}
                </p>
              </div>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={simMutation.isPending}
                onClick={() => handleRunScenario(item.id)}
              >
                <Play size={14} />
                {isRunning ? "Running Scenario..." : "Run Scenario"}
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
