"""
Built-in WhatsApp Cloud API & Failure Scenario Simulator service.
[Part: Scenario Simulator for Local Testing Without Paid APIs]
"""

# Import timedelta to backdate last_activity_at when simulating stalled mid-flight workflows.
# Import uuid to generate unique WhatsApp message IDs (`wamid`) per simulation run.
import uuid
from datetime import timedelta

# Import timezone utilities for UTC timestamps.
from django.utils import timezone

# Import models needed to resolve tenants and adjust timestamps in stall simulation.
from ..models import Tenant, WorkflowRun, WorkflowStatus, WorkflowStep

# Import engine functions for stall watchdog and tracked redirect simulation.
from .engine import detect_stalled_workflows, handle_tracked_redirect

# Import webhook ingestion service so simulated events exercise the exact production pipeline.
from .ingestion import ingest_whatsapp_webhook


def build_meta_inbound_payload(
    *,
    phone_number_id: str,
    wamid: str,
    customer_phone: str,
    customer_name: str,
    inbound_text: str,
) -> dict:
    """
    Construct an authentic Meta WhatsApp Cloud API inbound message webhook JSON envelope.
    [Part: WhatsApp Cloud API Payload Simulator]
    """
    # Return nested Meta entry/changes/value structure matching real WhatsApp Cloud API webhooks.
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WHATSAPP_BUSINESS_ACCOUNT_ID",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "15550001234",
                                "phone_number_id": phone_number_id,
                            },
                            "contacts": [
                                {
                                    "profile": {"name": customer_name},
                                    "wa_id": customer_phone,
                                }
                            ],
                            "messages": [
                                {
                                    "from": customer_phone,
                                    "id": wamid,
                                    "timestamp": str(int(timezone.now().timestamp())),
                                    "text": {"body": inbound_text},
                                    "type": "text",
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def build_meta_status_payload(
    *,
    phone_number_id: str,
    outbound_wamid: str,
    recipient_phone: str,
    status_value: str,
    errors: list[dict] | None = None,
) -> dict:
    """
    Construct an authentic Meta WhatsApp Cloud API delivery `statuses` webhook envelope.
    [Part: WhatsApp Delivery Status Simulator]
    """
    # Build status entry matching Meta Cloud API `statuses` schema.
    status_entry: dict = {
        "id": outbound_wamid,
        "status": status_value,
        "timestamp": str(int(timezone.now().timestamp())),
        "recipient_id": recipient_phone,
    }
    # Attach Meta error objects when simulating a failed delivery callback.
    if errors:
        status_entry["errors"] = errors
    # Wrap inside standard Meta Cloud API webhook envelope.
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WHATSAPP_BUSINESS_ACCOUNT_ID",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "15550001234",
                                "phone_number_id": phone_number_id,
                            },
                            "statuses": [status_entry],
                        },
                    }
                ],
            }
        ],
    }


def run_simulation_scenario(
    *,
    scenario: str,
    tenant_slug: str | None = None,
    customer_phone: str = "+15550109988",
    customer_name: str = "Alex Rivera",
    inbound_text: str = "Hi! I want to book a deluxe room for this weekend.",
) -> dict:
    """
    Execute one of the 8 end-to-end reliability scenarios through the live WhatsFlow Audit pipeline.
    [Part: Built-in Scenario Simulator]
    """
    # Resolve requested tenant or fall back to the first active tenant in the database.
    if tenant_slug:
        tenant = Tenant.objects.get(slug=tenant_slug, is_active=True)
    else:
        tenant = Tenant.objects.filter(is_active=True).order_by("created_at").first()
        if tenant is None:
            raise Tenant.DoesNotExist("No active Tenant found. Create a tenant or run seed_demo first.")

    # Generate unique incoming WhatsApp message ID for this simulated scenario.
    wamid = f"wamid.SIM.{uuid.uuid4().hex[:16]}"
    # Build realistic Meta inbound payload.
    inbound_payload = build_meta_inbound_payload(
        phone_number_id=tenant.whatsapp_phone_number_id,
        wamid=wamid,
        customer_phone=customer_phone,
        customer_name=customer_name,
        inbound_text=inbound_text,
    )

    # Scenario 1: Happy path -> inbound -> PMS link -> WhatsApp dispatch -> delivered -> redirect click.
    if scenario == "happy_path":
        ingest_result = ingest_whatsapp_webhook(payload=inbound_payload, tenant_slug=tenant.slug)
        run = ingest_result["workflow_run"]
        # Simulate asynchronous Meta delivery confirmation (`delivered`).
        status_payload = build_meta_status_payload(
            phone_number_id=tenant.whatsapp_phone_number_id,
            outbound_wamid=run.outbound_wamid,
            recipient_phone=run.customer_phone,
            status_value="delivered",
        )
        ingest_whatsapp_webhook(payload=status_payload, tenant_slug=tenant.slug)
        # Simulate guest clicking the tracked /r/<token>/ booking link.
        run, _ = handle_tracked_redirect(run.redirect_token)
        return {
            "scenario": scenario,
            "summary": "Happy path completed end-to-end (delivered + redirect clicked).",
            "workflow_run": run,
        }

    # Scenario 2: Transient PMS timeout once -> Celery auto-retries and recovers cleanly.
    if scenario == "pms_timeout_recover":
        ingest_result = ingest_whatsapp_webhook(
            payload=inbound_payload,
            tenant_slug=tenant.slug,
            simulation_flags={"simulate_pms_timeout_attempts": 1},
        )
        run = ingest_result["workflow_run"]
        return {
            "scenario": scenario,
            "summary": "PMS timed out on attempt 1 and recovered automatically on retry attempt 2.",
            "workflow_run": run,
        }

    # Scenario 3: Transient PMS timeout exceeds max_retries -> marked FAILED + alert dispatched.
    if scenario == "pms_timeout_exhausted":
        ingest_result = ingest_whatsapp_webhook(
            payload=inbound_payload,
            tenant_slug=tenant.slug,
            simulation_flags={"simulate_pms_timeout_attempts": 10},
        )
        run = ingest_result["workflow_run"]
        return {
            "scenario": scenario,
            "summary": "PMS timed out repeatedly; retries exhausted, marked FAILED, and alert fired.",
            "workflow_run": run,
        }

    # Scenario 4: Permanent 400 error from PMS -> skips retries, fails immediately, fires alert.
    if scenario == "pms_permanent_4xx":
        ingest_result = ingest_whatsapp_webhook(
            payload=inbound_payload,
            tenant_slug=tenant.slug,
            simulation_flags={"simulate_pms_permanent_4xx": True},
        )
        run = ingest_result["workflow_run"]
        return {
            "scenario": scenario,
            "summary": "PMS returned permanent HTTP 400; skipped retries and alerted operations.",
            "workflow_run": run,
        }

    # Scenario 5: Meta replays the exact same webhook twice -> second replay blocked idempotently.
    if scenario == "duplicate_webhook":
        first_result = ingest_whatsapp_webhook(payload=inbound_payload, tenant_slug=tenant.slug)
        second_result = ingest_whatsapp_webhook(payload=inbound_payload, tenant_slug=tenant.slug)
        run = first_result["workflow_run"]
        run.refresh_from_db()
        return {
            "scenario": scenario,
            "summary": (
                f"Duplicate webhook blocked safely (duplicate_count={second_result['webhook_event'].duplicate_count})."
            ),
            "workflow_run": run,
        }

    # Scenario 6: Outbound link sent, then Meta sends `statuses: failed` (24h window expired / 131026).
    if scenario == "silent_delivery_failure":
        ingest_result = ingest_whatsapp_webhook(payload=inbound_payload, tenant_slug=tenant.slug)
        run = ingest_result["workflow_run"]
        failed_status_payload = build_meta_status_payload(
            phone_number_id=tenant.whatsapp_phone_number_id,
            outbound_wamid=run.outbound_wamid,
            recipient_phone=run.customer_phone,
            status_value="failed",
            errors=[
                {
                    "code": 131026,
                    "title": "Message undeliverable: 24-hour customer service window expired or invalid number.",
                }
            ],
        )
        status_result = ingest_whatsapp_webhook(payload=failed_status_payload, tenant_slug=tenant.slug)
        run = status_result["workflow_run"]
        return {
            "scenario": scenario,
            "summary": "Meta reported silent delivery failure (131026); marked FAILED and dispatched alert.",
            "workflow_run": run,
        }

    # Scenario 7: Worker stalled mid-journey -> backdate activity and run Celery Beat watchdog.
    if scenario == "stalled_workflow":
        ingest_result = ingest_whatsapp_webhook(
            payload=inbound_payload,
            tenant_slug=tenant.slug,
            defer_execution=True,
        )
        run = ingest_result["workflow_run"]
        # Put run into IN_PROGRESS at Step 3 and backdate last_activity_at past tenant stall timeout.
        WorkflowRun.objects.filter(id=run.id).update(
            status=WorkflowStatus.IN_PROGRESS,
            current_step=WorkflowStep.BOOKING_LINK_GENERATED,
            last_activity_at=timezone.now() - timedelta(seconds=tenant.stall_timeout_seconds + 120),
        )
        # Invoke the Celery Beat watchdog logic immediately so operator sees STALLED status.
        detect_stalled_workflows()
        run.refresh_from_db()
        return {
            "scenario": scenario,
            "summary": "Simulated silent mid-flight stall; watchdog detected timeout and marked STALLED.",
            "workflow_run": run,
        }

    # Scenario 8: Link generated empty -> customer clicks /r/<token>/ -> broken redirect caught & alerted.
    if scenario == "broken_redirect":
        ingest_result = ingest_whatsapp_webhook(
            payload=inbound_payload,
            tenant_slug=tenant.slug,
            simulation_flags={"simulate_broken_redirect": True},
        )
        run = ingest_result["workflow_run"]
        run, _ = handle_tracked_redirect(run.redirect_token)
        return {
            "scenario": scenario,
            "summary": "Customer clicked tracked redirect with missing booking URL; flagged FAILED + alerted.",
            "workflow_run": run,
        }

    # Raise ValueError if caller passed an unsupported scenario string.
    raise ValueError(f"Unsupported simulation scenario: {scenario}")
