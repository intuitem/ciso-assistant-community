import pytest
from rest_framework.test import APIClient

from core.models import Finding, FindingsAssessment, TaskTemplate
from iam.models import Folder, User


@pytest.fixture
def setup(db):
    root = Folder.get_root_folder()
    domain = Folder.objects.create(
        parent_folder=root,
        name="Findings Domain",
        content_type=Folder.ContentType.DOMAIN,
    )
    other_domain = Folder.objects.create(
        parent_folder=root,
        name="Other Domain",
        content_type=Folder.ContentType.DOMAIN,
    )
    binder = FindingsAssessment.objects.create(name="Pentest 2026", folder=domain)
    other_binder = FindingsAssessment.objects.create(
        name="Audit 2026", folder=other_domain
    )

    admin = User.objects.create_superuser("findings-admin@tests.com")
    client = APIClient()
    client.force_authenticate(admin)

    return {
        "domain": domain,
        "other_domain": other_domain,
        "binder": binder,
        "other_binder": other_binder,
        "client": client,
    }


def create_finding(client, **payload):
    return client.post("/api/findings/", payload, format="json")


def set_flag(enabled: bool):
    from global_settings.models import GlobalSettings
    from global_settings.utils import clear_feature_flags_cache

    gs, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS, defaults={"value": {}}
    )
    gs.value = {**(gs.value or {}), "findings_from_requirements": enabled}
    gs.save()
    clear_feature_flags_cache()


class TestFindingsFromRequirements:
    """A finding raised from a requirement lands in the audit's own binder."""

    @pytest.fixture
    def audit(self, setup):
        from core.models import (
            ComplianceAssessment,
            Framework,
            RequirementAssessment,
            RequirementNode,
        )

        framework = Framework.objects.create(name="F", folder=Folder.get_root_folder())
        node = RequirementNode.objects.create(
            framework=framework,
            urn="urn:test:req:1",
            ref_id="1",
            assessable=True,
            folder=Folder.get_root_folder(),
        )
        assessment = ComplianceAssessment.objects.create(
            name="ISO audit", folder=setup["domain"], framework=framework
        )
        # Requirement assessments are created by the audit's create flow, not by the
        # model's save, so make the one under test explicitly.
        return assessment, RequirementAssessment.objects.create(
            compliance_assessment=assessment,
            requirement=node,
            folder=setup["domain"],
        )

    def test_the_setting_gates_it(self, setup, audit):
        _, requirement_assessment = audit
        set_flag(False)
        res = setup["client"].post(
            f"/api/requirement-assessments/{requirement_assessment.id}/findings-binder/"
        )
        assert res.status_code == 403

    def test_a_locked_audit_has_no_binder(self, setup, audit):
        assessment, requirement_assessment = audit
        set_flag(True)
        assessment.is_locked = True
        assessment.save()
        res = setup["client"].post(
            f"/api/requirement-assessments/{requirement_assessment.id}/findings-binder/"
        )
        assert res.status_code == 403
        assert not FindingsAssessment.objects.filter(
            compliance_assessment=assessment
        ).exists()
        set_flag(False)

    def test_a_locked_audit_takes_no_finding_from_the_api_either(self, setup, audit):
        assessment, requirement_assessment = audit
        assessment.is_locked = True
        assessment.save()
        res = create_finding(
            setup["client"],
            name="Late",
            folder=str(setup["domain"].id),
            requirement_assessment=str(requirement_assessment.id),
        )
        assert res.status_code == 400
        assert "requirement_assessment" in res.json()

        # Reparenting an existing finding onto it is refused the same way.
        finding = Finding.objects.create(name="Orphan", folder=setup["domain"])
        res = setup["client"].patch(
            f"/api/findings/{finding.id}/",
            {"requirement_assessment": str(requirement_assessment.id)},
            format="json",
        )
        assert res.status_code == 400
        finding.refresh_from_db()
        assert finding.requirement_assessment is None

    def test_a_finding_already_on_a_locked_audit_can_still_be_closed(
        self, setup, audit
    ):
        # #5390: the edit form resends the unchanged requirement_assessment.
        assessment, requirement_assessment = audit
        finding = Finding.objects.create(
            name="Bound",
            folder=setup["domain"],
            requirement_assessment=requirement_assessment,
        )
        assessment.is_locked = True
        assessment.save()
        res = setup["client"].patch(
            f"/api/findings/{finding.id}/",
            {
                "requirement_assessment": str(requirement_assessment.id),
                "status": "closed",
            },
            format="json",
        )
        assert res.status_code == 200, res.json()
        finding.refresh_from_db()
        assert finding.status == "closed"

    def test_the_binder_is_created_once_and_bound_to_the_audit(self, setup, audit):
        assessment, requirement_assessment = audit
        set_flag(True)
        endpoint = (
            f"/api/requirement-assessments/{requirement_assessment.id}/findings-binder/"
        )

        first = setup["client"].post(endpoint)
        assert first.status_code == 201, first.json()
        second = setup["client"].post(endpoint)
        assert second.status_code == 200
        assert second.json()["id"] == first.json()["id"]

        binder = FindingsAssessment.objects.get(id=first.json()["id"])
        assert binder.compliance_assessment == assessment
        assert binder.folder == assessment.folder
        assert binder.category == "audit"
        set_flag(False)

    def test_the_binder_name_distinguishes_it_from_the_audit(self, setup, audit):
        assessment, requirement_assessment = audit
        set_flag(True)
        binder_id = (
            setup["client"]
            .post(
                f"/api/requirement-assessments/{requirement_assessment.id}/findings-binder/"
            )
            .json()["id"]
        )
        binder = FindingsAssessment.objects.get(id=binder_id)
        assert binder.name != assessment.name
        assert "findings" in binder.name.lower()
        set_flag(False)

    def test_a_requirement_assessment_can_carry_several_findings(self, setup, audit):
        assessment, requirement_assessment = audit
        set_flag(True)
        binder_id = (
            setup["client"]
            .post(
                f"/api/requirement-assessments/{requirement_assessment.id}/findings-binder/"
            )
            .json()["id"]
        )

        for name in ("Major nonconformity", "Minor nonconformity"):
            res = setup["client"].post(
                "/api/findings/",
                {
                    "name": name,
                    "findings_assessment": binder_id,
                    "requirement_assessment": str(requirement_assessment.id),
                    "requirement_node": str(requirement_assessment.requirement_id),
                },
                format="json",
            )
            assert res.status_code == 201, res.json()

        listed = setup["client"].get(
            f"/api/findings/?requirement_assessment={requirement_assessment.id}"
        )
        assert {f["name"] for f in listed.json()["results"]} == {
            "Major nonconformity",
            "Minor nonconformity",
        }
        # And each one links back to what raised it.
        assert listed.json()["results"][0]["requirement_assessment"]["id"] == str(
            requirement_assessment.id
        )
        set_flag(False)

    def test_the_audit_lists_its_findings_through_the_binder(self, setup, audit):
        assessment, requirement_assessment = audit
        set_flag(True)
        binder_id = (
            setup["client"]
            .post(
                f"/api/requirement-assessments/{requirement_assessment.id}/findings-binder/"
            )
            .json()["id"]
        )

        res = setup["client"].post(
            "/api/findings/",
            {
                "name": "Nonconformity",
                "findings_assessment": binder_id,
                "requirement_node": str(requirement_assessment.requirement_id),
            },
            format="json",
        )
        assert res.status_code == 201, res.json()

        listed = setup["client"].get(
            f"/api/findings-assessments/?compliance_assessment={assessment.id}"
        )
        assert [b["id"] for b in listed.json()["results"]] == [binder_id]
        set_flag(False)


class TestPickingExistingFindings:
    """An existing finding can be bound to a requirement assessment from the
    assessment's side, like applied controls and evidences."""

    @pytest.fixture
    def audit(self, setup):
        from core.models import (
            ComplianceAssessment,
            Framework,
            RequirementAssessment,
            RequirementNode,
        )

        framework = Framework.objects.create(name="F", folder=Folder.get_root_folder())
        node = RequirementNode.objects.create(
            framework=framework,
            urn="urn:test:req:1",
            ref_id="1",
            assessable=True,
            folder=Folder.get_root_folder(),
        )
        assessment = ComplianceAssessment.objects.create(
            name="ISO audit", folder=setup["domain"], framework=framework
        )
        return RequirementAssessment.objects.create(
            compliance_assessment=assessment,
            requirement=node,
            folder=setup["domain"],
        )

    def test_the_assessment_exposes_its_findings(self, setup, audit):
        finding = Finding.objects.create(
            name="Bound",
            folder=setup["domain"],
            findings_assessment=setup["binder"],
            requirement_assessment=audit,
        )
        res = setup["client"].get(f"/api/requirement-assessments/{audit.id}/")
        assert res.status_code == 200
        assert [f["id"] for f in res.json()["findings"]] == [str(finding.id)]

    def test_patching_findings_binds_and_unbinds(self, setup, audit):
        kept = Finding.objects.create(
            name="Kept", folder=setup["domain"], requirement_assessment=audit
        )
        dropped = Finding.objects.create(
            name="Dropped", folder=setup["domain"], requirement_assessment=audit
        )
        picked = Finding.objects.create(
            name="Picked",
            folder=setup["other_domain"],
            findings_assessment=setup["other_binder"],
        )
        picked_before = picked.updated_at

        res = setup["client"].patch(
            f"/api/requirement-assessments/{audit.id}/",
            {"findings": [str(kept.id), str(picked.id)]},
            format="json",
        )
        assert res.status_code == 200, res.json()

        for finding in (kept, dropped, picked):
            finding.refresh_from_db()
        assert kept.requirement_assessment == audit
        assert picked.requirement_assessment == audit
        assert dropped.requirement_assessment is None
        # Binding does not move the finding out of its own binder.
        assert picked.findings_assessment == setup["other_binder"]
        # It is an edit of the finding, so it shows as one.
        assert picked.updated_at > picked_before

    def test_a_locked_binder_keeps_its_findings(self, setup, audit):
        setup["binder"].is_locked = True
        setup["binder"].save()
        locked = Finding.objects.create(
            name="Locked",
            folder=setup["domain"],
            findings_assessment=setup["binder"],
        )
        res = setup["client"].patch(
            f"/api/requirement-assessments/{audit.id}/",
            {"findings": [str(locked.id)]},
            format="json",
        )
        assert res.status_code == 400
        locked.refresh_from_db()
        assert locked.requirement_assessment is None

    def test_a_finding_bound_elsewhere_is_not_stolen(self, setup, audit):
        from core.models import RequirementAssessment

        other = RequirementAssessment.objects.create(
            compliance_assessment=audit.compliance_assessment,
            requirement=audit.requirement,
            folder=setup["domain"],
        )
        taken = Finding.objects.create(
            name="Taken", folder=setup["domain"], requirement_assessment=other
        )
        res = setup["client"].patch(
            f"/api/requirement-assessments/{audit.id}/",
            {"findings": [str(taken.id)]},
            format="json",
        )
        assert res.status_code == 400
        taken.refresh_from_db()
        assert taken.requirement_assessment == other

    def test_the_picker_lists_the_unbound_and_its_own(self, setup, audit):
        from core.models import RequirementAssessment

        other = RequirementAssessment.objects.create(
            compliance_assessment=audit.compliance_assessment,
            requirement=audit.requirement,
            folder=setup["domain"],
        )
        own = Finding.objects.create(
            name="Own", folder=setup["domain"], requirement_assessment=audit
        )
        free = Finding.objects.create(name="Free", folder=setup["domain"])
        Finding.objects.create(
            name="Taken", folder=setup["domain"], requirement_assessment=other
        )
        res = setup["client"].get(
            f"/api/findings/?requirement_assessment=--&requirement_assessment={audit.id}"
        )
        assert res.status_code == 200
        assert {f["id"] for f in res.json()["results"]} == {str(own.id), str(free.id)}

    def test_binding_needs_change_permission_on_the_finding(self, setup, audit):
        from iam.models import Role, RoleAssignment
        from core.utils import RoleCodename

        # Analyst on the audit's domain only: can edit the assessment, cannot touch
        # a finding that lives in another domain.
        analyst = User.objects.create_user("findings-analyst@tests.com")
        assignment = RoleAssignment.objects.create(
            user=analyst,
            role=Role.objects.get(name=RoleCodename.ANALYST.value),
            folder=Folder.get_root_folder(),
            is_recursive=True,
        )
        assignment.perimeter_folders.add(setup["domain"])
        client = APIClient()
        client.force_authenticate(analyst)

        foreign = Finding.objects.create(
            name="Foreign",
            folder=setup["other_domain"],
            findings_assessment=setup["other_binder"],
        )
        res = client.patch(
            f"/api/requirement-assessments/{audit.id}/",
            {"findings": [str(foreign.id)]},
            format="json",
        )
        assert res.status_code == 403
        foreign.refresh_from_db()
        assert foreign.requirement_assessment is None

        own = Finding.objects.create(name="Own", folder=setup["domain"])
        res = client.patch(
            f"/api/requirement-assessments/{audit.id}/",
            {"findings": [str(own.id)]},
            format="json",
        )
        assert res.status_code == 200, res.json()
        own.refresh_from_db()
        assert own.requirement_assessment == audit

    def test_an_unchanged_locked_finding_does_not_block_the_save(self, setup, audit):
        locked = Finding.objects.create(
            name="Locked",
            folder=setup["domain"],
            findings_assessment=setup["binder"],
            requirement_assessment=audit,
        )
        setup["binder"].is_locked = True
        setup["binder"].save()
        res = setup["client"].patch(
            f"/api/requirement-assessments/{audit.id}/",
            {"findings": [str(locked.id)], "observation": "still fine"},
            format="json",
        )
        assert res.status_code == 200, res.json()


class TestStandaloneFinding:
    def test_create_without_assessment_requires_a_folder(self, setup):
        res = create_finding(setup["client"], name="Orphan")
        assert res.status_code == 400
        assert "folder" in res.json()

    def test_create_without_assessment(self, setup):
        res = create_finding(
            setup["client"], name="Orphan", folder=str(setup["domain"].id)
        )
        assert res.status_code == 201
        finding = Finding.objects.get(id=res.json()["id"])
        assert finding.findings_assessment is None
        assert finding.folder == setup["domain"]

    def test_create_with_assessment_inherits_its_folder(self, setup):
        res = create_finding(
            setup["client"],
            name="Bound",
            findings_assessment=str(setup["binder"].id),
            folder=str(setup["other_domain"].id),
        )
        assert res.status_code == 201
        finding = Finding.objects.get(id=res.json()["id"])
        assert finding.folder == setup["domain"]

    def test_read_serializer_tolerates_a_missing_assessment(self, setup):
        finding = Finding.objects.create(name="Orphan", folder=setup["domain"])
        res = setup["client"].get(f"/api/findings/{finding.id}/")
        assert res.status_code == 200
        body = res.json()
        assert body["findings_assessment"] is None
        assert body["perimeter"] is None

    def test_deleting_the_assessment_still_cascades_to_its_findings(self, setup):
        finding = Finding.objects.create(
            name="Bound", folder=setup["domain"], findings_assessment=setup["binder"]
        )
        standalone = Finding.objects.create(name="Orphan", folder=setup["domain"])
        setup["binder"].delete()
        assert not Finding.objects.filter(id=finding.id).exists()
        assert Finding.objects.filter(id=standalone.id).exists()


class TestExtraFields:
    def test_finding_recommendation_round_trip(self, setup):
        res = create_finding(
            setup["client"],
            name="Orphan",
            folder=str(setup["domain"].id),
            recommendation="Rotate the key and **document** it",
        )
        assert res.status_code == 201, res.json()
        finding = Finding.objects.get(id=res.json()["id"])
        assert finding.recommendation == "Rotate the key and **document** it"

        res = setup["client"].get(f"/api/findings/{finding.id}/")
        assert res.json()["recommendation"] == "Rotate the key and **document** it"

    def test_findings_assessment_extra_fields_round_trip(self, setup):
        payload = {
            "name": "Pentest 2027",
            "folder": str(setup["domain"].id),
            "objectives": "Cover the **external** perimeter",
            "budget": "25000.00",
            "expenses": "1250.50",
            "reference_link": "https://example.com/report",
            "start_date": "2026-09-01",
        }
        res = setup["client"].post("/api/findings-assessments/", payload, format="json")
        assert res.status_code == 201, res.json()

        binder = FindingsAssessment.objects.get(id=res.json()["id"])
        assert binder.objectives == "Cover the **external** perimeter"
        assert str(binder.budget) == "25000.00"
        assert str(binder.expenses) == "1250.50"
        assert binder.reference_link == "https://example.com/report"
        assert str(binder.start_date) == "2026-09-01"

        body = setup["client"].get(f"/api/findings-assessments/{binder.id}/").json()
        assert body["budget"] == "25000.00"
        assert body["expenses"] == "1250.50"
        assert body["start_date"] == "2026-09-01"

    def test_negative_budget_is_rejected(self, setup):
        res = setup["client"].post(
            "/api/findings-assessments/",
            {"name": "Bad", "folder": str(setup["domain"].id), "budget": "-1"},
            format="json",
        )
        assert res.status_code == 400
        assert "budget" in res.json()


class TestTaskTemplates:
    def test_create_with_task_templates(self, setup):
        task = TaskTemplate.objects.create(name="Remediate", folder=setup["domain"])
        res = create_finding(
            setup["client"],
            name="Orphan",
            folder=str(setup["domain"].id),
            task_templates=[str(task.id)],
        )
        assert res.status_code == 201, res.json()
        finding = Finding.objects.get(id=res.json()["id"])
        assert list(finding.task_templates.all()) == [task]

    def test_update_replaces_task_templates(self, setup):
        first = TaskTemplate.objects.create(name="First", folder=setup["domain"])
        second = TaskTemplate.objects.create(name="Second", folder=setup["domain"])
        finding = Finding.objects.create(name="Orphan", folder=setup["domain"])
        finding.task_templates.set([first])

        res = setup["client"].patch(
            f"/api/findings/{finding.id}/",
            {"task_templates": [str(second.id)]},
            format="json",
        )
        assert res.status_code == 200, res.json()
        assert list(finding.task_templates.all()) == [second]

    def test_list_exposes_task_templates(self, setup):
        task = TaskTemplate.objects.create(name="Remediate", folder=setup["domain"])
        finding = Finding.objects.create(name="Orphan", folder=setup["domain"])
        finding.task_templates.set([task])

        res = setup["client"].get("/api/findings/")
        assert res.status_code == 200
        row = next(r for r in res.json()["results"] if r["id"] == str(finding.id))
        assert [t["id"] for t in row["task_templates"]] == [str(task.id)]

    def test_object_endpoint_exposes_task_templates(self, setup):
        # The "select existing" modal seeds itself from /object/ and PATCHes the whole
        # list back: if the field were missing there, picking one would wipe the rest.
        first = TaskTemplate.objects.create(name="First", folder=setup["domain"])
        finding = Finding.objects.create(name="Orphan", folder=setup["domain"])
        finding.task_templates.set([first])

        res = setup["client"].get(f"/api/findings/{finding.id}/object/")
        assert res.status_code == 200
        assert res.json()["task_templates"] == [str(first.id)]

    def test_read_serializer_exposes_task_templates(self, setup):
        task = TaskTemplate.objects.create(name="Remediate", folder=setup["domain"])
        finding = Finding.objects.create(name="Orphan", folder=setup["domain"])
        finding.task_templates.set([task])

        res = setup["client"].get(f"/api/findings/{finding.id}/")
        assert res.status_code == 200
        assert [t["id"] for t in res.json()["task_templates"]] == [str(task.id)]


class TestBinderFilter:
    @pytest.fixture
    def findings(self, setup):
        return {
            "unfiled": Finding.objects.create(name="Orphan", folder=setup["domain"]),
            "here": Finding.objects.create(
                name="Bound",
                folder=setup["domain"],
                findings_assessment=setup["binder"],
            ),
            "elsewhere": Finding.objects.create(
                name="Other",
                folder=setup["other_domain"],
                findings_assessment=setup["other_binder"],
            ),
        }

    def ids(self, res):
        assert res.status_code == 200, res.json()
        return {r["id"] for r in res.json()["results"]}

    def test_double_dash_selects_the_unfiled(self, setup, findings):
        res = setup["client"].get("/api/findings/?findings_assessment=--")
        assert self.ids(res) == {str(findings["unfiled"].id)}

    def test_a_binder_selects_its_own(self, setup, findings):
        res = setup["client"].get(
            f"/api/findings/?findings_assessment={setup['binder'].id}"
        )
        assert self.ids(res) == {str(findings["here"].id)}

    def test_double_dash_combines_with_a_binder(self, setup, findings):
        res = setup["client"].get(
            f"/api/findings/?findings_assessment=--&findings_assessment={setup['binder'].id}"
        )
        assert self.ids(res) == {
            str(findings["unfiled"].id),
            str(findings["here"].id),
        }

    def test_no_filter_returns_everything(self, setup, findings):
        res = setup["client"].get("/api/findings/")
        assert self.ids(res) == {str(f.id) for f in findings.values()}


class TestReparenting:
    def test_attach_moves_the_finding_to_the_assessment_folder(self, setup):
        finding = Finding.objects.create(name="Orphan", folder=setup["domain"])
        res = setup["client"].patch(
            f"/api/findings/{finding.id}/",
            {"findings_assessment": str(setup["other_binder"].id)},
            format="json",
        )
        assert res.status_code == 200
        finding.refresh_from_db()
        assert finding.findings_assessment == setup["other_binder"]
        assert finding.folder == setup["other_domain"]

    def test_detach_keeps_the_folder(self, setup):
        finding = Finding.objects.create(
            name="Bound", folder=setup["domain"], findings_assessment=setup["binder"]
        )
        res = setup["client"].patch(
            f"/api/findings/{finding.id}/",
            {"findings_assessment": None},
            format="json",
        )
        assert res.status_code == 200
        finding.refresh_from_db()
        assert finding.findings_assessment is None
        assert finding.folder == setup["domain"]

    def test_moving_a_bound_finding_is_rejected(self, setup):
        finding = Finding.objects.create(
            name="Bound", folder=setup["domain"], findings_assessment=setup["binder"]
        )
        res = setup["client"].patch(
            f"/api/findings/{finding.id}/",
            {"folder": str(setup["other_domain"].id)},
            format="json",
        )
        assert res.status_code == 400
        assert "folder" in res.json()

    def test_moving_a_standalone_finding_is_allowed(self, setup):
        finding = Finding.objects.create(name="Orphan", folder=setup["domain"])
        res = setup["client"].patch(
            f"/api/findings/{finding.id}/",
            {"folder": str(setup["other_domain"].id)},
            format="json",
        )
        assert res.status_code == 200
        finding.refresh_from_db()
        assert finding.folder == setup["other_domain"]

    def test_attaching_to_a_locked_assessment_is_rejected(self, setup):
        setup["binder"].is_locked = True
        setup["binder"].save()
        finding = Finding.objects.create(name="Orphan", folder=setup["domain"])
        res = setup["client"].patch(
            f"/api/findings/{finding.id}/",
            {"findings_assessment": str(setup["binder"].id)},
            format="json",
        )
        assert res.status_code == 400


class TestBatchAction:
    def test_batch_change_findings_assessment(self, setup):
        findings = [
            Finding.objects.create(name=f"Orphan {i}", folder=setup["domain"])
            for i in range(3)
        ]
        res = setup["client"].post(
            "/api/findings/batch-action/",
            {
                "action": "change_field",
                "ids": [str(f.id) for f in findings],
                "field": "findings_assessment",
                "value": str(setup["binder"].id),
            },
            format="json",
        )
        assert res.status_code == 200, res.json()
        for finding in findings:
            finding.refresh_from_db()
            assert finding.findings_assessment == setup["binder"]

    def test_batch_detach(self, setup):
        findings = [
            Finding.objects.create(
                name=f"Bound {i}",
                folder=setup["domain"],
                findings_assessment=setup["binder"],
            )
            for i in range(3)
        ]
        res = setup["client"].post(
            "/api/findings/batch-action/",
            {
                "action": "change_field",
                "ids": [str(f.id) for f in findings],
                "field": "findings_assessment",
                "value": None,
            },
            format="json",
        )
        assert res.status_code == 200, res.json()
        for finding in findings:
            finding.refresh_from_db()
            assert finding.findings_assessment is None
            assert finding.folder == setup["domain"]

    def test_batch_change_folder_on_standalone_findings(self, setup):
        findings = [
            Finding.objects.create(name=f"Orphan {i}", folder=setup["domain"])
            for i in range(2)
        ]
        res = setup["client"].post(
            "/api/findings/batch-action/",
            {
                "action": "change_folder",
                "ids": [str(f.id) for f in findings],
                "value": str(setup["other_domain"].id),
            },
            format="json",
        )
        assert res.status_code == 200, res.json()
        for finding in findings:
            finding.refresh_from_db()
            assert finding.folder == setup["other_domain"]


class TestFindingsAssessmentPdf:
    """The report is rendered by Typst now, not a Django template.

    The behavioural assertions that used to live here — actors named rather than
    emailed, observations not truncated — moved to
    `core/tests/test_findings_report_pdf.py`, where they run against the engine
    that actually produces the PDF.
    """

    def test_pdf_endpoint_renders(self, setup):
        res = setup["client"].get(
            f"/api/findings-assessments/{setup['binder'].id}/pdf/"
        )
        assert res.status_code == 200
        assert res["Content-Type"] == "application/pdf"


class TestDueDateFilter:
    """The calendar asks for the findings due in one month (due_date__year/__month)."""

    def test_filters_by_due_date_year_and_month(self, setup):
        client, binder = setup["client"], setup["binder"]
        for name, due_date in [
            ("due in november", "2026-11-15"),
            ("due in december", "2026-12-15"),
            ("due a year earlier", "2025-11-15"),
            ("no due date", None),
        ]:
            payload = {"name": name, "findings_assessment": str(binder.id)}
            if due_date:
                payload["due_date"] = due_date
            assert create_finding(client, **payload).status_code == 201

        res = client.get("/api/findings/?due_date__year=2026&due_date__month=11")
        assert res.status_code == 200
        assert [f["name"] for f in res.json()["results"]] == ["due in november"]
