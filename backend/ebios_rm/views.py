import io
import uuid

import django_filters as df
import pandas as pd
from django.db import transaction
from django.db.models import Case, F, FloatField, Prefetch, Q, Value, When
from django.http import HttpResponse
from django.utils import translation
from core.serializers import RiskMatrixReadSerializer
from core.views import (
    BaseModelViewSet as AbstractBaseModelViewSet,
    GenericFilterSet,
    NullableChoiceFilter,
    SmartOrderingFilter,
    actor_prefetch,
    check_folder_add_permission,
    check_folder_view_permission,
    deck_response,
    risk_report_payload,
)
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters
from core.base_models import auto_ref_id_enabled
from core.models import AppliedControl, Asset, RiskAssessment, RiskScenario, Terminology
from core.pptx_decks import (
    deck_language,
    ebios_deck_context,
    risk_deck_context,
    with_mitigated_risks,
)
from core.scenario_selection import (
    LINK_ADDITIONAL,
    link_q,
    resolve_selection,
    viewable_scenarios,
)
from core.utils import escape_excel_formula, get_report_timezone
from openpyxl.styles import Alignment
from openpyxl.workbook.child import INVALID_TITLE_REGEX

from .helpers import (
    ecosystem_radar_chart_data,
    ebios_rm_visual_analysis,
    duplicate_ebios_rm_study,
)
from .models import (
    EbiosRMStudy,
    FearedEvent,
    RoTo,
    Stakeholder,
    StrategicScenario,
    AttackPath,
    OperationalScenario,
    ElementaryAction,
    OperatingMode,
    KillChain,
)
from .serializers import (
    EbiosRMStudyReadSerializer,
    EbiosRMStudyDuplicateSerializer,
)
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response


import structlog
from global_settings.models import GlobalSettings
from iam.utils import ViewableFilter

logger = structlog.get_logger(__name__)

LONG_CACHE_TTL = 60  # mn


class BaseModelViewSet(AbstractBaseModelViewSet):
    serializers_module = "ebios_rm.serializers"


class EbiosRMStudyFilterSet(GenericFilterSet):
    status = NullableChoiceFilter(choices=EbiosRMStudy.Status.choices)

    class Meta(GenericFilterSet.Meta):
        model = EbiosRMStudy
        fields = [
            "folder",
            "assets",
            "classification",
            "filtering_labels",
            "status",
            "authors",
            "due_date",
            "eta",
        ]


class EbiosRMStudyViewSet(BaseModelViewSet):
    """
    API endpoint that allows ebios rm studies to be viewed or edited.
    """

    filterset_class = EbiosRMStudyFilterSet

    model = EbiosRMStudy

    def _get_fieldsrelated_map(self, serializer, *, model=None):
        """`last_risk_assessment` is read from a property, which the masking cannot
        resolve to a model: name it, so that it is masked like the other links."""
        field_models = super()._get_fieldsrelated_map(serializer, model=model)
        if "last_risk_assessment" in getattr(serializer, "child", serializer).fields:
            field_models["last_risk_assessment"] = RiskAssessment
        return field_models

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "folder",
                "reference_entity",
                "risk_matrix",
                "classification__object_classification",
                "responsibility_matrix",
            )
            .prefetch_related(
                "assets__folder",
                "compliance_assessments",
                "risk_assessments",
                actor_prefetch("authors"),
                actor_prefetch("reviewers"),
                "roto_set",
                "operational_scenarios",
            )
        )

    def _process_responsibility_matrix(self, request) -> None:
        """
        Turn a name typed into the responsibility matrix picker into a matrix.

        Like typed evidences on task templates: reuse a matrix of that name the
        user can see in the study's domain, otherwise create one there through its
        write serializer (default roles for the preset, add permission checked).
        """
        value = request.data.get("responsibility_matrix")
        if not value or not isinstance(value, str):
            return
        try:
            uuid.UUID(value)
            return
        except ValueError:
            pass
        from iam.models import Folder, RoleAssignment
        from pmbok.models import ResponsibilityMatrix
        from pmbok.serializers import ResponsibilityMatrixWriteSerializer

        folder_id = request.data.get("folder")
        if not folder_id and self.kwargs.get("pk"):
            folder_id = self.get_object().folder_id
        folder = Folder.objects.filter(id=folder_id).first()
        if folder is None:
            return
        matrix = ResponsibilityMatrix.objects.filter(
            name=value,
            folder=folder,
            id__in=RoleAssignment.get_viewable_object_ids(
                request.user, ResponsibilityMatrix
            ),
        ).first()
        if matrix is None:
            serializer = ResponsibilityMatrixWriteSerializer(
                data={"name": value, "folder": str(folder.id)},
                context={"request": request},
            )
            serializer.is_valid(raise_exception=True)
            matrix = serializer.save()
        if hasattr(request.data, "_mutable"):
            request.data._mutable = True
        request.data["responsibility_matrix"] = str(matrix.id)

    def create(self, request, *args, **kwargs):
        with transaction.atomic():
            self._process_responsibility_matrix(request)
            return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        with transaction.atomic():
            self._process_responsibility_matrix(request)
            return super().update(request, *args, **kwargs)

    @action(
        detail=True,
        methods=["post"],
        name="Duplicate EBIOS RM study",
        serializer_class=EbiosRMStudyDuplicateSerializer,
    )
    def duplicate(self, request, pk):
        from iam.models import RoleAssignment

        source = self.get_object()  # 404s when the study is not viewable
        serializer = EbiosRMStudyDuplicateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # the user picks the destination domain; default to the source's folder
        target_folder = data.get("folder") or source.folder
        # Objects are created in the target folder, so add permission is checked
        # there. Only require the permission for the owned types the source
        # actually has records of (an empty study must stay duplicable), like
        # RiskAssessment duplication does.
        owned = [
            (FearedEvent, {"ebios_rm_study": source}),
            (RoTo, {"ebios_rm_study": source}),
            (Stakeholder, {"ebios_rm_study": source}),
            (StrategicScenario, {"ebios_rm_study": source}),
            (AttackPath, {"ebios_rm_study": source}),
            (OperationalScenario, {"ebios_rm_study": source}),
            (OperatingMode, {"operational_scenario__ebios_rm_study": source}),
            (
                KillChain,
                {"operating_mode__operational_scenario__ebios_rm_study": source},
            ),
        ]
        present = [
            model for model, flt in owned if model.objects.filter(**flt).exists()
        ]
        # clone copies source children -> require view on each in the source folder
        check_folder_view_permission(request.user, source.folder, *present)
        check_folder_add_permission(request.user, target_folder, EbiosRMStudy, *present)

        clone = duplicate_ebios_rm_study(
            source,
            name=data["name"],
            description=data.get("description", source.description),
            ref_id=data.get("ref_id", None if auto_ref_id_enabled() else source.ref_id),
            version=data.get("version", source.version),
            folder=target_folder,
            # a cross-domain clone copies the shared objects (assets, threats,
            # controls, elementary actions, entities) the target cannot see into
            # it: check the add permission for each type it actually creates
            before_copy=lambda model: check_folder_add_permission(
                request.user, target_folder, model
            ),
            can_view=lambda obj: RoleAssignment.is_object_accessible(
                request.user, "view", type(obj), obj.pk
            ),
        )
        return Response(
            {"results": self._mask_related_objects(EbiosRMStudyReadSerializer(clone))}
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(EbiosRMStudy.Status.choices))

    @action(
        detail=False,
        name="Get default EBIOS RM rating scales",
        url_path="rating-kit-defaults",
    )
    def rating_kit_defaults(self, request):
        """Defaults a matrix's `ebios_rm` section falls back to, for `size` levels."""
        from ebios_rm.rating_kit import default_section

        try:
            size = int(request.query_params.get("size", 4))
        except ValueError:
            return Response({"error": "size must be an integer."}, status=400)
        if not 1 <= size <= 64:
            return Response({"error": "size must be between 1 and 64."}, status=400)
        return Response(default_section(size))

    @action(detail=True, name="Get EBIOS RM rating scales", url_path="rating-kit")
    def rating_kit(self, request, pk):
        """Scales and grids of the study's matrix, defaults filled in."""
        study = self.get_object()
        matrix = study.risk_matrix
        return Response(
            {
                **study.rating_kit(translated=True),
                "likelihood": [
                    {"name": level["name"], "hexcolor": level.get("hexcolor")}
                    for level in study.parsed_matrix["probability"]
                ],
                "matrix": {"id": str(matrix.id), "name": str(matrix)},
                "customized": bool(matrix.json_definition.get("ebios_rm"))
                and not (matrix.library and matrix.library.builtin),
            }
        )

    @action(detail=True, name="Get motivation choices")
    def motivation(self, request, pk):
        return Response(ro_to_scale_choices(self.get_object(), "motivation"))

    @action(detail=True, name="Get resources choices")
    def resources(self, request, pk):
        return Response(ro_to_scale_choices(self.get_object(), "resources"))

    @action(detail=True, name="Get activity choices")
    def activity(self, request, pk):
        return Response(ro_to_scale_choices(self.get_object(), "activity"))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get quotation method choices")
    def quotation_method(self, request):
        return Response(
            {
                method.value: method.label
                for method in EbiosRMStudy.AVAILABLE_QUOTATION_METHODS
            }
        )

    @action(detail=True, name="Get risk matrix", url_path="risk-matrix")
    def risk_matrix(self, request, pk=None):
        ebios_rm_study = self.get_object()
        return Response(RiskMatrixReadSerializer(ebios_rm_study.risk_matrix).data)

    @action(detail=True, name="Get gravity choices")
    def gravity(self, request, pk):
        ebios_rm_study: EbiosRMStudy = self.get_object()
        undefined = dict([(-1, "--")])
        _choices = dict(
            zip(
                list(range(0, 64)),
                [x["name"] for x in ebios_rm_study.parsed_matrix["impact"]],
            )
        )
        choices = undefined | _choices
        return Response(choices)

    @action(detail=True, name="Get likelihood choices")
    def likelihood(self, request, pk):
        ebios_rm_study: EbiosRMStudy = self.get_object()
        undefined = dict([(-1, "--")])
        _choices = dict(
            zip(
                list(range(0, 64)),
                [x["name"] for x in ebios_rm_study.parsed_matrix["probability"]],
            )
        )
        choices = undefined | _choices
        return Response(choices)

    @action(
        detail=True,
        methods=["patch"],
        name="Update workshop step status",
        url_path="workshop/(?P<workshop>[1-5])/step/(?P<step>[0-5])",
    )
    def update_workshop_step_status(self, request, pk, workshop, step):
        ebios_rm_study: EbiosRMStudy = self.get_object()
        workshop = int(workshop)
        step = int(step)
        # NOTE: For now, just set it as done. Will allow undoing this later.
        ebios_rm_study.update_workshop_step_status(
            workshop, step, new_status=request.data.get("status", "in_progress")
        )
        return Response(
            self._mask_related_objects(EbiosRMStudyReadSerializer(ebios_rm_study))
        )

    @action(detail=True, name="Get ecosystem radar chart data")
    def ecosystem_chart_data(self, request, pk):
        study = self.get_object()
        return Response(
            ecosystem_radar_chart_data(Stakeholder.objects.filter(ebios_rm_study=study))
        )

    @action(detail=True, name="Get ecosystem circular chart data")
    def ecosystem_circular_chart_data(self, request, pk):
        from .helpers import ecosystem_circular_chart_data

        study = self.get_object()
        return Response(
            ecosystem_circular_chart_data(
                Stakeholder.objects.filter(ebios_rm_study=study)
            )
        )

    @action(detail=True, name="Get EBIOS RM  study visual analysis")
    def visual_analysis(self, request, pk):
        study = self.get_object()
        return Response(ebios_rm_visual_analysis(study))

    @action(detail=True, name="Get EBIOS RM study report data", url_path="report-data")
    def report_data(self, request, pk):
        """
        Endpoint to prepare comprehensive report data for an EBIOS RM study.
        Returns all study attributes and associated objects in a structured format.
        """
        return Response(self._report_payload(request, self.get_object()))

    @action(detail=True, name="Get EBIOS RM study deck", url_path="pptx")
    def study_pptx(self, request, pk):
        study = self.get_object()
        viewable = ViewableFilter(request.user)
        # The whole deck in one language: level names follow the active one.
        lang = deck_language(request.user.preferences.get("lang"))
        with translation.override(lang):
            risk, scenarios = None, RiskScenario.objects.none()
            assessment = study.last_risk_assessment
            if assessment and viewable.allows(assessment):
                selection = resolve_selection(
                    request, assessment, viewable_scenarios(request.user, assessment)
                )
                scenarios = selection.scenarios
                risk = risk_deck_context(
                    risk_report_payload(request, assessment, selection, lang),
                    [],
                    lang,
                    readable=viewable.allows,
                )
            controls = viewable(
                with_mitigated_risks(
                    AppliedControl.objects.filter(
                        Q(
                            stakeholders__in=viewable(
                                study.stakeholders.filter(is_selected=True)
                            )
                        )
                        | link_q(scenarios, LINK_ADDITIONAL)
                    )
                    .distinct()
                    .prefetch_related(actor_prefetch("owner")),
                    scenarios,
                )
            )
            context = ebios_deck_context(
                self._report_payload(request, study),
                risk,
                controls,
                GlobalSettings.objects.get(name="general").value,
                lang,
                readable=viewable.allows,
                tz=get_report_timezone(),
            )
        return deck_response(request, "ebios", lang, context, study)

    def _report_payload(self, request, study):
        """What the report page and the PowerPoint deck are both built from."""
        from .serializers import (
            EbiosRMStudyReadSerializer,
            FearedEventReadSerializer,
            RoToReadSerializer,
            StakeholderReadSerializer,
            StrategicScenarioReadSerializer,
            AttackPathReadSerializer,
            OperationalScenarioReadSerializer,
            OperatingModeReadSerializer,
            KillChainReadSerializer,
        )
        from .models import OperatingMode
        from core.serializers import (
            AppliedControlReadSerializer,
            RiskScenarioReadSerializer,
        )
        from .helpers import ecosystem_circular_chart_data

        # Study access doesn't imply access to every object the study links:
        # the ones the user cannot view are left out or masked, as in `list`.
        read = self._masked_reader(
            EbiosRMStudyReadSerializer,
            FearedEventReadSerializer,
            RoToReadSerializer,
            StakeholderReadSerializer,
            StrategicScenarioReadSerializer,
            AttackPathReadSerializer,
            OperationalScenarioReadSerializer,
            OperatingModeReadSerializer,
            KillChainReadSerializer,
            RiskMatrixReadSerializer,
            RiskScenarioReadSerializer,
            AppliedControlReadSerializer,
        )

        viewable = ViewableFilter(request.user)
        compliance_assessments = viewable(study.compliance_assessments.all())
        risk_assessment = study.last_risk_assessment
        if risk_assessment and not viewable.allows(risk_assessment):
            risk_assessment = None

        def only_viewable(queryset):
            ids = viewable.ids(queryset.model)
            return queryset if ids is None else queryset.filter(pk__in=ids)

        # Get all related data, sorted per issue #3715
        feared_events = only_viewable(
            FearedEvent.objects.filter(ebios_rm_study=study, is_selected=True).order_by(
                "-gravity", "name"
            )
        )
        ro_to_couples = only_viewable(
            RoTo.objects.filter(ebios_rm_study=study, is_selected=True).order_by(
                "-pertinence", "risk_origin__name", "target_objective"
            )
        )
        stakeholders = only_viewable(
            Stakeholder.objects.filter(ebios_rm_study=study, is_selected=True).order_by(
                "entity__name"
            )
        )
        strategic_scenarios = only_viewable(
            StrategicScenario.objects.filter(ebios_rm_study=study)
        )
        attack_paths = only_viewable(
            AttackPath.objects.filter(ebios_rm_study=study, is_selected=True)
        )
        operational_scenarios = only_viewable(
            OperationalScenario.objects.filter(ebios_rm_study=study)
        )

        # Get operating modes for all operational scenarios
        operating_modes = only_viewable(
            OperatingMode.objects.filter(operational_scenario__in=operational_scenarios)
        )

        # Build graph data for each operating mode
        def build_mode_graph(mo):
            """Build kill chain steps and elementary actions"""
            steps = [
                step
                for step in mo.kill_chain_steps.select_related("elementary_action")
                if viewable.allows(step) and viewable.allows(step.elementary_action)
            ]
            if not steps:
                return None

            kill_chain_steps = KillChainReadSerializer(steps, many=True).data
            step_ids = {str(step.id) for step in steps}
            for step in kill_chain_steps:
                step["antecedents"] = [
                    a for a in step["antecedents"] if str(a["id"]) in step_ids
                ]
                step["assets"] = viewable.serialized(Asset, step["assets"])

            eas = sorted(
                {step.elementary_action for step in steps}, key=lambda ea: ea.name
            )
            elementary_actions = [
                {
                    "id": str(ea.id),
                    "name": ea.name,
                    "attack_stage": ea.attack_stage,
                    "icon_fa_class": ea.icon_fa_class,
                }
                for ea in eas
            ]

            return {
                "kill_chain_steps": kill_chain_steps,
                "elementary_actions": elementary_actions,
            }

        # Get compliance assessments with their result counts
        compliance_assessments_data = []
        for assessment in compliance_assessments:
            result_counts = {}
            for count, result in assessment.get_requirements_result_count():
                result_counts[result] = count

            compliance_assessments_data.append(
                {
                    "id": str(assessment.id),
                    "name": assessment.name,
                    "framework": assessment.framework.name
                    if assessment.framework
                    else None,
                    "version": assessment.version,
                    "eta": assessment.eta,
                    "due_date": assessment.due_date,
                    "status": assessment.status,
                    "progress": assessment.progress,
                    "result_counts": result_counts,
                }
            )

        # Get risk matrix data from last risk assessment
        risk_matrix_data = None
        if risk_assessment:
            risk_scenarios = viewable(
                risk_assessment.risk_scenarios.all().order_by("ref_id")
            )
            risk_matrix_data = {
                "risk_assessment": {
                    "id": str(risk_assessment.id),
                    "name": risk_assessment.name,
                    "version": risk_assessment.version,
                },
                "risk_matrix": read(RiskMatrixReadSerializer(study.risk_matrix)),
                "risk_scenarios": read(
                    RiskScenarioReadSerializer(risk_scenarios, many=True)
                ),
            }

        # Get ecosystem radar data
        radar_data = ecosystem_circular_chart_data(stakeholders)

        # Get action plans from compliance assessments
        viewable_controls = AppliedControl.objects.filter(
            id__in=viewable.ids(AppliedControl)
        )

        compliance_action_plans = []
        for assessment in compliance_assessments:
            requirement_assessments = assessment.get_requirement_assessments(
                include_non_assessable=False
            )
            applied_controls = (
                viewable_controls.filter(
                    requirement_assessments__in=requirement_assessments
                )
                .distinct()
                .order_by("eta")
            )
            if applied_controls.exists():
                compliance_action_plans.append(
                    {
                        "assessment_id": str(assessment.id),
                        "assessment_name": assessment.name,
                        "framework": (
                            assessment.framework.name if assessment.framework else None
                        ),
                        "applied_controls": read(
                            AppliedControlReadSerializer(applied_controls, many=True)
                        ),
                    }
                )

        # Get action plan from risk assessment
        risk_action_plan = None
        if risk_assessment:
            risk_scenarios = risk_assessment.risk_scenarios.all()
            risk_applied_controls = (
                viewable_controls.filter(risk_scenarios__in=risk_scenarios)
                .distinct()
                .order_by("eta")
            )
            if risk_applied_controls.exists():
                risk_action_plan = {
                    "risk_assessment_id": str(risk_assessment.id),
                    "risk_assessment_name": risk_assessment.name,
                    "applied_controls": read(
                        AppliedControlReadSerializer(risk_applied_controls, many=True)
                    ),
                }

        # Serialize operating modes with graph data
        operating_modes_data = []
        for mode in operating_modes:
            mode_data = read(OperatingModeReadSerializer(mode))
            graph_data = build_mode_graph(mode)
            if graph_data:
                mode_data["graph"] = graph_data
            operating_modes_data.append(mode_data)

        # Sort strategic scenarios by gravity desc, then name asc
        strategic_scenarios_data = sorted(
            read(StrategicScenarioReadSerializer(strategic_scenarios, many=True)),
            key=lambda s: (-s.get("gravity", {}).get("value", -1), s.get("name", "")),
        )

        # Sort operational scenarios by gravity desc, likelihood desc, then name asc
        operational_scenarios_data = sorted(
            read(OperationalScenarioReadSerializer(operational_scenarios, many=True)),
            key=lambda s: (
                -s.get("gravity", {}).get("value", -1),
                -s.get("likelihood", {}).get("value", -1),
                s.get("str", ""),
            ),
        )

        # Method fields name linked objects without the masking `read` applies.
        for scenario in strategic_scenarios_data:
            scenario["feared_events"] = viewable.serialized(
                FearedEvent, scenario.get("feared_events")
            )
        modes_of = {}
        for mode in operating_modes:
            modes_of.setdefault(str(mode.operational_scenario_id), []).append(mode.name)
        own = {
            str(pk): text
            for pk, text in operational_scenarios.values_list(
                "id", "operating_modes_description"
            )
        }
        for scenario in operational_scenarios_data:
            parent = scenario.get("strategic_scenario")
            if parent and not viewable.serialized(StrategicScenario, [parent]):
                scenario["strategic_scenario"] = {}
            likely = scenario.get("most_likely_operating_mode")
            if likely and not viewable.serialized(OperatingMode, [likely]):
                scenario["most_likely_operating_mode"] = None
            if not own.get(str(scenario["id"])):
                scenario["operating_modes_description"] = " | ".join(
                    modes_of.get(str(scenario["id"]), [])
                )

        # Labels built from the parents' names keep only the names the user may view.
        study_paths = {
            str(path.id): path
            for path in AttackPath.objects.filter(ebios_rm_study=study).select_related(
                "strategic_scenario"
            )
        }

        def strategic_name(path):
            parent = path.strategic_scenario
            return parent.name if parent and viewable.allows(parent) else ""

        def relabel_path(row):
            path = study_paths.get(str(row.get("id")))
            if path is None:
                return
            parent = strategic_name(path)
            base = path.name or f"Attack Path {str(path.id)[:8]}"
            row["form_display_name"] = f"{base} ({parent})" if parent else base
            if not parent and row.get("strategic_scenario"):
                row["strategic_scenario"] = {}

        attack_paths_data = read(AttackPathReadSerializer(attack_paths, many=True))
        for row in attack_paths_data:
            relabel_path(row)
        path_of = {
            str(pk): str(path_id)
            for pk, path_id in operational_scenarios.values_list("id", "attack_path_id")
        }
        for scenario in operational_scenarios_data:
            path = study_paths[path_of[str(scenario["id"])]]
            shown = viewable.allows(path)
            if shown:
                relabel_path(scenario["attack_path"])
            scenario["str"] = " - ".join(
                filter(None, (strategic_name(path)[:95], shown and path.name[:95]))
            )

        # Sort study assets: primary before support, then alphabetical
        study_data = read(EbiosRMStudyReadSerializer(study))
        if study_data.get("assets"):
            study_data["assets"] = sorted(
                study_data["assets"],
                key=lambda a: (0 if a.get("type") == "PR" else 1, a.get("str", "")),
            )

        # Full control details (priority, status, owner, eta) for the treatment plan
        stakeholders_data = read(StakeholderReadSerializer(stakeholders, many=True))
        controls_by_id = {
            str(c["id"]): c
            for c in read(
                AppliedControlReadSerializer(
                    viewable_controls.filter(stakeholders__in=stakeholders).distinct(),
                    many=True,
                )
            )
        }
        links = Stakeholder.applied_controls.through.objects.filter(
            stakeholder__in=stakeholders
        ).values_list("stakeholder_id", "appliedcontrol_id")
        controls_by_stakeholder = {}
        for sh_id, ac_id in links:
            if str(ac_id) not in controls_by_id:
                continue
            controls_by_stakeholder.setdefault(str(sh_id), []).append(
                controls_by_id[str(ac_id)]
            )
        for sh_data in stakeholders_data:
            sh_data["applied_controls"] = controls_by_stakeholder.get(
                str(sh_data["id"]), []
            )

        # Build comprehensive report data
        return {
            "study": study_data,
            "feared_events": read(FearedEventReadSerializer(feared_events, many=True)),
            "ro_to_couples": read(RoToReadSerializer(ro_to_couples, many=True)),
            "stakeholders": stakeholders_data,
            "strategic_scenarios": strategic_scenarios_data,
            "attack_paths": attack_paths_data,
            "operational_scenarios": operational_scenarios_data,
            "operating_modes": operating_modes_data,
            "compliance_assessments": compliance_assessments_data,
            "risk_matrix_data": risk_matrix_data,
            "radar": radar_data,
            "compliance_action_plans": compliance_action_plans,
            "risk_action_plan": risk_action_plan,
        }

    @action(detail=True, name="Export EBIOS RM study as XLSX", url_path="export-xlsx")
    def export_xlsx(self, request, pk):
        """Export EBIOS RM study data to Excel with multiple sheets."""

        study = self.get_object()
        from core.models import (
            AppliedControl,
            ComplianceAssessment,
            RiskAssessment,
            RiskScenario,
            Threat,
        )
        from iam.models import RoleAssignment
        from tprm.models import Entity

        # Study access doesn't imply access to the objects it links outside its
        # domain (controls, assets, threats, audits, entities, elementary actions)
        def viewable(model):
            return model.objects.filter(
                id__in=RoleAssignment.get_viewable_object_ids(request.user, model)
            )

        viewable_controls = viewable(AppliedControl)
        viewable_assets = viewable(Asset)
        viewable_ea_ids = set(viewable(ElementaryAction).values_list("id", flat=True))
        # Get all related data
        feared_events = FearedEvent.objects.filter(ebios_rm_study=study)
        ro_to_couples = RoTo.objects.filter(ebios_rm_study=study)
        stakeholders = Stakeholder.objects.filter(
            ebios_rm_study=study, entity__in=viewable(Entity)
        )
        strategic_scenarios = StrategicScenario.objects.filter(ebios_rm_study=study)
        attack_paths = AttackPath.objects.filter(ebios_rm_study=study)
        operational_scenarios = OperationalScenario.objects.filter(ebios_rm_study=study)

        buffer = io.BytesIO()

        def esc(value):
            return escape_excel_formula(value) if isinstance(value, str) else value

        # Sheet names prefixed with workshop.activity for i18n and organization
        SHEET_NAMES = {
            "study": "1.1 Study",
            "assets": "1.2 Assets",
            "feared_events": "1.3 Feared Events",
            "ro_to": "2.1 RO-TO Couples",
            "stakeholders": "3.1 Stakeholders",
            "strategic_scenarios": "3.2.1 Strategic Scenarios",
            "attack_paths": "3.2.2 Attack Paths",
            "stakeholder_controls": "3.3 Stakeholder Controls",
            "elementary_actions": "4.0 Elementary Actions",
            "operational_scenarios": "4.1.1 Operational Scenarios",
            "operating_modes": "4.1.2 Operating Modes",
            "risk_assessment": "5.1 Risk Assessment",
            "risk_scenarios": "5.2 Risk Scenarios",
            "security_measures": "5.3 Security Measures",
        }

        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            # 1.1 Study sheet
            study_data = [
                {
                    "ref_id": study.ref_id,
                    "name": study.name,
                    "description": study.description or "",
                    "version": study.version or "",
                    "status": study.status or "",
                    "classification": str(study.classification)
                    if study.classification
                    else "",
                    "objectives": study.objectives,
                    "constraints_hypotheses": study.constraints_hypotheses,
                    "responsibility_matrix": str(study.responsibility_matrix)
                    if study.responsibility_matrix
                    else "",
                    "eta": str(study.eta) if study.eta else "",
                    "due_date": str(study.due_date) if study.due_date else "",
                    "observation": study.observation or "",
                }
            ]
            df_study = pd.DataFrame(study_data)
            df_study.map(esc).to_excel(
                writer, sheet_name=SHEET_NAMES["study"], index=False
            )

            # 1.2 Assets sheet
            assets_data = []
            for asset in study.assets.filter(id__in=viewable_assets):
                parent_asset = asset.parent_assets.filter(
                    id__in=viewable_assets
                ).first()
                assets_data.append(
                    {
                        "ref_id": asset.ref_id or "",
                        "name": asset.name,
                        "description": asset.description or "",
                        "type": asset.type or "",
                        "parent_asset": parent_asset.name if parent_asset else "",
                    }
                )
            if assets_data:
                df_assets = pd.DataFrame(assets_data)
                df_assets.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["assets"], index=False
                )

            # 1.3 Feared Events sheet
            fe_data = []
            for fe in feared_events:
                fe_data.append(
                    {
                        "ref_id": fe.ref_id,
                        "name": fe.name,
                        "description": fe.description or "",
                        "gravity": fe.get_gravity_display().get("name", ""),
                        "is_selected": fe.is_selected,
                        "justification": fe.justification or "",
                        "assets": "\n".join(
                            a.name for a in fe.assets.filter(id__in=viewable_assets)
                        ),
                    }
                )
            if fe_data:
                df_fe = pd.DataFrame(fe_data)
                df_fe.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["feared_events"], index=False
                )

            # 1.4.x Compliance Assessment sheets
            for idx, ca in enumerate(
                study.compliance_assessments.filter(
                    id__in=viewable(ComplianceAssessment)
                ),
                start=1,
            ):
                ca_data = []
                for ra in (
                    ca.requirement_assessments.select_related("requirement")
                    .prefetch_related(
                        Prefetch("applied_controls", queryset=viewable_controls)
                    )
                    .order_by("requirement__order_id")
                ):
                    req = ra.requirement
                    # Skip non-assessable items
                    if not req.assessable:
                        continue
                    ca_data.append(
                        {
                            "urn": req.urn or "",
                            "ref_id": req.ref_id or "",
                            "name": req.name or "",
                            "description": req.description or "",
                            "result": ra.get_result_display(),
                            "observation": ra.observation or "",
                            "applied_controls": "\n".join(
                                [ac.name for ac in ra.applied_controls.all()]
                            ),
                        }
                    )
                if ca_data:
                    # Sheet name: "1.4.1 AuditName" (max 31 chars for Excel)
                    sheet_name = INVALID_TITLE_REGEX.sub("_", f"1.4.{idx} {ca.name}")[
                        :31
                    ]
                    df_ca = pd.DataFrame(ca_data)
                    df_ca.map(esc).to_excel(writer, sheet_name=sheet_name, index=False)

            # 2.1 RO/TO Couples sheet
            roto_data = []
            for roto in ro_to_couples:
                roto_data.append(
                    {
                        "risk_origin": roto.risk_origin.get_name_translated
                        if roto.risk_origin
                        else "",
                        "target_objective": roto.target_objective,
                        "target_objective_category": roto.target_objective_category.get_name_translated
                        if roto.target_objective_category
                        else "",
                        "motivation": roto.get_motivation_display(),
                        "resources": roto.get_resources_display(),
                        "activity": roto.get_activity_display(),
                        "pertinence": roto.get_pertinence_display(),
                        "is_selected": roto.is_selected,
                        "justification": roto.justification or "",
                        "feared_events": "\n".join(
                            [fe.name for fe in roto.feared_events.all()]
                        ),
                    }
                )
            if roto_data:
                df_roto = pd.DataFrame(roto_data)
                df_roto.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["ro_to"], index=False
                )

            # 3.1 Stakeholders sheet
            sh_data = []
            for sh in stakeholders:
                sh_data.append(
                    {
                        "entity": sh.entity.name if sh.entity else "",
                        "category": sh.category.get_name_translated
                        if sh.category
                        else "",
                        "current_dependency": sh.current_dependency,
                        "current_penetration": sh.current_penetration,
                        "current_maturity": sh.current_maturity,
                        "current_trust": sh.current_trust,
                        "current_criticality": sh.get_current_criticality_display(),
                        "residual_dependency": sh.residual_dependency,
                        "residual_penetration": sh.residual_penetration,
                        "residual_maturity": sh.residual_maturity,
                        "residual_trust": sh.residual_trust,
                        "residual_criticality": sh.get_residual_criticality_display(),
                        "is_selected": sh.is_selected,
                        "justification": sh.justification or "",
                    }
                )
            if sh_data:
                df_sh = pd.DataFrame(sh_data)
                df_sh.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["stakeholders"], index=False
                )

            # 3.2.1 Strategic Scenarios sheet
            ss_data = []
            for ss in strategic_scenarios:
                roto = ss.ro_to_couple
                ss_data.append(
                    {
                        "ref_id": ss.ref_id,
                        "name": ss.name,
                        "description": ss.description or "",
                        "risk_origin": roto.risk_origin.get_name_translated
                        if roto and roto.risk_origin
                        else "",
                        "target_objective": roto.target_objective if roto else "",
                        "gravity": ss.get_gravity_display().get("name", ""),
                    }
                )
            if ss_data:
                df_ss = pd.DataFrame(ss_data)
                df_ss.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["strategic_scenarios"], index=False
                )

            # 3.2 Attack Paths sheet
            ap_data = []
            for ap in attack_paths:
                ap_data.append(
                    {
                        "ref_id": ap.ref_id,
                        "name": ap.name,
                        "description": ap.description or "",
                        "strategic_scenario": ap.strategic_scenario.name
                        if ap.strategic_scenario
                        else "",
                        "stakeholders": "\n".join(
                            str(s) for s in ap.stakeholders.filter(id__in=stakeholders)
                        ),
                        "is_selected": ap.is_selected,
                        "justification": ap.justification or "",
                    }
                )
            if ap_data:
                df_ap = pd.DataFrame(ap_data)
                df_ap.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["attack_paths"], index=False
                )

            # 3.3 Stakeholder Controls sheet
            stakeholder_controls = viewable_controls.filter(
                stakeholders__in=stakeholders
            ).distinct()
            sc_data = []
            for ac in stakeholder_controls:
                sc_data.append(
                    {
                        "ref_id": ac.ref_id or "",
                        "name": ac.name,
                        "description": ac.description or "",
                        "status": ac.get_status_display(),
                        "stakeholders": "\n".join(
                            [
                                str(s)
                                for s in ac.stakeholders.filter(id__in=stakeholders)
                            ]
                        ),
                    }
                )
            if sc_data:
                df_sc = pd.DataFrame(sc_data)
                df_sc.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["stakeholder_controls"], index=False
                )

            # 4.0 Elementary Actions sheet
            elementary_actions = ElementaryAction.objects.filter(
                as_kill_chain__operating_mode__operational_scenario__ebios_rm_study=study,
                id__in=viewable_ea_ids,
            ).distinct()
            ea_data = []
            for ea in elementary_actions:
                ea_data.append(
                    {
                        "ref_id": ea.ref_id or "",
                        "name": ea.name,
                        "description": ea.description or "",
                        "attack_stage": ea.get_attack_stage_display(),
                        "icon": ea.get_icon_display() if ea.icon else "",
                    }
                )
            if ea_data:
                df_ea = pd.DataFrame(ea_data)
                df_ea.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["elementary_actions"], index=False
                )

            # 4.1.1 Operational Scenarios sheet
            visible_step_ids = {
                str(step_id)
                for step_id in KillChain.objects.filter(
                    operating_mode__operational_scenario__ebios_rm_study=study,
                    elementary_action__in=viewable_ea_ids,
                ).values_list("id", flat=True)
            }
            os_data = []
            for os in operational_scenarios:
                most_likely = os.most_likely_operating_mode() or {}
                os_data.append(
                    {
                        "ref_id": os.ref_id,
                        "name": os.name,
                        "attack_path": os.attack_path.name if os.attack_path else "",
                        "likelihood": os.get_likelihood_display().get("name", ""),
                        "gravity": os.get_gravity_display().get("name", ""),
                        "risk_level": os.get_risk_level_display().get("name", ""),
                        "operating_modes_description": os.operating_modes_description
                        or "",
                        "most_likely_operating_mode": most_likely.get("str", ""),
                        "critical_steps": " → ".join(
                            step["name"]
                            for step in most_likely.get("critical_steps", [])
                            if step["id"] in visible_step_ids
                        ),
                        "is_selected": os.is_selected,
                        "justification": os.justification or "",
                    }
                )
            if os_data:
                df_os = pd.DataFrame(os_data)
                df_os.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["operational_scenarios"], index=False
                )

            # 4.1.2 Operating Modes sheet
            operating_modes = OperatingMode.objects.filter(
                operational_scenario__ebios_rm_study=study
            )
            om_data = []
            for om in operating_modes:
                om_data.append(
                    {
                        "ref_id": om.ref_id or "",
                        "name": om.name,
                        "description": om.description or "",
                        "operational_scenario": om.operational_scenario.name
                        if om.operational_scenario
                        else "",
                        "likelihood": om.get_likelihood_display().get("name", ""),
                        "elementary_actions": "\n".join(
                            f"{step.elementary_action.name} ({', '.join(asset.name for asset in step_assets)})"
                            if step_assets
                            else step.elementary_action.name
                            for step in om.kill_chain_steps.filter(
                                elementary_action__in=viewable_ea_ids
                            )
                            for step_assets in [
                                list(step.assets.filter(id__in=viewable_assets))
                            ]
                        ),
                    }
                )
            if om_data:
                df_om = pd.DataFrame(om_data)
                df_om.map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["operating_modes"], index=False
                )

            # 5.x Risk treatment, from the study's current risk assessment.
            # Column names match the risk assessment / applied control imports.
            risk_assessment = study.last_risk_assessment
            if (
                risk_assessment
                and viewable(RiskAssessment).filter(id=risk_assessment.id).exists()
            ):
                pd.DataFrame(
                    [
                        {
                            "ref_id": risk_assessment.ref_id or "",
                            "name": risk_assessment.name,
                            "version": risk_assessment.version or "",
                            "description": risk_assessment.description or "",
                        }
                    ]
                ).map(esc).to_excel(
                    writer, sheet_name=SHEET_NAMES["risk_assessment"], index=False
                )

                # Risk assessment access doesn't imply scenario access
                scenarios = (
                    risk_assessment.risk_scenarios.filter(id__in=viewable(RiskScenario))
                    .select_related("operational_scenario")
                    .prefetch_related(
                        Prefetch("assets", queryset=viewable_assets),
                        Prefetch("threats", queryset=viewable(Threat)),
                        Prefetch("applied_controls", queryset=viewable_controls),
                        Prefetch(
                            "existing_applied_controls", queryset=viewable_controls
                        ),
                    )
                )
                rs_data = []
                for rs in scenarios:
                    rs_data.append(
                        {
                            "ref_id": rs.ref_id or "",
                            "name": rs.name,
                            "description": rs.description or "",
                            "operational_scenario": rs.operational_scenario.name
                            if rs.operational_scenario
                            else "",
                            "assets": "\n".join(a.name for a in rs.assets.all()),
                            "threats": "\n".join(
                                t.ref_id or t.name for t in rs.threats.all()
                            ),
                            "existing_applied_controls": "\n".join(
                                c.name for c in rs.existing_applied_controls.all()
                            ),
                            "inherent_proba": rs.get_inherent_proba()["name"],
                            "inherent_impact": rs.get_inherent_impact()["name"],
                            "inherent_risk": rs.get_inherent_risk()["name"],
                            "current_proba": rs.get_current_proba()["name"],
                            "current_impact": rs.get_current_impact()["name"],
                            "current_risk": rs.get_current_risk()["name"],
                            "treatment": rs.treatment,
                            "applied_controls": "\n".join(
                                c.name for c in rs.applied_controls.all()
                            ),
                            "residual_proba": rs.get_residual_proba()["name"],
                            "residual_impact": rs.get_residual_impact()["name"],
                            "residual_risk": rs.get_residual_risk()["name"],
                            "justification": rs.justification or "",
                        }
                    )
                if rs_data:
                    pd.DataFrame(rs_data).map(esc).to_excel(
                        writer, sheet_name=SHEET_NAMES["risk_scenarios"], index=False
                    )

                measures = viewable_controls.filter(
                    Q(risk_scenarios__in=scenarios) | Q(risk_scenarios_e__in=scenarios)
                ).distinct()
                measures_data = [
                    {
                        "ref_id": ac.ref_id or "",
                        "name": ac.name,
                        "description": ac.description or "",
                        "category": ac.category or "",
                        "csf_function": ac.csf_function or "",
                        "status": ac.status or "",
                        "priority": ac.priority,
                        "effort": ac.effort or "",
                        "start_date": ac.start_date,
                        "eta": ac.eta,
                        "expiry_date": ac.expiry_date,
                        "link": ac.link or "",
                    }
                    for ac in measures
                ]
                if measures_data:
                    pd.DataFrame(measures_data).map(esc).to_excel(
                        writer, sheet_name=SHEET_NAMES["security_measures"], index=False
                    )

            # Apply styling to all sheets
            for sheet_name in writer.sheets:
                worksheet = writer.sheets[sheet_name]
                for col_idx, col in enumerate(worksheet.columns, 1):
                    worksheet.column_dimensions[col[0].column_letter].width = 20
                    for cell in col[1:]:
                        cell.alignment = Alignment(wrap_text=True, vertical="top")

        buffer.seek(0)

        filename = f"ebios-rm-{study.ref_id or study.name[:20]}.xlsx"
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class FearedEventViewSet(BaseModelViewSet):
    model = FearedEvent

    filterset_fields = [
        "ebios_rm_study",
        "ro_to_couples",
        "is_selected",
        "assets",
        "gravity",
        "qualifications",
    ]

    @action(detail=True, name="Get risk matrix", url_path="risk-matrix")
    def risk_matrix(self, request, pk=None):
        feared_event = self.get_object()
        return Response(RiskMatrixReadSerializer(feared_event.risk_matrix).data)

    @action(detail=True, name="Get gravity choices")
    def gravity(self, request, pk):
        feared_event: FearedEvent = self.get_object()
        undefined = dict([(-1, "--")])
        _choices = dict(
            zip(
                list(range(0, 64)),
                [x["name"] for x in feared_event.parsed_matrix["impact"]],
            )
        )
        choices = undefined | _choices
        return Response(choices)

    @action(detail=False, methods=["post"], url_path="batch-create")
    def batch_create(self, request):
        """
        Batch create multiple feared events from a text list.
        Expected format:
        {
            "feared_events_text": "Feared Event 1\\nFeared Event 2\\nREF-001:Feared Event 3",
            "ebios_rm_study": "study-uuid"
        }
        Lines can optionally have a ref_id prefix (REF-001:Feared Event Name).
        Feared events with the same name in the study will be skipped.
        """
        from rest_framework import status as http_status
        from ebios_rm.serializers import FearedEventWriteSerializer
        from iam.models import RoleAssignment
        import structlog

        logger = structlog.get_logger(__name__)

        try:
            feared_events_text = request.data.get("feared_events_text", "")
            study_id = request.data.get("ebios_rm_study")

            if not feared_events_text:
                return Response(
                    {"error": "feared_events_text is required"},
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            if not study_id:
                return Response(
                    {"error": "ebios_rm_study is required"},
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            try:
                study = EbiosRMStudy.objects.get(id=uuid.UUID(str(study_id)))
                if not RoleAssignment.is_object_readable(
                    request.user, EbiosRMStudy, study.id
                ):
                    raise EbiosRMStudy.DoesNotExist
            except ValueError, AttributeError, EbiosRMStudy.DoesNotExist:
                return Response(
                    {"error": "EBIOS RM Study not found"},
                    status=http_status.HTTP_404_NOT_FOUND,
                )

            # Parse the feared events text
            lines = [
                line.strip() for line in feared_events_text.split("\n") if line.strip()
            ]
            created_feared_events = []
            skipped_feared_events = []
            errors = []

            for line in lines:
                # Check for ref_id prefix (REF-001:Feared Event Name)
                ref_id = ""
                feared_event_name = line

                if ":" in line:
                    parts = line.split(":", 1)
                    if len(parts) == 2 and parts[0].strip():
                        ref_id = parts[0].strip()
                        feared_event_name = parts[1].strip()

                if not feared_event_name:
                    errors.append({"line": line, "error": "Empty feared event name"})
                    continue

                # Check if feared event already exists in the study
                existing_feared_event = FearedEvent.objects.filter(
                    name=feared_event_name, ebios_rm_study=study
                ).first()

                if existing_feared_event:
                    # Skip existing feared event
                    skipped_feared_events.append(
                        {
                            "id": str(existing_feared_event.id),
                            "name": existing_feared_event.name,
                            "ref_id": existing_feared_event.ref_id,
                        }
                    )
                    continue

                # Create new feared event using the serializer to respect IAM
                feared_event_data = {
                    "name": feared_event_name,
                    "ebios_rm_study": str(study.id),
                }

                if ref_id:
                    feared_event_data["ref_id"] = ref_id

                serializer = FearedEventWriteSerializer(
                    data=feared_event_data, context={"request": request}
                )

                if serializer.is_valid():
                    try:
                        feared_event = serializer.save()
                    except PermissionDenied as e:
                        return Response(
                            {"error": e.detail},
                            status=http_status.HTTP_403_FORBIDDEN,
                        )

                    created_feared_events.append(
                        {
                            "id": str(feared_event.id),
                            "name": feared_event.name,
                            "ref_id": feared_event.ref_id,
                        }
                    )
                else:
                    errors.append(
                        {
                            "line": line,
                            "errors": serializer.errors,
                        }
                    )

            return Response(
                {
                    "created": len(created_feared_events),
                    "skipped": len(skipped_feared_events),
                    "feared_events": created_feared_events,
                    "skipped_feared_events": skipped_feared_events,
                    "errors": errors,
                },
                status=http_status.HTTP_200_OK,
            )

        except Exception as e:
            logger.error("Error in batch create feared events", error=e)
            return Response(
                {"error": "An error occurred while creating feared events"},
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


def ro_to_scale_choices(study, scale: str) -> dict:
    levels = study.ro_to_scales(translated=True)[scale]
    return {0: "undefined"} | {
        index + 1: level["name"] for index, level in enumerate(levels)
    }


class RoToFilter(GenericFilterSet):
    # Add the custom ordering filter
    ordering = df.OrderingFilter(
        fields=(
            ("created_at", "created_at"),
            ("updated_at", "updated_at"),
            ("risk_origin", "risk_origin"),
            ("motivation", "motivation"),
            ("resources", "resources"),
            ("activity", "activity"),
            (
                "pertinence",
                "pertinence",
            ),
        ),
    )

    pertinence = df.MultipleChoiceFilter(
        choices=RoTo.Pertinence.choices, label="Pertinence"
    )

    class Meta:
        model = RoTo
        fields = [
            "ebios_rm_study",
            "is_selected",
            "risk_origin",
            "target_objective_category",
            "motivation",
            "feared_events",
            "pertinence",
        ]


class RoToViewSet(BaseModelViewSet):
    model = RoTo

    filterset_class = RoToFilter

    @action(detail=True, name="Get motivation choices", url_path="motivation")
    def study_motivation(self, request, pk):
        return Response(
            ro_to_scale_choices(self.get_object().ebios_rm_study, "motivation")
        )

    @action(detail=True, name="Get resources choices", url_path="resources")
    def study_resources(self, request, pk):
        return Response(
            ro_to_scale_choices(self.get_object().ebios_rm_study, "resources")
        )

    @action(detail=True, name="Get activity choices", url_path="activity")
    def study_activity(self, request, pk):
        return Response(
            ro_to_scale_choices(self.get_object().ebios_rm_study, "activity")
        )

    @action(detail=False, name="Get motivation choices")
    def motivation(self, request):
        return Response(dict(RoTo.Motivation.choices))

    @action(detail=False, name="Get resources choices")
    def resources(self, request):
        return Response(dict(RoTo.Resources.choices))

    @action(detail=False, name="Get activity choices")
    def activity(self, request):
        return Response(dict(RoTo.Activity.choices))

    @action(detail=False, name="Get pertinence choices")
    def pertinence(self, request):
        return Response(dict(RoTo.Pertinence.choices))


class NumberInFilter(df.BaseInFilter, df.NumberFilter):
    pass


class StakeholderFilter(df.FilterSet):
    current_criticality = NumberInFilter(method="filter_current_criticality")
    residual_criticality = NumberInFilter(method="filter_residual_criticality")

    class Meta:
        model = Stakeholder
        fields = [
            "ebios_rm_study",
            "is_selected",
            "applied_controls",
            "category",
            "entity",
        ]

    def filter_current_criticality(self, queryset, name, values):
        ids = [obj.id for obj in queryset if obj.current_criticality in values]
        return queryset.filter(id__in=ids)

    def filter_residual_criticality(self, queryset, name, values):
        ids = [obj.id for obj in queryset if obj.residual_criticality in values]
        return queryset.filter(id__in=ids)


class StakeholderOrderingFilter(SmartOrderingFilter):
    """Remap ordering fields that don't map directly to DB columns.

    FK fields like ``entity`` are redirected to ``entity__name`` so the sort
    is alphabetical instead of by UUID.  Computed properties like
    ``current_criticality`` are backed by SQL annotations so the database
    can ORDER BY them.
    """

    field_remap = {
        "entity": "entity__name",
        "current_criticality": "_current_criticality",
        "residual_criticality": "_residual_criticality",
    }

    @staticmethod
    def _criticality_annotation(prefix):
        denom = F(f"{prefix}_maturity") * F(f"{prefix}_trust")
        return Case(
            When(**{f"{prefix}_maturity": 0}, then=Value(0.0)),
            When(**{f"{prefix}_trust": 0}, then=Value(0.0)),
            default=F(f"{prefix}_dependency")
            * F(f"{prefix}_penetration")
            * 1.0
            / denom,
            output_field=FloatField(),
        )

    def get_valid_fields(self, queryset, view, context=None):
        valid = super().get_valid_fields(queryset, view, context or {})
        valid += [(src, src) for src in self.field_remap if src not in dict(valid)]
        return valid

    def filter_queryset(self, request, queryset, view):
        queryset = queryset.annotate(
            _current_criticality=self._criticality_annotation("current"),
            _residual_criticality=self._criticality_annotation("residual"),
        )
        return super().filter_queryset(request, queryset, view)

    def get_ordering(self, request, queryset, view):
        ordering = super().get_ordering(request, queryset, view)
        if not ordering:
            return ordering
        remapped = []
        for f in ordering:
            descending = f.startswith("-")
            field = f[1:] if descending else f
            mapped = self.field_remap.get(field, field)
            remapped.append(f"-{mapped}" if descending else mapped)
        return remapped


class StakeholderViewSet(BaseModelViewSet):
    model = Stakeholder
    filterset_class = StakeholderFilter
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        StakeholderOrderingFilter,
    ]

    @action(detail=False, name="Get category choices")
    def category(self, request):
        categories = Terminology.objects.filter(
            field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP, is_visible=True
        ).values_list("name", "name")
        return Response(dict(categories))

    @action(detail=False, name="Get chart data")
    def chart_data(self, request):
        return Response(ecosystem_radar_chart_data(self.get_queryset()))


class StrategicScenarioViewSet(BaseModelViewSet):
    model = StrategicScenario

    filterset_fields = {
        "ebios_rm_study": ["exact"],
        "attack_paths": ["exact", "isnull"],
    }

    def get_queryset(self):
        """Optimize queryset to prefetch feared events from ro_to_couple"""
        queryset = super().get_queryset()
        return queryset.select_related("ro_to_couple").prefetch_related(
            "ro_to_couple__feared_events"
        )

    @action(detail=True, name="Get gravity choices")
    def gravity(self, request, pk):
        strategic_scenario: StrategicScenario = self.get_object()
        undefined = dict([(-1, "--")])
        _choices = dict(
            zip(
                list(range(0, 64)),
                [
                    x["name"]
                    for x in strategic_scenario.ebios_rm_study.parsed_matrix["impact"]
                ],
            )
        )
        return Response(undefined | _choices)


class AttackPathFilter(GenericFilterSet):
    used = df.BooleanFilter(method="is_used", label="Used")

    def is_used(self, queryset, name, value):
        if value:
            return queryset.filter(operational_scenario__isnull=False)
        return queryset.filter(operational_scenario__isnull=True)

    class Meta:
        model = AttackPath
        fields = [
            "ebios_rm_study",
            "is_selected",
            "used",
            "strategic_scenario",
            "stakeholders",
        ]


class AttackPathViewSet(BaseModelViewSet):
    model = AttackPath

    filterset_class = AttackPathFilter

    def perform_create(self, serializer):
        if not serializer.validated_data.get(
            "ref_id"
        ) and serializer.validated_data.get("strategic_scenario"):
            strategic_scenario = serializer.validated_data["strategic_scenario"]
            ref_id = AttackPath.get_default_ref_id(strategic_scenario)
            serializer.validated_data["ref_id"] = ref_id
        serializer.save()


class OperationalScenarioViewSet(BaseModelViewSet):
    model = OperationalScenario

    filterset_fields = ["ebios_rm_study", "likelihood", "threats", "techniques"]
    search_fields = [
        "attack_path__ref_id",
        "attack_path__name",
        "operating_modes_description",
    ]
    ordering_remap = {"ref_id": "attack_path__ref_id"}

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .prefetch_related("threats", "techniques", "techniques__parent")
        )

    @action(detail=True, name="Get risk matrix", url_path="risk-matrix")
    def risk_matrix(self, request, pk=None):
        attack_path = self.get_object()
        return Response(RiskMatrixReadSerializer(attack_path.risk_matrix).data)

    @action(detail=True, name="Get likelihood choices")
    def likelihood(self, request, pk):
        attack_path: AttackPath = self.get_object()
        undefined = dict([(-1, "--")])
        _choices = dict(
            zip(
                list(range(0, 64)),
                [x["name"] for x in attack_path.parsed_matrix["probability"]],
            )
        )
        choices = undefined | _choices
        return Response(choices)


class ElementaryActionFilter(GenericFilterSet):
    class Meta:
        model = ElementaryAction
        fields = ["attack_stage", "threat"]


class ElementaryActionViewSet(BaseModelViewSet):
    model = ElementaryAction

    filterset_class = ElementaryActionFilter

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder", "threat", "technique__parent__parent")
        )

    def get_protected_error_response_data(self, instance, error):
        operating_modes = list(
            OperatingMode.objects.filter(
                kill_chain_steps__elementary_action=instance
            ).distinct()
        )
        names = ", ".join(om.name for om in operating_modes[:10])
        return {
            "detail": (
                f"Cannot delete elementary action '{instance.name}' — it is "
                f"used in {len(operating_modes)} operating mode kill chain(s)"
                + (f": {names}" if names else "")
                + ". Remove it from those kill chains first."
            ),
        }

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get icon choices")
    def icon(self, request):
        return Response(dict(ElementaryAction.Icon.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get attack stage choices")
    def attack_stage(self, request):
        return Response(dict(ElementaryAction.AttackStage.choices))


class OperatingModeViewSet(BaseModelViewSet):
    model = OperatingMode

    filterset_fields = ["operational_scenario"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=True, name="Get likelihood choices")
    def likelihood(self, request, pk):
        instance: OperatingMode = self.get_object()
        undefined = dict([(-1, "--")])
        _choices = dict(
            zip(
                list(range(0, 64)),
                [x["name"] for x in instance.parsed_matrix["probability"]],
            )
        )
        choices = undefined | _choices
        return Response(choices)

    def _perform_write(self, serializer):
        if not serializer.validated_data.get(
            "ref_id"
        ) and serializer.validated_data.get("operational_scenario"):
            operational_scenario = serializer.validated_data["operational_scenario"]
            ref_id = OperatingMode.get_default_ref_id(operational_scenario)
            serializer.validated_data["ref_id"] = ref_id
        serializer.save()

    @action(detail=False, methods=["get"])
    def default_ref_id(self, request):
        operational_scenario_id = request.query_params.get("operational_scenario")
        if not operational_scenario_id:
            return Response(
                {"error": "Missing 'operational_scenario' parameter."}, status=400
            )
        try:
            from iam.models import RoleAssignment

            if not RoleAssignment.is_object_readable(
                request.user, OperationalScenario, operational_scenario_id
            ):
                return Response({"error": "Not found."}, status=404)
            operational_scenario = OperationalScenario.objects.get(
                pk=operational_scenario_id
            )

            # Use the class method to compute the default ref_id
            default_ref_id = OperatingMode.get_default_ref_id(operational_scenario)
            return Response({"results": default_ref_id})
        except Exception as e:
            logger.error("Error in default_ref_id", error=e)
            return Response(
                {"error": "Error in default_ref_id has occurred."}, status=400
            )

    @action(detail=True, name="Likelihood roll-up of the kill chain steps")
    def quotation(self, request, pk):
        """Cumulative step values under the study's standard or advanced method."""
        mo = self.get_object()
        quotation = mo.quotation()
        if quotation is None:
            return Response({"method": mo.ebios_rm_study.quotation_method})
        return Response(
            {
                "method": mo.ebios_rm_study.quotation_method,
                "likelihood": quotation.likelihood,
                "steps": {
                    step_id: {
                        "probability": quotation.probability[step_id],
                        "difficulty": quotation.difficulty.get(step_id),
                        "likelihood": quotation.step_likelihood[step_id],
                        "critical": step_id in quotation.critical_path,
                    }
                    for step_id in quotation.probability
                },
            }
        )

    @action(detail=True, methods=["post"], name="Save graph for Operating Mode")
    def save_graph(self, request, pk):
        """
        Replace the operating mode's kill chain with the posted graph.

        Each step is keyed by "id": an existing step's UUID updates that step,
        any other key (a client-side id for a node not saved yet) creates one.
        Antecedents reference those keys. Steps left out are deleted. "assets"
        is applied only when sent, so a graph save never drops them; assets the
        user cannot view stay linked, as keeping a link is not creating one.
        """
        from iam.models import RoleAssignment

        mo = self.get_object()
        kill_chain_steps = request.data.get("kill_chain_steps", [])
        if not isinstance(kill_chain_steps, list):
            return Response(
                {"errors": ["kill_chain_steps must be an array."]}, status=400
            )
        graph_columns = request.data.get("graph_columns", None)

        accessible_ea_ids = set(
            RoleAssignment.get_viewable_object_ids(request.user, ElementaryAction)
        )
        accessible_asset_ids = set(
            RoleAssignment.get_viewable_object_ids(request.user, Asset)
        )
        existing_steps = {
            str(step.id): step
            for step in mo.kill_chain_steps.prefetch_related("assets")
        }
        linked_asset_ids = {
            key: {asset.id for asset in step.assets.all()}
            for key, step in existing_steps.items()
        }
        scale_size = len(mo.parsed_matrix["probability"])

        errors = []
        parsed = []
        keys = set()
        for i, step in enumerate(kill_chain_steps):
            if not isinstance(step, dict):
                errors.append(f"Step {i}: invalid step payload.")
                continue
            try:
                ea_id = uuid.UUID(str(step.get("elementary_action")))
            except ValueError, AttributeError, TypeError:
                errors.append(f"Step {i}: invalid elementary_action UUID.")
                continue
            if ea_id not in accessible_ea_ids:
                errors.append(f"Step {i}: elementary action is not accessible.")
                continue

            key = str(step.get("id") or ea_id)
            if key in keys:
                errors.append(f"Step {i}: duplicate step id.")
                continue
            keys.add(key)

            logic_operator = step.get("logic_operator")
            if logic_operator and logic_operator not in ("AND", "OR"):
                errors.append(f"Step {i}: logic_operator must be 'AND', 'OR', or null.")

            antecedent_keys = [str(a) for a in step.get("antecedents", []) or []]
            if key in antecedent_keys:
                errors.append(f"Step {i}: a step cannot be its own antecedent.")

            asset_ids = step.get("assets")
            if asset_ids is not None:
                if not isinstance(asset_ids, list):
                    errors.append(f"Step {i}: assets must be an array.")
                    asset_ids = None
                else:
                    try:
                        asset_ids = [uuid.UUID(str(a)) for a in asset_ids]
                    except ValueError, AttributeError, TypeError:
                        errors.append(f"Step {i}: invalid asset UUID.")
                        asset_ids = None
                    else:
                        if not set(asset_ids) <= accessible_asset_ids | (
                            linked_asset_ids.get(key, set())
                        ):
                            errors.append(f"Step {i}: asset is not accessible.")

            ratings = {}
            for field in ("success_probability", "technical_difficulty"):
                if field in step:
                    level = step[field]
                    if not isinstance(level, int) or not -1 <= level < scale_size:
                        errors.append(
                            f"Step {i}: {field} must be an integer between -1 and {scale_size - 1}."
                        )
                    else:
                        ratings[field] = level
            if "success_probability_pct" in step:
                pct = step["success_probability_pct"]
                if pct is not None and (
                    isinstance(pct, bool)
                    or not isinstance(pct, (int, float))
                    or not 0 <= pct <= 100
                ):
                    errors.append(
                        f"Step {i}: success_probability_pct must be between 0 and 100."
                    )
                else:
                    ratings["success_probability_pct"] = pct

            parsed.append(
                {
                    "ratings": ratings,
                    "index": i,
                    "key": key,
                    "ea_id": ea_id,
                    "antecedent_keys": antecedent_keys,
                    "logic_operator": logic_operator,
                    "assets": asset_ids,
                    "position_x": step.get("position_x", 0),
                    "position_y": step.get("position_y", 0),
                }
            )

        stages = dict(
            ElementaryAction.objects.filter(
                id__in={p["ea_id"] for p in parsed}
            ).values_list("id", "attack_stage")
        )
        stage_by_key = {p["key"]: stages.get(p["ea_id"]) for p in parsed}
        for p in parsed:
            for antecedent_key in p["antecedent_keys"]:
                if antecedent_key not in stage_by_key:
                    errors.append(f"Step {p['index']}: unknown antecedent.")
                elif stage_by_key[antecedent_key] > stage_by_key[p["key"]]:
                    errors.append(
                        f"Step {p['index']}: antecedent attack stage must be same or before the action's stage."
                    )

        # Kahn's algorithm: every step must be reachable without a cycle.
        indegree = {p["key"]: 0 for p in parsed}
        successors = {p["key"]: [] for p in parsed}
        for p in parsed:
            for antecedent_key in set(p["antecedent_keys"]):
                if antecedent_key in successors:
                    successors[antecedent_key].append(p["key"])
                    indegree[p["key"]] += 1
        queue = [k for k, d in indegree.items() if d == 0]
        visited = 0
        while queue:
            current = queue.pop()
            visited += 1
            for successor in successors[current]:
                indegree[successor] -= 1
                if indegree[successor] == 0:
                    queue.append(successor)
        if visited != len(parsed):
            errors.append("The kill chain graph contains a cycle.")

        if errors:
            return Response({"errors": errors}, status=400)

        with transaction.atomic():
            if graph_columns is not None:
                mo.graph_columns = graph_columns
                mo.save(update_fields=["graph_columns"])

            saved = {}
            for p in parsed:
                antecedent_count = len(set(p["antecedent_keys"]))
                fields = {
                    "elementary_action_id": p["ea_id"],
                    "logic_operator": p["logic_operator"]
                    if antecedent_count > 1
                    else None,
                    "position_x": p["position_x"],
                    "position_y": p["position_y"],
                    **p["ratings"],
                }
                step = existing_steps.get(p["key"])
                if step is None:
                    step = KillChain.objects.create(
                        operating_mode=mo, folder=mo.folder, **fields
                    )
                else:
                    for name, value in fields.items():
                        setattr(step, name, value)
                    step.save()
                if p["assets"] is not None:
                    hidden = (
                        linked_asset_ids.get(p["key"], set()) - accessible_asset_ids
                    )
                    step.assets.set(set(p["assets"]) | hidden)
                saved[p["key"]] = step

            for p in parsed:
                saved[p["key"]].antecedents.set(
                    [saved[k] for k in set(p["antecedent_keys"])]
                )

            kept_ids = {step.id for step in saved.values()}
            mo.kill_chain_steps.exclude(id__in=kept_ids).delete()
            mo.refresh_likelihood()

        return self.build_graph(request, pk)

    @action(detail=True, name="Build graph for Operating Mode")
    def build_graph(self, request, pk):
        mo = self.get_object()
        nodes = []
        links = []
        groups = {0: "grp00", 1: "grp10", 2: "grp20", 3: "grp30"}
        panels = {
            0: "reconnaissance",
            1: "initialAccess",
            2: "discovery",
            3: "exploitation",
        }
        panel_nodes = {panel: [] for panel in panels.values()}

        steps = (
            mo.kill_chain_steps.select_related("elementary_action")
            .prefetch_related("antecedents__elementary_action")
            .order_by("elementary_action__attack_stage", "created_at")
        )
        for step in steps:
            ea = step.elementary_action
            entry = {
                "id": step.id,
                "label": ea.name,
                "group": groups.get(ea.attack_stage),
                "elementary_action": ea.id,
            }
            if ea.icon:
                entry["icon"] = ea.icon_fa_hex
            nodes.append(entry)
            panel_name = panels.get(ea.attack_stage)
            if panel_name:
                panel_nodes[panel_name].append(step.id)

        for step in steps:
            antecedents = sorted(
                step.antecedents.all(),
                key=lambda a: a.elementary_action.attack_stage,
            )
            if not antecedents:
                continue
            target = step.id
            if step.logic_operator:
                operator_id = f"{step.id}-{step.logic_operator}"
                nodes.append(
                    {
                        "id": operator_id,
                        "icon": step.logic_operator,
                        "shape": "circle",
                        "size": 45,
                    }
                )
                panel_name = panels.get(antecedents[0].elementary_action.attack_stage)
                if panel_name:
                    panel_nodes[panel_name].append(operator_id)
                links.append({"source": operator_id, "target": step.id})
                target = operator_id
            for antecedent in antecedents:
                links.append({"source": antecedent.id, "target": target})

        return Response(
            {"nodes": nodes, "links": links, "panelNodes": panel_nodes, "mo_id": mo.id}
        )


class KillChainFilter(GenericFilterSet):
    available_antecedents_for = df.UUIDFilter(
        method="filter_available_antecedents_for",
        label="Steps that can precede the given step",
    )
    max_attack_stage = df.NumberFilter(
        field_name="elementary_action__attack_stage", lookup_expr="lte"
    )

    def filter_available_antecedents_for(self, queryset, name, value):
        step = KillChain.objects.filter(id=value).first()
        if step is None:
            return queryset
        return queryset.filter(
            operating_mode=step.operating_mode,
            elementary_action__attack_stage__lte=step.elementary_action.attack_stage,
        ).exclude(id__in={step.id} | step.descendant_ids())

    class Meta:
        model = KillChain
        fields = ["operating_mode", "elementary_action"]


class KillChainViewSet(BaseModelViewSet):
    model = KillChain

    filterset_class = KillChainFilter

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get logic operators choices")
    def logic_operator(self, request):
        return Response(dict(KillChain.LogicOperator.choices))

    def perform_create(self, serializer):
        instance = super().perform_create(serializer)
        instance.operating_mode.refresh_likelihood()
        return instance

    def perform_update(self, serializer):
        previous_operating_mode = serializer.instance.operating_mode
        instance = super().perform_update(serializer)
        instance.operating_mode.refresh_likelihood()
        # A step moved to another operating mode leaves its old one to recompute
        if previous_operating_mode.pk != instance.operating_mode_id:
            previous_operating_mode.refresh_likelihood()
        return instance

    def perform_destroy(self, instance):
        operating_mode = instance.operating_mode
        super().perform_destroy(instance)
        operating_mode.refresh_likelihood()
