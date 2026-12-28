from django.apps import AppConfig


class PmbokConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "pmbok"

    def ready(self):
        from pmbok import security_targets  # noqa: F401
