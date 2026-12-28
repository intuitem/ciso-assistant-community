from django.db import migrations


def trust_existing_saml_configurations(apps, schema_editor):
    """SAML logins now match the NameID as an email only when its format is
    emailAddress, or when the operator trusts the NameID whatever its format.
    Deployments configured before this rule matched any NameID, so keep them
    working: turn the switch on where SAML is already configured. New
    configurations start strict."""
    GlobalSettings = apps.get_model("global_settings", "GlobalSettings")
    for row in GlobalSettings.objects.filter(name="sso"):
        value = row.value or {}
        if value.get("provider") != "saml":
            continue
        settings = value.get("settings") or {}
        advanced = settings.get("advanced") or {}
        if "trust_name_id_as_email" in advanced:
            continue
        advanced["trust_name_id_as_email"] = True
        settings["advanced"] = advanced
        value["settings"] = settings
        row.value = value
        row.save(update_fields=["value"])


class Migration(migrations.Migration):
    dependencies = [
        ("global_settings", "0011_sso_trust_email_without_verified_claim"),
    ]

    operations = [
        migrations.RunPython(
            trust_existing_saml_configurations, migrations.RunPython.noop
        ),
    ]
