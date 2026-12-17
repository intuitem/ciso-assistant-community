import datetime
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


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


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0214_validation_flow_items"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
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
        migrations.RunPython(create_stages, check_single_stage),
    ]
