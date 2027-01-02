from django.apps import AppConfig


class TprmConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "tprm"

    def ready(self):
        # Registers the `entity.tier` and `entity.ebios_criteria` apply-on-accept targets.
        from tprm import ebios_criteria_target, tier_target  # noqa: F401
