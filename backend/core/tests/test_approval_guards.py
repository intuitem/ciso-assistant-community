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
from core.serializers import RiskAcceptanceWriteSerializer
from core.views import RiskAcceptanceViewSet
from global_settings.models import GlobalSettings
from iam.models import Folder, User, UserGroup
from tprm.models import Contract, Entity, EntityAssessment, Solution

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


@pytest.mark.parametrize(
    "state, action, result",
    [
        ("submitted", "accept", "accepted"),
        ("submitted", "reject", "rejected"),
        ("accepted", "revoke", "revoked"),
        ("created", "accept", None),
        ("created", "reject", None),
        ("created", "revoke", None),
        ("submitted", "revoke", None),
        ("accepted", "accept", None),
        ("accepted", "reject", None),
        ("rejected", "accept", None),
        ("rejected", "reject", None),
        ("rejected", "revoke", None),
        ("revoked", "accept", None),
        ("revoked", "reject", None),
        ("revoked", "revoke", None),
    ],
)
def test_acceptance_decisions_follow_the_lifecycle(
    w, acceptance, state, action, result
):
    RiskAcceptance.objects.filter(pk=acceptance.pk).update(state=state)
    treatment = w.s1.treatment
    res = w.oc.post(
        f"/api/risk-acceptances/{acceptance.id}/{action}/",
        {"justification": "new"},
        format="json",
    )
    acceptance.refresh_from_db()
    w.s1.refresh_from_db()
    if result:
        assert res.status_code == 200, res.data
        assert (acceptance.state, acceptance.justification) == (result, "new")
    else:
        assert res.status_code == 403
        assert res.json() == {"error": "riskAcceptanceStateDoesntAllowEdit"}
        assert (acceptance.state, acceptance.justification) == (state, "Only this one")
        assert w.s1.treatment == treatment


@pytest.mark.parametrize(
    "meanwhile, error",
    [
        ({"state": "accepted"}, "riskAcceptanceStateDoesntAllowEdit"),
        ({"approver": None}, "Only the approver can decide on the risk acceptance"),
    ],
)
def test_acceptance_decision_rechecks_what_changed_meanwhile(
    w, acceptance, monkeypatch, meanwhile, error
):
    """A decision is judged on the locked record, not on the copy read before it."""
    RiskAcceptance.objects.filter(pk=acceptance.pk).update(state="submitted")
    read_justification = RiskAcceptanceViewSet._get_justification

    def decided_elsewhere(self, request):
        stale = self.get_object()
        monkeypatch.setattr(self, "get_object", lambda: stale)
        RiskAcceptance.objects.filter(pk=stale.pk).update(**meanwhile)
        return read_justification(self, request)

    monkeypatch.setattr(RiskAcceptanceViewSet, "_get_justification", decided_elsewhere)
    res = w.oc.post(f"/api/risk-acceptances/{acceptance.id}/reject/", {}, format="json")
    assert (res.status_code, res.json()) == (403, {"error": error})
    acceptance.refresh_from_db()
    assert acceptance.state == meanwhile.get("state", "submitted")


def test_edit_never_undoes_a_decision_made_meanwhile(w, acceptance, monkeypatch):
    validate = RiskAcceptanceWriteSerializer.validate

    def decided_after_validation(self, data):
        data = validate(self, data)
        RiskAcceptance.objects.get(pk=acceptance.pk).set_state("accepted")
        return data

    monkeypatch.setattr(
        RiskAcceptanceWriteSerializer, "validate", decided_after_validation
    )
    url = f"/api/risk-acceptances/{acceptance.id}/"
    res = w.ac.patch(url, {"expiry_date": "2036-01-01"}, format="json")
    assert res.status_code == 400
    assert res.json() == {"non_field_errors": ["riskAcceptanceStateDoesntAllowEdit"]}
    acceptance.refresh_from_db()
    assert acceptance.state == "accepted"
    assert str(acceptance.expiry_date) == "2027-06-01"


def test_shared_scenario_reopens_with_the_last_revocation(w, acceptance):
    other = RiskAcceptance.objects.create(name="y", folder=w.d, approver=w.oskar)
    other.risk_scenarios.set([w.s1, w.s2])
    for each in (acceptance, other):
        each.set_state("accepted")
    seen = []
    for each in (acceptance, other):
        each.set_state("revoked")
        for scenario in (w.s1, w.s2):
            scenario.refresh_from_db()
        seen.append((w.s1.treatment, w.s2.treatment))
    assert seen == [("accept", "accept"), ("open", "open")]


def lose_approver(user, how):
    if how == "deleted":
        user.delete()
    elif how == "demoted":
        user.user_groups.clear()
    else:
        User.objects.filter(pk=user.pk).update(is_active=False)


@pytest.mark.parametrize("how", ["deleted", "deactivated", "demoted"])
def test_accepted_acceptance_survives_the_loss_of_its_approver(w, acceptance, how):
    nora, nc = make_user("nora", "BI-UG-APP", w.d)
    acceptance.set_state("accepted")
    url = f"/api/risk-acceptances/{acceptance.id}/"
    to_nora = {"approver": str(nora.id)}
    assert w.ac.patch(url, to_nora, format="json").status_code == 400
    lose_approver(w.oskar, how)

    for refused in (
        {**to_nora, "expiry_date": "2036-01-01"},
        {"approver": str(w.arne.id)},  # Not allowed to approve.
    ):
        assert w.ac.patch(url, refused, format="json").status_code == 400
    res = w.ac.patch(url, to_nora, format="json")
    assert res.status_code == 200, res.data
    # The new approver is there: the record is frozen again.
    assert w.ac.patch(url, to_nora, format="json").status_code == 400
    assert nc.post(f"{url}revoke/", {}, format="json").status_code == 200
    w.s1.refresh_from_db()
    assert w.s1.treatment == "open"


@pytest.mark.parametrize("state", ["rejected", "revoked"])
def test_final_acceptance_stays_frozen_without_approver(w, acceptance, state):
    nora, _ = make_user("nora", "BI-UG-APP", w.d)
    RiskAcceptance.objects.filter(pk=acceptance.pk).update(state=state, approver=None)
    url = f"/api/risk-acceptances/{acceptance.id}/"
    res = w.ac.patch(url, {"approver": str(nora.id)}, format="json")
    assert res.status_code == 400


def import_tprm(client, folder, mode, **sheets):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet, rows in sheets.items():
            pd.DataFrame(rows).to_excel(writer, sheet_name=sheet, index=False)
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
    return res.data["results"]


def import_entities(client, folder, mode, rows):
    return import_tprm(client, folder, mode, Entities=rows)["entities"]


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


@pytest.mark.parametrize("mode", ["skip", "update", "stop"])
def test_import_never_reaches_hidden_solutions_and_contracts(w, mode):
    provider = Entity.objects.create(name="Hidden provider", ref_id="HP", folder=w.d)
    hidden_solution = Solution.objects.create(
        name="Victim", ref_id="S1", provider_entity=provider
    )
    hidden_contract = Contract.objects.create(name="Victim", ref_id="C1", folder=w.d)
    results = import_tprm(
        w.bc,
        w.d2,
        mode,
        Entities=[{"ref_id": "E1", "name": "Mine", "domain": ""}],
        # The solution name matches the hidden one too: the fallback must not find it.
        Solutions=[
            {"ref_id": "S1", "name": "Victim", "provider_entity_ref_id": "E1"},
        ],
        Contracts=[
            {
                "ref_id": "C1",
                "name": "Mine",
                "domain": "",
                "provider_entity_ref_id": "E1",
                "solution_ref_id": "S1",
            }
        ],
    )
    for sheet in ("solutions", "contracts"):
        counts = results[sheet]
        assert (counts["successful"], counts["skipped"], counts["failed"]) == (1, 0, 0)
    created = Contract.objects.get(ref_id="C1", folder=w.d2)
    linked = created.solutions.get()
    assert linked != hidden_solution
    assert linked.provider_entity.ref_id == "E1"
    hidden_contract.refresh_from_db()
    assert (hidden_contract.name, hidden_contract.solutions.count()) == ("Victim", 0)


@pytest.mark.parametrize("listed", ["S2", "S1|S2"])
def test_import_update_keeps_links_to_hidden_solutions(w, listed):
    provider = Entity.objects.create(name="Hidden provider", ref_id="HP", folder=w.d)
    mine = Entity.objects.create(name="Mine", ref_id="E1", folder=w.d2)
    hidden = Solution.objects.create(name="H", ref_id="S1", provider_entity=provider)
    kept = Solution.objects.create(name="Kept", ref_id="S2", provider_entity=mine)
    dropped = Solution.objects.create(name="Drop", ref_id="S3", provider_entity=mine)
    contract = Contract.objects.create(name="C", ref_id="C1", folder=w.d2)
    assessment = EntityAssessment.objects.create(name="EA", entity=mine, folder=w.d2)
    for target in (contract, assessment):
        target.solutions.set([hidden, kept, dropped])
    results = import_tprm(
        w.bc,
        w.d2,
        "update",
        Entities=[{"ref_id": "E1", "name": "Mine", "domain": ""}],
        Solutions=[{"ref_id": "S2", "name": "Kept", "provider_entity_ref_id": "E1"}],
        EntityAssessments=[
            {
                "name": "EA",
                "entity_ref_id": "E1",
                "domain": "",
                "solution_ref_id": listed,
            }
        ],
        Contracts=[
            {
                "ref_id": "C1",
                "name": "C",
                "domain": "",
                "provider_entity_ref_id": "E1",
                "solution_ref_id": listed,
            }
        ],
    )
    assert results["contracts"]["updated"] == 1
    assert results["entity_assessments"]["updated"] == 1
    for target in (contract, assessment):
        assert set(target.solutions.all()) == {hidden, kept}


def test_import_still_matches_visible_solutions_and_contracts(w):
    sheets = {
        "Entities": [{"ref_id": "E1", "name": "Mine", "domain": ""}],
        "Solutions": [{"ref_id": "S1", "name": "S", "provider_entity_ref_id": "E1"}],
        "Contracts": [
            {
                "ref_id": "C1",
                "name": "C",
                "domain": "",
                "provider_entity_ref_id": "E1",
                "solution_ref_id": "S1",
            }
        ],
    }
    # A row repeated in the file matches the one just created.
    twice = {name: rows * 2 for name, rows in sheets.items()}
    for rows, expected in ((twice, (1, 1)), (sheets, (0, 1))):
        results = import_tprm(w.bc, w.d2, "skip", **rows)
        for sheet in ("entities", "solutions", "contracts"):
            counts = results[sheet]
            assert (counts["successful"], counts["skipped"]) == expected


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
    flow.set_items("compliance_assessments", [w.ca])
    return flow


def test_bystander_cannot_touch_a_flow(w, flow):
    url = f"/api/validation-flows/{flow.id}/"
    for data in ({"approver": str(w.arne.id)}, {"compliance_assessments": []}):
        assert w.ac.patch(url, data, format="json").status_code == 403
    flow.refresh_from_db()
    assert flow.approver == w.oskar
    assert flow.get_items("compliance_assessments").count() == 1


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


@pytest.mark.parametrize("how", ["deleted", "deactivated", "demoted"])
def test_accepted_flow_survives_the_loss_of_its_approver(w, flow, how):
    nora, nc = make_user("nora", "BI-UG-APP", w.d)
    url = f"/api/validation-flows/{flow.id}/"
    res = w.oc.patch(url, {"status": "accepted"}, format="json")
    assert res.status_code == 200, res.data
    to_nora = {"approver": str(nora.id)}
    lose_approver(w.oskar, how)

    swap = {**to_nora, "compliance_assessments": []}
    for client, data in ((w.ac, to_nora), (w.sc, swap), (w.adc, swap)):
        assert client.patch(url, data, format="json").status_code == 403
    client = w.sc if how == "deleted" else w.adc
    res = client.patch(url, to_nora, format="json")
    assert res.status_code == 200, res.data
    assert client.patch(url, to_nora, format="json").status_code == 403
    res = nc.patch(url, {"status": "revoked"}, format="json")
    assert res.status_code == 200, res.data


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
    flow.set_stages([{"approvers": [{"user": w.asta}]}])
    assert w.sc.patch(url, accept, format="json").status_code == 403

    allow_self_validation()
    assert (
        w.sc.post("/api/validation-flows/", payload, format="json").status_code == 201
    )
    assert w.sc.patch(url, accept, format="json").status_code == 200
