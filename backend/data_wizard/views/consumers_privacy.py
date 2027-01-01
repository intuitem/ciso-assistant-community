from collections import defaultdict
from contextlib import suppress
from functools import cached_property
from types import MappingProxyType
from typing import Any, ClassVar, Mapping, Optional
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import transaction

from core.constants import PRIVACY_COUNTRY_CHOICES
from core.models import (
    AppliedControl,
    Asset,
    Evidence,
    Perimeter,
    RiskMatrix,
    Terminology,
)

from iam.models import RoleAssignment
from iam.utils import ViewableFilter
from privacy.models import (
    ART6_LAWFUL_BASIS_CHOICES,
    ART9_SPECIAL_CATEGORY_CONDITION_CHOICES,
    TRANSFER_MECHANISM_CHOICES,
    DataContractor,
    DataRecipient,
    DataSubject,
    PersonalData,
    Processing,
)
from privacy.serializers import (
    DataContractorWriteSerializer,
    DataRecipientWriteSerializer,
    DataSubjectWriteSerializer,
    DataTransferWriteSerializer,
    PersonalDataWriteSerializer,
    ProcessingWriteSerializer,
    PurposeWriteSerializer,
)
from resilience.models import (
    AssetAssessment,
    BusinessImpactAnalysis,
    EscalationThreshold,
)
from resilience.serializers import (
    AssetAssessmentWriteSerializer,
    BusinessImpactAnalysisWriteSerializer,
    EscalationThresholdWriteSerializer,
)
from tprm.models import Entity


from .consumers import _clean_records
from .helpers import (
    AssigneeNames,
    ConflictMode,
    Error,
    FolderScopeError,
    RecordConsumer,
    Result,
    ViewableNames,
    _bool_cell_or_false,
    _keep_unseen_links,
    _parse_bool_cell,
    _parse_date,
    _resolve_filtering_labels,
    _terminology_labels,
)


class ProcessingRecordConsumer(RecordConsumer):
    """
    Consumer for importing Processing (privacy) records.
    Supports stop/skip/update conflict management by name + folder.
    M2M fields (nature, assigned_to, filtering_labels) are resolved to IDs
    and passed directly to the serializer.
    """

    SERIALIZER_CLASS = ProcessingWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "nature": ["processing_nature"],
            "filtering_labels": ["labels"],
        }
    )
    _STATUS_KEYS: ClassVar[frozenset[str]] = frozenset(
        k for k, _ in Processing.STATUS_CHOICES
    )
    _STATUS_BY_DISPLAY: ClassVar[Mapping[str, str]] = MappingProxyType(
        {v.lower(): k for k, v in Processing.STATUS_CHOICES}
    )
    _ROLE_KEYS: ClassVar[frozenset[str]] = frozenset(
        k for k, _ in Processing.ROLE_CHOICES
    )
    _ROLE_BY_DISPLAY: ClassVar[Mapping[str, str]] = MappingProxyType(
        {v.lower(): k for k, v in Processing.ROLE_CHOICES}
    )

    def process_records(self, records: list[dict]) -> Result:
        return super().process_records(_clean_records(records))

    def _build_update_data(self, record: dict, record_data: dict) -> dict:
        update_data = super()._build_update_data(record, record_data)
        for field in ("assigned_to", "controllers"):
            if field not in update_data and field in record:
                update_data[field] = record_data.get(field, [])
        return update_data

    @cached_property
    def _viewable(self) -> ViewableFilter:
        return ViewableFilter(self.request.user)

    def resolve_deferred(self, data: dict, instance=None) -> dict:
        return _keep_unseen_links(
            data, instance, self._viewable, "assigned_to", "controllers"
        )

    @cached_property
    def entity_names(self) -> ViewableNames:
        return ViewableNames(self.request.user, Entity)

    @cached_property
    def assignee_names(self) -> AssigneeNames:
        return AssigneeNames(self.request.user)

    def _linked_processing(self, record: dict, data: dict) -> Optional[Processing]:
        """The processing the row stands for, whose links decide between namesakes."""
        existing = None
        with suppress(ValidationError, ValueError, FolderScopeError):
            if internal_id := record.get("internal_id"):
                existing = Processing.objects.filter(pk=internal_id).first()
            existing = existing or self.find_existing(data)
        if existing and RoleAssignment.is_object_readable(
            self.request.user, Processing, existing.pk
        ):
            return existing
        return None

    @cached_property
    def nature_index(self) -> dict[str, UUID]:
        terms = Terminology.objects.filter(
            field_path=Terminology.FieldPath.PROCESSING_NATURE
        )
        index: dict[str, UUID] = {}
        for term in terms:
            for label in _terminology_labels(term):
                index.setdefault(label, term.id)
        index.update({term.name.strip().lower(): term.id for term in terms})
        return index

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

        # Accept both raw key (e.g. "privacy_draft") and display label (e.g. "Draft")
        record_status_value = record.get("status", "")
        if record_status_value in self._STATUS_KEYS:
            status_value = record_status_value
        elif str(record_status_value).lower() in self._STATUS_BY_DISPLAY:
            status_value = self._STATUS_BY_DISPLAY[str(record_status_value).lower()]
        else:
            status_value = "privacy_draft"

        record_role_value = str(record.get("role") or "").strip()
        if not record_role_value:
            role_value = "privacy_controller"
        elif record_role_value in self._ROLE_KEYS:
            role_value = record_role_value
        elif record_role_value.lower() in self._ROLE_BY_DISPLAY:
            role_value = self._ROLE_BY_DISPLAY[record_role_value.lower()]
        else:
            return {}, Error(record=record, error=f"Unknown role: {record_role_value}")

        data = {
            "name": name,
            "description": record.get("description", ""),
            "ref_id": record.get("ref_id", ""),
            "folder": domain,
            "status": status_value,
            "role": role_value,
            "information_channel": record.get("information_channel", ""),
            "usage_channel": record.get("usage_channel", ""),
            "dpia_required": record.get("dpia_required", False),
            "dpia_reference": record.get("dpia_reference", ""),
        }

        # Resolve M2M: nature (by name or translated label)
        missing_natures = []
        record_processing_nature = record.get("processing_nature")
        if record_processing_nature:
            nature_names = [
                nature_name.strip()
                for nature_name in str(record_processing_nature).split(",")
                if nature_name.strip()
            ]
            missing_natures = [
                n for n in nature_names if n.lower() not in self.nature_index
            ]
            data["nature"] = list(
                dict.fromkeys(
                    self.nature_index[n.lower()]
                    for n in nature_names
                    if n.lower() in self.nature_index
                )
            )

        controller_names = self.entity_names.split(record.get("controllers"))
        assignees = record.get("assigned_to")
        existing = None
        if controller_names or assignees:
            existing = self._linked_processing(record, data)

        # Resolve M2M: controllers (by entity name)
        linked = set(
            existing.controllers.values_list("id", flat=True) if existing else ()
        )
        controllers, problems = self.entity_names.match_all(
            controller_names, domain, linked
        )
        if problems:
            missing = sorted(name for name, matches in problems.items() if not matches)
            ambiguous = sorted(name for name, matches in problems.items() if matches)
            reasons = [
                f"{reason} controllers: {', '.join(names)}"
                for reason, names in (
                    ("Unknown", missing),
                    ("Several objects match", ambiguous),
                )
                if names
            ]
            return {}, Error(
                record=record, error="; ".join(reasons), is_unresolved_reference=True
            )
        data["controllers"] = list(controllers)

        # Resolve M2M: assigned_to (by user email, team name or entity name → Actor)
        warnings = []
        if assignees:
            assigned = list(existing.assigned_to.all()) if existing else []
            linked = {actor.pk for actor in assigned}
            names = self.assignee_names.including(
                filter(self._viewable.allows, assigned)
            )
            actors, problems = names.match_all(names.split(assignees), domain, linked)
            if problems:
                # Any of the current assignees may be the one meant: keep them all
                actors |= linked
                warnings.append(
                    "assigned_to: no single user, team or entity found for "
                    + ", ".join(sorted(problems))
                )
            data["assigned_to"] = list(actors)

        # Resolve M2M: filtering_labels (by label name, create if missing)
        label_ids = _resolve_filtering_labels(record.get("labels"))
        if label_ids:
            data["filtering_labels"] = label_ids

        if missing_natures:
            warnings.append(f"Unknown processing nature: {', '.join(missing_natures)}")
        if warnings:
            return data, Error(
                record=record, error="; ".join(warnings), is_warning=True
            )
        return data, None


class ProcessingChildConsumerMixin:
    """Shared resolution logic for Processing sub-object consumers."""

    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {"processing": ["processing", "processing_name"]}
    )

    def create_context(self):
        return None, None

    def process_records(self, records: list[dict]) -> Result:
        return super().process_records(_clean_records(records))

    _parse_bool = staticmethod(_bool_cell_or_false)

    @staticmethod
    def _choice_key(value: object, choices) -> Optional[str]:
        if value in (None, ""):
            return None
        lowered = str(value).strip().lower()
        for key, label in choices:
            if lowered == str(key).lower() or lowered == str(label).lower():
                return key
        return None

    def _resolve_choice(
        self, record: dict, field_name: str, choices, default: str = ""
    ) -> tuple[Optional[str], Optional[Error]]:
        raw = record.get(field_name)
        if raw in (None, ""):
            return default, None
        key = self._choice_key(raw, choices)
        if key is None:
            return None, Error(record=record, error=f"Unknown {field_name} '{raw}'")
        return key, None

    def _accessible_processings(self):
        ids = getattr(self, "_accessible_processing_ids", None)
        if ids is None:
            ids = RoleAssignment.get_viewable_object_ids(self.request.user, Processing)
            self._accessible_processing_ids = ids
        return Processing.objects.filter(id__in=ids)

    def _resolve_processing(
        self, record: dict
    ) -> tuple[Optional[Processing], Optional[Error]]:
        value = record.get("processing") or record.get("processing_name")
        if not value:
            return None, Error(record=record, error="Processing is mandatory")

        try:
            processing = (
                self._accessible_processings().filter(id=UUID(str(value))).first()
            )
            if processing:
                return processing, None
        except ValueError, TypeError:
            # not a UUID; fall back to ref_id/name lookup
            pass

        queryset = self._accessible_processings()
        if self.folder_id:
            queryset = queryset.filter(folder_id=self.folder_id)
        processing = (
            queryset.filter(ref_id=value).first()
            or queryset.filter(name__iexact=str(value)).first()
        )
        if processing is None:
            return None, Error(record=record, error=f"Unknown processing '{value}'")
        return processing, None

    @cached_property
    def entity_names(self) -> ViewableNames:
        return ViewableNames(self.request.user, Entity)

    @cached_property
    def _viewable(self) -> ViewableFilter:
        return ViewableFilter(self.request.user)

    @cached_property
    def _claimed(self) -> set[UUID]:
        """Rows without a visible entity that a row of the file already stands for."""
        return set()

    def after_write(self, instance, created: bool) -> None:
        self._claimed.add(instance.pk)

    def _row_by_internal_id(self, record: dict):
        """The row that process_records will update for this internal_id, if any."""
        model = self.SERIALIZER_CLASS.Meta.model
        try:
            row = model.objects.filter(pk=record.get("internal_id") or None).first()
        except ValidationError, ValueError:
            return None
        if row and RoleAssignment.is_object_readable(self.request.user, model, row.pk):
            return row
        return None

    def _rows_without_entity(self, name: Any, **identity) -> list:
        """The existing rows a blank entity can stand for: those of that name that
        have none, or one the user cannot view, which an export leaves blank."""
        rows = [
            row
            for row in self.SERIALIZER_CLASS.Meta.model.objects.filter(
                **identity
            ).select_related("entity")
            if row.pk not in self._claimed
            and (row.entity is None or not self._viewable.allows(row.entity))
        ]
        name = str(name or "").strip().casefold()
        return [row for row in rows if (row.name or "").strip().casefold() == name]

    def _resolve_entity(
        self, record: dict, processing: Processing, **identity
    ) -> tuple[Optional[UUID], Optional[Error]]:
        """*identity* holds the other fields that tell the processing's rows apart."""
        value = record.get("entity")
        row = self._row_by_internal_id(record)
        model = self.SERIALIZER_CLASS.Meta.model
        siblings = model.objects.filter(processing=processing, **identity)
        if value in (None, ""):
            if row is not None:
                return None, None
            rows = self._rows_without_entity(
                record.get("name"), processing=processing, **identity
            )
            if len(rows) > 1 and self.on_conflict == ConflictMode.UPDATE:
                return None, Error(
                    record=record,
                    error="Entity is blank and several existing rows match",
                )
            if not rows and siblings.exists():
                # The model would refuse it. An export leaves out the entities its
                # reader cannot view, which must not cost the rest of the file.
                return None, Error(
                    record=record,
                    error="Entity is blank and the processing already has a row "
                    f"with the same {' and '.join(identity)}",
                    is_unresolved_reference=True,
                )
            return None, None

        try:
            entity_id = UUID(str(value))
        except ValueError:
            # not a UUID; look the name up
            pass
        else:
            if entity_id in self.entity_names.ids:
                return entity_id, None

        # The entity a matching row already names is kept, so that importing a file
        # twice finds the same rows.
        linked = (
            {row.entity_id}
            if row
            else set(siblings.values_list("entity_id", flat=True))
        )
        entity_id, reason = self.entity_names.resolve(
            value, "entity", processing.folder_id, linked
        )
        if reason:
            return None, Error(
                record=record, error=reason, is_unresolved_reference=True
            )
        return entity_id, None

    def find_existing(self, record_data: dict):
        model_class = self.SERIALIZER_CLASS.Meta.model
        processing_id = record_data.get("processing")
        if not processing_id:
            return None
        query = {"processing_id": processing_id}
        for field_name in model_class.fields_to_check:
            if field_name == "processing":
                continue
            value = record_data.get(field_name)
            if value in (None, ""):
                continue
            if isinstance(value, str):
                query[f"{field_name}__iexact"] = value
            else:
                query[field_name] = value
        if len(query) == 1:
            return None
        if "entity" in model_class.fields_to_check and not record_data.get("entity"):
            rows = self._rows_without_entity(record_data.get("name"), **query)
            if not rows:
                return None
            self._claimed.add(rows[0].pk)
            return rows[0]
        return model_class.objects.filter(**query).first()


class PurposeRecordConsumer(ProcessingChildConsumerMixin, RecordConsumer):
    SERIALIZER_CLASS = PurposeWriteSerializer

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        processing, error = self._resolve_processing(record)
        if error:
            return {}, error

        legal_basis, error = self._resolve_choice(
            record, "legal_basis", ART6_LAWFUL_BASIS_CHOICES, default="privacy_consent"
        )
        if error:
            return {}, error

        article_9_condition, error = self._resolve_choice(
            record, "article_9_condition", ART9_SPECIAL_CATEGORY_CONDITION_CHOICES
        )
        if error:
            return {}, error

        data = {
            "name": record.get("name", ""),
            "description": record.get("description", ""),
            "processing": processing.id,
            "legal_basis": legal_basis,
        }
        if article_9_condition:
            data["article_9_condition"] = article_9_condition
        # Absent, blank or unreadable leaves the stored value alone on update.
        if (is_main := _parse_bool_cell(record.get("is_main"))) is not None:
            data["is_main"] = is_main
        return data, None


class PersonalDataRecordConsumer(ProcessingChildConsumerMixin, RecordConsumer):
    SERIALIZER_CLASS = PersonalDataWriteSerializer

    def resolve_deferred(self, data: dict, instance=None) -> dict:
        return _keep_unseen_links(data, instance, self._viewable, "assets")

    @cached_property
    def asset_names(self) -> ViewableNames:
        return ViewableNames(self.request.user, Asset)

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        processing, error = self._resolve_processing(record)
        if error:
            return {}, error

        category_value = record.get("category")
        if category_value in (None, ""):
            return {}, Error(record=record, error="Category is mandatory")
        category = Terminology.objects.filter(
            field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY,
            name__iexact=str(category_value).strip(),
        ).first()
        if category is None:
            return {}, Error(
                record=record,
                error=f"Unknown personal data category '{category_value}'",
                is_unresolved_reference=True,
            )

        deletion_policy, error = self._resolve_choice(
            record, "deletion_policy", PersonalData.DELETION_POLICY_CHOICES
        )
        if error:
            return {}, error

        data = {
            "name": record.get("name", ""),
            "description": record.get("description", ""),
            "processing": processing.id,
            "category": category.id,
            "retention": record.get("retention", ""),
            "deletion_policy": deletion_policy,
            "is_sensitive": self._parse_bool(record.get("is_sensitive")),
        }

        asset_names = record.get("assets")
        if asset_names:
            existing = self._row_by_internal_id(record) or self.find_existing(data)
            linked = (
                set(existing.assets.values_list("id", flat=True)) if existing else set()
            )
            assets, problems = self.asset_names.match_all(
                self.asset_names.split(asset_names), processing.folder_id, linked
            )
            for name, matches in problems.items():
                reason = self.asset_names.reason(matches, name, "asset")
                return {}, Error(
                    record=record, error=reason, is_unresolved_reference=True
                )
            data["assets"] = list(assets)

        return data, None


class DataSubjectRecordConsumer(ProcessingChildConsumerMixin, RecordConsumer):
    SERIALIZER_CLASS = DataSubjectWriteSerializer

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        processing, error = self._resolve_processing(record)
        if error:
            return {}, error

        category = self._choice_key(
            record.get("category"), DataSubject.CATEGORY_CHOICES
        )
        if category is None:
            return {}, Error(
                record=record,
                error=f"Unknown data subject category '{record.get('category')}'",
            )

        return {
            "name": record.get("name", ""),
            "description": record.get("description", ""),
            "processing": processing.id,
            "category": category,
        }, None


class DataRecipientRecordConsumer(ProcessingChildConsumerMixin, RecordConsumer):
    SERIALIZER_CLASS = DataRecipientWriteSerializer

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        processing, error = self._resolve_processing(record)
        if error:
            return {}, error

        category = self._choice_key(
            record.get("category"), DataRecipient.CATEGORY_CHOICES
        )
        if category is None:
            return {}, Error(
                record=record,
                error=f"Unknown data recipient category '{record.get('category')}'",
            )

        return {
            "name": record.get("name", ""),
            "description": record.get("description", ""),
            "processing": processing.id,
            "category": category,
        }, None


class DataContractorRecordConsumer(ProcessingChildConsumerMixin, RecordConsumer):
    SERIALIZER_CLASS = DataContractorWriteSerializer

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        processing, error = self._resolve_processing(record)
        if error:
            return {}, error

        relationship_type = self._choice_key(
            record.get("relationship_type"), DataContractor.RELATIONSHIP_TYPE_CHOICES
        )
        if relationship_type is None:
            return {}, Error(
                record=record,
                error=f"Unknown relationship type '{record.get('relationship_type')}'",
            )

        country = self._choice_key(record.get("country"), PRIVACY_COUNTRY_CHOICES)
        if country is None:
            return {}, Error(
                record=record, error=f"Unknown country '{record.get('country')}'"
            )

        entity_id, error = self._resolve_entity(
            record, processing, relationship_type=relationship_type
        )
        if error:
            return {}, error

        data = {
            "name": record.get("name", ""),
            "description": record.get("description", ""),
            "processing": processing.id,
            "relationship_type": relationship_type,
            "country": country,
            "documentation_link": record.get("documentation_link", ""),
        }
        if entity_id:
            data["entity"] = entity_id
        return data, None


class DataTransferRecordConsumer(ProcessingChildConsumerMixin, RecordConsumer):
    SERIALIZER_CLASS = DataTransferWriteSerializer

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        processing, error = self._resolve_processing(record)
        if error:
            return {}, error

        country = self._choice_key(record.get("country"), PRIVACY_COUNTRY_CHOICES)
        if country is None:
            return {}, Error(
                record=record, error=f"Unknown country '{record.get('country')}'"
            )

        entity_id, error = self._resolve_entity(record, processing, country=country)
        if error:
            return {}, error

        transfer_mechanism, error = self._resolve_choice(
            record, "transfer_mechanism", TRANSFER_MECHANISM_CHOICES
        )
        if error:
            return {}, error

        data = {
            "name": record.get("name", ""),
            "description": record.get("description", ""),
            "processing": processing.id,
            "country": country,
            "transfer_mechanism": transfer_mechanism,
            "guarantees": record.get("guarantees", ""),
            "documentation_link": record.get("documentation_link", ""),
        }
        if entity_id:
            data["entity"] = entity_id
        return data, None


class ProcessingLinkConsumer(ProcessingChildConsumerMixin, RecordConsumer):
    """Links the existing objects a sheet names to the processing.

    Only objects the user can view are candidates. Nothing is created and nothing
    is unlinked. A name that cannot be resolved fails its row without stopping the
    file, whatever the conflict mode: the rest of the workbook does not depend on it.
    """

    SERIALIZER_CLASS = ProcessingWriteSerializer
    LINK_FIELD: ClassVar[str]
    LINK_LABEL: ClassVar[str]

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        raise NotImplementedError("Rows are linked together by process_records")

    def _resolve_link(
        self, record: dict, folder_id: UUID, linked: set[UUID], claimed: set[UUID]
    ) -> tuple[Optional[UUID], Optional[str]]:
        """The object a row names, or None when earlier rows claimed every match."""
        name = record.get("name", "")
        if not self._names.clean(name):
            return None, "Name field is mandatory"
        ref_id = self._names.clean(record.get("ref_id"))
        matches = self._names.match(name, folder_id, linked, claimed, ref_id)
        if len(matches) == 1 or (matches and matches <= linked):
            return min(matches), None
        if not matches and self._names.match(name, folder_id, ref_id=ref_id):
            return None, None
        return None, self._names.reason(matches, name, self.LINK_LABEL, ref_id)

    def _refusal(self, processing: Processing) -> Optional[str]:
        """Why *processing* cannot hold these links, or None."""
        return None

    def process_records(self, records: list[dict]) -> Result:
        results = Result()
        rows_by_processing: dict[Processing, list[dict]] = defaultdict(list)
        for record in records:
            processing, error = self._resolve_processing(record)
            if error is not None:
                results.add_error(error)
            else:
                rows_by_processing[processing].append(record)

        for processing, rows in rows_by_processing.items():
            # Matched, checked and saved on the locked row: the one resolved above
            # may have been edited or moved since, and saving it would undo that.
            with transaction.atomic():
                current = (
                    Processing.objects.select_for_update()
                    .filter(pk=processing.pk)
                    .first()
                )
                if current is None:
                    for record in rows:
                        results.add_error(
                            Error(record=record, error="Unknown processing")
                        )
                    continue
                self._link_rows(current, rows, results)
        return results

    def after_write(self, instance, created: bool) -> None:
        # Added, not set: other writers add links without locking the processing
        getattr(instance, self.LINK_FIELD).add(*self._links_to_add)

    def _link_rows(
        self, processing: Processing, rows: list[dict], results: Result
    ) -> None:
        if refusal := self._refusal(processing):
            for record in rows:
                results.add_error(Error(record=record, error=refusal))
            return

        # Read again for each processing: the links added skip the serializer's check
        model = Processing._meta.get_field(self.LINK_FIELD).related_model
        self._names = ViewableNames(self.request.user, model)
        linked = set(getattr(processing, self.LINK_FIELD).values_list("id", flat=True))
        claimed: set[UUID] = set()
        new_links: dict[UUID, dict] = {}
        # Rows with a ref_id first: they leave fewer namesakes to the others
        for record in sorted(rows, key=lambda row: not row.get("ref_id")):
            pk, reason = self._resolve_link(
                record, processing.folder_id, linked, claimed
            )
            if reason:
                results.add_error(Error(record=record, error=reason))
                continue
            if pk is None or pk in linked:
                results.add_skipped()
            else:
                new_links[pk] = record
            if pk is not None:
                claimed.add(pk)
        if not new_links:
            return

        self._links_to_add = list(new_links)
        error = self._write_record({}, instance=processing)
        for record in new_links.values():
            if error:
                results.add_error(Error(record=record, error=error))
            else:
                results.add_created()


class ProcessingControllerLinkConsumer(ProcessingLinkConsumer):
    LINK_FIELD = "controllers"
    LINK_LABEL = "controller"

    def _refusal(self, processing: Processing) -> Optional[str]:
        # The serializer empties the field for this role
        if processing.role == "privacy_controller":
            return "Only joint controllers and processors have linked controllers"
        return None


class ProcessingSecurityMeasureLinkConsumer(ProcessingLinkConsumer):
    LINK_FIELD = "associated_controls"
    LINK_LABEL = "applied control"


PROCESSING_CHILD_SHEETS = {
    "controllers": ("controllers", ProcessingControllerLinkConsumer),
    "security measures": ("security_measures", ProcessingSecurityMeasureLinkConsumer),
    "purposes": ("purposes", PurposeRecordConsumer),
    "personal data": ("personal_data", PersonalDataRecordConsumer),
    "data subjects": ("data_subjects", DataSubjectRecordConsumer),
    "data recipients": ("data_recipients", DataRecipientRecordConsumer),
    "contractors": ("contractors", DataContractorRecordConsumer),
    "transfers": ("transfers", DataTransferRecordConsumer),
}


class BusinessImpactAnalysisRecordConsumer(RecordConsumer):
    SERIALIZER_CLASS = BusinessImpactAnalysisWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "perimeter": ["perimeter", "perimeter_ref_id", "perimeter_name"],
            "risk_matrix": [
                "risk_matrix",
                "risk_matrix_ref_id",
                "risk_matrix_name",
                "matrix",
            ],
            "bia": ["bia", "bia_name"],
        }
    )

    def create_context(self):
        return None, None

    def _resolve_perimeter(
        self, record: dict
    ) -> tuple[Optional[Perimeter], Optional[Error]]:
        perimeter_value = (
            record.get("perimeter")
            or record.get("perimeter_ref_id")
            or record.get("perimeter_name")
        )

        if perimeter_value:
            try:
                perimeter_uuid = UUID(str(perimeter_value))
                perimeter = (
                    self._viewable_objects(Perimeter).filter(id=perimeter_uuid).first()
                )
                if perimeter:
                    return perimeter, None
            except ValueError, TypeError:
                pass

            perimeter = (
                self._viewable_objects(Perimeter).filter(ref_id=perimeter_value).first()
            )
            if perimeter is None:
                perimeter = (
                    self._viewable_objects(Perimeter)
                    .filter(name__iexact=perimeter_value)
                    .first()
                )

            if perimeter is None:
                return None, Error(
                    record=record,
                    error=f"Unknown perimeter '{perimeter_value}'",
                )

            return perimeter, None

        if self.perimeter_id:
            perimeter = (
                self._viewable_objects(Perimeter).filter(id=self.perimeter_id).first()
            )
            if perimeter is None:
                return None, Error(
                    record=record,
                    error=f"Perimeter with ID '{self.perimeter_id}' does not exist",
                )
            return perimeter, None

        return None, None

    def _resolve_risk_matrix(
        self, record: dict
    ) -> tuple[Optional[RiskMatrix], Optional[Error]]:
        # Form-selected matrix takes priority over whatever is in the file.
        if self.matrix_id:
            risk_matrix = (
                self._viewable_objects(RiskMatrix).filter(id=self.matrix_id).first()
            )
            if risk_matrix is None:
                return None, Error(
                    record=record,
                    error=f"Risk matrix with ID '{self.matrix_id}' does not exist",
                )
            return risk_matrix, None

        matrix_value = (
            record.get("risk_matrix")
            or record.get("risk_matrix_ref_id")
            or record.get("risk_matrix_name")
            or record.get("matrix")
        )

        if matrix_value:
            try:
                matrix_uuid = UUID(str(matrix_value))
                risk_matrix = (
                    self._viewable_objects(RiskMatrix).filter(id=matrix_uuid).first()
                )
                if risk_matrix:
                    return risk_matrix, None
            except ValueError, TypeError:
                pass

            risk_matrix = (
                self._viewable_objects(RiskMatrix).filter(ref_id=matrix_value).first()
            )
            if risk_matrix is None:
                risk_matrix = (
                    self._viewable_objects(RiskMatrix)
                    .filter(name__iexact=matrix_value)
                    .first()
                )

            if risk_matrix is None:
                return None, Error(
                    record=record,
                    error=f"Unknown risk matrix '{matrix_value}'",
                )

            return risk_matrix, None

        return None, Error(record=record, error="Risk matrix is mandatory")

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        name = record.get("name")
        if not name:
            return {}, Error(record=record, error="Name field is mandatory")

        perimeter, error = self._resolve_perimeter(record)
        if error is not None:
            return {}, error

        risk_matrix, error = self._resolve_risk_matrix(record)
        if error is not None:
            return {}, error

        domain = self.folder_id
        domain_name = record.get("domain")
        if domain_name is not None:
            domain = self.folders_map.get(domain_name.lower(), self.folder_id)

        if perimeter is not None:
            domain = perimeter.folder.id

        if not domain:
            return {}, Error(record=record, error="Folder is mandatory")

        return {
            "name": name,
            "description": record.get("description", ""),
            "perimeter": perimeter.id if perimeter else None,
            "risk_matrix": risk_matrix.id,
            "folder": domain,
            "version": record.get("version", "1.0"),
            "status": record.get("status", "planned"),
            "observation": record.get("observation", ""),
            "eta": _parse_date(record.get("eta")),
            "due_date": _parse_date(record.get("due_date")),
        }, None


class AssetAssessmentRecordConsumer(RecordConsumer):
    SERIALIZER_CLASS = AssetAssessmentWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "bia": ["bia", "bia_name"],
            "asset": ["asset", "asset_ref_id", "asset_name"],
        }
    )

    def create_context(self):
        return None, None

    @staticmethod
    def _split_values(value: object) -> list[str]:
        if isinstance(value, list):
            return [str(v).strip() for v in value if str(v).strip()]
        if isinstance(value, str):
            return [v.strip() for v in value.split(",") if v.strip()]
        return []

    _parse_bool = staticmethod(_bool_cell_or_false)

    def _resolve_bia(
        self, record: dict
    ) -> tuple[Optional[BusinessImpactAnalysis], Optional[Error]]:
        bia_value = record.get("bia") or record.get("bia_name")

        if not bia_value:
            return None, Error(record=record, error="BIA is mandatory")

        try:
            bia_uuid = UUID(str(bia_value))
            bia = (
                self._viewable_objects(BusinessImpactAnalysis)
                .filter(id=bia_uuid)
                .first()
            )
            if bia:
                return bia, None
        except ValueError, TypeError:
            pass

        bia = (
            self._viewable_objects(BusinessImpactAnalysis)
            .filter(name__iexact=bia_value)
            .first()
        )

        if bia is None:
            return None, Error(record=record, error=f"Unknown BIA '{bia_value}'")

        return bia, None

    def _resolve_asset(self, record: dict) -> tuple[Optional[Asset], Optional[Error]]:
        asset_value = (
            record.get("asset")
            or record.get("asset_ref_id")
            or record.get("asset_name")
        )

        if not asset_value:
            return None, Error(record=record, error="Asset is mandatory")

        try:
            asset_uuid = UUID(str(asset_value))
            asset = self._viewable_objects(Asset).filter(id=asset_uuid).first()
            if asset:
                return asset, None
        except ValueError, TypeError:
            pass

        asset = self._viewable_objects(Asset).filter(ref_id=asset_value).first()
        if asset is None:
            asset = (
                self._viewable_objects(Asset).filter(name__iexact=asset_value).first()
            )

        if asset is None:
            return None, Error(record=record, error=f"Unknown asset '{asset_value}'")

        return asset, None

    def _resolve_assets_list(
        self, values: object, record: dict
    ) -> tuple[list[UUID], Optional[Error]]:
        items = self._split_values(values)
        if not items:
            return [], None
        resolved = []
        for item in items:
            asset, error = self._resolve_asset({**record, "asset": item})
            if error:
                return [], error
            resolved.append(asset.id)
        return resolved, None

    def _resolve_applied_controls_list(
        self, values: object, record: dict
    ) -> tuple[list[UUID], Optional[Error]]:
        items = self._split_values(values)
        if not items:
            return [], None
        resolved = []
        for item in items:
            try:
                control_uuid = UUID(str(item))
                control = (
                    self._viewable_objects(AppliedControl)
                    .filter(id=control_uuid)
                    .first()
                )
            except ValueError, TypeError:
                control = None

            if control is None:
                control = (
                    self._viewable_objects(AppliedControl).filter(ref_id=item).first()
                )
            if control is None:
                control = (
                    self._viewable_objects(AppliedControl)
                    .filter(name__iexact=item)
                    .first()
                )
            if control is None:
                return [], Error(
                    record=record,
                    error=f"Unknown applied control '{item}'",
                )
            resolved.append(control.id)
        return resolved, None

    def _resolve_evidences_list(
        self, values: object, record: dict
    ) -> tuple[list[UUID], Optional[Error]]:
        items = self._split_values(values)
        if not items:
            return [], None
        resolved = []
        for item in items:
            try:
                evidence_uuid = UUID(str(item))
                evidence = (
                    self._viewable_objects(Evidence).filter(id=evidence_uuid).first()
                )
            except ValueError, TypeError:
                evidence = None

            if evidence is None:
                evidence = (
                    self._viewable_objects(Evidence).filter(name__iexact=item).first()
                )
            if evidence is None:
                return [], Error(
                    record=record,
                    error=f"Unknown evidence '{item}'",
                )
            resolved.append(evidence.id)
        return resolved, None

    def find_existing(self, record_data: dict) -> Optional[AssetAssessment]:
        bia_id = record_data.get("bia")
        asset_id = record_data.get("asset")
        if not bia_id or not asset_id:
            return None
        return AssetAssessment.objects.filter(bia_id=bia_id, asset_id=asset_id).first()

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        bia, error = self._resolve_bia(record)
        if error:
            return {}, error

        asset, error = self._resolve_asset(record)
        if error:
            return {}, error

        dependencies, error = self._resolve_assets_list(
            record.get("dependencies"), record
        )
        if error:
            return {}, error

        associated_controls, error = self._resolve_applied_controls_list(
            record.get("associated_controls"), record
        )
        if error:
            return {}, error

        evidences, error = self._resolve_evidences_list(record.get("evidences"), record)
        if error:
            return {}, error

        return {
            "bia": bia.id,
            "asset": asset.id,
            "folder": bia.folder_id,
            "recovery_documented": self._parse_bool(record.get("recovery_documented")),
            "recovery_tested": self._parse_bool(record.get("recovery_tested")),
            "recovery_targets_met": self._parse_bool(
                record.get("recovery_targets_met")
            ),
            "dependencies": dependencies,
            "associated_controls": associated_controls,
            "evidences": evidences,
            "observation": record.get("observation", ""),
        }, None


class EscalationThresholdRecordConsumer(RecordConsumer):
    SERIALIZER_CLASS = EscalationThresholdWriteSerializer
    SOURCE_KEY_MAP: ClassVar[Mapping[str, list[str]]] = MappingProxyType(
        {
            "bia": ["bia", "bia_name"],
            "asset": ["asset", "asset_ref_id", "asset_name"],
            "asset_assessment": ["asset_assessment"],
        }
    )

    def create_context(self):
        return None, None

    def _resolve_bia(
        self, record: dict
    ) -> tuple[Optional[BusinessImpactAnalysis], Optional[Error]]:
        bia_value = record.get("bia") or record.get("bia_name")

        if not bia_value:
            return None, Error(record=record, error="BIA is mandatory")

        try:
            bia_uuid = UUID(str(bia_value))
            bia = (
                self._viewable_objects(BusinessImpactAnalysis)
                .filter(id=bia_uuid)
                .first()
            )
            if bia:
                return bia, None
        except ValueError, TypeError:
            pass

        bia = (
            self._viewable_objects(BusinessImpactAnalysis)
            .filter(name__iexact=bia_value)
            .first()
        )

        if bia is None:
            return None, Error(record=record, error=f"Unknown BIA '{bia_value}'")

        return bia, None

    def _resolve_asset(self, record: dict) -> tuple[Optional[Asset], Optional[Error]]:
        asset_value = (
            record.get("asset")
            or record.get("asset_ref_id")
            or record.get("asset_name")
        )

        if not asset_value:
            return None, Error(record=record, error="Asset is mandatory")

        try:
            asset_uuid = UUID(str(asset_value))
            asset = self._viewable_objects(Asset).filter(id=asset_uuid).first()
            if asset:
                return asset, None
        except ValueError, TypeError:
            pass

        asset = self._viewable_objects(Asset).filter(ref_id=asset_value).first()
        if asset is None:
            asset = (
                self._viewable_objects(Asset).filter(name__iexact=asset_value).first()
            )

        if asset is None:
            return None, Error(record=record, error=f"Unknown asset '{asset_value}'")

        return asset, None

    def _resolve_asset_assessment(
        self, record: dict
    ) -> tuple[Optional[AssetAssessment], Optional[Error]]:
        asset_assessment_value = record.get("asset_assessment")

        if asset_assessment_value:
            try:
                assessment_uuid = UUID(str(asset_assessment_value))
                assessment = (
                    self._viewable_objects(AssetAssessment)
                    .filter(id=assessment_uuid)
                    .first()
                )
                if assessment:
                    return assessment, None
            except ValueError, TypeError:
                pass

        bia, error = self._resolve_bia(record)
        if error:
            return None, error

        asset, error = self._resolve_asset(record)
        if error:
            return None, error

        assessment = AssetAssessment.objects.filter(bia=bia, asset=asset).first()
        return assessment or AssetAssessment(
            bia=bia, asset=asset, folder=bia.folder
        ), None

    def resolve_deferred(self, data: dict, instance=None) -> dict:
        if not (new_assessment := data.get("new_assessment")):
            return data
        serializer = AssetAssessmentWriteSerializer(
            data=new_assessment, context={"request": self.request}
        )
        serializer.is_valid(raise_exception=True)
        return {**data, "asset_assessment": serializer.save().id}

    def _resolve_qualifications(
        self, value: object, record: dict
    ) -> tuple[list[UUID], Optional[Error]]:
        items = AssetAssessmentRecordConsumer._split_values(value)
        if not items:
            return [], None

        resolved = []
        for item in items:
            qualification = Terminology.objects.filter(
                field_path=Terminology.FieldPath.QUALIFICATIONS,
                name__iexact=item,
                is_visible=True,
            ).first()
            if qualification is None:
                qualification = Terminology.objects.filter(
                    field_path=Terminology.FieldPath.QUALIFICATIONS,
                    ref_id=item,
                ).first()
            if qualification is None:
                return [], Error(
                    record=record,
                    error=f"Unknown qualification '{item}'",
                )
            resolved.append(qualification.id)
        return resolved, None

    def find_existing(self, record_data: dict) -> Optional[EscalationThreshold]:
        asset_assessment_id = record_data.get("asset_assessment")
        point_in_time = record_data.get("point_in_time")
        if not asset_assessment_id or point_in_time is None:
            return None
        return EscalationThreshold.objects.filter(
            asset_assessment_id=asset_assessment_id, point_in_time=point_in_time
        ).first()

    def prepare_create(
        self, record: dict, context: None
    ) -> tuple[dict, Optional[Error]]:
        asset_assessment, error = self._resolve_asset_assessment(record)
        if error:
            return {}, error

        point_in_time = record.get("point_in_time")
        if point_in_time in (None, ""):
            return {}, Error(record=record, error="point_in_time is mandatory")
        try:
            point_in_time = int(float(point_in_time))
        except ValueError, TypeError:
            return {}, Error(
                record=record,
                error=f"Invalid point_in_time '{point_in_time}'",
            )

        quali_impact = record.get("quali_impact")
        if quali_impact in (None, ""):
            quali_impact_value = -1
        else:
            try:
                quali_impact_value = int(float(quali_impact))
            except ValueError, TypeError:
                return {}, Error(
                    record=record,
                    error=f"Invalid quali_impact '{quali_impact}'",
                )

        if quali_impact_value != -1:
            risk_matrix = asset_assessment.bia.risk_matrix
            impacts = risk_matrix.impact if risk_matrix else []
            n_impacts = len(impacts)
            if n_impacts > 0 and not (0 <= quali_impact_value < n_impacts):
                return {}, Error(
                    record=record,
                    error=(
                        f"quali_impact {quali_impact_value} is out of range "
                        f"[0, {n_impacts - 1}] for matrix '{risk_matrix.name}'"
                    ),
                )

        quanti_impact = record.get("quanti_impact")
        if quanti_impact in (None, ""):
            quanti_impact_value = 0
        else:
            try:
                quanti_impact_value = float(quanti_impact)
            except ValueError, TypeError:
                return {}, Error(
                    record=record,
                    error=f"Invalid quanti_impact '{quanti_impact}'",
                )

        qualifications, error = self._resolve_qualifications(
            record.get("qualifications"), record
        )
        if error:
            return {}, error

        return {
            "asset_assessment": asset_assessment.id,
            "new_assessment": {
                "bia": asset_assessment.bia_id,
                "asset": asset_assessment.asset_id,
                "folder": asset_assessment.folder_id,
            }
            if asset_assessment._state.adding
            else None,
            "folder": asset_assessment.bia.folder_id,
            "point_in_time": point_in_time,
            "quali_impact": quali_impact_value,
            "quanti_impact": quanti_impact_value,
            "quanti_impact_unit": record.get("quanti_impact_unit") or "currency",
            "qualifications": qualifications,
            "justification": record.get("justification", ""),
        }, None
