"""
Unit + integration tests for all RecordConsumer subclasses.

Tests are grouped by consumer. Each group covers:
  - Missing required fields → Error returned
  - Happy path → correct record_data dict
  - Consumer-specific field mappings / normalizations
  - find_existing behaviour (ref_id priority, name fallback, folder scope)
  - Conflict modes (STOP / SKIP / UPDATE) via process_records
"""

from dataclasses import replace
from datetime import date

import pytest
from unittest.mock import patch, MagicMock

from core.models import (
    Actor,
    AppliedControl,
    Asset,
    Evidence,
    Finding,
    FindingsAssessment,
    Incident,
    Perimeter,
    Policy,
    ReferenceControl,
    SecurityException,
    Threat,
    Vulnerability,
)
from iam.models import Folder, User

from data_wizard.views import (
    AppliedControlRecordConsumer,
    AssetRecordConsumer,
    BaseContext,
    ConflictMode,
    ElementaryActionRecordConsumer,
    EvidenceRecordConsumer,
    FindingsAssessmentRecordConsumer,
    FolderRecordConsumer,
    IncidentRecordConsumer,
    PerimeterRecordConsumer,
    PolicyRecordConsumer,
    ProcessingRecordConsumer,
    ReferenceControlRecordConsumer,
    RiskAssessmentContext,
    RiskAssessmentRecordConsumer,
    SecurityExceptionRecordConsumer,
    ThreatLookup,
    ThreatRecordConsumer,
    UserRecordConsumer,
    VulnerabilityRecordConsumer,
    _resolve_asset_class,
    _resolve_filtering_labels,
    _resolve_threats,
)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _run(consumer_cls, context, records):
    """Call process_records patching out RoleAssignment permission check."""

    def _all_ids(user, perm_prefix, model, folder=None):
        ids = list(model.objects.values_list("id", flat=True))
        return ids

    with patch(
        "data_wizard.views.RoleAssignment._get_accessible_ids",
        side_effect=_all_ids,
    ):
        return consumer_cls(context).process_records(records)


# ─────────────────────────────────────────────────────────────────────────────
# _resolve_filtering_labels
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestResolveFilteringLabels:
    def test_empty_value_returns_empty_list(self):
        assert _resolve_filtering_labels("") == []

    def test_none_returns_empty_list(self):
        assert _resolve_filtering_labels(None) == []

    def test_comma_separated_creates_and_returns_ids(self):
        ids = _resolve_filtering_labels("critical,needs-review")
        assert len(ids) == 2

    def test_pipe_separated_creates_and_returns_ids(self):
        ids = _resolve_filtering_labels("critical|needs-review")
        assert len(ids) == 2

    def test_existing_label_not_duplicated(self):
        from core.models import FilteringLabel

        FilteringLabel.objects.create(label="existing-label")
        ids = _resolve_filtering_labels("existing-label")
        assert len(ids) == 1
        assert FilteringLabel.objects.filter(label="existing-label").count() == 1

    def test_label_that_cannot_be_saved_is_skipped(self):
        from core.models import FilteringLabel

        ids = _resolve_filtering_labels("good-label|bad label")
        assert ids == [FilteringLabel.objects.get(label="good-label").id]


# ─────────────────────────────────────────────────────────────────────────────
# AssetRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestResolveAssetClass:
    """The xlsx `asset_class` column carries the canonical path."""

    @pytest.fixture
    def index(self):
        from core.models import AssetClass

        parent = AssetClass.objects.create(name="Machines")
        AssetClass.objects.create(name="Servers", parent=parent)
        other = AssetClass.objects.create(name="Virtual")
        AssetClass.objects.create(name="Hypervisors", parent=other)
        return AssetClass.path_index()

    def test_canonical_path_resolves(self, index):
        assert _resolve_asset_class("Machines/Servers", index).name == "Servers"

    def test_resolution_is_case_and_space_insensitive(self, index):
        assert _resolve_asset_class("  machines / servers  ", index).name == "Servers"

    def test_unambiguous_leaf_name_resolves(self, index):
        assert _resolve_asset_class("Hypervisors", index).name == "Hypervisors"

    def test_ambiguous_leaf_resolves_to_nothing(self, index):
        from core.models import AssetClass

        AssetClass.objects.create(
            name="Hypervisors", parent=AssetClass.objects.get(name="Machines")
        )
        assert _resolve_asset_class("Hypervisors", AssetClass.path_index()) is None

    def test_unknown_path_resolves_to_nothing(self, index):
        assert _resolve_asset_class("Nope/Nothing", index) is None

    def test_explicit_path_never_falls_back_to_a_leaf_elsewhere(self, index):
        # "Servers" exists only under Machines; naming another parent must not
        # silently reclassify the asset.
        assert _resolve_asset_class("Virtual/Servers", index) is None

    def test_blank_and_non_string_are_ignored(self, index):
        assert _resolve_asset_class("", index) is None
        assert _resolve_asset_class("   ", index) is None
        assert _resolve_asset_class(None, index) is None


@pytest.mark.django_db
class TestAssetConsumer:
    def test_asset_class_column_is_imported(self, base_context):
        from core.models import AssetClass

        parent = AssetClass.objects.create(name="Machines")
        leaf = AssetClass.objects.create(name="Servers", parent=parent)

        consumer = AssetRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "X", "asset_class": "Machines/Servers"}, [1, 2, 3, 4]
        )

        assert error is None
        assert record_data["asset_class"] == leaf.id

    def test_unknown_asset_class_warns_but_keeps_the_row(self, base_context):
        consumer = AssetRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "X", "asset_class": "Does/Not/Exist"}, [1, 2, 3, 4]
        )

        assert error is not None and error.is_warning is True
        assert "Unknown asset_class" in error.error
        assert record_data["name"] == "X"
        assert "asset_class" not in record_data

    def test_class_alias_accepted(self, base_context):
        from core.models import AssetClass

        cls = AssetClass.objects.create(name="Machines")

        consumer = AssetRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "class": "Machines"}, [1, 2, 3, 4]
        )

        assert record_data["asset_class"] == cls.id

    @pytest.mark.parametrize("flag", ["is_internet_facing", "is_crown_jewel"])
    @pytest.mark.parametrize(
        "cell,expected",
        [
            (False, False),
            (True, True),
            (1, True),
            ("oui", True),
            ("no", False),
            ("", None),
            (None, None),
            ("maybe", None),
        ],
    )
    def test_a_blank_flag_cell_is_not_a_no(self, base_context, flag, cell, expected):
        record = {"name": "X", flag: cell}
        consumer = AssetRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(record, [1, 2, 3, 4])
        update = consumer._build_update_data(record, record_data)
        assert (flag in update) is (expected is not None)
        assert update.get(flag) is expected

    @pytest.mark.parametrize("value", ["phasing_out", "Phasing out"])
    def test_lifecycle_stage_resolves_name_or_label(self, base_context, value):
        from core.models import Terminology

        Terminology.create_default_asset_lifecycle_stages()
        stage = Terminology.objects.get(
            field_path=Terminology.FieldPath.ASSET_LIFECYCLE_STAGE, name="phasing_out"
        )
        consumer = AssetRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "X", "lifecycle_stage": value}, [1, 2, 3, 4]
        )

        assert error is None
        assert record_data["lifecycle_stage"] == stage.id

    def test_unknown_lifecycle_stage_warns_but_keeps_the_row(self, base_context):
        consumer = AssetRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "X", "lifecycle_stage": "zombie"}, [1, 2, 3, 4]
        )

        assert error is not None and error.is_warning is True
        assert "Unknown lifecycle_stage" in error.error
        assert "lifecycle_stage" not in record_data

    def test_colliding_lifecycle_stages_match_exactly_or_warn(self, base_context):
        from core.models import Terminology

        Terminology.create_default_asset_lifecycle_stages()
        custom = Terminology.objects.create(
            name="Phasing out",
            field_path=Terminology.FieldPath.ASSET_LIFECYCLE_STAGE,
            is_visible=True,
        )
        consumer = AssetRecordConsumer(base_context)

        record_data, error = consumer.prepare_create(
            {"name": "X", "lifecycle_stage": "Phasing out"}, [1, 2, 3, 4]
        )
        assert error is None
        assert record_data["lifecycle_stage"] == custom.id

        record_data, error = consumer.prepare_create(
            {"name": "Y", "lifecycle_stage": "phasing out"}, [1, 2, 3, 4]
        )
        assert error is not None and error.is_warning is True
        assert "Ambiguous lifecycle_stage" in error.error
        assert "lifecycle_stage" not in record_data

    def test_missing_name_returns_error(self, base_context):
        consumer = AssetRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, [1, 2, 3, 4])
        assert error is not None
        assert "Name" in error.error

    def test_happy_path_primary_asset(self, base_context, domain_folder):
        consumer = AssetRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Web App", "type": "primary", "ref_id": "AST-001"}, [1, 2, 3, 4]
        )
        assert error is None
        assert record_data["name"] == "Web App"
        assert record_data["type"] == "PR"
        assert record_data["ref_id"] == "AST-001"

    def test_type_mapping_support(self, base_context):
        consumer = AssetRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "DB Server", "type": "support"}, [1, 2, 3, 4]
        )
        assert record_data["type"] == "SP"

    def test_type_defaults_to_sp(self, base_context):
        consumer = AssetRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create({"name": "X"}, [1, 2, 3, 4])
        assert record_data["type"] == "SP"

    def test_link_alias_accepted(self, base_context):
        consumer = AssetRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "link": "https://example.com"}, [1, 2, 3, 4]
        )
        assert record_data["reference_link"] == "https://example.com"

    def test_domain_column_resolves_folder(self, base_context, domain_folder):
        consumer = AssetRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "domain": "Test Domain"}, [1, 2, 3, 4]
        )
        assert str(record_data["folder"]) == str(domain_folder.id)

    def test_second_pass_links_parent_asset(
        self, base_context, domain_folder, all_accessible
    ):
        result = _run(
            AssetRecordConsumer,
            base_context,
            [
                {"name": "Parent", "ref_id": "PAR-1"},
                {"name": "Child", "ref_id": "CHI-1", "parent_assets": "PAR-1"},
            ],
        )
        assert result.created == 2
        child = Asset.objects.get(ref_id="CHI-1")
        parent = Asset.objects.get(ref_id="PAR-1")
        assert parent in child.parent_assets.all()

    def test_unparseable_security_objectives_yields_warning(self, base_context):
        consumer = AssetRecordConsumer(base_context)
        _, error = consumer.prepare_create(
            {"name": "X", "type": "primary", "security_objectives": "bad_format"},
            [1, 2, 3, 4],
        )
        assert error is not None
        assert error.is_warning is True


# ─────────────────────────────────────────────────────────────────────────────
# AppliedControlRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestAppliedControlConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = AppliedControlRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, MagicMock())
        assert error is not None

    def test_happy_path(self, base_context, domain_folder):
        consumer = AppliedControlRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Patch Policy", "ref_id": "AC-001", "effort": "M"}, MagicMock()
        )
        assert error is None
        assert record_data["name"] == "Patch Policy"
        assert record_data["ref_id"] == "AC-001"
        assert record_data["effort"] == "M"

    def test_effort_normalization(self, base_context):
        consumer = AppliedControlRecordConsumer(base_context)
        for raw, expected in [("extra small", "XS"), ("large", "L"), ("XL", "XL")]:
            record_data, _ = consumer.prepare_create(
                {"name": "X", "effort": raw}, MagicMock()
            )
            assert record_data["effort"] == expected

    def test_impact_text_mapping(self, base_context):
        consumer = AppliedControlRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "control_impact": "very high"}, MagicMock()
        )
        assert record_data["control_impact"] == 5

    def test_impact_alias_column(self, base_context):
        consumer = AppliedControlRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "impact": "3"}, MagicMock()
        )
        assert record_data["control_impact"] == 3

    def test_out_of_range_impact_excluded(self, base_context):
        consumer = AppliedControlRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "control_impact": "9"}, MagicMock()
        )
        assert record_data.get("control_impact") is None

    @pytest.mark.parametrize("column", ["progress", "progress_field"])
    @pytest.mark.parametrize(
        "raw, expected", [(0, 0), (45, 45), (45.0, 45), ("45", 45), ("45 %", 45)]
    )
    def test_progress_imported(self, base_context, column, raw, expected):
        results = _run(
            AppliedControlRecordConsumer,
            base_context,
            [{"name": "X", "status": "in_progress", column: raw}],
        )
        assert results.created == 1, results.errors
        assert AppliedControl.objects.get(name="X").progress_field == expected

    def test_blank_progress_field_falls_back_to_progress(self, base_context):
        results = _run(
            AppliedControlRecordConsumer,
            base_context,
            [{"name": "X", "progress_field": "  ", "progress": 45}],
        )
        assert results.created == 1, results.errors
        assert AppliedControl.objects.get(name="X").progress_field == 45

    @pytest.mark.parametrize("raw", [150, -1, 0.5, "halfway", "%"])
    def test_invalid_progress_fails_the_row(self, base_context, raw):
        results = _run(
            AppliedControlRecordConsumer, base_context, [{"name": "X", "progress": raw}]
        )
        assert results.failed == 1
        assert not AppliedControl.objects.filter(name="X").exists()

    def test_active_control_stays_at_full_progress(self, base_context):
        _run(
            AppliedControlRecordConsumer,
            base_context,
            [{"name": "X", "status": "active", "progress": 20}],
        )
        assert AppliedControl.objects.get(name="X").progress_field == 100

    @pytest.mark.parametrize(
        "raw, expected", [(0, 0), (80, 80), ("", 30), ("  ", 30), (None, 30)]
    )
    def test_progress_update(self, base_context, domain_folder, raw, expected):
        control = AppliedControl.objects.create(
            name="X", folder=domain_folder, status="in_progress", progress_field=30
        )
        results = _run(
            AppliedControlRecordConsumer,
            replace(base_context, on_conflict=ConflictMode.UPDATE),
            [{"name": "X", "progress": raw}],
        )
        assert results.updated == 1, results.errors
        control.refresh_from_db()
        assert control.progress_field == expected

    def test_reference_control_linked_by_ref_id(self, base_context, domain_folder):
        from core.models import ReferenceControl

        rc = ReferenceControl.objects.create(
            name="Access Control Policy", ref_id="RC-001", folder=domain_folder
        )
        consumer = AppliedControlRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "AC", "reference_control": "RC-001"}, MagicMock()
        )
        assert error is None
        assert record_data["reference_control"] == rc.id

    def test_csf_function_lowercased(self, base_context):
        consumer = AppliedControlRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "csf_function": "PROTECT"}, MagicMock()
        )
        assert record_data["csf_function"] == "protect"

    def test_find_existing_by_ref_id(self, base_context, domain_folder):
        existing = AppliedControl.objects.create(
            name="Old Name", ref_id="AC-FIND", folder=domain_folder
        )
        consumer = AppliedControlRecordConsumer(base_context)
        found = consumer.find_existing(
            {"ref_id": "AC-FIND", "name": "New Name", "folder": str(domain_folder.id)}
        )
        assert found.id == existing.id

    def test_find_existing_by_name_fallback(self, base_context, domain_folder):
        existing = AppliedControl.objects.create(
            name="My Control", folder=domain_folder
        )
        consumer = AppliedControlRecordConsumer(base_context)
        found = consumer.find_existing(
            {"ref_id": "", "name": "My Control", "folder": str(domain_folder.id)}
        )
        assert found.id == existing.id

    def test_find_existing_returns_none_when_no_match(
        self, base_context, domain_folder
    ):
        consumer = AppliedControlRecordConsumer(base_context)
        found = consumer.find_existing(
            {"ref_id": "GHOST", "name": "Ghost", "folder": str(domain_folder.id)}
        )
        assert found is None


# ─────────────────────────────────────────────────────────────────────────────
# Conflict modes — tested on AppliedControl as representative
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestConflictModes:
    def _record(self):
        return {"name": "Firewall Rule", "ref_id": "AC-CF-01", "description": "v1"}

    def test_stop_mode_halts_on_duplicate(
        self, base_context, domain_folder, all_accessible
    ):
        AppliedControl.objects.create(
            name="Firewall Rule", ref_id="AC-CF-01", folder=domain_folder
        )
        result = _run(AppliedControlRecordConsumer, base_context, [self._record()])
        assert result.stopped is True
        assert result.failed == 1
        assert result.created == 0

    def test_skip_mode_skips_duplicate(
        self, skip_context, domain_folder, all_accessible
    ):
        AppliedControl.objects.create(
            name="Firewall Rule", ref_id="AC-CF-01", folder=domain_folder
        )
        result = _run(AppliedControlRecordConsumer, skip_context, [self._record()])
        assert result.skipped == 1
        assert result.created == 0
        assert result.stopped is False

    def test_update_mode_updates_existing(
        self, update_context, domain_folder, all_accessible
    ):
        existing = AppliedControl.objects.create(
            name="Firewall Rule",
            ref_id="AC-CF-01",
            folder=domain_folder,
            description="old desc",
        )
        updated_record = {
            "name": "Firewall Rule",
            "ref_id": "AC-CF-01",
            "description": "new desc",
        }
        result = _run(AppliedControlRecordConsumer, update_context, [updated_record])
        assert result.updated == 1
        existing.refresh_from_db()
        assert existing.description == "new desc"

    def test_stop_mode_creates_when_no_conflict(
        self, base_context, domain_folder, all_accessible
    ):
        result = _run(AppliedControlRecordConsumer, base_context, [self._record()])
        assert result.created == 1
        assert result.stopped is False

    def test_multiple_records_stop_after_first_conflict(
        self, base_context, domain_folder, all_accessible
    ):
        AppliedControl.objects.create(
            name="Firewall Rule", ref_id="AC-CF-01", folder=domain_folder
        )
        records = [self._record(), {"name": "Other", "ref_id": "AC-CF-02"}]
        result = _run(AppliedControlRecordConsumer, base_context, records)
        assert result.stopped is True
        # Only 1 error, second record never processed
        assert result.failed == 1


# ─────────────────────────────────────────────────────────────────────────────
# EvidenceRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestEvidenceConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = EvidenceRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None

    def test_happy_path(self, base_context, domain_folder):
        consumer = EvidenceRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Audit Log", "description": "2024 logs"}, None
        )
        assert error is None
        assert record_data["name"] == "Audit Log"

    def test_find_existing_by_name(self, base_context, domain_folder):
        existing = Evidence.objects.create(name="Audit Log", folder=domain_folder)
        consumer = EvidenceRecordConsumer(base_context)
        found = consumer.find_existing(
            {"name": "Audit Log", "folder": str(domain_folder.id)}
        )
        assert found.id == existing.id

    def test_find_existing_is_scoped_to_the_folder(
        self, base_context, domain_folder, other_folder
    ):
        Evidence.objects.create(name="Audit Log", folder=other_folder)
        consumer = EvidenceRecordConsumer(base_context)
        assert (
            consumer.find_existing(
                {"name": "Audit Log", "folder": str(domain_folder.id)}
            )
            is None
        )

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("missing", "missing"),
            ("MISSING", "missing"),
            ("in_review", "in_review"),
            ("In review", "in_review"),
            ("approved", "approved"),
        ],
    )
    def test_status_accepts_key_or_label(self, base_context, raw, expected):
        consumer = EvidenceRecordConsumer(base_context)
        record_data, error = consumer.prepare_create({"name": "E", "status": raw}, None)
        assert error is None
        assert record_data["status"] == expected

    def test_unknown_status_is_an_error(self, base_context):
        consumer = EvidenceRecordConsumer(base_context)
        _, error = consumer.prepare_create({"name": "E", "status": "nope"}, None)
        assert error is not None and not error.is_warning

    def test_blank_status_falls_back_to_the_model_default(self, base_context):
        consumer = EvidenceRecordConsumer(base_context)
        record_data, error = consumer.prepare_create({"name": "E", "status": ""}, None)
        assert error is None
        assert "status" not in record_data

    def test_expiry_date_is_normalized(self, base_context):
        consumer = EvidenceRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "E", "expiry_date": date(2027, 1, 31)}, None
        )
        assert record_data["expiry_date"] == "2027-01-31"

    def test_owner_resolved_by_email(self, base_context, admin_user):
        actor, _ = Actor.objects.get_or_create(user=admin_user)
        consumer = EvidenceRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "E", "owner": admin_user.email.upper()}, None
        )
        assert error is None
        assert record_data["owner"] == [actor.id]

    def test_owner_column_present_but_blank_clears_the_m2m(self, base_context):
        consumer = EvidenceRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create({"name": "E", "owner": ""}, None)
        assert record_data["owner"] == []

    def test_revision_content_is_not_imported(self, base_context):
        """Definitions only: a link or attachment column must not reach the model."""
        consumer = EvidenceRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "E", "link": "https://example.com/x", "attachment": "x.pdf"}, None
        )
        assert "link" not in record_data and "attachment" not in record_data


# ─────────────────────────────────────────────────────────────────────────────
# UserRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestUserConsumer:
    def test_missing_email_returns_error(self, base_context):
        consumer = UserRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None
        assert "email" in error.error.lower()

    def test_happy_path(self, base_context):
        consumer = UserRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"email": "alice@example.com", "first_name": "Alice", "last_name": "Smith"},
            None,
        )
        assert error is None
        assert record_data["email"] == "alice@example.com"
        assert record_data["first_name"] == "Alice"

    def test_find_existing_by_email_case_insensitive(self, base_context, root_folder):
        existing = User.objects.create_user("Bob@Example.com")
        consumer = UserRecordConsumer(base_context)
        found = consumer.find_existing({"email": "bob@example.com"})
        assert found.id == existing.id

    def test_find_existing_returns_none_for_unknown_email(self, base_context):
        consumer = UserRecordConsumer(base_context)
        found = consumer.find_existing({"email": "ghost@example.com"})
        assert found is None


# ─────────────────────────────────────────────────────────────────────────────
# PerimeterRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestPerimeterConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = PerimeterRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None

    def test_happy_path(self, base_context, domain_folder):
        consumer = PerimeterRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "ERP Project", "ref_id": "PRM-001"}, None
        )
        assert error is None
        assert record_data["name"] == "ERP Project"
        assert record_data["ref_id"] == "PRM-001"

    def test_status_alias_lc_status(self, base_context):
        consumer = PerimeterRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "X", "status": "in_prod"}, None
        )
        assert error is None
        assert record_data["lc_status"] == "in_prod"

    def test_link_column_and_update_without_it(self, base_context):
        consumer = PerimeterRecordConsumer(base_context)
        record = {"name": "X", "link": "https://cmdb.example.com/1"}
        record_data, error = consumer.prepare_create(record, None)
        assert error is None
        assert record_data["reference_link"] == "https://cmdb.example.com/1"
        assert "reference_link" in consumer._build_update_data(record, record_data)

        record = {"name": "X"}
        record_data, _ = consumer.prepare_create(record, None)
        assert "reference_link" not in consumer._build_update_data(record, record_data)

    def test_invalid_status_returns_error(self, base_context):
        consumer = PerimeterRecordConsumer(base_context)
        _, error = consumer.prepare_create(
            {"name": "X", "lc_status": "invalid_state"}, None
        )
        assert error is not None

    def test_find_existing_by_ref_id(self, base_context, domain_folder):
        existing = Perimeter.objects.create(
            name="Old Perimeter", ref_id="PRM-FIND", folder=domain_folder
        )
        consumer = PerimeterRecordConsumer(base_context)
        found = consumer.find_existing(
            {
                "ref_id": "PRM-FIND",
                "name": "Different Name",
                "folder": str(domain_folder.id),
            }
        )
        assert found.id == existing.id


# ─────────────────────────────────────────────────────────────────────────────
# ThreatRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestThreatConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = ThreatRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None

    def test_happy_path(self, base_context, domain_folder):
        consumer = ThreatRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Ransomware", "ref_id": "THR-001"}, None
        )
        assert error is None
        assert record_data["name"] == "Ransomware"

    def test_labels_are_created_only_when_written(self, base_context, domain_folder):
        from core.models import FilteringLabel, Threat

        existing = FilteringLabel.objects.create(label="Corporate")
        consumer = ThreatRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Phishing", "labels": "Corporate|Finance"}, None
        )
        assert error is None
        assert not FilteringLabel.objects.filter(label="Finance").exists()

        result = _run(
            ThreatRecordConsumer,
            base_context,
            [{"name": "Phishing", "filtering_labels": "Corporate|Finance"}],
        )
        assert result.created == 1
        threat = Threat.objects.get(name="Phishing")
        assert set(threat.filtering_labels.values_list("id", flat=True)) == {
            existing.id,
            FilteringLabel.objects.get(label="Finance").id,
        }

    def test_skipped_row_creates_no_label(self, base_context, domain_folder):
        from core.models import FilteringLabel, Threat

        Threat.objects.create(name="Phishing", folder=domain_folder)
        result = _run(
            ThreatRecordConsumer,
            replace(base_context, on_conflict=ConflictMode.SKIP),
            [{"name": "Phishing", "labels": "Orphan"}],
        )
        assert result.skipped == 1
        assert not FilteringLabel.objects.filter(label="Orphan").exists()

    def test_invalid_label_fails_the_row(self, base_context):
        _, error = ThreatRecordConsumer(base_context).prepare_create(
            {"name": "Phishing", "labels": "bad label"}, None
        )
        assert error is not None
        assert "Invalid labels bad label" in error.error

    def test_label_creation_requires_permission(self, domain_folder):
        from core.models import FilteringLabel

        FilteringLabel.objects.create(label="Corporate")
        request = MagicMock()
        request.user = User.objects.create_user("no-labels-threat@datawizard.test")
        consumer = ThreatRecordConsumer(
            BaseContext(request=request, folders_map={}, on_conflict=ConflictMode.STOP)
        )
        _, error = consumer.prepare_create({"name": "A", "labels": "Corporate"}, None)
        assert error is None
        _, error = consumer.prepare_create(
            {"name": "B", "labels": "Corporate,Secret"}, None
        )
        assert "not allowed to create labels: Secret" in error.error
        assert not FilteringLabel.objects.filter(label="Secret").exists()


# ─────────────────────────────────────────────────────────────────────────────
# ReferenceControlRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestReferenceControlConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = ReferenceControlRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None

    def test_happy_path(self, base_context, domain_folder):
        consumer = ReferenceControlRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Access Control", "ref_id": "RC-001", "category": "technical"},
            None,
        )
        assert error is None
        assert record_data["category"] == "technical"

    def test_function_alias_maps_to_csf_function(self, base_context):
        consumer = ReferenceControlRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "function": "protect"}, None
        )
        assert record_data["csf_function"] == "protect"

    def test_governance_alias_normalised(self, base_context):
        consumer = ReferenceControlRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "function": "governance"}, None
        )
        assert record_data["csf_function"] == "govern"


# ─────────────────────────────────────────────────────────────────────────────
# SecurityExceptionRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestSecurityExceptionConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = SecurityExceptionRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None

    def test_happy_path(self, base_context, domain_folder):
        consumer = SecurityExceptionRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Legacy DB Exception", "ref_id": "SE-001", "severity": "high"},
            None,
        )
        assert error is None
        assert record_data["severity"] == 3

    def test_severity_info_maps_to_zero(self, base_context):
        consumer = SecurityExceptionRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "severity": "info"}, None
        )
        assert record_data["severity"] == 0

    def test_status_normalization(self, base_context):
        consumer = SecurityExceptionRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "status": "in review"}, None
        )
        assert record_data["status"] == "in_review"

    def test_find_existing_by_ref_id(self, base_context, domain_folder):
        existing = SecurityException.objects.create(
            name="Old Name", ref_id="SE-FIND", folder=domain_folder
        )
        consumer = SecurityExceptionRecordConsumer(base_context)
        found = consumer.find_existing(
            {"ref_id": "SE-FIND", "name": "New Name", "folder": str(domain_folder.id)}
        )
        assert found.id == existing.id


# ─────────────────────────────────────────────────────────────────────────────
# IncidentRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestIncidentConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = IncidentRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None

    def test_happy_path(self, base_context, domain_folder):
        consumer = IncidentRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Data Breach", "severity": "critical", "status": "new"}, None
        )
        assert error is None
        assert record_data["severity"] == 1
        assert record_data["status"] == "new"

    def test_severity_aliases(self, base_context):
        consumer = IncidentRecordConsumer(base_context)
        for alias, expected in [("sev1", 1), ("major", 2), ("sev3", 3)]:
            record_data, _ = consumer.prepare_create(
                {"name": "X", "severity": alias}, None
            )
            assert record_data["severity"] == expected

    def test_status_aliases(self, base_context):
        consumer = IncidentRecordConsumer(base_context)
        for alias, expected in [("in progress", "ongoing"), ("in_progress", "ongoing")]:
            record_data, _ = consumer.prepare_create(
                {"name": "X", "status": alias}, None
            )
            assert record_data["status"] == expected

    def test_detection_mapping(self, base_context):
        consumer = IncidentRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "X", "detection": "internal"}, None
        )
        assert record_data["detection"] == "internally_detected"

    def test_find_existing_by_ref_id(self, base_context, domain_folder):
        existing = Incident.objects.create(
            name="Old Breach", ref_id="INC-FIND", folder=domain_folder
        )
        consumer = IncidentRecordConsumer(base_context)
        found = consumer.find_existing(
            {"ref_id": "INC-FIND", "name": "Different", "folder": str(domain_folder.id)}
        )
        assert found.id == existing.id


# ─────────────────────────────────────────────────────────────────────────────
# VulnerabilityRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestVulnerabilityConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = VulnerabilityRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None

    def test_happy_path(self, base_context, domain_folder):
        consumer = VulnerabilityRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Log4Shell", "ref_id": "CVE-2021-44228", "severity": "critical"},
            None,
        )
        assert error is None
        assert record_data["ref_id"] == "CVE-2021-44228"
        assert record_data["severity"] == 4

    def test_applied_controls_resolved_by_name(self, base_context, domain_folder):
        ac = AppliedControl.objects.create(name="Patch Log4j", folder=domain_folder)
        consumer = VulnerabilityRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "X", "applied_controls": "Patch Log4j"}, None
        )
        assert error is None
        assert ac.id in record_data["applied_controls"]

    def test_applied_controls_resolved_by_ref_id(self, base_context, domain_folder):
        ac = AppliedControl.objects.create(
            name="Patch", ref_id="AC-LOG4J", folder=domain_folder
        )
        consumer = VulnerabilityRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "X", "applied_controls": "AC-LOG4J"}, None
        )
        assert error is None
        assert ac.id in record_data["applied_controls"]

    def test_applied_controls_not_found_returns_error(
        self, base_context, domain_folder
    ):
        consumer = VulnerabilityRecordConsumer(base_context)
        _, error = consumer.prepare_create(
            {"name": "X", "applied_controls": "Nonexistent"}, None
        )
        assert error is not None
        assert "Nonexistent" in error.error

    def test_assets_resolved_by_ref_id(self, base_context, domain_folder):
        asset = Asset.objects.create(
            name="Server", ref_id="AST-SRV", folder=domain_folder
        )
        consumer = VulnerabilityRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "X", "assets": "AST-SRV"}, None
        )
        assert error is None
        assert asset.id in record_data["assets"]

    def test_security_exceptions_resolved_by_ref_id(self, base_context, domain_folder):
        se = SecurityException.objects.create(
            name="FW Exception", ref_id="SE-FW", folder=domain_folder
        )
        consumer = VulnerabilityRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "X", "security_exceptions": "SE-FW"}, None
        )
        assert error is None
        assert se.id in record_data["security_exceptions"]

    def test_find_existing_by_ref_id(self, base_context, domain_folder):
        existing = Vulnerability.objects.create(
            name="Log4Shell", ref_id="CVE-2021-44228", folder=domain_folder
        )
        consumer = VulnerabilityRecordConsumer(base_context)
        found = consumer.find_existing(
            {
                "ref_id": "CVE-2021-44228",
                "name": "Different Name",
                "folder": str(domain_folder.id),
            }
        )
        assert found.id == existing.id

    def test_find_existing_by_name_fallback(self, base_context, domain_folder):
        existing = Vulnerability.objects.create(name="Log4Shell", folder=domain_folder)
        consumer = VulnerabilityRecordConsumer(base_context)
        found = consumer.find_existing(
            {"ref_id": "", "name": "Log4Shell", "folder": str(domain_folder.id)}
        )
        assert found.id == existing.id

    def test_status_mapping(self, base_context):
        consumer = VulnerabilityRecordConsumer(base_context)
        for raw, expected in [
            ("fixed", "fixed"),
            ("not exploitable", "not_exploitable"),
            ("unaffected", "unaffected"),
        ]:
            record_data, _ = consumer.prepare_create({"name": "X", "status": raw}, None)
            assert record_data["status"] == expected

    def test_owner_resolved_by_email(self, base_context, admin_user):
        actor, _ = Actor.objects.get_or_create(user=admin_user)
        consumer = VulnerabilityRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Log4Shell", "owner": admin_user.email.upper()}, None
        )
        assert error is None
        assert record_data["owner"] == [actor.id]

    def test_remediation_date_is_normalized(self, base_context):
        consumer = VulnerabilityRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create(
            {"name": "Log4Shell", "remediated_at": date(2026, 3, 1)}, None
        )
        assert record_data["remediated_at"] == "2026-03-01"

    def test_owner_column_present_but_blank_clears_the_m2m(self, base_context):
        consumer = VulnerabilityRecordConsumer(base_context)
        record = {"name": "Log4Shell", "owner": ""}
        record_data, _ = consumer.prepare_create(record, None)
        assert consumer._build_update_data(record, record_data)["owner"] == []

    def test_unresolved_owner_names_keep_the_owners(self, base_context):
        # Not a blank cell: clearing the owners would contradict the row's warning.
        consumer = VulnerabilityRecordConsumer(base_context)
        record = {"name": "Log4Shell", "owner": "nobody@example.com"}
        record_data, warning = consumer.prepare_create(record, None)

        assert warning is not None and warning.is_warning
        assert "owner" not in consumer._build_update_data(record, record_data)

    def test_update_keeps_observation_when_column_absent(self, base_context):
        consumer = VulnerabilityRecordConsumer(base_context)
        record = {"name": "Log4Shell", "status": "fixed"}
        record_data, _ = consumer.prepare_create(record, None)
        assert "observation" not in consumer._build_update_data(record, record_data)

        record = {"name": "Log4Shell", "observation": "Patched in 2.17.1"}
        record_data, _ = consumer.prepare_create(record, None)
        update_data = consumer._build_update_data(record, record_data)
        assert update_data["observation"] == "Patched in 2.17.1"


# ─────────────────────────────────────────────────────────────────────────────
# PolicyRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestPolicyConsumer:
    @pytest.mark.parametrize("column", ["progress", "progress_field"])
    def test_progress_imported_then_updated(self, base_context, column):
        context = replace(base_context, on_conflict=ConflictMode.UPDATE)
        for raw, expected in [("45%", 45), ("", 45), (0, 0)]:
            results = _run(
                PolicyRecordConsumer,
                context,
                [{"name": "X", "status": "in_progress", column: raw}],
            )
            assert results.successful == 1, results.errors
            assert Policy.objects.get(name="X").progress_field == expected

    def test_invalid_progress_fails_the_row(self, base_context):
        results = _run(
            PolicyRecordConsumer, base_context, [{"name": "X", "progress": 150}]
        )
        assert results.failed == 1
        assert not Policy.objects.filter(name="X").exists()

    def test_missing_name_returns_error(self, base_context):
        consumer = PolicyRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, MagicMock())
        assert error is not None

    def test_happy_path(self, base_context, domain_folder):
        consumer = PolicyRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Data Classification Policy", "ref_id": "POL-001"}, MagicMock()
        )
        assert error is None
        assert record_data["name"] == "Data Classification Policy"

    def test_default_status_is_to_do(self, base_context):
        consumer = PolicyRecordConsumer(base_context)
        record_data, _ = consumer.prepare_create({"name": "X"}, MagicMock())
        assert record_data["status"] == "to_do"


# ─────────────────────────────────────────────────────────────────────────────
# ElementaryActionRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestElementaryActionConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = ElementaryActionRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None

    def test_happy_path(self, base_context):
        consumer = ElementaryActionRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Phishing Email", "ref_id": "EA-001"}, None
        )
        assert error is None
        assert record_data["name"] == "Phishing Email"

    def test_find_existing_by_ref_id(self, base_context, domain_folder):
        from ebios_rm.models import ElementaryAction

        existing = ElementaryAction.objects.create(
            name="Old Name", ref_id="EA-FIND", folder=domain_folder
        )
        consumer = ElementaryActionRecordConsumer(base_context)
        found = consumer.find_existing(
            {"ref_id": "EA-FIND", "name": "New Name", "folder": str(domain_folder.id)}
        )
        assert found.id == existing.id


# ─────────────────────────────────────────────────────────────────────────────
# ProcessingRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestProcessingConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = ProcessingRecordConsumer(base_context)
        _, error = consumer.prepare_create({}, None)
        assert error is not None

    def test_happy_path(self, base_context):
        consumer = ProcessingRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "HR Payroll Processing", "ref_id": "PRC-001"}, None
        )
        assert error is None
        assert record_data["name"] == "HR Payroll Processing"
        assert record_data["role"] == "privacy_controller"

    def test_role_and_controllers_from_export(
        self, base_context, domain_folder, all_accessible
    ):
        from tprm.models import Entity

        client = Entity.objects.create(name="Client A", folder=domain_folder)
        consumer = ProcessingRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Hosting", "role": "Data Processor", "controllers": "Client A"},
            None,
        )
        assert error is None
        assert record_data["role"] == "privacy_data_processor"
        assert record_data["controllers"] == [client.id]

    def test_nature_matches_name_or_exported_label(self, base_context):
        from core.models import Terminology

        Terminology.objects.update_or_create(
            name="privacy_collection",
            field_path=Terminology.FieldPath.PROCESSING_NATURE,
            defaults={
                "builtin": True,
                "is_visible": True,
                "translations": {"en": "Collection", "fr": "Collecte"},
            },
        )
        nature_id = Terminology.objects.get(
            name="privacy_collection",
            field_path=Terminology.FieldPath.PROCESSING_NATURE,
        ).id
        consumer = ProcessingRecordConsumer(base_context)
        for cell in ("privacy_collection", "Collection", "collecte, COLLECTION"):
            record_data, error = consumer.prepare_create(
                {"name": "HR", "processing_nature": cell}, None
            )
            assert error is None
            assert record_data["nature"] == [nature_id]
        record_data, error = consumer.prepare_create(
            {"name": "HR", "processing_nature": "Collection, Teleportation"}, None
        )
        assert error.is_warning and "Teleportation" in error.error
        assert record_data["nature"] == [nature_id]

    def test_role_is_trimmed_and_unknown_role_rejected(self, base_context):
        consumer = ProcessingRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Hosting", "role": "Data Processor "}, None
        )
        assert error is None
        assert record_data["role"] == "privacy_data_processor"
        _, error = consumer.prepare_create(
            {"name": "Hosting", "role": "Processor"}, None
        )
        assert "Processor" in error.error

    def test_controllers_with_commas_and_unknown_names(
        self, base_context, domain_folder, all_accessible
    ):
        from tprm.models import Entity

        acme = Entity.objects.create(name="Acme, Inc.", folder=domain_folder)
        beta = Entity.objects.create(name="Beta", folder=domain_folder)
        gamma = Entity.objects.create(name="Gamma", folder=domain_folder)
        consumer = ProcessingRecordConsumer(base_context)

        for cell, expected in [
            ("Acme, Inc.", {acme.id}),
            ("Acme, Inc.\nBeta", {acme.id, beta.id}),
            ("Beta, Gamma", {beta.id, gamma.id}),
        ]:
            record_data, error = consumer.prepare_create(
                {"name": "Hosting", "controllers": cell}, None
            )
            assert error is None
            assert set(record_data["controllers"]) == expected

        _, error = consumer.prepare_create(
            {"name": "Hosting", "controllers": "Beta\nNobody"}, None
        )
        assert "Nobody" in error.error

    def test_empty_controllers_cell_clears_on_update(self, base_context, domain_folder):
        consumer = ProcessingRecordConsumer(base_context)
        record = {"name": "Hosting", "controllers": ""}
        record_data, _ = consumer.prepare_create(record, None)
        assert consumer._build_update_data(record, record_data)["controllers"] == []
        assert "controllers" not in consumer._build_update_data(
            {"name": "Hosting"}, record_data
        )

    def test_find_existing_by_ref_id(self, base_context, domain_folder):
        from privacy.models import Processing

        existing = Processing.objects.create(
            name="Old Processing", ref_id="PRC-FIND", folder=domain_folder
        )
        consumer = ProcessingRecordConsumer(base_context)
        found = consumer.find_existing(
            {"ref_id": "PRC-FIND", "name": "Different", "folder": str(domain_folder.id)}
        )
        assert found.id == existing.id


# ─────────────────────────────────────────────────────────────────────────────
# Result dataclass
# ─────────────────────────────────────────────────────────────────────────────


class TestResultDataclass:
    def test_successful_is_created_plus_updated(self):
        from data_wizard.views import Result

        r = Result(created=3, updated=2)
        assert r.successful == 5

    def test_to_dict_excludes_empty_warnings(self):
        from data_wizard.views import Result

        r = Result(created=1)
        d = r.to_dict()
        assert "warnings" not in d

    def test_to_dict_includes_warnings_when_present(self):
        from data_wizard.views import Result, Error

        r = Result()
        r.warnings.append(Error(record={}, error="warn", is_warning=True))
        d = r.to_dict()
        assert "warnings" in d
        assert len(d["warnings"]) == 1

    def test_add_error_increments_failed(self):
        from data_wizard.views import Result, Error

        r = Result()
        r.add_error(Error(record={}, error="oops"))
        assert r.failed == 1

    def test_add_error_with_custom_fail_count(self):
        from data_wizard.views import Result, Error

        r = Result()
        r.add_error(Error(record={}, error="oops"), fail_count=5)
        assert r.failed == 5


# ─────────────────────────────────────────────────────────────────────────────
# FolderRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestFolderConsumer:
    def test_missing_name_returns_error(self, base_context):
        consumer = FolderRecordConsumer(base_context)
        record_data, error = consumer.prepare_create({}, None)
        assert error is not None
        assert "mandatory" in error.error.lower()

    def test_unknown_parent_returns_error(self, base_context):
        consumer = FolderRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "New", "domain": "DoesNotExist"}, None
        )
        assert error is not None
        assert "not found" in error.error

    def test_ambiguous_parent_returns_error(
        self, base_context, root_folder, other_folder
    ):
        # Two folders with the same name under different parents — triggers ambiguity.
        Folder.objects.create(
            name="Shared",
            parent_folder=root_folder,
            content_type=Folder.ContentType.DOMAIN,
        )
        Folder.objects.create(
            name="Shared",
            parent_folder=other_folder,
            content_type=Folder.ContentType.DOMAIN,
        )
        consumer = FolderRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Child", "domain": "Shared"}, None
        )
        assert error is not None
        assert "Multiple" in error.error

    def test_no_domain_uses_root_folder(self, base_context, root_folder):
        consumer = FolderRecordConsumer(base_context)
        record_data, error = consumer.prepare_create({"name": "TopLevel"}, None)
        assert error is None
        assert record_data["parent_folder"] == root_folder.id

    def test_valid_domain_resolves_parent(self, base_context, domain_folder):
        consumer = FolderRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Child", "domain": domain_folder.name}, None
        )
        assert error is None
        assert record_data["parent_folder"] == domain_folder.id

    def test_find_existing_by_name_and_parent(self, base_context, domain_folder):
        existing = Folder.objects.create(
            name="Existing Sub",
            parent_folder=domain_folder,
            content_type=Folder.ContentType.DOMAIN,
        )
        consumer = FolderRecordConsumer(base_context)
        found = consumer.find_existing(
            {"name": "Existing Sub", "parent_folder": domain_folder.id}
        )
        assert found is not None
        assert found.id == existing.id

    def test_find_existing_returns_none_when_not_found(self, base_context):
        consumer = FolderRecordConsumer(base_context)
        assert consumer.find_existing({"name": "Ghost"}) is None

    def test_labels_are_resolved(self, base_context):
        from core.models import FilteringLabel

        existing = FilteringLabel.objects.create(label="Corporate")
        consumer = FolderRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Labelled", "labels": "Corporate|Finance"}, None
        )
        assert error is None
        # Nothing is created until the row is written.
        assert not FilteringLabel.objects.filter(label="Finance").exists()
        resolved = consumer.resolve_deferred(record_data)
        assert set(resolved["filtering_labels"]) == {
            existing.id,
            FilteringLabel.objects.get(label="Finance").id,
        }

    def test_label_creation_requires_permission(self, domain_folder):
        from core.models import FilteringLabel

        FilteringLabel.objects.create(label="Corporate")
        request = MagicMock()
        request.user = User.objects.create_user("no-labels@datawizard.test")
        consumer = FolderRecordConsumer(
            BaseContext(request=request, folders_map={}, on_conflict=ConflictMode.STOP)
        )

        # Existing labels can still be linked.
        _, error = consumer.prepare_create({"name": "A", "labels": "Corporate"}, None)
        assert error is None

        _, error = consumer.prepare_create(
            {"name": "B", "labels": "Corporate,Secret"}, None
        )
        assert error is not None
        assert "not allowed to create labels: Secret" in error.error
        assert not FilteringLabel.objects.filter(label="Secret").exists()

    @pytest.mark.parametrize(
        ("cell", "expected"), [("yes", True), ("false", False), (True, True)]
    )
    def test_create_iam_groups_is_parsed(self, base_context, cell, expected):
        record_data, error = FolderRecordConsumer(base_context).prepare_create(
            {"name": "Grouped", "create_iam_groups": cell}, None
        )
        assert error is None
        assert record_data["create_iam_groups"] is expected

    def test_blank_create_iam_groups_is_left_out(self, base_context):
        record_data, error = FolderRecordConsumer(base_context).prepare_create(
            {"name": "Plain", "create_iam_groups": ""}, None
        )
        assert error is None
        assert "create_iam_groups" not in record_data

    @pytest.mark.parametrize("cell", ["maybe", 2])
    def test_invalid_create_iam_groups_fails_the_row(self, base_context, cell):
        _, error = FolderRecordConsumer(base_context).prepare_create(
            {"name": "Grouped", "create_iam_groups": cell}, None
        )
        assert f"Invalid create_iam_groups '{cell}'" in error.error

    def test_update_keeps_labels_hidden_from_the_user(self, base_context, root_folder):
        from core.models import FilteringLabel

        public = FilteringLabel.objects.create(label="Public")
        hidden = FilteringLabel.objects.create(label="Hidden")
        dropped = FilteringLabel.objects.create(label="Dropped")
        folder = Folder.objects.create(name="Labelled", parent_folder=root_folder)
        folder.filtering_labels.set([public, hidden, dropped])
        consumer = FolderRecordConsumer(base_context)
        consumer.__dict__["viewable_label_ids"] = {public.id, dropped.id}

        resolved = consumer.resolve_deferred(
            {"filtering_labels": "Public"}, instance=folder
        )

        # Visible labels follow the cell; the hidden one stays linked.
        assert set(resolved["filtering_labels"]) == {public.id, hidden.id}

    def test_permission_error_fails_only_its_row(
        self, skip_context, all_accessible, monkeypatch
    ):
        """Linking an object the user cannot view raises in validation."""
        from rest_framework.exceptions import PermissionDenied

        from core.serializers import FolderWriteSerializer

        def deny_labels(self, data):
            if data.get("filtering_labels"):
                raise PermissionDenied({"filtering_labels": "denied"})

        monkeypatch.setattr(FolderWriteSerializer, "_check_m2m_visibility", deny_labels)

        result = FolderRecordConsumer(skip_context).process_records(
            [{"name": "Hidden label", "labels": "Secret"}, {"name": "Next row"}]
        )
        assert result.failed == 1
        assert "denied" in str(result.errors)
        assert result.created == 1
        assert Folder.objects.filter(name="Next row").exists()

    def test_skipped_row_creates_no_label(
        self, skip_context, domain_folder, all_accessible
    ):
        from core.models import FilteringLabel

        result = FolderRecordConsumer(skip_context).process_records(
            [{"name": domain_folder.name, "labels": "Orphan"}]
        )
        assert result.skipped == 1
        assert not FilteringLabel.objects.filter(label="Orphan").exists()

    def test_rejected_row_creates_no_label(
        self, base_context, domain_folder, all_accessible
    ):
        """Nesting is rejected on Community, after the labels were resolved."""
        from core.models import FilteringLabel

        result = FolderRecordConsumer(base_context).process_records(
            [{"name": "Child", "domain": domain_folder.name, "labels": "Orphan"}]
        )
        assert result.failed == 1
        assert not FilteringLabel.objects.filter(label="Orphan").exists()

    def test_internal_id_keeps_parent_with_shared_name(self, base_context, root_folder):
        acme = Folder.objects.create(name="ACME", parent_folder=root_folder)
        beta = Folder.objects.create(name="Beta", parent_folder=root_folder)
        ops = Folder.objects.create(name="Ops", parent_folder=acme)
        Folder.objects.create(name="Ops", parent_folder=beta)
        child = Folder.objects.create(name="Servers", parent_folder=ops)
        consumer = FolderRecordConsumer(base_context)

        record_data, error = consumer.prepare_create(
            {"name": "Servers", "domain": "Ops", "internal_id": str(child.id)}, None
        )
        assert error is None
        assert record_data["parent_folder"] == ops.id

        # Without the id, the shared name stays ambiguous.
        _, error = consumer.prepare_create({"name": "Servers", "domain": "Ops"}, None)
        assert "Multiple" in error.error

    def test_root_can_be_named_as_parent(self, base_context, root_folder):
        record_data, error = FolderRecordConsumer(base_context).prepare_create(
            {"name": "TopLevel", "domain": root_folder.name}, None
        )
        assert error is None
        assert record_data["parent_folder"] == root_folder.id

    def test_parent_lookup_ignores_non_domain_folders(self, base_context, root_folder):
        domain = Folder.objects.create(
            name="Ops",
            parent_folder=root_folder,
            content_type=Folder.ContentType.DOMAIN,
        )
        Folder.objects.create(
            name="Ops",
            parent_folder=domain,
            content_type=Folder.ContentType.ENCLAVE,
        )
        record_data, error = FolderRecordConsumer(base_context).prepare_create(
            {"name": "Child", "domain": "Ops"}, None
        )
        assert error is None
        assert record_data["parent_folder"] == domain.id

    def test_invalid_label_fails_the_row_clearly(self, base_context):
        from core.models import FilteringLabel

        consumer = FolderRecordConsumer(base_context)
        _, error = consumer.prepare_create(
            {"name": "Labelled", "labels": "Corporate,Mon label"}, None
        )
        assert error is not None
        assert "Invalid labels Mon label" in error.error
        assert not FilteringLabel.objects.exists()

    def test_export_escaping_is_undone(self, base_context):
        consumer = FolderRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "'=Ops", "description": "'- item", "labels": "'-dash"}, None
        )
        assert error is None
        assert record_data["name"] == "=Ops"
        assert record_data["description"] == "- item"

    def test_no_labels_leaves_field_unset(self, base_context):
        consumer = FolderRecordConsumer(base_context)
        record_data, error = consumer.prepare_create({"name": "Plain"}, None)
        assert error is None
        assert "filtering_labels" not in record_data


# ─────────────────────────────────────────────────────────────────────────────
# FindingsAssessmentRecordConsumer
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestFindingsAssessmentConsumer:
    def _findings_context(
        self,
        domain_folder,
        admin_user,
        perimeter=None,
        perimeter_id=None,
        target_id=None,
        on_conflict=ConflictMode.STOP,
    ):
        request = MagicMock()
        request.user = admin_user
        request.META = {}
        request.headers.get.return_value = None
        return BaseContext(
            request=request,
            folder_id=str(domain_folder.id),
            folders_map={},
            on_conflict=on_conflict,
            perimeter_id=(
                str(perimeter_id or (perimeter.id if perimeter else "")) or None
            ),
            target_id=str(target_id) if target_id else None,
        )

    def test_create_context_fails_with_invalid_perimeter(
        self, domain_folder, admin_user
    ):
        ctx = self._findings_context(
            domain_folder,
            admin_user,
            perimeter_id="00000000-0000-0000-0000-000000000000",
        )
        consumer = FindingsAssessmentRecordConsumer(ctx)
        result = _run(
            FindingsAssessmentRecordConsumer,
            ctx,
            [{"name": "Finding A"}, {"name": "Finding B"}],
        )
        assert result.failed == 2
        assert result.created == 0

    def test_happy_path_creates_finding(self, domain_folder, admin_user):
        perimeter = Perimeter.objects.create(
            name="Test Perimeter", folder=domain_folder
        )
        ctx = self._findings_context(domain_folder, admin_user, perimeter=perimeter)
        result = _run(
            FindingsAssessmentRecordConsumer,
            ctx,
            [
                {
                    "name": "SQL Injection",
                    "severity": "high",
                    "ref_id": "FIND-001",
                    "status": "identified",
                }
            ],
        )
        assert result.created == 1
        assert FindingsAssessment.objects.filter(folder=domain_folder).exists()

    def test_folder_fallback_without_perimeter(self, domain_folder, admin_user):
        """Perimeter is optional: with no perimeter the explicit folder is used."""
        ctx = self._findings_context(domain_folder, admin_user)  # perimeter empty
        result = _run(
            FindingsAssessmentRecordConsumer,
            ctx,
            [{"name": "Orphan Finding", "ref_id": "FIND-NP", "status": "identified"}],
        )
        assert result.created == 1
        assert FindingsAssessment.objects.filter(folder=domain_folder).exists()

    @pytest.mark.parametrize("priority", ["P2", "p2", 2, "2"])
    def test_reads_exported_priority_label_and_recommendation(
        self, domain_folder, admin_user, priority
    ):
        """The xlsx export writes "P1".."P4" and a recommendation column."""
        ctx = self._findings_context(domain_folder, admin_user)
        result = _run(
            FindingsAssessmentRecordConsumer,
            ctx,
            [
                {
                    "name": "Weak key",
                    "ref_id": "F-001",
                    "status": "--",
                    "priority": priority,
                    "recommendation": "Rotate the key.",
                }
            ],
        )
        assert result.created == 1
        finding = Finding.objects.get(ref_id="F-001")
        assert finding.priority == 2
        assert finding.recommendation == "Rotate the key."

    def test_target_reuse_updates_existing_and_adds_new(
        self, domain_folder, admin_user
    ):
        """target_id reconciles into the existing container: matched findings
        update, unmatched rows create, no new container is made."""
        perimeter = Perimeter.objects.create(
            name="Reuse Perimeter", folder=domain_folder
        )
        # Seed an assessment with one finding.
        seed_ctx = self._findings_context(
            domain_folder, admin_user, perimeter=perimeter
        )
        _run(
            FindingsAssessmentRecordConsumer,
            seed_ctx,
            [
                {
                    "name": "Initial",
                    "ref_id": "F-1",
                    "observation": "old",
                    "status": "identified",
                }
            ],
        )
        fa = FindingsAssessment.objects.get(folder=domain_folder)
        assert fa.findings.count() == 1

        # Reconcile into it: update F-1, add F-2.
        target_ctx = self._findings_context(
            domain_folder,
            admin_user,
            target_id=fa.id,
            on_conflict=ConflictMode.UPDATE,
        )
        result = _run(
            FindingsAssessmentRecordConsumer,
            target_ctx,
            [
                {
                    "name": "Initial",
                    "ref_id": "F-1",
                    "observation": "new",
                    "status": "identified",
                },
                {"name": "Second", "ref_id": "F-2", "status": "identified"},
            ],
        )
        assert FindingsAssessment.objects.filter(folder=domain_folder).count() == 1
        assert result.updated == 1
        assert result.created == 1
        fa.refresh_from_db()
        assert fa.findings.count() == 2
        assert fa.findings.get(ref_id="F-1").observation == "new"

    def test_target_invalid_id_fails(self, domain_folder, admin_user):
        ctx = self._findings_context(
            domain_folder,
            admin_user,
            target_id="00000000-0000-0000-0000-000000000000",
        )
        result = _run(
            FindingsAssessmentRecordConsumer, ctx, [{"name": "X", "ref_id": "F-X"}]
        )
        assert result.failed == 1
        assert result.created == 0
        assert not FindingsAssessment.objects.filter(folder=domain_folder).exists()

    def test_target_not_accessible_fails(self, domain_folder, admin_user):
        """A real target the user cannot change must not be writable."""
        fa = FindingsAssessment.objects.create(name="Locked", folder=domain_folder)
        ctx = self._findings_context(domain_folder, admin_user, target_id=fa.id)
        with patch(
            "data_wizard.views.RoleAssignment._get_accessible_ids",
            return_value=[],
        ):
            result = FindingsAssessmentRecordConsumer(ctx).process_records(
                [{"name": "X", "ref_id": "F-X", "status": "identified"}]
            )
        assert result.failed == 1
        assert result.created == 0
        assert fa.findings.count() == 0

    def test_applied_controls_resolved_by_ref_id_and_name(
        self, domain_folder, admin_user
    ):
        ac1 = AppliedControl.objects.create(
            name="Patch A", ref_id="AC-P1", folder=domain_folder
        )
        ac2 = AppliedControl.objects.create(name="Patch B", folder=domain_folder)
        ctx = self._findings_context(domain_folder, admin_user)
        result = _run(
            FindingsAssessmentRecordConsumer,
            ctx,
            [
                {
                    "name": "SQL Injection",
                    "ref_id": "FIND-AC",
                    "applied_controls": "AC-P1|Patch B",
                }
            ],
        )
        assert result.created == 1
        finding = Finding.objects.get(ref_id="FIND-AC")
        assert set(finding.applied_controls.all()) == {ac1, ac2}

    def test_skip_duplicate_does_not_create_orphaned_applied_control(
        self, domain_folder, admin_user, all_accessible
    ):
        """A row that SKIP discards because its Finding already exists must
        never create a new applied control for it — the control would be
        created but never linked to anything."""
        perimeter = Perimeter.objects.create(
            name="Skip Dup Perimeter", folder=domain_folder
        )
        seed_ctx = self._findings_context(
            domain_folder, admin_user, perimeter=perimeter
        )
        _run(
            FindingsAssessmentRecordConsumer,
            seed_ctx,
            [{"name": "SQL Injection", "ref_id": "FIND-SKIP", "status": "identified"}],
        )
        fa = FindingsAssessment.objects.get(folder=domain_folder)

        skip_ctx = self._findings_context(
            domain_folder,
            admin_user,
            target_id=fa.id,
            on_conflict=ConflictMode.SKIP,
        )
        result = _run(
            FindingsAssessmentRecordConsumer,
            skip_ctx,
            [
                {
                    "name": "SQL Injection",
                    "ref_id": "FIND-SKIP",
                    "applied_controls": "Brand New Control",
                }
            ],
        )
        assert result.skipped == 1
        assert result.created == 0
        assert not AppliedControl.objects.filter(name="Brand New Control").exists()

    def test_stop_duplicate_does_not_create_orphaned_applied_control(
        self, domain_folder, admin_user, all_accessible
    ):
        """Same as above, but for STOP mode: the halted row must not leave an
        unlinked applied control behind either."""
        perimeter = Perimeter.objects.create(
            name="Stop Dup Perimeter", folder=domain_folder
        )
        seed_ctx = self._findings_context(
            domain_folder, admin_user, perimeter=perimeter
        )
        _run(
            FindingsAssessmentRecordConsumer,
            seed_ctx,
            [{"name": "SQL Injection", "ref_id": "FIND-STOP", "status": "identified"}],
        )
        fa = FindingsAssessment.objects.get(folder=domain_folder)

        stop_ctx = self._findings_context(
            domain_folder,
            admin_user,
            target_id=fa.id,
            on_conflict=ConflictMode.STOP,
        )
        result = _run(
            FindingsAssessmentRecordConsumer,
            stop_ctx,
            [
                {
                    "name": "SQL Injection",
                    "ref_id": "FIND-STOP",
                    "applied_controls": "Another New Control",
                }
            ],
        )
        assert result.stopped is True
        assert result.created == 0
        assert not AppliedControl.objects.filter(name="Another New Control").exists()

    def test_owner_resolved_by_user_email(self, domain_folder, admin_user):
        actor, _ = Actor.objects.get_or_create(user=admin_user)
        ctx = self._findings_context(domain_folder, admin_user)
        result = _run(
            FindingsAssessmentRecordConsumer,
            ctx,
            [
                {
                    "name": "SQL Injection",
                    "ref_id": "FIND-OWN",
                    "owner": admin_user.email,
                }
            ],
        )
        assert result.created == 1
        finding = Finding.objects.get(ref_id="FIND-OWN")
        assert list(finding.owner.all()) == [actor]

    def test_empty_owner_column_clears_existing_owners(self, domain_folder, admin_user):
        actor, _ = Actor.objects.get_or_create(user=admin_user)
        perimeter = Perimeter.objects.create(
            name="Owner Clear Perimeter", folder=domain_folder
        )
        seed_ctx = self._findings_context(
            domain_folder, admin_user, perimeter=perimeter
        )
        _run(
            FindingsAssessmentRecordConsumer,
            seed_ctx,
            [
                {
                    "name": "Initial",
                    "ref_id": "FIND-CLR",
                    "owner": admin_user.email,
                    "status": "identified",
                }
            ],
        )
        finding = Finding.objects.get(ref_id="FIND-CLR")
        assert list(finding.owner.all()) == [actor]

        fa = FindingsAssessment.objects.get(folder=domain_folder)
        update_ctx = self._findings_context(
            domain_folder,
            admin_user,
            target_id=fa.id,
            on_conflict=ConflictMode.UPDATE,
        )
        _run(
            FindingsAssessmentRecordConsumer,
            update_ctx,
            [
                {
                    "name": "Initial",
                    "ref_id": "FIND-CLR",
                    "owner": "",
                    "status": "identified",
                }
            ],
        )
        finding.refresh_from_db()
        assert finding.owner.count() == 0


# ─────────────────────────────────────────────────────────────────────────────
# VulnerabilityRecordConsumer — pipe/comma multi-value M2M
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestVulnerabilityPipeSeparatedM2M:
    def test_pipe_separated_applied_controls_resolved(
        self, base_context, domain_folder
    ):
        ac1 = AppliedControl.objects.create(
            name="Patch A", ref_id="AC-P1", folder=domain_folder
        )
        ac2 = AppliedControl.objects.create(
            name="Patch B", ref_id="AC-P2", folder=domain_folder
        )
        consumer = VulnerabilityRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Vuln", "applied_controls": "AC-P1|AC-P2"}, None
        )
        assert error is None
        assert ac1.id in record_data["applied_controls"]
        assert ac2.id in record_data["applied_controls"]

    def test_comma_separated_assets_resolved(self, base_context, domain_folder):
        a1 = Asset.objects.create(
            name="Server A", ref_id="AST-A1", folder=domain_folder
        )
        a2 = Asset.objects.create(
            name="Server B", ref_id="AST-A2", folder=domain_folder
        )
        consumer = VulnerabilityRecordConsumer(base_context)
        record_data, error = consumer.prepare_create(
            {"name": "Vuln", "assets": "AST-A1,AST-A2"}, None
        )
        assert error is None
        assert a1.id in record_data["assets"]
        assert a2.id in record_data["assets"]


# ─────────────────────────────────────────────────────────────────────────────
# UPDATE mode: M2M owner clear + serializer validation stopped flag
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestUpdateModeEdgeCases:
    def test_empty_owner_column_clears_existing_owners(
        self, update_context, domain_folder, admin_user
    ):
        ac = AppliedControl.objects.create(
            name="Firewall Rule", ref_id="AC-OWN-01", folder=domain_folder
        )
        actor, _ = Actor.objects.get_or_create(user=admin_user)
        ac.owner.add(actor)
        assert ac.owner.count() == 1

        _run(
            AppliedControlRecordConsumer,
            update_context,
            [{"name": "Firewall Rule", "ref_id": "AC-OWN-01", "owner": ""}],
        )

        ac.refresh_from_db()
        assert ac.owner.count() == 0

    def test_update_serializer_validation_failure_continues_processing(
        self, update_context, domain_folder
    ):
        AppliedControl.objects.create(
            name="Existing AC", ref_id="AC-STOP-01", folder=domain_folder
        )
        # UPDATE mode: a serializer validation failure records the error and
        # continues to the next record — stopped must remain False.
        result = _run(
            AppliedControlRecordConsumer,
            update_context,
            [
                {
                    "name": "Existing AC",
                    "ref_id": "AC-STOP-01",
                    "status": "INVALID_STATUS_XYZ",
                },
                {"name": "Second Record", "ref_id": "AC-STOP-02"},
            ],
        )
        assert result.stopped is False
        assert result.failed == 1
        assert result.created == 1


# ─────────────────────────────────────────────────────────────────────────────
# RiskAssessmentRecordConsumer — threats column
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestResolveThreats:
    """Threats link from the assessment's folder and its ancestors only."""

    @staticmethod
    def _resolve(value, user, folder):
        return _resolve_threats(value, ThreatLookup.build(user, folder))

    def test_library_threat_resolves_by_ref_id_or_name(
        self, admin_user, root_folder, domain_folder, all_accessible
    ):
        ransomware = Threat.objects.create(
            ref_id="ICT-001", name="Ransomware", folder=root_folder
        )
        resolved = self._resolve("ICT-001\nRANSOMWARE", admin_user, domain_folder)
        assert resolved.ids == [ransomware.id, ransomware.id]
        assert not resolved.failed

    def test_domain_threat_shadows_the_library_one(
        self, admin_user, root_folder, domain_folder, all_accessible
    ):
        Threat.objects.create(ref_id="ICT-001", name="Ransomware", folder=root_folder)
        local = Threat.objects.create(
            ref_id="ICT-001", name="Ransomware", folder=domain_folder
        )
        assert self._resolve("ICT-001", admin_user, domain_folder).ids == [local.id]

    def test_sibling_domain_threat_is_not_a_candidate(
        self, admin_user, domain_folder, other_folder, all_accessible
    ):
        Threat.objects.create(ref_id="T-01", name="Insider", folder=other_folder)
        resolved = self._resolve("T-01", admin_user, domain_folder)
        assert resolved.ids == []
        assert resolved.failed == ["T-01"]

    def test_tie_in_the_nearest_folder_is_ambiguous(
        self, admin_user, root_folder, domain_folder, all_accessible
    ):
        Threat.objects.create(ref_id="T-01", name="Insider", folder=root_folder)
        Threat.objects.create(ref_id="T-01", name="Insider", folder=domain_folder)
        Threat.objects.create(ref_id="T-01", name="Rogue admin", folder=domain_folder)
        resolved = self._resolve("T-01", admin_user, domain_folder)
        assert resolved.ids == []
        assert resolved.ambiguous == ["T-01"]
        assert not resolved.failed

    def test_threat_the_user_may_not_view_is_not_a_candidate(
        self, admin_user, root_folder, domain_folder
    ):
        hidden = Threat.objects.create(
            ref_id="ICT-001", name="Ransomware", folder=root_folder
        )

        def _all_but_hidden(user, perm_prefix, model, folder=None):
            return model.objects.exclude(id=hidden.id).values_list("id", flat=True)

        with patch(
            "data_wizard.views.RoleAssignment._get_accessible_ids",
            side_effect=_all_but_hidden,
        ):
            resolved = self._resolve("ICT-001", admin_user, domain_folder)
        assert resolved.failed == ["ICT-001"]


@pytest.mark.django_db
class TestRiskAssessmentConsumerThreats:
    @staticmethod
    def _prepare(base_context, folder, record):
        context = RiskAssessmentContext(
            risk_assessment=MagicMock(),
            folder=folder,
            matrix_mappings={"impact": {}, "probability": {}},
            threats=ThreatLookup.build(base_context.request.user, folder),
        )
        consumer = RiskAssessmentRecordConsumer(base_context)
        return consumer.prepare_create(record, context)

    def test_singular_threat_column_is_read(
        self, base_context, root_folder, domain_folder, all_accessible
    ):
        phishing = Threat.objects.create(
            ref_id="ICT-002", name="Phishing", folder=root_folder
        )
        data, error = self._prepare(
            base_context, domain_folder, {"name": "R1", "threat": "ICT-002"}
        )
        assert error is None
        assert data["threats"] == [phishing.id]

    def test_ambiguous_threat_warns_and_is_left_out(
        self, base_context, root_folder, domain_folder, all_accessible
    ):
        Threat.objects.create(ref_id="ICT-002", name="Phishing", folder=root_folder)
        Threat.objects.create(
            ref_id="ICT-002", name="Spear phishing", folder=root_folder
        )
        data, error = self._prepare(
            base_context, domain_folder, {"name": "R1", "threats": "ICT-002"}
        )
        assert error is not None and error.is_warning is True
        assert "Ambiguous threats" in error.error
        assert "threats" not in data
