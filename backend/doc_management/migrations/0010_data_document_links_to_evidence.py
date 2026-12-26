from django.db import migrations

BATCH_SIZE = 2000


def links_to_evidence(apps, schema_editor):
    """A document is now attached to an applied control or a policy through its
    evidence. Every link the two former relations hold becomes a link between
    that control or policy and the document's evidence, drafts included."""
    DocumentContainer = apps.get_model("doc_management", "DocumentContainer")
    AppliedControl = apps.get_model("core", "AppliedControl")
    Evidence = apps.get_model("core", "Evidence")
    Attached = AppliedControl.evidences.through

    evidence_of = dict(
        Evidence.objects.filter(document__isnull=False).values_list("document_id", "id")
    )
    seen = set(Attached.objects.values_list("appliedcontrol_id", "evidence_id"))
    rows = []
    # A policy's own document first: it must stay the first document attached to
    # the policy, which is how its text is told apart afterwards.
    for former, control_column in (
        (DocumentContainer.policies.through, "policy_id"),
        (DocumentContainer.applied_controls.through, "appliedcontrol_id"),
    ):
        for document_id, control_id in former.objects.order_by("id").values_list(
            "documentcontainer_id", control_column
        ):
            pair = (control_id, evidence_of.get(document_id))
            if pair[1] is None or pair in seen:
                continue
            seen.add(pair)
            rows.append(Attached(appliedcontrol_id=pair[0], evidence_id=pair[1]))
    Attached.objects.bulk_create(rows, batch_size=BATCH_SIZE)


def evidence_to_links(apps, schema_editor):
    """Best effort: the documents attached to a control or a policy go back to
    the former relation with applied controls. Which of them was a policy's own
    document is not recorded any more."""
    DocumentContainer = apps.get_model("doc_management", "DocumentContainer")
    AppliedControl = apps.get_model("core", "AppliedControl")
    Former = DocumentContainer.applied_controls.through

    seen = set(Former.objects.values_list("documentcontainer_id", "appliedcontrol_id"))
    rows = []
    for document_id, control_id in (
        AppliedControl.evidences.through.objects.filter(
            evidence__document__isnull=False
        )
        .order_by("id")
        .values_list("evidence__document_id", "appliedcontrol_id")
    ):
        if (document_id, control_id) in seen:
            continue
        seen.add((document_id, control_id))
        rows.append(
            Former(documentcontainer_id=document_id, appliedcontrol_id=control_id)
        )
    Former.objects.bulk_create(rows, batch_size=BATCH_SIZE)


class Migration(migrations.Migration):
    dependencies = [
        ("doc_management", "0009_published_read_permission"),
        ("core", "0218_data_backfill_document_evidence"),
    ]

    operations = [
        migrations.RunPython(links_to_evidence, evidence_to_links),
    ]
