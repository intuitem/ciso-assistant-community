from typing import (
    Union,
    List,
    Optional,
)


from django.db import transaction

from iam.models import Folder


from core.quick_form_scoring import (
    normalize_page_aggregation,
)

from ..utils import (
    update_selected_implementation_groups,
)
from collections import defaultdict
from .assessments import (
    Campaign,
    ComplianceAssessment,
    RequirementAssessment,
    rescale_score,
)
from .base import _sync_questions_from_data, defer_outcome_evaluation, logger
from .library import LoadedLibrary, StoredLibrary
from .operations import Answer, AuditGuide, QuickFormResponse
from .referential import (
    Framework,
    Question,
    QuestionChoice,
    QuickForm,
    QuickFormPage,
    ReferenceControl,
    RequirementMapping,
    RequirementMappingSet,
    RequirementNode,
    RiskMatrix,
    Terminology,
    Threat,
)


class LibraryUpdater:
    class ScoreChangeDetected(Exception):
        """Exception raised when score boundaries change, requiring user decision"""

        def __init__(
            self, framework_urn, prev_scores, new_scores, affected_assessments
        ):
            self.framework_urn = framework_urn
            self.prev_scores = prev_scores
            self.new_scores = new_scores
            self.affected_assessments = affected_assessments
            self.strategies = [
                {"name": "clamp", "description": "clampDescription", "action": "clamp"},
                {"name": "reset", "description": "resetDescription", "action": "reset"},
                {
                    "name": "ruleOfThree",
                    "description": "ruleOfThreeDescription",
                    "action": "rule_of_three",
                },
            ]
            super().__init__("Score boundaries changed, user decision required")

    def __init__(
        self,
        old_library: "LoadedLibrary",
        new_library: StoredLibrary,
        strategy: Optional[str] = None,
    ):
        self.old_library = old_library
        self.new_library = new_library
        self.strategy = strategy
        new_library_content = self.new_library.content
        self.dependencies: List[str] = self.new_library.dependencies or []
        self.i18n_object_dict = {
            "locale": self.old_library.locale,
            "default_locale": self.old_library.default_locale,
        }
        self.referential_object_dict = {
            "provider": self.new_library.provider,
        }

        # The "framework" field will be ignored if the "frameworks" field is defined.
        self.new_frameworks = new_library_content.get(
            "frameworks"
        ) or new_library_content.get("framework")
        if isinstance(self.new_frameworks, dict):
            self.new_frameworks = [self.new_frameworks]

        # The "risk_matrix" field will be ignored if the "risk_matrices" field is defined.
        self.new_matrices = new_library_content.get(
            "risk_matrices"
        ) or new_library_content.get("risk_matrix")
        if isinstance(self.new_matrices, dict):
            self.new_matrices = [self.new_matrices]

        # The "requirement_mapping_sets" field will be ignored if the "requirement_mapping_set" field is defined.
        self.new_requirement_mapping_sets = new_library_content.get(
            "requirement_mapping_sets"
        ) or new_library_content.get("requirement_mapping_set")
        if isinstance(self.new_requirement_mapping_sets, dict):
            self.new_requirement_mapping_sets = [self.new_requirement_mapping_sets]

        self.ttp_catalogs = new_library_content.get("ttp_catalogs", [])
        self.tactics = new_library_content.get("tactics", [])
        self.techniques = new_library_content.get("techniques", [])
        self.threats = new_library_content.get("threats", [])
        self.reference_controls = new_library_content.get("reference_controls", [])
        self.metric_definitions = new_library_content.get("metric_definitions", [])
        self.audit_guides = new_library_content.get("audit_guides", [])

        self.new_quick_forms = new_library_content.get("quick_forms")
        if isinstance(self.new_quick_forms, dict):
            self.new_quick_forms = [self.new_quick_forms]

    def update_dependencies(self) -> Union[str, None]:
        for dependency_urn in self.dependencies:
            possible_dependencies = [*LoadedLibrary.objects.filter(urn=dependency_urn)]
            if (
                not possible_dependencies
            ):  # This part of the code hasn't been tested yet
                stored_dependencies = [
                    *StoredLibrary.objects.filter(urn=dependency_urn)
                ]
                if not stored_dependencies:
                    return "dependencyNotFound"
                dependency = stored_dependencies[0]
                for i in range(1, len(stored_dependencies)):
                    stored_dependency = stored_dependencies[i]
                    if stored_dependency.locale == self.old_library.locale:
                        dependency = stored_dependency
                if error_msg := dependency.load():
                    return error_msg
                continue

            dependency = possible_dependencies[0]
            for i in range(1, len(possible_dependencies)):
                possible_dependency = possible_dependencies[i]
                if possible_dependency.locale == self.old_library.locale:
                    dependency = possible_dependency

            if (error_msg := dependency.update(self.strategy)) not in [
                None,
                "libraryHasNoUpdate",
            ]:
                return error_msg

    def _resolve_ref(self, model, urn, field, referrer):
        # absent clears the link; unresolvable is a data bug
        if not urn:
            return None
        obj = model.objects.filter(urn=urn.lower()).first()
        if obj is None:
            raise ValueError(f"Unknown {field} '{urn}' referenced in '{referrer}'.")
        return obj

    def update_ttp_catalogs(self):
        from sec_intel.models import TTPCatalog

        for catalog in self.ttp_catalogs:
            TTPCatalog.objects.update_or_create(
                urn=catalog["urn"].lower(),
                defaults=catalog,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **catalog,
                    "library": self.old_library,
                },
            )

    def update_tactics(self):
        from sec_intel.models import TTPCatalog, Tactic

        for index, tactic in enumerate(self.tactics):
            fields = {k: v for k, v in tactic.items() if k != "catalog_urn"}
            fields.setdefault("order_id", index)
            fields["catalog"] = self._resolve_ref(
                TTPCatalog, tactic.get("catalog_urn"), "TTP catalog", tactic["urn"]
            )
            Tactic.objects.update_or_create(
                urn=tactic["urn"].lower(),
                defaults=fields,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **fields,
                    "library": self.old_library,
                },
            )

    def update_techniques(self):
        from sec_intel.models import TTPCatalog, Tactic, Technique

        # not concrete fields, so they cannot go through update_or_create()
        deferred_keys = ("catalog_urn", "parent_urn", "tactics", "reference_controls")
        pending = {}

        for index, technique in enumerate(self.techniques):
            deferred = {key: technique.get(key) for key in deferred_keys}
            fields = {k: v for k, v in technique.items() if k not in deferred_keys}
            fields.setdefault("order_id", index)
            # omitted fields must reset, not stay stale
            fields.setdefault("is_deprecated", False)
            for clearable in ("description", "annotation", "groups"):
                fields.setdefault(clearable, None)
            fields["catalog"] = self._resolve_ref(
                TTPCatalog, deferred["catalog_urn"], "TTP catalog", technique["urn"]
            )
            obj, _ = Technique.objects.update_or_create(
                urn=technique["urn"].lower(),
                defaults=fields,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **fields,
                    "library": self.old_library,
                },
            )
            pending[obj] = deferred

        for obj, deferred in pending.items():
            obj.parent = self._resolve_ref(
                Technique, deferred["parent_urn"], "parent technique", obj.urn
            )
            obj.save(update_fields=["parent"])
            for field, model in (
                ("tactics", Tactic),
                ("reference_controls", ReferenceControl),
            ):
                targets = model.objects.filter(
                    urn__in=[u.lower() for u in deferred[field] or []]
                )
                if targets.exists() or getattr(obj, field).exists():
                    getattr(obj, field).set(targets)

        # flagged rather than deleted: user data may point at these
        incoming = {t["urn"].lower() for t in self.techniques}
        if incoming:
            Technique.objects.filter(library=self.old_library).exclude(
                urn__in=incoming
            ).update(is_deprecated=True)

    def update_threats(self):
        for threat in self.threats:
            normalized_urn = threat["urn"].lower()
            Threat.objects.update_or_create(
                urn=normalized_urn,
                defaults=threat,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **threat,
                    "library": self.old_library,
                },
            )

    def update_reference_controls(self):
        for reference_control in self.reference_controls:
            normalized_urn = reference_control["urn"].lower()
            ReferenceControl.objects.update_or_create(
                urn=normalized_urn,
                defaults=reference_control,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **reference_control,
                    "library": self.old_library,
                },
            )

    def audit_guides_error(self) -> str | None:
        """Refuse, before anything changes, guides that would break the pre-read
        or take over a guide another library owns."""
        from library.utils import AuditGuideImporter

        guides = self.audit_guides
        if not isinstance(guides, list) or any(
            AuditGuideImporter(g).is_valid() for g in guides
        ):
            return "invalidLibraryUpdate"
        urns = [g["urn"].lower() for g in guides]
        if (
            len(set(urns)) != len(urns)
            or AuditGuide.objects.filter(urn__in=urns)
            .exclude(library=self.old_library)
            .exists()
        ):
            return "invalidLibraryUpdate"
        return None

    def update_audit_guides(self):
        # Guides the new version no longer ships go, so none lingers to compete.
        AuditGuide.objects.filter(library=self.old_library).exclude(
            urn__in=[g["urn"].lower() for g in self.audit_guides]
        ).delete()
        for guide in self.audit_guides:
            fields = AuditGuide.fields_from(guide)
            AuditGuide.objects.update_or_create(
                urn=guide["urn"].lower(),
                defaults=fields,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **fields,
                    "library": self.old_library,
                },
            )

    def update_metric_definitions(self):
        from metrology.models import MetricDefinition

        for metric_definition in self.metric_definitions:
            normalized_urn = metric_definition["urn"].lower()
            # Handle unit lookup by name
            unit = None
            if unit_name := metric_definition.get("unit"):
                unit = Terminology.objects.filter(
                    name=unit_name,
                    field_path=Terminology.FieldPath.METRIC_UNIT,
                ).first()
                metric_definition = {**metric_definition, "unit": unit}
            else:
                metric_definition = {**metric_definition}
                metric_definition.pop("unit", None)

            MetricDefinition.objects.update_or_create(
                urn=normalized_urn,
                defaults=metric_definition,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **metric_definition,
                    "library": self.old_library,
                },
            )

    @staticmethod
    def prune_stale_implementation_groups(framework, compliance_assessments):
        """Drop selected IG ref_ids that the updated framework no longer defines.

        A renamed ref_id is indistinguishable from a removed one, so both are dropped;
        the selection has to be made again by the user.
        """
        from automation.models import PostureAssessment

        valid_implementation_groups = {
            group.get("ref_id")
            for group in framework.implementation_groups_definition or []
            if isinstance(group, dict) and group.get("ref_id")
        }

        for model, objects in (
            (ComplianceAssessment, compliance_assessments),
            (PostureAssessment, PostureAssessment.objects.filter(framework=framework)),
        ):
            stale_objects = []
            for obj in objects:
                selected_groups = obj.selected_implementation_groups or []
                cleaned_groups = [
                    group
                    for group in selected_groups
                    if group in valid_implementation_groups
                ]
                if cleaned_groups != selected_groups:
                    obj.selected_implementation_groups = cleaned_groups
                    stale_objects.append(obj)

            if stale_objects:
                model.objects.bulk_update(
                    stale_objects,
                    ["selected_implementation_groups"],
                    batch_size=100,
                )

        # Campaign entries are {"value": <ref_id>, "framework": <framework id>} and
        # span several frameworks, so only this framework's entries are pruned.
        framework_id = str(framework.id)
        stale_campaigns = []
        for campaign in Campaign.objects.filter(frameworks=framework):
            selected_groups = campaign.selected_implementation_groups or []
            cleaned_groups = [
                group
                for group in selected_groups
                if not (
                    isinstance(group, dict) and group.get("framework") == framework_id
                )
                or group.get("value") in valid_implementation_groups
            ]
            if cleaned_groups != selected_groups:
                campaign.selected_implementation_groups = cleaned_groups
                stale_campaigns.append(campaign)

        if stale_campaigns:
            Campaign.objects.bulk_update(
                stale_campaigns,
                ["selected_implementation_groups"],
                batch_size=100,
            )

    def update_frameworks(self):
        """
        Update frameworks with score change handling.

         Behavior (score-boundary updates only)
            self.strategy: One of:
                - None: Check for changes and raise exception if detected
                - 'clamp': Clamp existing scores to new boundaries (default behavior)
                - 'reset': Reset all scores to None
                - 'rule_of_three': Apply proportional scaling from old to new range
        """
        for new_framework in self.new_frameworks:
            with transaction.atomic():
                requirement_nodes = new_framework["requirement_nodes"]
                framework_dict = {**new_framework}
                del framework_dict["requirement_nodes"]
                framework_dict["urn"] = framework_dict["urn"].lower()
                if "outcomes_definition" not in framework_dict:
                    framework_dict["outcomes_definition"] = []
                # An omitted IG definition means that the framework no longer defines implementation groups.
                framework_dict.setdefault("implementation_groups_definition", None)
                # Same for the result rule: dropping the key reverts to the default.
                framework_dict.setdefault(
                    "result_aggregation", Framework.ResultAggregation.PER_ANSWER
                )
                Framework.validate_result_aggregation(
                    framework_dict["result_aggregation"]
                )
                # Same for the scoring properties: omitted means back to the defaults.
                framework_dict.setdefault("score_scale_locked", False)
                framework_dict.setdefault("score_calculation_method", "average")
                framework_dict.setdefault("anchor_na_to_target", False)
                framework_dict.setdefault("target_score", None)
                Framework.validate_score_calculation_method(
                    framework_dict["score_calculation_method"]
                )
                Framework.validate_scoring_defaults(
                    min_score=framework_dict.get("min_score", 0),
                    max_score=framework_dict.get("max_score", 100),
                    anchor_na_to_target=framework_dict["anchor_na_to_target"],
                    target_score=framework_dict["target_score"],
                    implementation_groups_definition=framework_dict[
                        "implementation_groups_definition"
                    ],
                )
                prev_fw = Framework.objects.filter(urn=framework_dict["urn"]).first()
                prev_min = getattr(prev_fw, "min_score", None)
                prev_max = getattr(prev_fw, "max_score", None)
                prev_def = getattr(prev_fw, "scores_definition", None)
                had_outcomes = bool(getattr(prev_fw, "outcomes_definition", None))
                prev_aggregation = getattr(prev_fw, "result_aggregation", None)

                new_framework, _ = Framework.objects.update_or_create(
                    urn=framework_dict["urn"],
                    defaults=framework_dict,
                    create_defaults={
                        **self.referential_object_dict,
                        **self.i18n_object_dict,
                        **framework_dict,
                        "library": self.old_library,
                    },
                )

                aggregation_changed = (
                    prev_fw is not None
                    and prev_aggregation != new_framework.result_aggregation
                )

                # update requirement_nodes
                requirement_node_urns = set(
                    rc.urn.lower()
                    for rc in RequirementNode.objects.filter(framework=new_framework)
                )
                new_requirement_node_urns = set(
                    rc["urn"].lower() for rc in requirement_nodes
                )
                deleted_requirement_node_urns = (
                    requirement_node_urns - new_requirement_node_urns
                )

                for requirement_node_urn in deleted_requirement_node_urns:
                    requirement_node = RequirementNode.objects.filter(
                        urn=requirement_node_urn
                    ).first()
                    if requirement_node is not None:
                        requirement_node.delete()

                involved_library_urns = [*self.dependencies, self.old_library.urn]
                involved_libraries = LoadedLibrary.objects.filter(
                    urn__in=involved_library_urns
                )
                objects_tracked = {}

                for threat in Threat.objects.filter(library__in=involved_libraries):
                    objects_tracked[threat.urn.lower()] = threat

                for rc in ReferenceControl.objects.filter(
                    library__in=involved_libraries
                ):
                    objects_tracked[rc.urn.lower()] = rc

                compliance_assessments = [
                    *ComplianceAssessment.objects.filter(
                        framework=new_framework
                    ).select_related("folder", "perimeter")
                ]

                self.prune_stale_implementation_groups(
                    new_framework, compliance_assessments
                )

                if had_outcomes or new_framework.outcomes_definition:
                    for ca in compliance_assessments:
                        defer_outcome_evaluation(ca.pk)

                existing_requirement_node_objects = {
                    rn.urn.lower(): rn
                    for rn in RequirementNode.objects.filter(framework=new_framework)
                }
                question_urns_by_node_id = defaultdict(set)
                for node_id, question_urn in Question.objects.filter(
                    requirement_node__framework=new_framework
                ).values_list("requirement_node_id", "urn"):
                    question_urns_by_node_id[node_id].add(question_urn)
                existing_requirement_assessment_objects = defaultdict(list)
                for ra in RequirementAssessment.objects.filter(
                    requirement__framework=new_framework
                ).select_related("compliance_assessment", "requirement__framework"):
                    existing_requirement_assessment_objects[
                        ra.requirement.urn.lower()
                    ].append(ra)

                requirement_assessment_objects_to_create = []
                requirement_assessment_objects_to_update = []
                # Parallel set for O(1) dedup; `ra not in <list>` is O(N) via Django __eq__.
                ra_pks_to_update = set()
                answers_changed_ca_ids = set()
                requirement_node_objects_to_update = []
                order_id = 0
                all_fields_to_update = set()
                # Omitting one of these nullable fields in a new version must clear its previous value.
                # min_score/max_score are kept: existing scores were recorded on that scale.
                clearable_requirement_node_fields = (
                    "ref_id",
                    "name",
                    "description",
                    "annotation",
                    "typical_evidence",
                    "visibility_expression",
                    "implementation_groups",
                    "scores_definition_ref",
                    "target_score",
                )
                requirement_node_defaults = {
                    "weight": 1,
                    "importance": RequirementNode.Importance.UNDEFINED,
                    "display_mode": RequirementNode.DisplayMode.DEFAULT,
                    "evidence_required": False,
                }

                # Check if score boundaries changed (triggers warning + strategy prompt)
                score_boundaries_changed = (
                    prev_min != new_framework.min_score
                    or prev_max != new_framework.max_score
                )
                scores_definition_changed = prev_def != new_framework.scores_definition

                # If scores changed and no strategy provided, raise exception for frontend to handle
                if (
                    score_boundaries_changed
                    and self.strategy is None
                    and compliance_assessments
                ):
                    # Check which assessments would be affected
                    affected_cas = [
                        ca
                        for ca in compliance_assessments
                        if (ca.min_score == prev_min and ca.max_score == prev_max)
                    ]

                    if affected_cas:
                        raise self.ScoreChangeDetected(
                            framework_urn=new_framework.urn,
                            prev_scores={
                                "min_score": prev_min,
                                "max_score": prev_max,
                                "scores_definition": prev_def,
                            },
                            new_scores={
                                "min_score": new_framework.min_score,
                                "max_score": new_framework.max_score,
                                "scores_definition": new_framework.scores_definition,
                            },
                            affected_assessments=[ca.id for ca in affected_cas],
                        )

                # Update compliance assessments score boundaries
                compliance_assessments_to_update = []
                ca_with_scale_change = []
                ca_bounds = {}
                for ca in compliance_assessments:
                    # preserve user overrides: update only if CA still equals previous framework defaults
                    scale_on_prev_defaults = (
                        ca.min_score == prev_min and ca.max_score == prev_max
                    )
                    # An empty definition means "no labels" whether stored as [] or None.
                    definition_on_prev_defaults = (ca.scores_definition or None) == (
                        prev_def or None
                    )
                    preset_dropped = False

                    needs_update = False
                    if scale_on_prev_defaults and score_boundaries_changed:
                        ca.min_score = new_framework.min_score
                        ca.max_score = new_framework.max_score
                        needs_update = True
                        ca_with_scale_change.append(ca)
                        # The audit follows the framework now; a preset's catalog
                        # labels (and wording overrides) no longer apply.
                        if ca.score_scale_preset:
                            ca.score_scale_preset = None
                            preset_dropped = True
                    # Labels only follow the framework together with its range:
                    # an audit on its own range keeps its own (possibly empty)
                    # labels, even when that range matches the new framework's.
                    range_follows = scale_on_prev_defaults
                    if (
                        (
                            definition_on_prev_defaults
                            and range_follows
                            and not ca.score_scale_preset
                        )
                        or preset_dropped
                    ) and (scores_definition_changed or preset_dropped):
                        ca.scores_definition = new_framework.scores_definition
                        needs_update = True
                    if needs_update:
                        compliance_assessments_to_update.append(ca)

                if compliance_assessments_to_update:
                    ComplianceAssessment.objects.bulk_update(
                        compliance_assessments_to_update,
                        [
                            "min_score",
                            "max_score",
                            "scores_definition",
                            "score_scale_preset",
                        ],
                        batch_size=100,
                    )
                    ca_bounds = {
                        ca.id: (
                            (
                                ca.min_score
                                if ca.min_score is not None
                                else (
                                    new_framework.min_score
                                    if new_framework.min_score is not None
                                    else 0
                                )
                            ),
                            (
                                ca.max_score
                                if ca.max_score is not None
                                else (
                                    new_framework.max_score
                                    if new_framework.max_score is not None
                                    else 100
                                )
                            ),
                        )
                        for ca in ca_with_scale_change
                    }

                # main loop by requirement_node
                for requirement_node in requirement_nodes:
                    urn = requirement_node["urn"].lower()
                    questions = requirement_node.get("questions")

                    requirement_node_dict = {
                        k: v
                        for k, v in requirement_node.items()
                        if k
                        not in [
                            "urn",
                            "depth",
                            "reference_controls",
                            "threats",
                            "questions",
                        ]
                    }
                    if requirement_node_dict.get("parent_urn"):
                        requirement_node_dict["parent_urn"] = requirement_node_dict[
                            "parent_urn"
                        ].lower()
                    requirement_node_dict["order_id"] = order_id
                    order_id += 1
                    # Omitted or explicit null falls back to the default.
                    for field, default in requirement_node_defaults.items():
                        if requirement_node_dict.get(field) is None:
                            requirement_node_dict[field] = default
                    # Same strict parse as the importer.
                    requirement_node_dict["evidence_required"] = (
                        requirement_node_dict["evidence_required"] is True
                    )

                    if urn in existing_requirement_node_objects:
                        requirement_node_object = existing_requirement_node_objects[urn]
                        # Consider omissions before applying imported values.
                        for field in clearable_requirement_node_fields:
                            requirement_node_dict.setdefault(field, None)
                        for key, value in requirement_node_dict.items():
                            setattr(requirement_node_object, key, value)
                        requirement_node_object.clean()
                        all_fields_to_update.update(requirement_node_dict.keys())
                        requirement_node_objects_to_update.append(
                            requirement_node_object
                        )
                    else:
                        requirement_node_object = RequirementNode.objects.create(
                            urn=urn,
                            framework=new_framework,
                            **self.referential_object_dict,
                            **self.i18n_object_dict,
                            **requirement_node_dict,
                        )
                        requirement_node_object.clean()
                        for ca in compliance_assessments:
                            requirement_assessment_objects_to_create.append(
                                RequirementAssessment(
                                    compliance_assessment=ca,
                                    requirement=requirement_node_object,
                                    folder=(
                                        ca.folder
                                        or (
                                            ca.perimeter.folder
                                            if ca.perimeter
                                            else Folder.get_root_folder()
                                        )
                                    ),
                                )
                            )

                    # A node that lost all its questions omits the key.
                    if (
                        questions is None
                        and requirement_node_object.pk in question_urns_by_node_id
                    ):
                        questions = {}

                    previous_question_urns = question_urns_by_node_id.get(
                        requirement_node_object.pk, set()
                    )

                    # Sync questions for both new and existing nodes
                    if questions is not None:
                        _sync_questions_from_data(requirement_node_object, questions)

                    # Pre-fetch questions for this node once (used by all RAs below)
                    _cached_new_questions = (
                        list(
                            Question.objects.filter(
                                requirement_node=requirement_node_object
                            ).prefetch_related("choices")
                        )
                        if questions is not None
                        else []
                    )
                    # Pruned questions cascade-delete their answers before the RA loop.
                    questions_removed = bool(
                        previous_question_urns - {q.urn for q in _cached_new_questions}
                    )

                    # update answers or score for each ra for the current requirement_node, when relevant
                    for ra in existing_requirement_assessment_objects.get(urn, []):
                        # Runs regardless of is_scored/score: a pin on a null
                        # score would otherwise survive the reset and freeze
                        # the RA against future recomputes.
                        if (
                            self.strategy == "reset"
                            and ra.is_score_overridden
                            and ra.compliance_assessment in ca_with_scale_change
                        ):
                            ra.is_score_overridden = False
                            if ra.pk not in ra_pks_to_update:
                                ra_pks_to_update.add(ra.pk)
                                requirement_assessment_objects_to_update.append(ra)

                        # Every stored value moves to the new range, ticked or not,
                        # so none is left outside it.
                        if (
                            ra.compliance_assessment in ca_with_scale_change
                            and requirement_node_object.min_score is None
                            and requirement_node_object.max_score is None
                            and (
                                ra.score is not None
                                or ra.documentation_score is not None
                            )
                        ):
                            default_min = (
                                0
                                if new_framework.min_score is None
                                else new_framework.min_score
                            )
                            default_max = (
                                100
                                if new_framework.max_score is None
                                else new_framework.max_score
                            )
                            ca_min, ca_max = ca_bounds.get(
                                ra.compliance_assessment_id, (default_min, default_max)
                            )

                            def transform_value(value):
                                """
                                Apply the same transformation logic as for 'score'
                                to any numerical value (including documentation_score).
                                Returns the transformed value or the original one.
                                """
                                if value is None:
                                    return None

                                if self.strategy == "reset":
                                    return None

                                elif self.strategy == "rule_of_three":
                                    if (
                                        prev_min is not None
                                        and prev_max is not None
                                        and prev_min != prev_max
                                    ):
                                        return rescale_score(
                                            value,
                                            (prev_min, prev_max),
                                            (ca_min, ca_max),
                                        )
                                    else:
                                        # Old range invalid → clamp
                                        return min(max(value, ca_min), ca_max)

                                else:  # clamp
                                    return min(max(value, ca_min), ca_max)

                            # -------- Strategy application for main score --------
                            old_score = ra.score
                            new_score = transform_value(old_score)

                            if new_score != old_score:
                                ra.score = new_score
                                # An unticked (stale) score must not become scored.
                                if ra.is_scored:
                                    ra.is_scored = (
                                        new_score is not None
                                        and self.strategy != "reset"
                                    )
                                if ra.pk not in ra_pks_to_update:
                                    ra_pks_to_update.add(ra.pk)
                                    requirement_assessment_objects_to_update.append(ra)

                            # -------- Strategy application for documentation_score --------
                            if hasattr(ra, "documentation_score"):
                                old_doc_score = ra.documentation_score
                                new_doc_score = transform_value(old_doc_score)

                                if new_doc_score != old_doc_score:
                                    ra.documentation_score = new_doc_score
                                    if ra.pk not in ra_pks_to_update:
                                        ra_pks_to_update.add(ra.pk)
                                        requirement_assessment_objects_to_update.append(
                                            ra
                                        )

                        if questions is None:
                            if ra.pk not in ra_pks_to_update:
                                ra_pks_to_update.add(ra.pk)
                                requirement_assessment_objects_to_update.append(ra)
                            continue

                        # Sync Answer objects for existing requirement assessments
                        # when the question set changes during a library update
                        existing_answers = {
                            a.question.urn: a
                            for a in Answer.objects.filter(
                                requirement_assessment=ra
                            ).select_related("question")
                        }
                        new_questions = _cached_new_questions

                        ra_changed = questions_removed or aggregation_changed
                        if questions_removed:
                            answers_changed_ca_ids.add(ra.compliance_assessment_id)
                        for q in new_questions:
                            if q.urn not in existing_answers:
                                # New question: create empty answer
                                Answer.objects.create(
                                    requirement_assessment=ra,
                                    question=q,
                                    folder=ra.folder,
                                )
                                answers_changed_ca_ids.add(ra.compliance_assessment_id)
                                ra_changed = True
                            else:
                                # Existing question: validate answer against new choices
                                answer = existing_answers[q.urn]
                                valid_pks = set(q.choices.values_list("id", flat=True))
                                changed = False
                                if q.type in (
                                    Question.Type.UNIQUE_CHOICE,
                                    Question.Type.MULTIPLE_CHOICE,
                                ):
                                    current_pks = set(
                                        answer.selected_choices.values_list(
                                            "id", flat=True
                                        )
                                    )
                                    invalid_pks = current_pks - valid_pks
                                    if invalid_pks:
                                        answer.selected_choices.remove(
                                            *QuestionChoice.objects.filter(
                                                id__in=invalid_pks
                                            )
                                        )
                                        changed = True
                                if changed:
                                    answers_changed_ca_ids.add(
                                        ra.compliance_assessment_id
                                    )
                                    ra_changed = True

                        # Remove answers for questions that no longer exist
                        new_question_urns = {q.urn for q in new_questions}
                        for urn, answer in existing_answers.items():
                            if urn not in new_question_urns:
                                answer.delete()
                                answers_changed_ca_ids.add(ra.compliance_assessment_id)
                                ra_changed = True

                        if ra_changed:
                            ra.recompute_assessment()
                            if ra.pk not in ra_pks_to_update:
                                ra_pks_to_update.add(ra.pk)
                                requirement_assessment_objects_to_update.append(ra)

                    # Sync threats linked to the requirement_node. Use .set()
                    # (not add-only): a link removed in the new version must be
                    # removed from the live node too.
                    new_threats = []
                    for threat_urn in requirement_node.get("threats") or []:
                        normalized_threat_urn = threat_urn.lower()
                        threat_object = (
                            objects_tracked.get(normalized_threat_urn)
                            or Threat.objects.filter(urn=normalized_threat_urn).first()
                        )
                        if threat_object:
                            new_threats.append(threat_object)
                    if new_threats or requirement_node_object.threats.exists():
                        requirement_node_object.threats.set(new_threats)

                    # Sync reference_controls linked to the requirement_node.
                    new_reference_controls = []
                    for rc_urn in requirement_node.get("reference_controls") or []:
                        normalized_rc_urn = rc_urn.lower()
                        rc_object = (
                            objects_tracked.get(normalized_rc_urn)
                            or ReferenceControl.objects.filter(
                                urn=normalized_rc_urn
                            ).first()
                        )
                        if rc_object:
                            new_reference_controls.append(rc_object)
                    if (
                        new_reference_controls
                        or requirement_node_object.reference_controls.exists()
                    ):
                        requirement_node_object.reference_controls.set(
                            new_reference_controls
                        )

                # Fix for the dual bulk_update issue - consolidate into one update
                if requirement_node_objects_to_update:
                    fields_to_update = sorted(all_fields_to_update)
                    RequirementNode.objects.bulk_update(
                        requirement_node_objects_to_update,
                        fields_to_update,
                        batch_size=200,
                    )

                if requirement_assessment_objects_to_update:
                    RequirementAssessment.objects.bulk_update(
                        requirement_assessment_objects_to_update,
                        [
                            "score",
                            "is_scored",
                            "is_score_overridden",
                            "documentation_score",
                            "result",
                        ],
                        batch_size=100,
                    )
                    # bulk_update skips RequirementAssessment.save(), which
                    # re-evaluates outcomes when a score changes.
                    for ca in ca_with_scale_change:
                        defer_outcome_evaluation(ca.pk)

                # Keep selected_implementation_groups consistent for dynamic frameworks
                # This must run even if no RA scalar fields changed, because answer
                # M2M changes (selected_choices) can affect implementation groups.
                if answers_changed_ca_ids and new_framework.is_dynamic():
                    for ca in ComplianceAssessment.objects.filter(
                        id__in=answers_changed_ca_ids
                    ):
                        update_selected_implementation_groups(ca)

                if requirement_assessment_objects_to_create:
                    created_ras = RequirementAssessment.objects.bulk_create(
                        requirement_assessment_objects_to_create, batch_size=100
                    )

                    # Seed answers for newly created assessments
                    answers_to_create = []
                    # Mapping to find assessments by requirement_id
                    ra_by_req = defaultdict(list)
                    for ra in created_ras:
                        ra_by_req[ra.requirement_id].append(ra)

                    new_req_ids = list(ra_by_req.keys())
                    if new_req_ids:
                        # Prefetch all questions for these new requirements
                        questions = Question.objects.filter(
                            requirement_node_id__in=new_req_ids
                        )
                        for question in questions:
                            ras = ra_by_req.get(question.requirement_node_id, [])
                            for ra in ras:
                                answers_to_create.append(
                                    Answer(
                                        requirement_assessment=ra,
                                        question=question,
                                        folder=ra.folder,
                                    )
                                )

                    if answers_to_create:
                        Answer.objects.bulk_create(answers_to_create, batch_size=500)

    def update_quick_forms(self):
        """Upsert quick forms, pages and questions by URN, prune what the new
        version dropped, then reconcile every live response: seed answers for
        new questions, drop selections that no longer exist, re-evaluate."""
        from core.quick_form_ratings import expand_scales

        for new_quick_form in self.new_quick_forms:
            with transaction.atomic():
                new_quick_form = expand_scales(new_quick_form)
                pages = new_quick_form.get("pages") or []
                urn = new_quick_form["urn"].lower()
                form_fields = {
                    "urn": urn,
                    "ref_id": new_quick_form.get("ref_id"),
                    "name": new_quick_form.get("name"),
                    "description": new_quick_form.get("description"),
                    "annotation": new_quick_form.get("annotation"),
                    "use_when": new_quick_form.get("use_when") or "",
                    "decision_labels": new_quick_form.get("decision_labels") or {},
                    "translations": new_quick_form.get("translations", {}),
                    "outcomes_definition": new_quick_form.get("outcomes_definition")
                    or [],
                    "scores_definition": new_quick_form.get("scores_definition"),
                    "scales_definition": new_quick_form.get("scales_definition") or [],
                    "ref_id_prefix": new_quick_form.get("ref_id_prefix") or "",
                    "title_question_urn": (
                        new_quick_form.get("title_question_urn") or ""
                    ).lower(),
                    "subject_question_urn": (
                        new_quick_form.get("subject_question_urn") or ""
                    ).lower(),
                    "on_accept": new_quick_form.get("on_accept") or [],
                    "urn_namespace": urn.split(":")[1]
                    if urn.startswith("urn:")
                    else "custom",
                }
                quick_form, _ = QuickForm.objects.update_or_create(
                    urn=urn,
                    defaults=form_fields,
                    create_defaults={
                        **self.referential_object_dict,
                        **self.i18n_object_dict,
                        **form_fields,
                        "library": self.old_library,
                        "always_review": bool(new_quick_form.get("always_review")),
                    },
                )

                # Question URNs a submitted or closed response has answered.
                # Computed before any sync, and protected from every prune below.
                decided_question_urns = set(
                    Answer.objects.filter(
                        response__quick_form=quick_form,
                        question__page__quick_form=quick_form,
                    )
                    .exclude(response__status=QuickFormResponse.Status.DRAFT)
                    .values_list("question__urn", flat=True)
                )
                # Choices any response selected, drafts included: a renamed level
                # must not empty a draft's answers.
                decided_choice_urns = set(
                    QuestionChoice.objects.filter(
                        choice_answers__response__quick_form=quick_form
                    ).values_list("urn", flat=True)
                )
                # A draft is no record, but it can be weeks of writing (a DPIA):
                # questions it answered are kept too, with their pages.
                decided_question_urns |= {
                    answer.question.urn
                    for answer in Answer.objects.filter(
                        response__quick_form=quick_form,
                        question__page__quick_form=quick_form,
                        response__status=QuickFormResponse.Status.DRAFT,
                    )
                    .select_related("question")
                    .prefetch_related("selected_choices", "attachments")
                    if answer.value not in (None, "", [])
                    or answer.selected_choices.all()
                    or answer.attachments.all()
                }

                incoming_page_urns = set()
                for order, page in enumerate(pages):
                    page_urn = page["urn"].lower()
                    incoming_page_urns.add(page_urn)
                    page_fields = {
                        "ref_id": page.get("ref_id"),
                        "name": page.get("name"),
                        "description": page.get("description"),
                        "annotation": page.get("annotation"),
                        "translations": page.get("translations", {}),
                        "order": order,
                        "visibility_expression": page.get("visibility_expression"),
                        "aggregation": normalize_page_aggregation(
                            page.get("aggregation")
                        ),
                        "facts": page.get("facts") or [],
                        "is_removed": False,
                    }
                    page_object, _ = QuickFormPage.objects.update_or_create(
                        quick_form=quick_form,
                        urn=page_urn,
                        defaults=page_fields,
                        create_defaults={
                            **self.referential_object_dict,
                            **self.i18n_object_dict,
                            **page_fields,
                            "folder": Folder.get_root_folder(),
                        },
                    )
                    questions = page.get("questions")
                    _sync_questions_from_data(
                        page_object,
                        questions if isinstance(questions, dict) else {},
                        protected_urns=decided_question_urns,
                        protected_choice_urns=decided_choice_urns,
                    )
                # Dropped pages cascade to their questions and their answers, so a
                # page a decided response answered is kept and flagged removed
                # instead of pruned: its record is what the decision was made on.
                prunable = quick_form.pages.exclude(urn__in=incoming_page_urns)
                for stale_page in prunable:
                    if decided_question_urns & {
                        q.urn for q in stale_page.questions.all()
                    }:
                        logger.warning(
                            "quick_form_page_kept_for_decided_responses",
                            quick_form=quick_form.urn,
                            page=stale_page.urn,
                        )
                        _sync_questions_from_data(
                            stale_page,
                            {},
                            protected_urns=decided_question_urns,
                            protected_choice_urns=decided_choice_urns,
                        )
                        stale_page.is_removed = True
                        stale_page.save(update_fields=["is_removed"])
                        continue
                    stale_page.delete()

                # A blank row would otherwise keep a removed question in a draft,
                # and in the record it becomes once submitted.
                removed_draft_rows = Answer.objects.filter(
                    response__quick_form=quick_form,
                    response__status=QuickFormResponse.Status.DRAFT,
                    question__is_removed=True,
                )
                removed_draft_rows.exclude(
                    id__in=removed_draft_rows.filter(Answer.answered_q()).values("id")
                ).delete()
                questions = list(
                    Question.objects.filter(
                        page__quick_form=quick_form
                    ).prefetch_related("choices")
                )
                # Only responses still being filled are reconciled. A submitted or
                # closed response is the record a decision was made on: seeding new
                # answers, dropping selections or recomputing its score and outcome
                # would rewrite history a library upgrade has no business touching.
                for response in QuickFormResponse.objects.filter(
                    quick_form=quick_form,
                    status=QuickFormResponse.Status.DRAFT,
                ):
                    existing_answers = {
                        a.question_id: a
                        for a in response.answers.prefetch_related("selected_choices")
                    }
                    for question in questions:
                        answer = existing_answers.get(question.id)
                        if answer is None:
                            if question.is_removed:
                                continue
                            Answer.objects.create(
                                response=response,
                                question=question,
                                folder=response.folder,
                            )
                            continue
                        if question.type in (
                            Question.Type.UNIQUE_CHOICE,
                            Question.Type.MULTIPLE_CHOICE,
                        ):
                            valid_pks = {c.id for c in question.choices.all()}
                            invalid = [
                                c
                                for c in answer.selected_choices.all()
                                if c.id not in valid_pks
                            ]
                            if invalid:
                                answer.selected_choices.remove(*invalid)
                    response.recompute()

    def update_risk_matrices(self):
        for matrix in self.new_matrices:
            json_definition_keys = {
                "grid",
                "probability",
                "impact",
                "risk",
                "strength_of_knowledge",
                "ebios_rm",
            }  # Store this as a constant somewhere (as a static attribute of the class)
            other_keys = set(matrix.keys()) - json_definition_keys
            matrix_dict = {key: matrix[key] for key in other_keys}
            matrix_dict["json_definition"] = {}
            for key in json_definition_keys:
                if key in matrix:  # If all keys are mandatory this condition is useless
                    matrix_dict["json_definition"][key] = matrix[key]

            risk_matrix, _ = RiskMatrix.objects.update_or_create(
                urn=matrix["urn"].lower(),
                defaults=matrix_dict,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **matrix_dict,
                    "library": self.old_library,
                },
            )
            for study in risk_matrix.ebios_rm_studies.all():
                study.refresh_ratings()

    def update_requirement_mapping_sets(self):
        for requirement_mapping_set in self.new_requirement_mapping_sets:
            requirement_mapping_set_dict = {
                key: value
                for key, value in requirement_mapping_set.items()
                if key
                not in [
                    "requirement_mappings",
                    "source_framework_urn",
                    "target_framework_urn",
                ]
            }

            normalized_urn = requirement_mapping_set["urn"].lower()
            queryset = RequirementMappingSet.objects.filter(urn=normalized_urn)
            if not queryset.exists():
                # We don't support the creation of new RequirementMappingSet during updates for the moment.
                continue

            requirement_mapping_set_obj = RequirementMappingSet.objects.get(
                urn=normalized_urn
            )
            source_framework_urn = requirement_mapping_set[
                "source_framework_urn"
            ].lower()
            target_framework_urn = requirement_mapping_set[
                "target_framework_urn"
            ].lower()
            if (
                requirement_mapping_set_obj.source_framework.urn != source_framework_urn
                or requirement_mapping_set_obj.target_framework.urn
                != target_framework_urn
            ):
                # We don't allow an update to modify the "source_framework" and "target_framework" of a RequirementMappingSet.
                return "invalidLibraryUpdate"

            queryset.update(
                **self.referential_object_dict, **requirement_mapping_set_dict
            )

            # Delete existing RequirementMapping objects for the given mapping_set
            RequirementMapping.objects.filter(
                mapping_set=requirement_mapping_set_obj
            ).delete()

            for requirement_mapping in requirement_mapping_set.get(
                "requirement_mappings", []
            ):
                requirement_mapping_dict = {
                    key: value
                    for key, value in requirement_mapping.items()
                    if key
                    not in [
                        "source_requirement_urn",
                        "target_requirement_urn",
                        "strength_of_relationship",
                    ]
                }
                requirement_mapping_dict["strength_of_relationship"] = (
                    requirement_mapping.get("strength_of_relationship")
                )  # # Fix the typo caused by the convert_library.py code.
                source_requirement = RequirementNode.objects.get(
                    urn=requirement_mapping["source_requirement_urn"]
                )
                target_requirement = RequirementNode.objects.get(
                    urn=requirement_mapping["target_requirement_urn"]
                )

                # Re-create the RequirementMapping object
                RequirementMapping.objects.create(
                    mapping_set=requirement_mapping_set_obj,
                    source_requirement=source_requirement,
                    target_requirement=target_requirement,
                    **requirement_mapping_dict,
                )

    def quick_forms_error(self) -> str | None:
        """Why a new quick form's scales, ratings or page facts cannot work, before
        anything is written: expanding malformed scales would raise mid-update."""
        from core.quick_form_decisions import decision_labels_error
        from core.quick_form_facts import facts_error
        from core.quick_form_ratings import scales_error

        for quick_form in self.new_quick_forms or []:
            if not isinstance(quick_form, dict):
                return "[QUICK_FORM_ERROR] a quick form must be an object"
            if error := scales_error(quick_form) or facts_error(
                quick_form.get("pages")
            ):
                return f"[QUICK_FORM_ERROR] {error}"
            if error := decision_labels_error(quick_form):
                return f"[QUICK_FORM_ERROR] {error}"
        return None

    def framework_rules_error(self) -> str | None:
        """The checks library import runs on outcome rules and visibility
        expressions, so an update cannot bring in what a load refuses."""
        from core.cel_service import validate_framework_expressions
        from library.utils import outcome_rule_id_error

        for framework in self.new_frameworks or []:
            if error := outcome_rule_id_error(framework):
                return error
            if errors := validate_framework_expressions(framework):
                first = errors[0]
                return (
                    f"[FRAMEWORK_ERROR] {first['where']} {first['ref_id']}: "
                    f"{first['error']}"
                )
        return None

    # We should create a LibraryVerifier class in the future that check if the library is valid and use it for a better error handling.
    def update_library(self) -> Union[str, None]:
        if (error_msg := self.framework_rules_error()) is not None:
            return error_msg
        if (error_msg := self.quick_forms_error()) is not None:
            return error_msg
        if (error_msg := self.audit_guides_error()) is not None:
            return error_msg
        if (error_msg := self.update_dependencies()) is not None:
            return error_msg

        old_dependencies_urn = {
            dependency.urn for dependency in self.old_library.dependencies.all()
        }
        dependencies_urn = set(self.dependencies)
        new_dependencies_urn = dependencies_urn - old_dependencies_urn

        if not dependencies_urn.issuperset(old_dependencies_urn):
            return "invalidLibraryUpdate"

        new_dependencies = []
        for new_dependency_urn in new_dependencies_urn:
            try:
                new_dependency = LoadedLibrary.objects.filter(
                    urn=new_dependency_urn
                ).first()  # The locale is not handled by this code
            except ValueError:
                return "dependencyNotFound"
            new_dependencies.append(new_dependency)
        for key, value in [
            ("name", self.new_library.name),
            ("version", self.new_library.version),
            ("provider", self.new_library.provider),
            (
                "packager",
                self.new_library.packager,
            ),  # A user can fake a builtin library in this case because he can update a builtin library by adding its own library with the same URN as a builtin library.
            ("publication_date", self.new_library.publication_date),
            # Should we even update the ref_id ?
            ("ref_id", self.new_library.ref_id),
            ("description", self.new_library.description),
            ("annotation", self.new_library.annotation),
            ("translations", self.new_library.translations),
            ("copyright", self.new_library.copyright),
            ("objects_meta", self.new_library.objects_meta),
        ]:
            setattr(self.old_library, key, value)
        self.old_library.save()

        for new_dependency in new_dependencies:
            self.old_library.dependencies.add(new_dependency)

        self.update_ttp_catalogs()
        self.update_tactics()
        self.update_threats()
        self.update_reference_controls()
        self.update_audit_guides()
        self.update_techniques()
        self.update_metric_definitions()

        if self.new_frameworks is not None:
            self.update_frameworks()

        if self.new_matrices is not None:
            self.update_risk_matrices()

        if self.new_quick_forms is not None:
            self.update_quick_forms()

        if self.new_requirement_mapping_sets is not None:
            self.update_requirement_mapping_sets()

        if self.new_library.is_preset:
            from library.utils import upsert_preset_from_stored_library

            upsert_preset_from_stored_library(self.new_library)
