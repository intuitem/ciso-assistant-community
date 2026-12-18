from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0213_terminology_hexcolor_order"),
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
