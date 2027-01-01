from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("portals", "0005_public_document_source")]

    # Snapshots that already exist keep their requirement list; new ones start without it.
    operations = [
        migrations.AddField(
            model_name="frameworksnapshot",
            name="show_requirements",
            field=models.BooleanField(default=True),
        ),
        migrations.AlterField(
            model_name="frameworksnapshot",
            name="show_requirements",
            field=models.BooleanField(default=False),
        ),
    ]
