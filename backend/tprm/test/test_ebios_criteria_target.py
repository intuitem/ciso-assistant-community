"""`entity.ebios_criteria`: an accepted response sets its vendor's EBIOS RM
stakeholder criteria from the form's number rules."""

from types import SimpleNamespace

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.apps import startup
from core.models import (
    Question,
    QuickForm,
    QuickFormApplication,
    QuickFormPublication,
    QuickFormResponse,
    StoredLibrary,
    User,
)
from core.quick_form_apply import (
    can_apply_on_submit,
    on_accept_health,
    plan,
    project,
)
from core.utils import apply_answers_dict
from iam.models import Folder, RoleAssignment, UserGroup
from tprm.ebios_criteria import criteria_of, criticality, record_change
from tprm.ebios_criteria_target import EntityEbiosCriteriaTarget
from tprm.models import Entity, EntityEbiosCriteriaChange, TierSource
from tprm.serializers import EntityReadSerializer

FORM = "urn:test:risk:quick_form:ebios-criteria"
PAGE = "urn:test:risk:qf_page:ebios-criteria:p"
Q_VENDOR = f"{PAGE}:question:vendor"
Q_DEP = f"{PAGE}:question:dep"
Q_TRUST = f"{PAGE}:question:trust"

CONFIG = {"dependency": "dependency", "trust": "trust"}


def _ladder(question):
    selected = f'answers["p:question:{question}"].selected_choices'
    return (
        f'"p:question:{question}:choice:l4" in {selected} ? 4.0 : '
        f'("p:question:{question}:choice:l3" in {selected} ? 3.0 : '
        f'("p:question:{question}:choice:l2" in {selected} ? 2.0 : 1.0))'
    )


def _choices(question):
    return "\n".join(
        f"                - urn: {question}:choice:l{level}\n"
        f"                  value: '{level}'"
        for level in range(1, 5)
    )


LIBRARY_YAML = f"""
urn: urn:test:risk:library:ebios-criteria
locale: en
ref_id: ebios-criteria
name: EBIOS criteria
description: test
copyright: test
version: 1
provider: test
packager: test
objects:
  quick_forms:
    - urn: {FORM}
      ref_id: ebios-criteria
      name: EBIOS criteria
      subject_question_urn: {Q_VENDOR}
      outcomes_definition:
        - ref_id: dependency
          kind: number
          expression: '{_ladder("dep")}'
        - ref_id: trust
          kind: number
          expression: '{_ladder("trust")}'
        - ref_id: risky
          expression: 'values.dependency >= 3.0'
      on_accept:
        - target: entity.ebios_criteria
          config:
            dependency: dependency
            trust: trust
      pages:
        - urn: {PAGE}
          ref_id: p
          name: P
          questions:
            {Q_VENDOR}:
              type: object_reference
              text: Vendor
              config:
                model: entity
            {Q_DEP}:
              type: unique_choice
              text: Dependency
              choices:
{_choices(Q_DEP)}
            {Q_TRUST}:
              type: unique_choice
              text: Trust
              choices:
{_choices(Q_TRUST)}
"""


def _response(computed_values, quick_form=None):
    return SimpleNamespace(computed_values=computed_values, quick_form=quick_form)


class TestResolve:
    target = EntityEbiosCriteriaTarget()

    def test_reads_each_criterion_from_its_rule(self):
        proposal = self.target.resolve(
            _response({"dependency": 3.0, "trust": 2.0}), CONFIG
        )
        assert proposal.ok
        assert proposal.value == {"dependency": 3, "trust": 2}
        assert proposal.display == "Dependency 3 · Trust 2"

    def test_a_criterion_without_value_is_left_out(self):
        proposal = self.target.resolve(_response({"dependency": 2.0}), CONFIG)
        assert proposal.value == {"dependency": 2}

    def test_nothing_rated_writes_nothing(self):
        proposal = self.target.resolve(_response({}), CONFIG)
        assert not proposal.ok
        assert proposal.reason == "criteriaNotRated"

    @pytest.mark.parametrize(
        "values",
        [
            {"dependency": 5.0},
            {"dependency": -1.0},
            {"trust": 0.0},
            {"trust": 2.5},
            {"dependency": 3.0, "trust": 9.0},
        ],
    )
    def test_out_of_range_refuses_the_whole_write(self, values):
        proposal = self.target.resolve(_response(values), CONFIG)
        assert not proposal.ok
        assert proposal.reason == "criterionOutOfRange"

    def test_dependency_and_penetration_accept_zero(self):
        config = {"dependency": "d", "penetration": "p"}
        proposal = self.target.resolve(_response({"d": 0.0, "p": 0.0}), config)
        assert proposal.value == {"dependency": 0, "penetration": 0}

    def test_no_override(self):
        proposal = self.target.resolve(
            _response({"dependency": 3.0}), CONFIG, override={"note": "x"}
        )
        assert proposal.reason == "overrideUnsupported"

    def test_a_setup_the_form_no_longer_supports_is_refused(self):
        form = SimpleNamespace(outcomes_definition=[{"ref_id": "dependency"}])
        proposal = self.target.resolve(_response({"dependency": 3.0}, form), CONFIG)
        assert proposal.reason == "criteriaSetupInvalid"


class TestProjection:
    entries = [{"target": "entity.ebios_criteria", "config": CONFIG}]
    values = {"dependency": 3.0, "penetration": 2.0, "maturity": 2.0, "trust": 1.0}

    def test_waits_for_the_required_answers(self):
        (row,) = project(self.entries, self.values, {}, answered=False)
        assert row["reason"] == "projectionPending"

    def test_shows_the_ratings_once_answered(self):
        (row,) = project(self.entries, self.values, {}, answered=True)
        assert row["ok"]


class TestConfig:
    target = EntityEbiosCriteriaTarget()
    form = SimpleNamespace(
        outcomes_definition=[
            {"ref_id": "dependency", "kind": "number"},
            {"ref_id": "trust", "kind": "number"},
            {"ref_id": "risky"},
        ]
    )

    def test_valid(self):
        assert self.target.validate_config(CONFIG, self.form) == []

    @pytest.mark.parametrize("config", [{}, None, []])
    def test_needs_a_criterion(self, config):
        assert self.target.validate_config(config, self.form) == ["criteriaRequired"]

    def test_unknown_criterion(self):
        errors = self.target.validate_config({"impact": "dependency"}, self.form)
        assert errors == ["criterionUnknown"]

    @pytest.mark.parametrize("rule", ["risky", "missing", [], {"a": 1}, None])
    def test_criterion_names_a_number_rule(self, rule):
        errors = self.target.validate_config({"trust": rule}, self.form)
        assert errors == ["criterionRuleNotNumeric"]


@pytest.fixture
def setup():
    startup(sender=None, **{})
    stored, error = StoredLibrary.store_library_content(LIBRARY_YAML.encode("utf-8"))
    assert error is None, error
    assert stored.load() is None
    form = QuickForm.objects.get(urn=FORM)
    domain = Folder.objects.create(
        name="criteria",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    acme = Entity.objects.create(
        name="Acme",
        folder=domain,
        default_dependency=1,
        default_penetration=2,
        default_maturity=3,
        default_trust=1,
    )
    publication = QuickFormPublication.objects.create(
        name="Rate a vendor", quick_form=form, folder=domain
    )
    return {"form": form, "domain": domain, "acme": acme, "publication": publication}


def _admin():
    user = User.objects.create_user(
        email="criteria-admin@test.local", is_published=True
    )
    group = UserGroup.objects.get(name="BI-UG-ADM")
    user.folder = group.folder
    user.save()
    group.user_set.add(user)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return user, client


def _submitted(setup, dep="l4", trust="l2"):
    response = QuickFormResponse.objects.create(
        name="r",
        quick_form=setup["form"],
        folder=setup["domain"],
        publication=setup["publication"],
    )
    response.seed_answers()
    questions = {
        q.urn: q for q in Question.objects.filter(page__quick_form=setup["form"])
    }
    apply_answers_dict(
        "response",
        response,
        questions,
        {
            Q_VENDOR: [str(setup["acme"].id)],
            Q_DEP: f"{Q_DEP}:choice:{dep}",
            Q_TRUST: f"{Q_TRUST}:choice:{trust}",
        },
    )
    response.recompute()
    requester, _ = User.objects.get_or_create(email="criteria-requester@test.local")
    QuickFormResponse.objects.filter(pk=response.pk).update(
        status=QuickFormResponse.Status.SUBMITTED, submitted_by=requester
    )
    response.refresh_from_db()
    return response


@pytest.mark.django_db
class TestOnAccept:
    def test_the_form_setup_is_healthy(self, setup):
        assert on_accept_health(setup["form"])[0]["problems"] == []

    def test_the_preview_shows_current_and_proposed(self, setup):
        user, _ = _admin()
        [item] = plan(_submitted(setup), user)
        assert item["target"] == "entity.ebios_criteria"
        assert item["proposal"].value == {"dependency": 4, "trust": 2}
        assert item["current"][0] == {
            "dependency": 1,
            "penetration": 2,
            "maturity": 3,
            "trust": 1,
        }

    def test_a_submitter_who_may_change_the_vendor_needs_no_review(self, setup):
        user, _ = _admin()
        assert can_apply_on_submit(_submitted(setup), user)

    def test_respondents_are_told_what_accepting_does(self):
        [effect] = EntityEbiosCriteriaTarget().effects({})
        assert effect["text"] == "effectEntityEbiosCriteria"

    def test_accepting_writes_the_rated_criteria_only(self, setup):
        _, client = _admin()
        response = _submitted(setup)
        result = client.post(
            f"/api/quick-form-responses/{response.id}/set-status/",
            {"status": "closed", "resolution": "accepted"},
            format="json",
        )
        assert result.status_code == 200, result.content
        acme = Entity.objects.get(pk=setup["acme"].pk)
        assert (acme.default_dependency, acme.default_trust) == (4, 2)
        assert (acme.default_penetration, acme.default_maturity) == (2, 3)
        application = QuickFormApplication.objects.get(response=response)
        assert application.target == "entity.ebios_criteria"
        assert application.new_value == {"dependency": 4, "trust": 2}
        assert application.previous_value["dependency"] == 1

    def test_the_vendor_shows_where_its_criteria_come_from(self, setup):
        _, client = _admin()
        response = _submitted(setup)
        client.post(
            f"/api/quick-form-responses/{response.id}/set-status/",
            {"status": "closed", "resolution": "accepted"},
            format="json",
        )
        url = f"/api/entities/{setup['acme'].id}/"
        last = client.get(url).json()["ebios_criteria_last_change"]
        assert last["response"]["id"] == str(response.id)
        assert last["source"] == TierSource.ASSESSMENT

        # A write that keeps no history leaves the origin unknown.
        Entity.objects.filter(pk=setup["acme"].pk).update(default_trust=3)
        last = client.get(url).json()["ebios_criteria_last_change"]
        assert last == {"set_at": None, "source": None, "response": None}

    def test_a_vendor_never_rated_has_no_last_change(self, setup):
        _, client = _admin()
        url = f"/api/entities/{setup['acme'].id}/"
        assert client.get(url).json()["ebios_criteria_last_change"] is None

    def test_a_reader_without_access_to_the_response_sees_no_source(
        self, setup, monkeypatch
    ):
        user, client = _admin()
        response = _submitted(setup)
        client.post(
            f"/api/quick-form-responses/{response.id}/set-status/",
            {"status": "closed", "resolution": "accepted"},
            format="json",
        )
        monkeypatch.setattr(
            RoleAssignment,
            "get_viewable_object_ids",
            staticmethod(lambda user, model, folder=None: []),
        )
        setup["acme"].refresh_from_db()
        request = SimpleNamespace(user=user)
        data = EntityReadSerializer(
            setup["acme"], context={"request": request, "action": "retrieve"}
        ).data
        last = data["ebios_criteria_last_change"]
        assert last["set_at"] is not None
        assert last["response"] is None
        assert data["default_dependency"] == 4


@pytest.mark.django_db
class TestHistory:
    def test_accepting_records_the_change(self, setup):
        user, client = _admin()
        response = _submitted(setup)
        client.post(
            f"/api/quick-form-responses/{response.id}/set-status/",
            {"status": "closed", "resolution": "accepted"},
            format="json",
        )
        (change,) = EntityEbiosCriteriaChange.objects.filter(entity=setup["acme"])
        assert change.previous_criteria == {
            "dependency": 1,
            "penetration": 2,
            "maturity": 3,
            "trust": 1,
        }
        assert (change.previous_criticality, change.criticality) == (0.67, 1.33)
        assert change.source == TierSource.ASSESSMENT
        assert change.response == response
        assert change.changed_by == user

    def test_a_manual_edit_records_the_change(self, setup):
        user, client = _admin()
        url = f"/api/entities/{setup['acme'].id}/"
        assert client.patch(url, {"default_trust": 2}, format="json").status_code == 200
        (change,) = EntityEbiosCriteriaChange.objects.filter(entity=setup["acme"])
        assert (change.previous_criticality, change.criticality) == (0.67, 0.33)
        assert change.source == TierSource.MANUAL
        assert change.changed_by == user

    def test_an_edit_that_keeps_the_criteria_records_nothing(self, setup):
        _, client = _admin()
        url = f"/api/entities/{setup['acme'].id}/"
        assert client.patch(url, {"description": "x"}, format="json").status_code == 200
        assert not EntityEbiosCriteriaChange.objects.exists()

    def test_the_history_is_served(self, setup):
        _, client = _admin()
        url = f"/api/entities/{setup['acme'].id}/"
        client.patch(url, {"default_trust": 2}, format="json")
        rows = client.get(
            f"/api/entity-ebios-criteria-changes/?entity={setup['acme'].id}"
        ).json()["results"]
        assert [r["calculation"] for r in rows] == ["(1 × 2) ÷ (3 × 2)"]
        assert rows[0]["previous_calculation"] == "(1 × 2) ÷ (3 × 1)"

    def test_the_score_rounds_half_up_like_the_vendor_list(self):
        assert criticality(
            {"dependency": 1, "penetration": 1, "maturity": 2, "trust": 4}
        ) == pytest.approx(0.13)

    def test_a_first_assessment_at_the_defaults_counts_as_rated(self, setup):
        acme = setup["acme"]
        Entity.objects.filter(pk=acme.pk).update(
            default_dependency=0,
            default_penetration=0,
            default_maturity=1,
            default_trust=1,
        )
        acme.refresh_from_db()
        record_change(acme, criteria_of(acme), source=TierSource.ASSESSMENT)
        assert acme.ebios_criteria_changes.count() == 1
        record_change(acme, criteria_of(acme), source=TierSource.ASSESSMENT)
        assert acme.ebios_criteria_changes.count() == 1
