/**
 * Root React Router configuration and global tenant state container.
 * [Part: SPA Routing & Global Tenant Context]
 */

// Import useState to manage the selected multi-tenant filter shared across all console views.
import { useState } from "react";

// Import React Router primitives for multi-view SPA navigation.
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

// Import shell Layout and all 5 operational console page views.
import { Layout } from "./components/Layout";
import { AlertsPage } from "./pages/AlertsPage";
import { AuditLogPage } from "./pages/AuditLogPage";
import { OverviewPage } from "./pages/OverviewPage";
import { SimulatorPage } from "./pages/SimulatorPage";
import { WorkflowDetailPage } from "./pages/WorkflowDetailPage";
import { WorkflowsPage } from "./pages/WorkflowsPage";

/**
 * Top-level App component wiring routes to Layout and operational pages.
 * [Part: React Application Root]
 */
export default function App() {
  // Store active tenant slug filter (empty string means All Tenants).
  const [selectedTenant, setSelectedTenant] = useState("");

  return (
    <BrowserRouter>
      <Routes>
        <Route
          path="/"
          element={<Layout selectedTenant={selectedTenant} onSelectTenant={setSelectedTenant} />}
        >
          <Route index element={<OverviewPage selectedTenant={selectedTenant} />} />
          <Route path="failures" element={<WorkflowsPage key="failures" selectedTenant={selectedTenant} failuresOnly />} />
          <Route path="workflows" element={<WorkflowsPage key="all" selectedTenant={selectedTenant} />} />
          <Route path="workflows/:id" element={<WorkflowDetailPage />} />
          <Route path="audit" element={<AuditLogPage selectedTenant={selectedTenant} />} />
          <Route path="alerts" element={<AlertsPage selectedTenant={selectedTenant} />} />
          <Route path="simulator" element={<SimulatorPage selectedTenant={selectedTenant} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
