from django.db import migrations

# Publishing a revision now retires the older ones still in progress. Do the same
# for documents already holding some under a published revision.
ACTIVE_STATUSES = ("draft", "change_requested", "in_review", "validated")


def retire_older_active_revisions(apps, schema_editor):
    DocumentRevision = apps.get_model("doc_management", "DocumentRevision")
    published = (
        DocumentRevision.objects.filter(status="published")
        .values_list("document_id", "version_number")
        .iterator()
    )
    for document_id, version_number in published:
        DocumentRevision.objects.filter(
            document_id=document_id,
            version_number__lt=version_number,
            status__in=ACTIVE_STATUSES,
        ).update(status="deprecated")


class Migration(migrations.Migration):
    dependencies = [("doc_management", "0009_published_read_permission")]

    operations = [
        migrations.RunPython(retire_older_active_revisions, migrations.RunPython.noop)
    ]
