"""Queue RFC 3161 timestamps for evidence revisions that have none yet.

New uploads are timestamped automatically once a TSA URL is set; this command
covers the files uploaded before that.
"""

from django.core.management.base import BaseCommand, CommandError

from core.models import EvidenceRevision
from core.tasks import timestamp_evidence_revision
from core.timestamping import get_tsa_url


class Command(BaseCommand):
    help = "Queue RFC 3161 timestamps for evidence attachments that have none."

    def add_arguments(self, parser):
        parser.add_argument(
            "--interval",
            type=int,
            default=15,
            help="Seconds between requests. Public TSAs such as Sectigo ask for at least 15.",
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Only count, queue nothing."
        )

    def handle(self, *args, **options):
        if not get_tsa_url():
            raise CommandError("No TSA URL set in the general settings.")
        interval = max(options["interval"], 0)
        pending = (
            EvidenceRevision.objects.filter(timestamped_at__isnull=True)
            .exclude(attachment_hash__isnull=True)
            .exclude(attachment_hash="")
            .order_by("created_at")
            .values_list("pk", flat=True)
        )
        if options["dry_run"]:
            self.stdout.write(f"{pending.count()} revision(s) without a timestamp.")
            return
        count = 0
        for count, pk in enumerate(pending.iterator(), start=1):
            timestamp_evidence_revision.schedule(
                args=(pk,), delay=(count - 1) * interval
            )
        self.stdout.write(
            self.style.SUCCESS(f"Queued {count} revision(s), {interval}s apart.")
        )
