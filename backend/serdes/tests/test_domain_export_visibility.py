"""The domain export follows links into other domains: what the exporting user
cannot view there is left out, counted, and the file still imports."""

import ast
import inspect
import io
import json
import zipfile

import pytest
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile

from core.models import (
    AppliedControl,
    Asset,
    Campaign,
    Evidence,
    EvidenceRevision,
    Framework,
    Perimeter,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    TaskNode,
    TaskTemplate,
    Terminology,
    Vulnerability,
)
from ebios_rm.models import (
    AttackPath,
    EbiosRMStudy,
    FearedEvent,
    OperationalScenario,
    RoTo,
    StrategicScenario,
)
from iam.models import Folder, Role, RoleAssignment, User
from serdes.domain_io import (
    export_domain,
    import_objects,
    process_model_relationships,
    process_uploaded_file,
)
from serdes.utils import get_domain_export_objects, import_export_serializer_class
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


def grant(user, folder, *excluded):
    """Every permission but `excluded`, in that folder only."""
    role = Role.objects.create(name=f"role {folder}")
    role.permissions.set(Permission.objects.exclude(codename__in=excluded))
    RoleAssignment.objects.create(
        user=user, role=role, folder=Folder.get_root_folder(), is_recursive=False
    ).perimeter_folders.add(folder)


@pytest.fixture
def child(mine):
    return Folder.objects.create(
        name="Child", parent_folder=mine, content_type=Folder.ContentType.DOMAIN
    )


@pytest.fixture
def study(scenario, child):
    """A study down to its operational scenario."""
    study = EbiosRMStudy.objects.create(
        name="Own study",
        folder=child,
        risk_matrix=scenario.risk_assessment.risk_matrix,
    )
    links = {"ebios_rm_study": study, "folder": child}
    event = FearedEvent.objects.create(name="Own event", **links)
    couple = RoTo.objects.create(
        target_objective="Money",
        risk_origin=Terminology.objects.create(
            name="thief",
            field_path=Terminology.FieldPath.ROTO_RISK_ORIGIN,
            is_visible=True,
        ),
        **links,
    )
    couple.feared_events.add(event)
    strategic = StrategicScenario.objects.create(
        name="Own strategy",
        ro_to_couple=couple,
        focused_feared_event=event,
        **links,
    )
    path = AttackPath.objects.create(
        name="Own path", strategic_scenario=strategic, **links
    )
    OperationalScenario.objects.create(attack_path=path, **links)
    return study


def test_a_study_comes_back_with_its_focused_feared_event(study, mine, admin_user):
    response = export_domain(mine, admin_user)
    mine.delete()
    import_back(response, admin_user)
    strategic = StrategicScenario.objects.get(name="Own strategy")
    assert strategic.focused_feared_event.name == "Own event"
    assert OperationalScenario.objects.count() == 1


def test_an_operational_scenario_goes_with_its_hidden_attack_path(
    study, mine, child, admin_user
):
    user = User.objects.create(email="partial@export.test", password="x")
    grant(user, mine)
    grant(user, child, "view_attackpath")

    response = export_domain(mine, user)

    assert response["X-Hidden-Objects"] == "2"
    mine.delete()
    import_back(response, admin_user)
    assert StrategicScenario.objects.filter(name="Own strategy").exists()
    assert not OperationalScenario.objects.exists()


def test_a_task_occurrence_goes_with_its_hidden_definition(mine, child, admin_user):
    template = TaskTemplate.objects.create(name="Own task", folder=child)
    TaskNode.objects.create(task_template=template, folder=child)
    user = User.objects.create(email="partial@export.test", password="x")
    grant(user, mine)
    grant(user, child, "view_tasktemplate")

    response = export_domain(mine, user)

    assert response["X-Hidden-Objects"] == "2"
    assert not names(dump_of(response), "core.tasktemplate")
    assert "core.tasknode" not in {o["model"] for o in dump_of(response)["objects"]}


def test_a_campaign_keeps_its_framework_and_its_visible_entities(
    mine, other, local_user, admin_user
):
    campaign = Campaign.objects.create(name="Own campaign", folder=mine)
    campaign.frameworks.add(
        Framework.objects.create(name="Custom", urn="urn:test:fw", folder=other)
    )
    campaign.entities.add(
        Entity.objects.create(name="own-vendor", folder=mine),
        Entity.objects.create(name="secret-vendor", folder=other),
    )

    response = export_domain(mine, local_user)

    assert names(dump_of(response), "core.framework") == {"Custom"}
    assert response["X-Hidden-Objects"] == "1"
    mine.delete()
    Framework.objects.all().delete()  # as on another instance
    import_back(response, admin_user)
    imported = Campaign.objects.get(name="Own campaign")
    assert [f.name for f in imported.frameworks.all()] == ["Custom"]
    assert [e.name for e in imported.entities.all()] == ["own-vendor"]


def test_the_import_handles_every_exported_link(mine):
    """A link that `process_model_relationships` does not name reaches the model as
    the raw value of the dump, and the whole import fails."""
    tree = ast.parse(inspect.getsource(process_model_relationships))
    handled = {
        case.pattern.value.value: {
            node.value for node in ast.walk(case) if isinstance(node, ast.Constant)
        }
        for case in next(n for n in ast.walk(tree) if isinstance(n, ast.Match)).cases
    }
    objects = get_domain_export_objects(mine)
    missing = []
    for name, queryset in objects.items():
        if name == "loadedlibrary":
            continue  # loaded by URN, not created from the dump
        meta = queryset.model._meta
        exported = import_export_serializer_class(queryset.model)().fields
        missing += [
            f"{name}.{field.name}"
            for field in (*meta.concrete_fields, *meta.many_to_many)
            if field.is_relation
            and field.name in exported
            and field.related_model._meta.model_name in objects
            # Set for every object by the import itself, or a library's.
            and field.name not in ("folder", "library", *handled.get(name, ()))
        ]
    assert missing == []
