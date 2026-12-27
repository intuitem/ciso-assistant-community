"""The BIA import only reaches objects the importer can view and edit."""

import io

import openpyxl
import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import Asset, Perimeter, RiskMatrix, StoredLibrary
from core.startup import startup
from iam.models import Folder, User, UserGroup
from resilience.models import (
    AssetAssessment,
    BusinessImpactAnalysis,
    EscalationThreshold,
)


@pytest.fixture
def setup(db):
    startup(sender=None)
    StoredLibrary.objects.get(
        urn="urn:intuitem:risk:library:risk-matrix-4x4-ebios-rm"
    ).load()
    matrix = RiskMatrix.objects.get(
        urn="urn:intuitem:risk:matrix:risk-matrix-4x4-ebios-rm"
    )
    domains = {}
    for name in ("own", "foreign"):
        domain = domains[name] = Folder.objects.create(
            name=name,
            content_type="DO",
            parent_folder=Folder.get_root_folder(),
            create_iam_groups=True,
        )
        Folder.create_default_ug_and_ra(domain)
        perimeter = Perimeter.objects.create(name=f"{name}-p", folder=domain)
        for suffix, locked in (("bia", False), ("locked", True)):
            BusinessImpactAnalysis.objects.create(
                name=f"{name}-{suffix}",
                folder=domain,
                perimeter=perimeter,
                risk_matrix=matrix,
                is_locked=locked,
            )
        Asset.objects.create(name=f"{name}-asset", folder=domain)
    user = User.objects.create_user("importer@tests.com")
    UserGroup.objects.get(name="BI-UG-ANA", folder=domains["own"]).user_set.add(user)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client, domains["own"], matrix


def import_threshold(setup, bia, asset, point_in_time="3600"):
    client, folder, matrix = setup
    workbook = openpyxl.Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary.append(["name", "risk_matrix_name"])
    summary.append(["own-bia", matrix.name])
    sheet = workbook.create_sheet("t - thresholds")
    sheet.append(["bia", "asset", "point_in_time", "quanti_impact"])
    sheet.append([bia, asset, point_in_time, "10"])
    content = io.BytesIO()
    workbook.save(content)
    response = client.post(
        "/api/data-wizard/load-file/",
        data=content.getvalue(),
        content_type="application/octet-stream",
        HTTP_X_MODEL_TYPE="BusinessImpactAnalysis",
        HTTP_X_FOLDER_ID=str(folder.id),
        HTTP_X_ON_CONFLICT="skip",
        HTTP_CONTENT_DISPOSITION="attachment; filename=bia.xlsx",
    )
    assert response.status_code == 200, response.content
    return response.json()["results"]["escalation_thresholds"]


@pytest.mark.parametrize(
    "bia, asset",
    [
        ("foreign-bia", "own-asset"),
        ("own-bia", "foreign-asset"),
        ("own-locked", "own-asset"),
    ],
)
def test_rejected_threshold_leaves_nothing_behind(setup, bia, asset):
    result = import_threshold(setup, bia, asset)
    assert result["successful"] == 0
    assert result["errors"]
    assert not AssetAssessment.objects.exists()


def test_foreign_objects_read_as_missing(setup):
    foreign = import_threshold(setup, "foreign-bia", "own-asset")["errors"]
    missing = import_threshold(setup, "missing-bia", "own-asset")["errors"]
    assert foreign[0]["error"].replace("foreign", "missing") == missing[0]["error"]


def test_threshold_creates_its_assessment_once(setup):
    for point_in_time in ("3600", "7200"):
        result = import_threshold(setup, "own-bia", "own-asset", point_in_time)
        assert result["successful"] == 1, result
    assessment = AssetAssessment.objects.get()
    assert assessment.folder == setup[1]
    assert EscalationThreshold.objects.filter(asset_assessment=assessment).count() == 2
