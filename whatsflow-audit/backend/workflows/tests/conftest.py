"""
Pytest fixtures for WhatsFlow Audit backend tests.
[Part: Automated Verification & Test Fixtures]
"""

# Import pytest to define reusable database-backed test fixtures.
import pytest

# Import DRF APIClient to test HTTP REST endpoints, status codes, and JSON payloads.
from rest_framework.test import APIClient

# Import Tenant and AlertRule models to configure multi-tenant test fixtures.
from workflows.models import AlertChannel, AlertRule, AlertTrigger, Tenant


@pytest.fixture
def eager_celery(settings):
    """
    Force Celery tasks to run synchronously in-memory during tests without needing Redis.
    [Part: Async Task Test Harness]
    """
    # Execute Celery .delay() and .apply_async() calls synchronously on transaction commit.
    settings.CELERY_TASK_ALWAYS_EAGER = True
    # Surface task exceptions directly to pytest assertions.
    settings.CELERY_TASK_EAGER_PROPAGATES = True


@pytest.fixture
def api_client() -> APIClient:
    """Return a clean DRF APIClient instance for API endpoint tests."""
    # Instantiate DRF test client.
    return APIClient()


@pytest.fixture
def tenant_one(db) -> Tenant:
    """Create primary hospitality tenant with default alert rules for tests."""
    # Insert primary test hotel tenant.
    tenant = Tenant.objects.create(
        name="Grand Marina Test Hotel",
        slug="grand-marina-test",
        whatsapp_phone_number_id="999000111",
        stall_timeout_seconds=120,
    )
    # Attach log-channel alert rules for all four trigger types so alerts are tracked cleanly.
    for trigger in AlertTrigger.values:
        AlertRule.objects.create(
            tenant=tenant,
            name=f"Test Rule {trigger}",
            trigger_on=trigger,
            channel=AlertChannel.LOG,
            destination="#ops-test",
        )
    # Return created tenant fixture.
    return tenant


@pytest.fixture
def tenant_two(db) -> Tenant:
    """Create secondary hospitality tenant for verifying multi-tenant isolation."""
    # Insert second isolated hotel tenant.
    return Tenant.objects.create(
        name="Alpine Crest Test Resort",
        slug="alpine-crest-test",
        whatsapp_phone_number_id="999000222",
        stall_timeout_seconds=60,
    )
