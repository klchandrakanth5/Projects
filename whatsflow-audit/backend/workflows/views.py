"""
DRF API Views and Tracked Redirect Endpoint for WhatsFlow Audit.
[Part: Operations REST API, Webhook Endpoint, Manual Retry Endpoint & Tracked Redirects]
"""

# Import Sum and Count aggregations to compute dashboard KPI metrics efficiently in SQL.
from django.db.models import Count, Sum

# Import Django's HTTP redirect response for tracked /r/<token>/ link forwarding.
from django.http import HttpResponseRedirect

# Import drf-spectacular extend_schema decorator for accurate OpenAPI 3.0 endpoint documentation.
from drf_spectacular.utils import extend_schema

# Import DRF viewsets, generics, status codes, and Response wrapper.
from rest_framework import generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

# Import core models queried by API endpoints.
from .models import (
    AlertNotification,
    AlertRule,
    AuditLog,
    Tenant,
    WebhookEvent,
    WorkflowRun,
    WorkflowStatus,
)

# Import DRF serializers for request validation and JSON responses.
from .serializers import (
    AlertNotificationSerializer,
    AlertRuleSerializer,
    AuditLogSerializer,
    ManualRetryRequestSerializer,
    ScenarioSimulationRequestSerializer,
    TenantSerializer,
    WhatsAppWebhookInputSerializer,
    WorkflowRunDetailSerializer,
    WorkflowRunListSerializer,
)

# Import domain services for engine recovery, redirect tracking, ingestion, and simulation.
from .services.engine import detect_stalled_workflows, handle_tracked_redirect, trigger_manual_retry
from .services.ingestion import ingest_whatsapp_webhook
from .services.simulator import run_simulation_scenario


class ApiIndexView(APIView):
    """
    Root index endpoint listing live WhatsFlow Audit API and documentation URLs.
    [Part: Developer Experience & API Discoverability]
    """

    @extend_schema(responses={200: dict})
    def get(self, request):
        """Return clickable links to Swagger UI, metrics, workflows, simulator, and admin."""
        # Build absolute base URL dynamically from the incoming HTTP request host.
        base = request.build_absolute_uri("/").rstrip("/")
        # Return structured JSON map of primary backend entry points.
        return Response(
            {
                "service": "WhatsFlow Audit Backend API",
                "docs_swagger": f"{base}/api/docs/",
                "docs_redoc": f"{base}/api/redoc/",
                "openapi_schema": f"{base}/api/schema/",
                "health": f"{base}/api/v1/health/",
                "metrics": f"{base}/api/v1/metrics/",
                "workflows": f"{base}/api/v1/workflows/",
                "tenants": f"{base}/api/v1/tenants/",
                "alerts": f"{base}/api/v1/alerts/",
                "audit_logs": f"{base}/api/v1/audit-logs/",
                "simulator": f"{base}/api/v1/simulator/run/",
                "admin": f"{base}/admin/",
            },
            status=status.HTTP_200_OK,
        )


class HealthCheckView(APIView):
    """
    Lightweight healthcheck endpoint for Docker Compose and uptime monitoring.
    [Part: Operations & Deployment Health]
    """

    @extend_schema(responses={200: dict})
    def get(self, request):
        """Return HTTP 200 OK confirming Django service availability."""
        # Return minimal JSON health status without touching external services.
        return Response({"status": "ok", "service": "whatsflow-audit-backend"}, status=status.HTTP_200_OK)


class DashboardMetricsView(APIView):
    """
    Aggregated KPI summary metrics powering the React Overview and Failure Dashboard cards.
    [Part: Observability Metrics API]
    """

    @extend_schema(responses={200: dict})
    def get(self, request):
        """Compute tenant-filterable KPI counts, failure rate, duplicate blocks, and step breakdown."""
        # Allow filtering KPIs to a single hotel via ?tenant=<slug> query parameter.
        tenant_slug = request.query_params.get("tenant")
        # Start with all WorkflowRuns and optionally scope to requested tenant.
        runs_qs = WorkflowRun.objects.all()
        events_qs = WebhookEvent.objects.all()
        alerts_qs = AlertNotification.objects.all()

        # Apply tenant isolation filter when ?tenant=<slug> is provided.
        if tenant_slug:
            runs_qs = runs_qs.filter(tenant__slug=tenant_slug)
            events_qs = events_qs.filter(tenant__slug=tenant_slug)
            alerts_qs = alerts_qs.filter(tenant__slug=tenant_slug)

        # Group WorkflowRuns by status in a single SQL query.
        status_counts_raw = runs_qs.values("status").annotate(count=Count("id"))
        # Convert query results into a fast lookup dictionary.
        status_map = {row["status"]: row["count"] for row in status_counts_raw}

        # Group failed/stalled workflows by current_step to highlight drop-off hotspots.
        step_failures_raw = (
            runs_qs.filter(status__in=[WorkflowStatus.FAILED, WorkflowStatus.STALLED])
            .values("current_step")
            .annotate(count=Count("id"))
        )
        # Convert step failure counts into a dictionary keyed by step name.
        failure_by_step = {row["current_step"]: row["count"] for row in step_failures_raw}

        # Compute total workflow runs across all statuses.
        total_runs = sum(status_map.values())
        # Count runs requiring attention (failed + stalled).
        failed_count = status_map.get(WorkflowStatus.FAILED, 0)
        stalled_count = status_map.get(WorkflowStatus.STALLED, 0)
        completed_count = status_map.get(WorkflowStatus.COMPLETED, 0)
        in_progress_count = status_map.get(WorkflowStatus.IN_PROGRESS, 0)
        retrying_count = status_map.get(WorkflowStatus.RETRYING, 0)

        # Sum total duplicate webhook replays blocked across ingested WebhookEvents.
        duplicate_webhooks_blocked = events_qs.aggregate(total=Sum("duplicate_count"))["total"] or 0
        # Sum total tracked customer booking link clicks across runs.
        total_redirect_clicks = runs_qs.aggregate(total=Sum("redirect_clicks"))["total"] or 0
        # Calculate failure+stalled percentage safely avoiding division by zero.
        failure_rate_pct = round(((failed_count + stalled_count) / total_runs) * 100, 2) if total_runs else 0.0

        # Return structured KPI payload consumed by React Overview cards and charts.
        return Response(
            {
                "total_runs": total_runs,
                "completed_runs": completed_count,
                "in_progress_runs": in_progress_count,
                "retrying_runs": retrying_count,
                "failed_runs": failed_count,
                "stalled_runs": stalled_count,
                "failure_rate_pct": failure_rate_pct,
                "duplicate_webhooks_blocked": duplicate_webhooks_blocked,
                "total_redirect_clicks": total_redirect_clicks,
                "total_alerts": alerts_qs.count(),
                "failure_by_step": failure_by_step,
            },
            status=status.HTTP_200_OK,
        )


class TenantViewSet(viewsets.ModelViewSet):
    """
    CRUD endpoint for managing hospitality Tenants (hotels/properties).
    [Part: Multi-Tenant Configuration API]
    """

    # Query all tenants ordered by name.
    queryset = Tenant.objects.all()
    # Use TenantSerializer to expose safe tenant configuration fields.
    serializer_class = TenantSerializer
    # Allow looking up individual tenants by slug or UUID.
    lookup_field = "slug"


class WorkflowRunViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Read-only list/detail API for WorkflowRuns plus custom Manual Retry and Stall Sweep actions.
    [Part: Failure Dashboard, Timeline Inspector & Audited Manual Recovery API]
    """

    # Prefetch related tenant and trigger_event to prevent N+1 queries on list rendering.
    queryset = WorkflowRun.objects.select_related("tenant", "trigger_event").prefetch_related(
        "step_executions",
        "audit_logs",
        "alerts",
    )
    # Enable filtering by status, tenant slug, current_step, delivery_status, and error_classification.
    filterset_fields = [
        "status",
        "tenant__slug",
        "current_step",
        "delivery_status",
        "error_classification",
    ]
    # Enable full-text search on guest phone, guest name, message text, and error codes.
    search_fields = ["customer_phone", "customer_name", "inbound_text", "last_error_code", "outbound_wamid"]
    # Allow sorting by activity, start time, or retry count.
    ordering_fields = ["started_at", "last_activity_at", "retry_count", "redirect_clicks"]

    def get_serializer_class(self):
        """Return compact serializer for lists and full nested serializer for detail timeline view."""
        # Use WorkflowRunDetailSerializer when retrieving a single WorkflowRun by ID.
        if self.action == "retrieve":
            return WorkflowRunDetailSerializer
        # Use WorkflowRunListSerializer for paginated dashboard tables.
        return WorkflowRunListSerializer

    @extend_schema(request=ManualRetryRequestSerializer, responses={200: WorkflowRunDetailSerializer})
    @action(detail=True, methods=["post"], url_path="retry")
    def manual_retry(self, request, pk=None):
        """
        Safely resume a FAILED or STALLED WorkflowRun from its failed step and log an AuditLog entry.
        [Part: Audited Manual Recovery]
        """
        # Validate incoming operator actor, reason, and fault-clearing flag.
        serializer = ManualRetryRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Retrieve target WorkflowRun primary key from URL.
        workflow_run = self.get_object()

        try:
            # Execute atomic manual retry with select_for_update row lock.
            recovered_run, resume_step = trigger_manual_retry(
                workflow_run_id=str(workflow_run.id),
                actor=serializer.validated_data["actor"],
                reason=serializer.validated_data["reason"],
                clear_simulated_faults=serializer.validated_data["clear_simulated_faults"],
            )
        except ValueError as exc:
            # Return HTTP 409 Conflict if workflow is already completed or currently running.
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)

        # Serialize full refreshed workflow detail including updated step timeline and audit log.
        detail_data = WorkflowRunDetailSerializer(recovered_run).data
        # Include resume_step metadata in response for immediate UI feedback.
        return Response(
            {"resume_step": resume_step, "workflow_run": detail_data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(request=None, responses={200: dict})
    @action(detail=False, methods=["post"], url_path="run-stall-watchdog")
    def run_stall_watchdog(self, request):
        """
        On-demand endpoint allowing operators to trigger the Celery Beat stall watchdog immediately.
        [Part: Stall Watchdog Operations Trigger]
        """
        # Execute stall detection sweep across active tenants.
        stalled_ids = detect_stalled_workflows()
        # Return count and affected workflow IDs.
        return Response(
            {"stalled_count": len(stalled_ids), "stalled_run_ids": stalled_ids},
            status=status.HTTP_200_OK,
        )


class WhatsAppWebhookIngestView(APIView):
    """
    Receives Meta WhatsApp Cloud API inbound messages and delivery status callbacks idempotently.
    [Part: Webhook Ingestion & Duplicate Protection Endpoint]
    """

    @extend_schema(request=WhatsAppWebhookInputSerializer, responses={202: dict, 200: dict})
    def post(self, request, tenant_slug: str | None = None):
        """Ingest WhatsApp webhook JSON, enforce tenant-scoped idempotency, and trigger async steps."""
        # Read raw webhook JSON body.
        payload = request.data if isinstance(request.data, dict) else {}
        # Resolve optional tenant_slug from URL path, body, or X-Tenant-Slug header.
        resolved_slug = (
            tenant_slug
            or payload.get("tenant_slug")
            or request.headers.get("X-Tenant-Slug")
        )
        # Read optional Idempotency-Key HTTP header if caller supplies an explicit key.
        explicit_key = request.headers.get("Idempotency-Key")
        # Read optional simulation_flags for local fault injection via webhook endpoint.
        sim_flags = payload.get("simulation_flags") or {}

        try:
            # Delegate parsing, DB idempotency constraint enforcement, and task scheduling to ingestion service.
            result = ingest_whatsapp_webhook(
                payload=payload,
                tenant_slug=resolved_slug,
                explicit_idempotency_key=explicit_key,
                simulation_flags=sim_flags,
            )
        except Tenant.DoesNotExist as exc:
            # Return HTTP 404 when no active tenant matches phone_number_id or slug.
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except ValueError as exc:
            # Return HTTP 400 Bad Request for malformed webhook payloads missing messages/statuses.
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        # Extract resulting WebhookEvent and WorkflowRun from ingestion result.
        event = result["webhook_event"]
        run = result["workflow_run"]
        # Format clean JSON response summarizing acceptance or duplicate suppression.
        body = {
            "status": result["status"],
            "is_duplicate": result["is_duplicate"],
            "webhook_event_id": str(event.id),
            "duplicate_count": event.duplicate_count,
            "workflow_run_id": str(run.id) if run else None,
            "workflow_status": run.status if run else None,
        }
        # Return 200 OK for safe duplicate suppression/status callbacks, 202 Accepted for new runs.
        is_sync_ack = result["is_duplicate"] or event.event_type == "delivery_status"
        http_status = status.HTTP_200_OK if is_sync_ack else status.HTTP_202_ACCEPTED
        return Response(body, status=http_status)


class TrackedRedirectView(APIView):
    """
    Public link tracking endpoint (/r/<token>/) that logs customer clicks before redirecting.
    [Part: Step 6 Tracked Redirects]
    """

    def get(self, request, token: str):
        """Log customer click timestamp/counter and redirect to PMS booking URL (or 410 if broken)."""
        try:
            # Atomically update click metrics and resolve target booking_url.
            workflow_run, booking_url = handle_tracked_redirect(token)
        except WorkflowRun.DoesNotExist:
            # Return HTTP 404 if redirect token does not match any workflow.
            return Response({"detail": "Invalid or expired tracking token."}, status=status.HTTP_404_NOT_FOUND)

        # If booking_url is empty/broken, return 410 Gone instead of redirecting to a dead URL.
        if not booking_url:
            return Response(
                {
                    "detail": "Booking link is unavailable or broken.",
                    "workflow_run_id": str(workflow_run.id),
                    "error_code": workflow_run.last_error_code,
                },
                status=status.HTTP_410_GONE,
            )

        # Perform standard HTTP 302 redirect to the guest's PMS booking checkout page.
        return HttpResponseRedirect(redirect_to=booking_url)


class AuditLogListView(generics.ListAPIView):
    """
    Read-only paginated list of immutable AuditLog entries filterable by tenant, run, or action.
    [Part: Immutable Audit Trail API]
    """

    # Prefetch tenant details for every audit row.
    queryset = AuditLog.objects.select_related("tenant", "workflow_run").all()
    # Serialize audit entries consistently.
    serializer_class = AuditLogSerializer
    # Filter audit entries by tenant slug, workflow_run UUID, action, or actor.
    filterset_fields = ["tenant__slug", "workflow_run", "action", "actor"]
    # Search inside actor, action, or transition statuses.
    search_fields = ["actor", "action", "from_status", "to_status"]


class AlertRuleViewSet(viewsets.ModelViewSet):
    """
    CRUD endpoint for managing tenant-specific AlertRules.
    [Part: Multi-Tenant Alerting Configuration API]
    """

    # Load all alert rules with tenant metadata.
    queryset = AlertRule.objects.select_related("tenant").all()
    # Serialize alert rules.
    serializer_class = AlertRuleSerializer
    # Filter alert rules by tenant slug, trigger condition, channel, or active flag.
    filterset_fields = ["tenant__slug", "trigger_on", "channel", "is_active"]


class AlertNotificationListView(generics.ListAPIView):
    """
    Read-only list of triggered AlertNotifications shown in the Operations Console Alerts feed.
    [Part: Operations Alerts Feed API]
    """

    # Query alerts ordered newest-first with tenant metadata.
    queryset = AlertNotification.objects.select_related("tenant", "workflow_run", "alert_rule").all()
    # Serialize alert notifications.
    serializer_class = AlertNotificationSerializer
    # Filter alerts by tenant slug, severity, delivery_status, or workflow_run.
    filterset_fields = ["tenant__slug", "severity", "delivery_status", "workflow_run"]


class ScenarioSimulatorView(APIView):
    """
    Runs built-in WhatsApp Cloud API failure/recovery scenarios locally without paid APIs.
    [Part: Scenario Simulator API]
    """

    @extend_schema(request=ScenarioSimulationRequestSerializer, responses={200: dict})
    def post(self, request):
        """Validate scenario choice and execute it through the live WhatsFlow Audit pipeline."""
        # Validate requested simulation scenario and optional guest parameters.
        serializer = ScenarioSimulationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            # Run chosen scenario via simulator service.
            result = run_simulation_scenario(**serializer.validated_data)
        except Tenant.DoesNotExist as exc:
            # Return HTTP 404 if requested tenant slug does not exist.
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)

        # Serialize resulting WorkflowRun details so the React Simulator panel can link straight to it.
        return Response(
            {
                "scenario": result["scenario"],
                "summary": result["summary"],
                "workflow_run": WorkflowRunDetailSerializer(result["workflow_run"]).data,
            },
            status=status.HTTP_200_OK,
        )
