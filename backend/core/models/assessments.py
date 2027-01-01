import math
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from datetime import date, datetime

from django.contrib.contenttypes.fields import GenericForeignKey
from typing import (
    Self,
    Optional,
    Literal,
    Final,
    Iterable,
)
import statistics

from django.utils import timezone

from django.utils.functional import cached_property
from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import F, Q, Exists, OuterRef, Prefetch, Count, Value
from django.db.models.functions import Coalesce
from django.utils.translation import gettext_lazy as _

from iam.models import Folder, FolderMixin, User

from library.helpers import (
    get_referential_translation,
    update_translations_in_object,
)

from core.staircase import expand_scope

from ..base_models import (
    AutoRefIdMixin,
    AbstractBaseModel,
    ETADueDateMixin,
    NameDescriptionMixin,
)
from ..utils import (
    aggregate_compute_results,
    aggregate_tiered_results,
    camel_case,
    project_weighted_sum,
    question_score_bounds,
    resolve_compute_result,
    resolve_result_tier,
    _is_question_visible,
    _build_answer_context,
)
from ..framework_exports import available_for as available_framework_exports
from collections import defaultdict
from .base import (
    FilteringLabelMixin,
    _build_requirement_assessment_quality_context,
    _defer_once,
    _issue_object,
    _requirement_assessment_quality_findings,
    _serialize_for_quality_check,
    clean_score,
    defer_outcome_evaluation,
    logger,
)
from .domain import (
    AppliedControl,
    Asset,
    Evidence,
    EvidenceRevision,
    HistoricalMetric,
    Incident,
    Perimeter,
    SecurityException,
    Vulnerability,
)
from .referential import (
    Framework,
    Question,
    RequirementMapping,
    RequirementNode,
    RiskMatrix,
    Terminology,
    Threat,
)


########################### Secondary objects #########################


class Assessment(NameDescriptionMixin, ETADueDateMixin, FolderMixin):
    class Status(models.TextChoices):
        PLANNED = "planned", _("Planned")
        IN_PROGRESS = "in_progress", _("In progress")
        IN_REVIEW = "in_review", _("In review")
        DONE = "done", _("Done")
        DEPRECATED = "deprecated", _("Deprecated")

    perimeter = models.ForeignKey(
        Perimeter,
        on_delete=models.SET_NULL,
        verbose_name=_("Perimeter"),
        null=True,
        blank=True,
    )
    version = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text=_("Version of the compliance assessment (eg. 1.0, 2.0, etc.)"),
        verbose_name=_("Version"),
        default="1.0",
    )
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.PLANNED,
        verbose_name=_("Status"),
        blank=True,
        null=True,
    )
    reviewers = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Reviewers"),
        related_name="%(class)s_reviewers",
    )
    authors = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Authors"),
        related_name="%(class)s_authors",
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))

    is_locked = models.BooleanField(
        default=False,
        null=True,
        verbose_name=_("Is locked"),
    )
    fields_to_check = ["name", "version"]

    class Meta:
        abstract = True

    def resolve_auto_ref_id_parent(self) -> None:
        """An assessment left on the root folder lands in its perimeter's domain."""
        if self.perimeter and (
            not self.folder or self.folder == Folder.get_root_folder()
        ):
            self.folder = self.perimeter.folder

    def save(self, *args, **kwargs) -> None:
        self.resolve_auto_ref_id_parent()
        return super().save(*args, **kwargs)


class RiskAssessment(AutoRefIdMixin, Assessment, FilteringLabelMixin):
    risk_matrix = models.ForeignKey(
        RiskMatrix,
        on_delete=models.PROTECT,
        help_text=_("WARNING! After choosing it, you will not be able to change it"),
        verbose_name=_("Risk matrix"),
    )
    risk_tolerance = models.SmallIntegerField(
        default=-1, verbose_name=_("Risk tolerance")
    )
    auto_ref_id_prefix = "RA"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )
    ebios_rm_study = models.ForeignKey(
        "ebios_rm.EbiosRMStudy",
        verbose_name=_("EBIOS RM study"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="risk_assessments",
    )
    auto_sync = models.BooleanField(
        default=False,
        verbose_name=_("Automatic sync to actions"),
    )

    class Meta:
        verbose_name = _("Risk assessment")
        verbose_name_plural = _("Risk assessments")

    def upsert_daily_metrics(self):
        per_treatment = self.get_per_treatment()

        total = RiskScenario.objects.filter(risk_assessment=self).count()
        data = {
            "scenarios": {
                "total": total,
                "per_treatment": per_treatment,
            },
        }

        HistoricalMetric.update_daily_metric(
            model=self.__class__.__name__, object_id=self.id, data=data
        )

        # Also update BuiltinMetricSample
        from metrology.models import BuiltinMetricSample

        BuiltinMetricSample.update_or_create_snapshot(self)

    def __str__(self) -> str:
        return f"{self.name} - {self.version}"

    def get_per_treatment(self) -> dict:
        output = dict()
        for treatment in RiskScenario.TREATMENT_OPTIONS:
            output[treatment[0]] = (
                RiskScenario.objects.filter(risk_assessment=self)
                .filter(treatment=treatment[0])
                .count()
            )
        return output

    def sync_to_applied_controls(self, reset_residual=False, dry_run: bool = False):
        scenarios: list[RiskScenario] = list(self.risk_scenarios.all())
        changed_scenarios = list()
        for scenario in scenarios:
            cur = scenario.sync_to_applied_controls(
                reset_residual=reset_residual, dry_run=dry_run
            )
            if len(cur) > 0:
                changed_scenarios.append(scenario)
        return changed_scenarios

    def save(self, *args, **kwargs) -> None:
        old_matrix_id = None
        if self.pk:
            old_matrix_id = (
                RiskAssessment.objects.filter(pk=self.pk)
                .values_list("risk_matrix_id", flat=True)
                .first()
            )

            matrix_changed = (
                old_matrix_id is not None and old_matrix_id != self.risk_matrix_id
            )

            with transaction.atomic():
                super().save(*args, **kwargs)

                if matrix_changed:
                    probabilities = list(range(len(self.risk_matrix.probability or [])))
                    impacts = list(range(len(self.risk_matrix.impact or [])))

                    min_prob, max_prob = min(probabilities), max(probabilities)
                    min_impact, max_impact = min(impacts), max(impacts)

                    fields = [
                        ("current_proba", min_prob, max_prob),
                        ("current_impact", min_impact, max_impact),
                        ("residual_proba", min_prob, max_prob),
                        ("residual_impact", min_impact, max_impact),
                        ("inherent_proba", min_prob, max_prob),
                        ("inherent_impact", min_impact, max_impact),
                    ]

                    for scenario in self.risk_scenarios.all():
                        for field_name, min_val, max_val in fields:
                            value = getattr(scenario, field_name)
                            if value < 0:  # keep “not rated”
                                continue
                            setattr(
                                scenario, field_name, max(min_val, min(value, max_val))
                            )
                        scenario.save()

        self.upsert_daily_metrics()

    @property
    def path_display(self) -> str:
        if self.perimeter:
            return (
                f"{self.perimeter.folder}/{self.perimeter}/{self.name} - {self.version}"
            )
        else:
            return f"{self.folder}/{self.name} - {self.version}"

    def get_scenario_count(self) -> int:
        count = RiskScenario.objects.filter(risk_assessment=self.id).count()
        scenario_count = count
        return scenario_count

    @classmethod
    def get_status_choices(cls) -> list[tuple[str, str]]:
        """Returns the status choices with an additional empty choice at the end for null status"""
        choices = list(RiskAssessment.Status.choices)
        choices.append(("--", "--"))
        return choices

    def quality_check(self) -> dict:
        from .operations import RiskAcceptance

        errors_lst = list()
        warnings_lst = list()
        info_lst = list()
        # --- check on the risk risk_assessment:
        _object = _issue_object(self, "status")
        if self.status == Assessment.Status.IN_PROGRESS:
            info_lst.append(
                {
                    "msg": _("{}: Risk assessment is still in progress").format(
                        str(self)
                    ),
                    "msgid": "riskAssessmentInProgress",
                    "obj_type": "risk_assessment",
                    "object": _object,
                }
            )
        if not self.authors.all():
            info_lst.append(
                {
                    "msg": _("{}: No author assigned to this risk assessment").format(
                        str(self)
                    ),
                    "msgid": "riskAssessmentNoAuthor",
                    "obj_type": "risk_assessment",
                    "object": _object,
                }
            )
        if not self.risk_scenarios.all():
            warnings_lst.append(
                {
                    "msg": _(
                        "{}: RiskAssessment is empty. No risk scenario declared yet"
                    ).format(self),
                    "msgid": "riskAssessmentEmpty",
                    "obj_type": "risk_assessment",
                    "object": _object,
                }
            )
        # ---

        # --- checks on the risk scenarios
        # TODO: Refactor this
        scenarios = _serialize_for_quality_check(
            self.risk_scenarios.all().order_by("created_at")
        )
        for ri in scenarios:
            ri_object = _issue_object(ri, "ref_id", "treatment")
            if ri["current_level"] < 0:
                warnings_lst.append(
                    {
                        "msg": _("{} current risk level has not been assessed").format(
                            ri["name"]
                        ),
                        "msgid": "riskScenarioNoCurrentLevel",
                        "link": f"risk-scenarios/{ri['id']}",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )
            if ri["residual_level"] < 0 and ri["current_level"] >= 0:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} residual risk level has not been assessed. If no additional measures are applied, it should be at the same level as the current risk"
                        ).format(ri["name"]),
                        "msgid": "riskScenarioNoResidualLevel",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )
            if ri["residual_level"] > ri["current_level"]:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} residual risk level is higher than the current one"
                        ).format(ri["name"]),
                        "msgid": "riskScenarioResidualHigherThanCurrent",
                        "link": f"risk-scenarios/{ri['id']}",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )
            if ri["residual_proba"] > ri["current_proba"]:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} residual risk probability is higher than the current one"
                        ).format(ri["name"]),
                        "msgid": "riskScenarioResidualProbaHigherThanCurrent",
                        "link": f"risk-scenarios/{ri['id']}",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )
            if ri["residual_impact"] > ri["current_impact"]:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} residual risk impact is higher than the current one"
                        ).format(ri["name"]),
                        "msgid": "riskScenarioResidualImpactHigherThanCurrent",
                        "link": f"risk-scenarios/{ri['id']}",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )

            if (
                ri["residual_level"] < ri["current_level"]
                or ri["residual_proba"] < ri["current_proba"]
                or ri["residual_impact"] < ri["current_impact"]
            ):
                if (
                    len(ri.get("applied_controls", {})) == 0
                    and ri["residual_level"] >= 0
                ):
                    errors_lst.append(
                        {
                            "msg": _(
                                "{}: residual risk level has been lowered without any specific measure"
                            ).format(ri["name"]),
                            "msgid": "riskScenarioResidualLoweredWithoutMeasures",
                            "link": f"risk-scenarios/{ri['id']}",
                            "obj_type": "riskscenario",
                            "object": ri_object,
                        }
                    )

            if ri["treatment"] == "accepted":
                if not ri.get("riskacceptance_set", {}).get("exists", lambda: False)():
                    warnings_lst.append(
                        {
                            "msg": _(
                                "{} risk accepted but no risk acceptance attached"
                            ).format(ri),
                            "msgid": "riskScenarioAcceptedNoAcceptance",
                            "link": f"risk-scenarios/{ri['id']}",
                            "obj_type": "riskscenario",
                            "object": ri_object,
                        }
                    )

        # --- checks on existing_applied_controls (controls marked as existing but not active)
        # Create a mapping of scenario ID to scenario object with prefetched controls
        scenario_objects = {
            str(s.id): s
            for s in self.risk_scenarios.prefetch_related(
                "existing_applied_controls", "applied_controls"
            ).all()
        }

        for ri in scenarios:
            scenario_obj = scenario_objects.get(ri["id"])
            if not scenario_obj:
                continue
            existing_controls_set = set(scenario_obj.existing_applied_controls.all())
            applied_controls_set = set(scenario_obj.applied_controls.all())

            # Check for controls appearing in both lists
            duplicate_controls = existing_controls_set & applied_controls_set
            for duplicate_control in duplicate_controls:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} appears in both existing and additional controls"
                        ).format(duplicate_control.name),
                        "msgid": "controlInBothLists",
                        "link": f"applied-controls/{duplicate_control.id}",
                        "obj_type": "appliedcontrol",
                        "object": _issue_object(
                            duplicate_control, "status", "eta", "priority"
                        ),
                    }
                )

            # Check for existing controls that are not active
            for existing_control in scenario_obj.existing_applied_controls.all():
                if existing_control.status != "active":
                    errors_lst.append(
                        {
                            "msg": _(
                                "{} is marked as an existing control but its status is not active"
                            ).format(existing_control.name),
                            "msgid": "existingControlNotActive",
                            "link": f"applied-controls/{existing_control.id}",
                            "obj_type": "appliedcontrol",
                            "object": _issue_object(
                                existing_control, "status", "eta", "priority"
                            ),
                        }
                    )

        # --- checks on the applied controls
        measures = _serialize_for_quality_check(
            AppliedControl.objects.filter(
                models.Q(risk_scenarios__risk_assessment=self)
                | models.Q(risk_scenarios_e__risk_assessment=self)
            )
            .distinct()
            .order_by("created_at")
        )
        planned_ids = {
            str(pk)
            for pk in AppliedControl.objects.filter(
                risk_scenarios__risk_assessment=self
            ).values_list("id", flat=True)
        }

        for mtg in measures:
            mtg_object = _issue_object(mtg, "status", "eta", "priority")
            if mtg["status"] == "active" and not mtg["evidences"]:
                warnings_lst.append(
                    {
                        "msg": _(
                            "{}: Applied control is active but has no evidence attached"
                        ).format(mtg["name"]),
                        "msgid": "appliedControlActiveNoEvidence",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )

            if mtg["id"] not in planned_ids:
                continue

            if not mtg["eta"] and not mtg["status"] == "active":
                warnings_lst.append(
                    {
                        "msg": _("{} does not have an ETA").format(mtg["name"]),
                        "msgid": "appliedControlNoETA",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )
            elif mtg["eta"] and not mtg["status"] == "active":
                if date.today() > datetime.strptime(mtg["eta"], "%Y-%m-%d").date():
                    errors_lst.append(
                        {
                            "msg": _(
                                "{} ETA is in the past now. Consider updating its status or the date"
                            ).format(mtg["name"]),
                            "msgid": "appliedControlETAInPast",
                            "link": f"applied-controls/{mtg['id']}",
                            "obj_type": "appliedcontrol",
                            "object": mtg_object,
                        }
                    )

            if not mtg["effort"]:
                warnings_lst.append(
                    {
                        "msg": _(
                            "{} does not have an estimated effort. This will help you for prioritization"
                        ).format(mtg["name"]),
                        "msgid": "appliedControlNoEffort",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )

            if not mtg["cost"]:
                warnings_lst.append(
                    {
                        "msg": _(
                            "{} does not have an estimated cost. This will help you for prioritization"
                        ).format(mtg["name"]),
                        "msgid": "appliedControlNoCost",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )

            if not mtg["link"]:
                info_lst.append(
                    {
                        "msg": _(
                            "{}: Applied control does not have an external link attached. This will help you for follow-up"
                        ).format(mtg["name"]),
                        "msgid": "appliedControlNoLink",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )

        # --- checks on the risk acceptances
        acceptances = _serialize_for_quality_check(
            RiskAcceptance.objects.filter(risk_scenarios__risk_assessment=self)
            .distinct()
            .order_by("created_at")
        )
        for ra in acceptances:
            ra_object = _issue_object(ra, "state", "expiry_date")
            if not ra["expiry_date"]:
                warnings_lst.append(
                    {
                        "msg": _("{}: Acceptance has no expiry date").format(
                            ra["name"]
                        ),
                        "msgid": "riskAcceptanceNoExpiryDate",
                        "link": f"risk-acceptances/{ra['id']}",
                        "obj_type": "riskacceptance",
                        "object": ra_object,
                    }
                )
                continue
            if date.today() > datetime.strptime(ra["expiry_date"], "%Y-%m-%d").date():
                errors_lst.append(
                    {
                        "msg": _(
                            "{}: Acceptance has expired. Consider updating the status or the date"
                        ).format(ra["name"]),
                        "msgid": "riskAcceptanceExpired",
                        "link": f"risk-acceptances/{ra['id']}",
                        "obj_type": "riskacceptance",
                        "object": ra_object,
                    }
                )

        findings = {
            "errors": errors_lst,
            "warnings": warnings_lst,
            "info": info_lst,
            "count": sum([len(errors_lst), len(warnings_lst), len(info_lst)]),
        }
        return findings

    # NOTE: if your save() method throws an exception, you might want to override the clean() method to prevent
    # 500 errors when the form submitted. See https://docs.djangoproject.com/en/dev/ref/models/instances/#django.db.models.Model.clean


def risk_scoring(probability, impact, risk_matrix: RiskMatrix) -> int:
    fields = risk_matrix.json_definition
    risk_index = fields["grid"][probability][impact]
    return risk_index


class RiskScenario(
    AutoRefIdMixin, NameDescriptionMixin, FilteringLabelMixin, FolderMixin
):
    TREATMENT_OPTIONS = [
        ("open", _("Open")),
        ("mitigate", _("Mitigate")),
        ("accept", _("Accept")),
        ("avoid", _("Avoid")),
        ("transfer", _("Transfer")),
        ("cancelled", _("Cancelled")),
    ]

    DEFAULT_SOK_OPTIONS = {
        -1: {
            "name": _("--"),
            "description": _(
                "The strength of the knowledge supporting the assessment is undefined"
            ),
        },
        0: {
            "name": _("Low"),
            "description": _(
                "The strength of the knowledge supporting the assessment is low"
            ),
            "symbol": "◇",
        },
        1: {
            "name": _("Medium"),
            "description": _(
                "The strength of the knowledge supporting the assessment is medium"
            ),
            "symbol": "⬙",
        },
        2: {
            "name": _("High"),
            "description": _(
                "The strength of the knowledge supporting the assessment is high"
            ),
            "symbol": "◆",
        },
    }

    risk_assessment = models.ForeignKey(
        RiskAssessment,
        on_delete=models.CASCADE,
        verbose_name=_("RiskAssessment"),
        related_name="risk_scenarios",
    )
    operational_scenario = models.ForeignKey(
        "ebios_rm.OperationalScenario",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Operational scenario"),
        related_name="risk_scenarios",
        help_text=_("EBIOS RM operational scenario that generated this risk scenario"),
    )
    assets = models.ManyToManyField(
        Asset,
        verbose_name=_("Assets"),
        blank=True,
        help_text=_("Assets impacted by the risk scenario"),
        related_name="risk_scenarios",
    )
    vulnerabilities = models.ManyToManyField(
        Vulnerability,
        verbose_name=_("Vulnerabilities"),
        blank=True,
        help_text=_("Vulnerabities exploited by the risk scenario"),
        related_name="risk_scenarios",
    )
    incidents = models.ManyToManyField(
        Incident,
        verbose_name=_("Incidents"),
        blank=True,
        help_text=_("Incidents that materialized this risk scenario"),
        related_name="risk_scenarios",
    )
    applied_controls = models.ManyToManyField(
        AppliedControl,
        verbose_name=_("Applied controls"),
        blank=True,
        related_name="risk_scenarios",
    )
    threats = models.ManyToManyField(
        Threat,
        verbose_name=_("Threats"),
        blank=True,
        related_name="risk_scenarios",
    )
    # DEPRECATED field existing_controls - remove when dummy data are cleaned up and we're resilient to dropping the field on all import capabilities
    existing_controls = models.TextField(
        max_length=2000,
        help_text=_(
            "The existing controls to manage this risk. Edit the risk scenario to add extra applied controls."
        ),
        blank=True,
        verbose_name=_("Existing controls"),
    )
    risk_origin = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        verbose_name=_("Risk origin"),
        related_name="risk_scenario_risk_origins",
        limit_choices_to={
            "field_path": Terminology.FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        null=True,
        blank=True,
    )
    antecedent_scenarios = models.ManyToManyField(
        "self",
        symmetrical=False,
        verbose_name=_("Antecedent scenarios"),
        blank=True,
        help_text=_("Risk scenarios that precede this scenario"),
        related_name="consequent_scenarios",
    )
    existing_applied_controls = models.ManyToManyField(
        AppliedControl,
        verbose_name=_("Existing Applied controls"),
        blank=True,
        related_name="risk_scenarios_e",
    )

    owner = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Owner"),
        related_name="risk_scenarios",
    )
    # inherent
    inherent_proba = models.SmallIntegerField(
        default=-1, verbose_name=_("inherent probability")
    )
    inherent_impact = models.SmallIntegerField(
        default=-1, verbose_name=_("inherent impact")
    )
    inherent_level = models.SmallIntegerField(
        default=-1,
        verbose_name=_("inherent level"),
        help_text=_(
            "The risk level if no measures are applied. Automatically updated on Save, based on the chosen risk matrix"
        ),
    )

    # current
    current_proba = models.SmallIntegerField(
        default=-1, verbose_name=_("Current probability")
    )
    current_impact = models.SmallIntegerField(
        default=-1, verbose_name=_("Current impact")
    )
    current_level = models.SmallIntegerField(
        default=-1,
        verbose_name=_("Current level"),
        help_text=_(
            "The risk level given the current measures. Automatically updated on Save, based on the chosen risk matrix"
        ),
    )

    # residual
    residual_proba = models.SmallIntegerField(
        default=-1, verbose_name=_("Residual probability")
    )
    residual_impact = models.SmallIntegerField(
        default=-1, verbose_name=_("Residual impact")
    )
    residual_level = models.SmallIntegerField(
        default=-1,
        verbose_name=_("Residual level"),
        help_text=_(
            "The risk level when all the extra measures are done. Automatically updated on Save, based on the chosen risk matrix"
        ),
    )

    target_treatment_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Target treatment date"),
    )
    treatment = models.CharField(
        max_length=20,
        choices=TREATMENT_OPTIONS,
        default="open",
        verbose_name=_("Treatment status"),
    )

    auto_ref_id_prefix = "R"
    auto_ref_id_parent = "risk_assessment"

    def next_ref_id(self, prefix: str) -> str:
        return self.get_default_ref_id(self.risk_assessment, prefix)

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )

    qualifications = models.ManyToManyField(
        Terminology,
        verbose_name="Qualifications",
        related_name="risk_scenarios_qualifications",
        limit_choices_to={
            "field_path": Terminology.FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        blank=True,
    )

    strength_of_knowledge = models.IntegerField(
        default=-1,
        verbose_name=_("Strength of Knowledge"),
        help_text=_("The strength of the knowledge supporting the assessment"),
    )
    justification = models.CharField(
        max_length=2000, blank=True, null=True, verbose_name=_("Justification")
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="risk_scenarios",
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Risk scenario")
        verbose_name_plural = _("Risk scenarios")

    # def get_rating_options(self, field: str) -> list[tuple]:
    #     risk_matrix = self.risk_assessment.risk_matrix.parse_json()
    #     return [(k, v) for k, v in risk_matrix.fields[field].items()]

    def get_folder_full_path(self, *, include_root: bool = False) -> list[Folder]:
        return self.risk_assessment.get_folder_full_path(include_root=include_root)

    @property
    def is_locked(self) -> bool:
        return self.risk_assessment.is_locked

    @classmethod
    def get_default_ref_id(
        cls, risk_assessment: RiskAssessment, prefix: str | None = None
    ):
        """return associated risk assessment id"""
        prefix = prefix or cls.current_auto_ref_id_prefix()
        scenarios_ref_ids = list(
            cls.objects.filter(risk_assessment=risk_assessment).values_list(
                "ref_id", flat=True
            )
        )
        nb_scenarios = len(scenarios_ref_ids) + 1
        candidates = [f"{prefix}.{i:02d}" for i in range(1, nb_scenarios + 1)]
        return next(
            x
            for x in candidates
            if x.lower() not in {r.lower() for r in scenarios_ref_ids if r}
        )

    def parent_perimeter(self):
        return self.risk_assessment.perimeter

    parent_perimeter.short_description = _("Perimeter")

    def get_matrix(self):
        return self.risk_assessment.risk_matrix.parse_json_translated()

    @property
    def within_tolerance(self) -> Literal["YES", "NO", "--"]:
        tolerance = self.risk_assessment.risk_tolerance
        if tolerance >= 0:
            if self.current_level <= tolerance:
                return "YES"
            else:
                return "NO"
        return "--"

    def _get_risk_data(self, value: int, data_key: str):
        """
        A generic helper method to retrieve and format risk-related data.

        Args:
            value (int): The risk level, impact, or probability value.
            data_key (str): The key to access in the risk matrix ('risk', 'impact', or 'probability').
        """
        # Handle the "not rated" case
        if value < 0:
            not_rated_response = {
                "abbreviation": "--",
                "name": "--",
                "description": "not rated",
                "value": -1,
            }
            # Add hexcolor only for the main risk level
            if data_key == "risk":
                not_rated_response["hexcolor"] = "#A9A9A9"
            return not_rated_response

        # Handle the rated case
        risk_matrix = self.get_matrix()
        data = {
            **risk_matrix[data_key][value],
            "value": value,
        }

        # Apply translations only for the main risk level
        if data_key == "risk":
            update_translations_in_object(data)

        return data

    # --- Inherent Methods ---
    def get_inherent_risk(self):
        return self._get_risk_data(self.inherent_level, "risk")

    def get_inherent_impact(self):
        return self._get_risk_data(self.inherent_impact, "impact")

    def get_inherent_proba(self):
        return self._get_risk_data(self.inherent_proba, "probability")

    # --- Current Methods ---
    def get_current_risk(self):
        return self._get_risk_data(self.current_level, "risk")

    def get_current_impact(self):
        return self._get_risk_data(self.current_impact, "impact")

    def get_current_proba(self):
        return self._get_risk_data(self.current_proba, "probability")

    # --- Residual Methods ---
    def get_residual_risk(self):
        return self._get_risk_data(self.residual_level, "risk")

    def get_residual_impact(self):
        return self._get_risk_data(self.residual_impact, "impact")

    def get_residual_proba(self):
        return self._get_risk_data(self.residual_proba, "probability")

    def get_strength_of_knowledge(self):
        if self.strength_of_knowledge < 0:
            return self.DEFAULT_SOK_OPTIONS[-1]
        return self.DEFAULT_SOK_OPTIONS[self.strength_of_knowledge]

    def ancestors_plus_self(self):
        """
        Returns a set containing the scenario itself and all its ancestors (antecedents, transitively).
        """
        from collections import deque

        all_links = self.__class__.antecedent_scenarios.through.objects.values_list(
            "from_riskscenario_id", "to_riskscenario_id"
        )
        child_to_parents_map = {}
        for child_id, parent_id in all_links:
            if child_id not in child_to_parents_map:
                child_to_parents_map[child_id] = set()
            child_to_parents_map[child_id].add(parent_id)

        ancestor_ids = {self.pk}
        queue = deque([self.pk])
        while queue:
            current_id = queue.popleft()
            parent_ids = child_to_parents_map.get(current_id, set())
            for parent_id in parent_ids:
                if parent_id not in ancestor_ids:
                    ancestor_ids.add(parent_id)
                    queue.append(parent_id)

        return self.__class__.objects.filter(id__in=ancestor_ids)

    def sync_to_applied_controls(self, reset_residual=False, dry_run=True):
        """
        If all extra controls are active, move them to existing controls and reset the residual assessment.

        Params:
            dry_run (bool): if True, do not actually perform the operation, just return the list of controls that would be moved.
        """
        extra_controls = list(self.applied_controls.all())
        if not extra_controls:
            return []
        if not all(
            [ac.status == AppliedControl.Status.ACTIVE for ac in extra_controls]
        ):
            return []
        if not dry_run:
            with transaction.atomic():
                self.current_impact = self.residual_impact
                self.current_proba = self.residual_proba
                self.existing_applied_controls.add(*extra_controls)
                self.applied_controls.clear()
                if reset_residual:
                    self.residual_impact = -1
                    self.residual_proba = -1
                self.save()
        return extra_controls

    def __str__(self):
        return f"{self.folder}/{self.risk_assessment}/{self.name}"

    def delete(self, *args, **kwargs):
        risk_assessment_id = self.risk_assessment.id
        result = super(RiskScenario, self).delete(*args, **kwargs)
        # Update parent risk assessment's updated_at timestamp (bypass save to avoid recursion)
        RiskAssessment.objects.filter(id=risk_assessment_id).update(
            updated_at=timezone.now()
        )
        return result

    folder_from = "risk_assessment"

    def save(self, *args, **kwargs):
        self.folder = self.risk_assessment.folder

        if self.inherent_proba >= 0 and self.inherent_impact >= 0:
            self.inherent_level = risk_scoring(
                self.inherent_proba,
                self.inherent_impact,
                self.risk_assessment.risk_matrix,
            )
        else:
            self.inherent_level = -1
        if self.current_proba >= 0 and self.current_impact >= 0:
            self.current_level = risk_scoring(
                self.current_proba,
                self.current_impact,
                self.risk_assessment.risk_matrix,
            )
        else:
            self.current_level = -1
        if self.residual_proba >= 0 and self.residual_impact >= 0:
            self.residual_level = risk_scoring(
                self.residual_proba,
                self.residual_impact,
                self.risk_assessment.risk_matrix,
            )
        else:
            self.residual_level = -1
        super(RiskScenario, self).save(*args, **kwargs)
        # Update parent risk assessment's updated_at timestamp (bypass save to avoid recursion)
        RiskAssessment.objects.filter(id=self.risk_assessment.id).update(
            updated_at=timezone.now()
        )
        self.risk_assessment.upsert_daily_metrics()


class Campaign(NameDescriptionMixin, ETADueDateMixin, FolderMixin):
    # name description and due date are inherited
    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        IN_PROGRESS = "in_progress", _("In progress")
        IN_REVIEW = "in_review", _("In review")
        DONE = "done", _("Done")
        DEPRECATED = "deprecated", _("Deprecated")

    class Kind(models.TextChoices):
        INTERNAL = "internal", _("Internal")
        THIRD_PARTY = "third_party", _("Third-party")

    kind = models.CharField(
        max_length=20,
        choices=Kind.choices,
        default=Kind.INTERNAL,
        verbose_name=_("Kind"),
    )
    frameworks = models.ManyToManyField(Framework, related_name="campaigns")
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name=_("Status"),
        blank=True,
        null=True,
    )
    selected_implementation_groups = models.JSONField(
        blank=True, null=True, verbose_name=_("Selected implementation groups")
    )
    start_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Start date"),
    )
    perimeters = models.ManyToManyField(Perimeter, related_name="campaigns", blank=True)
    entities = models.ManyToManyField(
        "tprm.Entity",
        related_name="campaigns",
        blank=True,
        verbose_name=_("Third parties"),
    )

    class Meta:
        verbose_name = "Campaign"
        verbose_name_plural = "Campaigns"

    def metrics(self):
        if not ComplianceAssessment.objects.filter(campaign=self).exists():
            return {"avg_progress": 0, "days_remaining": "--"}
        avg_progress = statistics.mean(
            [ca.progress for ca in ComplianceAssessment.objects.filter(campaign=self)]
        )
        days_remaining = "--"
        if self.due_date:
            today = date.today()
            days_remaining = (self.due_date - today).days
        data = {"avg_progress": avg_progress, "days_remaining": days_remaining}
        return data


# Range is frozen per id: rewording lives in the frontend catalog, a new range needs a new id.
SCORE_SCALE_PRESETS = {
    "0-100": (0, 100),
    "0-5": (0, 5),
    "1-5": (1, 5),
    "1-4": (1, 4),
    "0-3": (0, 3),
}
MAX_LABELLED_LEVELS = 11


def normalize_score_scale(preset, min_score, max_score, levels, default_range=None):
    """Validate a score scale and return (preset, min_score, max_score).

    A preset forces its range; min/max of None means "use the default".
    """
    if preset:
        if preset not in SCORE_SCALE_PRESETS:
            raise ValidationError(
                {"score_scale_preset": "scoreScaleErrorUnknownPreset"}
            )
        for field, given, value in zip(
            ("min_score", "max_score"),
            (min_score, max_score),
            SCORE_SCALE_PRESETS[preset],
        ):
            if given is not None and given != value:
                raise ValidationError({field: "scoreScaleErrorPresetRange"})
        min_score, max_score = SCORE_SCALE_PRESETS[preset]
    if (min_score is None) != (max_score is None):
        raise ValidationError({"max_score": "scoreScaleErrorMinMaxTogether"})
    if min_score is not None:
        if not all(
            isinstance(v, int) and not isinstance(v, bool)
            for v in (min_score, max_score)
        ):
            raise ValidationError({"max_score": "scoreScaleErrorIntegers"})
        if min_score >= max_score:
            raise ValidationError({"max_score": "scoreScaleRangeError"})
    score_range = (min_score, max_score) if min_score is not None else default_range
    if isinstance(levels, dict):
        levels = levels.get("scale")
    if levels is not None and not isinstance(levels, list):
        raise ValidationError({"scores_definition": "scoreScaleErrorInvalid"})
    if levels and score_range:
        for level in levels:
            score = level.get("score") if isinstance(level, dict) else None
            if (
                not isinstance(score, int)
                or isinstance(score, bool)
                or not score_range[0] <= score <= score_range[1]
            ):
                raise ValidationError(
                    {"scores_definition": "scoreScaleErrorLevelOutOfRange"}
                )
    return preset or None, min_score, max_score


def rescale_score(value, old_range, new_range, integer=True):
    """Map a score proportionally from one range to another, clamped to the new one.

    Exact arithmetic, halves rounded up: round() is half-to-even, which would
    send 10/30/50/70/90 on 0-100 to 0/2/2/4/4 on 0-5 instead of 1/2/3/4/5.
    """
    (old_min, old_max), (new_min, new_max) = old_range, new_range
    if old_max == old_min:
        result = min(max(Fraction(value), Fraction(new_min)), Fraction(new_max))
    else:
        ratio = (Fraction(value) - old_min) / (old_max - old_min)
        ratio = min(max(ratio, Fraction(0)), Fraction(1))
        result = new_min + ratio * (new_max - new_min)
    if integer:
        return math.floor(result + Fraction(1, 2))
    exact = Decimal(result.numerator) / Decimal(result.denominator)
    return float(exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class ComplianceAssessment(AutoRefIdMixin, Assessment, FilteringLabelMixin):
    class CalculationMethod(models.TextChoices):
        AVG = "average", "Average"
        SUM = "sum", "Sum"
        AVG_OF_AVG = "average_of_averages", "Average of averages"

    framework = models.ForeignKey(
        Framework, on_delete=models.CASCADE, verbose_name=_("Framework")
    )
    selected_implementation_groups = models.JSONField(
        blank=True, null=True, verbose_name=_("Selected implementation groups")
    )
    auto_ref_id_prefix = "AUD"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )
    # score system is suggested by the framework, but can be changed at the start of the assessment
    min_score = models.IntegerField(null=True, verbose_name=_("Minimum score"))
    max_score = models.IntegerField(null=True, verbose_name=_("Maximum score"))
    scores_definition = models.JSONField(
        blank=True, null=True, verbose_name=_("Score definition")
    )
    # One of SCORE_SCALE_PRESETS (validated in normalize_score_scale), or null.
    score_scale_preset = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        verbose_name=_("Score scale preset"),
    )
    computed_outcome = models.JSONField(null=True, blank=True)
    computed_values = models.JSONField(
        blank=True, null=True, verbose_name=_("Computed values")
    )
    # ref_ids of outcome rules whose last evaluation failed.
    outcome_errors = models.JSONField(
        blank=True, null=True, verbose_name=_("Outcome errors")
    )

    assets = models.ManyToManyField(
        Asset,
        verbose_name=_("Related assets"),
        blank=True,
        help_text=_("Assets related to the compliance assessment"),
        related_name="compliance_assessments",
    )

    campaign = models.ForeignKey(
        Campaign,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="compliance_assessments",
    )

    evidences = models.ManyToManyField(
        Evidence,
        verbose_name=_("Evidences"),
        blank=True,
        help_text=_("Evidences related to the compliance assessment"),
        related_name="compliance_assessments",
    )

    field_visibility = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Field visibility"),
        help_text=_(
            "Per-field visibility map: "
            "{field_name: {role: 'edit' | 'read' | 'hidden'}}. "
            "Missing keys cascade through core.utils.DEFAULT_VISIBILITY "
            "(e.g. score/documentation_score default to hidden, "
            "status/extended_result to auditor-only) and finally to 'edit' "
            "for every role for unknown fields."
        ),
    )

    score_calculation_method = models.CharField(
        max_length=100,
        choices=CalculationMethod.choices,
        default=CalculationMethod.AVG,
        verbose_name=_("Score Calculation Method"),
    )
    target_score = models.FloatField(
        null=True,
        blank=True,
        verbose_name=_("Target score"),
    )
    anchor_na_to_target = models.BooleanField(
        default=False,
        verbose_name=_("Anchor N/A to target score"),
    )
    auto_sync = models.BooleanField(
        default=False,
        verbose_name=_("Automatic sync to actions"),
    )

    fields_to_check = ["name", "version"]

    class Meta:
        verbose_name = _("Compliance assessment")
        verbose_name_plural = _("Compliance assessments")
        permissions = [
            (
                "view_compliance_assessment_full",
                "Can view the full auditor view of a compliance assessment (all rows and fields)",
            ),
        ]

    # --- Visibility-derived booleans ---
    # These mirror legacy boolean fields. Storage is `field_visibility` keyed by
    # per-role pairs ({role: 'edit'|'read'|'hidden'}); the legacy booleans read
    # the auditor axis (the field exists at all if auditor isn't 'hidden').

    def _auditor_visible(self, field):
        from core.utils import resolve_field_visibility

        pair = resolve_field_visibility(self, field)
        return pair.get("auditor", "edit") != "hidden"

    @staticmethod
    def progress_mode_from_visibility(
        field_visibility, framework_field_visibility=None
    ) -> tuple[bool, bool]:
        """Resolve the progress mode from a raw `field_visibility` dict.

        Returns (status_driven, result_visible). Single resolver shared by the
        model counts, the list-path bucketing and the auditee dashboard, so
        the mode can never diverge between surfaces. `result_visible` is
        always False in status mode (irrelevant there).

        Legacy audits can carry an EMPTY stored map; the UI then resolves
        against the framework template (see the read serializer's
        `get_field_visibility`), so the mode must use the same fallback or
        the visible fields and the progress mode would diverge.
        """
        from core.utils import resolve_visibility_from_overrides

        overrides = field_visibility or framework_field_visibility
        status_pair = resolve_visibility_from_overrides(overrides, "status")
        if status_pair.get("auditor", "edit") != "hidden":
            return True, False
        result_pair = resolve_visibility_from_overrides(overrides, "result")
        return False, result_pair.get("auditor", "edit") != "hidden"

    def _set_field_hidden(self, field, hidden):
        # When un-hiding via the legacy boolean setters (scoring_enabled,
        # show_documentation_score, extended_result_enabled, progress_status_enabled),
        # restore AUDITOR_ONLY rather than EVERYONE_EDIT — the historical "True"
        # value of those booleans only meant "auditor sees it", and the migration
        # backfills existing CAs to AUDITOR_ONLY for the same reason. Writing
        # EVERYONE_EDIT here would silently widen access to respondents.
        from core.utils import AUDITOR_ONLY, HIDDEN

        fv = dict(self.field_visibility or {})
        fv[field] = dict(HIDDEN) if hidden else dict(AUDITOR_ONLY)
        self.field_visibility = fv

    @property
    def scoring_enabled(self):
        return self._auditor_visible("score")

    @scoring_enabled.setter
    def scoring_enabled(self, value):
        self._set_field_hidden("score", not value)
        self._set_field_hidden("is_scored", not value)

    @property
    def show_documentation_score(self):
        return self._auditor_visible("documentation_score")

    @show_documentation_score.setter
    def show_documentation_score(self, value):
        self._set_field_hidden("documentation_score", not value)

    @property
    def extended_result_enabled(self):
        return self._auditor_visible("extended_result")

    @extended_result_enabled.setter
    def extended_result_enabled(self, value):
        self._set_field_hidden("extended_result", not value)

    @property
    def progress_status_enabled(self):
        return self._auditor_visible("status")

    @progress_status_enabled.setter
    def progress_status_enabled(self, value):
        self._set_field_hidden("status", not value)

    def upsert_daily_metrics(self):
        per_status = {item[1]: item[0] for item in self.get_requirements_status_count()}
        per_result = {item[1]: item[0] for item in self.get_requirements_result_count()}
        total = RequirementAssessment.objects.filter(compliance_assessment=self).count()
        score = self.get_global_score()
        progress = self.progress

        data = {
            "reqs": {
                "total": total,
                "per_status": per_status,
                "per_result": per_result,
                "progress_perc": progress,
                "score": score["maturity_score"],
            },
        }

        HistoricalMetric.update_daily_metric(
            model=self.__class__.__name__, object_id=self.id, data=data
        )

        # Pass pre-computed metrics to BuiltinMetricSample to avoid double computation
        from metrology.models import BuiltinMetricSample

        BuiltinMetricSample.update_or_create_snapshot(
            self,
            precomputed_metrics={
                "progress": progress,
                "score": score["maturity_score"],
                "total_requirements": total,
                "status_breakdown": per_status,
                "result_breakdown": per_result,
            },
        )

    def get_scale_levels(self) -> list | None:
        """Bare list of level labels; a preset is expanded to every score in its
        range, tagged with the preset id so clients can resolve the wording."""
        sd = self.scores_definition
        scale = sd.get("scale") if isinstance(sd, dict) else sd
        preset = self.score_scale_preset
        if not preset or self.max_score - self.min_score + 1 > MAX_LABELLED_LEVELS:
            return scale
        own = {
            level["score"]: level
            for level in scale or []
            if isinstance(level, dict) and "score" in level
        }
        return [
            {**own.get(score, {}), "score": score, "preset": preset}
            for score in range(self.min_score, self.max_score + 1)
        ]

    def _rescalable_requirements(self):
        # Requirements with their own scale keep it.
        return self.requirement_assessments.filter(
            requirement__min_score__isnull=True, requirement__max_score__isnull=True
        )

    def rescale_impact(self) -> dict:
        own_range = self._rescalable_requirements()
        scores = own_range.filter(score__isnull=False)
        return {
            # Same rule as the scoring engine for what counts as scored.
            "scored": scores.filter(is_scored=True).count(),
            "scores": scores.filter(is_scored=False).count(),
            "documentation_scores": own_range.filter(
                documentation_score__isnull=False
            ).count(),
        }

    def rescale_requirement_scores(self, old_range, new_range) -> None:
        """Carry stored scores over to a new range."""
        own_range = self._rescalable_requirements()
        for field in ("score", "documentation_score"):
            rows = list(own_range.filter(**{f"{field}__isnull": False}))
            for ra in rows:
                setattr(
                    ra, field, rescale_score(getattr(ra, field), old_range, new_range)
                )
            RequirementAssessment.objects.bulk_update(rows, [field])

        # bulk_update skips RequirementAssessment.save(), which normally
        # re-evaluates outcomes when a score changes.
        defer_outcome_evaluation(self.pk)

    # What outcome rules read besides the requirements: scope and scoring.
    _CEL_RELEVANT_FIELDS = frozenset(
        {
            "selected_implementation_groups",
            "field_visibility",
            "score_calculation_method",
            "anchor_na_to_target",
            "target_score",
            "min_score",
            "max_score",
        }
    )

    def _cel_snapshot(self, fields) -> dict:
        # References, not copies: field_visibility's setters assign a new dict.
        return {f: getattr(self, f) for f in self._CEL_RELEVANT_FIELDS if f in fields}

    @classmethod
    def from_db(cls, db, field_names, values, *, fetch_mode=None):
        instance = super().from_db(db, field_names, values, fetch_mode=fetch_mode)
        instance._loaded_cel_values = instance._cel_snapshot(field_names)
        return instance

    def save(self, *args, **kwargs) -> None:
        # No scale chosen: the framework's (the organisation scale is only
        # ever proposed by the form, so API/import behaviour never changes).
        if self.min_score is None:
            self.min_score = self.framework.min_score
            self.max_score = self.framework.max_score
            self.scores_definition = self.framework.scores_definition
            self.score_scale_preset = None
        creating = self._state.adding
        if creating and self.selected_implementation_groups:
            # A target level brings the levels below it, whatever creates the
            # audit (campaigns, third parties, automation, imports).
            self.selected_implementation_groups = expand_scope(
                self.framework.outcomes_definition, self.selected_implementation_groups
            )
        loaded = getattr(self, "_loaded_cel_values", {})
        update_fields = kwargs.get("update_fields")
        saved = self._CEL_RELEVANT_FIELDS & set(
            update_fields if update_fields is not None else self._CEL_RELEVANT_FIELDS
        )
        cel_changed = not creating and any(
            f not in loaded or getattr(self, f) != loaded[f] for f in saved
        )
        super().save(*args, **kwargs)
        self.upsert_daily_metrics()
        self._loaded_cel_values = {**loaded, **self._cel_snapshot(saved)}
        if cel_changed or (creating and self.framework.outcomes_definition):
            defer_outcome_evaluation(self.pk)

    def create_requirement_assessments(
        self, baseline: Self | None = None, reset_status: bool = False, user=None
    ) -> list["RequirementAssessment"]:
        """When `user` is given, the baseline's evidences and controls they cannot
        view are left out."""
        from .operations import Answer

        # Fetch all requirements in a single query
        requirements = RequirementNode.objects.filter(
            framework=self.framework
        ).select_related("folder")

        # If there's a baseline, prefetch all related baseline assessments and answers in one query
        baseline_assessments = {}
        baseline_answers = {}
        if baseline and baseline.framework == self.framework:
            baseline_assessments = {
                ra.requirement_id: ra
                for ra in RequirementAssessment.objects.filter(
                    compliance_assessment=baseline, requirement__in=requirements
                ).prefetch_related("evidences", "applied_controls")
            }

            if baseline_assessments:
                answers_qs = Answer.objects.filter(
                    requirement_assessment__in=baseline_assessments.values()
                ).prefetch_related("selected_choices")
                for ans in answers_qs:
                    baseline_answers[
                        (ans.requirement_assessment.requirement_id, ans.question_id)
                    ] = ans

        # Create all RequirementAssessment objects in bulk.
        requirement_assessments = [
            RequirementAssessment(
                compliance_assessment=self,
                requirement=requirement,
                folder_id=self.folder.id,
            )
            for requirement in requirements
        ]

        # Bulk create all assessments
        created_assessments = RequirementAssessment.objects.bulk_create(
            requirement_assessments
        )

        # Bulk create empty Answer rows for each question
        answers_to_create = []
        # Build a mapping from requirement_id to created assessment
        ra_by_req = {ra.requirement_id: ra for ra in created_assessments}
        # Prefetch all questions for requirements in this framework
        questions = Question.objects.filter(
            requirement_node__framework=self.framework
        ).select_related("requirement_node")
        for question in questions:
            ra = ra_by_req.get(question.requirement_node_id)
            if ra:
                baseline_ans = baseline_answers.get((ra.requirement_id, question.id))
                answers_to_create.append(
                    Answer(
                        requirement_assessment=ra,
                        question=question,
                        folder_id=self.folder.id,
                        value=baseline_ans.value if baseline_ans else None,
                    )
                )
        if answers_to_create:
            created_answers = Answer.objects.bulk_create(
                answers_to_create, batch_size=1000
            )

            # Replicate selected_choices M2M from baseline
            if baseline_answers:
                through_objects = []
                for ans in created_answers:
                    baseline_ans = baseline_answers.get(
                        (ans.requirement_assessment.requirement_id, ans.question_id)
                    )
                    if baseline_ans:
                        for choice in baseline_ans.selected_choices.all():
                            through_objects.append(
                                Answer.selected_choices.through(
                                    answer_id=ans.id, questionchoice_id=choice.id
                                )
                            )
                if through_objects:
                    Answer.selected_choices.through.objects.bulk_create(
                        through_objects, batch_size=1000
                    )

        # If there's a baseline, update the created assessments with baseline data
        if baseline_assessments:
            updates = []
            m2m_operations = []
            baseline_range = (baseline.min_score, baseline.max_score)
            own_range = (self.min_score, self.max_score)
            convert = baseline_range != own_range and None not in (
                *baseline_range,
                *own_range,
            )

            def carried(value, requirement):
                # A requirement with its own scale has it in both audits.
                if (
                    value is None
                    or not convert
                    or requirement.min_score is not None
                    or requirement.max_score is not None
                ):
                    return value
                return rescale_score(value, baseline_range, own_range)

            for assessment in created_assessments:
                baseline_assessment = baseline_assessments.get(
                    assessment.requirement_id
                )
                if baseline_assessment:
                    # Update scalar fields
                    assessment.result = baseline_assessment.result
                    if not reset_status:
                        assessment.status = baseline_assessment.status
                    assessment.score = carried(
                        baseline_assessment.score, assessment.requirement
                    )
                    assessment.documentation_score = carried(
                        baseline_assessment.documentation_score, assessment.requirement
                    )
                    assessment.is_scored = baseline_assessment.is_scored
                    assessment.is_score_overridden = (
                        baseline_assessment.is_score_overridden
                    )
                    assessment.observation = baseline_assessment.observation
                    # What the respondent answered, which the result was drawn from.
                    assessment.respondent_alignment = (
                        baseline_assessment.respondent_alignment
                    )
                    updates.append(assessment)

                    # Store M2M operations for later
                    m2m_operations.append(
                        (
                            assessment,
                            baseline_assessment.evidences.all(),
                            baseline_assessment.applied_controls.all(),
                        )
                    )

            # Bulk update scalar fields
            if updates:
                RequirementAssessment.objects.bulk_update(
                    updates,
                    [
                        "result",
                        "status",
                        "score",
                        "documentation_score",
                        "is_scored",
                        "is_score_overridden",
                        "observation",
                        "respondent_alignment",
                    ],
                    batch_size=1000,
                )

            # Handle M2M relationships
            if user:
                from iam.models import RoleAssignment

                viewable_evidences, viewable_controls = (
                    set(RoleAssignment.get_viewable_object_ids(user, model))
                    for model in (Evidence, AppliedControl)
                )
                m2m_operations = [
                    (
                        assessment,
                        [e for e in evidences if e.id in viewable_evidences],
                        [c for c in controls if c.id in viewable_controls],
                    )
                    for assessment, evidences, controls in m2m_operations
                ]
            for assessment, evidences, controls in m2m_operations:
                assessment.evidences.set(evidences)
                assessment.applied_controls.set(controls)

        return created_assessments

    def sync_to_applied_controls(self, dry_run=True):
        """
        the logic is to get the requirement assessments that have applied controls attached
        then for each:
        if one applied control attached:
            if the AC status is active, toggle requirement assessment to compliant
            if the AC status is in any other status, toggle the requirement assessment to non_compliant
        if two or more applied controls are attached:
            if all AC are active, toggle to compliant
            if at least one AC is active, toggle to partially compliant
            else toggle to non_compliant
        """

        def infer_result(applied_controls):
            if not applied_controls:
                return RequirementAssessment.Result.NOT_ASSESSED
            statuses = [ac.status for ac in applied_controls]
            if all(status == AppliedControl.Status.ACTIVE for status in statuses):
                return RequirementAssessment.Result.COMPLIANT
            elif AppliedControl.Status.ACTIVE in statuses:
                return RequirementAssessment.Result.PARTIALLY_COMPLIANT
            else:
                return RequirementAssessment.Result.NON_COMPLIANT

        changes: dict[str, dict[str, RequirementAssessment.Result]] = {}
        requirement_assessments_with_ac = (
            RequirementAssessment.objects.filter(
                compliance_assessment=self, applied_controls__isnull=False
            )
            .select_related("requirement")
            .prefetch_related("applied_controls")
            .distinct()
        )

        nonconformity_values: Final[tuple[RequirementAssessment.ExtendedResult]] = [
            RequirementAssessment.ExtendedResult.MAJOR_NONCONFORMITY,
            RequirementAssessment.ExtendedResult.MINOR_NONCONFORMITY,
        ]
        applicable_results_for_nonconformity: Final[
            tuple[RequirementAssessment.Result]
        ] = [
            RequirementAssessment.Result.NON_COMPLIANT,
            RequirementAssessment.Result.PARTIALLY_COMPLIANT,
        ]

        to_update: set[RequirementAssessment] = set()

        for ra in requirement_assessments_with_ac:
            applied_controls = list(ra.applied_controls.all())
            new_result = infer_result(applied_controls)
            if ra.result != new_result:
                ra_changes = {
                    "str": str(ra.requirement.safe_display_str),
                    "changes": [{"current": ra.result, "new": new_result}],
                }
                if not dry_run:
                    ra.result = new_result
                    to_update.add(ra)

                if self.extended_result_enabled:
                    if (
                        ra.extended_result in nonconformity_values
                        and new_result not in applicable_results_for_nonconformity
                    ):
                        ra_changes["changes"].append(
                            {"current": ra.extended_result, "new": "undefined"}
                        )
                        if not dry_run:
                            ra.extended_result = None
                            to_update.add(ra)

                changes[str(ra.id)] = ra_changes

        if dry_run or not to_update:
            return changes

        with transaction.atomic():
            RequirementAssessment.objects.bulk_update(
                to_update, ["result", "extended_result"]
            )
            ComplianceAssessment.objects.filter(pk=self.pk).update(
                updated_at=timezone.now()
            )
            # Ensure metrics are refreshed once after the bulk update.
            self.refresh_from_db(fields=["updated_at"])
            self.upsert_daily_metrics()
            # bulk_update skips RequirementAssessment.save(), which normally
            # re-evaluates outcomes when a result changes.
            defer_outcome_evaluation(self.pk)

        return changes

    def na_anchor_score(self, ra_min, ra_max):
        """Score an N/A requirement counts for when anchor_na_to_target is on.

        The CA-wide target is projected onto the requirement's own scale, so
        mixed scales stay coherent; without a target it counts as its max.
        """
        ca_min, ca_max = self.min_score, self.max_score
        if (
            self.target_score is not None
            and ca_min is not None
            and ca_max is not None
            and ca_max > ca_min
            and ra_max > ra_min
        ):
            ca_target_clamped = max(ca_min, min(self.target_score, ca_max))
            ca_ratio = (ca_target_clamped - ca_min) / (ca_max - ca_min)
            return ra_min + ca_ratio * (ra_max - ra_min)
        return ra_max

    def _compute_raw_score_for_field(
        self, requirement_assessments, ig, score_field, anchor_na_to_target=False
    ):
        """
        Compute a single score value using the current score_calculation_method
        (AVG, SUM, or AVG_OF_AVG).

        AVG and AVG_OF_AVG normalize each RA against its resolved scale (Node
        override or CA) before aggregation, then denormalize to the CA scale —
        this keeps mixed-scale CAs coherent. For uniform-scale CAs the result
        is identical to the legacy raw-score formula.

        SUM is intentionally kept simple: a raw weighted sum of scores on
        whatever scale the RA carries. Only `requirement.weight` modulates the
        contribution; no scale normalization.

        When anchor_na_to_target is True, N/A RAs contribute their resolved
        target (or resolved max if no target is set). With every method, a
        missing documentation score counts as the RA's resolved minimum.

        Returns the unrounded score, or -1 if no scored requirements exist.
        """
        ca_min = self.min_score
        ca_max = self.max_score
        if ca_min is None or ca_max is None or ca_max <= ca_min:
            return -1
        ca_range = ca_max - ca_min

        # SUM: raw weighted sum, no normalization. Kept distinct from the
        # ratio path because summing arbitrary scales has no coherent
        # denormalized value.
        if self.score_calculation_method == self.CalculationMethod.SUM:
            total = 0
            total_weight = 0
            for ras in requirement_assessments:
                if ig and not (ig & set(ras.requirement.implementation_groups or [])):
                    continue
                weight = ras.requirement.weight or 1
                is_na = ras.result == RequirementAssessment.Result.NOT_APPLICABLE
                if is_na and anchor_na_to_target:
                    resolved = ras.get_resolved_scoring()
                    ra_min = resolved["min_score"]
                    ra_max = resolved["max_score"]
                    if ra_min is None or ra_max is None:
                        score = ra_max or 0
                    else:
                        score = self.na_anchor_score(ra_min, ra_max)
                else:
                    raw = getattr(ras, score_field)
                    if raw is None:
                        if score_field == "score":
                            continue
                        # A missing documentation score is the bottom of the
                        # scale, as for the averages.
                        raw = ras.get_resolved_scoring()["min_score"] or 0
                    score = raw
                total += score * weight
                total_weight += weight
            if total_weight == 0:
                return -1
            return total

        def _ra_ratio_weight(ras):
            if ig and not (ig & set(ras.requirement.implementation_groups or [])):
                return None

            resolved = ras.get_resolved_scoring()
            ra_min = resolved["min_score"]
            ra_max = resolved["max_score"]
            if ra_min is None or ra_max is None or ra_max <= ra_min:
                return None
            ra_range = ra_max - ra_min

            is_na = ras.result == RequirementAssessment.Result.NOT_APPLICABLE
            if is_na and anchor_na_to_target:
                raw = self.na_anchor_score(ra_min, ra_max)
            else:
                raw = getattr(ras, score_field)
                if raw is None:
                    if score_field == "score":
                        return None
                    # A missing documentation score is the bottom of the scale
                    # (0 on 0-based scales), never below it.
                    raw = ra_min

            ratio = (raw - ra_min) / ra_range
            return ratio, (ras.requirement.weight or 1)

        if self.score_calculation_method == self.CalculationMethod.AVG_OF_AVG:
            leaf_ratios = {}
            for ras in requirement_assessments:
                r = _ra_ratio_weight(ras)
                if r is None:
                    continue
                ratio, weight = r
                leaf_ratios[ras.requirement.urn] = {"ratio": ratio, "weight": weight}

            if not leaf_ratios:
                return -1

            children_map, node_weights, roots = self.framework_node_tree

            computed_ratios = {}
            visiting = set()

            def compute(urn):
                if urn in computed_ratios:
                    return computed_ratios[urn]
                if urn in visiting:
                    return None
                visiting.add(urn)

                # An assessable node with its own scored RA is authoritative
                # at this point in the tree: descendants are not traversed
                # even when they exist. If a framework needs both the parent
                # score and a children rollup, that's a separate feature.
                if urn in leaf_ratios:
                    computed_ratios[urn] = leaf_ratios[urn]["ratio"]
                    return computed_ratios[urn]

                children = children_map.get(urn, [])
                if not children:
                    return None

                child_results = []
                for child_urn in children:
                    child_ratio = compute(child_urn)
                    if child_ratio is not None:
                        child_results.append(
                            (child_ratio, node_weights.get(child_urn, 1))
                        )

                if not child_results:
                    return None

                total_weighted = sum(r * w for r, w in child_results)
                total_weight = sum(w for _, w in child_results)
                computed_ratios[urn] = total_weighted / total_weight
                return computed_ratios[urn]

            for root in roots:
                compute(root)

            # Pick the grouping level: a root with scored leaves is itself the
            # category; a purely structural root descends one level so its
            # categories carry equal weight in the final flat average.
            category_ratios = []
            for root in roots:
                children = children_map.get(root, [])
                has_leaf_children = any(c in leaf_ratios for c in children)
                if has_leaf_children or not children:
                    if root in computed_ratios:
                        category_ratios.append(computed_ratios[root])
                else:
                    for child_urn in children:
                        if child_urn in computed_ratios:
                            category_ratios.append(computed_ratios[child_urn])

            if not category_ratios:
                return -1

            global_ratio = sum(category_ratios) / len(category_ratios)
            return ca_min + global_ratio * ca_range

        total_ratio_weighted = 0
        total_weight = 0
        for ras in requirement_assessments:
            r = _ra_ratio_weight(ras)
            if r is None:
                continue
            ratio, weight = r
            total_ratio_weighted += ratio * weight
            total_weight += weight

        if total_weight == 0:
            return -1

        # AVG: average of weighted ratios, denormalized onto the CA scale.
        avg_ratio = total_ratio_weighted / total_weight
        return ca_min + avg_ratio * ca_range

    @staticmethod
    def _node_tree(all_nodes):
        children_map = defaultdict(list)
        node_weights = {}
        roots = []
        parent_links = {}
        for urn, parent_urn, weight in all_nodes:
            node_weights[urn] = weight or 1
            parent_links[urn] = parent_urn
        for urn, parent_urn in parent_links.items():
            if parent_urn and parent_urn in parent_links:
                children_map[parent_urn].append(urn)
            else:
                # Orphan or root: keep reachable as a tree root.
                roots.append(urn)
        return children_map, node_weights, roots

    @cached_property
    def framework_node_tree(self):
        """(children, weights, roots) of the framework's nodes by URN, built
        once per instance: the radar scores each section separately."""
        return self._node_tree(
            RequirementNode.objects.filter(framework=self.framework).values_list(
                "urn", "parent_urn", "weight"
            )
        )

    @classmethod
    def framework_node_trees(cls, framework_ids) -> dict:
        """`framework_node_tree` for several frameworks in one query, keyed by
        framework id, so a page of audits primes it instead of querying per row."""
        rows_by_framework = defaultdict(list)
        for framework_id, urn, parent_urn, weight in RequirementNode.objects.filter(
            framework_id__in=framework_ids
        ).values_list("framework_id", "urn", "parent_urn", "weight"):
            rows_by_framework[framework_id].append((urn, parent_urn, weight))
        return {
            framework_id: cls._node_tree(rows)
            for framework_id, rows in rows_by_framework.items()
        }

    def _scored_requirement_assessments(
        self, prefetched_requirements: Optional[list[RequirementAssessment]] = None
    ) -> list[RequirementAssessment]:
        if prefetched_requirements is not None:
            # Caller supplied an in-memory list (e.g. the /recap action) — filter in Python.
            if self.anchor_na_to_target:
                return [
                    requirement
                    for requirement in prefetched_requirements
                    if requirement.result == RequirementAssessment.Result.NOT_APPLICABLE
                    or (requirement.is_scored and requirement.score is not None)
                ]
            else:
                return [
                    requirement
                    for requirement in prefetched_requirements
                    if requirement.is_scored
                    and requirement.score is not None
                    and requirement.result
                    != RequirementAssessment.Result.NOT_APPLICABLE
                ]
        else:
            qs = (
                RequirementAssessment.objects.filter(compliance_assessment=self)
                .select_related("requirement", "compliance_assessment")
                .exclude(requirement__assessable=False)
            )
            if self.anchor_na_to_target:
                # Keep N/A items (they'll be anchored to target), but still
                # exclude non-N/A items that aren't actually scored.
                qs = qs.filter(
                    Q(result=RequirementAssessment.Result.NOT_APPLICABLE)
                    | (Q(is_scored=True) & Q(score__isnull=False))
                )
            else:
                qs = qs.filter(is_scored=True, score__isnull=False).exclude(
                    result=RequirementAssessment.Result.NOT_APPLICABLE
                )
            return list(qs)

    def get_global_score(
        self, prefetched_requirements: Optional[list[RequirementAssessment]] = None
    ) -> dict:
        """
        Calculate scores as three independent layers:
        - implementation_score: computed from the 'score' field
        - documentation_score: computed from the 'documentation_score' field
          (only when show_documentation_score is enabled)
        - maturity_score: average of the enabled layers

        Each layer uses the same score_calculation_method (AVG, SUM, AVG_OF_AVG)
        and is computed independently over the SAME row set: an RA must have an
        actual implementation score to participate. `is_scored=True` with
        `score is None` is a data inconsistency (the answer-driven path never
        produces it) and is treated as fully unscored, so it is dropped from
        both layers, not just the implementation one. A standalone
        documentation_score on such a row is therefore not aggregated.

        When anchor_na_to_target is True, N/A requirements are included with
        their scores replaced by the effective target (target_score or max_score).
        Returns a dict with all three values.

        **WARNING:** If provided `prefetched_requirements` **MUST** be a list of `RequirementAssessment` `req` WHERE `req.compliance_assessment == self` AND `req.requirement.assessable is True`.
        """
        requirement_assessments_scored = self._scored_requirement_assessments(
            prefetched_requirements
        )

        ig = (
            set(self.selected_implementation_groups)
            if self.selected_implementation_groups
            else None
        )

        impl_score = self._compute_raw_score_for_field(
            requirement_assessments_scored, ig, "score", self.anchor_na_to_target
        )

        doc_score = None
        if self.show_documentation_score:
            doc_score = self._compute_raw_score_for_field(
                requirement_assessments_scored,
                ig,
                "documentation_score",
                self.anchor_na_to_target,
            )

        # Maturity is the average of the enabled layers (ignore -1 / None).
        enabled = [s for s in [impl_score, doc_score] if s is not None and s != -1]
        if enabled:
            maturity_score = clean_score(sum(enabled) / len(enabled))
        else:
            maturity_score = impl_score  # -1 if nothing scored

        def _clean(score):
            return score if score is None or score == -1 else clean_score(score)

        return {
            "implementation_score": _clean(impl_score),
            "documentation_score": _clean(doc_score),
            "maturity_score": maturity_score,
        }

    def get_scores_for(self, requirement_assessments) -> dict:
        """Scores of a subset of RAs (a section, an implementation group),
        filtered and aggregated like get_global_score so they stay consistent
        with the tree and the global score. Layers with nothing scored are None.
        """
        na = RequirementAssessment.Result.NOT_APPLICABLE
        scored = [
            ra
            for ra in requirement_assessments
            if (self.anchor_na_to_target and ra.result == na)
            or (ra.is_scored and ra.score is not None and ra.result != na)
        ]
        impl_score = doc_score = None
        if scored:
            impl_score = self._compute_raw_score_for_field(
                scored, None, "score", self.anchor_na_to_target
            )
            if self.show_documentation_score:
                doc_score = self._compute_raw_score_for_field(
                    scored, None, "documentation_score", self.anchor_na_to_target
                )
        impl_score = None if impl_score == -1 else impl_score
        doc_score = None if doc_score == -1 else doc_score
        enabled = [s for s in [impl_score, doc_score] if s is not None]
        return {
            "implementation_score": clean_score(impl_score)
            if impl_score is not None
            else None,
            "documentation_score": clean_score(doc_score)
            if doc_score is not None
            else None,
            "maturity_score": clean_score(sum(enabled) / len(enabled))
            if enabled
            else None,
            "scored_count": len(scored),
            "total_weight": sum(ra.requirement.weight or 1 for ra in scored),
        }

    def requirement_layer_scores(
        self, *, result, is_scored, score, documentation_score, min_score, max_score
    ) -> dict:
        """One requirement's implementation, documentation and maturity scores
        on its own scale, counted as get_scores_for counts it: N/A at the target
        when the audit anchors N/A, a missing documentation score at the bottom
        of the scale, maturity the average of the two (the implementation score
        when the audit has no documentation score). Layers that do not count
        are None. min_score / max_score are the requirement's own bounds; None
        falls back to the audit's."""
        low = self.min_score if min_score is None else min_score
        high = self.max_score if max_score is None else max_score
        if result == RequirementAssessment.Result.NOT_APPLICABLE:
            if not self.anchor_na_to_target or low is None or high is None:
                implementation = None
            else:
                implementation = documentation = self.na_anchor_score(low, high)
        elif is_scored and score is not None:
            implementation = score
            documentation = (
                documentation_score if documentation_score is not None else low or 0
            )
        else:
            implementation = None
        if implementation is None:
            return {
                "implementation_score": None,
                "documentation_score": None,
                "maturity_score": None,
            }
        if not self.show_documentation_score:
            return {
                "implementation_score": implementation,
                "documentation_score": None,
                "maturity_score": implementation,
            }
        return {
            "implementation_score": implementation,
            "documentation_score": documentation,
            "maturity_score": (implementation + documentation) / 2,
        }

    def get_total_max_score(
        self, prefetched_requirements: Optional[list[RequirementAssessment]] = None
    ):
        """
        Calculate the theoretical total maximum score based on the score_calculation_method.

        For AVG: Returns the framework's max_score (e.g., 100) since the average is bounded by it
        For AVG_OF_AVG: Returns max_score since the average of averages is also bounded by it
        For SUM: Returns Σ(resolved_max × weight) so per-requirement scale
        overrides contribute their own ceiling — a binary requirement adds 1,
        not the CA's max — keeping 100% achievable when every RA is at its max.

        **WARNING:** If provided `prefetched_requirements` **MUST** be a list of `RequirementAssessment` `req` WHERE `req.compliance_assessment == self` AND `req.requirement.assessable is True`.
        """
        if self.score_calculation_method == self.CalculationMethod.SUM:
            # Keep this set aligned with get_global_score's numerator: rows the
            # numerator skips (is_scored=False, or is_scored=True with a null
            # score) must not inflate the denominator. When anchor_na_to_target
            # is on, N/A items contribute on the numerator side (anchored to
            # target), so they stay in the max too, otherwise the displayed
            # ratio can exceed 100%.
            requirement_assessments_scored = self._scored_requirement_assessments(
                prefetched_requirements
            )
            ig = (
                set(self.selected_implementation_groups)
                if self.selected_implementation_groups
                else None
            )
            ca_max = self.max_score if self.max_score is not None else 100
            total_max = 0
            any_match = False
            for ras in requirement_assessments_scored:
                if not (ig) or (ig & set(ras.requirement.implementation_groups or [])):
                    weight = ras.requirement.weight if ras.requirement.weight else 1
                    ra_max = (
                        ras.requirement.max_score
                        if ras.requirement.max_score is not None
                        else ca_max
                    )
                    total_max += ra_max * weight
                    any_match = True

            # maturity_score is the average of impl_score and doc_score, so the
            # display ceiling is the per-layer max, not the doubled combined max.
            return total_max if any_match else self.max_score
        else:
            # For AVG and AVG_OF_AVG, the score is bounded by max_score
            return self.max_score

    @property
    def framework_exports(self) -> list[dict]:
        """Exports specific to the audit's framework (core.framework_exports),
        such as a publisher's official self-assessment template."""
        return [
            {
                "ref_id": export.ref_id,
                "title": export.title,
                "description": export.description,
                "format": export.format,
            }
            for export in available_framework_exports(self)
        ]

    @property
    def outcome_rules(self) -> list[dict]:
        """The framework's outcome rules that apply to the audit's scope."""
        from core.cel_service import applicable_rules

        return applicable_rules(self.framework, self.selected_implementation_groups)

    def get_selected_implementation_groups(self):
        framework = self.framework
        if (
            not framework.implementation_groups_definition
            or not self.selected_implementation_groups
        ):
            return []

        return [
            group.get("name")
            for group in framework.get_implementation_groups_definition_translated()
            if group.get("ref_id") in self.selected_implementation_groups
        ]

    def requirement_matches_selected_groups(
        self, requirement: RequirementNode | None
    ) -> bool:
        """
        Return True when the requirement is within the selected implementation groups.
        """
        if requirement is None:
            return True

        if not self.selected_implementation_groups:
            return True

        selected_groups = set(self.selected_implementation_groups)
        if not selected_groups:
            return True

        requirement_groups = set(requirement.implementation_groups or [])
        if not requirement_groups:
            return False

        return bool(selected_groups & requirement_groups)

    def get_requirement_assessments(
        self,
        include_non_assessable: bool,
        lightweight: bool = False,
        skip_ig_filter: bool = False,
        assignment: "RequirementAssignment | None" = None,
    ):
        """
        Returns sorted assessable requirement assessments based on the selected implementation groups.
        If include_non_assessable is True, it returns all requirements regardless of their assessable status.
        If lightweight is True, only prefetch answers/questions (for tree view), skip controls/evidences.
        If assignment is given, only its requirement assessments are returned.
        """
        base_queryset = RequirementAssessment.objects.filter(
            compliance_assessment=self
        ).select_related("requirement", "requirement__framework")
        if assignment is not None:
            base_queryset = base_queryset.filter(assignments=assignment)

        if not lightweight:
            base_queryset = base_queryset.select_related(
                "folder",
                "compliance_assessment",
                "compliance_assessment__framework",
                "compliance_assessment__perimeter",
                "compliance_assessment__perimeter__folder",
            ).prefetch_related(
                Prefetch("applied_controls"),
                Prefetch("security_exceptions"),
                Prefetch("evidences"),
                Prefetch("task_templates"),
                Prefetch("findings"),
                Prefetch("requirement__reference_controls"),
                Prefetch("requirement__threats"),
            )

        base_queryset = base_queryset.prefetch_related(
            "requirement__questions",
            "requirement__questions__choices",
            "answers",
            "answers__question",
            "answers__selected_choices",
        )

        if not include_non_assessable:
            base_queryset = base_queryset.filter(requirement__assessable=True)

        requirements = base_queryset.order_by("requirement__order_id")

        if skip_ig_filter or not self.selected_implementation_groups:
            return requirements

        selected_implementation_groups_set = set(self.selected_implementation_groups)

        requirement_assessments_list = [
            requirement
            for requirement in requirements
            if selected_implementation_groups_set
            & set(
                requirement.requirement.implementation_groups
                if requirement.requirement.implementation_groups
                else []
            )
        ]

        return requirement_assessments_list

    def get_threats_metrics(self):
        # Check if the framework has any threats mappings
        has_threats = RequirementNode.objects.filter(
            framework=self.framework, threats__isnull=False
        ).exists()

        if not has_threats:
            return {
                "threats": [],
                "total_unique_threats": 0,
                "total_non_compliant": 0,
                "total_partially_compliant": 0,
            }

        problematic_assessments = [
            assessment
            for assessment in self.get_requirement_assessments(
                include_non_assessable=False
            )
            if assessment.result
            in [
                RequirementAssessment.Result.PARTIALLY_COMPLIANT,
                RequirementAssessment.Result.NON_COMPLIANT,
            ]
        ]

        threat_metrics = {}

        # Process each problematic requirement assessment
        for assessment in problematic_assessments:
            threats = assessment.requirement.threats.all()

            for threat in threats:
                if threat.id not in threat_metrics:
                    threat_metrics[threat.id] = {
                        "id": threat.id,
                        "name": threat.name,
                        "display_long": threat.display_long,
                        "urn": threat.urn,
                        "non_compliant_count": 0,
                        "partially_compliant_count": 0,
                        "total_issues": 0,
                        "requirement_assessments": [],
                    }

                if assessment.result == RequirementAssessment.Result.NON_COMPLIANT:
                    threat_metrics[threat.id]["non_compliant_count"] += 1
                elif (
                    assessment.result
                    == RequirementAssessment.Result.PARTIALLY_COMPLIANT
                ):
                    threat_metrics[threat.id]["partially_compliant_count"] += 1

                threat_metrics[threat.id]["total_issues"] += 1

                if assessment.id not in [
                    ra.get("id")
                    for ra in threat_metrics[threat.id]["requirement_assessments"]
                ]:
                    threat_metrics[threat.id]["requirement_assessments"].append(
                        {
                            "id": assessment.id,
                            "requirement_id": assessment.requirement.id,
                            "requirement_name": assessment.requirement.display_short,
                            "result": assessment.result,
                        }
                    )

        return {
            "threats": list(threat_metrics.values()),
            "total_unique_threats": len(threat_metrics),
            "total_non_compliant": sum(
                t["non_compliant_count"] for t in threat_metrics.values()
            ),
            "total_partially_compliant": sum(
                t["partially_compliant_count"] for t in threat_metrics.values()
            ),
        }

    def get_requirements_status_count(
        self,
    ) -> list[tuple[int, RequirementAssessment.Status]]:
        queryset = (
            RequirementAssessment.objects.filter(compliance_assessment=self)
            .values("status")
            .annotate(count=Count("status"))
        )

        count_by_status = {row["status"]: row["count"] for row in queryset}

        requirements_status_count = [
            (count_by_status.get(st, 0), st) for st in RequirementAssessment.Status
        ]
        return requirements_status_count

    def get_requirements_result_count(
        self,
    ) -> list[tuple[int, RequirementAssessment.Result]]:
        requirements = RequirementAssessment.objects.filter(
            compliance_assessment=self, requirement__assessable=True
        )
        ig = (
            set(self.selected_implementation_groups)
            if self.selected_implementation_groups
            else None
        )

        if ig is not None:
            # Python-side set intersection for DB portability (no icontains on JSON)
            matching_node_ids = [
                ra.requirement_id
                for ra in requirements.select_related("requirement")
                if ra.requirement.implementation_groups
                and ig & set(ra.requirement.implementation_groups)
            ]
            requirements = requirements.filter(requirement_id__in=matching_node_ids)

        count_by_result = {
            row["result"]: row["count"]
            for row in requirements.values("result").annotate(count=Count("result"))
        }
        return [(count_by_result.get(rs, 0), rs) for rs in RequirementAssessment.Result]

    def get_measures_status_count(self):
        measures_status_count = []
        measures_list = []
        for requirement_assessment in self.requirement_assessments.all():
            measures_list += requirement_assessment.applied_controls.all().values_list(
                "id", flat=True
            )
        for st in "AppliedControl".Status.choices:
            measures_status_count.append(
                (
                    "AppliedControl".objects.filter(status=st[0])
                    .filter(id__in=measures_list)
                    .count(),
                    st,
                )
            )
        return measures_status_count

    def get_donut_data(
        self, prefetched_requirements: Optional[list[RequirementAssessment]] = None
    ) -> dict:
        """
        Return donut data used by the frontend `<DonutChart/>` component.

        **WARNING:** If provided `prefetched_requirements` **MUST** be a list of `RequirementAssessment` `req` WHERE `req.compliance_assessment == self` AND `req.requirement.assessable is True`.
        """

        color_map = {
            RequirementAssessment.Result.NOT_ASSESSED: "#d1d5db",
            RequirementAssessment.Result.NON_COMPLIANT: "#f87171",
            RequirementAssessment.Result.PARTIALLY_COMPLIANT: "#fde047",
            RequirementAssessment.Result.COMPLIANT: "#86efac",
            RequirementAssessment.Result.NOT_APPLICABLE: "#475569",
            RequirementAssessment.Status.TODO: "#9ca3af",
            RequirementAssessment.Status.IN_PROGRESS: "#f59e0b",
            RequirementAssessment.Status.IN_REVIEW: "#3b82f6",
            RequirementAssessment.Status.DONE: "#86efac",
            RequirementAssessment.ExtendedResult.MAJOR_NONCONFORMITY: "#dc2626",
            RequirementAssessment.ExtendedResult.MINOR_NONCONFORMITY: "#f97316",
            RequirementAssessment.ExtendedResult.OBSERVATION: "#eab308",
            RequirementAssessment.ExtendedResult.OPPORTUNITY_FOR_IMPROVEMENT: "#3b82f6",
            RequirementAssessment.ExtendedResult.GOOD_PRACTICE: "#22c55e",
        }

        base_requirements: Iterable[RequirementAssessment] = []

        if prefetched_requirements is None:
            base_requirements = RequirementAssessment.objects.filter(
                compliance_assessment=self,
                requirement__assessable=True,
            ).select_related("requirement")
        else:
            base_requirements = prefetched_requirements

        if self.selected_implementation_groups:
            requirements = [
                requirement
                for requirement in base_requirements
                if any(
                    group in (requirement.requirement.implementation_groups or [])
                    for group in self.selected_implementation_groups
                )
            ]
        else:
            requirements = list(base_requirements)

        result_to_count: dict[RequirementAssessment.Result, int] = {}
        status_to_count: dict[RequirementAssessment.Status, int] = {}
        extended_result_to_count: dict[RequirementAssessment.ExtendedResult, int] = {}

        for requirement in requirements:
            result = requirement.result
            result_count = result_to_count.get(result, 0)
            result_to_count[result] = result_count + 1

            status = requirement.status
            status_count = status_to_count.get(status, 0)
            status_to_count[status] = status_count + 1

            extended_result = requirement.extended_result
            if not extended_result:
                continue  # We ignore ""/None extended_result values.
            extended_result_count = extended_result_to_count.get(extended_result, 0)
            extended_result_to_count[extended_result] = extended_result_count + 1

        # Iterate enum values (not dict insertion order) so the emitted slices
        # have a stable order across audits — needed for the side-by-side
        # compare view, where ECharts renders pie slices in array order.
        compliance_assessment_results = {"values": [], "labels": []}
        for result in RequirementAssessment.Result.values:
            count = result_to_count.get(result, 0)
            value_entry = {
                "name": result,
                "localName": camel_case(result),
                "value": count,
                "itemStyle": {"color": color_map[result]},
            }

            compliance_assessment_results["values"].append(value_entry)
            compliance_assessment_results["labels"].append(result)

        compliance_assessment_statuses = {"values": [], "labels": []}
        for status in RequirementAssessment.Status.values:
            count = status_to_count.get(status, 0)
            value_entry = {
                "name": status,
                "localName": camel_case(status),
                "value": count,
                "itemStyle": {"color": color_map[status]},
            }

            compliance_assessment_statuses["values"].append(value_entry)
            compliance_assessment_statuses["labels"].append(status)

        compliance_assessment_extended_results = {"values": [], "labels": []}
        if self.extended_result_enabled:
            unset_extended_result_count = sum(
                not requirement.extended_result  # Count extended_result in [None, ""]
                for requirement in requirements
            )

            compliance_assessment_extended_results["values"].append(
                {
                    "name": "not_set",
                    "localName": "notSet",
                    "value": unset_extended_result_count,
                    "itemStyle": {"color": "#d1d5db"},
                }
            )
            compliance_assessment_extended_results["labels"].append("not_set")

            for extended_result in RequirementAssessment.ExtendedResult.values:
                count = extended_result_to_count.get(extended_result, 0)
                value_entry = {
                    "name": extended_result,
                    "localName": camel_case(extended_result),
                    "value": count,
                    "itemStyle": {"color": color_map[extended_result]},
                }

                compliance_assessment_extended_results["values"].append(value_entry)
                compliance_assessment_extended_results["labels"].append(extended_result)

        return {
            "result": compliance_assessment_results,
            "status": compliance_assessment_statuses,
            "extended_result": compliance_assessment_extended_results,
        }

    def quality_check(self) -> dict:
        AppliedControl = apps.get_model("core", "AppliedControl")

        errors_lst = list()
        warnings_lst = list()
        info_lst = list()
        # --- check on the assessment:
        _object = _issue_object(self, "status")
        if self.status == Assessment.Status.IN_PROGRESS:
            info_lst.append(
                {
                    "msg": _("{}: Compliance assessment is still in progress").format(
                        str(self)
                    ),
                    "msgid": "complianceAssessmentInProgress",
                    "obj_type": "complianceassessment",
                    "object": _object,
                }
            )

        if not self.authors.all():
            info_lst.append(
                {
                    "msg": _(
                        "{}: No author assigned to this compliance assessment"
                    ).format(str(self)),
                    "msgid": "complianceAssessmentNoAuthor",
                    "obj_type": "complianceassessment",
                    "object": _object,
                }
            )
        # ---

        # --- check on requirement assessments:
        # RequirementAssessment owns the rules; the audit only decides which of
        # them are in scope and resolves their inputs once. Requirements outside
        # the selected implementation groups, and non-assessable nodes, are not
        # the auditor's to answer, so they are not judged.
        quality_context = _build_requirement_assessment_quality_context(self)
        for ra in self.requirement_assessments.select_related("requirement").order_by(
            "created_at"
        ):
            # Same predicate as RequirementAssessment.quality_check(), called on
            # `self` rather than through `ra.compliance_assessment` so the loop
            # does not fetch the audit back once per requirement.
            if (
                not ra.requirement.assessable
                or not self.requirement_matches_selected_groups(ra.requirement)
            ):
                continue

            # Only the fields the rules and the X-rays page read: fully
            # serializing every requirement assessment dominated both the runtime
            # and the payload of this check on large audits.
            ra_dict = {
                "id": ra.id,
                "name": str(ra),
                "result": ra.result,
                "status": ra.status,
                "applied_controls": list(quality_context.controls.get(ra.id, {})),
            }

            ra_errors, ra_warnings, ra_info = _requirement_assessment_quality_findings(
                ra, ra_dict, quality_context
            )
            errors_lst.extend(ra_errors)
            warnings_lst.extend(ra_warnings)
            info_lst.extend(ra_info)
        # ---

        # --- check on applied controls:
        applied_controls = _serialize_for_quality_check(
            AppliedControl.objects.filter(
                requirement_assessments__compliance_assessment=self
            )
            .distinct()
            .order_by("created_at")
        )
        for applied_control in applied_controls:
            ac_object = _issue_object(applied_control, "status", "eta", "priority")
            if (
                applied_control["status"] == "active"
                and not applied_control["evidences"]
            ):
                warnings_lst.append(
                    {
                        "msg": _(
                            "{}: Applied control is active but has no evidence attached"
                        ).format(applied_control["name"]),
                        "msgid": "appliedControlActiveNoEvidence",
                        "link": f"applied-controls/{applied_control['id']}",
                        "obj_type": "appliedcontrol",
                        "object": ac_object,
                    }
                )
            if not applied_control["reference_control"]:
                info_lst.append(
                    {
                        "msg": _(
                            "{}: Applied control has no reference control selected"
                        ).format(applied_control["name"]),
                        "msgid": "appliedControlNoReferenceControl",
                        "link": f"applied-controls/{applied_control['id']}",
                        "obj_type": "appliedcontrol",
                        "object": ac_object,
                    }
                )
        # ---

        # --- check on evidence:
        # Evidence of this audit, on the two paths RequirementAssessment.has_evidence()
        # follows: attached to a requirement assessment directly, or through one
        # of its applied controls.
        evidences = Evidence.objects.filter(
            models.Q(
                applied_controls__requirement_assessments__compliance_assessment=self
            )
            | models.Q(requirement_assessments__compliance_assessment=self)
        )
        # Evidences whose newest revision has a file or a link, in one query.
        evidence_ids_with_content = set(
            EvidenceRevision.current_with_content()
            .filter(evidence__in=evidences)
            .values_list("evidence_id", flat=True)
        )

        # Only the evidences actually reported are serialized, so the m2m
        # prefetching the helper does is paid for the broken ones alone.
        for evidence in _serialize_for_quality_check(
            evidences.exclude(id__in=evidence_ids_with_content)
            .distinct()
            .order_by("created_at")
        ):
            warnings_lst.append(
                {
                    "msg": _("{}: Evidence has no file or link uploaded").format(
                        evidence["name"]
                    ),
                    "msgid": "evidenceNoFile",
                    "link": f"evidences/{evidence['id']}",
                    "obj_type": "evidence",
                    "object": _issue_object(evidence),
                }
            )

        findings = {
            "errors": errors_lst,
            "warnings": warnings_lst,
            "info": info_lst,
            "count": sum([len(errors_lst), len(warnings_lst), len(info_lst)]),
        }
        return findings

    def _get_progress_counts(self) -> tuple[int, int]:
        """
        Return (total, assessed) counts for assessable requirements.

        "Assessed" follows the progress cascade documented on
        RequirementAssessment.progress_assessed_q.
        """
        from .operations import Answer

        requirements = RequirementAssessment.objects.filter(
            compliance_assessment=self, requirement__assessable=True
        )
        status_driven, result_visible = self.progress_mode_from_visibility(
            self.field_visibility,
            getattr(self.framework, "field_visibility", None)
            if self.framework_id
            else None,
        )
        min_score_fallback = 0
        if not status_driven and not result_visible:
            if self.min_score is not None:
                min_score_fallback = self.min_score
            elif self.framework_id is not None:
                min_score_fallback = self.framework.min_score
        framework_has_questions = not status_driven and self.has_questions
        if framework_has_questions:
            requirements = requirements.annotate(
                _has_questions=RequirementAssessment.has_questions_subquery(),
                _has_answers=Exists(
                    Answer.objects.filter(requirement_assessment=OuterRef("pk"))
                ),
                _has_unanswered=Exists(
                    RequirementAssessment._unanswered_answers_subquery()
                ),
            )
        assessed_filter = RequirementAssessment.progress_assessed_q(
            status_driven=status_driven,
            result_visible=result_visible,
            has_questions_annotation=framework_has_questions,
        )

        if not self.selected_implementation_groups:
            counts = requirements.aggregate(
                total=Count("id"),
                assessed=Count("id", filter=assessed_filter),
            )
            return counts["total"], counts["assessed"]

        selected_groups = set(self.selected_implementation_groups)
        total = 0
        assessed = 0
        lightweight_requirements = (
            requirements.select_related("requirement")
            .only(
                "status",
                "result",
                "score",
                "requirement_id",
                "requirement__implementation_groups",
                "requirement__min_score",
            )
            .iterator()
        )

        for requirement_assessment in lightweight_requirements:
            requirement_groups = set(
                requirement_assessment.requirement.implementation_groups or []
            )
            if selected_groups.isdisjoint(requirement_groups):
                continue

            total += 1
            if requirement_assessment.is_assessed_for_progress(
                status_driven=status_driven,
                has_questions=(
                    requirement_assessment._has_questions
                    if framework_has_questions
                    else False
                ),
                result_visible=result_visible,
                min_score_fallback=min_score_fallback,
                questionnaire_fully_answered=(
                    requirement_assessment._has_answers
                    and not requirement_assessment._has_unanswered
                    if framework_has_questions
                    else False
                ),
            ):
                assessed += 1

        return total, assessed

    @property
    def progress(self) -> int:
        total_cnt, assessed_cnt = self._get_progress_counts()
        return int((assessed_cnt / total_cnt) * 100) if total_cnt > 0 else 0

    @property
    def answers_progress(self) -> int:
        requirement_assessments = self.get_requirement_assessments(
            include_non_assessable=False
        )

        total_questions_count = 0
        answered_questions_count = 0

        for ra in requirement_assessments:
            total, answered = ra.get_visible_questions_counts()
            total_questions_count += total
            answered_questions_count += answered

        if total_questions_count > 0:
            return int((answered_questions_count / total_questions_count) * 100)
        else:
            return 0

    @property
    def has_questions(self) -> bool:
        # Use annotation if available (avoids N+1 on list views)
        annotated = getattr(self, "_has_questions", None)
        if annotated is not None:
            return annotated
        return Question.objects.filter(
            requirement_node__framework=self.framework
        ).exists()


class RequirementAssessment(AbstractBaseModel, FolderMixin, ETADueDateMixin):
    class Status(models.TextChoices):
        TODO = "to_do", _("To do")
        IN_PROGRESS = "in_progress", _("In progress")
        IN_REVIEW = "in_review", _("In review")
        DONE = "done", _("Done")

    class Result(models.TextChoices):
        NOT_ASSESSED = "not_assessed", _("Not assessed")
        PARTIALLY_COMPLIANT = "partially_compliant", _("Partially compliant")
        NON_COMPLIANT = "non_compliant", _("Non-compliant")
        COMPLIANT = "compliant", _("Compliant")
        NOT_APPLICABLE = "not_applicable", _("Not applicable")

    class ExtendedResult(models.TextChoices):
        MAJOR_NONCONFORMITY = "major_nonconformity", "Major nonconformity"
        MINOR_NONCONFORMITY = "minor_nonconformity", "Minor nonconformity"
        OBSERVATION = "observation_sensitive_point", "Observation / sensitive point"
        OPPORTUNITY_FOR_IMPROVEMENT = (
            "opportunity_for_improvement",
            "Opportunity for improvement",
        )
        GOOD_PRACTICE = "good_practice", "Good practice"

    class RespondentAlignment(models.TextChoices):
        YES = "yes", _("Yes")
        NO = "no", _("No")
        IN_PROGRESS = "in_progress", _("In progress")
        NOT_APPLICABLE = "not_applicable", _("Not applicable")

    class ReviewState(models.TextChoices):
        """Per-requirement outcome of a reviewer's pass. RESUBMITTED is what a flag
        becomes once the respondent has answered it."""

        NONE = "", _("None")
        CHANGES_REQUESTED = "changes_requested", _("Changes requested")
        RESUBMITTED = "resubmitted", _("Resubmitted")
        ACCEPTED = "accepted", _("Accepted")

    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.TODO,
        verbose_name=_("Status"),
    )
    result = models.CharField(
        max_length=64,
        choices=Result.choices,
        verbose_name=_("Result"),
        default=Result.NOT_ASSESSED,
    )
    extended_result = models.CharField(
        max_length=64,
        choices=ExtendedResult.choices,
        verbose_name="Extended Result",
        blank=True,
        null=True,
    )
    is_scored = models.BooleanField(
        default=False,
        verbose_name=_("Is scored"),
    )
    is_score_overridden = models.BooleanField(
        default=False,
        verbose_name=_("Is score overridden"),
        help_text=_(
            "When set, the score is manually pinned and no longer recomputed "
            "from the questionnaire answers."
        ),
    )
    score = models.IntegerField(
        blank=True,
        null=True,
        verbose_name=_("Score"),
    )
    documentation_score = models.IntegerField(
        blank=True, null=True, verbose_name=_("Documentation Score")
    )
    target_score = models.FloatField(
        blank=True, null=True, verbose_name=_("Target score")
    )
    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        verbose_name=_("Evidences"),
        related_name="requirement_assessments",
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))
    respondent_alignment = models.CharField(
        max_length=32,
        choices=RespondentAlignment.choices,
        blank=True,
        null=True,
        verbose_name=_("Respondent alignment"),
    )
    review_state = models.CharField(
        max_length=32,
        choices=ReviewState.choices,
        default=ReviewState.NONE,
        blank=True,
        verbose_name=_("Review state"),
    )
    compliance_assessment = models.ForeignKey(
        ComplianceAssessment,
        on_delete=models.CASCADE,
        verbose_name=_("Compliance assessment"),
        related_name="requirement_assessments",
    )
    requirement = models.ForeignKey(
        RequirementNode, on_delete=models.CASCADE, verbose_name=_("Requirement")
    )
    applied_controls = models.ManyToManyField(
        "AppliedControl",
        blank=True,
        verbose_name=_("Applied controls"),
        related_name="requirement_assessments",
    )
    selected = models.BooleanField(
        default=True,
        verbose_name=_("Selected"),
    )
    mapping_inference = models.JSONField(
        default=dict,
        verbose_name=_("Mapping inference"),
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="requirement_assessments",
    )

    def __str__(self) -> str:
        return self.requirement.display_short

    def get_requirement_description(self) -> str:
        return get_referential_translation(
            {
                "description": self.requirement.description,
                "translations": self.requirement.translations,
            },
            "description",
        )

    def get_resolved_scoring(self) -> dict:
        """Resolve the effective score scale via the cascade Node -> CA.

        Scale bounds (min_score/max_score) cascade independently. The labels
        come from either the Node's scores_definition_ref (resolved through
        the CA's copy of scores_definition.alternatives) or the CA's default
        scale. scores_definition is returned as a bare list or None.
        """
        req = self.requirement
        ca = self.compliance_assessment

        min_score = req.min_score if req.min_score is not None else ca.min_score
        max_score = req.max_score if req.max_score is not None else ca.max_score

        # Defensive normalization: legacy data may have a bare list at the CA
        # level instead of the wrapped {"scale": [...]} form.
        if isinstance(ca.scores_definition, dict):
            ca_sd = ca.scores_definition
        elif isinstance(ca.scores_definition, list):
            ca_sd = {"scale": ca.scores_definition}
        else:
            ca_sd = {}

        if req.scores_definition_ref:
            scores_definition = ca_sd.get("alternatives", {}).get(
                req.scores_definition_ref
            )
        else:
            scores_definition = ca.get_scale_levels()
            # Inherited default may extend beyond the Node's overridden bounds.
            # Keep only entries that fall inside the resolved range (preserves
            # sparse scales like 0/25/50/75/100); drop the labels entirely if
            # nothing remains.
            if (
                isinstance(scores_definition, list)
                and min_score is not None
                and max_score is not None
            ):
                filtered = [
                    entry
                    for entry in scores_definition
                    if isinstance(entry, dict)
                    and entry.get("score") is not None
                    and min_score <= entry["score"] <= max_score
                ]
                scores_definition = filtered or None

        return {
            "min_score": min_score,
            "max_score": max_score,
            "scores_definition": scores_definition,
        }

    @property
    def is_locked(self) -> bool:
        return self.compliance_assessment.is_locked

    def infer_result(
        self, mapping: RequirementMapping, source_requirement_assessment: Self
    ) -> dict | None:
        if mapping.coverage == RequirementMapping.Coverage.FULL:
            if (
                source_requirement_assessment.compliance_assessment.min_score
                == self.compliance_assessment.min_score
                and source_requirement_assessment.compliance_assessment.max_score
                == self.compliance_assessment.max_score
            ):
                return {
                    "result": source_requirement_assessment.result,
                    "status": source_requirement_assessment.status,
                    "score": source_requirement_assessment.score,
                    "is_scored": source_requirement_assessment.is_scored,
                    "observation": source_requirement_assessment.observation,
                }
            else:
                return {
                    "result": source_requirement_assessment.result,
                    "status": source_requirement_assessment.status,
                    "observation": source_requirement_assessment.observation,
                }
        if mapping.coverage == RequirementMapping.Coverage.PARTIAL:
            if source_requirement_assessment.result in (
                RequirementAssessment.Result.COMPLIANT,
                RequirementAssessment.Result.PARTIALLY_COMPLIANT,
            ):
                return {"result": RequirementAssessment.Result.PARTIALLY_COMPLIANT}
            if (
                source_requirement_assessment.result
                == RequirementAssessment.Result.NON_COMPLIANT
            ):
                return {"result": RequirementAssessment.Result.NON_COMPLIANT}
        return {}

    def preview_suggested_applied_controls(
        self,
        *,
        selected_reference_control_ids: list | None = None,
    ) -> list[dict]:
        """Return a list of {'applied_control': AppliedControl, 'status': str}
        where status is one of 'create' (no matching AppliedControl exists yet),
        'reuse' (an AppliedControl with same folder/ref/category exists and will
        be linked), or 'linked' (already linked to this RequirementAssessment).
        AppliedControl instances may be unsaved when status == 'create'."""
        results: list[dict] = []
        if not self.compliance_assessment.requirement_matches_selected_groups(
            self.requirement
        ):
            return results
        reference_controls = list(self.requirement.reference_controls.all())
        if selected_reference_control_ids is not None:
            ids_set = {str(v) for v in selected_reference_control_ids}
            reference_controls = [
                rc for rc in reference_controls if str(rc.id) in ids_set
            ]
        if not reference_controls:
            return results
        # Single query covering every (folder, reference_control, category) combo
        # we may need, plus the RAs each candidate is linked to. Avoids 2R queries.
        ref_ids = [rc.id for rc in reference_controls]
        ac_qs = AppliedControl.objects.filter(
            folder=self.folder,
            reference_control_id__in=ref_ids,
        ).prefetch_related("requirement_assessments")
        ac_by_key: dict = {}
        linked_by_key: dict = {}
        for ac in ac_qs:
            key = (ac.reference_control_id, ac.category)
            ac_by_key.setdefault(key, ac)
            if any(ra.id == self.id for ra in ac.requirement_assessments.all()):
                # Track the actually-linked instance, not just any AC with the key.
                linked_by_key[key] = ac
        for reference_control in reference_controls:
            key = (reference_control.id, reference_control.category)
            if key in linked_by_key:
                results.append(
                    {"applied_control": linked_by_key[key], "status": "linked"}
                )
                continue
            if key in ac_by_key:
                results.append({"applied_control": ac_by_key[key], "status": "reuse"})
                continue
            results.append(
                {
                    "applied_control": AppliedControl(
                        folder=self.folder,
                        reference_control=reference_control,
                        category=reference_control.category,
                        name=reference_control.get_name_translated
                        or reference_control.ref_id,
                        ref_id=reference_control.ref_id,
                        description=reference_control.get_description_translated,
                    ),
                    "status": "create",
                }
            )
        return results

    def create_applied_controls_from_suggestions(
        self,
        *,
        dry_run: bool = False,
        selected_reference_control_ids: list | None = None,
    ) -> list[AppliedControl]:
        applied_controls: list[AppliedControl] = []
        if not self.compliance_assessment.requirement_matches_selected_groups(
            self.requirement
        ):
            return applied_controls
        reference_controls = self.requirement.reference_controls.all()
        if selected_reference_control_ids is not None:
            reference_controls = reference_controls.filter(
                id__in=selected_reference_control_ids
            )
        for reference_control in reference_controls:
            try:
                applied_control = AppliedControl.objects.filter(
                    folder=self.folder,
                    reference_control=reference_control,
                    category=reference_control.category,
                    requirement_assessments=self,
                ).first()

                if applied_control:
                    # Already linked to this requirement assessment, skip entirely so
                    # dry-run mirrors the actual creation.
                    continue

                existing_control = AppliedControl.objects.filter(
                    folder=self.folder,
                    reference_control=reference_control,
                    category=reference_control.category,
                ).first()

                if existing_control:
                    applied_control = existing_control
                else:
                    applied_control = AppliedControl(
                        folder=self.folder,
                        reference_control=reference_control,
                        category=reference_control.category,
                        name=reference_control.get_name_translated
                        or reference_control.ref_id,
                        ref_id=reference_control.ref_id,
                        description=reference_control.get_description_translated,
                    )
                    if not dry_run:
                        applied_control.save()
                        logger.info(
                            "Successfully created applied control from reference_control",
                            applied_control=applied_control,
                            reference_control=reference_control,
                        )

                applied_controls.append(applied_control)
            except Exception as e:
                logger.error(
                    "An error occurred while creating applied control from reference control",
                    reference_control=reference_control,
                    exc_info=e,
                )
                continue

        if not dry_run and applied_controls:
            saved_controls = [ac for ac in applied_controls if ac.pk]
            if saved_controls:
                self.applied_controls.add(*saved_controls)

        return applied_controls

    class Meta:
        verbose_name = _("Requirement assessment")
        verbose_name_plural = _("Requirement assessments")

    def has_evidence(self) -> bool:
        """
        Check if this requirement assessment has evidence attached,
        either directly or through its applied controls.
        """
        # Check for direct evidences or evidences through applied controls in a single query
        return Evidence.objects.filter(
            Q(requirement_assessments=self)
            | Q(applied_controls__requirement_assessments=self)
        ).exists()

    def quality_check(self) -> dict:
        """Quality findings for this requirement assessment alone.

        Same envelope as the assessment-level checks, so the API, the X-rays page
        and the workflow engine all read one shape. The audit-level check resolves
        the shared context once and calls the same rules, so a finding can never
        differ between the two surfaces.
        """
        # Same predicate the audit applies when it decides what is in scope: a
        # requirement the auditor was never asked to answer must not be judged
        # here either, or this surface would report findings the X-rays page
        # does not show.
        if not self.requirement.assessable or not (
            self.compliance_assessment.requirement_matches_selected_groups(
                self.requirement
            )
        ):
            return {"errors": [], "warnings": [], "info": [], "count": 0}

        context = _build_requirement_assessment_quality_context(
            self.compliance_assessment, requirement_assessment_ids=[self.id]
        )
        payload = {
            "id": self.id,
            "name": str(self),
            "result": self.result,
            "status": self.status,
            "applied_controls": list(context.controls.get(self.id, {})),
        }
        errors, warnings, info = _requirement_assessment_quality_findings(
            self, payload, context
        )
        return {
            "errors": errors,
            "warnings": warnings,
            "info": info,
            "count": len(errors) + len(warnings) + len(info),
        }

    def trigger_compliance_assessment_update_hooks(self):
        ComplianceAssessment.objects.filter(pk=self.compliance_assessment_id).update(
            updated_at=timezone.now()
        )

        # Defer metrics to on_commit, deduplicated per CA per transaction
        ca = self.compliance_assessment
        _defer_once("_pending_metrics_updates", ca.pk, ca.upsert_daily_metrics)

    # Audit progress — whether an assessable RA counts as assessed:
    #
    # STATUS MODE — the status field is visible on the audit (its visibility
    # IS the mode switch): only `status == done` counts, content is ignored.
    # Every assessable RA stays in the denominator.
    #
    # CONTENT MODE — status hidden; first matching branch decides:
    #   1. requirement has questions: every question answered, whether or not
    #      it computes anything. Two complementary signals: the carriers
    #      (result set by the result-driven path, or score committed by the
    #      complete-questionnaire discipline in recompute_assessment — both
    #      resolve conditional visibility at write time) OR every seeded
    #      Answer row non-empty (covers informational questionnaires that
    #      compute neither result nor score, e.g. a profiling section).
    #      KNOWN GAP: the "all rows non-empty" signal is visibility-blind
    #      (SQL cannot evaluate depends_on), so a questionnaire that is BOTH
    #      informational AND conditional keeps empty hidden rows and never
    #      fires this signal; with no carrier either, such an RA stays
    #      uncounted until a result/status is set. Shipped libraries don't
    #      hit this (their conditional questions compute). Closing it fully
    #      needs a persisted completion flag (rejected) or write-time answer
    #      cleanup (out of scope).
    #   2. result visible on the audit: result set
    #   3. score-only audit: not applicable (the applicability toggle sets it
    #      and no score follows), or score strictly above the resolved minimum
    #      (requirement override, then audit, then framework). The scoring
    #      toggle pre-fills scores at that minimum, so a score left at min is
    #      indistinguishable from an untouched one and must not count.
    # `progress_assessed_q` and `is_assessed_for_progress` are the SQL and
    # Python forms of the same rules and MUST stay in sync. Both operate on
    # scalar fields only: answer/visibility resolution happens at write time.

    @classmethod
    def has_questions_subquery(cls) -> Exists:
        """Per-RA `Exists` for annotating `_has_questions` on RA querysets."""
        return Exists(
            Question.objects.filter(requirement_node_id=OuterRef("requirement_id"))
        )

    @classmethod
    def progress_assessed_q(
        cls,
        *,
        status_driven: bool,
        result_visible: bool,
        has_questions_annotation: bool,
    ) -> Q:
        """Filter for RAs counting as assessed in audit progress.

        `status_driven` is the audit-level mode switch (status field visible
        to the auditor); when True the other parameters are irrelevant.
        In content mode, when `has_questions_annotation` is True the queryset
        must be annotated with `_has_questions` (see `has_questions_subquery`)
        plus `_has_answers` and `_has_unanswered` (see
        `_unanswered_answers_subquery`); pass False when the audit's framework
        has no questions to skip that branch entirely. The score branch
        resolves the minimum per row, so the filter works across audits in a
        single GROUP BY.
        """
        if status_driven:
            return Q(status=cls.Status.DONE)
        result_assessed = ~Q(result=cls.Result.NOT_ASSESSED)
        score_assessed = Q(score__isnull=False)
        score_progressed = Q(
            score__gt=Coalesce(
                F("requirement__min_score"),
                F("compliance_assessment__min_score"),
                F("compliance_assessment__framework__min_score"),
                Value(0),
            )
        )
        content = (
            result_assessed
            if result_visible
            else Q(result=cls.Result.NOT_APPLICABLE) | score_progressed
        )
        if has_questions_annotation:
            # A question counts whether or not it computes anything: fully
            # answered seeded rows complete the carriers for informational
            # questionnaires. The _has_answers guard keeps unseeded legacy
            # RAs out. Annotations (not inline Exists) because correlated
            # OuterRefs cannot resolve inside grouped aggregates.
            fully_answered = Q(_has_answers=True) & Q(_has_unanswered=False)
            content = (
                Q(_has_questions=True)
                & (result_assessed | score_assessed | fully_answered)
            ) | (Q(_has_questions=False) & content)
        return content

    @staticmethod
    def _unanswered_answers_subquery():
        """Empty seeded Answer rows of an RA (no choice, no non-empty value) —
        same emptiness semantics as `_build_answer_context`."""
        from .operations import Answer

        return Answer.objects.filter(
            requirement_assessment=OuterRef("pk"),
            selected_choices__isnull=True,
        ).filter(Answer.empty_value_q())

    @staticmethod
    def progress_assessed_scalar(
        status,
        result,
        score,
        requirement_min_score,
        *,
        status_driven: bool,
        has_questions: bool,
        result_visible: bool,
        min_score_fallback: int = 0,
        questionnaire_fully_answered: bool = False,
    ) -> bool:
        """In-memory form of `progress_assessed_q`, on raw scalar values so
        `.values()` rows work too.

        `min_score_fallback` is the audit-level resolved minimum (audit
        min_score, else framework's); `requirement_min_score` takes
        precedence when set. `questionnaire_fully_answered` is the
        answers-based signal of the questions branch (every seeded Answer row
        non-empty), which callers on question frameworks must compute (see
        `_unanswered_answers_subquery`).
        """
        if status_driven:
            return status == RequirementAssessment.Status.DONE
        result_assessed = result != RequirementAssessment.Result.NOT_ASSESSED
        score_assessed = score is not None
        if has_questions:
            return result_assessed or score_assessed or questionnaire_fully_answered
        if result_visible:
            return result_assessed
        if result == RequirementAssessment.Result.NOT_APPLICABLE:
            return True
        resolved_min = (
            requirement_min_score
            if requirement_min_score is not None
            else min_score_fallback
        )
        return score is not None and score > resolved_min

    def is_assessed_for_progress(
        self,
        *,
        status_driven: bool,
        has_questions: bool,
        result_visible: bool,
        min_score_fallback: int = 0,
        questionnaire_fully_answered: bool = False,
    ) -> bool:
        """Instance form of `progress_assessed_scalar` (requirement must be
        loaded)."""
        return self.progress_assessed_scalar(
            self.status,
            self.result,
            self.score,
            self.requirement.min_score,
            status_driven=status_driven,
            has_questions=has_questions,
            result_visible=result_visible,
            min_score_fallback=min_score_fallback,
            questionnaire_fully_answered=questionnaire_fully_answered,
        )

    def get_visible_questions_counts(self) -> tuple[int, int]:
        """Return (visible_questions_count, answered_visible_questions_count) for this assessment."""
        # Use prefetched objects if available
        questions_qs = self.requirement.questions.all()
        answers_qs = self.answers.all()

        # Build lookup for answered questions and their values
        _, answers_by_urn, questions_by_urn, has_answer_by_qid = _build_answer_context(
            questions_qs, answers_qs
        )

        visible_questions = 0
        answered_visible_questions = 0

        for question in questions_qs:
            if not _is_question_visible(question, answers_by_urn, questions_by_urn):
                continue

            visible_questions += 1
            if has_answer_by_qid.get(question.id):
                answered_visible_questions += 1

        return visible_questions, answered_visible_questions

    def recompute_assessment(self):
        """
        Recalculates score, result and is_scored from current Answer objects.
        Does NOT save the model.
        """
        questions_qs = self.requirement.questions.prefetch_related("choices").all()
        if not questions_qs.exists():
            return

        answers_qs = (
            self.answers.select_related("question")
            .prefetch_related("selected_choices")
            .all()
        )

        # Build lookup: question_id → set of selected choice PKs
        (
            selected_choice_pks_by_qid,
            answers_by_urn,
            questions_by_urn,
            has_answer_by_qid,
        ) = _build_answer_context(questions_qs, answers_qs)

        total_score = 0
        total_weight = 0
        # Reachable range of the visible scored questions, weighted and not: the
        # weighted SUM is projected from the former onto the latter.
        weighted_lo = weighted_hi = 0
        unweighted_lo = unweighted_hi = 0
        scoring = self.get_resolved_scoring()
        min_score = scoring["min_score"] if scoring["min_score"] is not None else 0
        max_score = scoring["max_score"] if scoring["max_score"] is not None else 100
        results = []
        question_results = []
        visible_questions = 0
        answered_visible_questions = 0
        is_score_computed = False
        # Tracks whether the requirement is configured to drive `result` from
        # questionnaire answers (i.e. at least one choice carries a resolvable
        # `compute_result`). Set inline during the question pass below.
        is_result_driven = False

        # Determine aggregation method
        scores_def = self.compliance_assessment.scores_definition
        aggregation = None
        if isinstance(scores_def, dict):
            candidate = scores_def.get("aggregation")
            if candidate in ("sum", "mean"):
                aggregation = candidate
        if not aggregation:
            if (
                self.compliance_assessment.score_calculation_method
                == ComplianceAssessment.CalculationMethod.SUM
            ):
                aggregation = "sum"
            else:
                aggregation = "mean"

        for question in questions_qs:
            choices = list(question.choices.all())
            # Detect result-driven capability across ALL choices (selection /
            # visibility agnostic). Short-circuits across questions once set.
            if not is_result_driven:
                for choice in choices:
                    if choice.compute_result is None:
                        continue
                    if resolve_compute_result(choice.compute_result) is not None:
                        is_result_driven = True
                        break

            if not _is_question_visible(question, answers_by_urn, questions_by_urn):
                continue

            # Free-text questions are informational: they have no choices and can be anything,
            # so it does not make very much sense to take them into account. Skip them out.
            # (They still count as unanswered in progress see get_visible_questions_counts.)
            if question.type == Question.Type.TEXT:
                continue

            visible_questions += 1

            # A negative weight has no defined meaning; treat it as 0.
            weight = max(question.weight, 0)
            scores = [c.add_score for c in choices if c.add_score is not None]
            if scores:
                lo, hi = question_score_bounds(
                    [c.add_score or 0 for c in choices],
                    question.type == Question.Type.MULTIPLE_CHOICE,
                )
                unweighted_lo += lo
                unweighted_hi += hi
                weighted_lo += lo * weight
                weighted_hi += hi * weight

            if not has_answer_by_qid.get(question.id):
                continue

            answered_visible_questions += 1

            selected_pks = selected_choice_pks_by_qid.get(question.id, set())
            selected_results = []
            choice_results = []
            for choice in choices:
                choice_results.append(choice.compute_result)
                if choice.id in selected_pks:
                    if choice.add_score is not None:
                        is_score_computed = True
                        total_score += choice.add_score * weight
                        total_weight += weight

                    if choice.compute_result is not None:
                        resolved_cr = resolve_compute_result(choice.compute_result)
                        if resolved_cr is not None:
                            results.append(resolved_cr)
                            selected_results.append(resolved_cr)

            # Tiered aggregation needs to know which tier the question states,
            # not just what was answered, so it can tell "every Achieved
            # statement holds" from "some of them do".
            question_results.append(
                (resolve_result_tier(choice_results), selected_results)
            )

        # A score is only committed once every visible question has an answer:
        # a committed score marks the RA as assessed in the progress cascade,
        # so a partially answered questionnaire must not produce one.
        questionnaire_complete = (
            visible_questions > 0 and answered_visible_questions == visible_questions
        )
        if is_score_computed and questionnaire_complete:
            if aggregation == "mean" and total_weight > 0:
                computed_score = total_score / total_weight
            elif aggregation == "sum":
                computed_score = project_weighted_sum(
                    total_score, weighted_lo, weighted_hi, unweighted_lo, unweighted_hi
                )
            else:
                computed_score = total_score
            new_score = max(min(int(computed_score), max_score), min_score)
        else:
            new_score = None
        new_is_scored = is_score_computed and questionnaire_complete

        # `is_result_driven` was set inline during the question pass: True iff
        # at least one choice carries a resolvable `compute_result`. For
        # score-only questionnaires (or only-unresolvable values), we must NOT
        # touch self.result, otherwise a manually-set result would be silently
        # reset to NOT_ASSESSED on every recompute.
        new_result = self.result
        if is_result_driven:
            tiered = (
                self.requirement.framework.result_aggregation
                == Framework.ResultAggregation.TIERED_ALL
            )
            if visible_questions == 0:
                new_result = self.Result.NOT_APPLICABLE
            elif answered_visible_questions < visible_questions:
                new_result = self.Result.NOT_ASSESSED
            elif not results and not tiered:
                new_result = self.Result.NOT_ASSESSED
            else:
                if tiered:
                    aggregated = aggregate_tiered_results(question_results)
                else:
                    aggregated = aggregate_compute_results(results)
                result_map = {
                    "compliant": self.Result.COMPLIANT,
                    "partially_compliant": self.Result.PARTIALLY_COMPLIANT,
                    "non_compliant": self.Result.NON_COMPLIANT,
                    "not_applicable": self.Result.NOT_APPLICABLE,
                }
                new_result = result_map.get(aggregated, self.Result.NOT_ASSESSED)

        # Override pins score and is_scored; result still follows answers.
        if not self.is_score_overridden:
            self.score = new_score
            self.is_scored = new_is_scored
        self.result = new_result

    def compute_score_and_result(self):
        self.recompute_assessment()
        # Atomic update and save
        self.save(update_fields=["score", "result", "is_scored"])

    _CEL_RELEVANT_FIELDS = frozenset(
        {"score", "documentation_score", "is_scored", "result", "status"}
    )

    @classmethod
    def from_db(cls, db, field_names, values, *, fetch_mode=None):
        instance = super().from_db(db, field_names, values, fetch_mode=fetch_mode)
        instance._loaded_cel_values = {
            f: getattr(instance, f)
            for f in cls._CEL_RELEVANT_FIELDS
            if f in field_names
        }
        return instance

    def _get_cel_relevant_changed_fields(self) -> set[str]:
        old = getattr(self, "_loaded_cel_values", None)
        if old is None:
            return set()
        return {f for f in self._CEL_RELEVANT_FIELDS if getattr(self, f) != old.get(f)}

    def _defer_cel_evaluation(self):
        defer_outcome_evaluation(self.compliance_assessment_id)

    def save(self, *args, **kwargs) -> None:
        update_fields = kwargs.get("update_fields")
        cel_fields_touched = True
        if update_fields is not None:
            cel_fields_touched = bool(self._CEL_RELEVANT_FIELDS & set(update_fields))

        cel_changed = (
            self._get_cel_relevant_changed_fields() if cel_fields_touched else set()
        )

        super().save(*args, **kwargs)
        self.trigger_compliance_assessment_update_hooks()

        if cel_changed:
            self._defer_cel_evaluation()


class RequirementAssignment(AbstractBaseModel, FolderMixin):
    """
    Represents an assignment of a group of requirement assessments to one or multiple actors.
    Used to delegate audit work within a compliance assessment to specific users or teams.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        IN_PROGRESS = "in_progress", _("In Progress")
        SUBMITTED = "submitted", _("Submitted")
        CLOSED = "closed", _("Closed")
        CHANGES_REQUESTED = "changes_requested", _("Changes Requested")

    # Not the declaration order: "changes requested" is back with the respondent.
    # Shared so the reported status and the sort order cannot drift.
    WORKFLOW_ORDER = [
        Status.DRAFT,
        Status.IN_PROGRESS,
        Status.CHANGES_REQUESTED,
        Status.SUBMITTED,
        Status.CLOSED,
    ]

    compliance_assessment = models.ForeignKey(
        ComplianceAssessment,
        on_delete=models.CASCADE,
        related_name="requirement_assignments",
        verbose_name=_("Compliance Assessment"),
    )
    actor = models.ManyToManyField(
        "Actor",
        related_name="requirement_assignments",
        verbose_name=_("Assigned To"),
    )
    requirement_assessments = models.ManyToManyField(
        RequirementAssessment,
        related_name="assignments",
        verbose_name=_("Requirement Assessments"),
        blank=True,
    )
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name=_("Status"),
    )
    last_sent_at = models.DateTimeField(
        null=True, blank=True, editable=False, verbose_name=_("Last sent at")
    )

    class Meta:
        permissions = [
            (
                "transition_requirementassignment",
                "Can transition requirement assignment status",
            )
        ]
        verbose_name = _("Requirement Assignment")
        verbose_name_plural = _("Requirement Assignments")
        ordering = ["created_at"]

    def __str__(self) -> str:
        actors = ", ".join(str(a) for a in self.actor.all())
        return f"{self.compliance_assessment} - v{self.compliance_assessment.version}:{actors}"

    @property
    def last_submission(self):
        """The respondent's latest hand-back, if any. Reopening a closed round also
        records a "submitted" event, but that one is the reviewer's."""
        events = list(self.events.all())
        for event, previous in zip(events, [*events[1:], None]):
            reopened = previous and previous.event_type == self.Status.CLOSED
            if event.event_type == self.Status.SUBMITTED and not reopened:
                return event
        return None

    def get_visible_requirement_assessments(self, hidden_urns=None, lightweight=False):
        """Assigned requirement assessments in the audit scope and not hidden."""
        if hidden_urns is None:
            from core.cel_service import build_cel_context

            _ctx, hidden_urns = build_cel_context(self.compliance_assessment)
        return [
            ra
            for ra in self.compliance_assessment.get_requirement_assessments(
                include_non_assessable=True, lightweight=lightweight, assignment=self
            )
            if ra.requirement.urn not in hidden_urns
        ]


class RequirementAssignmentEvent(AbstractBaseModel, FolderMixin):
    assignment = models.ForeignKey(
        RequirementAssignment,
        on_delete=models.CASCADE,
        related_name="events",
    )
    event_type = models.CharField(
        max_length=50,
        choices=RequirementAssignment.Status.choices,
        verbose_name=_("Event type"),
    )
    event_actor = models.ForeignKey(
        User,
        null=True,
        on_delete=models.SET_NULL,
        verbose_name=_("Event actor"),
    )
    event_notes = models.TextField(
        max_length=2000,
        null=True,
        blank=True,
        verbose_name=_("Event notes"),
    )

    class Meta:
        verbose_name = _("Requirement assignment event")
        verbose_name_plural = _("Requirement assignment events")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.assignment} - {self.event_type} - {self.created_at.strftime('%Y-%m-%d %H:%M')}"


class ProducedObjectLink(AbstractBaseModel):
    """Which thing caused which other thing to exist.

    A table rather than a JSON list on the source: `JSONField.contains` is unsupported on
    SQLite, so the reverse lookup would have been a scan.
    """

    # Both ends are generic, so there is no FK to scope on. Reachable only through the
    # objects it links, which carry their own folder.
    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    source_content_type = models.ForeignKey(
        "contenttypes.ContentType",
        on_delete=models.CASCADE,
        related_name="produced_links_as_source",
    )
    source_object_id = models.UUIDField()
    content_type = models.ForeignKey(
        "contenttypes.ContentType",
        on_delete=models.CASCADE,
        related_name="produced_links_as_target",
    )
    object_id = models.UUIDField()
    source = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text=_("What performed the creation, e.g. the workflow that ran."),
    )

    source_object = GenericForeignKey("source_content_type", "source_object_id")
    target_object = GenericForeignKey("content_type", "object_id")

    class Meta:
        verbose_name = _("Produced object link")
        verbose_name_plural = _("Produced object links")
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "source_content_type",
                    "source_object_id",
                    "content_type",
                    "object_id",
                ],
                name="unique_produced_object_link",
            )
        ]
        indexes = [
            models.Index(fields=["source_content_type", "source_object_id"]),
            models.Index(fields=["content_type", "object_id"]),
        ]

    def __str__(self):
        return f"{self.source_object} -> {self.target_object}"

    @classmethod
    def record(cls, source, target, source_label: str = "") -> bool:
        """Idempotent on the pair; True when the link was new."""
        from django.contrib.contenttypes.models import ContentType

        _link, created = cls.objects.get_or_create(
            source_content_type=ContentType.objects.get_for_model(source),
            source_object_id=source.pk,
            content_type=ContentType.objects.get_for_model(target),
            object_id=target.pk,
            defaults={"source": source_label},
        )
        return created

    @classmethod
    def produced_by(cls, target):
        """What caused `target` to exist."""
        from django.contrib.contenttypes.models import ContentType

        return cls.objects.filter(
            content_type=ContentType.objects.get_for_model(target),
            object_id=target.pk,
        ).select_related("source_content_type")

    @classmethod
    def produced_from(cls, source):
        from django.contrib.contenttypes.models import ContentType

        return cls.objects.filter(
            source_content_type=ContentType.objects.get_for_model(source),
            source_object_id=source.pk,
        ).select_related("content_type")

    def describe(self, obj) -> dict:
        """A row the UI can render and link."""
        if obj is None:
            return {}
        ref_id = getattr(obj, "ref_id", "") or ""
        name = str(getattr(obj, "name", "") or obj)
        return {
            "model": obj._meta.model_name,
            "id": str(obj.pk),
            "ref_id": ref_id,
            "name": name,
            # `str` is what every generic renderer in the frontend already looks for.
            "str": f"{ref_id} - {name}" if ref_id else name,
            "at": self.created_at.isoformat() if self.created_at else None,
            "source": self.source,
        }
