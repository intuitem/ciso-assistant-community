import re

import structlog
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.utils.translation import get_language

_PARAM_REF_RE = re.compile(r"^\{\{ref:([A-Za-z0-9_]+)\}\}$")
_URL_REF_RE = re.compile(r"\{\{ref:([A-Za-z0-9_]+)\}\}")

# Reserved object_refs key for the perimeter the executor creates itself; it is
# not a scaffolded item, so it has no author-supplied ref to track it by.
_DEFAULT_PERIMETER_REF = "__default_perimeter__"

# Reserved object_refs key for the project a journey was built for: deleting that
# project empties `journey.project`, but the journey is still upgraded as its own.
_PROJECT_REF = "__project__"


def _built_for_project(journey) -> bool:
    return bool(journey.project_id) or _PROJECT_REF in (journey.object_refs or {})


def _tier_fields(step_def: dict) -> dict:
    return {
        "kind": step_def.get("kind") or PresetJourneyStep.Kind.ACTIVITY,
        "phase": step_def.get("phase") or "",
        "tiers": step_def.get("tiers") or [],
    }


def _first_status(journey, step_def: dict) -> str:
    """A project's gate waits for `replan` to open it: replan never closes an open
    gate because of a lower tier, so it could not sort out new ones."""
    fields = _tier_fields(step_def)
    if (
        journey.project_id
        and fields["kind"] == PresetJourneyStep.Kind.GATE
        and fields["tiers"]
    ):
        return PresetJourneyStep.Status.NOT_APPLICABLE
    return PresetJourneyStep.Status.NOT_STARTED


def _resolve_url_refs(url: str | None, object_refs: dict) -> str | None:
    """Substitute {{ref:<name>}} in a step's target_url (e.g. an audit id in the
    path); a URL with an unresolved ref is not linkable, so None."""
    if not url or "{{ref:" not in url:
        return url
    unresolved = False

    def _sub(match):
        nonlocal unresolved
        resolved = object_refs.get(match.group(1))
        unresolved = unresolved or not resolved
        return resolved or ""

    out = _URL_REF_RE.sub(_sub, url)
    return None if unresolved else out


def _resolve_param_refs(params: dict | None, object_refs: dict) -> dict | None:
    """Substitute {{ref:<name>}} placeholders in target_params with UUIDs from object_refs.

    - A string value matching "{{ref:<name>}}" is replaced with object_refs[<name>],
      or the key is dropped entirely if the ref is unresolved.
    - List values have each element substituted the same way; unresolved elements are
      filtered out, and the key is dropped if the resulting list is empty.
    - Other values are passed through unchanged.
    """
    if not params:
        return params

    def _sub(value):
        if isinstance(value, str):
            m = _PARAM_REF_RE.match(value)
            if m:
                resolved = object_refs.get(m.group(1))
                return resolved if resolved else None
            return value
        return value

    result: dict = {}
    for key, value in params.items():
        if isinstance(value, list):
            resolved = [_sub(v) for v in value]
            resolved = [v for v in resolved if v is not None]
            if resolved:
                result[key] = resolved
        else:
            resolved = _sub(value)
            if resolved is not None:
                result[key] = resolved
    return result or None


from core.models import (
    StoredLibrary,
    LoadedLibrary,
    Framework,
    RiskMatrix,
    Perimeter,
    RiskAssessment,
    RiskScenario,
    Asset,
    Threat,
    ComplianceAssessment,
    RequirementAssessment,
    FindingsAssessment,
    TaskTemplate,
    OrganisationObjective,
    OrganisationIssue,
    AppliedControl,
    Policy,
    SecurityException,
    RiskAcceptance,
    Preset,
    PresetJourney,
    PresetJourneyStep,
)
from core.serializers import (
    FolderWriteSerializer,
    PerimeterWriteSerializer,
    RiskAssessmentWriteSerializer,
    RiskScenarioWriteSerializer,
    AssetWriteSerializer,
    ComplianceAssessmentWriteSerializer,
    FindingsAssessmentWriteSerializer,
    TaskTemplateWriteSerializer,
    OrganisationObjectiveWriteSerializer,
    OrganisationIssueWriteSerializer,
    AppliedControlWriteSerializer,
    PolicyWriteSerializer,
    SecurityExceptionWriteSerializer,
    RiskAcceptanceWriteSerializer,
)
from ebios_rm.models import EbiosRMStudy
from ebios_rm.serializers import EbiosRMStudyWriteSerializer
from privacy.models import Processing
from privacy.serializers import ProcessingWriteSerializer
from resilience.models import BusinessImpactAnalysis
from resilience.serializers import BusinessImpactAnalysisWriteSerializer
from tprm.models import Entity
from tprm.serializers import EntityWriteSerializer
from metrology.models import MetricInstance, MetricDefinition
from metrology.serializers import MetricInstanceWriteSerializer
from pmbok.models import Project, ResponsibilityMatrix
from pmbok.serializers import (
    ProjectWriteSerializer,
    ResponsibilityMatrixWriteSerializer,
)
from core.asset_tiers import replan
from global_settings.models import GlobalSettings
from iam.models import Folder, User

logger = structlog.get_logger(__name__)


def _flag_names(flags_config: dict, key: str) -> list[str]:
    """Tolerates values stored before PresetWriteSerializer checked them."""
    names = flags_config.get(key)
    if not isinstance(names, list):
        return []
    return [name for name in names if isinstance(name, str)]


def flags_after_preset(
    current: dict, flags_config: dict | None, keep_enabled: bool = False
) -> dict:
    """The instance flags once a preset is applied. Also feeds the setup wizard's
    preview, so that it cannot promise another menu."""
    value = dict(current)
    if not flags_config or not isinstance(flags_config, dict):
        return value

    from global_settings.serializers import FeatureFlagsSerializer
    from global_settings.utils import apply_flag_requirements

    # Build the full set of known flags from the serializer
    all_flags = {
        field.source.split(".")[-1]
        for field in FeatureFlagsSerializer().fields.values()
        if hasattr(field, "source") and field.source.startswith("value.")
    }

    # Flags that must never be disabled by a preset
    PROTECTED_FLAGS = {"journeys"}

    disabled = [] if keep_enabled else _flag_names(flags_config, "disable")
    # Start from current value, then set all known flags to False
    for flag in all_flags:
        if flag not in PROTECTED_FLAGS and not keep_enabled:
            value[flag] = False

    # Enable only the flags the preset requests
    for flag in _flag_names(flags_config, "enable"):
        value[flag] = True
    for flag in disabled:
        value[flag] = False

    return apply_flag_requirements(value, set(disabled))


class PresetExecutor:
    """Applies a Preset, creating scaffolded objects and a trackable journey."""

    def __init__(self, source, user: User, request=None):
        if isinstance(source, StoredLibrary):
            from library.utils import upsert_preset_from_stored_library

            self._preset = upsert_preset_from_stored_library(source)
        elif isinstance(source, Preset):
            self._preset = source
        else:
            raise TypeError(
                f"PresetExecutor expects Preset or StoredLibrary, got {type(source).__name__}"
            )
        self._user = user
        self._request = request
        self._sequence = 1

    def _suffixed(self, name: str) -> str:
        return name if self._sequence <= 1 else f"{name} ({self._sequence})"

    def _tr(self, item: dict, field: str) -> str:
        """Resolve a translated field from an item's inline translations block.

        Falls back to the item's primary-language value if no translation exists
        for the current locale.
        """
        locale = get_language() or "en"
        # Strip region suffix (e.g. "fr-fr" -> "fr")
        locale = locale.split("-")[0]
        translated = item.get("translations", {}).get(locale, {}).get(field)
        if translated:
            return translated
        return item.get(field, "")

    @transaction.atomic
    def apply(
        self,
        folder_name: str | None = None,
        folder_id: str | None = None,
        create_objects: bool = True,
        apply_feature_flags: bool = True,
        keep_enabled_modules: bool = False,
        project: Project | None = None,
        load_dependencies: bool = True,
    ) -> PresetJourney:
        if load_dependencies:
            self._load_dependencies()
        if apply_feature_flags:
            self._apply_feature_flags(keep_enabled=keep_enabled_modules)
        if folder_id:
            folder = Folder.objects.get(id=folder_id)
            self._sequence = (
                PresetJourney.objects.filter(
                    preset=self._preset, folder=folder
                ).aggregate(max_sequence=Max("sequence"))["max_sequence"]
                or 0
            ) + 1
        else:
            folder = self._create_folder(folder_name)

        if create_objects:
            perimeter = self._create_default_perimeter(folder)
            object_refs = self._create_objects(folder, perimeter)
            object_refs[_DEFAULT_PERIMETER_REF] = str(perimeter.id)
        else:
            object_refs = {}
        if project:
            object_refs[_PROJECT_REF] = str(project.id)

        journey_name, journey_description = self._localized_name_description()

        journey = PresetJourney.objects.create(
            name=self._suffixed(journey_name),
            description=journey_description,
            folder=folder,
            preset=self._preset,
            applied_version=self._preset.version,
            sequence=self._sequence,
            object_refs=object_refs,
            applied_by=self._user,
            project=project,
        )
        self._create_steps(journey, object_refs)
        if project and project.main_asset:
            replan(project.main_asset)
        return journey

    def _localized_name_description(self) -> tuple[str, str]:
        locale = get_language() or "en"
        locale = locale.split("-")[0]
        translations = self._preset.translations or {}
        locale_tr = translations.get(locale, {}) or {}
        return (
            locale_tr.get("name", self._preset.name),
            locale_tr.get("description", self._preset.description or ""),
        )

    @transaction.atomic
    def upgrade_journey(
        self, journey: PresetJourney, apply_feature_flags: bool = True
    ) -> PresetJourney:
        """Non-destructive upgrade of an existing journey to the current preset version.

        - Re-runs dependency loading and feature flags
        - Creates any new scaffolded objects (idempotent)
        - Syncs steps: adds new, removes orphaned, updates metadata, preserves user state
        """
        self._sequence = journey.sequence
        self._load_dependencies()
        if _built_for_project(journey):
            # Built without scaffolded objects or feature flags: upgraded the same way.
            self._sync_steps(journey, journey.object_refs or {})
            if journey.project and journey.project.main_asset:
                replan(journey.project.main_asset)
            journey.applied_version = self._preset.version
            journey.save()
            return journey
        if apply_feature_flags:
            # Other journeys may rely on the modules already enabled.
            self._apply_feature_flags(keep_enabled=True)

        folder = journey.folder
        perimeter = self._create_default_perimeter(
            folder, existing_refs=journey.object_refs
        )
        new_object_refs = self._create_objects(
            folder, perimeter, existing_refs=journey.object_refs
        )
        new_object_refs[_DEFAULT_PERIMETER_REF] = str(perimeter.id)

        # Merge: keep old refs, add/overwrite with new
        merged_refs = dict(journey.object_refs or {})
        merged_refs.update(new_object_refs)

        self._sync_steps(journey, merged_refs)

        journey.applied_version = self._preset.version
        journey.object_refs = merged_refs
        journey.save()

        return journey

    def _sync_steps(self, journey: PresetJourney, object_refs: dict):
        """Reconcile journey steps with the current preset definition.

        - Existing steps (matched by key): update order, title, description, target_model, target_ref.
          Preserves status, notes, completed_at, completed_by.
        - New keys: create new steps with NOT_STARTED status.
        - Removed keys: delete orphaned steps; a project's journey keeps the started
          ones, and any journey those with an approval request.
        """
        steps_config = self._preset.steps or []
        existing_steps = {step.key: step for step in journey.steps.all()}
        new_keys = set()
        to_update = []

        for order, step_def in enumerate(steps_config):
            key = step_def["key"]
            new_keys.add(key)
            target_ref_key = step_def.get("target_ref")
            resolved_ref = object_refs.get(target_ref_key) if target_ref_key else None
            step_target_ref = (
                resolved_ref if resolved_ref else ("" if target_ref_key else None)
            )

            resolved_params = _resolve_param_refs(
                step_def.get("target_params"), object_refs
            )

            if key in existing_steps:
                step = existing_steps[key]
                step.order = order
                step.title = step_def.get("title", "")
                step.description = step_def.get("description", "")
                step.translations = step_def.get("translations")
                # A link set by hand fills a ref the preset leaves unresolved.
                if (
                    step_target_ref
                    or not target_ref_key
                    or step.target_model != step_def.get("target_model")
                ):
                    step.target_ref = step_target_ref
                step.target_model = step_def.get("target_model")
                step.target_url = _resolve_url_refs(
                    step_def.get("target_url"), object_refs
                )
                step.target_params = resolved_params
                for field, value in _tier_fields(step_def).items():
                    setattr(step, field, value)
                to_update.append(step)
            else:
                PresetJourneyStep.objects.create(
                    journey=journey,
                    key=key,
                    order=order,
                    title=step_def.get("title", ""),
                    description=step_def.get("description", ""),
                    translations=step_def.get("translations"),
                    target_model=step_def.get("target_model"),
                    target_ref=step_target_ref,
                    target_url=_resolve_url_refs(
                        step_def.get("target_url"), object_refs
                    ),
                    target_params=resolved_params,
                    **_tier_fields(step_def),
                    status=_first_status(journey, step_def),
                )

        if to_update:
            PresetJourneyStep.objects.bulk_update(
                to_update,
                [
                    "order",
                    "title",
                    "description",
                    "translations",
                    "target_model",
                    "target_ref",
                    "target_url",
                    "target_params",
                    "kind",
                    "phase",
                    "tiers",
                ],
            )

        # Delete orphaned steps
        orphaned_keys = set(existing_steps.keys()) - new_keys
        if orphaned_keys:
            # A step whose approval was asked for stays, or its sign-off would be lost.
            orphaned = journey.steps.filter(
                key__in=orphaned_keys, validation_flow__isnull=True
            )
            if _built_for_project(journey):
                orphaned = orphaned.filter(
                    status__in=[
                        PresetJourneyStep.Status.NOT_STARTED,
                        PresetJourneyStep.Status.NOT_APPLICABLE,
                    ]
                )
            orphaned.delete()

    def _load_dependencies(self):
        dependencies = self._preset.dependencies or []
        for dep_urn in dependencies:
            if LoadedLibrary.objects.filter(urn=dep_urn).exists():
                continue
            try:
                stored_lib = StoredLibrary.objects.get(urn=dep_urn)
                stored_lib.load()
            except StoredLibrary.DoesNotExist:
                logger.warning("Dependency not found in store", urn=dep_urn)
            except Exception as e:
                logger.error("Failed to load dependency", urn=dep_urn, error=e)
                raise

    def _apply_feature_flags(self, keep_enabled: bool = False):
        flags_config = self._preset.feature_flags or {}
        if not flags_config:
            return

        settings_obj, _ = GlobalSettings.objects.get_or_create(
            name="feature-flags",
            defaults={"value": {}},
        )

        from global_settings.utils import clear_feature_flags_cache

        before = dict(settings_obj.value or {})
        value = flags_after_preset(before, flags_config, keep_enabled)
        settings_obj.value = value
        settings_obj.save()

        clear_feature_flags_cache()

        from library.starters import load_starters_as

        load_starters_as(self._user, before, value)

    def _create_folder(self, folder_name: str | None) -> Folder:
        name = folder_name or self._preset.name
        context = {"request": self._request} if self._request else {}
        folder_data = {
            "content_type": Folder.ContentType.DOMAIN,
            "name": name,
            "create_iam_groups": True,
        }
        serializer = FolderWriteSerializer(data=folder_data, context=context)
        serializer.is_valid(raise_exception=True)
        folder = serializer.save()
        Folder.create_default_ug_and_ra(folder)
        return folder

    def _create_default_perimeter(
        self, folder: Folder, existing_refs: dict | None = None
    ) -> Perimeter:
        tracked = self._resolve_ref("perimeter", _DEFAULT_PERIMETER_REF, existing_refs)
        if tracked:
            return tracked

        perimeter_name = self._suffixed(self._preset.name)
        existing = Perimeter.objects.filter(folder=folder, name=perimeter_name).first()
        if existing:
            return existing

        context = {"request": self._request} if self._request else {}
        perimeter_data = {
            "folder": str(folder.id),
            "name": perimeter_name,
        }
        serializer = PerimeterWriteSerializer(data=perimeter_data, context=context)
        serializer.is_valid(raise_exception=True)
        return serializer.save()

    # Maps object type -> model class for reuse lookups
    _TYPE_MODEL_MAP = {
        "perimeter": Perimeter,
        "risk_assessment": RiskAssessment,
        "compliance_assessment": ComplianceAssessment,
        "ebios_rm_study": EbiosRMStudy,
        "task_template": TaskTemplate,
        "organisation_objective": OrganisationObjective,
        "organisation_issue": OrganisationIssue,
        "processing": Processing,
        "entity": Entity,
        "business_impact_analysis": BusinessImpactAnalysis,
        "findings_assessment": FindingsAssessment,
        "metric_instance": MetricInstance,
        "asset": Asset,
        "risk_scenario": RiskScenario,
        "applied_control": AppliedControl,
        "policy": Policy,
        "security_exception": SecurityException,
        "risk_acceptance": RiskAcceptance,
        "project": Project,
        "responsibility_matrix": ResponsibilityMatrix,
    }

    def _find_existing(
        self,
        folder: Folder,
        obj_type: str,
        item: dict,
        name: str,
        object_refs: dict | None = None,
    ):
        """Return a compatible existing object for this preset item, if any.

        Uses type-specific filters beyond just name to avoid false matches
        (e.g. two compliance assessments with the same name but different frameworks).
        """
        model_class = self._TYPE_MODEL_MAP.get(obj_type)
        if not model_class:
            return None
        queryset = model_class.objects.filter(folder=folder, name=name)

        if obj_type == "risk_assessment":
            matrix = self._resolve_library_object(item["risk_matrix"], RiskMatrix)
            queryset = queryset.filter(risk_matrix=matrix)
        elif obj_type == "compliance_assessment":
            framework = self._resolve_library_object(item["framework"], Framework)
            queryset = queryset.filter(framework=framework)
        elif obj_type == "ebios_rm_study":
            matrix = self._resolve_library_object(item["risk_matrix"], RiskMatrix)
            queryset = queryset.filter(risk_matrix=matrix)
        elif obj_type == "findings_assessment":
            queryset = queryset.filter(category=item.get("category", "pentest"))
            # Never take over another audit's findings.
            if audit_id := (object_refs or {}).get(item.get("audit") or ""):
                queryset = queryset.filter(
                    Q(compliance_assessment__isnull=True)
                    | Q(compliance_assessment_id=audit_id)
                )
        elif obj_type == "metric_instance":
            metric_def_urn = item.get("metric_definition")
            metric_def = (
                MetricDefinition.objects.filter(urn=metric_def_urn).first()
                if metric_def_urn
                else None
            )
            if not metric_def:
                return None
            queryset = queryset.filter(metric_definition=metric_def)
        elif obj_type == "asset":
            queryset = queryset.filter(type=item.get("asset_type", "SP"))
        elif obj_type == "applied_control":
            if item.get("category"):
                queryset = queryset.filter(category=item["category"])
        elif obj_type == "project":
            queryset = queryset.filter(kind=item.get("kind", "project"))

        return queryset.first()

    def _resolve_ref(self, obj_type: str, ref: str | None, existing_refs: dict | None):
        """Return the object a journey already tracks under `ref`, if it still exists."""
        obj_id = (existing_refs or {}).get(ref) if ref else None
        model_class = self._TYPE_MODEL_MAP.get(obj_type)
        if not obj_id or not model_class:
            return None
        try:
            return model_class.objects.filter(id=obj_id).first()
        except ValueError, ValidationError:
            return None

    def _find_existing_risk_scenario(self, name: str, risk_assessment_id: str):
        """Find an existing risk scenario by name within a specific risk assessment."""
        return RiskScenario.objects.filter(
            risk_assessment_id=risk_assessment_id, name=name
        ).first()

    @staticmethod
    def _link_requirements(task_template, item: dict, object_refs: dict) -> None:
        """Link a task to the requirements it serves in a scaffolded audit
        (`audit`: its ref, `requirements`: ref_ids), so the evidence its
        occurrences file counts for them. Idempotent."""
        audit_id = object_refs.get(item.get("audit") or "")
        if not audit_id or not item.get("requirements"):
            return
        task_template.requirement_assessments.add(
            *RequirementAssessment.objects.filter(
                compliance_assessment_id=audit_id,
                requirement__ref_id__in=item["requirements"],
            )
        )

    def _backfill_side_effects(
        self, obj_type: str, obj, item: dict, object_refs: dict
    ) -> None:
        """Run idempotent side effects for reused objects.

        When an existing object is reused instead of created, we still need
        to ensure that dependent objects (requirement assessments, asset links,
        threat links, etc.) are properly set up.
        """
        if obj_type == "compliance_assessment":
            if not obj.requirement_assessments.exists():
                obj.create_requirement_assessments()
            if item.get("create_suggested_controls"):
                assessments = obj.requirement_assessments.all().prefetch_related(
                    "requirement__reference_controls"
                )
                for ra in assessments:
                    ra.create_applied_controls_from_suggestions()

        elif obj_type == "task_template":
            self._link_requirements(obj, item, object_refs)

        elif obj_type == "findings_assessment":
            audit_id = object_refs.get(item.get("audit") or "")
            if audit_id and not obj.compliance_assessment_id:
                # Claimed only while still free and unlocked: never overwrites.
                FindingsAssessment.objects.filter(
                    id=obj.id, compliance_assessment__isnull=True, is_locked=False
                ).update(compliance_assessment_id=audit_id)

        elif obj_type == "risk_scenario":
            asset_refs = item.get("asset_refs", [])
            asset_ids = [object_refs[r] for r in asset_refs if r in object_refs]
            if asset_ids:
                obj.assets.add(*Asset.objects.filter(id__in=asset_ids))
            threat_urns = item.get("threat_urns", [])
            if threat_urns:
                obj.threats.add(*Threat.objects.filter(urn__in=threat_urns))

    def _create_objects(
        self,
        folder: Folder,
        default_perimeter: Perimeter,
        existing_refs: dict | None = None,
    ) -> dict:
        scaffolded = self._preset.scaffolded_objects or []
        # An item tied to an audit must come after it: before, the audit is not
        # resolved yet and another audit's object could be reused.
        listed = set()
        for item in scaffolded:
            if item.get("audit") and item["audit"] not in listed:
                raise ValidationError(
                    f"Preset item {item.get('ref') or item.get('name')!r} refers to "
                    f"audit {item['audit']!r}, which must be listed before it."
                )
            listed.add(item.get("ref"))
        object_refs = {}
        deferred_scenarios = []
        context = {"request": self._request} if self._request else {}

        for item in scaffolded:
            obj_type = item["type"]
            ref = item.get("ref")
            name = self._suffixed(self._tr(item, "name"))
            description = self._tr(item, "description")

            tracked = self._resolve_ref(obj_type, ref, existing_refs)
            if tracked:
                object_refs[ref] = str(tracked.id)
                self._backfill_side_effects(obj_type, tracked, item, object_refs)
                continue

            # Reuse existing compatible object if found in this folder
            existing = self._find_existing(folder, obj_type, item, name, object_refs)
            if existing:
                logger.info(
                    "Reusing existing object",
                    type=obj_type,
                    name=name,
                    id=str(existing.id),
                )
                if ref:
                    object_refs[ref] = str(existing.id)
                self._backfill_side_effects(obj_type, existing, item, object_refs)
                continue

            if obj_type == "perimeter":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                }
                serializer = PerimeterWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "risk_assessment":
                matrix = self._resolve_library_object(item["risk_matrix"], RiskMatrix)
                data = {
                    "folder": str(folder.id),
                    "perimeter": str(default_perimeter.id),
                    "risk_matrix": str(matrix.id),
                    "name": name,
                }
                serializer = RiskAssessmentWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "compliance_assessment":
                framework = self._resolve_library_object(item["framework"], Framework)
                data = {
                    "folder": str(folder.id),
                    "perimeter": str(default_perimeter.id),
                    "framework": str(framework.id),
                    "name": name,
                }
                if item.get("implementation_groups") is not None:
                    data["selected_implementation_groups"] = item[
                        "implementation_groups"
                    ]
                serializer = ComplianceAssessmentWriteSerializer(
                    data=data, context=context
                )
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()
                obj.create_requirement_assessments()

                if item.get("create_suggested_controls"):
                    assessments = obj.requirement_assessments.all().prefetch_related(
                        "requirement__reference_controls"
                    )
                    for ra in assessments:
                        ra.create_applied_controls_from_suggestions()

            elif obj_type == "task_template":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                    "is_recurrent": item.get("is_recurrent", False),
                    "schedule": item.get("schedule"),
                }
                serializer = TaskTemplateWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()
                self._link_requirements(obj, item, object_refs)

            elif obj_type == "organisation_objective":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                    "status": item.get("status", "draft"),
                }
                serializer = OrganisationObjectiveWriteSerializer(
                    data=data, context=context
                )
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "organisation_issue":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                    "category": item.get("category"),
                    "origin": item.get("origin"),
                    "status": item.get("status", "draft"),
                }
                serializer = OrganisationIssueWriteSerializer(
                    data=data, context=context
                )
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "processing":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                    "status": item.get("status", "privacy_draft"),
                }
                serializer = ProcessingWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "entity":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                }
                serializer = EntityWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "findings_assessment":
                data = {
                    "folder": str(folder.id),
                    "perimeter": str(default_perimeter.id),
                    "name": name,
                    "category": item.get("category", "pentest"),
                }
                if audit_id := object_refs.get(item.get("audit") or ""):
                    data["compliance_assessment"] = audit_id
                serializer = FindingsAssessmentWriteSerializer(
                    data=data, context=context
                )
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "business_impact_analysis":
                matrix = self._resolve_library_object(item["risk_matrix"], RiskMatrix)
                data = {
                    "folder": str(folder.id),
                    "perimeter": str(default_perimeter.id),
                    "risk_matrix": str(matrix.id),
                    "name": name,
                    "description": description,
                }
                serializer = BusinessImpactAnalysisWriteSerializer(
                    data=data, context=context
                )
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "metric_instance":
                metric_def_urn = item.get("metric_definition")
                metric_def = MetricDefinition.objects.filter(urn=metric_def_urn).first()
                if not metric_def:
                    logger.warning(
                        "Metric definition not found, skipping",
                        urn=metric_def_urn,
                        name=name,
                    )
                    continue
                data = {
                    "folder": str(folder.id),
                    "metric_definition": str(metric_def.id),
                    "name": name,
                    "description": description,
                    "status": item.get("status", "active"),
                    "collection_frequency": item.get("collection_frequency", "monthly"),
                }
                if item.get("target_value") is not None:
                    data["target_value"] = item["target_value"]
                serializer = MetricInstanceWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "ebios_rm_study":
                matrix = self._resolve_library_object(item["risk_matrix"], RiskMatrix)
                data = {
                    "folder": str(folder.id),
                    "risk_matrix": str(matrix.id),
                    "name": name,
                    "description": description,
                }
                serializer = EbiosRMStudyWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "asset":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                    "type": item.get("asset_type", "SP"),
                }
                serializer = AssetWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "applied_control":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                }
                if item.get("category"):
                    data["category"] = item["category"]
                if item.get("csf_function"):
                    data["csf_function"] = item["csf_function"]
                if item.get("priority") is not None:
                    data["priority"] = item["priority"]
                if item.get("status"):
                    data["status"] = item["status"]
                serializer = AppliedControlWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "policy":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                }
                if item.get("priority") is not None:
                    data["priority"] = item["priority"]
                if item.get("status"):
                    data["status"] = item["status"]
                serializer = PolicyWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "security_exception":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                }
                if item.get("severity") is not None:
                    data["severity"] = item["severity"]
                if item.get("status"):
                    data["status"] = item["status"]
                serializer = SecurityExceptionWriteSerializer(
                    data=data, context=context
                )
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "risk_acceptance":
                # Shell only: state defaults to "created"; approver and risk
                # scenarios are linked by the user later.
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                }
                serializer = RiskAcceptanceWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "project":
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                    "kind": item.get("kind", "project"),
                }
                if item.get("ref_id"):
                    data["ref_id"] = item["ref_id"]
                if item.get("priority") is not None:
                    data["priority"] = item["priority"]
                serializer = ProjectWriteSerializer(data=data, context=context)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "responsibility_matrix":
                # Shell only: create the matrix with its taxonomy; roles auto-populate
                # from the preset. Activities/actors/assignments are left to the user.
                data = {
                    "folder": str(folder.id),
                    "name": name,
                    "description": description,
                    "preset": item.get("matrix_preset", "raci"),
                }
                serializer = ResponsibilityMatrixWriteSerializer(
                    data=data, context=context
                )
                serializer.is_valid(raise_exception=True)
                obj = serializer.save()

            elif obj_type == "risk_scenario":
                # Deferred — processed in the second pass below
                deferred_scenarios.append(item)
                continue

            else:
                logger.warning("Unknown scaffolded object type", type=obj_type)
                continue

            if ref:
                object_refs[ref] = str(obj.id)

        # Second pass: create risk scenarios (they reference assets and risk assessments by ref)
        for item in deferred_scenarios:
            ref = item.get("ref")
            name = self._suffixed(self._tr(item, "name"))
            description = self._tr(item, "description")

            ra_ref = item.get("risk_assessment_ref")
            ra_id = object_refs.get(ra_ref) if ra_ref else None
            if not ra_id:
                logger.warning(
                    "Risk scenario skipped: risk_assessment_ref not resolved",
                    name=name,
                    ref=ra_ref,
                )
                continue

            tracked = self._resolve_ref("risk_scenario", ref, existing_refs)
            if tracked:
                object_refs[ref] = str(tracked.id)
                self._backfill_side_effects("risk_scenario", tracked, item, object_refs)
                continue

            # Reuse by matching name + risk_assessment (not just folder + name)
            existing = self._find_existing_risk_scenario(name, ra_id)
            if existing:
                logger.info(
                    "Reusing existing risk scenario",
                    name=name,
                    id=str(existing.id),
                )
                if ref:
                    object_refs[ref] = str(existing.id)
                self._backfill_side_effects(
                    "risk_scenario", existing, item, object_refs
                )
                continue

            data = {
                "risk_assessment": ra_id,
                "name": name,
                "description": description,
                "treatment": item.get("treatment", "open"),
            }
            serializer = RiskScenarioWriteSerializer(data=data, context=context)
            serializer.is_valid(raise_exception=True)
            obj = serializer.save()

            # Link assets by ref
            asset_refs = item.get("asset_refs", [])
            asset_ids = [object_refs[r] for r in asset_refs if r in object_refs]
            if asset_ids:
                obj.assets.set(Asset.objects.filter(id__in=asset_ids))

            # Link threats by URN
            threat_urns = item.get("threat_urns", [])
            if threat_urns:
                threats = Threat.objects.filter(urn__in=threat_urns)
                obj.threats.set(threats)

            if ref:
                object_refs[ref] = str(obj.id)

        return object_refs

    def _resolve_library_object(self, urn: str, model_class):
        """Resolve a library URN to a loaded object (Framework, RiskMatrix, etc.)."""
        loaded_lib = LoadedLibrary.objects.filter(urn=urn).first()
        if not loaded_lib:
            raise ValueError(f"Library {urn} is not loaded. Check dependencies.")
        return model_class.objects.get(library=loaded_lib)

    def _create_steps(self, journey: PresetJourney, object_refs: dict):
        steps_config = self._preset.steps or []
        for order, step_def in enumerate(steps_config):
            target_ref_key = step_def.get("target_ref")
            resolved_ref = object_refs.get(target_ref_key) if target_ref_key else None
            # "" = linkable but no object yet, None = not a direct-link step
            step_target_ref = (
                resolved_ref if resolved_ref else ("" if target_ref_key else None)
            )

            PresetJourneyStep.objects.create(
                journey=journey,
                key=step_def["key"],
                order=order,
                title=step_def.get("title", ""),
                description=step_def.get("description", ""),
                translations=step_def.get("translations"),
                target_model=step_def.get("target_model"),
                target_ref=step_target_ref,
                target_url=_resolve_url_refs(step_def.get("target_url"), object_refs),
                target_params=_resolve_param_refs(
                    step_def.get("target_params"), object_refs
                ),
                **_tier_fields(step_def),
                status=_first_status(journey, step_def),
            )
