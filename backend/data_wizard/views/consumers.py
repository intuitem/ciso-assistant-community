import math
import re
from dataclasses import dataclass, field
from functools import cached_property
from types import MappingProxyType
from typing import ClassVar, Final, Mapping, Optional
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from core.models import (
    Actor,
    AppliedControl,
    Assessment,
    Asset,
    AssetClass,
    ComplianceAssessment,
    Evidence,
    FilteringLabel,
    FindingsAssessment,
    Folder,
    Perimeter,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    SecurityException,
    TaskTemplate,
    Terminology,
)
from core.serializers import (
    AppliedControlWriteSerializer,
    AssetWriteSerializer,
    EvidenceWriteSerializer,
    FindingsAssessmentWriteSerializer,
    FindingWriteSerializer,
    FolderWriteSerializer,
    IncidentWriteSerializer,
    PerimeterWriteSerializer,
    PolicyWriteSerializer,
    ReferenceControlWriteSerializer,
    RiskAssessmentWriteSerializer,
    RiskScenarioWriteSerializer,
    SecurityExceptionWriteSerializer,
    TaskTemplateWriteSerializer,
    ThreatWriteSerializer,
    UserWriteSerializer,
    VulnerabilityWriteSerializer,
)
from core.utils import (
    get_global_currency,
    unescape_excel_formula,
)
from ebios_rm.serializers import (
    ElementaryActionWriteSerializer,
)
from rest_framework.exceptions import PermissionDenied

from core.views import check_folder_add_permission
from iam.models import Permission, RoleAssignment, User

from metrology.models import MetricDefinition, MetricInstance
from metrology.serializers import (
    CustomMetricSampleWriteSerializer,
    MetricInstanceWriteSerializer,
)

from .helpers import (
    ConflictMode,
    Error,
    FolderScopeError,
    NOT_RATED_LABEL,
    PROGRESS_COLUMNS,
    RecordConsumer,
    Result,
    SideObjects,
    ThreatLookup,
    _get_security_objective_scale,
    _invalid_label_names,
    _normalize_key,
    _owner_warning,
    _parse_bool_cell,
    _parse_date,
    _parse_datetime,
    _parse_recovery_objectives,
    _parse_security_objectives,
    _qualification_index,
    _read_progress,
    _resolve_actors,
    _resolve_applied_controls,
    _resolve_asset_class,
    _resolve_assets,
    _resolve_filtering_labels,
    _resolve_owners,
    _resolve_qualifications,
    _resolve_threats,
    _resolve_vulnerabilities,
    _split_label_names,
    _split_multi_separator,
    build_matrix_mappings,
    is_blank_cell,
    logger,
    map_risk_value,
    readable_error,
    resolve_accessible_target,
    resolve_container_name,
)


class AssetRecordConsumer(RecordConsumer[list]):
    """
    Consumer for importing Asset records.
    Supports parent_assets linking via ref_id in a second pass.
    """

    SERIALIZER_CLASS = AssetWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "reference_link": ["reference_link", "link"],
            "filtering_labels": ["filtering_labels", "labels", "étiquette", "label"],
            "asset_class": ["asset_class", "class", "classe"],
            "lifecycle_stage": ["lifecycle_stage", "lifecycle"],
        }
    )
    TYPE_MAP: Final[dict[str, str]] = {
        "primary": "PR",
        "pr": "PR",
        "support": "SP",
        "sp": "SP",
    }

    @cached_property
    def asset_class_index(self) -> dict:
        return AssetClass.path_index()

    @cached_property
    def lifecycle_stage_index(self) -> dict:
        # Keyed so "phasing_out" (as exported) and "Phasing out" both match.
        index = {}
        for pk, name in Terminology.objects.filter(
            field_path=Terminology.FieldPath.ASSET_LIFECYCLE_STAGE,
            is_visible=True,
        ).values_list("id", "name"):
            index.setdefault(_normalize_key(name), {})[name] = pk
        return index

    def find_existing(self, record_data: dict) -> Optional[Asset]:
        """Return the asset of the folder matching every non-blank field of
        `Asset.fields_to_check` (ref_id and name, trimmed, case-insensitive),
        or None.

        Same rule as `Asset.is_unique_in_scope`: two assets may share a name when
        their ref_ids differ, which the generic ref_id-or-name lookup refuses.
        Values are trimmed because the serializer trims them before saving.

        Raises FolderScopeError when no folder is known.
        """
        folder = record_data.get("folder") or self.folder_id
        if folder is None:
            raise FolderScopeError(
                "Cannot resolve existing record without folder context: "
                "provide an X-Folder-Id header or a 'domain' column"
            )
        query = {}
        for field in Asset.fields_to_check:
            value = record_data.get(field)
            if isinstance(value, str):
                value = value.strip()
            if value not in (None, ""):
                query[f"{field}__iexact"] = value
        if not query:
            return None
        return Asset.objects.filter(folder=folder, **query).first()

    def create_context(self):
        return _get_security_objective_scale(), None

    def prepare_create(
        self, record: dict, context: list
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name is not None:
            domain = self.folders_map.get(domain_name.lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        # Map type field
        asset_type = record.get("type", "SP")
        if isinstance(asset_type, str):
            asset_type = self.TYPE_MAP.get(
                asset_type.lower().strip(), asset_type.upper()
            )

        record_is_business_function = record.get("is_business_function", False)
        is_business_function = False
        if isinstance(record_is_business_function, str):
            is_business_function = record_is_business_function.strip().lower() in [
                "true",
                "yes",
            ]
        elif isinstance(record_is_business_function, bool):
            is_business_function = record_is_business_function

        data = {
            "ref_id": record.get("ref_id", ""),
            "name": name,
            "type": asset_type,
            "folder": domain,
            "description": record.get("description", ""),
            "business_value": record.get("business_value", ""),
            "reference_link": record.get("reference_link", "")
            or record.get("link", ""),
            "observation": record.get("observation", ""),
            "is_business_function": is_business_function,
        }

        # Absent, blank or unreadable leaves the stored value alone on update.
        for flag in ("is_internet_facing", "is_crown_jewel"):
            if (value := _parse_bool_cell(record.get(flag))) is not None:
                data[flag] = value

        raw_labels = (
            record.get("filtering_labels")
            or record.get("labels")
            or record.get("étiquette")
            or record.get("label")
        )
        filtering_labels = _resolve_filtering_labels(raw_labels)
        if filtering_labels:
            data["filtering_labels"] = filtering_labels

        # Accept both export column names and native field names for support assets
        raw_sec = record.get("security_objectives") or record.get(
            "security_capabilities", ""
        )
        raw_rec = record.get("disaster_recovery_objectives") or record.get(
            "recovery_capabilities", ""
        )

        sec_objectives = _parse_security_objectives(raw_sec, scale=context)
        rec_objectives = _parse_recovery_objectives(raw_rec)

        parse_warning_msgs = []
        if raw_sec and not sec_objectives:
            parse_warning_msgs.append(
                f"Could not parse security_objectives: '{raw_sec}'"
            )
        if raw_rec and not rec_objectives:
            parse_warning_msgs.append(
                f"Could not parse disaster_recovery_objectives: '{raw_rec}'"
            )

        raw_asset_class = (
            record.get("asset_class") or record.get("class") or record.get("classe")
        )
        if raw_asset_class:
            asset_class = _resolve_asset_class(raw_asset_class, self.asset_class_index)
            if asset_class is not None:
                data["asset_class"] = asset_class.id
            else:
                parse_warning_msgs.append(f"Unknown asset_class: '{raw_asset_class}'")

        raw_stage = record.get("lifecycle_stage") or record.get("lifecycle")
        if raw_stage:
            stages = self.lifecycle_stage_index.get(_normalize_key(raw_stage), {})
            if raw_stage in stages:
                data["lifecycle_stage"] = stages[raw_stage]
            elif len(stages) == 1:
                data["lifecycle_stage"] = next(iter(stages.values()))
            elif stages:
                parse_warning_msgs.append(f"Ambiguous lifecycle_stage: '{raw_stage}'")
            else:
                parse_warning_msgs.append(f"Unknown lifecycle_stage: '{raw_stage}'")

        if asset_type == "PR":
            if sec_objectives:
                data["security_objectives"] = {"objectives": sec_objectives}
            if rec_objectives:
                data["disaster_recovery_objectives"] = {"objectives": rec_objectives}
        else:  # SP (support)
            if sec_objectives:
                data["security_capabilities"] = {"objectives": sec_objectives}
            if rec_objectives:
                data["recovery_capabilities"] = {"objectives": rec_objectives}

        if parse_warning_msgs:
            return data, Error(
                record=record,
                error="; ".join(parse_warning_msgs),
                is_warning=True,
            )
        return data, None

    def process_records(self, records: list[dict]) -> Result:
        """
        Override to add second pass for parent_assets linking.
        """
        # Assets created by this file only need add rights for their parent links.
        preexisting = set(
            Asset.objects.filter(
                ref_id__in=[r["ref_id"] for r in records if r.get("ref_id")]
            ).values_list("pk", flat=True)
        )
        # First pass: create all assets
        results = super().process_records(records)

        # Second pass: link parent_assets by ref_id
        for record in records:
            parent_assets_ref = record.get("parent_assets") or record.get(
                "parent_asset_ref_id"
            )
            if not parent_assets_ref:
                continue

            asset_ref_id = record.get("ref_id")
            if not asset_ref_id:
                continue

            domain_name = record.get("domain")
            record_folder_id = (
                self.folders_map.get(domain_name.lower(), self.folder_id)
                if domain_name is not None
                else self.folder_id
            )

            # Find the created asset (scoped to its folder)
            asset = Asset.objects.filter(
                ref_id=asset_ref_id, folder_id=record_folder_id
            ).first()
            if not asset or (
                asset.pk in preexisting
                and not RoleAssignment.is_object_accessible(
                    self.request.user, "change", Asset, asset.pk
                )
            ):
                continue

            # Parse parent ref_ids (comma or pipe separated)
            if isinstance(parent_assets_ref, str):
                parent_ref_ids = [
                    ref.strip()
                    for ref in parent_assets_ref.replace("|", ",").split(",")
                    if ref.strip()
                ]
            else:
                parent_ref_ids = [str(parent_assets_ref)]

            # Link parent assets (scoped to same folder)
            for parent_ref_id in parent_ref_ids:
                parent_asset = Asset.objects.filter(
                    ref_id=parent_ref_id, folder_id=record_folder_id
                ).first()
                if (
                    parent_asset
                    and parent_asset.id != asset.id
                    and RoleAssignment.is_object_readable(
                        self.request.user, Asset, parent_asset.pk
                    )
                ):
                    asset.parent_assets.add(parent_asset)

        return results


@dataclass(frozen=True)
class AppliedControlContext:
    currency: str = field(default_factory=get_global_currency)


class AppliedControlRecordConsumer(RecordConsumer[AppliedControlContext]):
    """
    Consumer for importing AppliedControl records.
    Supports reference_control linking via ref_id and owner resolution
    by user email or team name.
    """

    SERIALIZER_CLASS = AppliedControlWriteSerializer
    SOURCE_KEY_MAP: ClassVar[dict[str, tuple[str, ...]]] = {
        "control_impact": ("control_impact", "impact"),
        "progress_field": PROGRESS_COLUMNS,
        "reference_control": ("reference_control", "reference_control_ref_id"),
        "owner": ("owner",),
        "cost": (
            "cost_currency",
            "cost_amortization_period",
            "cost_build_fixed",
            "cost_build_people_days",
            "cost_run_fixed",
            "cost_run_people_days",
        ),
    }
    IMPACT_MAP: Final[dict[str, int]] = {
        "very low": 1,
        "low": 2,
        "medium": 3,
        "high": 4,
        "very high": 5,
    }
    EFFORT_MAP: Final[dict[str, str]] = {
        "extra small": "XS",
        "extrasmall": "XS",
        "xs": "XS",
        "small": "S",
        "s": "S",
        "medium": "M",
        "m": "M",
        "large": "L",
        "l": "L",
        "extra large": "XL",
        "extralarge": "XL",
        "xl": "XL",
    }
    COST_KEYS: Final[frozenset[str]] = frozenset(
        {
            "cost_amortization_period",
            "cost_build_fixed",
            "cost_build_people_days",
            "cost_run_fixed",
            "cost_run_people_days",
        }
    )

    def create_context(self) -> tuple[AppliedControlContext, Optional[Error]]:
        return AppliedControlContext(), None

    def prepare_create(
        self, record: dict, context: AppliedControlContext
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name is not None:
            domain = self.folders_map.get(domain_name.lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        # Parse priority
        priority = record.get("priority")
        if isinstance(priority, (int, float)):
            priority = int(priority)
        elif isinstance(priority, str) and priority.isdigit():
            priority = int(priority)
        else:
            priority = None

        # Parse effort
        effort = record.get("effort")
        if isinstance(effort, str):
            effort = self.EFFORT_MAP.get(effort.lower().strip(), effort.upper())
            if effort not in ("XS", "S", "M", "L", "XL"):
                effort = None

        # Parse control_impact (1-5 scale)
        control_impact = record.get("control_impact") or record.get("impact")
        if isinstance(control_impact, (int, float)):
            control_impact = int(control_impact)
        elif isinstance(control_impact, str):
            if control_impact.isdigit():
                control_impact = int(control_impact)
            else:
                control_impact = self.IMPACT_MAP.get(control_impact.lower().strip())
        if isinstance(control_impact, int) and not (1 <= control_impact <= 5):
            control_impact = None

        # Look up reference_control by ref_id
        reference_control_id = None
        reference_control_ref = record.get("reference_control") or record.get(
            "reference_control_ref_id"
        )
        if reference_control_ref:
            from core.models import ReferenceControl

            ref_control = ReferenceControl.objects.filter(
                ref_id=reference_control_ref
            ).first()
            if ref_control:
                reference_control_id = ref_control.id

        csf_function = record.get("csf_function", "govern")
        if isinstance(csf_function, str):
            csf_function = csf_function.lower()

        category = record.get("category", "")
        if isinstance(category, str):
            category = category.lower()

        data = {
            "ref_id": record.get("ref_id", ""),
            "name": name,
            "description": record.get("description", ""),
            "category": category,
            "folder": domain,
            "status": record.get("status", "to_do"),
            "priority": priority,
            "csf_function": csf_function,
            "effort": effort,
            "control_impact": control_impact,
            "link": record.get("link", ""),
            "eta": _parse_date(record.get("eta")),
            "expiry_date": _parse_date(record.get("expiry_date")),
            "start_date": _parse_date(record.get("start_date")),
            "observation": record.get("observation", ""),
        }

        if reference_control_id:
            data["reference_control"] = reference_control_id

        progress = _read_progress(record)
        if progress is not None:
            data["progress_field"] = progress

        has_cost_related_key = any(
            key in self.COST_KEYS and record.get(key) not in (None, "")
            for key in record.keys()
        )
        if has_cost_related_key:
            cost = {
                "currency": record.get("cost_currency") or context.currency,
                "amortization_period": int(record.get("cost_amortization_period") or 1),
                "build": {
                    "fixed_cost": int(record.get("cost_build_fixed") or 0),
                    "people_days": int(record.get("cost_build_people_days") or 0),
                },
                "run": {
                    "fixed_cost": int(record.get("cost_run_fixed") or 0),
                    "people_days": int(record.get("cost_run_people_days") or 0),
                },
            }
            data["cost"] = cost

        filtering_labels = _resolve_filtering_labels(record.get("filtering_labels"))
        if filtering_labels:
            data["filtering_labels"] = filtering_labels

        # Resolve owner field (semicolon-separated user emails or team names).
        # Always set data["owner"] when the column is present, even if blank,
        # so that UPDATE mode can clear the M2M instead of silently preserving it.
        unresolved: list[str] = []
        if "owner" in record:
            data["owner"] = _resolve_owners(record.get("owner"), unresolved)

        return data, _owner_warning(record, unresolved)


class EvidenceRecordConsumer(RecordConsumer):
    """Consumer for importing Evidence definitions.

    Definitions only: an evidence is declared here (what is expected, who owns it,
    when it expires), while the artifact itself lands later as a revision. The
    import therefore carries no attachment or link — those belong to a revision.
    """

    SERIALIZER_CLASS = EvidenceWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {"folder": ["domain"]}
    )

    _STATUS_BY_KEY: ClassVar[dict[str, str]] = {
        key.lower(): key for key, _ in Evidence.Status.choices
    }
    _STATUS_BY_LABEL: ClassVar[dict[str, str]] = {
        str(label).strip().lower(): key for key, label in Evidence.Status.choices
    }

    def create_context(self):
        return None, None

    def find_existing(self, record_data: dict) -> Optional[Evidence]:
        # Case-insensitive, matching how a task import resolves an evidence name:
        # an exact match would import "audit log" as a second "Audit Log".
        return Evidence.objects.filter(
            name__iexact=record_data.get("name"),
            folder_id=record_data.get("folder"),
        ).first()

    @classmethod
    def _normalize_status(cls, value) -> Optional[str]:
        normalized = str(value or "").strip().lower()
        if not normalized:
            return None
        return cls._STATUS_BY_KEY.get(normalized) or cls._STATUS_BY_LABEL.get(
            normalized
        )

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name:
            domain = self.folders_map.get(str(domain_name).lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        data = {
            "name": name,
            "description": record.get("description", ""),
            "folder": domain,
            "expiry_date": _parse_date(record.get("expiry_date")),
        }

        raw_status = record.get("status")
        if str(raw_status or "").strip():
            status_value = self._normalize_status(raw_status)
            if status_value is None:
                return {}, Error(
                    record=record, error=f"Invalid status value: '{raw_status}'"
                )
            data["status"] = status_value

        filtering_labels = _resolve_filtering_labels(record.get("filtering_labels"))
        if filtering_labels:
            data["filtering_labels"] = filtering_labels

        # Present-but-blank has to reach the serializer so UPDATE mode can clear it.
        unresolved: list[str] = []
        if "owner" in record:
            data["owner"] = _resolve_actors(record.get("owner"), unresolved)

        return data, _owner_warning(record, unresolved)


class UserRecordConsumer(RecordConsumer):
    SERIALIZER_CLASS = UserWriteSerializer

    def find_existing(self, record_data: dict) -> Optional[User]:
        email = record_data.get("email")
        if not email:
            return None
        return User.objects.filter(email__iexact=email).first()

    def create_context(self):
        return None, None

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        email = record.get("email")
        if email is None:
            return {}, Error(record=record, error="email field is mandatory")

        return {
            "email": email,
            # Optional columns: absent ones must not reach the serializer as null.
            "first_name": record.get("first_name") or "",
            "last_name": record.get("last_name") or "",
        }, None


class PerimeterRecordConsumer(RecordConsumer):
    SERIALIZER_CLASS = PerimeterWriteSerializer
    SOURCE_KEY_MAP: ClassVar[dict[str, tuple[str, ...]]] = {
        "lc_status": ("lc_status", "status"),
        "default_assignee": ("default_assignee",),
        "reference_link": ("reference_link", "link"),
    }
    _LC_STATUS_BY_KEY: ClassVar[dict[str, str]] = {
        key.lower(): key for key, _ in Perimeter.PRJ_LC_STATUS
    }
    _LC_STATUS_BY_LABEL: ClassVar[dict[str, str]] = {
        str(label).strip().lower(): key for key, label in Perimeter.PRJ_LC_STATUS
    }

    @classmethod
    def _normalize_lc_status(cls, value: str) -> Optional[str]:
        normalized = value.strip().lower()
        if not normalized:
            return None
        return cls._LC_STATUS_BY_KEY.get(normalized) or cls._LC_STATUS_BY_LABEL.get(
            normalized
        )

    def _build_update_data(self, record: dict, record_data: dict) -> dict:
        update_data = super()._build_update_data(record, record_data)

        # Keep parity with AppliedControl.owner behavior: if the column is
        # present (even empty), propagate it so UPDATE mode can clear stale M2M.
        if "default_assignee" not in update_data and "default_assignee" in record:
            update_data["default_assignee"] = record_data.get("default_assignee", [])

        return update_data

    @staticmethod
    def _resolve_default_assignees(value) -> list[UUID]:
        if not isinstance(value, str):
            return []

        entries = [entry.strip() for entry in value.split(";") if entry.strip()]
        actor_ids = []

        for entry in entries:
            actor = Actor.objects.filter(user__email__iexact=entry).first()
            if actor is None:
                actor = Actor.objects.filter(team__name__iexact=entry).first()
            if actor is not None:
                actor_ids.append(actor.id)
            else:
                logger.warning(
                    "Could not resolve perimeter default assignee %r; skipping.",
                    entry,
                )

        return actor_ids

    def create_context(self):
        return None, None

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name is not None:
            domain = self.folders_map.get(domain_name.lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        raw_lc_status = record.get("lc_status") or record.get("status")
        lc_status = "in_design"
        if raw_lc_status not in (None, ""):
            normalized_status = self._normalize_lc_status(str(raw_lc_status))
            if normalized_status is None:
                allowed = ", ".join(k for k, _ in Perimeter.PRJ_LC_STATUS)
                return {}, Error(
                    record=record,
                    error=(
                        f"Unsupported perimeter status '{raw_lc_status}'. "
                        f"Allowed values: {allowed}"
                    ),
                )
            lc_status = normalized_status

        default_assignee = self._resolve_default_assignees(
            record.get("default_assignee")
        )

        data = {
            "name": name,
            "folder": domain,
            "ref_id": record.get("ref_id", ""),
            "description": record.get("description", ""),
            "lc_status": lc_status,
            "reference_link": record.get("reference_link", "")
            or record.get("link", ""),
        }

        if "default_assignee" in record:
            data["default_assignee"] = default_assignee

        return data, None


class ThreatRecordConsumer(RecordConsumer):
    SERIALIZER_CLASS = ThreatWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {"filtering_labels": ["filtering_labels", "labels", "étiquette", "label"]}
    )

    def create_context(self):
        return None, None

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name is not None:
            domain = self.folders_map.get(domain_name.lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        data = {
            "name": name,
            "description": record.get("description", ""),
            "folder": domain,
            "ref_id": record.get("ref_id", ""),
        }

        raw_labels = next(
            (
                record.get(key)
                for key in self.SOURCE_KEY_MAP["filtering_labels"]
                if record.get(key)
            ),
            None,
        )
        label_names = _split_label_names(raw_labels)
        invalid_labels = _invalid_label_names(label_names)
        if invalid_labels:
            return {}, Error(
                record=record,
                error=f"Invalid labels {', '.join(invalid_labels)}: use only "
                "letters, digits, '_' or '-', 36 characters at most",
            )
        if label_names and not self.may_add_labels:
            existing = set(
                FilteringLabel.objects.filter(label__in=label_names).values_list(
                    "label", flat=True
                )
            )
            missing = sorted(label_names - existing)
            if missing:
                return {}, Error(
                    record=record,
                    error=f"You are not allowed to create labels: {', '.join(missing)}",
                )
        if label_names:
            data["filtering_labels"] = raw_labels

        return data, None

    @cached_property
    def may_add_labels(self) -> bool:
        return RoleAssignment.is_access_allowed(
            user=self.request.user,
            perm=Permission.objects.get(codename="add_filteringlabel"),
            folder=Folder.get_root_folder(),
        )

    @cached_property
    def viewable_label_ids(self) -> set:
        return set(
            RoleAssignment.get_viewable_object_ids(self.request.user, FilteringLabel)
        )

    def resolve_deferred(self, data: dict, instance=None) -> dict:
        if "filtering_labels" not in data:
            return data
        label_ids = _resolve_filtering_labels(data["filtering_labels"])
        if instance is not None:
            label_ids += instance.filtering_labels.exclude(
                id__in=self.viewable_label_ids
            ).values_list("id", flat=True)
        return {**data, "filtering_labels": label_ids}


def _find_one(records, wanted: str, fields: tuple[str, ...], folder_id, label: str):
    """The record a cell names, trying *fields* in order. Names repeat across
    domains: several matches resolve to the one in the import's domain, or not
    at all. Returns (record, error)."""
    noun = label.replace("_", " ")
    for name in fields:
        matches = list(records.filter(**{f"{name}__iexact": wanted})[:50])
        if len(matches) > 1:
            matches = [m for m in matches if str(m.folder_id) == str(folder_id)]
            if len(matches) != 1:
                return None, (
                    f"{label}: several {noun}s are named '{wanted}'; choose the"
                    f" domain the right one is in"
                )
        if matches:
            return matches[0], None
    return None, f"{label}: no {noun} '{wanted}'"


class MetricInstanceRecordConsumer(RecordConsumer):
    """Metric instances, each tied to a metric definition of the library or the
    instance, found by ref_id, urn or name."""

    SERIALIZER_CLASS = MetricInstanceWriteSerializer

    def create_context(self):
        viewable = RoleAssignment.get_viewable_object_ids(
            self.request.user, MetricDefinition
        )
        return MetricDefinition.objects.filter(id__in=viewable), None

    def prepare_create(self, record: dict, definitions) -> tuple[dict, Optional[Error]]:
        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="name: this field is mandatory")
        wanted = str(record.get("metric_definition") or "").strip()
        if not wanted:
            return {}, Error(
                record=record, error="metric_definition: this field is mandatory"
            )
        domain = self.folder_id
        if record.get("domain"):
            domain = self.folders_map.get(str(record["domain"]).lower(), domain)
        definition, error = _find_one(
            definitions, wanted, ("ref_id", "urn", "name"), domain, "metric_definition"
        )
        if definition is None:
            return {}, Error(record=record, error=error)
        data = {
            "name": name,
            "ref_id": record.get("ref_id") or "",
            "description": record.get("description") or "",
            "metric_definition": definition.id,
            "folder": domain,
        }
        for key in ("status", "collection_frequency"):
            if record.get(key) not in (None, ""):
                data[key] = record[key]
        if record.get("target_value") not in (None, ""):
            data["target_value"] = record["target_value"]
        unresolved: list[str] = []
        if "owner" in record:
            data["owner"] = _resolve_owners(record.get("owner"), unresolved)
        return data, _owner_warning(record, unresolved)


class MetricSampleRecordConsumer(RecordConsumer):
    """Values of metric instances over time. A number for a quantitative metric;
    for a qualitative one, a level's name or its 1-based position. A sample for
    a metric and second that already holds one replaces it."""

    SERIALIZER_CLASS = CustomMetricSampleWriteSerializer

    def create_context(self):
        viewable = RoleAssignment.get_viewable_object_ids(
            self.request.user, MetricInstance
        )
        return MetricInstance.objects.filter(id__in=viewable).select_related(
            "metric_definition"
        ), None

    @staticmethod
    def _value(raw, definition) -> tuple[Optional[dict], Optional[str]]:
        if definition.category == MetricDefinition.Category.QUALITATIVE:
            levels = [
                str(c.get("name", "")).strip().lower()
                for c in definition.choices_definition or []
            ]
            text = str(raw).strip()
            if text.lower() in levels:
                return {"choice_index": levels.index(text.lower()) + 1}, None
            if text.isdigit() and 1 <= int(text) <= len(levels):
                return {"choice_index": int(text)}, None
            return None, f"value: '{raw}' is none of {', '.join(levels)}"
        try:
            number = float(str(raw).replace(",", ".").strip())
        except ValueError:
            number = math.nan
        if not math.isfinite(number):
            return None, f"value: '{raw}' is not a number"
        return {"result": number}, None

    def prepare_create(self, record: dict, instances) -> tuple[dict, Optional[Error]]:
        wanted = str(record.get("metric_instance") or "").strip()
        if not wanted:
            return {}, Error(
                record=record, error="metric_instance: this field is mandatory"
            )
        instance, error = _find_one(
            instances, wanted, ("ref_id", "name"), self.folder_id, "metric_instance"
        )
        if instance is None:
            return {}, Error(record=record, error=error)
        if record.get("value") in (None, ""):
            return {}, Error(record=record, error="value: this field is mandatory")
        value, error = self._value(record["value"], instance.metric_definition)
        if error:
            return {}, Error(record=record, error=error)
        timestamp = _parse_datetime(record.get("timestamp"))
        if not timestamp:
            return {}, Error(record=record, error="timestamp: this field is mandatory")
        if not isinstance(timestamp, str):
            return {}, Error(
                record=record, error=f"timestamp: '{timestamp}' is not a date"
            )
        if len(timestamp) == 10:
            # A date alone: the sample stands for that day.
            timestamp = f"{timestamp}T00:00:00"
        return {
            "metric_instance": instance.id,
            "timestamp": timestamp,
            "value": value,
            "observation": record.get("observation") or "",
        }, None


class ReferenceControlRecordConsumer(RecordConsumer):
    SERIALIZER_CLASS = ReferenceControlWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "csf_function": ["function"],
        }
    )
    CATEGORY_MAP: Final[dict[str, str]] = {
        "policy": "policy",
        "process": "process",
        "technical": "technical",
        "physical": "physical",
        "procedure": "procedure",
    }
    FUNCTION_MAP: Final[dict[str, str]] = {
        "govern": "govern",
        "identify": "identify",
        "protect": "protect",
        "detect": "detect",
        "respond": "respond",
        "recover": "recover",
        "governance": "govern",
    }

    def create_context(self):
        return None, None

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name is not None:
            domain = self.folders_map.get(domain_name.lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        category = None
        if record.get("category", ""):
            category_value = str(record.get("category")).strip().lower()
            category = self.CATEGORY_MAP.get(category_value)

        csf_function = None
        if record.get("function", ""):
            function_value = str(record.get("function")).strip().lower()
            csf_function = self.FUNCTION_MAP.get(function_value)

        reference_control_data = {
            "name": name,
            "description": record.get("description", ""),
            "ref_id": record.get("ref_id", ""),
            "folder": domain,
        }

        if category:
            reference_control_data["category"] = category
        if csf_function:
            reference_control_data["csf_function"] = csf_function

        return reference_control_data, None


@dataclass(frozen=True)
class FindingsAssessmentContext:
    findings_assessment: FindingsAssessment
    folder: Folder


class FindingsAssessmentRecordConsumer(RecordConsumer[FindingsAssessmentContext]):
    SERIALIZER_CLASS = FindingWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "asset": ["asset", "assets", "actif", "actifs"],
            "filtering_labels": ["filtering_labels", "labels", "label"],
            "applied_controls": ["applied_controls", "controls"],
            "owner": ["owner"],
        }
    )
    SEVERITY_MAP: Final[dict[Optional[str], int]] = {
        None: -1,
        "info": 0,
        "low": 1,
        "medium": 2,
        "high": 3,
        "critical": 4,
    }

    def create_context(self):
        try:
            if self.target_id:
                # Reconcile into an existing follow-up instead of creating one.
                findings_assessment = resolve_accessible_target(
                    FindingsAssessment, self.target_id, self.request.user
                )
                if findings_assessment is None:
                    return None, Error(
                        record={},
                        error=f"Target findings assessment with ID {self.target_id} does not exist",
                    )
                self._container = findings_assessment
                return FindingsAssessmentContext(
                    findings_assessment=findings_assessment,
                    folder=findings_assessment.folder,
                ), None

            # Perimeter is optional: fall back to the explicit folder when absent.
            perimeter = None
            if self.perimeter_id:
                perimeter = Perimeter.objects.get(id=self.perimeter_id)

            if perimeter is not None:
                folder = perimeter.folder
            elif self.folder_id:
                folder = Folder.objects.get(id=self.folder_id)
            else:
                return None, Error(
                    record={},
                    error="A folder must be specified when there's no perimeter!",
                )

            assessment_name = resolve_container_name(
                self.request, "Followup", self.container_name
            )
            assessment_data = {
                "name": assessment_name,
                "perimeter": self.perimeter_id,
                "folder": folder.id,
            }

            serializer = FindingsAssessmentWriteSerializer(
                data=assessment_data,
                context={"request": self.request},
            )

            if serializer.is_valid():
                findings_assessment: FindingsAssessment = serializer.save()
                logger.info(
                    f"Created follow-up: {assessment_name} with ID {findings_assessment.id}"
                )

                self._container = findings_assessment
                return FindingsAssessmentContext(
                    findings_assessment=findings_assessment,
                    folder=folder,
                ), None
            return None, Error(
                record=assessment_data, error=readable_error(serializer.errors)
            )

        except Perimeter.DoesNotExist:
            return None, Error(
                record={},
                error=f"Perimeter with ID {self.perimeter_id} does not exist",
            )
        except Folder.DoesNotExist:
            return None, Error(
                record={}, error=f"Folder with ID {self.folder_id} does not exist"
            )
        except Exception as e:
            return None, Error(record={}, error=readable_error(e))

    def find_existing(self, record_data: dict):
        # Match only within this follow-up, never a sibling assessment's finding.
        container = getattr(self, "_container", None)
        if container is None:
            return None
        model_class = self.SERIALIZER_CLASS.Meta.model
        ref_id = record_data.get("ref_id")
        if ref_id:
            existing = model_class.objects.filter(
                findings_assessment=container, ref_id=ref_id
            ).first()
            if existing:
                return existing
        name = record_data.get("name")
        if name:
            return model_class.objects.filter(
                findings_assessment=container, name__iexact=name
            ).first()
        return None

    def prepare_create(
        self, record: dict, context: FindingsAssessmentContext
    ) -> tuple[dict, Optional[Error]]:
        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        record_severity = record.get("severity")
        severity = self.SEVERITY_MAP.get(record_severity, -1)

        # Parse priority: 1-4, or the "P1".."P4" labels the export writes
        priority = record.get("priority")
        if isinstance(priority, str):
            priority = priority.strip().upper().removeprefix("P")
        if isinstance(priority, (int, float)):
            priority = int(priority)
        elif isinstance(priority, str) and priority.isdigit():
            priority = int(priority)
        else:
            priority = None
        if isinstance(priority, int) and not (1 <= priority <= 4):
            priority = None

        filtering_label_ids = _resolve_filtering_labels(
            record.get("filtering_labels") or record.get("labels")
        )
        vulnerabilities, failed_vulnerabilities = _resolve_vulnerabilities(
            record.get("vulnerabilities"), context.folder
        )
        # Resolve only the first: Finding.asset is a single FK, and the others
        # would be created and left attached to nothing.
        asset_tokens = _split_multi_separator(
            record.get("asset")
            or record.get("assets")
            or record.get("actif")
            or record.get("actifs")
        )
        assets = _resolve_assets(
            asset_tokens[0] if asset_tokens else None, context.folder, self.request
        )
        self._record_side_effects("assets_created", assets)

        # With SKIP/STOP, a row matching an existing Finding never reaches the
        # serializer — so resolving applied_controls unconditionally would
        # create (and never link) a control for a row that's about to be
        # discarded. Peek for that duplicate first, using only the raw
        # ref_id/name (identical to what find_existing() will check again in
        # process_records), and skip control resolution entirely when it's
        # going to be skipped or stop the whole import anyway.
        is_discarded_duplicate = self.on_conflict in (
            ConflictMode.SKIP,
            ConflictMode.STOP,
        ) and self.find_existing({"ref_id": record.get("ref_id"), "name": name})

        if is_discarded_duplicate:
            applied_controls = SideObjects()
        else:
            applied_controls = _resolve_applied_controls(
                record.get("applied_controls") or record.get("controls"),
                context.folder,
                self.request,
            )
            self._record_side_effects("applied_controls_created", applied_controls)

        finding_data = {
            "name": name,
            "description": record.get("description"),
            "ref_id": record.get("ref_id"),
            "findings_assessment": context.findings_assessment.id,
            "severity": severity,
            "filtering_labels": filtering_label_ids,
            "eta": _parse_date(record.get("eta")),
            "due_date": _parse_date(record.get("due_date")),
            "observation": record.get("observation", ""),
            "recommendation": record.get("recommendation", ""),
            "vulnerabilities": vulnerabilities,
            "applied_controls": applied_controls.ids,
        }

        # Only pass status when the source provides one — a None status fails
        # serializer validation, so files without a status column keep the
        # model default.
        if record.get("status"):
            finding_data["status"] = record.get("status")

        if priority is not None:
            finding_data["priority"] = priority

        if assets.ids:
            finding_data["asset"] = assets.ids[0]

        # Resolve owner field (semicolon-separated user emails or team names).
        # Always set finding_data["owner"] when the column is present, even if
        # blank, so that UPDATE mode can clear the M2M instead of silently
        # preserving it.
        unresolved_owners: list[str] = []
        if "owner" in record:
            finding_data["owner"] = _resolve_owners(
                record.get("owner"), unresolved_owners
            )

        unresolved = []
        if warning := _owner_warning(record, unresolved_owners):
            unresolved.append(warning.error)
        if failed_vulnerabilities:
            unresolved.append(
                f"Could not resolve vulnerabilities: {', '.join(failed_vulnerabilities)}"
            )
        if assets.failed:
            unresolved.append(f"Could not resolve assets: {', '.join(assets.failed)}")
        if applied_controls.failed:
            unresolved.append(
                f"Could not resolve applied controls: {', '.join(applied_controls.failed)}"
            )
        if len(asset_tokens) > 1:
            unresolved.append(
                f"A finding takes a single asset: ignored {', '.join(asset_tokens[1:])}"
            )
        if unresolved:
            return finding_data, Error(
                record=record,
                error="; ".join(unresolved),
                is_warning=True,
            )

        return finding_data, None


@dataclass(frozen=True)
class RiskAssessmentContext:
    risk_assessment: RiskAssessment
    folder: Folder
    matrix_mappings: dict
    # Candidates for the `threats` column, see ThreatLookup.
    threats: ThreatLookup


class RiskAssessmentRecordConsumer(RecordConsumer[RiskAssessmentContext]):
    """Import risk scenarios into a risk assessment, creating the assessment
    itself unless the caller reconciles into an existing one."""

    SERIALIZER_CLASS = RiskScenarioWriteSerializer
    # Legacy column names alongside the ones the CSV/XLSX export writes.
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "inherent_proba": ["inherent_proba", "inherent_probability"],
            "current_proba": ["current_proba", "current_probability"],
            "residual_proba": ["residual_proba", "residual_probability"],
            "existing_applied_controls": [
                "existing_applied_controls",
                "existing_controls",
            ],
            "applied_controls": ["applied_controls", "additional_controls"],
            "assets": ["assets", "asset"],
            "threats": ["threats", "threat"],
            "qualifications": ["qualifications", "risk_categories"],
            "filtering_labels": ["filtering_labels", "labels", "label"],
        }
    )
    RISK_LEVEL_FIELDS: ClassVar[tuple[str, ...]] = (
        "inherent_impact",
        "inherent_proba",
        "current_impact",
        "current_proba",
        "residual_impact",
        "residual_proba",
    )

    @cached_property
    def qualification_index(self) -> dict[str, set[UUID]]:
        return _qualification_index(
            Terminology.objects.filter(
                field_path=Terminology.FieldPath.QUALIFICATIONS,
                is_visible=True,
                id__in=RoleAssignment.get_viewable_object_ids(
                    self.request.user, Terminology
                ),
            )
        )

    def _qualifications(self, record: dict) -> SideObjects:
        return _resolve_qualifications(
            record.get("qualifications") or record.get("risk_categories"),
            self.qualification_index,
        )

    def _build_update_data(self, record: dict, record_data: dict) -> dict:
        update_data = super()._build_update_data(record, record_data)
        # An unresolved name may be one already linked (e.g. hidden since): do
        # not unlink it by writing only the others.
        qualifications = self._qualifications(record)
        if qualifications.failed or qualifications.ambiguous:
            update_data.pop("qualifications", None)
        return update_data

    def create_context(self) -> tuple[Optional[RiskAssessmentContext], Optional[Error]]:
        try:
            if self.target_id:
                risk_assessment = resolve_accessible_target(
                    RiskAssessment, self.target_id, self.request.user
                )
                if risk_assessment is None:
                    return None, Error(
                        record={},
                        error=f"Target risk assessment with ID {self.target_id} does not exist",
                    )
                logger.info(
                    "Reconciling import into existing risk assessment",
                    risk_assessment_id=str(risk_assessment.id),
                )
            else:
                perimeter = None
                if self.perimeter_id:
                    perimeter = Perimeter.objects.get(id=self.perimeter_id)

                if perimeter is not None:
                    folder = perimeter.folder
                elif self.folder_id:
                    folder = Folder.objects.get(id=self.folder_id)
                else:
                    return None, Error(
                        record={},
                        error="A folder must be specified when there's no perimeter!",
                    )

                if not self.matrix_id:
                    return None, Error(
                        record={},
                        error="A risk matrix is required to create a risk assessment.",
                    )
                RiskMatrix.objects.get(id=self.matrix_id)

                assessment_name = resolve_container_name(
                    self.request, "Risk_Assessment", self.container_name
                )
                assessment_data = {
                    "name": assessment_name,
                    "perimeter": self.perimeter_id,
                    "risk_matrix": self.matrix_id,
                    "folder": folder.id,
                }
                serializer = RiskAssessmentWriteSerializer(
                    data=assessment_data, context={"request": self.request}
                )
                if not serializer.is_valid():
                    return None, Error(
                        record=assessment_data,
                        error=readable_error(serializer.errors),
                    )
                risk_assessment = serializer.save()
                logger.info(
                    "Created risk assessment",
                    name=assessment_name,
                    risk_assessment_id=str(risk_assessment.id),
                )

            self._container = risk_assessment
            return RiskAssessmentContext(
                risk_assessment=risk_assessment,
                folder=risk_assessment.folder,
                matrix_mappings=build_matrix_mappings(risk_assessment.risk_matrix),
                threats=ThreatLookup.build(self.request.user, risk_assessment.folder),
            ), None

        except Perimeter.DoesNotExist:
            return None, Error(
                record={},
                error=f"Perimeter with ID {self.perimeter_id} does not exist",
            )
        except Folder.DoesNotExist:
            return None, Error(
                record={}, error=f"Folder with ID {self.folder_id} does not exist"
            )
        except RiskMatrix.DoesNotExist:
            return None, Error(
                record={},
                error=f"Risk matrix with ID {self.matrix_id} does not exist",
            )
        except Exception as e:
            return None, Error(record={}, error=readable_error(e))

    def find_existing(self, record_data: dict):
        # Match only within this assessment, never a sibling's scenario.
        container = getattr(self, "_container", None)
        if container is None:
            return None
        model_class = self.SERIALIZER_CLASS.Meta.model
        ref_id = record_data.get("ref_id")
        if ref_id:
            existing = model_class.objects.filter(
                risk_assessment=container, ref_id=ref_id
            ).first()
            if existing:
                return existing
        name = record_data.get("name")
        if name:
            return model_class.objects.filter(
                risk_assessment=container, name__iexact=name
            ).first()
        return None

    def prepare_create(
        self, record: dict, context: RiskAssessmentContext
    ) -> tuple[dict, Optional[Error]]:
        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Risk scenario name is required")

        impact = context.matrix_mappings["impact"]
        probability = context.matrix_mappings["probability"]
        treatment = str(record.get("treatment") or "").strip().lower()

        existing_controls = _resolve_applied_controls(
            record.get("existing_applied_controls") or record.get("existing_controls"),
            context.folder,
            self.request,
        )
        additional_controls = _resolve_applied_controls(
            record.get("applied_controls") or record.get("additional_controls"),
            context.folder,
            self.request,
        )
        assets = _resolve_assets(
            record.get("assets") or record.get("asset"), context.folder, self.request
        )
        threats = _resolve_threats(
            record.get("threats") or record.get("threat"), context.threats
        )
        qualifications = self._qualifications(record)
        self._record_side_effects("assets_created", assets)
        self._record_side_effects("applied_controls_created", existing_controls)
        self._record_side_effects("applied_controls_created", additional_controls)

        scenario_data = {
            "name": name,
            "ref_id": record.get("ref_id", ""),
            "description": record.get("description", ""),
            "risk_assessment": context.risk_assessment.id,
            "treatment": next(
                (opt for opt, _ in RiskScenario.TREATMENT_OPTIONS if treatment == opt),
                "open",
            ),
            "justification": record.get("justification", "") or "",
            "existing_applied_controls": existing_controls.ids,
            "applied_controls": additional_controls.ids,
            "assets": assets.ids,
            "filtering_labels": _resolve_filtering_labels(
                record.get("filtering_labels") or record.get("labels")
            ),
        }
        # Only set when something resolved, so that on update a cell of
        # unknown or ambiguous values warns instead of wiping the links.
        if threats.ids:
            scenario_data["threats"] = threats.ids
        if qualifications.ids:
            scenario_data["qualifications"] = qualifications.ids

        # A level is only written when its cell holds a matrix label or the
        # explicit "--" (unrated). Blank cells and unknown labels leave the
        # field out: a new scenario gets the -1 default, an update keeps the
        # existing rating. Unknown labels are reported on the row.
        unmapped = []
        for field_name in self.RISK_LEVEL_FIELDS:
            raw = next(
                (
                    record[key]
                    for key in self.SOURCE_KEY_MAP.get(field_name, [field_name])
                    if not is_blank_cell(record.get(key))
                ),
                None,
            )
            if raw is None:
                continue
            mapping = impact if field_name.endswith("_impact") else probability
            value = map_risk_value(raw, mapping)
            if value == -1 and str(raw).strip() != NOT_RATED_LABEL:
                unmapped.append(f"{field_name} '{str(raw).strip()}'")
                continue
            scenario_data[field_name] = value

        unresolved = existing_controls.failed + additional_controls.failed
        messages = []
        if unmapped:
            messages.append(f"Not in the risk matrix: {', '.join(unmapped)}")
        if unresolved:
            messages.append(f"Could not resolve controls: {', '.join(unresolved)}")
        if assets.failed:
            messages.append(f"Could not resolve assets: {', '.join(assets.failed)}")
        if threats.failed:
            messages.append(f"Could not resolve threats: {', '.join(threats.failed)}")
        if threats.ambiguous:
            messages.append(
                "Ambiguous threats, several match in the same domain: "
                f"{', '.join(threats.ambiguous)}"
            )
        if qualifications.failed:
            messages.append(
                f"Unknown qualifications: {', '.join(qualifications.failed)}"
            )
        if qualifications.ambiguous:
            messages.append(
                "Ambiguous qualifications, several match: "
                f"{', '.join(qualifications.ambiguous)}"
            )
        if (
            qualifications.failed or qualifications.ambiguous
        ) and self.on_conflict == ConflictMode.UPDATE:
            messages.append("An existing scenario keeps its current qualifications")
        if messages:
            return scenario_data, Error(
                record=record, error="; ".join(messages), is_warning=True
            )
        return scenario_data, None


class PolicyRecordConsumer(RecordConsumer):
    """
    Consumer for importing Policy records.
    Policy is a proxy model of AppliedControl with category='policy'.
    """

    SERIALIZER_CLASS = PolicyWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, tuple[str, ...]]] = MappingProxyType(
        {"progress_field": PROGRESS_COLUMNS}
    )

    def create_context(self):
        return None, None

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name is not None:
            domain = self.folders_map.get(domain_name.lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        priority = record.get("priority")
        if isinstance(priority, (int, float)):
            priority = int(priority)
        elif isinstance(priority, str) and priority.isdigit():
            priority = int(priority)
        else:
            priority = None

        data = {
            "ref_id": record.get("ref_id", ""),
            "name": name,
            "description": record.get("description", ""),
            "folder": domain,
            "status": record.get("status", "to_do"),
            "priority": priority,
            "csf_function": record.get("csf_function", "govern"),
            "eta": _parse_date(record.get("eta")),
            "expiry_date": _parse_date(record.get("expiry_date")),
            "link": record.get("link", ""),
            "effort": record.get("effort"),
        }

        progress = _read_progress(record)
        if progress is not None:
            data["progress_field"] = progress

        filtering_labels = _resolve_filtering_labels(record.get("filtering_labels"))
        if filtering_labels:
            data["filtering_labels"] = filtering_labels

        # Present-but-blank has to reach the serializer so UPDATE mode can clear it.
        unresolved: list[str] = []
        if "owner" in record:
            data["owner"] = _resolve_owners(record.get("owner"), unresolved)

        return data, _owner_warning(record, unresolved)


class SecurityExceptionRecordConsumer(RecordConsumer):
    """
    Consumer for importing SecurityException records.
    """

    SERIALIZER_CLASS = SecurityExceptionWriteSerializer
    SEVERITY_MAP: Final[dict[Optional[str], int]] = {
        None: -1,
        "undefined": -1,
        "info": 0,
        "informational": 0,
        "low": 1,
        "medium": 2,
        "high": 3,
        "critical": 4,
    }
    STATUS_MAP: Final[dict[str, str]] = {
        "draft": "draft",
        "in_review": "in_review",
        "in review": "in_review",
        "approved": "approved",
        "resolved": "resolved",
        "expired": "expired",
        "deprecated": "deprecated",
    }

    def create_context(self):
        return None, None

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name is not None:
            domain = self.folders_map.get(domain_name.lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        # Map severity
        record_severity = record.get("severity")
        if isinstance(record_severity, str):
            severity = self.SEVERITY_MAP.get(record_severity.lower().strip(), -1)
        else:
            severity = -1

        # Map status
        record_status = record.get("status")
        if isinstance(record_status, str):
            status_value = self.STATUS_MAP.get(record_status.lower().strip(), "draft")
        else:
            status_value = "draft"

        return {
            "ref_id": record.get("ref_id", ""),
            "name": name,
            "description": record.get("description", ""),
            "folder": domain,
            "severity": severity,
            "status": status_value,
            "expiration_date": _parse_date(record.get("expiration_date")),
            "observation": record.get("observation", ""),
        }, None


class IncidentRecordConsumer(RecordConsumer):
    """
    Consumer for importing Incident records.
    """

    SERIALIZER_CLASS = IncidentWriteSerializer
    SEVERITY_MAP: Final[dict[Optional[str], int]] = {
        None: 6,
        "undefined": 6,
        "unknown": 6,
        "critical": 1,
        "sev1": 1,
        "major": 2,
        "sev2": 2,
        "moderate": 3,
        "sev3": 3,
        "minor": 4,
        "sev4": 4,
        "low": 5,
        "sev5": 5,
    }
    STATUS_MAP: Final[dict[str, str]] = {
        "new": "new",
        "ongoing": "ongoing",
        "in progress": "ongoing",
        "in_progress": "ongoing",
        "resolved": "resolved",
        "closed": "closed",
        "dismissed": "dismissed",
    }
    DETECTION_MAP: Final[dict[str, str]] = {
        "internal": "internally_detected",
        "internally_detected": "internally_detected",
        "external": "externally_detected",
        "externally_detected": "externally_detected",
    }

    def create_context(self):
        return None, None

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name is not None:
            domain = self.folders_map.get(domain_name.lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        # Map severity
        record_severity = record.get("severity")
        if isinstance(record_severity, str):
            severity = self.SEVERITY_MAP.get(record_severity.lower().strip(), 6)
        elif isinstance(record_severity, int) and 1 <= record_severity <= 6:
            severity = record_severity
        else:
            severity = 6

        # Map status
        record_status = record.get("status")
        if isinstance(record_status, str):
            status_value = self.STATUS_MAP.get(record_status.lower().strip(), "new")
        else:
            status_value = "new"

        # Map detection
        record_detection = record.get("detection")
        if isinstance(record_detection, str):
            detection_value = self.DETECTION_MAP.get(
                record_detection.lower().strip(), "internally_detected"
            )
        else:
            detection_value = "internally_detected"

        data = {
            "ref_id": record.get("ref_id", ""),
            "name": name,
            "description": record.get("description", ""),
            "folder": domain,
            "severity": severity,
            "status": status_value,
            "detection": detection_value,
            "link": record.get("link", ""),
            "reported_at": _parse_datetime(record.get("reported_at")),
        }

        filtering_labels = _resolve_filtering_labels(record.get("filtering_labels"))
        if filtering_labels:
            data["filtering_labels"] = filtering_labels

        return data, None


class TaskTemplateRecordConsumer(RecordConsumer[None]):
    """Consumer for importing TaskTemplate records (with optional task-node fields)."""

    SERIALIZER_CLASS = TaskTemplateWriteSerializer

    TASK_STATUS_MAP: ClassVar[Mapping[str, str]] = MappingProxyType(
        {
            "pending": "pending",
            "in_progress": "in_progress",
            "in progress": "in_progress",
            "completed": "completed",
            "cancelled": "cancelled",
        }
    )

    # The prepared "schedule" dict is assembled from these columns; without this
    # mapping, UPDATE mode would look for a "schedule" column and never update it.
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "schedule": [
                "schedule_frequency",
                "schedule_interval",
                "schedule_days_of_week",
                "schedule_weeks_of_month",
                "schedule_months_of_year",
                "schedule_end_date",
                "schedule_occurrences",
                "schedule_overdue_behavior",
            ],
        }
    )

    _M2M_CLEARABLE: ClassVar[frozenset[str]] = frozenset(
        {
            "assigned_to",
            "assets",
            "applied_controls",
            "evidences",
            "compliance_assessments",
            "risk_assessments",
            "findings_assessment",
        }
    )

    def create_context(self):
        return None, None

    def _build_update_data(self, record: dict, record_data: dict) -> dict:
        update_data = super()._build_update_data(record, record_data)
        for key in self._M2M_CLEARABLE:
            if key in record_data and key in record:
                update_data[key] = record_data[key]
        return update_data

    def find_existing(self, record_data: dict) -> Optional[TaskTemplate]:
        folder_id = record_data.get("folder")
        ref_id = record_data.get("ref_id")
        if ref_id:
            existing = TaskTemplate.objects.filter(
                ref_id=ref_id, folder_id=folder_id
            ).first()
            if existing:
                return existing
        return TaskTemplate.objects.filter(
            name=record_data.get("name"), folder_id=folder_id
        ).first()

    @staticmethod
    def _resolve_actors(raw: str, unresolved: list[str]) -> list[UUID]:
        """Resolve comma/semicolon-separated user emails or team names to Actor IDs.

        Entries that cannot be matched are collected into ``unresolved`` and
        reported back as a row warning.
        """
        actor_ids = set()
        for entry in re.split(r"[|,;]", raw):
            entry = entry.strip()
            if not entry:
                continue
            actor = Actor.objects.filter(user__email__iexact=entry).first()
            if actor is None:
                actor = Actor.objects.filter(team__name__iexact=entry).first()
            if actor is not None:
                actor_ids.add(actor.id)
            else:
                unresolved.append(f"assigned_to '{entry}'")
                # Mask the value to avoid leaking PII (emails) into application logs.
                logger.warning(
                    "Task import: could not resolve assigned_to entry (masked: %s***); skipping.",
                    entry[:4],
                )
        return list(actor_ids)

    @staticmethod
    def _resolve_m2m_by_name(
        model: type[models.Model],
        raw: str,
        accessible_folder_ids: set,
        preferred_folder_id,
        unresolved: list[str],
    ) -> list[UUID]:
        """Resolve comma/pipe-separated names or ref_ids to model IDs.

        Lookups are scoped to the user's accessible folders; when several
        folders hold an object with the same name, an exact ref_id match wins,
        then the record's own folder. Assessments are also matched against
        their ``str()`` form, so versioned exports resolve back (currently
        only RiskAssessment renders ``"{name} - {version}"``; the other
        assessments export their plain name). Entries that cannot be matched
        are collected into ``unresolved`` and reported back as a row warning.
        """
        has_ref_id = any(f.name == "ref_id" for f in model._meta.fields)
        ids = set()
        for entry in re.split(r"[|,\n]", raw):
            entry = entry.strip()
            if not entry:
                continue
            name_query = Q(name__iexact=entry)
            if has_ref_id:
                name_query |= Q(ref_id=entry)
            candidates = list(
                model.objects.filter(name_query, folder_id__in=accessible_folder_ids)
            )
            obj = (
                next((c for c in candidates if c.ref_id == entry), None)
                if has_ref_id
                else None
            )
            if obj is None:
                obj = next(
                    (
                        c
                        for c in candidates
                        if str(c.folder_id) == str(preferred_folder_id)
                    ),
                    None,
                ) or (candidates[0] if candidates else None)
            if obj is None and issubclass(model, Assessment):
                # Assessments export as "{name} - {version}".
                name_part = entry.rsplit(" - ", 1)[0].strip()
                for candidate in model.objects.filter(
                    name__iexact=name_part, folder_id__in=accessible_folder_ids
                ):
                    if str(candidate) == entry:
                        obj = candidate
                        break
            if obj is not None:
                ids.add(obj.id)
            else:
                unresolved.append(f"{model._meta.model_name} '{entry}'")
                logger.warning(
                    "Task import: could not resolve %s '%s'; skipping.",
                    model._meta.model_name,
                    entry,
                )
        return list(ids)

    def _resolve_or_create_evidences(
        self, raw: str, accessible_folder_ids: set, folder_id
    ) -> list[UUID]:
        """Resolve evidence names to ids, creating the ones the domain lacks.

        An existing evidence wins, preferring the task's own folder so a name reused
        across domains binds locally; only when nothing matches is one created, in
        the task's folder.

        Creation is authorized here because it writes through the ORM, ahead of the
        task's own permission check: without it, `add_tasktemplate` alone would be
        enough to create evidence.
        """
        ids: list[UUID] = []
        folder = None
        for entry in re.split(r"[|,\n]", str(raw)):
            entry = entry.strip()
            if not entry:
                continue
            candidates = list(
                Evidence.objects.filter(
                    name__iexact=entry, folder_id__in=accessible_folder_ids
                )
            )
            evidence = next(
                (c for c in candidates if str(c.folder_id) == str(folder_id)), None
            ) or (candidates[0] if candidates else None)
            if evidence is None:
                if folder is None:
                    folder = Folder.objects.filter(id=folder_id).first()
                check_folder_add_permission(self.request.user, folder, Evidence)
                evidence = Evidence(name=entry, folder_id=folder_id)
                evidence.full_clean()
                evidence.save()
            if evidence.id not in ids:
                ids.append(evidence.id)
        return ids

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        folder_id = self.folder_id
        folder_name = record.get("folder")
        if folder_name:
            folder_id = self.folders_map.get(str(folder_name).lower(), self.folder_id)

        raw_recurrent = record.get("is_recurrent", "")
        if isinstance(raw_recurrent, bool):
            is_recurrent = raw_recurrent
        else:
            is_recurrent = str(raw_recurrent).strip().lower() in {"yes", "true", "1"}

        raw_enabled = record.get("enabled", "Yes")
        if isinstance(raw_enabled, bool):
            enabled = raw_enabled
        else:
            enabled = str(raw_enabled).strip().lower() not in {"no", "false", "0"}

        schedule = None
        freq = str(record.get("schedule_frequency") or "").strip().upper()
        interval_raw = record.get("schedule_interval")
        has_interval = str(interval_raw or "").strip() != ""
        if bool(freq) != has_interval:
            return {}, Error(
                record=record,
                error="schedule_frequency and schedule_interval must be provided together",
            )
        if freq and has_interval:
            try:
                interval = int(interval_raw)
            except ValueError, TypeError:
                return {}, Error(
                    record=record,
                    error=f"Invalid schedule_interval value: '{interval_raw}'",
                )
            schedule = {"frequency": freq, "interval": interval}
            for opt_key, col in [
                ("end_date", "schedule_end_date"),
                ("overdue_behavior", "schedule_overdue_behavior"),
                ("occurrences", "schedule_occurrences"),
            ]:
                raw_val = str(record.get(col) or "").strip()
                if raw_val:
                    if opt_key == "occurrences":
                        try:
                            schedule[opt_key] = int(raw_val)
                        except ValueError, TypeError:
                            return {}, Error(
                                record=record,
                                error=f"Invalid schedule_occurrences value: '{raw_val}'",
                            )
                    else:
                        schedule[opt_key] = raw_val
            for opt_key, col in [
                ("days_of_week", "schedule_days_of_week"),
                ("weeks_of_month", "schedule_weeks_of_month"),
                ("months_of_year", "schedule_months_of_year"),
            ]:
                raw_val = str(record.get(col) or "").strip()
                if raw_val:
                    try:
                        schedule[opt_key] = [
                            int(v.strip()) for v in raw_val.split(",") if v.strip()
                        ]
                    except ValueError, TypeError:
                        return {}, Error(
                            record=record,
                            error=f"Invalid {col} value: '{raw_val}' (expected comma-separated integers)",
                        )

        data: dict = {
            "ref_id": record.get("ref_id") or "",
            "name": name,
            "description": record.get("description") or "",
            "folder": folder_id,
            "is_recurrent": is_recurrent,
            "task_date": _parse_date(record.get("task_date")),
            "enabled": enabled,
            "link": record.get("link", ""),
        }
        if schedule is not None:
            data["schedule"] = schedule

        raw_status = str(record.get("status", "")).lower().strip()
        status = self.TASK_STATUS_MAP.get(raw_status)
        if status:
            data["status"] = status
        observation = record.get("observation")
        if observation:
            data["observation"] = str(observation)

        accessible_folder_ids = set(self.folders_map.values())
        if self.folder_id:
            accessible_folder_ids.add(self.folder_id)
        unresolved: list[str] = []

        assigned_raw = record.get("assigned_to") or ""
        data["assigned_to"] = (
            self._resolve_actors(assigned_raw, unresolved) if assigned_raw else []
        )

        for col_name, model in [
            ("assets", Asset),
            ("applied_controls", AppliedControl),
            ("compliance_assessments", ComplianceAssessment),
            ("risk_assessments", RiskAssessment),
            ("findings_assessment", FindingsAssessment),
        ]:
            raw = record.get(col_name) or ""
            data[col_name] = (
                self._resolve_m2m_by_name(
                    model, raw, accessible_folder_ids, folder_id, unresolved
                )
                if raw
                else []
            )

        # Expected evidence is a declaration, not a pre-existing artifact: naming one
        # the domain does not have yet creates it there rather than dropping the link.
        raw_evidences = record.get("evidences") or ""
        if raw_evidences:
            try:
                data["evidences"] = self._resolve_or_create_evidences(
                    raw_evidences, accessible_folder_ids, folder_id
                )
            except PermissionDenied:
                return {}, Error(
                    record=record,
                    error="Not allowed to create evidence in this domain",
                )
        else:
            data["evidences"] = []

        if unresolved:
            return data, Error(
                record=record,
                error="Unresolved linked records were skipped: "
                + "; ".join(unresolved),
                is_warning=True,
            )
        return data, None


class FolderRecordConsumer(RecordConsumer):
    """
    Consumer for importing Folder (domain) records.
    Supports stop/skip/update conflict management by name + parent_folder.
    """

    SERIALIZER_CLASS = FolderWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "parent_folder": ["domain"],
            "filtering_labels": ["filtering_labels", "labels", "étiquette", "label"],
        }
    )

    def create_context(self):
        return None, None

    @cached_property
    def may_add_labels(self) -> bool:
        # New labels are created in the root folder (FolderMixin's default).
        return RoleAssignment.is_access_allowed(
            user=self.request.user,
            perm=Permission.objects.get(codename="add_filteringlabel"),
            folder=Folder.get_root_folder(),
        )

    def _resolve_parent(self, record: dict) -> tuple[Optional[UUID], Optional[Error]]:
        """Resolve the `domain` column, a parent domain given by name."""
        domain_name = str(record.get("domain", "")).strip()
        if not domain_name:
            return Folder.get_root_folder().id, None

        # Names are not unique: a row exported with its internal_id keeps its
        # current parent while that parent's name is unchanged.
        internal_id = record.get("internal_id")
        if internal_id:
            try:
                current = (
                    Folder.objects.filter(id=internal_id)
                    .select_related("parent_folder")
                    .first()
                )
            except ValidationError, ValueError:
                current = None  # reported when the row is matched
            parent = current.parent_folder if current else None
            if parent and parent.name.lower() == domain_name.lower():
                return parent.id, None

        # The root counts too: files may name it instead of leaving `domain` blank.
        matching_folders = Folder.objects.filter(
            name__iexact=domain_name,
            content_type__in=[Folder.ContentType.DOMAIN, Folder.ContentType.ROOT],
        )
        count = matching_folders.count()
        if count == 0:
            return None, Error(
                record=record, error=f"Parent folder '{domain_name}' not found"
            )
        if count > 1:
            return None, Error(
                record=record,
                error=f"Multiple folders named '{domain_name}' found; please use a unique name",
            )
        return matching_folders.first().id, None

    def find_existing(self, record_data: dict) -> Optional[Folder]:
        name = record_data.get("name")
        if not name:
            return None
        query: dict = {"name__iexact": name}
        parent_folder = record_data.get("parent_folder")
        if parent_folder:
            query["parent_folder"] = parent_folder
        return Folder.objects.filter(**query).first()

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        # A domains export escapes formula-like cells; undo it so they round-trip.
        record = {key: unescape_excel_formula(value) for key, value in record.items()}
        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        parent_folder_id, error = self._resolve_parent(record)
        if error is not None:
            return {}, error

        data = {
            "ref_id": record.get("ref_id", ""),
            "name": name,
            "description": record.get("description", ""),
            "parent_folder": parent_folder_id,
        }

        raw_labels = (
            record.get("filtering_labels")
            or record.get("labels")
            or record.get("étiquette")
            or record.get("label")
        )
        label_names = _split_label_names(raw_labels)
        invalid_labels = _invalid_label_names(label_names)
        if invalid_labels:
            return {}, Error(
                record=record,
                error=f"Invalid labels {', '.join(invalid_labels)}: use only "
                "letters, digits, '_' or '-', 36 characters at most",
            )
        if label_names and not self.may_add_labels:
            existing = set(
                FilteringLabel.objects.filter(label__in=label_names).values_list(
                    "label", flat=True
                )
            )
            missing = sorted(label_names - existing)
            if missing:
                return {}, Error(
                    record=record,
                    error=f"You are not allowed to create labels: {', '.join(missing)}",
                )
        # Kept as names: missing labels are created only when the row is written.
        if label_names:
            data["filtering_labels"] = raw_labels

        raw_iam_groups = record.get("create_iam_groups")
        if not is_blank_cell(raw_iam_groups):
            create_iam_groups = _parse_bool_cell(raw_iam_groups, binary_only=True)
            if create_iam_groups is None:
                return {}, Error(
                    record=record,
                    error=f"Invalid create_iam_groups '{raw_iam_groups}': "
                    "use true or false",
                )
            data["create_iam_groups"] = create_iam_groups

        return data, None

    def after_write(self, instance: Folder, created: bool) -> None:
        # The API provisions IAM groups in FolderViewSet.perform_create, which the
        # import bypasses; on update, the serializer handles the flag change.
        if created:
            Folder.create_default_ug_and_ra(instance)

    @cached_property
    def viewable_label_ids(self) -> set:
        return set(
            RoleAssignment.get_viewable_object_ids(self.request.user, FilteringLabel)
        )

    def resolve_deferred(self, data: dict, instance=None) -> dict:
        if "filtering_labels" not in data:
            return data
        label_ids = _resolve_filtering_labels(data["filtering_labels"])
        if instance is not None:
            # The export only lists the labels the user may view: the cell cannot
            # mention the others, so it must not unlink them.
            label_ids += instance.filtering_labels.exclude(
                id__in=self.viewable_label_ids
            ).values_list("id", flat=True)
        return {**data, "filtering_labels": label_ids}


class VulnerabilityRecordConsumer(RecordConsumer[None]):
    """
    Consumer for importing Vulnerability records.
    """

    SERIALIZER_CLASS = VulnerabilityWriteSerializer
    SEVERITY_MAP: Final[dict[str, int]] = {
        "undefined": -1,
        "info": 0,
        "low": 1,
        "medium": 2,
        "high": 3,
        "critical": 4,
    }
    STATUS_MAP: Final[dict[str, str]] = {
        "undefined": "--",
        "potential": "potential",
        "exploitable": "exploitable",
        "mitigated": "mitigated",
        "fixed": "fixed",
        "not exploitable": "not_exploitable",
        "unaffected": "unaffected",
    }

    def create_context(self):
        return None, None

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        folder_id = self.folder_id

        raw_severity = record.get("severity")
        if isinstance(raw_severity, str):
            severity = self.SEVERITY_MAP.get(raw_severity.lower().strip(), -1)
        elif isinstance(raw_severity, int) and -1 <= raw_severity <= 4:
            severity = raw_severity
        else:
            severity = -1

        raw_status = record.get("status")
        if isinstance(raw_status, str):
            status = self.STATUS_MAP.get(raw_status.lower().strip(), "--")
        else:
            status = "--"

        applied_controls = []
        for token in re.split(r"[|,\n]", record.get("applied_controls") or ""):
            token = token.strip()
            if not token:
                continue
            candidates = list(
                AppliedControl.objects.filter(
                    Q(ref_id=token) | Q(name__iexact=token), folder_id=folder_id
                )
            )
            obj = next(
                (c for c in candidates if c.ref_id == token),
                candidates[0] if candidates else None,
            )
            if obj:
                applied_controls.append(obj.id)
            else:
                return {}, Error(
                    record=record,
                    error=f"No applied control with ref_id or name '{token}' found in folder",
                )

        assets = []
        for token in re.split(r"[|,\n]", record.get("assets") or ""):
            token = token.strip()
            if not token:
                continue
            candidates = list(
                Asset.objects.filter(
                    Q(ref_id=token) | Q(name__iexact=token), folder_id=folder_id
                )
            )
            obj = next(
                (c for c in candidates if c.ref_id == token),
                candidates[0] if candidates else None,
            )
            if obj:
                assets.append(obj.id)
            else:
                return {}, Error(
                    record=record,
                    error=f"No asset with ref_id or name '{token}' found in folder",
                )

        security_exceptions = []
        for token in re.split(r"[|,\n]", record.get("security_exceptions") or ""):
            token = token.strip()
            if not token:
                continue
            candidates = list(
                SecurityException.objects.filter(
                    Q(ref_id=token) | Q(name__iexact=token), folder_id=folder_id
                )
            )
            obj = next(
                (c for c in candidates if c.ref_id == token),
                candidates[0] if candidates else None,
            )
            if obj:
                security_exceptions.append(obj.id)
            else:
                return {}, Error(
                    record=record,
                    error=f"No security exception with ref_id or name '{token}' found in folder",
                )

        data = {
            "ref_id": record.get("ref_id", ""),
            "name": name,
            "description": record.get("description", ""),
            "observation": record.get("observation", ""),
            "status": status,
            "severity": severity,
            "folder": folder_id,
            "applied_controls": applied_controls,
            "assets": assets,
            "security_exceptions": security_exceptions,
        }

        detected_at = _parse_date(record.get("detected_at"))
        if detected_at:
            data["detected_at"] = detected_at

        due_date = _parse_date(record.get("due_date"))
        if due_date:
            data["due_date"] = due_date

        remediated_at = _parse_date(record.get("remediated_at"))
        if remediated_at:
            data["remediated_at"] = remediated_at

        filtering_labels = _resolve_filtering_labels(record.get("filtering_labels"))
        if filtering_labels:
            data["filtering_labels"] = filtering_labels

        # Present-but-blank still sets it, so UPDATE mode can clear the owners.
        unresolved: list[str] = []
        if "owner" in record:
            data["owner"] = _resolve_owners(record.get("owner"), unresolved)

        return data, _owner_warning(record, unresolved)


class ElementaryActionRecordConsumer(RecordConsumer):
    """
    Consumer for importing ElementaryAction records.
    Supports stop/skip/update conflict management by name + folder.
    """

    SERIALIZER_CLASS = ElementaryActionWriteSerializer
    ATTACK_STAGE_MAP: ClassVar[Mapping[str, int]] = MappingProxyType(
        {
            # English
            "know": 0,
            "reconnaissance": 0,
            "ebiosreconnaissance": 0,
            "enter": 1,
            "initial access": 1,
            "ebiosinitialaccess": 1,
            "discover": 2,
            "discovery": 2,
            "ebiosdiscovery": 2,
            "exploit": 3,
            "exploitation": 3,
            "ebiosexploitation": 3,
            # French
            "connaitre": 0,
            "connaître": 0,
            "pénétrer": 1,
            "penetrer": 1,
            "entrer": 1,
            "trouver": 2,
            "découvrir": 2,
            "decouvrir": 2,
            "exploiter": 3,
        }
    )
    ICON_MAP: ClassVar[Mapping[str, str]] = MappingProxyType(
        {
            icon.lower(): icon
            for icon in [
                "server",
                "computer",
                "cloud",
                "file",
                "diamond",
                "phone",
                "cube",
                "blocks",
                "shapes",
                "network",
                "database",
                "key",
                "search",
                "carrot",
                "money",
                "skull",
                "globe",
                "usb",
            ]
        }
    )

    def create_context(self):
        return None, None

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name:
            domain = self.folders_map.get(str(domain_name).lower(), self.folder_id)

        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        record_attack_stage = record.get("attack_stage")
        attack_stage = 0

        if record_attack_stage:
            attack_stage = self.ATTACK_STAGE_MAP.get(
                str(record_attack_stage).strip().lower(), 0
            )

        data: dict = {
            "name": name,
            "description": record.get("description", ""),
            "ref_id": record.get("ref_id", ""),
            "folder": domain,
            "attack_stage": attack_stage,
        }

        record_icon = record.get("icon")
        if record_icon:
            icon = self.ICON_MAP.get(str(record_icon).strip().lower())
            if icon is not None:
                data["icon"] = icon

        return data, None


def _clean_records(records: list[dict]) -> list[dict]:
    """The rows without the quote an export puts before a text like "=A1", and
    trimmed as they are when saved, so that they match the rows they created."""

    def clean(value):
        value = unescape_excel_formula(value)
        return value.strip() if isinstance(value, str) else value

    return [{key: clean(value) for key, value in row.items()} for row in records]
