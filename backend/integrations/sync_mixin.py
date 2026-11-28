"""Mixin that makes a Django model syncable with remote ITSM integrations.

A model opts in by inheriting ``IntegrationSyncableMixin``, declaring
``INTEGRATION_MODEL_KEY`` (a key registered in ``integrations.syncable``) and
``INTEGRATION_SYNCABLE_FIELDS`` (the fields whose change triggers a sync), and
calling the helpers from its ``save()``.

This module imports nothing from ``core`` or ``integrations.models`` at import
time (only lazily, inside methods) so it is safe to import from model modules.
"""

from __future__ import annotations


class IntegrationSyncableMixin:
    # Overridden per model.
    INTEGRATION_MODEL_KEY: str = ""
    INTEGRATION_SYNCABLE_FIELDS: set[str] = set()
    # When False, creating an object pushes nothing on save(): the remote
    # object is only created for the integration picked by the user.
    INTEGRATION_SYNC_ON_CREATE: bool = True

    def _get_changed_fields(self, old_instance) -> list[str]:
        """Names of syncable fields that differ from ``old_instance``."""
        changed = []
        for field in self.INTEGRATION_SYNCABLE_FIELDS:
            if getattr(old_instance, field) != getattr(self, field):
                changed.append(field)
        return changed

    def _capture_sync_changed_fields(self) -> list[str]:
        """Changed syncable fields vs the persisted row ([] when new).

        Uses ``_state.adding`` (not ``pk is None``: AbstractBaseModel's UUID pk
        has ``default=uuid.uuid4``, so pk is set before the first save). Skips
        the DB read entirely on creation and loads only the syncable columns on
        update, keeping bulk imports cheap.
        """
        if self._state.adding:
            return []
        old = (
            type(self)
            .objects.filter(pk=self.pk)
            .only(*self.INTEGRATION_SYNCABLE_FIELDS)
            .first()
        )
        return self._get_changed_fields(old) if old else []

    @classmethod
    def auto_sync_config_ids(cls) -> list:
        """Ids of the active ITSM integrations that ``_trigger_sync`` pushes to
        on save: root folder ones with a mapping configured for this model."""
        from iam.models import Folder
        from integrations.models import IntegrationConfiguration
        from integrations.settings_access import is_model_configured

        configurations = IntegrationConfiguration.objects.filter(
            folder=Folder.get_root_folder(),
            provider__provider_type="itsm",
            is_active=True,
        )
        return [
            c.id
            for c in configurations
            if is_model_configured(c.settings, cls.INTEGRATION_MODEL_KEY)
        ]

    def _trigger_sync(self, is_new: bool, changed_fields: list[str]) -> None:
        """Queue an outbound sync for every active ITSM integration that has a
        mapping configured for this model. No-op when nothing relevant changed
        or no configured integration applies.

        When ``INTEGRATION_SYNC_ON_CREATE`` is False, updates only go to the
        integrations this object is already linked to: a push to an unlinked
        one would create a remote object the user never asked for."""
        if not (is_new or changed_fields):
            return
        if is_new and not self.INTEGRATION_SYNC_ON_CREATE:
            return

        from django.contrib.contenttypes.models import ContentType
        from django.db import transaction

        from integrations.tasks import sync_object_to_integrations

        config_ids = self.auto_sync_config_ids()
        if not config_ids:
            return

        content_type = ContentType.objects.get_for_model(self)
        pk = self.pk
        if not self.INTEGRATION_SYNC_ON_CREATE:
            from integrations.models import SyncMapping

            config_ids = list(
                SyncMapping.objects.filter(
                    content_type=content_type,
                    local_object_id=pk,
                    configuration_id__in=config_ids,
                ).values_list("configuration_id", flat=True)
            )
            if not config_ids:
                return

        transaction.on_commit(
            lambda: sync_object_to_integrations.schedule(
                args=(content_type, pk, config_ids, changed_fields),
                delay=1,
            )
        )
