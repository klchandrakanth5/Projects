"""
Management command to populate sample hospitality tenants, alert rules, and workflow scenarios.
[Part: Local Demo Data & Onboarding]
"""

# Import BaseCommand to implement a standard `python manage.py seed_demo` CLI command.
from django.core.management.base import BaseCommand

# Import models for creating demo tenants and alert rules idempotently.
from workflows.models import AlertChannel, AlertRule, AlertTrigger, Tenant

# Import simulator service to generate realistic workflow runs across failure states.
from workflows.services.simulator import run_simulation_scenario


class Command(BaseCommand):
    """
    Seeds two hospitality SaaS tenants, alert rules, and sample workflow scenarios.
    [Part: Demo Seeding]
    """

    # Help string shown when running `python manage.py help seed_demo`.
    help = "Seed sample hospitality tenants, alert rules, and WhatsFlow Audit demo scenarios."

    def add_arguments(self, parser):
        """Register optional CLI flag to create only tenants/rules without sample runs."""
        # Allow skipping scenario runs if operator wants clean empty tenants only.
        parser.add_argument(
            "--tenants-only",
            action="store_true",
            help="Create sample tenants and alert rules without running simulated scenarios.",
        )

    def handle(self, *args, **options):
        """Execute idempotent demo seeding inside Django management CLI."""
        # Define two realistic hotel tenants so multi-tenant filtering is immediately testable.
        demo_tenants = [
            {
                "name": "Grand Marina Hotel",
                "slug": "grand-marina",
                "whatsapp_phone_number_id": "100200300400",
                "stall_timeout_seconds": 300,
            },
            {
                "name": "Alpine Crest Resort",
                "slug": "alpine-crest",
                "whatsapp_phone_number_id": "500600700800",
                "stall_timeout_seconds": 180,
            },
        ]

        # Create or retrieve each demo tenant and ensure default AlertRules exist.
        for tenant_data in demo_tenants:
            tenant, created = Tenant.objects.get_or_create(
                slug=tenant_data["slug"],
                defaults=tenant_data,
            )
            # Log whether tenant was newly created or already existed.
            verb = "Created" if created else "Found existing"
            self.stdout.write(f"{verb} tenant: {tenant.name} ({tenant.slug})")

            # Ensure every failure trigger has an active log-channel AlertRule for this tenant.
            for trigger in AlertTrigger.values:
                AlertRule.objects.get_or_create(
                    tenant=tenant,
                    trigger_on=trigger,
                    channel=AlertChannel.LOG,
                    defaults={
                        "name": f"{tenant.name} — {trigger.replace('_', ' ').title()}",
                        "destination": f"#{tenant.slug}-ops-alerts",
                        "is_active": True,
                    },
                )

        # Skip sample workflow runs if --tenants-only was passed.
        if options["tenants_only"]:
            self.stdout.write(self.style.SUCCESS("Seeded tenants and alert rules cleanly."))
            return

        # Run representative demo scenarios across both tenants if no runs exist yet.
        if not Tenant.objects.first().workflow_runs.exists():
            # Seed happy path, auto-recovered timeout, permanent failure, delivery failure, duplicate, and stall.
            scenarios_to_seed = [
                ("grand-marina", "happy_path", "+15551112201", "Maya Lin"),
                ("grand-marina", "pms_timeout_recover", "+15551112202", "Daniel Brooks"),
                ("grand-marina", "silent_delivery_failure", "+15551112203", "Priya Nair"),
                ("grand-marina", "duplicate_webhook", "+15551112204", "Liam O'Connor"),
                ("alpine-crest", "pms_permanent_4xx", "+15552223301", "Sofia Rossi"),
                ("alpine-crest", "stalled_workflow", "+15552223302", "Noah Kim"),
            ]
            # Execute each demo scenario through the live pipeline.
            for slug, scenario, phone, name in scenarios_to_seed:
                result = run_simulation_scenario(
                    scenario=scenario,
                    tenant_slug=slug,
                    customer_phone=phone,
                    customer_name=name,
                )
                self.stdout.write(f"  [{slug}] {scenario}: {result['summary']}")

        # Print final success banner to terminal.
        self.stdout.write(self.style.SUCCESS("WhatsFlow Audit demo data seeded successfully."))
