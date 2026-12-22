"""
Serializers for handling data import and export operations.

This module provides a set of serializers for managing data backup and restoration,
with support for versioning and field validation. It handles the serialization
of Django model instances to a portable format and back.
"""

import re

from django.utils import timezone
from django.conf import settings
from django.db.models.query import QuerySet
from rest_framework import serializers
from hashlib import sha256

from core.models import Actor, Commitment, CommitmentMixin

from .utils import (
    actor_fields,
    actor_ref,
    app_dot_model,
    import_export_serializer_class,
)


class LoadBackupSerializer(serializers.Serializer):
    file = serializers.Field

    class Meta:
        fields = ("file",)


class MetaSerializer(serializers.Serializer):
    """
    Serializer for backup metadata information.

    Handles the metadata section of backups, including version information
    and timestamp data.

    Attributes:
        media_version (str): Version of CISO Assistant at the time the backup was created.
        exported_at (str): ISO 8601 format timestamp indicating when the backup was created.
    """

    media_version = serializers.CharField()
    schema_version = serializers.IntegerField()
    exported_at = serializers.CharField()


class ObjectSerializer(serializers.Serializer):
    """
    Serializer for individual model instances in the backup.

    Handles the serialization of individual model instances, including their
    identifiers and field data. Ensures field names follow the required pattern.

    Attributes:
        model (str): Dotted path string identifying the Django model (e.g., 'app.Model').
        id (str): String representation of the instance's primary key or its backup local identifier.
        fields (dict): Dictionary containing the instance's field values.

    Raises:
        ValidationError: If any field name doesn't match the required pattern of
            lowercase letters and underscores.
    """

    model = serializers.CharField()
    id = serializers.CharField()
    fields = serializers.DictField(
        child=serializers.JSONField(),  # Accept any JSON-serializable value
        allow_empty=True,
    )

    def validate_fields(self, value):
        # Validate that all field names match the pattern ^[a-z_]+$
        pattern = re.compile(r"^[a-z_]+$")

        for field_name in value.keys():
            if not pattern.match(field_name):
                raise serializers.ValidationError(
                    f"Field name '{field_name}' must contain only lowercase letters and underscores"
                )
        return value


class ExportSerializer(serializers.Serializer):
    meta = MetaSerializer()
    objects = ObjectSerializer(many=True)

    @staticmethod
    def dump_data(scope: list[QuerySet]) -> dict:
        """
        Serialize multiple querysets into a complete backup format.

        This method creates a full backup representation including metadata
        and serialized model instances from multiple querysets.

        Args:
            scope (list[QuerySet]): List of querysets to be included in the backup.

        Returns:
            dict: A dictionary containing:
                - meta: Dictionary with version and timestamp information
                - objects: List of serialized model instances

        Example:
            >>> querysets = [User.objects.all(), UserGroup.objects.all()]
            >>> data = ExportSerializer.dump_data(querysets)
            >>> {
            ...     'meta': {
            ...         'media_version': '1.0',
            ...         'exported_at': '2025-01-14T10:00:00Z'
            ...     },
            ...     'objects': [
            ...         {
            ...             'model': 'iam.user',
            ...             'id': '1',
            ...             'fields': {...}
            ...         },
            ...         ...
            ...     ]
            ... }
        """

        meta = {
            "media_version": settings.VERSION,
            "schema_version": settings.SCHEMA_VERSION,
            "exported_at": timezone.now().isoformat(),
        }

        objects = []

        for queryset in scope:
            model = queryset.model
            serializer_class = import_export_serializer_class(model)
            # Added here rather than per serializer so every exported model gets them.
            fields_to_actors = actor_fields(model)
            has_commitments = issubclass(model, CommitmentMixin)
            queryset = queryset.prefetch_related(
                *_actor_prefetches(fields_to_actors, has_commitments)
            )
            for obj in queryset:
                fields = serializer_class(obj).data
                for field in fields_to_actors:
                    if field.many_to_many:
                        fields[field.name] = [
                            actor_ref(target)
                            for target in getattr(obj, field.name).all()
                        ]
                    else:
                        target = getattr(obj, field.name)
                        fields[field.name] = actor_ref(target) if target else None
                if has_commitments:
                    fields["commitments"] = [
                        _commitment_data(entry) for entry in obj.commitment_entries
                    ]
                objects.append(
                    {
                        "model": app_dot_model(model),
                        "id": sha256(str(obj.id).encode()).hexdigest()[:12],
                        "fields": fields,
                    }
                )

        return {"meta": meta, "objects": objects}


def _actor_prefetches(fields_to_actors: list, has_commitments: bool) -> list[str]:
    """What actor_ref reads, so the export runs a query per field, not per row."""
    actor_paths = [f.name for f in fields_to_actors if f.related_model is Actor]
    if has_commitments:
        actor_paths.append("commitments__committed_by")
    user_paths = [f.name for f in fields_to_actors if f.related_model is not Actor]
    return user_paths + [
        f"{path}__{link}" for path in actor_paths for link in ("user", "team", "entity")
    ]


def _isoformat(value):
    return value.isoformat() if value else None


def _commitment_data(entry: Commitment) -> dict:
    return {
        "state": entry.state,
        "committed_eta": _isoformat(entry.committed_eta),
        "committed_by": actor_ref(entry.committed_by) if entry.committed_by else None,
        "committed_at": _isoformat(entry.committed_at),
        "notes": entry.notes,
        "is_current": entry.is_current,
        # The history shows them as opened_at / closed_at, and cycles are ordered
        # by created_at, so both travel even while other objects' dates do not.
        "created_at": _isoformat(entry.created_at),
        "updated_at": _isoformat(entry.updated_at),
    }
