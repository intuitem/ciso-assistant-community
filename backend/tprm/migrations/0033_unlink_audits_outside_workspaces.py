import logging

from django.db import migrations

logger = logging.getLogger(__name__)


def unlink_audits_outside_workspaces(apps, schema_editor):
    # An audit linked to an entity assessment sits in a third-party workspace,
    # and from this version on it cannot leave it. Where an earlier version let
    # it be moved to a domain, the third party can no longer open it: the link is
    # removed, and so are the third party's contacts on the audit, which would
    # otherwise still be emailed about it. The audit and its answers stay where
    # they are.
    EntityAssessment = apps.get_model("tprm", "EntityAssessment")
    RequirementAssignment = apps.get_model("core", "RequirementAssignment")
    moved = (
        EntityAssessment.objects.filter(compliance_assessment__isnull=False)
        .exclude(compliance_assessment__folder__content_type="EN")
        .select_related("compliance_assessment__folder")
    )
    for assessment in moved:
        audit = assessment.compliance_assessment
        logger.warning(
            "Entity assessment %s: unlinking its audit %s, which sits outside a "
            "third-party workspace, in folder %s (%s)",
            assessment.pk,
            audit.pk,
            audit.folder.name,
            audit.folder_id,
        )
        audit.authors.remove(*audit.authors.filter(user__is_third_party=True))
        for assignment in RequirementAssignment.objects.filter(
            compliance_assessment=audit
        ):
            third_parties = list(assignment.actor.filter(user__is_third_party=True))
            if not third_parties:
                continue
            assignment.actor.remove(*third_parties)
            if not assignment.actor.exists():
                # Nobody is left on it: it was the third party's.
                assignment.delete()
        assessment.compliance_assessment = None
        assessment.save(update_fields=["compliance_assessment"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0213_terminology_hexcolor_order"),
        ("iam", "0038_remove_respondent_groups_outside_enclaves"),
        ("tprm", "0032_representative_is_preferred"),
    ]

    operations = [
        migrations.RunPython(
            unlink_audits_outside_workspaces, migrations.RunPython.noop
        ),
    ]
