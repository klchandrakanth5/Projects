"""
Root URL configuration for WhatsFlow Audit backend.
[Part: Root Routing, OpenAPI Docs & Tracked Redirects]
"""

# Import Django admin site so operators can inspect raw database tables at /admin/.
from django.contrib import admin

# Import path and include to mount app routes and API docs.
from django.urls import include, path

# Import drf-spectacular views to serve OpenAPI 3.0 YAML/JSON schema and Swagger/ReDoc UI.
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

# Import public tracked redirect view and root API index view from workflows app.
from workflows.views import ApiIndexView, TrackedRedirectView

# Define top-level URL routing table for the Django backend.
urlpatterns = [
    # Root API index listing Swagger UI, v1 endpoints, and admin links.
    path("", ApiIndexView.as_view(), name="api-root"),
    # Django Admin panel.
    path("admin/", admin.site.urls),
    # Public customer link redirect tracking endpoint (/r/<token>/).
    path("r/<str:token>/", TrackedRedirectView.as_view(), name="tracked-redirect"),
    # OpenAPI 3.0 schema endpoint consumed by Swagger UI and frontend API tooling.
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    # Interactive Swagger UI documentation at /api/docs/.
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    # Clean ReDoc API documentation at /api/redoc/.
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    # Mount all WhatsFlow Audit v1 API routes under /api/v1/.
    path("api/v1/", include("workflows.urls")),
]
