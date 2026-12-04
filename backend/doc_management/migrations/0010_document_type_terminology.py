import django.db.models.deletion
from django.db import migrations, models

# Same conversion as privacy 0020: rename the choice column, add the FK, copy by
# name, drop the old column.

MODELS = ("documentcontainer", "documenttemplate")


def document_type_fk():
    return models.ForeignKey(
        blank=True,
        limit_choices_to={"field_path": "document.type"},
        null=True,
        on_delete=django.db.models.deletion.PROTECT,
        related_name="+",
        to="core.terminology",
        verbose_name="Document type",
    )


def forward(apps, schema_editor):
    from doc_management.terminology_seeds import DEFAULT_DOCUMENT_TYPES

    Terminology = apps.get_model("core", "Terminology")

    for item in DEFAULT_DOCUMENT_TYPES:
        Terminology.objects.update_or_create(
            name=item["name"],
            field_path=item["field_path"],
            defaults={k: v for k, v in item.items() if k != "is_visible"},
            create_defaults=item,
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
                )
            Model.objects.filter(document_type_old=value).update(
                document_type=terms[name]
            )


class Migration(migrations.Migration):
    atomic = False  # PostgreSQL: avoids trigger event conflicts when adding the FK

    dependencies = [
        ("core", "0210_alter_terminology_field_path"),
        ("doc_management", "0009_published_read_permission"),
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
                field=document_type_fk(),
            )
            for model_name in MODELS
        ),
        migrations.RunPython(forward, migrations.RunPython.noop),
        *(
            migrations.RemoveField(model_name=model_name, name="document_type_old")
            for model_name in MODELS
        ),
    ]
