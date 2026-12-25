from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0215_requirementassignment_last_sent_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="quickform",
            name="enabled",
            field=models.BooleanField(
                default=True,
                help_text="Offer this form when assessing an object or publishing it.",
                verbose_name="Enabled",
            ),
        ),
    ]
