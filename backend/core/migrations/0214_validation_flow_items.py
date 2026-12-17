import uuid

import django.db.models.deletion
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


class Migration(migrations.Migration):
    dependencies = [
        ("contenttypes", "0002_remove_content_type_name"),
        ("core", "0213_terminology_hexcolor_order"),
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
        migrations.RunPython(copy_links_to_items, copy_items_to_links),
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
