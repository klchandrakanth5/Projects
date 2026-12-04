"""
Core Workflow Execution Engine, Manual Recovery, Tracked Redirects, and Stall Watchdog.
[Part: Workflow Step Execution, Manual Retry Recovery, Tracked Redirects & Stall Detection]
"""

# Import datetime timedelta for computing tenant stall timeout thresholds.
# Import time to measure step execution latency in milliseconds.
import time

# Import uuid to generate deterministic simulated outbound message IDs.
import uuid
from datetime import timedelta

# Import httpx for calling external PMS booking APIs and WhatsApp Cloud API with timeouts.
import httpx

# Import settings for HTTP timeout and public base URL configuration.
from django.conf import settings

# Import transaction and F expressions for atomic state locking and click counters.
from django.db import transaction
from django.db.models import F

# Import timezone utilities for UTC timestamp updates.
from django.utils import timezone

# Import domain exceptions and httpx error classifiers.
from ..errors import PermanentStepError, TransientStepError, build_error_from_httpx_exc

# Import models representing workflow runs, steps, delivery statuses, and alert triggers.
from ..models import (
    STEP_ORDER_MAP,
    AlertTrigger,
    DeliveryStatus,
    ErrorClassification,
    StepStatus,
    WorkflowRun,
    WorkflowStatus,
    WorkflowStep,
    WorkflowStepExecution,
)

# Import audit logging and alert dispatch helpers.
from .alerts import dispatch_alerts_for_run, record_audit_log


def _next_attempt_number(workflow_run: WorkflowRun, step_name: str) -> int:
    """
    Calculate the next sequential attempt_number for a given WorkflowRun step.
    [Part: Step Execution Timeline]
    """
    # Count existing attempts for this run + step and increment by 1.
    return workflow_run.step_executions.filter(step_name=step_name).count() + 1


def _touch_activity(workflow_run: WorkflowRun, *, step_name: str | None = None, status: str | None = None) -> None:
    """
    Update WorkflowRun activity timestamp and optional step/status fields consistently.
    [Part: Workflow State Machine & Stall Watchdog]
    """
    # Refresh last_activity_at so Celery Beat knows this workflow is actively making progress.
    workflow_run.last_activity_at = timezone.now()
    # Record which fields need updating in SQL.
    update_fields = ["last_activity_at"]
    # Update current_step if provided.
    if step_name is not None:
        workflow_run.current_step = step_name
        update_fields.append("current_step")
    # Update overall workflow status if provided.
    if status is not None:
        workflow_run.status = status
        update_fields.append("status")
    # Persist only modified columns to avoid overwriting concurrent updates.
    workflow_run.save(update_fields=update_fields)


def _execute_booking_link_step(workflow_run: WorkflowRun, attempt_number: int) -> str:
    """
    Step 3: Call external PMS/booking API (or simulator) to generate a guest booking URL.
    [Part: External Booking API Integration & Failure Simulation]
    """
    # Read simulation flags attached to the workflow run for local failure/recovery testing.
    sim = workflow_run.simulation_flags or {}
    # Prepare outbound request payload sent to the PMS booking engine.
    request_payload = {
        "tenant": workflow_run.tenant.slug,
        "customer_phone": workflow_run.customer_phone,
        "customer_name": workflow_run.customer_name,
        "inquiry": workflow_run.inbound_text,
        "workflow_run_id": str(workflow_run.id),
    }
    # Record wall-clock start time for step duration metrics.
    started_monotonic = time.monotonic()
    # Create an active WorkflowStepExecution record so the UI immediately sees the step running.
    step_exec = WorkflowStepExecution.objects.create(
        workflow_run=workflow_run,
        step_name=WorkflowStep.BOOKING_LINK_GENERATED,
        step_order=STEP_ORDER_MAP[WorkflowStep.BOOKING_LINK_GENERATED],
        attempt_number=attempt_number,
        status=StepStatus.RUNNING,
        request_payload=request_payload,
    )

    try:
        # Check if simulation requests a permanent 4xx error (e.g. invalid room rate code / auth error).
        if sim.get("simulate_pms_permanent_4xx"):
            # Simulate an external HTTP 400 Bad Request rejection that must NOT be retried.
            raise PermanentStepError(
                "PMS API rejected booking request with HTTP 400: Invalid property room configuration.",
                code="HTTP_400",
                response_payload={"http_status": 400, "error": "INVALID_ROOM_CONFIG", "simulated": True},
            )

        # Read how many initial attempts should simulate a transient PMS timeout/504.
        timeout_attempts = int(sim.get("simulate_pms_timeout_attempts", 0))
        # Fail transiently while current attempt_number is within the configured timeout count.
        if attempt_number <= timeout_attempts:
            # Raise TransientStepError so Celery schedules exponential backoff retry.
            raise TransientStepError(
                f"PMS API timed out after {settings.WHATSFLOW_HTTP_TIMEOUT_SECONDS}s (attempt {attempt_number}).",
                code="PMS_TIMEOUT_504",
                response_payload={"http_status": 504, "timeout": True, "attempt": attempt_number},
            )

        # Read tenant's PMS endpoint URL to distinguish real external HTTP calls from local simulator URLs.
        endpoint = workflow_run.tenant.pms_booking_endpoint
        # Call real external HTTP endpoint when not using the built-in .whatsflow.local simulator domain.
        if endpoint and ".whatsflow.local" not in endpoint:
            try:
                # Execute outbound HTTP POST with strict timeout protection.
                resp = httpx.post(
                    endpoint,
                    json=request_payload,
                    timeout=settings.WHATSFLOW_HTTP_TIMEOUT_SECONDS,
                )
                # Raise HTTPStatusError for 4xx/5xx responses so our classifier handles them cleanly.
                resp.raise_for_status()
                # Parse JSON body returned by the external PMS booking API.
                body = resp.json()
                # Extract booking_url from response payload.
                booking_url = body["booking_url"]
            except Exception as exc:
                # Convert any httpx network or HTTP status exception into TransientStepError/PermanentStepError.
                raise build_error_from_httpx_exc(exc) from exc
        else:
            # Simulate a broken destination URL if requested by the Redirect Failure test scenario.
            if sim.get("simulate_broken_redirect"):
                # Leave booking_url empty to simulate a dead/missing destination link on redirect click.
                booking_url = ""
            else:
                # Generate deterministic realistic hotel booking URL for the local simulator.
                booking_url = (
                    f"https://book.whatsflow-hotels.example/{workflow_run.tenant.slug}"
                    f"/checkout?run={workflow_run.id}"
                )
            # Build simulated PMS response payload stored for debugging.
            body = {"booking_url": booking_url, "pms_reference": f"RES-{str(workflow_run.id)[:8].upper()}"}

        # Compute elapsed step execution time in milliseconds.
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        # Mark this step attempt as SUCCEEDED and store the PMS response payload.
        step_exec.status = StepStatus.SUCCEEDED
        step_exec.response_payload = body
        step_exec.duration_ms = duration_ms
        step_exec.finished_at = timezone.now()
        step_exec.save(update_fields=["status", "response_payload", "duration_ms", "finished_at"])

        # Save generated booking_url onto WorkflowRun and clear any prior transient error fields.
        workflow_run.booking_url = booking_url
        workflow_run.error_classification = ErrorClassification.NONE
        workflow_run.last_error_code = ""
        workflow_run.last_error_message = ""
        workflow_run.last_activity_at = timezone.now()
        workflow_run.save(
            update_fields=[
                "booking_url",
                "error_classification",
                "last_error_code",
                "last_error_message",
                "last_activity_at",
            ]
        )
        # Return the generated booking URL to the caller.
        return booking_url

    except TransientStepError as exc:
        # Compute elapsed execution time up to failure.
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        # Record step attempt as RETRYING (or FAILED later if retries exhaust) with transient metadata.
        step_exec.status = StepStatus.RETRYING
        step_exec.error_classification = exc.classification
        step_exec.error_code = exc.code
        step_exec.error_message = str(exc)
        step_exec.response_payload = exc.response_payload
        step_exec.duration_ms = duration_ms
        step_exec.finished_at = timezone.now()
        step_exec.save(
            update_fields=[
                "status",
                "error_classification",
                "error_code",
                "error_message",
                "response_payload",
                "duration_ms",
                "finished_at",
            ]
        )
        # Re-raise TransientStepError so the Celery task handles backoff scheduling or exhaustion.
        raise

    except PermanentStepError as exc:
        # Compute elapsed execution time up to failure.
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        # Mark step attempt as permanently FAILED with full error payload.
        step_exec.status = StepStatus.FAILED
        step_exec.error_classification = exc.classification
        step_exec.error_code = exc.code
        step_exec.error_message = str(exc)
        step_exec.response_payload = exc.response_payload
        step_exec.duration_ms = duration_ms
        step_exec.finished_at = timezone.now()
        step_exec.save(
            update_fields=[
                "status",
                "error_classification",
                "error_code",
                "error_message",
                "response_payload",
                "duration_ms",
                "finished_at",
            ]
        )
        # Re-raise PermanentStepError so the Celery task marks the run FAILED and fires alerts.
        raise


def _execute_whatsapp_dispatch_step(workflow_run: WorkflowRun, attempt_number: int) -> str:
    """
    Step 4: Dispatch outbound WhatsApp booking message containing tracked /r/<token>/ link.
    [Part: Outbound WhatsApp Dispatch & Tracked Link Embedding]
    """
    # Read simulation flags attached to the workflow run.
    sim = workflow_run.simulation_flags or {}
    # Construct the tracked redirect URL that routes guest clicks through WhatsFlow Audit first.
    tracked_link = f"{settings.WHATSFLOW_BASE_URL.rstrip('/')}/r/{workflow_run.redirect_token}/"
    # Build Meta WhatsApp Cloud API outbound template message payload.
    request_payload = {
        "messaging_product": "whatsapp",
        "to": workflow_run.customer_phone,
        "type": "text",
        "text": {
            "body": (
                f"Hi {workflow_run.customer_name or 'Guest'}, complete your room booking at "
                f"{workflow_run.tenant.name} here: {tracked_link}"
            )
        },
    }
    # Capture monotonic start timestamp for latency calculation.
    started_monotonic = time.monotonic()
    # Create WorkflowStepExecution record for Step 4.
    step_exec = WorkflowStepExecution.objects.create(
        workflow_run=workflow_run,
        step_name=WorkflowStep.WHATSAPP_DISPATCHED,
        step_order=STEP_ORDER_MAP[WorkflowStep.WHATSAPP_DISPATCHED],
        attempt_number=attempt_number,
        status=StepStatus.RUNNING,
        request_payload=request_payload,
    )

    try:
        # Support simulating a transient WhatsApp Cloud API rate-limit/timeout failure.
        dispatch_timeout_attempts = int(sim.get("simulate_whatsapp_timeout_attempts", 0))
        # Fail transiently if within simulated timeout attempts.
        if attempt_number <= dispatch_timeout_attempts:
            # Raise TransientStepError to exercise Celery retry on Step 4 as well.
            raise TransientStepError(
                "WhatsApp Cloud API returned HTTP 429 Too Many Requests.",
                code="HTTP_429",
                response_payload={"http_status": 429, "retry_after": 2, "attempt": attempt_number},
            )

        # Support simulating an immediate permanent WhatsApp dispatch rejection (e.g., invalid token).
        if sim.get("simulate_whatsapp_dispatch_permanent_fail"):
            # Raise PermanentStepError so Step 4 fails immediately without retrying.
            raise PermanentStepError(
                "WhatsApp Cloud API rejected template dispatch: Invalid phone_number_id.",
                code="META_100",
                response_payload={"http_status": 400, "meta_code": 100},
            )

        # Generate unique simulated outbound WhatsApp message ID (wamid) for correlating status callbacks.
        outbound_wamid = f"wamid.OUT.{uuid.uuid4().hex[:20]}"
        # Record simulated Meta Cloud API acceptance response.
        response_payload = {
            "messaging_product": "whatsapp",
            "contacts": [{"input": workflow_run.customer_phone, "wa_id": workflow_run.customer_phone}],
            "messages": [{"id": outbound_wamid}],
            "tracked_redirect_url": tracked_link,
        }
        # Calculate elapsed latency in milliseconds.
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        # Mark Step 4 attempt as SUCCEEDED.
        step_exec.status = StepStatus.SUCCEEDED
        step_exec.response_payload = response_payload
        step_exec.duration_ms = duration_ms
        step_exec.finished_at = timezone.now()
        step_exec.save(update_fields=["status", "response_payload", "duration_ms", "finished_at"])

        # Persist outbound_wamid and transition run to awaiting Step 5 delivery status callback.
        workflow_run.outbound_wamid = outbound_wamid
        workflow_run.delivery_status = DeliveryStatus.SENT
        workflow_run.current_step = WorkflowStep.WHATSAPP_DISPATCHED
        workflow_run.status = WorkflowStatus.IN_PROGRESS
        workflow_run.error_classification = ErrorClassification.NONE
        workflow_run.last_error_code = ""
        workflow_run.last_error_message = ""
        workflow_run.last_activity_at = timezone.now()
        workflow_run.save(
            update_fields=[
                "outbound_wamid",
                "delivery_status",
                "current_step",
                "status",
                "error_classification",
                "last_error_code",
                "last_error_message",
                "last_activity_at",
            ]
        )
        # Return outbound wamid so callers/tests can simulate delivery callbacks easily.
        return outbound_wamid

    except TransientStepError as exc:
        # Compute duration before transient error.
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        # Mark step attempt as RETRYING.
        step_exec.status = StepStatus.RETRYING
        step_exec.error_classification = exc.classification
        step_exec.error_code = exc.code
        step_exec.error_message = str(exc)
        step_exec.response_payload = exc.response_payload
        step_exec.duration_ms = duration_ms
        step_exec.finished_at = timezone.now()
        step_exec.save(
            update_fields=[
                "status",
                "error_classification",
                "error_code",
                "error_message",
                "response_payload",
                "duration_ms",
                "finished_at",
            ]
        )
        # Re-raise so Celery task schedules retry or exhausts retries.
        raise

    except PermanentStepError as exc:
        # Compute duration before permanent error.
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        # Mark step attempt as FAILED.
        step_exec.status = StepStatus.FAILED
        step_exec.error_classification = exc.classification
        step_exec.error_code = exc.code
        step_exec.error_message = str(exc)
        step_exec.response_payload = exc.response_payload
        step_exec.duration_ms = duration_ms
        step_exec.finished_at = timezone.now()
        step_exec.save(
            update_fields=[
                "status",
                "error_classification",
                "error_code",
                "error_message",
                "response_payload",
                "duration_ms",
                "finished_at",
            ]
        )
        # Re-raise so task marks workflow FAILED and triggers alert.
        raise


def run_workflow_from_step(workflow_run_id: str, start_step: str | None = None) -> WorkflowRun:
    """
    Execute pending workflow steps starting from start_step without duplicating completed steps.
    [Part: Idempotent Step Resumption Engine]
    """
    # Load the WorkflowRun row from the database along with its tenant configuration.
    workflow_run = WorkflowRun.objects.select_related("tenant").get(id=workflow_run_id)
    # Determine starting step (defaults to Step 3 after ingestion completed Steps 1 and 2).
    resume_step = start_step or WorkflowStep.BOOKING_LINK_GENERATED
    # Read integer order of resume_step so earlier completed steps are skipped cleanly.
    resume_order = STEP_ORDER_MAP[resume_step]

    # Mark workflow as actively IN_PROGRESS before executing steps.
    _touch_activity(workflow_run, step_name=resume_step, status=WorkflowStatus.IN_PROGRESS)

    # Execute Step 3 (booking_link_generated) only if resuming at or before Step 3.
    if resume_order <= STEP_ORDER_MAP[WorkflowStep.BOOKING_LINK_GENERATED]:
        # Compute attempt number across automatic and manual retries.
        attempt_no = _next_attempt_number(workflow_run, WorkflowStep.BOOKING_LINK_GENERATED)
        # Run Step 3; raises TransientStepError or PermanentStepError on failure.
        _execute_booking_link_step(workflow_run, attempt_no)

    # Execute Step 4 (whatsapp_dispatched) if resuming at or before Step 4.
    if resume_order <= STEP_ORDER_MAP[WorkflowStep.WHATSAPP_DISPATCHED]:
        # Compute attempt number for Step 4.
        attempt_no = _next_attempt_number(workflow_run, WorkflowStep.WHATSAPP_DISPATCHED)
        # Run Step 4 to dispatch tracked WhatsApp link.
        _execute_whatsapp_dispatch_step(workflow_run, attempt_no)

    # Record audit entry noting outbound message is dispatched and awaiting delivery confirmation.
    record_audit_log(
        tenant=workflow_run.tenant,
        workflow_run=workflow_run,
        actor="celery_worker",
        action="whatsapp_dispatched",
        from_status=WorkflowStatus.IN_PROGRESS,
        to_status=WorkflowStatus.IN_PROGRESS,
        details={
            "outbound_wamid": workflow_run.outbound_wamid,
            "redirect_token": workflow_run.redirect_token,
        },
    )
    # Return updated WorkflowRun instance.
    return workflow_run


def handle_tracked_redirect(token: str) -> tuple[WorkflowRun, str | None]:
    """
    Step 6: Track customer link click via /r/<token>/ and return destination booking_url.
    [Part: Tracked Redirects & Conversion Observability]
    """
    # Wrap lookup and click counter update inside an atomic transaction with row lock.
    with transaction.atomic():
        # Lock matching WorkflowRun row to avoid lost click updates on rapid double-taps.
        workflow_run = (
            WorkflowRun.objects.select_for_update()
            .select_related("tenant")
            .get(redirect_token=token)
        )
        # Capture UTC timestamp of this click event.
        now = timezone.now()
        # Capture previous status for accurate AuditLog transition tracking.
        previous_status = workflow_run.status

        # Detect broken/dead booking links where booking_url is missing.
        if not workflow_run.booking_url:
            # Record failed Step 6 execution so support sees why the guest hit a dead link.
            WorkflowStepExecution.objects.create(
                workflow_run=workflow_run,
                step_name=WorkflowStep.REDIRECT_CLICKED,
                step_order=STEP_ORDER_MAP[WorkflowStep.REDIRECT_CLICKED],
                attempt_number=_next_attempt_number(workflow_run, WorkflowStep.REDIRECT_CLICKED),
                status=StepStatus.FAILED,
                error_classification=ErrorClassification.PERMANENT,
                error_code="BROKEN_REDIRECT_URL",
                error_message="Guest clicked tracked link, but destination booking_url is empty or invalid.",
                finished_at=now,
            )
            # Mark workflow FAILED due to broken redirect destination.
            workflow_run.status = WorkflowStatus.FAILED
            workflow_run.current_step = WorkflowStep.REDIRECT_CLICKED
            workflow_run.error_classification = ErrorClassification.PERMANENT
            workflow_run.last_error_code = "BROKEN_REDIRECT_URL"
            workflow_run.last_error_message = (
                "Guest clicked tracked link, but destination booking_url is empty or invalid."
            )
            workflow_run.last_activity_at = now
            workflow_run.save(
                update_fields=[
                    "status",
                    "current_step",
                    "error_classification",
                    "last_error_code",
                    "last_error_message",
                    "last_activity_at",
                ]
            )
            # Write immutable AuditLog entry for broken redirect click.
            record_audit_log(
                tenant=workflow_run.tenant,
                workflow_run=workflow_run,
                actor="guest_redirect",
                action="broken_redirect_clicked",
                from_status=previous_status,
                to_status=WorkflowStatus.FAILED,
                details={"redirect_token": token},
            )
            # Dispatch alert so operations knows a guest hit a dead booking link.
            dispatch_alerts_for_run(
                workflow_run=workflow_run,
                trigger_on=AlertTrigger.PERMANENT_FAILURE,
                title=f"Broken redirect clicked for {workflow_run.customer_phone}",
                message=workflow_run.last_error_message,
            )
            # Return None URL so the view renders a safe 410/404 failure response.
            return workflow_run, None

        # Atomically increment redirect click count and update click timestamps.
        workflow_run.redirect_clicks = F("redirect_clicks") + 1
        # Set first_clicked_at only on the very first click.
        if workflow_run.first_clicked_at is None:
            workflow_run.first_clicked_at = now
        # Always update last_clicked_at to most recent click time.
        workflow_run.last_clicked_at = now
        # Advance step to REDIRECT_CLICKED and mark the end-to-end customer journey COMPLETED.
        workflow_run.current_step = WorkflowStep.REDIRECT_CLICKED
        workflow_run.status = WorkflowStatus.COMPLETED
        # Set completed_at on initial completion.
        if workflow_run.completed_at is None:
            workflow_run.completed_at = now
        workflow_run.last_activity_at = now
        workflow_run.save(
            update_fields=[
                "redirect_clicks",
                "first_clicked_at",
                "last_clicked_at",
                "current_step",
                "status",
                "completed_at",
                "last_activity_at",
            ]
        )
        # Reload exact integer redirect_clicks after F() expression update.
        workflow_run.refresh_from_db()

        # Record Step 6 execution as SUCCEEDED in the step timeline.
        WorkflowStepExecution.objects.create(
            workflow_run=workflow_run,
            step_name=WorkflowStep.REDIRECT_CLICKED,
            step_order=STEP_ORDER_MAP[WorkflowStep.REDIRECT_CLICKED],
            attempt_number=_next_attempt_number(workflow_run, WorkflowStep.REDIRECT_CLICKED),
            status=StepStatus.SUCCEEDED,
            response_payload={"destination_url": workflow_run.booking_url, "clicks": workflow_run.redirect_clicks},
            duration_ms=1,
            finished_at=now,
        )
        # Write immutable AuditLog recording customer conversion click.
        record_audit_log(
            tenant=workflow_run.tenant,
            workflow_run=workflow_run,
            actor="guest_redirect",
            action="redirect_clicked",
            from_status=previous_status,
            to_status=WorkflowStatus.COMPLETED,
            details={
                "redirect_token": token,
                "destination_url": workflow_run.booking_url,
                "redirect_clicks": workflow_run.redirect_clicks,
            },
        )
        # Return WorkflowRun and target PMS URL for HTTP 302 redirect.
        return workflow_run, workflow_run.booking_url


def trigger_manual_retry(
    *,
    workflow_run_id: str,
    actor: str = "operator:support",
    reason: str = "",
    clear_simulated_faults: bool = True,
) -> tuple[WorkflowRun, str]:
    """
    Safely recover a FAILED or STALLED WorkflowRun from its exact failed step with audit trail.
    [Part: Audited Manual Recovery]
    """
    # Import Celery task locally to avoid circular module imports at startup.
    from ..tasks import execute_workflow_step_task

    # Lock WorkflowRun row inside atomic transaction so two operators cannot double-retry simultaneously.
    with transaction.atomic():
        # Acquire DB row lock on target WorkflowRun.
        workflow_run = (
            WorkflowRun.objects.select_for_update()
            .select_related("tenant")
            .get(id=workflow_run_id)
        )
        # Reject manual retry if the workflow already succeeded or is actively running.
        if workflow_run.status not in (WorkflowStatus.FAILED, WorkflowStatus.STALLED):
            # Raise ValueError translated to HTTP 409 Conflict by the DRF view.
            raise ValueError(
                f"Cannot manually retry workflow in '{workflow_run.status}' state; "
                "only 'failed' or 'stalled' workflows can be retried."
            )

        # Capture current status prior to recovery transition.
        previous_status = workflow_run.status
        # Determine which step to resume from without re-running already succeeded steps.
        resume_step = workflow_run.current_step
        # If failure happened at Step 5 (delivery failed) or Step 6 (broken redirect), resume cleanly:
        if resume_step == WorkflowStep.DELIVERY_CONFIRMED:
            # Re-dispatch WhatsApp message (Step 4) without regenerating already-valid booking link.
            resume_step = WorkflowStep.WHATSAPP_DISPATCHED
        elif resume_step == WorkflowStep.REDIRECT_CLICKED:
            # Regenerate booking link & re-dispatch when redirect URL was missing/broken.
            resume_step = WorkflowStep.BOOKING_LINK_GENERATED
        elif resume_step in (WorkflowStep.MESSAGE_RECEIVED, WorkflowStep.WEBHOOK_PROCESSED):
            # Start execution from Step 3 if stalled right after webhook ingestion.
            resume_step = WorkflowStep.BOOKING_LINK_GENERATED

        # Optionally clear one-off simulation fault flags when operator triggers recovery in local demo.
        if clear_simulated_faults and workflow_run.simulation_flags:
            workflow_run.simulation_flags = {}

        # Reset retry counter and transition workflow state to RETRYING.
        workflow_run.retry_count = 0
        workflow_run.status = WorkflowStatus.RETRYING
        workflow_run.error_classification = ErrorClassification.NONE
        workflow_run.last_error_code = ""
        workflow_run.last_error_message = ""
        workflow_run.last_activity_at = timezone.now()
        workflow_run.save(
            update_fields=[
                "simulation_flags",
                "retry_count",
                "status",
                "error_classification",
                "last_error_code",
                "last_error_message",
                "last_activity_at",
            ]
        )

        # Write immutable AuditLog recording exact operator, reason, and resume step.
        record_audit_log(
            tenant=workflow_run.tenant,
            workflow_run=workflow_run,
            actor=actor,
            action="manual_retry_triggered",
            from_status=previous_status,
            to_status=WorkflowStatus.RETRYING,
            details={
                "resume_step": resume_step,
                "reason": reason or "Operator triggered manual recovery from console",
            },
        )

        # Schedule Celery execution only after DB transaction commits so worker sees updated state.
        transaction.on_commit(
            lambda: execute_workflow_step_task.delay(str(workflow_run.id), resume_step)
        )

    # Refresh run in case eager Celery mode executed recovery immediately inside on_commit.
    workflow_run.refresh_from_db()
    # Return recovered WorkflowRun and the step from which recovery resumed.
    return workflow_run, resume_step


def detect_stalled_workflows() -> list[str]:
    """
    Scan for in-flight workflows stuck past their tenant's stall_timeout_seconds and mark STALLED.
    [Part: Celery Beat Stalled Workflow Watchdog]
    """
    # Capture single reference timestamp for consistent timeout evaluation.
    now = timezone.now()
    # Collect IDs of all workflows transitioned to STALLED in this watchdog sweep.
    stalled_run_ids: list[str] = []

    # Query non-terminal workflows that could silently stall (pending, in_progress, retrying).
    candidate_runs = WorkflowRun.objects.select_related("tenant").filter(
        status__in=[
            WorkflowStatus.PENDING,
            WorkflowStatus.IN_PROGRESS,
            WorkflowStatus.RETRYING,
        ]
    )

    # Evaluate each candidate against its specific tenant's configurable stall_timeout_seconds.
    for candidate in candidate_runs:
        # Compute cutoff datetime beyond which inactivity indicates a silent stall.
        cutoff = now - timedelta(seconds=candidate.tenant.stall_timeout_seconds)
        # Skip workflows that still have recent activity within their timeout window.
        if candidate.last_activity_at > cutoff:
            continue

        # Lock individual candidate row inside atomic transaction before marking STALLED.
        with transaction.atomic():
            # Re-fetch with select_for_update to prevent race with a worker finishing at the same moment.
            locked_run = (
                WorkflowRun.objects.select_for_update()
                .select_related("tenant")
                .get(id=candidate.id)
            )
            # Re-verify status and activity cutoff under lock.
            if (
                locked_run.status
                not in [WorkflowStatus.PENDING, WorkflowStatus.IN_PROGRESS, WorkflowStatus.RETRYING]
                or locked_run.last_activity_at > cutoff
            ):
                continue

            # Capture prior status before transitioning to STALLED.
            previous_status = locked_run.status
            # Build clear diagnostic message explaining how long the workflow was inactive.
            stall_message = (
                f"Workflow stalled at step '{locked_run.current_step}' with no activity for over "
                f"{locked_run.tenant.stall_timeout_seconds}s."
            )
            # Update WorkflowRun to STALLED so it surfaces on the Failure Dashboard.
            locked_run.status = WorkflowStatus.STALLED
            locked_run.last_error_code = "WORKFLOW_STALLED_TIMEOUT"
            locked_run.last_error_message = stall_message
            locked_run.save(update_fields=["status", "last_error_code", "last_error_message"])

            # Write immutable AuditLog entry attributed to celery_beat watchdog.
            record_audit_log(
                tenant=locked_run.tenant,
                workflow_run=locked_run,
                actor="celery_beat",
                action="marked_stalled",
                from_status=previous_status,
                to_status=WorkflowStatus.STALLED,
                details={
                    "current_step": locked_run.current_step,
                    "stall_timeout_seconds": locked_run.tenant.stall_timeout_seconds,
                    "last_activity_at": locked_run.last_activity_at.isoformat(),
                },
            )
            # Fire STALLED_WORKFLOW alert notification to operations team.
            dispatch_alerts_for_run(
                workflow_run=locked_run,
                trigger_on=AlertTrigger.STALLED_WORKFLOW,
                title=f"Stalled workflow at {locked_run.current_step} ({locked_run.customer_phone})",
                message=stall_message,
                severity="warning",
                actor="celery_beat",
            )
            # Record stalled workflow ID for Celery Beat task reporting.
            stalled_run_ids.append(str(locked_run.id))

    # Return list of stalled WorkflowRun UUID strings.
    return stalled_run_ids
