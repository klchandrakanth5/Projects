"""
Django config package initializer.
[Part: Core Configuration & Celery Startup Hook]
"""

# Import the Celery app instance so Django ensures it is loaded whenever the server starts.
from .celery import app as celery_app

# Export celery_app at the package level so @shared_task decorators bind to it reliably.
__all__ = ("celery_app",)
