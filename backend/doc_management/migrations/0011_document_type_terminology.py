import django.db.models.deletion
from django.db import migrations, models

# Same conversion as privacy 0020: rename the choice column, add the FK, copy by
# name, drop the old column.

# model -> related_name of its document_type FK
MODELS = {
    "documentcontainer": "document_containers",
    "documenttemplate": "document_templates",
}


def document_type_fk(related_name):
    return models.ForeignKey(
        blank=True,
        limit_choices_to={"field_path": "document.type"},
        null=True,
        on_delete=django.db.models.deletion.PROTECT,
        related_name=related_name,
        to="core.terminology",
        verbose_name="Document type",
    )


def forward(apps, schema_editor):
    from doc_management.terminology_seeds import DEFAULT_DOCUMENT_TYPES

    Terminology = apps.get_model("core", "Terminology")

    # Runs after core 0213, so set order here as Terminology._seed_defaults does.
    for position, item in enumerate(DEFAULT_DOCUMENT_TYPES, start=1):
        Terminology.objects.update_or_create(
            name=item["name"],
            field_path=item["field_path"],
            defaults={k: v for k, v in item.items() if k != "is_visible"},
            create_defaults={**item, "order": position},
        )

    terms = {}
    for model_name in MODELS:
        Model = apps.get_model("doc_management", model_name)
        values = Model.objects.values_list("document_type_old", flat=True).distinct()
        for value in values:
            name = value or "policy"
            if name not in terms:
                terms[name] = Terminology.objects.filter(
                    name=name, field_path="document.type"
                ).first() or Terminology.objects.create(
                    name=name,
                    field_path="document.type",
                    builtin=False,
                    is_visible=True,
                    order=Terminology.objects.filter(field_path="document.type").count()
                    + 1,
                )
            Model.objects.filter(document_type_old=value).update(
                document_type=terms[name]
            )


def backward(apps, schema_editor):
    # Runs once document_type_old is back and before the FK is dropped.
    # The legacy column is max_length=20, so longer custom names are cut.
    for model_name in MODELS:
        Model = apps.get_model("doc_management", model_name)
        names = (
            Model.objects.exclude(document_type=None)
            .values_list("document_type__name", flat=True)
            .distinct()
        )
        for name in names:
            Model.objects.filter(document_type__name=name).update(
                document_type_old=name[:20]
            )


class Migration(migrations.Migration):
    atomic = False  # PostgreSQL: avoids trigger event conflicts when adding the FK

    dependencies = [
        ("core", "0220_alter_terminology_field_path"),
        ("doc_management", "0010_retire_older_active_revisions"),
    ]

    operations = [
        *(
            migrations.RenameField(
                model_name=model_name,
                old_name="document_type",
                new_name="document_type_old",
            )
            for model_name in MODELS
        ),
        *(
            migrations.AddField(
                model_name=model_name,
                name="document_type",
                field=document_type_fk(related_name),
            )
            for model_name, related_name in MODELS.items()
        ),
        migrations.RunPython(forward, backward),
        *(
            migrations.RemoveField(model_name=model_name, name="document_type_old")
            for model_name in MODELS
        ),
    ]
