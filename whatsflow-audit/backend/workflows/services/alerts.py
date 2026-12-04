"""
Immutable audit logging and multi-tenant alert dispatch services.
[Part: Immutable Audit Trail & Alerting Engine]
"""

# Import logging so local/log-channel alerts also appear in standard application logs.
import logging

# Import httpx to deliver alert payloads to external Slack or webhook destinations.
import httpx

# Import Django settings to apply consistent outbound HTTP timeout limits.
from django.conf import settings

# Import models needed to persist immutable audit entries and alert notifications.
from ..models import AlertChannel, AlertNotification, AlertRule, AuditLog, Tenant, WorkflowRun

# Create module-level logger scoped to WhatsFlow Audit alerting.
logger = logging.getLogger(__name__)


def record_audit_log(
    *,
    tenant: Tenant,
    actor: str,
    action: str,
    workflow_run: WorkflowRun | None = None,
    from_status: str = "",
    to_status: str = "",
    details: dict | None = None,
) -> AuditLog:
    """
    Append an immutable AuditLog entry describing a workflow transition or operator action.
    [Part: Immutable Audit & Compliance Trail]
    """
    # Create and insert a brand-new append-only AuditLog record in the database.
    return AuditLog.objects.create(
        # Associate the log entry with the owning hotel tenant.
        tenant=tenant,
        # Link the specific WorkflowRun if applicable.
        workflow_run=workflow_run,
        # Record who triggered the event (system, celery_worker, celery_beat, operator:<user>).
        actor=actor,
        # Record standardized action key for filtering in the React Audit Log view.
        action=action,
        # Capture previous status before transition.
        from_status=from_status,
        # Capture resulting status after transition.
        to_status=to_status,
        # Store structured contextual metadata (step, error code, operator reason, etc.).
        details=details or {},
    )


def dispatch_alerts_for_run(
    *,
    workflow_run: WorkflowRun,
    trigger_on: str,
    title: str,
    message: str,
    severity: str = "critical",
    actor: str = "system",
) -> list[AlertNotification]:
    """
    Evaluate active tenant AlertRules for a failure trigger and emit AlertNotifications.
    [Part: Multi-Tenant Alerting Engine]
    """
    # Query all active AlertRules matching this tenant and specific failure trigger condition.
    rules = list(
        AlertRule.objects.filter(
            tenant=workflow_run.tenant,
            trigger_on=trigger_on,
            is_active=True,
        )
    )
    # Build canonical alert payload used across log, webhook, and Slack channels.
    base_payload = {
        "workflow_run_id": str(workflow_run.id),
        "tenant_slug": workflow_run.tenant.slug,
        "customer_phone": workflow_run.customer_phone,
        "status": workflow_run.status,
        "current_step": workflow_run.current_step,
        "error_code": workflow_run.last_error_code,
        "error_message": workflow_run.last_error_message,
        "trigger_on": trigger_on,
        "severity": severity,
        "title": title,
        "message": message,
    }
    # Collect created AlertNotification instances to return to callers/tests.
    created_notifications: list[AlertNotification] = []

    # If the tenant has no explicit rules configured, still record a default internal alert.
    if not rules:
        # Persist a fallback notification so the Failure Dashboard always surfaces critical alerts.
        notification = AlertNotification.objects.create(
            tenant=workflow_run.tenant,
            alert_rule=None,
            workflow_run=workflow_run,
            severity=severity,
            title=title,
            message=message,
            payload=base_payload,
            delivery_status="recorded",
        )
        # Append fallback notification to return list.
        created_notifications.append(notification)
        # Record in AuditLog that a fallback alert was emitted.
        record_audit_log(
            tenant=workflow_run.tenant,
            workflow_run=workflow_run,
            actor=actor,
            action="alert_dispatched",
            details={"notification_id": str(notification.id), "channel": "log", "trigger_on": trigger_on},
        )
        # Return immediately since there are no custom rules to iterate.
        return created_notifications

    # Iterate through every matching active tenant AlertRule to deliver notifications.
    for rule in rules:
        # Default delivery status assumes database/log recording unless external HTTP delivery runs.
        delivery_status = "recorded"
        # Attempt HTTP POST when rule targets an external Webhook or Slack incoming webhook URL.
        if rule.channel in (AlertChannel.WEBHOOK, AlertChannel.SLACK) and rule.destination.startswith("http"):
            # Format payload slightly differently for Slack incoming webhooks vs raw JSON webhooks.
            outbound_body = (
                {"text": f"[{severity.upper()}] {title}\n{message}"}
                if rule.channel == AlertChannel.SLACK
                else base_payload
            )
            try:
                # Send HTTP POST with strict configured timeout so alert dispatch never hangs workers.
                response = httpx.post(
                    rule.destination,
                    json=outbound_body,
                    timeout=settings.WHATSFLOW_HTTP_TIMEOUT_SECONDS,
                )
                # Verify 2xx HTTP response from the external alert receiver.
                response.raise_for_status()
                # Mark delivery_status as 'sent' once external endpoint acknowledges receipt.
                delivery_status = "sent"
            except Exception as exc:
                # Log external alert delivery error without crashing the main failure recording flow.
                logger.warning("Alert delivery failed for rule %s: %s", rule.id, exc)
                # Mark notification delivery_status as 'failed' so ops sees webhook issues too.
                delivery_status = "failed"
        else:
            # Emit structured log line for AlertChannel.LOG or non-URL local destinations.
            logger.error("ALERT [%s] (%s): %s - %s", workflow_run.tenant.slug, severity, title, message)

        # Persist AlertNotification row in the database for the React Alerts feed.
        notification = AlertNotification.objects.create(
            tenant=workflow_run.tenant,
            alert_rule=rule,
            workflow_run=workflow_run,
            severity=severity,
            title=title,
            message=message,
            payload=base_payload,
            delivery_status=delivery_status,
        )
        # Track created notification in result list.
        created_notifications.append(notification)
        # Write immutable AuditLog entry recording alert dispatch outcome.
        record_audit_log(
            tenant=workflow_run.tenant,
            workflow_run=workflow_run,
            actor=actor,
            action="alert_dispatched",
            details={
                "notification_id": str(notification.id),
                "rule_id": str(rule.id),
                "channel": rule.channel,
                "delivery_status": delivery_status,
                "trigger_on": trigger_on,
            },
        )

    # Return all generated AlertNotification rows.
    return created_notifications
