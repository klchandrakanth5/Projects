"""
Core database models for WhatsFlow Audit.
[Part: Multi-Tenant Data Layer, Idempotency Constraints, Workflow State Machine, Audit Trail & Alerts]
"""

# Import secrets to generate cryptographically secure URL-safe tokens for tracked redirects and API keys.
import secrets

# Import uuid to assign collision-free UUID primary keys across distributed entities.
import uuid

# Import ValidationError to enforce immutability rules on AuditLog records at the model layer.
from django.core.exceptions import ValidationError

# Import Django ORM model primitives, query expressions, and database constraints.
from django.db import models

# Import Q to build partial/conditional unique constraints for optional wamid values.
from django.db.models import Q

# Import timezone utilities for UTC-aware timestamp defaults.
from django.utils import timezone


def generate_api_key() -> str:
    """
    Generate a prefixed random API key for tenant webhook/API authentication.
    [Part: Multi-Tenant Authentication]
    """
    # Return a 32-byte URL-safe token prefixed with 'wf_' so keys are easily identifiable.
    return f"wf_{secrets.token_urlsafe(24)}"


def generate_redirect_token() -> str:
    """
    Generate a compact URL-safe token for tracked customer booking links (/r/<token>/).
    [Part: Tracked Redirects]
    """
    # Return a 16-byte URL-safe token that is unpredictable and clean inside WhatsApp messages.
    return secrets.token_urlsafe(16)


class WebhookEventType(models.TextChoices):
    """
    Allowed webhook event classifications ingested by WhatsFlow Audit.
    [Part: Webhook Ingestion]
    """

    # Inbound customer WhatsApp message (e.g., "I want to book a room this weekend").
    INBOUND_MESSAGE = "inbound_message", "Inbound Message"
    # Asynchronous Meta delivery callback (sent, delivered, read, or failed).
    DELIVERY_STATUS = "delivery_status", "Delivery Status"


class WorkflowType(models.TextChoices):
    """
    Supported workflow pipelines; Phase 1 locks down room booking inquiries first.
    [Part: Workflow Scope Discipline]
    """

    # Primary Phase 1 workflow: inbound booking inquiry -> link -> WhatsApp -> status -> redirect.
    ROOM_BOOKING_INQUIRY = "room_booking_inquiry", "Room Booking Inquiry"


class WorkflowStatus(models.TextChoices):
    """
    Top-level lifecycle states for an end-to-end customer WorkflowRun.
    [Part: Workflow State Machine]
    """

    # Newly created from webhook, queued for async step execution.
    PENDING = "pending", "Pending"
    # Actively executing steps or awaiting asynchronous WhatsApp delivery/click callbacks.
    IN_PROGRESS = "in_progress", "In Progress"
    # Transient failure occurred and Celery scheduled an automatic exponential-backoff retry.
    RETRYING = "retrying", "Retrying"
    # All required steps completed (or customer clicked tracked booking link).
    COMPLETED = "completed", "Completed"
    # Permanent error, exhausted retries, or WhatsApp delivery failure; requires operator attention.
    FAILED = "failed", "Failed"
    # Watchdog detected no progress beyond tenant stall_timeout_seconds.
    STALLED = "stalled", "Stalled"


class WorkflowStep(models.TextChoices):
    """
    Ordered 6-step pipeline for a WhatsApp room-booking inquiry workflow.
    [Part: Workflow State Machine]
    """

    # Step 1: Inbound message payload accepted from WhatsApp Cloud API or Simulator.
    MESSAGE_RECEIVED = "message_received", "1. Message Received"
    # Step 2: Payload parsed, intent extracted, and workflow run initialized.
    WEBHOOK_PROCESSED = "webhook_processed", "2. Webhook Processed"
    # Step 3: External PMS/booking engine called to generate guest booking URL.
    BOOKING_LINK_GENERATED = "booking_link_generated", "3. Booking Link Generated"
    # Step 4: Outbound WhatsApp message with tracked redirect link dispatched to guest.
    WHATSAPP_DISPATCHED = "whatsapp_dispatched", "4. WhatsApp Dispatched"
    # Step 5: Asynchronous Meta delivery callback confirmed (sent/delivered/read vs failed).
    DELIVERY_CONFIRMED = "delivery_confirmed", "5. Delivery Confirmed"
    # Step 6: Guest clicked tracked /r/<token>/ link and was redirected to PMS booking page.
    REDIRECT_CLICKED = "redirect_clicked", "6. Redirect Clicked"


# Ordered step number mapping used to create WorkflowStepExecution rows and resume from failures.
STEP_ORDER_MAP: dict[str, int] = {
    # Step 1 order index.
    WorkflowStep.MESSAGE_RECEIVED: 1,
    # Step 2 order index.
    WorkflowStep.WEBHOOK_PROCESSED: 2,
    # Step 3 order index.
    WorkflowStep.BOOKING_LINK_GENERATED: 3,
    # Step 4 order index.
    WorkflowStep.WHATSAPP_DISPATCHED: 4,
    # Step 5 order index.
    WorkflowStep.DELIVERY_CONFIRMED: 5,
    # Step 6 order index.
    WorkflowStep.REDIRECT_CLICKED: 6,
}


class StepStatus(models.TextChoices):
    """
    Execution states for an individual WorkflowStepExecution attempt.
    [Part: Step Execution Timeline]
    """

    # Step has not started yet.
    PENDING = "pending", "Pending"
    # Step is currently executing inside a worker or view.
    RUNNING = "running", "Running"
    # Step finished cleanly.
    SUCCEEDED = "succeeded", "Succeeded"
    # Step hit a transient error and is scheduled for automatic retry.
    RETRYING = "retrying", "Retrying"
    # Step failed permanently or exhausted all retries.
    FAILED = "failed", "Failed"


class DeliveryStatus(models.TextChoices):
    """
    WhatsApp Cloud API message delivery callback statuses.
    [Part: Silent Delivery Failure Tracking]
    """

    # Outbound message dispatched; waiting for Meta status callback.
    PENDING = "pending", "Pending"
    # Meta accepted message for sending.
    SENT = "sent", "Sent"
    # Guest handset received the WhatsApp message.
    DELIVERED = "delivered", "Delivered"
    # Guest opened/read the WhatsApp message.
    READ = "read", "Read"
    # Meta rejected delivery (e.g., invalid number or 24-hour customer care window expired).
    FAILED = "failed", "Failed"


class ErrorClassification(models.TextChoices):
    """
    Categorizes failures so the engine knows whether to auto-retry or alert immediately.
    [Part: Transient vs Permanent Error Classification]
    """

    # No error present on this run or step.
    NONE = "none", "None"
    # Temporary error (network timeout, HTTP 429/502/503/504) eligible for Celery backoff retry.
    TRANSIENT = "transient", "Transient"
    # Non-recoverable error (HTTP 400/401/403/404, invalid payload, Meta 131026) requiring alert/manual fix.
    PERMANENT = "permanent", "Permanent"


class AlertTrigger(models.TextChoices):
    """
    Conditions that cause AlertRules to dispatch notifications.
    [Part: Alerting Engine]
    """

    # Triggered immediately when a step fails with a permanent 4xx/validation/Meta error.
    PERMANENT_FAILURE = "permanent_failure", "Permanent Failure"
    # Triggered when a transient failure exhausts its max automatic Celery retries.
    RETRIES_EXHAUSTED = "retries_exhausted", "Retries Exhausted"
    # Triggered by Celery Beat watchdog when a workflow stalls past timeout.
    STALLED_WORKFLOW = "stalled_workflow", "Stalled Workflow"
    # Triggered when Meta reports an asynchronous delivery failure callback.
    DELIVERY_FAILED = "delivery_failed", "Delivery Failed"


class AlertChannel(models.TextChoices):
    """
    Supported alert delivery destinations for hospitality operations teams.
    [Part: Alerting Engine]
    """

    # Sends JSON alert payload via httpx POST to an external webhook URL.
    WEBHOOK = "webhook", "Webhook"
    # Formats and sends alert to a Slack incoming webhook URL.
    SLACK = "slack", "Slack"
    # Records alert in the database & application logs (ideal for local/demo mode).
    LOG = "log", "Database & Log"


class Tenant(models.Model):
    """
    Represents a hospitality SaaS client (e.g., a hotel or resort property) with isolated data & rules.
    [Part: Multi-Tenant Isolation]
    """

    # Unique UUID primary key for safe external reference in APIs and webhooks.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Human-readable hotel or SaaS property name shown in the dashboard.
    name = models.CharField(max_length=150)
    # URL-safe unique tenant identifier used in webhook routes and filters.
    slug = models.SlugField(max_length=100, unique=True)
    # Tenant-scoped API key used to authenticate tenant-specific operations/webhooks.
    api_key = models.CharField(max_length=128, unique=True, default=generate_api_key)
    # Meta WhatsApp Business phone_number_id mapped to this hotel for incoming webhook routing.
    whatsapp_phone_number_id = models.CharField(max_length=64, unique=True)
    # External PMS / booking engine API URL called during Step 3 (booking_link_generated).
    pms_booking_endpoint = models.URLField(
        max_length=500,
        default="https://pms-simulator.whatsflow.local/api/bookings",
    )
    # Number of seconds without activity before Celery Beat marks an in-flight workflow as stalled.
    stall_timeout_seconds = models.PositiveIntegerField(default=300)
    # Allows disabling a tenant without deleting historical workflow audit records.
    is_active = models.BooleanField(default=True)
    # Timestamp when the tenant record was created.
    created_at = models.DateTimeField(auto_now_add=True)
    # Timestamp when the tenant configuration was last updated.
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # Order tenants alphabetically in admin and API dropdowns.
        ordering = ["name"]

    def __str__(self) -> str:
        """Return readable tenant name and slug for admin/debugging."""
        # Format string showing both hotel name and slug.
        return f"{self.name} ({self.slug})"


class WebhookEvent(models.Model):
    """
    Stores every unique WhatsApp webhook payload and enforces tenant-scoped idempotency.
    [Part: Duplicate Webhook Protection & Idempotency]
    """

    # Unique UUID primary key for this stored webhook event.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Tenant owning this webhook event so idempotency keys never collide across hotels.
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="webhook_events")
    # Meta WhatsApp message ID (e.g. wamid.HBgM...) extracted from incoming webhook JSON.
    wamid = models.CharField(max_length=255, blank=True, default="")
    # Deterministic idempotency key (derived from event_type + wamid/status or header) enforced by DB.
    idempotency_key = models.CharField(max_length=255)
    # Discriminates between inbound customer messages and asynchronous delivery status callbacks.
    event_type = models.CharField(
        max_length=32,
        choices=WebhookEventType.choices,
        default=WebhookEventType.INBOUND_MESSAGE,
    )
    # Full raw JSON payload from WhatsApp Cloud API / simulator for forensic inspection.
    payload = models.JSONField(default=dict)
    # Counter incremented atomically whenever Meta replays an already-ingested webhook.
    duplicate_count = models.PositiveIntegerField(default=0)
    # Timestamp of the most recent duplicate replay received for operational visibility.
    last_duplicate_at = models.DateTimeField(null=True, blank=True)
    # Timestamp when this webhook event was first ingested.
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Show newest webhooks first in listings.
        ordering = ["-received_at"]
        # Enforce strict database-level idempotency scoped per tenant.
        constraints = [
            # Prevent duplicate ingestion of the same (tenant, idempotency_key) even under race conditions.
            models.UniqueConstraint(
                fields=["tenant", "idempotency_key"],
                name="uq_webhook_tenant_idempotency_key",
            ),
            # Prevent duplicate inbound messages with the same (tenant, wamid) while allowing status callbacks.
            models.UniqueConstraint(
                fields=["tenant", "wamid", "event_type"],
                condition=Q(wamid__gt="", event_type=WebhookEventType.INBOUND_MESSAGE),
                name="uq_webhook_tenant_inbound_wamid",
            ),
        ]
        # Index tenant + received_at for fast per-tenant webhook lookup.
        indexes = [
            models.Index(fields=["tenant", "received_at"], name="idx_webhook_tenant_received"),
            models.Index(fields=["tenant", "wamid"], name="idx_webhook_tenant_wamid"),
        ]

    def __str__(self) -> str:
        """Return concise summary of webhook event type and idempotency key."""
        # Format string identifying event type, key, and duplicate count.
        return f"{self.event_type}:{self.idempotency_key} (dups={self.duplicate_count})"


class WorkflowRun(models.Model):
    """
    Tracks the complete end-to-end lifecycle of a single customer WhatsApp booking journey.
    [Part: Workflow State Machine & Observability]
    """

    # Unique UUID primary key used in API routes, React deep-links, and Celery task arguments.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Owning hospitality tenant for strict multi-tenant data isolation.
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="workflow_runs")
    # Links back to the exact WebhookEvent that triggered this workflow run.
    trigger_event = models.OneToOneField(
        WebhookEvent,
        on_delete=models.CASCADE,
        related_name="workflow_run",
    )
    # Identifies the workflow template (Phase 1 focuses on room_booking_inquiry).
    workflow_type = models.CharField(
        max_length=64,
        choices=WorkflowType.choices,
        default=WorkflowType.ROOM_BOOKING_INQUIRY,
    )
    # Guest WhatsApp phone number (E.164 or digits) extracted from Meta contacts/messages.
    customer_phone = models.CharField(max_length=32)
    # Guest display name from WhatsApp profile metadata if provided.
    customer_name = models.CharField(max_length=150, blank=True, default="")
    # Raw inbound WhatsApp message text (e.g., "I want to book a room this weekend").
    inbound_text = models.TextField(blank=True, default="")
    # Current overall workflow state displayed on the KPI cards and Failure Dashboard.
    status = models.CharField(
        max_length=24,
        choices=WorkflowStatus.choices,
        default=WorkflowStatus.PENDING,
        db_index=True,
    )
    # The latest or failed step in the 6-step customer journey.
    current_step = models.CharField(
        max_length=48,
        choices=WorkflowStep.choices,
        default=WorkflowStep.MESSAGE_RECEIVED,
    )
    # Target PMS booking URL generated in Step 3 that the customer is redirected to.
    booking_url = models.URLField(max_length=1000, blank=True, default="")
    # Outbound WhatsApp message ID returned by Meta in Step 4 so status webhooks correlate back here.
    outbound_wamid = models.CharField(max_length=255, blank=True, default="", db_index=True)
    # Unique token embedded in /r/<redirect_token>/ so link clicks are tracked before forwarding.
    redirect_token = models.CharField(
        max_length=64,
        unique=True,
        default=generate_redirect_token,
    )
    # Total number of times the guest clicked the tracked redirect link.
    redirect_clicks = models.PositiveIntegerField(default=0)
    # Timestamp of the guest's first tracked link click (conversion signal).
    first_clicked_at = models.DateTimeField(null=True, blank=True)
    # Timestamp of the most recent tracked link click.
    last_clicked_at = models.DateTimeField(null=True, blank=True)
    # Tracks Meta asynchronous delivery progression (pending -> sent -> delivered -> read / failed).
    delivery_status = models.CharField(
        max_length=24,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
    )
    # Distinguishes whether the current failure is transient (auto-retriable) or permanent.
    error_classification = models.CharField(
        max_length=24,
        choices=ErrorClassification.choices,
        default=ErrorClassification.NONE,
    )
    # Machine-readable error code (e.g., HTTP_504, PMS_TIMEOUT, META_131026).
    last_error_code = models.CharField(max_length=64, blank=True, default="")
    # Human-readable failure explanation shown to support operators on the Failure Dashboard.
    last_error_message = models.TextField(blank=True, default="")
    # Number of automatic retries already attempted for the active failure.
    retry_count = models.PositiveIntegerField(default=0)
    # Maximum automatic retries permitted before escalating to FAILED and alerting.
    max_retries = models.PositiveIntegerField(default=3)
    # Optional simulation instructions (e.g., force timeout or 4xx) used by the local Simulator UI.
    simulation_flags = models.JSONField(default=dict, blank=True)
    # Timestamp when the workflow run was created.
    started_at = models.DateTimeField(auto_now_add=True)
    # Updated on every step transition; queried by Celery Beat watchdog to catch stalled runs.
    last_activity_at = models.DateTimeField(default=timezone.now, db_index=True)
    # Timestamp when the workflow reached COMPLETED (or null if still running/failed).
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        # Show most recently started workflows first in the dashboard.
        ordering = ["-started_at"]
        # Composite indexes for fast multi-tenant filtering and Celery Beat stall detection.
        indexes = [
            models.Index(fields=["tenant", "status"], name="idx_run_tenant_status"),
            models.Index(fields=["status", "last_activity_at"], name="idx_run_status_activity"),
        ]

    def __str__(self) -> str:
        """Return readable summary of workflow run ID, guest phone, and status."""
        # Format string identifying guest, status, and current step.
        return f"Run({self.id}) [{self.tenant.slug}] {self.customer_phone} -> {self.status}@{self.current_step}"


class WorkflowStepExecution(models.Model):
    """
    Records every attempt of every step inside a WorkflowRun for step-by-step timeline debugging.
    [Part: Step Execution Timeline & Retry History]
    """

    # Unique UUID primary key for this individual step execution record.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Parent WorkflowRun whose timeline owns this step attempt.
    workflow_run = models.ForeignKey(
        WorkflowRun,
        on_delete=models.CASCADE,
        related_name="step_executions",
    )
    # Name of the workflow step executed (1 of the 6 canonical steps).
    step_name = models.CharField(max_length=48, choices=WorkflowStep.choices)
    # Numeric position (1..6) so UI timelines always sort steps in deterministic pipeline order.
    step_order = models.PositiveSmallIntegerField()
    # Attempt counter (1 for initial run, 2+ for Celery auto-retries or manual operator retries).
    attempt_number = models.PositiveIntegerField(default=1)
    # Outcome status of this step attempt (running, succeeded, retrying, failed).
    status = models.CharField(
        max_length=24,
        choices=StepStatus.choices,
        default=StepStatus.RUNNING,
    )
    # Classification assigned if this attempt failed (transient vs permanent).
    error_classification = models.CharField(
        max_length=24,
        choices=ErrorClassification.choices,
        default=ErrorClassification.NONE,
    )
    # Specific error code returned by PMS API, WhatsApp API, or internal exception.
    error_code = models.CharField(max_length=64, blank=True, default="")
    # Detailed error message captured for the React payload/error inspector modal.
    error_message = models.TextField(blank=True, default="")
    # Outbound request payload sent during this step (for debugging what was sent).
    request_payload = models.JSONField(default=dict, blank=True)
    # Response payload or exception metadata received during this step.
    response_payload = models.JSONField(default=dict, blank=True)
    # Execution latency in milliseconds for performance visibility.
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    # Timestamp when this step attempt began.
    started_at = models.DateTimeField(default=timezone.now)
    # Timestamp when this step attempt completed or failed.
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        # Sort timeline chronologically by step order then attempt number.
        ordering = ["step_order", "attempt_number", "started_at"]
        # Index workflow_run + step_order for fast detail page loading.
        indexes = [
            models.Index(fields=["workflow_run", "step_order"], name="idx_step_run_order"),
        ]

    def __str__(self) -> str:
        """Return readable summary of step name, attempt number, and status."""
        # Format string for timeline inspection and logging.
        return f"{self.step_name}#attempt-{self.attempt_number} [{self.status}]"


class AuditLog(models.Model):
    """
    Append-only immutable audit trail recording every state change, retry, stall, and alert.
    [Part: Immutable Audit & Compliance Trail]
    """

    # Unique UUID primary key for this audit event.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Tenant associated with this audited event.
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="audit_logs")
    # Associated workflow run (nullable for tenant-wide events).
    workflow_run = models.ForeignKey(
        WorkflowRun,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    # Who performed the action (e.g., 'system', 'celery_worker', 'celery_beat', 'operator:alice').
    actor = models.CharField(max_length=128)
    # Machine-readable action identifier (e.g., 'manual_retry_triggered', 'duplicate_ignored').
    action = models.CharField(max_length=64, db_index=True)
    # Previous workflow status prior to this transition (if applicable).
    from_status = models.CharField(max_length=32, blank=True, default="")
    # Resulting workflow status after this transition (if applicable).
    to_status = models.CharField(max_length=32, blank=True, default="")
    # Structured metadata (step name, error code, operator reason, duplicate wamid, etc.).
    details = models.JSONField(default=dict, blank=True)
    # Immutable creation timestamp set automatically on insert.
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        # Show newest audit entries first for compliance and operations review.
        ordering = ["-created_at"]
        # Index tenant + created_at for fast tenant-scoped audit log queries.
        indexes = [
            models.Index(fields=["tenant", "created_at"], name="idx_audit_tenant_created"),
        ]

    def save(self, *args, **kwargs):
        """
        Enforce append-only immutability by blocking updates to existing AuditLog rows.
        [Part: Immutable Audit & Compliance Trail]
        """
        # Reject saves if the row already exists in the database (_state.adding is False).
        if not self._state.adding:
            # Raise ValidationError so compliance records can never be silently altered.
            raise ValidationError("AuditLog entries are immutable and cannot be modified.")
        # Proceed with standard Django insert for brand-new AuditLog entries.
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """
        Block direct deletion of individual AuditLog records to preserve audit integrity.
        [Part: Immutable Audit & Compliance Trail]
        """
        # Raise ValidationError so audit history cannot be wiped via model.delete().
        raise ValidationError("AuditLog entries are immutable and cannot be deleted.")

    def __str__(self) -> str:
        """Return concise audit entry representation."""
        # Format string showing timestamp, actor, and action.
        return f"[{self.created_at}] {self.actor}: {self.action}"


class AlertRule(models.Model):
    """
    Tenant-configurable rule defining when and where failure alerts are dispatched.
    [Part: Multi-Tenant Alerting Engine]
    """

    # Unique UUID primary key for this alert rule.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Owning hotel/tenant for isolated alerting policies.
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="alert_rules")
    # Descriptive rule name (e.g., "Front Desk Slack Critical Alerts").
    name = models.CharField(max_length=150)
    # Workflow failure condition that activates this rule.
    trigger_on = models.CharField(max_length=32, choices=AlertTrigger.choices)
    # Delivery mechanism (webhook, slack, or database/log).
    channel = models.CharField(max_length=24, choices=AlertChannel.choices, default=AlertChannel.LOG)
    # Target URL or Slack channel identifier when channel is webhook/slack.
    destination = models.CharField(max_length=500, blank=True, default="ops-alerts")
    # Toggle to mute/unmute an alert rule without deleting it.
    is_active = models.BooleanField(default=True)
    # Timestamp when the rule was created.
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Sort alert rules deterministically by creation time.
        ordering = ["created_at"]

    def __str__(self) -> str:
        """Return readable summary of alert rule trigger and channel."""
        # Format string showing tenant, trigger, and delivery channel.
        return f"{self.tenant.slug}: {self.name} ({self.trigger_on} -> {self.channel})"


class AlertNotification(models.Model):
    """
    Stores every alert dispatched (or recorded) when a workflow fails, stalls, or exhausts retries.
    [Part: Alerting Engine & Operations Feed]
    """

    # Unique UUID primary key for this notification record.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Owning tenant for alert visibility isolation.
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="alert_notifications")
    # Optional reference to the AlertRule that triggered this notification.
    alert_rule = models.ForeignKey(
        AlertRule,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    # Specific WorkflowRun whose failure triggered this alert.
    workflow_run = models.ForeignKey(
        WorkflowRun,
        on_delete=models.CASCADE,
        related_name="alerts",
    )
    # Severity level displayed as badges in the React Alerts feed.
    severity = models.CharField(max_length=16, default="critical")
    # Short summary title of the failure alert.
    title = models.CharField(max_length=255)
    # Detailed alert message explaining guest, step, and root cause.
    message = models.TextField()
    # Structured payload sent to Slack/webhook destination for auditability.
    payload = models.JSONField(default=dict, blank=True)
    # Outcome of dispatching the notification (recorded, sent, or failed).
    delivery_status = models.CharField(max_length=24, default="recorded")
    # Timestamp when the alert notification was created.
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        # Show latest alerts first in the operations console.
        ordering = ["-created_at"]

    def __str__(self) -> str:
        """Return concise alert summary."""
        # Format string showing severity, title, and delivery status.
        return f"[{self.severity.upper()}] {self.title} ({self.delivery_status})"
