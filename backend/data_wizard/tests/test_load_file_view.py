"""
Integration tests for the LoadFileView HTTP endpoint.

Endpoint: POST /api/data-wizard/load-file/
Auth: force_authenticate
File: raw body with Content-Disposition header (FileUploadParser)

Key headers:
  X-Model-Type     model type string (required)
  X-Folder-Id      target folder UUID
  X-On-Conflict    stop | skip | update (default: stop)

Pattern mirrors tprm/test/test_views.py:
  - Real DRF request through the full view stack
  - Unit-layer classes: RBAC patched via all_accessible fixture
  - RBAC-layer classes: real knox token + startup(), no RBAC patch
"""

import io

import openpyxl
import pandas as pd
import pytest

from core.models import (
    AppliedControl,
    Asset,
    Evidence,
    Incident,
    Perimeter,
    Policy,
    ReferenceControl,
    SecurityException,
    TaskTemplate,
    Threat,
    Vulnerability,
)
from data_wizard.tests.conftest import make_excel_file
from ebios_rm.models import ElementaryAction
from iam.models import Folder, User
from privacy.models import Processing
from rest_framework.test import APIClient
from tprm.models import Entity, EntityAssessment, Representative

URL = "/api/data-wizard/load-file/"


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _post(client, data: bytes, filename: str, model_type: str, folder_id=None, **extra):
    headers = {
        "HTTP_X_MODEL_TYPE": model_type,
        "HTTP_CONTENT_DISPOSITION": f"attachment; filename={filename}",
        "content_type": "application/octet-stream",
    }
    if folder_id:
        headers["HTTP_X_FOLDER_ID"] = str(folder_id)
    headers.update(extra)
    return client.post(URL, data=data, **headers)


def _csv(text: str) -> bytes:
    return text.encode()


def _assert_response_shape(body: dict):
    """Verify the standard response envelope is complete."""
    results = body.get("results", {})
    for key in ("created", "updated", "skipped", "failed", "stopped", "errors"):
        assert key in results, f"Missing key '{key}' in response results"


# ─────────────────────────────────────────────────────────────────────────────
# Request-level validation (no model needed, no RBAC patch needed)
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestRequestValidation:
    def test_no_data_returns_400(self, api_client):
        resp = api_client.post(URL, data=None, content_type="application/octet-stream")
        assert resp.status_code == 400
        assert "error" in resp.json()

    def test_unsupported_file_format_returns_400(self, api_client, domain_folder):
        resp = _post(api_client, b"garbage", "data.txt", "Asset", domain_folder.id)
        assert resp.status_code == 400
        assert resp.json()["error"] == "unsupportedFileFormat"

    def test_unknown_model_type_returns_400(self, api_client, domain_folder):
        resp = _post(
            api_client, _csv("name\nTest"), "data.csv", "NoSuchModel", domain_folder.id
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "UnknownModelType"

    def test_unauthenticated_returns_401_or_403(self, domain_folder):
        from rest_framework.test import APIClient

        anon = APIClient()
        resp = _post(anon, _csv("name\nX"), "data.csv", "Asset", domain_folder.id)
        assert resp.status_code in (401, 403)

    def test_response_envelope_shape(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nShapeTest,SHP-001\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
        )
        assert resp.status_code == 200
        _assert_response_shape(resp.json())


# ─────────────────────────────────────────────────────────────────────────────
# Conflict modes — tested on Asset as the representative model
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestConflictModes:
    def test_stop_mode_halts_on_duplicate(
        self, api_client, domain_folder, all_accessible
    ):
        Asset.objects.create(name="Web App", ref_id="AST-STOP", folder=domain_folder)
        resp = _post(
            api_client,
            _csv("name,ref_id\nWeb App,AST-STOP\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
        )
        body = resp.json()
        assert body["results"]["stopped"] is True
        assert body["results"]["failed"] == 1

    def test_skip_mode_ignores_duplicate(
        self, api_client, domain_folder, all_accessible
    ):
        Asset.objects.create(name="Web App", ref_id="AST-SKIP", folder=domain_folder)
        resp = _post(
            api_client,
            _csv("name,ref_id\nWeb App,AST-SKIP\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="skip",
        )
        body = resp.json()
        assert body["results"]["skipped"] == 1
        assert body["results"]["created"] == 0
        assert body["results"]["stopped"] is False

    def test_update_mode_patches_existing_record(
        self, api_client, domain_folder, all_accessible
    ):
        Asset.objects.create(
            name="Web App", ref_id="AST-UPD", folder=domain_folder, description="old"
        )
        resp = _post(
            api_client,
            _csv("name,ref_id,description\nWeb App,AST-UPD,new description\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="update",
        )
        assert resp.json()["results"]["updated"] == 1
        assert Asset.objects.get(ref_id="AST-UPD").description == "new description"

    def test_update_mode_renames_an_asset_matched_by_internal_id(
        self, api_client: APIClient, domain_folder: Folder, all_accessible: None
    ) -> None:
        """An asset is identified by ref_id and name together, so renaming one
        through an import goes through its internal_id."""
        asset = Asset.objects.create(
            name="Old Name", ref_id="AST-REF", folder=domain_folder
        )
        resp = _post(
            api_client,
            _csv(
                "internal_id,name,ref_id,description\n"
                f"{asset.id},New Name,AST-REF,updated\n"
            ),
            "a.csv",
            "Asset",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="update",
        )
        assert resp.json()["results"]["updated"] == 1
        asset.refresh_from_db()
        assert (asset.name, asset.description) == ("New Name", "updated")


# ─────────────────────────────────────────────────────────────────────────────
# CSV vs XLSX file detection
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestFileFormatDetection:
    def test_csv_accepted(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nCSV Asset,CSV-001\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1

    def test_xlsx_accepted(self, api_client, domain_folder, all_accessible):
        excel = make_excel_file(
            {"Sheet1": [{"name": "Excel Asset", "ref_id": "XLS-001"}]}
        )
        resp = _post(api_client, excel.read(), "a.xlsx", "Asset", domain_folder.id)
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1

    def test_csv_and_xlsx_produce_same_result(
        self, api_client, domain_folder, all_accessible
    ):
        resp_csv = _post(
            api_client,
            _csv("name,ref_id\nSame,SAME-001\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
        )
        Asset.objects.filter(ref_id="SAME-001").delete()

        excel = make_excel_file({"Sheet1": [{"name": "Same", "ref_id": "SAME-001"}]})
        resp_excel = _post(
            api_client, excel.read(), "a.xlsx", "Asset", domain_folder.id
        )

        assert resp_csv.json()["results"]["created"] == 1
        assert resp_excel.json()["results"]["created"] == 1


# ─────────────────────────────────────────────────────────────────────────────
# Per-model smoke tests — one create + response shape per model type
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestAssetEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id,type\nWeb App,AST-001,primary\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert Asset.objects.filter(ref_id="AST-001", folder=domain_folder).exists()

    def test_missing_name_fails(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client, _csv("ref_id\nAST-X\n"), "a.csv", "Asset", domain_folder.id
        )
        assert resp.json()["results"]["failed"] == 1

    def test_xlsx_create(self, api_client, domain_folder, all_accessible):
        excel = make_excel_file(
            {"Sheet1": [{"name": "Excel Asset", "ref_id": "AST-XLS"}]}
        )
        resp = _post(api_client, excel.read(), "a.xlsx", "Asset", domain_folder.id)
        assert resp.json()["results"]["created"] == 1


@pytest.mark.django_db
class TestAppliedControlEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nPatch Mgmt,AC-001\n"),
            "a.csv",
            "AppliedControl",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert AppliedControl.objects.filter(ref_id="AC-001").exists()

    def test_ref_id_deduplication_on_skip(
        self, api_client, domain_folder, all_accessible
    ):
        AppliedControl.objects.create(
            name="Original", ref_id="AC-DUP", folder=domain_folder
        )
        resp = _post(
            api_client,
            _csv("name,ref_id\nDifferent,AC-DUP\n"),
            "a.csv",
            "AppliedControl",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="skip",
        )
        assert resp.json()["results"]["skipped"] == 1
        assert AppliedControl.objects.get(ref_id="AC-DUP").name == "Original"


@pytest.mark.django_db
class TestVulnerabilityEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id,severity\nLog4Shell,CVE-2021-44228,critical\n"),
            "a.csv",
            "Vulnerability",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert Vulnerability.objects.filter(ref_id="CVE-2021-44228").exists()

    def test_deduplication_by_ref_id(self, api_client, domain_folder, all_accessible):
        Vulnerability.objects.create(
            name="Log4Shell", ref_id="CVE-SKIP", folder=domain_folder
        )
        resp = _post(
            api_client,
            _csv("name,ref_id\nDifferent,CVE-SKIP\n"),
            "a.csv",
            "Vulnerability",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="skip",
        )
        assert resp.json()["results"]["skipped"] == 1


@pytest.mark.django_db
class TestPerimeterEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nMain Scope,PRM-001\n"),
            "a.csv",
            "Perimeter",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert Perimeter.objects.filter(ref_id="PRM-001").exists()


@pytest.mark.django_db
class TestThreatEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nPhishing,THR-001\n"),
            "a.csv",
            "Threat",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert Threat.objects.filter(ref_id="THR-001").exists()


@pytest.mark.django_db
class TestReferenceControlEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nMFA Enforcement,RC-001\n"),
            "a.csv",
            "ReferenceControl",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert ReferenceControl.objects.filter(ref_id="RC-001").exists()


@pytest.mark.django_db
class TestPolicyEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nData Classification,POL-001\n"),
            "a.csv",
            "Policy",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert Policy.objects.filter(ref_id="POL-001").exists()


@pytest.mark.django_db
class TestSecurityExceptionEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nLegacy System,SE-001\n"),
            "a.csv",
            "SecurityException",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert SecurityException.objects.filter(ref_id="SE-001").exists()

    def test_ref_id_deduplication_on_skip(
        self, api_client, domain_folder, all_accessible
    ):
        SecurityException.objects.create(
            name="Original", ref_id="SE-DUP", folder=domain_folder
        )
        resp = _post(
            api_client,
            _csv("name,ref_id\nDifferent,SE-DUP\n"),
            "a.csv",
            "SecurityException",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="skip",
        )
        assert resp.json()["results"]["skipped"] == 1


@pytest.mark.django_db
class TestUserEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("email,first_name,last_name\nnewuser@test.com,New,User\n"),
            "a.csv",
            "User",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert User.objects.filter(email="newuser@test.com").exists()

    def test_missing_email_fails(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client, _csv("first_name\nAlice\n"), "a.csv", "User", domain_folder.id
        )
        assert resp.json()["results"]["failed"] == 1


@pytest.mark.django_db
class TestElementaryActionEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id,attack_stage\nPhishing Email,EA-001,know\n"),
            "a.csv",
            "ElementaryAction",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert ElementaryAction.objects.filter(
            ref_id="EA-001", folder=domain_folder
        ).exists()

    def test_ref_id_deduplication_on_skip(
        self, api_client, domain_folder, all_accessible
    ):
        ElementaryAction.objects.create(
            name="Original", ref_id="EA-DUP", folder=domain_folder
        )
        resp = _post(
            api_client,
            _csv("name,ref_id\nDifferent,EA-DUP\n"),
            "a.csv",
            "ElementaryAction",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="skip",
        )
        assert resp.json()["results"]["skipped"] == 1

    def test_xlsx_create(self, api_client, domain_folder, all_accessible):
        excel = make_excel_file(
            {"Sheet1": [{"name": "XLSX Action", "ref_id": "EA-XLS"}]}
        )
        resp = _post(
            api_client, excel.read(), "a.xlsx", "ElementaryAction", domain_folder.id
        )
        assert resp.json()["results"]["created"] == 1


@pytest.mark.django_db
class TestProcessingEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nHR Payroll,PRC-001\n"),
            "a.csv",
            "Processing",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert Processing.objects.filter(
            ref_id="PRC-001", folder=domain_folder
        ).exists()

    def test_ref_id_deduplication_on_skip(
        self, api_client, domain_folder, all_accessible
    ):
        Processing.objects.create(
            name="Original", ref_id="PRC-DUP", folder=domain_folder
        )
        resp = _post(
            api_client,
            _csv("name,ref_id\nDifferent,PRC-DUP\n"),
            "a.csv",
            "Processing",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="skip",
        )
        assert resp.json()["results"]["skipped"] == 1

    def test_xlsx_create(self, api_client, domain_folder, all_accessible):
        excel = make_excel_file(
            {"Sheet1": [{"name": "XLSX Processing", "ref_id": "PRC-XLS"}]}
        )
        resp = _post(api_client, excel.read(), "a.xlsx", "Processing", domain_folder.id)
        assert resp.json()["results"]["created"] == 1


@pytest.mark.django_db
class TestProcessingMultiSheetEndpoint:
    @pytest.fixture
    def pd_category(self, root_folder):
        from core.models import Terminology

        return Terminology.objects.filter(
            name="privacy_health_data",
            field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY,
        ).first() or Terminology.objects.create(
            name="privacy_health_data",
            field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY,
            is_visible=True,
            folder=root_folder,
        )

    def _workbook(self):
        return make_excel_file(
            {
                "Processing": [
                    {
                        "name": "HR Payroll",
                        "ref_id": "PRC-100",
                        "status": "privacy_draft",
                        "information_channel": "Intranet",
                        "usage_channel": "HR portal",
                    }
                ],
                "Purposes": [
                    {"name": "Salary payment", "legal_basis": "privacy_contract"}
                ],
                "Personal data": [
                    {
                        "name": "Health record",
                        "category": "privacy_health_data",
                        "deletion_policy": "privacy_anonymization",
                        "retention": "5 years",
                        "is_sensitive": True,
                    }
                ],
                "Data subjects": [
                    {"name": "Employees", "category": "privacy_employee"}
                ],
                "Data recipients": [
                    {"name": "Payroll provider", "category": "privacy_data_processor"}
                ],
                "Contractors": [
                    {
                        "name": "ACME Payroll",
                        "relationship_type": "privacy_data_processor",
                        "country": "FR",
                    }
                ],
                "Transfers": [
                    {
                        "name": "US transfer",
                        "country": "US",
                        "transfer_mechanism": "privacy_standard_contractual_clauses",
                    }
                ],
            }
        )

    def test_multi_sheet_create(
        self, api_client, domain_folder, all_accessible, pd_category
    ):
        resp = _post(
            api_client,
            self._workbook().read(),
            "a.xlsx",
            "Processing",
            domain_folder.id,
        )
        assert resp.status_code == 200
        results = resp.json()["results"]
        assert results["processing"]["created"] == 1
        for key in (
            "purposes",
            "personal_data",
            "data_subjects",
            "data_recipients",
            "contractors",
            "transfers",
        ):
            assert results[key]["created"] == 1, key

        processing = Processing.objects.get(ref_id="PRC-100", folder=domain_folder)
        assert processing.information_channel == "Intranet"
        assert processing.purposes.get().legal_basis == "privacy_contract"
        personal_data = processing.personal_data.get()
        assert personal_data.category == pd_category
        assert personal_data.is_sensitive is True
        assert personal_data.folder == domain_folder
        assert processing.data_subjects.get().category == "privacy_employee"
        assert processing.data_recipients.get().category == "privacy_data_processor"
        contractor = processing.contractors_involved.get()
        assert contractor.relationship_type == "privacy_data_processor"
        assert contractor.country == "FR"
        transfer = processing.data_transfers.get()
        assert transfer.country == "US"
        assert transfer.transfer_mechanism == "privacy_standard_contractual_clauses"

    def test_reimport_with_skip_deduplicates_children(
        self, api_client, domain_folder, all_accessible, pd_category
    ):
        _post(
            api_client,
            self._workbook().read(),
            "a.xlsx",
            "Processing",
            domain_folder.id,
        )
        resp = _post(
            api_client,
            self._workbook().read(),
            "a.xlsx",
            "Processing",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="skip",
        )
        results = resp.json()["results"]
        assert results["processing"]["skipped"] == 1
        for key in (
            "purposes",
            "personal_data",
            "data_subjects",
            "data_recipients",
            "contractors",
            "transfers",
        ):
            assert results[key]["skipped"] == 1, key

        processing = Processing.objects.get(ref_id="PRC-100")
        assert processing.purposes.count() == 1
        assert processing.personal_data.count() == 1
        assert processing.data_subjects.count() == 1
        assert processing.data_recipients.count() == 1
        assert processing.contractors_involved.count() == 1
        assert processing.data_transfers.count() == 1

    def test_choice_labels_accepted(self, api_client, domain_folder, all_accessible):
        excel = make_excel_file(
            {
                "Processing": [{"name": "Labelled", "ref_id": "PRC-101"}],
                "Purposes": [
                    {
                        "name": "Contractual",
                        "legal_basis": "Performance of a Contract",
                    }
                ],
                "Data subjects": [{"name": "Staff", "category": "Employee"}],
            }
        )
        resp = _post(api_client, excel.read(), "a.xlsx", "Processing", domain_folder.id)
        results = resp.json()["results"]
        assert results["purposes"]["created"] == 1
        assert results["data_subjects"]["created"] == 1
        processing = Processing.objects.get(ref_id="PRC-101")
        assert processing.purposes.get().legal_basis == "privacy_contract"
        assert processing.data_subjects.get().category == "privacy_employee"

    def test_unknown_reference_fails_row(
        self, api_client, domain_folder, all_accessible
    ):
        excel = make_excel_file(
            {
                "Processing": [{"name": "Bad refs", "ref_id": "PRC-102"}],
                "Contractors": [
                    {
                        "name": "Ghost",
                        "entity": "Nonexistent Entity",
                        "relationship_type": "privacy_data_processor",
                        "country": "FR",
                    }
                ],
            }
        )
        resp = _post(
            api_client,
            excel.read(),
            "a.xlsx",
            "Processing",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="skip",
        )
        results = resp.json()["results"]
        assert results["processing"]["created"] == 1
        assert results["contractors"]["failed"] == 1

    def test_child_sheets_without_processing_sheet_rejected(
        self, api_client, domain_folder, all_accessible
    ):
        excel = make_excel_file(
            {"Purposes": [{"name": "Orphan", "legal_basis": "privacy_consent"}]}
        )
        resp = _post(api_client, excel.read(), "a.xlsx", "Processing", domain_folder.id)
        assert "error" in resp.json()["results"]

    def test_multi_row_processing_sheet_warns(
        self, api_client, domain_folder, all_accessible
    ):
        excel = make_excel_file(
            {
                "Processing": [
                    {"name": "First", "ref_id": "PRC-A"},
                    {"name": "Second", "ref_id": "PRC-B"},
                ],
                "Purposes": [{"name": "P1", "legal_basis": "privacy_consent"}],
            }
        )
        resp = _post(api_client, excel.read(), "a.xlsx", "Processing", domain_folder.id)
        results = resp.json()["results"]
        assert "warning" in results
        assert results["processing"]["created"] == 2
        assert Processing.objects.get(ref_id="PRC-A").purposes.count() == 1
        assert Processing.objects.get(ref_id="PRC-B").purposes.count() == 0

    def test_uuid_reference_scoped_to_accessible_processings(
        self, base_context, domain_folder
    ):
        from unittest.mock import patch

        from data_wizard.views import PurposeRecordConsumer

        processing = Processing.objects.create(name="Hidden", folder=domain_folder)
        consumer = PurposeRecordConsumer(base_context)
        record = {"name": "P", "processing": str(processing.id)}

        with patch(
            "iam.models.RoleAssignment._get_accessible_ids",
            return_value=[],
        ):
            resolved, error = consumer._resolve_processing(record)
        assert resolved is None
        assert "Unknown processing" in error.error

        accessible_consumer = PurposeRecordConsumer(base_context)
        with patch(
            "iam.models.RoleAssignment._get_accessible_ids",
            return_value=[processing.id],
        ):
            resolved, error = accessible_consumer._resolve_processing(record)
        assert error is None
        assert resolved == processing

    def test_export_reimport_round_trip(self, knox_admin_client, domain_folder):
        from core.models import Terminology
        from privacy.models import (
            DataContractor,
            DataRecipient,
            DataSubject,
            DataTransfer,
            PersonalData,
            Purpose,
        )
        from tprm.models import Entity

        category = Terminology.objects.filter(
            field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY,
            name="privacy_health_data",
        ).first() or Terminology.objects.create(
            name="privacy_health_data",
            field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY,
            is_visible=True,
        )
        entity = Entity.objects.create(name="ACME Corp", folder=domain_folder)
        processing = Processing.objects.create(
            name="Round Trip", ref_id="PRC-RT", folder=domain_folder
        )
        Purpose.objects.create(
            name="Billing", legal_basis="privacy_contract", processing=processing
        )
        PersonalData.objects.create(
            name="Medical file",
            category=category,
            retention="3 years",
            deletion_policy="privacy_anonymization",
            processing=processing,
        )
        DataSubject.objects.create(
            name="Patients", category="privacy_customer", processing=processing
        )
        DataRecipient.objects.create(
            name="Lab", category="privacy_service_provider", processing=processing
        )
        DataContractor.objects.create(
            name="Host",
            entity=entity,
            relationship_type="privacy_data_processor",
            country="FR",
            processing=processing,
        )
        DataTransfer.objects.create(
            name="Backup",
            entity=entity,
            country="US",
            transfer_mechanism="privacy_binding_corporate_rules",
            processing=processing,
        )

        export = knox_admin_client.get(
            f"/api/privacy/processings/{processing.id}/export-xlsx/"
        )
        assert export.status_code == 200
        exported_bytes = export.getvalue()

        processing.delete()
        assert not Purpose.objects.filter(name="Billing").exists()

        resp = _post(
            knox_admin_client,
            exported_bytes,
            "export.xlsx",
            "Processing",
            domain_folder.id,
        )
        assert resp.status_code == 200
        results = resp.json()["results"]
        assert results["processing"]["created"] == 1
        for key in (
            "purposes",
            "personal_data",
            "data_subjects",
            "data_recipients",
            "contractors",
            "transfers",
        ):
            assert results[key]["created"] == 1, key

        recreated = Processing.objects.get(ref_id="PRC-RT", folder=domain_folder)
        assert recreated.purposes.get().legal_basis == "privacy_contract"
        assert recreated.personal_data.get().category == category
        assert recreated.personal_data.get().retention == "3 years"
        assert recreated.data_subjects.get().category == "privacy_customer"
        assert recreated.data_recipients.get().category == "privacy_service_provider"
        assert recreated.contractors_involved.get().entity == entity
        assert recreated.data_transfers.get().transfer_mechanism == (
            "privacy_binding_corporate_rules"
        )


@pytest.mark.django_db
class TestProcessingWorkbookLinks:
    """The Controllers and Security measures sheets, with real permissions."""

    @pytest.fixture
    def domains(self, app_ready):
        def domain(name, parent):
            return Folder.objects.create(
                name=name,
                parent_folder=parent,
                content_type=Folder.ContentType.DOMAIN,
                create_iam_groups=True,
            )

        source = domain("Source", app_ready)
        target = domain("Target", app_ready)
        hidden = domain("Hidden", app_ready)
        for folder in (source, target, hidden):
            Folder.create_default_ug_and_ra(folder)
        return source, target, hidden

    @pytest.fixture
    def analyst_client(self, domains):
        from iam.models import UserGroup
        from knox.models import AuthToken

        user = User.objects.create_user("links@datawizard.test")
        for folder in domains[:2]:
            UserGroup.objects.get(name="BI-UG-ANA", folder=folder).user_set.add(user)
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
        )
        return client

    @staticmethod
    def _import(client, folder, mode="stop", **sheets):
        titles = {"controllers": "Controllers", "measures": "Security measures"}
        row = {"name": "Hosting", "ref_id": "PRC-L", "role": "Data Processor"}
        workbook = {"Processing": [row | sheets.pop("processing", {})]}
        for key, names in sheets.items():
            workbook[titles[key]] = [{"name": name} for name in names]
        workbook["Purposes"] = [{"name": "P1", "legal_basis": "privacy_consent"}]
        resp = _post(
            client,
            make_excel_file(workbook).read(),
            "a.xlsx",
            "Processing",
            folder.id,
            HTTP_X_ON_CONFLICT=mode,
        )
        assert resp.status_code == 200
        return resp.json()["results"]

    def test_export_reimported_into_another_domain_keeps_links(
        self, analyst_client, domains
    ):
        source, target, _ = domains
        processing = Processing.objects.create(
            name="Hosting", ref_id="PRC-L", folder=source, role="privacy_data_processor"
        )
        clients = [
            Entity.objects.create(name=name, folder=source)
            for name in ("Client A, Inc.", "=Client B")
        ]
        control = AppliedControl.objects.create(name="Encryption", folder=source)
        processing.controllers.set(clients)
        processing.associated_controls.set([control])

        export = analyst_client.get(
            f"/api/privacy/processings/{processing.id}/export-xlsx/"
        )
        workbook = openpyxl.load_workbook(io.BytesIO(export.getvalue()))
        header = [cell.value for cell in workbook["Processing"][1]]
        workbook["Processing"].cell(2, header.index("domain") + 1).value = "Target"
        moved = io.BytesIO()
        workbook.save(moved)

        resp = _post(
            analyst_client, moved.getvalue(), "a.xlsx", "Processing", target.id
        )
        results = resp.json()["results"]
        assert results["controllers"]["created"] == 2
        assert results["security_measures"]["created"] == 1
        recreated = Processing.objects.get(ref_id="PRC-L", folder=target)
        assert set(recreated.controllers.all()) == set(clients)
        assert list(recreated.associated_controls.all()) == [control]

    def test_names_not_resolved_are_reported_and_do_not_stop_the_file(
        self, analyst_client, domains
    ):
        _, target, hidden = domains
        Entity.objects.create(name="Hidden client", folder=hidden)
        AppliedControl.objects.create(name="Hidden control", folder=hidden)
        known = AppliedControl.objects.create(name="Known", folder=target)

        results = self._import(
            analyst_client,
            target,
            controllers=["Hidden client", "No such client"],
            measures=["Hidden control", "Known", "No such control"],
        )
        # A hidden object and a missing one read the same
        assert [e["error"] for e in results["controllers"]["errors"]] == [
            "Unknown controller 'Hidden client'",
            "Unknown controller 'No such client'",
        ]
        assert [e["error"] for e in results["security_measures"]["errors"]] == [
            "Unknown applied control 'Hidden control'",
            "Unknown applied control 'No such control'",
        ]
        assert results["security_measures"]["created"] == 1
        assert results["purposes"]["created"] == 1
        processing = Processing.objects.get(ref_id="PRC-L")
        assert not processing.controllers.exists()
        assert list(processing.associated_controls.all()) == [known]

    def test_same_name_prefers_the_nearest_domain(self, analyst_client, domains):
        source, target, hidden = domains
        AppliedControl.objects.create(name="MFA", folder=hidden)
        elsewhere = AppliedControl.objects.create(name="MFA", folder=source)
        near = AppliedControl.objects.create(name="MFA", folder=target)
        for ref_id in ("B-1", "B-2"):
            AppliedControl.objects.create(name="Backup", ref_id=ref_id, folder=target)

        results = self._import(analyst_client, target, measures=["mfa", "Backup"])
        processing = Processing.objects.get(ref_id="PRC-L")
        assert list(processing.associated_controls.all()) == [near]
        assert [e["error"] for e in results["security_measures"]["errors"]] == [
            "Several objects match applied control 'Backup'"
        ]

        # Two rows of one name stand for two objects
        results = self._import(
            analyst_client, target, "skip", measures=["MFA", "MFA", "MFA"]
        )
        assert results["security_measures"]["created"] == 1
        assert results["security_measures"]["skipped"] == 2
        assert set(processing.associated_controls.all()) == {near, elsewhere}

    @pytest.mark.parametrize("mode", ["skip", "update"])
    def test_reimport_adds_links_and_removes_none(self, analyst_client, domains, mode):
        _, target, hidden = domains
        first = Entity.objects.create(name="First", folder=target)
        second = Entity.objects.create(name="Second", folder=target)
        unseen = Entity.objects.create(name="Unseen", folder=hidden)
        processing = Processing.objects.create(
            name="Hosting", ref_id="PRC-L", folder=target, role="privacy_data_processor"
        )
        processing.controllers.set([first, unseen])

        results = self._import(
            analyst_client, target, mode, controllers=["First", "Second"]
        )
        assert results["controllers"]["created"] == 1
        assert results["controllers"]["skipped"] == 1
        assert set(processing.controllers.all()) == {first, second, unseen}

    def test_controllers_of_a_controller_processing_are_reported(
        self, analyst_client, domains
    ):
        target = domains[1]
        Entity.objects.create(name="Client", folder=target)
        results = self._import(
            analyst_client,
            target,
            processing={"role": "Controller"},
            controllers=["Client"],
        )
        assert results["controllers"]["created"] == 0
        assert results["controllers"]["failed"] == 1
        assert not Processing.objects.get(ref_id="PRC-L").controllers.exists()

    @staticmethod
    def _import_references(client, folder, names, mode="skip"):
        """One contractor, one transfer and one personal data row per name."""
        from core.models import Terminology

        Terminology.objects.get_or_create(
            name="links_category",
            field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY,
            defaults={"is_visible": True},
        )
        workbook = {
            "Processing": [{"name": "Hosting", "ref_id": "PRC-L"}],
            "Contractors": [
                {
                    "entity": name,
                    "relationship_type": "privacy_data_processor",
                    "country": "FR",
                }
                for name in names
            ],
            "Transfers": [{"entity": name, "country": "US"} for name in names],
            "Personal data": [
                {"name": f"data {name}", "category": "links_category", "assets": name}
                for name in names
            ],
        }
        resp = _post(
            client,
            make_excel_file(workbook).read(),
            "a.xlsx",
            "Processing",
            folder.id,
            HTTP_X_ON_CONFLICT=mode,
        )
        assert resp.status_code == 200
        return resp.json()["results"]

    def test_hidden_and_missing_references_read_the_same(self, analyst_client, domains):
        _, target, hidden = domains
        secret = Entity.objects.create(name="Secret", folder=hidden)
        Asset.objects.create(name="Secret", folder=hidden)

        names = ["Secret", "Missing", str(secret.id)]
        results = self._import_references(analyst_client, target, names)
        for sheet, label in (
            ("contractors", "entity"),
            ("transfers", "entity"),
            ("personal_data", "asset"),
        ):
            assert [e["error"] for e in results[sheet]["errors"]] == [
                f"Unknown {label} '{name}'" for name in names
            ], sheet

    def test_references_ignore_hidden_namesakes_and_prefer_the_nearest(
        self, analyst_client, domains
    ):
        source, target, hidden = domains
        entities, assets = {}, {}
        for folder in (hidden, source, target):
            entities[folder] = Entity.objects.create(name="ACME", folder=folder)
            assets[folder] = Asset.objects.create(name="ACME", folder=folder)
        # Neither domain is above the target: no reason to pick one
        subdomain = Folder.objects.create(
            name="Source child",
            parent_folder=source,
            content_type=Folder.ContentType.DOMAIN,
        )
        for folder in (source, subdomain):
            Entity.objects.create(name="Twin", folder=folder)
            Asset.objects.create(name="Twin", folder=folder)

        by_id = str(entities[source].id)
        results = self._import_references(
            analyst_client, target, ["acme", "Twin", by_id]
        )
        processing = Processing.objects.get(ref_id="PRC-L")
        expected = {entities[target], entities[source]}
        assert {c.entity for c in processing.contractors_involved.all()} == expected
        assert {t.entity for t in processing.data_transfers.all()} == expected
        assert list(processing.personal_data.get().assets.all()) == [assets[target]]
        assert "Several objects match entity 'Twin'" in [
            e["error"] for e in results["contractors"]["errors"]
        ]
        assert "Several objects match asset 'Twin'" in [
            e["error"] for e in results["personal_data"]["errors"]
        ]

    def test_reimport_keeps_the_entity_and_asset_already_linked(
        self, analyst_client, domains
    ):
        source, target, _ = domains
        entity = Entity.objects.create(name="ACME", folder=source)
        asset = Asset.objects.create(name="ACME", folder=source)
        self._import_references(analyst_client, target, ["ACME"])
        Entity.objects.create(name="ACME", folder=target)
        Asset.objects.create(name="ACME", folder=target)

        results = self._import_references(analyst_client, target, ["ACME"], "update")
        assert results["contractors"]["updated"] == 1
        assert results["transfers"]["updated"] == 1
        processing = Processing.objects.get(ref_id="PRC-L")
        assert processing.contractors_involved.get().entity == entity
        assert processing.data_transfers.get().entity == entity
        assert list(processing.personal_data.get().assets.all()) == [asset]

    @staticmethod
    def _reimport(client, processing, edit=None):
        """Export the processing, then load the file back in update mode."""
        export = client.get(f"/api/privacy/processings/{processing.id}/export-xlsx/")
        workbook = openpyxl.load_workbook(io.BytesIO(export.getvalue()))
        if edit:
            edit(workbook)
        content = io.BytesIO()
        workbook.save(content)
        resp = _post(
            client,
            content.getvalue(),
            "a.xlsx",
            "Processing",
            processing.folder_id,
            HTTP_X_ON_CONFLICT="update",
        )
        assert resp.status_code == 200
        return resp.json()["results"]

    @staticmethod
    def _personal_data(processing, name, *assets):
        from core.models import Terminology
        from privacy.models import PersonalData

        category, _ = Terminology.objects.get_or_create(
            name="links_category",
            field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY,
            defaults={"is_visible": True},
        )
        row = PersonalData.objects.create(
            processing=processing, name=name, category=category
        )
        row.assets.set(assets)
        return row

    def test_update_keeps_each_row_on_its_own_namesake(self, analyst_client, domains):
        source, target, _ = domains
        processing = Processing.objects.create(name="Hosting", folder=target)
        near, far, also_near = (
            Asset.objects.create(name="DB", ref_id=ref_id, folder=folder)
            for ref_id, folder in (("1", target), ("2", source), ("3", target))
        )
        rows = {
            self._personal_data(processing, "one", near): {near},
            self._personal_data(processing, "two", far): {far},
            self._personal_data(processing, "three", also_near): {also_near},
            self._personal_data(processing, "all", near, far, also_near): {
                near,
                far,
                also_near,
            },
        }
        results = self._reimport(analyst_client, processing)
        assert results["personal_data"]["errors"] == []
        for row, assets in rows.items():
            assert set(row.assets.all()) == assets, row.name

    def test_update_reports_a_name_that_fits_several_of_the_row_links(
        self, analyst_client, domains
    ):
        target = domains[1]
        processing = Processing.objects.create(name="Hosting", folder=target)
        assets = [
            Asset.objects.create(name="DB", ref_id=ref_id, folder=target)
            for ref_id in "12"
        ]
        row = self._personal_data(processing, "one", *assets)

        def keep_one(workbook):
            sheet = workbook["Personal data"]
            header = [cell.value for cell in sheet[1]]
            sheet.cell(2, header.index("assets") + 1).value = "DB"

        results = self._reimport(analyst_client, processing, keep_one)
        assert [e["error"] for e in results["personal_data"]["errors"]] == [
            "Several objects match asset 'DB'"
        ]
        assert set(row.assets.all()) == set(assets)

    def test_update_never_writes_a_contractor_over_its_namesake(
        self, analyst_client, domains
    ):
        from privacy.models import DataContractor

        source, target, _ = domains
        processing = Processing.objects.create(name="Hosting", folder=target)
        near, far = (
            Entity.objects.create(name="ACME", folder=folder)
            for folder in (target, source)
        )

        def contractor(entity, relationship, description):
            return DataContractor.objects.create(
                processing=processing,
                entity=entity,
                relationship_type=relationship,
                description=description,
                country="FR",
            )

        contractor(near, "privacy_data_processor", "near")
        contractor(far, "privacy_sub_processor", "far")
        results = self._reimport(analyst_client, processing)
        assert results["contractors"]["updated"] == 2
        links = processing.contractors_involved.values_list("entity", "description")
        assert set(links) == {(near.id, "near"), (far.id, "far")}

        # Same relationship: nothing tells the two rows apart
        processing.contractors_involved.update(
            relationship_type="privacy_data_processor"
        )
        results = self._reimport(analyst_client, processing)
        assert results["contractors"]["updated"] == 0
        assert "Several objects match entity 'ACME'" in [
            e["error"] for e in results["contractors"]["errors"]
        ]
        assert set(links.all()) == {(near.id, "near"), (far.id, "far")}

    def test_update_keeps_the_links_the_export_left_out(self, analyst_client, domains):
        from privacy.models import DataContractor

        _, target, hidden = domains
        processing = Processing.objects.create(name="Hosting", folder=target)
        seen = Asset.objects.create(name="Seen", folder=target)
        secret = Asset.objects.create(name="Secret", folder=hidden)
        row = self._personal_data(processing, "one", seen, secret)
        for name, folder in (("Known", target), ("Secret", hidden)):
            DataContractor.objects.create(
                processing=processing,
                entity=Entity.objects.create(name=name, folder=folder),
                relationship_type="privacy_data_processor",
                description=name,
                country="FR",
            )

        self._reimport(analyst_client, processing)
        assert set(row.assets.all()) == {seen, secret}
        links = processing.contractors_involved.values_list(
            "entity__name", "description"
        )
        assert sorted(links) == [("Known", "Known"), ("Secret", "Secret")]

        # Two left-out entities: nothing tells their rows apart
        DataContractor.objects.create(
            processing=processing,
            entity=Entity.objects.create(name="Secret 2", folder=hidden),
            relationship_type="privacy_data_processor",
            description="Secret 2",
            country="FR",
        )
        results = self._reimport(analyst_client, processing)
        assert [e["error"] for e in results["contractors"]["errors"]] == [
            "Entity is blank and several existing rows match"
        ] * 2
        assert len(set(links.all())) == 3

    @pytest.mark.parametrize("names", [("Backup", "Support"), ("", "")])
    @pytest.mark.parametrize("mode", ["skip", "update"])
    def test_rows_with_a_blank_entity_never_replace_each_other(
        self, analyst_client, domains, mode, names
    ):
        """The model takes one such row per relationship type or country: the others
        are reported, not dropped or written over the first."""
        target = domains[1]
        rows = [
            {
                "name": name,
                "description": f"row {i}",
                "entity": "",
                "relationship_type": "privacy_data_processor",
                "country": "FR",
            }
            for i, name in enumerate(names)
        ]
        workbook = make_excel_file(
            {
                "Processing": [{"name": "Hosting", "ref_id": "PRC-L"}],
                "Contractors": rows,
                "Transfers": rows,
            }
        ).read()

        def load(conflict):
            resp = _post(
                analyst_client,
                workbook,
                "a.xlsx",
                "Processing",
                target.id,
                HTTP_X_ON_CONFLICT=conflict,
            )
            return resp.json()["results"]

        results = load(mode)
        processing = Processing.objects.get(ref_id="PRC-L")
        for sheet, manager in (
            ("contractors", processing.contractors_involved),
            ("transfers", processing.data_transfers),
        ):
            result = results[sheet]
            assert (result["created"], result["failed"]) == (1, 1), sheet
            assert (result["skipped"], result["updated"]) == (0, 0), sheet
            assert manager.get().description == "row 0"

    def test_changes_made_during_the_import_survive(
        self, analyst_client, domains, monkeypatch
    ):
        """Another request edits the processing once the import has resolved it."""
        from data_wizard.views import ProcessingSecurityMeasureLinkConsumer as Consumer

        source, target, _ = domains
        known = AppliedControl.objects.create(name="Known", folder=target)
        before, during = (
            AppliedControl.objects.create(name=name, folder=target)
            for name in ("Before the lock", "During the write")
        )
        resolve, write = Consumer._resolve_processing, Consumer._write_record

        def resolve_then_edit(self, record):
            processing, error = resolve(self, record)
            edited = Processing.objects.get(pk=processing.pk)
            edited.name, edited.folder = "Renamed", source
            edited.save()
            edited.associated_controls.add(before)
            return processing, error

        def add_then_write(self, data, instance=None):
            # Adding a link takes no lock on the processing (see privacy.dpia)
            Processing.objects.get(pk=instance.pk).associated_controls.add(during)
            return write(self, data, instance)

        monkeypatch.setattr(Consumer, "_resolve_processing", resolve_then_edit)
        monkeypatch.setattr(Consumer, "_write_record", add_then_write)
        results = self._import(analyst_client, target, measures=["Known"])
        assert results["security_measures"]["created"] == 1
        processing = Processing.objects.get(ref_id="PRC-L")
        assert (processing.name, processing.folder) == ("Renamed", source)
        assert set(processing.associated_controls.all()) == {known, before, during}

    def test_an_unresolved_reference_does_not_stop_the_file(
        self, analyst_client, domains
    ):
        target = domains[1]
        for model in (Entity, Asset):
            model.objects.create(name="Known", folder=target)
        for ref_id in "12":
            Asset.objects.create(name="Twin", ref_id=ref_id, folder=target)

        results = self._import_references(
            analyst_client, target, ["Missing", "Twin", "Known"], "stop"
        )
        for sheet in ("contractors", "transfers", "personal_data"):
            result = results[sheet]
            assert (result["created"], result["failed"]) == (1, 2), sheet
            assert not result["stopped"], sheet

        # A conflict still does
        results = self._import_references(analyst_client, target, ["Known"], "stop")
        assert results["processing"]["stopped"]

    def test_stop_never_reaches_the_sheets_of_a_failed_processing(
        self, analyst_client, domains
    ):
        target = domains[1]
        existing = Processing.objects.create(
            name="Hosting", ref_id="PRC-L", folder=target, role="privacy_data_processor"
        )
        results = self._import(
            analyst_client, target, processing={"controllers": "Missing"}
        )
        assert results["processing"]["failed"] == 1
        assert not existing.purposes.exists()

    def test_flat_list_goes_on_after_unknown_controllers(self, analyst_client, domains):
        rows = [
            {"name": name, "role": "Data Processor", "controllers": controllers}
            for name, controllers in (("KO", "Missing"), ("OK", ""))
        ]
        resp = _post(
            analyst_client,
            make_excel_file({"Sheet1": rows}).read(),
            "a.xlsx",
            "Processing",
            domains[1].id,
        )
        results = resp.json()["results"]
        assert (results["created"], results["failed"]) == (1, 1)

    def test_internal_id_tells_rows_apart(self, analyst_client, domains):
        from privacy.models import DataContractor

        source, target, hidden = domains
        processing = Processing.objects.create(name="Hosting", folder=target)
        contractors = [
            DataContractor.objects.create(
                processing=processing,
                entity=Entity.objects.create(name=f"Secret {i}", folder=hidden),
                relationship_type="privacy_data_processor",
                country="FR",
            )
            for i in range(2)
        ]
        far = Asset.objects.create(name="DB", folder=source)
        row = self._personal_data(processing, "old name", far)
        Asset.objects.create(name="DB", folder=target)

        workbook = {
            "Processing": [{"name": "Hosting"}],
            "Contractors": [
                {
                    "internal_id": str(contractor.id),
                    "entity": "",
                    "relationship_type": "privacy_data_processor",
                    "country": "FR",
                    "description": f"row {i}",
                }
                for i, contractor in enumerate(contractors)
            ],
            "Personal data": [
                {
                    "internal_id": str(row.id),
                    "name": "new name",
                    "category": "links_category",
                    "assets": "DB",
                }
            ],
        }
        resp = _post(
            analyst_client,
            make_excel_file(workbook).read(),
            "a.xlsx",
            "Processing",
            target.id,
            HTTP_X_ON_CONFLICT="update",
        )
        results = resp.json()["results"]
        assert results["personal_data"]["updated"] == 1
        assert list(row.assets.all()) == [far]
        for i, contractor in enumerate(contractors):
            contractor.refresh_from_db()
            assert contractor.description == f"row {i}", results["contractors"]

    def test_a_blank_entity_only_matches_a_row_of_the_same_name(
        self, analyst_client, domains
    ):
        from privacy.models import DataContractor

        _, target, hidden = domains
        processing = Processing.objects.create(name="Hosting", folder=target)
        row = DataContractor.objects.create(
            processing=processing,
            name="Backup",
            description="before",
            entity=Entity.objects.create(name="Secret", folder=hidden),
            relationship_type="privacy_data_processor",
            country="FR",
        )

        def update(name):
            def edit(workbook):
                sheet = workbook["Contractors"]
                header = [cell.value for cell in sheet[1]]
                sheet.cell(2, header.index("name") + 1).value = name
                sheet.cell(2, header.index("description") + 1).value = "after"

            result = self._reimport(analyst_client, processing, edit)["contractors"]
            row.refresh_from_db()
            return result["updated"], result["failed"], row.name, row.description

        assert update("Support") == (0, 1, "Backup", "before")
        assert update("Backup") == (1, 0, "Backup", "after")

    def test_update_keeps_names_that_look_like_formulas(self, analyst_client, domains):
        from privacy.models import DataContractor

        _, target, hidden = domains
        processing = Processing.objects.create(name="=Hosting", folder=target)
        purpose = processing.purposes.create(
            name="+Billing", legal_basis="privacy_consent"
        )
        contractor = DataContractor.objects.create(
            processing=processing,
            name="=Backup",
            entity=Entity.objects.create(name="Secret", folder=hidden),
            relationship_type="privacy_data_processor",
            country="FR",
        )
        results = self._reimport(analyst_client, processing)
        for sheet in ("processing", "purposes", "contractors"):
            assert (results[sheet]["updated"], results[sheet]["errors"]) == (1, [])
        for row, name in (
            (processing, "=Hosting"),
            (purpose, "+Billing"),
            (contractor, "=Backup"),
        ):
            row.refresh_from_db()
            assert row.name == name

    def test_a_row_without_entity_is_never_written_over_beside_a_namesake(
        self, analyst_client, domains
    ):
        """The exporter could not see ACME, this user can: the blank row of ACME and
        the one that has no entity look the same."""
        from privacy.models import DataContractor

        target = domains[1]
        processing = Processing.objects.create(
            name="Hosting", ref_id="PRC-L", folder=target
        )
        row = {
            "name": "Backup",
            "relationship_type": "privacy_data_processor",
            "country": "FR",
        }
        acme = Entity.objects.create(name="ACME", folder=target)
        for description, entity in (("none", None), ("acme", acme)):
            DataContractor.objects.create(
                processing=processing, description=description, entity=entity, **row
            )
        workbook = make_excel_file(
            {
                "Processing": [{"name": "Hosting", "ref_id": "PRC-L"}],
                "Contractors": [
                    {**row, "entity": "", "description": text}
                    for text in ("acme edited", "none edited")
                ],
            }
        )
        resp = _post(
            analyst_client,
            workbook.read(),
            "a.xlsx",
            "Processing",
            target.id,
            HTTP_X_ON_CONFLICT="update",
        )
        result = resp.json()["results"]["contractors"]
        assert (result["updated"], result["failed"]) == (0, 2)
        rows = processing.contractors_involved.values_list("description", flat=True)
        assert set(rows) == {"none", "acme"}

    @pytest.mark.parametrize("mode", ["stop", "skip", "update"])
    def test_sheets_are_not_imported_when_the_processing_row_fails(
        self, analyst_client, domains, mode
    ):
        target = domains[1]
        existing = Processing.objects.create(
            name="Hosting", ref_id="PRC-L", folder=target, role="privacy_data_processor"
        )
        AppliedControl.objects.create(name="Known", folder=target)
        results = self._import(
            analyst_client,
            target,
            mode,
            processing={"internal_id": "not-an-id"},
            measures=["Known"],
        )
        assert results["processing"]["failed"] == 1
        assert not existing.purposes.exists()
        assert not existing.associated_controls.exists()

    def test_links_need_view_at_the_time_they_are_added(
        self, analyst_client, domains, monkeypatch
    ):
        from data_wizard.views import ProcessingSecurityMeasureLinkConsumer as Consumer

        _, target, hidden = domains
        control = AppliedControl.objects.create(name="Known", folder=target)
        first, second = (
            Processing.objects.create(name=name, folder=target) for name in "AB"
        )
        link_rows = Consumer._link_rows

        def link_then_hide(self, *args):
            link_rows(self, *args)
            AppliedControl.objects.filter(pk=control.pk).update(folder=hidden)

        monkeypatch.setattr(Consumer, "_link_rows", link_then_hide)
        workbook = {
            "Processing": [{"name": "A"}],
            "Security measures": [
                {"name": "Known", "processing": str(processing.id)}
                for processing in (first, second)
            ],
        }
        resp = _post(
            analyst_client,
            make_excel_file(workbook).read(),
            "a.xlsx",
            "Processing",
            target.id,
            HTTP_X_ON_CONFLICT="skip",
        )
        result = resp.json()["results"]["security_measures"]
        assert (result["created"], result["failed"]) == (1, 1)
        assert first.associated_controls.exists()
        assert not second.associated_controls.exists()

    def test_sheets_go_to_the_processing_the_row_wrote(
        self, analyst_client, domains, monkeypatch
    ):
        """It is replaced under the same reference before its sheets are read."""
        from data_wizard.views import ProcessingRecordConsumer

        target = domains[1]
        AppliedControl.objects.create(name="Known", folder=target)
        process = ProcessingRecordConsumer.process_records

        def process_then_replace(self, records):
            result = process(self, records)
            Processing.objects.get(ref_id="PRC-L").delete()
            Processing.objects.create(name="Hosting", ref_id="PRC-L", folder=target)
            return result

        monkeypatch.setattr(
            ProcessingRecordConsumer, "process_records", process_then_replace
        )
        self._import(analyst_client, target, measures=["Known"])
        successor = Processing.objects.get(ref_id="PRC-L")
        assert not successor.associated_controls.exists()
        assert not successor.purposes.exists()

    def _reimport_list(self, client, folder, mode="update", edit=None):
        """Import the export of the table back into *folder*."""
        export = client.get("/api/privacy/processings/export_xlsx/")
        assert export.status_code == 200
        content = b"".join(export) if export.streaming else export.content
        if edit:
            workbook = openpyxl.load_workbook(io.BytesIO(content))
            edit(workbook.active)
            edited = io.BytesIO()
            workbook.save(edited)
            content = edited.getvalue()
        resp = _post(
            client, content, "a.xlsx", "Processing", folder.id, HTTP_X_ON_CONFLICT=mode
        )
        assert resp.status_code == 200
        return resp.json()["results"]

    def test_list_reimport_keeps_the_controllers_linked(self, analyst_client, domains):
        source, target, _ = domains
        far, near = (
            Entity.objects.create(name="Client", folder=folder)
            for folder in (source, target)
        )
        links = {"One": [far], "Both": [far, near]}
        for name, controllers in links.items():
            Processing.objects.create(
                name=name, folder=target, role="privacy_data_processor"
            ).controllers.set(controllers)
        results = self._reimport_list(analyst_client, target)
        assert (results["updated"], results["failed"]) == (2, 0)
        for name, controllers in links.items():
            processing = Processing.objects.get(name=name)
            assert set(processing.controllers.all()) == set(controllers), name

        # Recreated: a name listed twice still stands for two entities
        Processing.objects.all().delete()
        row = {
            "name": "Both",
            "role": "Data Processor",
            "controllers": "Client\nClient",
        }
        resp = _post(
            analyst_client,
            make_excel_file({"Sheet1": [row]}).read(),
            "a.xlsx",
            "Processing",
            target.id,
        )
        assert resp.json()["results"]["created"] == 1
        assert set(Processing.objects.get().controllers.all()) == {far, near}

    @pytest.mark.parametrize("export", ["workbook", "list"])
    def test_assignees_of_every_kind_survive_an_update(
        self, analyst_client, domains, export
    ):
        from core.models import Actor, Team

        source, target, _ = domains
        teams = [
            Team.objects.create(name="Legal, privacy", folder=f)
            for f in (source, target)
        ]
        entity = Entity.objects.create(name="Counsel", folder=target)
        user = User.objects.create_user(
            "dpo@datawizard.test", first_name="Dana", last_name="Poe"
        )
        actors = {Actor.objects.get(team=team) for team in teams} | {
            Actor.objects.get(entity=entity),
            Actor.objects.get(user=user),
        }
        processing = Processing.objects.create(name="Hosting", folder=target)
        processing.assigned_to.set(actors)

        def reimport(edit=None):
            if export == "list":
                return self._reimport_list(
                    analyst_client, target, edit=lambda sheet: edit and edit(sheet)
                )
            return self._reimport(
                analyst_client,
                processing,
                lambda workbook: edit and edit(workbook["Processing"]),
            )["processing"]

        def misspell(sheet):
            header = [cell.value for cell in sheet[1]]
            sheet.cell(2, header.index("assigned_to") + 1).value = "Counsel, Nobody"

        results = reimport()
        assert (results["updated"], results.get("warnings") or []) == (1, [])
        assert set(processing.assigned_to.all()) == actors

        # A name that matches nobody is reported, and nobody is unassigned
        results = reimport(misspell)
        assert results["updated"] == 1
        assert "Nobody" in str(results["warnings"])
        assert set(processing.assigned_to.all()) == actors

    def test_assigned_teams_match_even_when_not_viewable(self, analyst_client, domains):
        from core.models import Actor, Team

        _, target, hidden = domains
        processing = Processing.objects.create(name="Hosting", folder=target)
        secret, other = (
            Actor.objects.get(team=Team.objects.create(name=name, folder=hidden))
            for name in ("Hidden team", "Other hidden team")
        )
        bob = Actor.objects.get(team=Team.objects.create(name="Bob", folder=target))
        unseen = Actor.objects.get(
            entity=Entity.objects.create(name="Secret entity", folder=hidden)
        )
        processing.assigned_to.set([secret, bob, unseen])

        def reimport(cell=None):
            def edit(workbook):
                sheet = workbook["Processing"]
                column = [c.value for c in sheet[1]].index("assigned_to") + 1
                assert set(sheet.cell(2, column).value.split("\n")) >= {"Hidden team"}
                if cell:
                    sheet.cell(2, column).value = cell

            result = self._reimport(analyst_client, processing, edit)["processing"]
            return str(result.get("warnings") or ""), set(processing.assigned_to.all())

        assert reimport() == ("", {secret, bob, unseen})
        assert reimport("Hidden team") == ("", {secret, unseen})
        # Names the export does not show are neither linked nor confirmed
        for name in ("Other hidden team", "Secret entity"):
            warning, actors = reimport(f"Hidden team\n{name}")
            assert name in warning
            assert actors == {secret, unseen}
        assert other not in processing.assigned_to.all()

    @pytest.mark.parametrize("sheet", ["Contractors", "Transfers"])
    def test_a_blank_entity_that_collides_does_not_stop_the_file(
        self, analyst_client, domains, sheet
    ):
        from privacy.models import DataContractor, DataTransfer

        source, target, hidden = domains
        processing = Processing.objects.create(name="Hosting", folder=source)
        control = AppliedControl.objects.create(name="Encryption", folder=source)
        processing.associated_controls.add(control)
        for name, folder in (("Seen", source), ("Secret", hidden), ("Other", hidden)):
            entity = Entity.objects.create(name=name, folder=folder)
            common = {"processing": processing, "name": name, "entity": entity}
            if sheet == "Contractors":
                DataContractor.objects.create(
                    relationship_type="privacy_sub_processor", country="FR", **common
                )
            else:
                DataTransfer.objects.create(country="US", **common)
        if sheet == "Contractors":
            DataTransfer.objects.create(processing=processing, name="T", country="US")

        export = analyst_client.get(
            f"/api/privacy/processings/{processing.id}/export-xlsx/"
        )
        workbook = openpyxl.load_workbook(io.BytesIO(export.getvalue()))
        header = [cell.value for cell in workbook["Processing"][1]]
        workbook["Processing"].cell(2, header.index("domain") + 1).value = "Target"
        moved = io.BytesIO()
        workbook.save(moved)
        resp = _post(
            analyst_client, moved.getvalue(), "a.xlsx", "Processing", target.id
        )
        results = resp.json()["results"]
        result = results[sheet.lower()]
        # Blank rows come first in the export, so only the second one collides
        assert (result["created"], result["failed"]) == (2, 1)
        assert "Entity is blank" in result["errors"][0]["error"]
        copy = Processing.objects.get(folder=target)
        assert list(copy.associated_controls.all()) == [control]
        rows = {
            "Contractors": copy.contractors_involved,
            "Transfers": copy.data_transfers,
        }[sheet]
        assert set(rows.values_list("name", "entity__name")) == {
            ("Secret", None),
            ("Seen", "Seen"),
        }
        assert copy.data_transfers.exists()

    def test_padded_names_match_the_rows_they_created(self, analyst_client, domains):
        target = domains[1]
        workbook = {
            "Processing": [{"name": "Hosting "}],
            "Purposes": [{"name": "Billing ", "legal_basis": "privacy_consent"}],
            "Contractors": [
                {
                    "name": "Backup ",
                    "relationship_type": "privacy_data_processor",
                    "country": "FR",
                }
            ],
        }
        for outcome in ("created", "skipped"):
            resp = _post(
                analyst_client,
                make_excel_file(workbook).read(),
                "a.xlsx",
                "Processing",
                target.id,
                HTTP_X_ON_CONFLICT="skip",
            )
            results = resp.json()["results"]
            for sheet in ("processing", "purposes", "contractors"):
                assert results[sheet][outcome] == 1, (sheet, outcome, results[sheet])

    def test_assets_with_commas_in_their_names_survive_an_update(
        self, analyst_client, domains
    ):
        target = domains[1]
        processing = Processing.objects.create(name="Hosting", folder=target)
        assets = [
            Asset.objects.create(name=name, folder=target)
            for name in ("CRM, EU", "=DB", "Files")
        ]
        item = self._personal_data(processing, "CRM data", *assets)

        def by_commas(workbook):
            sheet = workbook["Personal data"]
            header = [cell.value for cell in sheet[1]]
            sheet.cell(2, header.index("assets") + 1).value = "Files, =DB\nCRM, EU"

        for edit in (None, by_commas):
            result = self._reimport(analyst_client, processing, edit)["personal_data"]
            assert (result["updated"], result["errors"]) == (1, [])
            assert set(item.assets.all()) == set(assets)

    def test_ref_id_tells_applied_controls_apart(self, analyst_client, domains):
        source, target, _ = domains
        processing = Processing.objects.create(name="Hosting", folder=source)
        controls = [
            AppliedControl.objects.create(name="Backup", ref_id=ref_id, folder=source)
            for ref_id in ("", "101", "102")
        ]
        processing.associated_controls.set(controls)
        export = analyst_client.get(
            f"/api/privacy/processings/{processing.id}/export-xlsx/"
        )
        workbook = openpyxl.load_workbook(io.BytesIO(export.getvalue()))
        header = [cell.value for cell in workbook["Processing"][1]]
        workbook["Processing"].cell(2, header.index("domain") + 1).value = "Target"
        sheet = workbook["Security measures"]
        header = [cell.value for cell in sheet[1]]
        refs = header.index("ref_id") + 1
        assert {sheet.cell(row, refs).value or "" for row in (2, 3, 4)} == {
            "",
            "101",
            "102",
        }
        sheet.cell(5, header.index("name") + 1).value = "Backup"
        sheet.cell(5, refs).value = "no-such-ref"
        moved = io.BytesIO()
        workbook.save(moved)
        resp = _post(
            analyst_client, moved.getvalue(), "a.xlsx", "Processing", target.id
        )
        result = resp.json()["results"]["security_measures"]
        copy = Processing.objects.get(folder=target)
        assert set(copy.associated_controls.all()) == set(controls)
        assert [e["error"] for e in result["errors"]] == [
            "Unknown applied control 'Backup' (no-such-ref)"
        ]

    def test_sheets_follow_the_internal_id_of_the_processing(
        self, analyst_client, domains
    ):
        target = domains[1]
        other, wanted = (
            Processing.objects.create(name=name, ref_id=ref_id, folder=target)
            for name, ref_id in (("Hosting", "PRC-L"), ("Other", "PRC-2"))
        )
        control = AppliedControl.objects.create(name="Known", folder=target)
        # The row names the first processing but identifies the second
        self._import(
            analyst_client,
            target,
            "skip",
            processing={"internal_id": str(wanted.id)},
            measures=["Known"],
        )
        assert list(wanted.associated_controls.all()) == [control]
        assert wanted.purposes.count() == 1
        assert not other.associated_controls.exists() and not other.purposes.exists()

    def test_the_nearest_domain_wins_over_the_exact_casing(
        self, analyst_client, domains
    ):
        source, target, _ = domains
        near = AppliedControl.objects.create(name="Mfa", folder=target)
        AppliedControl.objects.create(name="MFA", folder=source)
        upper = AppliedControl.objects.create(name="BACKUP", folder=target)
        AppliedControl.objects.create(name="Backup", ref_id="2", folder=target)

        self._import(analyst_client, target, measures=["MFA", "BACKUP"])
        processing = Processing.objects.get(ref_id="PRC-L")
        assert set(processing.associated_controls.all()) == {near, upper}

    def test_flat_controllers_column_only_sees_viewable_entities(
        self, analyst_client, domains
    ):
        source, target, hidden = domains
        for folder in (hidden, source):
            Entity.objects.create(name="Client A, Inc.", folder=folder)
        near = Entity.objects.create(name="Client A, Inc.", folder=target)
        other = Entity.objects.create(name="Client B", folder=source)
        Entity.objects.create(name="Secret", folder=hidden)

        def load(ref_id, controllers, mode="stop"):
            workbook = make_excel_file(
                {
                    "Sheet1": [
                        {
                            "name": ref_id,
                            "ref_id": ref_id,
                            "role": "Data Processor",
                            "controllers": controllers,
                        }
                    ]
                }
            )
            resp = _post(
                analyst_client,
                workbook.read(),
                "a.xlsx",
                "Processing",
                target.id,
                HTTP_X_ON_CONFLICT=mode,
            )
            return resp.json()["results"]

        assert load("OK", "Client A, Inc.\nClient B")["created"] == 1
        linked = Processing.objects.get(ref_id="OK").controllers.all()
        assert set(linked) == {near, other}
        # An update cannot unlink what the file cannot mention
        secret = Entity.objects.get(name="Secret")
        Processing.objects.get(ref_id="OK").controllers.add(secret)
        assert load("OK", "Client B", "update")["updated"] == 1
        assert set(linked.all()) == {other, secret}
        for name in ("Secret", "Missing"):
            assert load("KO", name)["errors"][0]["error"] == (
                f"Unknown controllers: {name}"
            )


# ─────────────────────────────────────────────────────────────────────────────
# Field-contract tests — prove each supported field round-trips correctly
# through a real file upload, not just a unit-layer consumer call.
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestAssetFieldContracts:
    def test_type_primary_alias_stored_as_pr(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,type\nApp Server,AST-FC-01,primary\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
        )
        assert Asset.objects.get(ref_id="AST-FC-01").type == "PR"

    def test_link_column_alias_stored_as_reference_link(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,link\nDB Server,AST-FC-02,https://wiki.example.com\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
        )
        assert (
            Asset.objects.get(ref_id="AST-FC-02").reference_link
            == "https://wiki.example.com"
        )

    def test_domain_column_resolves_to_correct_folder(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv(f"name,ref_id,domain\nStorage,AST-FC-03,{domain_folder.name}\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
        )
        assert Asset.objects.get(ref_id="AST-FC-03").folder == domain_folder

    def test_parent_asset_ref_id_linked_in_same_upload(
        self, api_client, domain_folder, all_accessible
    ):
        # Both parent and child are in the same CSV — proves the second-pass
        # batch linking in views.py (not just update-mode relation attachment).
        csv = (
            "name,ref_id,type,parent_asset_ref_id\n"
            "Parent Server,AST-PAR-01,primary,\n"
            "Child App,AST-CHD-01,primary,AST-PAR-01\n"
        )
        resp = _post(api_client, _csv(csv), "a.csv", "Asset", domain_folder.id)
        assert resp.json()["results"]["created"] == 2
        parent = Asset.objects.get(ref_id="AST-PAR-01")
        child = Asset.objects.get(ref_id="AST-CHD-01")
        assert parent in child.parent_assets.all()


@pytest.mark.django_db
class TestAppliedControlFieldContracts:
    def test_effort_alias_extra_small_stored_as_xs(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,effort\nPatch Cycle,AC-FC-01,extra small\n"),
            "a.csv",
            "AppliedControl",
            domain_folder.id,
        )
        assert AppliedControl.objects.get(ref_id="AC-FC-01").effort == "XS"

    def test_impact_text_alias_high_stored_as_4(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,impact\nFirewall,AC-FC-02,high\n"),
            "a.csv",
            "AppliedControl",
            domain_folder.id,
        )
        assert AppliedControl.objects.get(ref_id="AC-FC-02").control_impact == 4

    def test_reference_control_linked_by_ref_id(
        self, api_client, domain_folder, all_accessible
    ):
        rc = ReferenceControl.objects.create(
            name="MFA Policy", ref_id="RC-LINK-01", folder=domain_folder
        )
        _post(
            api_client,
            _csv("name,ref_id,reference_control\nMFA Impl,AC-FC-03,RC-LINK-01\n"),
            "a.csv",
            "AppliedControl",
            domain_folder.id,
        )
        assert AppliedControl.objects.get(ref_id="AC-FC-03").reference_control == rc

    def test_csf_function_uppercase_lowercased_on_import(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,csf_function\nFirewall Policy,AC-FC-04,PROTECT\n"),
            "a.csv",
            "AppliedControl",
            domain_folder.id,
        )
        assert AppliedControl.objects.get(ref_id="AC-FC-04").csf_function == "protect"


@pytest.mark.django_db
class TestPerimeterFieldContracts:
    def test_status_alias_stored_as_lc_status(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,status\nERP,PRM-FC-01,in_prod\n"),
            "a.csv",
            "Perimeter",
            domain_folder.id,
        )
        assert Perimeter.objects.get(ref_id="PRM-FC-01").lc_status == "in_prod"


@pytest.mark.django_db
class TestReferenceControlFieldContracts:
    def test_function_alias_maps_to_csf_function(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,function\nAccess Control,RC-FC-01,protect\n"),
            "a.csv",
            "ReferenceControl",
            domain_folder.id,
        )
        assert ReferenceControl.objects.get(ref_id="RC-FC-01").csf_function == "protect"

    def test_governance_alias_normalised_to_govern(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,function\nPolicy Doc,RC-FC-02,governance\n"),
            "a.csv",
            "ReferenceControl",
            domain_folder.id,
        )
        assert ReferenceControl.objects.get(ref_id="RC-FC-02").csf_function == "govern"


@pytest.mark.django_db
class TestSecurityExceptionFieldContracts:
    def test_severity_high_stored_as_3(self, api_client, domain_folder, all_accessible):
        _post(
            api_client,
            _csv("name,ref_id,severity\nRisk Accepted,SE-FC-01,high\n"),
            "a.csv",
            "SecurityException",
            domain_folder.id,
        )
        assert SecurityException.objects.get(ref_id="SE-FC-01").severity == 3

    def test_status_in_review_alias_stored_correctly(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,status\nLegacy App,SE-FC-02,in review\n"),
            "a.csv",
            "SecurityException",
            domain_folder.id,
        )
        assert SecurityException.objects.get(ref_id="SE-FC-02").status == "in_review"


@pytest.mark.django_db
class TestIncidentEndpoint:
    def test_create(self, api_client, domain_folder, all_accessible):
        resp = _post(
            api_client,
            _csv("name,ref_id\nData Breach,INC-001\n"),
            "a.csv",
            "Incident",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        assert Incident.objects.filter(ref_id="INC-001").exists()

    def test_severity_alias_major_stored_as_2(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,severity\nOutage,INC-FC-01,major\n"),
            "a.csv",
            "Incident",
            domain_folder.id,
        )
        assert Incident.objects.get(ref_id="INC-FC-01").severity == 2

    def test_status_alias_in_progress_stored_as_ongoing(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,status\nRansomware,INC-FC-02,in progress\n"),
            "a.csv",
            "Incident",
            domain_folder.id,
        )
        assert Incident.objects.get(ref_id="INC-FC-02").status == "ongoing"

    def test_detection_alias_internal_stored_as_internally_detected(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,detection\nPhishing,INC-FC-03,internal\n"),
            "a.csv",
            "Incident",
            domain_folder.id,
        )
        assert (
            Incident.objects.get(ref_id="INC-FC-03").detection == "internally_detected"
        )

    def test_bad_security_objectives_on_asset_yields_warning_not_error(
        self, api_client, domain_folder, all_accessible
    ):
        resp = _post(
            api_client,
            _csv("name,ref_id,security_objectives\nBadObj,AST-FC-WARN-01,bad_format\n"),
            "a.csv",
            "Asset",
            domain_folder.id,
        )
        body = resp.json()["results"]
        assert body["created"] == 1
        assert Asset.objects.filter(ref_id="AST-FC-WARN-01").exists()
        assert "warnings" in body


@pytest.mark.django_db
class TestVulnerabilityFieldContracts:
    def test_status_exploitable_stored_correctly(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,status\nLog4Shell,CVE-FC-01,exploitable\n"),
            "a.csv",
            "Vulnerability",
            domain_folder.id,
        )
        assert Vulnerability.objects.get(ref_id="CVE-FC-01").status == "exploitable"

    def test_status_not_exploitable_alias_stored_correctly(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,status\nLog4j,CVE-FC-03,not exploitable\n"),
            "a.csv",
            "Vulnerability",
            domain_folder.id,
        )
        assert Vulnerability.objects.get(ref_id="CVE-FC-03").status == "not_exploitable"

    def test_severity_critical_stored_correctly(
        self, api_client, domain_folder, all_accessible
    ):
        _post(
            api_client,
            _csv("name,ref_id,severity\nShellShock,CVE-FC-02,critical\n"),
            "a.csv",
            "Vulnerability",
            domain_folder.id,
        )
        assert Vulnerability.objects.get(ref_id="CVE-FC-02").severity == 4

    def test_applied_controls_linked_by_ref_id(
        self, api_client, domain_folder, all_accessible
    ):
        AppliedControl.objects.create(
            name="Patch Policy", ref_id="AC-VUL-01", folder=domain_folder
        )
        _post(
            api_client,
            _csv("name,ref_id,applied_controls\nHeartbleed,CVE-FC-04,AC-VUL-01\n"),
            "a.csv",
            "Vulnerability",
            domain_folder.id,
        )
        vuln = Vulnerability.objects.get(ref_id="CVE-FC-04")
        assert (
            AppliedControl.objects.get(ref_id="AC-VUL-01")
            in vuln.applied_controls.all()
        )

    def test_assets_linked_by_ref_id(self, api_client, domain_folder, all_accessible):
        Asset.objects.create(
            name="Web Server", ref_id="AST-VUL-01", folder=domain_folder
        )
        _post(
            api_client,
            _csv("name,ref_id,assets\nSpectre,CVE-FC-05,AST-VUL-01\n"),
            "a.csv",
            "Vulnerability",
            domain_folder.id,
        )
        vuln = Vulnerability.objects.get(ref_id="CVE-FC-05")
        assert Asset.objects.get(ref_id="AST-VUL-01") in vuln.assets.all()

    def test_security_exceptions_linked_by_ref_id(
        self, api_client, domain_folder, all_accessible
    ):
        SecurityException.objects.create(
            name="Risk Accepted", ref_id="SE-VUL-01", folder=domain_folder
        )
        _post(
            api_client,
            _csv("name,ref_id,security_exceptions\nMeltdown,CVE-FC-06,SE-VUL-01\n"),
            "a.csv",
            "Vulnerability",
            domain_folder.id,
        )
        vuln = Vulnerability.objects.get(ref_id="CVE-FC-06")
        assert (
            SecurityException.objects.get(ref_id="SE-VUL-01")
            in vuln.security_exceptions.all()
        )


@pytest.mark.django_db
class TestFolderEndpoint:
    def test_create_folder_in_domain_is_refused(
        self, api_client, domain_folder, all_accessible
    ):
        """Nesting is a PRO feature, so the community importer rejects the row rather
        than flattening it to the root. The enterprise edition covers the nested case.
        """
        resp = _post(
            api_client,
            _csv("name,domain\nNew Sub-Folder,Test Domain\n"),
            "folders.csv",
            "Folder",
            domain_folder.id,
        )
        assert resp.status_code == 200
        results = resp.json()["results"]
        assert results["created"] == 0
        assert results["failed"] == 1
        assert "subDomainsRequirePro" in str(results["errors"])
        from iam.models import Folder

        assert not Folder.objects.filter(name="New Sub-Folder").exists()

    def test_create_folder_without_domain_uses_root(
        self, api_client, root_folder, all_accessible
    ):
        resp = _post(
            api_client,
            _csv("name\nOrphan Folder\n"),
            "folders.csv",
            "Folder",
            root_folder.id,
        )
        assert resp.status_code == 200
        assert resp.json()["results"]["created"] == 1
        from iam.models import Folder

        created = Folder.objects.get(name="Orphan Folder")
        assert created.parent_folder == root_folder


# ─────────────────────────────────────────────────────────────────────────────
# Real auth + RBAC — no force_authenticate, no RBAC patching
# Uses startup() to initialize roles/groups exactly as production does.
# Mirrors app_tests/conftest.py authenticated_client pattern.
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestRealAuthAndRBAC:
    """
    Proves the full auth stack works end-to-end:
      knox middleware → user resolution → IsAuthenticated → view → RBAC
    No mocks or patches anywhere in this class.
    """

    def test_no_token_returns_401(self, app_ready, domain_folder):
        """Missing Authorization header must be rejected before the view runs."""
        from rest_framework.test import APIClient

        anon = APIClient()
        resp = _post(anon, _csv("name\nX\n"), "a.csv", "Asset", domain_folder.id)
        assert resp.status_code in (401, 403)

    def test_invalid_token_returns_401(self, app_ready, domain_folder):
        from rest_framework.test import APIClient

        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Token totally-invalid-token")
        resp = _post(client, _csv("name\nX\n"), "a.csv", "Asset", domain_folder.id)
        assert resp.status_code in (401, 403)

    def test_admin_can_create_asset_with_knox_token(self, knox_admin_client, app_ready):
        """
        Real admin token (BI-UG-ADM group) can create an asset through the
        real RBAC path without any patching.
        """
        folder = app_ready  # root folder returned by app_ready
        resp = _post(
            knox_admin_client,
            _csv("name,ref_id\nKnox Asset,KNOX-001\n"),
            "a.csv",
            "Asset",
            folder.id,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["results"]["created"] == 1
        assert Asset.objects.filter(ref_id="KNOX-001").exists()

    def test_admin_update_mode_sees_existing_record(self, knox_admin_client, app_ready):
        """
        With real RBAC, the admin's get_changeable_object_ids() returns the
        existing record so UPDATE mode can find and patch it.
        """
        folder = app_ready
        Asset.objects.create(
            name="Existing", ref_id="KNOX-UPD", folder=folder, description="old"
        )
        resp = _post(
            knox_admin_client,
            _csv("name,ref_id,description\nExisting,KNOX-UPD,new\n"),
            "a.csv",
            "Asset",
            folder.id,
            HTTP_X_ON_CONFLICT="update",
        )
        assert resp.json()["results"]["updated"] == 1
        assert Asset.objects.get(ref_id="KNOX-UPD").description == "new"

    def test_restricted_user_cannot_update_hidden_record(
        self, knox_restricted_client, app_ready
    ):
        # A user with no role assignments holds add_asset on no folder, so the
        # import is refused before any record is read or written.
        folder = app_ready
        asset = Asset.objects.create(
            name="Hidden Asset", ref_id="RBAC-001", folder=folder
        )
        resp = _post(
            knox_restricted_client,
            _csv("name,ref_id,description\nHidden Asset,RBAC-001,attempted update\n"),
            "a.csv",
            "Asset",
            folder.id,
            HTTP_X_ON_CONFLICT="update",
        )
        assert resp.status_code == 403
        asset.refresh_from_db()
        assert asset.description is None

    def test_restricted_user_cannot_create_in_any_folder(
        self, knox_restricted_client, app_ready, domain_folder
    ):
        for folder_id in (app_ready.id, domain_folder.id, None):
            resp = _post(
                knox_restricted_client,
                _csv("name,ref_id\nIntruder,INTRUDE-001\n"),
                "a.csv",
                "Asset",
                folder_id,
            )
            assert resp.status_code == 403
        assert not Asset.objects.filter(ref_id="INTRUDE-001").exists()

    def test_domain_column_cannot_escape_into_a_view_only_folder(self, app_ready):
        # The gate authorizes the X-Folder-Id folder, but a record's `domain`
        # column is resolved separately through the accessible-folders map.
        from knox.models import AuthToken
        from rest_framework.test import APIClient

        from iam.models import Folder, Role, RoleAssignment, User, UserGroup

        writable = Folder.objects.create(
            name="Writable",
            parent_folder=app_ready,
            content_type=Folder.ContentType.DOMAIN,
        )
        readonly = Folder.objects.create(
            name="Readonly",
            parent_folder=app_ready,
            content_type=Folder.ContentType.DOMAIN,
        )
        user = User.objects.create_user("split@datawizard.test")
        user.folder = app_ready
        user.save()
        for folder, role_name in ((writable, "BI-RL-ANA"), (readonly, "BI-RL-AUD")):
            group = UserGroup.objects.create(name=f"grp-{role_name}", folder=folder)
            group.user_set.add(user)
            assignment = RoleAssignment.objects.create(
                user_group=group,
                role=Role.objects.get(name=role_name),
                folder=folder,
                is_recursive=True,
            )
            assignment.perimeter_folders.add(folder)

        client = APIClient()
        _, token = AuthToken.objects.create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token}")

        resp = _post(
            client,
            _csv("name,domain\nESCAPED-ASSET,Readonly\n"),
            "a.csv",
            "Asset",
            writable.id,
        )
        assert resp.status_code == 200
        # Must fail loudly, not be silently redirected into the request folder.
        assert resp.json()["results"]["failed"] == 1
        assert resp.json()["results"]["created"] == 0
        assert not Asset.objects.filter(name="ESCAPED-ASSET").exists()

    def test_domain_scoped_user_can_import_without_a_folder_header(self, app_ready):
        # The wizard's domain selector is optional; rows carry their own domain.
        from knox.models import AuthToken
        from rest_framework.test import APIClient

        from iam.models import Folder, Role, RoleAssignment, User, UserGroup

        dom = Folder.objects.create(
            name="MyDomain",
            parent_folder=app_ready,
            content_type=Folder.ContentType.DOMAIN,
        )
        user = User.objects.create_user("dma@datawizard.test")
        user.folder = app_ready
        user.save()
        group = UserGroup.objects.create(name="grp-dma", folder=dom)
        group.user_set.add(user)
        assignment = RoleAssignment.objects.create(
            user_group=group,
            role=Role.objects.get(name="BI-RL-DMA"),
            folder=dom,
            is_recursive=True,
        )
        assignment.perimeter_folders.add(dom)

        client = APIClient()
        _, token = AuthToken.objects.create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token}")

        resp = _post(
            client,
            _csv("name,domain\nROW-SCOPED-ASSET,MyDomain\n"),
            "a.csv",
            "Asset",
            folder_id=None,
        )
        assert resp.status_code == 200
        assert Asset.objects.get(name="ROW-SCOPED-ASSET").folder_id == dom.id

    def test_restricted_user_cannot_import_users(
        self, knox_restricted_client, app_ready
    ):
        resp = _post(
            knox_restricted_client,
            _csv("email\nintruder@evil.test\n"),
            "u.csv",
            "User",
            app_ready.id,
        )
        assert resp.status_code == 403
        assert not User.objects.filter(email="intruder@evil.test").exists()


# TPRM import — EntityAssessments sheet linking an existing audit


def _make_audit(folder, name="Vendor Audit", ref_id="AUD-001"):
    from core.models import ComplianceAssessment, Framework, RequirementNode

    fw = Framework.objects.create(name=f"{name} FW", folder=folder)
    RequirementNode.objects.create(
        framework=fw,
        urn=f"urn:test:{ref_id}:req:1",
        ref_id="REQ1",
        assessable=True,
        folder=folder,
    )
    audit = ComplianceAssessment.objects.create(
        name=name,
        ref_id=ref_id,
        framework=fw,
        folder=folder,
    )
    audit.create_requirement_assessments()
    return audit


def _tprm_excel_with_audit(entity_ref_id, audit_ref_id=None, audit_name=None):
    row = {
        "entity_ref_id": entity_ref_id,
        "name": "Vendor Review",
    }
    if audit_ref_id is not None:
        row["audit_ref_id"] = audit_ref_id
    if audit_name is not None:
        row["audit_name"] = audit_name
    return make_excel_file(
        {
            "Entities": [
                {"ref_id": entity_ref_id, "name": "Vendor Corp", "description": ""}
            ],
            "EntityAssessments": [row],
        }
    )


@pytest.mark.django_db
class TestTprmEntityAssessmentAuditLink:
    def test_linking_relocates_audit_and_its_requirement_assessments(
        self, api_client, domain_folder, all_accessible
    ):
        from core.models import RequirementAssessment

        audit = _make_audit(domain_folder, name="Vendor Audit Move", ref_id="AUD-MOVE")
        original_folder_id = audit.folder_id

        excel = _tprm_excel_with_audit("ENT-MOVE", audit_ref_id="AUD-MOVE")
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        results = resp.json()["results"]
        assert results["entity_assessments"]["successful"] == 1, results[
            "entity_assessments"
        ]

        entity_assessment = EntityAssessment.objects.get(name="Vendor Review")
        audit.refresh_from_db()

        assert entity_assessment.compliance_assessment_id == audit.id
        assert audit.folder_id != original_folder_id
        assert audit.folder.parent_folder_id == entity_assessment.folder_id
        ra = RequirementAssessment.objects.get(compliance_assessment=audit)
        assert ra.folder_id == audit.folder_id

    def test_unknown_audit_ref_id_fails_the_row_only(
        self, api_client, domain_folder, all_accessible
    ):
        excel = _tprm_excel_with_audit("ENT-MISS", audit_ref_id="AUD-NOPE")
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        results = resp.json()["results"]
        assert results["entity_assessments"]["failed"] == 1
        assert not EntityAssessment.objects.filter(name="Vendor Review").exists()

    def test_unknown_audit_ref_id_does_not_fall_back_to_name(
        self, api_client, domain_folder, all_accessible
    ):
        """A typo'd audit_ref_id must fail the row, not silently link by name."""
        _make_audit(domain_folder, name="Real Audit", ref_id="AUD-REAL")

        excel = _tprm_excel_with_audit(
            "ENT-STRICT", audit_ref_id="AUD-TYPO", audit_name="Real Audit"
        )
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        results = resp.json()["results"]
        assert results["entity_assessments"]["failed"] == 1, results[
            "entity_assessments"
        ]
        assert not EntityAssessment.objects.filter(name="Vendor Review").exists()

    def test_audit_resolved_by_name_when_ref_id_absent(
        self, api_client, domain_folder, all_accessible
    ):
        audit = _make_audit(
            domain_folder, name="Vendor Audit ByName", ref_id="AUD-BYNAME"
        )
        original_folder_id = audit.folder_id

        excel = _tprm_excel_with_audit("ENT-BYNAME", audit_name="Vendor Audit ByName")
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        results = resp.json()["results"]
        assert results["entity_assessments"]["successful"] == 1, results[
            "entity_assessments"
        ]

        entity_assessment = EntityAssessment.objects.get(name="Vendor Review")
        audit.refresh_from_db()
        assert entity_assessment.compliance_assessment_id == audit.id
        assert audit.folder_id != original_folder_id

    def test_audit_ref_id_takes_precedence_over_audit_name(
        self, api_client, domain_folder, all_accessible
    ):
        """ref_id is tried first, name is only a fallback — same convention as elsewhere."""
        target = _make_audit(domain_folder, name="Target Audit", ref_id="AUD-TARGET")
        decoy = _make_audit(domain_folder, name="Decoy Audit", ref_id="AUD-DECOY")

        excel = _tprm_excel_with_audit(
            "ENT-PRECEDENCE", audit_ref_id="AUD-TARGET", audit_name="Decoy Audit"
        )
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        entity_assessment = EntityAssessment.objects.get(name="Vendor Review")
        assert entity_assessment.compliance_assessment_id == target.id
        assert entity_assessment.compliance_assessment_id != decoy.id

    def test_same_named_assessment_in_different_domain_does_not_collide(
        self, api_client, domain_folder, other_folder, all_accessible
    ):
        """Dedup must be scoped per-domain, like Entities/Contracts already are."""
        audit_a = _make_audit(domain_folder, name="Vendor Audit A", ref_id="AUD-X-A")
        audit_b = _make_audit(other_folder, name="Vendor Audit B", ref_id="AUD-X-B")

        excel_a = _tprm_excel_with_audit("ENT-CROSS", audit_ref_id="AUD-X-A")
        resp_a = _post(
            api_client, excel_a.read(), "tprm.xlsx", "TPRM", domain_folder.id
        )
        assert resp_a.status_code == 200, resp_a.json()
        assert resp_a.json()["results"]["entity_assessments"]["successful"] == 1

        # The entity itself is a global match by ref_id, so the second import
        # must opt into updating it rather than treating it as a conflict.
        excel_b = _tprm_excel_with_audit("ENT-CROSS", audit_ref_id="AUD-X-B")
        resp_b = _post(
            api_client,
            excel_b.read(),
            "tprm.xlsx",
            "TPRM",
            other_folder.id,
            HTTP_X_ON_CONFLICT="update",
        )
        assert resp_b.status_code == 200, resp_b.json()
        results_b = resp_b.json()["results"]["entity_assessments"]
        assert results_b["successful"] == 1, results_b

        assessments = list(EntityAssessment.objects.filter(name="Vendor Review"))
        assert len(assessments) == 2
        by_folder = {a.folder_id: a for a in assessments}
        assert (
            by_folder[domain_folder.id].compliance_assessment.ref_id == audit_a.ref_id
        )
        assert by_folder[other_folder.id].compliance_assessment.ref_id == audit_b.ref_id


# TPRM import — entities may have no ref_id; other sheets fall back to entity name


@pytest.mark.django_db
class TestTprmEntityResolutionByName:
    def test_entity_without_ref_id_is_created(
        self, api_client, domain_folder, all_accessible
    ):
        from tprm.models import Entity

        excel = make_excel_file(
            {"Entities": [{"name": "No RefId Corp", "description": ""}]}
        )
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        assert resp.json()["results"]["entities"]["successful"] == 1
        assert Entity.objects.filter(name="No RefId Corp").exists()

    def test_solution_resolves_provider_by_entity_name(
        self, api_client, domain_folder, all_accessible
    ):
        from tprm.models import Solution

        excel = make_excel_file(
            {
                "Entities": [{"name": "NameOnly Corp", "description": ""}],
                "Solutions": [
                    {
                        "ref_id": "SOL-NAME",
                        "name": "Some Solution",
                        "provider_entity_name": "NameOnly Corp",
                    }
                ],
            }
        )
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        results = resp.json()["results"]
        assert results["entities"]["successful"] == 1, results["entities"]
        assert results["solutions"]["successful"] == 1, results["solutions"]
        assert (
            Solution.objects.get(ref_id="SOL-NAME").provider_entity.name
            == "NameOnly Corp"
        )

    def test_contract_representative_and_entity_assessment_resolve_by_entity_name(
        self, api_client, domain_folder, all_accessible
    ):
        excel = make_excel_file(
            {
                "Entities": [{"name": "Full Flow Corp", "description": ""}],
                "Contracts": [
                    {
                        "ref_id": "CON-NAME",
                        "name": "Some Contract",
                        "provider_entity_name": "Full Flow Corp",
                    }
                ],
                "Representatives": [
                    {
                        "email": "contact@fullflow.test",
                        "provider_entity_name": "Full Flow Corp",
                    }
                ],
                "EntityAssessments": [
                    {"entity_name": "Full Flow Corp", "name": "Full Flow Review"}
                ],
            }
        )
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        results = resp.json()["results"]
        assert results["contracts"]["successful"] == 1, results["contracts"]
        assert results["representatives"]["successful"] == 1, results["representatives"]
        assert results["entity_assessments"]["successful"] == 1, results[
            "entity_assessments"
        ]

    def test_unresolvable_entity_reference_fails_the_row(
        self, api_client, domain_folder, all_accessible
    ):
        excel = make_excel_file(
            {
                "Solutions": [
                    {
                        "ref_id": "SOL-MISSING",
                        "name": "Orphan Solution",
                        "provider_entity_name": "Nobody Corp",
                    }
                ]
            }
        )
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        assert resp.json()["results"]["solutions"]["failed"] == 1

    def test_unknown_ref_id_fails_even_when_name_would_match(
        self, api_client, domain_folder, all_accessible
    ):
        """A typo'd ref_id must surface as an error, not silently bind by name."""
        excel = make_excel_file(
            {
                "Entities": [
                    {"ref_id": "ENT-42", "name": "Strict Corp", "description": ""}
                ],
                "Solutions": [
                    {
                        "ref_id": "SOL-STRICT",
                        "name": "Strict Solution",
                        "provider_entity_ref_id": "ENT-042",
                        "provider_entity_name": "Strict Corp",
                    }
                ],
            }
        )
        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        results = resp.json()["results"]
        assert results["entities"]["successful"] == 1, results["entities"]
        assert results["solutions"]["failed"] == 1, results["solutions"]


# ─────────────────────────────────────────────────────────────────────────────
# Representative `is_preferred` round-trip
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestRepresentativePreferredRoundTrip:
    def test_export_writes_the_preferred_flag(
        self, api_client: APIClient, domain_folder: Folder, all_accessible: None
    ) -> None:
        vendor = Entity.objects.create(name="Vendor", folder=domain_folder)
        Representative.objects.create(
            entity=vendor, email="lead@vendor.test", is_preferred=True
        )
        Representative.objects.create(entity=vendor, email="other@vendor.test")

        response = api_client.get("/api/entities/export_ecosystem/")

        assert response.status_code == 200
        rows = pd.read_excel(io.BytesIO(response.content), sheet_name="Representatives")
        assert dict(zip(rows["email"], rows["is_preferred"])) == {
            "lead@vendor.test": "Yes",
            "other@vendor.test": "No",
        }

    def test_list_export_writes_the_preferred_flag(
        self, api_client: APIClient, domain_folder: Folder, all_accessible: None
    ) -> None:
        vendor = Entity.objects.create(name="Vendor", folder=domain_folder)
        Representative.objects.create(
            entity=vendor, email="lead@vendor.test", is_preferred=True
        )

        response = api_client.get("/api/representatives/export_csv/")

        assert response.status_code == 200
        rows = pd.read_csv(io.StringIO(response.content.decode("utf-8-sig")), sep=";")
        assert rows.loc[0, "is_preferred"] == "Yes"

    def test_import_reads_the_preferred_flag(
        self, api_client: APIClient, domain_folder: Folder, all_accessible: None
    ) -> None:
        excel = make_excel_file(
            {
                "Entities": [{"name": "Vendor", "description": ""}],
                "Representatives": [
                    {
                        "email": "lead@vendor.test",
                        "provider_entity_name": "Vendor",
                        "is_preferred": "Yes",
                    },
                    {
                        "email": "other@vendor.test",
                        "provider_entity_name": "Vendor",
                        "is_preferred": "No",
                    },
                ],
            }
        )

        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        assert dict(Representative.objects.values_list("email", "is_preferred")) == {
            "lead@vendor.test": True,
            "other@vendor.test": False,
        }

    def test_import_without_the_column_keeps_the_flag(
        self, api_client: APIClient, domain_folder: Folder, all_accessible: None
    ) -> None:
        vendor = Entity.objects.create(name="Vendor", folder=domain_folder)
        Representative.objects.create(
            entity=vendor, email="lead@vendor.test", is_preferred=True
        )
        excel = make_excel_file(
            {
                "Entities": [{"name": "Vendor", "description": ""}],
                "Representatives": [
                    {
                        "email": "lead@vendor.test",
                        "provider_entity_name": "Vendor",
                        "role": "CISO",
                    }
                ],
            }
        )

        resp = _post(
            api_client,
            excel.read(),
            "tprm.xlsx",
            "TPRM",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="update",
        )

        assert resp.status_code == 200, resp.json()
        lead = Representative.objects.get(email="lead@vendor.test")
        assert (lead.role, lead.is_preferred) == ("CISO", True)

    def test_reimport_clears_the_flag(
        self, api_client: APIClient, domain_folder: Folder, all_accessible: None
    ) -> None:
        vendor = Entity.objects.create(name="Vendor", folder=domain_folder)
        Representative.objects.create(
            entity=vendor, email="lead@vendor.test", is_preferred=True
        )
        excel = make_excel_file(
            {
                "Entities": [{"name": "Vendor", "description": ""}],
                "Representatives": [
                    {
                        "email": "lead@vendor.test",
                        "provider_entity_name": "Vendor",
                        "is_preferred": "No",
                    }
                ],
            }
        )

        resp = _post(
            api_client,
            excel.read(),
            "tprm.xlsx",
            "TPRM",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="update",
        )

        assert resp.status_code == 200, resp.json()
        assert not Representative.objects.get(email="lead@vendor.test").is_preferred

    def test_import_rejects_an_unreadable_flag(
        self, api_client: APIClient, domain_folder: Folder, all_accessible: None
    ) -> None:
        excel = make_excel_file(
            {
                "Entities": [{"name": "Vendor", "description": ""}],
                "Representatives": [
                    {
                        "email": "lead@vendor.test",
                        "provider_entity_name": "Vendor",
                        "is_preferred": "Yse",
                    }
                ],
            }
        )

        resp = _post(api_client, excel.read(), "tprm.xlsx", "TPRM", domain_folder.id)

        assert resp.status_code == 200, resp.json()
        assert resp.json()["results"]["representatives"]["failed"] == 1
        assert not Representative.objects.filter(email="lead@vendor.test").exists()


# ─────────────────────────────────────────────────────────────────────────────
# TaskTemplate `enabled` round-trip
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTaskTemplateEnabledRoundTrip:
    """`enabled` must survive export -> re-import, in both directions."""

    def _summary(self, rows):
        return make_excel_file({"Summary": rows}, "tasks.xlsx").read()

    def test_import_sets_enabled_flag(self, api_client, domain_folder, all_accessible):
        rows = [
            {
                "ref_id": "PC-1",
                "name": "Retired control",
                "is_recurrent": "Yes",
                "schedule_frequency": "MONTHLY",
                "schedule_interval": 1,
                "enabled": "No",
            },
            {
                "ref_id": "PC-2",
                "name": "Live control",
                "is_recurrent": "Yes",
                "schedule_frequency": "MONTHLY",
                "schedule_interval": 1,
                "enabled": "Yes",
            },
        ]
        resp = _post(
            api_client,
            self._summary(rows),
            "tasks.xlsx",
            "TaskTemplate",
            domain_folder.id,
        )
        assert resp.status_code == 200
        assert TaskTemplate.objects.get(ref_id="PC-1").enabled is False
        assert TaskTemplate.objects.get(ref_id="PC-2").enabled is True

    def test_export_emits_enabled_and_reimport_restores_it(
        self, api_client, domain_folder, all_accessible
    ):
        TaskTemplate.objects.create(
            ref_id="PC-3",
            name="Retired control",
            folder=domain_folder,
            is_recurrent=True,
            enabled=False,
            schedule={"frequency": "MONTHLY", "interval": 1},
        )
        export = api_client.get("/api/task-templates/export_xlsx/")
        assert export.status_code == 200

        summary = openpyxl.load_workbook(io.BytesIO(export.content))["Summary"]
        header = [c.value for c in summary[1]]
        row = dict(zip(header, [c.value for c in summary[2]]))
        assert row["enabled"] == "No"

        # Flip it in the DB, then re-import the untouched export: the exported
        # "No" has to win, otherwise the round-trip silently re-enables it.
        TaskTemplate.objects.filter(ref_id="PC-3").update(enabled=True)
        resp = _post(
            api_client,
            export.content,
            "tasks.xlsx",
            "TaskTemplate",
            domain_folder.id,
            HTTP_X_ON_CONFLICT="update",
        )
        assert resp.status_code == 200
        assert TaskTemplate.objects.get(ref_id="PC-3").enabled is False


@pytest.mark.django_db
def test_task_import_ignores_progress_columns(
    api_client, domain_folder, all_accessible
):
    """Tasks have no progress: the column must not get in the way of an import."""
    workbook = openpyxl.Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary.append(["ref_id", "name", "progress"])
    summary.append(["PC-1", "Access review", 0.75])
    occurrences = workbook.create_sheet("1-Access review")
    occurrences.append(["due_date", "status", "progress_field"])
    occurrences.append(["2025-01-15", "completed", 1])
    for sheet in (summary, occurrences):
        sheet["C2"].number_format = "0%"
    content = io.BytesIO()
    workbook.save(content)

    resp = _post(
        api_client, content.getvalue(), "tasks.xlsx", "TaskTemplate", domain_folder.id
    )
    assert resp.status_code == 200
    assert not resp.json()["results"]["task_nodes"]["errors"]
    template = TaskTemplate.objects.get(ref_id="PC-1")
    assert template.tasknode_set.get(due_date="2025-01-15").status == "completed"


# ─────────────────────────────────────────────────────────────────────────────
# Evidence definitions + task-driven evidence creation, end to end
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestEvidenceImport:
    def test_import_evidence_definitions(
        self, api_client, domain_folder, all_accessible
    ):
        rows = [
            {
                "name": "Access review report",
                "description": "quarterly export",
                "status": "In review",
                "expiry_date": "2027-01-31",
            },
            {
                "name": "Firewall rule export",
                "description": "",
                "status": "missing",
                "expiry_date": "",
            },
        ]
        resp = _post(
            api_client,
            make_excel_file({"Sheet1": rows}, "evidences.xlsx").read(),
            "evidences.xlsx",
            "Evidence",
            domain_folder.id,
        )
        assert resp.status_code == 200, resp.json()
        first = Evidence.objects.get(name="Access review report")
        assert first.status == "in_review"
        assert str(first.expiry_date) == "2027-01-31"
        assert first.folder_id == domain_folder.id
        # Definitions only: nothing was deposited, so no revision is opened.
        assert first.revisions.count() == 0
        assert Evidence.objects.get(name="Firewall rule export").status == "missing"

    def test_evidence_template_is_downloadable(self, api_client):
        resp = api_client.get("/api/data-wizard/templates/Evidence/")
        assert resp.status_code == 200

    def test_task_import_creates_and_links_named_evidence(
        self, api_client, domain_folder, all_accessible
    ):
        rows = [
            {
                "ref_id": "PC-1",
                "name": "Firewall review",
                "is_recurrent": "Yes",
                "schedule_frequency": "MONTHLY",
                "schedule_interval": 3,
                "evidences": "Panorama export|Rule diff",
            }
        ]
        resp = _post(
            api_client,
            make_excel_file({"Summary": rows}, "tasks.xlsx").read(),
            "tasks.xlsx",
            "TaskTemplate",
            domain_folder.id,
        )
        assert resp.status_code == 200, resp.json()
        template = TaskTemplate.objects.get(ref_id="PC-1")
        assert sorted(e.name for e in template.evidences.all()) == [
            "Panorama export",
            "Rule diff",
        ]
        assert all(e.folder_id == domain_folder.id for e in template.evidences.all())

    def test_task_import_reuses_an_evidence_already_defined(
        self, api_client, domain_folder, all_accessible
    ):
        existing = Evidence.objects.create(
            name="Panorama export", folder=domain_folder, status="approved"
        )
        rows = [{"ref_id": "PC-2", "name": "T", "evidences": "panorama export"}]
        resp = _post(
            api_client,
            make_excel_file({"Summary": rows}, "tasks.xlsx").read(),
            "tasks.xlsx",
            "TaskTemplate",
            domain_folder.id,
        )
        assert resp.status_code == 200, resp.json()
        assert list(TaskTemplate.objects.get(ref_id="PC-2").evidences.all()) == [
            existing
        ]
        assert Evidence.objects.filter(name__iexact="panorama export").count() == 1


@pytest.mark.django_db
def test_egerie_import_names_malformed_xml(domain_folder):
    from data_wizard.views.load_file_ebios import EbiosRMImportMixin

    results = EbiosRMImportMixin()._process_ebios_rm_study_egerie_xml(
        None, io.BytesIO(b"<study"), domain_folder.id, None
    )

    assert results["errors"] == [{"error": "The file is not valid XML"}]
