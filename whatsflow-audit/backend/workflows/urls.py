"""
URL routing for the workflows app (REST v1 API endpoints).
[Part: DRF API Routing]
"""

# Import path and include to declare URL routes cleanly.
from django.urls import include, path

# Import DRF DefaultRouter to auto-generate CRUD routes for ViewSets.
from rest_framework.routers import DefaultRouter

# Import all views exposed under /api/v1/.
from .views import (
    AlertNotificationListView,
    AlertRuleViewSet,
    AuditLogListView,
    DashboardMetricsView,
    HealthCheckView,
    ScenarioSimulatorView,
    TenantViewSet,
    WhatsAppWebhookIngestView,
    WorkflowRunViewSet,
)

# Instantiate DRF router for ViewSet resources.
router = DefaultRouter()
# Register /api/v1/tenants/ CRUD endpoints.
router.register("tenants", TenantViewSet, basename="tenant")
# Register /api/v1/workflows/ list, detail, retry, and stall-watchdog endpoints.
router.register("workflows", WorkflowRunViewSet, basename="workflow")
# Register /api/v1/alert-rules/ CRUD endpoints.
router.register("alert-rules", AlertRuleViewSet, basename="alert-rule")

# Define explicit URL patterns combined with router-generated ViewSet routes.
urlpatterns = [
    # Service health check for Docker & uptime probes.
    path("health/", HealthCheckView.as_view(), name="health-check"),
    # Aggregated KPI metrics for React Overview & Failure Dashboard cards.
    path("metrics/", DashboardMetricsView.as_view(), name="dashboard-metrics"),
    # WhatsApp webhook endpoint using metadata.phone_number_id or X-Tenant-Slug routing.
    path("webhooks/whatsapp/", WhatsAppWebhookIngestView.as_view(), name="whatsapp-webhook"),
    # Tenant-explicit WhatsApp webhook endpoint (/api/v1/webhooks/whatsapp/<tenant_slug>/).
    path(
        "webhooks/whatsapp/<slug:tenant_slug>/",
        WhatsAppWebhookIngestView.as_view(),
        name="whatsapp-webhook-tenant",
    ),
    # Immutable AuditLog feed endpoint.
    path("audit-logs/", AuditLogListView.as_view(), name="audit-log-list"),
    # Triggered AlertNotification feed endpoint.
    path("alerts/", AlertNotificationListView.as_view(), name="alert-list"),
    # Built-in Scenario Simulator endpoint for local demos and testing.
    path("simulator/run/", ScenarioSimulatorView.as_view(), name="simulator-run"),
    # Include all router-generated ViewSet URLs.
    path("", include(router.urls)),
]
