import json
import hashlib

from pathlib import Path
from typing import (
    Union,
    Optional,
    Tuple,
)


import yaml
from django.core.validators import (
    RegexValidator,
    MinValueValidator,
)
from django.db import models, transaction
from django.db.models import F, Q, OuterRef, Subquery
from django.db.models.query import QuerySet
from django.forms.models import model_to_dict
from django.utils.translation import gettext_lazy as _
from django.utils.timezone import now

from iam.models import FolderMixin

from library.helpers import (
    update_translations,
    update_translations_in_object,
)


from ..base_models import (
    NameDescriptionMixin,
)
from ..utils import (
    sha256,
    yaml_safe_load,
)
from .base import LibraryFilteringLabel, LibraryMixin, logger, match_urn


class StoredLibrary(LibraryMixin):
    filtering_labels = models.ManyToManyField(
        LibraryFilteringLabel,
        blank=True,
        verbose_name=_("Labels"),
        related_name="stored_libraries",
    )
    is_loaded = models.BooleanField(default=False)
    hash_checksum = models.CharField(max_length=64)
    content = models.JSONField()
    autoload = models.BooleanField(
        default=False,
        help_text="If set to true, the library will be automatically loaded on migrate.",
    )

    REQUIRED_FIELDS = {"urn", "name", "version", "objects"}
    FIELDS_VERIFIERS = {}
    # For now a library isn't updated if its SHA256 checksum has already been registered in the database.
    HASH_CHECKSUM_SET = set()

    @classmethod
    def __init_class__(cls):
        cls.HASH_CHECKSUM_SET = set(
            value["hash_checksum"] for value in cls.objects.values("hash_checksum")
        )

    @staticmethod
    def framework_of(content: dict) -> Optional[dict]:
        """First framework of a library content, singular or plural field."""
        content = content or {}
        framework = content.get("framework") or content.get("frameworks")
        if isinstance(framework, list):
            framework = framework[0] if framework else None
        return framework or None

    @classmethod
    def framework_libraries(cls, urns) -> QuerySet:
        """Framework (non-mapping) stored libraries whose framework URN is in urns."""
        urns = list(urns)
        return cls.objects.filter(
            Q(content__framework__urn__in=urns)
            | Q(content__frameworks__0__urn__in=urns),
            content__requirement_mapping_set__isnull=True,
            content__requirement_mapping_sets__isnull=True,
        )

    @classmethod
    def store_library_content(
        cls, library_content: bytes, builtin: bool = False, dry_run: bool = False
    ) -> Tuple[Optional[Union["StoredLibrary", dict]], Optional[str]]:
        hash_checksum = sha256(library_content)
        if not dry_run and hash_checksum in StoredLibrary.HASH_CHECKSUM_SET:
            # We do not store the library if its hash checksum is in the database.
            return None, "libraryAlreadyLoadedError"
        try:
            library_data = yaml_safe_load(library_content)
            if not isinstance(library_data, dict):
                raise yaml.YAMLError(
                    f"The YAML content must be a dictionary but it's been interpreted as a {type(library_data).__name__} !"
                )
        except yaml.YAMLError as e:
            logger.error("Error while loading library content", error=e)
            raise e
        missing_fields = StoredLibrary.REQUIRED_FIELDS - set(library_data.keys())

        if missing_fields:
            err = "The following fields are missing : {}".format(
                ", ".join(repr(field) for field in missing_fields)
            )
            logger.error("Error while loading library content", error=err)
            raise ValueError(err)

        urn = library_data["urn"].lower()
        if not match_urn(urn):
            logger.error("Library URN is badly formatted", urn=urn)
            raise ValueError("Library URN is badly formatted")
        locale = library_data.get("locale", "en")
        version = int(library_data["version"])
        is_loaded = LoadedLibrary.objects.filter(  # We consider the library as loaded even if the loaded version is different
            urn=urn, locale=locale
        ).exists()

        if dry_run:
            objects_meta = {
                key: (1 if key in ("framework", "preset") else len(value))
                for key, value in library_data["objects"].items()
            }
            return (
                {
                    "name": library_data["name"],
                    "urn": urn,
                    "locale": locale,
                    "version": version,
                    "ref_id": library_data.get("ref_id"),
                    "description": library_data.get("description"),
                    "provider": library_data.get("provider"),
                    "packager": library_data.get("packager"),
                    "publication_date": library_data.get("publication_date"),
                    "objects_meta": objects_meta,
                    "is_loaded": is_loaded,
                    "builtin": builtin,
                    "copyright": library_data.get("copyright"),
                },
                None,
            )

        same_version_lib = StoredLibrary.objects.filter(
            urn=urn, locale=locale, version=version
        ).first()
        if same_version_lib:
            # update hash following cosmetic change (e.g. when we added publication date)
            logger.info("update hash", urn=urn)
            # Shipped labels change without a version bump; a custom library keeps its own.
            if builtin and same_version_lib.builtin:
                same_version_lib.set_labels(library_data.get("labels") or [])
            same_version_lib.hash_checksum = hash_checksum
            same_version_lib.save()
            return None, "libraryAlreadyLoadedError"

        if StoredLibrary.objects.filter(urn=urn, locale=locale, version__gte=version):
            return (
                None,
                "libraryOutdatedError",
            )  # We do not accept to store outdated libraries

        with transaction.atomic():
            # This code allows adding outdated libraries in the library store but they will be erased if a greater version of this library is stored.
            for outdated_library in StoredLibrary.objects.filter(
                urn=urn, locale=locale, version__lt=version
            ):
                outdated_library.delete()

            objects_meta = {
                key: (1 if key in ("framework", "preset") else len(value))
                for key, value in library_data["objects"].items()
            }

            dependencies = library_data.get(
                "dependencies", []
            )  # I don't want whitespaces in URN anymore nontheless

            library_objects = library_data["objects"]
            new_library = StoredLibrary.objects.create(
                name=library_data["name"],
                urn=urn,
                locale=locale,
                version=version,
                ref_id=library_data["ref_id"],
                default_locale=False,  # We don't care about this value yet.
                description=library_data.get("description"),
                annotation=library_data.get("annotation"),
                copyright=library_data.get("copyright"),
                provider=library_data.get("provider"),
                packager=library_data.get("packager"),
                publication_date=library_data.get("publication_date"),
                translations=library_data.get("translations", {}),
                objects_meta=objects_meta,
                dependencies=dependencies,
                is_loaded=is_loaded,
                # We have to add a "builtin: true" line to every builtin library file.
                builtin=builtin,
                hash_checksum=hash_checksum,
                content=library_objects,
                # autoload libraries with requirement mapping sets, or that ask for it
                autoload=bool(
                    library_data.get("autoload")
                    or library_objects.get(
                        "requirement_mapping_set",
                        library_objects.get("requirement_mapping_sets"),
                    )
                ),
            )
            new_library.set_labels(library_data.get("labels") or [])
            return new_library, None

    @classmethod
    def store_library_file(
        cls, fname: Path, builtin: bool = False
    ) -> Tuple[Optional["StoredLibrary"], Optional[str]]:
        with open(fname, "rb") as f:
            library_content = f.read()

        return StoredLibrary.store_library_content(library_content, builtin=builtin)

    def set_labels(self, names: list[str]) -> None:
        """Replace the labels, deleting those no library uses any more."""
        previous = list(self.filtering_labels.all())
        self.filtering_labels.set(
            LibraryFilteringLabel.objects.get_or_create(label=name)[0] for name in names
        )
        for label in previous:
            label.garbage_collect()

    def get_loaded_library(self) -> Optional["LoadedLibrary"]:
        if not self.is_loaded:
            return
        # Read up to three times per row when listing (id, is_update, reference count).
        if "_loaded_library" not in self.__dict__:
            self._loaded_library = LoadedLibrary.objects.filter(urn=self.urn).first()
        return self._loaded_library

    @property
    def is_update(self) -> bool:
        loaded_library = self.get_loaded_library()
        return loaded_library is not None and loaded_library.has_update

    @property
    def reference_count(self) -> int:
        loaded_library = self.get_loaded_library()
        return loaded_library.reference_count if loaded_library is not None else 0

    def load(self) -> Union[str, None]:
        from library.utils import LibraryImporter

        if LoadedLibrary.objects.filter(urn=self.urn, locale=self.locale).exists():
            return "This library has already been loaded."

        library_importer = LibraryImporter(self)
        error_msg = library_importer.import_library()
        if error_msg is None:
            self.is_loaded = True
            self.save()
        return error_msg

    @property
    def is_preset(self) -> bool:
        return bool(self.content and "preset" in self.content)

    def delete(self, *args, **kwargs):
        library_filtering_labels = list(self.filtering_labels.all())
        super().delete(*args, **kwargs)

        for library_label in library_filtering_labels:
            library_label.garbage_collect()


def backfill_framework_ref_ids(objects):
    """Derive missing framework ref_ids from the URN leaf (drafts migrated
    from the pre-LibraryDraft editor lack them). Used by to_library_dict and
    librarydraft_fingerprint alike so emission and hash never disagree."""
    frameworks = (objects or {}).get("frameworks") or []
    if not any(
        isinstance(f, dict) and f.get("urn") and not f.get("ref_id") for f in frameworks
    ):
        return objects
    return {
        **objects,
        "frameworks": [
            {**f, "ref_id": str(f["urn"]).rsplit(":", 1)[-1]}
            if isinstance(f, dict) and f.get("urn") and not f.get("ref_id")
            else f
            for f in frameworks
        ],
    }


def librarydraft_fingerprint(draft) -> str:
    """Stable hash of everything a LibraryDraft publishes (metadata + objects).

    Deterministic — unlike to_library_dict(), it reads the *stored*
    publication_date instead of defaulting to today's date, so the hash does
    not drift over time. Module-level and attribute-based so the data
    migration can apply it to historical model instances too.
    """
    payload = {
        "urn": draft.urn or f"urn:{draft.packager}:risk:library:{draft.ref_id}",
        "locale": draft.locale,
        "ref_id": draft.ref_id,
        "name": draft.name,
        "description": draft.description,
        "copyright": draft.copyright,
        "version": draft.version,
        "publication_date": draft.publication_date.isoformat()
        if draft.publication_date
        else None,
        "provider": draft.provider,
        "packager": draft.packager,
        "annotation": draft.annotation,
        "translations": draft.translations,
        "dependencies": draft.dependencies,
        "labels": draft.labels,
        "content": backfill_framework_ref_ids(draft.content),
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


class LibraryDraft(NameDescriptionMixin, FolderMixin):
    """
    Work-in-progress library authored in the builder.

    A draft is a document: it serializes to the same library YAML the tools/
    Excel converter produces, and publishing means feeding that YAML to the
    existing StoredLibrary/loader path. The builder never writes live
    referential objects (Framework/ReferenceControl/Threat/...) itself.

    Identity is (packager, ref_id): both are URN-safe slugs from which the
    draft's whole URN family is derived. They are freely editable while the
    draft has never been published; once published (or adopted from an
    existing library), the identity is frozen because external artifacts may
    reference it by URN.
    """

    # Segments used to mint URNs, hence stricter than the display-oriented
    # packager/ref_id columns of LibraryMixin (legacy libraries hold values
    # like "Paul Flatt" there).
    IDENTITY_REGEX = r"^[a-z0-9_-]+$"
    # The packager is the URN namespace (an RFC 8141 NID is at most 32
    # characters). Checked when set or changed; the column stays wider so
    # drafts predating the cap keep theirs.
    PACKAGER_MAX_LENGTH = 32

    packager = models.CharField(
        max_length=100,
        validators=[
            RegexValidator(regex=IDENTITY_REGEX, message="invalidLibraryIdentity")
        ],
        verbose_name=_("Packager"),
    )
    ref_id = models.CharField(
        max_length=100,
        validators=[
            RegexValidator(regex=IDENTITY_REGEX, message="invalidLibraryIdentity")
        ],
        verbose_name=_("Reference ID"),
    )
    # Set when the draft adopts an existing library whose URN predates the
    # minted urn:{packager}:risk:library:{ref_id} convention; null otherwise.
    # unique: at most one draft may own a published identity (NULLs — fresh
    # drafts — are exempt, as SQL uniqueness ignores them).
    urn = models.CharField(
        max_length=255, null=True, blank=True, unique=True, verbose_name=_("URN")
    )
    locale = models.CharField(max_length=100, default="en", verbose_name=_("Locale"))
    version = models.IntegerField(
        default=1, validators=[MinValueValidator(1)], verbose_name=_("Version")
    )
    provider = models.CharField(
        max_length=200, blank=True, null=True, verbose_name=_("Provider")
    )
    copyright = models.CharField(
        max_length=4096, blank=True, null=True, verbose_name=_("Copyright")
    )
    publication_date = models.DateField(null=True, blank=True)
    annotation = models.TextField(null=True, blank=True, verbose_name=_("Annotation"))
    translations = models.JSONField(default=dict, blank=True)
    dependencies = models.JSONField(default=list, blank=True)
    labels = models.JSONField(default=list, blank=True)
    # The library "objects" document (framework, threats, reference_controls,
    # risk_matrices, requirement_mapping_sets, metric_definitions, preset).
    content = models.JSONField(default=dict, blank=True)

    first_published_at = models.DateTimeField(null=True, blank=True)
    last_published_at = models.DateTimeField(null=True, blank=True)
    # Snapshot of what was last loaded, so the builder can tell a published
    # draft that is unchanged from one that has pending edits (see
    # has_unpublished_changes). Set together with last_published_at.
    last_published_version = models.IntegerField(null=True, blank=True)
    last_published_hash = models.CharField(max_length=64, null=True, blank=True)

    class Meta:
        verbose_name = _("Library draft")
        verbose_name_plural = _("Library drafts")

    @property
    def effective_urn(self) -> str:
        return self.urn or f"urn:{self.packager}:risk:library:{self.ref_id}"

    @property
    def identity_locked(self) -> bool:
        return self.first_published_at is not None

    def publish_fingerprint(self) -> str:
        return librarydraft_fingerprint(self)

    def mark_published(self):
        """Record the just-published snapshot. Caller saves the row."""
        self.last_published_version = self.version
        self.last_published_hash = self.publish_fingerprint()

    @property
    def has_unpublished_changes(self) -> bool:
        """True for a published (identity-committed) draft edited since its
        last publication snapshot."""
        return (
            self.identity_locked
            and self.last_published_hash is not None
            and self.publish_fingerprint() != self.last_published_hash
        )

    def to_library_dict(self) -> dict:
        """Assemble the full library document (the YAML shape) from the draft."""
        library = {
            "urn": self.effective_urn,
            "locale": self.locale,
            "ref_id": self.ref_id,
            "name": self.name,
            "description": self.description,
            "copyright": self.copyright,
            "version": self.version,
            "publication_date": self.publication_date or now().date(),
            "provider": self.provider,
            "packager": self.packager,
            "annotation": self.annotation,
        }
        library = {key: value for key, value in library.items() if value is not None}
        if self.translations:
            library["translations"] = self.translations
        if self.dependencies:
            library["dependencies"] = self.dependencies
        if self.labels:
            library["labels"] = self.labels
        library["objects"] = backfill_framework_ref_ids(self.content or {})
        return library


class LoadedLibrary(LibraryMixin):
    dependencies = models.ManyToManyField(
        "self", blank=True, verbose_name=_("Dependencies"), symmetrical=False
    )

    @transaction.atomic
    def update(self, strategy=None) -> Union[str, None]:
        from .library_updater import LibraryUpdater

        new_libraries = [
            *StoredLibrary.objects.filter(
                urn=self.urn, locale=self.locale, version__gt=self.version
            )
        ]

        if not new_libraries:
            return "libraryHasNoUpdate"

        new_library = max(new_libraries, key=lambda lib: lib.version)
        library_updater = LibraryUpdater(self, new_library, strategy)
        return library_updater.update_library()

    @property
    def _objects(self):
        res = {}
        if self.frameworks.exists():
            res["framework"] = update_translations_in_object(
                model_to_dict(self.frameworks.first())
            )
            res["framework"].update(self.frameworks.first().library_entry)
        if self.threats.exists():
            res["threats"] = [
                update_translations_in_object(model_to_dict(threat))
                for threat in self.threats.all()
            ]
        if self.reference_controls.exists():
            res["reference_controls"] = [
                update_translations_in_object(model_to_dict(reference_control))
                for reference_control in self.reference_controls.all()
            ]
        if self.risk_matrices.exists():
            matrix = self.risk_matrices.first()
            res["risk_matrix"] = update_translations_in_object(model_to_dict(matrix))
            res["risk_matrix"]["probability"] = update_translations(matrix.probability)
            res["risk_matrix"]["impact"] = update_translations(matrix.impact)
            res["risk_matrix"]["risk"] = update_translations(matrix.risk)
            res["risk_matrix"]["grid"] = matrix.grid
            if "ebios_rm" in matrix.json_definition:
                res["risk_matrix"]["ebios_rm"] = matrix.json_definition["ebios_rm"]
            res["strength_of_knowledge"] = matrix.strength_of_knowledge
            res["risk_matrix"] = [res["risk_matrix"]]
        return res

    @property
    def reference_count(self) -> int:
        """
        Returns the number of distinct dependent libraries and risk and compliance assessments that reference objects from this library
        """
        from .assessments import ComplianceAssessment, RiskAssessment
        from .operations import QuickFormResponse
        from resilience.models import BusinessImpactAnalysis

        return (
            RiskAssessment.objects.filter(
                Q(risk_scenarios__threats__library=self)
                | Q(risk_matrix__library=self)
                | Q(risk_scenarios__applied_controls__reference_control__library=self)
            )
            .distinct()
            .count()
            + ComplianceAssessment.objects.filter(
                Q(framework__library=self)
                | Q(
                    requirement_assessments__applied_controls__reference_control__library=self
                )
            )
            .distinct()
            .count()
            + LoadedLibrary.objects.filter(
                objects_meta__requirement_mapping_sets__isnull=True,
                objects_meta__requirement_mapping_set__isnull=True,
                dependencies=self,
            )
            .distinct()
            .count()
            + BusinessImpactAnalysis.objects.filter(risk_matrix__library=self)
            .distinct()
            .count()
            + QuickFormResponse.objects.filter(quick_form__library=self)
            .distinct()
            .count()
        )

    @property
    def has_update(self) -> bool:
        max_version = (
            StoredLibrary.objects.filter(urn=self.urn)
            .values_list("version", flat=True)
            .order_by("-version")
            .first()
        )
        return max_version > self.version if max_version is not None else False

    @classmethod
    def updatable_libraries(cls):
        # Create a subquery to get the highest version in StoredLibrary for the same urn.
        latest_version_qs = (
            StoredLibrary.objects.filter(urn=OuterRef("urn"))
            .order_by("-version")
            .values("version")[:1]
        )

        # Annotate each LoadedLibrary with the latest stored version and filter.
        return cls.objects.annotate(
            latest_stored_version=Subquery(latest_version_qs)
        ).filter(latest_stored_version__gt=F("version"))

    def delete(self, *args, **kwargs):
        if self.reference_count > 0:
            raise ValueError(
                "This library is still referenced by some risk or compliance assessments"
            )
        dependent_libraries = LoadedLibrary.objects.filter(dependencies=self)
        if dependent_libraries:
            raise ValueError(
                f"This library is a dependency of {dependent_libraries.count()} other libraries"
            )
        super(LoadedLibrary, self).delete(*args, **kwargs)
        StoredLibrary.objects.filter(urn=self.urn, locale=self.locale).update(
            is_loaded=False, autoload=False
        )
