import datetime
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

LINK_FIELDS = [
    "accreditations",
    "business_impact_analysis",
    "compliance_assessments",
    "contracts",
    "crq_studies",
    "ebios_studies",
    "entity_assessments",
    "evidences",
    "findings_assessments",
    "policies",
    "processings",
    "requirement_assessments",
    "risk_assessments",
    "risk_scenarios",
    "security_exceptions",
]


def _field_parts(apps, name):
    ValidationFlow = apps.get_model("core", "ValidationFlow")
    ContentType = apps.get_model("contenttypes", "ContentType")
    field = ValidationFlow._meta.get_field(name)
    return (
        field.remote_field.through,
        f"{field.m2m_field_name()}_id",
        f"{field.m2m_reverse_field_name()}_id",
        ContentType.objects.get_for_model(field.related_model),
    )


def copy_links_to_items(apps, schema_editor):
    ValidationFlowItem = apps.get_model("core", "ValidationFlowItem")
    expected = 0
    for name in LINK_FIELDS:
        through, source, target, content_type = _field_parts(apps, name)
        links = through.objects.values_list(source, target)
        expected += links.count()
        ValidationFlowItem.objects.bulk_create(
            (
                ValidationFlowItem(
                    validation_flow_id=flow_id,
                    content_type=content_type,
                    object_id=object_id,
                )
                for flow_id, object_id in links.iterator()
            ),
            batch_size=1000,
        )
    # The link tables are dropped right after this.
    if (copied := ValidationFlowItem.objects.count()) != expected:
        raise RuntimeError(f"Copied {copied} validation flow links out of {expected}.")


def copy_items_to_links(apps, schema_editor):
    ValidationFlowItem = apps.get_model("core", "ValidationFlowItem")
    Policy = apps.get_model("core", "Policy")
    restored = 0
    for name in LINK_FIELDS:
        through, source, target, content_type = _field_parts(apps, name)
        items = ValidationFlowItem.objects.filter(content_type=content_type)
        if name == "policies":
            items = items.filter(
                object_id__in=Policy.objects.filter(category="policy").values("pk")
            )
        links = [
            through(**{source: flow_id, target: object_id})
            for flow_id, object_id in items.values_list(
                "validation_flow_id", "object_id"
            )
        ]
        through.objects.bulk_create(links, batch_size=1000)
        restored += len(links)
    if restored != ValidationFlowItem.objects.count():
        raise RuntimeError(
            "Validation flows hold links that the previous schema cannot store; "
            "remove them before rolling back this migration."
        )


# Flow status -> (stage status, approver decision)
OUTCOMES = {
    "submitted": ("active", "pending"),
    "accepted": ("accepted", "approved"),
    "revoked": ("accepted", "approved"),
    "rejected": ("rejected", "rejected"),
    "change_requested": ("change_requested", "change_requested"),
    "expired": ("skipped", "pending"),
    "dropped": ("skipped", "pending"),
}
EVENT_OF = {
    "approved": "accepted",
    "rejected": "rejected",
    "change_requested": "change_requested",
}


def create_stages(apps, schema_editor):
    """Every existing flow becomes a flow with one stage: its approver."""
    ValidationFlow = apps.get_model("core", "ValidationFlow")
    ValidationStage = apps.get_model("core", "ValidationStage")
    StageApprover = apps.get_model("core", "StageApprover")
    FlowEvent = apps.get_model("core", "FlowEvent")

    for flow in ValidationFlow.objects.iterator(chunk_size=1000):
        status, decision = OUTCOMES.get(flow.status, ("active", "pending"))
        stage = ValidationStage.objects.create(validation_flow=flow, status=status)
        events = FlowEvent.objects.filter(validation_flow=flow)
        if flow.approver_id:
            decided = (
                events.filter(event_type=EVENT_OF.get(decision, ""))
                .order_by("-created_at")
                .first()
            )
            StageApprover.objects.create(
                stage=stage,
                user_id=flow.approver_id,
                decision=decision,
                decided_by_id=decided.event_actor_id if decided else None,
                decided_at=decided.created_at if decided else None,
            )
        events.update(stage=stage)

    # Flows already overdue stay open: nobody was told they would expire.
    ValidationFlow.objects.filter(
        status__in=["submitted", "change_requested"],
        validation_deadline__lt=datetime.date.today(),
    ).update(expires_at_deadline=False)


def check_single_stage(apps, schema_editor):
    """`approver` can only hold one user: refuse to roll back what it cannot."""
    ValidationStage = apps.get_model("core", "ValidationStage")
    StageApprover = apps.get_model("core", "StageApprover")
    if (
        ValidationStage.objects.filter(order__gt=1).exists()
        or StageApprover.objects.filter(team__isnull=False).exists()
        or ValidationStage.objects.annotate(count=models.Count("approvers"))
        .filter(count__gt=1)
        .exists()
    ):
        raise RuntimeError(
            "Some validation flows have several stages, several approvers or a team; "
            "rolling back would lose them."
        )
    ValidationFlow = apps.get_model("core", "ValidationFlow")
    if ValidationFlow.objects.filter(workflow_token__status="waiting").exists():
        raise RuntimeError(
            "Some workflow runs are waiting for an approval; rolling back would leave "
            "them waiting forever. Stop them first."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("automation", "0007_approval_requests"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("core", "0217_security_in_projects"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ValidationFlowItem",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="Created at"),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True, verbose_name="Updated at"),
                ),
                ("object_id", models.UUIDField()),
                (
                    "content_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="contenttypes.contenttype",
                    ),
                ),
                (
                    "validation_flow",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="items",
                        to="core.validationflow",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["content_type", "object_id"],
                        name="core_valida_content_087c04_idx",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("validation_flow", "content_type", "object_id"),
                        name="unique_validation_flow_item",
                    )
                ],
            },
        ),
        migrations.AddField(
            model_name="validationflow",
            name="lock_on_accept",
            field=models.BooleanField(default=True, editable=False),
        ),
        migrations.AddField(
            model_name="validationflow",
            name="origin",
            field=models.CharField(
                choices=[("manual", "Manual"), ("workflow", "Workflow")],
                default="manual",
                editable=False,
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="validationflow",
            name="workflow_token",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="validation_flows",
                to="automation.workflowtoken",
            ),
        ),
        migrations.AddField(
            model_name="validationflow",
            name="expires_at_deadline",
            field=models.BooleanField(default=True, editable=False),
        ),
        migrations.CreateModel(
            name="ValidationStage",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="Created at"),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True, verbose_name="Updated at"),
                ),
                ("order", models.PositiveSmallIntegerField(default=1)),
                ("name", models.CharField(blank=True, default="", max_length=200)),
                (
                    "mode",
                    models.CharField(
                        choices=[("any", "Any approver"), ("all", "All approvers")],
                        default="any",
                        max_length=10,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("active", "Active"),
                            ("accepted", "Accepted"),
                            ("rejected", "Rejected"),
                            ("change_requested", "Change requested"),
                            ("skipped", "Skipped"),
                        ],
                        default="pending",
                        max_length=20,
                    ),
                ),
                (
                    "validation_flow",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="stages",
                        to="core.validationflow",
                    ),
                ),
            ],
            options={
                "ordering": ["order"],
            },
        ),
        migrations.CreateModel(
            name="StageApprover",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="Created at"),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True, verbose_name="Updated at"),
                ),
                (
                    "decision",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("approved", "Approved"),
                            ("rejected", "Rejected"),
                            ("change_requested", "Change requested"),
                        ],
                        default="pending",
                        max_length=20,
                    ),
                ),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                (
                    "decided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "team",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="core.team",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "stage",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="approvers",
                        to="core.validationstage",
                    ),
                ),
            ],
            options={
                "ordering": ["created_at", "id"],
            },
        ),
        migrations.AddField(
            model_name="flowevent",
            name="stage",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to="core.validationstage",
            ),
        ),
        migrations.AddConstraint(
            model_name="validationstage",
            constraint=models.UniqueConstraint(
                fields=("validation_flow", "order"),
                name="unique_validation_stage_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="stageapprover",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("user__isnull", True), ("team__isnull", True), _connector="OR"
                ),
                name="stage_approver_user_or_team",
            ),
        ),
        migrations.RunPython(copy_links_to_items, copy_items_to_links),
        migrations.RunPython(create_stages, check_single_stage),
        migrations.RemoveField(
            model_name="validationflow",
            name="accreditations",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="business_impact_analysis",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="compliance_assessments",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="contracts",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="crq_studies",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="ebios_studies",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="entity_assessments",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="evidences",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="findings_assessments",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="policies",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="processings",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="requirement_assessments",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="risk_assessments",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="risk_scenarios",
        ),
        migrations.RemoveField(
            model_name="validationflow",
            name="security_exceptions",
        ),
    ]
