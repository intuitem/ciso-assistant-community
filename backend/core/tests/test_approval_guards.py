"""Guards on records that carry a decision, exercised over the API with real roles."""

import io
from types import SimpleNamespace

import pandas as pd
import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient
from test_fixtures import RISK_MATRIX_JSON_DEFINITION

from core.apps import startup
from core.models import (
    ComplianceAssessment,
    Framework,
    Perimeter,
    QuickForm,
    QuickFormResponse,
    RiskAcceptance,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    ValidationFlow,
)
from global_settings.models import GlobalSettings
from iam.models import Folder, User, UserGroup
from tprm.models import Entity

pytestmark = pytest.mark.django_db


def make_user(name, role, folder):
    user = User.objects.create_user(f"{name}@guards.test", is_published=True)
    UserGroup.objects.get(name=role, folder=folder).user_set.add(user)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return user, client


def make_domain(name):
    folder = Folder.objects.create(
        name=name,
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
        create_iam_groups=True,
    )
    Folder.create_default_ug_and_ra(folder)
    return folder


@pytest.fixture
def w(db):
    startup(sender=None)

    w = SimpleNamespace()
    w.d, w.d2 = make_domain("D1"), make_domain("D2")
    w.arne, w.ac = make_user("arne", "BI-UG-ANA", w.d)
    w.asta, w.sc = make_user("asta", "BI-UG-ANA", w.d)
    w.oskar, w.oc = make_user("oskar", "BI-UG-APP", w.d)
    w.benno, w.bc = make_user("benno", "BI-UG-DMA", w.d2)
    w.admin, w.adc = make_user("admin", "BI-UG-ADM", Folder.get_root_folder())
    return w


def allow_self_validation():
    gs, _ = GlobalSettings.objects.get_or_create(name="general", defaults={"value": {}})
    gs.value = {**(gs.value or {}), "allow_self_validation": True}
    gs.save()


def risk_assessment(folder):
    matrix = RiskMatrix.objects.create(
        name="m",
        folder=Folder.get_root_folder(),
        json_definition=RISK_MATRIX_JSON_DEFINITION,
    )
    return RiskAssessment.objects.create(name="ra", folder=folder, risk_matrix=matrix)


@pytest.fixture
def acceptance(w):
    # The approver role alone cannot edit acceptances.
    UserGroup.objects.get(name="BI-UG-DMA", folder=w.d).user_set.add(w.oskar)
    ra = risk_assessment(w.d)
    w.s1, w.s2 = (RiskScenario.objects.create(name=n, risk_assessment=ra) for n in "ab")
    o = RiskAcceptance.objects.create(
        name="x",
        folder=w.d,
        approver=w.oskar,
        expiry_date="2027-06-01",
        justification="Only this one",
        state="submitted",
    )
    o.risk_scenarios.set([w.s1])
    return o


@pytest.mark.parametrize("state", ["accepted", "rejected", "revoked"])
def test_decided_acceptance_is_frozen(w, acceptance, state):
    RiskAcceptance.objects.filter(pk=acceptance.pk).update(state=state)
    url = f"/api/risk-acceptances/{acceptance.id}/"
    for client in (w.ac, w.oc):
        for data in (
            {"risk_scenarios": [str(w.s1.id), str(w.s2.id)]},
            {"expiry_date": "2036-01-01", "justification": "Only this one"},
        ):
            assert client.patch(url, data, format="json").status_code == 400
    for action in ("draft", "submit"):
        assert w.ac.post(f"{url}{action}/", {}, format="json").status_code == 403

    acceptance.refresh_from_db()
    assert acceptance.state == state
    assert str(acceptance.expiry_date) == "2027-06-01"
    assert list(acceptance.risk_scenarios.all()) == [w.s1]


def test_open_acceptance_justification_is_the_approvers(w, acceptance):
    url = f"/api/risk-acceptances/{acceptance.id}/"
    res = w.ac.patch(url, {"justification": "z"}, format="json")
    assert res.status_code == 400
    res = w.ac.post(
        "/api/risk-acceptances/batch-action/",
        {
            "action": "change_field",
            "field": "justification",
            "value": "z",
            "ids": [str(acceptance.id)],
        },
        format="json",
    )
    assert res.data["succeeded"] == []
    assert w.oc.patch(url, {"justification": "ok"}, format="json").status_code == 200
    res = w.ac.patch(url, {"expiry_date": "2027-07-01"}, format="json")
    assert res.status_code == 200, res.data
    assert w.ac.post(f"{url}draft/", {}, format="json").status_code == 200
    assert w.ac.post(f"{url}submit/", {}, format="json").status_code == 200


def import_entities(client, folder, mode, rows):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(writer, sheet_name="Entities", index=False)
    res = client.post(
        "/api/data-wizard/load-file/",
        data=buffer.getvalue(),
        content_type="application/octet-stream",
        HTTP_CONTENT_DISPOSITION="attachment; filename=t.xlsx",
        HTTP_X_MODEL_TYPE="TPRM",
        HTTP_X_FOLDER_ID=str(folder.id),
        HTTP_X_ON_CONFLICT=mode,
    )
    assert res.status_code == 200, res.data
    return res.data["results"]["entities"]


ROWS = [
    {"ref_id": "P1", "name": "Parent", "domain": "", "parent_entity_ref_id": ""},
    {"ref_id": "N-002", "name": "Child", "domain": "", "parent_entity_ref_id": "P1"},
]


@pytest.mark.parametrize("mode", ["skip", "update", "stop"])
def test_import_never_reaches_a_hidden_entity(w, mode):
    old = Entity.objects.create(name="Old", ref_id="OLD", folder=w.d)
    hidden = Entity.objects.create(
        name="Victim", ref_id="N-002", folder=w.d, parent_entity=old
    )
    results = import_entities(w.bc, w.d2, mode, ROWS)
    assert (results["successful"], results["skipped"], results["failed"]) == (2, 0, 0)
    hidden.refresh_from_db()
    assert hidden.parent_entity == old
    created = Entity.objects.get(ref_id="N-002", folder=w.d2)
    assert created.parent_entity.ref_id == "P1"


@pytest.mark.parametrize("mode, parent", [("skip", None), ("update", "P1")])
def test_import_links_parents_only_on_written_rows(w, mode, parent):
    own = Entity.objects.create(name="Mine", ref_id="N-002", folder=w.d2)
    import_entities(w.bc, w.d2, mode, ROWS)
    own.refresh_from_db()
    assert (own.parent_entity and own.parent_entity.ref_id) == parent


@pytest.fixture
def make_response(w):
    form = QuickForm.objects.create(name="f", folder=Folder.get_root_folder())

    def make(**kwargs):
        return QuickFormResponse.objects.create(
            name="r", quick_form=form, folder=w.d, **kwargs
        )

    return make


CLOSE = {"status": "closed", "resolution": "accepted"}


def test_requester_cannot_shed_authorship(w, make_response):
    response = make_response(status="submitted", submitted_by=w.arne)
    url = f"/api/quick-form-responses/{response.id}/"
    w.ac.patch(url, {"submitted_by": str(w.asta.id)}, format="json")
    assert w.ac.post(f"{url}set-status/", CLOSE, format="json").status_code == 403
    response.refresh_from_db()
    assert (response.submitted_by, response.status) == (w.arne, "submitted")


def test_respondent_cannot_leave_a_submitted_request(w, make_response):
    response = make_response(status="submitted", submitted_by=w.asta)
    response.respondents.add(w.arne.actor)
    url = f"/api/quick-form-responses/{response.id}/"
    res = w.ac.patch(url, {"respondents": []}, format="json")
    assert res.status_code == 400
    assert w.ac.post(f"{url}set-status/", CLOSE, format="json").status_code == 403
    same = {"respondents": [str(w.arne.actor.id)], "name": "renamed"}
    assert w.ac.patch(url, same, format="json").status_code == 200


def test_closed_request_keeps_its_verdict(w, make_response):
    response = make_response(
        status="closed",
        resolution="accepted",
        submitted_by=w.arne,
        decided_by=w.asta,
        observation="fine",
    )
    url = f"/api/quick-form-responses/{response.id}/"
    w.ac.patch(
        url,
        {"resolution": "rejected", "decided_by": str(w.arne.id), "observation": "no"},
        format="json",
    )
    batch = {"action": "delete", "ids": [str(response.id)]}
    batch_url = "/api/quick-form-responses/batch-action/"
    assert w.ac.post(batch_url, batch, format="json").data["succeeded"] == []
    assert w.ac.delete(url).json() == {
        "error": "closedRequestsAreAdminOnly",
        "status": "closed",
    }
    response.refresh_from_db()
    assert response.resolution == "accepted"
    assert response.decided_by == w.asta
    assert response.observation == "fine"
    assert len(w.adc.post(batch_url, batch, format="json").data["succeeded"]) == 1


@pytest.fixture
def flow(w):
    fw = Framework.objects.create(name="fw", folder=Folder.get_root_folder())
    w.ca = ComplianceAssessment.objects.create(
        name="ca",
        framework=fw,
        perimeter=Perimeter.objects.create(name="p", folder=w.d),
        folder=w.d,
    )
    flow = ValidationFlow.objects.create(folder=w.d, requester=w.asta, approver=w.oskar)
    flow.compliance_assessments.set([w.ca])
    return flow


def test_bystander_cannot_touch_a_flow(w, flow):
    url = f"/api/validation-flows/{flow.id}/"
    for data in ({"approver": str(w.arne.id)}, {"compliance_assessments": []}):
        assert w.ac.patch(url, data, format="json").status_code == 403
    flow.refresh_from_db()
    assert flow.approver == w.oskar
    assert flow.compliance_assessments.count() == 1


def test_open_flow_handover(w, flow):
    url = f"/api/validation-flows/{flow.id}/"
    swap = {"compliance_assessments": []}
    for client, target in ((w.oc, w.arne), (w.adc, w.oskar), (w.sc, w.arne)):
        res = client.patch(url, {"approver": str(target.id)}, format="json")
        assert res.status_code == 200, res.data
    assert w.adc.patch(url, swap, format="json").status_code == 403
    # The approver decides on what was submitted, not on objects of their choice.
    res = w.ac.patch(url, {"status": "accepted", **swap}, format="json")
    assert res.status_code == 403
    assert w.sc.patch(url, swap, format="json").status_code == 200


def test_accepted_flow_is_frozen(w, flow):
    url = f"/api/validation-flows/{flow.id}/"
    res = w.oc.patch(url, {"status": "accepted"}, format="json")
    assert res.status_code == 200, res.data
    for client in (w.sc, w.oc, w.adc):
        for data in ({"approver": str(w.arne.id)}, {"compliance_assessments": []}):
            assert client.patch(url, data, format="json").status_code == 403
    assert w.oc.patch(url, {"status": "revoked"}, format="json").status_code == 200


def test_validation_flow_self_approval_follows_the_setting(w, flow):
    payload = {
        "folder": str(w.d.id),
        "approver": str(w.asta.id),
        "compliance_assessments": [str(w.ca.id)],
    }
    url = f"/api/validation-flows/{flow.id}/"
    to_self = {"approver": str(w.asta.id)}
    accept = {"status": "accepted"}
    assert (
        w.sc.post("/api/validation-flows/", payload, format="json").status_code == 400
    )
    assert w.sc.patch(url, to_self, format="json").status_code == 400
    ValidationFlow.objects.filter(pk=flow.pk).update(approver=w.asta)
    assert w.sc.patch(url, accept, format="json").status_code == 403

    allow_self_validation()
    assert (
        w.sc.post("/api/validation-flows/", payload, format="json").status_code == 201
    )
    assert w.sc.patch(url, accept, format="json").status_code == 200
