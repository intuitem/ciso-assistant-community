import logging

from django.db import migrations

logger = logging.getLogger(__name__)


def report_audits_outside_workspaces(apps, schema_editor):
    # An audit linked to an entity assessment is meant to sit in a third-party
    # workspace. Where it was moved to a domain, the third party can no longer
    # open it from this version on. Nothing is changed here: the assessment's
    # form shows the situation, and a user unlinks the audit or links one again.
    EntityAssessment = apps.get_model("tprm", "EntityAssessment")
    moved = (
        EntityAssessment.objects.filter(compliance_assessment__isnull=False)
        .exclude(compliance_assessment__folder__content_type="EN")
        .select_related("compliance_assessment__folder")
    )
    for assessment in moved:
        audit = assessment.compliance_assessment
        logger.warning(
            "Entity assessment %s: its audit %s sits outside a third-party "
            "workspace, in folder %s (%s)",
            assessment.pk,
            audit.pk,
            audit.folder.name,
            audit.folder_id,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0038_remove_respondent_groups_outside_enclaves"),
        ("tprm", "0032_representative_is_preferred"),
    ]

    operations = [
        migrations.RunPython(
            report_audits_outside_workspaces, migrations.RunPython.noop
        ),
    ]
