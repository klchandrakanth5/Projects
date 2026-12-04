/**
 * Main application shell providing sidebar navigation, tenant filter, and watchdog controls.
 * [Part: Operations Console Navigation & Multi-Tenant Header]
 */

// Import Lucide icons for clean operational navigation cues.
import {
  Activity,
  AlertTriangle,
  Bell,
  Clock,
  FileText,
  FlaskConical,
  LayoutDashboard,
  RefreshCw,
} from "lucide-react";

// Import React Query hooks to fetch tenant options, health status, and run stall sweeps.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

// Import React Router NavLink and Outlet for multi-view navigation.
import { NavLink, Outlet } from "react-router-dom";

// Import API client functions for health check, tenants list, and stall watchdog trigger.
import { fetchHealth, fetchTenants, runStallWatchdog } from "../api/client";

/**
 * Layout wrapper rendering sidebar links, tenant selector, live API health badge, and active page.
 * [Part: Multi-Tenant Console Shell]
 */
export function Layout({ selectedTenant, onSelectTenant }) {
  // Access QueryClient to invalidate workflow/metrics caches after running stall watchdog.
  const queryClient = useQueryClient();

  // Poll Django backend health endpoint every 30 seconds to verify live connectivity.
  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: fetchHealth,
    refetchInterval: 30000,
  });

  // Load registered hospitality tenants for the global multi-tenant dropdown.
  const tenantsQuery = useQuery({
    queryKey: ["tenants"],
    queryFn: fetchTenants,
  });

  // Mutation allowing operators to invoke the Celery Beat stall watchdog immediately from topbar.
  const watchdogMutation = useMutation({
    mutationFn: runStallWatchdog,
    onSuccess: () => {
      // Refresh dashboard metrics, workflow lists, alerts, and audit logs after sweep completes.
      queryClient.invalidateQueries({ queryKey: ["metrics"] });
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
      queryClient.invalidateQueries({ queryKey: ["alerts"] });
      queryClient.invalidateQueries({ queryKey: ["audit-logs"] });
    },
  });

  // Extract paginated tenant array safely (DRF returns { results: [...] } when paginated).
  const tenants = tenantsQuery.data?.results || [];

  return (
    <div className="app-shell">
      {/* Left Navigation Sidebar */}
      <aside className="sidebar">
        <div className="brand">
          <Activity size={24} color="#38bdf8" />
          <div>
            <div className="brand-title">WhatsFlow Audit</div>
            <div className="brand-sub">Reliability & Failure Console</div>
          </div>
        </div>

        {/* Navigation links mapped to the 5 primary operational console views */}
        <nav className="nav-list">
          <NavLink to="/" end className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
            <LayoutDashboard size={17} />
            Overview
          </NavLink>
          <NavLink to="/failures" className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
            <AlertTriangle size={17} />
            Failures & Stalled
          </NavLink>
          <NavLink to="/workflows" className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
            <Clock size={17} />
            All Workflows
          </NavLink>
          <NavLink to="/audit" className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
            <FileText size={17} />
            Audit Log
          </NavLink>
          <NavLink to="/alerts" className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
            <Bell size={17} />
            Alerts & Rules
          </NavLink>
          <NavLink to="/simulator" className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
            <FlaskConical size={17} />
            Scenario Simulator
          </NavLink>
        </nav>
      </aside>

      {/* Main Content Column */}
      <div className="main-area">
        {/* Sticky Topbar with Multi-Tenant Selector & Stall Watchdog Trigger */}
        <header className="topbar">
          <div className="topbar-group">
            <label htmlFor="tenant-select" style={{ fontSize: 13, color: "var(--text-secondary)" }}>
              Tenant Scope:
            </label>
            <select
              id="tenant-select"
              className="select"
              value={selectedTenant}
              onChange={(e) => onSelectTenant(e.target.value)}
            >
              <option value="">All Hospitality Tenants</option>
              {tenants.map((tenant) => (
                <option key={tenant.id} value={tenant.slug}>
                  {tenant.name} ({tenant.slug})
                </option>
              ))}
            </select>
          </div>

          <div className="topbar-group">
            {/* On-demand stall watchdog button surfacing stalled count when clicked */}
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => watchdogMutation.mutate()}
              disabled={watchdogMutation.isPending}
              title="Scan for mid-flight workflows past tenant stall timeout"
            >
              <RefreshCw size={14} />
              {watchdogMutation.isPending ? "Scanning..." : "Run Stall Watchdog"}
            </button>

            {/* Show feedback badge right after manual watchdog sweep */}
            {watchdogMutation.isSuccess && (
              <span className="badge badge-info">
                Stalled found: {watchdogMutation.data.stalled_count}
              </span>
            )}

            {/* Live Django backend connectivity indicator */}
            <span className={`badge ${healthQuery.isSuccess ? "badge-success" : "badge-danger"}`}>
              {healthQuery.isSuccess ? "API Online" : "API Offline"}
            </span>
          </div>
        </header>

        {/* Active Routed Page */}
        <main className="page-content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
