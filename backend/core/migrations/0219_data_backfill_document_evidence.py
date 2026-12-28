from django.db import migrations
from django.db.models import F

BATCH_SIZE = 2000


def backfill_document_evidence(apps, schema_editor):
    """Every existing document gets its builtin evidence, as a new one does when it
    is created. A published document gets one revision per language published
    today; a draft gets an empty evidence."""
    DocumentContainer = apps.get_model("doc_management", "DocumentContainer")
    DocumentRevision = apps.get_model("doc_management", "DocumentRevision")
    Evidence = apps.get_model("core", "Evidence")
    EvidenceRevision = apps.get_model("core", "EvidenceRevision")

    published = {}
    for row in (
        DocumentRevision.objects.filter(
            status="published", document__container__isnull=False
        )
        .order_by("published_at", "id")
        .values(
            "id",
            "document__container_id",
            "author_id",
            "reviewer_id",
            "published_at",
        )
    ):
        published.setdefault(row["document__container_id"], []).append(row)

    done = set(
        Evidence.objects.filter(document__isnull=False).values_list(
            "document_id", flat=True
        )
    )
    evidences = [
        Evidence(
            document_id=container["id"],
            # Historical models skip save(): the name is copied here as
            # DocumentContainer.evidence_name does.
            name=container["name"] or container["ref_id"] or str(container["id"]),
            folder_id=container["folder_id"],
            status="approved" if container["id"] in published else "draft",
        )
        for container in DocumentContainer.objects.values(
            "id", "name", "ref_id", "folder_id"
        )
        if container["id"] not in done
    ]
    Evidence.objects.bulk_create(evidences, batch_size=BATCH_SIZE)

    EvidenceRevision.objects.bulk_create(
        (
            EvidenceRevision(
                evidence_id=evidence.id,
                folder_id=evidence.folder_id,
                document_revision_id=revision["id"],
                version=version,
                uploaded_by_id=revision["author_id"],
                review_status="approved",
                reviewed_by_id=revision["reviewer_id"],
                reviewed_at=revision["published_at"],
            )
            for evidence in evidences
            for version, revision in enumerate(
                published.get(evidence.document_id, []), start=1
            )
        ),
        batch_size=BATCH_SIZE,
    )
    # bulk_create stamps `updated_at` with the time of the upgrade, and the
    # staleness warning reads it: a publication keeps its own date.
    EvidenceRevision.objects.filter(
        document_revision__isnull=False, reviewed_at__isnull=False
    ).update(updated_at=F("reviewed_at"))


def remove_document_evidence(apps, schema_editor):
    """Without the pointer these rows would stay behind as ordinary, empty
    evidence."""
    Evidence = apps.get_model("core", "Evidence")
    Evidence.objects.filter(document__isnull=False).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0218_evidence_document"),
    ]

    operations = [
        migrations.RunPython(backfill_document_evidence, remove_document_evidence),
    ]
