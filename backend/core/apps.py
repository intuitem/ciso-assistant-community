from django.apps import AppConfig
from django.db.models.signals import post_migrate
import os

from .startup import startup


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Core"

    def ready(self):
        # This import runs the @webhook_registry.register decorator
        import core.webhooks
        import core.signals

        core.signals.connect_validation_flow_items()

        # Framework-specific exports register themselves on import
        import core.cyfun  # noqa: F401

        # Quick form targets writing an asset's risk assessment and audit
        import core.quick_form_risk_targets  # noqa: F401

        # avoid post_migrate handler if we are in the main, as it interferes with restore
        if not os.environ.get("RUN_MAIN"):
            # No sender filter: startup() waits for the last app's
            # post_migrate so all permission rows exist before .set().
            post_migrate.connect(startup)
