"""User-entered fields that used to be dropped by a domain export / import."""

import io
from decimal import Decimal

import pytest

from core.models import (
    AppliedControl,
    Asset,
    ComplianceAssessment,
    Evidence,
    Finding,
    FindingsAssessment,
    Framework,
    Incident,
    Perimeter,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    SecurityException,
    StoredLibrary,
    Terminology,
)
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
from resilience.models import (
    AssetAssessment,
    BusinessImpactAnalysis,
    EscalationThreshold,
)
from serdes.domain_io import export_domain, import_objects, process_uploaded_file
from tprm.models import Entity, EntityAssessment

SOURCE, TARGET = "DFX Source", "DFX Imported"


@pytest.fixture
def admin_user():
    root = Folder.get_root_folder()
    user = User.objects.create_user("domain-fields-export@test.com")
    group = UserGroup.objects.create(name="dfx-admins", folder=root)
    group.user_set.add(user)
    RoleAssignment.objects.create(
        user_group=group,
        role=Role.objects.get(name="BI-RL-ADM"),
        folder=root,
        is_recursive=True,
    ).perimeter_folders.add(root)
    return user


def load(urn):
    library = StoredLibrary.objects.filter(urn=urn).last()
    assert library is not None
    library.load()


def build_source():
    load("urn:intuitem:risk:library:risk-matrix-4x4-ebios-rm")
    load("urn:intuitem:risk:library:nist-csf-1.1")
    Terminology.create_default_qualifications()
    domain = Folder.objects.create(
        name=SOURCE,
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )
    perimeter = Perimeter.objects.create(name="DFX perimeter", folder=domain)

    # Child before parent, same batch: the order that used to lose the link.
    child = Asset.objects.create(
        name="DFX child",
        folder=domain,
        ref_id="SP-01",
        observation="asset note",
        business_value="high",
        is_business_function=True,
        security_capabilities={"objectives": {"integrity": {"value": 2}}},
        dora_criticality_justification="why critical",
    )
    parent = Asset.objects.create(
        name="DFX parent", folder=domain, type=Asset.Type.PRIMARY, ref_id="PR-01"
    )
    child.parent_assets.set([parent])

    evidence = Evidence.objects.create(
        name="DFX evidence", folder=domain, ref_id="EV-1"
    )
    control = AppliedControl.objects.create(
        name="DFX control",
        folder=domain,
        observation="control note",
        progress_field=40,
    )
    control.assets.set([child])

    audit = ComplianceAssessment.objects.create(
        name="DFX audit",
        folder=domain,
        perimeter=perimeter,
        framework=Framework.objects.get(urn="urn:intuitem:risk:framework:nist-csf-1.1"),
        is_locked=True,
    )
    audit.assets.set([parent])

    ra = RiskAssessment.objects.create(
        name="DFX RA",
        folder=domain,
        perimeter=perimeter,
        risk_matrix=RiskMatrix.objects.get(
            urn="urn:intuitem:risk:matrix:risk-matrix-4x4-ebios-rm"
        ),
        risk_tolerance=2,
    )
    first = RiskScenario.objects.create(
        name="DFX later", risk_assessment=ra, existing_controls="in place"
    )
    second = RiskScenario.objects.create(
        name="DFX earlier", risk_assessment=ra, inherent_proba=3, inherent_impact=2
    )
    first.antecedent_scenarios.set([second])

    bia = BusinessImpactAnalysis.objects.create(
        name="DFX BIA",
        folder=domain,
        perimeter=perimeter,
        risk_matrix=ra.risk_matrix,
        is_locked=True,
    )
    BusinessImpactAnalysis.objects.create(
        name="DFX BIA custom matrix",
        folder=domain,
        risk_matrix=RiskMatrix.objects.create(
            name="DFX matrix without URN",
            json_definition=ra.risk_matrix.json_definition,
        ),
    )
    asset_assessment = AssetAssessment.objects.create(
        bia=bia,
        asset=parent,
        folder=domain,
        recovery_tested=True,
        observation="recovery note",
    )
    asset_assessment.dependencies.set([child])
    asset_assessment.associated_controls.set([control])
    asset_assessment.evidences.set([evidence])
    threshold = EscalationThreshold.objects.create(
        asset_assessment=asset_assessment,
        folder=domain,
        point_in_time=3600,
        quali_impact=2,
        quanti_impact=5.5,
        quanti_impact_unit="people",
        justification="why it hurts",
    )
    threshold.qualifications.set(
        Terminology.objects.filter(field_path=Terminology.FieldPath.QUALIFICATIONS)[:1]
    )

    fa = FindingsAssessment.objects.create(
        name="DFX diagnostic",
        folder=domain,
        perimeter=perimeter,
        objectives="scope text",
        start_date="2025-11-06",
        budget=Decimal("1200.00"),
        reference_link="https://example.test/report",
    )
    Finding.objects.create(
        name="DFX finding",
        folder=domain,
        findings_assessment=fa,
        recommendation="do this",
    )

    incident = Incident.objects.create(name="DFX incident", folder=domain)
    incident.applied_controls.set([control])
    incident.qualifications.set(
        Terminology.objects.filter(field_path=Terminology.FieldPath.QUALIFICATIONS)[:1]
    )
    exception = SecurityException.objects.create(name="DFX exception", folder=domain)
    exception.evidences.set([evidence])

    entity = Entity.objects.create(name="DFX vendor", folder=domain)
    EntityAssessment.objects.create(
        name="DFX vendor review", folder=domain, entity=entity, ref_id="EA-1"
    )
    return domain


@pytest.mark.django_db
def test_user_fields_survive_round_trip(admin_user):
    domain = build_source()
    response = export_domain(domain, admin_user)
    assert response.status_code == 200
    dump = process_uploaded_file(io.BytesIO(response.content))

    result = import_objects(
        dump, domain_name=TARGET, load_missing_libraries=True, user=admin_user
    )
    assert result["message"] == "Import successful"
    target = Folder.objects.get(name=TARGET)

    child = Asset.objects.get(folder=target, name="DFX child")
    assert child.ref_id == "SP-01"
    assert child.observation == "asset note"
    assert child.business_value == "high"
    assert child.is_business_function
    assert child.security_capabilities == {"objectives": {"integrity": {"value": 2}}}
    assert child.dora_criticality_justification == "why critical"
    assert [a.name for a in child.parent_assets.all()] == ["DFX parent"]

    assert Evidence.objects.get(folder=target).ref_id == "EV-1"
    control = AppliedControl.objects.get(folder=target)
    assert (control.observation, control.progress_field) == ("control note", 40)
    assert [a.name for a in control.assets.all()] == ["DFX child"]

    audit = ComplianceAssessment.objects.get(folder=target)
    assert audit.is_locked
    assert [a.name for a in audit.assets.all()] == ["DFX parent"]

    assert RiskAssessment.objects.get(folder=target).risk_tolerance == 2
    later = RiskScenario.objects.get(folder=target, name="DFX later")
    earlier = RiskScenario.objects.get(folder=target, name="DFX earlier")
    assert later.existing_controls == "in place"
    assert (earlier.inherent_proba, earlier.inherent_impact) == (3, 2)
    assert list(later.antecedent_scenarios.all()) == [earlier]

    bia = BusinessImpactAnalysis.objects.get(folder=target, name="DFX BIA")
    assert bia.is_locked
    assert bia.perimeter.folder == target
    assert bia.risk_matrix.urn == "urn:intuitem:risk:matrix:risk-matrix-4x4-ebios-rm"
    custom = BusinessImpactAnalysis.objects.get(
        folder=target, name="DFX BIA custom matrix"
    )
    assert custom.risk_matrix.urn is None
    assert custom.risk_matrix.name == "DFX matrix without URN"
    assert custom.risk_matrix.json_definition == bia.risk_matrix.json_definition
    asset_assessment = AssetAssessment.objects.get(folder=target, bia=bia)
    assert asset_assessment.asset.folder == target
    assert asset_assessment.asset.name == "DFX parent"
    assert asset_assessment.recovery_tested
    assert asset_assessment.observation == "recovery note"
    assert list(asset_assessment.dependencies.all()) == [child]
    assert list(asset_assessment.associated_controls.all()) == [control]
    assert [e.name for e in asset_assessment.evidences.all()] == ["DFX evidence"]
    threshold = EscalationThreshold.objects.get(asset_assessment=asset_assessment)
    assert (threshold.point_in_time, threshold.quali_impact) == (3600, 2)
    assert (threshold.quanti_impact, threshold.quanti_impact_unit) == (5.5, "people")
    assert threshold.justification == "why it hurts"
    assert threshold.qualifications.count() == 1

    fa = FindingsAssessment.objects.get(folder=target)
    assert fa.objectives == "scope text"
    assert str(fa.start_date) == "2025-11-06"
    assert fa.budget == Decimal("1200.00")
    assert fa.reference_link == "https://example.test/report"
    assert Finding.objects.get(folder=target).recommendation == "do this"

    incident = Incident.objects.get(folder=target)
    assert [c.name for c in incident.applied_controls.all()] == ["DFX control"]
    assert incident.qualifications.count() == 1
    exception = SecurityException.objects.get(folder=target)
    assert [e.name for e in exception.evidences.all()] == ["DFX evidence"]
    assert EntityAssessment.objects.get(folder=target).ref_id == "EA-1"
