/**
 * Shared workflow step constants and timestamp formatting utilities.
 * [Part: Shared Observability Constants & Formatters]
 */

// Map canonical backend step identifiers to concise human-friendly timeline labels.
export const STEP_LABELS = {
  message_received: "1. Message Received",
  webhook_processed: "2. Webhook Processed",
  booking_link_generated: "3. Booking Link Generated",
  whatsapp_dispatched: "4. WhatsApp Dispatched",
  delivery_confirmed: "5. Delivery Confirmed",
  redirect_clicked: "6. Redirect Clicked",
};

// Ordered array of all 6 workflow steps used to render the full step pipeline on detail views.
export const ORDERED_STEPS = [
  "message_received",
  "webhook_processed",
  "booking_link_generated",
  "whatsapp_dispatched",
  "delivery_confirmed",
  "redirect_clicked",
];

/**
 * Format ISO UTC timestamp strings or epoch milliseconds into concise readable local strings.
 * [Part: Timestamp Formatting]
 */
export function formatTimestamp(value) {
  // Return dash placeholder when timestamp is null or zero.
  if (!value) return "—";
  // Format via browser locale with compact date and time.
  return new Date(value).toLocaleString();
}
