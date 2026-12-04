"""
Django Admin registrations for inspecting WhatsFlow Audit records during development.
[Part: Operations & Admin Visibility]
"""

# Import Django admin module to register models on the built-in admin site.
from django.contrib import admin

# Import all core WhatsFlow Audit models so operators can inspect them in /admin/.
from .models import (
    AlertNotification,
    AlertRule,
    AuditLog,
    Tenant,
    WebhookEvent,
    WorkflowRun,
    WorkflowStepExecution,
)


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    """Admin configuration for hospitality Tenant records."""

    # Columns displayed in the Tenant list table.
    list_display = ("name", "slug", "whatsapp_phone_number_id", "stall_timeout_seconds", "is_active")
    # Enable quick search by hotel name, slug, or WhatsApp phone ID.
    search_fields = ("name", "slug", "whatsapp_phone_number_id")


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    """Admin configuration for ingested WebhookEvent records."""

    # Columns showing event type, idempotency key, and duplicate replay count.
    list_display = ("tenant", "event_type", "wamid", "idempotency_key", "duplicate_count", "received_at")
    # Allow filtering by tenant and webhook event type.
    list_filter = ("tenant", "event_type")
    # Enable searching by wamid or idempotency key.
    search_fields = ("wamid", "idempotency_key")


@admin.register(WorkflowRun)
class WorkflowRunAdmin(admin.ModelAdmin):
    """Admin configuration for end-to-end WorkflowRun records."""

    # Columns summarizing guest, current step, status, delivery, and click count.
    list_display = (
        "id",
        "tenant",
        "customer_phone",
        "status",
        "current_step",
        "delivery_status",
        "redirect_clicks",
        "retry_count",
        "last_activity_at",
    )
    # Filter sidebar for quick failure/stalled triage.
    list_filter = ("tenant", "status", "current_step", "delivery_status", "error_classification")
    # Search by guest phone, name, outbound wamid, or redirect token.
    search_fields = ("customer_phone", "customer_name", "outbound_wamid", "redirect_token")


@admin.register(WorkflowStepExecution)
class WorkflowStepExecutionAdmin(admin.ModelAdmin):
    """Admin configuration for individual step execution attempts."""

    # Columns showing step order, attempt count, status, and latency.
    list_display = ("workflow_run", "step_order", "step_name", "attempt_number", "status", "duration_ms")
    # Filter by step name, status, and error classification.
    list_filter = ("step_name", "status", "error_classification")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Read-only Admin view for immutable AuditLog entries."""

    # Columns displaying actor, action, status transition, and timestamp.
    list_display = ("created_at", "tenant", "workflow_run", "actor", "action", "from_status", "to_status")
    # Filter by tenant and action type.
    list_filter = ("tenant", "action")

    def has_add_permission(self, request):
        """Disallow manual creation of audit logs through admin UI."""
        # Audit logs must only be emitted programmatically by workflow transitions.
        return False

    def has_change_permission(self, request, obj=None):
        """Disallow editing existing audit logs in admin UI."""
        # Enforces immutability even for superusers in the admin interface.
        return False

    def has_delete_permission(self, request, obj=None):
        """Disallow deleting audit logs in admin UI."""
        # Protects compliance history from accidental deletion.
        return False


@admin.register(AlertRule)
class AlertRuleAdmin(admin.ModelAdmin):
    """Admin configuration for tenant AlertRule policies."""

    # Columns summarizing trigger condition, delivery channel, and active flag.
    list_display = ("tenant", "name", "trigger_on", "channel", "destination", "is_active")
    # Filter by tenant, trigger, and channel.
    list_filter = ("tenant", "trigger_on", "channel", "is_active")


@admin.register(AlertNotification)
class AlertNotificationAdmin(admin.ModelAdmin):
    """Admin configuration for dispatched AlertNotification history."""

    # Columns displaying alert severity, title, delivery outcome, and timestamp.
    list_display = ("created_at", "tenant", "workflow_run", "severity", "title", "delivery_status")
    # Filter by tenant, severity, and delivery status.
    list_filter = ("tenant", "severity", "delivery_status")
