"""
DRF serializers for WhatsFlow Audit API contracts and OpenAPI 3.0 schema generation.
[Part: DRF API Layer & Typed OpenAPI Contracts]
"""

# Import DRF serializers to validate incoming payloads and format outgoing JSON responses.
from rest_framework import serializers

# Import all WhatsFlow Audit models exposed through the REST API.
from .models import (
    AlertNotification,
    AlertRule,
    AuditLog,
    Tenant,
    WebhookEvent,
    WorkflowRun,
    WorkflowStepExecution,
)


class TenantSerializer(serializers.ModelSerializer):
    """
    Serializer for hospitality Tenant configuration (masks raw API key on read if needed or exposes safely).
    [Part: Multi-Tenant API]
    """

    class Meta:
        # Bind serializer to Tenant model.
        model = Tenant
        # Expose fields required by React tenant selector and configuration screens.
        fields = [
            "id",
            "name",
            "slug",
            "whatsapp_phone_number_id",
            "pms_booking_endpoint",
            "stall_timeout_seconds",
            "is_active",
            "created_at",
            "updated_at",
        ]
        # Prevent clients from overriding server-generated UUID or timestamps.
        read_only_fields = ["id", "created_at", "updated_at"]


class WebhookEventSerializer(serializers.ModelSerializer):
    """
    Serializer for stored WebhookEvent records and duplicate replay counters.
    [Part: Webhook Idempotency Visibility]
    """

    class Meta:
        # Bind serializer to WebhookEvent model.
        model = WebhookEvent
        # Expose raw payload, wamid, idempotency_key, and duplicate replay counters.
        fields = [
            "id",
            "tenant",
            "wamid",
            "idempotency_key",
            "event_type",
            "payload",
            "duplicate_count",
            "last_duplicate_at",
            "received_at",
        ]


class WorkflowStepExecutionSerializer(serializers.ModelSerializer):
    """
    Serializer for individual WorkflowStepExecution timeline items and payload inspection.
    [Part: Step Execution Timeline]
    """

    class Meta:
        # Bind serializer to WorkflowStepExecution model.
        model = WorkflowStepExecution
        # Include request/response JSON payloads and error metadata for the React inspector modal.
        fields = [
            "id",
            "step_name",
            "step_order",
            "attempt_number",
            "status",
            "error_classification",
            "error_code",
            "error_message",
            "request_payload",
            "response_payload",
            "duration_ms",
            "started_at",
            "finished_at",
        ]


class AuditLogSerializer(serializers.ModelSerializer):
    """
    Serializer for immutable AuditLog timeline entries.
    [Part: Immutable Audit Trail API]
    """

    # Include tenant slug so global audit feeds show which hotel property an event belongs to.
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True)

    class Meta:
        # Bind serializer to AuditLog model.
        model = AuditLog
        # Expose actor, action, status transition, and structured details.
        fields = [
            "id",
            "tenant",
            "tenant_slug",
            "workflow_run",
            "actor",
            "action",
            "from_status",
            "to_status",
            "details",
            "created_at",
        ]


class AlertRuleSerializer(serializers.ModelSerializer):
    """
    Serializer for reading and creating tenant AlertRule configurations.
    [Part: Multi-Tenant Alerting API]
    """

    # Include readable tenant slug alongside tenant UUID.
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True)

    class Meta:
        # Bind serializer to AlertRule model.
        model = AlertRule
        # Expose rule trigger, channel, destination, and active toggle.
        fields = [
            "id",
            "tenant",
            "tenant_slug",
            "name",
            "trigger_on",
            "channel",
            "destination",
            "is_active",
            "created_at",
        ]
        # Prevent overriding ID or creation timestamp.
        read_only_fields = ["id", "created_at"]


class AlertNotificationSerializer(serializers.ModelSerializer):
    """
    Serializer for dispatched AlertNotification history displayed in the Operations Console.
    [Part: Operations Alerts Feed]
    """

    # Include readable tenant slug for multi-tenant filtering in React.
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True)

    class Meta:
        # Bind serializer to AlertNotification model.
        model = AlertNotification
        # Expose severity, message, payload, and delivery outcome.
        fields = [
            "id",
            "tenant",
            "tenant_slug",
            "alert_rule",
            "workflow_run",
            "severity",
            "title",
            "message",
            "payload",
            "delivery_status",
            "created_at",
        ]


class WorkflowRunListSerializer(serializers.ModelSerializer):
    """
    Compact serializer for WorkflowRun table listings in the Failure & Overview dashboards.
    [Part: Failure Dashboard API]
    """

    # Include hotel name and slug without forcing extra client lookups.
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True)
    # Surface duplicate replay count from the triggering webhook event directly in table rows.
    duplicate_count = serializers.IntegerField(source="trigger_event.duplicate_count", read_only=True)

    class Meta:
        # Bind serializer to WorkflowRun model.
        model = WorkflowRun
        # Return summary columns needed for fast list rendering.
        fields = [
            "id",
            "tenant",
            "tenant_name",
            "tenant_slug",
            "workflow_type",
            "customer_phone",
            "customer_name",
            "inbound_text",
            "status",
            "current_step",
            "delivery_status",
            "error_classification",
            "last_error_code",
            "last_error_message",
            "retry_count",
            "max_retries",
            "redirect_token",
            "redirect_clicks",
            "duplicate_count",
            "started_at",
            "last_activity_at",
            "completed_at",
        ]


class WorkflowRunDetailSerializer(WorkflowRunListSerializer):
    """
    Full detail serializer embedding step executions, audit logs, alerts, and trigger webhook.
    [Part: Workflow Detail Timeline API]
    """

    # Nested list of ordered step execution attempts for visual green/amber/red timeline.
    step_executions = WorkflowStepExecutionSerializer(many=True, read_only=True)
    # Nested list of immutable audit entries scoped to this workflow run.
    audit_logs = AuditLogSerializer(many=True, read_only=True)
    # Nested list of alerts fired for this workflow run.
    alerts = AlertNotificationSerializer(many=True, read_only=True)
    # Triggering WebhookEvent including raw Meta JSON payload and duplicate counter.
    trigger_event = WebhookEventSerializer(read_only=True)

    class Meta(WorkflowRunListSerializer.Meta):
        # Extend list serializer fields with nested detail collections and URLs.
        fields = WorkflowRunListSerializer.Meta.fields + [
            "booking_url",
            "outbound_wamid",
            "first_clicked_at",
            "last_clicked_at",
            "simulation_flags",
            "trigger_event",
            "step_executions",
            "audit_logs",
            "alerts",
        ]


class ManualRetryRequestSerializer(serializers.Serializer):
    """
    Validates operator input when clicking Manual Retry in the React Operations Console.
    [Part: Audited Manual Recovery API]
    """

    # Operator identifier recorded in the immutable AuditLog (defaults to support console user).
    actor = serializers.CharField(max_length=128, required=False, default="operator:support")
    # Optional operator note explaining why recovery was initiated.
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    # Whether to clear one-off simulation faults so simulated failed runs recover cleanly on demo retry.
    clear_simulated_faults = serializers.BooleanField(required=False, default=True)


class WhatsAppWebhookInputSerializer(serializers.Serializer):
    """
    OpenAPI request schema wrapper for raw Meta WhatsApp Cloud API webhook JSON payloads.
    [Part: Webhook Ingestion API]
    """

    # Optional tenant slug if caller wants explicit routing instead of metadata.phone_number_id.
    tenant_slug = serializers.SlugField(required=False, allow_blank=True)
    # Optional simulation flags for testing timeout/4xx scenarios via webhook calls.
    simulation_flags = serializers.DictField(required=False, default=dict)


class ScenarioSimulationRequestSerializer(serializers.Serializer):
    """
    Validates requests to the built-in Scenario Simulator endpoint.
    [Part: Built-in Scenario Simulator]
    """

    # Supported failure and recovery scenarios matching the report's 6 real-time problems.
    SCENARIO_CHOICES = [
        ("happy_path", "Happy Path (End-to-End Booking + Redirect Click)"),
        ("pms_timeout_recover", "PMS API Timeout -> Celery Auto-Retry -> Recovered"),
        ("pms_timeout_exhausted", "PMS API Timeout -> Retries Exhausted -> Failed + Alert"),
        ("pms_permanent_4xx", "PMS API 400 Permanent Failure -> Immediate Alert"),
        ("duplicate_webhook", "Duplicate Webhook Replay -> Idempotency Blocked"),
        ("silent_delivery_failure", "Silent WhatsApp Delivery Failure (Meta 131026)"),
        ("stalled_workflow", "Stalled Mid-Journey Workflow -> Beat Watchdog Detection"),
        ("broken_redirect", "Broken/Missing Redirect URL -> Failed + Alert"),
    ]

    # Required scenario identifier to simulate.
    scenario = serializers.ChoiceField(choices=SCENARIO_CHOICES)
    # Target tenant slug (uses first active tenant if omitted).
    tenant_slug = serializers.SlugField(required=False, allow_blank=True)
    # Optional custom guest phone number for simulated inquiry.
    customer_phone = serializers.CharField(max_length=32, required=False, default="+15550109988")
    # Optional custom guest name for simulated inquiry.
    customer_name = serializers.CharField(max_length=150, required=False, default="Alex Rivera")
    # Optional custom booking message text.
    inbound_text = serializers.CharField(
        required=False,
        default="Hi! I want to book a deluxe room for this weekend.",
    )
