/**
 * Reusable status badge component for workflow statuses, step outcomes, and alerts.
 * [Part: Shared Observability UI Components]
 */

// Map workflow/step/alert statuses to semantic CSS badge color classes.
const STATUS_CLASS_MAP = {
  completed: "badge-success",
  succeeded: "badge-success",
  delivered: "badge-success",
  read: "badge-success",
  sent: "badge-info",
  in_progress: "badge-info",
  running: "badge-info",
  retrying: "badge-warning",
  stalled: "badge-warning",
  warning: "badge-warning",
  failed: "badge-danger",
  critical: "badge-danger",
  permanent: "badge-danger",
  transient: "badge-warning",
  pending: "badge-neutral",
  none: "badge-neutral",
};

/**
 * Render a color-coded status pill badge for workflow statuses, step outcomes, and alerts.
 * [Part: Visual Status Indicators]
 */
export function StatusBadge({ value }) {
  // Normalize value to lowercase for safe dictionary lookup.
  const normalized = String(value || "pending").toLowerCase();
  // Select matching CSS class or fall back to neutral badge.
  const badgeClass = STATUS_CLASS_MAP[normalized] || "badge-neutral";
  // Format underscores as spaces for clean operator display.
  const label = normalized.replaceAll("_", " ");
  // Return pill span element.
  return <span className={`badge ${badgeClass}`}>{label}</span>;
}
