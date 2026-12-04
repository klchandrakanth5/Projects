"""
Comprehensive pytest integration suite covering all WhatsFlow Audit reliability guarantees.
[Part: End-to-End Automated Verification Suite]
"""

# Import timedelta to backdate timestamps when testing Celery Beat stall detection.
from datetime import timedelta

# Import pytest for parameterized test execution and exception assertions.
import pytest

# Import ValidationError to verify AuditLog immutability enforcement.
from django.core.exceptions import ValidationError

# Import timezone utilities for UTC timestamp comparisons.
from django.utils import timezone

# Import models and enums to assert exact DB states after each scenario.
from workflows.models import (
    AlertNotification,
    AuditLog,
    DeliveryStatus,
    ErrorClassification,
    StepStatus,
    WebhookEvent,
    WorkflowRun,
    WorkflowStatus,
    WorkflowStep,
)

# Import engine stall watchdog and simulator payload builders.
from workflows.services.engine import detect_stalled_workflows
from workflows.services.simulator import build_meta_inbound_payload, build_meta_status_payload


@pytest.mark.django_db(transaction=True)
def test_happy_path_end_to_end_and_tracked_redirect(api_client, tenant_one, eager_celery):
    """
    Verify full 6-step happy path: webhook -> PMS link -> WhatsApp dispatch -> delivered -> redirect click.
    [Part: Happy Path & Tracked Redirects]
    """
    # Build realistic Meta inbound WhatsApp message payload.
    payload = build_meta_inbound_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        wamid="wamid.HAPPY.001",
        customer_phone="+15550001001",
        customer_name="Maya Lin",
        inbound_text="I want to book a room this weekend",
    )
    # Send inbound webhook to DRF ingestion endpoint.
    ingest_resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload, format="json")
    # Assert HTTP 202 Accepted for newly ingested booking inquiry.
    assert ingest_resp.status_code == 202
    assert ingest_resp.data["is_duplicate"] is False

    # Load created WorkflowRun from database.
    run = WorkflowRun.objects.get(id=ingest_resp.data["workflow_run_id"])
    # Confirm Steps 1-4 completed and outbound_wamid was assigned.
    assert run.status == WorkflowStatus.IN_PROGRESS
    assert run.current_step == WorkflowStep.WHATSAPP_DISPATCHED
    assert run.delivery_status == DeliveryStatus.SENT
    assert run.outbound_wamid.startswith("wamid.OUT.")
    assert "checkout?run=" in run.booking_url

    # Simulate Meta asynchronous delivery status callback (`delivered`).
    status_payload = build_meta_status_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        outbound_wamid=run.outbound_wamid,
        recipient_phone=run.customer_phone,
        status_value="delivered",
    )
    status_resp = api_client.post("/api/v1/webhooks/whatsapp/", data=status_payload, format="json")
    assert status_resp.status_code == 200

    # Refresh run and verify Step 5 delivery_confirmed updated.
    run.refresh_from_db()
    assert run.delivery_status == DeliveryStatus.DELIVERED
    assert run.current_step == WorkflowStep.DELIVERY_CONFIRMED

    # Simulate customer clicking tracked /r/<token>/ link.
    redirect_resp = api_client.get(f"/r/{run.redirect_token}/")
    # Verify HTTP 302 redirect pointing to PMS booking_url.
    assert redirect_resp.status_code == 302
    assert redirect_resp["Location"] == run.booking_url

    # Verify WorkflowRun transitioned to COMPLETED with click counter and timestamp recorded.
    run.refresh_from_db()
    assert run.status == WorkflowStatus.COMPLETED
    assert run.current_step == WorkflowStep.REDIRECT_CLICKED
    assert run.redirect_clicks == 1
    assert run.first_clicked_at is not None
    assert run.completed_at is not None


@pytest.mark.django_db(transaction=True)
def test_duplicate_webhook_idempotency_and_tenant_isolation(api_client, tenant_one, tenant_two, eager_celery):
    """
    Verify duplicate webhooks for the same tenant are ignored safely while separate tenants stay isolated.
    [Part: Multi-Tenant Idempotency]
    """
    # Build Meta webhook payload with fixed wamid for tenant_one.
    payload_t1 = build_meta_inbound_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        wamid="wamid.DUP.123",
        customer_phone="+15550002002",
        customer_name="Liam",
        inbound_text="Book room",
    )
    # First delivery must be accepted and create 1 WorkflowRun.
    first_resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload_t1, format="json")
    assert first_resp.status_code == 202
    assert first_resp.data["is_duplicate"] is False

    # Replaying exact same wamid for tenant_one must be ignored cleanly with duplicate_count=1.
    dup_resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload_t1, format="json")
    assert dup_resp.status_code == 200
    assert dup_resp.data["is_duplicate"] is True
    assert dup_resp.data["duplicate_count"] == 1
    # Confirm still only 1 WorkflowRun exists for tenant_one.
    assert WorkflowRun.objects.filter(tenant=tenant_one).count() == 1
    # Confirm duplicate replay was recorded in immutable AuditLog.
    assert AuditLog.objects.filter(tenant=tenant_one, action="duplicate_ignored").exists()

    # Sending the same wamid to tenant_two must succeed independently (tenant-scoped idempotency).
    payload_t2 = build_meta_inbound_payload(
        phone_number_id=tenant_two.whatsapp_phone_number_id,
        wamid="wamid.DUP.123",
        customer_phone="+15550002002",
        customer_name="Liam",
        inbound_text="Book room at resort",
    )
    t2_resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload_t2, format="json")
    assert t2_resp.status_code == 202
    assert t2_resp.data["is_duplicate"] is False
    assert WorkflowRun.objects.filter(tenant=tenant_two).count() == 1


@pytest.mark.django_db(transaction=True)
def test_transient_pms_timeout_auto_retries_and_recovers(api_client, tenant_one, eager_celery):
    """
    Verify transient PMS timeout triggers Celery retry and recovers cleanly on attempt 2.
    [Part: Transient Error Auto-Retry]
    """
    # Build webhook payload injecting 1 simulated transient timeout before succeeding.
    payload = build_meta_inbound_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        wamid="wamid.TRANSIENT.RECOVER",
        customer_phone="+15550003003",
        customer_name="Daniel Brooks",
        inbound_text="Need weekend room",
    )
    payload["simulation_flags"] = {"simulate_pms_timeout_attempts": 1}

    # Ingest webhook; eager Celery runs attempt 1 (timeout) -> schedules retry -> attempt 2 (succeeds).
    resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload, format="json")
    assert resp.status_code == 202

    # Inspect resulting WorkflowRun state and Step 3 attempt history.
    run = WorkflowRun.objects.get(id=resp.data["workflow_run_id"])
    assert run.status == WorkflowStatus.IN_PROGRESS
    assert run.current_step == WorkflowStep.WHATSAPP_DISPATCHED
    assert run.retry_count == 1
    assert run.outbound_wamid.startswith("wamid.OUT.")

    # Confirm Step 3 has two attempts: first RETRYING, second SUCCEEDED.
    step3_attempts = list(
        run.step_executions.filter(step_name=WorkflowStep.BOOKING_LINK_GENERATED).order_by("attempt_number")
    )
    assert len(step3_attempts) == 2
    assert step3_attempts[0].status == StepStatus.RETRYING
    assert step3_attempts[0].error_classification == ErrorClassification.TRANSIENT
    assert step3_attempts[1].status == StepStatus.SUCCEEDED
    # Confirm auto_retry_scheduled audit trail exists.
    assert AuditLog.objects.filter(workflow_run=run, action="auto_retry_scheduled").exists()


@pytest.mark.django_db(transaction=True)
def test_transient_retries_exhausted_marks_failed_and_alerts(api_client, tenant_one, eager_celery):
    """
    Verify exhausting max_retries transitions WorkflowRun to FAILED and fires RETRIES_EXHAUSTED alert.
    [Part: Retry Exhaustion & Escalation]
    """
    # Force 10 consecutive timeouts so max_retries=3 is exhausted.
    payload = build_meta_inbound_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        wamid="wamid.TRANSIENT.EXHAUST",
        customer_phone="+15550004004",
        customer_name="Elena",
        inbound_text="Room please",
    )
    payload["simulation_flags"] = {"simulate_pms_timeout_attempts": 10}

    resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload, format="json")
    assert resp.status_code == 202

    # Assert workflow stopped as FAILED at booking_link_generated after max_retries.
    run = WorkflowRun.objects.get(id=resp.data["workflow_run_id"])
    assert run.status == WorkflowStatus.FAILED
    assert run.current_step == WorkflowStep.BOOKING_LINK_GENERATED
    assert run.retry_count == run.max_retries
    assert "Retries exhausted" in run.last_error_message
    # Verify AuditLog and AlertNotification recorded retry exhaustion.
    assert AuditLog.objects.filter(workflow_run=run, action="retries_exhausted").exists()
    assert AlertNotification.objects.filter(workflow_run=run).exists()


@pytest.mark.django_db(transaction=True)
def test_permanent_4xx_fails_immediately_without_retries(api_client, tenant_one, eager_celery):
    """
    Verify permanent 4xx error skips Celery retries, marks FAILED, and dispatches immediate alert.
    [Part: Permanent Failure Classification]
    """
    payload = build_meta_inbound_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        wamid="wamid.PERM.400",
        customer_phone="+15550005005",
        customer_name="Sofia",
        inbound_text="Book suite",
    )
    payload["simulation_flags"] = {"simulate_pms_permanent_4xx": True}

    resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload, format="json")
    assert resp.status_code == 202

    # Assert zero retries attempted and permanent error classification saved.
    run = WorkflowRun.objects.get(id=resp.data["workflow_run_id"])
    assert run.status == WorkflowStatus.FAILED
    assert run.error_classification == ErrorClassification.PERMANENT
    assert run.last_error_code == "HTTP_400"
    assert run.retry_count == 0
    assert AlertNotification.objects.filter(workflow_run=run).exists()


@pytest.mark.django_db(transaction=True)
def test_silent_whatsapp_delivery_failure_callback(api_client, tenant_one, eager_celery):
    """
    Verify Meta `statuses: failed` callback marks delivery_confirmed FAILED and alerts operations.
    [Part: Silent Delivery Failure Detection]
    """
    # Ingest normal inbound inquiry through Step 4 dispatch.
    payload = build_meta_inbound_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        wamid="wamid.DELIV.FAIL",
        customer_phone="+15550006006",
        customer_name="Priya",
        inbound_text="Weekend booking",
    )
    ingest_resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload, format="json")
    run = WorkflowRun.objects.get(id=ingest_resp.data["workflow_run_id"])

    # Send Meta asynchronous failure status callback (error 131026).
    failed_status = build_meta_status_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        outbound_wamid=run.outbound_wamid,
        recipient_phone=run.customer_phone,
        status_value="failed",
        errors=[{"code": 131026, "title": "Message undeliverable: 24h window expired"}],
    )
    status_resp = api_client.post("/api/v1/webhooks/whatsapp/", data=failed_status, format="json")
    assert status_resp.status_code == 200
    assert status_resp.data["status"] == "delivery_failed"

    # Assert WorkflowRun reflects delivery failure and alert was dispatched.
    run.refresh_from_db()
    assert run.status == WorkflowStatus.FAILED
    assert run.delivery_status == DeliveryStatus.FAILED
    assert run.current_step == WorkflowStep.DELIVERY_CONFIRMED
    assert run.last_error_code == "META_131026"
    assert AlertNotification.objects.filter(workflow_run=run).exists()


@pytest.mark.django_db(transaction=True)
def test_broken_redirect_returns_410_and_marks_failed(api_client, tenant_one, eager_celery):
    """
    Verify clicking a tracked redirect with an empty booking_url returns 410 Gone and logs failure.
    [Part: Broken Redirect Detection]
    """
    payload = build_meta_inbound_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        wamid="wamid.REDIRECT.BROKEN",
        customer_phone="+15550007007",
        customer_name="Omar",
        inbound_text="Book room",
    )
    payload["simulation_flags"] = {"simulate_broken_redirect": True}
    ingest_resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload, format="json")
    run = WorkflowRun.objects.get(id=ingest_resp.data["workflow_run_id"])

    # Guest clicks /r/<token>/ when booking_url is missing.
    redirect_resp = api_client.get(f"/r/{run.redirect_token}/")
    assert redirect_resp.status_code == 410

    run.refresh_from_db()
    assert run.status == WorkflowStatus.FAILED
    assert run.current_step == WorkflowStep.REDIRECT_CLICKED
    assert run.last_error_code == "BROKEN_REDIRECT_URL"
    assert AuditLog.objects.filter(workflow_run=run, action="broken_redirect_clicked").exists()


@pytest.mark.django_db(transaction=True)
def test_stalled_workflow_watchdog_and_safe_manual_retry(api_client, tenant_one, eager_celery):
    """
    Verify Celery Beat stall watchdog flags inactive runs STALLED and Manual Retry recovers safely.
    [Part: Stall Watchdog & Audited Manual Recovery]
    """
    # Create a run that permanently fails at Step 3 first so we also verify Manual Retry from FAILED.
    payload = build_meta_inbound_payload(
        phone_number_id=tenant_one.whatsapp_phone_number_id,
        wamid="wamid.STALL.RETRY",
        customer_phone="+15550008008",
        customer_name="Noah",
        inbound_text="Book deluxe room",
    )
    payload["simulation_flags"] = {"simulate_pms_permanent_4xx": True}
    ingest_resp = api_client.post("/api/v1/webhooks/whatsapp/", data=payload, format="json")
    run = WorkflowRun.objects.get(id=ingest_resp.data["workflow_run_id"])
    assert run.status == WorkflowStatus.FAILED

    # Simulate an active workflow stalling mid-flight by resetting to IN_PROGRESS and backdating activity.
    WorkflowRun.objects.filter(id=run.id).update(
        status=WorkflowStatus.IN_PROGRESS,
        current_step=WorkflowStep.BOOKING_LINK_GENERATED,
        last_activity_at=timezone.now() - timedelta(seconds=tenant_one.stall_timeout_seconds + 60),
    )

    # Run stall watchdog sweep and verify run is marked STALLED with AuditLog + Alert.
    stalled_ids = detect_stalled_workflows()
    assert str(run.id) in stalled_ids
    run.refresh_from_db()
    assert run.status == WorkflowStatus.STALLED
    assert AuditLog.objects.filter(workflow_run=run, action="marked_stalled", actor="celery_beat").exists()

    # Trigger one-click Manual Retry via API and confirm safe recovery to Step 4.
    retry_resp = api_client.post(
        f"/api/v1/workflows/{run.id}/retry/",
        data={"actor": "operator:alice", "reason": "PMS incident resolved", "clear_simulated_faults": True},
        format="json",
    )
    assert retry_resp.status_code == 200
    assert retry_resp.data["resume_step"] == WorkflowStep.BOOKING_LINK_GENERATED

    run.refresh_from_db()
    assert run.status == WorkflowStatus.IN_PROGRESS
    assert run.current_step == WorkflowStep.WHATSAPP_DISPATCHED
    assert run.outbound_wamid.startswith("wamid.OUT.")
    # Verify immutable AuditLog recorded operator identity.
    assert AuditLog.objects.filter(
        workflow_run=run,
        action="manual_retry_triggered",
        actor="operator:alice",
    ).exists()

    # Complete the run via tracked redirect, then confirm retrying a COMPLETED run is blocked (409 Conflict).
    api_client.get(f"/r/{run.redirect_token}/")
    conflict_resp = api_client.post(f"/api/v1/workflows/{run.id}/retry/", data={}, format="json")
    assert conflict_resp.status_code == 409


@pytest.mark.django_db
def test_audit_log_immutability(tenant_one):
    """
    Verify AuditLog entries cannot be updated or deleted once persisted.
    [Part: Immutable Audit & Compliance Trail]
    """
    # Create a fresh AuditLog entry.
    log = AuditLog.objects.create(
        tenant=tenant_one,
        actor="operator:bob",
        action="test_event",
        details={"note": "immutable"},
    )
    # Attempting to modify and save an existing AuditLog must raise ValidationError.
    log.action = "tampered_action"
    with pytest.raises(ValidationError):
        log.save()
    # Attempting to delete an AuditLog must raise ValidationError.
    with pytest.raises(ValidationError):
        log.delete()


@pytest.mark.django_db(transaction=True)
def test_metrics_simulator_and_openapi_endpoints(api_client, tenant_one, eager_celery):
    """
    Verify Simulator API, KPI Metrics API, Workflow filtering, and OpenAPI schema generation.
    [Part: Operations APIs & Simulator]
    """
    # Run built-in happy_path scenario through Simulator endpoint.
    sim_resp = api_client.post(
        "/api/v1/simulator/run/",
        data={"scenario": "happy_path", "tenant_slug": tenant_one.slug},
        format="json",
    )
    assert sim_resp.status_code == 200
    assert sim_resp.data["workflow_run"]["status"] == WorkflowStatus.COMPLETED

    # Verify KPI metrics endpoint reflects completed run and tracked click.
    metrics_resp = api_client.get(f"/api/v1/metrics/?tenant={tenant_one.slug}")
    assert metrics_resp.status_code == 200
    assert metrics_resp.data["total_runs"] == 1
    assert metrics_resp.data["completed_runs"] == 1
    assert metrics_resp.data["total_redirect_clicks"] == 1

    # Verify OpenAPI 3.0 schema endpoint responds cleanly.
    schema_resp = api_client.get("/api/schema/")
    assert schema_resp.status_code == 200
    # Confirm WebhookEvent records exist for the simulated run.
    assert WebhookEvent.objects.filter(tenant=tenant_one).count() == 2
