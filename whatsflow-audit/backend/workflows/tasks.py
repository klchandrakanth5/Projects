"""
Celery async tasks for step execution, exponential-backoff retries, and stall watchdog.
[Part: Async Celery Execution, Backoff Retries & Celery Beat Watchdog]
"""

# Import shared_task so tasks bind cleanly to the configured Celery app without circular imports.
from celery import shared_task

# Import Django settings for retry counts, exponential backoff base, and eager mode detection.
from django.conf import settings

# Import transaction so retry counter updates and failure transitions commit atomically.
from django.db import transaction

# Import timezone utilities for UTC timestamps.
from django.utils import timezone

# Import domain error classes distinguishing transient vs permanent failures.
from .errors import PermanentStepError, TransientStepError

# Import models for workflow status transitions and alert triggers.
from .models import AlertTrigger, ErrorClassification, WorkflowRun, WorkflowStatus

# Import alert dispatch and audit log helpers.
from .services.alerts import dispatch_alerts_for_run, record_audit_log

# Import workflow execution and stall watchdog functions.
from .services.engine import detect_stalled_workflows, run_workflow_from_step


@shared_task(bind=True, name="workflows.tasks.execute_workflow_step_task")
def execute_workflow_step_task(self, workflow_run_id: str, start_step: str | None = None) -> dict:
    """
    Execute workflow steps asynchronously and handle transient retries vs permanent failures.
    [Part: Async Step Execution & Exponential Backoff Retry]
    """
    try:
        # Execute pipeline steps starting from start_step.
        workflow_run = run_workflow_from_step(workflow_run_id, start_step=start_step)
        # Return serialized outcome dictionary for Celery result backend inspection.
        return {
            "workflow_run_id": str(workflow_run.id),
            "status": workflow_run.status,
            "current_step": workflow_run.current_step,
            "outbound_wamid": workflow_run.outbound_wamid,
        }

    except TransientStepError as exc:
        # Handle transient failure: schedule exponential backoff retry OR escalate if retries exhausted.
        with transaction.atomic():
            # Lock WorkflowRun row to safely inspect and increment retry_count.
            locked_run = (
                WorkflowRun.objects.select_for_update()
                .select_related("tenant")
                .get(id=workflow_run_id)
            )
            # Capture status before updating failure/retry state.
            previous_status = locked_run.status
            # Determine which step failed so retry resumes from that exact step.
            failed_step = locked_run.current_step

            # Check if automatic retries remain available for this WorkflowRun.
            if locked_run.retry_count < locked_run.max_retries:
                # Increment retry counter for this automatic recovery attempt.
                locked_run.retry_count += 1
                # Compute exponential backoff delay in seconds (e.g. 2s, 4s, 8s).
                backoff_seconds = settings.WHATSFLOW_RETRY_BACKOFF_SECONDS * (2 ** (locked_run.retry_count - 1))
                # Transition workflow to RETRYING and record transient error details.
                locked_run.status = WorkflowStatus.RETRYING
                locked_run.error_classification = ErrorClassification.TRANSIENT
                locked_run.last_error_code = exc.code
                locked_run.last_error_message = str(exc)
                locked_run.last_activity_at = timezone.now()
                locked_run.save(
                    update_fields=[
                        "retry_count",
                        "status",
                        "error_classification",
                        "last_error_code",
                        "last_error_message",
                        "last_activity_at",
                    ]
                )
                # Write immutable AuditLog recording the scheduled backoff retry.
                record_audit_log(
                    tenant=locked_run.tenant,
                    workflow_run=locked_run,
                    actor="celery_worker",
                    action="auto_retry_scheduled",
                    from_status=previous_status,
                    to_status=WorkflowStatus.RETRYING,
                    details={
                        "step": failed_step,
                        "retry_attempt": locked_run.retry_count,
                        "max_retries": locked_run.max_retries,
                        "backoff_seconds": backoff_seconds,
                        "error_code": exc.code,
                    },
                )
                # Schedule next Celery retry attempt with countdown (or immediate in eager local mode).
                countdown = 0 if settings.CELERY_TASK_ALWAYS_EAGER else backoff_seconds
                # Enqueue retry on transaction commit so worker reads committed retry_count.
                transaction.on_commit(
                    lambda: execute_workflow_step_task.apply_async(
                        args=[str(locked_run.id), failed_step],
                        countdown=countdown,
                    )
                )
                # Return intermediate retrying summary.
                return {
                    "workflow_run_id": str(locked_run.id),
                    "status": WorkflowStatus.RETRYING,
                    "retry_count": locked_run.retry_count,
                    "backoff_seconds": backoff_seconds,
                }

            # Retries are exhausted: mark WorkflowRun as permanently FAILED and escalate via alerts.
            locked_run.status = WorkflowStatus.FAILED
            locked_run.error_classification = ErrorClassification.TRANSIENT
            locked_run.last_error_code = exc.code
            locked_run.last_error_message = (
                f"Retries exhausted ({locked_run.retry_count}/{locked_run.max_retries}): {exc}"
            )
            locked_run.last_activity_at = timezone.now()
            locked_run.save(
                update_fields=[
                    "status",
                    "error_classification",
                    "last_error_code",
                    "last_error_message",
                    "last_activity_at",
                ]
            )
            # Mark the latest step attempt as FAILED instead of RETRYING now that retries are exhausted.
            latest_attempt = (
                locked_run.step_executions.filter(step_name=failed_step)
                .order_by("-attempt_number")
                .first()
            )
            if latest_attempt is not None:
                latest_attempt.status = "failed"
                latest_attempt.save(update_fields=["status"])

            # Write immutable AuditLog recording retry exhaustion.
            record_audit_log(
                tenant=locked_run.tenant,
                workflow_run=locked_run,
                actor="celery_worker",
                action="retries_exhausted",
                from_status=previous_status,
                to_status=WorkflowStatus.FAILED,
                details={
                    "step": failed_step,
                    "retry_count": locked_run.retry_count,
                    "error_code": exc.code,
                    "error_message": str(exc),
                },
            )
            # Dispatch RETRIES_EXHAUSTED alert notification to tenant operations team.
            dispatch_alerts_for_run(
                workflow_run=locked_run,
                trigger_on=AlertTrigger.RETRIES_EXHAUSTED,
                title=f"Retries exhausted at {failed_step} for {locked_run.customer_phone}",
                message=locked_run.last_error_message,
            )
            # Return exhausted failure summary.
            return {
                "workflow_run_id": str(locked_run.id),
                "status": WorkflowStatus.FAILED,
                "reason": "retries_exhausted",
            }

    except PermanentStepError as exc:
        # Handle permanent failure: fail immediately without scheduling retries and alert ops team.
        with transaction.atomic():
            # Lock WorkflowRun row to record permanent failure cleanly.
            locked_run = (
                WorkflowRun.objects.select_for_update()
                .select_related("tenant")
                .get(id=workflow_run_id)
            )
            # Capture status prior to transition.
            previous_status = locked_run.status
            # Mark WorkflowRun FAILED with permanent error classification.
            locked_run.status = WorkflowStatus.FAILED
            locked_run.error_classification = ErrorClassification.PERMANENT
            locked_run.last_error_code = exc.code
            locked_run.last_error_message = str(exc)
            locked_run.last_activity_at = timezone.now()
            locked_run.save(
                update_fields=[
                    "status",
                    "error_classification",
                    "last_error_code",
                    "last_error_message",
                    "last_activity_at",
                ]
            )
            # Write immutable AuditLog entry for permanent step failure.
            record_audit_log(
                tenant=locked_run.tenant,
                workflow_run=locked_run,
                actor="celery_worker",
                action="step_failed",
                from_status=previous_status,
                to_status=WorkflowStatus.FAILED,
                details={
                    "step": locked_run.current_step,
                    "error_classification": ErrorClassification.PERMANENT,
                    "error_code": exc.code,
                    "error_message": str(exc),
                },
            )
            # Dispatch PERMANENT_FAILURE alert notification immediately.
            dispatch_alerts_for_run(
                workflow_run=locked_run,
                trigger_on=AlertTrigger.PERMANENT_FAILURE,
                title=f"Permanent failure at {locked_run.current_step} for {locked_run.customer_phone}",
                message=f"{exc.code}: {exc}",
            )
            # Return permanent failure summary.
            return {
                "workflow_run_id": str(locked_run.id),
                "status": WorkflowStatus.FAILED,
                "reason": "permanent_error",
            }


@shared_task(name="workflows.tasks.detect_stalled_workflows_task")
def detect_stalled_workflows_task() -> dict:
    """
    Periodic Celery Beat watchdog task that flags silently stalled mid-flight workflows.
    [Part: Celery Beat Stall Watchdog]
    """
    # Run stall detection across all active tenants and collect flagged run IDs.
    stalled_ids = detect_stalled_workflows()
    # Return count and IDs for Beat execution telemetry.
    return {"stalled_count": len(stalled_ids), "stalled_run_ids": stalled_ids}
