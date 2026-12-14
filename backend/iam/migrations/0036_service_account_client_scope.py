from django.db import migrations


def give_service_accounts_a_scope(apps, schema_editor):
    Client = apps.get_model("allauth_idp_oidc", "Client")
    Client.objects.filter(service_account__isnull=False, scopes="").update(
        scopes="openid"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0035_connected_apps"),
    ]

    operations = [
        migrations.RunPython(give_service_accounts_a_scope, migrations.RunPython.noop),
    ]
