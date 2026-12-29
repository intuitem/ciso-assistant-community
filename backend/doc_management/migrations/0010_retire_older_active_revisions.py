from django.db import migrations

# A document whose newer revision is published can still hold older revisions in
# an active status: validated (with a Publish button that can no longer work) or
# in review (approvable, and then stuck the same way). Publishing now retires
# them; this does the same for documents already in that state.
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
