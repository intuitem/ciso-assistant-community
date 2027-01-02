from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0221_perimeter_reference_link_and_decision_entry"),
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
