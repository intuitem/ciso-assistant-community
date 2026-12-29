from django.apps import AppConfig


class AutomationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "automation"

    def ready(self):
        # Internal-event trigger producer: mirror auditlog LogEntry
        # rows into workflow event dispatch, same hook as webhooks/signals.py.
        from auditlog.models import LogEntry
        from django.db.models.signals import post_delete, post_save, pre_delete

        from core.models import ValidationFlow

        from .workflows.approvals import flow_closed, token_deleted
        from .workflows.events import forward_log_entry
        from .workflows.models import WorkflowToken

        post_save.connect(
            forward_log_entry,
            sender=LogEntry,
            dispatch_uid="automation_internal_event_producer",
        )
        for signal in (post_save, post_delete):
            signal.connect(
                flow_closed,
                sender=ValidationFlow,
                dispatch_uid="automation_validation_flow_closed",
            )
        pre_delete.connect(
            token_deleted,
            sender=WorkflowToken,
            dispatch_uid="automation_workflow_token_deleted",
        )
