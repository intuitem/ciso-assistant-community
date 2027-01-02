import json
import re

from pathlib import Path


from django.core.exceptions import ValidationError
from django.core.validators import (
    MaxValueValidator,
    RegexValidator,
)
from django.db import models
from django.db.models import Q, Exists
from django.db.models.query import QuerySet
from django.forms.models import model_to_dict
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from iam.models import Folder, FolderMixin, User

from library.helpers import (
    update_translations_as_string,
    update_translations_in_object,
)

from core.quick_form_scoring import (
    normalize_form_aggregation,
    score_bounds,
)

from ..base_models import (
    AbstractBaseModel,
    NameDescriptionMixin,
    _general_settings,
)
from ..validators import (
    validate_file_name,
    validate_file_size,
)
from .base import (
    FilteringLabelMixin,
    I18nObjectMixin,
    ReferentialObjectMixin,
    _translate_questions,
)
from .library import LoadedLibrary


from typing import TYPE_CHECKING

if TYPE_CHECKING:  # annotation-only names from modules loaded later
    from .domain import AppliedControl


class ObjectClassification(NameDescriptionMixin, FolderMixin):
    DEFAULT_TLP_LEVELS = [
        {
            "abbreviation": "CLEAR",
            "name": "clear",
            "rank": 0,
            "hexcolor": "#FFFFFF",
            "translations": {"fr": {"name": "clair"}},
        },
        {
            "abbreviation": "GREEN",
            "name": "green",
            "rank": 1,
            "hexcolor": "#33FF00",
            "translations": {"fr": {"name": "vert"}},
        },
        {
            "abbreviation": "AMBER",
            "name": "amber",
            "rank": 2,
            "hexcolor": "#FFC000",
            "translations": {"fr": {"name": "orange"}},
        },
        {
            "abbreviation": "AMBER+STRICT",
            "name": "amber_strict",
            "rank": 3,
            "hexcolor": "#FFC000",
            "translations": {"fr": {"name": "orange+strict"}},
        },
        {
            "abbreviation": "RED",
            "name": "red",
            "rank": 4,
            "hexcolor": "#FF2B2B",
            "translations": {"fr": {"name": "rouge"}},
        },
    ]

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    builtin = models.BooleanField(default=False, verbose_name=_("Built-in"))
    is_visible = models.BooleanField(default=True, verbose_name=_("Is Visible"))
    translations = models.JSONField(
        default=dict, blank=True, null=True, verbose_name=_("Translations")
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Object classification")
        verbose_name_plural = _("Object classifications")

    @classmethod
    def create_default_classifications(cls):
        # is_visible is user-controlled: set on insert only, never on re-seed.
        tlp, _ = cls.objects.update_or_create(
            ref_id="TLP",
            defaults={
                "name": "TLP",
                "description": "Traffic Light Protocol",
                "builtin": True,
                "translations": {
                    "fr": {
                        "name": "TLP",
                        "description": "Protocole des feux de circulation",
                    }
                },
            },
            create_defaults={
                "name": "TLP",
                "description": "Traffic Light Protocol",
                "builtin": True,
                "is_visible": True,
                "translations": {
                    "fr": {
                        "name": "TLP",
                        "description": "Protocole des feux de circulation",
                    }
                },
            },
        )
        for level in cls.DEFAULT_TLP_LEVELS:
            ClassificationLevel.objects.update_or_create(
                object_classification=tlp,
                abbreviation=level["abbreviation"],
                defaults={**level, "builtin": True},
            )


class ClassificationLevel(NameDescriptionMixin, FolderMixin):
    object_classification = models.ForeignKey(
        ObjectClassification,
        on_delete=models.CASCADE,
        related_name="levels",
        verbose_name=_("Object classification"),
    )
    rank = models.PositiveIntegerField(default=0, verbose_name=_("Rank"))
    hexcolor = models.CharField(
        max_length=9, blank=True, default="", verbose_name=_("Color")
    )
    abbreviation = models.CharField(
        max_length=50, blank=True, default="", verbose_name=_("Abbreviation")
    )
    builtin = models.BooleanField(default=False, verbose_name=_("Built-in"))
    is_visible = models.BooleanField(default=True, verbose_name=_("Is Visible"))
    translations = models.JSONField(
        default=dict, blank=True, null=True, verbose_name=_("Translations")
    )

    fields_to_check = ["abbreviation", "object_classification"]

    class Meta:
        ordering = ["object_classification", "rank"]
        verbose_name = _("Classification level")
        verbose_name_plural = _("Classification levels")

    folder_from = "object_classification"

    def save(self, *args, **kwargs):
        if self.object_classification_id:
            self.folder = self.object_classification.folder
        super().save(*args, **kwargs)

    def __str__(self):
        return self.abbreviation or self.name

    @property
    def label(self):
        t = (self.translations or {}).get(get_language(), {})
        return t.get("name") or self.abbreviation or self.name


class Terminology(NameDescriptionMixin, FolderMixin):
    """
    Model to store custom terminology for the application
    """

    class FieldPath(models.TextChoices):
        ROTO_RISK_ORIGIN = "ro_to.risk_origin", "ro_to/risk_origin"
        ROTO_TARGET_OBJECTIVE_CATEGORY = (
            "ro_to.target_objective_category",
            "ro_to/target_objective_category",
        )
        QUALIFICATIONS = "qualifications", "qualifications"
        ACCREDITATION_STATUS = "accreditation.status", "accreditationStatus"
        ACCREDITATION_CATEGORY = "accreditation.category", "accreditationCategory"
        ENTITY_RELATIONSHIP = "entity.relationship", "entityRelationship"
        METRIC_UNIT = "metric_definition.unit", "metricUnit"
        PROJECT_STATUS = "project.status", "projectStatus"
        PROJECT_HEALTH = "project.health", "projectHealth"
        PROCESSING_NATURE = "processing.nature", "processingNature"
        PERSONAL_DATA_CATEGORY = "personal_data.category", "personalDataCategory"
        ENTITY_SCORE_PROVIDER = "entity_score.provider", "entityScoreProvider"
        ASSET_LIFECYCLE_STAGE = "asset.lifecycle_stage", "assetLifecycleStage"
        ASSET_SECURITY_TIER = "asset.security_tier", "assetSecurityTier"

    DEFAULT_ROTO_RISK_ORIGINS = [
        {
            "name": "state",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "organized_crime",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "terrorist",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "activist",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "competitor",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "amateur",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "avenger",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "pathological",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "other",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
    ]

    # Categories of target objectives from EBIOS RM fiche méthode 4.
    DEFAULT_ROTO_TARGET_OBJECTIVE_CATEGORIES = [
        {
            "name": "espionage",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "strategic_prepositioning",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "influence",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "operational_disruption",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "lucrative",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "challenge_and_amusement",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
    ]

    DEFAULT_QUALIFICATIONS = [
        {
            "name": "confidentiality",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "integrity",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "availability",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "proof",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "authenticity",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "privacy",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "safety",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "reputation",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "operational",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "legal",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "financial",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "governance",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "missions_and_organizational_services",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "human",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "material",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "environmental",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "image",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "trust",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
    ]

    DEFAULT_ACCREDITATION_STATUS = [
        {
            "name": "draft",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
        {
            "name": "in_progress",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
        {
            "name": "accredited",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
        {
            "name": "not_accredited",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
        {
            "name": "obsolete",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
    ]

    DEFAULT_ACCREDITATION_CATEGORY = [
        {
            "name": "accreditation_simplified",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "accreditation_elaborated",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "accreditation_advanced",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "accreditation_sensitive",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "accreditation_restricted",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "other",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
    ]

    DEFAULT_PROJECT_STATUSES = [
        {
            "name": "draft",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "initiated",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "planning",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "in_progress",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "on_hold",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "closing",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "closed",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "cancelled",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
    ]

    DEFAULT_PROJECT_HEALTH = [
        {
            "name": "green",
            "builtin": True,
            "field_path": FieldPath.PROJECT_HEALTH,
            "is_visible": True,
        },
        {
            "name": "amber",
            "builtin": True,
            "field_path": FieldPath.PROJECT_HEALTH,
            "is_visible": True,
        },
        {
            "name": "red",
            "builtin": True,
            "field_path": FieldPath.PROJECT_HEALTH,
            "is_visible": True,
        },
    ]

    DEFAULT_ENTITY_RELATIONSHIPS = [
        {
            "name": "regulatory_authority",
            "translations": {"fr": "autorité de régulation"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "partner",
            "translations": {"fr": "partenaire"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "accreditation_authority",
            "translations": {"fr": "autorité d’homologation"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "client",
            "translations": {"fr": "client"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "supplier",
            "translations": {"fr": "fournisseur"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "contractor",
            "translations": {"fr": "prestataire"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "other",
            "translations": {"fr": "autre"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
    ]

    DEFAULT_ASSET_LIFECYCLE_STAGES = [
        {
            "name": "planned",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "implementing",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "active",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "phasing_out",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "retired",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "archived",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
    ]

    # Most critical first: `order` ranks the tiers.
    DEFAULT_ASSET_SECURITY_TIERS = [
        {
            "name": "critical",
            "builtin": True,
            "field_path": FieldPath.ASSET_SECURITY_TIER,
            "is_visible": True,
        },
        {
            "name": "important",
            "builtin": True,
            "field_path": FieldPath.ASSET_SECURITY_TIER,
            "is_visible": True,
        },
        {
            "name": "standard",
            "builtin": True,
            "field_path": FieldPath.ASSET_SECURITY_TIER,
            "is_visible": True,
        },
    ]

    DEFAULT_ENTITY_SCORE_PROVIDERS = [
        {
            "name": "SecurityScorecard",
            "builtin": True,
            "field_path": FieldPath.ENTITY_SCORE_PROVIDER,
            "is_visible": True,
        },
        {
            "name": "CyberVadis",
            "builtin": True,
            "field_path": FieldPath.ENTITY_SCORE_PROVIDER,
            "is_visible": True,
        },
        {
            "name": "Bitsight",
            "builtin": True,
            "field_path": FieldPath.ENTITY_SCORE_PROVIDER,
            "is_visible": True,
        },
        {
            "name": "EcoVadis",
            "builtin": True,
            "field_path": FieldPath.ENTITY_SCORE_PROVIDER,
            "is_visible": True,
        },
    ]

    DEFAULT_METRIC_UNITS = [
        {
            "name": "count",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "nombre"},
                "hu": {"name": "darabszám"},
            },
        },
        {
            "name": "users",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "utilisateurs"},
                "hu": {"name": "felhasználó"},
            },
        },
        {
            "name": "bytes",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "octets"},
                "hu": {"name": "bájt"},
            },
        },
        {
            "name": "percentage",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "pourcentage"},
                "hu": {"name": "százalék"},
            },
        },
        {
            "name": "score",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "score"},
                "hu": {"name": "pontszám"},
            },
        },
        {
            "name": "days",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "jours"},
                "hu": {"name": "nap"},
            },
        },
        {
            "name": "hours",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "heures"},
                "hu": {"name": "óra"},
            },
        },
        {
            "name": "events per second",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "événements par seconde"},
                "hu": {"name": "esemény másodpercenként"},
            },
        },
    ]
    field_path = models.CharField(
        max_length=100,
        verbose_name=_("Field path"),
        choices=FieldPath.choices,
    )
    builtin = models.BooleanField(
        default=False,
        verbose_name=_("Built-in"),
        help_text=_("Indicates if the terminology is built-in and cannot be modified"),
    )
    is_visible = models.BooleanField(
        default=True,
        verbose_name=_("Is Visible"),
        help_text=_("Indicates if the terminology is visible in the UI"),
    )
    translations = models.JSONField(
        default=dict,
        blank=True,
        null=True,
        verbose_name=_("Translations"),
        help_text=_("JSON field to store translations for different languages"),
    )
    # Vocabularies that are only listed get one neutral tint.
    NEUTRAL_HEXCOLOR = "#e5e7eb"
    hexcolor = models.CharField(
        max_length=7,
        blank=True,
        default=NEUTRAL_HEXCOLOR,
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$")],
        verbose_name=_("Color"),
    )
    order = models.PositiveIntegerField(default=0, verbose_name=_("Order"))

    fields_to_check = ["name", "field_path"]

    # Mirrored in migration 0212: update both together.
    DEFAULT_HEXCOLORS = {
        FieldPath.PROJECT_STATUS: {
            "draft": "#e5e7eb",
            "initiated": "#bfdbfe",
            "planning": "#a5b4fc",
            "in_progress": "#93c5fd",
            "on_hold": "#fcd34d",
            "closing": "#d8b4fe",
            "closed": "#86efac",
            "cancelled": "#fca5a5",
        },
        FieldPath.PROJECT_HEALTH: {
            "green": "#86efac",
            "amber": "#fcd34d",
            "red": "#fca5a5",
        },
        FieldPath.ACCREDITATION_STATUS: {
            "draft": "#e5e7eb",
            "in_progress": "#93c5fd",
            "accredited": "#86efac",
            "not_accredited": "#fca5a5",
            "obsolete": "#fdba74",
        },
        FieldPath.ACCREDITATION_CATEGORY: {
            "accreditation_simplified": "#7dd3fc",
            "accreditation_elaborated": "#93c5fd",
            "accreditation_advanced": "#a5b4fc",
            "accreditation_sensitive": "#fcd34d",
            "accreditation_restricted": "#fca5a5",
            "other": "#e5e7eb",
        },
        FieldPath.ASSET_SECURITY_TIER: {
            "critical": "#fca5a5",
            "important": "#fcd34d",
            "standard": "#86efac",
        },
    }
    # Owned by the organisation once seeded: set on insert, never on update.
    USER_OWNED_FIELDS = {"is_visible", "hexcolor", "order"}

    class Meta:
        ordering = ["field_path", "order", "name"]

    @classmethod
    def default_hexcolor(cls, field_path: str, name: str) -> str:
        colors = cls.DEFAULT_HEXCOLORS.get(field_path)
        if colors is not None:
            return colors.get(name, cls.NEUTRAL_HEXCOLOR)
        return cls.NEUTRAL_HEXCOLOR

    @classmethod
    def next_order(cls, field_path: str) -> int:
        top = cls.objects.filter(field_path=field_path).aggregate(
            top=models.Max("order")
        )["top"]
        return (top or 0) + 1

    @classmethod
    def _seed_defaults(cls, items):
        for item in items:
            seeded = {
                "order": cls.next_order(item["field_path"]),
                "hexcolor": cls.default_hexcolor(item["field_path"], item["name"]),
                **item,
            }
            cls.objects.update_or_create(
                name=item["name"],
                field_path=item["field_path"],
                defaults={
                    k: v for k, v in item.items() if k not in cls.USER_OWNED_FIELDS
                },
                create_defaults=seeded,
            )

    @classmethod
    def create_default_roto_risk_origins(cls):
        cls._seed_defaults(cls.DEFAULT_ROTO_RISK_ORIGINS)

    @classmethod
    def create_default_roto_target_objective_categories(cls):
        cls._seed_defaults(cls.DEFAULT_ROTO_TARGET_OBJECTIVE_CATEGORIES)

    @classmethod
    def create_default_qualifications(cls):
        # Same labels as frontend/messages, minus those two terms share in a language.
        translations = json.loads(
            (
                Path(__file__).parent.parent / "qualification_translations.json"
            ).read_text(encoding="utf-8")
        )
        cls._seed_defaults(
            {**item, "translations": translations[item["name"]]}
            for item in cls.DEFAULT_QUALIFICATIONS
        )

    @classmethod
    def create_default_accreditations_status(cls):
        cls._seed_defaults(cls.DEFAULT_ACCREDITATION_STATUS)

    @classmethod
    def create_default_accreditations_category(cls):
        cls._seed_defaults(cls.DEFAULT_ACCREDITATION_CATEGORY)

    @classmethod
    def create_default_project_statuses(cls):
        cls._seed_defaults(cls.DEFAULT_PROJECT_STATUSES)

    @classmethod
    def create_default_project_health(cls):
        cls._seed_defaults(cls.DEFAULT_PROJECT_HEALTH)

    @classmethod
    def create_default_entity_relationships(cls):
        cls._seed_defaults(cls.DEFAULT_ENTITY_RELATIONSHIPS)

    @classmethod
    def create_default_entity_score_providers(cls):
        cls._seed_defaults(cls.DEFAULT_ENTITY_SCORE_PROVIDERS)

    @classmethod
    def create_default_asset_lifecycle_stages(cls):
        cls._seed_defaults(cls.DEFAULT_ASSET_LIFECYCLE_STAGES)

    @classmethod
    def create_default_asset_security_tiers(cls):
        cls._seed_defaults(cls.DEFAULT_ASSET_SECURITY_TIERS)

    @classmethod
    def create_default_metric_units(cls):
        cls._seed_defaults(cls.DEFAULT_METRIC_UNITS)

    @staticmethod
    def _display(value: str) -> str:
        """Capitalize lowercase terms; leave names carrying their own casing alone."""
        return value if any(c.isupper() for c in value) else value.capitalize()

    @property
    def get_name_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale_translation = translations.get(get_language(), {})
        if isinstance(locale_translation, dict):
            locale_translation = locale_translation.get("name", "")
        return self._display(locale_translation or self.name)

    def __str__(self) -> str:
        return self._display(self.get_name_translated or self.name)

    def save(self, *args, **kwargs):
        # New values without an explicit rank go last in their field.
        if self._state.adding and not self.order:
            self.order = self.next_order(self.field_path)
        super().save(*args, **kwargs)


class Threat(
    ReferentialObjectMixin,
    I18nObjectMixin,
    FilteringLabelMixin,
):
    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="threats",
    )

    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name = _("Threat")
        verbose_name_plural = _("Threats")

    def is_deletable(self) -> bool:
        """
        Returns True if the framework can be deleted
        """
        if self.requirements.exists():
            return False
        return True

    @property
    def frameworks(self):
        return Framework.objects.filter(requirement__threats=self).distinct()

    def __str__(self):
        return self.name


class ReferenceControl(ReferentialObjectMixin, I18nObjectMixin, FilteringLabelMixin):
    CATEGORY = [
        ("policy", _("Policy")),
        ("process", _("Process")),
        ("technical", _("Technical")),
        ("physical", _("Physical")),
        ("procedure", _("Procedure")),
    ]

    CSF_FUNCTION = [
        ("govern", _("Govern")),
        ("identify", _("Identify")),
        ("protect", _("Protect")),
        ("detect", _("Detect")),
        ("respond", _("Respond")),
        ("recover", _("Recover")),
    ]

    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reference_controls",
    )
    category = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        choices=CATEGORY,
        verbose_name=_("Category"),
    )
    csf_function = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        choices=CSF_FUNCTION,
        verbose_name=_("CSF Function"),
    )
    typical_evidence = models.JSONField(
        verbose_name=_("Typical evidence"), null=True, blank=True
    )

    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name = _("Reference control")
        verbose_name_plural = _("Reference controls")

    def is_deletable(self) -> bool:
        """
        Returns True if the framework can be deleted
        """
        if self.requirements.exists() or self.appliedcontrol_set.exists():
            return False
        return True

    @property
    def frameworks(self):
        return Framework.objects.filter(requirement__reference_controls=self).distinct()

    def get_unsynced_applied_controls_queryset(self) -> QuerySet[AppliedControl]:
        """Return a `QuerySet` selecting all `AppliedControl` objects linked to this `ReferenceControl` which are not currently synced to it."""

        unsynced_applied_controls_query = self.appliedcontrol_set.exclude(
            csf_function=self.csf_function,
            category=self.category,
        )
        return unsynced_applied_controls_query


class RiskMatrix(ReferentialObjectMixin, I18nObjectMixin):
    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="risk_matrices",
    )

    json_definition = models.JSONField(
        verbose_name=_("JSON definition"),
        help_text=_(
            "JSON definition of the risk matrix. \
        See the documentation for more information."
        ),
        default=dict,
    )
    is_enabled = models.BooleanField(
        _("enabled"),
        default=True,
        help_text=_(
            "If the risk matrix is set as disabled, it will not be available for selection for new risk assessments."
        ),
    )

    class Meta(ReferentialObjectMixin.Meta, I18nObjectMixin.Meta):
        # Explicit MRO for the parents' (abstract-only) Meta classes; no
        # options of its own.
        pass

    @property
    def is_used(self) -> bool:
        from .assessments import RiskAssessment

        return RiskAssessment.objects.filter(risk_matrix=self).exists()

    @property
    def risk_assessments(self) -> list:
        from .assessments import RiskAssessment

        return RiskAssessment.objects.filter(risk_matrix=self)

    @property
    def perimeters(self) -> list:
        from .domain import Perimeter

        return Perimeter.objects.filter(riskassessment__risk_matrix=self).distinct()

    def parse_json(self) -> dict:
        return self.json_definition

    def parse_json_translated(self) -> dict:
        return update_translations_in_object(self.json_definition)

    @property
    def grid(self) -> list[list]:
        risk_matrix = self.parse_json()
        grid = []
        for row in risk_matrix["grid"]:
            grid.append([item for item in row])
        return grid

    @property
    def probability(self) -> list:
        risk_matrix = self.parse_json()
        return risk_matrix["probability"]

    @property
    def impact(self) -> list:
        risk_matrix = self.parse_json()
        return risk_matrix["impact"]

    @property
    def risk(self) -> list:
        risk_matrix = self.parse_json()
        return risk_matrix["risk"]

    @property
    def strength_of_knowledge(self):
        risk_matrix = self.parse_json()
        return risk_matrix.get("strength_of_knowledge")

    def render_grid_as_colors(self):
        risk_matrix = self.parse_json()
        raw_grid = risk_matrix["grid"]
        populated_grid = [[risk_matrix["risk"][i] for i in row] for row in raw_grid]
        return populated_grid

    def render_transposed_grid_as_colors(self):
        """Return the transposed version of the grid given by the render_grid_as_colors method."""
        grid = self.render_grid_as_colors()
        transposed_grid = [list(x) for x in zip(*grid)]
        return transposed_grid

    @property
    def get_json_translated(self):
        # Why "fr" ?
        return update_translations_as_string(self.json_definition, "fr")

    def __str__(self) -> str:
        return self.get_name_translated


class Framework(ReferentialObjectMixin, I18nObjectMixin):
    # JSON fields holding per-language text, mapped to their translated
    # accessor: FieldsRelatedField serves the accessor's output instead of the
    # raw value, so a payload nesting the framework follows the request language.
    translated_fields = {
        "implementation_groups_definition": "get_implementation_groups_definition_translated",
    }

    class ResultAggregation(models.TextChoices):
        PER_ANSWER = "per_answer", _("Per answer")
        TIERED_ALL = "tiered_all", _("Tiered, all statements of a tier must hold")

    min_score = models.IntegerField(default=0, verbose_name=_("Minimum score"))
    max_score = models.IntegerField(default=100, verbose_name=_("Maximum score"))
    result_aggregation = models.CharField(
        max_length=20,
        choices=ResultAggregation.choices,
        default=ResultAggregation.PER_ANSWER,
        verbose_name=_("Result aggregation"),
        help_text=_(
            "How questionnaire answers combine into a requirement result. "
            "'per_answer' lets each answer stand on its own, so answers that "
            "disagree land on partially compliant; 'tiered_all' groups the "
            "statements into tiers and awards a tier only when all of it holds."
        ),
    )
    scores_definition = models.JSONField(
        blank=True, null=True, verbose_name=_("Score definition")
    )
    implementation_groups_definition = models.JSONField(
        blank=True, null=True, verbose_name=_("Implementation groups definition")
    )
    outcomes_definition = models.JSONField(
        default=list, blank=True, verbose_name=_("Outcomes definition")
    )
    field_visibility = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Field visibility"),
        help_text=_(
            "Per-field visibility template seeded into new CAs: "
            "{field_name: {role: 'edit' | 'read' | 'hidden'}}."
        ),
    )
    score_scale_locked = models.BooleanField(
        default=False,
        verbose_name=_("Score scale locked"),
        help_text=_("The standard defines the score scale: audits cannot change it."),
    )
    score_calculation_method = models.CharField(
        max_length=30,
        default="average",
        verbose_name=_("Score calculation method"),
        help_text=_("Calculation method proposed for new audits."),
    )
    anchor_na_to_target = models.BooleanField(
        default=False,
        verbose_name=_("Anchor N/A to target score"),
        help_text=_(
            "New audits count not applicable requirements as the target score."
        ),
    )
    target_score = models.FloatField(
        null=True,
        blank=True,
        verbose_name=_("Target score"),
        help_text=_(
            "Target score proposed for new audits, on the framework scale. "
            "Implementation groups can override it."
        ),
    )
    urn_namespace = models.CharField(
        max_length=50,
        default="custom",
        verbose_name=_("URN namespace"),
        help_text=_("Organization identifier used in the URN prefix."),
    )
    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="frameworks",
    )

    class Meta:
        verbose_name = _("Framework")
        verbose_name_plural = _("Frameworks")

    def get_implementation_groups_definition_translated(self):
        import copy

        return update_translations_in_object(
            copy.deepcopy(self.implementation_groups_definition or [])
        )

    def is_deletable(self) -> bool:
        """
        Returns True if the framework can be deleted
        """
        if self.compliance_assessment_set.exists():
            return False
        return True

    @property
    def library_entry(self):
        res = {}
        requirement_nodes = self.get_requirement_nodes()
        if requirement_nodes:
            res["requirement_nodes"] = requirement_nodes

        return res

    @property
    def reference_controls(self):
        _reference_controls = ReferenceControl.objects.filter(
            requirements__framework=self
        ).distinct()
        reference_controls = []
        for control in _reference_controls:
            reference_controls.append(
                {"str": control.display_long, "urn": control.urn, "id": control.id}
            )
        return reference_controls

    @property
    def has_update(self) -> bool:
        if self.library is None:
            return False
        return self.library.has_update

    def get_requirement_nodes(self):
        # Prefetch related objects if they exist to reduce database queries.
        # Adjust prefetch_related paths according to your model relationships.
        nodes_queryset = self.requirement_nodes.prefetch_related(
            "threats", "reference_controls"
        )
        if nodes_queryset.exists():
            return [self.process_node(node) for node in nodes_queryset]
        return []

    def process_node(self, node):
        # Convert the node to dict and process threats and security functions.
        node_dict = model_to_dict(node)
        if node.threats.exists():
            node_dict["threats"] = [
                model_to_dict(threat) for threat in node.threats.all()
            ]
        if node.reference_controls.exists():
            node_dict["reference_controls"] = [
                model_to_dict(reference_control)
                for reference_control in node.reference_controls.all()
            ]
        return node_dict

    def is_dynamic(self) -> bool:
        if not hasattr(self, "_is_dynamic_cache"):
            self._is_dynamic_cache = (
                QuestionChoice.objects.filter(
                    question__requirement_node__framework=self,
                    select_implementation_groups__isnull=False,
                )
                .exclude(select_implementation_groups=[])
                .exists()
            )
        return self._is_dynamic_cache

    @staticmethod
    def scale_bound_querysets(framework):
        return (
            QuestionChoice.objects.filter(
                question__requirement_node__framework=framework,
                add_score__isnull=False,
            ),
            RequirementNode.objects.filter(framework=framework).filter(
                Q(min_score__isnull=False)
                | Q(max_score__isnull=False)
                | Q(scores_definition_ref__gt="")
            ),
        )

    @classmethod
    def scale_bound_q(cls, framework):
        """Boolean expression for annotating framework querysets (framework may
        be an OuterRef)."""
        choices, nodes = cls.scale_bound_querysets(framework)
        return Q(score_scale_locked=True) | Exists(choices) | Exists(nodes)

    @property
    def is_scale_bound(self) -> bool:
        return self.score_scale_locked or any(
            qs.exists() for qs in self.scale_bound_querysets(self)
        )

    @staticmethod
    def validate_result_aggregation(value):
        if value not in Framework.ResultAggregation.values:
            raise ValueError(
                f"invalid result_aggregation {value!r}: expected one of "
                f"{', '.join(Framework.ResultAggregation.values)}"
            )

    @staticmethod
    def validate_score_calculation_method(method):
        """A library may only declare a calculation method audits support."""
        from .assessments import ComplianceAssessment

        if method not in ComplianceAssessment.CalculationMethod.values:
            raise ValueError(
                f"invalid score_calculation_method {method!r}: expected one of "
                f"{', '.join(ComplianceAssessment.CalculationMethod.values)}"
            )

    @staticmethod
    def scoring_defaults_problem(
        *,
        min_score,
        max_score,
        anchor_na_to_target,
        target_score,
        implementation_groups_definition,
    ) -> tuple[str, str] | None:
        """(error key, detail) when audits would refuse what the framework
        proposes: N/A anchoring needs a target, implementation group targets fall
        back on the framework's, and every target lies on the framework scale."""
        group_targets = [
            (f"implementation group {group.get('ref_id')!r} target_score", target)
            for group in implementation_groups_definition or []
            if isinstance(group, dict)
            and (target := group.get("target_score")) is not None
        ]
        if target_score is None and (anchor_na_to_target or group_targets):
            return (
                "targetScoreRequired",
                "target_score is required with anchor_na_to_target or "
                "implementation group target scores",
            )
        for label, target in [("target_score", target_score), *group_targets]:
            if target is not None and not min_score <= target <= max_score:
                return (
                    "targetScoreOutOfRange",
                    f"{label} {target} is outside the framework scale "
                    f"{min_score}-{max_score}",
                )
        return None

    @staticmethod
    def validate_scoring_defaults(**scoring) -> None:
        """Library loading: fail loudly, with details for the library author."""
        if problem := Framework.scoring_defaults_problem(**scoring):
            raise ValueError(problem[1])

    @property
    def default_scoring(self) -> dict:
        """Scoring settings proposed when creating an audit on this framework.

        `target_score` is expressed on the framework's scale. Implementation
        groups can set their own `target_score`: with groups selected, the
        highest of their targets applies (a group without one counts as the
        framework's).
        """
        scoring = {"score_calculation_method": self.score_calculation_method}
        if self.anchor_na_to_target:
            scoring["anchor_na_to_target"] = True
        if self.target_score is not None:
            scoring["target_score"] = self.target_score
            by_group = {
                group["ref_id"]: group["target_score"]
                for group in self.implementation_groups_definition or []
                if group.get("target_score") is not None
            }
            if by_group:
                scoring["target_score_by_group"] = by_group
        return scoring

    def default_scoring_for(self, selected_implementation_groups) -> dict:
        """default_scoring resolved for an audit's implementation groups."""
        scoring = self.default_scoring
        by_group = scoring.pop("target_score_by_group", {})
        if selected_implementation_groups and "target_score" in scoring:
            scoring["target_score"] = max(
                by_group.get(group, scoring["target_score"])
                for group in selected_implementation_groups
            )
        return scoring

    def __str__(self) -> str:
        name = self.get_name_translated
        return f"{self.provider} - {name}" if self.provider else name


class RequirementNode(ReferentialObjectMixin, I18nObjectMixin):
    class Importance(models.TextChoices):
        MANDATORY = "mandatory", _("Mandatory")
        RECOMMENDED = "recommended", _("Recommended")
        NICE_TO_HAVE = "nice_to_have", _("Nice to have")
        UNDEFINED = "undefined", _("Undefined")

    class DisplayMode(models.TextChoices):
        DEFAULT = "default", _("Default")
        SPLASH = "splash", _("Splash screen")

    threats = models.ManyToManyField(
        "Threat",
        blank=True,
        verbose_name=_("Threats"),
        related_name="requirements",
    )
    reference_controls = models.ManyToManyField(
        "ReferenceControl",
        blank=True,
        verbose_name=_("Reference controls"),
        related_name="requirements",
    )
    framework = models.ForeignKey(
        Framework,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name=_("Framework"),
        related_name="requirement_nodes",
    )
    parent_urn = models.CharField(
        max_length=255, null=True, blank=True, verbose_name=_("Parent URN")
    )
    order_id = models.IntegerField(null=True, verbose_name=_("Order ID"))
    implementation_groups = models.JSONField(
        null=True, verbose_name=_("Implementation groups")
    )
    assessable = models.BooleanField(null=False, verbose_name=_("Assessable"))
    typical_evidence = models.TextField(
        null=True, blank=True, verbose_name=_("Typical evidence")
    )
    evidence_required = models.BooleanField(
        default=False,
        verbose_name=_("Evidence required"),
        help_text=_(
            "When set, the requirement cannot be submitted without at least "
            "one evidence attached."
        ),
    )
    weight = models.IntegerField(default=1, verbose_name=_("Weight"))
    importance = models.CharField(
        max_length=20,
        choices=Importance.choices,
        default=Importance.UNDEFINED,
        verbose_name=_("Importance"),
    )
    display_mode = models.CharField(
        max_length=20,
        choices=DisplayMode.choices,
        default=DisplayMode.DEFAULT,
        verbose_name=_("Display mode"),
    )
    visibility_expression = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Visibility expression"),
        help_text=_(
            "CEL expression that must evaluate to true for this requirement "
            "to be visible in an assessment."
        ),
    )

    # Optional scale override from the ComplianceAssessment scale
    # which itself defaults to the Framework
    min_score = models.IntegerField(
        null=True, blank=True, verbose_name=_("Minimum score")
    )
    max_score = models.IntegerField(
        null=True, blank=True, verbose_name=_("Maximum score")
    )
    # Reference into the framework's scores_definition.alternatives registry
    # (resolved through the CA's copy at read time). Custom labels for a
    # requirement go through the registry — there's no inline override.
    scores_definition_ref = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        verbose_name=_("Scores definition reference"),
    )
    target_score = models.FloatField(
        null=True, blank=True, verbose_name=_("Target score")
    )

    @property
    def associated_reference_controls(self):
        _reference_controls = self.reference_controls.all()
        reference_controls = []
        for control in _reference_controls:
            reference_controls.append(
                {
                    "str": control.display_long,
                    "display_short": control.display_short,
                    "urn": control.urn,
                    "id": str(control.id),
                }
            )
        return reference_controls

    @property
    def associated_threats(self):
        _threats = self.threats.all()
        threats = []
        for control in _threats:
            threats.append(
                {"str": control.display_long, "urn": control.urn, "id": str(control.id)}
            )
        return threats

    @property
    def parent_requirement(self):
        parent = getattr(self, "_parent_requirement_obj", None)
        if parent is None and self.parent_urn:
            parent = RequirementNode.objects.filter(urn=self.parent_urn).first()
        if not parent:
            return None
        return {
            "str": parent.display_long,
            "urn": parent.urn,
            "id": parent.id,
            "ref_id": parent.ref_id,
            "name": parent.name,
            "description": parent.description,
        }

    @property
    def safe_display_str(self):
        if self.display_short:
            return self.display_short
        description = self.get_description_translated
        description = description.strip() if isinstance(description, str) else ""
        if description:
            return description if len(description) <= 80 else f"{description[:79]}…"
        return ":".join(self.urn.split(":")[5:])

    @property
    def get_typical_evidence_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale_translations = translations.get(get_language(), {})
        return locale_translations.get("typical_evidence", self.typical_evidence)

    @property
    def get_questions_translated(self) -> dict | None:
        return _translate_questions(self)

    def clean(self):
        """Validate the optional per-requirement scale override.

        Bounds are checked against the resolved scale (Node's own value when
        set, Framework value otherwise). scores_definition_ref must point at
        an existing entry in the framework's scores_definition.alternatives.
        """
        from django.core.exceptions import ValidationError

        super().clean()

        if self.framework is not None:
            fallback_min = self.framework.min_score
            fallback_max = self.framework.max_score
        else:
            fallback_min = fallback_max = None
        resolved_min = self.min_score if self.min_score is not None else fallback_min
        resolved_max = self.max_score if self.max_score is not None else fallback_max

        if (
            resolved_min is not None
            and resolved_max is not None
            and resolved_min >= resolved_max
        ):
            raise ValidationError(
                {"max_score": _("max_score must be strictly greater than min_score.")}
            )

        if self.scores_definition_ref:
            fw_sd = (
                self.framework.scores_definition
                if self.framework is not None
                and isinstance(self.framework.scores_definition, dict)
                else {}
            )
            alternatives = fw_sd.get("alternatives") or {}
            if self.scores_definition_ref not in alternatives:
                raise ValidationError(
                    {
                        "scores_definition_ref": _(
                            "scores_definition_ref '%(ref)s' does not exist "
                            "in the framework's alternatives."
                        )
                        % {"ref": self.scores_definition_ref}
                    }
                )
            # The referenced alternative must cover every integer in the
            # resolved range; otherwise the labels would be displayed against
            # scores outside the alternative's domain.
            if resolved_min is not None and resolved_max is not None:
                entries = alternatives[self.scores_definition_ref]
                covered = {
                    entry.get("score")
                    for entry in entries
                    if isinstance(entry, dict) and entry.get("score") is not None
                }
                required = set(range(resolved_min, resolved_max + 1))
                if not required.issubset(covered):
                    raise ValidationError(
                        {
                            "scores_definition_ref": _(
                                "Alternative '%(ref)s' does not cover the "
                                "requirement's effective range [%(min)s, %(max)s]."
                            )
                            % {
                                "ref": self.scores_definition_ref,
                                "min": resolved_min,
                                "max": resolved_max,
                            }
                        }
                    )

    class Meta:
        verbose_name = _("RequirementNode")
        verbose_name_plural = _("RequirementNodes")


class RequirementNodeAttachment(AbstractBaseModel, FolderMixin):
    """Image or file attached to a requirement node, for embedding in markdown splash screens."""

    requirement_node = models.ForeignKey(
        RequirementNode,
        on_delete=models.CASCADE,
        related_name="attachments",
        verbose_name=_("Requirement node"),
        null=True,
        blank=True,
    )
    file = models.FileField(
        validators=[validate_file_size, validate_file_name],
        verbose_name=_("File"),
    )
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="requirement_node_attachments",
        verbose_name=_("Uploaded by"),
    )
    fields_to_check = []

    class Meta:
        verbose_name = _("Requirement node attachment")
        verbose_name_plural = _("Requirement node attachments")

    framework = models.ForeignKey(
        "Framework",
        on_delete=models.CASCADE,
        related_name="image_attachments",
        verbose_name=_("Framework"),
        null=True,
        blank=True,
    )

    def save(self, *args, **kwargs):
        if not self.folder_id and self.requirement_node_id:
            self.folder = self.requirement_node.folder
        if not self.folder_id and self.framework_id:
            self.folder = self.framework.folder
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Attachment for {self.requirement_node}"


class QuickForm(ReferentialObjectMixin, I18nObjectMixin):
    """A standalone form: ordered pages of questions, no requirements, no
    audit. Library-backed like Framework (authored in the library builder,
    published through the library importer)."""

    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="quick_forms",
        verbose_name=_("Library"),
    )
    urn_namespace = models.CharField(
        max_length=50,
        default="custom",
        verbose_name=_("URN namespace"),
    )
    use_when = models.TextField(
        blank=True,
        default="",
        verbose_name=_("Use it when"),
        help_text=_("The situation this form is for, in one sentence."),
    )
    # Optional wording for the decision buttons and results:
    # {accept, accepted, reject, rejected}. Translations live under
    # translations.<locale>.decision_labels.
    decision_labels = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Decision labels"),
        help_text=_(
            "Optional labels for the accept and reject buttons and their results."
        ),
    )
    outcomes_definition = models.JSONField(
        default=list, blank=True, verbose_name=_("Outcomes definition")
    )
    scores_definition = models.JSONField(
        blank=True, null=True, verbose_name=_("Scores definition")
    )
    # Ordered levels questions share (`config.scale`), see core.quick_form_ratings.
    scales_definition = models.JSONField(
        default=list, blank=True, verbose_name=_("Scales definition")
    )
    title_question_urn = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name=_("Title question"),
        help_text=_(
            "URN of the question whose answer names each response. Without it "
            "every response from the same entry point carries the same name."
        ),
    )
    subject_question_urn = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name=_("Subject question"),
        help_text=_(
            "URN of a single-object reference question naming what each response "
            "is about, e.g. the vendor being assessed."
        ),
    )
    # What an accepted response writes, and where: [{"target": key, "config": {}}],
    # keys from core.quick_form_targets. Part of the form's method, so it travels
    # with the library; configs name objects by stable keys (e.g. tier keys),
    # never by instance ids.
    on_accept = models.JSONField(
        default=list, blank=True, verbose_name=_("Apply on accept")
    )
    # Off: a submitter who could make every on-accept change by hand gets it applied
    # on submit. The library sets it on first load only: an update keeps the choice.
    always_review = models.BooleanField(
        default=False,
        verbose_name=_("Always require review"),
        help_text=_(
            "Even when the person submitting could make the change themselves, "
            "an accepted review is needed before anything is written."
        ),
    )
    # Instance-owned: disabling a form removes it from the assessment menus
    # without unloading the library that carries it.
    enabled = models.BooleanField(
        default=True,
        verbose_name=_("Enabled"),
        help_text=_("Offer this form when assessing an object or publishing it."),
    )

    class AnsweringMode(models.TextChoices):
        CLASSIC = "classic", _("Classic")
        MODERN = "modern", _("Modern")

    answering_mode = models.CharField(
        max_length=10,
        choices=AnsweringMode.choices,
        blank=True,
        default="",
        verbose_name=_("Answering mode"),
        help_text=_(
            "Classic shows a page at a time, modern one question at a time. "
            "Blank follows the general settings."
        ),
    )

    @property
    def effective_answering_mode(self) -> str:
        return (
            self.answering_mode
            or _general_settings().get("quick_form_answering_mode")
            or self.AnsweringMode.CLASSIC
        )

    ref_id_prefix = models.CharField(
        max_length=8,
        blank=True,
        default="",
        verbose_name=_("Reference ID prefix"),
        help_text=_(
            "Prefix for the human reference of each response (e.g. DER gives "
            "DER.000042). Derived from the form's reference ID when left empty."
        ),
    )

    fields_to_check = ["urn"]

    class Meta:
        verbose_name = _("Quick form")
        verbose_name_plural = _("Quick forms")

    def is_deletable(self) -> bool:
        return not self.responses.exists()

    @property
    def get_use_when_translated(self) -> str:
        """Empty when the reader's language has a description but not this sentence:
        what is shown instead is then the description they can read."""
        translation = (self.translations or {}).get(get_language()) or {}
        return translation.get("use_when") or (
            "" if translation.get("description") else self.use_when
        )

    @property
    def get_decision_labels_translated(self) -> dict[str, str]:
        """Declared decision labels in the reader's language: translation, then
        the form's own wording. An undeclared label is omitted so each surface
        falls back to its standard UI label."""
        from core.quick_form_decisions import DECISION_LABEL_KEYS

        declared = (
            self.decision_labels if isinstance(self.decision_labels, dict) else {}
        )
        locale = (self.translations or {}).get(get_language()) or {}
        translated = locale.get("decision_labels") if isinstance(locale, dict) else {}
        if not isinstance(translated, dict):
            translated = {}
        labels = {}
        for key in DECISION_LABEL_KEYS:
            value = translated.get(key)
            if not isinstance(value, str) or not value.strip():
                value = declared.get(key)
            if isinstance(value, str) and value.strip():
                labels[key] = value
        return labels

    def get_decision_label_translated(self, key: str) -> str | None:
        return self.get_decision_labels_translated.get(key)

    @property
    def resolved_ref_id_prefix(self) -> str:
        """Author-set prefix, else the first alphanumeric run of the form's
        ref_id upper-cased, else QF."""
        if self.ref_id_prefix:
            return self.ref_id_prefix.upper()
        token = re.split(r"[^A-Za-z0-9]+", self.ref_id or "")[0] if self.ref_id else ""
        return (token[:4].upper() or "QF") if token else "QF"

    @property
    def score_bounds(self) -> tuple[int, int]:
        return score_bounds(self.scores_definition)

    @property
    def score_aggregation(self) -> str:
        return normalize_form_aggregation(
            (self.scores_definition or {}).get("aggregation")
        )

    def __str__(self) -> str:
        name = self.get_name_translated
        return f"{self.provider} - {name}" if self.provider else name


class QuickFormPage(ReferentialObjectMixin, I18nObjectMixin):
    """A flat, ordered grouping of questions inside a QuickForm. The
    definition-side mirror of RequirementNode, without a tree and without
    per-page state on the response side."""

    quick_form = models.ForeignKey(
        QuickForm,
        on_delete=models.CASCADE,
        related_name="pages",
        verbose_name=_("Quick form"),
    )
    order = models.IntegerField(default=0, verbose_name=_("Order"))
    is_removed = models.BooleanField(
        default=False,
        verbose_name=_("Is removed"),
        help_text=_(
            "Dropped from the library but kept for the responses that answered it."
        ),
    )
    visibility_expression = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("Visibility expression"),
        help_text=_("CEL expression; the page is hidden when it evaluates to false"),
    )

    class Aggregation(models.TextChoices):
        SUM = "sum", _("Sum")
        MAX = "max", _("Maximum")
        MEAN = "mean", _("Mean")

    aggregation = models.CharField(
        max_length=10,
        choices=Aggregation.choices,
        default=Aggregation.SUM,
        verbose_name=_("Aggregation"),
        help_text=_("How the page's question scores combine into the page score"),
    )
    facts = models.JSONField(
        default=list,
        blank=True,
        verbose_name=_("Facts"),
        help_text=_("The subject's records the page shows (see core.quick_form_facts)"),
    )

    fields_to_check = ["urn"]

    class Meta:
        ordering = ["order"]
        verbose_name = _("Quick form page")
        verbose_name_plural = _("Quick form pages")

    def get_questions_translated(self) -> dict | None:
        return _translate_questions(self)

    def __str__(self) -> str:
        return f"{self.quick_form}: {self.get_name_translated}"


class QuickFormPublication(NameDescriptionMixin, FolderMixin):
    """A quick form made available to an audience: the deployment tier between the
    library-backed form and a response.

    It exists because none of this can live on `QuickForm` — that row is upserted by
    URN on every library update and would be clobbered — and none of it belongs on a
    response either, since it is per-(form, audience) policy rather than per-instance
    state. Crucially it is also the *authorisation*: membership of `audience_groups`
    is what lets a requester file a request, in place of folder-level
    `add_quickformresponse` they will not have.
    """

    quick_form = models.ForeignKey(
        "QuickForm",
        on_delete=models.PROTECT,
        related_name="publications",
        verbose_name=_("Quick form"),
    )
    enabled = models.BooleanField(default=True, verbose_name=_("Enabled"))
    audience_groups = models.ManyToManyField(
        "iam.UserGroup",
        blank=True,
        related_name="quick_form_publications",
        verbose_name=_("Audience groups"),
        help_text=_("Groups that may file this request. Empty means every user."),
    )
    submission_folder = models.ForeignKey(
        "iam.Folder",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quick_form_submissions",
        verbose_name=_("Submission domain"),
        help_text=_(
            "Where responses land. The publication's own domain when left empty."
        ),
    )
    default_reviewers = models.ManyToManyField(
        "core.Actor",
        blank=True,
        related_name="quick_form_publications_as_reviewer",
        verbose_name=_("Default reviewers"),
    )
    allow_multiple_drafts = models.BooleanField(
        default=False,
        verbose_name=_("Allow multiple drafts"),
        help_text=_(
            "Off: a requester with an unfinished draft is handed it back instead of "
            "starting a new one. Submitted requests are never limited."
        ),
    )
    icon = models.CharField(
        max_length=64, blank=True, default="", verbose_name=_("Icon")
    )
    order = models.IntegerField(default=0, verbose_name=_("Order"))
    # Off by default: a form sent to the vendor itself must not show the vendor
    # how it is about to be rated.
    show_projection = models.BooleanField(
        default=False,
        verbose_name=_("Show the projected result to respondents"),
        help_text=_(
            "While filling the form, respondents see what accepting it would "
            "write, e.g. the vendor's tier."
        ),
    )
    # Off: a submitter who could make every on-accept change by hand gets it
    # applied on submit instead of waiting for a second person.
    always_review = models.BooleanField(
        default=False,
        verbose_name=_("Always require review"),
        help_text=_(
            "Even when the person submitting could make the change themselves, "
            "an accepted review is needed before anything is written."
        ),
    )

    fields_to_check = ["name"]

    class Meta:
        ordering = ["order", "name"]
        verbose_name = _("Quick form publication")
        verbose_name_plural = _("Quick form publications")

    @property
    def target_folder(self):
        return self.submission_folder or self.folder

    def __str__(self) -> str:
        return self.name


class Question(AbstractBaseModel, FolderMixin):
    class Type(models.TextChoices):
        TEXT = "text", _("Text")
        NUMBER = "number", _("Number")
        BOOLEAN = "boolean", _("Boolean")
        UNIQUE_CHOICE = "unique_choice", _("Unique choice")
        MULTIPLE_CHOICE = "multiple_choice", _("Multiple choice")
        DATE = "date", _("Date")
        FILE = "file", _("File")
        OBJECT_REFERENCE = "object_reference", _("Object reference")

    # Exactly one parent: a requirement node (compliance questionnaire) or a
    # quick form page (quick form). Enforced by the CheckConstraint below.
    requirement_node = models.ForeignKey(
        RequirementNode,
        on_delete=models.CASCADE,
        related_name="questions",
        verbose_name=_("Requirement node"),
        null=True,
        blank=True,
    )
    page = models.ForeignKey(
        QuickFormPage,
        on_delete=models.CASCADE,
        related_name="questions",
        verbose_name=_("Quick form page"),
        null=True,
        blank=True,
    )
    required = models.BooleanField(default=True, verbose_name=_("Required"))
    urn = models.CharField(max_length=255, unique=True, verbose_name=_("URN"))
    ref_id = models.CharField(
        max_length=100, blank=True, null=True, verbose_name=_("Reference ID")
    )
    text = models.TextField(blank=True, null=True, verbose_name=_("Text"))
    annotation = models.TextField(blank=True, null=True, verbose_name=_("Annotation"))
    type = models.CharField(
        max_length=20,
        choices=Type.choices,
        default=Type.TEXT,
        verbose_name=_("Type"),
    )
    config = models.JSONField(blank=True, null=True, verbose_name=_("Config"))
    depends_on = models.JSONField(blank=True, null=True, verbose_name=_("Depends on"))
    order = models.IntegerField(default=0, verbose_name=_("Order"))
    weight = models.IntegerField(default=1, verbose_name=_("Weight"))
    translations = models.JSONField(
        blank=True, null=True, verbose_name=_("Translations")
    )
    is_removed = models.BooleanField(
        default=False,
        verbose_name=_("Is removed"),
        help_text=_(
            "Dropped from the library but kept for the responses that answered it."
        ),
    )

    class Meta:
        ordering = ["order"]
        verbose_name = _("Question")
        verbose_name_plural = _("Questions")
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(requirement_node__isnull=False, page__isnull=True)
                    | Q(requirement_node__isnull=True, page__isnull=False)
                ),
                name="question_exactly_one_parent",
            ),
        ]

    @property
    def node_id(self) -> str | None:
        from core.utils import extract_node_id

        return extract_node_id(self.urn)

    @property
    def owner(self):
        """The RequirementNode or QuickFormPage carrying this question."""
        return self.page if self.page_id else self.requirement_node

    def __str__(self) -> str:
        return f"{self.ref_id or self.urn}: {self.text or ''}"


class QuestionChoice(AbstractBaseModel, FolderMixin):
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="choices",
        verbose_name=_("Question"),
    )
    urn = models.CharField(max_length=255, blank=True, null=True, verbose_name=_("URN"))
    ref_id = models.CharField(
        max_length=100, blank=True, null=True, verbose_name=_("Reference ID")
    )
    value = models.TextField(blank=True, null=True, verbose_name=_("Value"))
    annotation = models.TextField(blank=True, null=True, verbose_name=_("Annotation"))
    add_score = models.IntegerField(blank=True, null=True, verbose_name=_("Add score"))
    compute_result = models.CharField(
        max_length=100, blank=True, null=True, verbose_name=_("Compute result")
    )
    order = models.IntegerField(default=0, verbose_name=_("Order"))
    description = models.TextField(blank=True, null=True, verbose_name=_("Description"))
    color = models.CharField(
        max_length=50, blank=True, null=True, verbose_name=_("Color")
    )
    select_implementation_groups = models.JSONField(
        blank=True, null=True, verbose_name=_("Select implementation groups")
    )
    translations = models.JSONField(
        blank=True, null=True, verbose_name=_("Translations")
    )

    class Meta:
        ordering = ["order"]
        unique_together = [("question", "urn")]
        verbose_name = _("Question choice")
        verbose_name_plural = _("Question choices")

    @property
    def node_id(self) -> str | None:
        from core.utils import extract_node_id

        return extract_node_id(self.urn)

    def __str__(self) -> str:
        return f"{self.ref_id or ''}: {self.value or ''}"


class RequirementMappingSet(ReferentialObjectMixin):
    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="requirement_mapping_sets",
    )

    source_framework = models.ForeignKey(
        Framework,
        on_delete=models.CASCADE,
        verbose_name=_("Source framework"),
        related_name="source_framework",
    )
    target_framework = models.ForeignKey(
        Framework,
        on_delete=models.CASCADE,
        verbose_name=_("Target framework"),
        related_name="target_framework",
    )

    def save(self, *args, **kwargs) -> None:
        if self.source_framework == self.target_framework:
            raise ValidationError(_("Source and related frameworks must be different"))
        return super().save(*args, **kwargs)


class RequirementMapping(models.Model):
    class Coverage(models.TextChoices):
        FULL = "full", _("Full")
        PARTIAL = "partial", _("Partial")
        NOT_RELATED = "not_related", _("Not related")

    class Relationship(models.TextChoices):
        SUBSET = "subset", _("Subset")
        INTERSECT = "intersect", _("Intersect")
        EQUAL = "equal", _("Equal")
        SUPERSET = "superset", _("Superset")
        NOT_RELATED = "not_related", _("Not related")

    class Rationale(models.TextChoices):
        SYNTACTIC = "syntactic", _("Syntactic")
        SEMANTIC = "semantic", _("Semantic")
        FUNCTIONAL = "functional", _("Functional")

    FULL_COVERAGE_RELATIONSHIPS = [
        Relationship.EQUAL,
        Relationship.SUPERSET,
    ]

    PARTIAL_COVERAGE_RELATIONSHIPS = [
        Relationship.INTERSECT,
        Relationship.SUBSET,
    ]

    mapping_set = models.ForeignKey(
        RequirementMappingSet,
        on_delete=models.CASCADE,
        verbose_name=_("Mapping set"),
        related_name="mappings",
    )
    target_requirement = models.ForeignKey(
        RequirementNode,
        on_delete=models.CASCADE,
        verbose_name=_("Target requirement"),
        related_name="target_requirement",
    )
    relationship = models.CharField(
        max_length=20,
        choices=Relationship.choices,
        default=Relationship.NOT_RELATED,
        verbose_name=_("Relationship"),
    )
    rationale = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        choices=Rationale.choices,
        verbose_name=_("Rationale"),
    )
    source_requirement = models.ForeignKey(
        RequirementNode,
        on_delete=models.CASCADE,
        verbose_name=_("Source requirement"),
        related_name="source_requirement",
    )
    strength_of_relationship = models.PositiveSmallIntegerField(
        null=True,
        verbose_name=_("Strength of relationship"),
        validators=[MaxValueValidator(10)],
    )
    annotation = models.TextField(null=True, blank=True, verbose_name=_("Annotation"))

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    @property
    def coverage(self) -> str:
        if self.relationship == RequirementMapping.Relationship.NOT_RELATED:
            return RequirementMapping.Coverage.NOT_RELATED
        if self.relationship in self.FULL_COVERAGE_RELATIONSHIPS:
            return RequirementMapping.Coverage.FULL
        return RequirementMapping.Coverage.PARTIAL
