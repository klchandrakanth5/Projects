"""
Celery application configuration for WhatsFlow Audit.
[Part: Async Task Queue & Retry Scheduler]
"""

# Import os so Celery can locate the Django settings module from environment variables.
import os

# Import the Celery class to instantiate the distributed task queue application.
from celery import Celery

# Set the default Django settings module for Celery CLI workers and Beat scheduler.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Create the Celery app instance named after our Django configuration package.
app = Celery("config")

# Load all CELERY_* settings from Django's settings module so configuration lives in one place.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Automatically discover tasks.py modules inside all registered Django apps (e.g., workflows/tasks.py).
app.autodiscover_tasks()
