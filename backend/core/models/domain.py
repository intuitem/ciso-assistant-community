import math
import os
import hashlib
import operator
from datetime import date, timedelta
from dateutil.relativedelta import relativedelta
from functools import reduce

from django.apps import apps
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from typing import (
    Self,
    Final,
)


from django.utils.functional import cached_property
from django.core.exceptions import ValidationError
from django.core.validators import (
    MaxValueValidator,
    MinValueValidator,
)
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import UploadedFile
from django.db import models
from django.db.models import Q, Exists, OuterRef, Subquery, Value
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from django.utils.timezone import now

from iam.models import Folder, FolderMixin, User
from custom_fields.host import CustomFieldsMixin


from core.utils import duration_day_unit
from core.utils import format_currency as _fmt_currency
from core.utils import get_global_currency
from global_settings.models import GlobalSettings
from integrations.sync_mixin import IntegrationSyncableMixin

from ..base_models import (
    AutoRefIdMixin,
    AbstractBaseModel,
    ETADueDateMixin,
    NameDescriptionMixin,
)
from ..validators import (
    sanitize_file_name,
    validate_file_name,
    validate_file_size,
    JSONSchemaInstanceValidator,
)
from .. import dora
from collections import deque
from .base import (
    FilteringLabelMixin,
    I18nObjectMixin,
    ReferentialObjectMixin,
    Severity,
    logger,
)
from .referential import ReferenceControl, RequirementNode, Terminology, Threat


########################### Domain objects #########################


class Perimeter(AutoRefIdMixin, NameDescriptionMixin, FolderMixin):
    PRJ_LC_STATUS = [
        ("undefined", _("Undefined")),
        ("in_design", _("Design")),
        ("in_dev", _("Development")),
        ("in_prod", _("Production")),
        ("eol", _("EndOfLife")),
        ("dropped", _("Dropped")),
    ]

    auto_ref_id_prefix = "PER"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )
    lc_status = models.CharField(
        max_length=20,
        default="in_design",
        choices=PRJ_LC_STATUS,
        verbose_name=_("Status"),
    )
    default_assignee = models.ManyToManyField(
        "core.actor",
        related_name="perimeter_default_assignee",
        verbose_name="Default assignee",
        blank=True,
    )
    reference_link = models.URLField(
        null=True,
        blank=True,
        max_length=2048,
        help_text=_("External url describing the perimeter (eg. CMDB entry)"),
        verbose_name=_("Link"),
    )
    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name = _("Perimeter")
        verbose_name_plural = _("Perimeters")

    def overall_compliance(self):
        from .assessments import RequirementAssessment

        compliance_assessments_list = [
            compliance_assessment
            for compliance_assessment in self.compliance_assessment_set.all()
        ]
        count = (
            RequirementAssessment.objects.filter(status="compliant")
            .filter(compliance_assessment__in=compliance_assessments_list)
            .count()
        )
        total = RequirementAssessment.objects.filter(
            compliance_assessment__in=compliance_assessments_list
        ).count()
        if total == 0:
            return 0
        return round(count * 100 / total)

    def __str__(self):
        return self.folder.name + "/" + self.name


class SecurityException(
    AutoRefIdMixin, NameDescriptionMixin, FolderMixin, CustomFieldsMixin
):
    class Status(models.TextChoices):
        DRAFT = "draft", "draft"
        IN_REVIEW = "in_review", "in review"
        APPROVED = "approved", "approved"
        REJECTED = "rejected", "rejected"
        RESOLVED = "resolved", "resolved"
        EXPIRED = "expired", "expired"
        DEPRECATED = "deprecated", "deprecated"

    auto_ref_id_prefix = "EXC"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("Reference ID")
    )
    severity = models.SmallIntegerField(
        verbose_name="Severity", choices=Severity.choices, default=Severity.UNDEFINED
    )
    status = models.CharField(
        verbose_name="Status",
        choices=Status.choices,
        null=False,
        default=Status.DRAFT,
        max_length=20,
    )
    expiration_date = models.DateField(
        help_text="Specify when the security exception will no longer apply",
        null=True,
        verbose_name="Expiration date",
    )
    owners = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name="Owner",
        related_name="security_exceptions",
    )
    approver = models.ForeignKey(
        User,
        max_length=200,
        verbose_name=_("Approver"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    evidences = models.ManyToManyField(
        "Evidence",
        blank=True,
        verbose_name=_("Evidences"),
        related_name="security_exceptions",
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))
    link = models.URLField(
        null=True, blank=True, max_length=2048, verbose_name=_("Link")
    )

    fields_to_check = ["ref_id", "name"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()


class AssetCapability(ReferentialObjectMixin, I18nObjectMixin):
    DEFAULT_ASSET_CAPABILITIES = [
        "confidentiality",
        "integrity",
        "availability",
        "proof",
        "authenticity",
        "privacy",
        "safety",
        "rto",
        "rpo",
        "mtd",
    ]

    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name

    @classmethod
    def create_default_values(cls):
        for value in cls.DEFAULT_ASSET_CAPABILITIES:
            AssetCapability.objects.update_or_create(
                name=value,
            )

    class Meta:
        ordering = ["name"]
        verbose_name = "Asset Capability"
        verbose_name_plural = "Asset Capabilities"


class Asset(
    AutoRefIdMixin,
    IntegrationSyncableMixin,
    NameDescriptionMixin,
    FolderMixin,
    FilteringLabelMixin,
    CustomFieldsMixin,
):
    INTEGRATION_MODEL_KEY = "asset"
    INTEGRATION_SYNCABLE_FIELDS: Final[set[str]] = {
        "name",
        "description",
        "ref_id",
        "type",
        "reference_link",
        "observation",
    }

    class Type(models.TextChoices):
        """
        The type of the asset.

        An asset can either be a primary or a support asset.
        A support asset can be linked to another "parent" asset of type primary or support.
        Cycles are not allowed
        """

        PRIMARY = "PR", _("Primary")
        SUPPORT = "SP", _("Support")

    DEFAULT_SECURITY_OBJECTIVES = (
        "confidentiality",
        "integrity",
        "availability",
        "proof",
        "authenticity",
        "privacy",
        "safety",
    )

    SECURITY_OBJECTIVES_JSONSCHEMA = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://ciso-assistant.com/schemas/assets/security_objectives.schema.json",
        "title": "Security objectives",
        "description": "The security objectives of the asset",
        "type": "object",
        "properties": {
            "objectives": {
                "type": "object",
                "patternProperties": {
                    "^[a-z_]+$": {
                        "type": "object",
                        "properties": {
                            "value": {
                                "type": "integer",
                                "minimum": 0,
                                "maximum": 4,
                            },
                            "is_enabled": {
                                "type": "boolean",
                            },
                        },
                    },
                },
            }
        },
    }

    DEFAULT_DISASTER_RECOVERY_OBJECTIVES = ("rto", "rpo", "mtd")

    DISASTER_RECOVERY_OBJECTIVES_JSONSCHEMA = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://ciso-assistant.com/schemas/assets/security_objectives.schema.json",
        "title": "Security objectives",
        "description": "The security objectives of the asset",
        "type": "object",
        "properties": {
            "objectives": {
                "type": "object",
                "patternProperties": {
                    "^[a-z_]+$": {
                        "type": "object",
                        "properties": {
                            "value": {
                                "type": "integer",
                                "minimum": 0,
                            },
                        },
                    },
                },
            }
        },
    }

    SECURITY_OBJECTIVES_SCALES = {
        "1-3": [1, 2, 3, 3, 3],
        "1-4": [1, 2, 3, 4, 4],
        "1-5": [1, 2, 3, 4, 5],
        "0-3": [0, 1, 2, 3, 3],
        "0-4": [0, 1, 2, 3, 4],
        "FIPS-199": ["low", "moderate", "moderate", "high", "high"],
    }

    business_value = models.CharField(
        max_length=200, blank=True, verbose_name=_("business value")
    )
    type = models.CharField(
        max_length=2, choices=Type.choices, default=Type.SUPPORT, verbose_name=_("type")
    )
    parent_assets = models.ManyToManyField(
        "self",
        blank=True,
        verbose_name=_("parent assets"),
        symmetrical=False,
        related_name="child_assets",
    )
    reference_link = models.URLField(
        null=True,
        blank=True,
        max_length=2048,
        help_text=_("External url for action follow-up (eg. Jira ticket)"),
        verbose_name=_("Link"),
    )
    security_objectives = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Security objectives"),
        help_text=_("The security objectives of the asset"),
        validators=[JSONSchemaInstanceValidator(SECURITY_OBJECTIVES_JSONSCHEMA)],
    )
    disaster_recovery_objectives = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Disaster recovery objectives"),
        help_text=_("The disaster recovery objectives of the asset"),
        validators=[
            JSONSchemaInstanceValidator(DISASTER_RECOVERY_OBJECTIVES_JSONSCHEMA)
        ],
    )

    security_capabilities = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Security capabilities"),
        help_text=_("Actual security capabilities"),
        validators=[JSONSchemaInstanceValidator(SECURITY_OBJECTIVES_JSONSCHEMA)],
    )

    recovery_capabilities = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Recovery objectives"),
        help_text=_("Actual recovery objectives"),
        validators=[
            JSONSchemaInstanceValidator(DISASTER_RECOVERY_OBJECTIVES_JSONSCHEMA)
        ],
    )
    overridden_children_capabilities = models.ManyToManyField(
        AssetCapability, blank=True, verbose_name=_("Overridden children capabilities")
    )
    auto_ref_id_prefix = "AST"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    owner = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Owner"),
        related_name="assets",
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="assets",
    )
    asset_class = models.ForeignKey(
        "AssetClass",
        related_name="assets",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )
    lifecycle_stage = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assets_lifecycle_stage",
        limit_choices_to={"field_path": Terminology.FieldPath.ASSET_LIFECYCLE_STAGE},
        verbose_name=_("Lifecycle stage"),
    )
    # Written only by core.asset_tiers.set_asset_tier, which keeps the history.
    security_tier = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assets_security_tier",
        limit_choices_to={"field_path": Terminology.FieldPath.ASSET_SECURITY_TIER},
        verbose_name=_("Security tier"),
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))

    is_business_function = models.BooleanField("is_business_function", default=False)
    is_internet_facing = models.BooleanField(_("Internet-facing"), default=False)
    is_crown_jewel = models.BooleanField(_("Crown jewel"), default=False)
    dora_licenced_activity = models.CharField(
        max_length=50,
        choices=dora.DORA_LICENSED_ACTIVITY_CHOICES,
        blank=True,
        null=True,
        verbose_name=_("DORA Licensed Activity"),
    )
    dora_criticality_assessment = models.CharField(
        max_length=50,
        choices=dora.DORA_YES_NO_ASSESSMENT_CHOICES,
        blank=True,
        null=True,
        verbose_name=_("DORA Criticality Assessment"),
    )
    dora_criticality_justification = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("DORA Criticality Justification"),
    )
    dora_discontinuing_impact = models.CharField(
        max_length=50,
        choices=dora.DORA_DISCONTINUING_IMPACT_CHOICES,
        blank=True,
        null=True,
        verbose_name=_("DORA Discontinuing Impact"),
    )

    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name_plural = _("Assets")
        verbose_name = _("Asset")

    def __str__(self) -> str:
        return str(self.name)

    @property
    def is_primary(self) -> bool:
        """
        Returns True if the asset is a primary asset.
        """
        return self.type == Asset.Type.PRIMARY

    @property
    def is_support(self) -> bool:
        """
        Returns True if the asset is a support asset.
        """
        return self.type == Asset.Type.SUPPORT

    def ancestors_plus_self(self) -> set[Self]:
        """
        Returns a set containing the asset itself and all its ancestors using a
        constant number of queries (2).
        """
        all_links = self.__class__.parent_assets.through.objects.values_list(
            "from_asset_id", "to_asset_id"
        )
        child_to_parents_map = {}
        for child_id, parent_id in all_links:
            if child_id not in child_to_parents_map:
                child_to_parents_map[child_id] = set()
            child_to_parents_map[child_id].add(parent_id)
        ancestor_ids = {self.pk}
        queue = deque([self.pk])  # NOTE: using deque rather than list for O(1) pops
        while queue:
            current_id = queue.popleft()
            parent_ids = child_to_parents_map.get(current_id, set())
            for parent_id in parent_ids:
                if parent_id not in ancestor_ids:
                    ancestor_ids.add(parent_id)
                    queue.append(parent_id)
        return set(self.__class__.objects.filter(pk__in=ancestor_ids))

    def get_children(self):
        return self.child_assets.all()

    def get_descendants(self) -> set[Self]:
        """
        Returns a set of all descendant assets using a constant number of
        queries (2).
        """
        all_links = self.__class__.parent_assets.through.objects.values_list(
            "from_asset_id", "to_asset_id"
        )
        parent_to_children_map = {}
        for child_id, parent_id in all_links:
            if parent_id not in parent_to_children_map:
                parent_to_children_map[parent_id] = set()
            parent_to_children_map[parent_id].add(child_id)
        descendant_ids = set()
        visited_ids = {
            self.pk
        }  # NOTE: keeping track of visited ids as a guardrail in the unlikely event of cycles in the assets graph
        queue = deque([self.pk])  # NOTE: using deque rather than list for O(1) pops
        while queue:
            current_id = queue.popleft()
            child_ids = parent_to_children_map.get(current_id, set())
            for child_id in child_ids:
                if child_id not in visited_ids:
                    visited_ids.add(child_id)
                    descendant_ids.add(child_id)
                    queue.append(child_id)
        return set(self.__class__.objects.filter(pk__in=descendant_ids))

    @property
    def children_assets(self):
        descendants = self.get_descendants()
        descendant_ids = [d.id for d in descendants]
        return Asset.objects.filter(id__in=descendant_ids).exclude(id=self.id)

    @classmethod
    def _prefetch_graph_data(cls, initial_assets: list) -> dict:
        """
        Finds all ancestors and descendants of the initial assets using a constant
        number of database queries (2), ideal for deep or complex hierarchies.

        This method pre-fetches all parent-child links into memory to build a
        complete graph, then traverses it without any further database calls to
        identify the relevant subgraph.
        """
        if not initial_assets:
            return {"child_to_parents": {}, "parent_to_children": {}}

        # First query: fetch all parent-child relationships in the entire table
        all_links = list(
            cls.parent_assets.through.objects.values_list(
                "from_asset_id", "to_asset_id"
            )
        )

        # Build in-memory maps of the entire graph
        child_to_parents_map = {}
        parent_to_children_map = {}
        for child_id, parent_id in all_links:
            child_to_parents_map.setdefault(child_id, set()).add(parent_id)
            parent_to_children_map.setdefault(parent_id, set()).add(child_id)

        # find all relevant IDs (ancestors and descendants).
        initial_ids = {asset.id for asset in initial_assets}
        all_relevant_ids = set(initial_ids)

        # find all ancestors
        queue = deque(initial_ids)
        visited_ancestors = set(initial_ids)
        while queue:
            current_id = queue.popleft()
            parent_ids = child_to_parents_map.get(current_id, set())
            for parent_id in parent_ids:
                if parent_id not in visited_ancestors:
                    visited_ancestors.add(parent_id)
                    all_relevant_ids.add(parent_id)
                    queue.append(parent_id)

        # find all descendants
        queue = deque(initial_ids)
        visited_descendants = set(initial_ids)
        while queue:
            current_id = queue.popleft()
            child_ids = parent_to_children_map.get(current_id, set())
            for child_id in child_ids:
                if child_id not in visited_descendants:
                    visited_descendants.add(child_id)
                    all_relevant_ids.add(child_id)
                    queue.append(child_id)

        # Second query: fetch all the actual assets
        asset_map = {a.id: a for a in cls.objects.filter(id__in=all_relevant_ids)}

        # Keep only the links inside the relevant subgraph, from the links already in
        # memory: re-querying with two IN lists took 11 s on SQLite at 10k assets.
        relevant_links = [
            (child_id, parent_id)
            for child_id, parent_id in all_links
            if child_id in all_relevant_ids and parent_id in all_relevant_ids
        ]

        # Build the final object maps for in-memory traversal by the caller
        obj_child_to_parents = {}
        obj_parent_to_children = {}
        for child_id, parent_id in relevant_links:
            child_obj = asset_map.get(child_id)
            parent_obj = asset_map.get(parent_id)
            if child_obj and parent_obj:
                obj_child_to_parents.setdefault(child_obj, set()).add(parent_obj)
                obj_parent_to_children.setdefault(parent_obj, set()).add(child_obj)

        return {
            "child_to_parents": obj_child_to_parents,
            "parent_to_children": obj_parent_to_children,
        }

    @classmethod
    def _get_all_descendants(cls, start_asset, parent_to_children: dict) -> set:
        """Performs an in-memory BFS to find all descendants."""
        descendants = set()
        queue = deque([start_asset])
        visited = {start_asset}
        while queue:
            current = queue.popleft()
            for child in parent_to_children.get(current, set()):
                if child not in visited:
                    visited.add(child)
                    descendants.add(child)
                    queue.append(child)
        return descendants

    @classmethod
    def _get_all_ancestors(cls, start_asset, child_to_parents: dict) -> set:
        """Performs an in-memory BFS to find all ancestors."""
        ancestors = set()
        queue = deque([start_asset])
        visited = {start_asset}
        while queue:
            current = queue.popleft()
            for parent in child_to_parents.get(current, set()):
                if parent not in visited:
                    visited.add(parent)
                    ancestors.add(parent)
                    queue.append(parent)
        return ancestors

    @classmethod
    def _aggregate_security_objectives(cls, primary_ancestors: set) -> dict:
        """Aggregates security objectives from primary ancestors (highest value wins)."""
        agg_obj = {}
        for asset in primary_ancestors:
            objectives = asset.security_objectives.get("objectives", {})
            for key, content in objectives.items():
                if not content.get("is_enabled", False):
                    continue

                value = content.get("value", 0)
                if key not in agg_obj or value > agg_obj[key].get("value", 0):
                    agg_obj[key] = content.copy()
        return agg_obj

    @classmethod
    def _aggregate_dro_objectives(cls, primary_ancestors: set) -> dict:
        """Aggregates DRO objectives from primary ancestors (lowest non-zero value wins)."""
        agg_obj = {}
        for asset in primary_ancestors:
            objectives = asset.disaster_recovery_objectives.get("objectives", {})
            for key, content in objectives.items():
                value = content.get("value")
                # Skip None or 0 values (treat as "not set")
                if not value:
                    continue

                current_value = agg_obj.get(key, {}).get("value")
                if current_value is None or value < current_value:
                    agg_obj[key] = content.copy()
        return agg_obj

    @classmethod
    def _aggregate_security_capabilities(
        cls, supporting_descendants: set, parent_asset=None, parent_to_children=None
    ) -> dict:
        """
        Aggregates security capabilities from supporting descendants (lowest value wins - worst case).
        Supporting assets can override capabilities - when overridden, the overriding asset's value is used directly,
        and its descendants are excluded for that capability only (not globally).

        If `parent_to_children` is provided, it is reused instead of re-running
        `_prefetch_graph_data` — this avoids an extra full-graph prefetch per invocation
        when the caller already built the graph for a batch of assets.
        """
        # Build descendant map with constant DB queries using prefetched graph data
        descendants_map = {}
        if parent_to_children is None and parent_asset is not None:
            parent_to_children = cls._prefetch_graph_data([parent_asset])[
                "parent_to_children"
            ]
        if parent_to_children is not None:
            for asset in supporting_descendants:
                descendants_map[asset.id] = cls._get_all_descendants(
                    asset, parent_to_children
                )
        else:
            # Fallback for when neither parent_asset nor parent_to_children is provided
            for asset in supporting_descendants:
                descendants_map[asset.id] = asset.get_descendants()

        # Track which capabilities are overridden by which assets.
        # Uses `.all()` (not `.values_list`) so the prefetch cache is honored.
        overrides = {}  # {cap_name: [list of assets that override it]}
        for asset in supporting_descendants:
            for cap in asset.overridden_children_capabilities.all():
                overrides.setdefault(cap.name, []).append(asset)

        agg_cap = {}
        for asset in supporting_descendants:
            capabilities = asset.security_capabilities.get("objectives", {})
            for key, content in capabilities.items():
                if not content.get("is_enabled", False):
                    continue

                value = content.get("value")
                if value is None:
                    continue

                # Check if this asset should be skipped due to an ancestor's override
                skip = False
                if key in overrides:
                    for overriding_asset in overrides[key]:
                        # Skip if this asset is a descendant of an overriding asset
                        if asset != overriding_asset and asset in descendants_map.get(
                            overriding_asset.id, set()
                        ):
                            skip = True
                            break

                if skip:
                    continue

                if key not in agg_cap or value < agg_cap.get(key, {}).get(
                    "value", float("inf")
                ):
                    agg_cap[key] = content.copy()

        return agg_cap

    @classmethod
    def _aggregate_recovery_capabilities(
        cls, supporting_descendants: set, parent_asset=None, parent_to_children=None
    ) -> dict:
        """
        Aggregates recovery capabilities from supporting descendants (highest value wins - worst case).
        Supporting assets can override capabilities - when overridden, the overriding asset's value is used directly,
        and its descendants are excluded for that capability only (not globally).

        If `parent_to_children` is provided, it is reused instead of re-running
        `_prefetch_graph_data`.
        """
        # Build descendant map with constant DB queries using prefetched graph data
        descendants_map = {}
        if parent_to_children is None and parent_asset is not None:
            parent_to_children = cls._prefetch_graph_data([parent_asset])[
                "parent_to_children"
            ]
        if parent_to_children is not None:
            for asset in supporting_descendants:
                descendants_map[asset.id] = cls._get_all_descendants(
                    asset, parent_to_children
                )
        else:
            # Fallback for when neither parent_asset nor parent_to_children is provided
            for asset in supporting_descendants:
                descendants_map[asset.id] = asset.get_descendants()

        # Track which capabilities are overridden by which assets.
        # Uses `.all()` (not `.values_list`) so the prefetch cache is honored.
        overrides = {}  # {cap_name: [list of assets that override it]}
        for asset in supporting_descendants:
            for cap in asset.overridden_children_capabilities.all():
                overrides.setdefault(cap.name, []).append(asset)

        agg_cap = {}
        for asset in supporting_descendants:
            capabilities = asset.recovery_capabilities.get("objectives", {})
            for key, content in capabilities.items():
                value = content.get("value")
                if value is None:
                    continue

                # Check if this asset should be skipped due to an ancestor's override
                skip = False
                if key in overrides:
                    for overriding_asset in overrides[key]:
                        # Skip if this asset is a descendant of an overriding asset
                        if asset != overriding_asset and asset in descendants_map.get(
                            overriding_asset.id, set()
                        ):
                            skip = True
                            break

                if skip:
                    continue

                current_value = agg_cap.get(key, {}).get("value")
                if current_value is None or value > current_value:
                    agg_cap[key] = content.copy()

        return agg_cap

    @classmethod
    def _get_security_objective_scale(cls) -> str:
        """Fetches the global setting for the security objective scale."""
        settings = GlobalSettings.objects.filter(name="general").first()
        if settings:
            return settings.value.get("security_objective_scale", "1-4")
        return "1-4"

    def get_security_objectives(self) -> dict[str, dict[str, dict[str, int | bool]]]:
        """
        Gets the security objectives of a given asset.
        If the asset is a primary asset, the security objectives are directly stored in the asset.
        If the asset is a supporting asset, the security objectives are the union of the security objectives of all the primary assets it supports.
        If multiple ancestors share the same security objective, its value in the result is its highest value among the ancestors.
        """
        if self.security_objectives.get("objectives"):
            self.security_objectives["objectives"] = {
                key: self.security_objectives["objectives"][key]
                for key in Asset.DEFAULT_SECURITY_OBJECTIVES
                if key in self.security_objectives["objectives"]
            }

        if self.is_primary:
            return self.security_objectives

        ancestors = self.ancestors_plus_self()
        primary_assets = {asset for asset in ancestors if asset.is_primary}
        if not primary_assets:
            return {}

        security_objectives = {}
        for asset in primary_assets:
            for key, content in asset.security_objectives.get("objectives", {}).items():
                if not content.get("is_enabled", False):
                    continue
                if key not in security_objectives:
                    security_objectives[key] = content
                else:
                    security_objectives[key]["value"] = max(
                        security_objectives[key].get("value", 0),
                        content.get("value", 0),
                    )
        return {"objectives": security_objectives}

    def get_disaster_recovery_objectives(self) -> dict[str, dict[str, dict[str, int]]]:
        """
        Gets the disaster recovery objectives of a given asset.
        If the asset is a primary asset, the disaster recovery objectives are directly stored in the asset.
        If the asset is a supporting asset, the disaster recovery objectives are the union of the disaster recovery objectives of all the primary assets it supports.
        If multiple ancestors share the same disaster recovery objective, its value in the result is its lowest value among the ancestors.
        """
        if self.is_primary:
            return self.disaster_recovery_objectives

        ancestors = self.ancestors_plus_self()
        primary_assets = {asset for asset in ancestors if asset.is_primary}
        if not primary_assets:
            return {}

        disaster_recovery_objectives = {}
        for asset in primary_assets:
            for key, content in asset.disaster_recovery_objectives.get(
                "objectives", {}
            ).items():
                value = content.get("value")
                # Skip None or 0 values (treat as "not set")
                if not value:
                    continue
                if key not in disaster_recovery_objectives:
                    disaster_recovery_objectives[key] = content.copy()
                else:
                    current_value = disaster_recovery_objectives[key].get("value")
                    if current_value is None or value < current_value:
                        disaster_recovery_objectives[key]["value"] = value

        return {"objectives": disaster_recovery_objectives}

    def get_security_capabilities(self) -> dict[str, dict[str, dict[str, int | bool]]]:
        """
        Gets the security capabilities of a given asset.
        If the asset is a supporting asset, the security capabilities are directly stored in the asset.
        If the asset is a primary asset, the security capabilities are the union of the security capabilities of all the supporting assets it depends on.
        If multiple descendants share the same security capability, its value in the result is its lowest value among the descendants (worst case scenario).
        Supporting assets can override capabilities propagation using overridden_children_capabilities - in this case, the overriding asset's value is used directly.
        """
        if self.security_capabilities.get("objectives"):
            self.security_capabilities["objectives"] = {
                key: self.security_capabilities["objectives"][key]
                for key in Asset.DEFAULT_SECURITY_OBJECTIVES
                if key in self.security_capabilities["objectives"]
            }

        if not self.is_primary:
            return self.security_capabilities

        # For primary assets, delegate to class method for aggregation
        # Use prefetch pattern to avoid N+1 queries even in detail views
        graph = self._prefetch_graph_data([self])
        descendants = self._get_all_descendants(self, graph["parent_to_children"])
        supporting_assets = {asset for asset in descendants if not asset.is_primary}
        if not supporting_assets:
            return {}

        aggregated = self._aggregate_security_capabilities(supporting_assets, self)
        return {"objectives": aggregated}

    def get_recovery_capabilities(self) -> dict[str, dict[str, dict[str, int]]]:
        """
        Gets the recovery capabilities of a given asset.
        If the asset is a supporting asset, the recovery capabilities are directly stored in the asset.
        If the asset is a primary asset, the recovery capabilities are the union of the recovery capabilities of all the supporting assets it depends on.
        If multiple descendants share the same recovery capability, its value in the result is its highest value among the descendants (worst case scenario).
        Supporting assets can override capabilities propagation using overridden_children_capabilities - in this case, the overriding asset's value is used directly.
        """
        if not self.is_primary:
            return self.recovery_capabilities

        # For primary assets, delegate to class method for aggregation
        # Use prefetch pattern to avoid N+1 queries even in detail views
        graph = self._prefetch_graph_data([self])
        descendants = self._get_all_descendants(self, graph["parent_to_children"])
        supporting_assets = {asset for asset in descendants if not asset.is_primary}
        if not supporting_assets:
            return {}

        aggregated = self._aggregate_recovery_capabilities(supporting_assets, self)
        return {"objectives": aggregated}

    def get_security_objectives_display(self) -> list[dict[str, int]]:
        """
        Gets the security objectives values of a given asset.
        """
        security_objectives = self.get_security_objectives()
        if len(security_objectives) == 0:
            return []
        general_settings = GlobalSettings.objects.filter(name="general").first()
        scale = (
            general_settings.value.get("security_objective_scale", "1-4")
            if general_settings
            else "1-4"
        )
        return [
            {key: self.SECURITY_OBJECTIVES_SCALES[scale][content.get("value", 0)]}
            for key, content in sorted(
                security_objectives.get("objectives", {}).items(),
                key=lambda x: self.DEFAULT_SECURITY_OBJECTIVES.index(x[0]),
            )
            if content.get("is_enabled", False)
            and content.get("value", -1) in range(0, 5)
        ]

    def get_disaster_recovery_objectives_display(self) -> list[dict[str, str]]:
        def format_seconds(seconds: int) -> str:
            days, remainder = divmod(seconds, 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes, secs = divmod(remainder, 60)

            parts = []
            if days > 0:
                parts.append(f"{days}{duration_day_unit()}")
            if hours > 0:
                parts.append(f"{hours}h")
            if minutes > 0:
                parts.append(f"{minutes:02d}m" if parts else f"{minutes}m")
            if secs > 0 or (
                not parts
            ):  # Always show seconds if no other parts, or if > 0
                parts.append(f"{secs:02d}s" if parts else f"{secs}s")

            return "".join(parts)

        """
        Gets the disaster recovery objectives of a given asset as strings.
        """
        disaster_recovery_objectives = self.get_disaster_recovery_objectives()
        return [
            {"str": f"{key}: {format_seconds(content.get('value', 0))}"}
            for key, content in sorted(
                disaster_recovery_objectives.get("objectives", {}).items(),
                key=lambda x: self.DEFAULT_DISASTER_RECOVERY_OBJECTIVES.index(x[0]),
            )
            if content.get("value", 0)
        ]

    def get_security_capabilities_display(self) -> list[dict[str, int]]:
        """
        Gets the security capabilities values of a given asset.
        """
        security_capabilities = self.get_security_capabilities()
        if len(security_capabilities) == 0:
            return []
        general_settings = GlobalSettings.objects.filter(name="general").first()
        scale = (
            general_settings.value.get("security_objective_scale", "1-4")
            if general_settings
            else "1-4"
        )
        return [
            {key: self.SECURITY_OBJECTIVES_SCALES[scale][content.get("value", 0)]}
            for key, content in sorted(
                security_capabilities.get("objectives", {}).items(),
                key=lambda x: self.DEFAULT_SECURITY_OBJECTIVES.index(x[0]),
            )
            if content.get("is_enabled", False)
            and content.get("value", -1) in range(0, 5)
        ]

    def get_recovery_capabilities_display(self) -> list[dict[str, str]]:
        def format_seconds(seconds: int) -> str:
            days, remainder = divmod(seconds, 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes, secs = divmod(remainder, 60)

            parts = []
            if days > 0:
                parts.append(f"{days}{duration_day_unit()}")
            if hours > 0:
                parts.append(f"{hours}h")
            if minutes > 0:
                parts.append(f"{minutes:02d}m" if parts else f"{minutes}m")
            if secs > 0 or (
                not parts
            ):  # Always show seconds if no other parts, or if > 0
                parts.append(f"{secs:02d}s" if parts else f"{secs}s")

            return "".join(parts)

        """
        Gets the recovery capabilities of a given asset as strings.
        """
        recovery_capabilities = self.get_recovery_capabilities()
        return [
            {"str": f"{key}: {format_seconds(content.get('value', 0))}"}
            for key, content in sorted(
                recovery_capabilities.get("objectives", {}).items(),
                key=lambda x: self.DEFAULT_DISASTER_RECOVERY_OBJECTIVES.index(x[0]),
            )
            if content.get("value", 0)
        ]

    def save(self, *args, **kwargs) -> None:
        # Capture changed syncable fields before writing, for outbound sync.
        changed_fields = self._capture_sync_changed_fields()
        # _state.adding, not `pk is None`: the UUID pk is defaulted at
        # instantiation, so pk is never None even for unsaved rows.
        is_new = self._state.adding
        # ``skip_sync`` lets the inbound pull path write without re-triggering a
        # push (set by the orchestrator's _update_local_object).
        skip_sync = kwargs.pop("skip_sync", False)
        self.full_clean()
        super().save(*args, **kwargs)
        if not skip_sync:
            self._trigger_sync(is_new=is_new, changed_fields=changed_fields)

    def get_security_objectives_comparison(
        self, security_objectives=None, security_capabilities=None
    ) -> list[dict]:
        """
        Compare security objectives (expectation) vs capabilities (reality) using RAW values.
        Returns a list of dicts with: objective, expectation, reality, verdict.
        Verdict is True if objective is met, False if not met, None if cannot be determined.

        Callers may pass security_objectives/capabilities (as {"objectives": {...}})
        to skip the per-asset graph traversal.
        """
        # Read raw JSON structures (no display/scales)
        so = (
            security_objectives
            if security_objectives is not None
            else self.get_security_objectives()
        )
        sc = (
            security_capabilities
            if security_capabilities is not None
            else self.get_security_capabilities()
        )

        so_obj = (so or {}).get("objectives", {}) or {}
        sc_obj = (sc or {}).get("objectives", {}) or {}

        # Build ordered list of objective keys: defaults first (if present), then any extras
        default_order = list(getattr(self, "DEFAULT_SECURITY_OBJECTIVES", []))
        extra_keys = sorted(k for k in so_obj.keys() if k not in default_order)
        ordered_keys = default_order + extra_keys

        result = []
        for key in ordered_keys:
            objective = so_obj.get(key) or {}
            capacity = sc_obj.get(key) or {}
            # Only compare enabled and valid (0..4) expectations

            has_objective = objective.get("is_enabled", False)
            exp_value = None
            if has_objective:
                exp_value = objective.get("value", None)

            has_capacity = capacity.get("is_enabled", False)
            real_value = None
            if has_capacity:
                real_value = capacity.get("value", None)

            verdict = None
            if isinstance(real_value, int) and isinstance(exp_value, int):
                verdict = real_value >= exp_value

            result.append(
                {
                    "objective": key,
                    "expectation": exp_value,
                    "reality": real_value,
                    "verdict": verdict,
                }
            )

        return result

    def get_recovery_objectives_comparison(
        self,
        disaster_recovery_objectives=None,
        recovery_capabilities=None,
        display_objectives_list=None,
        display_capabilities_list=None,
    ) -> list[dict]:
        """
        Compare recovery objectives (expectation) vs capabilities (reality).
        Returns list with objective, expectation, reality, and verdict.
        Compares raw seconds numerically, outputs formatted display strings.
        Verdict is True if objective is met, False if not met, None if cannot be determined.

        Callers may pass the raw ({"objectives": {...}}) and display ([{"str": ...}])
        inputs to skip the per-asset graph traversal.
        """

        dr_src = (
            disaster_recovery_objectives
            if disaster_recovery_objectives is not None
            else self.get_disaster_recovery_objectives()
        )
        rc_src = (
            recovery_capabilities
            if recovery_capabilities is not None
            else self.get_recovery_capabilities()
        )

        def _normalize_seconds(source: dict) -> dict[str, int]:
            if not isinstance(source, dict):
                return {}
            inner = source.get("objectives")
            data = inner if isinstance(inner, dict) else source
            out: dict[str, int] = {}
            for k, v in data.items():
                if isinstance(v, dict):
                    val = v.get("value")
                    if isinstance(val, (int, float)) and val >= 0:
                        out[k] = int(val)
            return out

        objectives = _normalize_seconds(dr_src)
        capabilities = _normalize_seconds(rc_src)

        default_order = list(getattr(self, "DEFAULT_DISASTER_RECOVERY_OBJECTIVES", []))
        extras = sorted(k for k in objectives.keys() if k not in default_order)
        ordered_keys = default_order + extras

        result: list[dict] = []
        for key in ordered_keys:
            exp_value = objectives.get(key)
            real_value = capabilities.get(key)

            verdict = None
            if (
                isinstance(exp_value, int)
                and isinstance(real_value, int)
                and exp_value > 0
                and real_value > 0
            ):
                verdict = real_value <= exp_value

            result.append(
                {
                    "objective": key,
                    "verdict": verdict,
                }
            )

        # inject display strings for rendering
        def _parse_display(data):
            parsed = {}
            for item in data:
                s = item.get("str", "")
                if ":" in s:
                    k, v = s.split(":", 1)
                    parsed[k.strip().lower()] = v.strip()
            return parsed

        display_objectives = _parse_display(
            display_objectives_list
            if display_objectives_list is not None
            else self.get_disaster_recovery_objectives_display()
        )
        display_capabilities = _parse_display(
            display_capabilities_list
            if display_capabilities_list is not None
            else self.get_recovery_capabilities_display()
        )

        for item in result:
            key = item["objective"].lower()
            item["expectation"] = display_objectives.get(key)
            item["reality"] = display_capabilities.get(key)

        return result


class AssetTierChange(AbstractBaseModel):
    """One change of an asset's security tier. Append-only."""

    class Source(models.TextChoices):
        ASSESSMENT = "assessment", "assessment"
        OVERRIDE = "override", "override"
        MANUAL = "manual", "manual"

    IAM_SCOPE_FIELD = "asset"

    asset = models.ForeignKey(
        Asset,
        on_delete=models.CASCADE,
        related_name="tier_changes",
        verbose_name=_("Asset"),
    )
    tier = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        related_name="+",
        limit_choices_to={"field_path": Terminology.FieldPath.ASSET_SECURITY_TIER},
        verbose_name=_("Security tier"),
    )
    previous_tier = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Previous tier"),
    )
    source = models.CharField(
        max_length=20, choices=Source.choices, verbose_name=_("Source")
    )
    value = models.FloatField(null=True, blank=True, verbose_name=_("Value"))
    response = models.ForeignKey(
        "core.QuickFormResponse",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Assessment"),
    )
    changed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="asset_tier_changes",
        verbose_name=_("Changed by"),
    )
    note = models.TextField(blank=True, default="", verbose_name=_("Note"))

    class Meta:
        verbose_name = _("Asset tier change")
        verbose_name_plural = _("Asset tier changes")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.asset}: {self.previous_tier} → {self.tier}"


class AssetClass(NameDescriptionMixin, FolderMixin):
    parent = models.ForeignKey(
        "AssetClass", on_delete=models.CASCADE, blank=True, null=True
    )
    builtin = models.BooleanField(default=False, verbose_name=_("Built-in"))
    is_visible = models.BooleanField(default=True, verbose_name=_("Is Visible"))
    translations = models.JSONField(
        default=dict, blank=True, null=True, verbose_name=_("Translations")
    )

    @property
    def get_name_translated(self) -> str:
        # Built-in names are i18n keys resolved by the frontend, so they carry
        # no translations and fall through to `name`.
        translations = self.translations if self.translations else {}
        locale_translations = translations.get(get_language(), {})
        return locale_translations.get("name") or self.name

    @property
    def get_description_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale_translations = translations.get(get_language(), {})
        return locale_translations.get("description") or self.description

    @cached_property
    def full_path(self):
        if self.parent is None:
            return self.name
        else:
            return f"{self.parent.full_path}/{self.name}"

    def ancestors_plus_self(self) -> set[Self]:
        """Returns a set containing the class itself and all its ancestors."""
        chain = {self}
        node = self.parent
        while node is not None and node not in chain:
            chain.add(node)
            node = node.parent
        return chain

    @classmethod
    def path_index(cls) -> dict[str, "AssetClass"]:
        """Lowercased canonical full paths -> instance, in a single query."""
        nodes = {node.id: node for node in cls.objects.all()}

        def canonical_path(node):
            parts = [node.name]
            seen = {node.id}
            current = node.parent_id
            while current is not None and current not in seen:
                seen.add(current)
                parent = nodes.get(current)
                if parent is None:
                    break
                parts.append(parent.name)
                current = parent.parent_id
            return "/".join(reversed(parts))

        return {canonical_path(node).lower(): node for node in nodes.values()}

    @staticmethod
    def _prune_hidden(nodes):
        """Drop hidden nodes, keeping those that still lead to a visible one."""
        kept = []
        for node in nodes:
            children = AssetClass._prune_hidden(node["children"])
            if node["is_visible"] or children:
                kept.append({**node, "children": children})
        return kept

    @classmethod
    def build_tree(cls, visible_only: bool = False):
        all_nodes = list(cls.objects.all())
        nodes_by_id = {
            node.id: {
                "id": str(node.id),
                "name": node.name,
                "translated_name": node.get_name_translated,
                "builtin": node.builtin,
                "is_visible": node.is_visible,
                "children": [],
            }
            for node in all_nodes
        }

        tree = []

        for node in all_nodes:
            node_dict = nodes_by_id[node.id]

            if node.parent_id is None:
                tree.append(node_dict)
            else:
                parent_dict = nodes_by_id.get(node.parent_id)
                if parent_dict:  # Check if parent exists
                    parent_dict["children"].append(node_dict)

        if visible_only:
            tree = cls._prune_hidden(tree)

        return tree

    @classmethod
    def create_hierarchy(cls, hierarchy_data, parent=None):
        created_nodes = []

        for item in hierarchy_data:
            asset_class, created = cls.objects.get_or_create(
                name=item["name"],
                parent=parent,
                defaults={
                    "description": item.get("description", ""),
                    "builtin": True,
                },
            )

            created_nodes.append(asset_class)

            if "children" in item and item["children"]:
                cls.create_hierarchy(item["children"], parent=asset_class)

        return created_nodes

    @classmethod
    def create_default_values(cls):
        cis_hierarchy = [
            {
                "name": "assetClassDevices",
                "description": "Assets that may exist in physical spaces, virtual infrastructure, or cloud-based environments",
                "children": [
                    {
                        "name": "assetClassEnterpriseAssets",
                        "description": "Assets with the potential to store or process data",
                        "children": [
                            {
                                "name": "assetClassEndUserDevices",
                                "description": "IT assets used among members of an enterprise",
                                "children": [
                                    {
                                        "name": "assetClassPortable",
                                        "description": "Transportable, end-user devices with wireless connectivity capability",
                                        "children": [
                                            {
                                                "name": "assetClassMobile",
                                                "description": "Small, enterprise-issued end-user devices with intrinsic wireless capability",
                                            }
                                        ],
                                    }
                                ],
                            },
                            {
                                "name": "assetClassServers",
                                "description": "Devices or systems that provide resources, data, services, or programs to other devices",
                            },
                            {
                                "name": "assetClassCloudInfrastructure",
                                "description": "Cloud Infrastructure and resources",
                            },
                            {
                                "name": "assetClassIotAndNonComputingDevices",
                                "description": "Devices embedded with sensors, software, and other technologies for connecting and exchanging data",
                            },
                            {
                                "name": "assetClassNetworkDevices",
                                "description": "Electronic devices required for communication and interaction between devices on a network",
                            },
                        ],
                    },
                    {
                        "name": "assetClassRemovableMedia",
                        "description": "Storage devices that can be removed from a computer while the system is running",
                    },
                ],
            },
            {
                "name": "assetClassSoftware",
                "description": "Sets of data and instructions used to direct a computer to complete a specific task",
                "children": [
                    {
                        "name": "assetClassApplications",
                        "description": "Programs running on top of an operating system",
                        "children": [
                            {
                                "name": "assetClassServices",
                                "description": "Specialized programs that perform well-defined critical tasks",
                            },
                            {
                                "name": "assetClassLibraries",
                                "description": "Shareable pre-compiled codebase used to develop software programs and applications",
                            },
                            {
                                "name": "assetClassAPIs",
                                "description": "Set of rules and interfaces for software components to interact with each other",
                            },
                            {
                                "name": "assetClassSaas",
                                "description": "Software as a Service",
                            },
                        ],
                    },
                    {
                        "name": "assetClassOperatingSystems",
                        "description": "Software that manages computer hardware and software resources",
                        "children": [
                            {
                                "name": "assetClassServices",
                                "description": "Specialized programs that perform well-defined critical tasks",
                            },
                            {
                                "name": "assetClassLibraries",
                                "description": "Shareable pre-compiled codebase used to develop software programs and applications",
                            },
                            {
                                "name": "assetClassAPIs",
                                "description": "Set of rules and interfaces for software components to interact with each other",
                            },
                        ],
                    },
                    {
                        "name": "assetClassFirmware",
                        "description": "Software stored within a device's non-volatile memory",
                    },
                ],
            },
            {
                "name": "assetClassData",
                "description": "Collection of facts that can be examined, considered, and used for decision-making",
                "children": [
                    {
                        "name": "assetClassSensitiveData",
                        "description": "Data that must be kept private, accurate, reliable, and available",
                    },
                    {
                        "name": "assetClassLogData",
                        "description": "Computer-generated data file that records events occurring within the enterprise",
                    },
                    {
                        "name": "assetClassPhysicalData",
                        "description": "Data stored in physical documents or on physical types of removable devices",
                    },
                ],
            },
            {
                "name": "assetClassUsers",
                "description": "Authorized individuals who access enterprise assets",
                "children": [
                    {
                        "name": "assetClassWorkforce",
                        "description": "Individuals employed or engaged by an organization with access to its information systems",
                    },
                    {
                        "name": "assetClassServiceProviders",
                        "description": "Entities that offer platforms, software, and services to other enterprises",
                    },
                    {
                        "name": "assetClassUserAccounts",
                        "description": "Identity with a set of credentials that defines a user on a computing system",
                    },
                    {
                        "name": "assetClassAdministratorAccounts",
                        "description": "Accounts for users requiring escalated privileges",
                    },
                    {
                        "name": "assetClassServiceAccounts",
                        "description": "Accounts created specifically to run applications, services, and automated tasks",
                    },
                ],
            },
            {
                "name": "assetClassNetwork",
                "description": "Group of interconnected devices that exchange data",
                "children": [
                    {
                        "name": "assetClassNetworkInfrastructure",
                        "description": "Collection of network resources that provide connectivity, management, and communication",
                    },
                    {
                        "name": "assetClassNetworkArchitecture",
                        "description": "How a network is designed, both physically and logically",
                    },
                ],
            },
            {
                "name": "assetClassDocumentation",
                "description": "Policies, processes, procedures, plans, and other written material",
                "children": [
                    {
                        "name": "assetClassPlans",
                        "description": "Implements policies and may include groups of policies, processes, and procedures",
                    },
                    {
                        "name": "assetClassPolicies",
                        "description": "Official governance statements that outline specific objectives of an information security program",
                    },
                    {
                        "name": "assetClassProcesses",
                        "description": "Set of general tasks and activities to achieve a series of security-related goals",
                    },
                    {
                        "name": "assetClassProcedures",
                        "description": "Ordered set of steps that must be followed to accomplish a specific task",
                    },
                ],
            },
        ]
        extra = [
            {
                "name": "assetClassBusinessProcess",
                "description": "Organized set of activities and related procedures by which an organization operates",
                "children": [
                    {
                        "name": "assetClassCoreOperations",
                        "description": "Primary processes that directly deliver value to customers",
                        "children": [
                            {
                                "name": "assetClassProductOrServiceDevelopment",
                                "description": "Processes for designing, creating, and improving products and services",
                            },
                            {
                                "name": "assetClassProductOrServiceDelivery",
                                "description": "Processes for manufacturing products or delivering services to customers",
                            },
                            {
                                "name": "assetClassSalesAndMarketing",
                                "description": "Processes for attracting customers and selling products/services",
                            },
                            {
                                "name": "assetClassCustomerService",
                                "description": "Processes for supporting customers after sales",
                            },
                            {
                                "name": "assetClassSupplyChainManagement",
                                "description": "Processes for managing the flow of goods, services, and information",
                            },
                        ],
                    },
                    {
                        "name": "assetClassManagementAndGovernance",
                        "description": "Processes that provide oversight, direction, and accountability",
                        "children": [
                            {
                                "name": "assetClassStrategicPlanning",
                                "description": "Processes for defining long-term objectives and allocation of resources",
                            },
                            {
                                "name": "assetClassFinancialManagement",
                                "description": "Processes for budgeting, accounting, and financial reporting",
                            },
                            {
                                "name": "assetClassRiskManagement",
                                "description": "Processes for identifying, assessing, and mitigating risks",
                            },
                            {
                                "name": "assetClassComplianceManagement",
                                "description": "Processes for ensuring adherence to laws, regulations, and policies",
                            },
                            {
                                "name": "assetClassPerformanceManagement",
                                "description": "Processes for monitoring and improving organizational performance",
                            },
                        ],
                    },
                    {
                        "name": "assetClassSupportFunctions",
                        "description": "Processes that enable and facilitate the core business operations",
                        "children": [
                            {
                                "name": "assetClassHumanResources",
                                "description": "Processes for recruiting, developing, and retaining personnel",
                            },
                            {
                                "name": "assetClassInformationTechnology",
                                "description": "Processes for managing IT infrastructure, applications, and services",
                            },
                            {
                                "name": "assetClassFacilitiesManagement",
                                "description": "Processes for maintaining physical infrastructure and workspaces",
                            },
                            {
                                "name": "assetClassProcurement",
                                "description": "Processes for acquiring goods and services from external suppliers",
                            },
                            {
                                "name": "assetClassLegalServices",
                                "description": "Processes for managing legal affairs and intellectual property",
                            },
                            {
                                "name": "assetClassAdministrativeServices",
                                "description": "Processes for general administrative support functions",
                            },
                        ],
                    },
                    {
                        "name": "assetClassExternalRelationships",
                        "description": "Processes for managing relationships outside the organization",
                        "children": [
                            {
                                "name": "assetClassVendorManagement",
                                "description": "Processes for managing relationships with suppliers and vendors",
                            },
                            {
                                "name": "assetClassPartnerManagement",
                                "description": "Processes for establishing and maintaining strategic partnerships",
                            },
                            {
                                "name": "assetClassGovernmentRelations",
                                "description": "Processes for interacting with government entities",
                            },
                            {
                                "name": "assetClassCommunityRelations",
                                "description": "Processes for engaging with local communities and society",
                            },
                            {
                                "name": "assetClassInvestorRelations",
                                "description": "Processes for managing relationships with investors and shareholders",
                            },
                        ],
                    },
                ],
            },
            {
                "name": "assetClassFacilities",
                "description": "Facilities",
                "children": [
                    {
                        "name": "assetClassPhysicalAccessPoint",
                    },
                    {
                        "name": "assetClassArchivesRoom",
                    },
                    {
                        "name": "assetClassPrimaryBuilding",
                    },
                    {
                        "name": "assetClassPhysicalSecuritySystem",
                    },
                    {"name": "assetClassSafetySystem"},
                    {"name": "assetClassExternalFacilities"},
                ],
            },
        ]

        AssetClass.create_hierarchy(cis_hierarchy)
        AssetClass.create_hierarchy(extra)

    def __str__(self):
        return self.get_name_translated

    class Meta:
        unique_together = ["name", "parent"]
        constraints = [
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(parent__isnull=True),
                name="unique_name_for_root_items",
            )
        ]


class Evidence(AutoRefIdMixin, NameDescriptionMixin, FolderMixin, FilteringLabelMixin):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        MISSING = "missing", "Missing"
        IN_REVIEW = "in_review", "In review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    auto_ref_id_prefix = "EVD"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("Reference ID")
    )
    owner = models.ManyToManyField(
        "core.Actor",
        verbose_name="Owner",
        related_name="evidences",
        blank=True,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    expiry_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Expiry date"),
    )
    # Set on the builtin evidence of a document: created with the document and
    # written by the system only (see DocumentContainer.ensure_evidence).
    document = models.OneToOneField(
        "doc_management.DocumentContainer",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        editable=False,
        related_name="evidence",
        verbose_name=_("Document"),
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Evidence")
        verbose_name_plural = _("Evidences")

    @property
    def builtin(self) -> bool:
        """A document's evidence is builtin, so the protection of builtin objects
        applies: read-only apart from its links, and not deletable by hand."""
        return self.document_id is not None

    class Type(models.TextChoices):
        DOCUMENT = "document", "Document"
        COLLECTED = "collected", "Collected"

    @property
    def type(self) -> str:
        """Tells a document's evidence from a collected one. It does not depend
        on the reader's right to see the document, as the `document` link does."""
        return self.Type.DOCUMENT if self.builtin else self.Type.COLLECTED

    def get_scope(self):
        # A document's evidence carries the document's name, not one of its own:
        # it takes no part in the uniqueness of evidence names.
        return super().get_scope().filter(document__isnull=True)

    def clean(self) -> None:
        if self.document_id is not None:
            return
        super().clean()

    @property
    def last_revision(self):
        revs = self.revisions.all()
        return max(revs, key=lambda r: r.version) if revs else None

    def filename(self) -> str | None:
        return self.last_revision.filename() if self.last_revision else None

    def get_size(self):
        rev = self.last_revision
        if (
            not rev
            or not rev.attachment
            or not rev.attachment.storage.exists(rev.attachment.name)
        ):
            return None
        size = rev.attachment.size
        if size < 1024:
            return f"{size} B"
        elif size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        else:
            return f"{size / 1024 / 1024:.1f} MB"

    @property
    def attachment_hash(self):
        rev = self.last_revision
        if not rev or not rev.attachment:
            return None
        return hashlib.sha256(rev.attachment.read()).hexdigest()


class EvidenceRevision(AbstractBaseModel, FolderMixin):
    evidence = models.ForeignKey(
        Evidence, on_delete=models.CASCADE, related_name="revisions"
    )
    task_node = models.ForeignKey(
        "TaskNode",
        on_delete=models.SET_NULL,
        related_name="evidence_revisions",
        blank=True,
        null=True,
        verbose_name=_("Task Node"),
    )
    version = models.IntegerField(
        default=1,
        verbose_name=_("version number"),
    )
    attachment = models.FileField(
        blank=True,
        null=True,
        max_length=500,
        verbose_name=_("Attachment"),
        validators=[validate_file_size, validate_file_name],
    )
    attachment_hash = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        db_index=True,
        verbose_name=_("Attachment SHA256 Hash"),
        help_text=_("SHA256 hash of the attachment file for integrity verification"),
    )
    original_filename = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=_("Original file name"),
        help_text=_("The name the file was uploaded with"),
    )
    link = models.URLField(
        blank=True,
        null=True,
        max_length=2048,
        verbose_name=_("Link"),
    )
    observation = models.TextField(verbose_name="Observation", blank=True, null=True)
    # On a document's evidence: the published document revision this revision
    # stands for. Deleted with it, so the newest revision of a document's
    # evidence always stands for a revision that is published.
    document_revision = models.ForeignKey(
        "doc_management.DocumentRevision",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        editable=False,
        related_name="evidence_revisions",
        verbose_name=_("Document revision"),
    )

    class ReviewStatus(models.TextChoices):
        PENDING = "pending", _("Pending")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")

    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_evidence_revisions",
        verbose_name=_("Uploaded by"),
    )
    review_status = models.CharField(
        max_length=20,
        choices=ReviewStatus.choices,
        default=ReviewStatus.PENDING,
        db_index=True,
        verbose_name=_("Review status"),
    )
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_evidence_revisions",
        verbose_name=_("Reviewed by"),
    )
    reviewed_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Reviewed at")
    )
    review_comment = models.TextField(blank=True, verbose_name=_("Review comment"))

    fields_to_check = ["evidence", "version"]

    # A revision without a file, a link or a published document revision carries
    # no evidence. A document revision is only ever pointed to once published.
    HAS_CONTENT = (
        (models.Q(attachment__isnull=False) & ~models.Q(attachment=""))
        | (models.Q(link__isnull=False) & ~models.Q(link=""))
        | models.Q(document_revision__isnull=False)
    )

    @property
    def has_content(self) -> bool:
        """HAS_CONTENT for a loaded revision."""
        return bool(self.attachment or self.link or self.document_revision_id)

    @property
    def builtin(self) -> bool:
        """The revisions of a document's evidence are builtin with it."""
        return self.evidence.document_id is not None

    @classmethod
    def current_with_content(cls):
        """Newest revision of each evidence, kept only if it has a file or link."""
        newest = (
            cls.objects.filter(evidence=OuterRef("evidence"))
            .order_by("-version")
            .values("pk")[:1]
        )
        return cls.objects.filter(pk=Subquery(newest)).filter(cls.HAS_CONTENT)

    @classmethod
    def evidence_ids_with_content(cls, evidence_ids) -> set:
        """Of `evidence_ids`, the evidence whose newest revision holds something.
        An evidence that holds nothing proves nothing, wherever proof is read."""
        return set(
            cls.current_with_content()
            .filter(evidence_id__in=evidence_ids)
            .values_list("evidence_id", flat=True)
        )

    class Meta:
        verbose_name = _("Evidence Revision")
        verbose_name_plural = _("Evidence Revisions")

    def __str__(self):
        return f"{self.evidence.name} v{self.version}"

    folder_from = "evidence"

    def record_review(self, user, decision: str, comment: str = "") -> None:
        """Record a reviewer's decision on this revision and mirror it on the evidence."""
        if decision not in (self.ReviewStatus.APPROVED, self.ReviewStatus.REJECTED):
            raise ValidationError({"decision": "invalid_decision"})
        if (
            self.uploaded_by_id
            and self.uploaded_by_id == user.id
            and GlobalSettings.objects.filter(
                name="general", value__evidence_four_eyes=True
            ).exists()
        ):
            raise ValidationError({"decision": "four_eyes_uploader_cannot_review"})
        self.review_status = decision
        self.reviewed_by = user
        self.reviewed_at = now()
        self.review_comment = comment.strip()
        self.save(
            update_fields=[
                "review_status",
                "reviewed_by",
                "reviewed_at",
                "review_comment",
                "updated_at",
            ]
        )
        if self.evidence.last_revision == self:
            self.evidence.status = decision
            self.evidence.save(update_fields=["status", "updated_at"])

    def undo_review(self, user) -> None:
        """Put a decision back in the queue; only the reviewer who made it can."""
        if (
            self.review_status == self.ReviewStatus.PENDING
            or self.reviewed_by_id != user.id
        ):
            raise ValidationError({"decision": "cannot_undo"})
        self.clear_review()
        if self.evidence.last_revision == self:
            self.evidence.status = Evidence.Status.IN_REVIEW
            self.evidence.save(update_fields=["status", "updated_at"])

    def clear_review(self) -> None:
        """Back to pending, without touching the evidence status."""
        self.review_status = self.ReviewStatus.PENDING
        self.reviewed_by = None
        self.reviewed_at = None
        self.review_comment = ""
        self.save(
            update_fields=[
                "review_status",
                "reviewed_by",
                "reviewed_at",
                "review_comment",
                "updated_at",
            ]
        )

    def reopen_evidence_review(self) -> None:
        """New, unreviewed content on the latest revision sends a decided evidence back to review.
        Called from upload paths only: imports and seeds create revisions without new content."""
        evidence = self.evidence
        if (
            evidence.status in (Evidence.Status.APPROVED, Evidence.Status.REJECTED)
            and evidence.last_revision == self
        ):
            evidence.status = Evidence.Status.IN_REVIEW
            evidence.save(update_fields=["status", "updated_at"])

    def save(self, *args, **kwargs):
        # A document's evidence is written by the publication only: one revision
        # per published document revision, never a file, a link or an edit.
        if self.evidence.document_id is not None and not (
            self._state.adding
            and self.document_revision_id
            and not self.attachment
            and not self.link
        ):
            raise ValidationError({"evidence": "documentEvidenceIsReadOnly"})

        # Set folder to match the evidence's folder
        if hasattr(self.evidence, "folder") and self.evidence.folder:
            self.folder = self.evidence.folder

        # A review covers the content it saw: new content on a reviewed revision voids it.
        content_changed = False
        if not self._state.adding:
            old = (
                EvidenceRevision.objects.filter(pk=self.pk)
                .values("attachment", "link")
                .first()
            )
            new_file = bool(self.attachment) and not self.attachment._committed
            content_changed = bool(old) and (
                new_file
                or (old["attachment"] or None) != (self.attachment.name or None)
                or (old["link"] or None) != (self.link or None)
            )
        review_voided = (
            content_changed and self.review_status != self.ReviewStatus.PENDING
        )
        if review_voided:
            self.review_status = self.ReviewStatus.PENDING
            self.reviewed_by = None
            self.reviewed_at = None
            self.review_comment = ""
            kwargs.pop("update_fields", None)

        # Compute attachment hash if attachment exists and has changed
        if self.attachment:
            # Uncommitted: not yet in storage, so `.name` is still the client's.
            if not self.attachment._committed and not self.original_filename:
                self.original_filename = os.path.basename(self.attachment.name or "")

            # Every write, not just capture: promotion sets it from external input.
            self.original_filename = sanitize_file_name(self.original_filename)

            # Check if this is a new attachment or if it has changed
            should_compute_hash = False

            # Uncommitted: a pending replacement, whatever it is named.
            if not self.attachment._committed:
                should_compute_hash = True
            elif self.pk:  # Existing record
                try:
                    old_instance = EvidenceRevision.objects.get(pk=self.pk)
                    # Check if attachment changed
                    if old_instance.attachment != self.attachment:
                        should_compute_hash = True
                except EvidenceRevision.DoesNotExist:
                    should_compute_hash = True
            else:  # New record
                should_compute_hash = True

            if should_compute_hash:
                try:
                    hash_obj = hashlib.sha256()
                    if not self.attachment._committed and hasattr(
                        self.attachment, "chunks"
                    ):
                        for chunk in self.attachment.chunks(chunk_size=1024 * 1024):
                            hash_obj.update(chunk)
                        self.attachment_hash = hash_obj.hexdigest()
                        if hasattr(self.attachment, "seek"):
                            self.attachment.seek(0)

                    elif default_storage.exists(self.attachment.name):
                        with default_storage.open(self.attachment.name, "rb") as f:
                            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                                hash_obj.update(chunk)
                        self.attachment_hash = hash_obj.hexdigest()
                except Exception as e:
                    logger.warning(
                        "Failed to compute attachment hash",
                        revision_id=self.pk,
                        error=e,
                    )
                    self.attachment_hash = None
        else:
            # No attachment, clear the hash
            self.attachment_hash = None

        super().save(*args, **kwargs)

        if review_voided:
            self.reopen_evidence_review()

    def filename(self) -> str | None:
        if not self.attachment:
            return None
        return self.original_filename or os.path.basename(self.attachment.name)

    def set_new_attachment(
        self, uploaded_file: UploadedFile | ContentFile
    ) -> str | None:
        """Set `self.attachment` to a new `uploaded_file` (and update `self.original_filename`
        accordingly), returning the superseded file's name for the caller to delete once
        saved: the old `FieldFile` is bound to this instance and nulls it on delete."""
        superseded_name = self.attachment.name
        self.attachment = uploaded_file
        original_filename = uploaded_file.name
        if original_filename:
            self.original_filename = original_filename
        return superseded_name

    def get_size(self):
        if not self.attachment or not self.attachment.storage.exists(
            self.attachment.name
        ):
            return None
        # get the attachment size with the correct unit
        size = self.attachment.size
        if size < 1024:
            return f"{size} B"
        elif size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        else:
            return f"{size / 1024 / 1024:.1f} MB"


class Incident(AutoRefIdMixin, NameDescriptionMixin, FolderMixin, FilteringLabelMixin):
    class Status(models.TextChoices):
        NEW = "new", "New"
        ONGOING = "ongoing", "Ongoing"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"
        DISMISSED = "dismissed", "Dismissed"

    class Severity(models.IntegerChoices):
        SEV1 = 1, "Critical"
        SEV2 = 2, "Major"
        SEV3 = 3, "Moderate"
        SEV4 = 4, "Minor"
        SEV5 = 5, "Low"
        UNDEFINED = 6, "unknown"

    class Detection(models.TextChoices):
        INTERNAL = "internally_detected", "Internal"
        EXTERNAL = "externally_detected", "External"

    class Answer(models.TextChoices):
        YES = "yes", "Yes"
        NO = "no", "No"
        UNCERTAIN = "uncertain", "Uncertain"

    auto_ref_id_prefix = "INC"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
    )
    severity = models.PositiveSmallIntegerField(
        choices=Severity.choices,
        default=Severity.SEV3,
    )
    threats = models.ManyToManyField(
        Threat,
        related_name="incidents",
        verbose_name="Threats",
        blank=True,
    )
    owners = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name="Owner",
        related_name="incidents",
    )
    assets = models.ManyToManyField(
        Asset,
        related_name="incidents",
        verbose_name="Assets",
        blank=True,
    )
    vulnerabilities = models.ManyToManyField(
        "core.Vulnerability",
        related_name="incidents",
        verbose_name="Vulnerabilities",
        blank=True,
    )
    qualifications = models.ManyToManyField(
        Terminology,
        verbose_name="Qualifications",
        related_name="incidents_qualifications",
        limit_choices_to={
            "field_path": Terminology.FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        blank=True,
    )

    reported_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Reported at", default=now
    )
    detection = models.CharField(
        max_length=30,
        null=True,
        blank=True,
        choices=Detection.choices,
        default=Detection.INTERNAL,
    )

    link = models.CharField(
        null=True,
        blank=True,
        max_length=2048,
        verbose_name=_("Link"),
    )
    # note: made this syntax to avoid circular dependencies
    entities = models.ManyToManyField(
        "tprm.Entity",
        related_name="incidents",
        verbose_name="Entities",
        blank=True,
    )

    occurred_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Occurred at")
    )
    resolved_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Resolved at")
    )
    resolution = models.TextField(null=True, blank=True, verbose_name=_("Resolution"))
    is_bcp_activated = models.BooleanField(
        null=True, blank=True, verbose_name=_("BCP activated")
    )
    applied_controls = models.ManyToManyField(
        "core.AppliedControl",
        blank=True,
        verbose_name=_("Applied controls"),
        related_name="incidents",
    )
    task_templates = models.ManyToManyField(
        "core.TaskTemplate",
        blank=True,
        verbose_name=_("Task templates"),
        related_name="incidents",
    )
    root_cause = models.TextField(null=True, blank=True, verbose_name=_("Root cause"))
    # NIS2 art. 23: significant incidents go to the CSIRT/competent authority
    nis2_significant = models.BooleanField(
        null=True, blank=True, verbose_name=_("Significant incident (NIS2)")
    )
    nis2_early_warning_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("NIS2 early warning sent at")
    )
    nis2_notification_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("NIS2 incident notification sent at")
    )
    nis2_final_report_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("NIS2 final report sent at")
    )
    nis2_reference = models.CharField(
        max_length=255, blank=True, verbose_name=_("NIS2 notification reference")
    )
    # asked from the 24h early warning on (CCB form: Malicious_Intent, Cross_Border_Impact)
    nis2_malicious_intent = models.CharField(
        max_length=20,
        choices=Answer.choices,
        null=True,
        blank=True,
        verbose_name=_("Suspected malicious intent"),
    )
    nis2_cross_border_impact = models.CharField(
        max_length=20,
        choices=Answer.choices,
        null=True,
        blank=True,
        verbose_name=_("Cross-border impact"),
    )

    fields_to_check = ["ref_id"]

    class Meta:
        verbose_name = "Incident"
        verbose_name_plural = "Incidents"

    def nis2_deadlines(self) -> list[dict]:
        """NIS2 art. 23(4) stages, clocked from awareness (reported_at)."""
        aware = self.reported_at or self.created_at
        if not self.nis2_significant or not aware:
            return []
        notification_due = aware + timedelta(hours=72)
        stages = [
            ("early_warning", aware + timedelta(hours=24), self.nis2_early_warning_at),
            ("incident_notification", notification_due, self.nis2_notification_at),
            (
                "final_report",
                (self.nis2_notification_at or notification_due)
                + relativedelta(months=1),
                self.nis2_final_report_at,
            ),
        ]
        current = now()
        return [
            {
                "stage": stage,
                "due": due,
                "done_at": done,
                "overdue": done is None and current > due,
            }
            for stage, due, done in stages
        ]

    def nis2_next_stage(self) -> dict | None:
        """The stage to act on: an overdue 72h notification first (a missed early
        warning must not hide it, nor the upcoming final report), else the next
        stage ahead, else the last one still open."""
        pending = [s for s in self.nis2_deadlines() if s["done_at"] is None]
        for s in pending:
            if s["stage"] == "incident_notification" and s["overdue"]:
                return s
        upcoming = [s for s in pending if not s["overdue"]]
        if upcoming:
            return upcoming[0]
        return pending[-1] if pending else None

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Update folder metrics
        from metrology.models import BuiltinMetricSample

        BuiltinMetricSample.update_or_create_snapshot(self.folder)


class TimelineEntry(AbstractBaseModel, FolderMixin):
    """
    Timeline entry objects describe the evolution of an incident
    """

    class EntryType(models.TextChoices):
        DETECTION = "detection", "Detection"
        MITIGATION = "mitigation", "Mitigation"
        OBSERVATION = "observation", "Observation"
        DECISION = "decision", "Decision"
        SEVERITY_CHANGED = "severity_changed", "Severity changed"
        STATUS_CHANGED = "status_changed", "Status changed"

        @classmethod
        def get_manual_entry_types(cls):
            return filter(
                lambda x: (
                    x[0] in ["detection", "mitigation", "observation", "decision"]
                ),
                cls.choices,
            )

    incident = models.ForeignKey(
        Incident,
        on_delete=models.CASCADE,
        related_name="timeline_entries",
        verbose_name=_("Incident"),
    )
    entry = models.CharField(max_length=200, verbose_name="Entry", unique=False)
    entry_type = models.CharField(
        max_length=20,
        choices=EntryType.choices,
        default=EntryType.OBSERVATION,
        verbose_name="Entry type",
    )
    timestamp = models.DateTimeField(
        verbose_name="Timestamp", unique=False, default=now
    )
    author = models.ForeignKey(
        "core.Actor",
        on_delete=models.SET_NULL,
        related_name="timeline_entries",
        verbose_name="Author",
        null=True,
        blank=True,
    )
    observation = models.TextField(verbose_name="Observation", blank=True, null=True)
    evidences = models.ManyToManyField(
        Evidence,
        related_name="timeline_entries",
        verbose_name="Evidence",
        blank=True,
    )

    def __str__(self):
        return f"{self.entry}"

    folder_from = "incident"

    def save(self, *args, **kwargs):
        if self.timestamp > now():
            raise ValidationError("Timestamp cannot be in the future.")
        self.folder = self.incident.folder
        super().save(*args, **kwargs)
        self.touch_incident()

    def delete(self, *args, **kwargs):
        incident = self.incident
        super().delete(*args, **kwargs)
        self.touch_incident(incident)

    def touch_incident(self, incident=None):
        incident = incident or self.incident
        Incident.objects.filter(pk=incident.pk).update(updated_at=now())


# Adding a parent is a one-line change here; the XOR constraint below is generated
# from it rather than hand-enumerated, which grows with the square of this list.
COMMENT_PARENT_FIELDS = (
    "requirement_assessment",
    "risk_scenario",
    "applied_control",
    "finding",
    "task_template",
)


class Comment(AbstractBaseModel, FolderMixin):
    PARENT_FIELDS = COMMENT_PARENT_FIELDS

    body = models.TextField(verbose_name=_("Body"))
    is_tainted = models.BooleanField(default=False, verbose_name=_("Edited"))
    is_active = models.BooleanField(default=True, verbose_name=_("Active"))

    author = models.ForeignKey(
        "iam.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="comments",
    )

    requirement_assessment = models.ForeignKey(
        "RequirementAssessment",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    risk_scenario = models.ForeignKey(
        "RiskScenario",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    applied_control = models.ForeignKey(
        "AppliedControl",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    finding = models.ForeignKey(
        "Finding",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    task_template = models.ForeignKey(
        "TaskTemplate",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=reduce(
                    operator.or_,
                    (
                        Q(
                            **{
                                f"{field}__isnull": field != parent
                                for field in COMMENT_PARENT_FIELDS
                            }
                        )
                        for parent in COMMENT_PARENT_FIELDS
                    ),
                ),
                name="comment_exactly_one_parent",
            )
        ]

    @property
    def parent_object(self):
        for field in self.PARENT_FIELDS:
            parent = getattr(self, field, None)
            if parent is not None:
                return parent
        return None

    def save(self, *args, **kwargs):
        content_object = self.parent_object
        if content_object is None:
            raise ValidationError(
                _("Comment must be attached to exactly one parent object.")
            )

        if not self._state.adding and self.pk:
            try:
                old = Comment.objects.get(pk=self.pk)
                for field_name in self.PARENT_FIELDS:
                    if getattr(old, f"{field_name}_id") != getattr(
                        self, f"{field_name}_id"
                    ):
                        raise ValidationError(_("Comment parent cannot be changed."))
                if old.body != self.body:
                    self.is_tainted = True
            except Comment.DoesNotExist:
                pass
        self.folder = content_object.folder
        super().save(*args, **kwargs)

    def __str__(self):
        # No author: readers who cannot view them still get this string.
        return f"Comment on {self.created_at}"


class Commitment(AbstractBaseModel, FolderMixin):
    """One negotiation cycle over a promise to deliver by a date.

    Reopening closes the current row (`is_current`) and opens a new one, so promised
    dates are not overwritten.
    """

    class State(models.TextChoices):
        UNDEFINED = "--", _("Undefined")
        IN_NEGOTIATION = "in_negotiation", _("In negotiation")
        COMMITTED = "committed", _("Committed")
        DECLINED = "declined", _("Declined")
        FULFILLED = "fulfilled", _("Fulfilled")

    # A cycle is over once it reaches one of these: reopening starts a new row.
    CLOSING_STATES = (State.COMMITTED, State.DECLINED, State.FULFILLED)
    # Stored as a note, but a message key: the front end and the reports translate it.
    REOPENED_ON_IMPORT = "reopenedOnImport"

    content_type = models.ForeignKey(
        "contenttypes.ContentType", on_delete=models.CASCADE
    )
    object_id = models.UUIDField()
    target = GenericForeignKey("content_type", "object_id")

    state = models.CharField(
        max_length=32,
        choices=State.choices,
        default=State.IN_NEGOTIATION,
        verbose_name=_("Commitment state"),
    )
    committed_eta = models.DateField(
        null=True,
        blank=True,
        help_text=_("The date promised, frozen when the commitment is made"),
        verbose_name=_("Committed date"),
    )
    committed_by = models.ForeignKey(
        "core.Actor",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="commitments",
        verbose_name=_("Committed by"),
    )
    committed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_("When the promise was made — not the date promised"),
        verbose_name=_("Committed at"),
    )
    notes = models.TextField(null=True, blank=True, verbose_name=_("Commitment notes"))
    is_current = models.BooleanField(default=True, verbose_name=_("Is current"))

    fields_to_check = []

    class Meta:
        permissions = [
            (
                "transition_commitment",
                "Can take a commitment step",
            )
        ]
        verbose_name = _("Commitment")
        verbose_name_plural = _("Commitments")
        ordering = ["created_at"]
        indexes = [models.Index(fields=["content_type", "object_id"])]
        constraints = [
            models.UniqueConstraint(
                fields=["content_type", "object_id"],
                condition=models.Q(is_current=True),
                name="unique_current_commitment_per_object",
            )
        ]

    def __str__(self) -> str:
        return f"{self.get_state_display()} commitment on {self.target}"

    def save(self, *args, **kwargs):
        # Denormalized for IAM scoping: a commitment is only ever as visible as the
        # object it is about.
        if self.target is not None and self.folder_id != self.target.folder_id:
            self.folder_id = self.target.folder_id
            if "update_fields" in kwargs and kwargs["update_fields"] is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"folder"}
        super().save(*args, **kwargs)

    @property
    def is_breached(self) -> bool:
        """The promised date passed without delivery. Derived, never stored."""
        return bool(
            self.committed_eta
            and self.state != self.State.FULFILLED
            and self.committed_eta < date.today()
        )


class CommitmentMixin(models.Model):
    """Lets a model carry commitments; adds no columns, they live in `Commitment`."""

    # Subclasses point these at their own date / accountable-actor fields.
    COMMITMENT_DATE_FIELD = "eta"
    COMMITMENT_ACTOR_FIELD = "owner"

    commitments = GenericRelation(
        Commitment,
        content_type_field="content_type",
        object_id_field="object_id",
    )

    class Meta:
        abstract = True

    def refresh_from_db(self, *args, **kwargs):
        # `refresh_from_db` leaves cached_property values in __dict__, so without this
        # a reloaded object would still answer from the promises it saw before.
        super().refresh_from_db(*args, **kwargs)
        self.__dict__.pop("commitment_entries", None)

    @cached_property
    def commitment_entries(self) -> list:
        """Every cycle, cached: `commitments.all()` would be a query per access unprefetched."""
        return list(self.commitments.all())

    @property
    def commitment(self):
        """The live negotiation cycle, if any."""
        for entry in self.commitment_entries:
            if entry.is_current:
                return entry
        return None

    @property
    def commitment_history(self):
        """Closed cycles, oldest first — the sequence of promises made and reopened."""
        return [entry for entry in self.commitment_entries if not entry.is_current]

    @property
    def commitment_state(self) -> str:
        current = self.commitment
        return current.state if current else Commitment.State.UNDEFINED

    @property
    def committed_eta(self):
        current = self.commitment
        return current.committed_eta if current else None

    @property
    def committed_by(self):
        current = self.commitment
        return current.committed_by if current else None

    @property
    def commitment_notes(self):
        current = self.commitment
        return current.notes if current else None

    @property
    def commitment_reopen_count(self) -> int:
        """A cycle per row, so the count of closed ones is the number of reopenings."""
        return len(self.commitment_history)

    @property
    def commitment_date(self):
        return getattr(self, self.COMMITMENT_DATE_FIELD, None)

    @property
    def commitment_has_slipped(self) -> bool:
        """The current date is later than the one promised."""
        promised = self.committed_eta
        current = self.commitment_date
        return bool(promised and current and current > promised)

    @property
    def commitment_is_breached(self) -> bool:
        current = self.commitment
        return bool(current and current.is_breached)


def _get_default_applied_control_cost():
    return {
        "amortization_period": 1,
        "build": {"fixed_cost": 0, "people_days": 0},
        "run": {"fixed_cost": 0, "people_days": 0},
    }


class AppliedControl(
    AutoRefIdMixin,
    IntegrationSyncableMixin,
    NameDescriptionMixin,
    FolderMixin,
    FilteringLabelMixin,
    CustomFieldsMixin,
    CommitmentMixin,
):
    INTEGRATION_MODEL_KEY = "applied_control"
    # Remote objects are created only for the provider selected on creation
    # (see AppliedControlViewSet.perform_create).
    INTEGRATION_SYNC_ON_CREATE = False

    class Status(models.TextChoices):
        TO_DO = "to_do", _("To do")
        IN_PROGRESS = "in_progress", _("In progress")
        ON_HOLD = "on_hold", _("On hold")
        ACTIVE = "active", _("Active")
        DEGRADED = "degraded", _("Degraded")
        DEPRECATED = "deprecated", _("Deprecated")
        UNDEFINED = "--", _("Undefined")

    PRIORITY = [
        (1, _("P1")),
        (2, _("P2")),
        (3, _("P3")),
        (4, _("P4")),
    ]

    priority = models.PositiveSmallIntegerField(
        choices=PRIORITY,
        null=True,
        blank=True,
        verbose_name=_("Priority"),
    )

    CATEGORY = ReferenceControl.CATEGORY
    CSF_FUNCTION = ReferenceControl.CSF_FUNCTION

    EFFORT = [
        ("XS", "Extra Small"),
        ("S", "Small"),
        ("M", "Medium"),
        ("L", "Large"),
        ("XL", "Extra Large"),
    ]

    IMPACT = [(1, "Very Low"), (2, "Low"), (3, "Medium"), (4, "High"), (5, "Very High")]
    MAP_EFFORT = {None: -1, "XS": 1, "S": 2, "M": 3, "L": 4, "XL": 5}
    QUADRANT_PRIORITY = {
        "quick_win": 1,
        "major_project": 2,
        "fill_in": 3,
        "questionable": 4,
    }
    DONE_STATUSES = (Status.ACTIVE, Status.DEPRECATED)

    @classmethod
    def get_quadrant(cls, impact: int | None, effort: str | None) -> str | None:
        """Impact x effort quadrant; None when either estimate is missing."""
        effort_value = cls.MAP_EFFORT.get(effort, -1)
        if not impact or effort_value < 1:
            return None
        if impact >= 3:
            return "quick_win" if effort_value <= 2 else "major_project"
        return "questionable" if effort_value >= 4 else "fill_in"

    INTEGRATION_SYNCABLE_FIELDS: Final[set[str]] = {
        "name",
        "description",
        "status",
        "priority",
        "eta",
        "start_date",
        "effort",
        "observation",
    }

    reference_control = models.ForeignKey(
        ReferenceControl,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name=_("Reference Control"),
    )
    auto_ref_id_prefix = "AC"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )
    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        verbose_name=_("Evidences"),
        related_name="applied_controls",
    )
    # The document that is the text of this policy: one per policy, and one
    # document can be the text of several policies. Written with
    # `follow_document`, so that the text counts as the policy's evidence.
    document = models.ForeignKey(
        "doc_management.DocumentContainer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="text_of",
        verbose_name=_("Document"),
    )
    metric_instances = models.ManyToManyField(
        "metrology.MetricInstance",
        blank=True,
        verbose_name=_("Metric instances"),
        related_name="applied_controls",
    )

    assets = models.ManyToManyField(
        Asset,
        blank=True,
        verbose_name=_("Assets"),
        related_name="applied_controls",
    )

    category = models.CharField(
        max_length=20,
        choices=CATEGORY,
        null=True,
        blank=True,
        verbose_name=_("Category"),
    )
    csf_function = models.CharField(
        max_length=20,
        choices=CSF_FUNCTION,
        null=True,
        blank=True,
        verbose_name=_("CSF Function"),
    )
    status = models.CharField(  # Should this field be nullable since there is a default value ?
        max_length=20,
        choices=Status.choices,
        default=Status.UNDEFINED,
        blank=True,
        verbose_name=_("Status"),
    )
    owner = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Owner"),
        related_name="applied_controls",
    )
    start_date = models.DateField(
        blank=True,
        null=True,
        help_text=_("Start date (useful for timeline)"),
        verbose_name=_("Start date"),
    )
    eta = models.DateField(
        blank=True,
        null=True,
        help_text=_("Estimated Time of Arrival"),
        verbose_name=_("ETA"),
    )
    expiry_date = models.DateField(
        blank=True,
        null=True,
        help_text=_("Date after which the applied control is no longer valid"),
        verbose_name=_("Expiry date"),
    )
    link = models.CharField(
        null=True,
        blank=True,
        max_length=2048,
        help_text=_("External url for action follow-up (eg. Jira ticket)"),
        verbose_name=_("Link"),
    )
    effort = models.CharField(
        null=True,
        blank=True,
        max_length=2,
        choices=EFFORT,
        help_text=_("Relative effort of the measure (using T-Shirt sizing)"),
        verbose_name=_("Effort"),
    )

    control_impact = models.SmallIntegerField(
        verbose_name="Impact", choices=IMPACT, null=True, blank=True
    )

    cost = models.JSONField(
        null=True,
        blank=True,
        default=_get_default_applied_control_cost,
        help_text=_("Detailed cost structure including build and run costs"),
        verbose_name=_("Cost"),
        validators=[
            JSONSchemaInstanceValidator(
                {
                    "type": "object",
                    "properties": {
                        "currency": {"type": "string"},
                        "amortization_period": {
                            "type": "number",
                            "minimum": 1,
                            "maximum": 50,
                            "default": 1,
                        },
                        "build": {
                            "type": "object",
                            "properties": {
                                "fixed_cost": {"type": "number", "minimum": 0},
                                "people_days": {"type": "number", "minimum": 0},
                            },
                            "additionalProperties": False,
                        },
                        "run": {
                            "type": "object",
                            "properties": {
                                "fixed_cost": {"type": "number", "minimum": 0},
                                "people_days": {"type": "number", "minimum": 0},
                            },
                            "additionalProperties": False,
                        },
                    },
                    "additionalProperties": False,
                }
            )
        ],
    )
    progress_field = models.IntegerField(
        default=0,
        verbose_name=_("Progress Field"),
        validators=[
            MinValueValidator(0, message="Progress cannot be less than 0"),
            MaxValueValidator(100, message="Progress cannot be more than 100"),
        ],
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="applied_controls",
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))

    objectives = models.ManyToManyField(
        "OrganisationObjective",
        blank=True,
        verbose_name=_("Objectives"),
        related_name="applied_controls",
    )

    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name = _("Applied control")
        verbose_name_plural = _("Applied controls")

    def save(self, *args, **kwargs):
        # Track what changed (vs the persisted row) for outbound sync.
        changed_fields = self._capture_sync_changed_fields()

        if self.reference_control and self.category is None:
            self.category = self.reference_control.category
        if self.reference_control and self.csf_function is None:
            self.csf_function = self.reference_control.csf_function
        if self.status == "active":
            self.progress_field = 100
        if isinstance(self.cost, dict) and not self.cost.get("currency"):
            self.cost["currency"] = get_global_currency()

        # Save first. _state.adding, not `pk is None`: the UUID pk is defaulted
        # at instantiation, so pk is never None even for unsaved rows.
        is_new = self._state.adding
        skip_sync = kwargs.pop("skip_sync", False)
        super(AppliedControl, self).save(*args, **kwargs)

        # Then trigger sync (async, non-blocking)
        if not skip_sync:
            logger.info(
                "Triggering sync for AppliedControl", applied_control_id=self.pk
            )
            self._trigger_sync(is_new=is_new, changed_fields=changed_fields)

        # Update folder metrics
        from metrology.models import BuiltinMetricSample

        BuiltinMetricSample.update_or_create_snapshot(self.folder)

    @property
    def risk_scenarios(self):
        return self.risk_scenarios.all()

    @property
    def risk_assessments(self):
        return {scenario.risk_assessment for scenario in self.risk_scenarios}

    @property
    def perimeters(self):
        return {risk_assessment.perimeter for risk_assessment in self.risk_assessments}

    def __str__(self):
        return self.name

    @property
    def is_assigned(self):
        return self.owner.exists()

    @property
    def mid(self):
        return f"M.{self.scoped_id(scope=AppliedControl.objects.filter(folder=self.folder))}"

    @property
    def csv_value(self):
        return f"[{self.status}] {self.name}" if self.status else self.name

    @property
    def annual_cost(self):
        """Returns the annualized cost as a numeric value"""
        return self.compute_annual_cost()

    def compute_annual_cost(self, daily_rate=None):
        """Annualized cost. Pass daily_rate to skip the per-control GlobalSettings lookup."""
        # Legacy rows can hold a non-dict cost (a string from an old import).
        if not isinstance(self.cost, dict):
            return 0

        build_cost = self.cost.get("build", {})
        run_cost = self.cost.get("run", {})
        amortization_period = self.cost.get("amortization_period", 1)

        # Get daily rate from global settings unless provided by the caller
        if daily_rate is None:
            daily_rate = GlobalSettings.get_daily_rate()

        # Calculate annual cost
        annual_cost = 0

        # Amortized build costs
        build_fixed = build_cost.get("fixed_cost", 0)
        build_people = build_cost.get("people_days", 0)
        if build_fixed > 0:
            annual_cost += build_fixed / amortization_period
        if build_people > 0:
            annual_cost += (build_people * daily_rate) / amortization_period

        # Annual run costs
        run_fixed = run_cost.get("fixed_cost", 0)
        run_people = run_cost.get("people_days", 0)
        if run_fixed > 0:
            annual_cost += run_fixed
        if run_people > 0:
            annual_cost += run_people * daily_rate

        return annual_cost

    @staticmethod
    def _stringify_cost(cost, currency: str) -> str:
        return _fmt_currency(cost, currency)

    @property
    def display_cost(self) -> str:
        """Returns a human-readable cost display string"""
        # A row imported before the field became a JSON object holds a string.
        if not isinstance(self.cost, dict):
            return ""

        currency = self.cost.get("currency", "")
        string_parts: list[str] = []

        for cost_type in ["build", "run"]:
            if not isinstance(cost_data := self.cost.get(cost_type), dict):
                continue

            fixed_cost = cost_data.get("fixed_cost", 0)
            people_days = cost_data.get("people_days", 0)
            if not fixed_cost and not people_days:
                continue

            cost_parts: list[str] = []
            if fixed_cost:
                cost_parts.append(self._stringify_cost(fixed_cost, currency))
            if people_days:
                cost_parts.append(f"{people_days} people days")

            cost_string = ", ".join(cost_parts)
            string_parts.append(f"{cost_type.capitalize()}: {cost_string}")

        return " | ".join(string_parts)

    def get_ranking_score(self):
        value = 0
        for risk_scenario in self.risk_scenarios.all():
            current = risk_scenario.current_level
            residual = risk_scenario.residual_level
            if current >= 0 and residual >= 0:
                value += (1 + current - residual) * (current + 1)
        return abs(round(value / self.MAP_EFFORT[self.effort], 4)) if self.effort else 0

    @property
    def get_html_url(self):
        url = reverse("appliedcontrol-detail", args=(self.id,))
        return format_html(
            '<a class="" href="{}"> <b>[MT-eta]</b> {}: {} </a>',
            url,
            self.folder.name,
            self.name,
        )

    def get_linked_requirements_count(self):
        return RequirementNode.objects.filter(
            requirementassessment__applied_controls=self
        ).count()

    @property
    def links_count(self):
        from .assessments import RiskScenario

        reqs = 0  # compliance requirements
        scenarios = 0  # risk scenarios
        sh_actions = 0  # stakeholder tprm actions
        reqs = RequirementNode.objects.filter(
            requirementassessment__applied_controls=self
        ).count()
        scenarios = RiskScenario.objects.filter(applied_controls=self).count()

        return reqs + scenarios + sh_actions

    def has_evidences(self):
        return self.evidences.exists()

    @property
    def control_documents(self):
        """The documents attached to this control: a view of its evidence, kept
        for the API field that carried the former link."""
        return apps.get_model("doc_management", "DocumentContainer").objects.filter(
            evidence__applied_controls=self
        )

    def follow_document(self, former_document_id) -> None:
        """Called once `document` is written, with the value it replaces. The
        text of a policy counts as its evidence: the evidence of the new text is
        attached, that of the former one detached."""
        if former_document_id == self.document_id:
            return
        if former_document_id:
            self.evidences.remove(
                *Evidence.objects.filter(document_id=former_document_id)
            )
        if self.document_id:
            self.document.attach_to([self])

    def eta_missed(self):
        return (
            self.eta < date.today() and self.status != "active" if self.eta else False
        )

    @classmethod
    def eta_missed_q(cls):
        """Q filter for queryset-level ETA missed logic."""
        return Q(eta__lt=date.today()) & ~Q(status="active")

    @property
    def days_until_eta(self):
        if not self.eta:
            return None
        days_remaining = (self.eta - date.today()).days

        return max(-1, days_remaining)


class OrganisationIssue(
    AutoRefIdMixin,
    NameDescriptionMixin,
    FolderMixin,
):
    class Category(models.TextChoices):
        UNDEFINED = "--", "Undefined"
        POLITICAL = "political", "Political"
        ECONOMIC = "economic", "Economic"
        SOCIAL = "social", "Social"
        TECHNOLOGY = "technology", "Technology"
        LEGAL = (
            "legal",
            "Legal",
        )
        ENVIRONMENTAL = "environmental", "Environmental"
        ORGANISATION_STRUCTURE = "organisationStructure", "Organisation Structure"
        HUMAN_RESOURCES = "humanResources", "Human resources"
        INTERNAL_PROCESSES = "internalProcesses", "Internal processes"
        FINANCIAL_CAPACITY = "financialCapacity", "Financial capacity"
        COMPANY_CULTURE = "companyCulture", "Company culture / communication"

    class Origin(models.TextChoices):
        UNDEFINED = "--", "Undefined"
        INTERNAL = "internal", "Internal"
        EXTERNAL = "external", "External"

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        ACTIVE = "active", _("Active")
        INACTIVE = "inactive", _("Inactive")

    auto_ref_id_prefix = "ISS"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    category = models.CharField(
        verbose_name=_("Category"),
        choices=Category.choices,
        max_length=32,
        default=Category.UNDEFINED,
        blank=True,
    )
    origin = models.CharField(
        verbose_name=_("Origin"),
        choices=Origin.choices,
        max_length=32,
        default=Origin.UNDEFINED,
        blank=True,
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))
    assets = models.ManyToManyField(
        Asset,
        blank=True,
        verbose_name="asset",
    )
    start_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Start date"),
    )
    expiration_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Expiration date"),
    )
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name=_("Status"),
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Issue")
        verbose_name_plural = _("Issues")


class OrganisationObjective(
    AutoRefIdMixin,
    NameDescriptionMixin,
    FolderMixin,
):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_PROGRESS = "in_progress", "In progress"
        ACHIEVED = "achieved", "Achieved"
        DEGRADED = "degraded", "Degraded"
        DEPRECATED = "deprecated", "Deprecated"

    class Health(models.TextChoices):
        UNDEFINED = "--", "Undefined"
        ON_TRACK = "on_track", "On track"
        AT_RISK = "at_risk", "At risk"
        OFF_TRACK = "off_track", "Off track"

    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))
    issues = models.ManyToManyField(
        OrganisationIssue,
        blank=True,
        verbose_name="issues",
        related_name="objectives",
    )
    assets = models.ManyToManyField(
        Asset,
        blank=True,
        verbose_name="asset",
        related_name="organisation_objectives",
    )
    tasks = models.ManyToManyField(
        "TaskTemplate",
        blank=True,
        verbose_name="Issue",
        related_name="objectives",
    )

    assigned_to = models.ManyToManyField(
        "core.Actor",
        verbose_name="Assigned to",
        related_name="assigned_organisation_objectives",
        blank=True,
    )
    auto_ref_id_prefix = "OBJ"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name=_("Status"),
    )
    health = models.CharField(
        max_length=100,
        choices=Health.choices,
        default=Health.UNDEFINED,
        verbose_name=_("Health"),
    )
    is_active = models.BooleanField(default=True, verbose_name=_("Is active"))
    start_date = models.DateField(blank=True, null=True, verbose_name=_("Start date"))
    eta = models.DateField(blank=True, null=True, verbose_name=_("ETA"))
    due_date = models.DateField(null=True, blank=True, verbose_name=_("Due date"))
    closing_date = models.DateField(
        blank=True, null=True, verbose_name=_("Closing date")
    )
    metrics = models.ManyToManyField(
        "metrology.MetricInstance",
        verbose_name="Tracking metrics",
        blank=True,
        related_name="organisation_objectives",
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Objective")
        verbose_name_plural = _("Objectives")


class PolicyManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(category="policy")

    def create(self, *args, **kwargs):
        kwargs["category"] = "policy"  # Ensure category is always "policy"
        return super().create(*args, **kwargs)


class Policy(AppliedControl):
    class Meta:
        proxy = True
        verbose_name = _("Policy")
        verbose_name_plural = _("Policies")

    objects = PolicyManager()  # Use the custom manager

    def save(self, *args, **kwargs):
        self.category = "policy"
        super(Policy, self).save(*args, **kwargs)


class Vulnerability(
    AutoRefIdMixin,
    NameDescriptionMixin,
    ETADueDateMixin,
    FolderMixin,
    FilteringLabelMixin,
):
    class Status(models.TextChoices):
        UNDEFINED = "--", _("Undefined")
        POTENTIAL = "potential", _("Potential")
        EXPLOITABLE = "exploitable", _("Exploitable")
        MITIGATED = "mitigated", _("Mitigated")
        FIXED = "fixed", _("Fixed")
        NOTEXPLOITABLE = "not_exploitable", _("Not exploitable")
        UNAFFECTED = "unaffected", _("Unaffected")

    # Statuses that close a vulnerability: no SLA clock, and reaching one fills in
    # an empty remediation date.
    RESOLVED_STATUSES = frozenset(
        {Status.MITIGATED, Status.FIXED, Status.NOTEXPLOITABLE, Status.UNAFFECTED}
    )

    auto_ref_id_prefix = "VUL"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.UNDEFINED,
        verbose_name=_("Status"),
    )
    severity = models.SmallIntegerField(
        verbose_name="Severity", choices=Severity.choices, default=Severity.UNDEFINED
    )
    owner = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Owner"),
        related_name="vulnerabilities",
    )
    applied_controls = models.ManyToManyField(
        AppliedControl,
        blank=True,
        verbose_name=_("Applied controls"),
        related_name="vulnerabilities",
    )
    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        verbose_name=_("Evidences"),
        related_name="vulnerabilities",
    )
    assets = models.ManyToManyField(
        Asset,
        blank=True,
        verbose_name=_("Assets"),
        related_name="vulnerabilities",
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="vulnerabilities",
    )
    security_advisories = models.ManyToManyField(
        "sec_intel.SecurityAdvisory",
        blank=True,
        verbose_name=_("Security advisories"),
        related_name="vulnerabilities",
    )
    cwes = models.ManyToManyField(
        "sec_intel.CWE",
        blank=True,
        verbose_name=_("CWEs"),
        related_name="vulnerabilities",
    )
    detected_at = models.DateField(
        null=True, blank=True, verbose_name=_("Detection date")
    )
    published_date = models.DateField(
        null=True, blank=True, verbose_name=_("Publication date")
    )
    remediated_at = models.DateField(
        null=True, blank=True, verbose_name=_("Remediation date")
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))

    fields_to_check = ["ref_id", "name"]

    def save(self, *args, **kwargs):
        from datetime import date

        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            update_fields = set(update_fields)

        is_new = self._state.adding
        severity_changed = False
        was_resolved = False
        if not is_new:
            old = (
                Vulnerability.objects.filter(pk=self.pk)
                .values("severity", "status")
                .first()
            )
            if old and old["severity"] != self.severity:
                severity_changed = True
            was_resolved = bool(old) and old["status"] in self.RESOLVED_STATUSES
        # The remediation date is the user's: when the status becomes resolved
        # without one, it is today; it is never cleared, reopening included.
        if (
            self.status in self.RESOLVED_STATUSES
            and not was_resolved
            and not self.remediated_at
        ):
            self.remediated_at = date.today()
            if update_fields is not None:
                update_fields.add("remediated_at")
        sla_policy = (
            self.get_active_sla_policy() if is_new or severity_changed else None
        )
        # Default detected_at to today on creation, when an SLA applies
        if is_new and not self.detected_at and sla_policy is not None:
            self.detected_at = date.today()
            if update_fields is not None:
                update_fields.add("detected_at")
        # Auto-apply SLA only when due_date is empty. Explicit user values
        # (from the wizard or manual input) are preserved; the bulk
        # refresh-due-dates action is the sole path that overrides them.
        if (is_new or severity_changed) and not self.due_date:
            self._apply_sla_policy(sla_policy)
            if update_fields is not None:
                update_fields.add("due_date")
        if update_fields is not None:
            kwargs["update_fields"] = list(update_fields)
        super().save(*args, **kwargs)

    @staticmethod
    def get_active_sla_policy():
        """The vulnerability SLA policy, or None when no SLA applies: the
        vulnerability_sla feature flag is off, or no policy is configured."""
        from global_settings.models import GlobalSettings
        from global_settings.utils import ff_is_enabled

        if not ff_is_enabled("vulnerability_sla"):
            return None
        sla_settings = GlobalSettings.objects.filter(name="vulnerability-sla").first()
        sla_policy = sla_settings.value if sla_settings is not None else None
        if not isinstance(sla_policy, dict) or not sla_policy:
            return None
        return sla_policy

    def _apply_sla_policy(self, sla_policy):
        from datetime import date, timedelta

        if sla_policy is None:
            return
        sla_anchor = sla_policy.get("sla_anchor", "detected_at")
        severity_label = self.get_severity_display()
        days = sla_policy.get(severity_label)
        if days is not None:
            if sla_anchor == "published_date" and self.published_date:
                anchor = self.published_date
            else:
                anchor = self.detected_at or date.today()
            self.due_date = anchor + timedelta(days=int(days))

    # SLA states, most urgent first; the order ranks the SLA column.
    SLA_STATES = ("overdue", "today", "caution", "on track", "excepted", "resolved")
    SLA_STATE_COLORS = {
        "overdue": "#f87171",
        "today": "#f97316",
        "caution": "#fbbf24",
        "on track": "#93c5fd",
        "excepted": "#c4b5fd",
        "resolved": "#86efac",
    }

    @classmethod
    def sla_state_annotations(cls, today=None) -> dict:
        """The SLA state as query expressions, so lists show, filter and sort it from
        one definition: sla_state (a name of SLA_STATES, or None without a due date),
        sla_rank (its position in SLA_STATES) and sla_until (when the exception that
        makes it "excepted" ends; None when open-ended)."""
        from datetime import timedelta

        today = today or date.today()
        # An approved exception that hasn't expired takes it off the clock.
        active_exceptions = SecurityException.objects.filter(
            vulnerabilities=OuterRef("pk"),
            status=SecurityException.Status.APPROVED,
        ).filter(Q(expiration_date__isnull=True) | Q(expiration_date__gte=today))

        # Caution: less than half of the severity's SLA window left. In whole days,
        # remaining < days / 2 means a due date before today + ceil(days / 2).
        caution = None
        sla_policy = cls.get_active_sla_policy() or {}
        for severity, label in Severity.choices:
            try:
                days = int(sla_policy.get(label, 0)) or None
            except TypeError, ValueError:
                days = None
            if days:
                late = Q(
                    severity=severity,
                    due_date__lt=today + timedelta(days=math.ceil(days / 2)),
                )
                caution = late if caution is None else caution | late

        conditions = [
            (Q(status__in=cls.RESOLVED_STATUSES), "resolved"),
            (Exists(active_exceptions), "excepted"),
            (Q(due_date__isnull=True), None),
            (Q(due_date__lt=today), "overdue"),
            (Q(due_date=today), "today"),
        ]
        if caution is not None:
            conditions.append((caution, "caution"))

        def case(value_of, default, output_field):
            return models.Case(
                *(
                    models.When(condition, then=Value(value_of(state)))
                    for condition, state in conditions
                ),
                default=Value(default),
                output_field=output_field,
            )

        return {
            "sla_state": case(lambda s: s, "on track", models.CharField()),
            "sla_rank": case(
                lambda s: None if s is None else cls.SLA_STATES.index(s),
                cls.SLA_STATES.index("on track"),
                models.IntegerField(),
            ),
            "sla_until": models.Case(
                models.When(
                    Exists(active_exceptions.filter(expiration_date__isnull=True)),
                    then=Value(None),
                ),
                default=Subquery(
                    active_exceptions.order_by("-expiration_date").values(
                        "expiration_date"
                    )[:1]
                ),
                output_field=models.DateField(),
            ),
        }

    @classmethod
    def overdue_q(cls):
        """Q filter for the "overdue" SLA state on querysets without the
        annotations: due date passed, neither resolved nor excepted."""
        return Q(
            pk__in=cls.objects.alias(**cls.sla_state_annotations())
            .filter(sla_state="overdue")
            .values("pk")
        )


# historical data
class HistoricalMetric(models.Model):
    date = models.DateField(verbose_name=_("Date"), db_index=True)
    data = models.JSONField(verbose_name=_("Historical Data"))
    model = models.TextField(verbose_name=_("Model"), db_index=True)
    object_id = models.UUIDField(verbose_name=_("Object ID"), db_index=True)
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated at"))

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    class Meta:
        unique_together = ("model", "object_id", "date")
        indexes = [
            models.Index(fields=["model", "object_id", "date"]),
            models.Index(fields=["date", "model"]),
        ]

    @classmethod
    def update_daily_metric(cls, model, object_id, data):
        """
        Upsert method to update or create a daily metric. Should be generic enough for other metrics.
        """
        return cls.objects.update_or_create(
            model=model,
            object_id=object_id,
            date=now().date(),
            defaults={"data": data},
        )
