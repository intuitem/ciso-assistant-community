"""update_object: mostly about what it refuses. Results, scores and
treatments stay human; statuses follow the customer's process."""

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from core.models import (
    Actor,
    AppliedControl,
    ComplianceAssessment,
    Evidence,
    EvidenceRevision,
    Framework,
    Perimeter,
    RequirementAssessment,
    RequirementNode,
    SecurityException,
    TaskNode,
    TaskTemplate,
    Terminology,
)
from iam.models import Folder, User
from tprm.models import Entity, EntityAssessment, Solution
from automation.workflows.actions import (
    UPDATABLE_MODELS,
    required_permissions,
    validate_update_config,
)
from automation.workflows.engine import start_instance
from automation.workflows.graph import save_graph
from automation.workflows.models import (
    Workflow,
    WorkflowInstance,
    WorkflowNode,
    WorkflowVersion,
)
from automation.workflows.validation import validate_graph
from automation.workflows.tests.helpers import publisher_user
from automation.workflows.tests.test_run_authz import grant


def node(type_, **kwargs):
    return {
        "id": str(uuid.uuid4()),
        "type": type_,
        "position": {"x": 0, "y": 0},
        **kwargs,
    }


def edge(source, target, **kwargs):
    return {
        "id": str(uuid.uuid4()),
        "source": source["id"],
        "target": target["id"],
        **kwargs,
    }


def make_domain(name, parent=None):
    return Folder.objects.create(
        name=name,
        parent_folder=parent or Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )


def update_flow(folder, config):
    workflow = Workflow.objects.create(name=f"Update {uuid.uuid4()}", folder=folder)
    version = WorkflowVersion.objects.create(workflow=workflow, run_as=publisher_user())
    start = node("trigger", trigger_config={"type": "manual"})
    update = node(
        "action", label="Apply", action_config={"type": "update_object", **config}
    )
    end = node("end")
    save_graph(
        version,
        {
            "nodes": [start, update, end],
            "edges": [edge(start, update), edge(update, end)],
        },
    )
    return version


def output(instance):
    return instance.node_outputs["apply"]


def make_requirement_assessment(domain):
    framework = Framework.objects.create(
        name="FW", urn=f"urn:test:{uuid.uuid4()}", folder=Folder.get_root_folder()
    )
    requirement = RequirementNode.objects.create(
        name="Req",
        urn=f"urn:test:{uuid.uuid4()}:r1",
        framework=framework,
        assessable=True,
        folder=Folder.get_root_folder(),
    )
    perimeter = Perimeter.objects.create(name="P", folder=domain)
    assessment = ComplianceAssessment.objects.create(
        name="Audit", framework=framework, perimeter=perimeter, folder=domain
    )
    return RequirementAssessment.objects.create(
        compliance_assessment=assessment,
        requirement=requirement,
        folder=domain,
        result="non_compliant",
        score=1,
        is_scored=True,
    )


@pytest.mark.django_db
class TestSimpleFieldWrites:
    def test_writes_whitelisted_fields(self):
        domain = make_domain("Writes")
        control = AppliedControl.objects.create(name="Patch", folder=domain)
        due = (timezone.localdate() + timedelta(days=30)).isoformat()
        version = update_flow(
            domain,
            {
                "model": "applied_control",
                "id": str(control.id),
                "fields": {"status": "in_progress", "eta": due, "priority": 1},
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        control.refresh_from_db()
        assert control.status == "in_progress"
        assert control.eta.isoformat() == due
        assert control.priority == 1
        assert output(instance)["updated_fields"] == ["eta", "priority", "status"]
        assert output(instance)["object_id"] == str(control.id)

    def test_unlisted_fields_are_ignored_not_written(self):
        domain = make_domain("Ignored")
        control = AppliedControl.objects.create(name="Keep me", folder=domain)
        version = update_flow(
            domain,
            {
                "model": "applied_control",
                "id": str(control.id),
                "fields": {"name": "Renamed", "status": "active"},
            },
        )
        start_instance(version)
        control.refresh_from_db()
        # Identity is stable, so create_object's upsert keeps matching.
        assert control.name == "Keep me"
        assert control.status == "active"

    def test_empty_values_leave_the_column_alone(self):
        domain = make_domain("Empty")
        control = AppliedControl.objects.create(
            name="C", folder=domain, status="active"
        )
        version = update_flow(
            domain,
            {
                "model": "applied_control",
                "id": str(control.id),
                "fields": {"status": "", "description": "note"},
            },
        )
        start_instance(version)
        control.refresh_from_db()
        assert control.status == "active"
        assert control.description == "note"

    def test_target_id_is_templatable(self):
        domain = make_domain("Templated id")
        control = AppliedControl.objects.create(name="C", folder=domain)
        version = update_flow(
            domain,
            {
                "model": "applied_control",
                "id": "{{payload.object_id}}",
                "fields": {"status": "active"},
            },
        )
        start_instance(version, payload={"object_id": str(control.id)})
        control.refresh_from_db()
        assert control.status == "active"


@pytest.mark.django_db
class TestEntityAssessmentSchedule:
    def make_assessment(self, domain, **kwargs):
        entity = Entity.objects.create(
            name=f"Vendor {uuid.uuid4().hex[:6]}", folder=domain
        )
        return EntityAssessment.objects.create(
            name="Vendor assessment", entity=entity, folder=domain, **kwargs
        )

    def make_audit(self, domain, due_date, eta):
        framework = Framework.objects.create(
            name="FW", urn=f"urn:test:{uuid.uuid4()}", folder=Folder.get_root_folder()
        )
        perimeter = Perimeter.objects.create(name="P", folder=domain)
        return ComplianceAssessment.objects.create(
            name="Questionnaire",
            framework=framework,
            perimeter=perimeter,
            folder=domain,
            due_date=due_date,
            eta=eta,
        )

    def test_moving_the_assessment_moves_the_questionnaire(self):
        domain = make_domain("Entity schedule")
        old_due = timezone.localdate()
        old_eta = old_due - timedelta(days=5)
        audit = self.make_audit(domain, old_due, old_eta)
        assessment = self.make_assessment(
            domain, compliance_assessment=audit, due_date=old_due, eta=old_eta
        )
        new_due = (old_due + timedelta(days=60)).isoformat()
        new_eta = (old_due + timedelta(days=30)).isoformat()
        version = update_flow(
            domain,
            {
                "model": "entity_assessment",
                "id": str(assessment.id),
                "fields": {"due_date": new_due, "eta": new_eta},
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        assessment.refresh_from_db()
        audit.refresh_from_db()
        assert assessment.due_date.isoformat() == new_due
        assert assessment.eta.isoformat() == new_eta
        assert audit.due_date.isoformat() == new_due
        assert audit.eta.isoformat() == new_eta

    def test_reviewers_reach_the_questionnaire(self):
        domain = make_domain("Entity reviewers")
        today = timezone.localdate()
        audit = self.make_audit(domain, today, today)
        assessment = self.make_assessment(domain, compliance_assessment=audit)
        reviewer = Actor.objects.get(user=publisher_user())
        for operation, expected in (("add", [reviewer]), ("remove", [])):
            version = update_flow(
                domain,
                {
                    "model": "entity_assessment",
                    "id": str(assessment.id),
                    "m2m": {"reviewers": {"op": operation, "values": str(reviewer.id)}},
                },
            )
            instance = start_instance(version)
            assert instance.status == WorkflowInstance.Status.COMPLETED
            assert list(assessment.reviewers.all()) == expected
            assert list(audit.reviewers.all()) == expected

    def test_other_writes_leave_the_questionnaire_dates_alone(self):
        domain = make_domain("Entity note")
        today = timezone.localdate()
        assessment_due = today + timedelta(days=10)
        assessment_eta = today + timedelta(days=5)
        audit_due = today + timedelta(days=20)
        audit_eta = today + timedelta(days=15)
        audit = self.make_audit(domain, audit_due, audit_eta)
        assessment = self.make_assessment(
            domain,
            compliance_assessment=audit,
            due_date=assessment_due,
            eta=assessment_eta,
        )
        version = update_flow(
            domain,
            {
                "model": "entity_assessment",
                "id": str(assessment.id),
                "fields": {"observation": "waiting on vendor"},
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        assessment.refresh_from_db()
        audit.refresh_from_db()
        assert assessment.observation == "waiting on vendor"
        assert audit.due_date == audit_due
        assert audit.eta == audit_eta

    def test_assessment_without_audit_still_takes_the_date(self):
        domain = make_domain("Entity alone")
        assessment = self.make_assessment(domain)
        new_due = (timezone.localdate() + timedelta(days=45)).isoformat()
        version = update_flow(
            domain,
            {
                "model": "entity_assessment",
                "id": str(assessment.id),
                "fields": {"due_date": new_due},
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        assessment.refresh_from_db()
        assert assessment.due_date.isoformat() == new_due


@pytest.mark.django_db
class TestIntegrityGuardrail:
    """Record that time passed, attach work, never render the judgment."""

    def test_requirement_result_and_score_are_not_writable(self):
        domain = make_domain("Audit integrity")
        assessment = make_requirement_assessment(domain)
        version = update_flow(
            domain,
            {
                "model": "requirement_assessment",
                "id": str(assessment.id),
                "fields": {
                    "result": "compliant",
                    "score": 5,
                    "status": "in_progress",
                },
            },
        )
        instance = start_instance(version)
        assessment.refresh_from_db()
        assert assessment.result == "non_compliant"
        assert assessment.score == 1
        # Progress still moves: what a workflow may say is "work happened".
        assert assessment.status == "in_progress"
        assert instance.status == WorkflowInstance.Status.COMPLETED

    def test_a_value_outside_the_column_choices_is_refused(self):
        """save() enforces max_length and clean() but never choices."""
        domain = make_domain("Choices")
        control = AppliedControl.objects.create(name="C", folder=domain, status="to_do")
        version = update_flow(
            domain,
            {
                "model": "applied_control",
                "id": str(control.id),
                "fields": {"status": "banana"},
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.FAILED
        control.refresh_from_db()
        assert control.status == "to_do"

    def test_incident_status_and_severity_are_not_writable(self):
        """Their TimelineEntry is written by IncidentViewSet.perform_update."""
        assert not {"status", "severity"} & set(UPDATABLE_MODELS["incident"].fields)

    def test_transition_guarded_models_are_not_updatable(self):
        """RiskAcceptance.set_state stamps revoked_at and reverts scenario
        treatments; ValidationFlow's transitions live in the write serializer
        with a FlowEvent per move. A column write would skip both."""
        assert "risk_acceptance" not in UPDATABLE_MODELS
        assert "validation_flow" not in UPDATABLE_MODELS

    def test_exception_status_is_writable(self):
        domain = make_domain("Exception")
        exception = SecurityException.objects.create(name="SE", folder=domain)
        flow = update_flow(
            domain,
            {
                "model": "security_exception",
                "id": str(exception.id),
                "fields": {"status": "in_review"},
            },
        )
        assert start_instance(flow).status == WorkflowInstance.Status.COMPLETED
        exception.refresh_from_db()
        assert exception.status == "in_review"

    def test_task_occurrence_status_and_observation_are_writable(self):
        domain = make_domain("Occurrence")
        template = TaskTemplate.objects.create(name="Review", folder=domain)
        due = timezone.localdate()
        occurrence = TaskNode.objects.create(
            task_template=template, folder=domain, due_date=due
        )
        flow = update_flow(
            domain,
            {
                "model": "task_node",
                "id": str(occurrence.id),
                "fields": {
                    "status": "completed",
                    "observation": "done by the run",
                    "due_date": (due + timedelta(days=1)).isoformat(),
                },
            },
        )
        assert start_instance(flow).status == WorkflowInstance.Status.COMPLETED
        occurrence.refresh_from_db()
        assert occurrence.status == "completed"
        assert occurrence.observation == "done by the run"
        assert occurrence.due_date == due

    def test_evidence_status_is_writable(self):
        domain = make_domain("Evidence review")
        evidence = Evidence.objects.create(name="Report", folder=domain)
        flow = update_flow(
            domain,
            {
                "model": "evidence",
                "id": str(evidence.id),
                "fields": {"status": "in_review"},
            },
        )
        assert start_instance(flow).status == WorkflowInstance.Status.COMPLETED
        evidence.refresh_from_db()
        assert evidence.status == "in_review"

    @pytest.mark.parametrize("decision", ["approved", "rejected"])
    def test_evidence_is_never_reviewed_by_a_workflow(self, decision):
        domain = make_domain("Evidence decision")
        evidence = Evidence.objects.create(name="Report", folder=domain)
        flow = update_flow(
            domain,
            {
                "model": "evidence",
                "id": str(evidence.id),
                "fields": {"status": decision},
            },
        )
        assert start_instance(flow).status == WorkflowInstance.Status.FAILED
        evidence.refresh_from_db()
        assert evidence.status == "draft"

    def test_leaving_a_decision_queues_the_file_again(self):
        domain = make_domain("Evidence reopened")
        evidence = Evidence.objects.create(name="Report", folder=domain)
        revision = EvidenceRevision.objects.create(
            evidence=evidence, link="https://example.com/report"
        )
        revision.record_review(publisher_user(), "approved")
        flow = update_flow(
            domain,
            {
                "model": "evidence",
                "id": str(evidence.id),
                "fields": {"status": "expired"},
            },
        )
        assert start_instance(flow).status == WorkflowInstance.Status.COMPLETED
        evidence.refresh_from_db()
        revision.refresh_from_db()
        assert evidence.status == "expired"
        assert revision.review_status == EvidenceRevision.ReviewStatus.PENDING
        assert revision.reviewed_by is None

    def test_risk_treatment_is_not_writable(self):
        assert "treatment" not in UPDATABLE_MODELS["risk_scenario"].fields
        assert not {"inherent_level", "current_level", "residual_level"} & set(
            UPDATABLE_MODELS["risk_scenario"].fields
        )

    def test_builder_offers_choices_and_fenced_values(self):
        from automation.workflows.actions import _writable_values

        assert "to_do" in _writable_values(
            UPDATABLE_MODELS["applied_control"], "status"
        )
        assert "dismissed" in _writable_values(UPDATABLE_MODELS["finding"], "status")
        assert _writable_values(UPDATABLE_MODELS["evidence"], "description") is None
        assert not {"approved", "rejected"} & _writable_values(
            UPDATABLE_MODELS["evidence"], "status"
        )

    def test_no_entry_may_write_name(self):
        assert not [key for key, e in UPDATABLE_MODELS.items() if "name" in e.fields]

    @pytest.mark.parametrize(
        "model,field",
        [
            # Cut from the first draft: a valuation, a narrative, a label, a
            # standing judgment. Widening the registry later is cheap;
            # narrowing it breaks published graphs, so re-adding needs a case.
            ("asset", "business_value"),
            ("entity", "is_active"),
            ("incident", "resolution"),
            ("compliance_assessment", "version"),
            ("risk_assessment", "version"),
            ("entity_assessment", "version"),
            ("risk_scenario", "existing_controls"),
            ("task_node", "due_date"),
        ],
    )
    def test_deliberately_unwritable_fields_stay_out(self, model, field):
        assert field not in UPDATABLE_MODELS[model].fields


@pytest.mark.django_db
class TestRelationWrites:
    def test_add_then_remove_links(self):
        domain = make_domain("Links")
        assessment = make_requirement_assessment(domain)
        first = AppliedControl.objects.create(name="C1", folder=domain)
        second = AppliedControl.objects.create(name="C2", folder=domain)
        add = update_flow(
            domain,
            {
                "model": "requirement_assessment",
                "id": str(assessment.id),
                "m2m": {
                    "applied_controls": {
                        "op": "add",
                        "values": f"{first.id},{second.id}",
                    }
                },
            },
        )
        instance = start_instance(add)
        assert output(instance)["relations"]["applied_controls"] == {
            "op": "add",
            "count": 2,
        }
        assert assessment.applied_controls.count() == 2

        remove = update_flow(
            domain,
            {
                "model": "requirement_assessment",
                "id": str(assessment.id),
                "m2m": {"applied_controls": {"op": "remove", "values": str(first.id)}},
            },
        )
        start_instance(remove)
        assert [c.name for c in assessment.applied_controls.all()] == ["C2"]

    def test_set_replaces_the_whole_relation(self):
        domain = make_domain("Replace")
        assessment = make_requirement_assessment(domain)
        old = Evidence.objects.create(name="Old", folder=domain)
        new = Evidence.objects.create(name="New", folder=domain)
        assessment.evidences.add(old)
        version = update_flow(
            domain,
            {
                "model": "requirement_assessment",
                "id": str(assessment.id),
                "m2m": {"evidences": {"op": "set", "values": [str(new.id)]}},
            },
        )
        start_instance(version)
        assert [e.name for e in assessment.evidences.all()] == ["New"]

    def test_values_may_come_from_an_upstream_node(self):
        domain = make_domain("Chained")
        assessment = make_requirement_assessment(domain)
        workflow = Workflow.objects.create(name="Create and link", folder=domain)
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        create = node(
            "action",
            label="Make control",
            action_config={
                "type": "create_object",
                "model": "applied_control",
                "fields": {"name": "Remediation"},
            },
        )
        link = node(
            "action",
            label="Link it",
            action_config={
                "type": "update_object",
                "model": "requirement_assessment",
                "id": str(assessment.id),
                "m2m": {
                    "applied_controls": {
                        "op": "add",
                        "values": "{{nodes.make_control.created_object_id}}",
                    }
                },
            },
        )
        end = node("end")
        save_graph(
            version,
            {
                "nodes": [start, create, link, end],
                "edges": [
                    edge(start, create),
                    edge(create, link),
                    edge(link, end),
                ],
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        # The whole point: no more orphaned controls.
        assert [c.name for c in assessment.applied_controls.all()] == ["Remediation"]

    def test_unknown_relation_id_fails_the_node(self):
        domain = make_domain("Missing link")
        assessment = make_requirement_assessment(domain)
        version = update_flow(
            domain,
            {
                "model": "requirement_assessment",
                "id": str(assessment.id),
                "m2m": {"applied_controls": {"op": "add", "values": str(uuid.uuid4())}},
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.FAILED

    def test_set_may_not_detach_an_out_of_scope_link(self):
        domain = make_domain("Displacing")
        elsewhere = make_domain("Elsewhere links")
        assessment = make_requirement_assessment(domain)
        foreign = AppliedControl.objects.create(name="Foreign", folder=elsewhere)
        mine = AppliedControl.objects.create(name="Mine", folder=domain)
        assessment.applied_controls.add(foreign)
        version = update_flow(
            domain,
            {
                "model": "requirement_assessment",
                "id": str(assessment.id),
                "m2m": {"applied_controls": {"op": "set", "values": str(mine.id)}},
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.FAILED
        assert [c.name for c in assessment.applied_controls.all()] == ["Foreign"]

    def test_relation_target_outside_scope_is_refused(self):
        domain = make_domain("Here")
        elsewhere = make_domain("Elsewhere")
        assessment = make_requirement_assessment(domain)
        foreign = AppliedControl.objects.create(name="Foreign", folder=elsewhere)
        version = update_flow(
            domain,
            {
                "model": "requirement_assessment",
                "id": str(assessment.id),
                "m2m": {"applied_controls": {"op": "add", "values": str(foreign.id)}},
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.FAILED
        assert assessment.applied_controls.count() == 0

    def test_entity_relationship_can_be_written(self):
        domain = make_domain("Entity relationship")
        entity = Entity.objects.create(name="Acme", folder=domain)
        relationship = Terminology.objects.create(
            name="Supplier",
            folder=domain,
            field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
            is_visible=True,
        )
        version = update_flow(
            domain,
            {
                "model": "entity",
                "id": str(entity.id),
                "m2m": {"relationship": {"op": "add", "values": str(relationship.id)}},
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        assert list(entity.relationship.all()) == [relationship]

    def test_assessment_solutions_and_reviewers_can_be_written(self):
        domain = make_domain("Assessment relations")
        entity = Entity.objects.create(name="Acme", folder=domain)
        assessment = EntityAssessment.objects.create(
            name="Vendor assessment", entity=entity, folder=domain
        )
        solution = Solution.objects.create(name="Support", provider_entity=entity)
        reviewer = Actor.objects.get(user=publisher_user())
        version = update_flow(
            domain,
            {
                "model": "entity_assessment",
                "id": str(assessment.id),
                "m2m": {
                    "solutions": {"op": "add", "values": str(solution.id)},
                    "reviewers": {"op": "add", "values": str(reviewer.id)},
                },
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        assert list(assessment.solutions.all()) == [solution]
        assert list(assessment.reviewers.all()) == [reviewer]

    @pytest.mark.parametrize(
        "field_path, is_visible",
        [
            (Terminology.FieldPath.ENTITY_SCORE_PROVIDER, True),
            (Terminology.FieldPath.ENTITY_RELATIONSHIP, False),
        ],
    )
    def test_relationship_only_takes_what_the_field_accepts(
        self, field_path, is_visible
    ):
        domain = make_domain("Entity relationship")
        entity = Entity.objects.create(name="Acme", folder=domain)
        term = Terminology.objects.create(
            name="Not offered",
            folder=domain,
            field_path=field_path,
            is_visible=is_visible,
        )
        version = update_flow(
            domain,
            {
                "model": "entity",
                "id": str(entity.id),
                "m2m": {"relationship": {"op": "add", "values": str(term.id)}},
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.FAILED
        assert entity.relationship.count() == 0

    def test_a_hidden_relationship_can_be_removed(self):
        domain = make_domain("Entity relationship")
        entity = Entity.objects.create(name="Acme", folder=domain)
        term = Terminology.objects.create(
            name="Retired",
            folder=domain,
            field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
            is_visible=False,
        )
        entity.relationship.add(term)
        version = update_flow(
            domain,
            {
                "model": "entity",
                "id": str(entity.id),
                "m2m": {"relationship": {"op": "remove", "values": str(term.id)}},
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.COMPLETED
        assert entity.relationship.count() == 0

    @pytest.mark.parametrize("operation", ["add", "remove", "set"])
    def test_a_solution_is_scoped_by_its_provider(self, operation):
        domain = make_domain("Here")
        entity = Entity.objects.create(name="Acme", folder=domain)
        assessment = EntityAssessment.objects.create(
            name="Vendor assessment", entity=entity, folder=domain
        )
        own = Solution.objects.create(name="Own", provider_entity=entity)
        foreign = Solution.objects.create(
            name="Foreign",
            provider_entity=Entity.objects.create(
                name="Other", folder=make_domain("Elsewhere")
            ),
        )
        # `set` names an allowed solution but would detach the foreign one.
        linked = [] if operation == "add" else [foreign]
        assessment.solutions.set(linked)
        target = own if operation == "set" else foreign
        version = update_flow(
            domain,
            {
                "model": "entity_assessment",
                "id": str(assessment.id),
                "m2m": {"solutions": {"op": operation, "values": str(target.id)}},
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.FAILED
        assert list(assessment.solutions.all()) == linked

    @pytest.mark.parametrize("can_view", [True, False])
    @pytest.mark.parametrize("relation", ["solutions", "reviewers", "relationship"])
    def test_a_new_link_must_be_viewable_by_the_run_identity(self, relation, can_view):
        domain = make_domain("Here")
        entity = Entity.objects.create(name="Acme", folder=domain)
        assessment = EntityAssessment.objects.create(
            name="Vendor assessment", entity=entity, folder=domain
        )
        if relation == "relationship":
            model, obj, view = "entity", entity, "view_terminology"
            target = Terminology.objects.create(
                name="Partner",
                folder=domain,
                field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
                is_visible=True,
            )
        elif relation == "reviewers":
            model, obj, view = "entity_assessment", assessment, "view_user"
            target = Actor.objects.get(
                user=User.objects.create_user(email="reviewer@tests.local")
            )
            User.objects.filter(pk=target.user_id).update(folder=domain)
        else:
            model, obj, view = "entity_assessment", assessment, "view_solution"
            target = Solution.objects.create(name="Support", provider_entity=entity)
        user = User.objects.create_user(email="limited@tests.local")
        codenames = [f"{verb}_{obj._meta.model_name}" for verb in ("view", "change")]
        grant(user, domain, codenames + [view] * can_view)

        def run(operation):
            version = update_flow(
                domain,
                {
                    "model": model,
                    "id": str(obj.id),
                    "m2m": {relation: {"op": operation, "values": str(target.id)}},
                },
            )
            version.run_as = user
            version.save()
            return start_instance(version).status

        linked = getattr(obj, relation)
        assert (run("add") == WorkflowInstance.Status.COMPLETED) is can_view
        assert linked.exists() is can_view
        # As in the API, only new links are checked.
        linked.set([target])
        assert run("set") == WorkflowInstance.Status.COMPLETED
        assert run("remove") == WorkflowInstance.Status.COMPLETED
        assert not linked.exists()

    def test_a_refused_relation_undoes_the_whole_update(self):
        domain = make_domain("Here")
        entity = Entity.objects.create(name="Acme", folder=domain)
        assessment = EntityAssessment.objects.create(
            name="Vendor assessment", entity=entity, folder=domain
        )
        foreign = Solution.objects.create(
            name="Foreign",
            provider_entity=Entity.objects.create(
                name="Other", folder=make_domain("Elsewhere")
            ),
        )
        reviewer = Actor.objects.get(user=publisher_user())
        version = update_flow(
            domain,
            {
                "model": "entity_assessment",
                "id": str(assessment.id),
                "fields": {"observation": "written"},
                "m2m": {
                    "reviewers": {"op": "add", "values": str(reviewer.id)},
                    "solutions": {"op": "add", "values": str(foreign.id)},
                },
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.FAILED
        assessment.refresh_from_db()
        assert not assessment.observation
        assert not assessment.reviewers.exists()


@pytest.mark.django_db
class TestScopeAndPermissions:
    def test_row_outside_the_subtree_is_invisible(self):
        domain = make_domain("Scoped")
        elsewhere = make_domain("Other domain")
        foreign = AppliedControl.objects.create(name="Foreign", folder=elsewhere)
        version = update_flow(
            domain,
            {
                "model": "applied_control",
                "id": str(foreign.id),
                "fields": {"status": "active"},
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.FAILED
        foreign.refresh_from_db()
        assert foreign.status != "active"

    def test_subtree_rows_are_reachable(self):
        parent = make_domain("Parent")
        child = make_domain("Child", parent=parent)
        control = AppliedControl.objects.create(name="Below", folder=child)
        version = update_flow(
            parent,
            {
                "model": "applied_control",
                "id": str(control.id),
                "fields": {"status": "active"},
            },
        )
        assert start_instance(version).status == WorkflowInstance.Status.COMPLETED

    def test_update_requires_the_change_permission(self):
        assert required_permissions(
            {"type": "update_object", "model": "applied_control"}
        ) == ["change_appliedcontrol"]
        assert required_permissions({"type": "update_object", "model": "nope"}) == []


class TestUpdateValidation:
    def _node(self, config):
        return WorkflowNode(action_config=config)

    def test_unknown_model(self):
        codes = {
            c
            for c, _ in validate_update_config(
                self._node({"type": "update_object", "model": "nope"})
            )
        }
        assert codes == {"action_update_unknown_model"}

    def test_missing_id_and_unwritable_field(self):
        codes = {
            c
            for c, _ in validate_update_config(
                self._node(
                    {
                        "type": "update_object",
                        "model": "requirement_assessment",
                        "fields": {"result": "compliant"},
                    }
                )
            )
        }
        assert codes == {"action_update_missing_id", "action_update_field_not_writable"}

    def test_value_outside_choices_is_refused_at_publish(self):
        codes = {
            c
            for c, _ in validate_update_config(
                self._node(
                    {
                        "type": "update_object",
                        "model": "security_exception",
                        "id": "{{payload.object_id}}",
                        "fields": {"status": "not_a_status"},
                    }
                )
            )
        }
        assert codes == {"action_update_value_not_allowed"}

    def test_relation_problems_are_caught_at_publish(self):
        codes = {
            c
            for c, _ in validate_update_config(
                self._node(
                    {
                        "type": "update_object",
                        "model": "applied_control",
                        "id": "x",
                        "m2m": {
                            "owner": {"op": "add", "values": ""},
                            "treatment": {"op": "add", "values": "x"},
                            "assets": {"op": "burn", "values": "x"},
                        },
                    }
                )
            )
        }
        assert codes == {
            "action_update_relation_no_values",
            "action_update_relation_not_writable",
            "action_update_bad_relation_op",
        }

    def test_a_value_outside_the_column_choices_is_refused_at_publish(self):
        codes = {
            c
            for c, _ in validate_update_config(
                self._node(
                    {
                        "type": "update_object",
                        "model": "applied_control",
                        "id": "{{payload.object_id}}",
                        "fields": {"status": "banana"},
                    }
                )
            )
        }
        assert codes == {"action_update_value_not_allowed"}

    def test_blank_inputs_are_ignored_like_they_are_at_runtime(self):
        """The builder renders an input per writable field and keeps keys
        across an action-type switch, so blanks and stale keys are normal."""
        assert (
            validate_update_config(
                self._node(
                    {
                        "type": "update_object",
                        "model": "applied_control",
                        "id": "{{payload.object_id}}",
                        "fields": {"name": "", "eta": "", "status": "active"},
                    }
                )
            )
            == []
        )

    def test_a_step_that_writes_nothing_is_refused(self):
        codes = {
            c
            for c, _ in validate_update_config(
                self._node(
                    {
                        "type": "update_object",
                        "model": "applied_control",
                        "id": "{{payload.object_id}}",
                        "fields": {"status": ""},
                    }
                )
            )
        }
        assert codes == {"action_update_nothing_to_write"}

    def test_templated_values_pass(self):
        assert (
            validate_update_config(
                self._node(
                    {
                        "type": "update_object",
                        "model": "applied_control",
                        "id": "{{payload.object_id}}",
                        "fields": {"status": "{{next_status}}"},
                        "m2m": {"owner": {"op": "set", "values": "{{owner_ids}}"}},
                    }
                )
            )
            == []
        )


@pytest.mark.django_db
class TestPublishIntegration:
    def test_a_guardrail_breach_blocks_publish(self):
        domain = make_domain("Publish")
        version = update_flow(
            domain,
            {
                "model": "requirement_assessment",
                "id": "{{payload.object_id}}",
                "fields": {"score": 5},
            },
        )
        codes = {error["code"] for error in validate_graph(version)}
        assert "action_update_field_not_writable" in codes

    def test_a_sound_update_graph_publishes(self):
        domain = make_domain("Publish ok")
        version = update_flow(
            domain,
            {
                "model": "applied_control",
                "id": "{{payload.object_id}}",
                "fields": {"status": "in_progress"},
            },
        )
        assert validate_graph(version) == []
