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

    # A policy has one document as its text and points to it. The former relation
    # could hold several, and the policy page showed any of them: the text is
    # the first one of type Policy, else the first one linked.
    text = {}
    for (
        policy_id,
        document_id,
        document_type,
    ) in DocumentContainer.policies.through.objects.order_by("id").values_list(
        "policy_id", "documentcontainer_id", "documentcontainer__document_type"
    ):
        is_policy = document_type == "policy"
        if policy_id not in text or (is_policy and not text[policy_id][1]):
            text[policy_id] = (document_id, is_policy)
    policies = list(AppliedControl.objects.filter(pk__in=text).only("id"))
    for policy in policies:
        policy.document_id = text[policy.id][0]
    # bulk_update leaves `updated_at` alone: the upgrade edits no policy.
    AppliedControl.objects.bulk_update(policies, ["document"], batch_size=BATCH_SIZE)


def evidence_to_links(apps, schema_editor):
    """The text of a policy goes back to the former relation with policies. The
    other documents attached to a control or a policy go back to the one with
    applied controls: a best effort, as that is not where all of them were."""
    DocumentContainer = apps.get_model("doc_management", "DocumentContainer")
    AppliedControl = apps.get_model("core", "AppliedControl")
    FormerText = DocumentContainer.policies.through
    Former = DocumentContainer.applied_controls.through

    texts = set(
        AppliedControl.objects.filter(document__isnull=False).values_list(
            "document_id", "id"
        )
    )
    known = set(FormerText.objects.values_list("documentcontainer_id", "policy_id"))
    FormerText.objects.bulk_create(
        (
            FormerText(documentcontainer_id=document_id, policy_id=policy_id)
            for document_id, policy_id in sorted(texts - known)
        ),
        batch_size=BATCH_SIZE,
    )

    seen = set(Former.objects.values_list("documentcontainer_id", "appliedcontrol_id"))
    rows = []
    for document_id, control_id in (
        AppliedControl.evidences.through.objects.filter(
            evidence__document__isnull=False
        )
        .order_by("id")
        .values_list("evidence__document_id", "appliedcontrol_id")
    ):
        if (document_id, control_id) in seen or (document_id, control_id) in texts:
            continue
        seen.add((document_id, control_id))
        rows.append(
            Former(documentcontainer_id=document_id, appliedcontrol_id=control_id)
        )
    Former.objects.bulk_create(rows, batch_size=BATCH_SIZE)


class Migration(migrations.Migration):
    dependencies = [
        ("doc_management", "0011_standard_plan_manual_document_types"),
        ("core", "0225_data_backfill_document_evidence"),
    ]

    operations = [
        migrations.RunPython(links_to_evidence, evidence_to_links),
    ]
