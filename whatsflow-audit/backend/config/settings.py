"""
Django settings for WhatsFlow Audit backend.
[Part: Core Configuration, Database, DRF, CORS, OpenAPI & Celery Beat]
"""

# Import os to read environment variables for database, Redis, CORS, and secret configuration.
import os

# Import Path to compute filesystem paths relative to the backend project root.
from pathlib import Path

# Import load_dotenv to load local .env settings during development without exporting them manually.
from dotenv import load_dotenv

# Resolve BASE_DIR to the backend/ directory so relative paths (like db.sqlite3) work reliably.
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from backend/.env if present so local overrides take effect cleanly.
load_dotenv(BASE_DIR / ".env")

# Read SECRET_KEY from environment with a development-only fallback for quick local runs.
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-insecure-whatsflow-audit-secret-key")

# Enable DEBUG mode only when explicitly configured (defaults to True for local development).
DEBUG = os.getenv("DJANGO_DEBUG", "true").lower() == "true"

# Parse comma-separated ALLOWED_HOSTS from env so Docker, localhost, and production hosts all work.
ALLOWED_HOSTS = [
    h.strip()
    for h in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,0.0.0.0").split(",")
    if h.strip()
]

# Register Django built-ins, third-party API/CORS/OpenAPI packages, and our workflows app.
INSTALLED_APPS = [
    # Django admin site for inspecting tenants, workflows, audit logs, and alert rules.
    "django.contrib.admin",
    # Django authentication framework for operator/admin identity tracking.
    "django.contrib.auth",
    # Content types framework required by Django permissions and admin.
    "django.contrib.contenttypes",
    # Session middleware backing Django admin and browsable API logins.
    "django.contrib.sessions",
    # Flash messages support required by Django admin.
    "django.contrib.messages",
    # Static files handling for admin and Swagger UI assets.
    "django.contrib.staticfiles",
    # CORS headers so the React.js SPA (localhost:5173) can call DRF endpoints securely.
    "corsheaders",
    # Django REST Framework powering webhook ingestion, operations APIs, and manual retries.
    "rest_framework",
    # Filter backend enabling query-param filtering on workflow status, tenant, and step.
    "django_filters",
    # OpenAPI 3.0 schema & Swagger/ReDoc docs for typed frontend/API integration.
    "drf_spectacular",
    # Core WhatsFlow Audit application containing workflow state machine, tasks, and APIs.
    "workflows",
]

# Configure request/response middleware stack with CorsMiddleware placed before CommonMiddleware.
MIDDLEWARE = [
    # Security headers middleware protecting HTTP responses.
    "django.middleware.security.SecurityMiddleware",
    # Session middleware for Django admin and authenticated operator requests.
    "django.contrib.sessions.middleware.SessionMiddleware",
    # CORS middleware must run before CommonMiddleware to attach Access-Control headers properly.
    "corsheaders.middleware.CorsMiddleware",
    # Common HTTP utilities (URL normalization, ETag, Content-Length).
    "django.middleware.common.CommonMiddleware",
    # CSRF protection for browser-submitted session requests.
    "django.middleware.csrf.CsrfViewMiddleware",
    # Attaches authenticated User object to each incoming request.
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Enables Django admin status/error messages.
    "django.contrib.messages.middleware.MessageMiddleware",
    # Prevents clickjacking by setting X-Frame-Options header.
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Point Django to the root URL dispatcher module.
ROOT_URLCONF = "config.urls"

# Configure Django templates (used by Django Admin and drf-spectacular Swagger UI).
TEMPLATES = [
    {
        # Use Django's standard template engine.
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # No custom template directories needed since frontend is a separate React.js SPA.
        "DIRS": [],
        # Allow templates inside installed apps (admin, drf-spectacular).
        "APP_DIRS": True,
        # Standard template context processors for request, auth, and messages.
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# Expose WSGI entry point for Gunicorn / Django dev server.
WSGI_APPLICATION = "config.wsgi.application"

# Read database engine selector (use Postgres in Docker/prod, SQLite fallback for quick local tests).
DB_ENGINE = os.getenv("DB_ENGINE", "sqlite")

# Configure PostgreSQL when DB_ENGINE=postgres so multi-tenant constraints and JSONB run natively.
if DB_ENGINE == "postgres":
    DATABASES = {
        "default": {
            # Use Django's PostgreSQL backend backed by psycopg3.
            "ENGINE": "django.db.backends.postgresql",
            # Database name inside PostgreSQL instance.
            "NAME": os.getenv("POSTGRES_DB", "whatsflow_audit"),
            # PostgreSQL role username.
            "USER": os.getenv("POSTGRES_USER", "whatsflow"),
            # PostgreSQL role password.
            "PASSWORD": os.getenv("POSTGRES_PASSWORD", "whatsflow"),
            # PostgreSQL hostname (e.g., 'db' in Docker Compose or 'localhost' locally).
            "HOST": os.getenv("POSTGRES_HOST", "localhost"),
            # PostgreSQL TCP port.
            "PORT": os.getenv("POSTGRES_PORT", "5432"),
        }
    }
# Fall back to SQLite when DB_ENGINE != postgres so tests and local checks work without Postgres running.
else:
    DATABASES = {
        "default": {
            # Use SQLite for zero-dependency local testing.
            "ENGINE": "django.db.backends.sqlite3",
            # Store local SQLite DB file inside backend/ directory.
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# Configure standard Django password validators for admin user accounts.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Set default language code for Django localization.
LANGUAGE_CODE = "en-us"

# Store all timestamps in UTC so distributed webhook & Celery Beat comparisons stay timezone-safe.
TIME_ZONE = "UTC"

# Enable Django internationalization machinery.
USE_I18N = True

# Store timezone-aware datetimes in the database.
USE_TZ = True

# Define URL prefix for static assets (Django Admin & Swagger UI).
STATIC_URL = "static/"

# Use BigAutoField as default primary key type for any models without an explicit UUIDField.
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Configure CORS allowed origins so the React.js Vite dev server and Docker frontend can call the API.
CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000",
    ).split(",")
    if origin.strip()
]

# Configure Django REST Framework defaults for schema generation, filtering, and pagination.
REST_FRAMEWORK = {
    # Use drf-spectacular's AutoSchema to generate OpenAPI 3.0 contracts for React & API docs.
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # Enable django-filter, search, and ordering across list endpoints (e.g. Failures table).
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    # Use standard limit/offset pagination so large failure tables load smoothly in React.
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    # Return 25 workflow records per page by default.
    "PAGE_SIZE": 25,
}

# Configure OpenAPI 3.0 metadata displayed in Swagger UI (/api/docs/) and ReDoc.
SPECTACULAR_SETTINGS = {
    # API title shown in documentation headers.
    "TITLE": "WhatsFlow Audit API",
    # Summary explaining the reliability & observability platform purpose.
    "DESCRIPTION": "WhatsApp Business Workflow Failure Tracker, Recovery Engine, and Operations API",
    # Semantic API version for v1 endpoints.
    "VERSION": "1.0.0",
    # Exclude raw schema endpoint from the generated OpenAPI document itself.
    "SERVE_INCLUDE_SCHEMA": False,
}

# Configure Redis URL for Celery broker (async task queueing and retry scheduling).
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")

# Configure Redis URL for Celery result backend (tracking async task outcomes).
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")

# Serialize Celery task payloads as JSON for safety, readability, and cross-version compatibility.
CELERY_TASK_SERIALIZER = "json"

# Only accept JSON-serialized task messages to prevent unsafe pickle deserialization.
CELERY_ACCEPT_CONTENT = ["json"]

# Serialize task results as JSON as well.
CELERY_RESULT_SERIALIZER = "json"

# Align Celery Beat timezone with Django's UTC timezone for consistent stall timeout checks.
CELERY_TIMEZONE = "UTC"

# Allow eager synchronous execution in local/test mode when Redis isn't running.
CELERY_TASK_ALWAYS_EAGER = os.getenv("CELERY_TASK_ALWAYS_EAGER", "false").lower() == "true"

# Propagate exceptions during eager mode so unit tests catch task failures immediately.
CELERY_TASK_EAGER_PROPAGATES = True

# Configure Celery Beat periodic tasks (the stalled-workflow watchdog).
CELERY_BEAT_SCHEDULE = {
    # Periodically scan for mid-flight workflows that stopped progressing past tenant stall timeout.
    "detect-stalled-workflows-every-minute": {
        # Dotted path to the Celery Beat watchdog task in workflows/tasks.py.
        "task": "workflows.tasks.detect_stalled_workflows_task",
        # Run every 60 seconds to detect silent worker crashes or missing delivery callbacks quickly.
        "schedule": 60.0,
    },
}

# Configure base public URL used when generating tracked redirect links (/r/<token>/).
WHATSFLOW_BASE_URL = os.getenv("WHATSFLOW_BASE_URL", "http://localhost:8000")

# Configure default max automatic Celery retries for transient errors before marking permanently failed.
WHATSFLOW_DEFAULT_MAX_RETRIES = int(os.getenv("WHATSFLOW_DEFAULT_MAX_RETRIES", "3"))

# Configure base exponential backoff seconds between transient step retries (e.g., 2s, 4s, 8s).
WHATSFLOW_RETRY_BACKOFF_SECONDS = int(os.getenv("WHATSFLOW_RETRY_BACKOFF_SECONDS", "2"))

# Configure HTTP request timeout in seconds for outbound PMS booking API & WhatsApp Cloud API calls.
WHATSFLOW_HTTP_TIMEOUT_SECONDS = float(os.getenv("WHATSFLOW_HTTP_TIMEOUT_SECONDS", "5.0"))
