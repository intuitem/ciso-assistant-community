import json
import time

from .helpers import get_referential_translation
from typing import List, Union

from core.object_references import subject_question_error
from core.quick_form_scoring import PAGE_AGGREGATIONS, normalize_page_aggregation

# interesting thread: https://stackoverflow.com/questions/27743711/can-i-speedup-yaml
from core.models import (
    AuditGuide,
    AuditPreparationRole,
    AuditPreparationSession,
    AuditPreparationSetAside,
    Framework,
    QuickForm,
    QuickFormPage,
    Preset,
    Question,
    QuestionChoice,
    RequirementMapping,
    RequirementMappingSet,
    StoredLibrary,
    LoadedLibrary,
    RequirementNode,
    RiskMatrix,
    ReferenceControl,
    Terminology,
    Threat,
    _sync_questions_from_data,
)
from sec_intel.models import Tactic, Technique, TTPCatalog
from metrology.models import MetricDefinition
from django.db import transaction
from iam.models import Folder

from django.db.utils import IntegrityError, OperationalError
import structlog

logger = structlog.get_logger(__name__)


def upsert_preset_from_stored_library(stored_library: StoredLibrary) -> Preset:
    """Create/refresh a Preset row from a library-backed preset YAML."""
    preset_content = stored_library.content.get("preset", {}) or {}
    journey = preset_content.get("journey", {}) or {}
    defaults = {
        # The preset object may carry its own name/description (authored in
        # the library builder); legacy preset libraries fall back to the
        # library metadata, with which they are one-to-one.
        "name": preset_content.get("name") or stored_library.name,
        "description": preset_content.get("description")
        or stored_library.description
        or "",
        "ref_id": stored_library.ref_id,
        "version": stored_library.version,
        "provider": stored_library.provider,
        # Same precedence as name/description: the preset object's own
        # translations (authored in the builder) win over the library's.
        "translations": preset_content.get("translations")
        or stored_library.translations
        or {},
        "profile": preset_content.get("profile", {}) or {},
        "feature_flags": preset_content.get("feature_flags", {}) or {},
        "scaffolded_objects": preset_content.get("scaffolded_objects", []) or [],
        "steps": journey.get("steps", []) or [],
        "dependencies": list(stored_library.dependencies or []),
        "folder": Folder.get_root_folder(),
    }
    # The Preset row is keyed on a `:preset:` URN. Hand-authored preset
    # libraries already carry one as their library URN (see the shipped
    # preset-*.yaml files); builder-authored libraries use a generic
    # `:library:` URN, so swap the type token to get the same shape. This
    # keeps builder presets consistent with shipped ones and lets a
    # migration mint the matching URN onto a live row for adopt-in-place.
    preset_urn = stored_library.urn.replace(":library:", ":preset:", 1)
    preset, _ = Preset.objects.update_or_create(urn=preset_urn, defaults=defaults)
    return preset


def preview_library(framework: dict) -> dict[str, list]:
    """
    Function to create temporary requirement nodes list
    Used to display requirements in tree view inside library detail view
    """
    preview = {}
    requirement_nodes_list = []
    if (requirement_nodes := framework.get("requirement_nodes")) is not None:
        index = 0
        for requirement_node in requirement_nodes:
            parent_urn = requirement_node.get("parent_urn")
            if parent_urn:
                parent_urn = parent_urn.lower()
            index += 1
            requirement_nodes_list.append(
                RequirementNode(
                    description=get_referential_translation(
                        requirement_node, "description"
                    ),
                    ref_id=requirement_node.get("ref_id"),
                    name=get_referential_translation(requirement_node, "name"),
                    urn=requirement_node["urn"].lower(),
                    parent_urn=parent_urn,
                    order_id=index,
                )
            )
    preview["requirement_nodes"] = requirement_nodes_list
    return preview


def outcome_rule_id_error(data: dict) -> str | None:
    """The first outcome rule whose ref_id cannot be used, as a load error."""
    from core.cel_service import RULE_ID_MESSAGES, outcome_rule_id_errors

    rules = data.get("outcomes_definition") or []
    if errors := outcome_rule_id_errors(rules):
        first = errors[0]
        return (
            f"Outcome rule {first['index'] + 1} ({first['ref_id'] or 'no ID'}): "
            f"{RULE_ID_MESSAGES[first['error']]}"
        )
    return None


class RequirementNodeImporter:
    REQUIRED_FIELDS = {"urn"}

    def __init__(self, requirement_data: dict, index: int):
        self.requirement_data = requirement_data
        self.index = index

    def is_valid(self) -> Union[str, None]:
        if missing_fields := self.REQUIRED_FIELDS - set(self.requirement_data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))

    def import_requirement_node(self, framework_object: Framework):
        parent_urn = self.requirement_data.get("parent_urn")
        if parent_urn:
            parent_urn = parent_urn.lower()

        display_mode = self.requirement_data.get(
            "display_mode", RequirementNode.DisplayMode.DEFAULT
        )
        # Splash screens are never assessable: a splash+assessable node would
        # surface as a regular requirement in the respondent view.
        assessable = (
            self.requirement_data.get("assessable")
            and display_mode != RequirementNode.DisplayMode.SPLASH
        )

        # update_or_create scoped to the framework: identical to create()
        # for fresh imports, updates in place when the framework row was
        # adopted (see FrameworkImporter.import_framework).
        requirement_node, _ = RequirementNode.objects.update_or_create(
            framework=framework_object,
            urn=self.requirement_data["urn"].lower(),
            defaults=dict(
                folder=Folder.get_root_folder(),
                parent_urn=parent_urn,
                assessable=assessable,
                ref_id=self.requirement_data.get("ref_id"),
                annotation=self.requirement_data.get("annotation"),
                typical_evidence=self.requirement_data.get("typical_evidence"),
                evidence_required=self.requirement_data.get("evidence_required")
                is True,
                provider=framework_object.provider,
                order_id=self.index,
                name=self.requirement_data.get("name"),
                description=self.requirement_data.get("description"),
                implementation_groups=self.requirement_data.get(
                    "implementation_groups"
                ),
                display_mode=display_mode,
                visibility_expression=self.requirement_data.get(
                    "visibility_expression"
                ),
                weight=(
                    1
                    if self.requirement_data.get("weight") is None
                    else self.requirement_data["weight"]
                ),
                importance=self.requirement_data.get("importance")
                or RequirementNode.Importance.UNDEFINED,
                min_score=self.requirement_data.get("min_score"),
                max_score=self.requirement_data.get("max_score"),
                scores_definition_ref=self.requirement_data.get(
                    "scores_definition_ref"
                ),
                target_score=self.requirement_data.get("target_score"),
                locale=framework_object.locale,
                default_locale=framework_object.default_locale,
                translations=self.requirement_data.get("translations", {}),
            ),
        )
        requirement_node.clean()

        # Sync Question + QuestionChoice objects: pure create for fresh
        # imports, upsert-and-prune for adopted nodes that already carry
        # question rows.
        questions_data = self.requirement_data.get("questions")
        _sync_questions_from_data(
            requirement_node,
            questions_data if isinstance(questions_data, dict) else {},
        )

        # Use .set() rather than .add(): on the adopt-in-place / re-import
        # path the node already exists, and a link removed in the document
        # must be removed from the live row too (add-only would strand it).
        threats = []
        for threat in self.requirement_data.get("threats", []):
            try:
                threats.append(Threat.objects.get(urn=threat.lower()))
            except Threat.DoesNotExist as exc:
                threat_name = threat or "unknown"
                requirement_identifier = self.requirement_data.get(
                    "ref_id", self.requirement_data.get("urn")
                )
                error_message = (
                    f"Unknown threat '{threat_name}' "
                    f"referenced in requirement '{requirement_identifier}'."
                )
                logger.error(error_message)
                raise ValueError(error_message) from exc
        if threats or requirement_node.threats.exists():
            requirement_node.threats.set(threats)

        reference_controls = []
        for reference_control in self.requirement_data.get("reference_controls", []):
            try:
                reference_controls.append(
                    ReferenceControl.objects.get(urn=reference_control.lower())
                )
            except ReferenceControl.DoesNotExist as exc:
                reference_control_name = reference_control or "unknown"
                requirement_identifier = self.requirement_data.get(
                    "ref_id", self.requirement_data.get("urn")
                )
                error_message = (
                    f"Unknown reference control '{reference_control_name}' "
                    f"referenced in requirement '{requirement_identifier}'."
                )
                logger.error(error_message)
                raise ValueError(error_message) from exc
        if reference_controls or requirement_node.reference_controls.exists():
            requirement_node.reference_controls.set(reference_controls)


class RequirementMappingImporter:
    REQUIRED_FIELDS = {
        "target_requirement_urn",
        "relationship",
        "source_requirement_urn",
    }

    def __init__(self, data: dict):
        self.data = data

    def is_valid(self) -> Union[str, None]:
        if missing_fields := self.REQUIRED_FIELDS - set(self.data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))

    def load(
        self,
        mapping_set: RequirementMappingSet,
    ):
        try:
            target_requirement = RequirementNode.objects.get(
                urn=self.data["target_requirement_urn"].lower(), default_locale=True
            )
        except RequirementNode.DoesNotExist:
            logger.error(
                "Target requirement does not exist",
                error=self.data["target_requirement_urn"],
            )
        try:
            source_requirement = RequirementNode.objects.get(
                urn=self.data["source_requirement_urn"].lower(), default_locale=True
            )
        except RequirementNode.DoesNotExist:
            logger.error(
                "Source requirement does not exist",
                error=self.data["source_requirement_urn"],
            )
        return RequirementMapping.objects.create(
            mapping_set=mapping_set,
            target_requirement=target_requirement,
            source_requirement=source_requirement,
            relationship=self.data["relationship"],
            annotation=self.data.get("annotation"),
            strength_of_relationship=self.data.get("strength_of_relationship"),
            rationale=self.data.get("rationale"),
        )


class RequirementMappingSetImporter:
    REQUIRED_FIELDS = {"urn", "name", "source_framework_urn", "target_framework_urn"}
    OBJECT_FIELDS = {"requirement_mappings"}

    def __init__(self, data: dict):
        self.data = data
        self._requirement_mappings = []

    def is_empty(self) -> bool:
        return not self.data.get("requirement_mappings", [])

    def init_requirement_mappings(
        self, requirement_mappings: List[dict]
    ) -> Union[str, None]:
        requirement_mapping_importers = []
        import_errors = []
        for index, mapping in enumerate(requirement_mappings):
            requirement_mapping_importer = RequirementMappingImporter(data=mapping)
            requirement_mapping_importers.append(requirement_mapping_importer)
            if (
                requirement_mapping_error := requirement_mapping_importer.is_valid()
            ) is not None:
                import_errors.append((index, requirement_mapping_error))

        self._requirement_mappings = requirement_mapping_importers

        if import_errors:
            invalid_requirement_mapping_index, requirement_mapping_error = (
                import_errors[0]
            )
            return "[REQUIREMENT_MAPPING_ERROR] {} invalid requirement mapping{} detected, the {}{} requirement mapping has the following error : {}".format(
                len(import_errors),
                "s" if len(import_errors) > 1 else "",
                invalid_requirement_mapping_index + 1,
                {1: "st", 2: "nd", 3: "rd"}.get(
                    invalid_requirement_mapping_index + 1, "th"
                ),
                requirement_mapping_error,
            )

    def load(
        self,
        library_object: LoadedLibrary,
    ):
        pass

    def init(self) -> Union[str, None]:
        if missing_fields := self.REQUIRED_FIELDS - set(self.data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))

        if self.is_empty():
            return "No requirement mappings objects has been detected"

        return self.init_requirement_mappings(self.data["requirement_mappings"])


# The couple (URN, locale) is unique. ===> Check it in the future
class FrameworkImporter:
    REQUIRED_FIELDS = {"ref_id", "urn"}
    OBJECT_FIELDS = {"requirement_nodes", "requirements"}

    def __init__(self, framework_data: dict):
        self.framework_data = framework_data
        self._requirement_nodes = []

    def init_requirement_nodes(self, requirement_nodes: List[dict]) -> Union[str, None]:
        requirement_node_importers = []
        import_errors = []
        for index, requirement_node_data in enumerate(requirement_nodes):
            requirement_node_importer = RequirementNodeImporter(
                requirement_node_data, index
            )
            requirement_node_importers.append(requirement_node_importer)
            if (
                requirement_node_error := requirement_node_importer.is_valid()
            ) is not None:
                import_errors.append((index, requirement_node_error))

        self._requirement_nodes = requirement_node_importers

        if import_errors:
            invalid_requirement_index, invalid_requirement_error = import_errors[0]
            return "[REQUIREMENT_ERROR] {} invalid requirement node{} detected, the {}{} requirement node has the following error : {}".format(
                len(import_errors),
                "s" if len(import_errors) > 1 else "",
                invalid_requirement_index + 1,
                {1: "st", 2: "nd", 3: "rd"}.get(invalid_requirement_index + 1, "th"),
                invalid_requirement_error,
            )

    def is_empty(self) -> bool:
        return (
            sum(
                len(self.framework_data.get(object_field, []))
                for object_field in self.OBJECT_FIELDS
            )
            == 0
        )

    def init(self) -> Union[str, None]:
        if missing_fields := self.REQUIRED_FIELDS - set(self.framework_data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))

        detected_object_fields = self.OBJECT_FIELDS.union(self.framework_data.keys())

        if not detected_object_fields:
            return "The data must contain at least one of the following fields : {}".format(
                ", ".join(self.OBJECT_FIELDS)
            )

        if self.is_empty():
            return "No object has been detected among the object fields : {}".format(
                ", ".join(detected_object_fields)
            )

        if error := outcome_rule_id_error(self.framework_data):
            return error
        from core.cel_service import validate_framework_expressions

        if errors := validate_framework_expressions(self.framework_data):
            first = errors[0]
            return (
                f"[FRAMEWORK_ERROR] {first['where']} {first['ref_id']}: "
                f"{first['error']}"
            )

        if "requirement_nodes" in self.framework_data:
            requirement_node_data = self.framework_data["requirement_nodes"]
            if (
                requirement_node_import_error := self.init_requirement_nodes(
                    requirement_node_data
                )
            ) is not None:
                return requirement_node_import_error

    def import_framework(self, library_object: LoadedLibrary):
        min_score = self.framework_data.get("min_score", 0)
        max_score = self.framework_data.get("max_score", 100)

        if (
            min_score > max_score
            or min_score < 0
            or max_score < 0
            or min_score == max_score
        ):
            raise ValueError(
                "minimum score must be less than maximum score and equal or greater than 0."
            )

        # Normalize scores_definition to object format
        scores_definition = self.framework_data.get("scores_definition")
        if isinstance(scores_definition, list):
            scores_definition = {"scale": scores_definition}

        score_calculation_method = self.framework_data.get(
            "score_calculation_method", "average"
        )
        Framework.validate_score_calculation_method(score_calculation_method)
        result_aggregation = self.framework_data.get(
            "result_aggregation", Framework.ResultAggregation.PER_ANSWER
        )
        Framework.validate_result_aggregation(result_aggregation)
        Framework.validate_scoring_defaults(
            min_score=min_score,
            max_score=max_score,
            anchor_na_to_target=bool(
                self.framework_data.get("anchor_na_to_target", False)
            ),
            target_score=self.framework_data.get("target_score"),
            implementation_groups_definition=self.framework_data.get(
                "implementation_groups_definition"
            ),
        )

        # update_or_create: identical to create() for normal loads (no row
        # exists yet) and adopts a pre-existing library-less framework in
        # place — same URN family, same rows, audits untouched (the adopted
        # live-framework path). Adoption is restricted to genuinely
        # library-less rows of the same locale: a framework URN that already
        # belongs to a library (or a different locale of one) is a real
        # collision, so we preserve the loader's historical hard failure
        # rather than silently re-homing another library's framework and
        # cascade-pruning its requirement nodes / assessments.
        framework_urn = self.framework_data["urn"].lower()
        existing = Framework.objects.filter(urn=framework_urn).first()
        if existing is not None and (
            existing.library_id is not None or existing.locale != library_object.locale
        ):
            raise IntegrityError(
                f"Framework {framework_urn} already exists and belongs to a "
                f"library; cannot be adopted by {library_object.urn}"
            )
        framework_object, framework_created = Framework.objects.update_or_create(
            urn=framework_urn,
            defaults=dict(
                folder=Folder.get_root_folder(),
                library=library_object,
                ref_id=self.framework_data["ref_id"],
                name=self.framework_data.get("name"),
                description=self.framework_data.get("description"),
                annotation=self.framework_data.get("annotation"),
                min_score=min_score,
                max_score=max_score,
                result_aggregation=result_aggregation,
                scores_definition=scores_definition,
                implementation_groups_definition=self.framework_data.get(
                    "implementation_groups_definition"
                ),
                outcomes_definition=self.framework_data.get("outcomes_definition", []),
                field_visibility=self.framework_data.get("field_visibility") or {},
                score_scale_locked=bool(
                    self.framework_data.get("score_scale_locked", False)
                ),
                score_calculation_method=score_calculation_method,
                anchor_na_to_target=bool(
                    self.framework_data.get("anchor_na_to_target", False)
                ),
                target_score=self.framework_data.get("target_score"),
                provider=library_object.provider,
                locale=library_object.locale,
                default_locale=library_object.default_locale,
                translations=self.framework_data.get("translations", {}),
            ),
        )
        for requirement_node in self._requirement_nodes:
            requirement_node.import_requirement_node(framework_object)
        if not framework_created:
            # Adopted framework: live nodes absent from the document were
            # deleted in the draft. No-op for fresh imports.
            RequirementNode.objects.filter(framework=framework_object).exclude(
                urn__in=[
                    rn.requirement_data["urn"].lower() for rn in self._requirement_nodes
                ]
            ).delete()


class QuickFormPageImporter:
    REQUIRED_FIELDS = {"urn"}

    def __init__(self, page_data: dict, index: int):
        self.page_data = page_data
        self.index = index

    def is_valid(self) -> Union[str, None]:
        if missing_fields := self.REQUIRED_FIELDS - set(self.page_data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))
        questions = self.page_data.get("questions")
        if questions is not None and not isinstance(questions, dict):
            return "questions must be an object keyed by URN"
        aggregation = self.page_data.get("aggregation")
        if aggregation is not None and aggregation not in PAGE_AGGREGATIONS:
            return "aggregation must be one of {}".format(", ".join(PAGE_AGGREGATIONS))
        from core.quick_form_facts import facts_error

        return facts_error([self.page_data])

    def import_page(self, quick_form: QuickForm):
        # update_or_create scoped to the form: create on fresh loads, in-place
        # update when the form row was adopted.
        page, _ = QuickFormPage.objects.update_or_create(
            quick_form=quick_form,
            urn=self.page_data["urn"].lower(),
            defaults=dict(
                folder=Folder.get_root_folder(),
                ref_id=self.page_data.get("ref_id"),
                name=self.page_data.get("name"),
                description=self.page_data.get("description"),
                annotation=self.page_data.get("annotation"),
                provider=quick_form.provider,
                order=self.index,
                visibility_expression=self.page_data.get("visibility_expression"),
                aggregation=normalize_page_aggregation(
                    self.page_data.get("aggregation")
                ),
                facts=self.page_data.get("facts") or [],
                locale=quick_form.locale,
                default_locale=quick_form.default_locale,
                translations=self.page_data.get("translations", {}),
                is_removed=False,
            ),
        )
        questions_data = self.page_data.get("questions")
        _sync_questions_from_data(
            page, questions_data if isinstance(questions_data, dict) else {}
        )


class QuickFormImporter:
    REQUIRED_FIELDS = {"ref_id", "urn"}

    def __init__(self, quick_form_data: dict):
        from core.quick_form_ratings import expand_scales, scales_error

        # Checked first: expanding malformed scales would raise instead of answering.
        self._scales_error = scales_error(quick_form_data)
        # Questions on a scale get its levels as choices before any page is read.
        self.quick_form_data = (
            quick_form_data if self._scales_error else expand_scales(quick_form_data)
        )
        self._pages: List[QuickFormPageImporter] = []

    def init(self) -> Union[str, None]:
        if self._scales_error:
            return f"[QUICK_FORM_ERROR] {self._scales_error}"
        if missing_fields := self.REQUIRED_FIELDS - set(self.quick_form_data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))
        pages = self.quick_form_data.get("pages")
        if not isinstance(pages, list) or not pages:
            return "A quick form must define at least one page"
        errors = []
        for index, page_data in enumerate(pages):
            if not isinstance(page_data, dict):
                errors.append((index, "must be an object"))
                continue
            importer = QuickFormPageImporter(page_data, index)
            self._pages.append(importer)
            if (error := importer.is_valid()) is not None:
                errors.append((index, error))
        if errors:
            index, error = errors[0]
            return (
                f"[QUICK_FORM_ERROR] {len(errors)} invalid page"
                f"{'s' if len(errors) > 1 else ''} detected, page {index + 1} "
                f"has the following error : {error}"
            )
        from core.quick_form_decisions import decision_labels_error

        if (error := decision_labels_error(self.quick_form_data)) is not None:
            return f"[QUICK_FORM_ERROR] {error}"
        if (error := subject_question_error(self.quick_form_data)) is not None:
            return f"[QUICK_FORM_ERROR] {error}"
        if error := outcome_rule_id_error(self.quick_form_data):
            return f"[QUICK_FORM_ERROR] {error}"
        if any(
            isinstance(rule, dict) and rule.get("kind") == "weakest_link"
            for rule in self.quick_form_data.get("outcomes_definition") or []
        ):
            return "[QUICK_FORM_ERROR] A weakest-link rule applies to frameworks, not quick forms"
        from core.quick_form_apply import validate_on_accept_document

        if errors := validate_on_accept_document(self.quick_form_data):
            first = errors[0]
            return f"[QUICK_FORM_ERROR] on_accept {first['ref_id']}: {first['error']}"
        return None

    def import_quick_form(self, library_object: LoadedLibrary):
        urn = self.quick_form_data["urn"].lower()
        existing = QuickForm.objects.filter(urn=urn).first()
        if existing is not None and (
            existing.library_id is not None or existing.locale != library_object.locale
        ):
            raise IntegrityError(
                f"Quick form {urn} already exists and belongs to a library; "
                f"cannot be adopted by {library_object.urn}"
            )
        quick_form, created = QuickForm.objects.update_or_create(
            urn=urn,
            defaults=dict(
                folder=Folder.get_root_folder(),
                library=library_object,
                ref_id=self.quick_form_data["ref_id"],
                name=self.quick_form_data.get("name"),
                description=self.quick_form_data.get("description"),
                annotation=self.quick_form_data.get("annotation"),
                use_when=self.quick_form_data.get("use_when") or "",
                decision_labels=self.quick_form_data.get("decision_labels") or {},
                # Carried here as well as in `update_quick_forms`: a field honoured on
                # re-import but dropped on first load silently works only for authors
                # who happened to publish twice.
                ref_id_prefix=self.quick_form_data.get("ref_id_prefix") or "",
                title_question_urn=str(
                    self.quick_form_data.get("title_question_urn") or ""
                ).lower(),
                subject_question_urn=str(
                    self.quick_form_data.get("subject_question_urn") or ""
                ).lower(),
                on_accept=self.quick_form_data.get("on_accept") or [],
                outcomes_definition=self.quick_form_data.get("outcomes_definition")
                or [],
                scores_definition=self.quick_form_data.get("scores_definition"),
                scales_definition=self.quick_form_data.get("scales_definition") or [],
                urn_namespace=urn.split(":")[1] if urn.startswith("urn:") else "custom",
                provider=library_object.provider,
                locale=library_object.locale,
                default_locale=library_object.default_locale,
                translations=self.quick_form_data.get("translations", {}),
            ),
        )
        if created and self.quick_form_data.get("always_review"):
            # First load only: re-imports keep what the instance chose.
            quick_form.always_review = True
            quick_form.save(update_fields=["always_review"])
        for page in self._pages:
            page.import_page(quick_form)
        if not created:
            QuickFormPage.objects.filter(quick_form=quick_form).exclude(
                urn__in=[p.page_data["urn"].lower() for p in self._pages]
            ).delete()


class ReferentialImporterMixin:
    # ref_id is optional: some publishers (e.g. ANSSI fiches méthode) number nothing.
    REQUIRED_FIELDS = {"urn"}

    def __init__(self, data: dict, index: int = 0):
        self.data = data
        self.index = index
        self._object = None

    def is_valid(self) -> Union[str, None]:
        if missing_fields := self.REQUIRED_FIELDS - set(self.data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))

    def _common(self, library_object: LoadedLibrary) -> dict:
        return dict(
            library=library_object,
            urn=self.data["urn"].lower(),
            ref_id=self.data.get("ref_id"),
            name=self.data.get("name"),
            description=self.data.get("description"),
            annotation=self.data.get("annotation"),
            provider=library_object.provider,
            locale=library_object.locale,
            translations=self.data.get("translations", {}),
            default_locale=library_object.default_locale,
        )

    def _resolve(self, model, urn: str, field: str):
        identifier = self.data.get("ref_id", self.data.get("urn"))
        if not urn:
            message = f"Missing {field} reference in '{identifier}'."
            logger.error(message)
            raise ValueError(message)
        try:
            return model.objects.get(urn=urn.lower())
        except model.DoesNotExist as exc:
            message = f"Unknown {field} '{urn}' referenced in '{identifier}'."
            logger.error(message)
            raise ValueError(message) from exc


class TTPCatalogImporter(ReferentialImporterMixin):
    def import_object(self, library_object: LoadedLibrary):
        self._object = TTPCatalog.objects.create(
            **self._common(library_object),
            grouping_definition=self.data.get("grouping_definition"),
        )


class TacticImporter(ReferentialImporterMixin):
    REQUIRED_FIELDS = {"urn", "catalog_urn"}

    def import_object(self, library_object: LoadedLibrary):
        self._object = Tactic.objects.create(
            **self._common(library_object),
            catalog=self._resolve(TTPCatalog, self.data["catalog_urn"], "TTP catalog"),
            order_id=self.data.get("order_id", self.index),
        )


class TechniqueImporter(ReferentialImporterMixin):
    def import_object(self, library_object: LoadedLibrary):
        catalog = None
        if catalog_urn := self.data.get("catalog_urn"):
            catalog = self._resolve(TTPCatalog, catalog_urn, "TTP catalog")
        self._object = Technique.objects.create(
            **self._common(library_object),
            catalog=catalog,
            order_id=self.data.get("order_id", self.index),
            groups=self.data.get("groups"),
            is_deprecated=self.data.get("is_deprecated", False),
        )

    def link_object(self):
        """Resolve links whose targets may not exist at create time."""
        if self._object is None:
            return

        if parent_urn := self.data.get("parent_urn"):
            self._object.parent = self._resolve(
                Technique, parent_urn, "parent technique"
            )
            self._object.save(update_fields=["parent"])

        for field, model, key in (
            ("tactics", Tactic, "tactic"),
            ("reference_controls", ReferenceControl, "reference control"),
        ):
            targets = [
                self._resolve(model, urn, key) for urn in self.data.get(field, [])
            ]
            # .set() not .add(): links removed from the document must be dropped
            if targets or getattr(self._object, field).exists():
                getattr(self._object, field).set(targets)


class ThreatImporter:
    REQUIRED_FIELDS = {"ref_id", "urn"}

    def __init__(self, threat_data: dict):
        self.threat_data = threat_data
        self._object = None

    def is_valid(self) -> Union[str, None]:
        if missing_fields := self.REQUIRED_FIELDS - set(self.threat_data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))

    def import_threat(self, library_object: LoadedLibrary):
        Threat.objects.create(
            library=library_object,
            urn=self.threat_data["urn"].lower(),
            ref_id=self.threat_data["ref_id"],
            name=self.threat_data.get("name"),
            description=self.threat_data.get("description"),
            annotation=self.threat_data.get("annotation"),
            provider=library_object.provider,
            locale=library_object.locale,
            translations=self.threat_data.get("translations", {}),
            default_locale=library_object.default_locale,  # Change this in the future ?
        )


# The couple (URN, locale) is unique. ===> Check it in the future
class ReferenceControlImporter:
    REQUIRED_FIELDS = {"ref_id", "urn"}
    CATEGORIES = set(_category[0] for _category in ReferenceControl.CATEGORY)
    CSF_FUNCTIONS = set(
        _csf_function[0] for _csf_function in ReferenceControl.CSF_FUNCTION
    )

    def __init__(self, reference_control_data: dict):
        self.reference_control_data = reference_control_data

    def is_valid(self) -> Union[str, None]:
        if missing_fields := self.REQUIRED_FIELDS - set(
            self.reference_control_data.keys()
        ):
            return "Missing the following fields : {}".format(", ".join(missing_fields))

        if (category := self.reference_control_data.get("category")) is not None:
            if category not in ReferenceControlImporter.CATEGORIES:
                return "Invalid category '{}', the category must be among the following list : {}".format(
                    category, ", ".join(ReferenceControlImporter.CATEGORIES)
                )

        if (
            csf_function := self.reference_control_data.get("csf_function")
        ) is not None:
            if csf_function not in ReferenceControlImporter.CSF_FUNCTIONS:
                return "Invalid CSF function '{}', the function must be among the following list : {}".format(
                    csf_function, ", ".join(ReferenceControlImporter.CSF_FUNCTIONS)
                )

    def import_reference_control(self, library_object: LoadedLibrary):
        ReferenceControl.objects.create(
            library=library_object,
            urn=self.reference_control_data["urn"].lower(),
            ref_id=self.reference_control_data["ref_id"],
            name=self.reference_control_data.get("name"),
            description=self.reference_control_data.get("description"),
            annotation=self.reference_control_data.get("annotation"),
            provider=library_object.provider,
            typical_evidence=self.reference_control_data.get("typical_evidence"),
            category=self.reference_control_data.get("category"),
            csf_function=self.reference_control_data.get("csf_function"),
            locale=library_object.locale,
            translations=self.reference_control_data.get("translations", {}),
            default_locale=library_object.default_locale,  # Change this in the future ?
        )


class AuditGuideImporter:
    """An auditor's guide to a framework; format in the product docs, "Audit guides"."""

    REQUIRED_FIELDS = {"ref_id", "urn", "framework", "entries"}
    KINDS = {"document", "record", "technical", "observation"}
    # The preparation stores these ids as they are written in the guide: one
    # that does not fit its column loads, then can never be paired or assigned.
    MAX_ENTRY = AuditPreparationSetAside._meta.get_field("entry").max_length
    MAX_ITEM_ID = AuditPreparationSetAside._meta.get_field("request").max_length
    MAX_ROLE = AuditPreparationRole._meta.get_field("role").max_length
    MAX_SESSION_ID = AuditPreparationSession._meta.get_field("session").max_length

    def __init__(self, guide_data: dict):
        self.guide_data = guide_data

    @staticmethod
    def _is_text(value, max_length: int) -> bool:
        return isinstance(value, str) and 0 < len(value) <= max_length

    def is_valid(self) -> Union[str, None]:
        from core.auditor_preread import normalize_key

        data = self.guide_data
        if not isinstance(data, dict):
            return "an audit guide must be a mapping"
        if missing_fields := self.REQUIRED_FIELDS - set(data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))
        if not all(isinstance(data[f], str) and data[f] for f in ("urn", "framework")):
            return "urn and framework must be URNs"
        entries = data["entries"]
        if not isinstance(entries, dict):
            return "entries must be a mapping keyed by requirement number"
        keys = [normalize_key(k) for k in entries]
        if len(set(keys)) != len(keys):
            return "two entries are keyed by the same requirement number"
        if not all(self._is_text(k, self.MAX_ENTRY) for k in keys):
            return "an entry is keyed by a requirement number, of at most {} characters".format(
                self.MAX_ENTRY
            )
        for key, entry in entries.items():
            if not isinstance(entry, dict):
                return "entry {} must be a mapping".format(key)
            interviewees = entry.get("interviewees") or []
            if not isinstance(interviewees, list) or not all(
                self._is_text(who, self.MAX_ROLE) for who in interviewees
            ):
                return "entry {}: interviewees must be a list of role names, of at most {} characters each".format(
                    key, self.MAX_ROLE
                )
            people = set(interviewees)
            ids = []
            for part in ("questions", "requests", "pitfalls", "sampling"):
                items = entry.get(part) or []
                if not isinstance(items, list) or not all(
                    isinstance(item, dict) for item in items
                ):
                    return "entry {}: {} must be a list of mappings".format(key, part)
                ids += [item.get("id") for item in items]
            # Translations key every item of an entry in one flat mapping, and
            # stored keys are text: a number would never be found again.
            if not all(self._is_text(i, self.MAX_ITEM_ID) for i in ids) or len(
                set(ids)
            ) != len(ids):
                return "entry {}: every item needs an id (text, at most {} characters), unique across the entry".format(
                    key, self.MAX_ITEM_ID
                )
            for q in entry.get("questions") or []:
                if q.get("stage") not in (1, 2) or not q.get("text"):
                    return "entry {}: question {} needs a stage (1 or 2) and a text".format(
                        key, q["id"]
                    )
                if not set(q.get("who") or []) <= people:
                    return "entry {}: question {} names someone who is not an interviewee".format(
                        key, q["id"]
                    )
            for r in entry.get("requests") or []:
                if r.get("kind") not in self.KINDS or not r.get("label"):
                    return (
                        "entry {}: request {} needs a label and a kind among {}".format(
                            key, r["id"], ", ".join(sorted(self.KINDS))
                        )
                    )
                fresh = r.get("fresh_days")
                if fresh is not None and (
                    not isinstance(fresh, int) or isinstance(fresh, bool) or fresh <= 0
                ):
                    return "entry {}: request {}: fresh_days must be a positive number of days".format(
                        key, r["id"]
                    )
                if not isinstance(r.get("reference_control", ""), str):
                    return (
                        "entry {}: request {}: reference_control must be a URN".format(
                            key, r["id"]
                        )
                    )
        sessions = data.get("sessions") or []
        if not isinstance(sessions, list) or any(
            not isinstance(x, dict)
            or not self._is_text(x.get("id"), self.MAX_SESSION_ID)
            or not isinstance(x.get("members"), list)
            for x in sessions
        ):
            return "every session needs an id (text, at most {} characters) and a members list".format(
                self.MAX_SESSION_ID
            )
        translations = data.get("translations") or {}
        if not isinstance(translations, dict) or any(
            not isinstance(t, dict)
            or not isinstance(t.get("entries") or {}, dict)
            or not isinstance(t.get("sessions") or {}, dict)
            or not all(
                isinstance(v, dict)
                and all(isinstance(x, (str, dict)) for x in v.values())
                for v in (t.get("entries") or {}).values()
            )
            or not all(isinstance(v, dict) for v in (t.get("sessions") or {}).values())
            for t in translations.values()
        ):
            return (
                "translations must map each locale to texts keyed by entry and item id"
            )
        return None

    def import_audit_guide(self, library_object: LoadedLibrary):
        AuditGuide.objects.create(
            library=library_object,
            urn=self.guide_data["urn"].lower(),
            provider=library_object.provider,
            locale=library_object.locale,
            default_locale=library_object.default_locale,
            **AuditGuide.fields_from(self.guide_data),
        )


class MetricDefinitionImporter:
    REQUIRED_FIELDS = {"ref_id", "urn"}
    CATEGORIES = set(_category[0] for _category in MetricDefinition.Category.choices)

    def __init__(self, metric_definition_data: dict, shipped: dict | None = None):
        self.metric_definition_data = metric_definition_data
        # Every definition of the library by URN: a formula may read one that
        # is imported after it.
        self.shipped = shipped or {}

    def is_valid(self) -> Union[str, None]:
        from metrology.derived import validate_formula

        if missing_fields := self.REQUIRED_FIELDS - set(
            self.metric_definition_data.keys()
        ):
            return "Missing the following fields : {}".format(", ".join(missing_fields))

        # A shipped formula is held to the same checks as one typed in: the
        # sampler would otherwise fail on it at every tick.
        formula_errors = validate_formula(
            self.metric_definition_data.get("datasets"),
            self.metric_definition_data.get("expression") or "",
            self.metric_definition_data.get("inputs"),
            shipped=self.shipped,
            own_urn=self.metric_definition_data.get("urn"),
        )
        if formula_errors:
            return "Invalid formula: {}".format(
                "; ".join(message for _code, message in formula_errors)
            )

        if (category := self.metric_definition_data.get("category")) is not None:
            if category not in MetricDefinitionImporter.CATEGORIES:
                return "Invalid category '{}', the category must be among the following list : {}".format(
                    category, ", ".join(MetricDefinitionImporter.CATEGORIES)
                )

        # For qualitative metrics, choices_definition is required
        if category == "qualitative":
            if not self.metric_definition_data.get("choices_definition"):
                return "Qualitative metrics require 'choices_definition' field"

    def import_metric_definition(self, library_object: LoadedLibrary):
        # Look up unit by name if provided
        unit = None
        if unit_name := self.metric_definition_data.get("unit"):
            unit = Terminology.objects.filter(
                name=unit_name,
                field_path=Terminology.FieldPath.METRIC_UNIT,
            ).first()

        MetricDefinition.objects.create(
            library=library_object,
            urn=self.metric_definition_data["urn"].lower(),
            ref_id=self.metric_definition_data["ref_id"],
            name=self.metric_definition_data.get("name"),
            description=self.metric_definition_data.get("description"),
            provider=library_object.provider,
            category=self.metric_definition_data.get("category", "quantitative"),
            unit=unit,
            choices_definition=self.metric_definition_data.get("choices_definition"),
            higher_is_better=self.metric_definition_data.get("higher_is_better"),
            default_target=self.metric_definition_data.get("default_target"),
            # A formula ships with its definition. Inputs name other
            # definitions by URN, resolved when an instance computes.
            datasets=self.metric_definition_data.get("datasets"),
            expression=self.metric_definition_data.get("expression") or "",
            inputs=self.metric_definition_data.get("inputs"),
            locale=library_object.locale,
            translations=self.metric_definition_data.get("translations", {}),
            default_locale=library_object.default_locale,
        )


# The couple (URN, locale) is unique. ===> Check this in the future
class RiskMatrixImporter:
    REQUIRED_FIELDS = {"ref_id", "urn", "json_definition"}
    MATRIX_FIELDS = {
        "probability",
        "impact",
        "risk",
        "grid",
        "strength_of_knowledge",
        "ebios_rm",
    }

    def __init__(self, risk_matrix_data: dict):
        self.risk_matrix_data = risk_matrix_data

    @staticmethod
    def is_valid_matrix(json_definition: dict) -> Union[str, None]:
        return None  # Do not verify anything for now

    def is_valid(self) -> Union[str, None]:
        return None  # Do not verify anything for now

        # Create function to check if the "JSON definition" of the matrix is wrong or not, this function will be called within this is_valid function and return an error string is an error occured or return None or success exactly like this one.

        if missing_fields := self.REQUIRED_FIELDS - set(self.risk_matrix_data.keys()):
            return "Missing the following fields : {}".format(", ".join(missing_fields))

    def import_risk_matrix(self, library_object: LoadedLibrary):
        matrix_data = {
            key: value
            for key, value in self.risk_matrix_data.items()
            if key in self.MATRIX_FIELDS
        }
        # update_or_create: identical to create() for normal loads (no row
        # exists yet) and adopts a pre-existing library-less matrix in place —
        # same row id, so risk assessments built on it stay attached (the
        # migration-wrapped / adopted-matrix path, mirroring the framework
        # importer). Adoption is restricted to genuinely library-less rows of
        # the same locale: a matrix URN that already belongs to a library (or
        # a different locale of one) is a real collision, so we preserve the
        # loader's historical hard failure rather than silently re-homing
        # another library's matrix.
        matrix_urn = self.risk_matrix_data["urn"].lower()
        existing = RiskMatrix.objects.filter(urn=matrix_urn).first()
        if existing is not None and (
            existing.library_id is not None or existing.locale != library_object.locale
        ):
            raise IntegrityError(
                f"Risk matrix {matrix_urn} already exists and belongs to a "
                f"library; cannot be adopted by {library_object.urn}"
            )
        matrix, created = RiskMatrix.objects.update_or_create(
            urn=matrix_urn,
            defaults=dict(
                library=library_object,
                folder=Folder.get_root_folder(),
                name=self.risk_matrix_data.get("name"),
                description=self.risk_matrix_data.get("description"),
                annotation=self.risk_matrix_data.get("annotation"),
                provider=library_object.provider,
                ref_id=self.risk_matrix_data.get("ref_id"),
                json_definition=matrix_data,
                is_enabled=self.risk_matrix_data.get("is_enabled", True),
                locale=library_object.locale,
                default_locale=library_object.default_locale,  # Change this in the future ?
                translations=self.risk_matrix_data.get("translations", {}),
            ),
        )
        logger.info(
            "Risk matrix created" if created else "Risk matrix adopted in place",
            matrix=matrix,
        )
        return matrix


class LibraryImporter:
    # The word "import" must be replaced by "load" in all classes/methods/variables declared in this file.

    REQUIRED_FIELDS = {"ref_id", "urn", "locale", "objects", "version"}
    OBJECT_FIELDS = [
        "ttp_catalogs",
        "tactics",
        "techniques",
        "threats",
        "reference_controls",
        "metric_definitions",
        "risk_matrix",  # This field name is deprecated
        "risk_matrices",
        "framework",  # This field name is deprecated
        "frameworks",
        "quick_forms",
        "requirement_mapping_set",  # This field name is deprecated
        "requirement_mapping_sets",
        "preset",
        "workflows",
        "audit_guides",
    ]
    NON_DEPRECATED_OBJECT_FIELDS = [
        field
        for field in OBJECT_FIELDS
        if field not in ["framework", "risk_matrix", "requirement_mapping_set"]
    ]

    def __init__(self, library: StoredLibrary):
        self._library = library
        self._frameworks = []
        self._quick_forms = []
        self._ttp_catalogs = []
        self._tactics = []
        self._techniques = []
        self._threats = []
        self._reference_controls = []
        self._metric_definitions = []
        self._risk_matrices = []
        self._requirement_mapping_sets = []
        self._workflows = []
        self._audit_guides = []

    def init_workflows(self, workflows: List[dict]) -> Union[str, None]:
        """Structural validation of workflow objects; actual
        creation happens in import_objects via the workflows app."""
        from automation.workflows.import_export import (
            WorkflowImportError,
            validate_workflow_document,
        )

        if not isinstance(workflows, list) or not workflows:
            return "objects.workflows must be a non-empty list"
        for index, entry in enumerate(workflows):
            try:
                validate_workflow_document(entry)
            except WorkflowImportError as e:
                return f"objects.workflows[{index}]: {e.message}"
        self._workflows = workflows

    def _init_referential(self, data, importer_cls, attr, label):
        importers, errors = [], []
        for index, item in enumerate(data):
            importer = importer_cls(item, index)
            importers.append(importer)
            if (error := importer.is_valid()) is not None:
                errors.append((index, error))
        setattr(self, attr, importers)
        if errors:
            index, error = errors[0]
            return (
                f"[{label.upper()}_ERROR] {len(errors)} invalid {label}"
                f"{'s' if len(errors) > 1 else ''} detected, entry {index + 1} "
                f"has the following error : {error}"
            )

    def init_ttp_catalogs(self, data) -> Union[str, None]:
        return self._init_referential(
            data, TTPCatalogImporter, "_ttp_catalogs", "ttp_catalog"
        )

    def init_tactics(self, data) -> Union[str, None]:
        return self._init_referential(data, TacticImporter, "_tactics", "tactic")

    def init_techniques(self, data) -> Union[str, None]:
        return self._init_referential(
            data, TechniqueImporter, "_techniques", "technique"
        )

    def init_threats(self, threats: List[dict]) -> Union[str, None]:
        threat_importers = []
        import_errors = []
        for index, threat_data in enumerate(threats):
            threat_importer = ThreatImporter(threat_data)
            threat_importers.append(threat_importer)
            if (threat_error := threat_importer.is_valid()) is not None:
                import_errors.append((index, threat_error))

        self._threats = threat_importers

        if import_errors:
            # We will have to think about error message internationalization later
            invalid_threat_index, invalid_threat_error = import_errors[0]
            return "[THREAT_ERROR] {} invalid threat{} detected, the {}{} threat has the following error : {}".format(
                len(import_errors),
                "s" if len(import_errors) > 1 else "",
                invalid_threat_index + 1,
                {1: "st", 2: "nd", 3: "rd"}.get(invalid_threat_index + 1, "th"),
                invalid_threat_error,
            )

    def init_reference_controls(
        self, reference_controls: List[dict]
    ) -> Union[str, None]:
        reference_controls_importers = []
        import_errors = []
        for index, reference_controls_data in enumerate(reference_controls):
            reference_control_importer = ReferenceControlImporter(
                reference_controls_data
            )
            reference_controls_importers.append(reference_control_importer)
            if (
                reference_control_error := reference_control_importer.is_valid()
            ) is not None:
                import_errors.append((index, reference_control_error))

        self._reference_controls = reference_controls_importers

        if import_errors:
            (
                invalid_reference_control_index,
                invalid_reference_control_error,
            ) = import_errors[0]
            return "[REFERENCE_CONTROL_ERROR] {} invalid reference control{} detected, the {}{} reference control has the following error : {}".format(
                len(import_errors),
                "s" if len(import_errors) > 1 else "",
                invalid_reference_control_index + 1,
                {1: "st", 2: "nd", 3: "rd"}.get(
                    invalid_reference_control_index + 1, "th"
                ),
                invalid_reference_control_error,
            )

    def init_metric_definitions(
        self, metric_definitions: List[dict]
    ) -> Union[str, None]:
        metric_definition_importers = []
        import_errors = []
        shipped = {
            str(data["urn"]).lower(): data
            for data in metric_definitions
            if isinstance(data, dict) and data.get("urn")
        }
        seen_urns = set()
        for index, metric_definition_data in enumerate(metric_definitions):
            metric_definition_importer = MetricDefinitionImporter(
                metric_definition_data, shipped
            )
            metric_definition_importers.append(metric_definition_importer)
            if (
                metric_definition_error := metric_definition_importer.is_valid()
            ) is not None:
                import_errors.append((index, metric_definition_error))
                continue
            urn = str(metric_definition_data["urn"]).lower()
            if urn in seen_urns:
                import_errors.append(
                    (index, "Duplicate URN (ref_id already used): {}".format(urn))
                )
            seen_urns.add(urn)

        self._metric_definitions = metric_definition_importers

        if import_errors:
            (
                invalid_metric_definition_index,
                invalid_metric_definition_error,
            ) = import_errors[0]
            return "[METRIC_DEFINITION_ERROR] {} invalid metric definition{} detected, the {}{} metric definition has the following error : {}".format(
                len(import_errors),
                "s" if len(import_errors) > 1 else "",
                invalid_metric_definition_index + 1,
                {1: "st", 2: "nd", 3: "rd"}.get(
                    invalid_metric_definition_index + 1, "th"
                ),
                invalid_metric_definition_error,
            )

    def init_risk_matrices(self, risk_matrices: List[dict]) -> Union[str, None]:
        risk_matrix_importers = []
        import_errors = []
        for index, risk_matrix_data in enumerate(risk_matrices):
            risk_matrix_importer = RiskMatrixImporter(risk_matrix_data)
            risk_matrix_importers.append(risk_matrix_importer)
            if (risk_matrix_error := risk_matrix_importer.is_valid()) is not None:
                import_errors.append((index, risk_matrix_error))

        self._risk_matrices = risk_matrix_importers

        if import_errors:
            invalid_risk_matrix_index, invalid_risk_matrix_error = import_errors[0]
            return "[RISK_MATRIX_ERROR] {} invalid matri{} detected, the {}{} risk matrix has the following error : {}".format(
                len(import_errors),
                "ces" if len(import_errors) > 1 else "x",
                invalid_risk_matrix_index + 1,
                {1: "st", 2: "nd", 3: "rd"}.get(invalid_risk_matrix_index + 1, "th"),
                invalid_risk_matrix_error,
            )

    def init_requirement_mapping_set(
        self, requirement_mapping_sets: List[dict]
    ) -> Union[str, None]:
        requirement_mapping_set_importers = []
        import_errors = []
        for index, requirement_mapping_set_data in enumerate(requirement_mapping_sets):
            requirement_mapping_set_importer = RequirementMappingSetImporter(
                requirement_mapping_set_data
            )
            requirement_mapping_set_importers.append(requirement_mapping_set_importer)
            if (
                requirement_mapping_set_error := requirement_mapping_set_importer.init()
            ) is not None:
                import_errors.append((index, requirement_mapping_set_error))

        self._requirement_mapping_sets = requirement_mapping_set_importers

        if import_errors:
            (
                invalid_requirement_mapping_set_index,
                invalid_requirement_mapping_set_error,
            ) = import_errors[0]
            return "[REQUIREMENT_MAPPING_SET_ERROR] {} invalid requirement mapping set{} detected, the {}{} requirement mapping set has the following error : {}".format(
                len(import_errors),
                "s" if len(import_errors) > 1 else "",
                invalid_requirement_mapping_set_index + 1,
                {1: "st", 2: "nd", 3: "rd"}.get(
                    invalid_requirement_mapping_set_index + 1, "th"
                ),
                invalid_requirement_mapping_set_error,
            )

    def init_framework(self, frameworks: List[dict]) -> Union[str, None]:
        framework_importers = []
        import_errors = []
        for index, framework_data in enumerate(frameworks):
            framework_importer = FrameworkImporter(framework_data)
            framework_importers.append(framework_importer)
            if framework_error := framework_importer.init():
                import_errors.append((index, framework_error))

        self._frameworks = framework_importers

        if import_errors:
            invalid_framework_index, invalid_framework_error = import_errors[0]
            return "[FRAMEWORK_ERROR] {} invalid framework{} detected, the {}{} framework has the following error : {}".format(
                len(import_errors),
                "s" if len(import_errors) > 1 else "",
                invalid_framework_index + 1,
                {1: "st", 2: "nd", 3: "rd"}.get(invalid_framework_index + 1, "th"),
                invalid_framework_error,
            )

    def init_quick_forms(self, quick_forms: List[dict]) -> Union[str, None]:
        importers = []
        import_errors = []
        for index, quick_form_data in enumerate(quick_forms):
            if not isinstance(quick_form_data, dict):
                import_errors.append((index, "must be an object"))
                continue
            importer = QuickFormImporter(quick_form_data)
            importers.append(importer)
            if (error := importer.init()) is not None:
                import_errors.append((index, error))
        self._quick_forms = importers
        if import_errors:
            index, error = import_errors[0]
            ordinal = {1: "st", 2: "nd", 3: "rd"}.get(index + 1, "th")
            return (
                f"[QUICK_FORM_ERROR] {len(import_errors)} invalid quick form"
                f"{'s' if len(import_errors) > 1 else ''} detected, the "
                f"{index + 1}{ordinal} quick form has the following error : {error}"
            )
        return None

    def init(self) -> Union[str, None]:
        """missing_fields = self.REQUIRED_FIELDS - set(self._library_data.keys())
        if missing_fields:
            return "The following fields are missing in the library: {}".format(
                ", ".join(missing_fields)
            )"""

        library_objects = self._library.content

        # Guard against double-serialised content (old databases may store JSON as a string)
        if isinstance(library_objects, str):
            library_objects = json.loads(library_objects)

        # Preset-only libraries don't need regular object imports
        if "preset" in library_objects and not any(
            object_field in library_objects for object_field in self.OBJECT_FIELDS
        ):
            return None

        if not any(
            object_field in library_objects for object_field in self.OBJECT_FIELDS
        ):
            return "The library 'objects' field data must contain at least one of the following fields : {}".format(
                ", ".join(self.OBJECT_FIELDS)
            )

        if "framework" in library_objects and "frameworks" in library_objects:
            return (
                "A library can't have both 'framework' and 'frameworks' objects fields."
            )

        if keys_found := [
            key for key in ["framework", "frameworks"] if key in library_objects
        ]:
            framework_data = library_objects[keys_found[0]]
            if isinstance(framework_data, str):
                return f"[FRAMEWORK_ERROR] The '{keys_found[0]}' field must be a dict or list, not a string. The stored library data may be corrupted."
            if isinstance(framework_data, dict):
                framework_data = [framework_data]
            if (
                framework_import_error := self.init_framework(framework_data)
            ) is not None:
                logger.error("Framework import error", error=framework_import_error)
                return framework_import_error

        if "quick_forms" in library_objects:
            quick_forms_data = library_objects["quick_forms"]
            if isinstance(quick_forms_data, dict):
                quick_forms_data = [quick_forms_data]
            if not isinstance(quick_forms_data, list):
                return "[QUICK_FORM_ERROR] The 'quick_forms' field must be a list."
            if (error := self.init_quick_forms(quick_forms_data)) is not None:
                logger.error("Quick form import error", error=error)
                return error

        if (
            "requirement_mapping_set" in library_objects
            and "requirement_mapping_sets" in library_objects
        ):
            return "A library can't have both 'requirement_mapping_set' and 'requirement_mapping_sets' objects fields."

        if keys_found := [
            key
            for key in ["requirement_mapping_set", "requirement_mapping_sets"]
            if key in library_objects
        ]:
            requirement_mapping_set_data = library_objects[keys_found[0]]
            if isinstance(requirement_mapping_set_data, dict):
                # For backward-compatibility
                requirement_mapping_set_data = [requirement_mapping_set_data]
            if (
                requirement_mapping_set_import_error
                := self.init_requirement_mapping_set(requirement_mapping_set_data)
            ) is not None:
                logger.error(
                    "Requirement mapping set import error",
                    error=requirement_mapping_set_import_error,
                )
                return requirement_mapping_set_import_error

        for key, initialiser in (
            ("ttp_catalogs", self.init_ttp_catalogs),
            ("tactics", self.init_tactics),
            ("techniques", self.init_techniques),
        ):
            if key in library_objects:
                if (error := initialiser(library_objects[key])) is not None:
                    logger.error("TTP import error", key=key, error=error)
                    return error

        if "threats" in library_objects:
            threat_data = library_objects["threats"]
            if (threat_import_error := self.init_threats(threat_data)) is not None:
                logger.error("Threat import error", error=threat_import_error)
                return threat_import_error

        if "risk_matrix" in library_objects and "risk_matrices" in library_objects:
            return "A library can't have both 'risk_matrix' and 'risk_matrices' objects fields."

        if keys_found := [
            key for key in ["risk_matrix", "risk_matrices"] if key in library_objects
        ]:
            risk_matrix_data = library_objects[keys_found[0]]
            if isinstance(risk_matrix_data, str):
                return f"[RISK_MATRIX_ERROR] The '{keys_found[0]}' field must be a dict or list, not a string. The stored library data may be corrupted."
            if isinstance(risk_matrix_data, dict):
                # Handle risk matrix as dict for consistency (it would be bad for "risk_matrix" to not accept a dict but allowing it for "framework" and "requiremnt_mapping_set")
                risk_matrix_data = [risk_matrix_data]
            if (
                risk_matrix_import_error := self.init_risk_matrices(risk_matrix_data)
            ) is not None:
                return risk_matrix_import_error

        if "reference_controls" in library_objects:
            reference_control_data = library_objects["reference_controls"]
            if (
                reference_control_import_error := self.init_reference_controls(
                    reference_control_data
                )
            ) is not None:
                return reference_control_import_error

        if "audit_guides" in library_objects:
            if not isinstance(library_objects["audit_guides"], list):
                return "[AUDIT_GUIDE_ERROR] audit_guides must be a list"
            importers = [AuditGuideImporter(g) for g in library_objects["audit_guides"]]
            self._audit_guides = importers
            urns = [
                str(g.get("urn")).lower()
                for g in library_objects["audit_guides"]
                if isinstance(g, dict)
            ]
            if len(set(urns)) != len(urns):
                return "[AUDIT_GUIDE_ERROR] two audit guides share a URN"
            for index, importer in enumerate(importers):
                if (error := importer.is_valid()) is not None:
                    return "[AUDIT_GUIDE_ERROR] audit guide {}: {}".format(
                        index + 1, error
                    )

        if "metric_definitions" in library_objects:
            metric_definition_data = library_objects["metric_definitions"]
            if (
                metric_definition_import_error := self.init_metric_definitions(
                    metric_definition_data
                )
            ) is not None:
                return metric_definition_import_error

        if "workflows" in library_objects:
            if (
                workflow_import_error := self.init_workflows(
                    library_objects["workflows"]
                )
            ) is not None:
                return workflow_import_error

    def check_and_import_dependencies(self) -> Union[str, None]:
        """Check and import library dependencies."""
        content = self._library.content
        if isinstance(content, str):
            content = json.loads(content)
        # A mapping-only library must not pull its two frameworks in; one that
        # also carries a framework (a mapped clone) needs its dependencies.
        mapping_keys = {"requirement_mapping_set", "requirement_mapping_sets"}
        mapping_only = any(content.get(key) for key in mapping_keys) and not any(
            value for key, value in content.items() if key not in mapping_keys
        )
        if not self._library.dependencies or mapping_only:
            return None

        def pick(rows):
            return min(
                rows,
                key=lambda row: (
                    row.locale != self._library.locale,
                    not row.default_locale,
                    -row.version,
                ),
                default=None,
            )

        for dependency_urn in self._library.dependencies:
            if not LoadedLibrary.objects.filter(urn=dependency_urn).exists():
                dependency = pick(StoredLibrary.objects.filter(urn=dependency_urn))
                if dependency is None:
                    return f"ERROR: Stored Library with URN {dependency_urn} does not exist"
                if (error_msg := dependency.load()) is not None:
                    return error_msg
            else:
                # try to update the dependency, because we might need the last version for the main library
                dependency = pick(LoadedLibrary.objects.filter(urn=dependency_urn))
                if (error_msg := dependency.update()) not in [
                    None,
                    "libraryHasNoUpdate",
                ]:
                    return error_msg

    def create_or_update_library(self):
        """Create or update the library object."""
        _urn = self._library.urn
        _locale = self._library.locale
        _default_locale = not LoadedLibrary.objects.filter(urn=_urn).exists()

        logger.info(
            "Loading library",
            urn=_urn,
            locale=_locale,
            default_locale=_default_locale,
            library=self._library,
        )
        library_object, _created = LoadedLibrary.objects.update_or_create(
            defaults={
                "ref_id": self._library.ref_id,
                "name": self._library.name,
                "description": self._library.description,
                "urn": _urn,
                "locale": _locale,
                "default_locale": _default_locale,
                "version": self._library.version,
                "provider": self._library.provider,
                "packager": self._library.packager,
                "publication_date": self._library.publication_date,
                "copyright": self._library.copyright,
                "folder": Folder.get_root_folder(),  # TODO: make this configurable,
                "builtin": self._library.builtin,
                "objects_meta": self._library.objects_meta,
                "translations": self._library.translations,
            },
            urn=_urn,
            locale=_locale,
        )
        return library_object

    def import_objects(self, library_object: LoadedLibrary):
        """Import library objects."""

        for ttp_catalog in self._ttp_catalogs:
            ttp_catalog.import_object(library_object)

        for tactic in self._tactics:
            tactic.import_object(library_object)

        for technique in self._techniques:
            technique.import_object(library_object)

        for threat in self._threats:
            threat.import_threat(library_object)

        for reference_control in self._reference_controls:
            reference_control.import_reference_control(library_object)

        for audit_guide in self._audit_guides:
            audit_guide.import_audit_guide(library_object)

        # after reference controls: techniques link to them and to parents
        for technique in self._techniques:
            technique.link_object()

        for metric_definition in self._metric_definitions:
            metric_definition.import_metric_definition(library_object)

        for risk_matrix in self._risk_matrices:
            risk_matrix.import_risk_matrix(library_object)

        for framework in self._frameworks:
            framework.import_framework(library_object)

        for quick_form in self._quick_forms:
            quick_form.import_quick_form(library_object)

        for requirement_mapping_set in self._requirement_mapping_sets:
            requirement_mapping_set.load(library_object)

        # Workflows divorce at load: created as plain user documents
        # with provenance stamped, no FK to the library — unload leaves them,
        # update never mutates them.
        if self._workflows:
            from iam.models import Folder as IamFolder

            from automation.workflows.import_export import import_workflow

            for entry in self._workflows:
                _workflow, warnings = import_workflow(
                    entry,
                    IamFolder.get_root_folder(),
                    source_version=self._library.version,
                )
                for warning in warnings:
                    logger.warning(
                        "Workflow library load warning",
                        library=self._library.urn,
                        warning=warning,
                    )

    @transaction.atomic
    def _import_library(self):
        library_object = self.create_or_update_library()
        self.import_objects(library_object)
        if dependencies := self._library.dependencies:
            library_object.dependencies.set(
                LoadedLibrary.objects.filter(urn__in=dependencies)
            )
        if self._library.is_preset:
            upsert_preset_from_stored_library(self._library)

    def import_library(self):
        """Main method to import a library."""
        if (error_message := self.init()) is not None:
            return error_message  # This error check should be done when storing the Library but no after.
        print("::: Getting Dependencies :::")
        error_msg = self.check_and_import_dependencies()
        print("::: Dependencies are ok :::")
        if error_msg is not None:
            return error_msg

        from automation.workflows.graph import GraphValidationError
        from automation.workflows.import_export import WorkflowImportError

        for _ in range(10):
            try:
                self._import_library()
                break
            except OperationalError as e:
                if e.args and e.args[0] == "database is locked":
                    time.sleep(3)
                else:
                    raise e
            except (WorkflowImportError, GraphValidationError) as e:
                # A malformed workflow object must surface as the error-string
                # contract, not a 500 (structural checks run at init_workflows,
                # but save_graph can still reject at load).
                logger.error(
                    "Workflow library load error", error=e, library=self._library
                )
                return getattr(e, "message", str(e))
            except Exception as e:
                logger.error("Library import error", error=e, library=self._library)
                raise e
