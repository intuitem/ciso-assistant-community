import uuid
from datetime import date

import pytest
from django.contrib.auth.models import Permission
from knox.models import AuthToken
from rest_framework import status
from rest_framework.test import APIClient
from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Evidence,
    Framework,
    HistoricalMetric,
    Perimeter,
    RequirementAssessment,
    RequirementNode,
    SecurityException,
    StoredLibrary,
)
from iam.models import Folder, Role, RoleAssignment, User

from test_utils import EndpointTestsQueries

# Generic compliance assessment data for tests
COMPLIANCE_ASSESSMENT_NAME = "Test Compliance Assessment"
COMPLIANCE_ASSESSMENT_DESCRIPTION = "Test Description"
COMPLIANCE_ASSESSMENT_VERSION = "1.0"


@pytest.mark.django_db
class TestComplianceAssessmentsUnauthenticated:
    """Perform tests on ComplianceAssessments API endpoint without authentication"""

    client = APIClient()

    def test_get_compliance_assessments(self, authenticated_client):
        """test to get compliance assessments from the API without authentication"""

        EndpointTestsQueries.Auth.import_object(authenticated_client, "Framework")
        EndpointTestsQueries.get_object(
            self.client,
            "Compliance Assessments",
            ComplianceAssessment,
            {
                "name": COMPLIANCE_ASSESSMENT_NAME,
                "description": COMPLIANCE_ASSESSMENT_DESCRIPTION,
                "perimeter": Perimeter.objects.create(
                    name="test", folder=Folder.objects.create(name="test")
                ),
                "framework": Framework.objects.all()[0],
            },
        )

    def test_create_compliance_assessments(self):
        """test to create compliance assessments with the API without authentication"""

        EndpointTestsQueries.create_object(
            self.client,
            "Compliance Assessments",
            ComplianceAssessment,
            {
                "name": COMPLIANCE_ASSESSMENT_NAME,
                "description": COMPLIANCE_ASSESSMENT_DESCRIPTION,
                "perimeter": Perimeter.objects.create(
                    name="test", folder=Folder.objects.create(name="test")
                ).id,
            },
        )

    def test_update_compliance_assessments(self, authenticated_client):
        """test to update compliance assessments with the API without authentication"""

        EndpointTestsQueries.Auth.import_object(authenticated_client, "Framework")
        EndpointTestsQueries.update_object(
            self.client,
            "Compliance Assessments",
            ComplianceAssessment,
            {
                "name": COMPLIANCE_ASSESSMENT_NAME,
                "description": COMPLIANCE_ASSESSMENT_DESCRIPTION,
                "perimeter": Perimeter.objects.create(
                    name="test", folder=Folder.objects.create(name="test")
                ),
                "framework": Framework.objects.all()[0],
            },
            {
                "name": "new " + COMPLIANCE_ASSESSMENT_NAME,
                "description": "new " + COMPLIANCE_ASSESSMENT_DESCRIPTION,
                "perimeter": Perimeter.objects.create(
                    name="test2", folder=Folder.objects.create(name="test2")
                ).id,
            },
        )

    def test_delete_compliance_assessments(self, authenticated_client):
        """test to delete compliance assessments with the API without authentication"""

        EndpointTestsQueries.Auth.import_object(authenticated_client, "Framework")
        EndpointTestsQueries.delete_object(
            self.client,
            "Compliance Assessments",
            ComplianceAssessment,
            {
                "name": COMPLIANCE_ASSESSMENT_NAME,
                "perimeter": Perimeter.objects.create(
                    name="test", folder=Folder.objects.create(name="test")
                ),
                "framework": Framework.objects.all()[0],
            },
        )


@pytest.mark.django_db
class TestComplianceAssessmentsAuthenticated:
    """Perform tests on ComplianceAssessments API endpoint with authentication"""

    def test_get_compliance_assessments(self, test):
        """test to get compliance assessments from the API with authentication"""

        EndpointTestsQueries.Auth.import_object(test.admin_client, "Framework")
        perimeter = Perimeter.objects.create(name="test", folder=test.folder)

        EndpointTestsQueries.Auth.get_object(
            test.client,
            "Compliance Assessments",
            ComplianceAssessment,
            {
                "name": COMPLIANCE_ASSESSMENT_NAME,
                "description": COMPLIANCE_ASSESSMENT_DESCRIPTION,
                "version": COMPLIANCE_ASSESSMENT_VERSION,
                "perimeter": perimeter,
                "framework": Framework.objects.all()[0],
            },
            {
                "perimeter": {
                    "id": str(perimeter.id),
                    "str": perimeter.folder.name + "/" + perimeter.name,
                },
                "framework": {
                    "id": str(Framework.objects.all()[0].id),
                    "str": str(Framework.objects.all()[0]),
                },
            },
            user_group=test.user_group,
            scope=str(test.folder),
        )

    def test_create_compliance_assessments(self, test):
        """test to create compliance assessments with the API with authentication"""

        EndpointTestsQueries.Auth.import_object(test.admin_client, "Framework")
        perimeter = Perimeter.objects.create(name="test", folder=test.folder)

        EndpointTestsQueries.Auth.create_object(
            test.client,
            "Compliance Assessments",
            ComplianceAssessment,
            {
                "name": COMPLIANCE_ASSESSMENT_NAME,
                "description": COMPLIANCE_ASSESSMENT_DESCRIPTION,
                "version": COMPLIANCE_ASSESSMENT_VERSION,
                "perimeter": str(perimeter.id),
                "framework": str(Framework.objects.all()[0].id),
            },
            {
                "perimeter": {
                    "id": str(perimeter.id),
                    "str": perimeter.folder.name + "/" + perimeter.name,
                },
                "framework": {
                    "id": str(Framework.objects.all()[0].id),
                    "str": str(Framework.objects.all()[0]),
                },
            },
            user_group=test.user_group,
            scope=str(test.folder),
        )

    def test_update_compliance_assessments(self, test):
        """test to update compliance assessments with the API with authentication"""

        EndpointTestsQueries.Auth.import_object(test.admin_client, "Documents")
        EndpointTestsQueries.Auth.import_object(test.admin_client, "Framework")
        EndpointTestsQueries.Auth.import_object(test.admin_client, "Framework2")
        perimeter = Perimeter.objects.create(name="test", folder=test.folder)
        perimeter2 = Perimeter.objects.create(name="test2", folder=test.folder)
        # Framework has no Meta ordering, so all()[0]/all()[1] are
        # nondeterministic on PostgreSQL — pin the import order explicitly.
        frameworks = list(Framework.objects.order_by("created_at", "pk"))

        EndpointTestsQueries.Auth.update_object(
            test.client,
            "Compliance Assessments",
            ComplianceAssessment,
            {
                "name": COMPLIANCE_ASSESSMENT_NAME,
                "description": COMPLIANCE_ASSESSMENT_DESCRIPTION,
                "version": COMPLIANCE_ASSESSMENT_VERSION,
                "perimeter": perimeter,
                "framework": frameworks[0],
            },
            {
                "name": "new " + COMPLIANCE_ASSESSMENT_NAME,
                "description": "new " + COMPLIANCE_ASSESSMENT_DESCRIPTION,
                "version": COMPLIANCE_ASSESSMENT_VERSION + ".1",
                "perimeter": str(perimeter2.id),
                "framework": str(frameworks[1].id),
            },
            {
                "perimeter": {
                    "id": str(perimeter.id),
                    "str": perimeter.folder.name + "/" + perimeter.name,
                    "folder": {
                        "id": str(perimeter.folder.id),
                        "str": perimeter.folder.name,
                    },
                },
                "framework": {
                    "id": str(frameworks[0].id),
                    "urn": frameworks[0].urn,
                    "str": str(frameworks[0]),
                    "implementation_groups_definition": None,
                    "outcomes_definition": [],
                    "reference_controls": [
                        {"id": str(rc["id"]), "str": rc["str"], "urn": rc["urn"]}
                        for rc in frameworks[0].reference_controls
                    ],
                    "min_score": frameworks[0].min_score,
                    "max_score": frameworks[0].max_score,
                    "ref_id": str(frameworks[0].ref_id),
                    "has_update": False,
                },
            },
            user_group=test.user_group,
            scope=str(test.folder),
        )

    def test_delete_compliance_assessments(self, test):
        """test to delete compliance assessments with the API with authentication"""

        EndpointTestsQueries.Auth.import_object(test.admin_client, "Framework")
        perimeter = Perimeter.objects.create(name="test", folder=test.folder)

        EndpointTestsQueries.Auth.delete_object(
            test.client,
            "Compliance Assessments",
            ComplianceAssessment,
            {
                "name": COMPLIANCE_ASSESSMENT_NAME,
                "perimeter": perimeter,
                "framework": Framework.objects.all()[0],
            },
            user_group=test.user_group,
            scope=str(test.folder),
        )


# ---------------------------------------------------------------------------
# Helpers for the list-progress tests below. Kept module-local: they assemble
# a synthetic framework + audit + RAs without going through the library
# loader, which the parametrised tests above already exercise.
# ---------------------------------------------------------------------------


def _make_framework(name: str | None = None) -> Framework:
    name = name or f"perf-test-fw-{uuid.uuid4().hex[:6]}"
    return Framework.objects.create(
        folder=Folder.get_root_folder(),
        name=name,
        provider="test",
        urn=f"urn:test:framework:{uuid.uuid4().hex[:12]}",
        ref_id=name,
        min_score=0,
        max_score=4,
    )


def _make_requirement(framework: Framework, ref_id: str, **kwargs) -> RequirementNode:
    kwargs.setdefault("assessable", True)
    return RequirementNode.objects.create(
        folder=framework.folder,
        framework=framework,
        urn=f"{framework.urn}:req:{ref_id}",
        ref_id=ref_id,
        name=f"requirement {ref_id}",
        **kwargs,
    )


def _make_audit(folder: Folder, framework: Framework, **kwargs) -> ComplianceAssessment:
    name = kwargs.pop("name", f"audit-{uuid.uuid4().hex[:6]}")
    return ComplianceAssessment.objects.create(
        folder=folder,
        framework=framework,
        name=name,
        ref_id=kwargs.pop("ref_id", name),
        **kwargs,
    )


def _list_progress(client: APIClient, audit_id) -> int:
    r = client.get("/api/compliance-assessments/")
    assert r.status_code == status.HTTP_200_OK, r.content
    body = r.json()
    results = body["results"] if isinstance(body, dict) and "results" in body else body
    target = str(audit_id)
    for item in results:
        if item.get("id") == target:
            return item["progress"]
    raise AssertionError(f"audit {target} not in {len(results)} list results")


# Progress modes: the status field's visibility is the mode switch. It is
# visible by default (DEFAULT_VISIBILITY), so a bare audit is STATUS MODE
# (only `done` counts). Hiding it switches to CONTENT MODE (questionnaire,
# else result when visible, else score above the resolved minimum).
_HIDDEN_PAIR = {"auditor": "hidden", "respondent": "hidden"}


def _content_mode(**extra_hidden_fields) -> dict:
    fv = {"status": dict(_HIDDEN_PAIR)}
    for field in extra_hidden_fields.get("hide", []):
        fv[field] = dict(_HIDDEN_PAIR)
    return fv


@pytest.mark.django_db
class TestComplianceAssessmentListProgress:
    """`/api/compliance-assessments/` list `progress` field is computed by
    `ComplianceAssessmentViewSet._get_optimized_object_data` (per-page,
    per-mode GROUP BY) and read from `optimized_data` by the list serializer.
    Pin the numeric output across the modes and branches so the path
    can't drift silently."""

    def test_progress_zero_when_all_not_assessed(self, authenticated_client):
        """Default RA state → 0 % in both modes (no done, no content)."""
        framework = _make_framework()
        for i in range(4):
            _make_requirement(framework, f"R{i}")
        audit = _make_audit(Folder.get_root_folder(), framework)
        audit.create_requirement_assessments()

        assert _list_progress(authenticated_client, audit.id) == 0

    def test_status_mode_only_done_counts(self, authenticated_client):
        """Status field visible (the default) → status mode: results are
        ignored, only `done` requirements count."""
        framework = _make_framework()
        for i in range(4):
            _make_requirement(framework, f"D{i}")
        audit = _make_audit(Folder.get_root_folder(), framework)
        audit.create_requirement_assessments()

        ras = list(audit.requirement_assessments.all())
        for ra in ras:  # content everywhere, must not count
            ra.result = RequirementAssessment.Result.COMPLIANT
            ra.save(update_fields=["result"])
        ras[0].status = RequirementAssessment.Status.DONE
        ras[0].save(update_fields=["status"])

        assert _list_progress(authenticated_client, audit.id) == 25

    def test_progress_partial_assessed(self, authenticated_client):
        """Content mode (status hidden): 1 of 4 RAs marked compliant → 25 %."""
        framework = _make_framework()
        for i in range(4):
            _make_requirement(framework, f"P{i}")
        audit = _make_audit(
            Folder.get_root_folder(), framework, field_visibility=_content_mode()
        )
        audit.create_requirement_assessments()

        ras = list(audit.requirement_assessments.all())
        ras[0].result = RequirementAssessment.Result.COMPLIANT
        ras[0].save(update_fields=["result"])

        assert _list_progress(authenticated_client, audit.id) == 25

    def test_score_alone_does_not_count_when_result_visible(self, authenticated_client):
        """Content mode with the result field visible: the result decides,
        a score alone (e.g. left by the scoring pre-fill) never counts."""
        framework = _make_framework()
        for i in range(2):
            _make_requirement(framework, f"S{i}")
        audit = _make_audit(
            Folder.get_root_folder(), framework, field_visibility=_content_mode()
        )
        audit.create_requirement_assessments()

        ras = list(audit.requirement_assessments.all())
        ras[0].score = 3  # leave result = NOT_ASSESSED on purpose
        ras[0].save(update_fields=["score"])

        assert _list_progress(authenticated_client, audit.id) == 0

    def test_score_only_audit_min_does_not_count(self, authenticated_client):
        """Score-only audit (status and result hidden): a score left at the
        scale minimum is indistinguishable from the pre-fill and does not
        count; a score strictly above the minimum does."""
        framework = _make_framework()  # min_score=0, max_score=4
        for i in range(2):
            _make_requirement(framework, f"SO{i}")
        audit = _make_audit(
            Folder.get_root_folder(),
            framework,
            field_visibility=_content_mode(hide=["result"]),
        )
        audit.create_requirement_assessments()

        ras = list(audit.requirement_assessments.all())
        ras[0].score = 0  # == resolved minimum: pre-fill value
        ras[0].save(update_fields=["score"])
        ras[1].score = 3  # deliberate scoring
        ras[1].save(update_fields=["score"])

        assert _list_progress(authenticated_client, audit.id) == 50

    def test_score_only_audit_counts_not_applicable(self, authenticated_client):
        """Score-only audit: a requirement marked not applicable (the
        applicability toggle) is done, though it gets no score."""
        framework = _make_framework()  # min_score=0, max_score=4
        for i in range(2):
            _make_requirement(framework, f"NA{i}")
        audit = _make_audit(
            Folder.get_root_folder(),
            framework,
            field_visibility=_content_mode(hide=["result"]),
        )
        audit.create_requirement_assessments()

        ra = audit.requirement_assessments.first()
        ra.result = RequirementAssessment.Result.NOT_APPLICABLE
        ra.save(update_fields=["result"])

        assert _list_progress(authenticated_client, audit.id) == 50
        # The in-memory form agrees with the SQL one.
        assert RequirementAssessment.progress_assessed_scalar(
            "to_do",
            RequirementAssessment.Result.NOT_APPLICABLE,
            None,
            None,
            status_driven=False,
            has_questions=False,
            result_visible=False,
        )

    def test_progress_all_assessed(self, authenticated_client):
        framework = _make_framework()
        for i in range(3):
            _make_requirement(framework, f"A{i}")
        audit = _make_audit(
            Folder.get_root_folder(), framework, field_visibility=_content_mode()
        )
        audit.create_requirement_assessments()
        for ra in audit.requirement_assessments.all():
            ra.result = RequirementAssessment.Result.COMPLIANT
            ra.save(update_fields=["result"])

        assert _list_progress(authenticated_client, audit.id) == 100

    def test_non_assessable_requirements_excluded(self, authenticated_client):
        """The `requirement__assessable=True` filter must apply to both
        numerator and denominator: a non-assessable requirement neither
        adds to the total nor prevents reaching 100 %."""
        framework = _make_framework()
        _make_requirement(framework, "AS-0")
        _make_requirement(framework, "AS-1")
        _make_requirement(framework, "NA-0", assessable=False)
        _make_requirement(framework, "NA-1", assessable=False)
        audit = _make_audit(
            Folder.get_root_folder(), framework, field_visibility=_content_mode()
        )
        audit.create_requirement_assessments()

        for ra in audit.requirement_assessments.all():
            if ra.requirement.ref_id == "AS-0":
                ra.result = RequirementAssessment.Result.COMPLIANT
                ra.save(update_fields=["result"])

        # 1 / 2 assessable assessed → 50 %, not 1/4 = 25 %.
        assert _list_progress(authenticated_client, audit.id) == 50

    def test_progress_with_implementation_groups(self, authenticated_client):
        """The implementation-groups branch (in-memory scalar loop) must
        compute the same cascade when only some RAs match the audit's IGs."""
        framework = _make_framework()
        for i in range(2):
            _make_requirement(framework, f"G1-{i}", implementation_groups=["G1"])
        for i in range(2):
            _make_requirement(framework, f"G2-{i}", implementation_groups=["G2"])
        audit = _make_audit(
            Folder.get_root_folder(),
            framework,
            selected_implementation_groups=["G1"],
            field_visibility=_content_mode(),
        )
        audit.create_requirement_assessments()

        ras_by_ref = {
            ra.requirement.ref_id: ra for ra in audit.requirement_assessments.all()
        }
        ras_by_ref["G1-0"].result = RequirementAssessment.Result.COMPLIANT
        ras_by_ref["G1-0"].save(update_fields=["result"])
        ras_by_ref["G2-0"].result = RequirementAssessment.Result.COMPLIANT
        ras_by_ref["G2-0"].save(update_fields=["result"])

        # Denominator = 2 G1 RAs, numerator = 1 → 50 %.
        assert _list_progress(authenticated_client, audit.id) == 50

    def test_progress_with_implementation_groups_no_match(self, authenticated_client):
        """Audit selects an IG with no matching requirements → total = 0 →
        the `if total else 0` guard returns 0 %."""
        framework = _make_framework()
        _make_requirement(framework, "ONLY", implementation_groups=["G1"])
        audit = _make_audit(
            Folder.get_root_folder(),
            framework,
            selected_implementation_groups=["NONEXISTENT"],
        )
        audit.create_requirement_assessments()

        assert _list_progress(authenticated_client, audit.id) == 0


# ---------------------------------------------------------------------------
# Map-from-audit feature
# ---------------------------------------------------------------------------

R = RequirementAssessment.Result
S = RequirementAssessment.Status


@pytest.mark.django_db
class TestComplianceAssessmentMapFrom:
    """Integration tests for the map-from-audit feature: the merge strategy in
    core.mappings.merge.compute_map_from_merge plus the `map_from`
    (POST) and `map_from_preview` (GET) endpoints and their guards.

    Same-framework cases exercise the full-coverage merge path without needing
    a mapping library; cross-framework cases load a RequirementMappingSet into
    the engine to exercise partial coverage and mapping_inference.
    """

    # --- helpers -----------------------------------------------------------
    def _audit(self, framework, **kwargs):
        audit = _make_audit(Folder.get_root_folder(), framework, **kwargs)
        audit.create_requirement_assessments()
        return audit

    def _ra(self, audit, ref):
        return audit.requirement_assessments.get(requirement__ref_id=ref)

    def _map_from(self, client, target, source):
        return client.post(
            f"/api/compliance-assessments/{target.id}/map_from/",
            {"source_audit_id": str(source.id)},
            format="json",
        )

    def _preview(self, client, target, source_id):
        return client.get(
            f"/api/compliance-assessments/{target.id}/map_from_preview/",
            {"source_audit_id": str(source_id)},
        )

    def _load_mapping(self, source_fw, target_fw, mappings, **library_fields):
        """mappings: list of (source_ref_id, target_ref_id, relationship)."""
        rms = {
            "urn": f"urn:test:req_mapping_set:{uuid.uuid4().hex[:8]}",
            "name": "test mapping",
            "source_framework_urn": source_fw.urn,
            "target_framework_urn": target_fw.urn,
            "requirement_mappings": [
                {
                    "source_requirement_urn": f"{source_fw.urn}:req:{s}",
                    "target_requirement_urn": f"{target_fw.urn}:req:{t}",
                    "relationship": rel,
                }
                for (s, t, rel) in mappings
            ],
        }
        return StoredLibrary.objects.create(
            ref_id=f"test-map-{uuid.uuid4().hex[:6]}",
            locale="en",
            version=1,
            hash_checksum=uuid.uuid4().hex,
            is_loaded=True,
            content={"requirement_mapping_sets": [rms]},
            **{
                "urn": f"urn:test:lib:{uuid.uuid4().hex[:8]}",
                "name": "test mapping lib",
                **library_fields,
            },
        )

    # --- same-framework merge strategy -------------------------------------
    def test_full_copy_into_empty_target(self, authenticated_client):
        """Same framework, empty target: source values are copied verbatim,
        M2M unioned; an untouched requirement stays at its default."""
        fw = _make_framework()
        for r in ("A", "B"):
            _make_requirement(fw, r)
        source = self._audit(fw)
        target = self._audit(fw)
        # Scoring is hidden by default; enable it on both audits so the
        # visibility intersection includes score/is_scored.
        source.scoring_enabled = True
        source.save()
        target.scoring_enabled = True
        target.save()

        ctrl = AppliedControl.objects.create(
            name="ctrl", folder=Folder.get_root_folder()
        )
        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.status = S.DONE
        sa.score = 3
        sa.is_scored = True
        sa.observation = "src obs"
        sa.save()
        sa.applied_controls.add(ctrl)

        resp = self._map_from(authenticated_client, target, source)
        assert resp.status_code == status.HTTP_200_OK, resp.content
        assert resp.json()["updated_count"] == 1

        ta = self._ra(target, "A")
        assert ta.result == R.COMPLIANT
        assert ta.status == S.DONE
        assert ta.score == 3
        assert ta.is_scored is True
        assert ta.observation == "src obs"
        assert ctrl in ta.applied_controls.all()
        # mapping_inference is not recorded for a same-framework direct copy
        assert ta.mapping_inference in ({}, None)
        # untouched requirement keeps the default
        assert self._ra(target, "B").result == R.NOT_ASSESSED

    def test_source_default_does_not_overwrite_assessed_target(
        self, authenticated_client
    ):
        """Full coverage must NOT clobber a real target result with a source
        value that is merely the default (not_assessed). Regression guard."""
        fw = _make_framework()
        _make_requirement(fw, "A")
        _make_requirement(fw, "B")
        source = self._audit(fw)
        target = self._audit(fw)

        # source A is meaningful so the call maps something; source B stays default
        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.save()
        # target B was manually assessed
        tb = self._ra(target, "B")
        tb.result = R.PARTIALLY_COMPLIANT
        tb.save()

        resp = self._map_from(authenticated_client, target, source)
        assert resp.status_code == status.HTTP_200_OK, resp.content

        # source B (not_assessed) must not overwrite target B (partially_compliant)
        assert self._ra(target, "B").result == R.PARTIALLY_COMPLIANT

    def test_observation_concatenated_and_idempotent(self, authenticated_client):
        fw = _make_framework()
        _make_requirement(fw, "A")
        source = self._audit(fw)
        target = self._audit(fw)

        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.observation = "SRC"
        sa.save()
        ta = self._ra(target, "A")
        ta.observation = "TGT"
        ta.save()

        self._map_from(authenticated_client, target, source)
        ta = self._ra(target, "A")
        assert ta.observation == "TGT\n\n---\nSRC"

        # re-run map-from with the same source: no duplicate appended
        self._map_from(authenticated_client, target, source)
        assert self._ra(target, "A").observation == "TGT\n\n---\nSRC"

    def test_is_scored_not_leaked_when_scoring_disabled(self, authenticated_client):
        fw = _make_framework()
        _make_requirement(fw, "A")
        source = self._audit(fw)
        target = self._audit(fw)
        source.scoring_enabled = True
        source.save()
        target.scoring_enabled = False
        target.save()

        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.score = 3
        sa.is_scored = True
        sa.save()

        resp = self._map_from(authenticated_client, target, source)
        assert resp.status_code == status.HTTP_200_OK, resp.content
        ta = self._ra(target, "A")
        assert ta.is_scored is False
        assert ta.score is None

    def test_preview_shape(self, authenticated_client):
        fw = _make_framework()
        _make_requirement(fw, "A")
        _make_requirement(fw, "B")
        source = self._audit(fw)
        target = self._audit(fw)
        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.save()

        resp = self._preview(authenticated_client, target, source.id)
        assert resp.status_code == status.HTTP_200_OK, resp.content
        body = resp.json()
        assert body["updated_count"] == 1
        # IG-correct denominator: assessable RAs that actually exist
        assert body["assessable_requirements_count"] == 2
        assert "current_results" in body and "projected_results" in body
        diffs = body["differences"]
        assert len(diffs) == 1
        diff = diffs[0]
        assert diff["requirement"]["ref_id"] == "A"
        # source requirement surfaced in the preview
        assert diff["sources"] and diff["sources"][0]["ref_id"] == "A"
        # no mapping is used between two audits on the same framework
        assert body["used_mapping_sets"] == []

    # --- endpoint guards ---------------------------------------------------
    def test_locked_target_rejected(self, authenticated_client):
        fw = _make_framework()
        _make_requirement(fw, "A")
        source = self._audit(fw)
        target = self._audit(fw)
        target.is_locked = True
        target.save()

        assert (
            self._map_from(authenticated_client, target, source).status_code
            == status.HTTP_403_FORBIDDEN
        )
        assert (
            self._preview(authenticated_client, target, source.id).status_code
            == status.HTTP_403_FORBIDDEN
        )

    def test_unknown_source_rejected(self, authenticated_client):
        fw = _make_framework()
        _make_requirement(fw, "A")
        target = self._audit(fw)
        resp = authenticated_client.post(
            f"/api/compliance-assessments/{target.id}/map_from/",
            {"source_audit_id": str(uuid.uuid4())},
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_preview_requires_source_param(self, authenticated_client):
        fw = _make_framework()
        _make_requirement(fw, "A")
        target = self._audit(fw)
        resp = authenticated_client.get(
            f"/api/compliance-assessments/{target.id}/map_from_preview/"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    # --- cross-framework (mapping engine) ----------------------------------
    def test_cross_framework_full_equal_copies_and_sets_inference(
        self, authenticated_client
    ):
        src_fw = _make_framework()
        tgt_fw = _make_framework()
        _make_requirement(src_fw, "A")
        _make_requirement(tgt_fw, "X")
        self._load_mapping(src_fw, tgt_fw, [("A", "X", "equal")])

        source = self._audit(src_fw)
        target = self._audit(tgt_fw)
        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.save()

        resp = self._map_from(authenticated_client, target, source)
        assert resp.status_code == status.HTTP_200_OK, resp.content

        tx = self._ra(target, "X")
        assert tx.result == R.COMPLIANT
        # cross-framework records provenance
        srcs = (tx.mapping_inference or {}).get("source_requirement_assessments", {})
        assert any(f"{src_fw.urn}:req:A" == k for k in srcs)

    def test_cross_framework_intersect_only_fills_and_adds_controls(
        self, authenticated_client
    ):
        src_fw = _make_framework()
        tgt_fw = _make_framework()
        _make_requirement(src_fw, "A")
        _make_requirement(tgt_fw, "X")
        self._load_mapping(src_fw, tgt_fw, [("A", "X", "intersect")])

        source = self._audit(src_fw)
        target = self._audit(tgt_fw)
        ctrl = AppliedControl.objects.create(name="c", folder=Folder.get_root_folder())
        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.save()
        sa.applied_controls.add(ctrl)
        # target X already assessed -> partial coverage must leave it alone
        tx = self._ra(target, "X")
        tx.result = R.PARTIALLY_COMPLIANT
        tx.save()

        resp = self._map_from(authenticated_client, target, source)
        assert resp.status_code == status.HTTP_200_OK, resp.content

        tx = self._ra(target, "X")
        assert tx.result == R.PARTIALLY_COMPLIANT  # not overwritten
        assert ctrl in tx.applied_controls.all()  # but control added

    @pytest.mark.parametrize("narrow_first", [True, False])
    def test_only_assessable_requirements_count_when_choosing_the_path(
        self, authenticated_client, narrow_first
    ):
        """One path reaches three nodes, but only one of them is assessable. The
        other reaches two assessable ones, and all three endpoints take it."""
        src_fw = _make_framework()
        tgt_fw = _make_framework()
        _make_requirement(src_fw, "A")
        for ref in ("X", "Y"):
            _make_requirement(tgt_fw, ref)
        for ref in ("H1", "H2"):
            _make_requirement(tgt_fw, ref, assessable=False)
        paths = [("X", "H1", "H2"), ("X", "Y")]
        # The engine reads the libraries in the order of their URNs.
        for i, targets in enumerate(paths if narrow_first else paths[::-1]):
            mid_fw = _make_framework()
            self._load_mapping(
                src_fw, mid_fw, [("A", "M", "equal")], urn=f"urn:test:lib:{i}-in"
            )
            self._load_mapping(
                mid_fw,
                tgt_fw,
                [("M", target, "equal") for target in targets],
                urn=f"urn:test:lib:{i}-out",
            )

        source = self._audit(src_fw)
        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.save()

        target = self._audit(tgt_fw)
        resp = self._map_from(authenticated_client, target, source)
        assert resp.status_code == status.HTTP_200_OK, resp.content
        assert self._ra(target, "Y").result == R.COMPLIANT

        resp = authenticated_client.get(
            f"/api/compliance-assessments/{source.id}/frameworks/"
        )
        assert resp.status_code == status.HTTP_200_OK, resp.content
        [listed] = [f for f in resp.json() if f["id"] == str(tgt_fw.id)]
        assert listed["results"]["compliant"] == 2

        resp = authenticated_client.post(
            "/api/compliance-assessments/",
            {
                "name": "mapped",
                "folder": str(Folder.get_root_folder().id),
                "framework": str(tgt_fw.id),
                "baseline": str(source.id),
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        created = ComplianceAssessment.objects.get(id=resp.json()["id"])
        assert self._ra(created, "Y").result == R.COMPLIANT

    def test_cross_framework_no_mapping_path_rejected(self, authenticated_client):
        src_fw = _make_framework()
        tgt_fw = _make_framework()
        _make_requirement(src_fw, "A")
        _make_requirement(tgt_fw, "X")
        # no mapping library loaded for this pair

        source = self._audit(src_fw)
        target = self._audit(tgt_fw)
        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.save()

        resp = self._map_from(authenticated_client, target, source)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_used_mapping_sets_are_described_before_mapping(self, authenticated_client):
        """What a mapping says about itself is available before it is applied,
        in both directions and for every hop, in the user's language."""
        src_fw, pivot_fw, tgt_fw = (_make_framework() for _ in range(3))
        _make_requirement(src_fw, "A")
        _make_requirement(pivot_fw, "P")
        _make_requirement(tgt_fw, "X")
        first = self._load_mapping(
            src_fw,
            pivot_fw,
            [("A", "P", "equal")],
            name="first",
            # A framework named in a description must stay in the list of targets.
            description=f"Check A before you go on from {pivot_fw} to {tgt_fw}.",
            translations={"fr": {"name": "premier", "description": "Vérifiez A."}},
        )
        second = self._load_mapping(
            pivot_fw, tgt_fw, [("P", "X", "equal")], name="second"
        )
        source = self._audit(src_fw)
        target = self._audit(tgt_fw)
        sa = self._ra(source, "A")
        sa.result = R.COMPLIANT
        sa.save()

        described = [
            {"id": str(first.id), "name": "first", "description": first.description},
            {"id": str(second.id), "name": "second", "description": None},
        ]
        preview = self._preview(authenticated_client, target, source.id)
        assert preview.json()["used_mapping_sets"] == described

        url = f"/api/compliance-assessments/{source.id}/frameworks/"
        options = {
            option["id"]: option["used_mapping_sets"]
            for option in authenticated_client.get(url).json()
        }
        assert options == {
            str(src_fw.id): [],
            str(pivot_fw.id): described[:1],
            str(tgt_fw.id): described,
        }

        french = authenticated_client.get(url, headers={"Accept-Language": "fr"})
        by_id = {option["id"]: option["used_mapping_sets"] for option in french.json()}
        assert by_id[str(pivot_fw.id)] == [
            {"id": str(first.id), "name": "premier", "description": "Vérifiez A."}
        ]

    def test_target_behind_two_pivots_is_listed_once(self, authenticated_client):
        """Two paths of the same length lead to the target, through libraries
        that hold their mapping set under the older, singular key."""
        src_fw, left_fw, right_fw, tgt_fw = (_make_framework() for _ in range(4))
        for fw in (src_fw, left_fw, right_fw, tgt_fw):
            _make_requirement(fw, "A")
        for pivot_fw in (left_fw, right_fw):
            library = self._load_mapping(src_fw, pivot_fw, [("A", "A", "equal")])
            (mapping_set,) = library.content["requirement_mapping_sets"]
            library.content = {"requirement_mapping_set": mapping_set}
            library.save()
            self._load_mapping(pivot_fw, tgt_fw, [("A", "A", "equal")])

        resp = authenticated_client.get(
            f"/api/compliance-assessments/{self._audit(src_fw).id}/frameworks/"
        )
        hops = {o["id"]: len(o["used_mapping_sets"]) for o in resp.json()}
        assert len(resp.json()) == 4
        assert hops == {
            str(src_fw.id): 0,
            str(left_fw.id): 1,
            str(right_fw.id): 1,
            str(tgt_fw.id): 2,
        }

    @pytest.mark.parametrize("may_read_libraries", [False, True])
    def test_used_mapping_sets_follow_library_access(
        self, app_config, may_read_libraries
    ):
        """A role that reads audits and no libraries keeps both actions, without
        the name and the description of the mapping."""
        src_fw, tgt_fw = _make_framework(), _make_framework()
        _make_requirement(src_fw, "A")
        _make_requirement(tgt_fw, "X")
        self._load_mapping(
            src_fw, tgt_fw, [("A", "X", "equal")], description="For auditors only."
        )
        source = self._audit(src_fw)
        target = self._audit(tgt_fw)

        codenames = [
            "view_folder",
            "view_complianceassessment",
            "view_compliance_assessment_full",
        ]
        if may_read_libraries:
            codenames.append("view_storedlibrary")
        role = Role.objects.create(name="reader", folder=Folder.get_root_folder())
        role.permissions.set(Permission.objects.filter(codename__in=codenames))
        user = User.objects.create_user("reader@tests.com")
        assignment = RoleAssignment.objects.create(
            user=user, role=role, folder=Folder.get_root_folder(), is_recursive=True
        )
        assignment.perimeter_folders.add(Folder.get_root_folder())
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
        )

        preview = self._preview(client, target, source.id)
        assert preview.status_code == status.HTTP_200_OK, preview.content
        options = client.get(f"/api/compliance-assessments/{source.id}/frameworks/")
        assert options.status_code == status.HTTP_200_OK, options.content
        (option,) = [o for o in options.json() if o["id"] == str(tgt_fw.id)]
        for used in (preview.json()["used_mapping_sets"], option["used_mapping_sets"]):
            assert [s["description"] for s in used] == (
                ["For auditors only."] if may_read_libraries else []
            )

    @pytest.mark.parametrize("cross_framework", [False, True])
    def test_only_links_the_caller_can_view_are_copied(
        self, cross_framework, app_config
    ):
        root = Folder.get_root_folder()
        domain, other = (
            Folder.objects.create(name=name, parent_folder=root)
            for name in ("domain", "other")
        )
        src_fw = tgt_fw = _make_framework()
        _make_requirement(src_fw, "A")
        if cross_framework:
            tgt_fw = _make_framework()
            _make_requirement(tgt_fw, "A")
            self._load_mapping(src_fw, tgt_fw, [("A", "A", "equal")])
        source, target = _make_audit(domain, src_fw), _make_audit(domain, tgt_fw)
        for audit in (source, target):
            audit.create_requirement_assessments()
        links = {
            "applied_controls": AppliedControl,
            "evidences": Evidence,
            "security_exceptions": SecurityException,
        }
        source_ra, target_ra = self._ra(source, "A"), self._ra(target, "A")
        source_ra.result = R.COMPLIANT
        source_ra.save()
        for field, model in links.items():
            for name, folder in (("visible", domain), ("hidden", other)):
                getattr(source_ra, field).add(
                    model.objects.create(name=name, folder=folder)
                )
            getattr(target_ra, field).add(
                model.objects.create(name="already linked", folder=other)
            )

        analyst = User.objects.create_user("analyst@tests.com")
        reader = Role.objects.create(name="framework reader", folder=root)
        reader.permissions.set(Permission.objects.filter(codename="view_framework"))
        for role, folder in (
            (Role.objects.get(name="BI-RL-ANA"), domain),
            (reader, root),
        ):
            RoleAssignment.objects.create(
                user=analyst, role=role, folder=root, is_recursive=role != reader
            ).perimeter_folders.add(folder)
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=analyst)[1]}"
        )

        def linked(ra, field):
            return set(getattr(ra, field).values_list("name", flat=True))

        preview = self._preview(client, target, source.id)
        assert preview.status_code == status.HTTP_200_OK, preview.content
        (difference,) = preview.json()["differences"]
        assert difference["m2m_added"] == dict.fromkeys(links, 1)
        applied = self._map_from(client, target, source)
        assert applied.status_code == status.HTTP_200_OK, applied.content
        for field in links:
            assert linked(target_ra, field) == {"visible", "already linked"}

        created = client.post(
            "/api/compliance-assessments/",
            {
                "name": "copy",
                "folder": str(domain.id),
                "framework": str(tgt_fw.id),
                "baseline": str(source.id),
            },
            format="json",
        )
        assert created.status_code == status.HTTP_201_CREATED, created.content
        copy_ra = self._ra(
            ComplianceAssessment.objects.get(id=created.json()["id"]), "A"
        )
        for field in links:
            # A same-framework baseline has never carried security exceptions.
            carried = cross_framework or field != "security_exceptions"
            assert linked(copy_ra, field) == ({"visible"} if carried else set())


# ---------------------------------------------------------------------------
# Object-level authorization on custom detail actions
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestComplianceAssessmentDetailActionAuthorization:
    """The `frameworks` and `progress_ts` detail actions must fetch the audit
    through `get_object()` so folder scoping applies: a user without a role
    on the audit's folder gets the same 404 as the standard detail endpoint
    and cannot tell whether the object exists."""

    @pytest.fixture
    def audit(self, app_config):
        framework = _make_framework()
        _make_requirement(framework, "R0")
        domain = Folder.objects.create(
            name="idor-domain", parent_folder=Folder.get_root_folder()
        )
        audit = _make_audit(domain, framework)
        audit.create_requirement_assessments()
        HistoricalMetric.objects.create(
            model="ComplianceAssessment",
            object_id=audit.id,
            date=date(2026, 1, 1),
            data={"reqs": {"progress_perc": 42}},
        )
        return audit

    @pytest.fixture
    def outsider_client(self, app_config):
        """An authenticated user with no role assignment on any folder."""
        user = User.objects.create_user("outsider@tests.com")
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
        )
        return client

    def test_frameworks_requires_folder_access(
        self, authenticated_client, outsider_client, audit
    ):
        url = f"/api/compliance-assessments/{audit.id}/frameworks/"
        assert outsider_client.get(url).status_code == status.HTTP_404_NOT_FOUND
        resp = authenticated_client.get(url)
        assert resp.status_code == status.HTTP_200_OK, resp.content
        assert isinstance(resp.json(), list)

    def test_progress_ts_requires_folder_access(
        self, authenticated_client, outsider_client, audit
    ):
        url = f"/api/compliance-assessments/{audit.id}/progress_ts/"
        assert outsider_client.get(url).status_code == status.HTTP_404_NOT_FOUND
        resp = authenticated_client.get(url)
        assert resp.status_code == status.HTTP_200_OK, resp.content
        # Snapshots are date-ordered; creating the audit auto-records one for
        # today, so only pin the synthetic (oldest) point.
        assert resp.json()["data"][0] == ["2026-01-01", 42]

    def test_unknown_audit_is_404(self, authenticated_client):
        """Nonexistent UUIDs must 404: `frameworks` used to raise a bare
        DoesNotExist (500) and `progress_ts` returned an empty 200."""
        missing = uuid.uuid4()
        for action in ("frameworks", "progress_ts"):
            resp = authenticated_client.get(
                f"/api/compliance-assessments/{missing}/{action}/"
            )
            assert resp.status_code == status.HTTP_404_NOT_FOUND, action


@pytest.mark.django_db
class TestComplianceAssessmentCreationScoring:
    """Creation seeds the minimum score only where nobody else sets it:
    question-driven requirements are scored by their answers, as when scoring
    is turned on (a checklist without scores must never count as a 0)."""

    def test_question_requirements_are_not_seeded(self, authenticated_client):
        from core.models import Question, QuestionChoice
        from core.utils import AUDITOR_ONLY

        framework = _make_framework()
        framework.field_visibility = {"score": AUDITOR_ONLY, "is_scored": AUDITOR_ONLY}
        framework.save()
        manual = _make_requirement(framework, "MANUAL")
        for ref_id, add_scores in (("SCORED", (0, 4)), ("CHECKLIST", (None, None))):
            node = _make_requirement(framework, ref_id)
            question = Question.objects.create(
                requirement_node=node,
                urn=f"{node.urn}:question:1",
                type=Question.Type.UNIQUE_CHOICE
                if ref_id == "SCORED"
                else Question.Type.MULTIPLE_CHOICE,
            )
            for i, add_score in enumerate(add_scores):
                QuestionChoice.objects.create(
                    question=question,
                    urn=f"{question.urn}:choice:{i}",
                    value=str(i),
                    add_score=add_score,
                    order=i,
                )

        response = authenticated_client.post(
            "/api/compliance-assessments/",
            {
                "name": "seeding",
                "folder": str(Folder.get_root_folder().id),
                "framework": str(framework.id),
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED, response.json()
        ras = {
            ra.requirement.ref_id: (ra.score, ra.is_scored)
            for ra in RequirementAssessment.objects.filter(
                compliance_assessment_id=response.json()["id"]
            ).select_related("requirement")
        }
        assert ras == {
            manual.ref_id: (0, True),
            "SCORED": (None, False),
            "CHECKLIST": (None, False),
        }
