from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0216_quickform_enabled"),
    ]

    operations = [
        migrations.AddField(
            model_name="quickform",
            name="answering_mode",
            field=models.CharField(
                choices=[("classic", "Classic"), ("modern", "Modern")],
                blank=True,
                default="",
                help_text="Classic shows a page at a time, modern one question at a time. Blank follows the general settings.",
                max_length=10,
                verbose_name="Answering mode",
            ),
        ),
    ]
