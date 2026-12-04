"""
WhatsApp Cloud API webhook ingestion, tenant-scoped idempotency, and status callback handling.
[Part: Webhook Ingestion, Duplicate Protection & Delivery Status Callbacks]
"""

# Import time to measure ingestion step durations.
import time

# Import uuid to derive fallback idempotency keys when simulator payloads omit wamid.
import uuid

# Import IntegrityError and transaction/F primitives for race-safe DB idempotency enforcement.
from django.db import IntegrityError, transaction
from django.db.models import F

# Import timezone utilities for UTC timestamps.
from django.utils import timezone

# Import models for tenants, webhooks, workflow runs, and step executions.
from ..models import (
    STEP_ORDER_MAP,
    AlertTrigger,
    DeliveryStatus,
    ErrorClassification,
    StepStatus,
    Tenant,
    WebhookEvent,
    WebhookEventType,
    WorkflowRun,
    WorkflowStatus,
    WorkflowStep,
    WorkflowStepExecution,
)

# Import alert and audit logging helpers.
from .alerts import dispatch_alerts_for_run, record_audit_log


def _extract_meta_value(payload: dict) -> dict:
    """
    Extract the inner Meta Cloud API `value` dict from standard webhook envelopes.
    [Part: WhatsApp Cloud API Payload Parser]
    """
    # Support standard Meta format: {"entry": [{"changes": [{"value": {...}}]}]}
    entries = payload.get("entry") or []
    # Check if nested entry/changes structure exists.
    if entries and isinstance(entries, list):
        changes = entries[0].get("changes") or []
        if changes and isinstance(changes, list):
            value = changes[0].get("value")
            if isinstance(value, dict):
                return value
    # Fall back to flat payload if simulator or test submitted a simplified `value` dictionary.
    return payload


def _resolve_tenant(value: dict, tenant_slug: str | None = None) -> Tenant:
    """
    Resolve the owning Tenant by explicit slug or Meta metadata.phone_number_id.
    [Part: Multi-Tenant Webhook Routing]
    """
    # Prefer explicit tenant_slug when supplied by URL/header/simulator.
    if tenant_slug:
        return Tenant.objects.get(slug=tenant_slug, is_active=True)
    # Extract WhatsApp Business phone_number_id from Meta webhook metadata block.
    phone_number_id = (value.get("metadata") or {}).get("phone_number_id")
    # Match tenant owning that WhatsApp Business phone_number_id.
    if phone_number_id:
        return Tenant.objects.get(whatsapp_phone_number_id=phone_number_id, is_active=True)
    # Raise clear lookup error if payload lacks both tenant slug and phone_number_id.
    raise Tenant.DoesNotExist("Unable to resolve active Tenant from webhook payload or tenant_slug.")


def ingest_whatsapp_webhook(
    *,
    payload: dict,
    tenant_slug: str | None = None,
    explicit_idempotency_key: str | None = None,
    simulation_flags: dict | None = None,
    defer_execution: bool = False,
) -> dict:
    """
    Ingest either an inbound WhatsApp message or an asynchronous delivery status callback idempotently.
    [Part: Webhook Ingestion & Duplicate Protection]
    """
    # Unwrap Meta Cloud API webhook envelope into the core `value` dictionary.
    value = _extract_meta_value(payload)
    # Resolve which hospitality Tenant owns this webhook event.
    tenant = _resolve_tenant(value, tenant_slug=tenant_slug)

    # Check whether this webhook contains an inbound customer message.
    messages = value.get("messages") or []
    # Check whether this webhook contains an asynchronous delivery status callback.
    statuses = value.get("statuses") or []

    # Route inbound message payloads to the booking workflow initialization handler.
    if messages:
        return _ingest_inbound_message(
            tenant=tenant,
            value=value,
            raw_payload=payload,
            message=messages[0],
            explicit_idempotency_key=explicit_idempotency_key,
            simulation_flags=simulation_flags or {},
            defer_execution=defer_execution,
        )

    # Route delivery status callbacks (`sent`, `delivered`, `read`, `failed`) to Step 5 handler.
    if statuses:
        return _ingest_delivery_status(
            tenant=tenant,
            raw_payload=payload,
            status_obj=statuses[0],
            explicit_idempotency_key=explicit_idempotency_key,
        )

    # Reject empty/unrecognized webhook payloads that have neither messages nor statuses.
    raise ValueError("Webhook payload contains neither 'messages' nor 'statuses'.")


def _ingest_inbound_message(
    *,
    tenant: Tenant,
    value: dict,
    raw_payload: dict,
    message: dict,
    explicit_idempotency_key: str | None,
    simulation_flags: dict,
    defer_execution: bool,
) -> dict:
    """
    Idempotently ingest an inbound WhatsApp booking message and start a WorkflowRun.
    [Part: Steps 1-2 Ingestion & Duplicate Webhook Protection]
    """
    # Import Celery task locally to avoid circular import loops.
    from ..tasks import execute_workflow_step_task

    # Measure webhook ingestion processing latency.
    started_monotonic = time.monotonic()
    # Extract Meta WhatsApp message ID (`wamid`) used for deduplication.
    wamid = message.get("id", "")
    # Extract customer phone number from Meta message object.
    customer_phone = message.get("from", "")
    # Extract inbound text message body (e.g., "I want to book a room this weekend").
    inbound_text = (message.get("text") or {}).get("body", "") or message.get("body", "")
    # Extract optional guest display name from Meta `contacts` profile array.
    contacts = value.get("contacts") or []
    customer_name = (
        ((contacts[0].get("profile") or {}).get("name", "")) if contacts and isinstance(contacts, list) else ""
    )
    # Build deterministic tenant-scoped idempotency key from header or wamid.
    idempotency_key = explicit_idempotency_key or (f"inbound:{wamid}" if wamid else f"inbound:{uuid.uuid4().hex}")

    try:
        # Attempt atomic insert of WebhookEvent + WorkflowRun; DB constraint catches any replay/race.
        with transaction.atomic():
            # Insert WebhookEvent; raises IntegrityError immediately if (tenant, idempotency_key) or wamid exists.
            webhook_event = WebhookEvent.objects.create(
                tenant=tenant,
                wamid=wamid,
                idempotency_key=idempotency_key,
                event_type=WebhookEventType.INBOUND_MESSAGE,
                payload=raw_payload,
            )
            # Initialize parent WorkflowRun for this unique guest inquiry.
            workflow_run = WorkflowRun.objects.create(
                tenant=tenant,
                trigger_event=webhook_event,
                customer_phone=customer_phone,
                customer_name=customer_name,
                inbound_text=inbound_text,
                status=WorkflowStatus.PENDING,
                current_step=WorkflowStep.WEBHOOK_PROCESSED,
                simulation_flags=simulation_flags,
            )
            # Capture completion timestamp for Steps 1 and 2.
            now = timezone.now()
            # Record Step 1 (message_received) as SUCCEEDED in the execution timeline.
            WorkflowStepExecution.objects.create(
                workflow_run=workflow_run,
                step_name=WorkflowStep.MESSAGE_RECEIVED,
                step_order=STEP_ORDER_MAP[WorkflowStep.MESSAGE_RECEIVED],
                attempt_number=1,
                status=StepStatus.SUCCEEDED,
                response_payload={"wamid": wamid, "from": customer_phone},
                duration_ms=1,
                finished_at=now,
            )
            # Calculate Step 2 ingestion latency in milliseconds.
            duration_ms = max(1, int((time.monotonic() - started_monotonic) * 1000))
            # Record Step 2 (webhook_processed) as SUCCEEDED in the execution timeline.
            WorkflowStepExecution.objects.create(
                workflow_run=workflow_run,
                step_name=WorkflowStep.WEBHOOK_PROCESSED,
                step_order=STEP_ORDER_MAP[WorkflowStep.WEBHOOK_PROCESSED],
                attempt_number=1,
                status=StepStatus.SUCCEEDED,
                request_payload={"idempotency_key": idempotency_key},
                response_payload={"parsed_intent": "room_booking_inquiry", "customer_name": customer_name},
                duration_ms=duration_ms,
                finished_at=now,
            )
            # Write immutable AuditLog entry recording successful webhook ingestion.
            record_audit_log(
                tenant=tenant,
                workflow_run=workflow_run,
                actor="system",
                action="webhook_ingested",
                from_status="",
                to_status=WorkflowStatus.PENDING,
                details={
                    "wamid": wamid,
                    "idempotency_key": idempotency_key,
                    "customer_phone": customer_phone,
                },
            )
            # Queue Step 3+ async execution via Celery once transaction commits (unless test defers it).
            if not defer_execution:
                transaction.on_commit(
                    lambda: execute_workflow_step_task.delay(
                        str(workflow_run.id),
                        WorkflowStep.BOOKING_LINK_GENERATED,
                    )
                )

    except IntegrityError:
        # Handle duplicate webhook replay safely outside the rolled-back savepoint.
        with transaction.atomic():
            # Locate existing WebhookEvent matching either idempotency_key or inbound wamid for this tenant.
            existing_event = (
                WebhookEvent.objects.select_for_update()
                .filter(tenant=tenant, event_type=WebhookEventType.INBOUND_MESSAGE)
                .filter(idempotency_key=idempotency_key)
                .first()
            )
            # Fall back to matching by wamid if duplicate arrived with a different header key.
            if existing_event is None and wamid:
                existing_event = (
                    WebhookEvent.objects.select_for_update()
                    .filter(tenant=tenant, event_type=WebhookEventType.INBOUND_MESSAGE, wamid=wamid)
                    .first()
                )
            # Atomically increment duplicate_count and record replay timestamp.
            if existing_event is not None:
                existing_event.duplicate_count = F("duplicate_count") + 1
                existing_event.last_duplicate_at = timezone.now()
                existing_event.save(update_fields=["duplicate_count", "last_duplicate_at"])
                existing_event.refresh_from_db()
                # Look up original WorkflowRun linked to this event.
                existing_run = getattr(existing_event, "workflow_run", None)
                # Write immutable AuditLog entry proving duplicate replay was safely ignored.
                record_audit_log(
                    tenant=tenant,
                    workflow_run=existing_run,
                    actor="system",
                    action="duplicate_ignored",
                    from_status=existing_run.status if existing_run else "",
                    to_status=existing_run.status if existing_run else "",
                    details={
                        "wamid": wamid,
                        "idempotency_key": idempotency_key,
                        "duplicate_count": existing_event.duplicate_count,
                    },
                )
                # Return duplicate response without creating a second WorkflowRun or message.
                return {
                    "status": "duplicate_ignored",
                    "is_duplicate": True,
                    "webhook_event": existing_event,
                    "workflow_run": existing_run,
                }
        # Re-raise unexpected IntegrityError if no matching existing event was found.
        raise

    # Refresh workflow_run in case Celery eager mode executed Steps 3-4 immediately inside on_commit.
    workflow_run.refresh_from_db()
    # Return accepted ingestion result.
    return {
        "status": "accepted",
        "is_duplicate": False,
        "webhook_event": webhook_event,
        "workflow_run": workflow_run,
    }


def _ingest_delivery_status(
    *,
    tenant: Tenant,
    raw_payload: dict,
    status_obj: dict,
    explicit_idempotency_key: str | None,
) -> dict:
    """
    Step 5: Process asynchronous WhatsApp `statuses` callback (sent/delivered/read/failed).
    [Part: Silent Delivery Failure Detection]
    """
    # Extract outbound WhatsApp message ID (`wamid`) reported in the status callback.
    outbound_wamid = status_obj.get("id", "")
    # Extract Meta status string (`sent`, `delivered`, `read`, or `failed`).
    status_value = (status_obj.get("status") or "").lower()
    # Build idempotency key per (wamid, status_value) so `delivered` follows `sent`, while duplicates block.
    idempotency_key = explicit_idempotency_key or f"status:{outbound_wamid}:{status_value}"

    try:
        # Store status WebhookEvent and update matching WorkflowRun atomically.
        with transaction.atomic():
            # Enforce idempotency for repeated status callbacks.
            webhook_event = WebhookEvent.objects.create(
                tenant=tenant,
                wamid=outbound_wamid,
                idempotency_key=idempotency_key,
                event_type=WebhookEventType.DELIVERY_STATUS,
                payload=raw_payload,
            )
            # Correlate status callback back to the WorkflowRun that dispatched this outbound_wamid.
            workflow_run = (
                WorkflowRun.objects.select_for_update()
                .filter(tenant=tenant, outbound_wamid=outbound_wamid)
                .first()
            )
            # If no matching WorkflowRun exists yet, store the event safely and return unmatched status.
            if workflow_run is None:
                return {
                    "status": "unmatched_status_event",
                    "is_duplicate": False,
                    "webhook_event": webhook_event,
                    "workflow_run": None,
                }

            # Capture timestamp and previous run status for audit logging.
            now = timezone.now()
            previous_status = workflow_run.status
            # Determine next attempt number for Step 5 (delivery_confirmed).
            attempt_no = workflow_run.step_executions.filter(step_name=WorkflowStep.DELIVERY_CONFIRMED).count() + 1

            # Handle Meta delivery failure callback (e.g., invalid number or 24-hour window expired).
            if status_value == DeliveryStatus.FAILED:
                # Extract Meta error array from status object if provided.
                errors = status_obj.get("errors") or []
                first_err = errors[0] if errors and isinstance(errors, list) else {}
                meta_code = str(first_err.get("code", "META_DELIVERY_FAILED"))
                meta_title = first_err.get("title") or first_err.get("message") or "WhatsApp delivery failed."
                error_code = f"META_{meta_code}" if not meta_code.startswith("META_") else meta_code

                # Record failed Step 5 execution with exact Meta error payload.
                WorkflowStepExecution.objects.create(
                    workflow_run=workflow_run,
                    step_name=WorkflowStep.DELIVERY_CONFIRMED,
                    step_order=STEP_ORDER_MAP[WorkflowStep.DELIVERY_CONFIRMED],
                    attempt_number=attempt_no,
                    status=StepStatus.FAILED,
                    error_classification=ErrorClassification.PERMANENT,
                    error_code=error_code,
                    error_message=meta_title,
                    response_payload=status_obj,
                    duration_ms=1,
                    finished_at=now,
                )
                # Update WorkflowRun to FAILED so it surfaces immediately on the Failure Dashboard.
                workflow_run.delivery_status = DeliveryStatus.FAILED
                workflow_run.current_step = WorkflowStep.DELIVERY_CONFIRMED
                workflow_run.status = WorkflowStatus.FAILED
                workflow_run.error_classification = ErrorClassification.PERMANENT
                workflow_run.last_error_code = error_code
                workflow_run.last_error_message = meta_title
                workflow_run.last_activity_at = now
                workflow_run.save(
                    update_fields=[
                        "delivery_status",
                        "current_step",
                        "status",
                        "error_classification",
                        "last_error_code",
                        "last_error_message",
                        "last_activity_at",
                    ]
                )
                # Append immutable AuditLog entry for silent delivery failure detection.
                record_audit_log(
                    tenant=tenant,
                    workflow_run=workflow_run,
                    actor="meta_webhook",
                    action="delivery_failed",
                    from_status=previous_status,
                    to_status=WorkflowStatus.FAILED,
                    details={"error_code": error_code, "error_message": meta_title, "wamid": outbound_wamid},
                )
                # Dispatch DELIVERY_FAILED alert notifications to tenant rules.
                dispatch_alerts_for_run(
                    workflow_run=workflow_run,
                    trigger_on=AlertTrigger.DELIVERY_FAILED,
                    title=f"WhatsApp delivery failed for {workflow_run.customer_phone}",
                    message=f"{error_code}: {meta_title}",
                )
                return {
                    "status": "delivery_failed",
                    "is_duplicate": False,
                    "webhook_event": webhook_event,
                    "workflow_run": workflow_run,
                }

            # Handle successful progression callbacks (`sent`, `delivered`, `read`).
            if status_value in (DeliveryStatus.SENT, DeliveryStatus.DELIVERED, DeliveryStatus.READ):
                # Map status value to WorkflowRun.delivery_status.
                workflow_run.delivery_status = status_value
                # Advance current_step to DELIVERY_CONFIRMED unless guest already clicked redirect.
                if workflow_run.current_step != WorkflowStep.REDIRECT_CLICKED:
                    workflow_run.current_step = WorkflowStep.DELIVERY_CONFIRMED
                workflow_run.last_activity_at = now
                workflow_run.save(update_fields=["delivery_status", "current_step", "last_activity_at"])

                # Record Step 5 confirmation in timeline when message is delivered or read.
                if status_value in (DeliveryStatus.DELIVERED, DeliveryStatus.READ):
                    WorkflowStepExecution.objects.create(
                        workflow_run=workflow_run,
                        step_name=WorkflowStep.DELIVERY_CONFIRMED,
                        step_order=STEP_ORDER_MAP[WorkflowStep.DELIVERY_CONFIRMED],
                        attempt_number=attempt_no,
                        status=StepStatus.SUCCEEDED,
                        response_payload=status_obj,
                        duration_ms=1,
                        finished_at=now,
                    )
                # Write immutable AuditLog recording delivery progression.
                record_audit_log(
                    tenant=tenant,
                    workflow_run=workflow_run,
                    actor="meta_webhook",
                    action=f"delivery_{status_value}",
                    from_status=previous_status,
                    to_status=workflow_run.status,
                    details={"wamid": outbound_wamid, "delivery_status": status_value},
                )

            return {
                "status": f"delivery_{status_value}",
                "is_duplicate": False,
                "webhook_event": webhook_event,
                "workflow_run": workflow_run,
            }

    except IntegrityError:
        # Increment duplicate counter safely when Meta replays the exact same delivery status callback.
        with transaction.atomic():
            existing_event = (
                WebhookEvent.objects.select_for_update()
                .filter(tenant=tenant, idempotency_key=idempotency_key)
                .first()
            )
            if existing_event is not None:
                existing_event.duplicate_count = F("duplicate_count") + 1
                existing_event.last_duplicate_at = timezone.now()
                existing_event.save(update_fields=["duplicate_count", "last_duplicate_at"])
                existing_event.refresh_from_db()
                return {
                    "status": "duplicate_ignored",
                    "is_duplicate": True,
                    "webhook_event": existing_event,
                    "workflow_run": None,
                }
        raise
