"""Tests for CEL outcome evaluation engine."""

from unittest.mock import patch

import pytest
from core.models import (
    Answer,
    ComplianceAssessment,
    Framework,
    Perimeter,
    Question,
    QuestionChoice,
    RequirementAssessment,
    RequirementNode,
)
from iam.models import Folder


@pytest.fixture
def cel_setup(db):
    """Framework with two assessable nodes and a compliance assessment."""
    folder = Folder.get_root_folder()
    fw = Framework.objects.create(
        name="CEL Test Framework",
        folder=folder,
        min_score=0,
        max_score=100,
        outcomes_definition=[
            {
                "ref_id": "rule_high",
                "expression": "assessment.score_sum >= 150",
                "result": "pass",
                "label": "High",
            },
            {
                "ref_id": "rule_medium",
                "expression": "assessment.score_sum >= 50",
                "result": "partial",
                "label": "Medium",
            },
            {
                "ref_id": "rule_low",
                "expression": "true",
                "result": "fail",
                "label": "Low",
            },
        ],
    )
    rn1 = RequirementNode.objects.create(
        framework=fw,
        urn="urn:test:risk:req_node:cel:001",
        ref_id="CEL-001",
        assessable=True,
        folder=folder,
    )
    rn2 = RequirementNode.objects.create(
        framework=fw,
        urn="urn:test:risk:req_node:cel:002",
        ref_id="CEL-002",
        assessable=True,
        folder=folder,
    )
    perimeter = Perimeter.objects.create(name="CEL Perim", folder=folder)
    ca = ComplianceAssessment.objects.create(
        name="CEL CA",
        framework=fw,
        folder=folder,
        perimeter=perimeter,
        min_score=0,
        max_score=100,
    )
    RequirementAssessment.objects.create(
        compliance_assessment=ca,
        requirement=rn1,
        folder=folder,
    )
    RequirementAssessment.objects.create(
        compliance_assessment=ca,
        requirement=rn2,
        folder=folder,
    )
    # Re-fetch so from_db sets _loaded_cel_values for change detection
    ra1 = RequirementAssessment.objects.get(compliance_assessment=ca, requirement=rn1)
    ra2 = RequirementAssessment.objects.get(compliance_assessment=ca, requirement=rn2)
    return {
        "framework": fw,
        "ca": ca,
        "rn1": rn1,
        "rn2": rn2,
        "ra1": ra1,
        "ra2": ra2,
        "folder": folder,
    }


# ---------------------------------------------------------------------------
# TestBuildCelContext
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestBuildCelContext:
    def test_zero_fill_defaults(self, cel_setup):
        from core.cel_service import build_cel_context

        ctx, hidden = build_cel_context(cel_setup["ca"])
        assert hidden == set()
        assert ctx["assessment"]["total_count"] == 2
        assert ctx["assessment"]["score_sum"] == 0
        assert ctx["assessment"]["answered_count"] == 0
        assert ctx["assessment"]["score_max"] == 200

        for node_id in ("001", "002"):
            req = ctx["requirements"][node_id]
            assert req["score"] == 0
            assert req["result"] == "not_assessed"
            assert req["status"] == "to_do"

    def test_scored_requirements(self, cel_setup):
        from core.cel_service import build_cel_context

        ra1 = cel_setup["ra1"]
        ra1.score = 80
        ra1.result = "compliant"
        ra1.is_scored = True
        ra1.save(update_fields=["score", "result", "is_scored"])

        ctx, _ = build_cel_context(cel_setup["ca"])
        assert ctx["assessment"]["score_sum"] == 80
        assert ctx["assessment"]["answered_count"] == 1
        assert ctx["requirements"]["001"]["score"] == 80

    def test_not_applicable_excluded_from_score_sum(self, cel_setup):
        from core.cel_service import build_cel_context

        ra1 = cel_setup["ra1"]
        ra1.score = 50
        ra1.result = "not_applicable"
        ra1.is_scored = True
        ra1.save(update_fields=["score", "result", "is_scored"])

        ctx, _ = build_cel_context(cel_setup["ca"])
        assert ctx["assessment"]["score_sum"] == 0
        assert ctx["assessment"]["answered_count"] == 0
        assert ctx["requirements"]["001"]["score"] == 0

    def test_implementation_groups_filtering(self, db):
        from core.cel_service import build_cel_context

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="IG Framework",
            folder=folder,
            min_score=0,
            max_score=100,
        )
        rn_in = RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:ig:in",
            ref_id="IG-IN",
            assessable=True,
            implementation_groups=["group_a"],
            folder=folder,
        )
        RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:ig:out",
            ref_id="IG-OUT",
            assessable=True,
            implementation_groups=["group_b"],
            folder=folder,
        )
        perimeter = Perimeter.objects.create(name="IG Perim", folder=folder)
        ca = ComplianceAssessment.objects.create(
            name="IG CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
            selected_implementation_groups=["group_a"],
        )
        RequirementAssessment.objects.create(
            compliance_assessment=ca, requirement=rn_in, folder=folder
        )

        ctx, _ = build_cel_context(ca)
        assert ctx["assessment"]["total_count"] == 1
        assert "in" in ctx["requirements"]
        assert "out" not in ctx["requirements"]

    def test_missing_ra_for_node(self, db):
        from core.cel_service import build_cel_context

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="Missing RA Framework",
            folder=folder,
            min_score=0,
            max_score=100,
        )
        RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:missing:001",
            ref_id="MISS-001",
            assessable=True,
            folder=folder,
        )
        perimeter = Perimeter.objects.create(name="Miss Perim", folder=folder)
        ca = ComplianceAssessment.objects.create(
            name="Miss CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
        )
        # No RA created for the node
        ctx, _ = build_cel_context(ca)
        assert ctx["assessment"]["total_count"] == 1
        req = ctx["requirements"]["001"]
        assert req["score"] == 0
        assert req["result"] == "not_assessed"
        assert req["status"] == "to_do"

    def test_context_includes_answers(self, cel_setup):
        """Answer data should appear in the CEL context."""
        from core.cel_service import build_cel_context

        rn1 = cel_setup["rn1"]
        ra1 = cel_setup["ra1"]
        folder = cel_setup["folder"]

        q = Question.objects.create(
            requirement_node=rn1,
            urn="urn:test:risk:question:cel:001",
            text="Test question",
            type="unique_choice",
            folder=folder,
        )
        c1 = QuestionChoice.objects.create(
            question=q,
            urn="urn:test:risk:question:cel:001:c:yes",
            value="Yes",
            add_score=80,
            compute_result="true",
            folder=folder,
        )
        answer = Answer.objects.create(
            requirement_assessment=ra1,
            question=q,
            folder=folder,
        )
        answer.selected_choices.add(c1)

        ctx, _ = build_cel_context(cel_setup["ca"])
        assert "answers" in ctx
        assert q.node_id in ctx["answers"]
        ans = ctx["answers"][q.node_id]
        assert ans["score"] == 80  # add_score * weight(1)
        assert ans["type"] == "unique_choice"
        assert "001:c:yes" in ans["selected_choices"]

    def test_context_includes_computed_outcomes(self, cel_setup):
        """Previously computed outcomes should be in the context."""
        from core.cel_service import build_cel_context

        ca = cel_setup["ca"]
        ca.computed_outcome = {"rule_high": {"result": "pass", "label": "High"}}
        ca.save(update_fields=["computed_outcome"])

        ctx, _ = build_cel_context(ca)
        assert ctx["computed_outcomes"] == {
            "rule_high": {"result": "pass", "label": "High"}
        }

    def test_empty_answers_dict_when_no_answers(self, cel_setup):
        from core.cel_service import build_cel_context

        ctx, _ = build_cel_context(cel_setup["ca"])
        assert ctx["answers"] == {}


# ---------------------------------------------------------------------------
# TestEvaluateOutcomes
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestEvaluateOutcomes:
    def test_collects_all_matching_outcomes(self, cel_setup):
        """All matching rules should be collected, not just the first."""
        from core.cel_service import evaluate_outcomes

        ra1, ra2 = cel_setup["ra1"], cel_setup["ra2"]
        ra1.score = 80
        ra1.result = "compliant"
        ra1.is_scored = True
        ra1.save(update_fields=["score", "result", "is_scored"])
        ra2.score = 80
        ra2.result = "compliant"
        ra2.is_scored = True
        ra2.save(update_fields=["score", "result", "is_scored"])

        ca = cel_setup["ca"]
        evaluate_outcomes(ca)
        ca.refresh_from_db()

        # score_sum = 160 >= 150, >= 50, and true all match
        assert isinstance(ca.computed_outcome, dict)
        assert len(ca.computed_outcome) == 3
        assert ca.computed_outcome["rule_high"] == {"result": "pass", "label": "High"}
        assert ca.computed_outcome["rule_medium"] == {
            "result": "partial",
            "label": "Medium",
        }
        assert ca.computed_outcome["rule_low"] == {"result": "fail", "label": "Low"}
        # expression and ref_id should not be included in payloads
        for payload in ca.computed_outcome.values():
            assert "expression" not in payload
            assert "ref_id" not in payload

    def test_partial_match(self, cel_setup):
        """Only matching rules should be collected."""
        from core.cel_service import evaluate_outcomes

        ra1 = cel_setup["ra1"]
        ra1.score = 60
        ra1.result = "compliant"
        ra1.is_scored = True
        ra1.save(update_fields=["score", "result", "is_scored"])

        ca = cel_setup["ca"]
        evaluate_outcomes(ca)
        ca.refresh_from_db()

        # score_sum = 60: >= 50 matches, true matches, >= 150 does not
        assert isinstance(ca.computed_outcome, dict)
        assert len(ca.computed_outcome) == 2
        assert "rule_high" not in ca.computed_outcome
        assert ca.computed_outcome["rule_medium"]["result"] == "partial"
        assert ca.computed_outcome["rule_low"]["result"] == "fail"

    def test_no_match_sets_empty_list(self, db):
        from core.cel_service import evaluate_outcomes

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="No Match FW",
            folder=folder,
            min_score=0,
            max_score=100,
            outcomes_definition=[
                {"ref_id": "never", "expression": "false", "result": "never"},
            ],
        )
        perimeter = Perimeter.objects.create(name="NM Perim", folder=folder)
        ca = ComplianceAssessment.objects.create(
            name="No Match CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
        )
        evaluate_outcomes(ca)
        ca.refresh_from_db()
        assert ca.computed_outcome == {}

    def test_empty_outcomes_definition_clears(self, cel_setup):
        from core.cel_service import evaluate_outcomes

        ca = cel_setup["ca"]
        ca.computed_outcome = {"stale": {"stale": True}}
        ca.save(update_fields=["computed_outcome"])

        ca.framework.outcomes_definition = []
        ca.framework.save(update_fields=["outcomes_definition"])

        evaluate_outcomes(ca)
        ca.refresh_from_db()
        assert ca.computed_outcome is None

    def test_bad_expression_logged_and_skipped(self, cel_setup):
        from core.cel_service import evaluate_outcomes

        fw = cel_setup["framework"]
        fw.outcomes_definition = [
            {"ref_id": "bad", "expression": "!!!bad syntax!!!", "result": "broken"},
            {"ref_id": "ok", "expression": "true", "result": "fallback", "label": "OK"},
        ]
        fw.save(update_fields=["outcomes_definition"])

        ca = cel_setup["ca"]
        evaluate_outcomes(ca)
        ca.refresh_from_db()

        assert isinstance(ca.computed_outcome, dict)
        assert "bad" not in ca.computed_outcome
        assert ca.computed_outcome["ok"] == {"result": "fallback", "label": "OK"}

    def test_no_save_when_outcome_unchanged(self, cel_setup):
        from core.cel_service import evaluate_outcomes

        ca = cel_setup["ca"]
        # First evaluation sets outcome
        evaluate_outcomes(ca)
        ca.refresh_from_db()
        first_outcome = ca.computed_outcome

        with patch.object(ComplianceAssessment, "save", wraps=ca.save) as mock_save:
            evaluate_outcomes(ca)
            # save should NOT have been called since outcome didn't change
            mock_save.assert_not_called()

        ca.refresh_from_db()
        assert ca.computed_outcome == first_outcome


# ---------------------------------------------------------------------------
# TestVisibilityExpression
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestVisibilityExpression:
    def test_visibility_hides_requirement(self, db):
        """A requirement with a false visibility expression should be hidden."""
        from core.cel_service import build_cel_context

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="Vis FW",
            folder=folder,
            min_score=0,
            max_score=100,
        )
        rn_visible = RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:vis:visible",
            ref_id="VIS-001",
            assessable=True,
            folder=folder,
        )
        rn_hidden = RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:vis:hidden",
            ref_id="VIS-002",
            assessable=True,
            visibility_expression="false",
            folder=folder,
        )
        perimeter = Perimeter.objects.create(name="Vis Perim", folder=folder)
        ca = ComplianceAssessment.objects.create(
            name="Vis CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
        )
        RequirementAssessment.objects.create(
            compliance_assessment=ca, requirement=rn_visible, folder=folder
        )
        RequirementAssessment.objects.create(
            compliance_assessment=ca, requirement=rn_hidden, folder=folder
        )

        ctx, hidden_urns = build_cel_context(ca)

        assert "urn:test:risk:req_node:vis:hidden" in hidden_urns
        assert "urn:test:risk:req_node:vis:visible" not in hidden_urns
        # Hidden requirement excluded from context (keyed by node_id)
        assert "hidden" not in ctx["requirements"]
        assert "visible" in ctx["requirements"]
        assert ctx["assessment"]["total_count"] == 1
        assert ctx["hidden_requirements"] == ["hidden"]

    def test_hidden_requirement_keeps_visible_answers(self, db):
        """Hiding a requirement drops its answers only, not those of visible ones.

        Question URNs follow the library scheme `<requirement urn>:question:<id>`,
        so answer keys are not requirement node ids."""
        from core.cel_service import build_cel_context, evaluate_outcomes

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="Vis Answers FW",
            folder=folder,
            min_score=0,
            max_score=100,
            outcomes_definition=[
                {
                    "ref_id": "shown_yes",
                    "expression": '"shown:question:q1" in answers && '
                    '"shown:question:q1:choice:yes" in answers["shown:question:q1"].selected_choices',
                }
            ],
        )
        perimeter = Perimeter.objects.create(name="Vis Answers Perim", folder=folder)
        ca = ComplianceAssessment.objects.create(
            name="Vis Answers CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
        )
        for node_id, visibility in (("shown", None), ("hidden", "false")):
            rn = RequirementNode.objects.create(
                framework=fw,
                urn=f"urn:test:risk:req_node:visans:{node_id}",
                ref_id=node_id,
                assessable=True,
                visibility_expression=visibility,
                folder=folder,
            )
            q = Question.objects.create(
                requirement_node=rn,
                urn=f"{rn.urn}:question:q1",
                text="Question",
                type="unique_choice",
                folder=folder,
            )
            yes = QuestionChoice.objects.create(
                question=q, urn=f"{q.urn}:choice:yes", value="Yes", folder=folder
            )
            ra = RequirementAssessment.objects.create(
                compliance_assessment=ca, requirement=rn, folder=folder
            )
            Answer.objects.create(
                requirement_assessment=ra, question=q, folder=folder
            ).selected_choices.add(yes)

        ctx, hidden_urns = build_cel_context(ca)
        assert hidden_urns == {"urn:test:risk:req_node:visans:hidden"}
        assert set(ctx["answers"]) == {"shown:question:q1"}

        evaluate_outcomes(ca)
        ca.refresh_from_db()
        assert "shown_yes" in ca.computed_outcome

    @pytest.mark.parametrize(
        "node_ids,question_urn,expected_key",
        [
            (
                ("shown", "hidden"),
                "urn:myorg:risk:question:visans:{node_id}-q1",
                "shown-q1",
            ),
            (
                ("ctl:question:shown", "ctl:question:hidden"),
                "{rn_urn}:question:q1",
                "ctl:question:shown:question:q1",
            ),
        ],
    )
    def test_hidden_requirement_keeps_visible_answers_any_question_urn(
        self, db, node_ids, question_urn, expected_key
    ):
        from core.cel_service import build_cel_context

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="Vis Answers URN FW", folder=folder, min_score=0, max_score=100
        )
        perimeter = Perimeter.objects.create(
            name="Vis Answers URN Perim", folder=folder
        )
        ca = ComplianceAssessment.objects.create(
            name="Vis Answers URN CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
        )
        for node_id, visibility in zip(node_ids, (None, "false")):
            rn = RequirementNode.objects.create(
                framework=fw,
                urn=f"urn:test:risk:req_node:visans:{node_id}",
                ref_id=node_id,
                assessable=True,
                visibility_expression=visibility,
                folder=folder,
            )
            q = Question.objects.create(
                requirement_node=rn,
                urn=question_urn.format(node_id=node_id, rn_urn=rn.urn),
                text="Question",
                type="unique_choice",
                folder=folder,
            )
            ra = RequirementAssessment.objects.create(
                compliance_assessment=ca, requirement=rn, folder=folder
            )
            Answer.objects.create(requirement_assessment=ra, question=q, folder=folder)

        ctx, hidden_urns = build_cel_context(ca)
        assert hidden_urns == {f"urn:test:risk:req_node:visans:{node_ids[1]}"}
        assert set(ctx["answers"]) == {expected_key}

    def test_visibility_no_expression_always_visible(self, cel_setup):
        """Requirements without visibility_expression are always visible."""
        from core.cel_service import build_cel_context

        ctx, hidden_urns = build_cel_context(cel_setup["ca"])
        assert hidden_urns == set()
        assert len(ctx["requirements"]) == 2

    def test_visibility_fail_open(self, db):
        """Invalid visibility expression should keep requirement visible."""
        from core.cel_service import build_cel_context

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="Fail Open FW",
            folder=folder,
            min_score=0,
            max_score=100,
        )
        RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:failopen:001",
            ref_id="FO-001",
            assessable=True,
            visibility_expression="!!!invalid CEL!!!",
            folder=folder,
        )
        perimeter = Perimeter.objects.create(name="FO Perim", folder=folder)
        ca = ComplianceAssessment.objects.create(
            name="FO CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
        )
        RequirementAssessment.objects.create(
            compliance_assessment=ca,
            requirement=fw.requirement_nodes.first(),
            folder=folder,
        )

        ctx, hidden_urns = build_cel_context(ca)
        # Bad expression = fail-open, requirement stays visible
        assert hidden_urns == set()
        assert "001" in ctx["requirements"]

    def test_visibility_based_on_other_requirement_score(self, db):
        """Visibility expression can reference another requirement's score."""
        from core.cel_service import build_cel_context

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="Cross Ref FW",
            folder=folder,
            min_score=0,
            max_score=100,
        )
        rn_driver = RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:xref:driver",
            ref_id="XREF-DRIVER",
            assessable=True,
            folder=folder,
        )
        rn_dependent = RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:xref:dependent",
            ref_id="XREF-DEP",
            assessable=True,
            visibility_expression='requirements["driver"].score > 50',
            folder=folder,
        )
        perimeter = Perimeter.objects.create(name="XRef Perim", folder=folder)
        ca = ComplianceAssessment.objects.create(
            name="XRef CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
        )
        ra_driver = RequirementAssessment.objects.create(
            compliance_assessment=ca, requirement=rn_driver, folder=folder
        )
        RequirementAssessment.objects.create(
            compliance_assessment=ca, requirement=rn_dependent, folder=folder
        )

        # Driver score = 0, dependent should be hidden
        ctx, hidden_urns = build_cel_context(ca)
        assert "urn:test:risk:req_node:xref:dependent" in hidden_urns

        # Set driver score > 50, dependent should become visible
        ra_driver.score = 80
        ra_driver.result = "compliant"
        ra_driver.is_scored = True
        ra_driver.save(update_fields=["score", "result", "is_scored"])

        ctx, hidden_urns = build_cel_context(ca)
        assert "urn:test:risk:req_node:xref:dependent" not in hidden_urns
        assert "dependent" in ctx["requirements"]

    def test_visibility_single_pass_no_cycle(self, db):
        """Circular visibility deps should not cause infinite loops."""
        from core.cel_service import build_cel_context

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="Cycle FW",
            folder=folder,
            min_score=0,
            max_score=100,
        )
        rn_a = RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:cycle:a",
            ref_id="CYC-A",
            assessable=True,
            visibility_expression='requirements["b"].score > 50',
            folder=folder,
        )
        rn_b = RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:cycle:b",
            ref_id="CYC-B",
            assessable=True,
            visibility_expression='requirements["a"].score > 50',
            folder=folder,
        )
        perimeter = Perimeter.objects.create(name="Cyc Perim", folder=folder)
        ca = ComplianceAssessment.objects.create(
            name="Cyc CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
        )
        RequirementAssessment.objects.create(
            compliance_assessment=ca, requirement=rn_a, folder=folder
        )
        RequirementAssessment.objects.create(
            compliance_assessment=ca, requirement=rn_b, folder=folder
        )

        # This should complete without hanging (single-pass evaluation)
        ctx, hidden_urns = build_cel_context(ca)
        # Both have score 0, both expressions evaluate to false
        # Both should be hidden (single-pass, no re-evaluation)
        assert "urn:test:risk:req_node:cycle:a" in hidden_urns
        assert "urn:test:risk:req_node:cycle:b" in hidden_urns

    @staticmethod
    def _tree_audit(nodes, outcomes_definition=None):
        """Audit on a framework built from (node_id, parent_id, assessable, visibility)."""
        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="Tree FW",
            folder=folder,
            min_score=0,
            max_score=100,
            outcomes_definition=outcomes_definition or [],
        )
        ca = ComplianceAssessment.objects.create(
            name="Tree CA",
            framework=fw,
            folder=folder,
            perimeter=Perimeter.objects.create(name="Tree Perim", folder=folder),
            min_score=0,
            max_score=100,
        )
        base = "urn:test:risk:req_node:tree"
        for node_id, parent_id, assessable, visibility in nodes:
            rn = RequirementNode.objects.create(
                framework=fw,
                urn=f"{base}:{node_id}",
                parent_urn=f"{base}:{parent_id}" if parent_id else None,
                ref_id=node_id,
                assessable=assessable,
                visibility_expression=visibility,
                folder=folder,
            )
            if assessable:
                RequirementAssessment.objects.create(
                    compliance_assessment=ca, requirement=rn, folder=folder
                )
        return ca, base

    def test_hidden_section_hides_its_subtree(self, db):
        """A hidden section hides every node below it, whatever their own
        expressions say, so they leave the context, the score and the outcomes."""
        from core.cel_service import build_cel_context, evaluate_outcomes

        ca, base = self._tree_audit(
            [
                ("section", None, False, "false"),
                ("child", "section", True, "true"),
                ("subsection", "section", False, None),
                ("grandchild", "subsection", True, None),
                ("other", None, True, None),
            ],
            outcomes_definition=[
                {"ref_id": "child_counted", "expression": '"child" in requirements'},
                {"ref_id": "other_counted", "expression": '"other" in requirements'},
            ],
        )

        ctx, hidden_urns = build_cel_context(ca)
        assert hidden_urns == {
            f"{base}:{n}" for n in ("section", "child", "subsection", "grandchild")
        }
        assert set(ctx["requirements"]) == {"other"}
        assert ctx["assessment"]["total_count"] == 1
        assert set(ctx["hidden_requirements"]) == {
            "section",
            "child",
            "subsection",
            "grandchild",
        }

        evaluate_outcomes(ca)
        ca.refresh_from_db()
        assert set(ca.computed_outcome) == {"other_counted"}

    def test_visible_section_keeps_children_expressions(self, db):
        """Under a visible section, each child follows its own expression."""
        from core.cel_service import build_cel_context

        ca, base = self._tree_audit(
            [
                ("section", None, False, "true"),
                ("shown", "section", True, None),
                ("hidden", "section", True, "false"),
            ]
        )

        ctx, hidden_urns = build_cel_context(ca)
        assert hidden_urns == {f"{base}:hidden"}
        assert set(ctx["requirements"]) == {"shown"}


# ---------------------------------------------------------------------------
# TestCelTrigger
# ---------------------------------------------------------------------------
@pytest.mark.django_db
@pytest.mark.usefixtures("autocommit_hooks")
class TestCelTrigger:
    def test_trigger_fires_on_score_change(self, cel_setup):
        ra1 = cel_setup["ra1"]
        ca = cel_setup["ca"]

        ra1.score = 60
        ra1.result = "compliant"
        ra1.is_scored = True
        ra1.save(update_fields=["score", "result", "is_scored"])

        ca.refresh_from_db()
        assert ca.computed_outcome is not None

    def test_no_trigger_on_irrelevant_field(self, cel_setup):
        ra1 = cel_setup["ra1"]
        ca = cel_setup["ca"]

        with patch("core.cel_service.evaluate_outcomes") as mock_eval:
            ra1.observation = "just a note"
            ra1.save(update_fields=["observation"])
            mock_eval.assert_not_called()

    def test_deduplication_per_ca(self, cel_setup):
        from django.db import transaction as txn

        ra1, ra2 = cel_setup["ra1"], cel_setup["ra2"]

        with patch("core.cel_service.evaluate_outcomes") as mock_eval:
            with txn.atomic():
                ra1.score = 10
                ra1.result = "compliant"
                ra1.is_scored = True
                ra1.save(update_fields=["score", "result", "is_scored"])

                ra2.score = 20
                ra2.result = "compliant"
                ra2.is_scored = True
                ra2.save(update_fields=["score", "result", "is_scored"])

            # on_commit fires after atomic block
            assert mock_eval.call_count == 1

    def test_new_instance_no_trigger(self, cel_setup):
        ca = cel_setup["ca"]

        with patch("core.cel_service.evaluate_outcomes") as mock_eval:
            RequirementAssessment.objects.create(
                compliance_assessment=ca,
                requirement=RequirementNode.objects.create(
                    framework=cel_setup["framework"],
                    urn="urn:test:risk:req_node:cel:new",
                    ref_id="CEL-NEW",
                    assessable=True,
                    folder=cel_setup["folder"],
                ),
                folder=cel_setup["folder"],
            )
            mock_eval.assert_not_called()


# ---------------------------------------------------------------------------
# TestCelErrorContainment  (CA-1945)
# ---------------------------------------------------------------------------
class TestCelErrorContainment:
    """celpy builds the error of `a || b` from both operands' repr, so a chain
    of failing `||` grows exponentially. `safe_program` bounds it at the source
    (one operand error is propagated), and the evaluation never crashes
    (fail-open). The log keeps a bounded, useful summary."""

    def test_cel_error_is_bounded(self):
        from core.cel_service import _MAX_CEL_ERROR_CHARS, _cel_error

        assert len(_cel_error(Exception("x" * 100_000))) <= _MAX_CEL_ERROR_CHARS

    def test_cel_error_survives_a_broken_str(self):
        from core.cel_service import _cel_error

        class Boom(Exception):
            def __str__(self):
                raise RuntimeError("no str for you")

        # A pathological __str__ must not mask the original failure.
        assert _cel_error(Boom()) == "Boom"

    def test_deferred_evaluation_failure_is_contained(
        self, cel_setup, django_capture_on_commit_callbacks
    ):
        """A failure in the on_commit outcome evaluation must not escape the
        commit hook: it runs after the transaction (a publish snapshot, say) has
        committed, so propagating would fail the request with nothing to roll
        back. It is logged and swallowed; the next audit change recomputes it."""
        from django.db import connection

        from core.models import defer_outcome_evaluation

        # cel_setup's audit creation already queued a deferred evaluation for this
        # pk; clear it so _defer_once does not deduplicate (and thus skip) our own
        # call — otherwise the test would pass without ever running the evaluator.
        getattr(connection, "_pending_cel_evaluations", {}).clear()

        # execute=True runs the captured callbacks on block exit; the raise would
        # surface here if it were not contained. assert_called_once proves the
        # evaluator actually ran (so the failure path really was exercised).
        with (
            patch(
                "core.cel_service.evaluate_outcomes", side_effect=RuntimeError("boom")
            ) as evaluator,
            django_capture_on_commit_callbacks(execute=True),
        ):
            defer_outcome_evaluation(cel_setup["ca"].pk)
        evaluator.assert_called_once()

    def test_safe_program_keeps_cel_logical_semantics(self):
        """`safe_program` only bounds the error of two FAILING operands; it must
        keep CEL semantics everywhere else. In particular `||`/`&&` are defined
        only for booleans, so two non-boolean operands must still raise (not
        return one operand), and short-circuit with booleans must hold."""
        import celpy

        from core.cel_safe import safe_program

        env = celpy.Environment()

        def run(expr):
            return safe_program(env, env.compile(expr)).evaluate({})

        # Non-boolean operands have no overload for ||/&&: they must raise.
        for expr in ('"a" || "b"', "1 && 2", '"yes" && ""'):
            with pytest.raises(Exception):
                run(expr)

        # Boolean logic, including short-circuit past an erroring operand.
        assert bool(run("true || false")) is True
        assert bool(run("false || false")) is False
        assert bool(run("true && false")) is False
        assert bool(run("true || (1 / 0 > 0)")) is True
        assert bool(run("false && (1 / 0 > 0)")) is False

    def test_chained_or_missing_key_is_bounded_and_logged_usefully(self):
        """A rule whose terms all error (a missing answer key) chained with `||`
        must fail open, stay bounded in MEMORY, and log a useful `no such key`
        instead of celpy's exponential message. (On main the 24-term expression
        below builds a ~369 MB message and peaks above 1 GB, so this test fails
        there; with `safe_program` the peak is well under a megabyte.)"""
        import tracemalloc

        import celpy
        from structlog.testing import capture_logs

        from core.cel_service import _MAX_CEL_ERROR_CHARS, _evaluate_rules

        term = 'answers["Q"].value == true'
        rules = [
            {
                "ref_id": "crash",
                "expression": " || ".join([term] * 24),
                "result": "broken",
            },
            {"ref_id": "ok", "expression": "true", "result": "fine", "label": "OK"},
        ]
        errors: list[str] = []
        tracemalloc.start()
        with capture_logs() as logs:
            fired, _values = _evaluate_rules(
                celpy.Environment(), rules, {"answers": {}}, errors=errors
            )
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()

        # Fail-open: the broken rule is dropped, the sound rule still fires.
        assert "crash" not in fired
        assert fired["ok"] == {"result": "fine", "label": "OK"}
        assert errors == ["crash"]
        # Bounded memory — celpy's default peaks above 1 GB at 24 terms.
        assert peak < 50 * 1024 * 1024, f"peak was {peak / 1e6:.1f} MB"
        # The log names the missing key (not celpy boilerplate) and is bounded.
        logged = [
            e
            for e in logs
            if e.get("event") == "cel_evaluation_error" and e.get("rule") == "crash"
        ]
        assert len(logged) == 1, logs
        assert "no such key" in logged[0]["error"]
        assert len(logged[0]["error"]) <= _MAX_CEL_ERROR_CHARS

    def test_rule_over_out_of_scope_question_is_contained(self, db):
        """A rule reading a question whose requirement is outside the audit's
        implementation-group scope hits `no such key` (the same shape as a rule
        over a hidden requirement). It must fail open — the rule is reported, not
        fired — and the bounded `||`/`&&` keep the evaluation cheap. Whether such
        a rule should instead evaluate to false is a separate product question."""
        from core.cel_service import evaluate_outcomes

        folder = Folder.get_root_folder()
        fw = Framework.objects.create(
            name="IG scope FW",
            folder=folder,
            min_score=0,
            max_score=100,
            outcomes_definition=[
                {
                    "ref_id": "r",
                    "expression": 'answers["qb"].value == true',
                    "result": "x",
                    "label": "X",
                }
            ],
        )
        rn_a = RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:igs:a",
            ref_id="A",
            assessable=True,
            implementation_groups=["group_a"],
            folder=folder,
        )
        rn_b = RequirementNode.objects.create(
            framework=fw,
            urn="urn:test:risk:req_node:igs:b",
            ref_id="B",
            assessable=True,
            implementation_groups=["group_b"],
            folder=folder,
        )
        # qb lives on the out-of-scope requirement; the rule reads it.
        Question.objects.create(
            requirement_node=rn_b,
            urn="urn:test:risk:question:igs:qb",
            text="B?",
            type="boolean",
            folder=folder,
        )
        perimeter = Perimeter.objects.create(name="IGS Perim", folder=folder)
        ca = ComplianceAssessment.objects.create(
            name="IGS CA",
            framework=fw,
            folder=folder,
            perimeter=perimeter,
            min_score=0,
            max_score=100,
            selected_implementation_groups=["group_a"],
        )
        RequirementAssessment.objects.create(
            compliance_assessment=ca, requirement=rn_a, folder=folder
        )

        evaluate_outcomes(ca)
        ca.refresh_from_db()
        # Contained: the rule is reported as an error, not fired, no crash.
        assert ca.outcome_errors == ["r"]
        assert "r" not in (ca.computed_outcome or {})
