"""The domain export follows links into other domains: what the exporting user
cannot view there is left out, counted, and the file still imports."""

import io
import json
import zipfile

import pytest
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile

from core.models import (
    AppliedControl,
    Asset,
    Evidence,
    EvidenceRevision,
    Perimeter,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    Vulnerability,
)
from ebios_rm.models import EbiosRMStudy
from iam.models import Folder, Role, RoleAssignment, User
from serdes.domain_io import export_domain, import_objects, process_uploaded_file
from tprm.models import Entity, EntityAssessment, Solution

pytestmark = pytest.mark.django_db


def make_domain(name):
    return Folder.objects.create(
        name=name,
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )


def user_on(folder, email):
    """Every right, on `folder` and below only."""
    user = User.objects.create(email=email, password="x")
    role = Role.objects.create(name=email)
    role.permissions.set(Permission.objects.all())
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=Folder.get_root_folder(), is_recursive=True
    )
    assignment.perimeter_folders.add(folder)
    return user


@pytest.fixture
def mine():
    return make_domain("Mine")


@pytest.fixture
def other():
    return make_domain("Other")


@pytest.fixture
def local_user(mine):
    return user_on(mine, "local@export.test")


@pytest.fixture
def admin_user():
    return user_on(Folder.get_root_folder(), "admin@export.test")


@pytest.fixture
def scenario(mine):
    levels = [{"id": 0, "name": "Low", "abbreviation": "L", "hexcolor": "#fff"}]
    matrix = RiskMatrix.objects.create(
        name="Custom matrix",
        urn="urn:test:risk:matrix:custom",
        folder=Folder.get_root_folder(),
        json_definition={
            "probability": levels,
            "impact": levels,
            "risk": levels,
            "grid": [[0]],
        },
    )
    return RiskScenario.objects.create(
        name="Own scenario",
        risk_assessment=RiskAssessment.objects.create(
            name="Own assessment",
            folder=mine,
            risk_matrix=matrix,
            perimeter=Perimeter.objects.create(name="Scope", folder=mine),
        ),
    )


def link_objects(scenario, folder, prefix):
    control = AppliedControl.objects.create(name=f"{prefix}-control", folder=folder)
    asset = Asset.objects.create(name=f"{prefix}-asset", folder=folder)
    vulnerability = Vulnerability.objects.create(name=f"{prefix}-vuln", folder=folder)
    evidence = Evidence.objects.create(name=f"{prefix}-evidence", folder=folder)
    revision = EvidenceRevision.objects.create(evidence=evidence, folder=folder)
    revision.attachment.save(f"{prefix}.txt", ContentFile(f"{prefix}-file".encode()))
    control.evidences.add(evidence)
    scenario.applied_controls.add(control)
    scenario.assets.add(asset)
    scenario.vulnerabilities.add(vulnerability)


def content_of(response):
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return b"".join(archive.read(name) for name in archive.namelist()).decode()


def dump_of(response):
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return json.loads(archive.read("data.json"))


def names(dump, model):
    return {o["fields"]["name"] for o in dump["objects"] if o["model"] == model}


def import_back(response, admin_user):
    """As on another instance, where the custom matrix does not exist either."""
    RiskMatrix.objects.filter(urn="urn:test:risk:matrix:custom").delete()
    return import_objects(
        process_uploaded_file(io.BytesIO(response.content)),
        domain_name="Imported",
        load_missing_libraries=True,
        user=admin_user,
    )


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def test_linked_objects_of_a_hidden_domain_are_left_out(
    scenario, mine, other, local_user, admin_user
):
    link_objects(scenario, mine, "own")
    link_objects(scenario, other, "secret")

    response = export_domain(mine, local_user)

    content = content_of(response)
    assert "secret" not in content
    for kind in ("control", "asset", "vuln", "evidence", "file"):
        assert f"own-{kind}" in content
    # Control, asset, vulnerability, evidence and its revision.
    assert response["X-Hidden-Objects"] == "5"
    assert dump_of(response)["meta"]["hidden_objects"] == 5

    mine.delete()
    assert import_back(response, admin_user)["hidden_objects"] == 5
    imported = RiskScenario.objects.get(name="Own scenario")
    assert [c.name for c in imported.applied_controls.all()] == ["own-control"]
    assert [a.name for a in imported.assets.all()] == ["own-asset"]


def test_nothing_is_left_out_for_who_sees_everything(scenario, mine, other, admin_user):
    link_objects(scenario, other, "shared")

    response = export_domain(mine, admin_user)

    content = content_of(response)
    for kind in ("control", "asset", "vuln", "evidence", "file"):
        assert f"shared-{kind}" in content
    assert response["X-Hidden-Objects"] == "0"


def test_what_needs_a_hidden_object_goes_with_it(mine, other, local_user, admin_user):
    hidden = Entity.objects.create(name="secret-vendor", folder=other)
    own = Entity.objects.create(name="own-vendor", folder=mine)
    for entity in (hidden, own):
        EntityAssessment.objects.create(
            name=f"Review of {entity.name}",
            entity=entity,
            folder=mine,
            perimeter=Perimeter.objects.create(name=entity.name, folder=mine),
        )
    Solution.objects.create(name="secret-solution", provider_entity=hidden)
    Solution.objects.create(
        name="own-solution", provider_entity=own, recipient_entity=hidden
    )

    response = export_domain(mine, local_user)

    dump = dump_of(response)
    assert names(dump, "tprm.entity") == {"own-vendor"}
    assert names(dump, "tprm.entityassessment") == {"Review of own-vendor"}
    assert names(dump, "tprm.solution") == {"own-solution"}
    mine.delete()
    import_back(response, admin_user)
    assert Solution.objects.get(name="own-solution").recipient_entity is None


def test_a_risk_assessment_from_a_study_of_another_domain_imports(
    scenario, mine, other, local_user, admin_user
):
    """The study stays behind, and the import failed looking it up."""
    study = EbiosRMStudy.objects.create(
        name="secret-study",
        folder=other,
        risk_matrix=scenario.risk_assessment.risk_matrix,
    )
    RiskAssessment.objects.filter(pk=scenario.risk_assessment_id).update(
        ebios_rm_study=study
    )

    response = export_domain(mine, local_user)

    assert "secret-study" not in content_of(response)
    mine.delete()
    other.delete()
    import_back(response, admin_user)
    assert RiskAssessment.objects.get(name="Own assessment").ebios_rm_study is None


def test_definitions_that_exported_work_needs_are_kept(
    scenario, mine, local_user, admin_user
):
    """The user has no right on the global domain, where these two live."""
    study = EbiosRMStudy.objects.create(
        name="Own study", folder=mine, risk_matrix=scenario.risk_assessment.risk_matrix
    )
    assert study.reference_entity.builtin

    response = export_domain(mine, local_user)

    dump = dump_of(response)
    assert names(dump, "core.riskmatrix") == {"Custom matrix"}
    assert names(dump, "ebios_rm.ebiosrmstudy") == {"Own study"}
    assert names(dump, "core.riskassessment") == {"Own assessment"}
    assert dump["meta"]["hidden_objects"] == 0
